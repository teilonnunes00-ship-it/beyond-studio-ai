"""Agentes de produção do BEYOND STUDIO AI.

Cada agente é uma etapa determinística e auditável. Quando LLM_BASE_URL está
configurado (Ollama ou qualquer API compatível com OpenAI), o Roteirista usa
o modelo de linguagem; sem ele, usa o motor de roteiro local por estruturas
narrativas. Nenhuma etapa finge ter chamado um modelo que não chamou: a
origem fica registrada na bíblia da produção.
"""
import hashlib, json, re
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
def roteirista(idea, script, duration_seconds, characters, style):
    """Retorna (cenas_brutas, origem). Cada cena ~6s de tela."""
    target = max(3, round(duration_seconds / 6))
    characters = _active_characters(characters)
    if config.LLM_BASE_URL:
        try:
            scenes = _llm_scenes(idea, script, target, characters, style)
            if scenes:
                return scenes, f"llm:{config.LLM_MODEL}"
        except Exception:
            pass  # cai para o motor local; a origem registrada mostra isso
    hero = characters[0]["name"] if characters else None  # sem personagem: só narração
    # ideia em várias linhas = roteiro por cenas (uma linha por beat)
    idea_lines = [ln.strip() for ln in (idea or "").splitlines() if ln.strip()]
    if not script and len(idea_lines) >= 3:
        script = idea
    if script and (len(script.strip()) > 80 or "\n" in script.strip()):
        chunks = _split_script(script, target)
        scenes = []
        for i, chunk in enumerate(chunks):
            low = chunk.lower()
            # Documentário espacial: visual a partir do conteúdo da fala,
            # sem personagem genérico nem locação urbana.
            ocean_keys = ("ocean", "deep sea", "bloop", "underwater",
                          "submarine", "whale", "jellyfish", "anglerfish",
                          "bioluminescent", "pressure can crush", "moon better",
                          "hiding in the darkness", "glow in the dark")
            if any(k in low for k in ocean_keys):
                # Documentário oceânico: visual do conteúdo, sem
                # protagonista genérico, sempre brilhante/colorido.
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
                # Narração/documentário: visual nasce do conteúdo falado,
                # sem protagonista nem locação urbana inventada.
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
        return scenes, "roteiro_do_usuario"
    scenes = []
    for i in range(target):
        act, purpose = ACTS[min(len(ACTS) - 1, i * len(ACTS) // target)]
        beat, _cam = BEATS[i % len(BEATS)]
        if hero:
            location = LOCATIONS[i % len(LOCATIONS)]
            action = f"{hero} {beat}"
            narration = (f"{idea.strip().rstrip('.')}. "
                         f"Neste momento, {hero} {beat} — e nada volta a ser como antes.")
        else:
            # Só narração: nenhum personagem é criado ou mencionado.
            location = "documentary scene"
            action = (f"{idea.strip().rstrip('.')}, bright vivid documentary "
                      "footage, no people, no character, saturated colors")
            narration = f"{idea.strip().rstrip('.')}."
        scenes.append({
            "title": f"{act.split('—')[1].strip()} {i+1}",
            "location": location,
            "action": action,
            "narration": narration,
            "dialogue": "",
            "_purpose": purpose,
        })
    return scenes, "motor_local_estruturas_narrativas"

def _split_script(script, target):
    parts = [p.strip() for p in re.split(r"\n\s*\n|(?<=[.!?])\s+", script) if p.strip()]
    if not parts:
        parts = [script.strip()]
    while len(parts) < target:  # estende reaproveitando com respiro narrativo
        parts.append(parts[len(parts) % max(1, len(parts))])
    # agrupa se houver partes demais
    if len(parts) > target:
        grouped, per = [], len(parts) / target
        for i in range(target):
            grouped.append(" ".join(parts[int(i*per):int((i+1)*per)]) or parts[-1])
        parts = grouped
    return parts[:target]

def _llm_scenes(idea, script, target, characters, style):
    chars = "; ".join(f"{c['name']} ({c.get('appearance','')})" for c in characters)
    prompt = (
        f"Você é roteirista. Crie exatamente {target} cenas curtas em português brasileiro "
        f"para um vídeo de estilo {style}. Ideia: {idea}. Roteiro base: {script or 'nenhum'}. "
        f"Personagens: {chars or 'nenhum — só narração, sem personagem nem protagonista'}. "
        'Responda SOMENTE JSON: {"scenes":[{"title":"","location":"","action":"",'
        '"narration":"","dialogue":""}]} /no_think')
    headers = {"Authorization": f"Bearer {config.LLM_API_KEY}"} if config.LLM_API_KEY else {}
    client = httpx.Client(trust_env=not any(h in config.LLM_BASE_URL for h in ("127.0.0.1","localhost")))
    r = client.post(f"{config.LLM_BASE_URL.rstrip('/')}/chat/completions",
                   json={"model": config.LLM_MODEL,
                         "messages": [{"role": "user", "content": prompt}],
                         "temperature": 0.8, "max_tokens": 1200},
                   headers=headers, timeout=180)
    r.raise_for_status()
    text = r.json()["choices"][0]["message"]["content"]
    data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    return data["scenes"][:target]

# 2. Diretor ----------------------------------------------------------------
def diretor(scenes, duration_seconds):
    per = duration_seconds / max(1, len(scenes))
    for i, s in enumerate(scenes):
        act = ACTS[min(len(ACTS) - 1, i * len(ACTS) // max(1, len(scenes)))][0]
        s["sequence_name"] = act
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
    for s in scenes:
        s["voice"] = "en_us_michael" if english else (
            voices.get(s["character_names"][0], "narrador_ptbr")
            if s["character_names"] else "narrador_ptbr")
    # Agente de Orquestra: clima pelo conteúdo (nunca alegre num terror),
    # com arco por cena — substitui o rodízio fixo de climas.
    from . import orchestra
    analysis = orchestra.classify_mood(text, scenes)
    for entry in analysis["arc"]:
        scenes[entry["scene"]]["music_mood"] = entry["mood"]
        scenes[entry["scene"]]["music_intensity"] = entry["intensity"]
    return {"voices": voices,
            "music": f"Agente de Orquestra: clima {analysis['label']} "
                     f"(intensidade {analysis['intensity']}); melodia livre "
                     "de banco ou composição própria, com ducking sob a voz",
            "orchestra": {"mood": analysis["mood"],
                          "intensity": analysis["intensity"],
                          "matched": analysis["matched"]},
            "tts": "Kokoro-82M (Apache-2.0, pt-BR) via TTS_COMMAND + "
                   "voz original, sem humanização por padrão; sem TTS, só trilha + legendas"}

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
