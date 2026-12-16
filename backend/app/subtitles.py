"""Legendas animadas + textos na tela (ASS/libass via FFmpeg).

Modelos (presets) de legenda queimada no vídeo:
- karaoke: palavra a palavra com destaque (tags \\k do ASS)
- pop: grupos curtos entrando com zoom (\\t + \\fscx/\\fscy)
- typewriter: máquina de escrever (prefixo crescente + cursor)
- cinematografico: frase elegante, caixa baixa, fade suave
- bold_viral: fonte pesada, caixa alta, contorno forte, palavra-chave colorida
- neon_caixa: caixa semitransparente + brilho (BorderStyle 3 + \\blur)
- netflix: faixa bem embaixo tipo filme (margem inferior pequena),
  frase mais longa, karaokê discreto palavra a palavra sem pop

Timings palavra a palavra: o Agente de Sincronia (caption_sync.py) ouve a
narração com Whisper (word timestamps) e alinha o roteiro à voz real —
é o padrão no modo sem GPU (BEYOND_CAPTION_SYNC=0 desliga). Sem Whisper
ou com alinhamento fraco, volta para a estimativa proporcional ao tamanho
das palavras, registrando o método usado.

Títulos de abertura e CTA final têm presets próprios de animação
(TITLE_ANIMATIONS: fade+zoom, slide up, pop elástico, máquina de
escrever, brilho/varredura, letras caindo, sublinhado animado),
combináveis com qualquer preset de legenda e fonte do catálogo.

Textos na tela: lista persistida na produção
[{text, start, end, position, preset, kind}] — título de abertura, CTA
final, nome de personagem, gancho etc. Editáveis sem regenerar cenas:
basta re-renderizar a montagem (concat + queima ASS).
"""
import os, re, subprocess
from pathlib import Path
from . import config

FONTS_DIR = config.ROOT / "assets" / "fonts"

# Fontes livres (OFL) empacotadas em assets/fonts + fontes do sistema.
FONTS = [
    {"family": "Anton", "label": "Anton (impacto)", "category": "display",
     "file": "Anton-Regular.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Archivo Black", "label": "Archivo Black (pesada)", "category": "display",
     "file": "ArchivoBlack-Regular.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Bebas Neue", "label": "Bebas Neue (alta/estreita)", "category": "condensada",
     "file": "BebasNeue-Regular.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Oswald", "label": "Oswald (condensada moderna)", "category": "condensada",
     "file": "Oswald.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Russo One", "label": "Russo One (tech/game)", "category": "display",
     "file": "RussoOne-Regular.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Bangers", "label": "Bangers (quadrinhos)", "category": "display",
     "file": "Bangers-Regular.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Pacifico", "label": "Pacifico (manuscrita)", "category": "script",
     "file": "Pacifico-Regular.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Cinzel", "label": "Cinzel (épica romana)", "category": "serifada",
     "file": "Cinzel.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Playfair Display", "label": "Playfair Display (elegante)", "category": "serifada",
     "file": "PlayfairDisplay.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Lora", "label": "Lora (serifada de leitura)", "category": "serifada",
     "file": "Lora.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Montserrat", "label": "Montserrat", "category": "moderna",
     "file": "Montserrat.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Poppins", "label": "Poppins SemiBold", "category": "moderna",
     "file": "Poppins-SemiBold.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Space Grotesk", "label": "Space Grotesk (tech moderna)", "category": "moderna",
     "file": "SpaceGrotesk.ttf", "license": "OFL 1.1", "source": "Google Fonts"},
    {"family": "Noto Sans", "label": "Noto Sans (sistema)", "category": "moderna",
     "file": None, "license": "OFL 1.1", "source": "sistema"},
    {"family": "DejaVu Sans", "label": "DejaVu Sans (sistema)", "category": "moderna",
     "file": None, "license": "livre (Bitstream Vera)", "source": "sistema"},
]
_FONT_FAMILIES = {f["family"] for f in FONTS}

SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (960, 960)}

PRESETS = {
    "karaoke": {
        "label": "Karaokê palavra a palavra",
        "description": "Cada palavra acende na cor de destaque conforme a narração avança.",
        "font": "Montserrat", "size": 54, "color": "#FFFFFF",
        "highlight": "#FFD23C", "outline_color": "#000000", "outline": 4,
        "shadow": 1, "position": "bottom", "margin_v": 150,
        "animation": True, "speed": 1.0, "bold": True, "uppercase": False,
    },
    "pop": {
        "label": "Pop (zoom por grupo)",
        "description": "Grupos curtos de palavras entram com zoom elástico.",
        "font": "Poppins", "size": 58, "color": "#FFFFFF",
        "highlight": "#FF5C39", "outline_color": "#000000", "outline": 4,
        "shadow": 1, "position": "bottom", "margin_v": 170,
        "animation": True, "speed": 1.0, "bold": True, "uppercase": False,
    },
    "typewriter": {
        "label": "Máquina de escrever",
        "description": "Texto digitado palavra a palavra com cursor.",
        "font": "DejaVu Sans", "size": 46, "color": "#E8F6FF",
        "highlight": "#7CFC9A", "outline_color": "#000000", "outline": 3,
        "shadow": 0, "position": "bottom", "margin_v": 140,
        "animation": True, "speed": 1.0, "bold": False, "uppercase": False,
    },
    "cinematografico": {
        "label": "Cinematográfico",
        "description": "Frase elegante em caixa baixa com fade suave, cara de filme.",
        "font": "Playfair Display", "size": 48, "color": "#F5EFE0",
        "highlight": "#E8C97A", "outline_color": "#000000", "outline": 2,
        "shadow": 1, "position": "bottom", "margin_v": 110,
        "animation": True, "speed": 1.0, "bold": False, "uppercase": False,
        "lowercase": True,
    },
    "bold_viral": {
        "label": "Bold viral (reels)",
        "description": "Fonte pesada em caixa alta, contorno forte e palavra-chave colorida.",
        "font": "Anton", "size": 64, "color": "#FFFFFF",
        "highlight": "#FFD23C", "outline_color": "#000000", "outline": 6,
        "shadow": 2, "position": "center", "margin_v": 0,
        "animation": True, "speed": 1.0, "bold": False, "uppercase": True,
    },
    "neon_caixa": {
        "label": "Caixa neon",
        "description": "Caixa semitransparente atrás do texto com brilho neon.",
        "font": "Bebas Neue", "size": 58, "color": "#E6FBFF",
        "highlight": "#00E5FF", "outline_color": "#062A33", "outline": 3,
        "shadow": 0, "position": "bottom", "margin_v": 150,
        "animation": True, "speed": 1.0, "bold": False, "uppercase": True,
        "box": True,
    },
    "netflix": {
        "label": "Netflix (filme, bem embaixo)",
        "description": "Faixa inferior discreta tipo filme: frase mais longa, "
                       "karaokê suave palavra a palavra, sem pop nem caixa.",
        "font": "Montserrat", "size": 44, "color": "#FFFFFF",
        "highlight": "#FFE9A8", "outline_color": "#000000", "outline": 3,
        "shadow": 1, "position": "bottom", "margin_v": 30,
        "animation": True, "speed": 1.0, "bold": True, "uppercase": False,
    },
}

POSITIONS = {"top": 8, "center": 5, "bottom": 2}  # alinhamentos ASS (numpad)


# --- Animações de título de abertura / CTA final (ASS/libass) -----------
TITLE_ANIMATIONS = {
    "fade_zoom": {"label": "Fade + zoom",
                  "description": "Surge suave crescendo até o tamanho final."},
    "slide_up": {"label": "Slide up",
                 "description": "Sobe de baixo com fade, cara de trailer."},
    "pop_elastico": {"label": "Pop elástico",
                     "description": "Estoura maior e assenta com elástico."},
    "maquina_escrever": {"label": "Máquina de escrever",
                         "description": "Letra a letra com cursor."},
    "brilho_varredura": {"label": "Brilho / varredura de luz",
                         "description": "Um brilho dourado varre o texto palavra a palavra."},
    "letras_caindo": {"label": "Letras caindo",
                      "description": "Cada letra cai no lugar, uma após a outra."},
    "sublinhado": {"label": "Sublinhado animado",
                   "description": "Texto surge e uma linha cresce embaixo dele."},
}


def _title_events(text, start, end, style_name, animation, style, play_w, play_h, position,
                  xy=None):
    """Eventos ASS de um título/CTA animado. Retorna [(ini, fim, estilo, corpo)].

    xy normalizado (smart_placement.py) vence a posição fixa: centro
    do retângulo que desviou do objeto principal."""
    dur_ms = max(300, int((end - start) * 1000))
    fade_out = min(350, dur_ms // 4)
    cx = play_w // 2
    y = {"top": int(play_h * 0.16), "center": play_h // 2,
         "bottom": int(play_h * 0.79)}.get(position, int(play_h * 0.16))
    if xy:
        cx, y = int(xy[0] * play_w), int(xy[1] * play_h)
    # Auto-ajuste: título longo/fonte larga não pode vazar da tela.
    base_size = style["size"] * 1.35 * play_w / 720
    est_w = len(text) * base_size * 0.62
    fit = min(1.0, (play_w * 0.92) / max(1.0, est_w))
    fs_tag = f"\\fs{int(base_size * fit)}" if fit < 1.0 else ""
    esc = _escape(text)
    if animation == "slide_up":
        body = (f"{{\\move({cx},{y + 90},{cx},{y},0,450){fs_tag}"
                f"\\fad(250,{fade_out})}}{esc}")
        return [(start, end, style_name, body)]
    if animation == "pop_elastico":
        body = (f"{{\\pos({cx},{y}){fs_tag}\\fscx30\\fscy30"
                f"\\t(0,220,\\fscx118\\fscy118)"
                f"\\t(220,380,\\fscx96\\fscy96)"
                f"\\t(380,520,\\fscx100\\fscy100)"
                f"\\fad(80,{fade_out})}}{esc}")
        return [(start, end, style_name, body)]
    if animation == "maquina_escrever":
        letters = list(text)
        step = min(0.09, max(0.03, (end - start - 0.6) / max(1, len(letters))))
        events = []
        for i in range(len(letters)):
            ini = start + i * step
            fim = start + (i + 1) * step if i < len(letters) - 1 else end
            prefix = _escape(text[:i + 1])
            cursor = ("{\\c" + _ass_color(style["highlight"]) + "}▌") \
                if i < len(letters) - 1 else ""
            events.append((ini, fim, style_name,
                           f"{{\\pos({cx},{y}){fs_tag}}}{prefix}{cursor}"))
        return events
    if animation == "brilho_varredura":
        words = text.split()
        sweep = max(400, min(1400, dur_ms - fade_out - 200))
        per = max(1, sweep // max(1, len(words)))
        body = "".join(
            f"{{\\kf{max(1, per // 10)}}}{_escape(w)} " for w in words).strip()
        # karaokê suave: Primary = brilho, Secondary = cor base (estilo Tela)
        return [(start, end, style_name,
                 f"{{\\pos({cx},{y}){fs_tag}\\blur1\\fad(150,{fade_out})}}{body}")]
    if animation == "letras_caindo":
        letters = list(text)
        # largura estimada por letra p/ posicionar cada uma (fonte display)
        size = base_size * fit
        char_w = size * 0.62
        x0 = cx - char_w * len(letters) / 2
        events = []
        for i, ch in enumerate(letters):
            if ch == " ":
                continue
            ini = start + i * 0.055
            x = int(x0 + char_w * (i + 0.5))
            body = (f"{{\\move({x},{y - 160},{x},{y},0,340){fs_tag}"
                    f"\\fad(120,{fade_out})}}{_escape(ch)}")
            events.append((ini, end, style_name, body))
        return events or [(start, end, style_name, esc)]
    if animation == "sublinhado":
        line = "─" * max(6, min(28, len(text)))
        events = [(start, end, style_name,
                   f"{{\\pos({cx},{y}){fs_tag}\\fad(200,{fade_out})"
                   f"\\fscx80\\fscy80\\t(0,300,\\fscx100\\fscy100)}}{esc}")]
        events.append((start + 0.25, end, style_name,
                       f"{{\\pos({cx},{y + int(style['size'] * 0.95)})"
                       f"\\c{_ass_color(style['highlight'])}"
                       f"\\fscx0\\t(0,550,\\fscx100)\\fad(0,{fade_out})}}"
                       f"{line}"))
        return events
    # fade_zoom (padrão)
    body = (f"{{\\pos({cx},{y}){fs_tag}\\fad(250,{fade_out})"
            f"\\fscx70\\fscy70\\t(0,450,\\fscx100\\fscy100)}}{esc}")
    return [(start, end, style_name, body)]


def default_style(preset="karaoke"):
    base = dict(PRESETS.get(preset) or PRESETS["karaoke"])
    base["preset"] = preset if preset in PRESETS else "karaoke"
    base["enabled"] = True
    base["title_animation"] = "fade_zoom"
    base["cta_animation"] = "pop_elastico"
    base["title_font"] = "Cinzel"
    base["cta_font"] = "Anton"
    return base


def normalize_style(raw):
    """Mescla o estilo salvo/enviado sobre o preset, validando valores."""
    raw = raw or {}
    preset = raw.get("preset") if raw.get("preset") in PRESETS else "karaoke"
    style = default_style(preset)
    for key in ("font", "color", "highlight", "outline_color", "position"):
        if raw.get(key):
            style[key] = raw[key]
    if style["font"] not in _FONT_FAMILIES:
        style["font"] = PRESETS[preset]["font"]
    if style["position"] not in POSITIONS:
        style["position"] = "bottom"
    for key, lo, hi in (("size", 24, 110), ("outline", 0, 10), ("shadow", 0, 6),
                        ("margin_v", 0, 600)):
        try:
            style[key] = max(lo, min(hi, int(raw.get(key, style[key]))))
        except (TypeError, ValueError):
            pass
    try:
        style["speed"] = max(0.4, min(2.5, float(raw.get("speed", style["speed"]))))
    except (TypeError, ValueError):
        pass
    for key in ("title_animation", "cta_animation"):
        if raw.get(key) in TITLE_ANIMATIONS:
            style[key] = raw[key]
    for key in ("title_font", "cta_font"):
        if raw.get(key) in _FONT_FAMILIES:
            style[key] = raw[key]
    for key in ("animation", "enabled", "bold", "uppercase"):
        if key in raw:
            style[key] = bool(raw[key])
    for key in ("color", "highlight", "outline_color"):
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(style[key])):
            style[key] = PRESETS[preset][key]
    return style


def normalize_screen_texts(raw):
    out = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()[:160]
        if not text:
            continue
        try:
            start = max(0.0, float(item.get("start", 0)))
            end = float(item.get("end", start + 3))
        except (TypeError, ValueError):
            continue
        if end <= start:
            end = start + 3
        out.append({
            "text": text, "start": round(start, 2), "end": round(end, 2),
            "position": item.get("position") if item.get("position") in POSITIONS else "top",
            "preset": item.get("preset") if item.get("preset") in PRESETS else "bold_viral",
            "kind": str(item.get("kind", "texto"))[:24],
            "animation": item.get("animation") if item.get("animation") in TITLE_ANIMATIONS else None,
            "font": item.get("font") if item.get("font") in _FONT_FAMILIES else None,
        })
    return out[:40]


def word_timings(text, start, duration):
    """Distribui a duração da fala entre as palavras (proporcional ao
    tamanho). Retorna [(palavra, início, fim)]. Estimativa documentada."""
    words = text.split()
    if not words or duration <= 0:
        return []
    weights = [len(w) + 2 for w in words]
    total = sum(weights)
    out, t = [], start
    for word, weight in zip(words, weights):
        span = duration * weight / total
        out.append((word, t, t + span))
        t += span
    return out


def _ass_color(hex_color, alpha=0):
    h = hex_color.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ts(seconds):
    cs = int(round(max(0.0, seconds) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape(text):
    return (text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
            .replace("\r", "").replace("\n", "\\N"))


def _style_line(name, style, play_w, scale=1.0, position=None):
    preset = PRESETS[style["preset"]]
    size = int(style["size"] * scale * play_w / 720)
    # Karaokê: Primary = cor após acender (destaque), Secondary = antes.
    if style["preset"] in ("karaoke", "netflix"):
        primary, secondary = style["highlight"], style["color"]
    else:
        primary, secondary = style["color"], style["highlight"]
    border_style = 3 if preset.get("box") else 1
    back = _ass_color(style["outline_color"], alpha=0x66 if preset.get("box") else 0x80)
    align = POSITIONS[position or style["position"]]
    margin_v = int(style["margin_v"] * play_w / 720)
    if align == 5:
        margin_v = 0
    return (f"Style: {name},{style['font']},{size},"
            f"{_ass_color(primary)},{_ass_color(secondary)},"
            f"{_ass_color(style['outline_color'])},{back},"
            f"{-1 if style.get('bold') else 0},0,0,0,100,100,0,0,"
            f"{border_style},{style['outline']},{style['shadow']},{align},"
            f"40,40,{margin_v},1")


def _chunks(words, size=3):
    return [words[i:i + size] for i in range(0, len(words), size)]


def _caption_events(scenes, style, synced_timings=None):
    """Eventos ASS das falas (narração/diálogo) cena a cena."""
    events, t = [], 0.0
    preset = style["preset"]
    anim = style.get("animation", True)
    speed = style.get("speed", 1.0)
    for idx, scene in enumerate(scenes):
        dur = float(scene.get("duration_seconds") or 0)
        text = (scene.get("dialogue") or scene.get("narration") or "").strip()
        if text and dur > 0:
            if PRESETS[preset].get("lowercase"):
                text = text.lower()
            if style.get("uppercase"):
                text = text.upper()
            synced = (synced_timings[idx]
                      if synced_timings and idx < len(synced_timings) else None)
            if synced and len(synced) == len(text.split()):
                # tempos reais da voz (Agente de Sincronia); texto do roteiro
                words = text.split()
                timings = [(words[i], ini, fim)
                           for i, (_w, ini, fim) in enumerate(synced)]
            else:
                timings = word_timings(text, t, dur)
            if preset in ("karaoke", "netflix") and anim:
                # karaoke: grupos curtos (máx. 5 palavras / ~30
                # caracteres) com pop suave; netflix: frase mais longa
                # (máx. 8 palavras / ~46 caracteres) bem embaixo, só
                # fade discreto. \kf acende palavra a palavra no
                # tempo real da voz nos dois.
                max_words, max_chars = (8, 46) if preset == "netflix" else (5, 30)
                groups, cur, chars = [], [], 0
                for item in timings:
                    if cur and (len(cur) >= max_words
                                or chars + len(item[0]) > max_chars):
                        groups.append(cur)
                        cur, chars = [], 0
                    cur.append(item)
                    chars += len(item[0]) + 1
                if cur:
                    groups.append(cur)
                for group in groups:
                    body = "".join(
                        f"{{\\kf{max(1, int(round((end - ini) * 100)))}}}{_escape(w)} "
                        for w, ini, end in group).strip()
                    tag = ("{\\fad(120,120)}" if preset == "netflix" else
                           "{\\fscx88\\fscy88\\t(0,%d,\\fscx100\\fscy100)}"
                           % int(120 / speed))
                    events.append((group[0][1], group[-1][2], "Legenda",
                                   tag + body))
            elif preset == "typewriter" and anim:
                for group in _chunks(timings, 8):
                    words = [w for w, _, _ in group]
                    for i, (w, ini, end) in enumerate(group):
                        prefix = _escape(" ".join(words[:i + 1]))
                        events.append((ini, end if i < len(group) - 1 else group[-1][2],
                                       "Legenda", prefix + "{\\c" +
                                       _ass_color(style["highlight"]) + "}▌"))
            elif preset in ("pop", "bold_viral") and anim:
                for group in _chunks(timings, 3):
                    ini, end = group[0][1], group[-1][2]
                    if preset == "bold_viral":
                        longest = max(group, key=lambda x: len(x[0]))[0]
                        body = " ".join(
                            ("{\\c" + _ass_color(style["highlight"]) + "}" +
                             _escape(w) + "{\\r}") if w == longest else _escape(w)
                            for w, _, _ in group)
                        tag = "{\\fscx70\\fscy70\\t(0,%d,\\fscx100\\fscy100)}" % int(140 / speed)
                    else:
                        body = " ".join(_escape(w) for w, _, _ in group)
                        tag = ("{\\fscx55\\fscy55\\t(0,%d,\\fscx108\\fscy108)"
                               "\\t(%d,%d,\\fscx100\\fscy100)}"
                               % (int(150 / speed), int(150 / speed), int(260 / speed)))
                    events.append((ini, end, "Legenda", tag + body))
            else:
                fade = int(260 / speed) if anim else 0
                tag = f"{{\\fad({fade},{fade})}}" if fade else ""
                if preset == "neon_caixa" and anim:
                    tag += "{\\blur2}"
                for group in _chunks(timings, 8):
                    body = " ".join(_escape(w) for w, _, _ in group)
                    events.append((group[0][1], group[-1][2], "Legenda", tag + body))
        t += dur
    return events, t


def build_ass(scenes, style, screen_texts=None, aspect="9:16",
              opening_title="", final_cta="", synced_timings=None,
              overlay_events=None, overlay_style_lines=None,
              title_placement=None, cta_placement=None):
    """Monta o arquivo ASS completo (legendas + textos na tela)."""
    style = normalize_style(style)
    play_w, play_h = SIZES.get(aspect, SIZES["9:16"])
    events, total = _caption_events(scenes, style, synced_timings)
    texts = normalize_screen_texts(screen_texts)
    if opening_title:
        texts.insert(0, {"text": opening_title, "start": 0.2,
                         "end": min(3.2, total or 3.2), "position": "top",
                         "preset": "bold_viral", "kind": "titulo",
                         "animation": style.get("title_animation"),
                         "font": style.get("title_font")})
    if final_cta and total > 1:
        texts.append({"text": final_cta, "start": max(0.0, total - 3.2),
                      "end": total, "position": "bottom",
                      "preset": "bold_viral", "kind": "cta",
                      "animation": style.get("cta_animation"),
                      "font": style.get("cta_font")})
    screen_styles = {}
    for item in texts:
        font = item.get("font") or style["font"]
        key = (item["preset"], item["position"], font,
               item.get("animation") == "brilho_varredura")
        if key not in screen_styles:
            name = f"Tela{len(screen_styles) + 1}"
            sub = normalize_style({**style, "preset": item["preset"],
                                   "position": item["position"], "font": font})
            if item.get("animation") == "brilho_varredura":
                # karaokê \kf: Secondary antes, Primary depois da varredura
                sub["color"], sub["highlight"] = sub["highlight"], sub["color"]
            screen_styles[key] = (name, sub)
        name, sub = screen_styles[key]
        text = item["text"].upper() if PRESETS[item["preset"]].get("uppercase") \
            or item["kind"] in ("titulo", "cta") else item["text"]
        animation = item.get("animation")
        placement = title_placement if item["kind"] == "titulo" \
            else cta_placement if item["kind"] == "cta" else None
        rect = (placement or {}).get("rect")
        # âncora conforme alinhamento do estilo (topo=8, centro=5,
        # base=2): o retângulo escolhido é respeitado de verdade
        xy = None
        if rect:
            anchor_y = {"top": rect[1],
                        "center": rect[1] + rect[3] / 2,
                        "bottom": rect[1] + rect[3]}[item["position"]]
            xy = (rect[0] + rect[2] / 2, anchor_y)
        if animation in TITLE_ANIMATIONS and style.get("animation", True):
            events.extend(_title_events(
                text, item["start"], item["end"], name, animation,
                sub, play_w, play_h, item["position"], xy=xy))
        else:
            tag = "{\\fad(200,200)\\fscx70\\fscy70\\t(0,220,\\fscx100\\fscy100)}" \
                if style.get("animation", True) else ""
            events.append((item["start"], item["end"], name, tag + _escape(text)))
    lines = [
        "[Script Info]", "Title: Beyond Studio AI", "ScriptType: v4.00+",
        f"PlayResX: {play_w}", f"PlayResY: {play_h}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        _style_line("Legenda", style, play_w),
    ]
    for name, sub in screen_styles.values():
        lines.append(_style_line(name, sub, play_w, scale=1.35,
                                 position=sub["position"]))
    if overlay_events:
        events.extend(overlay_events)
    lines += list(overlay_style_lines or [])
    lines += ["", "[Events]",
              "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
              "MarginV, Effect, Text"]
    for ini, end, name, body in sorted(events, key=lambda e: e[0]):
        lines.append(f"Dialogue: 0,{_ts(ini)},{_ts(end)},{name},,0,0,0,,{body}")
    return "\n".join(lines) + "\n"


def ass_filter(ass_path: Path):
    """Filtro libass p/ embutir numa cadeia maior (1 pass só com
    stickers, em vez de re-encodar o vídeo duas vezes)."""
    ass = str(Path(ass_path).resolve()).replace("\\", "/") \
        .replace(":", "\\:")
    fonts = str(FONTS_DIR.resolve()).replace("\\", "/") \
        .replace(":", "\\:")
    return f"ass='{ass}':fontsdir='{fonts}'"


def burn_ass(video_in: Path, ass_path: Path, video_out: Path):
    """Queima o ASS no vídeo (libass), copiando o áudio sem recodificar."""
    vf = ass_filter(ass_path)
    r = subprocess.run(
        [config.FFMPEG, "-y", "-i", str(video_in), "-vf", vf,
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-c:a", "copy", "-movflags", "+faststart", str(video_out)],
        capture_output=True, text=True)
    if r.returncode != 0 or not Path(video_out).exists():
        raise RuntimeError(f"Queima de legendas FFmpeg falhou: {r.stderr[-800:]}")
    return video_out


def catalog():
    return {"presets": [{"id": k, "label": v["label"],
                         "description": v["description"],
                         "defaults": normalize_style({"preset": k})}
                        for k, v in PRESETS.items()],
            "fonts": FONTS, "positions": list(POSITIONS),
            "title_animations": [{"id": k, "label": v["label"],
                                  "description": v["description"]}
                                 for k, v in TITLE_ANIMATIONS.items()],
            "caption_sync": {"agent": "Agente de Sincronia (Whisper word "
                             "timestamps + alinhamento ao roteiro)",
                             "env": "BEYOND_CAPTION_SYNC=0 desliga; sem "
                             "Whisper, estimativa proporcional"}}
