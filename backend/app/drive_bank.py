"""Banco de imagens oficial do Teilon: pasta "Banco de imagens" no Drive.

Regras (14 dez 2026):
- É a PRIMEIRA fonte do Beyond Visual AI, antes dos bancos externos.
- FILTRO DE FORMATO RÍGIDO: imagem 16:9 só entra em vídeo 16:9, 9:16 só
  em 9:16, 1:1 em 1:1 (tolerância de 6% na proporção). Imagem quadrada
  (0,9–1,1) com pelo menos 720px no menor lado pode servir em qualquer
  formato, porque o recorte central não destrói o enquadramento.
  Sem imagem no formato certo, o plano cai para bancos externos/IA e
  registra o motivo — nunca força a imagem do Drive no formato errado.
- A pasta cresce com o tempo: o catálogo é relistado (cache curto de
  metadados) e imagens novas entram sem recadastro manual. Só a imagem
  escolhida é baixada, sob demanda.

Acesso: conector Google Drive suportado (``hatch_gws_cli drive ...``).
Se o conector não estiver conectado, ``status()`` devolve
``connected: False`` com a URL de conexão — conectar é passo do Teilon,
nada é fingido aqui. Nenhuma credencial é lida ou guardada por este módulo.
"""
import json
import os
import re
import subprocess
import time
import unicodedata
from pathlib import Path

from . import config

# Pasta "Banco de imagens" indicada pelo Teilon (link do Drive).
DEFAULT_FOLDER_ID = "1Kb7pKstJwsCjwj8LSiVvVcBi_yBQQUL4"
FOLDER_URL = ("https://drive.google.com/drive/folders/" + DEFAULT_FOLDER_ID)
SOURCE_NAME = "Drive do Teilon (Banco de imagens)"
LICENSE = "Própria (Drive do Teilon)"
ASPECT_RATIOS = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0}
RATIO_TOLERANCE = 0.06
CACHE_TTL_SECONDS = 300

# Termos de busca chegam em inglês (bancos externos); os nomes da pasta
# são descritivos em português. Sinônimos p/ casar os dois lados.
_SYNONYMS = {
    "earth": "terra", "moon": "lua", "sun": "sol", "star": "estrela",
    "stars": "estrelas", "galaxy": "galaxia", "nebula": "nebulosa",
    "planet": "planeta", "ocean": "oceano", "sea": "mar", "sky": "ceu",
    "cloud": "nuvem", "clouds": "nuvens", "orbit": "orbita",
    "space": "espaco", "universe": "universo", "comet": "cometa",
    "asteroid": "asteroide", "storm": "tempestade", "fire": "fogo",
    "light": "luz", "night": "noturno", "sunrise": "nascer",
    "sunset": "por do sol", "jupiter": "jupiter", "saturn": "saturno",
    "mars": "marte", "venus": "venus", "eclipse": "eclipse",
    "aurora": "aurora", "telescope": "telescopio", "rocket": "foguete",
    "astronaut": "astronauta", "fish": "peixe", "whale": "baleia",
    "shark": "tubarao", "reef": "recife", "coral": "coral",
    "black": "buraco negro", "hole": "negro", "milky": "via lactea",
    "spiral": "espiral", "supernova": "supernova", "deep": "profundo",
    "underwater": "submarino", "volcano": "vulcao", "lunar": "lunar lua",
    "solar": "solar sol", "rings": "aneis", "full": "cheia",
    "field": "campo", "colorful": "colorida", "colourful": "colorida",
}


def folder_id() -> str:
    return os.getenv("BEYOND_DRIVE_BANK_FOLDER_ID", DEFAULT_FOLDER_ID).strip()


def _cli() -> str:
    return os.getenv("BEYOND_DRIVE_CLI", "/opt/hatch/bin/hatch_gws_cli")


def _cache_path() -> Path:
    return Path(os.getenv("BEYOND_DRIVE_BANK_CACHE",
                          str(config.DATA_DIR / "drive-bank-catalog.json")))


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _run_cli(args, timeout=60):
    """Roda o conector; devolve (dict|None, erro|None). Injetável nos testes
    via parâmetro ``runner`` das funções públicas."""
    try:
        proc = subprocess.run([_cli(), "drive", *args], capture_output=True,
                              text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"conector Drive indisponível: {e}"
    out = (proc.stdout or "").strip()
    try:
        data = json.loads(out) if out else {}
    except json.JSONDecodeError:
        return None, (proc.stderr or out or "resposta inválida do conector")[:200]
    if proc.returncode != 0 and not data.get("ok", True):
        return data, str(data.get("error") or proc.stderr or "erro do conector")[:200]
    return data, None


def status(runner=None) -> dict:
    """Estado real da conexão + catálogo em cache (sem fingir acesso)."""
    runner = runner or _run_cli
    data, err = runner(["status"])
    catalog = load_catalog()
    base = {"module": "BANCO DRIVE DO TEILON", "folder": "Banco de imagens",
            "folder_url": FOLDER_URL, "source": SOURCE_NAME,
            "format_rule": ("proporção do material deve combinar com a do "
                            "vídeo (16:9 só em 16:9, 9:16 só em 9:16, "
                            "1:1 em 1:1; quadrada >=720px serve em todos)"),
            "media_preference": ("takes de vídeo fiéis da pasta são "
                                 "preferidos à imagem parada (decisão de "
                                 "17 dez 2026); imagem é fallback Ken Burns"),
            "catalog_items": len(catalog.get("items", [])),
            "catalog_images": sum(1 for i in catalog.get("items", [])
                                  if i.get("kind", "image") == "image"),
            "catalog_videos": sum(1 for i in catalog.get("items", [])
                                  if i.get("kind") == "video"),
            "catalog_synced_at": catalog.get("synced_at")}
    if err or not data:
        return {**base, "connected": False, "error": err or "sem resposta",
                "next_step": "conectar o Google Drive (passo do Teilon)"}
    if data.get("status") != "connected" and not data.get("ok"):
        return {**base, "connected": False,
                "connect_url": data.get("connect_url", ""),
                "next_step": ("Teilon precisa conectar o Google Drive "
                              "pelo link de conexão; depois o sync lista "
                              "a pasta automaticamente")}
    if data.get("status") == "not_connected" or data.get("connection_required"):
        return {**base, "connected": False,
                "connect_url": data.get("connect_url", ""),
                "next_step": ("Teilon precisa conectar o Google Drive "
                              "pelo link de conexão; depois o sync lista "
                              "a pasta automaticamente")}
    return {**base, "connected": True}


def aspect_label(width, height):
    if not width or not height:
        return ""
    ratio = width / height
    for label, target in ASPECT_RATIOS.items():
        if abs(ratio - target) / target <= RATIO_TOLERANCE:
            return label
    return f"{ratio:.2f}:1"


def format_compatible(width, height, aspect: str) -> bool:
    """Filtro rígido de formato. Sem dimensões conhecidas, recusa."""
    if not width or not height or aspect not in ASPECT_RATIOS:
        return False
    ratio = width / height
    if 0.9 <= ratio <= 1.1 and min(width, height) >= 720:
        return True  # quadrada grande: recorte central seguro
    target = ASPECT_RATIOS[aspect]
    return abs(ratio - target) / target <= RATIO_TOLERANCE


def tags_from_name(name: str):
    """Tags a partir do nome descritivo (ex.: 'Cena 04 - Lua Cheia ...')."""
    text = _norm(Path(name or "").stem)
    text = re.sub(r"\b\d{3,4}x\d{3,4}\b", " ", text)
    text = re.sub(r"\b\d{1,2}x\d{1,2}\b", " ", text)
    words = [w for w in re.findall(r"[a-z0-9]+", text)
             if len(w) > 2 and w not in ("cena", "estilo", "alta", "definicao")]
    return sorted(set(words))


def _dimensions(file: dict):
    meta = (file.get("imageMediaMetadata")
            or file.get("videoMediaMetadata") or {})
    width, height = meta.get("width"), meta.get("height")
    if not width or not height:  # nome costuma declarar 1920x1080 / 16x9
        m = re.search(r"(\d{3,4})x(\d{3,4})", file.get("name", ""))
        if m:
            width, height = int(m.group(1)), int(m.group(2))
    return width, height


def _catalog_item(file: dict) -> dict:
    width, height = _dimensions(file)
    mime = file.get("mimeType", "")
    video_meta = file.get("videoMediaMetadata") or {}
    duration_ms = video_meta.get("durationMillis")
    return {"drive_file_id": file.get("id", ""), "name": file.get("name", ""),
            "mime_type": mime,
            "kind": "video" if str(mime).startswith("video/") else "image",
            "duration": (round(int(duration_ms) / 1000, 1)
                         if duration_ms else None),
            "width": width,
            "height": height, "aspect": aspect_label(width, height),
            "tags": tags_from_name(file.get("name", "")),
            "page": file.get("webViewLink", ""),
            "modified_time": file.get("modifiedTime", ""),
            "source": SOURCE_NAME, "license": LICENSE,
            "creator": "Teilon"}


def load_catalog() -> dict:
    try:
        return json.loads(_cache_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"items": [], "synced_at": None}


def sync(runner=None, force: bool = False) -> dict:
    """Relista a pasta e atualiza o cache de metadados (pasta cresce).

    Não baixa imagens. Sem conexão, devolve o estado honesto e mantém o
    catálogo anterior (se houver)."""
    runner = runner or _run_cli
    catalog = load_catalog()
    fresh = (catalog.get("synced_at")
             and time.time() - catalog["synced_at"] < CACHE_TTL_SECONDS)
    if fresh and not force:
        return {"ok": True, "cached": True, "items": catalog["items"],
                "synced_at": catalog["synced_at"]}
    st = status(runner=runner)
    if not st["connected"]:
        return {"ok": False, "connected": False,
                "connect_url": st.get("connect_url", ""),
                "error": st.get("error", "Google Drive não conectado"),
                "next_step": st.get("next_step", ""),
                "items": catalog.get("items", []),
                "synced_at": catalog.get("synced_at")}
    items, page_token = [], None
    while True:
        params = {"q": f"'{folder_id()}' in parents and trashed=false",
                  "pageSize": 100,
                  "fields": ("nextPageToken,files(id,name,mimeType,"
                             "webViewLink,modifiedTime,size,"
                             "imageMediaMetadata(width,height),"
                             "videoMediaMetadata(width,height,"
                             "durationMillis))")}
        if page_token:
            params["pageToken"] = page_token
        data, err = runner(["files", "list", "--params", json.dumps(params)])
        if err or data is None:
            return {"ok": False, "connected": True, "error": err,
                    "items": catalog.get("items", []),
                    "synced_at": catalog.get("synced_at")}
        for f in data.get("files", []):
            if str(f.get("mimeType", "")).startswith(("image/", "video/")):
                items.append(_catalog_item(f))
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    catalog = {"items": items, "synced_at": time.time(),
               "folder_id": folder_id()}
    try:
        _cache_path().parent.mkdir(parents=True, exist_ok=True)
        _cache_path().write_text(json.dumps(catalog, ensure_ascii=False),
                                 encoding="utf-8")
    except OSError:
        pass  # cache é otimização; catálogo em memória continua válido
    return {"ok": True, "cached": False, "items": items,
            "synced_at": catalog["synced_at"]}


def _expanded_terms(query: str):
    words = [w for w in re.findall(r"[a-z0-9]+", _norm(query)) if len(w) > 2]
    expanded = set(words)
    for w in words:
        if w in _SYNONYMS:
            expanded.update(_SYNONYMS[w].split())
    return expanded


def search_candidates(query: str, aspect: str, limit: int = 6,
                      runner=None, catalog_items=None, media=None) -> dict:
    """Candidatos do Drive p/ a cena, já filtrados por formato.

    Devolve também quantos foram recusados só pelo formato, para o plano
    registrar o motivo quando cair para banco externo/IA."""
    if catalog_items is None:
        result = sync(runner=runner)
        catalog_items = result.get("items", [])
        sync_error = None if result.get("ok") else result.get("error")
    else:
        sync_error = None
    terms = _expanded_terms(query)
    ranked, rejected_format, rejected_relevance = [], 0, 0
    for item in catalog_items:
        if media and item.get("kind", "image") != media:
            continue
        haystack = set(item.get("tags", [])) | set(
            re.findall(r"[a-z0-9]+", _norm(item.get("name", ""))))
        hits = len(terms & haystack)
        if not hits:
            rejected_relevance += 1
            continue
        if not format_compatible(item.get("width"), item.get("height"), aspect):
            rejected_format += 1
            continue
        relevance = hits / max(1, len(terms))
        ranked.append({
            "title": item["name"], "url": f"drive://{item['drive_file_id']}",
            "thumb": "", "source": SOURCE_NAME, "creator": "Teilon",
            "license": LICENSE, "page": item.get("page", ""),
            "width": item.get("width"), "height": item.get("height"),
            "kind": item.get("kind", "image"),
            "duration": item.get("duration"),
            "drive_file_id": item["drive_file_id"],
            "drive_bank": True, "aspect": item.get("aspect", ""),
            "tags": item.get("tags", []),
            "_relevance": round(relevance, 3)})
    ranked.sort(key=lambda c: (-c["_relevance"],
                               0 if c.get("kind") == "video" else 1))
    return {"results": ranked[:limit], "rejected_format": rejected_format,
            "rejected_relevance": rejected_relevance,
            "catalog_items": len(catalog_items), "sync_error": sync_error}


def download(drive_file_id: str, dest, runner=None) -> dict:
    """Baixa só a imagem escolhida, sob demanda, via conector."""
    runner = runner or _run_cli
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    data, err = runner(["files", "get", "--params",
                        json.dumps({"fileId": drive_file_id, "alt": "media"}),
                        "--output", str(dest)])
    if err:
        return {"ok": False, "error": err}
    return {"ok": dest.exists() and dest.stat().st_size > 0,
            "path": str(dest),
            "bytes": dest.stat().st_size if dest.exists() else 0}


def capabilities() -> dict:
    return {"module": "BANCO DRIVE DO TEILON", "folder": "Banco de imagens",
            "folder_url": FOLDER_URL,
            "available": ["catálogo sincronizado da pasta (cresce sozinho)",
                          "busca antes dos bancos externos",
                          "filtro rígido de formato por proporção",
                          "download sob demanda do material escolhido (imagem ou vídeo)",
                          "origem/licença registradas (própria)"],
            "media_preference": ("vídeo > imagem (17 dez 2026): take de "
                                 "vídeo fiel da pasta vem antes da imagem "
                                 "parada; cascata completa no diretor "
                                 "visual (visual_ai.MEDIA_POLICY)"),
            "limits": ["exige Google Drive conectado (passo do Teilon)",
                       "clipes de vídeo da pasta entram no catálogo; o "
                       "diretor visual aplica portão de formato rígido "
                       "(6%), resolução, duração mínima e relevância",
                       "sem dimensões conhecidas o material é recusado"]}
