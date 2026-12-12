import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("BEYOND_DATA_DIR", ROOT / "data"))
STORAGE_DIR = DATA_DIR / "storage"
DB_PATH = Path(os.getenv("BEYOND_DB_PATH", DATA_DIR / "beyond.db"))
# Produção: trocar a camada db.py por PostgreSQL (ver docs/ARCHITECTURE.md).
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}")
REDIS_URL = os.getenv("REDIS_URL", "")  # vazio = fila em processo (MVP)
COMFYUI_URL = os.getenv("COMFYUI_URL", "http://127.0.0.1:8188")
COMFYUI_WORKFLOW = os.getenv("COMFYUI_WORKFLOW", str(ROOT / "workflows" / "wan22_api_workflow.json"))
# LLM opcional compatível com OpenAI (ex.: Ollama em http://127.0.0.1:11434/v1)
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3:8b")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
# TTS opcional: comando que recebe {text_file} {out_file} {voice}
TTS_COMMAND = os.getenv("TTS_COMMAND", "")
FFMPEG = os.getenv("FFMPEG", "ffmpeg")
FFPROBE = os.getenv("FFPROBE", "ffprobe")
SECRET = os.getenv("BEYOND_SECRET", "dev-secret-change-me")

STORAGE_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)
