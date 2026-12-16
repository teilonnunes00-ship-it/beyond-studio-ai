"""Adaptador oficial YouTube Analytics API (caminho principal).

Dados reais do canal do Teilon — curva de retenção por vídeo,
duração média, % médio, tempo de exibição e fontes de tráfego —
via reports.query oficial, com OAuth que só ELE autoriza.

Sem painel/site/UI: a entrega é relatório/diagnóstico via Sol.
Histórico local em SQLite p/ comparar vídeos ao longo do tempo.
Ingestão manual CSV/print (retention_learning) continua como
reserva enquanto o OAuth não é autorizado.

Credenciais: só por ambiente/cofre seguro, nunca no chat, nunca
commitadas. Variáveis:
  YOUTUBE_OAUTH_CLIENT_ID / YOUTUBE_OAUTH_CLIENT_SECRET
  YOUTUBE_OAUTH_REFRESH_TOKEN   (ou arquivo 0600 apontado por
                                 YOUTUBE_OAUTH_TOKEN_FILE)
  YOUTUBE_ANALYTICS_ACCESS_TOKEN (temporário, opcional)
Nenhum código externo embutido: gomcpgo/youtube_analytics é MIT
(verificado) e anarchydata/yt-analytics não declara licença
(verificado em 16 dez 2026) — implementamos o nosso chamando a
API oficial. CTR/impressões não existem na Analytics API (só no
Studio/Reporting API) e não são prometidos aqui.
"""
import json, os, sqlite3, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import retention_learning as rl

ROOT = Path(__file__).resolve().parents[2]
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
SCOPES = ("https://www.googleapis.com/auth/yt-analytics.readonly "
          "https://www.googleapis.com/auth/youtube.readonly")
REDIRECT_URI = "http://localhost:8765/oauth2callback"


def _env(name):
    return os.getenv(name, "").strip()


def _token_file():
    path = _env("YOUTUBE_OAUTH_TOKEN_FILE")
    return Path(path) if path else None


def _stored_refresh_token():
    if _env("YOUTUBE_OAUTH_REFRESH_TOKEN"):
        return _env("YOUTUBE_OAUTH_REFRESH_TOKEN")
    path = _token_file()
    if path and path.exists():
        try:
            return json.loads(path.read_text(
                encoding="utf-8")).get("refresh_token", "")
        except Exception:
            return ""
    return ""


def status():
    has_client = bool(_env("YOUTUBE_OAUTH_CLIENT_ID") and
                      _env("YOUTUBE_OAUTH_CLIENT_SECRET"))
    has_refresh = bool(_stored_refresh_token())
    has_access = bool(_env("YOUTUBE_ANALYTICS_ACCESS_TOKEN"))
    ready = has_access or (has_client and has_refresh)
    return {
        "status": "ready" if ready else "not_authorized",
        "oauth_client_configured": has_client,
        "refresh_token_present": has_refresh,
        "access_token_present": has_access,
        "single_step_for_teilon_pt":
            "autorizar uma vez no navegador dele (link gerado por "
            "scripts/retention_learning.py --auth-url, conta do "
            "canal Beyond Curious) e guardar o refresh token no "
            "cofre/ambiente — sem senha no chat, sem criar conta; "
            "client ID/secret vêm de um projeto Google Cloud dele "
            "com YouTube Analytics API + Data API v3 ativadas",
        "fallback_pt": "enquanto não autorizar: CSV exportado do "
                       "Studio ou marcos de print (retention_learning)",
        "scope": "somente o canal que ele conceder; nunca concorrente",
        "not_available": "CTR/impressões não existem na Analytics "
                         "API; dados dos últimos 2-3 dias chegam "
                         "atrasados; vídeo com poucas views pode "
                         "não ter curva",
    }


def authorization_url(state="beyond-studio"):
    client_id = _env("YOUTUBE_OAUTH_CLIENT_ID")
    if not client_id:
        raise ValueError("YOUTUBE_OAUTH_CLIENT_ID não configurado "
                         "(ambiente/cofre, nunca no chat)")
    params = urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": REDIRECT_URI,
        "response_type": "code", "scope": SCOPES,
        "access_type": "offline", "prompt": "consent",
        "state": state})
    return f"{AUTH_URL}?{params}"


def _post_form(url, data, opener=None):
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def exchange_code(code, opener=None, save_to_token_file=True):
    """Troca o código OAuth por tokens. O refresh token NÃO é
    impresso nem devolvido no relatório: vai p/ o arquivo 0600 de
    YOUTUBE_OAUTH_TOKEN_FILE (se definido) ou fica só em memória
    p/ o chamador guardar no cofre/ambiente."""
    payload = _post_form(TOKEN_URL, {
        "code": code, "client_id": _env("YOUTUBE_OAUTH_CLIENT_ID"),
        "client_secret": _env("YOUTUBE_OAUTH_CLIENT_SECRET"),
        "redirect_uri": REDIRECT_URI,
        "grant_type": "authorization_code"}, opener)
    saved = None
    path = _token_file()
    if save_to_token_file and path and payload.get("refresh_token"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"refresh_token": payload["refresh_token"]}),
            encoding="utf-8")
        os.chmod(path, 0o600)
        saved = str(path)
    return {"access_token": payload.get("access_token", ""),
            "has_refresh_token": bool(payload.get("refresh_token")),
            "refresh_token_saved_to": saved,
            "expires_in": payload.get("expires_in")}


def access_token(opener=None):
    if _env("YOUTUBE_ANALYTICS_ACCESS_TOKEN"):
        return _env("YOUTUBE_ANALYTICS_ACCESS_TOKEN")
    refresh = _stored_refresh_token()
    if not refresh:
        return ""
    payload = _post_form(TOKEN_URL, {
        "refresh_token": refresh,
        "client_id": _env("YOUTUBE_OAUTH_CLIENT_ID"),
        "client_secret": _env("YOUTUBE_OAUTH_CLIENT_SECRET"),
        "grant_type": "refresh_token"}, opener)
    return payload.get("access_token", "")


def _reports_query(params, token, opener=None):
    url = f"{REPORTS_URL}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {token}"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _rows(payload):
    headers = [c["name"] for c in payload.get("columnHeaders", [])]
    return [dict(zip(headers, row)) for row in payload.get("rows", [])]


def fetch_video(video_id, duration_seconds, title="", opener=None,
                token=None, start_date="2005-01-01", end_date=None):
    """Curva + métricas + tráfego do vídeo dele. Sem token:
    not_authorized, sem fingir dado."""
    token = token or access_token(opener)
    if not token:
        return {"status": "not_authorized", **status()}
    end_date = end_date or datetime.now(timezone.utc).date().isoformat()
    base = {"ids": "channel==MINE", "startDate": start_date,
            "endDate": end_date, "filters": f"video=={video_id}"}
    curve_payload = _reports_query(
        {**base, "metrics": "audienceWatchRatio",
         "dimensions": "elapsedVideoTimeRatio"}, token, opener)
    points = rl.parse_curve_json(curve_payload, duration_seconds) \
        if curve_payload.get("rows") else []
    metrics_payload = _reports_query(
        {**base, "metrics": "views,estimatedMinutesWatched,"
                            "averageViewDuration,"
                            "averageViewPercentage"}, token, opener)
    metrics = (_rows(metrics_payload) or [{}])[0]
    traffic_payload = _reports_query(
        {**base, "metrics": "views",
         "dimensions": "insightTrafficSourceType",
         "sort": "-views"}, token, opener)
    traffic = [{"source": r.get("insightTrafficSourceType"),
                "views": r.get("views")}
               for r in _rows(traffic_payload)]
    result = {
        "status": "ok", "video_id": video_id, "title": title,
        "duration_seconds": duration_seconds,
        "metrics": {
            "views": metrics.get("views"),
            "watch_time_minutes": metrics.get(
                "estimatedMinutesWatched"),
            "avg_view_seconds": metrics.get("averageViewDuration"),
            "avg_view_pct": metrics.get("averageViewPercentage")},
        "traffic_sources": traffic,
        "points": points,
    }
    if points:
        result["analysis"] = rl.analyze_curve(
            points, duration_seconds, views=metrics.get("views"),
            reported_avg_seconds=metrics.get("averageViewDuration"),
            reported_avg_pct=metrics.get("averageViewPercentage"),
            title=title)
        result["learned_rules"] = rl.learned_rules_from(
            [result["analysis"]])
    else:
        result["note"] = ("API não devolveu curva (vídeo com poucas "
                          "views ou dado ainda atrasado); métricas "
                          "acima são as disponíveis")
    return result


# ------------------------------------------------------- histórico SQLite
def history_path():
    env = os.getenv("BEYOND_RETENTION_LEARNING_DIR")
    base = Path(env) if env else ROOT / "data" / "retention-learning"
    return base / "history.db"


def _connect(path=None):
    path = Path(path) if path else history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS snapshots ("
        "id INTEGER PRIMARY KEY, video_id TEXT, title TEXT, "
        "fetched_at TEXT, duration_seconds REAL, views INTEGER, "
        "watch_time_minutes REAL, avg_view_seconds REAL, "
        "avg_view_pct REAL, avg_retention_pct REAL, "
        "initial_drop_60s_pp REAL, t50_seconds REAL, "
        "traffic_json TEXT, analysis_json TEXT)")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(snapshots)")}
    for col in ("format", "theme", "opening_type", "published_at",
                "source"):
        if col not in cols:
            conn.execute(f"ALTER TABLE snapshots ADD COLUMN {col} TEXT")
    return conn


def record_snapshot(result, path=None):
    """Grava snapshot (fetch oficial ou análise manual) p/ comparar."""
    analysis = result.get("analysis") or {}
    metrics = result.get("metrics") or {}
    conn = _connect(path)
    with conn:
        cur = conn.execute(
            "INSERT INTO snapshots (video_id,title,fetched_at,"
            "duration_seconds,views,watch_time_minutes,"
            "avg_view_seconds,avg_view_pct,avg_retention_pct,"
            "initial_drop_60s_pp,t50_seconds,traffic_json,"
            "analysis_json,format,theme,opening_type,published_at,"
            "source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (result.get("video_id", ""), result.get("title", ""),
             datetime.now(timezone.utc).isoformat(),
             result.get("duration_seconds") or
             analysis.get("duration_seconds"),
             metrics.get("views"),
             metrics.get("watch_time_minutes"),
             metrics.get("avg_view_seconds") or
             analysis.get("reported_avg_seconds"),
             metrics.get("avg_view_pct") or
             analysis.get("reported_avg_pct"),
             analysis.get("avg_retention_pct"),
             (analysis.get("initial_drop") or {}).get(
                 "0_60s_loss_pp"),
             analysis.get("t50_seconds"),
             json.dumps(result.get("traffic_sources", []),
                        ensure_ascii=False),
             json.dumps(analysis, ensure_ascii=False),
             result.get("format", ""), result.get("theme", ""),
             result.get("opening_type", ""),
             result.get("published_at", ""),
             result.get("source", "analytics_api")))
    conn.close()
    return cur.lastrowid


def history_records(path=None, limit=500):
    """Snapshots como registros p/ janela rolante/briefing."""
    conn = _connect(path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM snapshots ORDER BY "
        "COALESCE(NULLIF(published_at,''), fetched_at) DESC "
        "LIMIT ?", (limit,)).fetchall()
    conn.close()
    records = []
    for row in rows:
        rec = dict(row)
        try:
            rec["analysis"] = json.loads(rec.pop("analysis_json")
                                         or "{}")
        except Exception:
            rec["analysis"] = {}
        rec["metrics"] = {"views": rec.get("views")}
        records.append(rec)
    return records


def register_manual(video_id, title, duration_seconds, source,
                    fmt="", theme="", opening_type="",
                    published_at="", views=None, path=None,
                    refresh=True):
    """Entrada manual (CSV/print) enquanto o OAuth não é
    autorizado. Regenera os briefings e avisa a cobertura."""
    from . import retention_briefing
    points = rl.ingest(source, duration_seconds)
    analysis = rl.analyze_curve(points, duration_seconds,
                                views=views, title=title)
    result = {"video_id": video_id, "title": title,
              "duration_seconds": duration_seconds,
              "format": fmt, "theme": theme,
              "opening_type": opening_type,
              "published_at": published_at, "source": "manual",
              "metrics": {"views": views}, "analysis": analysis}
    result["history_id"] = record_snapshot(result, path)
    if refresh:
        result["briefings"] = retention_briefing.refresh_briefings(
            history_records(path))
    return result


def list_history(path=None, limit=50):
    conn = _connect(path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id,video_id,title,fetched_at,duration_seconds,views,"
        "watch_time_minutes,avg_view_seconds,avg_view_pct,"
        "avg_retention_pct,initial_drop_60s_pp,t50_seconds "
        "FROM snapshots ORDER BY fetched_at DESC LIMIT ?",
        (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _data_api(path, params, token, opener=None):
    url = f"https://www.googleapis.com/youtube/v3/{path}?" + \
        urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {token}"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _iso_duration(text):
    import re
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", text or "")
    if not m:
        return None
    return (int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60
            + int(m.group(3) or 0))


def sync_latest_videos(limit=20, opener=None, token=None, path=None):
    """Atualização automática da janela: últimos vídeos publicados
    do canal autorizado -> curva/métricas -> SQLite -> briefings
    (longos/Shorts) + regras. Sem OAuth: not_authorized + cobertura
    atual da entrada manual. Chamar a cada novo vídeo publicado."""
    from . import retention_briefing
    token = token or access_token(opener)
    if not token:
        briefings = retention_briefing.refresh_briefings(
            history_records(path))
        return {"status": "not_authorized", **status(),
                "coverage": {f: b["coverage_pt"]
                             for f, b in briefings.items()}}
    channels = _data_api("channels", {
        "part": "contentDetails", "mine": "true"}, token, opener)
    uploads = channels["items"][0]["contentDetails"][
        "relatedPlaylists"]["uploads"]
    items = _data_api("playlistItems", {
        "part": "contentDetails", "playlistId": uploads,
        "maxResults": min(limit, 50)}, token, opener)["items"]
    ids = ",".join(i["contentDetails"]["videoId"] for i in items)
    videos = _data_api("videos", {
        "part": "snippet,contentDetails", "id": ids},
        token, opener)["items"]
    synced, skipped = [], []
    for video in videos:
        duration = _iso_duration(
            video["contentDetails"]["duration"])
        if not duration:
            skipped.append(video["id"])
            continue
        result = fetch_video(
            video["id"], duration,
            title=video["snippet"]["title"], opener=opener,
            token=token)
        if result.get("status") != "ok":
            skipped.append(video["id"])
            continue
        result["published_at"] = video["snippet"]["publishedAt"]
        result["source"] = "analytics_api"
        record_snapshot(result, path)
        synced.append(video["id"])
    records = history_records(path)
    briefings = retention_briefing.refresh_briefings(records)
    analyses = []
    for fmt in ("long", "short"):
        window = retention_briefing.rolling_window(records, fmt)
        analyses += [v["analysis"] for v in window["videos"]
                     if v.get("analysis")]
    rules = rl.learned_rules_from(analyses)
    if rules:
        rl.save_rules(rules)
    return {"status": "ok", "synced_video_ids": synced,
            "skipped_video_ids": skipped,
            "coverage": {f: b["coverage_pt"]
                         for f, b in briefings.items()},
            "briefings": briefings, "learned_rules": rules}


def compare_videos(path=None):
    """Último snapshot de cada vídeo, ordenado por retenção média."""
    rows = list_history(path, limit=500)
    latest = {}
    for row in rows:  # já vem do mais recente p/ o mais antigo
        latest.setdefault(row["video_id"] or row["title"], row)
    videos = sorted(latest.values(),
                    key=lambda r: r["avg_retention_pct"] or 0,
                    reverse=True)
    return {"videos": videos,
            "note": "comparação entre vídeos do canal dele; "
                    "amostras pequenas e temas diferentes limitam "
                    "a conclusão (correlação não é causa)"}
