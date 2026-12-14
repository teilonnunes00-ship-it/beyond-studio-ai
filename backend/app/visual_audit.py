"""AUDITORIA VISUAL — confere imagem escolhida contra a narração da cena.

Roda ANTES de renderizar (sem GPU, custo US$0, só vídeo narrado):
1. Extrai o objeto/tema esperado da narração (dicionário PT/EN de objetos
   espaciais e de natureza; padrões de normalização herdados de
   ``visual_ai.py`` — ``_norm`` idêntico, sem import para não criar ciclo,
   já que ``visual_ai.plan_visuals`` chama este módulo).
2. Compara com a evidência do candidato: título, nome de arquivo, tags,
   descrição, alt, URL/página e origem.
3. Veredito por cena:
   - ``ok``        — objeto esperado aparece na evidência do candidato;
   - ``bloqueado`` — conflito forte: a evidência mostra outro objeto do
                     mesmo grupo exclusivo (ex.: narração fala do Sol e a
                     imagem é da Lua) e nenhum objeto esperado aparece;
   - ``aviso``     — sem evidência suficiente para confirmar nem negar
                     (metadado pobre, ex.: "Cena 01.jpg" do banco Drive).

Sinal visual local leve (opcional): se o candidato tiver arquivo local,
estatísticas de cor/brilho via PIL (disco pálido/cinza vs laranja/quente,
azul de oceano etc.) entram como SINAL FRACO declarado — nunca bloqueiam
sozinhas, nunca promovem ``aviso`` a ``ok``; no máximo rebaixam ``ok``
para ``aviso`` quando a cor contradiz fortemente o metadado.

Limite honesto: não há modelo de visão grande local aqui; metadados podem
mentir (título errado no banco passa como ``ok``) e a auditoria não
enxerga a imagem de verdade. Ela pega a troca grosseira (Sol/Lua,
Júpiter/Saturno, baleia/tubarão) e marca o resto para o storyboard.
"""
import os
import re
import unicodedata

# canonical -> (rótulo PT, aliases normalizados PT/EN)
# Aliases casam por fronteira de palavra no texto normalizado (sem acento),
# então "sol" não casa dentro de "solar" nem "mar" dentro de "marte".
OBJECTS = {
    "sol": ("Sol", ["sol", "sun", "solar flare", "erupcao solar",
                    "corona solar", "sunrise", "sunset", "nascer do sol",
                    "por do sol", "sunspot", "mancha solar"]),
    "lua": ("Lua", ["lua", "moon", "lunar", "moonlight", "luar",
                    "lua cheia", "full moon", "crescent moon",
                    "lua crescente", "superlua", "supermoon"]),
    "terra": ("Terra", ["terra", "earth", "planeta terra", "pale blue dot",
                        "ponto azul palido", "blue marble"]),
    "marte": ("Marte", ["marte", "mars", "planeta vermelho", "red planet"]),
    "venus": ("Vênus", ["venus"]),
    "jupiter": ("Júpiter", ["jupiter", "grande mancha vermelha",
                            "great red spot"]),
    "saturno": ("Saturno", ["saturno", "saturn", "aneis de saturno",
                            "saturn rings"]),
    "mercurio": ("Mercúrio", ["mercurio", "mercury planet"]),
    "urano": ("Urano", ["urano", "uranus"]),
    "netuno": ("Netuno", ["netuno", "neptune"]),
    "buraco_negro": ("buraco negro", ["buraco negro", "black hole",
                                      "horizonte de eventos",
                                      "event horizon", "sagittarius a",
                                      "sagitario a"]),
    "galaxia": ("galáxia", ["galaxia", "galaxy", "galaxias", "galaxies",
                            "andromeda"]),
    "via_lactea": ("Via Láctea", ["via lactea", "milky way"]),
    "nebulosa": ("nebulosa", ["nebulosa", "nebula", "nebulae"]),
    "supernova": ("supernova", ["supernova", "explosao de estrela",
                                "star explosion", "supernova remnant"]),
    "estrela": ("estrela", ["estrela", "estrelas", "star", "stars",
                            "starfield", "campo de estrelas"]),
    "planeta": ("planeta", ["planeta", "planetas", "planet", "planets",
                            "exoplaneta", "exoplanet", "exoluas",
                            "exomoon"]),
    "cometa": ("cometa", ["cometa", "comet"]),
    "meteoro": ("meteoro/chuva de meteoros",
                ["meteoro", "meteoros", "meteor", "meteor shower",
                 "chuva de meteoros", "estrela cadente", "shooting star",
                 "geminideas", "geminids", "ursideas", "ursids",
                 "perseidas", "perseids"]),
    "asteroide": ("asteroide", ["asteroide", "asteroid", "bennu"]),
    "eclipse": ("eclipse", ["eclipse"]),
    "aurora": ("aurora", ["aurora", "aurora boreal", "northern lights",
                          "aurora austral"]),
    "constelacao": ("constelação", ["constelacao", "constellation"]),
    "telescopio": ("telescópio", ["telescopio", "telescope", "webb",
                                  "hubble", "james webb"]),
    "foguete": ("foguete", ["foguete", "rocket", "lancamento de foguete",
                            "rocket launch"]),
    "oceano": ("oceano/mar", ["oceano", "ocean", "mar", "sea",
                              "submarino", "underwater", "fundo do mar",
                              "deep sea", "abismo", "abyss"]),
    "baleia": ("baleia", ["baleia", "whale", "baleia azul", "blue whale",
                          "jubarte", "humpback"]),
    "tubarao": ("tubarão", ["tubarao", "shark"]),
    "golfinho": ("golfinho", ["golfinho", "dolphin"]),
    "tartaruga": ("tartaruga marinha", ["tartaruga", "sea turtle",
                                        "turtle"]),
    "peixe": ("peixe/cardume", ["peixe", "peixes", "fish", "cardume",
                                "school of fish"]),
    "recife": ("recife de coral", ["recife", "reef", "coral", "corais"]),
    "vulcao": ("vulcão", ["vulcao", "volcano", "erupcao vulcanica",
                          "lava"]),
    "floresta": ("floresta", ["floresta", "forest", "selva", "jungle",
                              "amazonia", "amazon rainforest"]),
    "montanha": ("montanha", ["montanha", "mountain", "montanhas",
                              "mountains", "pico", "peak"]),
    "deserto": ("deserto", ["deserto", "desert", "duna", "dunas", "dune",
                            "dunes"]),
    "gelo": ("gelo/neve", ["gelo", "ice", "neve", "snow", "iceberg",
                           "glaciar", "glacier", "antartida",
                           "antarctica", "artico", "arctic"]),
    "tempestade": ("tempestade", ["tempestade", "storm", "raio",
                                  "relampago", "lightning",
                                  "thunderstorm", "furacao", "hurricane",
                                  "tornado"]),
    "rio": ("rio/cachoeira", ["rio", "river", "cachoeira", "waterfall"]),
    "praia": ("praia", ["praia", "beach"]),
    "ilha": ("ilha", ["ilha", "island"]),
    "cidade": ("cidade", ["cidade", "city", "urbano", "urban",
                          "arranha ceu", "skyscraper"]),
    "passaro": ("pássaro", ["passaro", "passaros", "bird", "birds",
                            "aguia", "eagle", "coruja", "owl"]),
    "leao": ("leão", ["leao", "lion"]),
}

# Compatibilidade: imagem do objeto da direita também ilustra o da esquerda
# (genérico -> específico, ou fenômeno que envolve o corpo).
COMPATIBLE = {
    "estrela": {"sol", "supernova", "via_lactea", "constelacao"},
    "planeta": {"terra", "marte", "venus", "jupiter", "saturno",
                "mercurio", "urano", "netuno"},
    "galaxia": {"via_lactea"},
    "via_lactea": {"galaxia", "estrela"},
    "supernova": {"estrela", "nebulosa"},
    "eclipse": {"sol", "lua", "terra"},
    "aurora": {"terra"},
    "constelacao": {"estrela", "via_lactea"},
    "meteoro": {"asteroide"},
    "asteroide": {"meteoro"},
    "oceano": {"recife"},
    "recife": {"oceano"},
}

# Grupos exclusivos: dentro do grupo, um objeto NÃO ilustra o outro —
# detectado outro membro (sem nenhum esperado/compatível) = conflito forte.
EXCLUSIVE_GROUPS = [
    {"sol", "lua", "terra", "marte", "venus", "jupiter", "saturno",
     "mercurio", "urano", "netuno", "buraco_negro", "galaxia", "via_lactea",
     "nebulosa", "supernova", "estrela", "planeta", "cometa", "meteoro",
     "asteroide", "eclipse", "aurora", "constelacao"},
    {"baleia", "tubarao", "golfinho", "tartaruga", "peixe", "passaro",
     "leao"},
    {"oceano", "floresta", "montanha", "deserto", "gelo", "cidade",
     "praia", "ilha", "rio", "vulcao", "recife"},
]
_GROUP_OF = {}
for _group in EXCLUSIVE_GROUPS:
    for _obj in _group:
        _GROUP_OF.setdefault(_obj, set()).update(_group)


def _norm(text) -> str:
    """Mesma normalização de visual_ai._norm (sem acento, minúsculas)."""
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _find_objects(text: str):
    """Objetos presentes no texto, na ordem da primeira aparição.

    Retorna lista de (canonical, alias_casado). Alias mais longo primeiro
    para "buraco negro" vencer "negro" solto e "lua cheia" vencer "lua".
    """
    norm = " " + re.sub(r"[^a-z0-9]+", " ", _norm(text)) + " "
    hits = []
    for canonical, (_label, aliases) in OBJECTS.items():
        best = None
        for alias in sorted(aliases, key=len, reverse=True):
            pos = norm.find(f" {alias} ")
            if pos >= 0:
                if best is None or pos < best[0]:
                    best = (pos, alias)
        if best:
            hits.append((best[0], canonical, best[1]))
    hits.sort()
    return [(canonical, alias) for _pos, canonical, alias in hits]


def expected_objects(narration: str):
    """Objetos/temas que a narração pede, em ordem de aparição."""
    return [canonical for canonical, _alias in _find_objects(narration)]


def _candidate_text(candidate: dict) -> str:
    """Evidência textual do candidato: nome/tags/descrição/origem/URL."""
    if not isinstance(candidate, dict):
        return ""
    parts = []
    for field in ("title", "name", "filename", "file_name", "description",
                  "desc", "alt", "caption", "attribution", "page", "url",
                  "thumb", "source", "creator"):
        value = candidate.get(field)
        if value:
            parts.append(str(value))
    tags = candidate.get("tags") or candidate.get("keywords")
    if isinstance(tags, (list, tuple)):
        parts.extend(str(t) for t in tags)
    elif tags:
        parts.append(str(tags))
    # slug de URL/arquivo: "full-moon_night.jpg" -> "full moon night jpg"
    return " ".join(parts)


def detected_objects(candidate) -> list:
    """Objetos que a evidência do candidato indica, em ordem de aparição."""
    if not candidate:
        return []
    return [canonical for canonical, _alias
            in _find_objects(_candidate_text(candidate))]


def _label(canonical: str) -> str:
    return OBJECTS.get(canonical, (canonical,))[0]


def _search_hint(canonical: str) -> str:
    """Termo de busca EN sugerido para trocar a imagem."""
    aliases = OBJECTS.get(canonical, (canonical, [canonical]))[1]
    english = [a for a in aliases if a.isascii() and a != canonical]
    return english[0] if english else canonical


# ------------------------------------------------- sinal visual fraco (PIL)
def color_signal(path):
    """Estatísticas de cor/brilho de arquivo local, ou None.

    Sinal FRACO declarado: cor média não identifica objeto (um pôr do sol
    sobre o mar e uma Lua laranja de horizonte se parecem em estatística).
    Serve só para levantar suspeita, nunca como certeza.
    """
    if not path or not os.path.isfile(str(path)):
        return None
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        with Image.open(path) as img:
            raw = img.convert("RGB").resize((64, 64)).tobytes()
            pixels = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]
    except Exception:
        return None
    n = len(pixels) or 1
    bright = warm = pale = blue = dark = 0
    for r, g, b in pixels:
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        spread = max(r, g, b) - min(r, g, b)
        if lum > 170:
            bright += 1
            if spread < 35:
                pale += 1          # disco pálido/cinza (cara de Lua)
            if r > b + 45:
                warm += 1          # laranja/quente (cara de Sol/fogo)
        if b > r + 35 and b > g + 10:
            blue += 1              # azul dominante (oceano/céu/Terra)
        if lum < 35:
            dark += 1
    signal = {
        "brilho_alto": round(bright / n, 3),
        "palido_cinza": round(pale / n, 3),
        "quente_laranja": round(warm / n, 3),
        "azul_dominante": round(blue / n, 3),
        "fundo_escuro": round(dark / n, 3),
        "leitura": "sinal fraco de cor/brilho (PIL), não identifica objeto",
    }
    if signal["palido_cinza"] > 0.08 and signal["quente_laranja"] < 0.02:
        signal["suspeita"] = "disco pálido/cinza — lembra Lua, não Sol"
    elif signal["quente_laranja"] > 0.08:
        signal["suspeita"] = "muito laranja/quente — lembra Sol/fogo"
    elif signal["azul_dominante"] > 0.35:
        signal["suspeita"] = "azul dominante — lembra oceano/céu/Terra"
    return signal


def _local_path(candidate):
    if not isinstance(candidate, dict):
        return None
    for field in ("path", "local_path", "file_path", "filepath", "file"):
        value = candidate.get(field)
        if value and os.path.isfile(str(value)):
            return str(value)
    return None


# ------------------------------------------------------------------ auditoria
def audit_scene(narration: str, candidate=None, alternatives=None) -> dict:
    """Audita um candidato contra a narração da cena.

    Retorna dict serializável: status ok|aviso|bloqueado, esperado,
    detectado, motivo, sugestao_troca (texto ou None), evidências e o
    sinal visual fraco quando há arquivo local.
    """
    esperado = expected_objects(narration)
    detectado = detected_objects(candidate)
    result = {
        "status": "aviso",
        "esperado": esperado,
        "esperado_rotulos": [_label(o) for o in esperado],
        "detectado": detectado,
        "detectado_rotulos": [_label(o) for o in detectado],
        "motivo": "",
        "sugestao_troca": None,
        "confianca": "baixa",
        "sinal_visual_fraco": color_signal(_local_path(candidate)),
    }
    if not candidate:
        result["motivo"] = ("sem candidato para auditar (cena ainda sem "
                            "imagem escolhida)")
        if esperado:
            result["sugestao_troca"] = (
                f"buscar imagem de {_label(esperado[0])} "
                f"('{_search_hint(esperado[0])}')")
        return result
    if not esperado:
        result["motivo"] = ("narração sem objeto/tema específico "
                            "detectável; conferir a imagem no storyboard")
        return result

    esperado_set = set(esperado)
    # Genéricos (estrela/planeta) não salvam conflito com objeto
    # específico: "Júpiter é o maior planeta" + foto de Saturno bloqueia,
    # mesmo Saturno sendo um planeta.
    especificos = [o for o in esperado if o not in ("estrela", "planeta")]
    base_casamento = especificos or esperado
    compativeis = set()
    for obj in base_casamento:
        compativeis |= COMPATIBLE.get(obj, set())
    casamento = [o for o in detectado
                 if o in set(base_casamento) or o in compativeis]
    # conflito forte: detectado outro membro do grupo exclusivo de algum
    # esperado, sem casamento nenhum para salvar a cena.
    conflitos = [o for o in detectado
                 if o not in esperado_set and o not in compativeis
                 and any(o in _GROUP_OF.get(e, set()) for e in esperado)]

    if casamento and not conflitos:
        result["status"] = "ok"
        result["confianca"] = "alta" if casamento[0] in esperado_set \
            else "media"
        result["motivo"] = (
            f"evidência do candidato mostra "
            f"{', '.join(_label(o) for o in casamento)}, "
            f"como pede a narração")
    elif casamento and conflitos:
        # Ex.: narração do Sol, imagem "Sun and Moon" — tem o esperado,
        # mas também o objeto errado em destaque: humano decide.
        result["status"] = "aviso"
        result["confianca"] = "media"
        result["motivo"] = (
            f"candidato mostra {_label(casamento[0])} (esperado), mas "
            f"também {_label(conflitos[0])}; conferir se o objeto certo "
            f"domina a cena")
    elif conflitos:
        result["status"] = "bloqueado"
        result["confianca"] = "alta"
        result["motivo"] = (
            f"conflito forte: narração fala de "
            f"{', '.join(_label(o) for o in esperado)}, mas a evidência "
            f"do candidato indica {_label(conflitos[0])}")
        result["sugestao_troca"] = _swap_suggestion(
            esperado, narration, alternatives)
    elif detectado:
        result["status"] = "aviso"
        result["confianca"] = "media"
        result["motivo"] = (
            f"sem evidência de {', '.join(_label(o) for o in esperado)}; "
            f"candidato indica {', '.join(_label(o) for o in detectado)} "
            f"(outro tema, sem conflito direto)")
        result["sugestao_troca"] = _swap_suggestion(
            esperado, narration, alternatives)
    else:
        result["status"] = "aviso"
        result["motivo"] = (
            f"sem evidência no nome/tags/descrição do candidato para "
            f"confirmar {', '.join(_label(o) for o in esperado)}; "
            f"conferir no storyboard")

    # Sinal fraco de cor: nunca bloqueia nem promove; só rebaixa ok->aviso
    # quando contradiz fortemente o objeto esperado principal.
    signal = result["sinal_visual_fraco"]
    if signal and result["status"] == "ok" and esperado:
        principal = esperado[0]
        contradiz = (
            (principal == "sol" and signal["palido_cinza"] > 0.08
             and signal["quente_laranja"] < 0.02)
            or (principal == "lua" and signal["quente_laranja"] > 0.15))
        if contradiz:
            result["status"] = "aviso"
            result["confianca"] = "media"
            result["motivo"] += ("; mas o sinal fraco de cor contradiz "
                                 f"({signal.get('suspeita', 'cor atípica')})"
                                 " — conferir visualmente")
    elif signal and signal.get("suspeita") and result["status"] != "ok":
        result["motivo"] += f"; sinal fraco de cor: {signal['suspeita']}"
    return result


def _swap_suggestion(esperado, narration, alternatives):
    """Sugestão de troca: primeira alternativa não bloqueada, ou busca."""
    for alt in alternatives or []:
        if audit_scene(narration, alt)["status"] != "bloqueado":
            title = (alt.get("title") or alt.get("name") or
                     alt.get("url") or "alternativa do plano")
            return f"trocar pela alternativa '{title}'"
    if esperado:
        return (f"buscar outra imagem de {_label(esperado[0])} "
                f"('{_search_hint(esperado[0])}') ou gerar a cena")
    return "buscar outra imagem para a cena"


def audit_plan(plan) -> dict:
    """Audita todas as cenas de um plano visual (dict ou lista de cenas).

    Não altera o plano; devolve relatório por cena + resumo. A integração
    que anexa ``auditoria`` em cada cena e tenta alternativa quando a
    escolhida está bloqueada vive em ``visual_ai.plan_visuals``.
    """
    scenes = plan.get("scenes", []) if isinstance(plan, dict) else list(plan or [])
    report_scenes = []
    resumo = {"ok": 0, "aviso": 0, "bloqueado": 0, "total": 0}
    bloqueadas = []
    for idx, scene in enumerate(scenes):
        audit = audit_scene(scene.get("narration", ""),
                            scene.get("chosen"),
                            alternatives=scene.get("alternatives"))
        resumo[audit["status"]] += 1
        resumo["total"] += 1
        if audit["status"] == "bloqueado":
            bloqueadas.append(scene.get("index", idx))
        report_scenes.append({
            "index": scene.get("index", idx),
            "narration": scene.get("narration", ""),
            "decision": scene.get("decision"),
            **audit,
        })
    return {"module": "AUDITORIA VISUAL", "cenas": report_scenes,
            "resumo": resumo, "bloqueadas": bloqueadas}


def capabilities() -> dict:
    return {
        "module": "AUDITORIA VISUAL (imagem x narração, sem GPU)",
        "available": [
            "objeto esperado da narração por dicionário PT/EN "
            "(espaço e natureza)",
            "comparação com título/nome/tags/descrição/URL/origem do "
            "candidato",
            "conflito forte bloqueia (ex.: narração Sol + imagem Lua)",
            "sem evidência vira aviso para o storyboard, não passa calado",
            "sinal fraco de cor/brilho via PIL quando há arquivo local",
            "integração em visual_ai.plan_visuals: campo 'auditoria' por "
            "cena, troca automática pela alternativa seguinte quando a "
            "escolhida está bloqueada e resumo no plano",
        ],
        "limits": [
            "sem modelo de visão grande local: a auditoria lê metadados, "
            "não enxerga a imagem de verdade",
            "metadados podem mentir: título errado no banco pode passar "
            "como ok; nome genérico ('Cena 01.jpg') vira aviso",
            "sinal de cor (PIL) é fraco e declarado: nunca bloqueia "
            "sozinho nem confirma objeto",
            "negação/metáfora na narração ('sem a Lua', 'sol da "
            "meia-noite') não é interpretada",
            "objeto fora do dicionário não é auditado (vira aviso)",
            "aprovação final continua humana, no storyboard",
        ],
        "custo": "US$0 (local, sem GPU, sem baixar modelo)",
    }
