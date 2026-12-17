"""Agentes de produção do BEYOND STUDIO AI.

Cada agente é uma etapa determinística e auditável. O Roteirista segue
esta ordem, sempre registrada na origem da bíblia da produção:

1. ROTEIRO PRONTO do usuário (campo script, ou ideia em várias linhas):
   o texto é PRESERVADO — só é dividido em cenas, nunca reescrito,
   nem pelo LLM.
2. Só ideia + LLM configurado: modelo de linguagem compatível com
   OpenAI (ver ``llm_config`` — caminho p/ modelo maior no Pod GPU).
3. Só ideia, sem LLM ou com LLM indisponível/inválido: motor local de
   estrutura documental (gancho -> promessa -> marcos -> respiros ->
   clímax -> fechamento+CTA), em PT ou EN conforme o idioma da ideia.
   O fallback é honesto: a origem diz que o LLM falhou e o motor
   local assumiu. Nenhuma etapa finge ter chamado um modelo que não
   chamou, e nada aqui liga GPU nem baixa modelo.
"""
import hashlib, json, os, re
import httpx
from . import config

STYLE_PROMPTS = {
    "live_action": "photorealistic live action, cinematic lighting, shallow depth of field, 35mm film",
    "cinematografico": "cinematic film still, dramatic chiaroscuro lighting, anamorphic lens, film grain",
    "animacao_2d": "2D hand-drawn animation, clean line art, vibrant flat colors, no characters",
    "animacao_3d": "3D rendered scene, soft global illumination, no characters",
    "documentario": "documentary footage, natural light, observational camera, realistic detail",
    "serie": "prestige TV series cinematography, consistent color grade, dramatic close-ups",
    "educativo": "clean educational explainer style, bright lighting, clear composition, infographic accents",
}
NEGATIVE = ("deformed hands, extra fingers, distorted face, changing identity, "
            "different clothes, text, watermark, logo, blurry, low quality")

ACTS = [
    ("Ato 1 — Abertura", "apresentar o mundo e o desejo do protagonista"),
    ("Ato 1 — Incidente", "um evento quebra a rotina e cria a pergunta central"),
    ("Ato 2 — Travessia", "o protagonista entra em território desconhecido"),
    ("Ato 2 — Complicações", "obstáculos e aliados testam o protagonista"),
    ("Ato 2 — Ponto médio", "uma revelação muda o significado da jornada"),
    ("Ato 3 — Crise", "o protagonista perde quase tudo e precisa escolher"),
    ("Ato 3 — Clímax", "o confronto decisivo com o que estava em jogo"),
    ("Ato 3 — Resolução", "o novo equilíbrio e a imagem final que fica na memória"),
]
BEATS = [
    ("descobre um sinal que ninguém mais percebeu", "plano aberto que fecha lentamente"),
    ("toma uma decisão que não tem volta", "close-up no rosto, câmera fixa"),
    ("encontra alguém que sabe mais do que diz", "plano médio com movimento lateral"),
    ("segue uma pista até um lugar proibido", "câmera seguindo por trás, handheld leve"),
    ("enfrenta o primeiro obstáculo de verdade", "plano holandês, tensão crescente"),
    ("recebe ajuda inesperada", "plano de dois personagens, luz quente"),
    ("percebe que a verdade era outra", "zoom lento no olhar"),
    ("faz um sacrifício pequeno, mas decisivo", "plano detalhe nas mãos"),
    ("volta ao lugar do começo com outros olhos", "plano aberto espelhando a abertura"),
    ("diz em voz alta o que evitava admitir", "close-up frontal, silêncio ao redor"),
]
LOCATIONS = ["uma rua antiga ao amanhecer", "um corredor estreito com luz azul",
             "uma praça movimentada ao entardecer", "um quarto cheio de memórias",
             "uma estação quase vazia à noite", "um telhado com vista para a cidade",
             "uma floresta de névoa baixa", "um café pequeno e acolhedor",
             "uma ponte sobre o rio ao pôr do sol", "um mercado colorido e barulhento"]

# Câmeras do caminho narrado: enquadramento do TEMA, nunca de rosto/mãos/
# personagem (decisão 14 dez 2026: só vídeo narrado).
NARRATION_CAMERAS = [
    "plano aberto que fecha lentamente sobre o tema",
    "zoom lento de aproximação, câmera estável",
    "panorâmica suave lateral revelando a paisagem",
    "zoom lento de afastamento revelando a escala",
    "tilt suave para cima, sensação de voo",
    "plano detalhe do objeto narrado, foco nítido",
    "movimento de avanço contínuo em linha reta",
    "plano amplo espelhando a abertura, respiro calmo",
]

def seed_for(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16) % 2_000_000_000

# Correção do Teilon (14 dez 2026): neste caminho é SÓ NARRAÇÃO, sem
# personagem. Personagem/protagonista só entra quando o projeto já tem
# ficha cadastrada ou o roteiro/ideia pede explicitamente (ex.: Fogo no
# Peito, Espírito do Signo). Documentário/educativo nunca ganha
# protagonista genérico.
_EXPLICIT_CHARACTER = re.compile(
    r"\b(personagem|personagens|protagonista|heroi|heroina|elenco|"
    r"ficha de personagem|fogo no peito|espirito do signo|caio|brasa|"
    r"xispa|chispa|flecha)\b", re.IGNORECASE)

def explicit_character_request(idea="", script="", characters=None):
    """Legado: só com BEYOND_CHARACTERS=1. Com a flag desligada (padrão),
    nenhum texto/ficha reativa personagem — o estúdio é só narração."""
    if not config.characters_enabled():
        return False
    if characters:
        return True
    return bool(_EXPLICIT_CHARACTER.search(f"{idea or ''}\n{script or ''}"))

def narration_only(style="", idea="", script="", characters=None):
    """Caminho principal: vídeo narrado, sem protagonista nem ficha."""
    if not config.characters_enabled():
        return True
    return not explicit_character_request(idea, script, characters)

def _active_characters(characters):
    """Personagens só existem com a flag legada ligada; senão, lista vazia
    (dados salvos ficam no banco, fora do caminho quente)."""
    return list(characters or []) if config.characters_enabled() else []

# 1. Roteirista -------------------------------------------------------------
# Estrutura de documentário narrado (retenção): gancho nos primeiros
# segundos (pergunta/afirmação forte, sem enrolação), promessa do que o
# vídeo entrega, escalada por marcos numerados com loops abertos
# ("mas isso ainda não explica..."), respiros p/ absorver, clímax que
# responde a pergunta do gancho e fechamento com CTA. Vale p/ o motor
# local e p/ o prompt do LLM — a estrutura é a mesma, muda quem escreve.
#
# Modelo maior no Pod GPU (quando a GPU estiver ligada por decisão do
# Teilon — este código NUNCA liga GPU nem baixa modelo): sirva um Qwen
# maior (ou outro modelo aberto) num endpoint compatível com OpenAI e
# aponte o env p/ ele, ex.:
#   Ollama no Pod:   BEYOND_LLM_URL=https://<pod>-11434.proxy.runpod.net/v1
#                    BEYOND_LLM_MODEL=qwen3:32b   (nome como servido)
#   llama.cpp:       BEYOND_LLM_URL=http://127.0.0.1:8080/v1
#                    BEYOND_LLM_MODEL=<nome servido pelo llama-server>
# Aliases antigos LLM_BASE_URL/LLM_MODEL/LLM_API_KEY continuam valendo.
# Sem endpoint, com timeout ou com resposta inválida, cai p/ o motor
# local e a origem registrada diz isso (fallback honesto).

def _env_first(*names, default=""):
    """Primeiro env PRESENTE vence (vazio = desligado de propósito,
    sem cair p/ o valor do .env carregado em config)."""
    for name in names:
        if name in os.environ:
            return os.environ[name].strip()
    return default

def llm_config():
    """Config do LLM do roteirista (sem segredo no retorno).

    Precedência: BEYOND_LLM_URL/MODEL/API_KEY/TIMEOUT > aliases
    LLM_BASE_URL/LLM_MODEL/LLM_API_KEY > config.py (.env). Timeout em
    segundos (padrão 180, limitado a 5–900): modelo maior no Pod pode
    pedir BEYOND_LLM_TIMEOUT=600. ``configured`` só diz que há URL —
    não prova que o endpoint responde; quem prova é a chamada, e a
    falha dela vira fallback local registrado na origem."""
    url = _env_first("BEYOND_LLM_URL", "LLM_BASE_URL",
                     default=config.LLM_BASE_URL or "")
    model = _env_first("BEYOND_LLM_MODEL", "LLM_MODEL",
                       default=config.LLM_MODEL or "") or "qwen3:8b"
    try:
        timeout = float(_env_first("BEYOND_LLM_TIMEOUT", "LLM_TIMEOUT",
                                   default="180") or 180)
    except ValueError:
        timeout = 180.0
    return {"url": url.rstrip("/"), "model": model,
            "timeout_seconds": max(5.0, min(timeout, 900.0)),
            "configured": bool(url),
            "fallback": "motor_local_estruturas_narrativas"}

def _llm_api_key():
    return _env_first("BEYOND_LLM_API_KEY", "LLM_API_KEY",
                      default=config.LLM_API_KEY or "")

_EN_WORDS = set("the and you your what if would could with from this that "
                "earth sun moon stars universe minutes seconds years why "
                "how when where who never every into about there their "
                "than then them they will just like more most".split())
_PT_WORDS = set("o a os as de do da dos das que você voce com para por "
                "terra sol lua estrelas universo minutos segundos anos "
                "porque como quando onde quem nunca cada sobre entre "
                "mais muito isso esse essa este esta são sao foi ser "
                "mistério misterio segredo história historia".split())

def detect_language(text, style=""):
    """'en' ou 'pt' pelo texto da ideia/roteiro (stopwords + acentos).

    Sem sinal claro, PT (idioma do Teilon). O estilo não decide
    idioma — documentário pode ser Beyond Curious (EN) ou PT; quem
    decide é o texto que ele escreveu."""
    words = re.findall(r"[a-zà-ÿ]+", (text or "").lower())
    en = sum(w in _EN_WORDS for w in words)
    pt = sum(w in _PT_WORDS for w in words)
    pt += 2 * sum(1 for w in words if re.search(r"[ãõçáéíóúâêôà]", w))
    return "en" if en > pt and en >= 2 else "pt"

# Fases da estrutura: (chave, título PT, título EN, propósito PT, EN)
_STRUCTURE_PHASES = {
    "gancho": ("Gancho", "Hook",
               "primeiros segundos: pergunta ou afirmação forte que "
               "segura quem chegou agora",
               "first seconds: a strong question or claim that holds "
               "whoever just arrived"),
    "promessa": ("Promessa", "Promise",
                 "o que o vídeo vai entregar e a pergunta aberta que "
                 "só fecha no fim",
                 "what the video will deliver and the open question "
                 "that only closes at the end"),
    "marco": ("Marco", "Milestone",
              "escalada: um fato/numero forte por vez, cada marco "
              "maior que o anterior, com loop aberto p/ o próximo",
              "escalation: one strong fact/number at a time, each "
              "milestone bigger than the last, open loop to the next"),
    "respiro": ("Respiro", "Breather",
                "pausa p/ absorver: recapitula em uma frase e "
                "reacende a curiosidade",
                "a pause to absorb: recap in one line and reignite "
                "curiosity"),
    "climax": ("Clímax", "Climax",
               "a resposta da pergunta do gancho, no ponto mais alto",
               "the answer to the hook's question, at the highest point"),
    "fechamento_cta": ("Fechamento + CTA", "Closing + CTA",
                       "fecha o loop, deixa a imagem final e chama p/ "
                       "comentar/seguir",
                       "closes the loop, leaves the final image and "
                       "calls to comment/subscribe"),
}

def documentary_structure(target, lang="pt"):
    """Mapa de fases p/ ``target`` cenas, na ordem de retenção.

    3 cenas: gancho -> clímax -> fechamento. A partir de 4 entra a
    promessa; o meio é escalada por marcos numerados com um respiro a
    cada ~4 marcos; penúltima é sempre o clímax e a última o
    fechamento+CTA. Devolve [{phase, title, purpose, milestone}]."""
    target = max(3, int(target))
    if target == 3:
        phases = ["gancho", "climax", "fechamento_cta"]
    elif target == 4:
        phases = ["gancho", "promessa", "climax", "fechamento_cta"]
    else:
        middle = target - 4  # gancho, promessa, clímax, fechamento
        phases = ["gancho", "promessa"]
        since_breath = 0
        for i in range(middle):
            # respiro depois de ~4 marcos, nunca colado no clímax
            if since_breath >= 4 and i < middle - 1:
                phases.append("respiro")
                since_breath = 0
            else:
                phases.append("marco")
                since_breath += 1
        phases += ["climax", "fechamento_cta"]
    out, milestone = [], 0
    for phase in phases:
        if phase == "marco":
            milestone += 1
        title_pt, title_en, purpose_pt, purpose_en = _STRUCTURE_PHASES[phase]
        title = title_en if lang == "en" else title_pt
        if phase == "marco":
            title = f"{title} {milestone}"
        out.append({"phase": phase, "title": title,
                    "purpose": purpose_en if lang == "en" else purpose_pt,
                    "milestone": milestone if phase == "marco" else None})
    return out

def _topic(idea, lang):
    topic = re.sub(r"\s+", " ", (idea or "").strip()).rstrip(".!?")
    topic = re.sub(r"^(what if|e se|o que acontece se)\s+", "", topic,
                   flags=re.IGNORECASE)
    return topic or ("this topic" if lang == "en" else "este tema")

def _strong_number(idea):
    """Número que o próprio usuário pôs na ideia (ex.: '8 minutos').

    O motor local NUNCA inventa estatística do tema: número forte só
    entra se veio da ideia; sem ele, os números são os da estrutura
    (marcos contados), que são verdadeiros por construção."""
    m = re.search(r"\d+(?:[.,]\d+)?\s*(?:%|mil|milhões|milhoes|bilhões|"
                  r"bilhoes|million|billion|trillion|anos|years|dias|"
                  r"days|horas|hours|minutos|minutes|segundos|seconds|"
                  r"km|vezes|times)?", idea or "", re.IGNORECASE)
    return m.group(0).strip() if m else ""

# Narração do motor local por fase. Templates variados (rodízio por
# marco) p/ vídeo longo não repetir a mesma frase; o tema entra em
# toda cena e cada marco sobe a aposta sem inventar fato do tema.
_NARRATION_PT = {
    "gancho": [
        "E se {topic} não fosse bem como você imagina? Fica até o fim, "
        "porque a resposta muda tudo{num}.",
        "Você já parou pra pensar em {topic}? Nos próximos minutos, "
        "isso vai ficar muito maior do que parece{num}.",
    ],
    "promessa": [
        "Hoje a gente vai atravessar {topic} marco a marco — e guardar "
        "a parte mais surpreendente pro final.",
        "São {marcos} marcos até a resposta. E o último é o que quase "
        "ninguém conta sobre {topic}.",
    ],
    "marco": [
        "Marco {n}: é aqui que {topic} começa a ficar sério — e ainda "
        "é só o começo da escalada.",
        "Marco {n}. Repare na escala: cada passo em {topic} é maior "
        "que o anterior. Mas isso ainda não explica o principal.",
        "Marco {n}: guarde este ponto, porque ele volta no clímax. "
        "Em {topic}, nada aparece por acaso.",
        "Marco {n} — e a pergunta fica mais difícil: se isso é verdade "
        "em {topic}, o que vem depois?",
        "Marco {n}: agora {topic} deixa de ser curiosidade e vira "
        "algo que mexe com a gente. Segura essa.",
    ],
    "respiro": [
        "Respira. Até aqui, {topic} já mostrou mais do que parecia. "
        "E ainda falta a parte que amarra tudo.",
        "Pausa rápida: recapitula o que você já viu de {topic}. "
        "Pronto? Porque agora a escala muda de novo.",
        "Já foram {n} marcos em {topic} — e o desenho começa a "
        "aparecer. Mas ainda falta a peça principal.",
        "Guarda o que você viu até o marco {n}. Daqui pra frente, "
        "{topic} só fica maior.",
    ],
    "climax": [
        "E aqui está a resposta: {topic} era, o tempo todo, maior — e "
        "mais perto da gente — do que a gente imaginava.",
        "Chegamos ao ponto mais alto. Tudo em {topic} apontava pra "
        "isto: a pergunta do começo finalmente se fecha.",
    ],
    "fechamento_cta": [
        "Da próxima vez que você pensar em {topic}, lembra desta "
        "escala. Comenta aqui o que mais te surpreendeu e segue o "
        "canal pra próxima jornada.",
        "E você, o que faria diante de {topic}? Conta nos comentários "
        "e se inscreve — o próximo mistério já está a caminho.",
    ],
}
_NARRATION_EN = {
    "gancho": [
        "What if {topic} is not what you think it is? Stay to the end, "
        "because the answer changes everything{num}.",
        "Have you ever really thought about {topic}? In the next few "
        "minutes, it gets much bigger than it looks{num}.",
    ],
    "promessa": [
        "Today we cross {topic} milestone by milestone — and save the "
        "most surprising part for the end.",
        "{marcos} milestones stand between you and the answer. And the "
        "last one is what almost nobody tells you about {topic}.",
    ],
    "marco": [
        "Milestone {n}: this is where {topic} starts to get serious — "
        "and it is only the beginning of the climb.",
        "Milestone {n}. Notice the scale: every step in {topic} is "
        "bigger than the last. But that still does not explain the "
        "main thing.",
        "Milestone {n}: remember this point, because it returns at "
        "the climax. In {topic}, nothing shows up by accident.",
        "Milestone {n} — and the question gets harder: if this is "
        "true in {topic}, what comes next?",
        "Milestone {n}: now {topic} stops being a curiosity and "
        "starts to move us. Hold on to that.",
    ],
    "respiro": [
        "Breathe. So far, {topic} has already shown more than it "
        "seemed. And the part that ties it all together is still ahead.",
        "Quick pause: replay what you have seen of {topic}. Ready? "
        "Because now the scale changes again.",
        "That is {n} milestones into {topic} — and the pattern is "
        "starting to show. But the main piece is still missing.",
        "Hold on to what you saw up to milestone {n}. From here, "
        "{topic} only gets bigger.",
    ],
    "climax": [
        "And here is the answer: {topic} was, all along, bigger — and "
        "closer to us — than we ever imagined.",
        "We reach the highest point. Everything in {topic} pointed "
        "here: the question from the start finally closes.",
    ],
    "fechamento_cta": [
        "Next time you think about {topic}, remember this scale. "
        "Tell us in the comments what surprised you most, and "
        "subscribe for the next journey.",
        "And you — what would you do faced with {topic}? Tell us in "
        "the comments and subscribe: the next mystery is already on "
        "its way.",
    ],
}
_VISUAL_CUES = {
    "gancho": "striking opening shot, immediate visual hook, slow push-in",
    "promessa": "wide establishing shot revealing the full scale",
    "marco": "escalating scale, each shot wider and more dramatic",
    "respiro": "calm wide shot, slow drift, room to breathe",
    "climax": "most dramatic shot of the video, peak scale and light",
    "fechamento_cta": "final memorable wide shot mirroring the opening",
}

def _local_documentary_scenes(idea, target, lang):
    """Cenas do motor local: estrutura documental, só narração."""
    topic = _topic(idea, lang)
    number = _strong_number(idea)
    structure = documentary_structure(target, lang)
    total_milestones = sum(1 for s in structure if s["phase"] == "marco")
    templates = _NARRATION_EN if lang == "en" else _NARRATION_PT
    counters, scenes, milestones_so_far = {}, [], 0
    for step in structure:
        if step["phase"] == "marco":
            milestones_so_far = step["milestone"]
        phase = step["phase"]
        idx = counters.get(phase, 0)
        counters[phase] = idx + 1
        variant = templates[phase][idx % len(templates[phase])]
        if not total_milestones and "{marcos}" in variant:
            variant = templates[phase][0]
        num = ""
        if number and phase == "gancho":
            num = (f" — starting with {number}" if lang == "en"
                   else f" — começando por {number}")
        narration = variant.format(topic=topic, num=num,
                                   n=step["milestone"]
                                     or milestones_so_far,
                                   marcos=total_milestones)
        scenes.append({
            "title": step["title"],
            "location": "documentary scene",
            "action": (f"{topic}, {_VISUAL_CUES[phase]}, bright vivid "
                       "documentary footage, no people, no character, "
                       "saturated colors"),
            "narration": narration,
            "dialogue": "",
            "_purpose": step["purpose"],
            "structure_phase": phase,
            "milestone_number": step["milestone"],
            "language": lang,
        })
    return scenes

def _ready_script(idea, script):
    """Roteiro pronto do usuário, ou '' se é só ideia.

    Campo script preenchido = roteiro (qualquer tamanho: quem decide
    é o usuário, não um limiar de caracteres). Ideia em 3+ linhas =
    roteiro por cenas, uma linha por beat (comportamento antigo)."""
    if script and script.strip():
        return script
    idea_lines = [ln.strip() for ln in (idea or "").splitlines() if ln.strip()]
    if len(idea_lines) >= 3:
        return idea
    return ""

def roteirista(idea, script, duration_seconds, characters, style):
    """Retorna (cenas_brutas, origem). Cada cena ~6s de tela.

    Roteiro pronto é preservado (nem o LLM reescreve). Só ideia:
    LLM configurado escreve na estrutura documental; sem LLM ou com
    falha/invalidez dele, o motor local escreve a mesma estrutura —
    e a origem registra o fallback."""
    target = max(3, round(duration_seconds / 6))
    characters = _active_characters(characters)
    hero = characters[0]["name"] if characters else None
    ready = _ready_script(idea, script)
    if ready:
        return _scenes_from_user_script(ready, target, hero), \
            "roteiro_do_usuario"
    lang = detect_language(idea, style)
    cfg = llm_config()
    if cfg["configured"]:
        try:
            scenes = _normalize_llm_scenes(
                _llm_scenes(idea, "", target, characters, style, lang),
                target, lang)
            if scenes:
                return scenes, f"llm:{cfg['model']}"
            raise ValueError("LLM devolveu cenas inválidas/insuficientes")
        except Exception:
            # fallback honesto: motor local assume e a origem diz isso
            scenes = _local_scenes(idea, target, hero, lang)
            return scenes, ("motor_local_estruturas_narrativas "
                            f"(fallback: LLM {cfg['model']} "
                            "indisponível/inválido)")
    return _local_scenes(idea, target, hero, lang), \
        "motor_local_estruturas_narrativas"

def _local_scenes(idea, target, hero, lang):
    if hero:
        # Legado BEYOND_CHARACTERS=1: atos/beats com protagonista.
        scenes = []
        for i in range(target):
            act, purpose = ACTS[min(len(ACTS) - 1, i * len(ACTS) // target)]
            beat, _cam = BEATS[i % len(BEATS)]
            scenes.append({
                "title": f"{act.split('—')[1].strip()} {i+1}",
                "location": LOCATIONS[i % len(LOCATIONS)],
                "action": f"{hero} {beat}",
                "narration": (f"{_topic(idea, 'pt')}. Neste momento, "
                              f"{hero} {beat} — e nada volta a ser "
                              "como antes."),
                "dialogue": "",
                "_purpose": purpose,
            })
        return scenes
    return _local_documentary_scenes(idea, target, lang)

def _scenes_from_user_script(script, target, hero):
    """Divide o roteiro do usuário em cenas SEM alterar o texto:
    narração = trechos originais, na ordem, sem repetir nem inventar
    frase. Visual nasce do conteúdo falado (documentário espacial/
    oceânico) ou do tema, sem personagem genérico."""
    chunks = _split_script(script, target)
    scenes = []
    for i, chunk in enumerate(chunks):
        low = chunk.lower()
        ocean_keys = ("ocean", "deep sea", "bloop", "underwater",
                      "submarine", "whale", "jellyfish", "anglerfish",
                      "bioluminescent", "pressure can crush", "moon better",
                      "hiding in the darkness", "glow in the dark")
        if any(k in low for k in ocean_keys):
            if "moon" in low:
                visual = ("vibrant blue Earth rising over the bright Moon "
                          "surface seen from space, golden sunlight, "
                          "saturated colors, luminous documentary shot")
            elif "bloop" in low or "microphone" in low or "animal" in low:
                visual = ("majestic humpback whale swimming in bright "
                          "turquoise ocean, golden sun rays through "
                          "clear blue water, vibrant saturated colors")
            elif "glow" in low or "living light" in low or "creatures" in low:
                visual = ("glowing purple and pink bioluminescent "
                          "jellyfish in vivid deep blue ocean, bright "
                          "colorful light, saturated, luminous")
            elif "pressure" in low or "submarine" in low:
                visual = ("bright yellow deep-sea submarine with powerful "
                          "white lights exploring colorful ocean floor, "
                          "vibrant blue water, saturated colors")
            elif "hiding" in low or "darkness below" in low:
                visual = ("colorful anglerfish with glowing golden lure "
                          "in vivid blue deep ocean, bright bioluminescent "
                          "details, saturated luminous colors")
            else:
                visual = ("vast vibrant blue deep ocean trench with "
                          "golden sunlight rays, colorful marine life, "
                          "bright saturated documentary footage")
            location, action = "deep ocean", visual
        elif any(k in low for k in ("sun", "earth", "orbit", "sky goes dark",
                                    "oceans freeze", "sunrise", "volcanic",
                                    "gravity", "void", "freezing")):
            if "volcanic" in low or "underwater" in low:
                visual = ("deep ocean floor near glowing volcanic vents, "
                          "small resilient sea life in darkness, cinematic")
            elif "freeze" in low or "freezing" in low:
                visual = ("planet Earth from space slowly freezing over, "
                          "ice spreading across oceans, dark starfield")
            elif "dark" in low or "void" in low or "straight line" in low:
                visual = ("Earth in total darkness shooting in a straight "
                          "line away into deep space, stars, cinematic")
            elif "sunrise" in low or "history" in low:
                visual = ("golden sunrise over Earth horizon seen from "
                          "space, thin atmosphere glowing, cinematic")
            elif "orbit" in low or "gravity" in low:
                visual = ("Earth orbiting the Sun seen from deep space, "
                          "curved orbital path of light, cinematic")
            else:
                visual = ("the Sun and Earth in space, bright sunlight "
                          "crossing the void toward blue Earth, cinematic")
            location, action = "outer space", visual
        elif hero:
            location = next((loc for loc in LOCATIONS
                             if loc.split()[0].lower() in low),
                            LOCATIONS[i % len(LOCATIONS)])
            action = chunk
        else:
            location = "documentary scene"
            action = (chunk + ", bright vivid documentary footage, "
                      "no people, no character, saturated colors")
        scenes.append({
            "title": f"Cena {i+1}",
            "location": location,
            "action": action,
            "narration": chunk,
            "dialogue": "",
        })
    return scenes

def _split_script(script, target):
    """Frases/parágrafos do usuário agrupados até ``target`` cenas.

    Mais partes que cenas: agrupa vizinhas (texto inteiro preservado,
    na ordem). Menos partes: tenta dividir frases longas em orações
    (vírgula/ponto-e-vírgula) p/ chegar perto do alvo — sem repetir
    frase nem inventar texto; se ainda faltar, devolve menos cenas
    (o diretor distribui a duração entre elas)."""
    parts = [p.strip() for p in re.split(r"\n\s*\n|(?<=[.!?])\s+", script)
             if p.strip()]
    if not parts:
        parts = [script.strip()]
    # linhas soltas (roteiro por cenas) viram partes próprias
    if len(parts) == 1 and "\n" in script.strip():
        lines = [ln.strip() for ln in script.splitlines() if ln.strip()]
        if len(lines) > 1:
            parts = lines
    while len(parts) < target:
        # divide a parte mais longa numa oração, se houver onde cortar
        longest = max(range(len(parts)), key=lambda i: len(parts[i]))
        pieces = [p.strip() for p in
                  re.split(r"(?<=[,;:])\s+", parts[longest]) if p.strip()]
        if len(pieces) < 2:
            break
        parts[longest:longest + 1] = pieces
    if len(parts) > target:
        grouped, per = [], len(parts) / target
        for i in range(target):
            grouped.append(" ".join(parts[int(i*per):int((i+1)*per)])
                           or parts[-1])
        parts = grouped
    return parts[:target]

def _normalize_llm_scenes(raw, target, lang):
    """Valida a resposta do LLM; None = inválida (fallback local).

    Exige lista de dicts com narração não vazia em pelo menos 80% das
    cenas pedidas (modelo que devolve 2 cenas p/ vídeo de 5 min não
    serve). Campos visuais faltantes são preenchidos a partir da
    narração; excedente é cortado; faltante (até 20%) é completado
    com marcos/respiros do motor local ANTES do clímax/fechamento,
    p/ o vídeo não perder o final."""
    if not isinstance(raw, list):
        return None
    scenes = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        narration = str(item.get("narration") or "").strip()
        if not narration:
            continue
        scenes.append({
            "title": str(item.get("title") or "").strip()
                     or f"Cena {len(scenes)+1}",
            "location": str(item.get("location") or "").strip()
                        or "documentary scene",
            "action": str(item.get("action") or "").strip()
                      or (narration + ", bright vivid documentary "
                          "footage, no people, no character"),
            "narration": narration,
            "dialogue": str(item.get("dialogue") or "").strip(),
            "language": lang,
        })
    if len(scenes) < max(3, round(target * 0.8)):
        return None
    scenes = scenes[:target]
    if len(scenes) < target:
        filler = _local_documentary_scenes(
            scenes[0]["narration"], target + missing + 6, lang)
        missing = target - len(scenes)
        middle = [s for s in filler
                  if s["structure_phase"] in ("marco", "respiro")][:missing]
        scenes = scenes[:-2] + middle + scenes[-2:]
    # carimba a fase da estrutura pela posição (auditoria/retenção)
    for scene, step in zip(scenes, documentary_structure(target, lang)):
        scene.setdefault("structure_phase", step["phase"])
        scene.setdefault("milestone_number", step["milestone"])
        scene.setdefault("_purpose", step["purpose"])
    return scenes

def _llm_scenes(idea, script, target, characters, style, lang="pt"):
    """Chama o endpoint OpenAI-compatível (Ollama/llama.cpp no Pod ou
    local). Levanta em qualquer falha — quem chama faz o fallback."""
    cfg = llm_config()
    structure = documentary_structure(target, lang)
    plan = "; ".join(f"{i+1}. {s['title']} ({s['purpose']})"
                     for i, s in enumerate(structure))
    chars = "; ".join(f"{c['name']} ({c.get('appearance','')})"
                      for c in characters)
    lang_name = "English" if lang == "en" else "português brasileiro"
    prompt = (
        f"Você é roteirista de documentário narrado (só narração, sem "
        f"personagem nem protagonista, salvo ficha abaixo). Crie "
        f"exatamente {target} cenas curtas (~6s de fala cada) no estilo "
        f"{style}, narração em {lang_name}, a partir da ideia: {idea}. "
        f"Estrutura obrigatória, nesta ordem: {plan}. Regras de "
        f"retenção: cena 1 é gancho nos primeiros segundos (pergunta "
        f"aberta ou afirmação forte, sem introdução morna); cena 2 faz "
        f"a promessa e abre o loop que só fecha no clímax; cada marco "
        f"sobe a escala com um número/fato forte — use só números que "
        f"você sabe serem verdadeiros ou que estejam na ideia, NUNCA "
        f"invente estatística; termine marcos com loop aberto p/ o "
        f"próximo; respiros recapitulam em uma frase; penúltima cena "
        f"responde a pergunta do gancho; última fecha com imagem final "
        f"+ CTA (comentar/seguir). "
        f"Personagens: {chars or 'nenhum — só narração'}. "
        f"title/narration em {lang_name}; location/action em inglês "
        f"(prompt visual, sem pessoas). "
        'Responda SOMENTE JSON: {"scenes":[{"title":"","location":"",'
        '"action":"","narration":"","dialogue":""}]} /no_think')
    headers = {"Authorization": f"Bearer {_llm_api_key()}"} \
        if _llm_api_key() else {}
    # Endpoint local/Pod não passa por proxy do ambiente.
    trust_env = not any(h in cfg["url"] for h in
                        ("127.0.0.1", "localhost", "proxy.runpod.net"))
    with httpx.Client(trust_env=trust_env) as client:
        r = client.post(f"{cfg['url']}/chat/completions",
                        json={"model": cfg["model"],
                              "messages": [{"role": "user",
                                            "content": prompt}],
                              "temperature": 0.7,
                              "max_tokens": min(16000,
                                                max(1200, target * 220))},
                        headers=headers, timeout=cfg["timeout_seconds"])
    r.raise_for_status()
    text = r.json()["choices"][0]["message"]["content"]
    data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    return data["scenes"]

# 2. Diretor ----------------------------------------------------------------
def diretor(scenes, duration_seconds):
    per = duration_seconds / max(1, len(scenes))
    for i, s in enumerate(scenes):
        act = ACTS[min(len(ACTS) - 1, i * len(ACTS) // max(1, len(scenes)))][0]
        # Documentário narrado: sequência = fase da estrutura
        # (Gancho/Marco N/Clímax...); atos só no legado/personagem
        # ou roteiro do usuário sem fase carimbada.
        s["sequence_name"] = (s.get("title") if s.get("structure_phase")
                              else act)
        s["camera"] = (BEATS[i % len(BEATS)][1]
                       if config.characters_enabled()
                       else NARRATION_CAMERAS[i % len(NARRATION_CAMERAS)])
        s["duration_seconds"] = round(per, 2)
        s["idx"] = i
    return scenes

# 3. Diretor de arte ---------------------------------------------------------
def diretor_de_arte(style, aspect):
    return {"style": style, "style_prompt": STYLE_PROMPTS.get(style, STYLE_PROMPTS["cinematografico"]),
            "aspect": aspect,
            "palette": ("bright vivid saturated colors, luminous, "
                        "high contrast, well-lit"
                        if style in ("documentario", "educativo")
                        else "deep blue night tones with warm amber accents"),
            "grade": ("bright saturated color grade, never dark or black"
                      if style in ("documentario", "educativo")
                      else "consistent teal-and-amber cinematic grade across all scenes")}

# 4. Continuidade ------------------------------------------------------------
def character_bible(c):
    bits = [c.get("appearance"), c.get("hair"), c.get("wardrobe"), c.get("traits")]
    desc = ", ".join(b for b in bits if b)
    return (f"{c['name']}, {c.get('age_visual') or 'adult'}, {desc}. "
            f"Same face, same hairstyle, same outfit in every scene. "
            f"Personality: {c.get('personality') or 'expressive'}. "
            f"Reference: {c.get('reference_notes') or 'fixed character sheet'}")

def continuidade(scenes, characters):
    characters = _active_characters(characters)
    names = [c["name"] for c in characters]
    prev_location = None
    for s in scenes:
        s["character_names"] = names
        s["continuity"] = (
            ("Manter identidade, figurino e paleta. " if names else
             "Narração sem personagem: manter paleta e coerência visual do tema. ")
            + (f"Veio de: {prev_location}. " if prev_location else "Cena de abertura. ")
            + "Terminar em estado que conecta com a próxima cena.")
        prev_location = s["location"]
    return scenes

# 5. Produtor visual ---------------------------------------------------------
def produtor_visual(scenes, characters, art):
    characters = _active_characters(characters)
    bibles = " | ".join(character_bible(c) for c in characters)
    base_seed = characters[0]["seed"] if characters and characters[0].get("seed") else 42
    for s in scenes:
        cast = (f"{bibles}. " if bibles and
                s['location'] not in ("outer space", "deep ocean") else "")
        identity = ("consistent character identity, same costume and "
                    "hairstyle as reference sheet" if cast else
                    "narration only, no character, no protagonist, no people")
        s["prompt"] = (
            f"{art['style_prompt']}. {cast}Location: {s['location']}. "
            f"Action: {s['action']}. Camera: {s['camera']}. "
            f"Palette: {art['palette']}. {art['grade']}. "
            f"Aspect ratio {art['aspect']}, {identity}.")
        s["negative_prompt"] = (NEGATIVE if cast else
                                "people, person, character, protagonist, "
                                "face, hands, text, watermark, logo, "
                                "blurry, low quality, dark, black")
        s["seed"] = base_seed + s["idx"]  # seed-base fixo do elenco + variação por cena
    return scenes

# 6. Diretor de áudio --------------------------------------------------------
def diretor_de_audio(scenes, characters):
    characters = _active_characters(characters)
    voices = {c["name"]: (c.get("voice") or "narrador_ptbr") for c in characters}
    # Narração em inglês (ex.: Beyond Curious) usa voz en-US do Kokoro.
    text = " ".join((s.get("narration") or "") for s in scenes).lower()
    en_hits = len(re.findall(r"\b(the|and|you|earth|sun|minutes|would|with)\b", text))
    pt_hits = len(re.findall(r"\b(o|a|de|que|você|terra|sol|minutos|com)\b", text))
    english = en_hits > pt_hits and en_hits >= 5
    # Agente de Orquestra: clima pelo conteúdo (nunca alegre num terror),
    # com arco por cena — substitui o rodízio fixo de climas.
    from . import orchestra, voice as _voice
    analysis = orchestra.classify_mood(text, scenes)
    for entry in analysis["arc"]:
        scenes[entry["scene"]]["music_mood"] = entry["mood"]
        scenes[entry["scene"]]["music_intensity"] = entry["intensity"]
    # Voz padrão aprovada (17 dez 2026): preset emocional limpa v2 com
    # narrador pelo clima DOMINANTE da produção (masculino emocional p/
    # ciência, feminina af_heart p/ mistério/emoção), sem alternar no
    # meio do vídeo. Original só com BEYOND_VOICE_PRESET=original.
    # Personagem legado mantém a voz da ficha, como antes.
    preset = _voice.resolve_preset(getattr(config, "VOICE_PRESET", None))
    narrator = _voice.choose_narrator(
        mood=analysis["mood"],
        requested=getattr(config, "VOICE_NARRATOR", "auto"),
        language="en" if english else "pt")
    for s in scenes:
        if voices and s["character_names"] and not english:
            s["voice"] = voices.get(s["character_names"][0], "narrador_ptbr")
            s["voice_explicit"] = True
        elif voices and english:
            s["voice"] = "en_us_michael"  # comportamento legado c/ elenco
            s["voice_explicit"] = True
        else:
            s["voice"] = narrator["scene_voice"]
            s["narrator"] = narrator["narrator"]
        s["voice_preset"] = preset
        s["language"] = "en" if english else "pt"
    return {"voices": voices,
            "narrator": narrator,
            "voice_preset": preset,
            "music": f"Agente de Orquestra: clima {analysis['label']} "
                     f"(intensidade {analysis['intensity']}); melodia livre "
                     "de banco ou composição própria, com ducking sob a voz",
            "orchestra": {"mood": analysis["mood"],
                          "intensity": analysis["intensity"],
                          "matched": analysis["matched"]},
            "tts": "Kokoro-82M (Apache-2.0) via TTS_COMMAND + preset "
                   "emocional limpa v2 por padrão (narrador pelo clima: "
                   f"{narrator['narrator']}/{narrator['kokoro_voice']}); "
                   "Kokoro original só com pedido explícito; sem TTS, "
                   "só trilha + legendas"}

# 7. Editor e 8. QC vivem em pipeline.py (montagem FFmpeg + ffprobe) --------
def build_bible(idea, style, aspect, duration_seconds, characters, origin):
    characters = _active_characters(characters)
    art = diretor_de_arte(style, aspect)
    return {"idea": idea, "style": style, "aspect": aspect,
            "mode": "personagens_legado" if characters else "video_narrado",
            "duration_seconds": duration_seconds, "script_origin": origin,
            "art_direction": art,
            "characters": [{**{k: c.get(k) for k in
                                ("name","role","age_visual","appearance","hair","wardrobe",
                                 "traits","personality","voice","reference_notes","seed","color")},
                            "bible": character_bible(c)} for c in characters]}
