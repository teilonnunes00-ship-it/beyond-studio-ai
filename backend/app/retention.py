"""Agentes de retenção (pedido do Teilon, 15 dez 2026, após vidIQ).

O vidIQ apontou no vídeo Fermi (título 96, miniatura 75, conteúdo 85):
1. Gancho 0:00–0:30 lento/contemplativo — pede impacto sonoro +
   zoom mais rápido nos 10s iniciais;
2. Reengate/ritmo 10:00–11:30 — pausa explicativa antes do sinal
   Wow!, pede pergunta retórica/resumo antes do segmento forte;
3. Imagens de apoio 5:00–7:00 — gráficos estáticos sem movimento
   dinâmico nem pop-ups de texto.

Parte da crítica é genérica (o Fermi já tinha narração desde o início
e movimento em toda cena), mas estes agentes GARANTEM as qualidades de
forma mensurável ANTES do render, durante a criação:

- Agente de Gancho: narração sem silêncio inicial, impacto sonoro nos
  primeiros segundos, zoom/push rápido na 1ª cena, pergunta/título na
  tela e verificação de que a 1ª frase é gancho (pergunta/número/
  promessa). Roteiro fraco é SINALIZADO com sugestão — nunca
  reescrito sem aprovação.
- Agente de Ritmo/Reengate: pattern interrupt a cada ~45–90s
  (pergunta retórica em texto derivada do capítulo, destaque de
  número, mudança de escala/efeito/transição forte, respiro musical),
  com reengate explícito ANTES de segmento forte (capítulo novo,
  revelação). Nenhum trecho longo só expositivo sem reengate.
- Agente de Movimento/Texto: movimento dinâmico em toda cena
  (zoom/pan/push variados, nunca estático; cena de gráfico/mapa com
  movimento mais presente) e pop-ups de texto de destaque
  sincronizados (números, perguntas) longe da legenda.
- QC de retenção pré-render (estilo vidIQ, mas nosso): pontua
  gancho/ritmo/movimento/texto/efeitos a partir do PLANO, lista
  problemas com timestamp, aplica correções automáticas seguras e
  salva relatório junto à produção.

Sem UI/site (Teilon usa o estúdio só através do Sol), sem GPU.
Controles: env BEYOND_RETENTION=0 (e BEYOND_RETENTION_HOOK/RHYTHM/
MOVEMENT/QC=0), bible_json.retention por produção, cena com
retention_lock=True não é alterada. A nota é do plano, não promessa
de nota do vidIQ nem de retenção real (que depende do público).
"""
import json, math, os, re, unicodedata
from pathlib import Path

import numpy as np

from . import cinematic, effects

DEFAULT_OPTIONS = {
    "enabled": True,
    "hook": True,               # agente de gancho (0:00–0:30)
    "rhythm": True,             # agente de ritmo/reengate
    "movement_text": True,      # agente de movimento/texto
    "qc": True,                 # QC de retenção pré-render + relatório
    "hook_seconds": 30.0,
    "max_gap_seconds": 90.0,    # teto sem pattern interrupt
    "target_gap_seconds": 60.0,  # alvo ao inserir reengate
    "impact_gain_db": -18.0,    # impacto do gancho (sob a narração)
    "sting_gain_db": -24.0,     # sting discreto do reengate
    "question_popups": True,
    "learned_rules": None,      # regras de curvas reais (learning)
    "learned_rules_path": "",   # ou caminho p/ rules.json
    "retention_briefing": None,  # briefing últimos 10 (dict/False)
}

_ENV_FLAGS = {
    "enabled": "BEYOND_RETENTION",
    "hook": "BEYOND_RETENTION_HOOK",
    "rhythm": "BEYOND_RETENTION_RHYTHM",
    "movement_text": "BEYOND_RETENTION_MOVEMENT",
    "qc": "BEYOND_RETENTION_QC",
}

STRONG_TRANSITIONS = ("push_through", "zoom_punch", "whip_pan",
                      "zoom_blur", "flash_white")
WEAK_TRANSITIONS = ("none", "cut", "dissolve", "focus_blur", "wipe",
                    "fade_black")
GRAPHIC_WORDS = ("grafico", "gráfico", "chart", "graph", "mapa",
                 "map", "diagrama", "diagram", "tabela", "table",
                 "curva", "curve", "dados", "data", "estatistica",
                 "statistics", "equacao", "equation", "formula")
REVELATION_WORDS = ("wow", "sinal", "signal", "revela", "reveal",
                    "segredo", "secret", "verdade", "truth",
                    "descoberta", "discovery", "finalmente",
                    "finally", "misterio", "mystery", "nunca",
                    "never", "impossivel", "impossible")
PROMISE_WORDS = ("voce", "you", "ninguem", "nobody", "no one",
                 "segredo", "secret", "descubra", "discover",
                 "imagine", "e se", "what if", "por que", "why",
                 "como", "how", "nunca", "never", "primeiro",
                 "first", "maior", "biggest", "sozinho", "alone")


def normalize_options(raw=None):
    """Opções efetivas: padrão -> env (0 desliga) -> produção (raw)."""
    opts = dict(DEFAULT_OPTIONS)
    for key, env in _ENV_FLAGS.items():
        if os.getenv(env) == "0":
            opts[key] = False
    if os.getenv("BEYOND_RETENTION_MAX_GAP"):
        try:
            opts["max_gap_seconds"] = float(
                os.environ["BEYOND_RETENTION_MAX_GAP"])
        except ValueError:
            pass
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in opts:
                opts[key] = value
    if not opts["enabled"]:
        for key in ("hook", "rhythm", "movement_text", "qc"):
            opts[key] = False
    return opts


def _norm(text):
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _text(scene):
    return str(scene.get("narration") or scene.get("dialogue") or "")


def _scene_all(scene):
    return _norm(" ".join(str(scene.get(k) or "") for k in
                           ("title", "narration", "dialogue", "location",
                            "action", "sequence_name", "music_mood",
                            "prompt")))


def _starts(scenes):
    starts, t = [], 0.0
    for scene in scenes:
        starts.append(round(t, 3))
        t += float(scene.get("duration_seconds") or 0)
    return starts, round(t, 3)


def _fmt(seconds):
    seconds = max(0.0, float(seconds))
    return f"{int(seconds // 60):02d}:{int(seconds % 60):02d}"


def _is_english(scenes, title=""):
    text = _norm(title + " " + " ".join(_text(s) for s in scenes[:6]))
    return len(re.findall(
        r"\b(the|and|you|earth|universe|alone|why|what)\b", text)) >= 3


def _first_sentence(scenes):
    for scene in scenes:
        text = _text(scene).strip()
        if text:
            parts = re.split(r"(?<=[.!?])\s+", text)
            return parts[0].strip()
    return ""


def _topic(scene, title=""):
    raw = (scene.get("sequence_name") or scene.get("title") or
           title or "").strip()
    raw = re.sub(r"^(cap[ií]tulo|cap|chapter|parte|part)\.?\s*\d+\s*[:\-–]?\s*",
                 "", raw, flags=re.I)
    return raw.strip(" .:-–")[:60]


def _question_for(scene, title, english, seed=0):
    """Pergunta retórica derivada do capítulo/cena (texto na tela)."""
    topic = _topic(scene, title)
    if topic.endswith("?"):
        return topic
    if english:
        templates = [
            "But what happens next?",
            f"So what does {topic} really mean?" if topic else
            "So what does it really mean?",
            "But could you actually survive it?",
            f"Could {topic} change everything?" if topic else
            "Could this change everything?",
        ]
    else:
        templates = [
            "Mas o que acontece depois?",
            f"Então o que {topic} realmente significa?" if topic else
            "Então o que isso realmente significa?",
            "Mas você sobreviveria a isso?",
            f"Será que {topic} muda tudo?" if topic else
            "Será que isso muda tudo?",
        ]
    return templates[seed % len(templates)]


# ---------------------------------------------------------- agente gancho
def analyze_hook(scenes, title="", options=None):
    """Diagnóstico do gancho 0:00–0:30 (sem alterar nada).

    Sinais medidos: narração já na 1ª cena, 1ª frase com pergunta/
    número/promessa, palavras narradas na janela do gancho."""
    opts = normalize_options(options)
    window = float(opts["hook_seconds"])
    starts, _total = _starts(scenes)
    first = _first_sentence(scenes)
    first_norm = _norm(first)
    signals = {
        "question": "?" in first,
        "number": bool(re.search(r"\d", first)),
        "promise": any(w in first_norm for w in PROMISE_WORDS),
    }
    narration_first_scene = bool(scenes and _text(scenes[0]).strip())
    words_window = sum(
        len(_text(s).split()) for s, start in zip(scenes, starts)
        if start < window)
    return {
        "window_seconds": window,
        "first_sentence": first,
        "signals": signals,
        "hook_sentence": any(signals.values()),
        "narration_first_scene": narration_first_scene,
        "words_in_window": words_window,
    }


def _opening_text(scenes, title, english):
    if title and "?" in title:
        return title.strip()[:70]
    first = _first_sentence(scenes)
    if "?" in first:
        return first[:70]
    if title:
        return title.strip()[:70]
    return first[:70]


# ------------------------------------------------------- agente de ritmo
def _chapter_starts(scenes):
    """Índices onde o capítulo/sequência muda (segmento novo)."""
    out, prev = [], None
    for i, scene in enumerate(scenes):
        name = _norm(scene.get("sequence_name") or
                     scene.get("chapter") or "")
        if name and prev is not None and name != prev:
            out.append(i)
        if name:
            prev = name
    return out


def _is_strong_segment(scene):
    # só título/narração: nome do capítulo repetido em toda cena
    # (ex.: "The Mystery") não torna toda cena segmento forte
    text = _norm((scene.get("title") or "") + " " + _text(scene))
    return any(w in text for w in REVELATION_WORDS)


def _existing_interrupts(scenes, starts, fx_plan):
    """Pattern interrupts que o plano já tem (sem o agente)."""
    events = [{"at_seconds": 0.0, "scene_index": 0, "kind": "hook",
               "source": "abertura"}]
    chapters = set(_chapter_starts(scenes))
    for i, scene in enumerate(scenes):
        if i == 0:
            continue
        if i in chapters:
            events.append({"at_seconds": starts[i], "scene_index": i,
                           "kind": "chapter", "source": "capítulo novo"})
        elif scene.get("transition_in") in STRONG_TRANSITIONS:
            events.append({"at_seconds": starts[i], "scene_index": i,
                           "kind": "transition",
                           "source": f"transição {scene['transition_in']}"})
        elif "?" in _text(scene):
            events.append({"at_seconds": starts[i], "scene_index": i,
                           "kind": "question",
                           "source": "pergunta na narração"})
        elif cinematic.extract_highlights(scene):
            events.append({"at_seconds": starts[i], "scene_index": i,
                           "kind": "number",
                           "source": "número forte em destaque"})
        elif fx_plan and fx_plan[i]["preset"] in effects.HEAVY:
            events.append({"at_seconds": starts[i], "scene_index": i,
                           "kind": "effect",
                           "source": f"efeito {fx_plan[i]['preset']}"})
    return events


# ------------------------------------------------- agente movimento/texto
def _is_graphic(scene):
    text = _scene_all(scene)
    return any(re.search(rf"\b{re.escape(_norm(w))}\b", text)
               for w in GRAPHIC_WORDS)


# ------------------------------------------------------------------ plano
def plan_retention(scenes, options=None, title="", fx_plan=None):
    """Plano completo dos agentes + QC (não altera as cenas).

    Devolve hook, interrupts (existentes + inseridos), popups,
    audio_impacts, movimento por cena, correções seguras, problemas
    com timestamp e notas do QC. apply_retention grava nas cenas."""
    opts = normalize_options(options)
    starts, total = _starts(scenes)
    english = _is_english(scenes, title)
    if fx_plan is None:
        fx_plan = effects.plan_effects(scenes)
    plan = {
        "enabled": bool(opts["enabled"]), "options": opts,
        "total_seconds": total, "english": english,
        "hook": analyze_hook(scenes, title, opts),
        "interrupts": [], "inserted": [], "popups": [],
        "audio_impacts": [], "movement": [], "corrections": [],
        "issues": [], "qc": None, "learned_warnings": [],
    }
    if not scenes:
        plan["qc"] = _score(scenes, plan, fx_plan, opts)
        return plan

    # --- gancho: correções seguras + sinalização (sem reescrever) ---
    hook = plan["hook"]
    hook["opening_text"] = _opening_text(scenes, title, english)
    hook["impact_at"] = 0.1
    hook["narration_start"] = 0.0
    if opts["hook"]:
        if not hook["narration_first_scene"]:
            plan["issues"].append({
                "at_seconds": 0.0, "agent": "gancho", "severity": "alta",
                "fixed": False,
                "problem": "1ª cena sem narração (silêncio inicial)",
                "suggestion": "começar a narração na cena 1 ou "
                              "reordenar a abertura (precisa do ok)"})
        if not hook["hook_sentence"]:
            plan["issues"].append({
                "at_seconds": 0.0, "agent": "gancho", "severity": "media",
                "fixed": False,
                "problem": "1ª frase sem pergunta/número/promessa: "
                           f"\"{hook['first_sentence'][:80]}\"",
                "suggestion": "abrir com pergunta, número forte ou "
                              "promessa — sugestão apenas, roteiro "
                              "fornecido não é reescrito sem aprovação"})
        plan["corrections"].append(
            "gancho: impacto sonoro em 0:00, zoom/push rápido na 1ª "
            "cena (intensidade >= 1,35), pergunta/título na tela")
        plan["audio_impacts"].append(
            {"at_seconds": 0.1, "kind": "boom", "agent": "gancho"})
        if hook["opening_text"]:
            plan["popups"].append({
                "at_seconds": 0.3, "end_seconds": min(4.5, total),
                "scene_index": 0, "kind": "hook",
                "text": hook["opening_text"]})

    # --- ritmo/reengate: garante teto de gap + antes de segmento forte
    interrupts = _existing_interrupts(scenes, starts, fx_plan)
    if opts["rhythm"] and total > 45:
        max_gap = float(opts["max_gap_seconds"])
        target = float(opts["target_gap_seconds"])
        # reengate explícito antes de segmento forte sem interrupt perto
        chapters = set(_chapter_starts(scenes))
        for i, scene in enumerate(scenes):
            if i == 0 or starts[i] < 45:
                continue
            strong = i in chapters or _is_strong_segment(scene)
            if not strong:
                continue
            near = any(starts[i] - 25 <= e["at_seconds"] < starts[i]
                       for e in interrupts)
            if near:
                continue
            at = max(starts[i - 1] + 1.0, starts[i] - 4.0)
            question = _question_for(scene, title, english, seed=i)
            event = {"at_seconds": round(at, 3), "scene_index": i - 1,
                     "kind": "pre_reengagement", "source": "agente de "
                     "ritmo: pergunta antes do segmento forte",
                     "text": question, "before_scene": i}
            interrupts.append(event)
            plan["inserted"].append(event)
            plan["corrections"].append(
                f"reengate {_fmt(at)}: pergunta na tela antes do "
                f"segmento forte da cena {i + 1}")
        interrupts.sort(key=lambda e: e["at_seconds"])
        # teto de gap: insere interrupt na fronteira de cena mais
        # próxima do alvo dentro de cada trecho longo demais
        kinds = ("question", "scale", "number", "effect", "breath")
        guard = 0
        while guard < len(scenes) + 5:
            guard += 1
            points = [e["at_seconds"] for e in interrupts] + [total]
            gap = None
            for a, b in zip(points, points[1:]):
                if b - a > max_gap:
                    gap = (a, b)
                    break
            if not gap:
                break
            want = gap[0] + target
            candidates = [i for i, start in enumerate(starts)
                          if gap[0] + 20 < start < gap[1] - 5]
            if not candidates:
                plan["issues"].append({
                    "at_seconds": round(gap[0], 3), "agent": "ritmo",
                    "severity": "media", "fixed": False,
                    "problem": f"trecho de {gap[1] - gap[0]:.0f}s sem "
                               "pattern interrupt e sem fronteira de "
                               "cena p/ inserir",
                    "suggestion": "dividir a cena longa ou encurtar o "
                                  "trecho expositivo"})
                break
            idx = min(candidates, key=lambda i: abs(starts[i] - want))
            kind = kinds[len(plan["inserted"]) % len(kinds)]
            if kind == "number" and not \
                    cinematic.extract_highlights(scenes[idx]):
                kind = "question"  # sem número forte, pergunta reengata
            event = {"at_seconds": starts[idx], "scene_index": idx,
                     "kind": kind, "source": "agente de ritmo: teto de "
                     f"{max_gap:.0f}s sem reengate"}
            if kind == "question":
                event["text"] = _question_for(scenes[idx], title,
                                              english, seed=idx)
            interrupts.append(event)
            interrupts.sort(key=lambda e: e["at_seconds"])
            plan["inserted"].append(event)
            plan["corrections"].append(
                f"reengate {_fmt(starts[idx])}: pattern interrupt "
                f"({kind}) na cena {idx + 1}")
    plan["interrupts"] = sorted(interrupts,
                                key=lambda e: e["at_seconds"])

    # pop-ups das perguntas de reengate + sting discreto
    if opts["rhythm"] and opts["question_popups"]:
        for event in plan["inserted"]:
            if event.get("text"):
                at = event["at_seconds"]
                plan["popups"].append({
                    "at_seconds": at,
                    "end_seconds": min(total, at + 3.5),
                    "scene_index": event["scene_index"],
                    "kind": "question", "text": event["text"]})
                plan["audio_impacts"].append(
                    {"at_seconds": at, "kind": "sting",
                     "agent": "ritmo"})
    if opts["rhythm"]:
        for event in plan["inserted"]:
            if event["kind"] == "breath":
                plan["audio_impacts"].append(
                    {"at_seconds": event["at_seconds"], "kind": "sting",
                     "agent": "ritmo"})

    # --- movimento/texto: dinâmico sempre, gráfico mais presente ---
    prev_movement = None
    for i, scene in enumerate(scenes):
        movement = cinematic.movement_for_scene(scene, i)
        if movement == prev_movement:
            movement = cinematic.MOVEMENTS[
                (cinematic.MOVEMENTS.index(movement) + 3)
                % len(cinematic.MOVEMENTS)]
        prev_movement = movement
        intensity = float(scene.get("movement_intensity") or 1.0)
        graphic = _is_graphic(scene)
        floor = 0.8
        if graphic:
            floor = 1.25
        if i == 0 and opts["hook"]:
            movement, floor = "zoom_in", max(floor, 1.35)
        corrected = intensity < floor
        intensity = max(intensity, floor)
        if corrected and opts["movement_text"]:
            plan["corrections"].append(
                f"movimento {_fmt(starts[i])}: cena {i + 1}"
                f"{' (gráfico/mapa)' if graphic else ''} com "
                f"{movement} intensidade {intensity:.2f}")
        plan["movement"].append({
            "index": i, "movement": movement,
            "intensity": round(intensity, 2), "graphic": graphic,
            "corrected": bool(corrected and opts["movement_text"])})
        # pop-up de número forte (destaque sincronizado, longe da legenda)
        if opts["movement_text"]:
            for label in cinematic.extract_highlights(scene)[:1]:
                at = starts[i] + min(3.0, float(
                    scene.get("duration_seconds") or 0) * 0.3)
                plan["popups"].append({
                    "at_seconds": round(at, 3),
                    "end_seconds": round(min(total, at + 2.4), 3),
                    "scene_index": i, "kind": "number", "text": label})
    # espaçamento dos pop-ups: pergunta/gancho vencem número colado
    plan["popups"].sort(key=lambda p: p["at_seconds"])
    kept, last_at = [], -100.0
    for popup in plan["popups"]:
        if popup["kind"] == "number" and popup["at_seconds"] - last_at < 8:
            continue
        kept.append(popup)
        last_at = popup["at_seconds"]
    plan["popups"] = kept
    plan["audio_impacts"].sort(key=lambda e: e["at_seconds"])
    plan["qc"] = _score(scenes, plan, fx_plan, opts)
    plan["learned_warnings"] = _learned_warnings(plan, opts)
    plan["issues"].extend(plan["learned_warnings"])
    return plan


def _learned_warnings(plan, opts):
    """Avisos do loop de aprendizado (curvas reais anteriores).

    Só aviso no QC: nunca reescreve roteiro nem muda nota sozinho.
    Regras vêm de opts['learned_rules'] ou do rules.json salvo por
    retention_learning (data/retention-learning/rules.json)."""
    rules = opts.get("learned_rules")
    if rules is None:
        try:
            from . import retention_learning
            rules = retention_learning.load_rules(
                opts.get("learned_rules_path") or None)
        except Exception:
            rules = []
    warnings = []
    # briefing dos últimos 10 vídeos do formato (janela rolante)
    briefing = opts.get("retention_briefing")
    if briefing is None:
        try:
            from . import retention_briefing
            fmt = "short" if plan["total_seconds"] <= 180 else "long"
            briefing = retention_briefing.load_briefing(fmt)
        except Exception:
            briefing = None
    if briefing:
        metas = {m.get("type"): m for m in briefing.get("metas", [])}
        if "hook_first_sentence" in metas and \
                not plan["hook"]["hook_sentence"]:
            warnings.append({
                "at_seconds": 0.0, "agent": "briefing",
                "severity": "aviso", "fixed": False,
                "problem": "briefing dos últimos 10 cobra gancho "
                           "forte e a 1ª frase não tem pergunta/"
                           "número/promessa",
                "suggestion": metas["hook_first_sentence"]["text_pt"]})
        if "max_gap" in metas and plan["qc"] and \
                plan["qc"]["max_gap_seconds"] > \
                metas["max_gap"]["target_gap_seconds"]:
            warnings.append({
                "at_seconds": 0.0, "agent": "briefing",
                "severity": "aviso", "fixed": False,
                "problem": f"trecho sem reengate "
                           f"({plan['qc']['max_gap_seconds']:.0f}s) "
                           f"acima da meta do briefing "
                           f"({metas['max_gap']['target_gap_seconds']}s)",
                "suggestion": metas["max_gap"]["text_pt"]})
        if "reengage_before_drop" in metas:
            by = metas["reengage_before_drop"]["by_seconds"]
            first = min((e["at_seconds"] for e in plan["interrupts"]
                         if e["at_seconds"] > 0), default=None)
            if first is None or first > by:
                warnings.append({
                    "at_seconds": float(by), "agent": "briefing",
                    "severity": "aviso", "fixed": False,
                    "problem": "nenhum pattern interrupt antes do "
                               "ponto típico de queda dos últimos 10",
                    "suggestion":
                        metas["reengage_before_drop"]["text_pt"]})
        plan["briefing_coverage"] = briefing.get("coverage_pt")
    for rule in rules or []:
        kind = rule.get("type")
        if kind == "hook_drop" and not plan["hook"]["hook_sentence"]:
            warnings.append({
                "at_seconds": 0.0, "agent": "aprendizado",
                "severity": "aviso", "fixed": False,
                "problem": "curva real anterior perdeu muito no 1º "
                           "minuto e a 1ª frase deste plano não tem "
                           "pergunta/número/promessa",
                "suggestion": rule.get("action_pt", "reforçar gancho")})
        if kind in ("hook_drop", "chapter_drop"):
            target = float(rule.get("target_gap_seconds") or 60)
            if plan["qc"] and plan["qc"]["max_gap_seconds"] > target:
                warnings.append({
                    "at_seconds": 0.0, "agent": "aprendizado",
                    "severity": "aviso", "fixed": False,
                    "problem": f"maior trecho sem reengate "
                               f"({plan['qc']['max_gap_seconds']:.0f}s) "
                               f"acima do alvo aprendido "
                               f"({target:.0f}s) de curva real",
                    "suggestion": rule.get("action_pt",
                                           "reengate mais cedo")})
    return warnings


def _score(scenes, plan, fx_plan, opts):
    """QC de retenção do PLANO (0–100 por eixo, estilo vidIQ nosso)."""
    starts, total = _starts(scenes)
    hook = plan["hook"]
    hook_score = (
        (25 if hook["narration_first_scene"] else 0) +
        (25 if hook["hook_sentence"] else 0) +
        (20 if any(e["kind"] == "boom"
                   for e in plan["audio_impacts"]) else 0) +
        (15 if plan["movement"] and
         plan["movement"][0]["intensity"] >= 1.3 else 0) +
        (15 if hook.get("opening_text") else 0))
    points = [e["at_seconds"] for e in plan["interrupts"]] + [total]
    gaps = [b - a for a, b in zip(points, points[1:])] or [total]
    max_gap = max(gaps) if gaps else total
    rhythm_score = 100.0
    if max_gap > opts["max_gap_seconds"]:
        rhythm_score -= min(60, (max_gap - opts["max_gap_seconds"]) / 2)
    if total > 120:
        per10 = len(plan["interrupts"]) / (total / 600)
        if per10 < 5:
            rhythm_score -= 20
    movement = plan["movement"]
    dynamic = (sum(1 for m in movement if m["intensity"] >= 0.8)
               / max(len(movement), 1))
    variety = len({m["movement"] for m in movement})
    graphic = [m for m in movement if m["graphic"]]
    graphic_ok = (sum(1 for m in graphic if m["intensity"] >= 1.25)
                  / len(graphic)) if graphic else 1.0
    movement_score = (50 * dynamic +
                      25 * min(1.0, variety / 3) +
                      25 * graphic_ok)
    popups = plan["popups"]
    density_ok = 1.0
    if total > 120:
        per = total / max(len(popups), 1)
        density_ok = 1.0 if 30 <= per <= 150 else 0.5 if per <= 240 else 0.2
    spacing_ok = all(b["at_seconds"] - a["at_seconds"] >= 6
                     for a, b in zip(popups, popups[1:]))
    text_score = (50 * density_ok + (25 if spacing_ok else 10) +
                  (25 if any(p["kind"] in ("hook", "question")
                             for p in popups) else 0))
    presets = [f["preset"] for f in (fx_plan or [])]
    heavy_repeat = any(a == b and a in effects.HEAVY
                       for a, b in zip(presets, presets[1:]))
    effects_score = (50 * min(1.0, len(set(presets)) / 4) +
                     (0 if heavy_repeat else 50))
    scores = {
        "gancho": round(hook_score),
        "ritmo": round(max(0.0, rhythm_score)),
        "movimento": round(movement_score),
        "texto": round(text_score),
        "efeitos": round(effects_score),
    }
    overall = round(0.25 * scores["gancho"] + 0.25 * scores["ritmo"] +
                    0.20 * scores["movimento"] + 0.15 * scores["texto"] +
                    0.15 * scores["efeitos"])
    return {
        "scores": scores, "overall": overall,
        "max_gap_seconds": round(max_gap, 1),
        "interrupts": len(plan["interrupts"]),
        "inserted": len(plan["inserted"]),
        "popups": len(popups),
        "note": "nota do plano antes do render; não é nota do vidIQ "
                "nem promessa de retenção real",
    }


def apply_retention(scenes, options=None, title="", fx_plan=None):
    """Aplica as correções seguras do plano nas cenas (mutação).

    Movimento/intensidade, transição forte no reengate inserido
    (só substitui transição fraca), pop-up registrado na cena e
    resumo em scene['retention']. Cena com retention_lock=True e
    roteiro fornecido nunca são alterados."""
    opts = normalize_options(options)
    plan = plan_retention(scenes, opts, title=title, fx_plan=fx_plan)
    if not opts["enabled"]:
        return plan
    strong_cycle = ("zoom_punch", "whip_pan", "push_through",
                    "zoom_blur")
    for i, scene in enumerate(scenes):
        if scene.get("retention_lock"):
            continue
        move = plan["movement"][i]
        scene["movement"] = move["movement"]
        scene["movement_intensity"] = move["intensity"]
        scene["retention"] = {
            "movement": move["movement"],
            "movement_intensity": move["intensity"],
            "graphic": move["graphic"],
        }
    for n, event in enumerate(plan["inserted"]):
        idx = event["scene_index"]
        if idx >= len(scenes) or scenes[idx].get("retention_lock"):
            continue
        scene = scenes[idx]
        if event["kind"] == "pre_reengagement":
            idx = event.get("before_scene", idx)
            if idx >= len(scenes) or scenes[idx].get("retention_lock"):
                continue
            scene = scenes[idx]
        if event["kind"] in ("scale", "effect", "question", "number",
                             "pre_reengagement"):
            if scene.get("transition_in") in WEAK_TRANSITIONS or \
                    not scene.get("transition_in"):
                scene["transition_in"] = strong_cycle[n % len(strong_cycle)]
        if event["kind"] == "effect" and not scene.get("effect_preset"):
            scene["effect_preset"] = "glow"
            scene["effect_intensity"] = 0.5
        scene.setdefault("retention", {})["interrupt"] = event["kind"]
    for popup in plan["popups"]:
        idx = popup["scene_index"]
        if idx < len(scenes):
            scenes[idx].setdefault("retention", {})["popup"] = \
                popup["text"]
    return plan


# ------------------------------------------------------------- overlay ASS
OVERLAY_STYLES = [
    # nome, fonte, tamanho, cor, alinhamento, margemV (topo, longe da legenda)
    ("RetencaoGancho", "Montserrat", 40, "&H00FFFFFF", 8, 54),
    ("RetencaoPergunta", "Montserrat", 34, "&H003CD2FF", 8, 54),
]


def overlay_events(scenes, plan, play_w=1280, play_h=720):
    """Eventos ASS dos pop-ups (gancho/pergunta).

    Pop-up de número já é o DestaqueNumero do cinematic; aqui só
    gancho e pergunta de reengate, sem colidir com a legenda. Com
    placement (smart_placement.py) o pop-up vai p/ a coordenada que
    desviou do objeto principal; sem, topo-centro como antes."""
    events = []
    for popup in plan.get("popups", []):
        if popup["kind"] not in ("hook", "question"):
            continue
        style = "RetencaoGancho" if popup["kind"] == "hook" \
            else "RetencaoPergunta"
        pos = ""
        rect = (popup.get("placement") or {}).get("rect")
        if rect:
            # estilo tem alinhamento 8 (topo-centro): âncora no topo
            # central do retângulo escolhido
            pos = "\\pos(%d,%d)" % (
                int((rect[0] + rect[2] / 2) * play_w),
                int(rect[1] * play_h))
        events.append((
            popup["at_seconds"], popup["end_seconds"], style,
            "{" + pos + "\\fad(150,300)\\fscx70\\fscy70"
            "\\t(0,240,\\fscx100\\fscy100)}" +
            cinematic._escape(popup["text"])))
    return events, OVERLAY_STYLES


def overlay_style_lines(play_w):
    scale = play_w / 1280.0
    lines = []
    for name, font, size, color, align, margin_v in OVERLAY_STYLES:
        lines.append(
            f"Style: {name},{font},{max(18, int(size * scale))},{color},"
            f"&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,3,1,"
            f"{align},64,64,{int(margin_v * scale)},1")
    return lines


# ------------------------------------------------------------ som/impacto
def synth_impact(kind="boom", sr=44100, gain_db=-18.0):
    """Impacto procedural: boom grave (gancho) ou sting (reengate).

    Boom: senoide caindo 95->42 Hz + ruído curto, ~1,1s. Sting:
    dois tons curtos ascendentes, ~0,5s. Sempre sob a narração."""
    if kind == "sting":
        duration = 0.55
        t = np.arange(int(duration * sr)) / sr
        wave = (np.sin(2 * math.pi * 660 * t) *
                np.exp(-t * 9) * (t < 0.28) +
                np.sin(2 * math.pi * 990 * np.maximum(t - 0.14, 0)) *
                np.exp(-np.maximum(t - 0.14, 0) * 8) * (t >= 0.14))
    else:
        duration = 1.15
        t = np.arange(int(duration * sr)) / sr
        freq = 95 * np.exp(-t * 1.4) + 42
        phase = 2 * math.pi * np.cumsum(freq) / sr
        rng = np.random.default_rng(11)
        noise = np.convolve(rng.standard_normal(len(t)),
                            np.ones(48) / 48, mode="same")
        wave = (np.sin(phase) * np.exp(-t * 3.2) +
                noise * 1.6 * np.exp(-t * 22))
    peak = float(np.max(np.abs(wave))) or 1.0
    wave = wave * (10 ** (gain_db / 20.0)) / peak
    right = np.roll(wave, int(sr * 0.003)) * 0.92
    return np.stack([wave, right], axis=1).astype(np.float32)


def add_impacts(samples, events, sr=44100, options=None):
    """Soma impactos/stings nos tempos do plano (stereo float)."""
    opts = normalize_options(options)
    out = np.array(samples, dtype=np.float32, copy=True)
    if out.ndim == 1:
        out = np.stack([out, out], axis=1)
    for event in events or []:
        kind = event.get("kind", "boom")
        gain = opts["impact_gain_db"] if kind == "boom" \
            else opts["sting_gain_db"]
        impact = synth_impact(kind, sr=sr, gain_db=gain)
        start = int(max(0.0, float(event["at_seconds"])) * sr)
        end = min(len(out), start + len(impact))
        if end > start:
            out[start:end] += impact[:end - start]
    peak = float(np.max(np.abs(out))) or 1.0
    if peak > 0.98:
        out *= 0.98 / peak
    return out


# ---------------------------------------------------------------- relatório
def write_report(workdir, plan):
    """Salva retention-qc.json + .md junto à produção. Devolve caminhos."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    report = {
        "qc": plan["qc"], "hook": plan["hook"],
        "interrupts": plan["interrupts"], "inserted": plan["inserted"],
        "popups": plan["popups"], "corrections": plan["corrections"],
        "issues": plan["issues"],
        "movement": plan["movement"],
        "total_seconds": plan["total_seconds"],
    }
    json_path = workdir / "retention-qc.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False,
                                    indent=2), encoding="utf-8")
    qc = plan["qc"] or {}
    lines = [
        "# QC de retenção (pré-render)",
        "",
        f"Nota geral do plano: **{qc.get('overall')}** "
        f"({qc.get('note', '')})",
        "",
        "| eixo | nota |", "|---|---|",
    ]
    for axis, score in (qc.get("scores") or {}).items():
        lines.append(f"| {axis} | {score} |")
    lines += ["",
              f"Maior trecho sem pattern interrupt: "
              f"{qc.get('max_gap_seconds')}s · interrupts: "
              f"{qc.get('interrupts')} ({qc.get('inserted')} inseridos "
              f"pelo agente) · pop-ups: {qc.get('popups')}",
              "", "## Correções aplicadas", ""]
    lines += [f"- {c}" for c in plan["corrections"]] or ["- nenhuma"]
    lines += ["", "## Problemas (timestamp)", ""]
    if plan["issues"]:
        for issue in plan["issues"]:
            lines.append(
                f"- {_fmt(issue['at_seconds'])} [{issue['agent']}/"
                f"{issue['severity']}] {issue['problem']} → "
                f"{issue['suggestion']}")
    else:
        lines.append("- nenhum")
    md_path = workdir / "retention-qc.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


def capabilities():
    return {
        "module": "RETENTION (agentes de retenção pré-render)",
        "agents": {
            "gancho": "0:00–0:30: narração sem silêncio inicial, "
                      "impacto sonoro, zoom/push rápido na 1ª cena, "
                      "pergunta/título na tela, 1ª frase verificada "
                      "(pergunta/número/promessa); roteiro fraco é "
                      "sinalizado, nunca reescrito sem aprovação",
            "ritmo_reengate": "pattern interrupt a cada ~45–90s "
                              "(pergunta retórica do capítulo, número, "
                              "escala/efeito/transição forte, respiro) "
                              "e reengate antes de segmento forte",
            "movimento_texto": "movimento dinâmico em toda cena "
                               "(gráfico/mapa mais presente) e pop-ups "
                               "de destaque longe da legenda",
            "qc": "pontua gancho/ritmo/movimento/texto/efeitos do "
                  "plano, problemas com timestamp, correções seguras "
                  "antes do render, relatório retention-qc.json/.md",
        },
        "controls": "BEYOND_RETENTION=0 desliga tudo; "
                    "BEYOND_RETENTION_HOOK/RHYTHM/MOVEMENT/QC=0 por "
                    "agente; BEYOND_RETENTION_MAX_GAP=segundos; "
                    "bible_json.retention por produção; cena "
                    "retention_lock=True não é alterada",
        "limits": [
            "nota é do plano (gancho/ritmo/movimento/texto/efeitos "
            "mensuráveis), não é nota do vidIQ nem promessa de "
            "retenção real, que depende do público",
            "impacto/sting são síntese procedural sob a narração, "
            "não gravação nem trilha comercial",
            "pergunta de reengate é derivada do título do capítulo; "
            "roteiro fornecido nunca é reescrito sem aprovação",
            "sem interface visual: Sol ajusta por opções/cena/env",
        ],
    }
