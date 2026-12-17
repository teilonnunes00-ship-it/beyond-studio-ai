"""Agente de Áudio dedicado do BEYOND STUDIO AI.

Pedido do Teilon (16 dez 2026, depois do A/B/C com "falhas nas falas"):
um agente só de áudio, além do supervisor. Divisão de trabalho:
o SUPERVISOR fiscaliza a produção inteira; o AGENTE DE ÁUDIO executa,
verifica e corrige o som cena a cena.

Responsabilidades:
1. VERIFICAR áudios e músicas
   * narração: transcrição (Whisper) × roteiro palavra a palavra —
     palavra comida/trocada com timestamp, número/nome pronunciado
     errado, pausas longas no meio da frase, artefatos (cliques de
     emenda, silêncio demais), ruído/SNR, loudness;
   * melodia: audível sob a voz (gap medido), clima certo (nunca
     animada em terror/suspense), ducking presente, transição entre
     cenas sem corte brusco de nível;
   * mix final: LUFS na faixa, true peak, voz inteligível (SNR da
     fala sobre a cama).
2. ORQUESTRAR com o visual: sincronizar narração/melodia/efeitos com
   o que está na tela cena a cena — entrada de capítulo, revelação,
   número forte, troca de era/planeta, pattern interrupt — ajustando
   intensidade/ritmo da música e pausas ao visual, e sinalizando
   quando áudio e imagem contam coisas diferentes (clima da música
   × clima da cena, fala de um objeto com imagem de outro já é da
   auditoria visual; aqui é o lado sonoro).
3. GARANTIR falas corretas: checagem automática de cada fala contra
   o roteiro antes da entrega; correção segura com limite de
   tentativas (normalizar texto p/ TTS — número por extenso, sigla
   fonética — e regenerar o trecho via callback do pipeline);
   o resto escala para Teilon/Sol com causa e opção. Nunca publica,
   nunca gasta, nunca liga GPU.

Controles: BEYOND_AUDIO_AGENT=0 desliga; bíblia "audio_agent" com
limiares; BEYOND_AUDIO_AGENT_MAX_ATTEMPTS.

Limites honestos: transcrição é do Whisper base local (pode errar a
palavra — por isso limiar tolerante e escalação, não bloqueio cego);
clima da melodia é julgado pelo plano/metadados e energia medida,
não por "ouvido" musical; sincronia fina palavra×imagem depende dos
timestamps do Whisper.
"""
import os
import re
import unicodedata
from difflib import SequenceMatcher

import numpy as np

from . import voice, voice_humanize as _vh

DEFAULTS = {
    "enabled": True,
    "max_attempts": 2,
    "speech_min_ratio": 0.88,      # palavras do roteiro ouvidas certas
    # Limiar sobre timestamps do Whisper, não silêncio acústico:
    # pausa natural de frase (0,55s acústica medida no vídeo do Sol)
    # lê 1,0-1,1s entre palavras no Whisper. Meio de fala acima de
    # 1,25s é picotada; acima de dead_silence_s é silêncio morto.
    "max_pause_s": 1.25,           # pausa no meio da fala acima disso
    # Calibragem 17 dez 2026 (vídeo do Sol, nota 0/100 injusta):
    # respiro planejado na virada de cena não é falha; silêncio morto
    # longo continua sendo. Melodia é julgada PÓS-ducking (ver
    # check_music), nunca pelo RMS bruto da cama antes da mixagem.
    "scene_breath_max_s": 2.0,     # respiro de virada de cena ok até aqui
    "dead_silence_s": 2.8,         # acima: silêncio morto (alto)
    "music_voice_gap_max_db": 12.0,
    "music_cover_gap_min_db": 3.0,  # gap pós-ducking abaixo: cobre a voz
    "lufs_min": -18.0, "lufs_max": -12.0,
    "true_peak_max_db": -1.0,
    "noise_floor_max_db": -45.0,
    "snr_min_db": 25.0,
    "scene_level_jump_max_db": 9.0,  # corte brusco entre cenas
}

# climas em que música animada é erro (regra do Teilon)
DARK_MOODS = {"terror_suspense", "misterioso", "triste_emocional"}
CHEERFUL_MOODS = {"alegre", "acao"}
# eventos visuais que pedem resposta do áudio
VISUAL_EVENTS = {
    "capitulo": {"music": "subir_intensidade", "pause_before_s": 0.35},
    "revelacao": {"music": "impacto_e_respiro", "pause_before_s": 0.30},
    "numero_forte": {"music": "duck_extra", "pause_before_s": 0.15},
    "troca_era": {"music": "transicao_suave", "pause_before_s": 0.40},
    "troca_planeta": {"music": "transicao_suave", "pause_before_s": 0.40},
    "pattern_interrupt": {"music": "impacto_curto", "pause_before_s": 0.10},
    "pergunta": {"music": "duck_extra", "pause_before_s": 0.10},
}


def normalize_options(raw=None):
    opts = dict(DEFAULTS)
    if os.getenv("BEYOND_AUDIO_AGENT") == "0":
        opts["enabled"] = False
    if os.getenv("BEYOND_AUDIO_AGENT_MAX_ATTEMPTS"):
        try:
            opts["max_attempts"] = max(
                0, int(os.getenv("BEYOND_AUDIO_AGENT_MAX_ATTEMPTS")))
        except ValueError:
            pass
    if isinstance(raw, dict):
        for key in opts:
            if key in raw:
                opts[key] = raw[key]
    return opts


def _issue(kind, severity, problem, evidence=None, fix=None, scene=None):
    return {"agent": "audio", "kind": kind, "severity": severity,
            "problem": problem, "evidence": evidence or {},
            "fix": fix, "scene": scene, "status": "aberto",
            "attempts": 0}


def _norm_word(word):
    w = unicodedata.normalize("NFKD", str(word).lower())
    w = "".join(c for c in w if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", w)


def _tokens(text):
    """Tokens comparáveis: hífen separa, dígito vira extenso e sigla
    fonética casa com a sigla ("49" == "forty-nine", "TNT" ==
    "tee en tee" == ouvido "T and T")."""
    raw = str(text or "").replace("-", " ").split()
    out = []
    for w in raw:
        t = _norm_word(w)
        if not t:
            continue
        if t.isdigit() and int(t) >= 10:
            spelled = voice._spell_number(int(t))
            if spelled:
                out.extend(spelled.replace("-", " ").split())
                continue
        if t == "tnt":
            out.extend(["tee", "en", "tee"])
            continue
        out.append(t)
    # ouvido "t and t" (pronúncia arrastada da sigla) == tee en tee
    merged, i = [], 0
    while i < len(out):
        if out[i:i + 3] == ["t", "and", "t"]:
            merged.extend(["tee", "en", "tee"])
            i += 3
        else:
            merged.append(out[i])
            i += 1
    return merged


# ------------------------------------------------------------- fala × roteiro
def check_speech(script_text, heard_words, opts=None, scene=None,
                 scene_boundaries=None, scene_seconds=None):
    """Transcrição × roteiro: ratio, palavras comidas/trocadas com
    timestamp, pausas longas entre palavras. heard_words =
    [(palavra, ini, fim)] do Whisper. Número por extenso e dígito são
    equivalentes ("49" == "forty-nine" via normalização do roteiro).

    Pausas (calibragem 17 dez 2026): gap que cruza uma virada de cena
    (``scene_boundaries`` em segundos, ou cenas uniformes de
    ``scene_seconds``) é respiro planejado — ok até
    ``scene_breath_max_s`` (2,0s), aviso médio até ``dead_silence_s``
    (2,8s) e silêncio morto (alto) acima. Pausa no meio da fala
    continua aviso acima de ``max_pause_s`` (1,25s nos timestamps do
    Whisper — pausa natural de frase de ~0,55s acústica lê 1,0-1,1s
    entre palavras; medido no vídeo do Sol) e alto acima de 2,8s.
    O Whisper também carimba o início da palavra seguinte até ~0,4s
    antes da virada quando o silêncio acústico cruza a cena, por
    isso a fronteira aceita tolerância de 0,45s no fim do gap.
    Sem fronteiras informadas, todo gap é tratado como meio de
    fala (conservador)."""
    opts = normalize_options(opts)
    script = _tokens(voice.normalize_text_for_tts(script_text))
    # Whisper às vezes separa "1,500" em "1" + ",500": funde dígitos
    raw_heard = list(heard_words or [])
    fused, i = [], 0
    while i < len(raw_heard):
        w, a, b = raw_heard[i]
        if (_norm_word(w).isdigit() and i + 1 < len(raw_heard)
                and _norm_word(raw_heard[i + 1][0]).isdigit()
                and len(_norm_word(raw_heard[i + 1][0])) == 3):
            fused.append((_norm_word(w) + _norm_word(raw_heard[i + 1][0]),
                          a, raw_heard[i + 1][2]))
            i += 2
        else:
            fused.append((w, a, b))
            i += 1
    heard = []
    for w, a, b in fused:
        for t in _tokens(w):
            heard.append((t, float(a), float(b)))
    # "t and t" ouvido em 3 palavras == tee en tee
    merged, i = [], 0
    while i < len(heard):
        if [h[0] for h in heard[i:i + 3]] == ["t", "and", "t"]:
            a, b = heard[i][1], heard[i + 2][2]
            merged.extend([("tee", a, b), ("en", a, b), ("tee", a, b)])
            i += 3
        else:
            merged.append(heard[i])
            i += 1
    heard = merged
    if not script:
        return {"ratio": 1.0, "issues": [], "missing": [], "pauses": [],
                "breaths": []}
    if not heard:
        return {"ratio": 0.0, "missing": script, "pauses": [],
                "breaths": [],
                "issues": [_issue(
                    "fala_nao_ouvida", "critico",
                    "transcrição vazia: narração inaudível ou ausente",
                    {"script_words": len(script)},
                    fix="regenerar_fala", scene=scene)]}
    matcher = SequenceMatcher(a=script, b=[h[0] for h in heard],
                              autojunk=False)
    matched, missing = 0, []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            matched += i2 - i1
        elif tag in ("delete", "replace"):
            for i in range(i1, i2):
                # timestamp aproximado: palavra ouvida anterior
                t = heard[min(j1, len(heard) - 1)][1] if heard else 0.0
                missing.append({"word": script[i], "at_s": round(t, 2),
                                "heard": [h[0] for h in heard[j1:j2]]})
    ratio = matched / len(script)
    boundaries = [float(b) for b in (scene_boundaries or [])]
    if not boundaries and scene_seconds:
        total = heard[-1][2] if heard else 0.0
        boundaries = [scene_seconds * k for k in
                      range(1, int(total // scene_seconds) + 1)]
    pauses, breaths = [], []
    for (w1, _a1, b1), (w2, a2, _b2) in zip(heard, heard[1:]):
        gap = a2 - b1
        if gap <= opts["max_pause_s"]:
            continue
        at_boundary = any(b1 < b <= a2 + 0.45
                          and b - b1 <= opts["scene_breath_max_s"] + 0.45
                          for b in boundaries)
        entry = {"after": w1, "before": w2, "gap_s": round(gap, 2),
                 "at_s": round(b1, 2), "at_scene_boundary": at_boundary}
        if at_boundary and gap <= opts["scene_breath_max_s"]:
            entry["kind"] = "respiro_cena"
            breaths.append(entry)  # planejado: registrado, não é falha
            continue
        if gap > opts["dead_silence_s"]:
            entry.update(kind="silencio_morto", severity="alto")
        elif at_boundary:
            entry.update(kind="respiro_longo", severity="medio")
        else:
            entry.update(kind="pausa_longa", severity="medio")
        pauses.append(entry)
    issues = []
    if ratio < opts["speech_min_ratio"]:
        issues.append(_issue(
            "fala_divergente", "critico",
            f"fala casou só {ratio:.0%} das palavras do roteiro "
            f"(mínimo {opts['speech_min_ratio']:.0%}); "
            f"comidas/trocadas: "
            + ", ".join(m["word"] for m in missing[:8]),
            {"ratio": round(ratio, 3), "missing": missing[:20]},
            fix="regenerar_fala", scene=scene))
    for p in pauses:
        where = ("na virada de cena" if p["at_scene_boundary"]
                 else "no meio da fala")
        issues.append(_issue(
            p["kind"], p["severity"],
            f"pausa de {p['gap_s']:.1f}s entre '{p['after']}' e "
            f"'{p['before']}' em {p['at_s']:.1f}s {where}"
            + (" — silêncio morto" if p["kind"] == "silencio_morto"
               else " — respiro longo demais"
               if p["kind"] == "respiro_longo" else " — fala picotada"),
            p, fix="encurtar_pausas", scene=scene))
    return {"ratio": round(ratio, 3), "issues": issues,
            "missing": missing, "pauses": pauses, "breaths": breaths}


def check_narration_audio(data, sr, opts=None, scene=None):
    """Artefatos/ruído da narração: piso, SNR, silêncio demais,
    cliques de emenda (salto amostra-a-amostra anômalo)."""
    opts = normalize_options(opts)
    x = np.asarray(data, dtype=np.float32)
    mono = x.mean(axis=1) if x.ndim > 1 else x
    m = voice.measure(mono, sr)
    issues = []
    if m["noise_floor_db"] > opts["noise_floor_max_db"]:
        issues.append(_issue(
            "voz_ruidosa", "alto",
            f"piso de ruído {m['noise_floor_db']:.1f} dB acima do teto "
            f"{opts['noise_floor_max_db']:.0f} dB", m, scene=scene))
    if m["snr_db"] < opts["snr_min_db"]:
        issues.append(_issue(
            "voz_snr_baixo", "alto",
            f"SNR da narração {m['snr_db']:.1f} dB abaixo do mínimo "
            f"{opts['snr_min_db']:.0f} dB", m, scene=scene))
    gaps = _vh._silence_gaps(mono, sr, min_gap_s=0.10)
    silence_s = sum(b - a for a, b in gaps) / sr
    if m["duration_s"] > 2 and silence_s / m["duration_s"] > 0.45:
        issues.append(_issue(
            "silencio_demais", "medio",
            f"{silence_s / m['duration_s']:.0%} da narração é silêncio "
            "— fala picotada ou pausas inseridas demais",
            {"silence_s": round(silence_s, 2), **m},
            fix="encurtar_pausas", scene=scene))
    if len(mono) > sr:
        d = np.abs(np.diff(mono))
        # clique = salto isolado muito acima do conteúdo vizinho
        win = int(sr * 0.05)
        n = len(d) // win
        local = np.percentile(d[:n * win].reshape(n, win), 99, axis=1)
        clicks = int(np.sum(local > 0.85))
        if clicks:
            issues.append(_issue(
                "clique_emenda", "medio",
                f"{clicks} janela(s) com salto de amplitude de clique "
                "de emenda na narração", {"windows": clicks},
                scene=scene))
    return {"measure": m, "issues": issues}


# ------------------------------------------------------------- melodia/mix
def measure_under_voice(voice_data, music_ducked_data, sr):
    """RMS da voz ativa × RMS da melodia já duckada nas mesmas janelas
    de fala (50 ms, limiar -38 dB). É a medição justa da mixagem: o
    ganho de loudness final vale p/ voz e música igualmente e não muda
    o gap. ``music_ducked_data`` = cama normalizada × ganho de ducking
    (orchestra._normalize_bed + ducking_gain), como entra na mix."""
    v = np.asarray(voice_data, dtype=np.float32)
    m = np.asarray(music_ducked_data, dtype=np.float32)
    n = min(len(v), len(m))
    v, m = v[:n], m[:n]
    if v.ndim == 1:
        v = v.reshape(-1, 1)
    if m.ndim == 1:
        m = m.reshape(-1, 1)
    win = max(1, int(sr * 0.05))
    n_win = n // win
    if n_win == 0:
        return {"voice_active_rms_db": None,
                "music_under_voice_rms_db": None, "gap_db": None}
    vw = v[:n_win * win].reshape(n_win, win, v.shape[1])
    mw = m[:n_win * win].reshape(n_win, win, m.shape[1])
    wr = np.sqrt(np.mean(vw ** 2, axis=(1, 2)))
    active = wr > 10 ** (-38.0 / 20.0)
    if not active.any():
        return {"voice_active_rms_db": None,
                "music_under_voice_rms_db": None, "gap_db": None}

    def rms_db(x):
        return round(float(20 * np.log10(
            np.sqrt(np.mean(x ** 2)) + 1e-9)), 1)

    va, mu = rms_db(vw[active]), rms_db(mw[active])
    return {"voice_active_rms_db": va,
            "music_under_voice_rms_db": mu,
            "gap_db": round(va - mu, 1),
            "speech_fraction": round(float(active.mean()), 3)}


def check_music(scene_mood=None, music_mood=None, music_rms_db=None,
                voice_rms_db=None, ducking=True, opts=None, scene=None,
                music_under_voice_rms_db=None, voice_active_rms_db=None,
                ducking_gain_db=None, bed_rms_db=None):
    """Melodia julgada PÓS-ducking (calibragem 17 dez 2026).

    O RMS bruto da cama (music.wav contínuo) comparado ao RMS da voz
    com silêncios condenava mixagem correta: na mix a cama é
    normalizada (BED_RMS_DB) e duckada sob a fala. Ordem de evidência:
    1. medição pós-ducking (music_under_voice_rms_db ×
       voice_active_rms_db, ver measure_under_voice);
    2. ganho conhecido: (bed_rms_db ou music_rms_db) + ducking_gain_db
       (ex.: cama -18 + base/duck -15 = -33 sob a fala);
    3. sem ducking: RMS bruto é o nível real na mix, julgado direto.
    Com ducking declarado mas sem medição/ganho, não inventa veredito:
    aviso médio pedindo a medição pós-ducking. Gap < 3 dB cobre a voz
    (alto); gap > 12 dB é inaudível (crítico) — os dois lados pegam."""
    opts = normalize_options(opts)
    issues = []
    sm = voice.normalize_mood(scene_mood) if scene_mood else None
    mm = voice.normalize_mood(music_mood) if music_mood else None
    if sm in DARK_MOODS and mm in CHEERFUL_MOODS:
        issues.append(_issue(
            "musica_clima_errado", "critico",
            f"música animada ({mm}) em cena de clima {sm} — regra do "
            "canal: nunca animada em terror/suspense/mistério",
            {"scene_mood": sm, "music_mood": mm},
            fix="trocar_clima_musica", scene=scene))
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
    elif not ducking and music_rms_db is not None:
        music_level, basis = music_rms_db, "bruto_sem_ducking"
    if voice_level is not None and music_level is not None:
        gap = voice_level - music_level
        evidence = {"gap_db": round(gap, 1), "basis": basis,
                    "music_level_db": round(music_level, 1),
                    "voice_level_db": round(voice_level, 1)}
        if gap > opts["music_voice_gap_max_db"]:
            issues.append(_issue(
                "melodia_inaudivel", "critico",
                f"melodia {gap:.0f} dB abaixo da voz sob a fala "
                f"({basis}) — inaudível",
                evidence, fix="subir_melodia", scene=scene))
        elif gap < opts["music_cover_gap_min_db"]:
            issues.append(_issue(
                "melodia_cobre_voz", "alto",
                f"melodia só {gap:.0f} dB abaixo da voz sob a fala "
                f"({basis}) — cobre a fala",
                evidence, fix="baixar_melodia", scene=scene))
    elif ducking and music_rms_db is not None and voice_rms_db is not None:
        issues.append(_issue(
            "melodia_nao_medida_pos_ducking", "medio",
            "melodia com ducking julgada só pelo RMS bruto "
            f"({music_rms_db:.0f} dB × voz {voice_rms_db:.0f} dB): "
            "medir pós-ducking sob a fala antes de condenar/absolver",
            {"music_rms_db": music_rms_db, "voice_rms_db": voice_rms_db},
            fix="medir_pos_ducking", scene=scene))
    if not ducking:
        issues.append(_issue(
            "sem_ducking", "medio",
            "melodia sem ducking sob a narração — voz perde inteligibilidade",
            {}, fix="ativar_ducking", scene=scene))
    return issues


def check_mix(lufs=None, true_peak_db=None, opts=None):
    opts = normalize_options(opts)
    issues = []
    if lufs is not None and not (opts["lufs_min"] <= lufs <= opts["lufs_max"]):
        issues.append(_issue(
            "loudness_fora_da_faixa", "alto",
            f"mix final {lufs:.1f} LUFS fora de "
            f"{opts['lufs_min']:.0f}..{opts['lufs_max']:.0f}",
            {"lufs": lufs}, fix="normalizar_loudness"))
    if true_peak_db is not None and true_peak_db > opts["true_peak_max_db"]:
        issues.append(_issue(
            "true_peak_alto", "alto",
            f"true peak {true_peak_db:.1f} dBTP acima de "
            f"{opts['true_peak_max_db']:.0f} — risco de distorção no upload",
            {"true_peak_db": true_peak_db}, fix="normalizar_loudness"))
    return issues


def check_scene_transitions(scene_levels_db, opts=None):
    """Corte brusco de nível entre cenas vizinhas."""
    opts = normalize_options(opts)
    issues = []
    levels = [float(v) for v in (scene_levels_db or [])]
    for i, (a, b) in enumerate(zip(levels, levels[1:])):
        if abs(b - a) > opts["scene_level_jump_max_db"]:
            issues.append(_issue(
                "corte_brusco_audio", "medio",
                f"nível salta {abs(b - a):.0f} dB da cena {i + 1} para "
                f"a {i + 2} — transição de áudio brusca",
                {"from_db": a, "to_db": b}, scene=i + 1))
    return issues


# ------------------------------------------------------------- orquestração
def orchestrate(scenes):
    """Plano de áudio por cena a partir do visual: evento na tela ->
    resposta da música/pausa. Sinaliza divergência áudio×imagem
    (clima da música contra clima da cena). Não renderiza: devolve o
    plano que pipeline/orquestra executam e o supervisor fiscaliza."""
    plan, issues = [], []
    for i, scene in enumerate(scenes or []):
        mood = voice.normalize_mood(scene.get("music_mood")
                                    or scene.get("mood"))
        event = (scene.get("visual_event") or "").strip().lower()
        if not event:
            text = (scene.get("narration") or scene.get("dialogue")
                    or "").lower()
            if re.search(r"\b(chapter|cap[ií]tulo)\b", text):
                event = "capitulo"
            elif re.search(r"\d", text) and voice._emphasis(text) >= 0.5:
                event = "numero_forte"
            elif text.rstrip().endswith("?"):
                event = "pergunta"
        resp = VISUAL_EVENTS.get(event, {})
        intensity = {"terror_suspense": 0.35, "misterioso": 0.45,
                     "triste_emocional": 0.4, "calmo_natureza": 0.5,
                     "romantico": 0.5, "documentario_neutro": 0.6,
                     "epico_espacial": 0.75, "alegre": 0.8,
                     "acao": 0.9}[mood]
        if event in ("capitulo", "revelacao", "pattern_interrupt"):
            intensity = min(1.0, intensity + 0.15)
        plan.append({
            "scene": i, "mood": mood, "visual_event": event or None,
            "music_action": resp.get("music", "manter"),
            "music_intensity": round(intensity, 2),
            "pause_before_s": resp.get("pause_before_s", 0.0),
            "ducking": True,
            "sfx": ("impacto_suave" if event in
                    ("revelacao", "pattern_interrupt") else None),
        })
        issues.extend(check_music(
            scene_mood=scene.get("mood") or mood,
            music_mood=scene.get("music_mood") or mood, scene=i))
    return {"plan": plan, "issues": issues}


def transcribe_speech_file(path, language="en"):
    """Transcrição p/ checagem em blocos curtos: o Whisper no arquivo
    inteiro às vezes derruba um trecho inteiro da fala (visto no
    A/B/C: última frase sumia da transcrição com o áudio presente);
    blocos de ~15 s com overlap recuperam. Reusa o caption_sync
    (modelo local, cache por hash)."""
    from . import caption_sync
    return caption_sync.transcribe_words(path, language=language,
                                         chunk_seconds=15)


# ------------------------------------------------------------- agente
class AudioAgent:
    """Executa e corrige; o supervisor fiscaliza o relatório."""

    def __init__(self, options=None):
        self.opts = normalize_options(options)
        self.log = []

    def verify_speech(self, script_text, heard_words, scene=None,
                      regenerate=None, scene_boundaries=None,
                      scene_seconds=None):
        """Checagem de cada fala + correção segura com tentativas.

        regenerate(texto_normalizado, tentativa) -> heard_words novos
        (callback do pipeline que regera o TTS). Sem callback, escala.
        """
        result = check_speech(script_text, heard_words, self.opts, scene,
                              scene_boundaries=scene_boundaries,
                              scene_seconds=scene_seconds)
        attempts = 0
        while (result["ratio"] < self.opts["speech_min_ratio"]
               and regenerate is not None
               and attempts < self.opts["max_attempts"]):
            attempts += 1
            fixed_text = voice.normalize_text_for_tts(script_text)
            self.log.append({"scene": scene, "action": "regenerar_fala",
                             "attempt": attempts, "text": fixed_text})
            try:
                heard_words = regenerate(fixed_text, attempts)
            except Exception as exc:  # erro nunca silencioso
                self.log.append({"scene": scene, "action": "erro",
                                 "detail": str(exc)[:200]})
                break
            result = check_speech(script_text, heard_words,
                                  self.opts, scene,
                                  scene_boundaries=scene_boundaries,
                                  scene_seconds=scene_seconds)
        for issue in result["issues"]:
            issue["attempts"] = attempts
            if result["ratio"] >= self.opts["speech_min_ratio"]:
                issue["status"] = "corrigido"
        result["attempts"] = attempts
        result["escalate"] = bool(
            result["ratio"] < self.opts["speech_min_ratio"])
        return result

    def verify_production(self, scenes=None, speech=None, narration=None,
                          music=None, mix=None, scene_levels_db=None):
        """Relatório completo p/ supervisor: fala, narração, melodia,
        mix, transições e orquestração visual."""
        if not self.opts["enabled"]:
            return {"enabled": False, "issues": [], "plan": []}
        issues, details = [], {}
        if speech:
            r = self.verify_speech(
                speech.get("script", ""), speech.get("heard_words"),
                regenerate=speech.get("regenerate"),
                scene_boundaries=speech.get("scene_boundaries"),
                scene_seconds=speech.get("scene_seconds"))
            details["speech"] = {k: r[k] for k in
                                 ("ratio", "missing", "pauses", "breaths",
                                  "attempts", "escalate")}
            issues.extend(r["issues"])
        if narration:
            r = check_narration_audio(narration["data"], narration["sr"],
                                      self.opts)
            details["narration"] = r["measure"]
            issues.extend(r["issues"])
        if music:
            issues.extend(check_music(opts=self.opts, **music))
        if mix:
            issues.extend(check_mix(opts=self.opts, **mix))
        issues.extend(check_scene_transitions(scene_levels_db, self.opts))
        orch = orchestrate(scenes) if scenes else {"plan": [], "issues": []}
        issues.extend(orch["issues"])
        open_issues = [i for i in issues if i["status"] == "aberto"]
        return {"enabled": True, "issues": issues,
                "open_issues": open_issues, "plan": orch["plan"],
                "details": details, "log": self.log,
                "verdict": ("aprovado" if not open_issues else
                            "precisa_decisao" if any(
                                i["severity"] == "critico"
                                for i in open_issues)
                            else "aprovado_com_ressalvas")}


def capabilities():
    return {
        "module": "AGENTE DE ÁUDIO — verifica, orquestra e corrige o som",
        "responsibilities": [
            "narração: transcrição × roteiro, pronúncia, pausas, "
            "artefatos, ruído, loudness",
            "melodia: audível sob a voz, clima certo (nunca animada "
            "em terror/suspense), ducking, transições sem corte brusco",
            "mix final: LUFS, true peak, voz inteligível",
            "orquestração com o visual: capítulo/revelação/número "
            "forte/troca de era/pattern interrupt -> música e pausas",
            "fala correta garantida: checagem automática, correção "
            "segura com tentativas, escalação do resto",
        ],
        "supervisor": "o supervisor fiscaliza o relatório do agente "
                      "de áudio (check_speech/check_audio_agent)",
        "controls": "BEYOND_AUDIO_AGENT=0 desliga; bíblia audio_agent",
        "limits": [
            "transcrição do Whisper base pode errar a palavra: limiar "
            "tolerante + escalação, não bloqueio cego",
            "clima da melodia julgado por plano/metadados e energia, "
            "não por ouvido musical",
        ],
    }
