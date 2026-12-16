"""Loop de aprendizado de retenção (16 dez 2026).

A partir da pesquisa trazida por Teilon (YouTube Scout, TubeScope,
YouTube Channel Analyzer, RetentionDNA, YouTube Analytics MCP) e do
print real do documentário "What If You Flew Straight Through the
Universe Forever?" (15:00, duração média 4:42, retenção média
4:38 = 30,9%, queda forte no início até ~33% e platô até o fim).

Filtro aplicado (verificado nos repos em 16 dez 2026; detalhe em
docs/RETENTION_LEARNING.md): todos MIT, mas NENHUM código externo foi
embutido. Retenção real de concorrente é dado privado — nenhuma
ferramenta revela, e este módulo nunca promete isso. Concorrente só
com dado público via YouTube Data API oficial com chave do próprio
Teilon (sem chave, adaptador desligado; sem scraping). Retenção
verdadeira só do canal dele: CSV/JSON exportado do Studio, marcos
manuais de print, ou adaptador OAuth opcional com token que ELE
autorizar (nada exigido agora, token nunca salvo aqui).

O que este módulo faz: ingere a curva própria, analisa quedas/
platôs/ponto de 50%, diagnostica em português, sugere edição para os
PRÓXIMOS vídeos (nunca mexe em vídeo publicado) e registra regras
aprendidas que o QC pré-render (retention.py) passa a considerar
como aviso. Correlação não é causa; amostra pequena = curva ruidosa.
"""
import csv, io, json, math, os, re, statistics, unicodedata
import urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

TIME_HEADERS = ("elapsedvideotimeratio", "elapsed_video_time_ratio",
                "position_ratio", "position_percentage",
                "position_seconds", "time", "timestamp", "tempo",
                "segundos", "seconds", "posicao", "position", "x")
RETENTION_HEADERS = ("audiencewatchratio", "audience_watch_ratio",
                     "audience_ratio", "audience_percentage",
                     "retention", "retencao", "watch_ratio",
                     "percentual", "percentage", "y", "valor")
RATIO_TIME_HEADERS = {"elapsedvideotimeratio",
                      "elapsed_video_time_ratio", "position_ratio"}
RATIO_RET_HEADERS = {"audiencewatchratio", "audience_watch_ratio",
                     "audience_ratio"}


def _norm_header(h):
    h = unicodedata.normalize("NFKD", str(h or "").strip().lower())
    h = "".join(c for c in h if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9_]", "", h.replace(" ", "_"))


def parse_timestamp(value, duration_seconds=None, ratio=False):
    """'04:38' | '1:02:03' | 278 | '278s' | 0.31 (ratio) -> segundos."""
    if value is None or value == "":
        raise ValueError("timestamp vazio")
    if isinstance(value, (int, float)):
        v = float(value)
        if ratio or (duration_seconds and 0 <= v <= 1.0 and
                     duration_seconds > 60):
            if not duration_seconds:
                raise ValueError("timestamp em fração exige a duração")
            return v * duration_seconds
        return v
    text = str(value).strip().replace(",", ".")
    if ":" in text:
        parts = [float(p) for p in text.split(":")]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
        raise ValueError(f"timestamp inválido: {value!r}")
    text = re.sub(r"(s|seg|segundos)$", "", text).strip()
    if text.endswith("%"):
        if not duration_seconds:
            raise ValueError("timestamp em % exige a duração")
        return float(text[:-1]) / 100.0 * duration_seconds
    return parse_timestamp(float(text), duration_seconds, ratio)


def parse_retention(value, ratio=False):
    """'30,9%' | 30.9 | 0.309 (ratio) -> percentual 0..200."""
    if value is None or value == "":
        raise ValueError("retenção vazia")
    if isinstance(value, str):
        text = value.strip().replace(",", ".")
        if text.endswith("%"):
            return float(text[:-1])
        value = float(text)
    v = float(value)
    if ratio or v <= 1.5:
        return v * 100.0
    return v


def _clean_points(raw, duration_seconds=None):
    points = {}
    for t, r in raw:
        t, r = float(t), float(r)
        if t < 0 or not (0 <= r <= 200):
            raise ValueError(f"ponto fora do intervalo: t={t} r={r}")
        if duration_seconds and t > duration_seconds * 1.02 + 1:
            raise ValueError(
                f"timestamp {t:.0f}s além da duração "
                f"{duration_seconds:.0f}s")
        points[round(t, 3)] = r  # duplicado: fica o último
    if len(points) < 2:
        raise ValueError("curva precisa de pelo menos 2 pontos")
    return [{"t_seconds": t, "retention_pct": round(r, 3)}
            for t, r in sorted(points.items())]


def parse_curve_csv(text, duration_seconds=None):
    """CSV do Studio/Analytics, tolerante a delimitador e cabeçalho
    PT/EN. Sem cabeçalho reconhecível, assume 2 colunas tempo,valor."""
    sample = text[:4096]
    delimiter = max(",;\t", key=sample.count)
    rows = [r for r in csv.reader(io.StringIO(text),
                                  delimiter=delimiter)
            if any(c.strip() for c in r)]
    if not rows:
        raise ValueError("CSV vazio")
    header = [_norm_header(c) for c in rows[0]]
    t_idx = next((header.index(h) for h in TIME_HEADERS
                  if h in header), None)
    r_idx = next((header.index(h) for h in RETENTION_HEADERS
                  if h in header), None)
    if t_idx is None or r_idx is None:
        # sem cabeçalho: primeira linha já é dado?
        try:
            parse_timestamp(rows[0][0], duration_seconds)
            float(str(rows[0][1]).replace(",", ".").rstrip("%"))
            t_idx, r_idx, data = 0, 1, rows
            t_ratio = r_ratio = False
        except Exception:
            raise ValueError(
                f"cabeçalho não reconhecido: {rows[0]} — esperado "
                "tempo/timestamp/elapsedVideoTimeRatio e "
                "retenção/audienceWatchRatio")
    else:
        data = rows[1:]
        t_ratio = header[t_idx] in RATIO_TIME_HEADERS
        r_ratio = header[r_idx] in RATIO_RET_HEADERS
    raw = []
    for row in data:
        if len(row) <= max(t_idx, r_idx):
            continue
        raw.append((parse_timestamp(row[t_idx], duration_seconds,
                                     t_ratio),
                    parse_retention(row[r_idx], r_ratio)))
    return _clean_points(raw, duration_seconds)


def parse_curve_json(payload, duration_seconds=None):
    """JSON: lista de pontos, {points|curve|data:[...]} ou resposta
    oficial reports.query (columnHeaders + rows)."""
    if isinstance(payload, str):
        payload = json.loads(payload)
    raw = []
    if isinstance(payload, dict) and "rows" in payload:
        headers = [_norm_header(c.get("name"))
                   for c in payload.get("columnHeaders", [])]
        t_idx = next((headers.index(h) for h in TIME_HEADERS
                      if h in headers), None)
        r_idx = next((headers.index(h) for h in RETENTION_HEADERS
                      if h in headers), None)
        if t_idx is None or r_idx is None:
            raise ValueError(f"columnHeaders sem curva: {headers}")
        t_ratio = headers[t_idx] in RATIO_TIME_HEADERS
        r_ratio = headers[r_idx] in RATIO_RET_HEADERS
        for row in payload["rows"]:
            raw.append((parse_timestamp(row[t_idx], duration_seconds,
                                         t_ratio),
                        parse_retention(row[r_idx], r_ratio)))
    else:
        items = payload
        if isinstance(payload, dict):
            items = next((payload[k] for k in
                          ("points", "curve", "data", "retention")
                          if isinstance(payload.get(k), list)), None)
            if items is None:
                raise ValueError("JSON sem lista de pontos "
                                 "(points/curve/data)")
        for item in items:
            if isinstance(item, (list, tuple)):
                raw.append((parse_timestamp(item[0], duration_seconds),
                            parse_retention(item[1])))
            elif isinstance(item, dict):
                low = {_norm_header(k): v for k, v in item.items()}
                t_key = next((h for h in TIME_HEADERS if h in low),
                             None)
                r_key = next((h for h in RETENTION_HEADERS
                              if h in low), None)
                if t_key is None or r_key is None:
                    raise ValueError(f"ponto sem tempo/retenção: {item}")
                raw.append((
                    parse_timestamp(low[t_key], duration_seconds,
                                    t_key in RATIO_TIME_HEADERS),
                    parse_retention(low[r_key],
                                    r_key in RATIO_RET_HEADERS)))
    return _clean_points(raw, duration_seconds)


def parse_landmarks(landmarks, duration_seconds=None):
    """Marcos manuais de print: [{'t':'00:30','retention_pct':66}]
    ou [(segundos, pct), ...]."""
    return parse_curve_json(list(landmarks), duration_seconds)


def ingest(source, duration_seconds=None):
    """source: texto CSV, texto/dict/list JSON ou lista de marcos."""
    if isinstance(source, (list, dict)):
        return parse_curve_json(source, duration_seconds)
    text = str(source).strip()
    if text[:1] in "[{":
        return parse_curve_json(text, duration_seconds)
    return parse_curve_csv(text, duration_seconds)


# ---------------------------------------------------------------- análise
def _interp(points, t):
    if t <= points[0]["t_seconds"]:
        return points[0]["retention_pct"]
    for a, b in zip(points, points[1:]):
        if a["t_seconds"] <= t <= b["t_seconds"]:
            span = b["t_seconds"] - a["t_seconds"]
            if span <= 0:
                return b["retention_pct"]
            f = (t - a["t_seconds"]) / span
            return a["retention_pct"] + f * (
                b["retention_pct"] - a["retention_pct"])
    return points[-1]["retention_pct"]


def _fmt(seconds):
    seconds = max(0.0, float(seconds))
    return f"{int(seconds // 60):02d}:{int(seconds % 60):02d}"


def analyze_curve(points, duration_seconds=None, chapters=None,
                  views=None, reported_avg_seconds=None,
                  reported_avg_pct=None, title=""):
    """Diagnóstico da curva própria. chapters: [{title,start_seconds,
    end_seconds}] ou cenas do plano (duration_seconds+sequence_name)."""
    duration = float(duration_seconds or points[-1]["t_seconds"])
    if duration <= 0:
        raise ValueError("duração inválida")
    # integral (trapézio) da curva normalizada p/ média
    grid = [(p["t_seconds"], p["retention_pct"]) for p in points]
    if grid[0][0] > 0:
        grid.insert(0, (0.0, grid[0][1]))
    if grid[-1][0] < duration:
        grid.append((duration, grid[-1][1]))
    area = sum((b[0] - a[0]) * (a[1] + b[1]) / 2
               for a, b in zip(grid, grid[1:]) if b[0] <= duration + 1)
    avg_pct = area / duration
    avg_seconds = avg_pct / 100.0 * duration

    def at(t):
        return round(_interp(points, min(t, duration)), 1)

    checkpoints = {"0:30": at(30), "25%": at(duration * .25),
                   "50%": at(duration * .5), "75%": at(duration * .75),
                   "fim": at(duration)}
    t50 = next((p["t_seconds"] for p in points
                if p["retention_pct"] <= 50), None)
    if t50 is not None and points[0]["retention_pct"] > 50:
        lo = max([p for p in points if p["t_seconds"] <= t50],
                 key=lambda p: p["t_seconds"], default=points[0])
        # interpolação fina entre o ponto anterior e o cruzamento
        prev = [p for p in points if p["t_seconds"] < t50]
        if prev:
            a = prev[-1]
            b = next(p for p in points if p["t_seconds"] == t50)
            if a["retention_pct"] != b["retention_pct"]:
                f = (a["retention_pct"] - 50) / (
                    a["retention_pct"] - b["retention_pct"])
                t50 = a["t_seconds"] + f * (b["t_seconds"] -
                                            a["t_seconds"])
    # quedas: maior perda em janelas de 30s e 60s (passo 5s)
    drops = []
    for window in (30, 60):
        best = None
        t = 0.0
        while t + window <= duration:
            loss = _interp(points, t) - _interp(points, t + window)
            if best is None or loss > best["loss_pp"]:
                best = {"window_seconds": window, "from_seconds": t,
                        "to_seconds": t + window,
                        "from_pct": round(_interp(points, t), 1),
                        "to_pct": round(_interp(points, t + window), 1),
                        "loss_pp": round(loss, 1)}
            t += 5
        if best and best["loss_pp"] > 0:
            drops.append(best)
    initial = {"0_30s_loss_pp": round(at(0) - at(30), 1),
               "0_60s_loss_pp": round(at(0) - at(60), 1),
               "at_30s_pct": at(30), "at_60s_pct": at(60)}
    # platôs: trechos >=120s com variação <=3pp
    plateaus, start = [], None
    t = 0.0
    while t <= duration:
        slope_ok = abs(_interp(points, min(t + 60, duration)) -
                       _interp(points, t)) <= 1.5
        if slope_ok and start is None:
            start = t
        if (not slope_ok or t >= duration) and start is not None:
            if t - start >= 120:
                plateaus.append({
                    "from_seconds": start, "to_seconds": t,
                    "level_pct": round(_interp(points, start), 1),
                    "length_seconds": t - start})
            start = None
        t += 10
    spikes = []
    for a, b in zip(points, points[1:]):
        gain = b["retention_pct"] - a["retention_pct"]
        if gain >= 3:
            spikes.append({"at_seconds": b["t_seconds"],
                           "gain_pp": round(gain, 1),
                           "level_pct": b["retention_pct"]})
    chapter_rows = []
    for ch in _normalize_chapters(chapters, duration):
        chapter_rows.append({
            **ch, "start_pct": at(ch["start_seconds"]),
            "end_pct": at(ch["end_seconds"]),
            "loss_pp": round(at(ch["start_seconds"]) -
                             at(ch["end_seconds"]), 1)})
    diagnosis, suggestions = _diagnose(
        duration, avg_pct, initial, drops, plateaus, t50,
        chapter_rows, views)
    warnings = []
    if views is not None and views < 1000:
        warnings.append(
            f"amostra pequena ({views} visualizações): a curva é "
            "ruidosa, cada espectador move vários pontos percentuais "
            "— tratar como sinal, não como medida precisa")
    if reported_avg_pct and abs(reported_avg_pct - avg_pct) > 3:
        warnings.append(
            f"média calculada dos marcos ({avg_pct:.1f}%) difere da "
            f"reportada ({reported_avg_pct:.1f}%): marcos de print "
            "são aproximados; exportar o CSV do Studio p/ precisão")
    return {
        "title": title, "duration_seconds": duration,
        "points": points,
        "avg_retention_pct": round(avg_pct, 1),
        "avg_view_seconds_estimated": round(avg_seconds),
        "reported_avg_seconds": reported_avg_seconds,
        "reported_avg_pct": reported_avg_pct,
        "checkpoints_pct": checkpoints,
        "t50_seconds": round(t50) if t50 is not None else None,
        "initial_drop": initial, "steepest_drops": drops,
        "plateaus": plateaus, "spikes": spikes,
        "chapters": chapter_rows,
        "diagnosis_pt": diagnosis, "suggestions_pt": suggestions,
        "warnings_pt": warnings,
        "note": "diagnóstico da curva própria; correlação não é "
                "causa e nada aqui altera vídeo publicado",
    }


def _normalize_chapters(chapters, duration):
    if not chapters:
        return []
    if chapters and "duration_seconds" in chapters[0] and \
            "start_seconds" not in chapters[0]:
        # cenas do plano -> agrupa por sequence_name/chapter
        rows, t, cur = [], 0.0, None
        for scene in chapters:
            name = scene.get("sequence_name") or scene.get("chapter") \
                or "cena"
            dur = float(scene.get("duration_seconds") or 0)
            if cur is None or cur["title"] != name:
                cur = {"title": name, "start_seconds": t,
                       "end_seconds": t + dur}
                rows.append(cur)
            else:
                cur["end_seconds"] = t + dur
            t += dur
        return rows
    rows = []
    for i, ch in enumerate(chapters):
        start = float(ch.get("start_seconds", 0))
        end = float(ch.get("end_seconds") or
                    (chapters[i + 1]["start_seconds"]
                     if i + 1 < len(chapters) else duration))
        rows.append({"title": ch.get("title", f"capítulo {i + 1}"),
                     "start_seconds": start, "end_seconds": end})
    return rows


def _diagnose(duration, avg_pct, initial, drops, plateaus, t50,
              chapters, views):
    diag, sugg = [], []
    if initial["0_60s_loss_pp"] >= 25:
        diag.append(
            f"queda inicial forte: -{initial['0_60s_loss_pp']:.0f}pp "
            f"no 1º minuto (restam {initial['at_60s_pct']:.0f}% aos "
            "0:60) — o gancho/embalagem perde quem clicou por "
            "curiosidade e não achou a promessa rápido")
        sugg.append("reforçar os primeiros 30s dos próximos: "
                    "pergunta/número/promessa na 1ª frase, impacto "
                    "sonoro, zoom rápido e título/pergunta na tela "
                    "(agente de gancho já faz; conferir se a 1ª "
                    "frase entrega o título)")
        sugg.append("encurtar introdução/contexto antes do primeiro "
                    "fato forte; promessa do título cumprida cedo")
    elif initial["0_60s_loss_pp"] >= 12:
        diag.append(f"queda inicial moderada "
                    f"(-{initial['0_60s_loss_pp']:.0f}pp no 1º min)")
        sugg.append("testar abertura mais direta no próximo vídeo")
    else:
        diag.append("abertura segura: pouca perda no 1º minuto")
    if t50 is not None and t50 < duration * 0.15:
        diag.append(f"metade do público sai até {_fmt(t50)} "
                    f"({t50 / duration * 100:.0f}% do vídeo)")
    for p in plateaus:
        if p["length_seconds"] >= duration * 0.3:
            diag.append(
                f"platô longo de {_fmt(p['from_seconds'])} a "
                f"{_fmt(p['to_seconds'])} em ~{p['level_pct']:.0f}%: "
                "núcleo fiel — quem passou do início fica até o fim; "
                "o problema é a porta de entrada, não o miolo")
            sugg.append("não encurtar o miolo por reflexo: o platô "
                        "mostra que o conteúdo segura quem entra; "
                        "investir em gancho, título e miniatura")
    worst_ch = max(chapters, key=lambda c: c["loss_pp"], default=None)
    if worst_ch and worst_ch["loss_pp"] >= 8 and \
            worst_ch["start_seconds"] > 60:
        diag.append(
            f"maior perda por capítulo: \"{worst_ch['title']}\" "
            f"({_fmt(worst_ch['start_seconds'])}) "
            f"-{worst_ch['loss_pp']:.0f}pp — possível trecho "
            "expositivo longo")
        sugg.append(f"reengate (pergunta/pattern interrupt) logo "
                    f"antes de \"{worst_ch['title']}\" e/ou encurtar "
                    "esse trecho nos próximos roteiros")
    diag.append(f"retenção média {avg_pct:.1f}% em "
                f"{_fmt(duration)} de vídeo")
    if not sugg:
        sugg.append("manter estrutura; comparar com a próxima curva "
                    "antes de mudar o formato")
    return diag, sugg


# ------------------------------------------------------- regras aprendidas
def learned_rules_from(analyses):
    """Regras registradas a partir de curvas reais (1+ vídeos).
    Cada regra: tipo, evidência, ação p/ QC. Sem reescrever roteiro."""
    rules = []
    hook_losses = [a["initial_drop"]["0_60s_loss_pp"]
                   for a in analyses]
    if hook_losses and statistics.median(hook_losses) >= 20:
        rules.append({
            "type": "hook_drop", "severity": "aviso",
            "evidence_pt": f"perda mediana de "
                           f"{statistics.median(hook_losses):.0f}pp no "
                           f"1º minuto em {len(analyses)} curva(s) real(is)",
            "action_pt": "QC avisa se a 1ª frase não tiver pergunta/"
                         "número/promessa ou se houver silêncio inicial",
            "target_gap_seconds": 60})
    if any(p["length_seconds"] >= a["duration_seconds"] * 0.3
           for a in analyses for p in a["plateaus"]):
        rules.append({
            "type": "faithful_core", "severity": "info",
            "evidence_pt": "platô longo observado: núcleo fiel fica "
                           "até o fim",
            "action_pt": "não encurtar o miolo por reflexo; priorizar "
                         "gancho/embalagem"})
    worst = [max((c["loss_pp"] for c in a["chapters"]), default=0)
             for a in analyses]
    if worst and max(worst) >= 8:
        rules.append({
            "type": "chapter_drop", "severity": "aviso",
            "evidence_pt": f"capítulo com perda de {max(worst):.0f}pp "
                           "numa curva real",
            "action_pt": "QC avisa se houver trecho >60s sem pattern "
                         "interrupt antes de capítulo novo",
            "target_gap_seconds": 60})
    return rules


def rules_path():
    env = os.getenv("BEYOND_RETENTION_LEARNING_DIR")
    base = Path(env) if env else ROOT / "data" / "retention-learning"
    return base / "rules.json"


def save_rules(rules, path=None):
    path = Path(path) if path else rules_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"updated_at": datetime.now(timezone.utc).isoformat(),
               "rules": rules}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path


def load_rules(path=None):
    path = Path(path) if path else rules_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("rules", []) if isinstance(data, dict) else data
    except Exception:
        return []


def write_analysis_report(workdir, analysis, rules=None):
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    json_path = workdir / "retention-learning.json"
    json_path.write_text(json.dumps(
        {"analysis": analysis, "learned_rules": rules or []},
        ensure_ascii=False, indent=2), encoding="utf-8")
    a = analysis
    lines = [
        f"# Aprendizado de retenção — {a['title'] or 'vídeo'}", "",
        f"Duração {_fmt(a['duration_seconds'])} · retenção média "
        f"**{a['avg_retention_pct']}%**"
        + (f" (reportada {a['reported_avg_pct']}%)"
           if a.get("reported_avg_pct") else "")
        + f" · duração média estimada "
          f"{_fmt(a['avg_view_seconds_estimated'])}"
        + (f" (reportada {_fmt(a['reported_avg_seconds'])})"
           if a.get("reported_avg_seconds") else ""),
        "", "| marco | retido |", "|---|---|",
    ]
    for k, v in a["checkpoints_pct"].items():
        lines.append(f"| {k} | {v}% |")
    if a["t50_seconds"] is not None:
        lines.append(f"\nMetade do público sai até "
                     f"**{_fmt(a['t50_seconds'])}**.")
    lines += ["", "## Diagnóstico", ""]
    lines += [f"- {d}" for d in a["diagnosis_pt"]]
    lines += ["", "## Sugestões p/ próximos vídeos", ""]
    lines += [f"- {s}" for s in a["suggestions_pt"]]
    if a["chapters"]:
        lines += ["", "## Por capítulo", "",
                  "| capítulo | início | fim | perda |",
                  "|---|---|---|---|"]
        for c in a["chapters"]:
            lines.append(f"| {c['title']} | {c['start_pct']}% | "
                         f"{c['end_pct']}% | {c['loss_pp']}pp |")
    if rules:
        lines += ["", "## Regras aprendidas (QC passa a avisar)", ""]
        lines += [f"- [{r['type']}] {r['evidence_pt']} → "
                  f"{r['action_pt']}" for r in rules]
    if a["warnings_pt"]:
        lines += ["", "## Avisos", ""]
        lines += [f"- {w}" for w in a["warnings_pt"]]
    lines += ["", f"_{a['note']}_"]
    md_path = workdir / "retention-learning.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


# ------------------------------------------- concorrentes (só público)
def analyze_public_videos(videos, now=None):
    """Dado PÚBLICO apenas: views, idade, views/dia, outlier vs
    mediana, duração, título. Nunca retenção de concorrente."""
    now = now or datetime.now(timezone.utc)
    rows = []
    for v in videos:
        published = v.get("published_at") or v.get("publishedAt")
        age_days = None
        if published:
            dt = datetime.fromisoformat(
                str(published).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_days = max((now - dt).total_seconds() / 86400, 0.25)
        views = float(v.get("views") or v.get("viewCount") or 0)
        rows.append({
            "title": v.get("title", ""), "views": int(views),
            "age_days": round(age_days, 1) if age_days else None,
            "views_per_day": round(views / age_days) if age_days
            else None,
            "duration_seconds": v.get("duration_seconds"),
            "likes": v.get("likes"), "comments": v.get("comments")})
    views_list = [r["views"] for r in rows if r["views"]]
    median = statistics.median(views_list) if views_list else 0
    for r in rows:
        r["outlier_vs_median"] = round(r["views"] / median, 2) \
            if median else None
        r["is_outlier"] = bool(median and r["views"] >= 3 * median)
    rows.sort(key=lambda r: r["views"], reverse=True)
    return {"median_views": median, "videos": rows,
            "note": "somente dado público; retenção/CTR/impressões "
                    "de concorrente são privados e não são "
                    "estimados aqui"}


def fetch_public_channel_videos(channel_id, api_key=None, limit=50):
    """Adaptador oficial YouTube Data API v3 (chave do Teilon).
    Sem chave: desligado, sem scraping. Respeita quota/termos."""
    api_key = api_key or os.getenv("YOUTUBE_API_KEY")
    if not api_key:
        return {"status": "disabled",
                "reason": "sem YOUTUBE_API_KEY: análise de "
                          "concorrente desligada (sem scraping, "
                          "sem fingir dado)"}
    base = "https://www.googleapis.com/youtube/v3"
    def get(path, params):
        url = f"{base}/{path}?" + urllib.parse.urlencode(
            {**params, "key": api_key})
        with urllib.request.urlopen(url, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    channels = get("channels", {"part": "contentDetails",
                                "id": channel_id})
    uploads = channels["items"][0]["contentDetails"][
        "relatedPlaylists"]["uploads"]
    items = get("playlistItems", {"part": "contentDetails",
                                  "playlistId": uploads,
                                  "maxResults": min(limit, 50)})["items"]
    ids = ",".join(i["contentDetails"]["videoId"] for i in items)
    videos = get("videos", {"part": "snippet,statistics,contentDetails",
                            "id": ids})["items"]
    rows = []
    for v in videos:
        dur = v["contentDetails"]["duration"]
        m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur)
        seconds = (int(m.group(1) or 0) * 3600 +
                   int(m.group(2) or 0) * 60 +
                   int(m.group(3) or 0)) if m else None
        rows.append({
            "title": v["snippet"]["title"],
            "published_at": v["snippet"]["publishedAt"],
            "views": int(v["statistics"].get("viewCount", 0)),
            "likes": int(v["statistics"].get("likeCount", 0)),
            "comments": int(v["statistics"].get("commentCount", 0)),
            "duration_seconds": seconds})
    return {"status": "ok", **analyze_public_videos(rows)}


def analytics_adapter_status():
    """Caminho principal p/ dado real: youtube_analytics.py
    (API oficial + OAuth dele). CSV/print é a reserva."""
    from . import youtube_analytics
    return youtube_analytics.status()


def fetch_own_retention_curve(video_id, duration_seconds,
                              access_token=None):
    """reports.query audienceRetention do canal dele (OAuth dele)."""
    token = access_token or os.getenv("YOUTUBE_ANALYTICS_ACCESS_TOKEN")
    if not token:
        return {"status": "not_authorized",
                **analytics_adapter_status()}
    params = urllib.parse.urlencode({
        "ids": "channel==MINE", "startDate": "2005-01-01",
        "endDate": datetime.now(timezone.utc).date().isoformat(),
        "metrics": "audienceWatchRatio",
        "dimensions": "elapsedVideoTimeRatio",
        "filters": f"video=={video_id}"})
    req = urllib.request.Request(
        f"https://youtubeanalytics.googleapis.com/v2/reports?{params}",
        headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return {"status": "ok",
            "points": parse_curve_json(payload, duration_seconds)}


# ------------------------------------------------------------- exemplo
DOCUMENTARY_LANDMARKS = [
    # marcos aproximados lidos do print de 16 dez 2026 (curva
    # 15:00, média reportada 4:38 = 30,9%, duração média 4:42)
    (0, 102), (10, 80), (25, 66), (40, 63), (60, 50), (80, 43),
    (100, 41), (130, 35), (180, 34), (400, 33), (430, 27),
    (900, 26),
]


def documentary_example():
    points = parse_landmarks(DOCUMENTARY_LANDMARKS, 900)
    analysis = analyze_curve(
        points, 900, views=23, reported_avg_seconds=282,
        reported_avg_pct=30.9,
        title="What If You Flew Straight Through the Universe Forever?")
    return analysis, learned_rules_from([analysis])


def capabilities():
    return {
        "module": "RETENTION LEARNING (loop de aprendizado)",
        "own_curve": "ingere CSV/JSON do Studio/Analytics e marcos "
                     "manuais de print; analisa quedas, platôs, "
                     "ponto de 50%, capítulos; diagnóstico e "
                     "sugestões em português p/ próximos vídeos",
        "learned_rules": "regras de curvas reais salvas em "
                         "data/retention-learning/rules.json; QC "
                         "pré-render avisa (não reescreve roteiro)",
        "competitors": "somente dado público (views/idade/views-dia/"
                       "outlier vs mediana) via YouTube Data API "
                       "oficial com chave do Teilon; sem chave, "
                       "desligado. Retenção de concorrente é "
                       "privada e nunca é estimada",
        "analytics_adapter": analytics_adapter_status(),
        "projects_filter": {
            "youtube_scout": "MIT, ativo; conceito de outlier/"
                             "momentum público; código não embutido "
                             "(exige chave Data API, igual ao nosso "
                             "adaptador)",
            "tubescope": "MIT, extensão Firefox c/ chave própria; "
                         "não embutido (browser, fora do motor)",
            "yt_channel_analyzer": "MIT, pequeno; retenção dele é "
                                   "OAuth do próprio canal, não de "
                                   "concorrente; não embutido",
            "retentiondna": "MIT, hackathon; conceito curva->quedas->"
                            "sugestões implementado do nosso jeito, "
                            "sem código dele",
            "youtube_analytics_mcp": "MIT verificado, Go; retenção "
                                     "verdadeira só do canal "
                                     "autorizado via OAuth; conceito "
                                     "adotado no nosso adaptador "
                                     "oficial, sem código dele",
            "yt_analytics_anarchydata": "sem licença declarada "
                                        "(verificado); dashboard "
                                        "Streamlit fora do desenho "
                                        "(site aposentado); SQLite "
                                        "local adotado, código não "
                                        "embutido",
        },
        "limits": [
            "amostra pequena de views torna a curva ruidosa",
            "correlação não é causa: diagnóstico é hipótese de "
            "edição, validada só na próxima curva",
            "marcos de print são aproximados; CSV do Studio é a "
            "fonte precisa",
            "nada altera vídeo publicado nem publica sem ok",
        ],
    }
