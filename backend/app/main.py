from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from . import ace_step, agents, audio_agent, auth, cinematic, config, db, drive_bank, editor, effects, gpu_control, orchestra, pipeline, retention, retention_briefing, retention_learning, runpod_client, smart_placement, stickers, stock, storyboard, subtitles, supervisor, visual_ai, visual_audit, voice, voice_humanize, youtube_analytics
from .presets import GPU_PRICES, PRESETS, estimate_cost, scene_count
from .engines import ENGINES
from .models_catalog import VIDEO_FALLBACK_CHAIN, catalog_with_status

app = FastAPI(title="BEYOND STUDIO AI", version="0.1.0",
              description="Estúdio de VÍDEO NARRADO com IA: ideia/roteiro → "
                          "narração → cenas do tema → montagem → MP4. "
                          "Sem personagem (flag legada BEYOND_CHARACTERS=1 "
                          "reativa o sistema antigo, desligado por padrão).")
ROOT = Path(__file__).resolve().parents[2]

from fastapi import Header as _Header
def guarded_user(authorization: str = _Header(default="")):
    if config.public_tunnel():
        return auth.current_user(authorization)
    return None

@app.on_event("startup")
def startup():
    db.init()
    # Usuário-semente (Pod GPU): mesmo login do controlador, via .env.
    import os
    email = os.getenv("BEYOND_ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("BEYOND_ADMIN_PASSWORD", "")
    if email and password and not db.one(
            "SELECT id FROM users WHERE email=?", (email,)):
        db.insert("users", {"id": db.uid(), "email": email, "name": "Admin",
                            "password_hash": auth.hash_password(password),
                            "created_at": db.now()})
    pipeline.resume_pending()

# ---- modelos de entrada ----
class RegisterIn(BaseModel):
    email: str; password: str = Field(min_length=6); name: str = ""
class LoginIn(BaseModel):
    email: str; password: str
class ProjectIn(BaseModel):
    title: str; idea: str = ""; style: str = "documentario"; aspect: str = "16:9"
class CharacterIn(BaseModel):
    name: str; role: str = "personagem"; age_visual: str = ""; appearance: str = ""
    hair: str = ""; wardrobe: str = ""; traits: str = ""; personality: str = ""
    voice: str = "narrador_ptbr"; reference_notes: str = ""; color: str = "#ffaa3c"
    reference_image: str = ""
class ProductionIn(BaseModel):
    title: str; idea: str; script: str = ""; style: str = "documentario"
    aspect: str = "16:9"; duration_minutes: float = Field(default=5, ge=0.1, le=30)
    engine: str = "local_preview"; preset: str = "profissional"
    gpu: str = "l40_community"; use_keyframe: bool = False
    # Legendas animadas + textos na tela já na geração
    subtitle_style: dict = {}
    opening_title: str = ""; final_cta: str = ""
    screen_texts: list = []
class EstimateIn(BaseModel):
    duration_minutes: float = Field(default=5, ge=0.1, le=30)
    preset: str = "profissional"; gpu: str = "l40_community"; workers: int = 1
    scenes: int = 0

# ---- saúde / motores ----
@app.get("/api/health")
def health():
    engines = [e.health() for e in ENGINES.values()]
    if config.public_tunnel():
        for e in engines:
            e.pop("workers", None)
            if "127.0.0.1" in str(e.get("detail", "")):
                e["detail"] = "worker GPU offline" if not e.get("available") else "ok"
    return {"status": "ok", "service": "BEYOND STUDIO AI", "version": "0.1.0",
            "mode": "video_narrado",
            "characters_enabled": config.characters_enabled(),
            "engines": engines,
            "llm": config.LLM_MODEL if config.LLM_BASE_URL else "motor local (sem LLM configurado)",
            "tts": "configurado" if config.TTS_COMMAND else "cama musical + legendas (sem TTS)",
            "comfyui_workers": [] if config.public_tunnel() else config.COMFYUI_URLS,
            "runpod_auto_stop": runpod_client.auto_stop_status()}

@app.get("/api/presets")
def presets(user=Depends(guarded_user)):
    """Presets de geração + preços de placa p/ o estimador (UI)."""
    return {"presets": {k: {**v, "input_sizes": {a: list(s) for a, s in v["input_sizes"].items()}}
                        for k, v in PRESETS.items()},
            "gpus": GPU_PRICES}

@app.post("/api/estimate")
def estimate(data: EstimateIn, user=Depends(guarded_user)):
    """Estimativa de custo GPU antes de gerar (não é orçamento)."""
    if data.preset not in PRESETS:
        raise HTTPException(422, f"Preset inválido. Opções: {list(PRESETS)}")
    if data.gpu not in GPU_PRICES:
        raise HTTPException(422, f"Placa inválida. Opções: {list(GPU_PRICES)}")
    scenes = data.scenes or scene_count(data.duration_minutes * 60)
    return estimate_cost(scenes, data.preset, data.gpu, data.workers)

@app.get("/api/models")
def models(user=Depends(guarded_user)):
    """Catálogo de modelos gratuitos por etapa, com disponibilidade real."""
    catalog = catalog_with_status()
    return {"models": catalog,
            "available": sum(1 for m in catalog if m["available"]),
            "total": len(catalog),
            "video_fallback_chain": VIDEO_FALLBACK_CHAIN}

@app.get("/api/stock/search")
def stock_search(type: str = "image", q: str = "cinematic city night", limit: int = 8,
                 user=Depends(guarded_user)):
    """Bancos gratuitos de imagem/vídeo/áudio (Openverse, Wikimedia; Pexels/Pixabay com chave)."""
    try:
        return stock.search(type, q, limit=max(1, min(limit, 20)))
    except ValueError as e:
        raise HTTPException(422, str(e))

# ---- BEYOND VISUAL AI (planejamento visual: banco primeiro, IA só no que falta) ----
class VisualPlanIn(BaseModel):
    script: str = Field(min_length=1)
    title: str = ""; aspect: str = "9:16"; style: str = ""
    target_seconds: float = Field(default=0, ge=0, le=1800)
    search_banks: bool = True
    candidates_per_scene: int = Field(default=6, ge=1, le=20)

@app.post("/api/visual/plan")
def visual_plan(data: VisualPlanIn, user=Depends(auth.current_user)):
    """Plano visual cena a cena: tipo de material, busca nos bancos com
    pontuação/licença/atribuição e prompt FLUX só p/ cena sem material
    adequado. Não gera imagem nem liga GPU — é a etapa de planejamento
    que alimenta storyboard/animação/montagem."""
    if data.aspect not in visual_ai.ASPECT_SIZES:
        raise HTTPException(422, f"Aspecto inválido. Opções: {list(visual_ai.ASPECT_SIZES)}")
    return visual_ai.plan_visuals(
        data.script, title=data.title, aspect=data.aspect, style=data.style,
        target_seconds=data.target_seconds, search_banks=data.search_banks,
        candidates_per_scene=data.candidates_per_scene)

@app.get("/api/visual/capabilities")
def visual_capabilities(user=Depends(guarded_user)):
    """O que o Beyond Visual AI já faz e o que é roadmap (sem fingir)."""
    return {"module": "BEYOND VISUAL AI",
            "rule": ("planejar primeiro, pesquisar nos bancos, gerar só o "
                     "necessário, edição humana em todas as etapas"),
            "material_types": list(visual_ai.MATERIAL_TYPES),
            "banks": ["Drive do Teilon (Banco de imagens, primeiro, "
                      "com filtro rígido de formato)", "NASA", "Pixabay",
                      "Wikimedia Commons", "Openverse", "Internet Archive"],
            "available": ["planejamento visual por cena",
                          "busca e pontuação de candidatos nos bancos",
                          "registro de origem/licença/autor",
                          "prompt FLUX p/ cena sem material adequado",
                          "auditoria automática de imagem antes do render "
                          "(conflito tipo Sol/Lua bloqueia e tenta a "
                          "alternativa seguinte)",
                          "storyboard aprovável via API (aprovar/trocar/"
                          "rejeitar cena antes de renderizar)"],
            "roadmap": ["storyboard visual na interface (API pronta)",
                        "edição por texto / image-to-image",
                        "inpainting/outpainting",
                        "geração FLUX em lote do plano aprovado"]}

# ---- AUDITORIA DE IMAGEM + STORYBOARD APROVÁVEL (antes do render) ----
@app.get("/api/visual/audit/capabilities")
def visual_audit_capabilities(user=Depends(guarded_user)):
    """Auditoria automática: confere imagem x narração antes de
    renderizar (conflito forte bloqueia; sem evidência avisa)."""
    return visual_audit.capabilities()

class StoryboardIn(BaseModel):
    script: str = Field(min_length=1)
    title: str = ""; aspect: str = "16:9"; style: str = ""
    target_seconds: float = Field(default=0, ge=0, le=1800)
    search_banks: bool = True

class StoryboardActionIn(BaseModel):
    scene_id: str = ""
    action: str = Field(pattern="^(approve|approve_all|reject|swap)$")
    reason: str = ""; treatment: str = "gerar_ia"
    alternative_index: int = 0

@app.get("/api/storyboard/capabilities")
def storyboard_capabilities(user=Depends(guarded_user)):
    return storyboard.capabilities()

@app.post("/api/storyboard")
def storyboard_create(data: StoryboardIn, user=Depends(auth.current_user)):
    """Plano visual + auditoria viram storyboard aprovável: cenas com
    miniatura, narração, origem/licença, transição e auditoria,
    aguardando aprovação. Não renderiza nem liga GPU."""
    if data.aspect not in visual_ai.ASPECT_SIZES:
        raise HTTPException(422, f"Aspecto inválido. Opções: {list(visual_ai.ASPECT_SIZES)}")
    plan = visual_ai.plan_visuals(
        data.script, title=data.title, aspect=data.aspect, style=data.style,
        target_seconds=data.target_seconds, search_banks=data.search_banks)
    board = storyboard.build_storyboard(plan, title=data.title)
    storyboard.save(board)
    return {"storyboard": board, "summary": storyboard.summary(board),
            "render": storyboard.render_report(board)}

@app.get("/api/storyboard/{board_id}")
def storyboard_get(board_id: str, user=Depends(auth.current_user)):
    try:
        board = storyboard.load(storyboard_id=board_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Storyboard não encontrado")
    return {"storyboard": board, "summary": storyboard.summary(board),
            "render": storyboard.render_report(board)}

@app.post("/api/storyboard/{board_id}/action")
def storyboard_action(board_id: str, data: StoryboardActionIn,
                      user=Depends(auth.current_user)):
    """Aprovar / aprovar todas / rejeitar / trocar cena do storyboard.
    Só com tudo aprovado (ou rejeitado tratado) o render é liberado."""
    try:
        board = storyboard.load(storyboard_id=board_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Storyboard não encontrado")
    try:
        if data.action == "approve":
            board = storyboard.approve(board, data.scene_id)
        elif data.action == "approve_all":
            board = storyboard.approve_all(board)
        elif data.action == "reject":
            board = storyboard.reject(board, data.scene_id,
                                      reason=data.reason,
                                      treatment=data.treatment)
        else:
            board = storyboard.swap(board, data.scene_id,
                                    alternative_index=data.alternative_index)
    except (KeyError, ValueError, IndexError) as e:
        raise HTTPException(422, str(e))
    storyboard.save(board)
    return {"storyboard": board, "summary": storyboard.summary(board),
            "render": storyboard.render_report(board)}

# ---- BANCO DRIVE DO TEILON (pasta "Banco de imagens", fonte oficial) ----
@app.get("/api/drive-bank/status")
def drive_bank_status(user=Depends(auth.current_user)):
    """Estado real da conexão com o Drive + tamanho do catálogo.
    Sem conexão, devolve a URL de conexão (passo do Teilon)."""
    return drive_bank.status()

@app.post("/api/drive-bank/sync")
def drive_bank_sync(user=Depends(auth.current_user)):
    """Relista a pasta do Drive (ela cresce com o tempo) e atualiza o
    catálogo de metadados. Não baixa imagens."""
    result = drive_bank.sync(force=True)
    items = result.pop("items", [])
    from collections import Counter
    return {**result, "catalog_items": len(items),
            "aspects": dict(Counter(i.get("aspect") or "?" for i in items))}

@app.get("/api/drive-bank/capabilities")
def drive_bank_capabilities(user=Depends(guarded_user)):
    return drive_bank.capabilities()

# ---- AGENTE DE ORQUESTRA (só música de fundo; voz original padrão) ----
class OrchestraPlanIn(BaseModel):
    script: str = Field(min_length=1)
    scenes: list = []
    duration_seconds: float = Field(default=60, ge=1, le=1800)
    search_banks: bool = True
    humanize_amount: float = Field(default=0.0, ge=0, le=0.30)

@app.get("/api/effects/capabilities")
def effects_capabilities(user=Depends(guarded_user)):
    """Biblioteca de filtros/efeitos (effects.py): presets por
    categoria, diretor por clima da cena, frei0r como adaptador
    opcional detectado, Natron/Blender como roadmap."""
    return effects.capabilities()

class SupervisorCheckIn(BaseModel):
    context: dict = {}
    options: dict = {}

@app.get("/api/supervisor/capabilities")
def supervisor_capabilities(user=Depends(guarded_user)):
    """Supervisor (supervisor.py): monitora os agentes, valida saídas
    contra critérios objetivos, corrige o seguro e escala o resto."""
    return supervisor.capabilities()

@app.post("/api/supervisor/check")
def supervisor_check(data: SupervisorCheckIn,
                     user=Depends(guarded_user)):
    """Valida um contexto de produção (cenas, legenda, áudio,
    overlays, créditos, QC, arquivo) e devolve nota, correções
    seguras aplicadas no contexto e escalações. Nunca publica."""
    sup = supervisor.Supervisor(options=data.options or None)
    return sup.supervise(data.context or {})

@app.get("/api/supervisor/status")
def supervisor_status(user=Depends(guarded_user)):
    """Regras de prevenção aprendidas de erros recorrentes."""
    return {"enabled": supervisor.normalize_options()["enabled"],
            "recurring_rules": supervisor.recurring_rules()}

@app.get("/api/voice/capabilities")
def voice_capabilities(user=Depends(guarded_user)):
    """Voz (voice.py): preset emocional limpa opt-in — limpeza de ruído
    mensurável + emoção por clima; padrão Kokoro original."""
    return voice.capabilities()

@app.get("/api/audio-agent/capabilities")
def audio_agent_capabilities(user=Depends(guarded_user)):
    """Agente de Áudio (audio_agent.py): verifica narração/melodia/mix,
    orquestra com o visual e garante falas corretas; o supervisor
    fiscaliza o relatório dele."""
    return audio_agent.capabilities()

class AudioAgentCheckIn(BaseModel):
    scenes: list = []
    speech: dict = {}
    music: dict = {}
    mix: dict = {}
    scene_levels_db: list = []
    options: dict = {}

@app.post("/api/audio-agent/check")
def audio_agent_check(data: AudioAgentCheckIn,
                      user=Depends(guarded_user)):
    """Verifica fala × roteiro (palavras ouvidas do Whisper), melodia,
    mix, transições e devolve o plano de orquestração por cena."""
    agent = audio_agent.AudioAgent(data.options or None)
    return agent.verify_production(
        scenes=data.scenes or None,
        speech=data.speech or None,
        music=data.music or None,
        mix=data.mix or None,
        scene_levels_db=data.scene_levels_db or None)

@app.get("/api/retention/capabilities")
def retention_capabilities(user=Depends(guarded_user)):
    """Agentes de retenção (retention.py): gancho, ritmo/reengate,
    movimento/texto e QC pré-render pontuado, sem UI."""
    return retention.capabilities()

class RetentionCurveIn(BaseModel):
    source: object = []          # CSV texto, JSON ou marcos manuais
    duration_seconds: float = Field(default=0, ge=0, le=7200)
    chapters: list = []
    views: int = Field(default=0, ge=0)
    reported_avg_seconds: float = Field(default=0, ge=0)
    reported_avg_pct: float = Field(default=0, ge=0, le=200)
    title: str = ""
    save_rules: bool = False

@app.get("/api/retention/learning/capabilities")
def retention_learning_capabilities(user=Depends(guarded_user)):
    """Loop de aprendizado de retenção: curva própria, regras p/ QC,
    concorrente só dado público, adaptador OAuth opcional."""
    return retention_learning.capabilities()

@app.post("/api/retention/learning/analyze")
def retention_learning_analyze(data: RetentionCurveIn,
                               user=Depends(guarded_user)):
    """Analisa curva de retenção do canal dele (CSV/JSON/marcos).
    Não altera vídeo publicado; save_rules grava regras p/ o QC."""
    try:
        points = retention_learning.ingest(
            data.source, data.duration_seconds or None)
        analysis = retention_learning.analyze_curve(
            points, data.duration_seconds or None,
            chapters=data.chapters or None,
            views=data.views or None,
            reported_avg_seconds=data.reported_avg_seconds or None,
            reported_avg_pct=data.reported_avg_pct or None,
            title=data.title)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    rules = retention_learning.learned_rules_from([analysis])
    saved = None
    if data.save_rules:
        saved = str(retention_learning.save_rules(rules))
    return {"analysis": analysis, "learned_rules": rules,
            "rules_saved_to": saved}

class PublicVideosIn(BaseModel):
    videos: list = []

@app.post("/api/retention/learning/public-analysis")
def retention_public_analysis(data: PublicVideosIn,
                              user=Depends(guarded_user)):
    """Concorrentes com dado PÚBLICO apenas (views/idade/outlier).
    Retenção de concorrente é privada e nunca é estimada."""
    return retention_learning.analyze_public_videos(data.videos)

class AnalyticsFetchIn(BaseModel):
    video_id: str = Field(min_length=1)
    duration_seconds: float = Field(gt=0, le=7200)
    title: str = ""
    save_history: bool = True
    save_rules: bool = False

@app.get("/api/retention/learning/analytics/status")
def analytics_status(user=Depends(guarded_user)):
    """Estado do OAuth da Analytics API (sem expor credencial)."""
    return youtube_analytics.status()

@app.post("/api/retention/learning/analytics/fetch")
def analytics_fetch(data: AnalyticsFetchIn,
                    user=Depends(guarded_user)):
    """Curva/métricas/tráfego reais do vídeo dele via API oficial.
    Token só por ambiente/cofre; sem autorização, not_authorized."""
    result = youtube_analytics.fetch_video(
        data.video_id, data.duration_seconds, title=data.title)
    if result.get("status") == "ok":
        if data.save_history:
            result["history_id"] = youtube_analytics.record_snapshot(
                result)
        if data.save_rules and result.get("learned_rules"):
            result["rules_saved_to"] = str(
                retention_learning.save_rules(
                    result["learned_rules"]))
    return result

@app.get("/api/retention/learning/history")
def retention_history(user=Depends(guarded_user)):
    """Histórico SQLite local + comparação entre vídeos dele."""
    return {"snapshots": youtube_analytics.list_history(),
            "comparison": youtube_analytics.compare_videos()}

@app.get("/api/retention/learning/briefing")
def retention_briefing_get(fmt: str = "long",
                           user=Depends(guarded_user)):
    """Briefing pré-produção dos últimos 10 vídeos do formato
    (long|short), regenerado do histórico local."""
    if fmt not in ("long", "short"):
        raise HTTPException(422, "fmt deve ser long ou short")
    briefing = retention_briefing.build_briefing(
        youtube_analytics.history_records(), fmt)
    retention_briefing.save_briefing(briefing)
    return briefing

@app.post("/api/retention/learning/sync-latest")
def retention_sync_latest(user=Depends(guarded_user)):
    """Atualiza a janela dos últimos 10 com a API oficial (OAuth
    dele). Sem autorização: not_authorized + cobertura manual."""
    return youtube_analytics.sync_latest_videos()

class ManualCurveIn(BaseModel):
    video_id: str = ""
    title: str = ""
    duration_seconds: float = Field(gt=0, le=7200)
    source: object = []
    format: str = ""
    theme: str = ""
    opening_type: str = ""
    published_at: str = ""
    views: int = Field(default=0, ge=0)

@app.post("/api/retention/learning/register-manual")
def retention_register_manual(data: ManualCurveIn,
                              user=Depends(guarded_user)):
    """Entrada manual (CSV/print) p/ a janela dos últimos 10."""
    try:
        return youtube_analytics.register_manual(
            data.video_id, data.title, data.duration_seconds,
            data.source, fmt=data.format, theme=data.theme,
            opening_type=data.opening_type,
            published_at=data.published_at,
            views=data.views or None)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc))

@app.get("/api/stickers/capabilities")
def stickers_capabilities(user=Depends(guarded_user)):
    """Biblioteca de stickers (stickers.py): conjunto curado Noto
    animado + Twemoji estático (CC BY 4.0), agente ligado à retenção,
    overlay FFmpeg e créditos automáticos. OpenMoji/AnimatEmojis fora."""
    return stickers.capabilities()

@app.get("/api/stickers/catalog")
def stickers_catalog(q: str = "", category: str = "",
                     user=Depends(guarded_user)):
    """Catálogo de stickers com busca por palavra-chave PT/EN."""
    return {"items": stickers.search(q, category or None),
            "sources": stickers.SOURCES}

@app.get("/api/smart-placement/capabilities")
def smart_placement_capabilities(user=Depends(guarded_user)):
    """Posicionamento inteligente de overlays (smart_placement.py):
    saliência clássica numpy/PIL desvia stickers/pop-ups/título/CTA
    do objeto principal; YOLO AGPL fora, SAM/MediaPipe roadmap."""
    return smart_placement.capabilities()

@app.get("/api/cinematic/capabilities")
def cinematic_capabilities(user=Depends(guarded_user)):
    """Linguagem cinematográfica sem GPU: Ken Burns, push-through,
    contador de tempo de luz, destaques, grade única, whoosh."""
    return cinematic.capabilities()

@app.post("/api/orchestra/plan")
def orchestra_plan(data: OrchestraPlanIn, user=Depends(auth.current_user)):
    """Plano musical: clima/arco do roteiro, trilha de banco livre
    adequada ou composição própria (incompatível é rejeitada, ex.:
    música animada num terror), mixagem com ducking sob a voz original
    (humanização desligada por padrão). Não renderiza nem liga GPU."""
    return orchestra.plan_orchestra(
        data.script, scenes=data.scenes,
        duration_seconds=data.duration_seconds,
        search_banks=data.search_banks,
        humanize_amount=data.humanize_amount)

@app.get("/api/orchestra/capabilities")
def orchestra_capabilities(user=Depends(guarded_user)):
    """O que o Agente de Orquestra já faz e o que é roadmap (sem fingir)."""
    return {"module": "AGENTE DE ORQUESTRA",
            "rule": "a música encaixa no conteúdo; clima incompatível é rejeitado",
            "moods": {m: spec["label"] for m, spec in orchestra.MOODS.items()},
            "available": ["análise de clima do roteiro/cenas com arco",
                          "trilha de banco livre pontuada por clima/licença",
                          "composição procedural livre por clima (sem GPU): "
                          "pads em camadas com detune, filtro animado, "
                          "progressão com extensões/inversões/variação, "
                          "GERADOR DE MELODIA: motivo em frases que "
                          "evoluem + arpejos + pulso por clima, melodia "
                          "audível sob a fala e plena em intro/pausas/"
                          "outro, reverb de sala",
                          "mixagem com ducking suave (lookahead), cama "
                          "-18 dB RMS, base -9, duck -6, mix ~-15 LUFS",
                          "registro de origem/licença da trilha",
                          "voz original do Kokoro por padrão; humanização "
                          "é opção explícita, desligada (amount=0)"],
            "voice_humanize": voice_humanize.params(config.VOICE_HUMANIZE),
            "music_engine": orchestra.music_engine(),
            "ace_step": ace_step.capabilities(),
            "roadmap": ["ACE-Step rodando no Pod GPU (adapter pronto, "
                        "opt-in BEYOND_MUSIC_ENGINE=ace-step; fallback "
                        "automático p/ orquestra procedural)",
                        "clonagem de voz (Chatterbox/Qwen3-TTS)",
                        "sincronia de clímax musical com cortes da timeline"]}

# ---- usuários ----
@app.post("/api/auth/register")
def register(data: RegisterIn):
    if config.disable_register():
        raise HTTPException(403, "Cadastro fechado neste servidor de teste; use o login fornecido")
    if db.one("SELECT id FROM users WHERE email=?", (data.email.lower(),)):
        raise HTTPException(409, "E-mail já cadastrado")
    user = {"id": db.uid(), "email": data.email.lower(), "name": data.name,
            "password_hash": auth.hash_password(data.password), "created_at": db.now()}
    db.insert("users", user)
    return {"token": auth.create_session(user["id"]),
            "user": {"id": user["id"], "email": user["email"], "name": user["name"]}}

@app.post("/api/auth/login")
def login(data: LoginIn):
    user = db.one("SELECT * FROM users WHERE email=?", (data.email.lower(),))
    if not user or not auth.check_password(data.password, user["password_hash"]):
        raise HTTPException(401, "E-mail ou senha incorretos")
    return {"token": auth.create_session(user["id"]),
            "user": {"id": user["id"], "email": user["email"], "name": user["name"]}}

# ---- projetos (personagem: legado atrás de BEYOND_CHARACTERS=1) ----
def _require_characters_legacy():
    if not config.characters_enabled():
        raise HTTPException(
            403, "Estúdio de vídeo narrado: sistema de personagem "
                 "desligado (flag legada BEYOND_CHARACTERS=1 reativa; "
                 "fichas antigas continuam salvas, fora do caminho)")
@app.get("/api/projects")
def list_projects(user=Depends(auth.current_user)):
    return db.q("SELECT * FROM projects WHERE owner_id=? ORDER BY created_at DESC", (user["id"],))

@app.post("/api/projects")
def create_project(data: ProjectIn, user=Depends(auth.current_user)):
    p = {"id": db.uid(), "owner_id": user["id"], **data.model_dump(),
         "created_at": db.now(), "updated_at": db.now()}
    db.insert("projects", p)
    return p

def _own_project(project_id, user):
    p = db.one("SELECT * FROM projects WHERE id=? AND owner_id=?", (project_id, user["id"]))
    if not p:
        raise HTTPException(404, "Projeto não encontrado")
    return p

@app.get("/api/projects/{project_id}/characters")
def list_characters(project_id: str, user=Depends(auth.current_user)):
    _require_characters_legacy()
    _own_project(project_id, user)
    return db.q("SELECT * FROM characters WHERE project_id=? ORDER BY created_at", (project_id,))

@app.post("/api/projects/{project_id}/characters")
def create_character(project_id: str, data: CharacterIn, user=Depends(auth.current_user)):
    _require_characters_legacy()
    _own_project(project_id, user)
    c = {"id": db.uid(), "project_id": project_id, **data.model_dump(),
         "seed": agents.seed_for(project_id + data.name), "created_at": db.now()}
    db.insert("characters", c)
    return c

@app.delete("/api/characters/{character_id}")
def delete_character(character_id: str, user=Depends(auth.current_user)):
    _require_characters_legacy()
    c = db.one("SELECT c.* FROM characters c JOIN projects p ON p.id=c.project_id "
               "WHERE c.id=? AND p.owner_id=?", (character_id, user["id"]))
    if not c:
        raise HTTPException(404, "Personagem não encontrado")
    db.run("DELETE FROM characters WHERE id=?", (character_id,))
    return {"deleted": character_id}

# ---- produções ----
@app.post("/api/projects/{project_id}/productions")
def create_production(project_id: str, data: ProductionIn, user=Depends(auth.current_user)):
    _own_project(project_id, user)
    if data.engine != "auto" and data.engine not in ENGINES:
        raise HTTPException(422, f"Motor inválido. Opções: auto, {list(ENGINES)}")
    if data.preset not in PRESETS:
        raise HTTPException(422, f"Preset inválido. Opções: {list(PRESETS)}")
    if data.gpu not in GPU_PRICES:
        raise HTTPException(422, f"Placa inválida. Opções: {list(GPU_PRICES)}")
    # Produto: 5–30 min. Abaixo de 5 só em modo teste explícito (duration_minutes < 5).
    prod = {"id": db.uid(), "project_id": project_id, "owner_id": user["id"],
            "title": data.title, "idea": data.idea, "script": data.script,
            "style": data.style, "aspect": data.aspect,
            "duration_seconds": int(round(data.duration_minutes * 60)),
            "engine": data.engine, "preset": data.preset, "gpu": data.gpu,
            "use_keyframe": int(data.use_keyframe),
            "subtitle_style_json": db.dumps(subtitles.normalize_style(data.subtitle_style))
                                   if data.subtitle_style else None,
            "screen_texts_json": db.dumps(subtitles.normalize_screen_texts(data.screen_texts)),
            "opening_title": data.opening_title[:160],
            "final_cta": data.final_cta[:160],
            "status": "queued", "progress": 0,
            "stage": "Na fila", "bible_json": None, "output_path": None,
            "srt_path": None, "qc_json": None, "error": None,
            "created_at": db.now(), "updated_at": db.now()}
    db.insert("productions", prod)
    db.event(prod["id"], "Sistema", "Produção criada e colocada na fila.")
    pipeline.enqueue(prod["id"])
    return prod

def _own_production(pid, user):
    p = db.one("SELECT * FROM productions WHERE id=? AND owner_id=?", (pid, user["id"]))
    if not p:
        raise HTTPException(404, "Produção não encontrada")
    return p

@app.get("/api/productions")
def list_productions(user=Depends(auth.current_user)):
    return db.q("SELECT * FROM productions WHERE owner_id=? ORDER BY created_at DESC",
                (user["id"],))

@app.get("/api/productions/{pid}")
def get_production(pid: str, user=Depends(auth.current_user)):
    prod = _own_production(pid, user)
    prod["bible"] = db.loads(prod.pop("bible_json"), None)
    prod["qc"] = db.loads(prod.pop("qc_json"), None)
    prod["scenes"] = db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx", (pid,))
    for s in prod["scenes"]:
        s["character_names"] = db.loads(s["character_names"], [])
        s["keyframe_url"] = f"/api/productions/{pid}/scenes/{s['id']}/keyframe" \
            if s.get("keyframe_path") else None
    prod["events"] = db.q("SELECT * FROM events WHERE production_id=? ORDER BY created_at", (pid,))
    prod["video_url"] = f"/api/productions/{pid}/video" if prod.get("output_path") else None
    return prod

@app.post("/api/productions/{pid}/retry")
def retry(pid: str, user=Depends(auth.current_user)):
    _own_production(pid, user)
    db.update("productions", pid, {"status": "queued", "stage": "Retomando", "error": None})
    pipeline.enqueue(pid)
    return {"status": "queued"}

@app.post("/api/productions/{pid}/scenes/{scene_id}/regenerate")
def regenerate(pid: str, scene_id: str, user=Depends(auth.current_user)):
    _own_production(pid, user)
    if not pipeline.regenerate_scene(pid, scene_id):
        raise HTTPException(404, "Cena não encontrada")
    return {"status": "queued", "scene_id": scene_id}

# ---- editor de timeline (troca de cena por vídeo de banco livre) ----
class ReplaceSceneIn(BaseModel):
    video_url: str
    in_point: float = Field(default=0, ge=0)
    duration: float = Field(default=5, ge=editor.MIN_DURATION, le=editor.MAX_DURATION)
    title: str = ""; creator: str = ""; license: str = ""
    source: str = ""; page: str = ""

@app.get("/api/productions/{pid}/timeline")
def timeline(pid: str, user=Depends(auth.current_user)):
    _own_production(pid, user)
    return editor.timeline(pid)

@app.get("/api/editor/stock-videos")
def editor_stock_videos(q: str = "ocean waves", limit: int = 12,
                        user=Depends(auth.current_user)):
    """Vídeos de bancos livres p/ substituição (URL direta, duração, licença)."""
    return stock.search("video", q, limit=max(1, min(limit, 20)))

@app.get("/api/editor/capabilities")
def editor_capabilities(user=Depends(guarded_user)):
    """Editor rápido: cache por cena, re-render só da cena alterada,
    montagem por concat copy em 1920x1080 (16:9)."""
    return editor.capabilities()

@app.get("/api/productions/{pid}/editor-cache")
def editor_cache(pid: str, user=Depends(auth.current_user)):
    _own_production(pid, user)
    return editor.cache_stats(pid)

@app.post("/api/productions/{pid}/scenes/{scene_id}/replace")
def replace_scene(pid: str, scene_id: str, data: ReplaceSceneIn,
                  user=Depends(auth.current_user)):
    _own_production(pid, user)
    try:
        stock.validate_public_url(data.video_url)
    except ValueError as e:
        raise HTTPException(422, str(e))
    meta = {"title": data.title, "creator": data.creator, "license": data.license,
            "source": data.source, "page": data.page}
    started = editor.enqueue_edit(pid, editor.replace_scene, scene_id,
                                  video_url=data.video_url,
                                  in_point=data.in_point, duration=data.duration,
                                  meta=meta)
    if not started:
        raise HTTPException(409, "Já existe uma edição em andamento nesta produção")
    return {"status": "editing", "scene_id": scene_id}

@app.post("/api/productions/{pid}/scenes/{scene_id}/restore")
def restore_scene(pid: str, scene_id: str, user=Depends(auth.current_user)):
    _own_production(pid, user)
    started = editor.enqueue_edit(pid, editor.restore_scene, scene_id)
    if not started:
        raise HTTPException(409, "Já existe uma edição em andamento nesta produção")
    return {"status": "editing", "scene_id": scene_id}

@app.get("/api/productions/{pid}/video")
def video(pid: str, user=Depends(auth.current_user)):
    prod = _own_production(pid, user)
    if not prod.get("output_path") or not Path(prod["output_path"]).exists():
        raise HTTPException(404, "Vídeo ainda não está pronto")
    return FileResponse(prod["output_path"], media_type="video/mp4",
                        filename=f"{prod['title']}.mp4")

@app.get("/api/productions/{pid}/subtitles")
def download_subtitles(pid: str, user=Depends(auth.current_user)):
    prod = _own_production(pid, user)
    if not prod.get("srt_path") or not Path(prod["srt_path"]).exists():
        raise HTTPException(404, "Legendas ainda não estão prontas")
    return FileResponse(prod["srt_path"], media_type="text/plain", filename="legendas.srt")

@app.get("/api/productions/{pid}/scenes/{scene_id}/keyframe")
def keyframe(pid: str, scene_id: str, user=Depends(auth.current_user)):
    _own_production(pid, user)
    scene = db.one("SELECT * FROM scenes WHERE id=? AND production_id=?", (scene_id, pid))
    if not scene or not scene.get("keyframe_path") or not Path(scene["keyframe_path"]).exists():
        raise HTTPException(404, "Keyframe não encontrado")
    return FileResponse(scene["keyframe_path"], media_type="image/jpeg")

# ---- legendas animadas + textos na tela ----
class SubtitleStyleIn(BaseModel):
    style: dict = {}
    screen_texts: list = []
    opening_title: str = ""; final_cta: str = ""
    apply: bool = True

@app.get("/api/subtitle-presets")
def subtitle_presets(user=Depends(guarded_user)):
    """Modelos de legenda animada + fontes livres disponíveis."""
    return subtitles.catalog()

@app.get("/api/productions/{pid}/subtitle-style")
def get_subtitle_style(pid: str, user=Depends(auth.current_user)):
    prod = _own_production(pid, user)
    return {"style": subtitles.normalize_style(
                db.loads(prod.get("subtitle_style_json"), None)),
            "screen_texts": subtitles.normalize_screen_texts(
                db.loads(prod.get("screen_texts_json"), [])),
            "opening_title": prod.get("opening_title") or "",
            "final_cta": prod.get("final_cta") or ""}

@app.put("/api/productions/{pid}/subtitle-style")
def put_subtitle_style(pid: str, data: SubtitleStyleIn,
                       user=Depends(auth.current_user)):
    """Salva estilo/textos e (opcional) re-renderiza queimando o ASS novo
    sobre a base sem legenda — sem regenerar cenas."""
    prod = _own_production(pid, user)
    style = subtitles.normalize_style(data.style)
    texts = subtitles.normalize_screen_texts(data.screen_texts)
    db.update("productions", pid, {
        "subtitle_style_json": db.dumps(style),
        "screen_texts_json": db.dumps(texts),
        "opening_title": data.opening_title[:160],
        "final_cta": data.final_cta[:160], "updated_at": db.now()})
    db.event(pid, "Editor",
             f"Legenda '{style['preset']}' ({style['font']}, {style['size']}px, "
             f"{style['position']}) e {len(texts)} texto(s) na tela salvos.")
    if not data.apply:
        return {"status": "saved", "style": style, "screen_texts": texts}
    if not prod.get("output_path"):
        return {"status": "saved", "style": style, "screen_texts": texts,
                "note": "Vídeo ainda não gerado: estilo entra na geração."}
    started = editor.enqueue_edit(pid, editor.rerender_only)
    if not started:
        raise HTTPException(409, "Já existe uma edição em andamento nesta produção")
    return {"status": "rendering", "style": style, "screen_texts": texts}

# ---- GPU RunPod (controlador: ligar/desligar/status pelo app) ----
class GpuKeyIn(BaseModel):
    api_key: str

@app.get("/api/gpu/status")
def gpu_status(user=Depends(auth.current_user)):
    return gpu_control.status()

@app.post("/api/gpu/start")
def gpu_start(user=Depends(auth.current_user)):
    result = gpu_control.start()
    return result

@app.post("/api/gpu/stop")
def gpu_stop(user=Depends(auth.current_user)):
    return gpu_control.stop()

@app.get("/api/gpu/package")
def gpu_package(token: str = ""):
    """Zip do projeto para o Pod baixar na 1ª instalação (token do
    servidor; sem token, 403). Nunca inclui .env/chaves."""
    import secrets as _secrets
    if not token or not _secrets.compare_digest(
            token, gpu_control.package_token()):
        raise HTTPException(403, "token inválido")
    zip_path = ROOT.parent / "beyond-studio-ai.zip"
    if not zip_path.exists():
        raise HTTPException(404, "pacote não gerado")
    return FileResponse(zip_path, filename="beyond-studio-ai.zip")


@app.post("/api/gpu/api-key")
def gpu_api_key(data: GpuKeyIn, user=Depends(auth.current_user)):
    """Grava a chave do RunPod só no .env do servidor (mascarada)."""
    return gpu_control.set_api_key(data.api_key)

@app.get("/")
def root():
    """Sem site/UI (decisão do Teilon, 15 dez 2026): ele usa o
    estúdio só através do Sol. A raiz só reporta o motor."""
    return {"service": "BEYOND STUDIO AI (motor)", "ui": None,
            "docs": "/docs", "health": "/api/health"}
