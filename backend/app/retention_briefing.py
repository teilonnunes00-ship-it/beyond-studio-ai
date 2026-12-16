"""Janela rolante dos últimos 10 vídeos + briefing de retenção.

Intenção confirmada por Teilon (16 dez 2026): os agentes estudam a
retenção dos ÚLTIMOS 10 VÍDEOS do canal (longos e Shorts separados
por formato) para melhorar a criação do próximo e evoluir no nicho.

Antes de cada nova produção, um "briefing de retenção" é gerado a
partir dessa janela: metas concretas (segurar X% aos 0:30,
reengate antes do ponto típico de queda), o que repetir dos
vencedores e o que evitar dos piores. Agentes de roteiro/ritmo/QC
consultam o briefing; ele orienta e o QC cobra como aviso — sem
reescrever roteiro sem aprovação dele.

Atualização automática a cada novo vídeo publicado quando o OAuth
estiver autorizado (youtube_analytics.sync_latest_videos); sem
OAuth, entrada manual (CSV/print) e o briefing avisa quantos dos
10 já têm dados. Amostra pequena/tema diferente limitam a
conclusão: correlação não é causa.
"""
import json, os, statistics
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WINDOW = 10
SHORT_MAX_SECONDS = 180  # Shorts hoje vão até 3 min


def detect_format(record):
    fmt = str(record.get("format") or "").lower()
    if fmt in ("short", "shorts", "vertical"):
        return "short"
    if fmt in ("long", "longo", "video", "horizontal"):
        return "long"
    duration = float(record.get("duration_seconds") or
                     (record.get("analysis") or {}).get(
                         "duration_seconds") or 0)
    return "short" if 0 < duration <= SHORT_MAX_SECONDS else "long"


def _analysis(record):
    return record.get("analysis") or {}


def _at_pct(analysis, key):
    return (analysis.get("checkpoints_pct") or {}).get(key)


def rolling_window(records, fmt="long", n=WINDOW):
    """Últimos n vídeos do formato (snapshot mais recente por vídeo)."""
    latest = {}
    for rec in records:
        if detect_format(rec) != fmt:
            continue
        key = rec.get("video_id") or rec.get("title")
        stamp = rec.get("published_at") or rec.get("fetched_at") or ""
        if key not in latest or stamp >= latest[key][0]:
            latest[key] = (stamp, rec)
    ordered = [rec for _stamp, rec in sorted(
        latest.values(), key=lambda x: x[0], reverse=True)]
    window = ordered[:n]
    return {"format": fmt, "window_size": n,
            "videos_with_data": len(window),
            "coverage_pt": f"{len(window)}/{n} vídeos com dados de "
                           f"retenção ({'Shorts' if fmt == 'short' else 'longos'})",
            "videos": window}


def _median(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 1) if values else None


def _group_median(records, key_fn, value_fn):
    groups = {}
    for rec in records:
        key, value = key_fn(rec), value_fn(rec)
        if key and value is not None:
            groups.setdefault(key, []).append(value)
    return {k: {"videos": len(v), "median": _median(v)}
            for k, v in sorted(groups.items(),
                               key=lambda kv: -(_median(kv[1]) or 0))}


def aggregate_patterns(window):
    videos = window["videos"]
    analyses = [_analysis(v) for v in videos]
    steepest_starts = []
    for a in analyses:
        drops = a.get("steepest_drops") or []
        if drops:
            steepest_starts.append(
                max(drops, key=lambda d: d["loss_pp"])["from_seconds"])
    ranked = sorted(
        videos,
        key=lambda v: _analysis(v).get("avg_retention_pct") or 0,
        reverse=True)
    def brief(v):
        a = _analysis(v)
        return {"title": v.get("title", ""),
                "video_id": v.get("video_id", ""),
                "avg_retention_pct": a.get("avg_retention_pct"),
                "at_30s_pct": _at_pct(a, "0:30"),
                "duration_seconds": v.get("duration_seconds") or
                a.get("duration_seconds"),
                "theme": v.get("theme", ""),
                "opening_type": v.get("opening_type", ""),
                "views": (v.get("metrics") or {}).get("views") or
                v.get("views")}
    return {
        "median_avg_retention_pct": _median(
            [a.get("avg_retention_pct") for a in analyses]),
        "median_at_30s_pct": _median(
            [_at_pct(a, "0:30") for a in analyses]),
        "median_at_60s_pct": _median(
            [(a.get("initial_drop") or {}).get("at_60s_pct")
             for a in analyses]),
        "median_initial_drop_60s_pp": _median(
            [(a.get("initial_drop") or {}).get("0_60s_loss_pp")
             for a in analyses]),
        "median_t50_ratio": _median([
            a["t50_seconds"] / a["duration_seconds"]
            for a in analyses
            if a.get("t50_seconds") and a.get("duration_seconds")]),
        "typical_steepest_drop_start_seconds": _median(
            steepest_starts),
        "median_plateau_level_pct": _median([
            max((p["level_pct"] for p in a.get("plateaus", [])),
                default=None) for a in analyses]),
        "avg_duration_vs_video": {
            "median_avg_view_seconds": _median([
                a.get("reported_avg_seconds") or
                a.get("avg_view_seconds_estimated")
                for a in analyses]),
            "median_video_seconds": _median([
                v.get("duration_seconds") or
                _analysis(v).get("duration_seconds") for v in videos]),
        },
        "by_opening_type": _group_median(
            videos, lambda v: v.get("opening_type"),
            lambda v: _at_pct(_analysis(v), "0:30")),
        "by_theme": _group_median(
            videos, lambda v: v.get("theme"),
            lambda v: _analysis(v).get("avg_retention_pct")),
        "by_duration_bucket": _group_median(
            videos,
            lambda v: _duration_bucket(
                v.get("duration_seconds") or
                _analysis(v).get("duration_seconds")),
            lambda v: _analysis(v).get("avg_retention_pct")),
        "winners": [brief(v) for v in ranked[:3]],
        "losers": [brief(v) for v in ranked[-3:]] if len(ranked) > 3
        else [],
    }


def _duration_bucket(seconds):
    if not seconds:
        return ""
    minutes = float(seconds) / 60
    if minutes <= 3:
        return "até 3 min"
    if minutes <= 10:
        return "3–10 min"
    if minutes <= 15:
        return "10–15 min"
    return "15+ min"


def build_briefing(records, fmt="long", n=WINDOW):
    """Briefing pré-produção a partir dos últimos 10 do formato."""
    window = rolling_window(records, fmt, n)
    patterns = aggregate_patterns(window)
    count = window["videos_with_data"]
    metas, repeat, avoid = [], [], []
    at30 = patterns["median_at_30s_pct"]
    if at30 is not None:
        # meta: segurar pelo menos a mediana recente, mirando o
        # quartil dos vencedores quando houver amostra
        winners30 = [w["at_30s_pct"] for w in patterns["winners"]
                     if w["at_30s_pct"] is not None]
        target30 = round(max(at30, _median(winners30) or at30))
        metas.append({"type": "hold_at_30s", "target_pct": target30,
                      "text_pt": f"segurar ≥{target30}% aos 0:30 "
                                 f"(mediana dos últimos {count}: "
                                 f"{at30:.0f}%)"})
    drop_start = patterns["typical_steepest_drop_start_seconds"]
    if drop_start is not None:
        reengage_by = max(15, int(drop_start) - 15)
        metas.append({
            "type": "reengage_before_drop",
            "by_seconds": reengage_by,
            "text_pt": f"reengate (pergunta/pattern interrupt) até "
                       f"{reengage_by}s, antes do ponto típico de "
                       f"queda (~{int(drop_start)}s)"})
    if patterns["median_initial_drop_60s_pp"] is not None and \
            patterns["median_initial_drop_60s_pp"] >= 20:
        metas.append({
            "type": "hook_first_sentence",
            "text_pt": "1ª frase com pergunta/número/promessa e "
                       "promessa do título cumprida no 1º minuto "
                       f"(perda mediana recente: "
                       f"{patterns['median_initial_drop_60s_pp']:.0f}pp)"})
        metas.append({"type": "max_gap", "target_gap_seconds": 60,
                      "text_pt": "nenhum trecho >60s sem pattern "
                                 "interrupt"})
    for w in patterns["winners"]:
        traits = [t for t in (w["opening_type"], w["theme"])
                  if t]
        if traits:
            repeat.append(
                f"\"{w['title']}\" ({w['avg_retention_pct']}% média): "
                f"repetir {' + '.join(traits)}")
    for loser in patterns["losers"]:
        traits = [t for t in (loser["opening_type"], loser["theme"])
                  if t]
        avoid.append(
            f"\"{loser['title']}\" ({loser['avg_retention_pct']}% "
            f"média): evitar repetir sem mudar "
            f"{' + '.join(traits) if traits else 'a abertura/estrutura'}")
    best_opening = next(iter(patterns["by_opening_type"]), None)
    if best_opening and \
            patterns["by_opening_type"][best_opening]["videos"] >= 2:
        repeat.append(f"abertura que mais segura aos 0:30: "
                      f"{best_opening} (mediana "
                      f"{patterns['by_opening_type'][best_opening]['median']:.0f}%)")
    confidence = ("alta" if count >= 8 else
                  "média" if count >= 4 else "baixa")
    warnings = []
    if count < n:
        warnings.append(
            f"janela incompleta: {window['coverage_pt']} — "
            "alimentar via OAuth autorizado ou entrada manual "
            "(CSV/print) dos vídeos que faltam")
    total_views = sum((v.get("metrics") or {}).get("views") or
                      v.get("views") or 0 for v in window["videos"])
    if window["videos"] and total_views and \
            total_views / max(count, 1) < 1000:
        warnings.append("views médias baixas na janela: curvas "
                        "ruidosas, padrões são sinal, não medida")
    return {
        "format": fmt, "generated_at":
        datetime.now(timezone.utc).isoformat(),
        "coverage_pt": window["coverage_pt"],
        "videos_with_data": count, "window_size": n,
        "confidence_pt": confidence,
        "patterns": patterns, "metas": metas,
        "repeat_pt": repeat, "avoid_pt": avoid,
        "warnings_pt": warnings,
        "rule_pt": "briefing orienta e QC cobra como aviso; "
                   "roteiro nunca é reescrito sem aprovação do Teilon",
    }


def briefing_path(fmt="long"):
    env = os.getenv("BEYOND_RETENTION_LEARNING_DIR")
    base = Path(env) if env else ROOT / "data" / "retention-learning"
    return base / f"briefing-{fmt}.json"


def save_briefing(briefing, path=None):
    path = Path(path) if path else briefing_path(briefing["format"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(briefing, ensure_ascii=False,
                               indent=2), encoding="utf-8")
    md = path.with_suffix(".md")
    md.write_text(briefing_markdown(briefing), encoding="utf-8")
    return path, md


def load_briefing(fmt="long", path=None):
    path = Path(path) if path else briefing_path(fmt)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def briefing_markdown(b):
    lines = [
        f"# Briefing de retenção — "
        f"{'Shorts' if b['format'] == 'short' else 'longos'} "
        f"(últimos {b['window_size']})", "",
        f"Cobertura: **{b['coverage_pt']}** · confiança "
        f"{b['confidence_pt']}", "", "## Metas concretas", ""]
    lines += [f"- {m['text_pt']}" for m in b["metas"]] or \
        ["- sem dados suficientes ainda"]
    lines += ["", "## Repetir dos vencedores", ""]
    lines += [f"- {r}" for r in b["repeat_pt"]] or ["- —"]
    lines += ["", "## Evitar dos piores", ""]
    lines += [f"- {a}" for a in b["avoid_pt"]] or ["- —"]
    p = b["patterns"]
    lines += ["", "## Padrões agregados", "",
              f"- retenção média mediana: "
              f"{p['median_avg_retention_pct']}%",
              f"- retido aos 0:30 (mediana): "
              f"{p['median_at_30s_pct']}%",
              f"- perda mediana no 1º min: "
              f"{p['median_initial_drop_60s_pp']}pp",
              f"- ponto típico de maior queda: "
              f"~{p['typical_steepest_drop_start_seconds']}s"]
    if b["warnings_pt"]:
        lines += ["", "## Avisos", ""]
        lines += [f"- {w}" for w in b["warnings_pt"]]
    lines += ["", f"_{b['rule_pt']}_"]
    return "\n".join(lines) + "\n"


def refresh_briefings(records):
    """Regenera briefing de longos e Shorts e salva os dois."""
    out = {}
    for fmt in ("long", "short"):
        briefing = build_briefing(records, fmt)
        save_briefing(briefing)
        out[fmt] = briefing
    return out
