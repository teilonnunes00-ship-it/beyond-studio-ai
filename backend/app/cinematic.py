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
   some na cena "pale blue dot" e whoosh sintetizado a cada transição.

Tudo com padrão sensato e flags para desligar (opções por produção ou
env BEYOND_CINEMATIC_*=0). As transições são "assadas" nas pontas de
cada cena (zoom/desfoque/fade), preservando duração total e sincronia
de áudio/legenda na concatenação.
"""
import math, os, re, subprocess, unicodedata
from pathlib import Path

import numpy as np

from . import config

SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (960, 960)}
FPS = 24
TRANSITION_SECONDS = 0.45

DEFAULT_OPTIONS = {
    "ken_burns": True,          # movimento em todas as imagens
    "transitions": True,        # push-through/dissolução/fade/flash
    "transition": "auto",       # auto|push_through|dissolve|fade_black|flash_white|none
    "counter": True,            # contador Light travel time (só com marcos)
    "counter_label": "Light travel time from Earth",
    "highlights": True,         # destaques nos números fortes
    "grade": True,              # correção de cor única + grão + vinheta
    "grain": 6,                 # força do grão (0 desliga)
    "vignette": True,
    "ambient_music": True,      # música ambiente sem batida
    "whoosh": True,             # whoosh a cada transição
    "whoosh_gain_db": -18.0,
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


def _zoom_expr(movement, frames, head_push=False, tail_push=False):
    """Expressão de zoom do zoompan (variável `on` = frame atual).

    Base discreta (1,00–1,12). Push-through: cabeça começa ampliada
    (1,20) e se acomoda em ~0,45s; cauda acelera o zoom nos últimos
    ~0,45s. Zoompan exige z>=1."""
    t = f"(on/{max(frames - 1, 1)})"
    if movement == "zoom_in":
        base = f"(1.0+0.12*{t})"
    elif movement == "zoom_out":
        base = f"(1.12-0.12*{t})"
    else:  # panorâmicas: zoom fixo com respiro p/ deslocar
        base = "1.12"
    expr = base
    trans = max(4, int(TRANSITION_SECONDS * FPS))
    if head_push:
        expr = f"({expr}+0.20*max(0,1-on/{trans}))"
    if tail_push:
        start = max(0, frames - trans)
        expr = (f"({expr}+0.38*pow(max(0,(on-{start})/{trans}),2))")
    return expr


def _pan_exprs(movement, frames):
    """x/y do zoompan: centro + deslocamento suave nas panorâmicas."""
    t = f"(on/{max(frames - 1, 1)}-0.5)"
    x = "iw/2-(iw/zoom/2)"
    y = "ih/2-(ih/zoom/2)"
    if movement == "pan_right":
        x = f"iw/2-(iw/zoom/2)+{t}*iw*0.045"
    elif movement == "pan_left":
        x = f"iw/2-(iw/zoom/2)-{t}*iw*0.045"
    elif movement == "pan_up":
        y = f"ih/2-(ih/zoom/2)-{t}*ih*0.045"
    elif movement == "pan_down":
        y = f"ih/2-(ih/zoom/2)+{t}*ih*0.045"
    return x, y


def ken_burns_filter(width, height, duration, movement="zoom_in",
                     head_push=False, tail_push=False):
    """Filtro zoompan (entrada já ampliada 2x p/ não serrilhar)."""
    frames = max(24, int(round(duration * FPS)))
    zoom = _zoom_expr(movement, frames, head_push, tail_push)
    x, y = _pan_exprs(movement, frames)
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


def transition_between(prev_scene, next_scene, options=None):
    """Transição de entrada em next_scene.

    Prioridade: explícita na cena > flash branco (só supernova) >
    fade preto (troca de capítulo/sequência) > dissolução (cena calma)
    > push-through (principal)."""
    opts = normalize_options(options)
    if not opts["transitions"]:
        return "none"
    forced = opts.get("transition") or "auto"
    if forced != "auto":
        return forced
    explicit = _norm(next_scene.get("transition_in")
                     or next_scene.get("transition"))
    for name in ("push_through", "dissolve", "fade_black", "flash_white"):
        if name.replace("_", " ") in explicit or name in explicit:
            return name
    if is_supernova(next_scene) or is_supernova(prev_scene or {}):
        return "flash_white"
    prev_seq = _norm((prev_scene or {}).get("sequence_name"))
    next_seq = _norm(next_scene.get("sequence_name"))
    if prev_seq and next_seq and prev_seq != next_seq:
        return "fade_black"
    if (next_scene.get("chapter_start") or next_scene.get("chapter")):
        return "fade_black"
    text = _scene_text(next_scene)
    if any(w in text for w in CALM_WORDS):
        return "dissolve"
    return "push_through"


def transition_plan(scenes, options=None):
    """Lista de transições entre cenas + tempos (p/ whoosh)."""
    plan, t = [], 0.0
    for i, scene in enumerate(scenes):
        dur = float(scene.get("duration_seconds") or 0)
        if i > 0:
            plan.append({"index": i, "at_seconds": round(t, 3),
                         "kind": transition_between(scenes[i - 1], scene,
                                                    options)})
        t += dur
    return plan


def bake_transition_filter(kind_in, kind_out, duration):
    """Filtros de ponta (entrada/saída) assados no clipe da cena.

    Devolve (filtros_simples, precisa_blur_head, precisa_blur_tail).
    Dissolução/fade/flash usam fade (dissolução via fade cruzado das
    pontas na concatenação); push-through usa zoom (no zoompan) +
    desfoque nas pontas (overlay borrado com alpha)."""
    d = min(TRANSITION_SECONDS, max(0.15, duration / 3))
    filters = []
    blur_head = kind_in == "push_through"
    blur_tail = kind_out == "push_through"
    if kind_in == "dissolve":
        filters.append(f"fade=t=in:st=0:d={d}:color=black")
    elif kind_in == "fade_black":
        filters.append(f"fade=t=in:st=0:d={d}:color=black")
    elif kind_in == "flash_white":
        filters.append(f"fade=t=in:st=0:d={d}:color=white")
    if kind_out == "dissolve":
        filters.append(
            f"fade=t=out:st={max(0, duration - d):.3f}:d={d}:color=black")
    elif kind_out == "fade_black":
        filters.append(
            f"fade=t=out:st={max(0, duration - d):.3f}:d={d}:color=black")
    elif kind_out == "flash_white":
        filters.append(
            f"fade=t=out:st={max(0, duration - d):.3f}:d={d}:color=white")
    return filters, blur_head, blur_tail


# ----------------------------------------------------------------- grade
def grade_filter(options=None):
    """UMA correção de cor p/ o vídeo todo + grão leve + vinheta.

    Realista: saturação/contraste discretos, sem glow/brilho 3D."""
    opts = normalize_options(options)
    if not opts["grade"]:
        return ""
    parts = ["eq=saturation=1.12:contrast=1.05:brightness=0.01:gamma=1.02",
             "colorbalance=rs=0.02:bs=-0.02"]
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
    r"anos-luz|anos luz|light-years?|km/h|km|metros?|átomos?|atomos?|"
    r"atoms?|anos?|years?|segundos?|seconds?|minutos?|minutes?|"
    r"graus?|degrees?|toneladas?|tons?|vezes|times)?"
    r"(?P<tail>\s+(?:por|per)\s+[\wÀ-ÿ]+(?:\s+[\wÀ-ÿ]+)?)?",
    re.IGNORECASE)
_STRONG_UNITS = ("°", "%", "bilh", "milh", "anos-luz", "anos luz",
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
                   total_seconds=None):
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
            end = (milestones[i + 1]["at_seconds"]
                   if i + 1 < len(milestones) else total)
            if end <= start:
                continue
            events.append((start, end, "Contador",
                           "{\\fad(250,250)\\pos(48,36)}"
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
                               "{\\pos(48,74)}" +
                               _escape(format_light_time(value))))
    if opts["highlights"]:
        t = 0.0
        for i, scene in enumerate(scenes):
            dur = float(scene.get("duration_seconds") or 0)
            synced = (synced_timings or {}).get(i) \
                if isinstance(synced_timings, dict) else None
            for label in extract_highlights(scene):
                at = _highlight_time(label, scene, t, synced)
                end = min(t + dur, at + 2.2)
                if end - at < 0.5:
                    continue
                events.append(
                    (at, end, "DestaqueNumero",
                     "{\\fad(120,250)\\fscx60\\fscy60"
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
def synth_whoosh(duration=0.55, sr=44100, seed=7, gain_db=-18.0):
    """Whoosh sintetizado: ruído filtrado com varredura (sobe e some)."""
    rng = np.random.default_rng(seed)
    n = int(duration * sr)
    noise = rng.standard_normal(n).astype(np.float32)
    # passa-baixa móvel com janela que abre e fecha (varredura)
    out = np.zeros(n, dtype=np.float32)
    t = np.arange(n) / sr
    envelope = np.sin(np.pi * np.clip(t / duration, 0, 1)) ** 1.5
    # suavização progressiva: integra e diferencia (aprox. band-pass)
    smooth = np.convolve(noise, np.ones(24) / 24, mode="same")
    sweep = 0.35 + 0.65 * np.sin(np.pi * np.clip(t / duration, 0, 1))
    out = (noise * (1 - sweep) + smooth * sweep * 2.2) * envelope
    peak = float(np.max(np.abs(out))) or 1.0
    out *= (10 ** (gain_db / 20.0)) / peak
    return np.stack([out, out * 0.92], axis=1).astype(np.float32)


def add_whooshes(samples, times, sr=44100, gain_db=-18.0):
    """Soma whooshes (stereo float) nos tempos das transições."""
    out = np.array(samples, dtype=np.float32, copy=True)
    if out.ndim == 1:
        out = np.stack([out, out], axis=1)
    for i, at in enumerate(times):
        whoosh = synth_whoosh(sr=sr, seed=7 + i, gain_db=gain_db)
        start = int(max(0.0, at - 0.18) * sr)  # começa um tiquinho antes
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


def image_scene_filtergraph(width, height, duration, movement,
                           kind_in="none", kind_out="none",
                           options=None, apply_grade=False):
    """Filtergraph completo de uma cena de imagem (Ken Burns + pontas).

    Entrada [0:v] imagem em loop; saída [v]. Push-through ganha overlay
    borrado com alpha nas pontas; grade (se pedida) entra uma vez só —
    no pipeline ela é aplicada na montagem final, não por cena."""
    opts = normalize_options(options)
    frames = max(24, int(round(duration * FPS)))
    head = kind_in == "push_through"
    tail = kind_out == "push_through"
    base = cover_scale_filter(width, height)
    if opts["ken_burns"]:
        base += "," + ken_burns_filter(width, height, duration, movement,
                                       head_push=head, tail_push=tail)
    else:
        base += f",scale={width}:{height},fps={FPS}"
    fades, blur_head, blur_tail = bake_transition_filter(
        kind_in, kind_out, duration)
    if not (blur_head or blur_tail):
        chain = base + ("," + ",".join(fades) if fades else "")
        if apply_grade and grade_filter(opts):
            chain += "," + grade_filter(opts)
        return f"[0:v]{chain},format=yuv420p[v]"
    d = min(TRANSITION_SECONDS, max(0.15, duration / 3))
    graph = [f"[0:v]split=2[base_in][blur_in]",
             f"[base_in]{base}[base]",
             f"[blur_in]{base},gblur=sigma=10,format=yuva420p[blur0]"]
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
    tail_chain = ",".join(fades + ([grade_filter(opts)]
                                   if apply_grade and grade_filter(opts)
                                   else []))
    graph.append(f"[base][blur]overlay=0:0"
                 + (f",{tail_chain}" if tail_chain else "")
                 + ",format=yuv420p[v]")
    return ";".join(graph)


def render_image_clip(image_path, out_path, duration, aspect="16:9",
                      movement="zoom_in", kind_in="none", kind_out="none",
                      options=None, apply_grade=False):
    """Imagem -> clipe mudo com Ken Burns + transição assada."""
    width, height = SIZES.get(aspect, SIZES["16:9"])
    graph = image_scene_filtergraph(width, height, duration, movement,
                                    kind_in, kind_out, options,
                                    apply_grade=apply_grade)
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
                      kind_out="none", options=None, apply_grade=True):
    """Filtergraph p/ clipe de vídeo: pontas push-through (zoom+blur),
    fades de transição e grade única. Entrada [0:v], saída [v]."""
    opts = normalize_options(options)
    d = min(TRANSITION_SECONDS, max(0.15, duration / 3))
    # zoom avaliado por frame: cabeça 1,20->1, cauda 1->1,38
    zoom = "1"
    if kind_in == "push_through":
        zoom = f"(1+0.20*max(0,1-t/{d:.3f}))"
    if kind_out == "push_through":
        zoom = (f"({zoom}+0.38*pow(max(0,(t-{duration - d:.3f})/{d:.3f}),2))")
    base = (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},"
            f"scale=w='ceil({width}*{zoom}/2)*2':"
            f"h='ceil({height}*{zoom}/2)*2':eval=frame,"
            f"crop={width}:{height},fps={FPS}")
    fades, blur_head, blur_tail = bake_transition_filter(
        kind_in, kind_out, duration)
    grade = grade_filter(opts) if apply_grade else ""
    if not (blur_head or blur_tail):
        chain = ",".join([base] + fades + ([grade] if grade else []))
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
    tail_chain = ",".join(fades + ([grade] if grade else []))
    return ";".join([
        "[0:v]split=2[base_in][blur_in]",
        f"[base_in]{base}[base]",
        f"[blur_in]{base},gblur=sigma=10,format=yuva420p,"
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
            "push-through (zoom rápido + desfoque nas pontas)",
            "dissolução calma / fade preto entre capítulos / "
            "flash branco só na supernova",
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
                   "BEYOND_WHOOSH=0",
        "limits": [
            "transições assadas nas pontas (preserva duração/sincronia); "
            "dissolução é fade cruzado das pontas, não xfade com overlap",
            "contador só aparece com marcos detectados/configurados",
            "whoosh e ambiente são síntese procedural, não gravação real",
        ],
    }
