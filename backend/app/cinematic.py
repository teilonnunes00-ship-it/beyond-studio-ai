"""Linguagem cinematográfica sem GPU (pedido do Teilon, 14 dez 2026).

Funções:
1. Ken Burns em TODAS as imagens: zoom lento in/out e panorâmicas
   suaves discretas — nenhuma imagem parada.
2. Transição principal "push-through": fim da cena com zoom rápido +
   leve desfoque; a próxima começa ampliada (e levemente desfocada) e
   se acomoda — sensação de voar em linha reta.
3. Outras transições: dissolução suave em cenas calmas, fade para
   preto entre capítulos, flash branco SÓ na supernova.
4. Contador "Light travel time from Earth" subindo a cada marco
   (Lua 1,3s, Sol 8min20s, centro da galáxia 26.000 anos...),
   configurável por cena/roteiro, sem cobrir a legenda.
5. Destaques tipográficos curtos nos números fortes (465 °C,
   "1 átomo por metro cúbico"...), sincronizados à narração pelo
   Agente de Sincronia (caption_sync) quando houver tempos reais.
6. UMA correção de cor consistente no vídeo todo + grão de filme leve
   + vinheta. Sem brilho/glow nem efeitos 3D (realismo).
7. Som: música ambiente sem batida (orquestra, modo ambiente), quase
   some na cena "pale blue dot" e whoosh discreto nas transições.
8. AGENTE/DIRETOR DE TRANSIÇÕES (adendo Teilon, 14 dez 2026): varia
   formato de transição/efeito por cena conforme clima/conteúdo/ritmo
   para o vídeo não ficar "na mesma tecla" — anti-monotonia (nunca a
   mesma transição muitas vezes seguidas), Ken Burns variando direção/
   intensidade, destaques/contador alternando sem poluir, respiros
   calmos entre momentos fortes e arco de energia. Decisão registrada
   por cena com motivo; configurável/desligável.

Tudo com padrão sensato e flags para desligar (opções por produção ou
env BEYOND_CINEMATIC_*=0). As transições são "assadas" nas pontas de
cada cena (zoom/desfoque/fade), preservando duração total e sincronia
de áudio/legenda na concatenação.
"""
import math, os, re, subprocess, unicodedata
from pathlib import Path

import numpy as np

from . import config, effects

SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (960, 960)}
FPS = 24
TRANSITION_SECONDS = 0.45

DEFAULT_OPTIONS = {
    "ken_burns": True,          # movimento em todas as imagens
    "transitions": True,        # push-through/dissolução/fade/flash
    "transition": "auto",       # auto|push_through|dissolve|fade_black|flash_white|cut|zoom_punch|whip_pan|focus_blur|none
    "transition_director": True,  # agente anti-monotonia de transições
    "max_same_transition": 2,   # nunca repetir a mesma mais que isso
    "counter": True,            # contador Light travel time (só com marcos)
    "counter_label": "Light travel time from Earth",
    "highlights": True,         # destaques nos números fortes
    "grade": True,              # correção de cor única + grão + vinheta
    "grain": 6,                 # força do grão (0 desliga)
    "vignette": True,
    "ambient_music": True,      # música ambiente sem batida
    "whoosh": True,             # whoosh a cada transição
    "whoosh_gain_db": -24.0,
    "pale_blue_duck_db": -24.0,  # música quase some no pale blue dot
}

_ENV_FLAGS = {
    "ken_burns": "BEYOND_KEN_BURNS",
    "transitions": "BEYOND_TRANSITIONS",
    "counter": "BEYOND_LIGHT_COUNTER",
    "highlights": "BEYOND_NUMBER_HIGHLIGHTS",
    "grade": "BEYOND_CINEMATIC_GRADE",
    "ambient_music": "BEYOND_AMBIENT_MUSIC",
    "whoosh": "BEYOND_WHOOSH",
    "transition_director": "BEYOND_TRANSITION_DIRECTOR",
}


def normalize_options(raw=None):
    """Opções efetivas: padrão -> env (0 desliga) -> produção (raw)."""
    opts = dict(DEFAULT_OPTIONS)
    for key, env in _ENV_FLAGS.items():
        if os.getenv(env) == "0":
            opts[key] = False
    if os.getenv("BEYOND_CINEMATIC") == "0":
        for key in _ENV_FLAGS:
            opts[key] = False
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in opts:
                opts[key] = value
    return opts


def _norm(text):
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _scene_text(scene):
    return _norm(" ".join(str(scene.get(k) or "") for k in
                           ("title", "narration", "dialogue", "location",
                            "action", "sequence_name", "music_mood")))


# ------------------------------------------------------------- Ken Burns
MOVEMENTS = ("zoom_in", "pan_right", "zoom_out", "pan_left",
             "zoom_in", "pan_up", "zoom_out", "pan_down")


def movement_for_scene(scene, idx=0):
    """Movimento da cena: explícito > palavras da câmera > rodízio.

    Nunca devolve "parado": imagem sem movimento não existe aqui."""
    explicit = _norm(scene.get("movement") or scene.get("camera_movement"))
    aliases = {"zoom in": "zoom_in", "zoom_in": "zoom_in",
               "aproxima": "zoom_in", "zoom out": "zoom_out",
               "zoom_out": "zoom_out", "afasta": "zoom_out",
               "pan right": "pan_right", "panoramica direita": "pan_right",
               "pan left": "pan_left", "panoramica esquerda": "pan_left",
               "pan up": "pan_up", "pan down": "pan_down"}
    for key, value in aliases.items():
        if key in explicit:
            return value
    camera = _norm(scene.get("camera"))
    for key, value in aliases.items():
        if key in camera:
            return value
    return MOVEMENTS[idx % len(MOVEMENTS)]


def _zoom_expr(movement, frames, head_push=False, tail_push=False,
               intensity=1.0, head_zoom=0.20, tail_zoom=0.38):
    """Expressão de zoom do zoompan (variável `on` = frame atual).

    Base discreta (1,00–1,12). Push-through: cabeça começa ampliada
    (1,20) e se acomoda em ~0,45s; cauda acelera o zoom nos últimos
    ~0,45s. Zoompan exige z>=1."""
    t = f"(on/{max(frames - 1, 1)})"
    amount = 0.12 * max(0.3, min(1.6, intensity))
    if movement == "zoom_in":
        base = f"(1.0+{amount:.3f}*{t})"
    elif movement == "zoom_out":
        base = f"({1.0 + amount:.3f}-{amount:.3f}*{t})"
    else:  # panorâmicas: zoom fixo com respiro p/ deslocar
        base = f"{1.0 + amount:.3f}"
    expr = base
    trans = max(4, int(TRANSITION_SECONDS * FPS))
    if head_push:
        expr = f"({expr}+{head_zoom:.3f}*max(0,1-on/{trans}))"
    if tail_push:
        start = max(0, frames - trans)
        expr = (f"({expr}+{tail_zoom:.3f}*pow(max(0,(on-{start})/{trans}),2))")
    return expr


def _pan_exprs(movement, frames, intensity=1.0):
    """x/y do zoompan: centro + deslocamento suave nas panorâmicas."""
    t = f"(on/{max(frames - 1, 1)}-0.5)"
    x = "iw/2-(iw/zoom/2)"
    y = "ih/2-(ih/zoom/2)"
    if movement == "pan_right":
        x = f"iw/2-(iw/zoom/2)+{t}*iw*{0.045 * max(0.3, min(1.6, intensity)):.4f}"
    elif movement == "pan_left":
        x = f"iw/2-(iw/zoom/2)-{t}*iw*{0.045 * max(0.3, min(1.6, intensity)):.4f}"
    elif movement == "pan_up":
        y = f"ih/2-(ih/zoom/2)-{t}*ih*{0.045 * max(0.3, min(1.6, intensity)):.4f}"
    elif movement == "pan_down":
        y = f"ih/2-(ih/zoom/2)+{t}*ih*{0.045 * max(0.3, min(1.6, intensity)):.4f}"
    return x, y


def ken_burns_filter(width, height, duration, movement="zoom_in",
                     head_push=False, tail_push=False, intensity=1.0,
                     head_zoom=0.20, tail_zoom=0.38):
    """Filtro zoompan (entrada já ampliada 2x p/ não serrilhar)."""
    frames = max(24, int(round(duration * FPS)))
    zoom = _zoom_expr(movement, frames, head_push, tail_push,
                      intensity=intensity, head_zoom=head_zoom,
                      tail_zoom=tail_zoom)
    x, y = _pan_exprs(movement, frames, intensity=intensity)
    return (f"zoompan=z='{zoom}':d={frames}:x='{x}':y='{y}'"
            f":s={width}x{height}:fps={FPS}")


def cover_scale_filter(width, height):
    """Escala cobrindo o quadro (crop central) a 2x p/ o zoompan."""
    return (f"scale={width * 2}:{height * 2}:"
            f"force_original_aspect_ratio=increase,"
            f"crop={width * 2}:{height * 2}")


# ------------------------------------------------------------ transições
CALM_WORDS = ("calmo", "calma", "sereno", "tranquilo", "silencio",
              "contempla", "pale blue dot", "ponto azul", "amanhecer",
              "entardecer", "calm", "quiet", "serene", "peaceful")
SUPERNOVA_WORDS = ("supernova", "supernovae")


def is_supernova(scene):
    return any(w in _scene_text(scene) for w in SUPERNOVA_WORDS)


def is_pale_blue_dot(scene):
    text = _scene_text(scene)
    return "pale blue dot" in text or "ponto azul" in text


TRANSITION_KINDS = ("push_through", "dissolve", "fade_black",
                    "flash_white", "cut", "zoom_punch", "whip_pan",
                    "focus_blur", "zoom_blur", "wipe", "none")
STRONG_KINDS = {"push_through", "zoom_punch", "whip_pan", "flash_white",
                "zoom_blur", "cut"}
BREATH_KINDS = ("dissolve", "focus_blur")
IMPACT_WORDS = ("impacto", "explosao", "colisao", "de repente", "choque",
                "impact", "explosion", "collision", "suddenly", "crash",
                "boom", "detona")
JOURNEY_WORDS = ("viagem", "voando", "atravessa", "atravessando", "rumo",
                 "journey", "flying", "through", "travel", "voyage",
                 "mergulha", "descendo", "subindo")
REVEAL_WORDS = ("revela", "descobre", "descoberta", "segredo", "reveal",
                "discover", "discovery", "secret", "finalmente")
ACTION_WORDS = ("corrida", "perseguicao", "batalha", "velocidade",
                "chase", "battle", "fast", "speed", "race")
MYSTERY_WORDS = ("misterio", "desconhecido", "estranho", "oculto",
                 "mystery", "unknown", "strange", "hidden", "sinal")


def _explicit_transition(scene):
    explicit = _norm(scene.get("transition_in") or scene.get("transition"))
    for name in TRANSITION_KINDS:
        if name in explicit or name.replace("_", " ") in explicit:
            return name
    aliases = {"corte seco": "cut", "corte": "cut", "zoom punch": "zoom_punch",
               "whip": "whip_pan", "foco": "focus_blur",
               "desfoque": "focus_blur", "dissolucao": "dissolve",
               "zoom blur": "zoom_blur", "wipe": "wipe",
               "varredura": "wipe"}
    for key, value in aliases.items():
        if key in explicit:
            return value
    return None


def _mandatory_transition(prev_scene, next_scene):
    """Transições que o diretor não pode trocar: explícita, supernova,
    capítulo. Devolve (kind, motivo) ou (None, '')."""
    explicit = _explicit_transition(next_scene)
    if explicit:
        return explicit, "transição explícita na cena"
    if is_supernova(next_scene) or is_supernova(prev_scene or {}):
        return "flash_white", "flash branco só na supernova"
    prev_seq = _norm((prev_scene or {}).get("sequence_name"))
    next_seq = _norm(next_scene.get("sequence_name"))
    if prev_seq and next_seq and prev_seq != next_seq:
        return "fade_black", "troca de capítulo/sequência"
    if next_scene.get("chapter_start") or next_scene.get("chapter"):
        return "fade_black", "início de capítulo"
    return None, ""


def _energy_for(index, total, scene):
    """Arco de energia: abre, cresce, clímax, respiro no fim."""
    pos = index / max(total - 1, 1) if total > 1 else 0.0
    arc = 0.45 + 0.55 * math.sin(math.pi * min(pos * 1.12, 1.0))
    mood_intensity = scene.get("music_intensity")
    if mood_intensity is not None:
        arc = 0.6 * arc + 0.4 * float(mood_intensity)
    return round(max(0.15, min(1.0, arc)), 2)


def _candidate_transition(scene, energy, index):
    """Escolha por conteúdo/clima/ritmo antes da regra anti-monotonia."""
    text = _scene_text(scene)
    mood = _norm(scene.get("music_mood"))
    if any(w in text for w in IMPACT_WORDS):
        return ("cut" if index % 2 else "zoom_punch"), "impacto no conteúdo"
    if any(w in text for w in CALM_WORDS) or is_pale_blue_dot(scene):
        return (("dissolve", "focus_blur")[index % 2],
                "cena calma/pale blue dot pede respiro")
    if any(w in text for w in ACTION_WORDS) or mood == "acao":
        return ("whip_pan" if index % 2 else "cut"), "ritmo de ação"
    if any(w in text for w in REVEAL_WORDS):
        return "zoom_punch", "revelação/descoberta"
    if any(w in text for w in MYSTERY_WORDS) or mood in (
            "misterioso", "terror_suspense"):
        return (("focus_blur", "dissolve", "push_through")[index % 3],
                "mistério: foco que se revela, variando")
    if any(w in text for w in JOURNEY_WORDS) or mood == "epico_espacial":
        return (("push_through", "focus_blur", "zoom_punch", "dissolve")
                [index % 4], "viagem em linha reta, variando o formato")
    if energy < 0.4:
        return "dissolve", "energia baixa do arco"
    if energy > 0.82:
        return (("zoom_punch", "push_through")[index % 2],
                "clímax do arco de energia")
    rotation = ("push_through", "focus_blur", "dissolve", "zoom_punch",
                "push_through", "whip_pan", "dissolve", "zoom_blur",
                "wipe", "focus_blur")
    return rotation[index % len(rotation)], "variação do diretor (anti-monotonia)"


def transition_between(prev_scene, next_scene, options=None):
    """Transição isolada (compatibilidade): obrigatória > conteúdo."""
    opts = normalize_options(options)
    if not opts["transitions"]:
        return "none"
    forced = opts.get("transition") or "auto"
    if forced != "auto":
        return forced
    kind, _ = _mandatory_transition(prev_scene, next_scene)
    if kind:
        return kind
    return _candidate_transition(next_scene, 0.6, 0)[0]


def plan_transitions(scenes, options=None):
    """AGENTE/DIRETOR DE TRANSIÇÕES: decisão por cena, com motivo.

    Anti-monotonia: nunca a mesma transição mais de
    ``max_same_transition`` vezes seguidas (exceto obrigatórias:
    explícita/supernova/capítulo), respiro calmo após 2 momentos
    fortes, Ken Burns variando direção/intensidade, overlay alternando
    (contador/destaque/respiro sem poluir) e arco de energia.
    """
    opts = normalize_options(options)
    total = len(scenes)
    decisions, history = [], []
    strong_streak = 0
    prev_movement = None
    milestones = {m["scene_index"] for m in detect_milestones(scenes)} \
        if opts.get("counter") else set()
    last_highlight = -10
    for i, scene in enumerate(scenes):
        energy = _energy_for(i, total, scene)
        # movimento: explícito vence; senão rodízio sem repetir direção
        movement = movement_for_scene(scene, i)
        if movement == prev_movement:
            movement = MOVEMENTS[(MOVEMENTS.index(movement) + 3)
                                 % len(MOVEMENTS)]
        prev_movement = movement
        intensity = round(0.65 + 0.6 * energy, 2)
        # overlay sem poluir: contador tem prioridade; destaque no
        # máximo em cenas alternadas; respiro não recebe destaque
        has_highlight = bool(extract_highlights(scene)) \
            if opts.get("highlights") else False
        if i in milestones:
            overlay = "counter"
        elif has_highlight and i - last_highlight >= 2:
            overlay = "highlight"
            last_highlight = i
        elif energy < 0.4:
            overlay = "breath"
        else:
            overlay = "none"
        if i == 0:
            decisions.append({
                "index": 0, "at_seconds": 0.0, "kind": "none",
                "reason": "abertura do vídeo", "energy": energy,
                "movement": movement, "movement_intensity": intensity,
                "effect": movement, "overlay": overlay, "whoosh": False})
            continue
        if not opts["transitions"]:
            kind, reason = "none", "transições desligadas"
        elif (opts.get("transition") or "auto") != "auto":
            kind, reason = opts["transition"], "transição forçada nas opções"
        else:
            kind, reason = _mandatory_transition(scenes[i - 1], scene)
            if not kind:
                kind, reason = _candidate_transition(scene, energy, i - 1)
                if opts.get("transition_director", True):
                    max_same = max(1, int(opts.get("max_same_transition") or 2))
                    if len(history) >= max_same and all(
                            h == kind for h in history[-max_same:]):
                        alt = next(k for k in
                                   ("focus_blur", "dissolve", "push_through",
                                    "zoom_punch", "whip_pan", "cut")
                                   if k != kind)
                        kind, reason = alt, (
                            f"anti-monotonia: {max_same}x seguidas na mesma "
                            "transição, diretor variou")
                    elif strong_streak >= 2 and kind in STRONG_KINDS:
                        kind = BREATH_KINDS[i % len(BREATH_KINDS)]
                        reason = "respiro calmo após momentos fortes"
        history.append(kind)
        strong_streak = strong_streak + 1 if kind in STRONG_KINDS else 0
        decisions.append({
            "index": i,
            "at_seconds": round(sum(float(s.get("duration_seconds") or 0)
                                    for s in scenes[:i]), 3),
            "kind": kind, "reason": reason, "energy": energy,
            "movement": movement, "movement_intensity": intensity,
            "effect": kind, "overlay": overlay,
            "whoosh": kind not in ("none", "cut", "dissolve")})
    return decisions


def apply_transition_director(scenes, options=None):
    """Grava as decisões nas cenas (movimento/transição/motivo/energia)
    para geração e montagem usarem o mesmo plano. Devolve o plano."""
    decisions = plan_transitions(scenes, options)
    for scene, decision in zip(scenes, decisions):
        scene["movement"] = decision["movement"]
        scene["movement_intensity"] = decision["movement_intensity"]
        scene["transition_energy"] = decision["energy"]
        scene["transition_reason"] = decision["reason"]
        scene["overlay_mode"] = decision["overlay"]
        if decision["index"] > 0:
            scene["transition_in"] = decision["kind"]
    return decisions


def transition_plan(scenes, options=None):
    """Transições entre cenas (índice >= 1) com motivo/energia/movimento."""
    return [d for d in plan_transitions(scenes, options) if d["index"] > 0]


def bake_transition_filter(kind_in, kind_out, duration):
    """Filtros de ponta (entrada/saída) assados no clipe da cena.

    Devolve (filtros_simples, precisa_blur_head, precisa_blur_tail).
    Dissolução/fade/flash usam fade; push-through/zoom-punch/whip-pan/
    focus-blur usam desfoque nas pontas (overlay borrado com alpha);
    corte seco não assa nada — é corte mesmo."""
    d = min(TRANSITION_SECONDS, max(0.15, duration / 3))
    filters = []
    blur_kinds = ("push_through", "zoom_punch", "whip_pan", "focus_blur",
                  "zoom_blur")
    blur_head = kind_in in blur_kinds
    blur_tail = kind_out in blur_kinds
    for kind, is_in in ((kind_in, True), (kind_out, False)):
        if kind in ("dissolve", "fade_black", "flash_white"):
            color = "white" if kind == "flash_white" else "black"
            if is_in:
                filters.append(f"fade=t=in:st=0:d={d}:color={color}")
            else:
                filters.append(
                    f"fade=t=out:st={max(0, duration - d):.3f}:d={d}:color={color}")
    return filters, blur_head, blur_tail


# ----------------------------------------------------------------- grade
def grade_filter(options=None):
    """UMA correção de cor p/ o vídeo todo + grão leve + vinheta.

    Realista: saturação/contraste discretos, sem glow/brilho 3D."""
    opts = normalize_options(options)
    if not opts["grade"]:
        return ""
    # curves no lugar de colorbalance: mesmo balanço, ~metade do
    # tempo da cadeia (medido 15 dez 2026, ver effects.balance_curves)
    parts = ["eq=saturation=1.12:contrast=1.05:brightness=0.01:gamma=1.02",
             effects.balance_curves(rs=0.02, bs=-0.02)]
    grain = int(opts.get("grain") or 0)
    if grain > 0:
        parts.append(f"noise=alls={min(grain, 20)}:allf=t+u")
    if opts.get("vignette"):
        parts.append("vignette=angle=PI/5")
    return ",".join(parts)


# ------------------------------------------------- contador (light time)
# Marcos conhecidos: (palavras-chave, segundos de viagem da luz, rótulo)
KNOWN_MILESTONES = [
    (("lua", "moon"), 1.3, "Moon"),
    (("sol", "sun"), 500.0, "Sun"),                     # 8min20s
    (("marte", "mars"), 750.0, "Mars"),                 # ~12,5 min (média)
    (("jupiter",), 2600.0, "Jupiter"),                  # ~43 min (média)
    (("proxima", "centauri"), 4.24 * 365.25 * 86400, "Proxima Centauri"),
    (("centro da galaxia", "galactic center", "sagitario a",
      "sagittarius a"), 26000 * 365.25 * 86400, "Galactic center"),
    (("andromeda",), 2.5e6 * 365.25 * 86400, "Andromeda"),
    (("pale blue dot", "ponto azul"), 6.06e9, "Pale Blue Dot"),  # ~6 bilhões km
]


def format_light_time(seconds):
    """Segundos -> texto curto EN (1.3 seconds / 8 min 20 s / 26,000 years)."""
    seconds = float(seconds)
    if seconds < 60:
        value = f"{seconds:.1f}".rstrip("0").rstrip(".")
        return f"{value} second" + ("s" if seconds != 1 else "")
    if seconds < 3600:
        minutes, rest = divmod(int(round(seconds)), 60)
        return f"{minutes} min {rest} s" if rest else f"{minutes} min"
    if seconds < 86400 * 2:
        hours = seconds / 3600
        return f"{hours:.1f} hours"
    years = seconds / (365.25 * 86400)
    if years < 1:
        return f"{seconds / 86400:.0f} days"
    if years < 1000:
        return f"{years:.2f}".rstrip("0").rstrip(".") + " years"
    if years < 1e6:
        return f"{years:,.0f} years"
    if years < 1e9:
        return f"{years / 1e6:.1f} million years"
    return f"{years / 1e9:.1f} billion years"


def detect_milestones(scenes):
    """Marcos por cena: explícito (scene['light_travel_seconds'] ou
    scene['milestone']) vence; senão detecta pelo texto da cena.
    Só marcos crescentes entram (o contador sempre sobe)."""
    milestones, last = [], -1.0
    t = 0.0
    for i, scene in enumerate(scenes):
        dur = float(scene.get("duration_seconds") or 0)
        explicit = scene.get("light_travel_seconds")
        milestone = scene.get("milestone") or {}
        seconds = explicit if explicit is not None else milestone.get("seconds")
        label = milestone.get("label") or scene.get("milestone_label") or ""
        if seconds is None:
            text = _scene_text(scene)
            for keywords, known_seconds, known_label in KNOWN_MILESTONES:
                if any(re.search(rf"\b{re.escape(k)}\b", text)
                       for k in keywords):
                    seconds, label = known_seconds, label or known_label
                    break
        if seconds is not None and float(seconds) > last:
            milestones.append({"scene_index": i, "at_seconds": round(t, 3),
                               "light_seconds": float(seconds),
                               "label": label,
                               "display": format_light_time(seconds)})
            last = float(seconds)
        t += dur
    return milestones


# ------------------------------------------------------- números fortes
_NUMBER_RE = re.compile(
    r"(?P<num>\d+(?:[.,]\d+)?)\s*"
    r"(?P<unit>°\s?C|°\s?F|%|bilh(?:ão|ões)|milh(?:ão|ões)|mil|"
    r"anos-luz|anos luz|light-years?|billions?|millions?|thousands?|km/h|km|metros?|átomos?|atomos?|"
    r"atoms?|anos?|years?|segundos?|seconds?|minutos?|minutes?|"
    r"graus?|degrees?|toneladas?|tons?|vezes|times)?"
    r"(?P<tail>\s+(?:por|per)\s+[\wÀ-ÿ]+(?:\s+[\wÀ-ÿ]+)?)?",
    re.IGNORECASE)
_STRONG_UNITS = ("°", "%", "bilh", "milh", "billion", "million",
                 "anos-luz", "anos luz",
                 "light-year", "km", "átomo", "atomo", "atom",
                 "graus", "degree", "tonelada", "vezes", "times")


def extract_highlights(scene):
    """Números fortes da narração (explícitos vencem).

    scene['highlights'] = ["465 °C", ...] ou detecta no texto: número
    com unidade forte ou >= 1000. Devolve textos curtos p/ a tela."""
    explicit = scene.get("highlights")
    if explicit:
        return [str(h).strip() for h in explicit if str(h).strip()][:3]
    text = str(scene.get("narration") or scene.get("dialogue") or "")
    found = []
    for match in _NUMBER_RE.finditer(text):
        unit = _norm(match.group("unit") or "")
        try:
            value = float(match.group("num").replace(".", "")
                          .replace(",", "."))
        except ValueError:
            continue
        strong = any(u in unit for u in _STRONG_UNITS) or value >= 1000
        if not strong:
            continue
        label = re.sub(r"\s+", " ", match.group(0)).strip()
        if label and label not in found:
            found.append(label)
    return found[:3]


def _highlight_time(label, scene, scene_start, synced_words=None):
    """Instante do destaque: palavra sincronizada ou proporcional."""
    numbers = re.findall(r"\d+(?:[.,]\d+)?", label)
    if synced_words and numbers:
        target = numbers[0].replace(",", ".")
        for word in synced_words:
            heard = re.sub(r"[^\d.]", "", str(word.get("word", ""))
                           .replace(",", "."))
            if heard and (heard == target or heard.startswith(target)):
                return float(word["start"])
    text = str(scene.get("narration") or "")
    pos = text.lower().find(numbers[0].lower()) if numbers else -1
    frac = (pos / max(len(text), 1)) if pos >= 0 else 0.3
    dur = float(scene.get("duration_seconds") or 3)
    return scene_start + min(max(frac, 0.05), 0.85) * dur


# ------------------------------------------------------------ ASS overlay
def _ass_ts(seconds):
    seconds = max(0.0, float(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _escape(text):
    return str(text).replace("\\", "").replace("{", "(").replace("}", ")")


OVERLAY_STYLES = [
    # nome, fonte, tamanho, cor, alinhamento, margemV
    ("Contador", "Montserrat", 30, "&H00FFFFFF", 7, 36),     # topo-esq.
    ("ContadorValor", "Montserrat", 44, "&H003CD2FF", 7, 70),
    ("DestaqueNumero", "Anton", 56, "&H00FFFFFF", 2, 340),  # acima legenda
]


def overlay_events(scenes, options=None, synced_timings=None,
                   total_seconds=None, placements=None,
                   play_w=1280, play_h=720):
    """Eventos ASS (contador + destaques) e estilos necessários.

    Contador no topo-esquerdo (legenda fica embaixo — não cobre);
    valor anima subindo (interpolação log) a cada marco e segura.
    Destaque entra com pop sincronizado à palavra do número."""
    opts = normalize_options(options)
    events = []
    total = total_seconds or sum(
        float(s.get("duration_seconds") or 0) for s in scenes)
    if opts["counter"]:
        milestones = detect_milestones(scenes)
        label = opts["counter_label"]
        for i, milestone in enumerate(milestones):
            start = milestone["at_seconds"]
            # Contador aparece só no marco (avanço no universo), no topo,
            # e some com fade — nunca fixo perto da legenda (Teilon 14 dez).
            end = min(total, start + 4.5)
            if end <= start:
                continue
            events.append((start, end, "Contador",
                           "{\\fad(350,700)\\pos(48,36)}"
                           + _escape(label)))
            prev = milestones[i - 1]["light_seconds"] if i else \
                max(0.1, milestone["light_seconds"] / 10)
            steps = 10
            anim = min(1.2, max(0.4, (end - start) * 0.4))
            for step in range(steps + 1):
                frac = step / steps
                value = math.exp(math.log(max(prev, 0.01)) +
                                 (math.log(milestone["light_seconds"]) -
                                  math.log(max(prev, 0.01))) * frac)
                seg_start = start + anim * frac
                seg_end = (start + anim * (step + 1) / steps
                           if step < steps else end)
                if seg_end <= seg_start:
                    continue
                events.append((seg_start, seg_end, "ContadorValor",
                               "{\\fad(350,700)\\pos(48,74)}" +
                               _escape(format_light_time(value))))
    if opts["highlights"]:
        # Diretor alterna contador/destaque/respiro sem poluir a tela:
        # destaque no máximo 1 por cena e nunca em cenas seguidas
        # (explícito na cena sempre vence).
        decisions = plan_transitions(scenes, opts) \
            if opts.get("transition_director", True) else []
        t = 0.0
        for i, scene in enumerate(scenes):
            dur = float(scene.get("duration_seconds") or 0)
            synced = (synced_timings or {}).get(i) \
                if isinstance(synced_timings, dict) else None
            labels = extract_highlights(scene)
            if decisions and not scene.get("highlights"):
                if decisions[i]["overlay"] != "highlight":
                    labels = []
                else:
                    labels = labels[:1]
            for label in labels:
                at = _highlight_time(label, scene, t, synced)
                end = min(t + dur, at + 2.2)
                if end - at < 0.5:
                    continue
                # placement (smart_placement.py): destaque desvia do
                # objeto principal; estilo é alinhamento 2 (base-
                # centro), âncora na base central do retângulo
                pos = ""
                rect = ((placements or {}).get(i) or {}).get("rect")
                if rect:
                    pos = "\\pos(%d,%d)" % (
                        int((rect[0] + rect[2] / 2) * play_w),
                        int((rect[1] + rect[3]) * play_h))
                events.append(
                    (at, end, "DestaqueNumero",
                     "{" + pos + "\\fad(120,250)\\fscx60\\fscy60"
                     "\\t(0,220,\\fscx100\\fscy100)}" + _escape(label)))
            t += dur
    return events, OVERLAY_STYLES


def overlay_style_lines(play_w):
    scale = play_w / 1280.0
    lines = []
    for name, font, size, color, align, margin_v in OVERLAY_STYLES:
        lines.append(
            f"Style: {name},{font},{max(18, int(size * scale))},{color},"
            f"&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,3,1,"
            f"{align},48,48,{int(margin_v * scale)},1")
    return lines


# ------------------------------------------------------------------ som
def synth_whoosh(duration=0.7, sr=44100, seed=7, gain_db=-24.0):
    """Whoosh discreto e integrado: ruído filtrado com varredura lenta,
    envelope bem suave e estéreo decorrelacionado — costura a transição
    sem chamar atenção nem competir com narração/música."""
    rng = np.random.default_rng(seed)
    n = int(duration * sr)
    noise = rng.standard_normal(n).astype(np.float32)
    # passa-baixa móvel com janela que abre e fecha (varredura)
    out = np.zeros(n, dtype=np.float32)
    t = np.arange(n) / sr
    envelope = np.sin(np.pi * np.clip(t / duration, 0, 1)) ** 2.2
    # suavização progressiva: integra e diferencia (aprox. band-pass)
    smooth = np.convolve(noise, np.ones(64) / 64, mode="same")
    sweep = 0.35 + 0.65 * np.sin(np.pi * np.clip(t / duration, 0, 1))
    out = (noise * (1 - sweep) + smooth * sweep * 2.2) * envelope
    peak = float(np.max(np.abs(out))) or 1.0
    out *= (10 ** (gain_db / 20.0)) / peak
    # canal direito levemente atrasado/filtrado: largura sem aspereza
    right = np.roll(np.convolve(out, np.ones(18) / 18, mode="same"),
                    int(sr * 0.004))
    return np.stack([out, right * 0.9], axis=1).astype(np.float32)


def add_whooshes(samples, times, sr=44100, gain_db=-24.0):
    """Soma whooshes (stereo float) nos tempos das transições."""
    out = np.array(samples, dtype=np.float32, copy=True)
    if out.ndim == 1:
        out = np.stack([out, out], axis=1)
    for i, at in enumerate(times):
        whoosh = synth_whoosh(sr=sr, seed=7 + i, gain_db=gain_db)
        start = int(max(0.0, at - 0.30) * sr)  # entra suave antes do corte
        end = min(len(out), start + len(whoosh))
        if end > start:
            out[start:end] += whoosh[:end - start]
    peak = float(np.max(np.abs(out))) or 1.0
    if peak > 0.98:
        out *= 0.98 / peak
    return out


def pale_blue_windows(scenes):
    """Janelas (início, fim) das cenas pale blue dot p/ duck especial."""
    windows, t = [], 0.0
    for scene in scenes:
        dur = float(scene.get("duration_seconds") or 0)
        if is_pale_blue_dot(scene):
            windows.append((t, t + dur))
        t += dur
    return windows


# ------------------------------------------------------------- renderização
def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"FFmpeg falhou: {r.stderr[-800:]}")
    return r


EFFECT_ZOOMS = {  # (zoom cabeça, zoom cauda) por transição
    "push_through": (0.20, 0.38), "zoom_punch": (0.34, 0.10),
    "whip_pan": (0.10, 0.16), "focus_blur": (0.0, 0.0),
    "zoom_blur": (0.30, 0.30),
}


def _effect_fragment(effect, width, height, duration):
    """Efeito da cena (effects.py): (preset, intensidade) | dict | str."""
    if not effect:
        return ""
    if isinstance(effect, dict):
        preset = effect.get("preset") or effect.get("effect_preset")
        intensity = effect.get("intensity", effect.get("effect_intensity", 0.5))
    elif isinstance(effect, (tuple, list)):
        preset = effect[0]
        intensity = effect[1] if len(effect) > 1 else 0.5
    else:
        preset, intensity = effect, 0.5
    return effects.effect_chain(preset, intensity, width, height, duration)


def _wipe_chain(kind_in, kind_out, duration, width, height):
    """Wipe assado: caixa preta que recua na entrada (revela da
    esquerda) e avança na saída. drawbox avalia x/w por frame;
    crop não avalia largura por frame (verificado no FFmpeg 8.1)."""
    d = min(TRANSITION_SECONDS, max(0.15, duration / 3))
    parts = []
    if kind_in == "wipe":
        parts.append(
            f"drawbox=x='iw*min(1,t/{d:.3f})':y=0:w=iw:h=ih"
            ":color=black:t=fill")
    if kind_out == "wipe":
        start = max(0.0, duration - d)
        parts.append(
            f"drawbox=x=0:y=0:w='iw*max(0,(t-{start:.3f})/{d:.3f})'"
            ":h=ih:color=black:t=fill")
    return ",".join(parts)


def image_scene_filtergraph(width, height, duration, movement,
                           kind_in="none", kind_out="none",
                           options=None, apply_grade=False,
                           movement_intensity=1.0, effect=None):
    """Filtergraph completo de uma cena de imagem (Ken Burns + pontas).

    Entrada [0:v] imagem em loop; saída [v]. Push-through ganha overlay
    borrado com alpha nas pontas; grade (se pedida) entra uma vez só —
    no pipeline ela é aplicada na montagem final, não por cena."""
    opts = normalize_options(options)
    frames = max(24, int(round(duration * FPS)))
    head = kind_in in EFFECT_ZOOMS
    tail = kind_out in EFFECT_ZOOMS
    base = cover_scale_filter(width, height)
    if opts["ken_burns"]:
        base += "," + ken_burns_filter(
            width, height, duration, movement, head_push=head,
            tail_push=tail, intensity=movement_intensity,
            head_zoom=EFFECT_ZOOMS.get(kind_in, (0.20, 0.38))[0],
            tail_zoom=EFFECT_ZOOMS.get(kind_out, (0.20, 0.38))[1])
    else:
        base += f",scale={width}:{height},fps={FPS}"
    fades, blur_head, blur_tail = bake_transition_filter(
        kind_in, kind_out, duration)
    fx = _effect_fragment(effect, width, height, duration)
    wipe = _wipe_chain(kind_in, kind_out, duration, width, height)
    if not (blur_head or blur_tail):
        parts = [base] + ([fx] if fx else []) + fades + ([wipe] if wipe else [])
        chain = ",".join(parts)
        if apply_grade and grade_filter(opts):
            chain += "," + grade_filter(opts)
        return f"[0:v]{chain},format=yuv420p[v]"
    d = min(TRANSITION_SECONDS, max(0.15, duration / 3))
    graph = [f"[0:v]split=2[base_in][blur_in]",
             f"[base_in]{base}[base]",
             f"[blur_in]{base},gblur=sigma={16 if "zoom_blur" in (kind_in, kind_out) else 10},format=yuva420p[blur0]"]
    alpha_fades = []
    if blur_head:
        alpha_fades.append(f"fade=t=out:st=0:d={d}:alpha=1")
    else:  # sem blur na cabeça: esconde até a cauda
        alpha_fades.append(
            f"fade=t=in:st={max(0, duration - d):.3f}:d=0.01:alpha=1")
        alpha_fades.append("fade=t=out:st=0:d=0.01:alpha=1")
    if blur_tail:
        alpha_fades.append(
            f"fade=t=in:st={max(0, duration - d):.3f}:d={d}:alpha=1")
    graph.append(f"[blur0]{','.join(alpha_fades)}[blur]")
    tail_chain = ",".join(([fx] if fx else []) + fades
                          + ([wipe] if wipe else [])
                          + ([grade_filter(opts)]
                             if apply_grade and grade_filter(opts) else []))
    graph.append(f"[base][blur]overlay=0:0"
                 + (f",{tail_chain}" if tail_chain else "")
                 + ",format=yuv420p[v]")
    return ";".join(graph)


def render_image_clip(image_path, out_path, duration, aspect="16:9",
                      movement="zoom_in", kind_in="none", kind_out="none",
                      options=None, apply_grade=False,
                      movement_intensity=1.0, effect=None):
    """Imagem -> clipe mudo com Ken Burns + transição assada."""
    width, height = SIZES.get(aspect, SIZES["16:9"])
    graph = image_scene_filtergraph(width, height, duration, movement,
                                    kind_in, kind_out, options,
                                    apply_grade=apply_grade,
                                    movement_intensity=movement_intensity,
                                    effect=effect)
    _run([config.FFMPEG, "-y", "-loop", "1", "-i", str(image_path),
          "-filter_complex", graph, "-map", "[v]", "-t", str(duration),
          "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
          "-crf", "20", "-an", str(out_path)])
    return Path(out_path)


def scene_clip_filter(duration, kind_in="none", kind_out="none",
                      options=None):
    """Filtros de ponta + grade p/ clipe já existente (pipeline).

    Push-through em vídeo pronto: zoom rápido nas pontas via
    scale/crop avaliado por frame + desfoque leve (gblur) só nas
    pontas através de overlay borrado — ver video_filtergraph."""
    opts = normalize_options(options)
    fades, blur_head, blur_tail = bake_transition_filter(
        kind_in, kind_out, duration)
    return fades, blur_head, blur_tail


def video_filtergraph(width, height, duration, kind_in="none",
                      kind_out="none", options=None, apply_grade=True,
                      effect=None, hook_zoom=0.0):
    """Filtergraph p/ clipe de vídeo: pontas push-through (zoom+blur),
    fades de transição e grade única. Entrada [0:v], saída [v].

    hook_zoom (agente de gancho, retention.py): zoom rápido extra na
    1ª cena — rampa de 1,0 até 1+hook_zoom nos primeiros ~10s."""
    opts = normalize_options(options)
    d = min(TRANSITION_SECONDS, max(0.15, duration / 3))
    # zoom avaliado por frame conforme o efeito do diretor
    head_zoom = EFFECT_ZOOMS.get(kind_in, (0.0, 0.0))[0]
    tail_zoom = EFFECT_ZOOMS.get(kind_out, (0.0, 0.0))[1]
    zoom = "1"
    if hook_zoom:
        ramp = min(10.0, max(1.0, duration))
        zoom = f"(1+{hook_zoom:.3f}*min(1,t/{ramp:.3f}))"
    if head_zoom:
        zoom = f"({zoom}+{head_zoom:.2f}*max(0,1-t/{d:.3f}))"
    if tail_zoom:
        zoom = (f"({zoom}+{tail_zoom:.2f}*"
                f"pow(max(0,(t-{duration - d:.3f})/{d:.3f}),2))")
    # whip pan discreto: deslocamento horizontal rápido nas pontas
    x_off = "0"
    if kind_in == "whip_pan":
        x_off = f"({width}*0.06*max(0,1-t/{d:.3f}))"
    if kind_out == "whip_pan":
        x_off = (f"({x_off}-{width}*0.06*"
                 f"pow(max(0,(t-{duration - d:.3f})/{d:.3f}),2))")
    base = (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},"
            f"scale=w='ceil({width}*{zoom}/2)*2':"
            f"h='ceil({height}*{zoom}/2)*2':eval=frame,"
            f"crop={width}:{height}:x='(in_w-out_w)/2+{x_off}':"
            f"y='(in_h-out_h)/2',fps={FPS}")
    fades, blur_head, blur_tail = bake_transition_filter(
        kind_in, kind_out, duration)
    grade = grade_filter(opts) if apply_grade else ""
    fx = _effect_fragment(effect, width, height, duration)
    wipe = _wipe_chain(kind_in, kind_out, duration, width, height)
    if not (blur_head or blur_tail):
        chain = ",".join([base] + ([fx] if fx else []) + fades
                         + ([wipe] if wipe else [])
                         + ([grade] if grade else []))
        return f"[0:v]{chain},format=yuv420p[v]"
    alpha_fades = []
    if blur_head:
        alpha_fades.append(f"fade=t=out:st=0:d={d}:alpha=1")
    else:
        alpha_fades.append(
            f"fade=t=in:st={max(0, duration - d):.3f}:d=0.01:alpha=1")
        alpha_fades.append("fade=t=out:st=0:d=0.01:alpha=1")
    if blur_tail:
        alpha_fades.append(
            f"fade=t=in:st={max(0, duration - d):.3f}:d={d}:alpha=1")
    tail_chain = ",".join(([fx] if fx else []) + fades
                          + ([wipe] if wipe else [])
                          + ([grade] if grade else []))
    sigma = 16 if "zoom_blur" in (kind_in, kind_out) else 10
    return ";".join([
        "[0:v]split=2[base_in][blur_in]",
        f"[base_in]{base}[base]",
        f"[blur_in]{base},gblur=sigma={sigma},format=yuva420p,"
        f"{','.join(alpha_fades)}[blur]",
        f"[base][blur]overlay=0:0"
        + (f",{tail_chain}" if tail_chain else "")
        + ",format=yuv420p[v]",
    ])


def capabilities():
    return {
        "module": "CINEMATIC (linguagem sem GPU)",
        "features": [
            "Ken Burns em todas as imagens (zoom in/out, panorâmicas)",
            "agente/diretor de transições anti-monotonia: push-through, "
            "dissolução, fade preto, flash só supernova, corte seco, "
            "zoom punch, whip pan discreto e desfoque de foco por "
            "clima/conteúdo/ritmo, com motivo registrado por cena",
            "Ken Burns variando direção/intensidade; respiros calmos "
            "entre momentos fortes; arco de energia do vídeo",
            "contador Light travel time from Earth por marcos",
            "destaques tipográficos nos números fortes (sincronizados)",
            "correção de cor única + grão leve + vinheta (sem glow/3D)",
            "música ambiente sem batida, duck especial pale blue dot, "
            "whoosh sintetizado nas transições",
        ],
        "defaults": DEFAULT_OPTIONS,
        "env_off": "BEYOND_CINEMATIC=0 desliga tudo; flags individuais "
                   "BEYOND_KEN_BURNS/BEYOND_TRANSITIONS/"
                   "BEYOND_LIGHT_COUNTER/BEYOND_NUMBER_HIGHLIGHTS/"
                   "BEYOND_CINEMATIC_GRADE/BEYOND_AMBIENT_MUSIC/"
                   "BEYOND_WHOOSH/BEYOND_TRANSITION_DIRECTOR=0",
        "limits": [
            "transições assadas nas pontas (preserva duração/sincronia); "
            "dissolução é fade cruzado das pontas, não xfade com overlap",
            "contador só aparece com marcos detectados/configurados",
            "whoosh e ambiente são síntese procedural, não gravação real",
        ],
    }
