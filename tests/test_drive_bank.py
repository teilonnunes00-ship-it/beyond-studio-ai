import json
import os
import tempfile
import unittest
from pathlib import Path

from backend.app import drive_bank, visual_ai


def drive_file(fid, name, w=1920, h=1080):
    return {"id": fid, "name": name, "mimeType": "image/jpeg",
            "webViewLink": f"https://drive.google.com/file/d/{fid}/view",
            "modifiedTime": "2026-12-14T00:00:00Z",
            "imageMediaMetadata": {"width": w, "height": h}}


def drive_video(fid, name, w=864, h=480, dur_ms=8000):
    return {"id": fid, "name": name, "mimeType": "video/mp4",
            "webViewLink": f"https://drive.google.com/file/d/{fid}/view",
            "modifiedTime": "2026-12-14T00:00:00Z",
            "videoMediaMetadata": {"width": w, "height": h,
                                   "durationMillis": str(dur_ms)}}


class FakeDrive:
    """Conector falso: status conectado + listagem mutável (pasta cresce)."""
    def __init__(self, files):
        self.files = files

    def __call__(self, args):
        if args == ["status"]:
            return {"ok": True, "status": "connected"}, None
        if args[:2] == ["files", "list"]:
            return {"files": list(self.files)}, None
        return None, "comando inesperado"


class DriveBankTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("BEYOND_DRIVE_BANK_CACHE")
        os.environ["BEYOND_DRIVE_BANK_CACHE"] = str(
            Path(self.tmp.name) / "catalog.json")

    def tearDown(self):
        if self.old is None:
            os.environ.pop("BEYOND_DRIVE_BANK_CACHE", None)
        else:
            os.environ["BEYOND_DRIVE_BANK_CACHE"] = self.old
        self.tmp.cleanup()


class TestFormatRule(DriveBankTestCase):
    def test_16x9_recusada_em_vertical_e_vice_versa(self):
        self.assertFalse(drive_bank.format_compatible(1920, 1080, "9:16"))
        self.assertTrue(drive_bank.format_compatible(1920, 1080, "16:9"))
        self.assertFalse(drive_bank.format_compatible(1080, 1920, "16:9"))
        self.assertTrue(drive_bank.format_compatible(1080, 1920, "9:16"))
        self.assertTrue(drive_bank.format_compatible(1024, 1024, "1:1"))
        # quadrada grande serve em todos; sem dimensões, recusa
        self.assertTrue(drive_bank.format_compatible(1024, 1024, "9:16"))
        self.assertFalse(drive_bank.format_compatible(None, None, "16:9"))


class TestSyncAndGrowth(DriveBankTestCase):
    def test_sync_cataloga_e_pasta_cresce(self):
        fake = FakeDrive([drive_file(
            "a1", "Cena 01 - Terra em Órbita Baixa - 16x9 1920x1080.jpg")])
        result = drive_bank.sync(runner=fake, force=True)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["items"]), 1)
        item = result["items"][0]
        self.assertEqual(item["aspect"], "16:9")
        self.assertIn("terra", item["tags"])
        self.assertEqual(item["license"], drive_bank.LICENSE)
        # pasta cresce: nova imagem vertical entra sem recadastro
        fake.files.append(drive_file(
            "b2", "Cena 61 - Lua Cheia Vertical - 9x16 1080x1920.jpg",
            1080, 1920))
        result = drive_bank.sync(runner=fake, force=True)
        self.assertEqual(len(result["items"]), 2)
        found = drive_bank.search_candidates("moon", "9:16", runner=fake)
        self.assertEqual([r["drive_file_id"] for r in found["results"]],
                         ["b2"])

    def test_sem_conexao_reporta_bloqueio(self):
        def runner(args):
            return {"ok": True, "status": "not_connected",
                    "connect_url": "https://example.test/connect",
                    "connection_required": True}, None
        st = drive_bank.status(runner=runner)
        self.assertFalse(st["connected"])
        self.assertEqual(st["connect_url"], "https://example.test/connect")
        result = drive_bank.sync(runner=runner, force=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["items"], [])


class TestVisualIntegration(DriveBankTestCase):
    def _external(self, media, query, limit=6):
        return {"results": [{
            "title": "Earth from space NASA", "url": "https://nasa.gov/e.jpg",
            "thumb": "", "license": "Domínio público (NASA)",
            "creator": "NASA", "source": "NASA",
            "page": "https://images.nasa.gov/e", "width": 1920,
            "height": 1080}], "errors": []}

    def test_drive_primeiro_quando_formato_combina(self):
        fake = FakeDrive([drive_file(
            "a1", "Cena 01 - Terra em Órbita Baixa - 16x9 1920x1080.jpg")])
        plan = visual_ai.plan_visuals(
            "A Terra vista da órbita é azul e brilhante.",
            aspect="16:9", search_fn=self._external,
            drive_search_fn=lambda q, a, limit=6: drive_bank.search_candidates(
                q, a, limit=limit, runner=fake))
        scene = plan["scenes"][0]
        self.assertEqual(scene["decision"], "banco")
        self.assertTrue(scene["chosen"]["drive_bank"])
        self.assertEqual(scene["chosen"]["license"], drive_bank.LICENSE)
        self.assertEqual(plan["attributions"][0]["drive_file_id"], "a1")

    def test_16x9_nao_entra_em_vertical_cai_para_externo(self):
        fake = FakeDrive([drive_file(
            "a1", "Cena 01 - Terra em Órbita Baixa - 16x9 1920x1080.jpg")])
        plan = visual_ai.plan_visuals(
            "A Terra vista da órbita é azul e brilhante.",
            aspect="9:16", search_fn=self._external,
            drive_search_fn=lambda q, a, limit=6: drive_bank.search_candidates(
                q, a, limit=limit, runner=fake))
        scene = plan["scenes"][0]
        self.assertEqual(scene["decision"], "banco")
        self.assertFalse(scene["chosen"]["drive_bank"])  # externo, não Drive
        self.assertEqual(scene["drive_bank"]["rejected_format"], 1)
        self.assertIn("formato", scene["decision_reason"])

    def test_sem_drive_usa_externo_como_antes(self):
        plan = visual_ai.plan_visuals(
            "A Terra vista da órbita é azul e brilhante.",
            aspect="16:9", search_fn=self._external,
            drive_search_fn=lambda q, a, limit=6: {
                "results": [], "rejected_format": 0, "catalog_items": 0,
                "sync_error": "Google Drive não conectado"})
        self.assertEqual(plan["scenes"][0]["chosen"]["source"], "NASA")


if __name__ == "__main__":
    unittest.main()


class TestVideoClips(DriveBankTestCase):
    def test_video_catalogado_buscado_e_filtro_de_formato(self):
        fake = FakeDrive([
            drive_file("a1", "Cena 01 - Buraco Negro - 16x9 1920x1080.jpg"),
            drive_video("v10", "Video Cena V10 - Buraco Negro - 16x9 864x480.mp4"),
            drive_file("j1", "catalogo.json") | {"mimeType": "application/json"},
        ])
        result = drive_bank.sync(runner=fake, force=True)
        self.assertEqual(len(result["items"]), 2)  # json fora
        video = [i for i in result["items"] if i["kind"] == "video"][0]
        self.assertEqual(video["duration"], 8.0)
        self.assertEqual(video["aspect"], "16:9")
        # busca em inglês casa o nome em português; vídeo vem primeiro
        found = drive_bank.search_candidates("black hole", "16:9", runner=fake)
        self.assertEqual(found["results"][0]["drive_file_id"], "v10")
        self.assertEqual(found["results"][0]["kind"], "video")
        # filtro rígido vale p/ vídeo também: 16:9 não entra em vertical
        found_v = drive_bank.search_candidates("black hole", "9:16", runner=fake)
        self.assertEqual(found_v["results"], [])
        self.assertEqual(found_v["rejected_format"], 2)
        # media= filtra por tipo
        only_img = drive_bank.search_candidates(
            "black hole", "16:9", runner=fake, media="image")
        self.assertEqual([r["drive_file_id"] for r in only_img["results"]],
                         ["a1"])

    def test_plano_visual_ignora_clipe_do_drive(self):
        # regra do Teilon (17 dez 2026): take de vídeo nunca vem do
        # Drive; só com MP4 na pasta e sem externo, cena vai p/ IA
        fake = FakeDrive([drive_video(
            "v10", "Video Cena V10 - Buraco Negro - 16x9 864x480.mp4")])
        plan = visual_ai.plan_visuals(
            "Um buraco negro devora a luz ao redor.",
            aspect="16:9",
            search_fn=lambda media, q, limit=6: {"results": [], "errors": []},
            drive_search_fn=lambda q, a, limit=6: drive_bank.search_candidates(
                q, a, limit=limit, runner=fake))
        scene = plan["scenes"][0]
        self.assertEqual(scene["decision"], "gerar_ia")
        self.assertEqual(scene["drive_bank"]["videos_ignored"], 1)
