#!/usr/bin/env python3
"""Loop de aprendizado de retenção — uso local, sem rede por padrão.

Exemplos:
  python3 scripts/retention_learning.py --example-documentary
  python3 scripts/retention_learning.py curva.csv --duration 900 \
      --views 23 --title "Meu vídeo" --save-rules
  python3 scripts/retention_learning.py curva.json --duration 600

CSV/JSON exportado do YouTube Studio (Analytics > Envolvimento >
Retenção de público > exportar) ou marcos manuais em JSON.
--save-rules grava data/retention-learning/rules.json, que o QC
pré-render passa a considerar como aviso. Nada altera vídeo
publicado nem publica nada.
"""
import argparse, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import retention_briefing as rb
from backend.app import retention_learning as rl
from backend.app import youtube_analytics as ya


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file", nargs="?", help="CSV/JSON da curva")
    ap.add_argument("--duration", type=float, default=0)
    ap.add_argument("--views", type=int, default=0)
    ap.add_argument("--title", default="")
    ap.add_argument("--reported-avg-seconds", type=float, default=0)
    ap.add_argument("--reported-avg-pct", type=float, default=0)
    ap.add_argument("--out", default="data/demo-retention-learning")
    ap.add_argument("--save-rules", action="store_true")
    ap.add_argument("--example-documentary", action="store_true",
                    help="relatório do print do documentário 15:00")
    ap.add_argument("--auth-url", action="store_true",
                    help="imprime o link OAuth p/ Teilon autorizar "
                         "no navegador dele (passo único)")
    ap.add_argument("--exchange-code-env", action="store_true",
                    help="troca YOUTUBE_OAUTH_CODE por tokens; "
                         "refresh vai p/ YOUTUBE_OAUTH_TOKEN_FILE "
                         "(0600), nunca impresso")
    ap.add_argument("--fetch-video", default="",
                    help="video_id: curva/métricas/tráfego oficiais")
    ap.add_argument("--history", action="store_true",
                    help="histórico SQLite + comparação entre vídeos")
    ap.add_argument("--briefing", choices=("long", "short"),
                    help="briefing dos últimos 10 do formato")
    ap.add_argument("--sync-latest", action="store_true",
                    help="atualiza janela dos últimos 10 via API "
                         "oficial (OAuth dele); sem OAuth, avisa "
                         "cobertura manual")
    args = ap.parse_args()

    if args.auth_url:
        print(ya.authorization_url())
        print("\nAbra logado na conta do canal Beyond Curious, "
              "autorize e guarde o código/refresh token no "
              "cofre/ambiente — nunca no chat.")
        return
    if args.exchange_code_env:
        import os
        result = ya.exchange_code(os.environ["YOUTUBE_OAUTH_CODE"])
        print(json.dumps({k: v for k, v in result.items()
                          if k != "access_token"},
                         ensure_ascii=False, indent=2))
        return
    if args.briefing:
        briefing = rb.build_briefing(ya.history_records(),
                                     args.briefing)
        rb.save_briefing(briefing)
        print(rb.briefing_markdown(briefing))
        return
    if args.sync_latest:
        result = ya.sync_latest_videos()
        print(json.dumps(
            {k: v for k, v in result.items() if k != "briefings"},
            ensure_ascii=False, indent=2))
        return
    if args.history:
        print(json.dumps(ya.compare_videos(),
                         ensure_ascii=False, indent=2))
        return
    if args.fetch_video:
        result = ya.fetch_video(args.fetch_video, args.duration,
                                title=args.title)
        if result.get("status") == "ok":
            result["history_id"] = ya.record_snapshot(result)
            if result.get("analysis"):
                rl.write_analysis_report(
                    args.out, result["analysis"],
                    result.get("learned_rules"))
            if args.save_rules and result.get("learned_rules"):
                print(f"Regras salvas: "
                      f"{rl.save_rules(result['learned_rules'])}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.example_documentary:
        analysis, rules = rl.documentary_example()
    elif args.file:
        text = Path(args.file).read_text(encoding="utf-8-sig")
        points = rl.ingest(text, args.duration or None)
        analysis = rl.analyze_curve(
            points, args.duration or None, views=args.views or None,
            reported_avg_seconds=args.reported_avg_seconds or None,
            reported_avg_pct=args.reported_avg_pct or None,
            title=args.title)
        rules = rl.learned_rules_from([analysis])
    else:
        ap.error("informe o arquivo da curva ou --example-documentary")

    json_path, md_path = rl.write_analysis_report(
        args.out, analysis, rules)
    print(md_path.read_text(encoding="utf-8"))
    print(f"Relatório: {md_path} · {json_path}")
    if args.save_rules:
        print(f"Regras salvas p/ o QC: {rl.save_rules(rules)}")


if __name__ == "__main__":
    main()
