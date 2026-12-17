"""BEYOND VISUAL AI — diretor visual inteligente do Beyond Studio AI.

Regra principal (definida pelo Teilon, 13 dez 2026): planejar primeiro,
pesquisar nos bancos quando necessário, gerar por IA só o que estiver
faltando e permitir edição humana em todas as etapas visuais.

Este módulo é a etapa de PLANEJAMENTO + DECISÃO (mínimo funcional real):
1. Recebe roteiro/narração e divide em cenas com duração estimada.
2. Decide, por heurísticas transparentes (regras nomeadas, sem caixa-preta),
   o tipo de material de cada cena: foto real, vídeo de arquivo, imagem
   gerada por IA, ilustração, CGI/animação ou composição própria.
3. Para cenas de banco, busca candidatos reais via ``stock.search``
   (NASA, Pixabay, Wikimedia, Openverse, Internet Archive), pontua cada
   candidato (relevância, licença, resolução, fonte) e escolhe o adequado,
   registrando origem/licença/autor/atribuição. Preferência do Teilon
   (17 dez 2026): pequenos takes de VÍDEO dos bancos antes de imagem
   parada — cascata vídeo do Drive -> vídeo externo gratuito -> imagem
   do Drive -> imagem externa (Ken Burns), com portão de fidelidade/
   qualidade/formato rígido p/ o vídeo (ver ``video_gate``); sem take
   fiel, imagem com Ken Burns é o fallback, nunca vídeo fora de contexto.
4. Cena sem material adequado no banco vira ``gerar_ia`` com prompt FLUX
   pronto (estilo padrão: documentário cinematográfico Beyond Curious,
   brilhante e colorido) para o ComfyUI na GPU — a geração em si continua
   sendo feita pelo motor existente (engines.py), nada é fingido aqui.

Storyboard visual, edição por texto, image-to-image/inpainting/outpainting
e aprovação manual na interface são roadmap (docs/BEYOND_VISUAL_AI.md);
o plano devolvido já traz os campos que essa UI vai consumir
(``status: "aguardando_aprovacao"``, alternativas e prompt editável).
"""
import re
import unicodedata

# Tipos de material que o planejador pode decidir por cena.
MATERIAL_TYPES = ("foto_real", "video_arquivo", "imagem_ia", "ilustracao",
                  "cgi_animacao", "composicao")

DEFAULT_STYLE = ("documentário cinematográfico Beyond Curious, cores vivas "
                 "e saturadas, alto contraste, luz dourada, detalhe rico")
NEGATIVE_PROMPT = ("pessoa, personagem, protagonista, rosto, mãos, "
                   "escuro, preto, borrado, baixa qualidade, texto, "
                   "marca d'água, deformado")

ASPECT_SIZES = {"9:16": (768, 1344), "16:9": (1344, 768), "1:1": (1024, 1024)}

# ~2,4 palavras/segundo de narração (pt-BR e en-US ficam perto disso).
WORDS_PER_SECOND = 2.4
MIN_SCENE_SECONDS = 3.0
MAX_SCENE_SECONDS = 12.0
# Pontuação mínima p/ aceitar material de banco; abaixo disso, gerar por IA
# é melhor que usar imagem fora de contexto.
BANK_MIN_SCORE = 0.35

# Preferência por takes de vídeo (decisão do Teilon, 17 dez 2026):
# vídeo fiel > imagem parada (Ken Burns). Portão do take de vídeo:
ASPECT_RATIOS = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0}
VIDEO_RATIO_TOLERANCE = 0.06     # formato rígido 16:9/9:16, 6% de tolerância
VIDEO_MIN_SECONDS = 3.0          # duração mínima útil do take
VIDEO_MIN_SHORT_SIDE = 480       # qualidade mínima (480p no menor lado)
VIDEO_MIN_LONG_SIDE = 854        # ... e ~854px no maior lado
VIDEO_MIN_RELEVANCE = 0.34       # fidelidade ao conteúdo da cena
# Vídeo fiel vence a imagem, mas não uma imagem MUITO melhor: se a
# melhor imagem pontua >0,35 acima do take, a imagem fica.
VIDEO_PREFERENCE_MARGIN = 0.35
MEDIA_POLICY = {
    "preference": "video > imagem (decisão do Teilon, 17 dez 2026)",
    # Regra do Teilon (17 dez 2026): take de VÍDEO nunca vem do banco do
    # Drive — externos primeiro (Mixkit/Pixabay/NASA/Archive/Wikimedia).
    # O Drive é a fonte das IMAGENS geradas dele (imagem parada, Drive 1º).
    "video_source": "bancos externos; nunca MP4 do Drive",
    "image_source": "Drive do Teilon primeiro",
    "cascade": ["vídeo de banco externo gratuito com licença "
                "registrada (nunca do Drive)", "imagem do Drive "
                "(Ken Burns)", "imagem externa (Ken Burns)",
                "gerar IA só no que faltar"],
    "video_gate": {
        "format": "proporção rígida do vídeo (16:9/9:16/1:1) com 6% "
                  "de tolerância; dimensões desconhecidas recusam",
        "min_duration_seconds": VIDEO_MIN_SECONDS,
        "min_resolution": f"{VIDEO_MIN_LONG_SIDE}x{VIDEO_MIN_SHORT_SIDE} "
                          "(menor lado >= 480px)",
        "min_relevance": VIDEO_MIN_RELEVANCE,
        "license": "só licença comercial com modificação, registrada",
        "fallback": "sem take fiel -> imagem com Ken Burns",
    },
}

_STOPWORDS = set("""
a o e de da do das dos em no na nos nas um uma uns umas que com por para
pra se ao aos à às é são foi ser como mais muito já não sim seu sua seus
suas ele ela eles elas isso esse essa este esta quando onde também sobre
entre depois antes durante então mas ou porque pois the and of to in is
are was were with for on at by an be this that it as from or if then than
""".split())

# Tradução mínima pt->en dos termos que mais aparecem nos temas do canal;
# bancos (NASA/Pixabay) indexam melhor em inglês. Termo fora do mapa passa
# como está (Wikimedia/Openverse aceitam pt).
_TRANSLATE = {
    "sol": "sun", "terra": "earth", "lua": "moon", "jupiter": "jupiter",
    "saturno": "saturn", "marte": "mars", "venus": "venus",
    "estrela": "star", "estrelas": "stars", "galaxia": "galaxy",
    "nebulosa": "nebula", "planeta": "planet", "planetas": "planets",
    "oceano": "ocean", "mar": "sea", "peixe": "fish", "peixes": "fish",
    "tubarao": "shark", "cardume": "school of fish", "recife": "reef",
    "coral": "coral", "tempestade": "storm", "vulcao": "volcano",
    "ceu": "sky", "nuvem": "cloud", "nuvens": "clouds", "chuva": "rain",
    "floresta": "forest", "montanha": "mountain", "rio": "river",
    "cidade": "city", "deserto": "desert", "gelo": "ice", "neve": "snow",
    "fogo": "fire", "chama": "flame", "luz": "light", "gravidade": "gravity",
    "orbita": "orbit", "telescopio": "telescope", "foguete": "rocket",
    "astronauta": "astronaut", "espaco": "space", "universo": "universe",
    "buraco": "hole", "negro": "black", "cometa": "comet",
    "asteroide": "asteroid", "eclipse": "eclipse", "aurora": "aurora",
    "nascer": "sunrise", "por": "sunset", "onda": "wave", "ondas": "waves",
    "praia": "beach", "ilha": "island", "animal": "animal",
    "animais": "animals", "passaro": "bird", "leao": "lion",
    "olho": "eye", "olhos": "eyes", "coracao": "heart",
    "signo": "zodiac", "signos": "zodiac", "zodiaco": "zodiac",
    "aries": "aries", "touro": "taurus", "escorpiao": "scorpio",
}

# Assuntos com material científico real forte nos bancos (NASA primeiro).
_SPACE_WORDS = set("sol terra lua jupiter saturno marte venus estrela "
                   "estrelas galaxia nebulosa planeta planetas telescopio "
                   "foguete astronauta espaco universo cometa asteroide "
                   "eclipse aurora orbita nasa webb hubble".split())

# Sinais de que o banco NÃO resolve: fenômeno imaginado/hipotético,
# interior impossível de fotografar, criatura/personagem inventado.
_IA_SIGNALS = [
    (r"\b(e se|what if|imagine|imagina|suponha)\b", "cenário hipotético"),
    (r"\b(interior|dentro d[eo]|por dentro|inside)\b.*\b(planeta|estrela|sol|terra|corpo|buraco)\b",
     "interior impossível de fotografar"),
    (r"\b(alienigena|alien|extraterrestre|criatura|monstro|dragao|fenix)\b",
     "criatura inventada, sem foto real"),
    (r"\b(futuro|daqui a|milhoes de anos|bilhoes de anos|in the future)\b",
     "cena futura/especulativa"),
    (r"\b(antes de existir|nascimento do universo|big bang|origem do universo)\b",
     "evento sem registro fotográfico"),
    # Vídeo narrado: menção a personagem NÃO cria personagem consistente;
    # vira cena ilustrativa do tema, sem protagonista (14 dez 2026).
]
_COMPOSITION_SIGNALS = [
    (r"\b(compar|tamanho|escala|dimens|diagrama|grafico|infografico|"
     r"quantas vezes|maior que|menor que|compare|size|scale|diagram|chart)\b",
     "comparação/escala pede composição própria"),
]
_ANIMATION_SIGNALS = [
    (r"\b(animac|simulac|giro|rotac|orbitando|girando|movimento de|"
     r"animation|simulation|rotating|orbiting)\b",
     "movimento/simulação pede animação ou CGI"),
]
_VIDEO_SIGNALS = [
    (r"\b(nadando|voando|correndo|caindo|erupc|ondas|cardume|"
     r"swimming|flying|running|falling|waves)\b",
     "ação contínua combina com vídeo de arquivo"),
]
_ILLUSTRATION_SIGNALS = [
    (r"\b(ilustrac|desenho|mapa antigo|gravura|illustration|drawing)\b",
     "pedido explícito de ilustração"),
]


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def split_scenes(script: str, target_seconds: float = 0):
    """Divide a narração em cenas por frases, juntando frases curtas.

    Duração estimada pela contagem de palavras; se ``target_seconds`` for
    dado, as durações são reescaladas para somar o alvo.
    """
    text = re.sub(r"\s+", " ", (script or "")).strip()
    if not text:
        return []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", text) if s.strip()]
    scenes, buf = [], ""
    for sentence in sentences:
        buf = f"{buf} {sentence}".strip()
        seconds = len(buf.split()) / WORDS_PER_SECOND
        if seconds >= MIN_SCENE_SECONDS:
            scenes.append(buf)
            buf = ""
    if buf:
        if scenes and len(buf.split()) / WORDS_PER_SECOND < MIN_SCENE_SECONDS:
            scenes[-1] = f"{scenes[-1]} {buf}"
        else:
            scenes.append(buf)
    durations = [max(MIN_SCENE_SECONDS,
                     min(MAX_SCENE_SECONDS, len(s.split()) / WORDS_PER_SECOND))
                 for s in scenes]
    if target_seconds and durations:
        scale = float(target_seconds) / sum(durations)
        durations = [round(d * scale, 1) for d in durations]
    else:
        durations = [round(d, 1) for d in durations]
    return [{"narration": s, "duration_seconds": d}
            for s, d in zip(scenes, durations)]


def search_terms(narration: str, limit: int = 5) -> str:
    """Termos de busca (inglês quando conhecido) a partir da narração."""
    words = re.findall(r"[a-z0-9]+", _norm(narration))
    terms = []
    for w in words:
        if w in _STOPWORDS or len(w) < 3:
            continue
        term = _TRANSLATE.get(w, w)
        if term not in terms:
            terms.append(term)
        if len(terms) >= limit:
            break
    return " ".join(terms) or "cinematic nature"


def classify(narration: str):
    """Decide o tipo de material da cena. Retorna (tipo, motivo, regra).

    Ordem das regras = regra principal do módulo: composição e IA só
    quando o banco não resolve; foto/vídeo real é o padrão.
    """
    text = _norm(narration)
    for pattern, reason in _COMPOSITION_SIGNALS:
        if re.search(pattern, text):
            return "composicao", reason, "composicao"
    for pattern, reason in _IA_SIGNALS:
        if re.search(pattern, text):
            return "imagem_ia", reason, "gerar_ia"
    for pattern, reason in _ILLUSTRATION_SIGNALS:
        if re.search(pattern, text):
            return "ilustracao", reason, "ilustracao"
    for pattern, reason in _ANIMATION_SIGNALS:
        if re.search(pattern, text):
            return "cgi_animacao", reason, "animacao"
    for pattern, reason in _VIDEO_SIGNALS:
        if re.search(pattern, text):
            return "video_arquivo", reason, "video_banco"
    words = set(re.findall(r"[a-z0-9]+", text))
    if words & _SPACE_WORDS:
        return ("foto_real",
                "assunto com registro científico real (priorizar NASA)",
                "foto_banco_espaco")
    return "foto_real", "material real provável nos bancos", "foto_banco"


def _license_ok(license_name: str) -> bool:
    """Licença utilizável comercialmente e com modificação (ou domínio público)."""
    lic = _norm(license_name)
    if not lic or "ver pagina" in lic:
        return False
    if "by-nc" in lic or "by-nd" in lic or "noncommercial" in lic:
        return False
    if "restricted" in lic:  # ex.: Mixkit Restricted = só uso pessoal
        return False
    return any(k in lic for k in (
        "dominio publico", "public domain", "cc0", "cc by", "cc-by",
        "pixabay", "pexels", "nasa", "propria", "drive do teilon",
        "mixkit stock video free"))


_VIDEO_EXTS = (".mp4", ".webm", ".ogv", ".mov", ".m4v")


def candidate_kind(candidate: dict) -> str:
    """Tipo do candidato: campo kind, mime ou extensão da URL."""
    kind = (candidate.get("kind") or "").strip().lower()
    if kind in ("video", "image", "audio"):
        return kind
    if str(candidate.get("mime", "")).startswith("video/"):
        return "video"
    url = (candidate.get("url") or "").split("?")[0].lower()
    return "video" if url.endswith(_VIDEO_EXTS) else "image"


def candidate_relevance(candidate: dict, terms: str) -> float:
    """Fidelidade ao conteúdo: termos da cena no título/tags, casando
    pt/en (nome do Drive é em português, termos de busca em inglês:
    "Buraco Negro" casa com "black hole")."""
    haystack_text = _norm(
        f"{candidate.get('title', '')} {candidate.get('source', '')} "
        f"{' '.join(candidate.get('tags') or [])}")
    haystack = set(re.findall(r"[a-z0-9]+", haystack_text))
    # equivalentes em inglês dos tokens em português do título
    for w in list(haystack):
        if w in _TRANSLATE:
            haystack |= set(_TRANSLATE[w].split())
    term_words = [w for w in re.findall(r"[a-z0-9]+", _norm(terms))
                  if len(w) > 2]
    relevance = (sum(1 for w in term_words if w in haystack)
                 / len(term_words) if term_words else 0.0)
    bank_relevance = candidate.get("_relevance",
                                   candidate.get("relevance"))
    if isinstance(bank_relevance, (int, float)):
        relevance = max(relevance, float(bank_relevance))
    return round(relevance, 3)


def score_candidate(candidate: dict, terms: str, material_type: str,
                    narration: str = "") -> float:
    """Pontua candidato de banco (0–1): relevância, licença, fonte, resolução."""
    if not candidate.get("url") or not _license_ok(candidate.get("license", "")):
        return 0.0
    relevance = candidate_relevance(candidate, terms)
    score = 0.55 * relevance + 0.20  # licença válida já é pré-requisito
    source = candidate.get("source", "")
    narration_words = set(re.findall(r"[a-z0-9]+", _norm(narration)))
    if candidate.get("drive_bank") and candidate_kind(candidate) == "image":
        score += 0.25  # imagem do Drive primeiro; vídeo do Drive não entra
    elif source == "NASA" and narration_words & _SPACE_WORDS:
        score += 0.15
    elif source in ("Pixabay", "Pexels", "Wikimedia Commons", "Mixkit"):
        score += 0.05
    if candidate_kind(candidate) == "video":
        score += 0.05  # take com movimento > imagem parada (17 dez 2026)
        if (candidate.get("duration") or 0) >= VIDEO_MIN_SECONDS:
            score += 0.05
    width = candidate.get("width") or 0
    height = candidate.get("height") or width
    short_side = min(width, height) if width else 0
    if short_side >= 720:
        score += 0.10
    elif short_side >= 480:
        score += 0.05
    return round(min(score, 1.0), 3)


def video_gate(candidate: dict, terms: str, aspect: str,
               score: float = None):
    """Portão do take de vídeo fiel. Devolve (elegível, motivos_recusa).

    Vídeo só é preferido à imagem se for fiel ao conteúdo E tiver
    qualidade/formato verificáveis: licença comercial registrada,
    relevância mínima, proporção rígida do formato (6% de tolerância,
    dimensões conhecidas), resolução mínima e duração mínima útil.
    Sem isso, o fallback é imagem com Ken Burns — nunca vídeo torto,
    curto demais, borrado ou fora de contexto só por ser vídeo.
    """
    reasons = []
    if candidate_kind(candidate) != "video":
        return False, ["não é vídeo"]
    if not _license_ok(candidate.get("license", "")):
        reasons.append("licença incompatível/sem registro")
    if score is not None and score < BANK_MIN_SCORE:
        reasons.append("pontuação abaixo do mínimo do banco")
    if candidate_relevance(candidate, terms) < VIDEO_MIN_RELEVANCE:
        reasons.append("relevância baixa p/ o conteúdo da cena")
    width, height = candidate.get("width"), candidate.get("height")
    if not width or not height:
        reasons.append("dimensões desconhecidas (formato não verificável)")
    else:
        target = ASPECT_RATIOS.get(aspect)
        if target and abs(width / height - target) / target \
                > VIDEO_RATIO_TOLERANCE:
            reasons.append(f"formato fora de {aspect} (tolerância 6%)")
        if min(width, height) < VIDEO_MIN_SHORT_SIDE \
                or max(width, height) < VIDEO_MIN_LONG_SIDE:
            reasons.append("resolução abaixo do mínimo do take")
    duration = candidate.get("duration")
    if not duration or float(duration) < VIDEO_MIN_SECONDS:
        reasons.append(f"duração menor que {VIDEO_MIN_SECONDS:.0f}s "
                       "ou desconhecida")
    return not reasons, reasons


def _rank_pool(candidates, terms, material_type, narration, aspect):
    """Candidatos de uma fonte ordenados pela preferência vídeo>imagem.

    Take elegível (video_gate) vem antes da imagem, salvo se a melhor
    imagem pontuar muito acima dele (VIDEO_PREFERENCE_MARGIN). Vídeo
    inelegível fica por último (só alternativa de storyboard)."""
    items = []
    for candidate in candidates or []:
        score = score_candidate(candidate, terms, material_type, narration)
        if score <= 0:
            continue
        item = _attribution(candidate, score)
        item["kind"] = candidate_kind(candidate)
        item["relevance"] = candidate_relevance(candidate, terms)
        eligible, reasons = video_gate(candidate, terms, aspect, score)
        item["video_eligible"] = eligible
        item["video_reject_reasons"] = reasons if item["kind"] == "video" \
            else []
        items.append(item)
    best_image = max((i["score"] for i in items if i["kind"] == "image"),
                     default=0.0)

    def tier(item):
        if item["video_eligible"] and \
                item["score"] >= best_image - VIDEO_PREFERENCE_MARGIN:
            return 0  # take fiel promovido
        if item["kind"] == "image":
            return 1  # fallback Ken Burns
        return 2 if item["video_eligible"] else 3

    for item in items:
        item["preference_tier"] = tier(item)
    return sorted(items, key=lambda i: (i["preference_tier"], -i["score"]))


def flux_prompt(narration: str, material_type: str, style: str = "") -> str:
    """Prompt FLUX pronto para cena que o banco não resolveu."""
    base = re.sub(r"\s+", " ", (narration or "")).strip().rstrip(".")
    kind = {"composicao": "composição visual comparativa clara, fundo limpo",
            "ilustracao": "ilustração detalhada",
            "cgi_animacao": "quadro de animação CGI cinematográfica",
            }.get(material_type, "fotografia cinematográfica")
    return (f"{base}. {kind}, {style or DEFAULT_STYLE}, "
            f"enquadramento pensado para vídeo narrado/documentário, "
            f"sem personagem, sem pessoas, sem texto na imagem")


def _attribution(candidate: dict, score: float) -> dict:
    """Registro de origem obrigatório de cada material de banco."""
    return {
        "title": candidate.get("title", ""),
        "url": candidate.get("url", ""),
        "thumb": candidate.get("thumb", ""),
        "source": candidate.get("source", ""),
        "creator": candidate.get("creator", ""),
        "license": candidate.get("license", ""),
        "page": candidate.get("page", ""),
        "width": candidate.get("width"),
        "height": candidate.get("height"),
        "duration": candidate.get("duration"),
        "kind": candidate_kind(candidate),
        "drive_file_id": candidate.get("drive_file_id", ""),
        "drive_bank": bool(candidate.get("drive_bank")),
        "aspect": candidate.get("aspect", ""),
        "score": score,
        "attribution": (f"{candidate.get('title', 'Material')} — "
                        f"{candidate.get('creator') or candidate.get('source', '')} "
                        f"({candidate.get('license', '')}) via "
                        f"{candidate.get('source', '')}").strip(),
    }


def _apply_visual_audit(scenes, attributions):
    """Auditoria visual pós-escolha (visual_audit.py), sem quebrar o plano.

    Anexa ``auditoria`` em cada cena; cena escolhida BLOQUEADA (conflito
    forte, ex.: narração do Sol com imagem da Lua) tenta as alternativas
    seguintes e troca pela primeira não bloqueada, registrando a troca.
    Sem alternativa válida, mantém a escolhida sinalizada para o
    storyboard decidir — nunca gera IA nem descarta em silêncio.
    Devolve (attributions atualizadas, resumo da auditoria).
    """
    from . import visual_audit
    resumo = {"ok": 0, "aviso": 0, "bloqueado": 0, "total": 0, "trocas": []}
    for scene in scenes:
        audit = visual_audit.audit_scene(
            scene["narration"], scene.get("chosen"),
            alternatives=scene.get("alternatives"))
        if audit["status"] == "bloqueado" and scene.get("alternatives"):
            for pos, alt in enumerate(scene["alternatives"]):
                alt_audit = visual_audit.audit_scene(
                    scene["narration"], alt)
                if alt_audit["status"] == "bloqueado":
                    continue
                old = scene["chosen"]
                remaining = [a for i, a in enumerate(scene["alternatives"])
                             if i != pos]
                scene["chosen"] = alt
                scene["alternatives"] = remaining + [old]
                scene["auditoria_troca"] = {
                    "de": old.get("title", ""), "para": alt.get("title", ""),
                    "motivo": audit["motivo"]}
                scene["decision_reason"] += (
                    "; auditoria bloqueou a primeira escolha "
                    f"({audit['motivo']}) e trocou pela alternativa seguinte")
                resumo["trocas"].append(scene["index"])
                audit = alt_audit
                break
        scene["auditoria"] = audit
        resumo[audit["status"]] += 1
        resumo["total"] += 1
    # Atribuições acompanham a escolha final de cada cena de banco.
    attributions = [{"scene_index": s["index"], **s["chosen"]}
                    for s in scenes
                    if s.get("decision") == "banco" and s.get("chosen")]
    return attributions, resumo


def plan_visuals(script: str, title: str = "", aspect: str = "9:16",
                 style: str = "", target_seconds: float = 0,
                 search_banks: bool = True, candidates_per_scene: int = 6,
                 search_fn=None, use_drive_bank: bool = True,
                 drive_search_fn=None, audit: bool = True) -> dict:
    """Plano visual completo: cena a cena, banco vs IA, com atribuições.

    ``search_fn(media, query, limit)`` é injetável para testes; por padrão
    usa ``stock.search`` (bancos reais). Com ``search_banks=False`` só
    planeja (sem rede) e marca cenas de banco como ``buscar_banco``.
    """
    if search_fn is None:
        from . import stock
        search_fn = stock.search
    width, height = ASPECT_SIZES.get(aspect, ASPECT_SIZES["9:16"])
    scenes, attributions = [], []
    counts = {"banco": 0, "gerar_ia": 0, "composicao": 0, "buscar_banco": 0}
    for idx, raw in enumerate(split_scenes(script, target_seconds)):
        narration = raw["narration"]
        material_type, reason, rule = classify(narration)
        terms = search_terms(narration)
        scene = {
            "index": idx,
            "narration": narration,
            "duration_seconds": raw["duration_seconds"],
            "material_type": material_type,
            "decision_reason": reason,
            "decision_rule": rule,
            "search_terms": terms,
            "framing": {"aspect": aspect, "width": width, "height": height,
                        "movement": ("zoom lento (Ken Burns)"
                                     if material_type in ("foto_real", "imagem_ia",
                                                          "ilustracao", "composicao")
                                     else "movimento do próprio clipe/animação")},
            "status": "aguardando_aprovacao",
            "decision": None,
            "chosen": None,
            "alternatives": [],
            "flux": None,
        }
        if material_type == "composicao":
            scene["decision"] = "composicao"
            scene["flux"] = {"prompt": flux_prompt(narration, material_type, style),
                             "negative_prompt": NEGATIVE_PROMPT,
                             "width": width, "height": height,
                             "note": "composição própria; referências podem vir dos bancos"}
            counts["composicao"] += 1
        elif material_type in ("imagem_ia", "ilustracao", "cgi_animacao"):
            scene["decision"] = "gerar_ia"
            scene["flux"] = {"prompt": flux_prompt(narration, material_type, style),
                             "negative_prompt": NEGATIVE_PROMPT,
                             "width": width, "height": height,
                             "note": "gerar no ComfyUI/FLUX da GPU (ou animar o keyframe)"}
            counts["gerar_ia"] += 1
        elif not search_banks:
            scene["decision"] = "buscar_banco"
            counts["buscar_banco"] += 1
        else:
            # Cascata vídeo>imagem (17 dez 2026) + regra de fonte:
            # take de vídeo SÓ de banco externo (nunca MP4 do Drive);
            # imagem parada Drive primeiro -> imagem externa -> IA.
            drive_ranked, drive_note = [], ""
            if use_drive_bank:  # só IMAGENS do banco (vídeo do Drive fora)
                try:
                    if drive_search_fn is None:
                        from . import drive_bank
                        drive_search_fn = drive_bank.search_candidates
                    found_drive = drive_search_fn(
                        terms, aspect,
                        limit=max(12, candidates_per_scene * 2))
                    scene["drive_bank"] = {
                        "catalog_items": found_drive.get("catalog_items", 0),
                        "rejected_format": found_drive.get("rejected_format", 0),
                        "sync_error": found_drive.get("sync_error")}
                    if found_drive.get("rejected_format"):
                        drive_note = (
                            f"{found_drive['rejected_format']} item(ns) do "
                            f"Drive recusado(s) pelo formato (não combina "
                            f"com vídeo {aspect})")
                    drive_images = [c for c in found_drive.get("results", [])
                                    if candidate_kind(c) == "image"]
                    scene["drive_bank"]["videos_ignored"] = (
                        len(found_drive.get("results", []))
                        - len(drive_images))
                    drive_ranked = _rank_pool(
                        drive_images, terms, material_type, narration, aspect)
                except Exception as e:  # Drive fora não derruba o plano
                    scene["drive_bank"] = {"error": str(e)[:160]}
            pools, bank_errors = [drive_ranked], []

            def _external(media):
                try:
                    found = search_fn(media, terms,
                                      limit=max(1, candidates_per_scene))
                    results = found.get("results", []) \
                        if isinstance(found, dict) else []
                    bank_errors.extend(
                        found.get("errors", [])
                        if isinstance(found, dict) else [])
                except Exception as e:  # banco fora não derruba o plano
                    results = []
                    bank_errors.append(str(e)[:160])
                ranked = _rank_pool(results, terms, material_type,
                                    narration, aspect)
                pools.append(ranked)
                return ranked

            def _best(pool, kind, eligible_only=False):
                for item in pool:
                    if item["score"] < BANK_MIN_SCORE:
                        continue
                    # take elegível mas muito abaixo da melhor imagem
                    # do mesmo pool não é promovido (margem de preferência)
                    if eligible_only and not (
                            item["video_eligible"]
                            and item.get("preference_tier") == 0):
                        continue
                    if item["kind"] == kind:
                        return item
                return None

            chosen, chosen_from = None, ""
            # 1) take de vídeo fiel de banco externo gratuito (nunca do
            # Drive) — salvo se a imagem do Drive já conhecida for muito
            # melhor que o take (margem de preferência)
            ext_video = _external("video")
            candidate = _best(ext_video, "video", eligible_only=True)
            drive_image = _best(drive_ranked, "image")
            if candidate is not None and (
                    drive_image is None or candidate["score"]
                    >= drive_image["score"] - VIDEO_PREFERENCE_MARGIN):
                chosen = candidate
                chosen_from = "banco externo gratuito"
            if chosen is None:
                # 2) fallback: imagem do Drive com Ken Burns
                chosen = _best(drive_ranked, "image")
                chosen_from = "banco do Drive do Teilon"
            if chosen is None:
                # 3) fallback: imagem externa com Ken Burns
                ext_image = _external("image")
                chosen = _best(ext_image, "image")
                chosen_from = "banco externo gratuito"
            scene["bank_errors"] = bank_errors
            if drive_note:
                scene["decision_reason"] += "; " + drive_note
            # alternativas p/ storyboard: resto dos pools, sem repetir URL
            alternatives, seen_keys = [], set()

            def _key(item):
                return (item["url"], item["title"], item["kind"])

            if chosen is not None:
                seen_keys.add(_key(chosen))
            for pool in pools:
                for item in pool:
                    if _key(item) in seen_keys:
                        continue
                    seen_keys.add(_key(item))
                    alternatives.append(item)
            scene["alternatives"] = alternatives[:3]
            # motivos de recusa dos takes vistos (transparência da decisão)
            video_rejected = sorted({
                reason for pool in pools for item in pool
                if item["kind"] == "video" and not item["video_eligible"]
                for reason in item["video_reject_reasons"]})
            scene["media_preference"] = {
                "policy": MEDIA_POLICY["preference"],
                "chosen_kind": chosen["kind"] if chosen else None,
                "video_rejected_reasons": video_rejected}
            if chosen is not None:
                scene["decision"] = "banco"
                scene["chosen"] = chosen
                if chosen["kind"] == "video":
                    scene["framing"]["movement"] = \
                        "movimento do próprio clipe"
                    scene["decision_reason"] += (
                        f"; clipe de vídeo (take fiel) do {chosen_from} "
                        "(preferência vídeo > imagem)")
                else:
                    scene["framing"]["movement"] = "zoom lento (Ken Burns)"
                    scene["decision_reason"] += (
                        f"; imagem do {chosen_from} com Ken Burns "
                        "(fallback: sem take de vídeo fiel"
                        + (f" — {'; '.join(video_rejected)}"
                           if video_rejected else "") + ")")
                attributions.append({"scene_index": idx, **chosen})
                counts["banco"] += 1
            else:
                # Banco não resolveu adequadamente → gerar só esta cena.
                scene["decision"] = "gerar_ia"
                scene["decision_reason"] += ("; nenhum candidato de banco "
                                              "atingiu a pontuação mínima")
                scene["flux"] = {
                    "prompt": flux_prompt(narration, "imagem_ia", style),
                    "negative_prompt": NEGATIVE_PROMPT,
                    "width": width, "height": height,
                    "note": "banco sem material adequado; gerar no ComfyUI/FLUX"}
                counts["gerar_ia"] += 1
        scenes.append(scene)
    auditoria_resumo = None
    if audit:
        attributions, auditoria_resumo = _apply_visual_audit(
            scenes, attributions)
    return {
        "module": "BEYOND VISUAL AI",
        "title": title,
        "aspect": aspect,
        "style": style or DEFAULT_STYLE,
        "rule": ("planejar primeiro, pesquisar nos bancos, gerar só o "
                 "necessário, edição humana em todas as etapas"),
        "media_policy": MEDIA_POLICY,
        "total_seconds": round(sum(s["duration_seconds"] for s in scenes), 1),
        "scene_count": len(scenes),
        "summary": counts,
        "auditoria_resumo": auditoria_resumo,
        "scenes": scenes,
        "attributions": attributions,
        "roadmap": ["storyboard visual na interface (aprovar/rejeitar/substituir)",
                    "edição por texto e image-to-image",
                    "inpainting/outpainting quando o modelo suportar",
                    "geração FLUX em lote direto do plano aprovado"],
    }


def capabilities() -> dict:
    return {
        "module": "BEYOND VISUAL AI",
        "rule": ("planejar primeiro, pesquisar nos bancos, gerar só o "
                 "necessário, edição humana em todas as etapas"),
        "material_types": list(MATERIAL_TYPES),
        "media_policy": MEDIA_POLICY,
        "banks": ["Drive do Teilon (Banco de imagens, primeiro em cada "
                  "tipo, filtro rígido de formato)", "NASA", "Pixabay",
                  "Wikimedia Commons", "Openverse", "Internet Archive"],
        "available": ["planejamento visual por cena",
                      "preferência por takes de vídeo fiéis dos bancos "
                      "(vídeo > imagem, portão de formato/resolução/"
                      "duração/relevância/licença)",
                      "fallback imagem com Ken Burns sem take fiel",
                      "busca e pontuação de candidatos nos bancos",
                      "registro de origem/licença/autor",
                      "prompt FLUX p/ cena sem material adequado",
                      "auditoria automática de imagem antes do render",
                      "storyboard aprovável via API"],
        "roadmap": ["storyboard visual na interface (API pronta)",
                    "edição por texto / image-to-image",
                    "inpainting/outpainting",
                    "geração FLUX em lote do plano aprovado"],
    }
