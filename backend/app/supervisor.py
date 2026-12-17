"""Agente Monitorador / Supervisor dos agentes do BEYOND STUDIO AI.

Pedido do Teilon (16 dez 2026): um agente que monitora os outros agentes
para garantir entrega de bom resultado sem erros.

Como funciona
-------------
Cada agente/etapa (roteiro, visual/banco, auditoria imagem×narração,
efeitos/transições, stickers/posicionamento, melodia, legenda,
retenção/QC, créditos) reporta início, saída e autoverificação. O
supervisor NÃO confia no autorrelato: valida a saída contra critérios
objetivos e mensuráveis:

* arquivo final existe, abre (ffprobe), duração/resolução/áudio batem;
* roteiro sem placeholder, sem cena vazia, soma de durações no alvo;
* imagem coerente com a narração (auditoria por metadados — Urano não
  pode ilustrar Netuno), sem imagem repetida sem declaração;
* legenda sincronizada (% de palavras casadas com a voz);
* loudness na faixa e melodia audível de verdade (música não pode
  ficar ~17 dB abaixo da voz — erro real do vídeo do buraco negro);
* overlay/sticker fora da faixa da legenda;
* créditos completos (autor/licença/origem) de tudo que foi usado;
* QC de retenção e metas do briefing dos últimos 10 vídeos;
* transições sem monotonia (>2 iguais seguidas) e glitch com parcimônia;
* nenhum erro silencioso: exceção de etapa opcional vira registro.

Correção automática SEGURA, com limite de tentativas: trocar imagem
bloqueada por alternativa do banco que passe na auditoria, mover
overlay para fora da legenda, reajustar ganho da melodia, completar
crédito a partir do registro. O que não for seguro (sem alternativa,
legenda dessincronizada, QC baixo) vira ALERTA claro para Teilon/Sol
com causa e opção — nunca trava em silêncio nem anuncia sucesso sem
verificar. O supervisor nunca publica, nunca gasta, nunca liga GPU.

Registro: log estruturado por produção (supervisor.json/.md), resumo
final com nota 0–100 e pendências, histórico em
data/supervisor/history.jsonl; erro recorrente (>=3) vira regra de
prevenção registrada para os agentes consultarem.

Limite honesto: sem modelo de visão grande local, a coerência de
imagem é validada por metadados (nome/tags/descrição) + sinal fraco de
cor. Metadado mentiroso pode passar. O supervisor valida medições e
metadados, não enxerga a imagem de verdade.

Controles: BEYOND_SUPERVISOR=0 desliga; BEYOND_SUPERVISOR_MAX_ATTEMPTS;
opções por produção na bíblia (chave "supervisor").
"""
import hashlib
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path

from . import config

# Limiares objetivos (calibrados nos erros reais do canal)
DEFAULTS = {
    "enabled": True,
    "max_attempts": 2,            # correções automáticas por problema
    "caption_min_ratio": 0.85,    # % palavras casadas com a voz
    "lufs_min": -18.0, "lufs_max": -12.0,
    "music_voice_gap_max_db": 12.0,   # música no máximo 12 dB sob a voz
    # Calibragem 17 dez 2026 (vídeo do Sol): melodia julgada
    # PÓS-ducking sob a fala, respiro de virada de cena não é falha.
    "music_cover_gap_min_db": 3.0,    # gap pós-ducking abaixo: cobre
    "scene_breath_max_s": 2.0,        # respiro de cena ok até aqui
    "dead_silence_s": 2.8,            # acima: silêncio morto (alto)
    "max_pause_s": 1.25,              # meio de fala (timestamps Whisper)
    "voice_noise_floor_max_db": -45.0,  # piso de ruído da narração
    "voice_snr_min_db": 25.0,           # SNR mínimo da narração
    "speech_min_ratio": 0.88,  # palavras do roteiro ouvidas certas
    "retention_qc_min": 70,
    "caption_zone_top": 0.82,     # overlay termina acima de 82% da altura
    "duration_tolerance": 0.05,
    "max_same_transition": 2,
    "glitch_max_ratio": 1 / 6,
    "recurring_threshold": 3,
}

PLACEHOLDER_RE = re.compile(
    r"(lorem ipsum|placeholder|TODO|FIXME|XXX+|\[inserir|\[texto|"
    r"exemplo de texto|seu texto aqui)", re.I)

AGENTS = ["roteiro", "visual_banco", "auditoria_visual",
          "efeitos_transicoes", "stickers_posicionamento", "melodia",
          "legenda", "retencao_qc", "creditos", "montagem"]


def normalize_options(raw=None):
    opts = dict(DEFAULTS)
    if os.getenv("BEYOND_SUPERVISOR") == "0":
        opts["enabled"] = False
    if os.getenv("BEYOND_SUPERVISOR_MAX_ATTEMPTS"):
        try:
            opts["max_attempts"] = max(
                0, int(os.getenv("BEYOND_SUPERVISOR_MAX_ATTEMPTS")))
        except ValueError:
            pass
    if isinstance(raw, dict):
        for key in opts:
            if key in raw:
                opts[key] = raw[key]
    opts["max_attempts"] = max(0, int(opts["max_attempts"]))
    return opts


def _issue(agent, kind, severity, problem, evidence=None, fix=None,
           scene=None):
    return {"agent": agent, "kind": kind, "severity": severity,
            "problem": problem, "evidence": evidence or {},
            "fix": fix, "scene": scene, "status": "aberto",
            "attempts": 0}


# ---------------------------------------------------------------- checks
def check_script(scenes, target_seconds=None, opts=None):
    """Roteiro: placeholder, cena vazia, duração somada, gancho presente."""
    opts = normalize_options(opts)
    issues = []
    if not scenes:
        return [_issue("roteiro", "sem_cenas", "critico",
                       "nenhuma cena no plano")]
    total = 0.0
    for i, s in enumerate(scenes):
        text = (s.get("narration") or s.get("dialogue") or "").strip()
        if not text:
            issues.append(_issue("roteiro", "cena_vazia", "alto",
                                 f"cena {i + 1} sem narração",
                                 scene=i))
        if PLACEHOLDER_RE.search(text) or \
                PLACEHOLDER_RE.search(s.get("title") or ""):
            issues.append(_issue("roteiro", "placeholder", "critico",
                                 f"cena {i + 1} contém placeholder",
                                 {"trecho": text[:80]}, scene=i))
        dur = float(s.get("duration_seconds") or 0)
        if dur <= 0:
            issues.append(_issue("roteiro", "duracao_invalida", "alto",
                                 f"cena {i + 1} com duração {dur}",
                                 scene=i))
        total += dur
    if target_seconds:
        tol = max(3.0, target_seconds * opts["duration_tolerance"])
        if abs(total - target_seconds) > tol:
            issues.append(_issue(
                "roteiro", "duracao_fora_do_alvo", "medio",
                f"soma das cenas {total:.0f}s difere do alvo "
                f"{target_seconds:.0f}s",
                {"total": total, "alvo": target_seconds}))
    first = (scenes[0].get("narration") or "").strip()
    if len(first.split()) < 4:
        issues.append(_issue("roteiro", "gancho_fraco", "medio",
                             "primeira cena sem frase de gancho",
                             {"trecho": first[:80]}))
    return issues


def check_visual(scenes, opts=None):
    """Imagem×narração por cena + repetição não declarada.

    Cada cena pode trazer chosen/alternatives (plano visual) ou
    image_name/tags/description (banco). Bloqueado com alternativa que
    passa = correção segura (troca). Bloqueado sem alternativa =
    escalação. Repetição da mesma imagem = aviso (pode ser intencional,
    mas nunca silencioso)."""
    from . import visual_audit
    issues, fixes = [], []
    seen = {}
    for i, s in enumerate(scenes):
        chosen = s.get("chosen") or (
            {"title": s.get("image_name") or s.get("image_title"),
             "tags": s.get("tags"), "description": s.get("description"),
             "url": s.get("image_url"), "path": s.get("image_path")}
            if (s.get("image_name") or s.get("image_title")
                or s.get("image_path")) else None)
        narration = s.get("narration") or s.get("dialogue") or ""
        if chosen:
            key = (chosen.get("path") or chosen.get("url")
                   or chosen.get("title") or "")
            if key:
                if key in seen and not s.get("allow_repeat"):
                    issues.append(_issue(
                        "visual_banco", "imagem_repetida", "medio",
                        f"imagem da cena {seen[key] + 1} repetida na "
                        f"cena {i + 1} sem declaração",
                        {"imagem": str(key)[:120]}, scene=i))
                seen.setdefault(key, i)
        audit = visual_audit.audit_scene(
            narration, chosen, alternatives=s.get("alternatives"))
        if audit["status"] == "bloqueado":
            alt_ok = None
            for alt in s.get("alternatives") or []:
                if visual_audit.audit_scene(
                        narration, alt)["status"] != "bloqueado":
                    alt_ok = alt
                    break
            issue = _issue(
                "auditoria_visual", "imagem_incoerente", "critico",
                f"cena {i + 1}: {audit['motivo']}",
                {"esperado": audit["esperado_rotulos"],
                 "detectado": audit["detectado_rotulos"],
                 "sugestao": audit["sugestao_troca"]},
                fix="trocar_imagem" if alt_ok else None, scene=i)
            issues.append(issue)
            if alt_ok:
                fixes.append({"scene": i, "action": "trocar_imagem",
                              "from": chosen, "to": alt_ok})
        elif audit["status"] == "aviso" and chosen and audit["esperado"]:
            issues.append(_issue(
                "auditoria_visual", "imagem_sem_evidencia", "baixo",
                f"cena {i + 1}: {audit['motivo']}",
                {"esperado": audit["esperado_rotulos"]}, scene=i))
    return issues, fixes


def check_transitions(decisions, fx_plan=None, opts=None):
    opts = normalize_options(opts)
    issues = []
    kinds = [d.get("kind") for d in decisions or []]
    run = 1
    for i in range(1, len(kinds)):
        run = run + 1 if kinds[i] == kinds[i - 1] and kinds[i] else 1
        if run > opts["max_same_transition"]:
            issues.append(_issue(
                "efeitos_transicoes", "monotonia", "medio",
                f"transição '{kinds[i]}' repetida {run}x seguidas "
                f"(cena {i + 1})", scene=i))
            run = 1
    if fx_plan:
        glitch = sum(1 for f in fx_plan
                     if (f.get("preset") or "") in ("glitch", "rgb_split"))
        if fx_plan and glitch / len(fx_plan) > opts["glitch_max_ratio"]:
            issues.append(_issue(
                "efeitos_transicoes", "glitch_demais", "medio",
                f"glitch em {glitch}/{len(fx_plan)} cenas "
                f"(máx. 1 a cada 6)"))
    return issues


def check_overlays(placements, opts=None):
    """Overlay/sticker/pop-up fora da faixa da legenda.

    placements: [{kind, at_seconds, rect:{x,y,w,h} normalizado 0-1} ou
    {bottom_ratio}]. Correção segura: subir o elemento para terminar
    acima da zona da legenda."""
    opts = normalize_options(opts)
    issues, fixes = [], []
    top = opts["caption_zone_top"]
    for p in placements or []:
        rect = p.get("rect") or {}
        bottom = p.get("bottom_ratio")
        if bottom is None and rect:
            bottom = float(rect.get("y", 0)) + float(rect.get("h", 0))
        if bottom is not None and bottom > top:
            issue = _issue(
                "stickers_posicionamento", "overlay_sobre_legenda",
                "alto",
                f"{p.get('kind', 'overlay')} aos "
                f"{p.get('at_seconds', 0):.0f}s termina em "
                f"{bottom:.0%} da altura, dentro da faixa da legenda "
                f"(>{top:.0%})",
                {"bottom_ratio": round(bottom, 3)},
                fix="subir_overlay")
            issues.append(issue)
            new_rect = dict(rect)
            if new_rect:
                new_rect["y"] = max(0.0, top - float(new_rect.get("h", 0.1)))
            fixes.append({"action": "subir_overlay", "placement": p,
                          "new_rect": new_rect,
                          "new_bottom_ratio": top})
    return issues, fixes


def check_caption_sync(report, opts=None):
    opts = normalize_options(opts)
    if not report:
        return [_issue("legenda", "sem_relatorio", "medio",
                       "agente de sincronia não reportou resultado")]
    ratio = float(report.get("matched_ratio") or 0)
    method = report.get("method") or ""
    if method == "estimativa_proporcional":
        return [_issue(
            "legenda", "sincronia_estimada", "alto",
            "legenda em estimativa proporcional, sem tempos reais da "
            f"voz ({report.get('detail', '')})",
            {"matched_ratio": ratio},
            fix=None)]
    if ratio < opts["caption_min_ratio"]:
        return [_issue(
            "legenda", "dessincronizada", "critico",
            f"legenda casou só {ratio:.0%} das palavras com a voz "
            f"(mínimo {opts['caption_min_ratio']:.0%})",
            {"matched_ratio": ratio})]
    return []


def check_audio(lufs=None, music_rms_db=None, voice_rms_db=None,
                has_audio=True, opts=None, music_under_voice_rms_db=None,
                voice_active_rms_db=None, ducking_gain_db=None,
                bed_rms_db=None, ducking=None):
    """Loudness + melodia PÓS-ducking (calibragem 17 dez 2026).

    Antes o RMS bruto da cama contínua era comparado ao RMS da voz
    com silêncios e condenava mixagem correta (vídeo do Sol: cama
    bruta -19,5 dB × voz -25,2 dB virou "cobre a fala", quando na mix
    a cama normalizada e duckada fica ~9 dB abaixo da voz ativa).
    Evidência, nesta ordem: medição pós-ducking sob a fala; ganho de
    ducking conhecido sobre a cama normalizada; RMS bruto só quando
    não há ducking (ducking=False ou não declarado = nível final).
    Ducking declarado sem medição/ganho vira aviso de medição
    faltando, não condenação nem absolvição. Gap < 3 dB cobre (alto),
    gap > 12 dB inaudível (crítico)."""
    opts = normalize_options(opts)
    issues = []
    if not has_audio:
        issues.append(_issue("melodia", "sem_audio", "critico",
                             "vídeo final sem faixa de áudio"))
        return issues
    if lufs is not None and not (opts["lufs_min"] <= lufs
                                 <= opts["lufs_max"]):
        issues.append(_issue(
            "melodia", "loudness_fora_da_faixa", "alto",
            f"loudness {lufs:.1f} LUFS fora da faixa "
            f"{opts['lufs_min']:.0f}..{opts['lufs_max']:.0f}",
            {"lufs": lufs}, fix="normalizar_loudness"))
    voice_level = (voice_active_rms_db if voice_active_rms_db is not None
                   else voice_rms_db)
    music_level, basis = None, None
    if music_under_voice_rms_db is not None:
        music_level, basis = music_under_voice_rms_db, "pos_ducking_medido"
    elif ducking_gain_db is not None and (
            bed_rms_db is not None or music_rms_db is not None):
        base = bed_rms_db if bed_rms_db is not None else music_rms_db
        music_level = base + ducking_gain_db
        basis = "pos_ducking_ganho_conhecido"
    elif ducking is not True and music_rms_db is not None:
        music_level, basis = music_rms_db, "bruto_sem_ducking"
    if voice_level is not None and music_level is not None:
        gap = voice_level - music_level
        evidence = {"music_rms_db": music_rms_db,
                    "voice_rms_db": voice_rms_db,
                    "music_level_db": round(music_level, 1),
                    "voice_level_db": round(voice_level, 1),
                    "basis": basis, "gap_db": round(gap, 1)}
        if gap > opts["music_voice_gap_max_db"]:
            issues.append(_issue(
                "melodia", "melodia_inaudivel", "critico",
                f"melodia {gap:.0f} dB abaixo da voz sob a fala "
                f"({basis}) — inaudível "
                f"(máx. {opts['music_voice_gap_max_db']:.0f} dB; erro "
                "real do vídeo do buraco negro)",
                evidence, fix="subir_melodia"))
        elif gap < opts["music_cover_gap_min_db"]:
            issues.append(_issue(
                "melodia", "melodia_cobre_voz", "alto",
                f"melodia só {gap:.0f} dB abaixo da voz sob a fala "
                f"({basis}) — cobre a fala",
                evidence))  # sem fix automático: remix é decisão
    elif ducking is True and music_rms_db is not None \
            and voice_rms_db is not None:
        issues.append(_issue(
            "melodia", "melodia_nao_medida_pos_ducking", "medio",
            "melodia com ducking julgada só pelo RMS bruto "
            f"({music_rms_db:.0f} dB × voz {voice_rms_db:.0f} dB): "
            "medir pós-ducking sob a fala antes de condenar/absolver",
            {"music_rms_db": music_rms_db, "voice_rms_db": voice_rms_db}))
    return issues


def check_voice(voice_report, opts=None):
    """Narração: piso de ruído/SNR medidos (preset emocional limpa ou
    voz original). Ruído alto = escalação com opção de aplicar o preset."""
    opts = normalize_options(opts)
    if not voice_report:
        return []
    after = voice_report.get("after") or voice_report
    issues = []
    floor = after.get("noise_floor_db")
    snr = after.get("snr_db")
    if floor is not None and floor > opts["voice_noise_floor_max_db"]:
        issues.append(_issue(
            "melodia", "voz_ruidosa", "alto",
            f"piso de ruído da narração {floor:.1f} dB acima do teto "
            f"{opts['voice_noise_floor_max_db']:.0f} dB",
            {"noise_floor_db": floor, "snr_db": snr}))
    if snr is not None and snr < opts["voice_snr_min_db"]:
        issues.append(_issue(
            "melodia", "voz_snr_baixo", "alto",
            f"SNR da narração {snr:.1f} dB abaixo do mínimo "
            f"{opts['voice_snr_min_db']:.0f} dB",
            {"snr_db": snr, "noise_floor_db": floor}))
    return issues


def check_speech(speech_report, opts=None):
    """Fala × roteiro (relatório do agente de áudio): o supervisor
    fiscaliza — ratio abaixo do limiar ou escalação vira problema
    com as palavras comidas/trocadas e timestamps."""
    opts = normalize_options(opts)
    if not speech_report:
        return []
    ratio = speech_report.get("ratio")
    issues = []
    if ratio is not None and ratio < opts["speech_min_ratio"]:
        missing = speech_report.get("missing") or []
        issues.append(_issue(
            "melodia", "fala_divergente", "critico",
            f"fala casou só {ratio:.0%} das palavras do roteiro "
            f"(mínimo {opts['speech_min_ratio']:.0%}); comidas/trocadas: "
            + ", ".join(str(m.get("word", m)) for m in missing[:8]),
            {"ratio": ratio, "missing": missing[:20]}))
    # Pausas já classificadas pelo agente de áudio (calibragem
    # 17 dez 2026): respiro de virada de cena <= 2,0s nem entra em
    # "pauses" (vai p/ "breaths"); aqui só fiscaliza o que sobrou,
    # com kind/severidade do agente. Relatório antigo sem
    # classificação mantém a régua conservadora (> max_pause_s),
    # exceto respiro de cena declarado dentro do limite.
    for p in speech_report.get("pauses") or []:
        gap = p.get("gap_s", 0)
        if (p.get("at_scene_boundary")
                and gap <= opts["scene_breath_max_s"]):
            continue
        if gap > opts["max_pause_s"]:
            kind = p.get("kind") or "pausa_longa"
            severity = p.get("severity") or (
                "alto" if gap > opts["dead_silence_s"] else "medio")
            where = ("na virada de cena" if p.get("at_scene_boundary")
                     else "no meio da fala")
            issues.append(_issue(
                "melodia", kind, severity,
                f"pausa de {gap:.1f}s entre '{p.get('after')}' "
                f"e '{p.get('before')}' em {p.get('at_s', 0):.1f}s "
                f"{where}",
                p))
    return issues


def check_audio_agent(report, opts=None):
    """Relatório do agente de áudio: problemas abertos dele entram na
    fiscalização do supervisor (sem duplicar os já corrigidos)."""
    if not report or not report.get("enabled", True):
        return []
    issues = []
    for i in report.get("open_issues") or []:
        issues.append(_issue(
            "melodia", i.get("kind", "audio"), i.get("severity", "medio"),
            f"agente de áudio: {i.get('problem', '')}",
            i.get("evidence") or {}, scene=i.get("scene")))
    return issues


def check_credits(credits, used=None, opts=None):
    """Crédito completo: autor, licença e origem de cada item usado."""
    issues, fixes = [], []
    credits = credits or []
    by_name = {}
    for c in credits:
        if isinstance(c, dict):
            by_name[(c.get("name") or c.get("title") or "").lower()] = c
    for item in used or []:
        name = (item.get("name") or item.get("title") or "") \
            if isinstance(item, dict) else str(item)
        c = by_name.get(name.lower()) or (
            item if isinstance(item, dict) else None)
        missing = [f for f in ("author", "license", "source")
                   if not (c or {}).get(f)
                   and not (c or {}).get({"author": "autor",
                                          "license": "licenca",
                                          "source": "origem"}[f])]
        if missing:
            issues.append(_issue(
                "creditos", "credito_incompleto", "alto",
                f"'{name}' sem crédito completo: falta "
                f"{', '.join(missing)}",
                {"item": name, "faltando": missing}))
    for c in credits:
        if isinstance(c, dict) and c.get("license") and \
                re.search(r"\bNC\b|non.?commercial|sem uso comercial",
                          str(c["license"]), re.I):
            issues.append(_issue(
                "creditos", "licenca_nc", "critico",
                f"'{c.get('name')}' com licença não-comercial "
                f"({c['license']}) — não pode ir para o canal",
                {"item": c.get("name")}))
    return issues, fixes


def check_retention(qc, briefing=None, opts=None):
    opts = normalize_options(opts)
    issues = []
    if not qc:
        return [_issue("retencao_qc", "sem_qc", "medio",
                       "QC de retenção não executado")]
    overall = qc.get("overall")
    if overall is not None and overall < opts["retention_qc_min"]:
        issues.append(_issue(
            "retencao_qc", "qc_baixo", "alto",
            f"QC de retenção {overall}/100 abaixo do mínimo "
            f"{opts['retention_qc_min']} (nota do plano, não promessa "
            "de retenção real)", {"qc": overall}))
    if briefing is not None:
        coverage = briefing.get("coverage") or {}
        have = coverage.get("have", briefing.get("videos_analyzed", 0))
        want = coverage.get("want", 10)
        if have < want:
            issues.append(_issue(
                "retencao_qc", "briefing_incompleto", "baixo",
                f"briefing dos últimos 10 com {have}/{want} vídeos — "
                "metas com confiança reduzida",
                {"have": have, "want": want}))
    return issues


def probe_media(path):
    """ffprobe: existe, abre, duração, resolução, áudio. Nunca levanta."""
    p = Path(path) if path else None
    if not p or not p.exists() or p.stat().st_size == 0:
        return {"exists": False, "path": str(path)}
    r = subprocess.run(
        [config.FFPROBE, "-v", "quiet", "-print_format", "json",
         "-show_format", "-show_streams", str(p)],
        capture_output=True, text=True)
    if r.returncode != 0:
        return {"exists": True, "opens": False, "path": str(p),
                "size": p.stat().st_size}
    info = json.loads(r.stdout or "{}")
    streams = info.get("streams", [])
    video = next((s for s in streams
                  if s.get("codec_type") == "video"), {})
    return {"exists": True, "opens": bool(video), "path": str(p),
            "size": p.stat().st_size,
            "duration": float(info.get("format", {}).get("duration", 0)),
            "width": video.get("width"), "height": video.get("height"),
            "has_audio": any(s.get("codec_type") == "audio"
                             for s in streams)}


def check_output(path, target_seconds=None, aspect=None, opts=None):
    opts = normalize_options(opts)
    probe = probe_media(path)
    issues = []
    if not probe["exists"]:
        return [_issue("montagem", "arquivo_ausente", "critico",
                       f"arquivo final não existe ou está vazio: {path}")], probe
    if not probe.get("opens"):
        issues.append(_issue("montagem", "arquivo_nao_abre", "critico",
                             "arquivo final não abre / sem faixa de vídeo",
                             probe))
    if not probe.get("has_audio"):
        issues.append(_issue("montagem", "sem_audio", "critico",
                             "arquivo final sem áudio", probe))
    if target_seconds and probe.get("duration"):
        tol = max(3.0, target_seconds * opts["duration_tolerance"])
        if abs(probe["duration"] - target_seconds) > tol:
            issues.append(_issue(
                "montagem", "duracao_final_fora_do_alvo", "alto",
                f"duração final {probe['duration']:.1f}s difere do alvo "
                f"{target_seconds:.0f}s", probe))
    if aspect and probe.get("width") and probe.get("height"):
        want = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0}.get(aspect)
        got = probe["width"] / probe["height"]
        if want and abs(got - want) / want > 0.06:
            issues.append(_issue(
                "montagem", "formato_errado", "alto",
                f"formato final {probe['width']}x{probe['height']} "
                f"não é {aspect}", probe))
    return issues, probe


# ------------------------------------------------------------ supervisor
class Supervisor:
    """Observa agentes, valida saídas, corrige o seguro, escala o resto."""

    def __init__(self, production_id=None, options=None, workdir=None):
        self.production_id = production_id
        self.opts = normalize_options(options)
        self.workdir = Path(workdir) if workdir else None
        self.log = []          # eventos estruturados
        self.issues = []
        self.fixes_applied = []
        self.escalations = []
        self._t0 = time.time()

    # -- registro ------------------------------------------------------
    def record(self, agent, phase, status, detail="", evidence=None):
        entry = {"t": round(time.time() - self._t0, 2), "agent": agent,
                 "phase": phase, "status": status, "detail": detail,
                 "evidence": evidence or {}}
        self.log.append(entry)
        return entry

    def stage(self, agent, fn, *args, **kwargs):
        """Roda uma etapa de agente observada: início, saída, exceção.

        Exceção NUNCA é silenciosa: vira issue registrada e relança ou
        devolve (None, erro) conforme raise_on_error."""
        raise_on_error = kwargs.pop("raise_on_error", True)
        self.record(agent, "inicio", "rodando")
        try:
            out = fn(*args, **kwargs)
        except Exception as e:
            self.record(agent, "erro", "falhou", str(e)[:500])
            self.issues.append(_issue(
                agent, "excecao_etapa", "alto",
                f"etapa {agent} falhou: {e}"[:300]))
            if raise_on_error:
                raise
            return None
        self.record(agent, "saida", "ok")
        return out

    def note_optional_failure(self, agent, error):
        """Etapa opcional que falhou (sticker, whoosh...): registra em
        vez de engolir — era o 'erro silencioso' do pipeline."""
        self.record(agent, "erro_opcional", "degradado", str(error)[:500])
        self.issues.append(_issue(
            agent, "etapa_opcional_falhou", "medio",
            f"{agent} não aplicado: {error}"[:300]))

    # -- validação + correção ------------------------------------------
    def _apply_fix(self, issue, fix_payload, context):
        """Correções seguras e reversíveis apenas."""
        action = issue.get("fix")
        if action == "trocar_imagem" and fix_payload:
            scene = context["scenes"][fix_payload["scene"]]
            scene["chosen"] = fix_payload["to"]
            scene["supervisor_swapped_from"] = fix_payload.get("from")
            return (f"cena {fix_payload['scene'] + 1}: imagem trocada "
                    "pela alternativa que passa na auditoria")
        if action == "subir_overlay" and fix_payload:
            p = fix_payload["placement"]
            if fix_payload.get("new_rect"):
                p["rect"] = fix_payload["new_rect"]
            p["bottom_ratio"] = fix_payload["new_bottom_ratio"]
            return (f"{p.get('kind', 'overlay')} movido para fora da "
                    "faixa da legenda")
        if action == "subir_melodia":
            gap = issue["evidence"].get("gap_db", 0)
            gain = round(gap - self.opts["music_voice_gap_max_db"] + 2, 1)
            context.setdefault("audio_adjustments", []).append(
                {"action": "music_gain_db", "gain_db": gain})
            return f"ganho da melodia +{gain} dB registrado p/ remix"
        if action == "normalizar_loudness":
            lufs = issue["evidence"].get("lufs", -16)
            gain = round(-15.7 - lufs, 1)
            context.setdefault("audio_adjustments", []).append(
                {"action": "loudness_gain_db", "gain_db": gain})
            return f"normalização de loudness {gain:+} dB registrada"
        return None

    def supervise(self, context):
        """Valida o contexto completo da produção e devolve o resumo.

        context (tudo opcional, valida o que existir): scenes,
        target_seconds, aspect, transitions, fx_plan, placements,
        caption_report, lufs, music_rms_db, voice_rms_db, has_audio,
        credits, credits_used, retention_qc, briefing, output_path.
        Correções seguras são aplicadas no próprio contexto (cenas,
        placements, audio_adjustments) com limite de tentativas e
        revalidação depois de cada rodada."""
        if not self.opts["enabled"]:
            return {"enabled": False, "score": None, "issues": [],
                    "fixes": [], "escalations": [], "log": self.log}
        scenes = context.get("scenes") or []
        for attempt in range(self.opts["max_attempts"] + 1):
            round_issues, fix_map = [], {}
            checks = []
            if scenes:
                checks.append(("roteiro", check_script(
                    scenes, context.get("target_seconds"), self.opts)))
                vis_issues, vis_fixes = check_visual(scenes, self.opts)
                checks.append(("visual", vis_issues))
                for f in vis_fixes:
                    fix_map[(f["scene"], "trocar_imagem")] = f
                checks.append(("transicoes", check_transitions(
                    context.get("transitions"), context.get("fx_plan"),
                    self.opts)))
            if context.get("placements") is not None:
                ov_issues, ov_fixes = check_overlays(
                    context["placements"], self.opts)
                checks.append(("overlays", ov_issues))
                for f in ov_fixes:
                    fix_map[(id(f["placement"]), "subir_overlay")] = f
            if "caption_report" in context:
                checks.append(("legenda", check_caption_sync(
                    context["caption_report"], self.opts)))
            if any(k in context for k in
                   ("lufs", "music_rms_db", "has_audio",
                    "music_under_voice_rms_db")):
                checks.append(("audio", check_audio(
                    context.get("lufs"), context.get("music_rms_db"),
                    context.get("voice_rms_db"),
                    context.get("has_audio", True), self.opts,
                    music_under_voice_rms_db=context.get(
                        "music_under_voice_rms_db"),
                    voice_active_rms_db=context.get(
                        "voice_active_rms_db"),
                    ducking_gain_db=context.get("ducking_gain_db"),
                    bed_rms_db=context.get("bed_rms_db"),
                    ducking=context.get("ducking"))))
            if context.get("voice_report"):
                checks.append(("voz", check_voice(
                    context["voice_report"], self.opts)))
            if context.get("speech_report"):
                checks.append(("fala", check_speech(
                    context["speech_report"], self.opts)))
            if context.get("audio_agent_report"):
                checks.append(("agente_audio", check_audio_agent(
                    context["audio_agent_report"], self.opts)))
            if "credits" in context or "credits_used" in context:
                cr_issues, _ = check_credits(
                    context.get("credits"), context.get("credits_used"),
                    self.opts)
                checks.append(("creditos", cr_issues))
            if "retention_qc" in context:
                checks.append(("retencao", check_retention(
                    context["retention_qc"], context.get("briefing"),
                    self.opts)))
            if context.get("output_path"):
                out_issues, probe = check_output(
                    context["output_path"],
                    context.get("target_seconds"),
                    context.get("aspect"), self.opts)
                context["output_probe"] = probe
                checks.append(("montagem", out_issues))
            for name, found in checks:
                self.record(name, "validacao",
                            "ok" if not found else "problemas",
                            f"{len(found)} problema(s) na rodada "
                            f"{attempt + 1}")
                round_issues.extend(found)

            fixable = [i for i in round_issues if i.get("fix")]
            if not fixable or attempt == self.opts["max_attempts"]:
                self.issues.extend(round_issues)
                break
            applied = 0
            for issue in fixable:
                payload = None
                if issue["fix"] == "trocar_imagem":
                    payload = fix_map.get((issue["scene"],
                                           "trocar_imagem"))
                elif issue["fix"] == "subir_overlay":
                    payload = next(
                        (f for f in fix_map.values()
                         if isinstance(f, dict)
                         and f.get("action") == "subir_overlay"
                         and f["placement"].get("bottom_ratio", 0)
                         > self.opts["caption_zone_top"]), None)
                desc = self._apply_fix(issue, payload, context)
                if desc:
                    issue["status"] = "corrigido"
                    issue["attempts"] = attempt + 1
                    self.fixes_applied.append(
                        {"agent": issue["agent"], "kind": issue["kind"],
                         "scene": issue["scene"], "descricao": desc})
                    self.record(issue["agent"], "correcao", "aplicada",
                                desc)
                    applied += 1
            # problemas corrigidos saem; os demais voltam na revalidação
            self.issues.extend(
                i for i in round_issues if i["status"] == "corrigido")
            if not applied:
                self.issues.extend(
                    i for i in round_issues if i["status"] != "corrigido")
                break
        return self.summary(context)

    def summary(self, context=None):
        open_issues = [i for i in self.issues if i["status"] == "aberto"]
        weights = {"critico": 25, "alto": 12, "medio": 5, "baixo": 2}
        score = max(0, 100 - sum(weights.get(i["severity"], 5)
                                 for i in open_issues))
        self.escalations = [
            {"agent": i["agent"], "kind": i["kind"],
             "severity": i["severity"], "problem": i["problem"],
             "scene": i["scene"],
             "opcao": _escalation_option(i)}
            for i in open_issues if i["severity"] in ("critico", "alto")]
        verdict = ("aprovado" if score >= 90 and not self.escalations
                   else "aprovado_com_ressalvas" if score >= 70
                   and not any(e["severity"] == "critico"
                               for e in self.escalations)
                   else "precisa_decisao")
        result = {
            "enabled": True, "production_id": self.production_id,
            "score": score, "verdict": verdict,
            "issues": self.issues,
            "open_issues": open_issues,
            "fixes": self.fixes_applied,
            "escalations": self.escalations,
            "log": self.log,
            "audio_adjustments": (context or {}).get(
                "audio_adjustments", []),
            "output_probe": (context or {}).get("output_probe"),
            "limits": [
                "coerência de imagem validada por metadados, sem modelo "
                "de visão: metadado mentiroso pode passar",
                "nota é dos critérios objetivos medidos, não promessa "
                "de retenção nem de qualidade artística",
            ],
        }
        if self.workdir:
            write_report(self.workdir, result)
        record_history(result)
        return result


def _escalation_option(issue):
    return {
        "imagem_incoerente": "gerar/buscar imagem do objeto certo ou "
                             "aceitar a cena como está",
        "dessincronizada": "retranscrever com Whisper ou revisar a "
                           "narração/legenda",
        "sincronia_estimada": "rodar a sincronia Whisper antes de "
                              "publicar",
        "melodia_inaudivel": "remixar com a melodia mais alta",
        "melodia_cobre_voz": "remixar baixando a melodia sob a fala "
                             "(ducking mais fundo ou cama mais baixa)",
        "silencio_morto": "encurtar o silêncio (narração ocupando a "
                          "cena) ou aceitar o respiro como decisão",
        "fala_divergente": "regenerar a fala com texto normalizado "
                           "p/ TTS ou revisar o trecho",
        "musica_clima_errado": "trocar a melodia pelo clima da cena",
        "voz_ruidosa": "aplicar o preset de limpeza ou regenerar a voz",
        "credito_incompleto": "completar autor/licença/origem ou trocar "
                              "o item",
        "licenca_nc": "trocar o item por um de licença livre",
        "qc_baixo": "revisar gancho/ritmo do plano antes de renderizar",
        "arquivo_ausente": "re-renderizar a montagem",
        "arquivo_nao_abre": "re-renderizar a montagem",
        "sem_audio": "regerar narração/melodia e remontar",
        "placeholder": "substituir o placeholder pelo texto real",
    }.get(issue["kind"], "decidir com o Sol antes de publicar")


# ------------------------------------------------------- relatório/histórico
def write_report(workdir, result):
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "supervisor.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    lines = [f"# Supervisor — nota {result['score']}/100 "
             f"({result['verdict']})", ""]
    if result["fixes"]:
        lines.append("## Correções automáticas aplicadas")
        lines += [f"- {f['descricao']}" for f in result["fixes"]]
        lines.append("")
    if result["escalations"]:
        lines.append("## Precisa de decisão (Teilon/Sol)")
        lines += [f"- [{e['severity']}] {e['problem']} → {e['opcao']}"
                  for e in result["escalations"]]
        lines.append("")
    open_rest = [i for i in result["open_issues"]
                 if i["severity"] in ("medio", "baixo")]
    if open_rest:
        lines.append("## Avisos")
        lines += [f"- [{i['severity']}] {i['problem']}"
                  for i in open_rest]
        lines.append("")
    if not result["open_issues"]:
        lines.append("Nenhum problema aberto nos critérios objetivos.")
    lines += ["", "Limites: " + "; ".join(result["limits"])]
    (workdir / "supervisor.md").write_text("\n".join(lines),
                                          encoding="utf-8")
    return workdir / "supervisor.md"


def _history_path():
    return config.DATA_DIR / "supervisor" / "history.jsonl"


def record_history(result, path=None):
    """Histórico p/ loop de aprendizado: tipo de erro por produção."""
    path = Path(path) if path else _history_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "production_id": result.get("production_id"),
            "score": result.get("score"), "verdict": result.get("verdict"),
            "kinds": [i["kind"] for i in result.get("issues", [])],
            "fixed_kinds": [f["kind"] for f in result.get("fixes", [])],
            "ts": int(time.time()),
        }
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass  # histórico nunca derruba a produção
    return path


def recurring_rules(path=None, threshold=None):
    """Erro que se repete vira regra de prevenção p/ os agentes."""
    threshold = threshold or DEFAULTS["recurring_threshold"]
    path = Path(path) if path else _history_path()
    counts = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            for kind in set(entry.get("kinds", [])):
                counts[kind] = counts.get(kind, 0) + 1
    rules = []
    prevention = {
        "imagem_incoerente": "auditar imagem×narração no plano, antes "
                             "do render, e trocar bloqueada na hora",
        "melodia_inaudivel": "medir gap música×voz na mixagem e manter "
                             "<= 12 dB",
        "dessincronizada": "sincronia Whisper obrigatória; estimativa "
                           "proporcional não publica",
        "overlay_sobre_legenda": "posicionamento inteligente com zona "
                                 "da legenda reservada",
        "credito_incompleto": "registrar autor/licença/origem ao "
                              "escolher o item, não no fim",
        "imagem_repetida": "deduplicar imagens do banco por hash/nome "
                           "antes do plano",
        "monotonia": "diretor de transições sem repetir >2x seguidas",
    }
    for kind, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        if n >= threshold:
            rules.append({"kind": kind, "occurrences": n,
                          "rule": prevention.get(
                              kind, "revisar a etapa que gera este erro")})
    return rules


def capabilities():
    return {
        "module": "SUPERVISOR (monitor dos agentes, sem GPU)",
        "agents_monitored": AGENTS,
        "checks": [
            "arquivo final existe/abre/duração/resolução/áudio (ffprobe)",
            "roteiro sem placeholder/cena vazia, soma no alvo, gancho",
            "imagem×narração por metadados + imagem repetida declarada",
            "legenda sincronizada (% palavras casadas com a voz)",
            "loudness -18..-12 LUFS e melodia pós-ducking entre 3 e 12 dB abaixo da voz ativa",
            "overlay/sticker fora da faixa da legenda",
            "créditos completos e licença NC bloqueada",
            "QC de retenção + cobertura do briefing últimos 10",
            "transições sem monotonia, glitch <=1/6 das cenas",
            "exceção de etapa opcional registrada, nunca silenciosa",
        ],
        "auto_fixes": [
            "trocar imagem bloqueada por alternativa que passa",
            "mover overlay para fora da faixa da legenda",
            "registrar ganho de melodia/loudness p/ remix",
        ],
        "never": ["publicar", "gastar", "ligar GPU",
                  "anunciar sucesso sem verificar"],
        "controls": "BEYOND_SUPERVISOR=0 desliga; "
                    "BEYOND_SUPERVISOR_MAX_ATTEMPTS; bíblia 'supervisor'",
        "limits": [
            "sem modelo de visão: metadado mentiroso pode passar",
            "nota mede critérios objetivos, não qualidade artística "
            "nem retenção real",
        ],
        "custo": "US$0 (local, sem GPU)",
    }
