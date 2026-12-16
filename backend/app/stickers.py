"""Biblioteca de stickers/overlays (pedido do Teilon, 15 dez 2026).

A partir da pesquisa que Teilon trouxe do ChatGPT, filtrado p/ vídeo
narrado (não é um CapCut, sem UI/site — o estúdio é operado pelo Sol):

- Noto Emoji Animation (Google): fonte dos ANIMADOS (GIF com
  transparência). Licença CC BY 4.0 verificada na página oficial
  (googlefonts.github.io/noto-emoji-animation).
- Twemoji (Twitter, Inc. e contribuidores; mantido por
  jdecked/twemoji): fonte dos ESTÁTICOS (SVG). Arte CC BY 4.0,
  verificado no README/LICENSE-GRAPHICS oficiais.
- OpenMoji (CC BY-SA 4.0): FORA por padrão — share-alike pode
  contaminar redistribuição de derivados. Sem adaptador embutido.
- AnimatEmojis: FORA — licença não clara item a item na pesquisa.

CC BY exige atribuição: cada arquivo tem autor/licença/origem no
registro versionado assets/stickers/licenses.json e os créditos da
produção incluem automaticamente a atribuição dos stickers usados
(write_credits -> creditos-stickers.json/.md + bloco p/ descrição).

Agente de stickers ligado aos agentes de retenção: escolhe com
parcimônia (interrogação no gancho/pergunta de reengate, explosão no
impacto, seta/check em destaque, contexto espaço/ciência), teto de
frequência anti-poluição, motivo registrado por cena. Horror/terror:
nada fofo/animado que quebre o clima. Controles: env
BEYOND_STICKERS=0 / BEYOND_STICKER_AGENT=0, bible_json.stickers por
produção, scene["sticker"] força (id ou dict) ou "none" desliga na
cena. Overlay FFmpeg nunca entra na zona da legenda (rodapé).
"""
import json, math, os, re, subprocess, unicodedata
from pathlib import Path

from . import config

ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "stickers"
REGISTRY_PATH = ASSETS_DIR / "licenses.json"

SOURCES = {
    "noto": {
        "name": "Noto Emoji Animation",
        "author": "Google",
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "source_url": "https://googlefonts.github.io/noto-emoji-animation/",
        "attribution": "Animated emoji: Noto Emoji Animation by Google, "
                       "licensed under CC BY 4.0 "
                       "(https://creativecommons.org/licenses/by/4.0/). "
                       "Source: https://googlefonts.github.io/"
                       "noto-emoji-animation/",
    },
    "twemoji": {
        "name": "Twemoji",
        "author": "Twitter, Inc and other contributors",
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "source_url": "https://github.com/jdecked/twemoji",
        "attribution": "Emoji graphics: Twemoji, Copyright Twitter, Inc "
                       "and other contributors, licensed under CC BY 4.0 "
                       "(https://creativecommons.org/licenses/by/4.0/). "
                       "Source: https://github.com/jdecked/twemoji",
    },
}

# id, codepoint, categoria, animado (Noto GIF), palavras-chave PT/EN
_ITEMS = [
    # reações
    ("astonished", "1f632", "reacao", True,
     "surpresa espanto surpreso astonished surprised shock choque"),
    ("thinking", "1f914", "reacao", True,
     "pensando duvida pergunta thinking question wonder"),
    ("exploding_head", "1f92f", "reacao", True,
     "explosao cabeca mente exploding head mind blown incrivel"),
    ("scream", "1f631", "reacao", True,
     "grito medo susto scream fear scared"),
    ("eyes", "1f440", "reacao", True,
     "olhos olhando veja eyes look watch atencao"),
    ("brain", "1f9e0", "reacao", True,
     "cerebro mente inteligencia brain mind intelligence"),
    ("thumbs_up", "1f44d", "reacao", True,
     "joinha aprovado certo thumbs up like ok"),
    # espaço/ciência
    ("rocket", "1f680", "espaco", True,
     "foguete lancamento rocket launch espaco space"),
    ("alien", "1f47d", "espaco", True,
     "alien extraterrestre ovni alien extraterrestrial ufo vida"),
    ("flying_saucer", "1f6f8", "espaco", True,
     "disco voador ovni flying saucer ufo nave"),
    ("star", "2b50", "espaco", True,
     "estrela star brilho destaque"),
    ("ringed_planet", "1fa90", "espaco", False,
     "planeta saturno aneis planet saturn rings"),
    ("telescope", "1f52d", "espaco", False,
     "telescopio observatorio telescope observatory astronomia"),
    ("satellite", "1f6f0", "espaco", False,
     "satelite satellite orbita orbit sonda probe"),
    ("earth", "1f30d", "espaco", True,
     "terra planeta earth planet mundo world"),
    ("crescent_moon", "1f319", "espaco", False,
     "lua crescente moon crescent noite night"),
    ("sun", "2600", "espaco", False,
     "sol sun estrela solar"),
    ("milky_way", "1f30c", "espaco", False,
     "via lactea galaxia milky way galaxy universo universe"),
    ("comet", "2604", "espaco", False,
     "cometa comet meteoro meteor chuva"),
    ("dna", "1f9ec", "ciencia", False,
     "dna genetica vida dna genetics life evolucao"),
    ("microscope", "1f52c", "ciencia", False,
     "microscopio ciencia microscope science pesquisa"),
    ("atom", "269b", "ciencia", False,
     "atomo atom fisica physics energia energy"),
    ("wave", "1f30a", "ciencia", False,
     "onda oceano mar wave ocean sea agua"),
    # destaques/elementos gráficos
    ("arrow_right", "27a1", "destaque", False,
     "seta direita arrow right aponta destaque"),
    ("circle", "2b55", "destaque", False,
     "circulo circle destaque marca"),
    ("sparkles", "2728", "destaque", True,
     "brilho magia sparkles shine destaque descoberta"),
    ("check", "2705", "destaque", False,
     "check certo confirmado check correct confirmado"),
    ("cross", "274c", "destaque", False,
     "x errado cruz cross wrong nao"),
    ("question", "2753", "destaque", True,
     "interrogacao pergunta misterio question mystery duvida"),
    ("exclamation", "2757", "destaque", True,
     "exclamacao atencao alerta exclamation attention alert"),
    ("fire", "1f525", "destaque", True,
     "fogo chama fire flame quente hot impacto"),
    ("zap", "26a1", "destaque", True,
     "raio energia eletricidade zap lightning energy sinal"),
    ("collision", "1f4a5", "destaque", True,
     "explosao impacto colisao collision explosion impact boom"),
    ("bulb", "1f4a1", "destaque", False,
     "lampada ideia bulb idea descoberta insight"),
    ("magnifier", "1f50d", "destaque", False,
     "lupa busca procura magnifier search find investigacao"),
    ("target", "1f3af", "destaque", False,
     "alvo objetivo target goal foco"),
    ("bell", "1f514", "destaque", False,
     "sino notificacao bell notification inscreva subscribe"),
    # balões
    ("speech_balloon", "1f4ac", "balao", False,
     "balao fala conversa speech balloon talk dialogo"),
    ("thought_balloon", "1f4ad", "balao", False,
     "balao pensamento thought balloon pensando ideia"),
]

DEFAULT_OPTIONS = {
    "enabled": True,
    "agent": True,               # escolha automática (retenção)
    "min_gap_seconds": 35.0,     # teto de frequência anti-poluição
    "duration_seconds": 2.6,     # tempo de cada sticker na tela
    "size_ratio": 0.13,          # largura = fração da largura do vídeo
    "opacity": 0.95,
    "animation": "pop",          # pop | fade | slide | none
    "position": "top_right",
}

_ENV_FLAGS = {"enabled": "BEYOND_STICKERS", "agent": "BEYOND_STICKER_AGENT"}

HORROR_WORDS = ("horror", "terror", "medo", "assombra", "fantasma",
                "ghost", "haunted", "creepy", "sinistro", "dark horror")
IMPACT_WORDS = ("wow", "explos", "impacto", "impact", "colis",
                "collision", "boom", "supernova", "revela", "reveal",
                "descoberta", "discovery", "finalmente", "finally",
                "nunca", "never", "impossivel", "impossible",
                "segredo", "secret")
# contexto -> sticker (só com teto de frequência e clima compatível)
CONTEXT_RULES = [
    (("foguete", "rocket", "lancamento", "launch"), "rocket"),
    (("alien", "extraterrestre", "ovni", "ufo"), "alien"),
    (("telescopio", "telescope", "observatorio", "observatory"),
     "telescope"),
    (("satelite", "satellite", "sonda", "probe", "voyager"), "satellite"),
    (("sinal", "signal", "radio"), "zap"),
    (("fogo", "fire", "chama", "flame", "vulcao", "volcano"), "fire"),
    (("cerebro", "brain", "mente", "mind", "inteligencia",
      "intelligence"), "brain"),
    (("oceano", "ocean", "mar profundo", "deep sea"), "wave"),
    (("dna", "genetica", "genetics", "evolucao", "evolution"), "dna"),
    (("terra", "earth"), "earth"),
    (("lua", "moon"), "crescent_moon"),
    (("galaxia", "galaxy", "via lactea", "milky way"), "milky_way"),
    (("planeta", "planet", "exoplaneta", "exoplanet"), "ringed_planet"),
    (("estrela", "star"), "star"),
    (("cometa", "comet", "meteoro", "meteor"), "comet"),
]

POSITIONS = ("top_right", "top_left", "center_right", "center_left",
             "above_caption_right", "above_caption_left")
ANIMATIONS = ("pop", "fade", "slide", "none")


def normalize_options(raw=None):
    """Opções efetivas: padrão -> env (0 desliga) -> produção (raw)."""
    opts = dict(DEFAULT_OPTIONS)
    for key, env in _ENV_FLAGS.items():
        if os.getenv(env) == "0":
            opts[key] = False
    if os.getenv("BEYOND_STICKER_MIN_GAP"):
        try:
            opts["min_gap_seconds"] = float(
                os.environ["BEYOND_STICKER_MIN_GAP"])
        except ValueError:
            pass
    if isinstance(raw, dict):
        for key, value in raw.items():
            if key in opts:
                opts[key] = value
    if not opts["enabled"]:
        opts["agent"] = False
    return opts


def _norm(text):
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def asset_path(item, animated=None):
    """Arquivo local do sticker (GIF animado Noto ou SVG Twemoji)."""
    if animated is None:
        animated = item["animated"]
    if animated:
        return ASSETS_DIR / "noto" / f"{item['id']}.gif"
    return ASSETS_DIR / "twemoji" / f"{item['id']}.svg"


_CATALOG_CACHE = None


def catalog():
    """Catálogo curado com metadados e disponibilidade local.

    Cacheado no processo: o plano de 120 cenas chamava get() por
    candidato e cada chamada refazia stat de 57 arquivos (~1,0 s
    medidos). Devolve cópias p/ ninguém mutar o cache."""
    global _CATALOG_CACHE
    if _CATALOG_CACHE is not None:
        return [dict(item) for item in _CATALOG_CACHE]
    out = []
    for sid, codepoint, category, animated, keywords in _ITEMS:
        item = {"id": sid, "codepoint": codepoint, "category": category,
                "animated": animated,
                "keywords": keywords.split(),
                "source": "noto" if animated else "twemoji"}
        item["file"] = str(asset_path(item).relative_to(ASSETS_DIR))
        item["available"] = asset_path(item).exists()
        # estático Twemoji existe p/ todos (fallback sem animação)
        item["static_file"] = f"twemoji/{sid}.svg"
        item["static_available"] = asset_path(item, False).exists()
        out.append(item)
    _CATALOG_CACHE = out
    return [dict(item) for item in out]


def get(sticker_id):
    catalog()  # garante o cache
    for item in _CATALOG_CACHE:
        if item["id"] == sticker_id:
            return dict(item)
    return None


def search(query="", category=None):
    """Busca por palavra-chave PT/EN (sem acento) e/ou categoria."""
    terms = _norm(query).split()
    out = []
    for item in catalog():
        if category and item["category"] != category:
            continue
        hay = _norm(" ".join([item["id"].replace("_", " "),
                              item["category"]] + item["keywords"]))
        if all(term in hay for term in terms):
            out.append(item)
    return out


def registry():
    """Registro de licenças versionado (autor/licença/origem/arquivo)."""
    if REGISTRY_PATH.exists():
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return {"sources": SOURCES, "files": []}


# ------------------------------------------------------------------ agente
def _scene_text(scene):
    return _norm(" ".join(str(scene.get(k) or "") for k in
                           ("title", "narration", "dialogue", "location",
                            "action", "sequence_name", "music_mood",
                            "prompt")))


def _is_horror(scene):
    mood = _norm(scene.get("music_mood") or "")
    return any(w in mood for w in ("horror", "terror")) or \
        any(w in _scene_text(scene) for w in HORROR_WORDS)


def _starts(scenes):
    starts, t = [], 0.0
    for scene in scenes:
        starts.append(round(t, 3))
        t += float(scene.get("duration_seconds") or 0)
    return starts, round(t, 3)


def plan_stickers(scenes, retention_plan=None, options=None, title=""):
    """Plano do agente de stickers (não altera as cenas).

    Parcimônia: no máximo 1 sticker por cena e 1 a cada
    min_gap_seconds (forçados por cena contam p/ o teto, mas nunca
    são bloqueados). Prioridade: forçado > gancho > reengate >
    impacto > destaque de número > contexto. Horror: sem automático.
    """
    opts = normalize_options(options)
    starts, total = _starts(scenes)
    plan = {"enabled": bool(opts["enabled"]), "options": opts,
            "total_seconds": total, "events": [], "skipped": []}
    if not scenes or not opts["enabled"]:
        return plan
    candidates = []  # (prioridade, at, evento)

    def add(priority, at, scene_index, sticker_id, reason, **over):
        item = get(sticker_id)
        if item is None:
            plan["skipped"].append({"scene_index": scene_index,
                                    "sticker": sticker_id,
                                    "reason": "sticker fora do catálogo"})
            return
        dur = float(over.pop("duration_seconds",
                             opts["duration_seconds"]))
        position_forced = "position" in over
        event = {
            "sticker": sticker_id, "scene_index": scene_index,
            "at_seconds": round(max(0.0, at), 3),
            "end_seconds": round(min(total, max(0.0, at) + dur), 3),
            "duration_seconds": dur,
            "position": over.pop("position", opts["position"]),
            # posição forçada na cena é respeitada pelo posicionamento
            # inteligente (smart_placement.py); a do agente, não
            "position_forced": position_forced,
            "size_ratio": float(over.pop("size_ratio",
                                         opts["size_ratio"])),
            "opacity": float(over.pop("opacity", opts["opacity"])),
            "rotation": float(over.pop("rotation", 0.0)),
            "animation": over.pop("animation", opts["animation"]),
            "animated": bool(over.pop("animated", item["animated"])),
            "reason": reason, "source": item["source"],
        }
        event.update(over)
        candidates.append((priority, event["at_seconds"], event))

    # forçados/desligados por cena (decisão do Sol/Teilon vence o agente)
    forced_scenes = set()
    for i, scene in enumerate(scenes):
        raw = scene.get("sticker")
        if raw in (None, "", False):
            continue
        forced_scenes.add(i)
        if raw == "none":
            continue
        if isinstance(raw, dict):
            sid = raw.get("id") or raw.get("sticker")
            over = {k: v for k, v in raw.items()
                    if k not in ("id", "sticker")}
            at = starts[i] + float(over.pop("offset_seconds", 0.4))
            add(0, at, i, sid, "forçado na cena", **over)
        else:
            add(0, starts[i] + 0.4, i, str(raw), "forçado na cena")

    if opts["agent"]:
        popups = (retention_plan or {}).get("popups", [])
        # gancho: interrogação (pergunta) ou brilho (promessa) na abertura
        if scenes and 0 not in forced_scenes and not _is_horror(scenes[0]):
            first = str(scenes[0].get("narration") or
                        scenes[0].get("dialogue") or "")
            sid = "question" if ("?" in first or "?" in (title or "")) \
                else "sparkles"
            add(1, 0.4, 0, sid, "gancho: abertura (retenção 0:00–0:30)")
        # reengate: pergunta retórica do agente de ritmo
        for popup in popups:
            if popup.get("kind") != "question":
                continue
            idx = popup.get("scene_index", 0)
            if idx in forced_scenes or _is_horror(scenes[idx]):
                continue
            add(2, popup["at_seconds"], idx, "thinking",
                "reengate: pergunta retórica (agente de ritmo)")
        # impacto/revelação e contexto por cena
        for i, scene in enumerate(scenes):
            if i in forced_scenes or _is_horror(scene):
                continue
            text = _scene_text(scene)
            if any(w in text for w in IMPACT_WORDS):
                add(3, starts[i] + 0.5, i, "collision",
                    "impacto/revelação na cena")
                continue
            for words, sid in CONTEXT_RULES:
                if any(re.search(rf"\b{re.escape(_norm(w))}\b", text)
                       for w in words):
                    add(5, starts[i] + 0.5, i, sid,
                        f"contexto da cena ({words[0]})")
                    break
        # destaque de número: check discreto (prioridade baixa)
        for popup in popups:
            if popup.get("kind") != "number":
                continue
            idx = popup.get("scene_index", 0)
            if idx in forced_scenes or _is_horror(scenes[idx]):
                continue
            add(4, popup["at_seconds"], idx, "check",
                "destaque de número forte")

    # teto de frequência + 1 por cena (forçado nunca é bloqueado)
    candidates.sort(key=lambda c: (c[0], c[1]))
    accepted, used_scenes, last_at = [], set(), -1e9
    for priority, at, event in candidates:
        if event["scene_index"] in used_scenes and priority > 0:
            plan["skipped"].append({**event, "skip_reason":
                                    "já há sticker na cena"})
            continue
        if priority > 0 and at - last_at < opts["min_gap_seconds"]:
            plan["skipped"].append({**event, "skip_reason":
                                    "teto de frequência "
                                    f"({opts['min_gap_seconds']:.0f}s)"})
            continue
        accepted.append(event)
        used_scenes.add(event["scene_index"])
        last_at = max(last_at, at)
    plan["events"] = sorted(accepted, key=lambda e: e["at_seconds"])
    plan["credits"] = credits_for(plan["events"])
    return plan


def apply_stickers(scenes, retention_plan=None, options=None, title=""):
    """Plano + motivo registrado em scene['sticker_plan']."""
    plan = plan_stickers(scenes, retention_plan, options, title=title)
    for event in plan["events"]:
        idx = event["scene_index"]
        if idx < len(scenes):
            scenes[idx]["sticker_plan"] = {
                "sticker": event["sticker"],
                "at_seconds": event["at_seconds"],
                "reason": event["reason"],
            }
    return plan


# ---------------------------------------------------------------- créditos
def credits_for(events):
    """Atribuição CC BY dos stickers usados, agrupada por fonte."""
    used = {}
    for event in events or []:
        item = get(event["sticker"])
        if item:
            used.setdefault(item["source"], set()).add(item["id"])
    lines, detail = [], []
    for source in sorted(used):
        info = SOURCES[source]
        lines.append(info["attribution"])
        detail.append({"source": source, "name": info["name"],
                       "author": info["author"],
                       "license": info["license"],
                       "license_url": info["license_url"],
                       "source_url": info["source_url"],
                       "stickers": sorted(used[source]),
                       "attribution": info["attribution"]})
    return {"lines": lines, "sources": detail,
            "text_block": "\n".join(lines)}


def write_credits(workdir, plan):
    """Salva creditos-stickers.json/.md junto à produção."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    credits = plan.get("credits") or credits_for(plan.get("events", []))
    payload = {"events": plan.get("events", []), "credits": credits}
    json_path = workdir / "creditos-stickers.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False,
                                    indent=2), encoding="utf-8")
    lines = ["# Créditos de stickers (CC BY 4.0)", ""]
    if plan.get("events"):
        for event in plan["events"]:
            lines.append(
                f"- {event['at_seconds']:.1f}s cena "
                f"{event['scene_index'] + 1}: {event['sticker']} "
                f"({event['source']}) — {event['reason']}")
        lines += ["", "## Bloco p/ descrição do vídeo", "",
                  credits["text_block"]]
    else:
        lines.append("Nenhum sticker usado nesta produção.")
    md_path = workdir / "creditos-stickers.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


# ------------------------------------------------------------- overlay FFmpeg
def _position_expr(position, width, height, animation, start, end,
                   rect=None):
    """x/y do overlay fora da zona da legenda (rodapé ~16%).

    rect normalizado (smart_placement.py) vence a posição nomeada:
    é a coordenada exata que desviou do objeto principal."""
    margin_x = max(12, int(width * 0.035))
    margin_y = max(12, int(height * 0.05))
    caption_zone = int(height * 0.16)
    left = str(margin_x)
    right = f"W-w-{margin_x}"
    top = str(margin_y)
    center = "(H-h)/2"
    above_caption = f"H-h-{caption_zone}"
    table = {
        "top_right": (right, top), "top_left": (left, top),
        "center_right": (right, center), "center_left": (left, center),
        "above_caption_right": (right, above_caption),
        "above_caption_left": (left, above_caption),
    }
    if rect:
        x, y = str(int(rect[0] * width)), str(int(rect[1] * height))
        side_right = rect[0] + rect[2] / 2 > 0.5
    else:
        x, y = table.get(position, table["top_right"])
        side_right = "right" in position
    if animation == "slide":
        # entra deslizando da borda mais próxima em 0,35s
        slide = f"min(1,(t-{start:.3f})/0.35)"
        if side_right:
            x = f"({x})+(w+{margin_x})*(1-{slide})"
        else:
            x = f"({x})-(w+{margin_x})*(1-{slide})"
    return x, y


def overlay_filtergraph(events, width, height, extra_filter=None):
    """filter_complex dos stickers sobre [0:v] -> [v]. Entradas 1..N.

    GIF animado em loop, SVG/PNG rasterizado pelo FFmpeg (librsvg),
    tamanho/rotação/opacidade/duração e entrada/saída pop/fade/slide.
    """
    chains, current = [], "[0:v]"
    for n, event in enumerate(events, start=1):
        start, end = event["at_seconds"], event["end_seconds"]
        dur = max(0.1, end - start)
        size = max(24, int(width * float(event["size_ratio"])))
        # setpts primeiro: fade/pop usam o tempo absoluto do vídeo
        steps = [f"[{n}:v]setpts=PTS+{start:.3f}/TB,format=rgba",
                 f"scale={size}:-1"]
        if event.get("rotation"):
            rad = math.radians(float(event["rotation"]))
            steps.append(f"rotate={rad:.4f}:c=none:ow=rotw({rad:.4f})"
                         f":oh=roth({rad:.4f})")
        if event.get("animation") == "pop":
            # escala 60% -> 100% nos primeiros 0,25s (eval por frame)
            steps.append(
                f"scale=w='iw*(0.6+0.4*min(1,max(0,(t-{start:.3f})"
                f"/0.25)))':h='ih*(0.6+0.4*min(1,max(0,(t-{start:.3f})"
                f"/0.25)))':eval=frame")
        opacity = min(1.0, max(0.0, float(event["opacity"])))
        if opacity < 1.0:
            steps.append(f"colorchannelmixer=aa={opacity:.3f}")
        fade = min(0.3, dur / 4)
        steps.append(f"fade=t=in:st={start:.3f}:d={fade:.3f}:alpha=1")
        steps.append(f"fade=t=out:st={max(start, end - fade):.3f}"
                     f":d={fade:.3f}:alpha=1")
        chains.append(",".join(steps) + f"[stk{n}]")
        placement = event.get("placement") or {}
        x, y = _position_expr(event["position"], width, height,
                              event.get("animation"), start, end,
                              rect=placement.get("rect"))
        chains.append(
            f"{current}[stk{n}]overlay=x='{x}':y='{y}'"
            f":enable='between(t,{start:.3f},{end:.3f})'"
            f":eof_action=pass[ov{n}]")
        current = f"[ov{n}]"
    # extra_filter (ex.: ass da legenda) na MESMA cadeia: 1 re-encode
    # em vez de 2 (medido: overlay 4,9 s + queima 4,3 s por 12 s)
    tail = f"{extra_filter}," if extra_filter else ""
    chains.append(f"{current}{tail}format=yuv420p[v]")
    return ";".join(chains)


def _input_args(event):
    item = get(event["sticker"])
    path = asset_path(item, bool(event.get("animated")))
    if not path.exists():  # fallback estático Twemoji
        path = asset_path(item, False)
    if path.suffix.lower() == ".gif":
        return ["-stream_loop", "-1", "-i", str(path)]
    return ["-loop", "1", "-i", str(path)]


def apply_overlays(input_path, output_path, events, width, height,
                   extra_filter=None):
    """Queima os stickers no vídeo (áudio copy). Sem eventos = copy.

    extra_filter (ASS da legenda) entra na mesma cadeia quando há
    sticker E legenda: um re-encode só."""
    input_path, output_path = Path(input_path), Path(output_path)
    if not events and not extra_filter:
        if input_path.resolve() != output_path.resolve():
            import shutil
            shutil.copyfile(input_path, output_path)
        return output_path
    if not events:  # só o filtro extra (legenda sem sticker)
        cmd = [config.FFMPEG, "-y", "-v", "error", "-i", str(input_path),
               "-vf", extra_filter, "-c:v", "libx264", "-preset",
               "veryfast", "-crf", "20", "-c:a", "copy",
               "-movflags", "+faststart", str(output_path)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not output_path.exists():
            raise RuntimeError(f"Filtro extra falhou: {r.stderr[-800:]}")
        return output_path
    cmd = [config.FFMPEG, "-y", "-v", "error", "-i", str(input_path)]
    for event in events:
        cmd += _input_args(event)
    cmd += ["-filter_complex",
            overlay_filtergraph(events, width, height,
                                extra_filter=extra_filter),
            "-map", "[v]", "-map", "0:a?", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "20", "-c:a", "copy",
            "-movflags", "+faststart", str(output_path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not output_path.exists():
        raise RuntimeError(f"Overlay de stickers falhou: "
                           f"{r.stderr[-800:]}")
    return output_path


def capabilities():
    items = catalog()
    return {
        "module": "STICKERS (biblioteca curada + agente de retenção)",
        "sources": {key: {k: v for k, v in info.items()
                          if k != "attribution"}
                    for key, info in SOURCES.items()},
        "excluded": {
            "openmoji": "CC BY-SA 4.0 — share-alike pode contaminar "
                        "redistribuição; fora por padrão, sem adaptador",
            "animatemojis": "licença não clara item a item; fora até "
                            "verificação de licença de cada arquivo",
        },
        "catalog": {
            "total": len(items),
            "animated": sum(1 for i in items if i["animated"]),
            "available": sum(1 for i in items if i["available"]),
            "categories": sorted({i["category"] for i in items}),
            "search": "GET /api/stickers/catalog?q=foguete (PT/EN)",
        },
        "agent": "parcimônia ligada à retenção: interrogação no "
                 "gancho, pensando no reengate, explosão no impacto, "
                 "check em número forte, contexto espaço/ciência; "
                 "teto de frequência, 1 por cena, horror sem "
                 "sticker fofo/animado, motivo por cena",
        "overlay": "FFmpeg: posição fora da zona da legenda, tamanho, "
                   "rotação, opacidade, duração, pop/fade/slide, GIF "
                   "animado em loop e SVG rasterizado (librsvg)",
        "credits": "CC BY: atribuição automática dos usados em "
                   "creditos-stickers.json/.md junto à produção",
        "controls": "BEYOND_STICKERS=0 / BEYOND_STICKER_AGENT=0; "
                    "bible_json.stickers por produção; scene['sticker'] "
                    "força id/dict ou 'none' desliga na cena",
        "limits": [
            "conjunto curado pequeno (dezenas), não milhares: só o "
            "útil p/ vídeo narrado",
            "GIF animado do Noto em loop; WebP animado não é "
            "decodificado pelo FFmpeg daqui",
            "sticker não substitui imagem certa nem retenção real; "
            "excesso polui — por isso o teto de frequência",
        ],
    }
