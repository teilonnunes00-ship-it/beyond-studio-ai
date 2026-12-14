import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "result_report", ROOT / "scripts" / "result_report.py")
result_report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(result_report)

SAMPLE = {"videos": [{
    "title": "Vídeo de teste", "url": "https://youtu.be/exemplo",
    "published_at": "2026-12-12",
    "snapshots": [
        {"checked_at": "2026-12-13T09:33:00-03:00", "views": 100,
         "likes": 5, "comments": 0},
        {"checked_at": "2026-12-14T09:33:00-03:00", "views": 250,
         "likes": 12, "comments": 2},
    ]}]}


class TestResultReport(unittest.TestCase):
    def test_compara_com_base_e_anterior(self):
        report = result_report.build_report(
            SAMPLE["videos"], generated_at="2026-12-14T00:00:00+00:00")
        self.assertIn("visualizações: 250", report)
        self.assertIn("+150 (+150.0%)", report)  # desde a base/anterior
        self.assertIn("150.0 visualizações/dia", report)
        self.assertIn("nada executado", report)
        self.assertIn("ok explícito do Teilon", report)

    def test_so_base_nao_conclui(self):
        videos = [{"title": "Novo", "snapshots": [
            {"checked_at": "2026-12-14T09:33:00-03:00", "views": 10}]}]
        report = result_report.build_report(videos)
        self.assertIn("só há a base", report)

    def test_sem_checagem_e_arquivo_local(self):
        self.assertIn("sem checagens registradas",
                      result_report.build_report([{"title": "X"}]))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "metrics.json"
            path.write_text(json.dumps(SAMPLE), encoding="utf-8")
            self.assertEqual(len(result_report.load_metrics(path)), 1)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(result_report.main([str(path)]), 0)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(result_report.main(["/nao/existe.json"]), 2)

    def test_sem_rede_no_script(self):
        source = (ROOT / "scripts" / "result_report.py").read_text(
            encoding="utf-8")
        for forbidden in ("urllib", "requests", "socket", "http.client"):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
