import io, json, os, tempfile, unittest
from pathlib import Path
from unittest import mock

from backend.app import retention, retention_briefing as rb
from backend.app import retention_learning as rl
from backend.app import youtube_analytics as ya


class TestIngestao(unittest.TestCase):
    def test_csv_studio_ponto_virgula_pct(self):
        pts = rl.ingest("tempo;retenção\n0:00;100%\n0:30;66%\n"
                        "1:00;50%\n15:00;26%\n", 900)
        self.assertEqual([p["t_seconds"] for p in pts],
                         [0, 30, 60, 900])
        self.assertEqual(pts[1]["retention_pct"], 66)

    def test_csv_analytics_ratio(self):
        pts = rl.ingest(
            "elapsedVideoTimeRatio,audienceWatchRatio\n"
            "0,1.02\n0.5,0.27\n1,0.26\n", 900)
        self.assertEqual(pts[1]["t_seconds"], 450)
        self.assertAlmostEqual(pts[0]["retention_pct"], 102)

    def test_json_reports_query(self):
        payload = {"columnHeaders": [
            {"name": "elapsedVideoTimeRatio"},
            {"name": "audienceWatchRatio"}],
            "rows": [[0, 1.0], [0.1, 0.5], [1, 0.3]]}
        pts = rl.ingest(payload, 600)
        self.assertEqual(pts[1]["t_seconds"], 60)
        self.assertEqual(pts[1]["retention_pct"], 50)

    def test_marcos_manuais_e_validacao(self):
        pts = rl.parse_landmarks([(0, 100), ("01:00", 50)], 900)
        self.assertEqual(pts[1]["t_seconds"], 60)
        with self.assertRaises(ValueError):
            rl.parse_landmarks([(0, 100)], 900)
        with self.assertRaises(ValueError):
            rl.parse_landmarks([(0, 100), (9999, 10)], 900)
        with self.assertRaises(ValueError):
            rl.ingest("foo,bar\n1,2\n3,4\n", 900)


class TestDocumentarioPrint(unittest.TestCase):
    """Fixture: print real 16 dez 2026 — 15:00, média 4:42,
    retenção média 4:38 (30,9%), queda até ~33% e platô."""

    def test_diagnostico_queda_inicial_e_plato(self):
        analysis, rules = rl.documentary_example()
        self.assertAlmostEqual(analysis["avg_retention_pct"], 30.9,
                               delta=2.5)
        self.assertEqual(analysis["reported_avg_pct"], 30.9)
        self.assertGreaterEqual(
            analysis["initial_drop"]["0_60s_loss_pp"], 40)
        self.assertLessEqual(analysis["t50_seconds"], 90)
        self.assertTrue(any(p["length_seconds"] >= 400
                            for p in analysis["plateaus"]))
        diag = " ".join(analysis["diagnosis_pt"])
        self.assertIn("queda inicial forte", diag)
        self.assertIn("núcleo fiel", diag)
        self.assertTrue(any("amostra pequena" in w
                            for w in analysis["warnings_pt"]))
        types = {r["type"] for r in rules}
        self.assertIn("hook_drop", types)
        self.assertIn("faithful_core", types)

    def test_capitulos_perda(self):
        points = rl.parse_landmarks(rl.DOCUMENTARY_LANDMARKS, 900)
        a = rl.analyze_curve(points, 900, chapters=[
            {"title": "Abertura", "start_seconds": 0},
            {"title": "Miolo", "start_seconds": 180}])
        self.assertGreater(a["chapters"][0]["loss_pp"], 40)
        self.assertLess(a["chapters"][1]["loss_pp"], 10)


class TestLoopQC(unittest.TestCase):
    def test_regra_aprendida_vira_aviso_no_qc(self):
        _a, rules = rl.documentary_example()
        scenes = [{"narration": "This video is about space today.",
                   "duration_seconds": 10, "sequence_name": "Cap 1"}]
        scenes += [{"narration": "Stars fill the universe with light.",
                    "duration_seconds": 10, "sequence_name": "Cap 1"}
                   for _ in range(35)]
        plan = retention.plan_retention(
            scenes, options={"learned_rules": rules},
            title="Space")
        warnings = [i for i in plan["issues"]
                    if i["agent"] == "aprendizado"]
        self.assertTrue(warnings)
        self.assertIn("1ª frase", warnings[0]["problem"])

    def test_salvar_e_carregar_regras(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rules.json"
            rl.save_rules([{"type": "hook_drop"}], path)
            self.assertEqual(rl.load_rules(path)[0]["type"],
                             "hook_drop")


class TestConcorrentePublico(unittest.TestCase):
    def test_outlier_sem_retenção(self):
        out = rl.analyze_public_videos([
            {"title": "a", "views": 100,
             "published_at": "2026-12-06T00:00:00Z"},
            {"title": "b", "views": 120,
             "published_at": "2026-12-06T00:00:00Z"},
            {"title": "hit", "views": 5000,
             "published_at": "2026-12-06T00:00:00Z"}])
        hit = out["videos"][0]
        self.assertTrue(hit["is_outlier"])
        self.assertIn("privados", out["note"])
        self.assertNotIn("retention", json.dumps(out).lower()
                         .replace("retenção", ""))

    def test_sem_chave_desligado_sem_scraping(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            out = rl.fetch_public_channel_videos("UCx")
        self.assertEqual(out["status"], "disabled")


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class TestAnalyticsOficial(unittest.TestCase):
    def _opener(self, payloads):
        calls = []

        def opener(req, timeout=20):
            calls.append(req.full_url)
            for key, payload in payloads.items():
                if key in req.full_url:
                    return FakeResponse(json.dumps(payload).encode())
            raise AssertionError(req.full_url)
        return opener, calls

    def test_sem_token_nao_autorizado(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            out = ya.fetch_video("abc", 900)
        self.assertEqual(out["status"], "not_authorized")
        self.assertIn("autorizar", out["single_step_for_teilon_pt"])

    def test_fetch_curva_metricas_trafego_e_historico(self):
        curve = {"columnHeaders": [
            {"name": "elapsedVideoTimeRatio"},
            {"name": "audienceWatchRatio"}],
            "rows": [[0, 1.02], [0.033, 0.66], [0.067, 0.5],
                     [0.2, 0.34], [1, 0.26]]}
        metrics = {"columnHeaders": [
            {"name": "views"}, {"name": "estimatedMinutesWatched"},
            {"name": "averageViewDuration"},
            {"name": "averageViewPercentage"}],
            "rows": [[23, 108, 282, 30.9]]}
        traffic = {"columnHeaders": [
            {"name": "insightTrafficSourceType"}, {"name": "views"}],
            "rows": [["YT_SEARCH", 10], ["RELATED_VIDEO", 8]]}
        opener, _calls = self._opener({
            "audienceWatchRatio": curve,
            "averageViewDuration": metrics,
            "insightTrafficSourceType": traffic})
        out = ya.fetch_video("UC86uQBpv8M", 900, title="Doc",
                             opener=opener, token="token-de-teste")
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["metrics"]["avg_view_seconds"], 282)
        self.assertEqual(out["traffic_sources"][0]["source"],
                         "YT_SEARCH")
        self.assertIn("queda inicial forte",
                      " ".join(out["analysis"]["diagnosis_pt"]))
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "history.db"
            ya.record_snapshot(out, db)
            ya.record_snapshot(out, db)
            hist = ya.list_history(db)
            self.assertEqual(len(hist), 2)
            comp = ya.compare_videos(db)
            self.assertEqual(len(comp["videos"]), 1)  # último/vídeo

    def test_auth_url_escopos_e_exchange_sem_imprimir_refresh(self):
        env = {"YOUTUBE_OAUTH_CLIENT_ID": "cid",
               "YOUTUBE_OAUTH_CLIENT_SECRET": "segredo"}
        with tempfile.TemporaryDirectory() as tmp:
            token_file = Path(tmp) / "oauth.json"
            env["YOUTUBE_OAUTH_TOKEN_FILE"] = str(token_file)
            with mock.patch.dict(os.environ, env, clear=True):
                url = ya.authorization_url()
                self.assertIn("yt-analytics.readonly", url)
                opener, _ = self._opener({"oauth2.googleapis.com": {
                    "access_token": "at", "refresh_token": "rt",
                    "expires_in": 3600}})
                out = ya.exchange_code("codigo", opener=opener)
                self.assertTrue(out["has_refresh_token"])
                self.assertNotIn("rt", json.dumps(
                    {k: v for k, v in out.items()
                     if k != "access_token"}))
                self.assertEqual(oct(token_file.stat().st_mode)[-3:],
                                 "600")


def fake_record(i, fmt="long", avg=35, at30=66, drop=52,
                opening="pergunta", theme="espaco"):
    duration = 60 if fmt == "short" else 900
    return {"video_id": f"v{i}", "title": f"Video {i}",
            "format": fmt, "duration_seconds": duration,
            "theme": theme, "opening_type": opening,
            "published_at": f"2026-12-{i:02d}T00:00:00Z",
            "metrics": {"views": 500},
            "analysis": {
                "duration_seconds": duration,
                "avg_retention_pct": avg,
                "checkpoints_pct": {"0:30": at30},
                "initial_drop": {"0_60s_loss_pp": drop,
                                 "at_60s_pct": at30 - 16},
                "t50_seconds": 60,
                "steepest_drops": [{"from_seconds": 0,
                                    "loss_pp": drop}],
                "plateaus": [{"from_seconds": 430,
                              "to_seconds": duration,
                              "level_pct": 27,
                              "length_seconds": duration - 430}]
                if fmt == "long" else []}}


class TestJanela10Briefing(unittest.TestCase):
    def test_janela_rolante_separa_formato_e_cobertura(self):
        records = [fake_record(i) for i in range(1, 13)] + \
                  [fake_record(20 + i, "short") for i in range(3)]
        window = rb.rolling_window(records, "long")
        self.assertEqual(window["videos_with_data"], 10)
        self.assertEqual(window["videos"][0]["video_id"], "v12")
        briefing = rb.build_briefing(records, "short")
        self.assertEqual(briefing["coverage_pt"],
                         "3/10 vídeos com dados de retenção (Shorts)")
        self.assertTrue(any("janela incompleta" in w
                            for w in briefing["warnings_pt"]))

    def test_briefing_metas_repetir_evitar(self):
        records = [fake_record(i, avg=30 + i, at30=60 + i)
                   for i in range(1, 11)]
        records[9]["opening_type"] = "numero_forte"
        briefing = rb.build_briefing(records, "long")
        types = {m["type"] for m in briefing["metas"]}
        self.assertIn("hold_at_30s", types)
        self.assertIn("reengage_before_drop", types)
        self.assertIn("hook_first_sentence", types)
        self.assertTrue(briefing["repeat_pt"])
        self.assertTrue(briefing["avoid_pt"])
        self.assertIn("sem aprovação", briefing["rule_pt"])
        md = rb.briefing_markdown(briefing)
        self.assertIn("Metas concretas", md)

    def test_qc_cobra_briefing_como_aviso(self):
        briefing = rb.build_briefing(
            [fake_record(i) for i in range(1, 11)], "long")
        scenes = [{"narration": "This video is about space today.",
                   "duration_seconds": 10, "sequence_name": "Cap 1"}]
        scenes += [{"narration": "Stars fill the universe.",
                    "duration_seconds": 10, "sequence_name": "Cap 1"}
                   for _ in range(35)]
        plan = retention.plan_retention(
            scenes, options={"retention_briefing": briefing,
                             "learned_rules": []}, title="Space")
        self.assertTrue(any(i["agent"] == "briefing"
                            for i in plan["issues"]))

    def test_manual_registra_e_avisa_cobertura(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "history.db"
            with mock.patch.dict(os.environ, {
                    "BEYOND_RETENTION_LEARNING_DIR": tmp}):
                out = ya.register_manual(
                    "UC86uQBpv8M", "Documentario", 900,
                    rl.DOCUMENTARY_LANDMARKS, theme="universo",
                    opening_type="pergunta", views=23, path=db)
            self.assertEqual(
                out["briefings"]["long"]["coverage_pt"],
                "1/10 vídeos com dados de retenção (longos)")

    def test_sync_latest_sem_oauth_avisa_cobertura(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {
                    "BEYOND_RETENTION_LEARNING_DIR": tmp},
                    clear=True):
                out = ya.sync_latest_videos(
                    path=Path(tmp) / "history.db")
            self.assertEqual(out["status"], "not_authorized")
            self.assertIn("0/10", out["coverage"]["long"])


if __name__ == "__main__":
    unittest.main()
