"""Bancos gratuitos de imagem, vídeo e áudio (prontos, sem chave).

Fontes sem chave:
- Openverse (imagens e áudios Creative Commons; filtramos só licenças que
  permitem uso comercial E modificação — crédito ao autor continua devido).
- Wikimedia Commons (imagens e vídeos livres).
Com chave gratuita do usuário (opcional): Pexels e Pixabay (vídeo/imagem).
Tudo que é baixado deve manter crédito/licença registrados — a busca devolve
creator/license/page para a produção guardar a atribuição.
"""
import hashlib, os
from pathlib import Path
import httpx
from . import config

UA = {"User-Agent": "BeyondStudioAI/0.1 (producao audiovisual; contato via app)"}
# trust_env=False + proxy explícito: alguns ambientes têm NO_PROXY que o httpx não parseia
_proxy = os.getenv("https_proxy") or os.getenv("HTTPS_PROXY") or None
_client = httpx.Client(headers=UA, timeout=30, follow_redirects=True,
                       trust_env=False, proxy=_proxy,
                       verify=os.getenv("SSL_CERT_FILE") or True)

LOCATION_QUERIES = [
    ("corredor", "old corridor warm light"), ("floresta", "misty forest"),
    ("ponte", "bridge river sunset"), ("rio", "river sunset city"),
    ("esta", "train station night"), ("café", "small cafe interior"),
    ("cafe", "small cafe interior"), ("mercado", "colorful market"),
    ("praça", "city square dusk"), ("praca", "city square dusk"),
    ("quarto", "bedroom window night"), ("telhado", "city rooftop skyline"),
    ("rua", "old street dawn"), ("cidade", "city skyline night"),
]
MOOD_QUERIES = {"contemplativo": "ambient piano contemplative",
                "tenso": "dark cinematic tension ambient",
                "esperançoso": "hopeful cinematic piano",
                "melancólico": "melancholic piano ambient"}

def query_for_location(location: str) -> str:
    loc = (location or "").lower()
    for key, query in LOCATION_QUERIES:
        if key in loc:
            return query
    return "cinematic city night"

def _openverse(kind, query, limit):
    r = _client.get(f"https://api.openverse.org/v1/{kind}/",
                    params={"q": query, "page_size": limit,
                            "license_type": "commercial,modification"})
    r.raise_for_status()
    out = []
    for item in r.json().get("results", []):
        if not item.get("url"):
            continue
        out.append({"title": item.get("title") or query, "url": item["url"],
                    "thumb": item.get("thumbnail") or item["url"],
                    "license": f"CC {item.get('license','').upper()} {item.get('license_version','')}".strip(),
                    "creator": item.get("creator") or "desconhecido",
                    "source": f"Openverse/{item.get('provider','')}",
                    "page": item.get("foreign_landing_url") or ""})
    return out

def _wikimedia(query, limit, media="image"):
    filetype = "video" if media == "video" else "bitmap"
    r = _client.get("https://commons.wikimedia.org/w/api.php", params={
        "action": "query", "generator": "search",
        "gsrsearch": f"filetype:{filetype} {query}", "gsrnamespace": 6,
        "gsrlimit": limit, "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata", "iiurlwidth": 640, "format": "json"})
    r.raise_for_status()
    pages = (r.json().get("query") or {}).get("pages") or {}
    out = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 99)):
        info = (page.get("imageinfo") or [{}])[0]
        if not info.get("url"):
            continue
        meta = info.get("extmetadata") or {}
        license_name = (meta.get("LicenseShortName") or {}).get("value", "ver página")
        out.append({"title": page.get("title", "").replace("File:", ""),
                    "url": info["url"].split("?")[0],
                    "thumb": info.get("thumburl") or info["url"],
                    "license": license_name, "creator": "Wikimedia Commons",
                    "source": "Wikimedia Commons",
                    "page": info.get("descriptionurl") or ""})
    return out

def _pexels(query, limit, media="video"):
    key = os.getenv("PEXELS_API_KEY", "")
    if not key:
        return []
    url = "https://api.pexels.com/videos/search" if media == "video" \
        else "https://api.pexels.com/v1/search"
    r = _client.get(url, params={"query": query, "per_page": limit},
                    headers={"Authorization": key})
    r.raise_for_status()
    data = r.json()
    out = []
    if media == "video":
        for v in data.get("videos", []):
            files = sorted(v.get("video_files", []), key=lambda f: f.get("width") or 0)
            chosen = next((f for f in files if (f.get("width") or 0) >= 720), files[-1] if files else None)
            if chosen:
                out.append({"title": f"Pexels vídeo {v['id']}", "url": chosen["link"],
                            "thumb": v.get("image", ""), "license": "Pexels License",
                            "creator": (v.get("user") or {}).get("name", ""),
                            "source": "Pexels", "page": v.get("url", "")})
    else:
        for p in data.get("photos", []):
            out.append({"title": p.get("alt") or query, "url": p["src"]["large"],
                        "thumb": p["src"]["medium"], "license": "Pexels License",
                        "creator": p.get("photographer", ""), "source": "Pexels",
                        "page": p.get("url", "")})
    return out

def _pixabay(query, limit, media="video"):
    key = os.getenv("PIXABAY_API_KEY", "")
    if not key:
        return []
    url = "https://pixabay.com/api/videos/" if media == "video" else "https://pixabay.com/api/"
    r = _client.get(url, params={"key": key, "q": query, "per_page": max(3, limit)})
    r.raise_for_status()
    out = []
    for hit in r.json().get("hits", [])[:limit]:
        if media == "video":
            videos = hit.get("videos") or {}
            chosen = videos.get("medium") or videos.get("small") or {}
            if chosen.get("url"):
                out.append({"title": hit.get("tags", query), "url": chosen["url"],
                            "thumb": "", "license": "Pixabay Content License",
                            "creator": hit.get("user", ""), "source": "Pixabay",
                            "page": hit.get("pageURL", "")})
        elif hit.get("largeImageURL"):
            out.append({"title": hit.get("tags", query), "url": hit["largeImageURL"],
                        "thumb": hit.get("webformatURL", ""),
                        "license": "Pixabay Content License",
                        "creator": hit.get("user", ""), "source": "Pixabay",
                        "page": hit.get("pageURL", "")})
    return out

def search(media: str, query: str, limit: int = 8):
    """Busca em todas as fontes disponíveis; falha de uma não derruba as outras."""
    results, errors = [], []
    sources = []
    if media == "image":
        sources = [lambda: _openverse("images", query, limit),
                   lambda: _wikimedia(query, limit, "image"),
                   lambda: _pexels(query, limit, "image"),
                   lambda: _pixabay(query, limit, "image")]
    elif media == "video":
        sources = [lambda: _wikimedia(query, limit, "video"),
                   lambda: _pexels(query, limit, "video"),
                   lambda: _pixabay(query, limit, "video")]
    elif media == "audio":
        sources = [lambda: _openverse("audio", query, limit)]
    else:
        raise ValueError("type deve ser image, video ou audio")
    for fn in sources:
        try:
            results.extend(fn())
        except Exception as e:
            errors.append(str(e)[:160])
    return {"query": query, "type": media, "results": results[:limit * 2],
            "errors": errors,
            "keys_configured": {"pexels": bool(os.getenv("PEXELS_API_KEY")),
                                "pixabay": bool(os.getenv("PIXABAY_API_KEY"))}}

def download_cached(url: str, suffix: str) -> Path:
    cache = config.DATA_DIR / "stock_cache"
    cache.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(url.encode()).hexdigest()[:20] + suffix
    path = cache / name
    if not path.exists() or path.stat().st_size == 0:
        r = _client.get(url, timeout=60)
        r.raise_for_status()
        path.write_bytes(r.content)
    return path

def background_for_location(location: str):
    """Imagem livre de fundo para a locação da cena (com atribuição)."""
    query = query_for_location(location)
    found = search("image", query, limit=6)["results"]
    for item in found:
        try:
            path = download_cached(item["url"], ".jpg")
            if path.stat().st_size > 20000:
                return path, item
        except Exception:
            continue
    return None, None
