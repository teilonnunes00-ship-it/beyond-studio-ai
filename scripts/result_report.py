#!/usr/bin/env python3
"""Relatório local de resultado — somente leitura, sem rede.

Lê um JSON de métricas preenchido MANUALMENTE (ou exportado por quem
tiver autorização) e imprime a comparação de cada vídeo com a base
(primeira checagem) e com a checagem anterior, mais sugestões para o
Teilon aprovar ou não. Ver docs/RESULT_LOOP.md.

O que este script NÃO faz, por desenho:
- não acessa YouTube nem nenhuma plataforma (sem rede, sem login);
- não altera título, thumbnail, descrição nem publicação;
- não agenda nada. Ele só lê o arquivo local e imprime texto.

Formato do JSON de entrada:

    {
      "videos": [
        {
          "title": "Tomorrow Night the Sky Explodes",
          "url": "https://youtu.be/...",
          "published_at": "2026-12-12",
          "snapshots": [
            {"checked_at": "2026-12-13T09:33:00-03:00",
             "views": 120, "likes": 8, "comments": 1},
            {"checked_at": "2026-12-14T09:33:00-03:00",
             "views": 210, "likes": 15, "comments": 3}
          ]
        }
      ]
    }

Campos de snapshot além de checked_at/views são opcionais
(likes, comments, subscribers_gained). A primeira checagem de cada
vídeo é a BASE; comparações são sempre contra ela e contra a
checagem anterior — número solto sem base não vira conclusão.

Uso:
    python3 scripts/result_report.py data/result-metrics.json
    python3 scripts/result_report.py data/result-metrics.json --output relatorio.md
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

METRICS = ("views", "likes", "comments", "subscribers_gained")
LABELS = {"views": "visualizações", "likes": "likes",
          "comments": "comentários", "subscribers_gained": "inscritos ganhos"}


def parse_time(value):
    """ISO 8601 -> datetime ciente de fuso; None se não der para ler."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def load_metrics(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    videos = data.get("videos") if isinstance(data, dict) else data
    if not isinstance(videos, list):
        raise ValueError('JSON precisa ser {"videos": [...]} ou uma lista')
    return videos


def _num(snapshot, metric):
    value = (snapshot or {}).get(metric)
    return value if isinstance(value, (int, float)) else None


def _delta_text(current, reference):
    if current is None or reference is None:
        return "—"
    diff = current - reference
    sign = "+" if diff > 0 else ""
    if reference:
        return f"{sign}{diff:g} ({sign}{diff / reference * 100:.1f}%)"
    return f"{sign}{diff:g}"


def video_report(video):
    """Linhas de relatório de um vídeo + sugestões (só sugestões)."""
    title = video.get("title") or "(sem título)"
    snapshots = sorted(
        (s for s in video.get("snapshots", []) if isinstance(s, dict)),
        key=lambda s: parse_time(s.get("checked_at")) or datetime.min.replace(
            tzinfo=timezone.utc))
    lines = [f"## {title}"]
    if video.get("url"):
        lines.append(f"- {video['url']}")
    if video.get("published_at"):
        lines.append(f"- publicado em: {video['published_at']}")
    if not snapshots:
        lines.append("- sem checagens registradas: nada a comparar ainda.")
        return lines, []
    base, latest = snapshots[0], snapshots[-1]
    previous = snapshots[-2] if len(snapshots) > 1 else None
    lines.append(f"- checagens: {len(snapshots)} "
                 f"(base {base.get('checked_at', '?')} → "
                 f"última {latest.get('checked_at', '?')})")
    for metric in METRICS:
        current = _num(latest, metric)
        if current is None:
            continue
        row = f"- {LABELS[metric]}: {current:g}"
        if previous is not None:
            row += (f" | desde a checagem anterior: "
                    f"{_delta_text(current, _num(previous, metric))}")
        if latest is not base:
            row += f" | desde a base: {_delta_text(current, _num(base, metric))}"
        lines.append(row)
    # Ritmo entre as duas últimas checagens (visualizações/dia).
    views_per_day = None
    if previous is not None:
        t0, t1 = (parse_time(previous.get("checked_at")),
                  parse_time(latest.get("checked_at")))
        v0, v1 = _num(previous, "views"), _num(latest, "views")
        if t0 and t1 and v0 is not None and v1 is not None and t1 > t0:
            views_per_day = (v1 - v0) / ((t1 - t0).total_seconds() / 86400)
            lines.append(f"- ritmo recente: {views_per_day:.1f} "
                         "visualizações/dia entre as duas últimas checagens")
    suggestions = []
    if len(snapshots) < 2:
        suggestions.append(
            "só há a base: aguardar a próxima checagem agendada antes de "
            "qualquer conclusão ou mudança")
    elif views_per_day is not None and views_per_day <= 0:
        suggestions.append(
            "ritmo zerado/negativo no período: sugerir ao Teilon revisar "
            "pauta/título do PRÓXIMO vídeo; não alterar este sem ok dele")
    elif views_per_day is not None and views_per_day >= 50:
        suggestions.append(
            "ritmo forte: sugerir ao Teilon um Short de corte ou vídeo "
            "irmão do mesmo tema; publicar só com ok dele")
    comments = _num(latest, "comments")
    if comments:
        suggestions.append(
            "há comentários: sugerir responder/fixar pergunta que puxe "
            "conversa, com o texto aprovado pelo Teilon")
    return lines, suggestions


def build_report(videos, generated_at=None):
    stamp = generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    lines = ["# Relatório de resultado (somente leitura)",
             f"Gerado em {stamp} a partir de métricas locais. "
             "Nenhuma plataforma foi acessada e nada foi alterado: "
             "sugestões abaixo aguardam o ok do Teilon.", ""]
    all_suggestions = []
    for video in videos:
        video_lines, suggestions = video_report(video)
        lines.extend(video_lines)
        lines.append("")
        all_suggestions.extend(
            f"- [{video.get('title') or 'sem título'}] {s}" for s in suggestions)
    lines.append("## Sugestões para o Teilon (nada executado)")
    lines.extend(all_suggestions or
                 ["- nenhuma sugestão com os dados atuais; seguir o "
                  "calendário de checagens."])
    lines.append("")
    lines.append("Regra do loop: título, thumbnail, descrição e "
                 "publicação só mudam com ok explícito do Teilon "
                 "(docs/RESULT_LOOP.md).")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Relatório local de resultado (somente leitura, sem rede)")
    parser.add_argument("metrics_json", help="JSON local de métricas")
    parser.add_argument("--output", help="gravar o relatório neste arquivo "
                                         "(padrão: só imprimir)")
    args = parser.parse_args(argv)
    try:
        videos = load_metrics(args.metrics_json)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        print(f"erro ao ler {args.metrics_json}: {e}", file=sys.stderr)
        return 2
    report = build_report(videos)
    if args.output:
        Path(args.output).write_text(report, encoding="utf-8")
        print(f"relatório gravado em {args.output} "
              f"({len(videos)} vídeo(s), nenhuma plataforma acessada)")
    else:
        print(report, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
