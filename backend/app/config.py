import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def _load_dotenv():
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

_load_dotenv()
DATA_DIR = Path(os.getenv("BEYOND_DATA_DIR", ROOT / "data"))
STORAGE_DIR = DATA_DIR / "storage"
DB_PATH = Path(os.getenv("BEYOND_DB_PATH", DATA_DIR / "beyond.db"))
# Produção: trocar a camada db.py por PostgreSQL (ver docs/ARCHITECTURE.md).
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}")
REDIS_URL = os.getenv("REDIS_URL", "")  # vazio = fila em processo (MVP)
COMFYUI_URL = os.getenv("COMFYUI_URL", "http://127.0.0.1:8188")
# Pool de workers: lista separada por vírgula (vários Pods/placas ao mesmo
# tempo). Sem COMFYUI_URLS, usa só COMFYUI_URL (compatibilidade).
COMFYUI_URLS = [u.strip().rstrip("/") for u in
                os.getenv("COMFYUI_URLS", "").split(",") if u.strip()] or [COMFYUI_URL.rstrip("/")]
COMFYUI_TOKEN = os.getenv("COMFYUI_TOKEN", "")  # Bearer do proxy RunPod, se houver
COMFYUI_WORKFLOW = os.getenv("COMFYUI_WORKFLOW", str(ROOT / "workflows" / "wan22_api_workflow.json"))
COMFYUI_WORKFLOW_FLUX = os.getenv("COMFYUI_WORKFLOW_FLUX",
                                  str(ROOT / "workflows" / "flux_keyframe_api_workflow.json"))
# Keyframe FLUX -> Wan I2V (atrás de flag; produção também pode pedir).
KEYFRAME_ENABLED = os.getenv("BEYOND_KEYFRAME", "") == "1"
# RunPod auto-stop (stop, nunca terminate). Chave só via .env, nunca no código.
RUNPOD_API_KEY = os.getenv("RUNPOD_API_KEY", "")
RUNPOD_POD_ID = os.getenv("RUNPOD_POD_ID", "")
RUNPOD_AUTO_STOP = os.getenv("RUNPOD_AUTO_STOP", "") == "1"
# Pós-produção opcional (desativada por padrão)
UPSCALE_COMMAND = os.getenv("UPSCALE_COMMAND", "")
INTERPOLATE_COMMAND = os.getenv("INTERPOLATE_COMMAND", "")
# LLM opcional compatível com OpenAI (ex.: Ollama em http://127.0.0.1:11434/v1)
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3:8b")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
# TTS opcional: comando que recebe {text_file} {out_file} {voice}
TTS_COMMAND = os.getenv("TTS_COMMAND", "")
MUSIC_COMMAND = os.getenv("MUSIC_COMMAND", "")
WHISPER_COMMAND = os.getenv("WHISPER_COMMAND", "")
# Agente de Orquestra: melodia livre no clima do conteúdo + ducking.
# ORCHESTRA_BANKS=1 tenta faixa de banco livre antes de compor (rede).
ORCHESTRA_BANKS = os.getenv("BEYOND_ORCHESTRA_BANKS", "") == "1"
# Humanização legada: só opção explícita via BEYOND_VOICE_HUMANIZE>0 E
# com o preset original escolhido; padrão 0 = sem humanização legada.
try:
    VOICE_HUMANIZE = float(os.getenv("BEYOND_VOICE_HUMANIZE", "0"))
except ValueError:
    VOICE_HUMANIZE = 0.0
# Preset de voz "emocional limpa" v2 APROVADO pelo Teilon em 17 dez 2026
# ouvindo o A/B/C: virou o PADRÃO. Kokoro original continua como opção
# explícita: BEYOND_VOICE_PRESET=original (ou voice_preset="original"
# na produção/cena). Ver docs/VOICE.md.
VOICE_PRESET = os.getenv("BEYOND_VOICE_PRESET",
                         "emocional_limpa").strip().lower()
# Narrador por produção: "auto" (padrão) = clima dominante decide —
# masculino emocional (am_michael) p/ ciência, feminino (af_heart) p/
# mistério/emoção; "masculino"/"feminino" forçam a escolha.
VOICE_NARRATOR = os.getenv("BEYOND_VOICE_NARRATOR", "auto").strip().lower()
STOCK_BACKGROUND = os.getenv("BEYOND_STOCK_BG", "") == "1"
# Decisão do Teilon (14 dez 2026): o estúdio é SÓ VÍDEO NARRADO
# (documentário/narração). O sistema de personagem (ficha, continuidade,
# protagonista, referência/LoRA) saiu do caminho principal e fica atrás
# desta flag legada, DESLIGADA por padrão. BEYOND_CHARACTERS=1 reativa o
# comportamento antigo; dados de personagem já salvos NÃO são apagados,
# só ignorados fora do caminho. Fogo no Peito/Espírito do Signo são
# projetos externos, não função do estúdio.
CHARACTERS_ENABLED = os.getenv("BEYOND_CHARACTERS", "") == "1"

def characters_enabled() -> bool:
    """Flag legada de personagem (padrão: desligada = só narração)."""
    return CHARACTERS_ENABLED or os.getenv("BEYOND_CHARACTERS", "") == "1"
FFMPEG = os.getenv("FFMPEG", "ffmpeg")
FFPROBE = os.getenv("FFPROBE", "ffprobe")
SECRET = os.getenv("BEYOND_SECRET", "dev-secret-change-me")

STORAGE_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Modo túnel público de teste (app Android): fecha cadastro e exige login
# nos endpoints de consulta (bancos/modelos/presets/estimativa/legendas),
# para a URL temporária não virar serviço aberto consumindo CPU/chaves.
PUBLIC_TUNNEL = os.getenv("BEYOND_PUBLIC_TUNNEL", "") == "1"
DISABLE_REGISTER = PUBLIC_TUNNEL or os.getenv("BEYOND_DISABLE_REGISTER", "") == "1"

def public_tunnel() -> bool:
    return PUBLIC_TUNNEL or os.getenv("BEYOND_PUBLIC_TUNNEL", "") == "1"

def disable_register() -> bool:
    return public_tunnel() or os.getenv("BEYOND_DISABLE_REGISTER", "") == "1"
