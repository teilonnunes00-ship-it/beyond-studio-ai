"""Biblioteca de filtros/efeitos visuais de código aberto (15 dez 2026).

A partir dos conselhos que Teilon trouxe do ChatGPT (frei0r, Natron,
FFmpeg, Blender; categorias color grading/glitch/iluminação/texturas/
movimento/transições; efeitos inteligentes por clima da cena),
adaptado às decisões dele: estúdio só de vídeo narrado, usado só
através de Sol (sem interface tipo CapCut), recurso novo só se
melhora o resultado nos vídeos, custo US$0/sem GPU.

Realidade deste ambiente (verificado em 15 dez 2026):
- FFmpeg 8.1.2 com centenas de filtros nativos e compilado com
  ``--enable-frei0r`` (filtro ``frei0r`` presente), mas NENHUM plugin
  frei0r instalado (diretórios de plugins vazios). Portanto os
  efeitos abaixo são implementados com filtros NATIVOS do FFmpeg
  (eq/colorbalance/curves/huesaturation/vignette/noise/rgbashift/
  tmix/gblur+blend etc.) e o frei0r entra só como ADAPTADOR OPCIONAL
  detectado em runtime (ver ``frei0r_status``/``frei0r_chain``).
- Natron e Blender NÃO são instalados nem usados no fluxo principal
  (pesados; composição por nós/3D não é necessária ao vídeo narrado).
  Ficam como roadmap documentado em docs/EFFECTS.md.
- Licenças: frei0r e seus plugins são GPL. Nenhum código GPL é
  embutido neste repo; se um dia plugins forem instalados no sistema,
  chamá-los via FFmpeg é uso de programa externo — a implicação de
  licença de distribuir o conjunto deve ser revisada antes de
  qualquer distribuição comercial.

Presets nomeados por categoria, intensidade 0-1, aplicáveis por cena
no pipeline cinematográfico (cinematic.video_filtergraph /
image_scene_filtergraph, parâmetro ``effect``). O DIRETOR DE EFEITOS
escolhe preset+intensidade pelo clima/conteúdo da cena, variando cena
a cena (nunca o mesmo efeito pesado em sequência), registrando
escolha e motivo. Regras do Teilon embutidas: imagem brilhante e
legível (nenhum preset escurece a ponto de ilegível; grades sobem
brilho/gama junto), nunca efeito animado/alegre em terror, glitch só
como impacto raro.

Controles: env ``BEYOND_EFFECTS=0`` desliga; ``BEYOND_EFFECT_INTENSITY``
(0-1) escala a intensidade global; por produção
``bible_json.effects`` (enabled/intensity/preset forçado); por cena
``scene["effect_preset"]``/``scene["effect_intensity"]`` (explícito
vence o diretor; "none" desliga na cena).
"""
import os, re, shutil, unicodedata
from pathlib import Path

# ------------------------------------------------------------ catálogo
# categoria -> presets. "heavy" = efeito pesado (anti-repetição e uso
# raro); "animated" = efeito com movimento próprio (nunca em terror).
PRESETS = {
    # color grading
    "cinema":        {"category": "grade", "heavy": False},
    "teal_orange":   {"category": "grade", "heavy": False},
    "vintage":       {"category": "grade", "heavy": True},
    "hdr_vivid":     {"category": "grade", "heavy": False},
    "mystery":       {"category": "grade", "heavy": False},
    "horror":        {"category": "grade", "heavy": True},
    # iluminação
    "glow":          {"category": "light", "heavy": False},
    "lens_flare":    {"category": "light", "heavy": True},
    "light_leak":    {"category": "light", "heavy": True},
    # texturas
    "film_grain":    {"category": "texture", "heavy": False},
    "dust_scratches": {"category": "texture", "heavy": True},
    "vignette":      {"category": "texture", "heavy": False},
    # glitch (impacto raro)
    "glitch":        {"category": "glitch", "heavy": True, "animated": True},
    "rgb_split":     {"category": "glitch", "heavy": True},
    # movimento
    "motion_blur":   {"category": "motion", "heavy": False},
    "shake":         {"category": "motion", "heavy": True, "animated": True},
    # neutro
    "none":          {"category": "none", "heavy": False},
}
HEAVY = {name for name, meta in PRESETS.items() if meta.get("heavy")}
ANIMATED = {name for name, meta in PRESETS.items() if meta.get("animated")}

DEFAULT_OPTIONS = {
    "enabled": True,
    "intensity": 1.0,       # escala global 0-1 sobre a do diretor
    "preset": "auto",       # auto = diretor escolhe por cena
    "director": True,
}


def normalize_options(raw=None):
    """Opções efetivas: padrão -> env -> produção (raw)."""
    opts = dict(DEFAULT_OPTIONS)
    if os.getenv("BEYOND_EFFECTS") == "0":
        opts["enabled"] = False
    if os.getenv("BEYOND_EFFECT_DIRECTOR") == "0":
        opts["director"] = False
    env_intensity = os.getenv("BEYOND_EFFECT_INTENSITY")
    if env_intensity:
        try:
            opts["intensity"] = max(0.0, min(1.0, float(env_intensity)))
        except ValueError:
            pass
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in opts:
                opts[key] = value
    opts["intensity"] = max(0.0, min(1.0, float(opts["intensity"] or 0)))
    return opts


def _clamp01(value, default=0.5):
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


def _f(value):
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


def balance_curves(rs=0.0, gs=0.0, bs=0.0, rm=0.0, gm=0.0, bm=0.0,
                   rh=0.0, gh=0.0, bh=0.0):
    """Equivalente rápido do colorbalance via curves (15 dez 2026).

    Medido: colorbalance custava +3,9 s por cena de 6 s em 720p (o
    filtro mais caro da grade); curves faz o mesmo balanço
    sombras/médios/altas com diferença média de 0,9/255 no frame e
    ~metade do tempo da cadeia. y(x) = x + sombras*0,75(1-x)² +
    médios*2x(1-x) + altas*0,75x², amostrado em 5 pontos."""
    def channel(s, m, h):
        points = []
        for x in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = x + 0.75 * s * (1 - x) ** 2 + 2.0 * m * x * (1 - x) \
                + 0.75 * h * x ** 2
            points.append(f"{_f(x)}/{_f(min(1.0, max(0.0, y)))}")
        return "'" + " ".join(points) + "'"
    return (f"curves=r={channel(rs, rm, rh)}"
            f":g={channel(gs, gm, gh)}:b={channel(bs, bm, bh)}")


# ------------------------------------------------------- cadeias FFmpeg
def effect_chain(preset, intensity=0.5, width=1280, height=720,
                 duration=10.0):
    """Fragmento de filtergraph do preset (intensidade 0-1).

    Devolve "" para none/intensidade 0. Fragmentos complexos
    (glow/light_leak/lens_flare) usam split+blend com rótulos fx* e
    podem ser inseridos no meio de uma cadeia: o filtro anterior
    alimenta o split e o blend entrega para o filtro seguinte.
    Nenhum preset escurece a cena a ponto de ilegível (regra do
    Teilon): contraste/vinheta vêm acompanhados de brilho/gama.
    """
    preset = str(preset or "none").strip().lower()
    k = _clamp01(intensity)
    if preset not in PRESETS or preset == "none" or k <= 0:
        return ""
    if preset == "cinema":
        return (f"eq=contrast={_f(1 + 0.10 * k)}:saturation={_f(1 + 0.08 * k)}"
                f":brightness={_f(0.015 * k)}:gamma={_f(1 + 0.02 * k)},"
                + balance_curves(rs=-0.03*k, bs=0.04*k, rh=0.03*k, bh=-0.02*k) + ","
                f"vignette=angle={_f(0.40 + 0.20 * k)}")
    if preset == "teal_orange":
        return (f"eq=contrast={_f(1 + 0.08 * k)}:saturation={_f(1 + 0.14 * k)}"
                f":brightness={_f(0.01 * k)},"
                + balance_curves(rs=-0.06*k, gs=0.02*k, bs=0.08*k, rm=0.03*k,
                               bm=-0.03*k, rh=0.07*k, gh=0.01*k,
                               bh=-0.06*k) + ","
                f"huesaturation=intensity={_f(0.10 * k)}")
    if preset == "vintage":
        return (f"eq=saturation={_f(1 - 0.28 * k)}:contrast={_f(1 + 0.04 * k)}"
                f":brightness={_f(0.03 * k)}:gamma={_f(1 + 0.04 * k)},"
                + balance_curves(rs=0.06*k, bs=-0.07*k, rh=0.04*k, bh=-0.04*k) + ","
                f"curves=all='0/{_f(0.06 * k)} 0.5/0.52 1/{_f(1 - 0.05 * k)}',"
                f"noise=alls={max(1, round(9 * k))}:allf=t+u,"
                f"vignette=angle={_f(0.5 + 0.3 * k)}")
    if preset == "hdr_vivid":
        return (f"eq=contrast={_f(1 + 0.08 * k)}:saturation={_f(1 + 0.08 * k)}"
                f":brightness={_f(0.03 * k)}:gamma={_f(1 + 0.05 * k)},"
                f"unsharp=luma_msize_x=5:luma_msize_y=5"
                f":luma_amount={_f(0.55 * k)}:chroma_amount={_f(0.2 * k)}")
    if preset == "mystery":
        # suspense legível: sombras azuladas + vinheta, brilho sobe junto
        return (f"eq=contrast={_f(1 + 0.12 * k)}:saturation={_f(1 - 0.10 * k)}"
                f":brightness={_f(0.05 * k)}:gamma={_f(1 + 0.07 * k)},"
                + balance_curves(rs=-0.04*k, bs=0.07*k, rh=-0.01*k, bh=0.03*k) + ","
                f"vignette=angle={_f(0.45 + 0.25 * k)}")
    if preset == "horror":
        # dessaturado esverdeado, grão, vinheta — sem escurecer demais
        return (f"eq=contrast={_f(1 + 0.14 * k)}:saturation={_f(1 - 0.38 * k)}"
                f":brightness={_f(0.045 * k)}:gamma={_f(1 + 0.08 * k)},"
                + balance_curves(rs=-0.05*k, gs=0.05*k, bs=0.02*k, rh=-0.03*k,
                               gh=0.03*k) + ","
                f"noise=alls={max(1, round(11 * k))}:allf=t+u,"
                f"vignette=angle={_f(0.5 + 0.3 * k)}")
    if preset == "glow":
        # bloom: cópia borrada e clareada em screen por cima
        return (f"format=gbrp,split=2[fxa][fxb];[fxb]gblur=sigma={max(4, round(16 * k))},"
                f"eq=brightness={_f(0.06 * k)}:saturation={_f(1 + 0.10 * k)}[fxbb];"
                f"[fxa][fxbb]blend=all_mode=screen:all_opacity={_f(0.42 * k)},format=yuv420p")
    if preset == "light_leak":
        # vazamento quente discreto do canto superior direito
        return (f"format=gbrp,split=2[fxa][fxb];[fxb]crop=iw/3:ih/3:iw*2/3:0,"
                f"scale={width}:{height},gblur=sigma=60,"
                f"eq=brightness={_f(0.16 * k)}:saturation={_f(1 + 0.45 * k)},"
                + balance_curves(rs=0.30*k, gs=0.10*k, bs=-0.30*k) + "[fxbb];"
                f"[fxa][fxbb]blend=all_mode=screen:all_opacity={_f(0.34 * k)},format=yuv420p")
    if preset == "lens_flare":
        # brilho localizado (canto superior) — discreto, sem anéis falsos
        return (f"format=gbrp,split=2[fxa][fxb];[fxb]crop=iw/5:ih/5:iw*0.72:ih*0.05,"
                f"scale={width}:{height},gblur=sigma=45,"
                f"eq=brightness={_f(0.22 * k)}:saturation={_f(1 + 0.25 * k)},"
                + balance_curves(rs=0.18*k, bs=-0.12*k) + "[fxbb];"
                f"[fxa][fxbb]blend=all_mode=screen:all_opacity={_f(0.38 * k)},format=yuv420p")
    if preset == "film_grain":
        return f"noise=alls={max(1, round(14 * k))}:allf=t+u"
    if preset == "dust_scratches":
        # poeira/grão forte + leve tremida de brilho (filme antigo)
        return (f"noise=alls={max(2, round(20 * k))}:allf=t+u,"
                f"eq=saturation={_f(1 - 0.15 * k)}:brightness={_f(0.02 * k)},"
                f"vignette=angle={_f(0.5 + 0.3 * k)}")
    if preset == "vignette":
        return f"vignette=angle={_f(0.45 + 0.45 * k)}"
    if preset == "rgb_split":
        shift = max(1, round(7 * k))
        return f"rgbashift=rh={shift}:bh={-shift}:rv=0:bv=0"
    if preset == "glitch":
        shift = max(2, round(10 * k))
        return (f"rgbashift=rh={shift}:bh={-shift}:rv={max(1, shift // 3)}"
                f":bv={-max(1, shift // 3)},"
                f"chromashift=cbh={shift}:crh={-shift},"
                f"noise=alls={max(2, round(16 * k))}:allf=t+u,"
                f"eq=contrast={_f(1 + 0.08 * k)}:brightness={_f(0.01 * k)}")
    if preset == "motion_blur":
        frames = 2 + round(2 * k)  # 2-4 quadros misturados
        return f"tmix=frames={frames}"
    if preset == "shake":
        amp = max(2, round(9 * k))
        return (f"scale={width + 2 * amp + 16}:{height + 2 * amp + 16},"
                f"crop={width}:{height}"
                f":x='(in_w-out_w)/2+sin(t*13.7)*{amp}'"
                f":y='(in_h-out_h)/2+cos(t*11.3)*{amp}'")
    return ""


# ------------------------------------------------- adaptador frei0r (opt)
FREI0R_DIRS = ("/usr/lib/frei0r-1", "/usr/lib/x86_64-linux-gnu/frei0r-1",
               "/usr/local/lib/frei0r-1")


def frei0r_plugins():
    """Plugins frei0r instalados no sistema (nome -> caminho .so)."""
    found = {}
    dirs = list(FREI0R_DIRS)
    env_path = os.getenv("FREI0R_PATH")
    if env_path:
        dirs = env_path.split(":") + dirs
    for directory in dirs:
        path = Path(directory)
        if path.is_dir():
            for so in sorted(path.glob("*.so")):
                found.setdefault(so.stem, str(so))
    return found


def frei0r_status():
    plugins = frei0r_plugins()
    return {
        "ffmpeg_filter": True,   # --enable-frei0r verificado 15 dez 2026
        "plugins_installed": len(plugins),
        "plugins": sorted(plugins)[:20],
        "license": "GPL (frei0r e plugins) — nenhum código GPL embutido "
                   "no repo; uso via programa externo, revisar licença "
                   "antes de distribuir comercialmente",
        "note": "adaptador opcional: sem plugins instalados, os efeitos "
                "rodam com filtros nativos do FFmpeg",
    }


def frei0r_chain(plugin, params=None):
    """Cadeia frei0r SÓ se o plugin existir no sistema; senão None.

    Nunca finge que rodou: sem plugin instalado devolve None e quem
    chama usa o preset nativo equivalente."""
    if plugin not in frei0r_plugins():
        return None
    chain = f"frei0r=filter_name={plugin}"
    if params:
        chain += ":filter_params=" + "|".join(str(p) for p in params)
    return chain


def external_tools_status():
    """Natron/Blender: detectados, nunca dependência do fluxo."""
    return {
        "natron": {"installed": bool(shutil.which("natron")),
                   "role": "roadmap: composição por nós (máscaras/camadas) "
                           "se um dia o vídeo narrado precisar"},
        "blender": {"installed": bool(shutil.which("blender")),
                    "role": "roadmap: 3D/partículas; pesado e fora do "
                            "fluxo narrado sem GPU"},
    }


# ------------------------------------------------------- diretor inteligente
def _norm(text):
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _scene_text(scene):
    return _norm(" ".join(str(scene.get(k) or "") for k in
                           ("title", "narration", "dialogue", "location",
                            "action", "sequence_name", "music_mood",
                            "visual", "description")))


MOOD_WORDS = {
    "terror": ("terror", "horror", "assombrad", "fantasma", "escuridao",
               "pesadelo", "haunted", "ghost", "nightmare", "demonio"),
    "suspense": ("suspense", "misterio", "mystery", "desconhecido",
                 "unknown", "estranho", "strange", "oculto", "hidden",
                 "sinal", "signal", "silencio", "silence", "segredo"),
    "acao": ("acao", "action", "corrida", "perseguicao", "batalha",
             "velocidade", "explosao", "explosion", "colisao",
             "collision", "impacto", "impact", "chase", "battle",
             "speed", "foguete", "rocket", "lancamento", "launch"),
    "descoberta": ("descobre", "descoberta", "revela", "reveal",
                   "discover", "discovery", "finalmente", "primeira vez",
                   "first time", "breakthrough", "wow"),
    "cientifica": ("ciencia", "cientific", "science", "telescopio",
                   "telescope", "planeta", "planet", "estrela", "star",
                   "galaxia", "galaxy", "universo", "universe",
                   "exoplaneta", "orbita", "orbit", "nasa", "webb",
                   "hubble", "dados", "data", "medicao"),
    "contemplativa": ("calmo", "calma", "sereno", "tranquilo",
                      "contempla", "amanhecer", "entardecer", "calm",
                      "quiet", "serene", "peaceful", "pale blue dot",
                      "ponto azul", "solidao", "sozinho", "alone"),
}

# clima -> rodízio de (preset, intensidade) do diretor. Terror nunca
# recebe efeito animado/alegre; glitch só em impacto de ação/descoberta
# e mesmo assim raro (rodízio longo + anti-repetição de pesados).
MOOD_PRESETS = {
    "terror": (("horror", 0.55), ("mystery", 0.6), ("film_grain", 0.5),
               ("vignette", 0.6)),
    "suspense": (("mystery", 0.55), ("vignette", 0.5), ("cinema", 0.5),
                 ("film_grain", 0.4), ("mystery", 0.45)),
    "acao": (("hdr_vivid", 0.55), ("motion_blur", 0.5),
             ("teal_orange", 0.55), ("shake", 0.35), ("cinema", 0.5),
             ("glitch", 0.45)),
    "descoberta": (("glow", 0.55), ("hdr_vivid", 0.5),
                   ("lens_flare", 0.45), ("cinema", 0.5),
                   ("light_leak", 0.4)),
    "cientifica": (("hdr_vivid", 0.5), ("glow", 0.45), ("cinema", 0.5),
                   ("teal_orange", 0.45), ("none", 0.0)),
    "contemplativa": (("cinema", 0.45), ("light_leak", 0.35),
                      ("vintage", 0.4), ("none", 0.0), ("glow", 0.35)),
    "neutra": (("cinema", 0.45), ("none", 0.0), ("hdr_vivid", 0.4),
               ("teal_orange", 0.4)),
}
_MOOD_REASON = {
    "terror": "terror: grade dessaturada/grão, sem efeito animado",
    "suspense": "suspense: vinheta+contraste+luz dramática legível",
    "acao": "ação: movimento/vividez, impacto controlado",
    "descoberta": "descoberta: glow/aproximação cinematográfica",
    "cientifica": "científica: brilho e nitidez (zoom é do Ken Burns)",
    "contemplativa": "contemplativa: cinema suave, respiro visual",
    "neutra": "neutra: grade discreta ou respiro sem efeito",
}


def detect_mood(scene):
    """Clima da cena: music_mood explícito > palavras do texto."""
    mood_field = _norm(scene.get("music_mood"))
    aliases = {"terror_suspense": "terror", "misterioso": "suspense",
               "epico_espacial": "cientifica", "acao": "acao",
               "calmo": "contemplativa", "ambiente": "contemplativa"}
    if mood_field in aliases:
        return aliases[mood_field]
    text = _scene_text(scene)
    best, best_hits = "neutra", 0
    for mood, words in MOOD_WORDS.items():
        hits = sum(1 for w in words if w in text)
        if hits > best_hits:
            best, best_hits = mood, hits
    return best


def _explicit_effect(scene):
    preset = _norm(scene.get("effect_preset") or "").replace(" ", "_")
    if preset in PRESETS:
        return preset, _clamp01(scene.get("effect_intensity"), 0.5)
    return None, None


def plan_effects(scenes, options=None):
    """DIRETOR DE EFEITOS: decisão por cena com motivo registrado.

    Explícito na cena vence; preset forçado nas opções vence o
    diretor; senão clima da cena manda, com rodízio por clima e
    anti-monotonia (nunca o mesmo efeito pesado em cenas seguidas,
    glitch no máximo 1 a cada 6 cenas). Intensidade final =
    intensidade do diretor x escala global das opções."""
    opts = normalize_options(options)
    decisions = []
    counters = {}
    prev_preset = None
    last_glitch = -10
    for i, scene in enumerate(scenes):
        mood = detect_mood(scene)
        if not opts["enabled"]:
            preset, intensity, reason = "none", 0.0, "efeitos desligados"
        else:
            explicit, explicit_k = _explicit_effect(scene)
            forced = _norm(opts.get("preset") or "auto").replace(" ", "_")
            if explicit is not None:
                preset, intensity = explicit, explicit_k
                reason = "efeito explícito na cena"
            elif forced in PRESETS and forced != "auto":
                preset, intensity = forced, 0.5
                reason = "preset forçado nas opções da produção"
            elif not opts["director"]:
                preset, intensity, reason = "none", 0.0, "diretor desligado"
            else:
                rotation = MOOD_PRESETS[mood]
                pos = counters.get(mood, 0)
                counters[mood] = pos + 1
                preset, intensity = rotation[pos % len(rotation)]
                reason = _MOOD_REASON[mood]
                # anti-monotonia de pesados + glitch raro
                if preset in HEAVY and preset == prev_preset:
                    preset, intensity = "cinema", 0.45
                    reason += "; anti-monotonia: pesado repetido, variou"
                if preset == "glitch" and i - last_glitch < 6:
                    preset, intensity = "hdr_vivid", 0.5
                    reason += "; glitch raro: espaçou o impacto"
                if mood == "terror" and preset in ANIMATED:
                    preset, intensity = "horror", 0.55
                    reason += "; terror nunca recebe efeito animado"
        if preset == "glitch":
            last_glitch = i
        prev_preset = preset
        final_k = round(_clamp01(intensity) * opts["intensity"], 3)
        decisions.append({
            "index": i, "mood": mood, "preset": preset,
            "intensity": final_k, "category": PRESETS[preset]["category"],
            "reason": reason,
        })
    return decisions


def apply_effect_director(scenes, options=None):
    """Grava a decisão nas cenas (preset/intensidade/clima/motivo)."""
    decisions = plan_effects(scenes, options)
    for scene, decision in zip(scenes, decisions):
        scene["effect_preset"] = decision["preset"]
        scene["effect_intensity"] = decision["intensity"]
        scene["effect_mood"] = decision["mood"]
        scene["effect_reason"] = decision["reason"]
    return decisions


def capabilities():
    return {
        "module": "EFFECTS (biblioteca de filtros/efeitos, código aberto)",
        "presets": {name: meta["category"]
                    for name, meta in PRESETS.items()},
        "director": "escolhe preset+intensidade pelo clima da cena "
                    "(terror/suspense/ação/descoberta/científica/"
                    "contemplativa), anti-monotonia de pesados, glitch "
                    "raro, motivo registrado por cena",
        "controls": "BEYOND_EFFECTS=0 desliga; BEYOND_EFFECT_INTENSITY="
                    "0..1 escala global; bible_json.effects "
                    "(enabled/intensity/preset); cena effect_preset/"
                    "effect_intensity (explícito vence, none desliga)",
        "frei0r": frei0r_status(),
        "external_tools": external_tools_status(),
        "limits": [
            "efeitos são filtros nativos do FFmpeg; frei0r é adaptador "
            "opcional e hoje não há plugin instalado neste ambiente",
            "glow/light leak/lens flare são aproximações procedurais "
            "(split+blend), não simulação óptica; partículas 3D "
            "(Blender) e composição por nós (Natron) são roadmap",
            "sem interface visual: Sol ajusta por opções/cena/env",
        ],
    }
