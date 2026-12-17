"""Bancos gratuitos de imagem, vídeo e áudio (prontos, sem chave).

Fontes sem chave:
- Openverse (imagens e áudios Creative Commons; filtramos só licenças que
  permitem uso comercial E modificação — crédito ao autor continua devido).
  Não tem busca de vídeo utilizável aqui.
- Wikimedia Commons (imagens e vídeos livres).
- NASA Image and Video Library (images-api.nasa.gov): imagens e vídeos
  geralmente em domínio público (uso livre; crédito "NASA" devido e sem
  sugerir endosso; logotipos/insígnias têm regras próprias).
- Internet Archive: só itens com licença explícita no metadado que permita
  uso comercial e modificação (domínio público/CC0/CC BY/CC BY-SA);
  itens sem licença clara são descartados.
Com chave gratuita do usuário (opcional): Pexels e Pixabay (vídeo/imagem).
- Mixkit (Envato): SEM API pública e os termos proíbem scripts/bots para
  baixar em massa ou raspar a biblioteca — por isso NÃO há busca automática
  aqui. O caminho limpo é registrar item escolhido um a um
  (``register_mixkit_item``): lê a página pública do item, confere a licença
  e só aceita "Mixkit Stock Video Free License" (uso comercial incl. YouTube
  monetizado, sem atribuição obrigatória). Item sob "Restricted License"
  (só uso pessoal/não comercial) é REJEITADO. Itens registrados entram na
  busca como candidatos com origem/licença, na mesma cascata dos externos.
Tudo que é baixado deve manter crédito/licença registrados — a busca devolve
creator/license/page para a produção guardar a atribuição.
"""
import hashlib, ipaddress, json, os, re, socket, time
from pathlib import Path
from urllib.parse import urlparse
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
                    "width": item.get("width"), "height": item.get("height"),
                    "page": item.get("foreign_landing_url") or ""})
    return out

PLAYABLE_VIDEO = (".mp4", ".webm", ".ogv", ".mov", ".m4v")

def _wikimedia(query, limit, media="image"):
    filetype = "video" if media == "video" else "bitmap"
    # vídeo: pede mais candidatos e filtra os reproduzíveis (mp4/webm/ogv),
    # preferindo mp4 e maior resolução — catálogo sem chave é menor que
    # Pexels/Pixabay, mas funciona de verdade com URL direta + duração.
    ask = limit * 3 if media == "video" else limit
    r = _client.get("https://commons.wikimedia.org/w/api.php", params={
        "action": "query", "generator": "search",
        "gsrsearch": f"filetype:{filetype} {query}", "gsrnamespace": 6,
        "gsrlimit": ask, "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata", "iiurlwidth": 640, "format": "json"})
    r.raise_for_status()
    pages = (r.json().get("query") or {}).get("pages") or {}
    out = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 99)):
        info = (page.get("imageinfo") or [{}])[0]
        if not info.get("url"):
            continue
        url = info["url"].split("?")[0]
        if media == "video" and not url.lower().endswith(PLAYABLE_VIDEO):
            continue
        meta = info.get("extmetadata") or {}
        license_name = (meta.get("LicenseShortName") or {}).get("value", "ver página")
        artist = (meta.get("Artist") or {}).get("value", "")
        import re as _re
        creator = _re.sub(r"<[^>]+>", "", artist).strip() or "Wikimedia Commons"
        out.append({"title": page.get("title", "").replace("File:", ""),
                    "url": url,
                    "thumb": info.get("thumburl") or url,
                    "license": license_name, "creator": creator[:120],
                    "source": "Wikimedia Commons",
                    "page": info.get("descriptionurl") or "",
                    "duration": info.get("duration"),
                    "width": info.get("width"), "height": info.get("height"),
                    "mime": info.get("mime", "")})
    if media == "video":
        out.sort(key=lambda x: (0 if x["url"].lower().endswith(".mp4") else 1,
                                -(x.get("width") or 0)))
        out = out[:limit]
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
                            "source": "Pexels", "page": v.get("url", ""),
                            "duration": v.get("duration"),
                            "width": chosen.get("width"), "height": chosen.get("height"),
                            "mime": chosen.get("file_type", "")})
    else:
        for p in data.get("photos", []):
            out.append({"title": p.get("alt") or query, "url": p["src"]["large"],
                        "thumb": p["src"]["medium"], "license": "Pexels License",
                        "creator": p.get("photographer", ""), "source": "Pexels",
                        "width": p.get("width"), "height": p.get("height"),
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
                            "thumb": chosen.get("thumbnail", ""),
                            "license": "Pixabay Content License",
                            "creator": hit.get("user", ""), "source": "Pixabay",
                            "page": hit.get("pageURL", ""),
                            "duration": hit.get("duration"),
                            "width": chosen.get("width"), "height": chosen.get("height"),
                            "mime": "video/mp4"})
        elif hit.get("largeImageURL"):
            out.append({"title": hit.get("tags", query), "url": hit["largeImageURL"],
                        "thumb": hit.get("webformatURL", ""),
                        "license": "Pixabay Content License",
                        "creator": hit.get("user", ""), "source": "Pixabay",
                        "width": hit.get("imageWidth"),
                        "height": hit.get("imageHeight"),
                        "page": hit.get("pageURL", "")})
    return out

def _nasa(query, limit, media="image"):
    """NASA Image and Video Library — sem chave, domínio público em geral."""
    r = _client.get("https://images-api.nasa.gov/search",
                    params={"q": query, "media_type": media,
                            "page_size": limit}, timeout=15)
    r.raise_for_status()
    out = []
    for item in r.json().get("collection", {}).get("items", []):
        data = (item.get("data") or [{}])[0]
        thumb = ((item.get("links") or [{}])[0]).get("href", "")
        nasa_id = data.get("nasa_id", "")
        page = f"https://images.nasa.gov/details/{nasa_id}" if nasa_id else ""
        base = {"title": data.get("title") or query, "thumb": thumb,
                "license": "Domínio público (NASA)",
                "creator": data.get("center") or "NASA",
                "source": "NASA", "page": page}
        if media == "image":
            if thumb:
                out.append({**base, "url": thumb, "mime": "image/jpeg"})
            continue
        # vídeo: collection.json lista os arquivos; prefere mp4 original
        try:
            assets = _client.get(item["href"], timeout=15).json()
        except Exception:
            continue
        mp4s = [a.replace("http://", "https://", 1) for a in assets
                if isinstance(a, str) and a.lower().endswith(".mp4")]
        if not mp4s:
            continue
        chosen = next((a for a in mp4s if "~orig" in a), mp4s[0])
        out.append({**base, "url": chosen, "mime": "video/mp4"})
    return out

_ARCHIVE_OK = ("publicdomain", "licenses/cc0", "licenses/by/",
               "licenses/by-sa/")

def _archive_license_ok(url: str) -> bool:
    u = (url or "").lower()
    if "by-nc" in u or "by-nd" in u:
        return False
    return any(k in u for k in _ARCHIVE_OK)

def _archive(query, limit, media="video"):
    """Internet Archive — só itens com licença explícita comercial+modificação."""
    mediatype = "movies" if media == "video" else "image"
    r = _client.get("https://archive.org/advancedsearch.php", params={
        "q": f"({query}) AND mediatype:{mediatype}",
        "fl[]": ["identifier", "title", "licenseurl", "creator"],
        "rows": limit * 4, "output": "json"}, timeout=15)
    r.raise_for_status()
    out = []
    for doc in r.json().get("response", {}).get("docs", []):
        if len(out) >= limit:
            break
        if not _archive_license_ok(doc.get("licenseurl", "")):
            continue
        ident = doc.get("identifier")
        if not ident:
            continue
        try:
            meta = _client.get(f"https://archive.org/metadata/{ident}",
                               timeout=15).json()
        except Exception:
            continue
        files = meta.get("files", [])
        if media == "video":
            cands = [f for f in files
                     if f.get("name", "").lower().endswith(".mp4")
                     and int(f.get("size") or 0) <= 250 * 1024 * 1024]
            if not cands:
                continue
            chosen = min(cands, key=lambda f: int(f.get("size") or 0))
            duration = None
            try:
                duration = float(chosen.get("length"))
            except (TypeError, ValueError):
                pass
            out.append({
                "title": doc.get("title") or ident,
                "url": f"https://archive.org/download/{ident}/{chosen['name']}",
                "thumb": f"https://archive.org/services/img/{ident}",
                "license": doc["licenseurl"],
                "creator": str(doc.get("creator") or "Internet Archive")[:120],
                "source": "Internet Archive",
                "page": f"https://archive.org/details/{ident}",
                "duration": duration, "mime": "video/mp4"})
        else:
            cands = [f for f in files if f.get("name", "").lower().endswith(
                (".jpg", ".jpeg", ".png"))]
            if not cands:
                continue
            chosen = max(cands, key=lambda f: int(f.get("size") or 0))
            url = f"https://archive.org/download/{ident}/{chosen['name']}"
            out.append({
                "title": doc.get("title") or ident, "url": url, "thumb": url,
                "license": doc["licenseurl"],
                "creator": str(doc.get("creator") or "Internet Archive")[:120],
                "source": "Internet Archive",
                "page": f"https://archive.org/details/{ident}",
                "mime": "image/jpeg"})
    return out


# ---- Mixkit (Envato): registro de item escolhido, sem scraping ----
MIXKIT_FREE_LICENSE = "Mixkit Stock Video Free License"
MIXKIT_LICENSE_URL = "https://mixkit.co/license/"
MIXKIT_TERMS_URL = "https://mixkit.co/terms/"
_MIXKIT_PAGE_RE = re.compile(
    r"^https://mixkit\.co/free-stock-video/[a-z0-9-]+-(\d+)/?$")

def mixkit_browse_url(query: str) -> str:
    """URL pública p/ escolher item no navegador (busca manual, sem bot)."""
    slug = re.sub(r"[^a-z0-9]+", "-", (query or "").lower()).strip("-")
    return f"https://mixkit.co/free-stock-video/{slug}/" if slug else \
        "https://mixkit.co/free-stock-video/"

def parse_mixkit_item(html: str, page_url: str) -> dict:
    """Extrai metadados da página pública de UM item Mixkit escolhido.

    Licença é por item: Free (comercial, incl. YouTube monetizado, sem
    atribuição obrigatória) ou Restricted (só pessoal/não comercial).
    Devolve o candidato; quem chama decide aceitar (só Free entra).
    """
    m = _MIXKIT_PAGE_RE.match((page_url or "").strip())
    if not m:
        raise ValueError("URL não é página de item de vídeo do Mixkit")
    item_id = m.group(1)
    text = re.sub(r"<[^>]+>", " ", html or "")
    text = re.sub(r"\s+", " ", text)
    if "Restricted License" in text and "Free License" not in text.replace(
            "Restricted License", ""):
        license_name = "Mixkit Stock Video Restricted License"
    elif "Mixkit Stock Video Free License" in text or \
            "commercial or personal use" in text:
        license_name = MIXKIT_FREE_LICENSE
    elif "Restricted License" in text:
        license_name = "Mixkit Stock Video Restricted License"
    else:
        license_name = "desconhecida (ver página)"
    title_m = re.search(r"<title>([^<|]+)", html or "")
    title = (title_m.group(1).strip() if title_m else f"Mixkit vídeo {item_id}")
    title = re.sub(r"\s*-\s*Free Stock Video.*$", "", title).strip()
    dims = [(int(w), int(h)) for w, h in
            re.findall(r"\b(\d{3,4})x(\d{3,4})\b", text)]
    width, height = max(dims, key=lambda d: d[0] * d[1]) if dims else (None, None)
    dur_m = re.search(r"Duration[^0-9]*(\d+):(\d{2})", text)
    duration = int(dur_m.group(1)) * 60 + int(dur_m.group(2)) if dur_m else None
    mp4s = re.findall(r"https://assets\.mixkit\.co/videos/%s/[^\"\' ]+\.mp4"
                      % item_id, html or "")
    # prefere a maior resolução nomeada no arquivo (ex.: -1080.mp4 > -720.mp4)
    def _res(u):
        r = re.search(r"-(\d+)\.mp4$", u)
        return int(r.group(1)) if r else 0
    url = max(mp4s, key=_res) if mp4s else ""
    thumb_m = re.search(
        r"https://assets\.mixkit\.co/videos/%s/[^\"\' ]+\.jpg" % item_id,
        html or "")
    return {"title": title, "url": url,
            "thumb": thumb_m.group(0) if thumb_m else "",
            "license": license_name, "creator": "Mixkit (Envato)",
            "source": "Mixkit", "page": page_url,
            "duration": duration, "width": width, "height": height,
            "mime": "video/mp4", "kind": "video",
            "attribution_required": False,
            "license_url": MIXKIT_LICENSE_URL}

def _mixkit_registry_path():
    return config.DATA_DIR / "mixkit_registry.json"

def _mixkit_registry() -> list:
    path = _mixkit_registry_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []
    return []

def register_mixkit_item(page_url: str, html: str = None) -> dict:
    """Registra UM item Mixkit escolhido manualmente (sem scraping em massa).

    Lê a página pública do item (uma requisição), confere a licença e só
    aceita Free License; Restricted/desconhecida é rejeitada com motivo.
    O item registrado passa a aparecer em ``search("video", ...)``.
    """
    if html is None:
        r = _client.get(page_url, timeout=30)
        r.raise_for_status()
        html = r.text
    item = parse_mixkit_item(html, page_url)
    if item["license"] != MIXKIT_FREE_LICENSE:
        raise ValueError(
            f"Item Mixkit rejeitado: licença '{item['license']}' não permite "
            "uso comercial/YouTube monetizado (só Free License entra)")
    if not item["url"]:
        raise ValueError("Item Mixkit sem URL de vídeo direta na página")
    item["registered_at"] = int(time.time())
    registry = [i for i in _mixkit_registry() if i.get("page") != page_url]
    registry.append(item)
    path = _mixkit_registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(registry, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return item

def _mixkit(query, limit, media="video"):
    """Candidatos Mixkit já registrados (escolhidos um a um, licença Free).

    Não busca no site: sem API oficial e com proibição de scraping em
    massa, a descoberta é manual via ``mixkit_browse_url`` + registro.
    """
    if media != "video":
        return []
    terms = [t for t in re.findall(r"[a-z0-9]+", (query or "").lower())
             if len(t) > 2]
    out = []
    for item in _mixkit_registry():
        if item.get("license") != MIXKIT_FREE_LICENSE:
            continue
        hay = f"{item.get('title','')} {item.get('page','')}".lower()
        if terms and not any(t in hay for t in terms):
            continue
        out.append(dict(item))
    return out[:limit]

def search(media: str, query: str, limit: int = 8):
    """Busca em todas as fontes disponíveis; falha de uma não derruba as outras."""
    results, errors = [], []
    sources = []
    if media == "image":
        sources = [lambda: _openverse("images", query, limit),
                   lambda: _wikimedia(query, limit, "image"),
                   lambda: _nasa(query, limit, "image"),
                   lambda: _archive(query, limit, "image"),
                   lambda: _pexels(query, limit, "image"),
                   lambda: _pixabay(query, limit, "image")]
    elif media == "video":
        sources = [lambda: _wikimedia(query, limit, "video"),
                   lambda: _nasa(query, limit, "video"),
                   lambda: _archive(query, limit, "video"),
                   lambda: _pexels(query, limit, "video"),
                   lambda: _pixabay(query, limit, "video"),
                   lambda: _mixkit(query, limit, "video")]
    elif media == "audio":
        sources = [lambda: _openverse("audio", query, limit)]
    else:
        raise ValueError("type deve ser image, video ou audio")
    per_source = []
    for fn in sources:
        try:
            per_source.append(fn())
        except Exception as e:
            errors.append(str(e)[:160])
    # intercala as fontes (round-robin) p/ nenhuma monopolizar o limite
    for i in range(max((len(s) for s in per_source), default=0)):
        for s in per_source:
            if i < len(s):
                results.append(s[i])
    # deduplica por URL e, em vídeo, prioriza mp4 e maior resolução
    seen, unique = set(), []
    for item in results:
        item.setdefault("kind", media)
        key = (item.get("url") or "").split("?")[0].lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(item)
    if media == "video":
        unique.sort(key=lambda x: (
            0 if x["url"].lower().split("?")[0].endswith(".mp4") else 1,
            -(x.get("width") or 0)))
    return {"query": query, "type": media, "results": unique[:limit * 2],
            "errors": errors,
            "keys_configured": {"pexels": bool(os.getenv("PEXELS_API_KEY")),
                                "pixabay": bool(os.getenv("PIXABAY_API_KEY"))},
            "manual_sources": {"mixkit": {
                "browse_url": mixkit_browse_url(query),
                "registered_items": len(_mixkit_registry()),
                "note": "sem API oficial; item escolhido um a um, "
                        "só Free License (comercial/YouTube)"}}}

def validate_public_url(url: str):
    """Só http/https público (proteção SSRF básica p/ download de banco)."""
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL de vídeo inválida (só http/https)")
    # host literal interno é sempre bloqueado
    try:
        ip = ipaddress.ip_address(parsed.hostname)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("URL aponta para rede interna — bloqueado")
        return url
    except ValueError as e:
        if "rede interna" in str(e):
            raise
    # com proxy configurado, quem resolve é o proxy (DNS local pode devolver
    # endereços internos p/ hosts públicos) — a checagem de IP só vale direto
    if _proxy:
        return url
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except Exception:
        raise ValueError("Não consegui resolver o host do vídeo")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("URL aponta para rede interna — bloqueado")
    return url

def download_video_cached(url: str, suffix: str, max_mb: int = 250) -> Path:
    """Download de vídeo de banco em streaming, com cache e teto de tamanho."""
    validate_public_url(url)
    cache = config.DATA_DIR / "stock_cache"
    cache.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(url.encode()).hexdigest()[:20] + suffix
    path = cache / name
    if path.exists() and path.stat().st_size > 0:
        return path
    tmp = path.with_suffix(path.suffix + ".part")
    total = 0
    with _client.stream("GET", url, timeout=120) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(1024 * 256):
                total += len(chunk)
                if total > max_mb * 1024 * 1024:
                    tmp.unlink(missing_ok=True)
                    raise ValueError(f"Vídeo maior que {max_mb} MB — escolha outro")
                f.write(chunk)
    tmp.rename(path)
    return path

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
