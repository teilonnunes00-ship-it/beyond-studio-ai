import unittest
from unittest.mock import patch
from backend.app import visual_ai


def fake_search_factory(results_by_media):
    def fake(media, query, limit=6):
        return {"results": results_by_media.get(media, []), "errors": []}
    return fake


NASA_JUPITER = {"title": "Jupiter planet NASA Juno", "url": "https://nasa.gov/j.jpg",
                "thumb": "https://nasa.gov/jt.jpg",
                "license": "Domínio público (NASA)", "creator": "NASA/JPL",
                "source": "NASA", "page": "https://images.nasa.gov/details/J",
                "width": 1920, "height": 1080}
BAD_LICENSE = {"title": "Jupiter planet", "url": "https://x/j.jpg", "thumb": "",
               "license": "CC BY-NC 4.0", "creator": "Alguém",
               "source": "Openverse/flickr", "page": "https://x", "width": 1920}
OFF_TOPIC = {"title": "Borboleta no jardim", "url": "https://x/b.jpg", "thumb": "",
             "license": "Pixabay Content License", "creator": "Ana",
             "source": "Pixabay", "page": "https://x/b", "width": 640}


class TestPlanning(unittest.TestCase):
    def test_divide_cenas_e_duracao(self):
        scenes = visual_ai.split_scenes(
            "O Sol é uma estrela gigante. A Terra gira ao redor dele todos "
            "os dias sem parar. E a Lua acompanha a Terra nessa viagem.")
        self.assertGreaterEqual(len(scenes), 2)
        self.assertTrue(all(s["duration_seconds"] >= 3 for s in scenes))

    def test_target_seconds_reescala(self):
        plan = visual_ai.plan_visuals(
            "Júpiter é o maior planeta do sistema solar. "
            "Sua tempestade dura séculos.", target_seconds=60,
            search_banks=False)
        self.assertAlmostEqual(plan["total_seconds"], 60, delta=1.5)

    def test_classificacao_jupiter(self):
        # Exemplo do Teilon: foto científica real -> banco (NASA)
        tipo, _, _ = visual_ai.classify("Júpiter fotografado pela sonda Juno da NASA")
        self.assertEqual(tipo, "foto_real")
        # Comparação de tamanhos -> composição própria
        tipo, _, _ = visual_ai.classify(
            "Comparando o tamanho de Júpiter com a Terra, ele é enorme")
        self.assertEqual(tipo, "composicao")
        # Fenômeno hipotético -> IA
        tipo, _, _ = visual_ai.classify("E se Júpiter virasse uma estrela amanhã?")
        self.assertEqual(tipo, "imagem_ia")
        # Ação contínua -> vídeo de arquivo
        tipo, _, _ = visual_ai.classify("Um cardume nadando pelo recife de coral")
        self.assertEqual(tipo, "video_arquivo")


class TestBankVsIA(unittest.TestCase):
    def test_banco_adequado_vence_ia_e_registra_origem(self):
        plan = visual_ai.plan_visuals(
            "Júpiter é o maior planeta do sistema solar conhecido.",
            search_fn=fake_search_factory(
                {"image": [BAD_LICENSE, OFF_TOPIC, NASA_JUPITER]}))
        scene = plan["scenes"][0]
        self.assertEqual(scene["decision"], "banco")
        self.assertEqual(scene["chosen"]["source"], "NASA")
        # registro de origem completo
        self.assertEqual(len(plan["attributions"]), 1)
        attr = plan["attributions"][0]
        for field in ("source", "creator", "license", "page", "attribution"):
            self.assertTrue(attr[field], field)
        self.assertIn("NASA", attr["attribution"])

    def test_licenca_ruim_e_fora_de_contexto_geram_ia(self):
        plan = visual_ai.plan_visuals(
            "Júpiter é o maior planeta do sistema solar conhecido.",
            search_fn=fake_search_factory({"image": [BAD_LICENSE, OFF_TOPIC]}))
        scene = plan["scenes"][0]
        self.assertEqual(scene["decision"], "gerar_ia")
        self.assertIn("Júpiter", scene["flux"]["prompt"])
        self.assertTrue(scene["flux"]["negative_prompt"])
        self.assertEqual(plan["attributions"], [])

    def test_sem_busca_marca_buscar_banco_sem_rede(self):
        def boom(media, query, limit=6):
            raise AssertionError("não deveria buscar")
        plan = visual_ai.plan_visuals(
            "O oceano guarda segredos profundos e antigos.",
            search_banks=False, search_fn=boom)
        self.assertEqual(plan["scenes"][0]["decision"], "buscar_banco")

    def test_banco_fora_do_ar_nao_derruba_plano(self):
        def down(media, query, limit=6):
            raise RuntimeError("timeout")
        plan = visual_ai.plan_visuals(
            "O oceano guarda segredos profundos e antigos.", search_fn=down)
        scene = plan["scenes"][0]
        # banco externo fora do ar não derruba: ou gera IA, ou o
        # banco do Drive (populado) cobre a cena
        self.assertIn(scene["decision"], ("gerar_ia", "banco"))
        if scene["decision"] == "gerar_ia":
            self.assertTrue(scene.get("bank_errors"))

    def test_score_rejeita_licenca_nc(self):
        self.assertEqual(visual_ai.score_candidate(
            BAD_LICENSE, "jupiter planet", "foto_real"), 0.0)
        self.assertGreater(visual_ai.score_candidate(
            NASA_JUPITER, "jupiter planet", "foto_real",
            "Júpiter planeta"), visual_ai.BANK_MIN_SCORE)


class TestEndpoint(unittest.TestCase):
    def test_endpoint_exige_login_e_planeja(self):
        from fastapi.testclient import TestClient
        from backend.app import main
        with patch.object(main.db, "init", lambda: None), \
             patch.object(main.pipeline, "resume_pending", lambda: None):
            client = TestClient(main.app, raise_server_exceptions=False)
        r = client.post("/api/visual/plan", json={"script": "O Sol brilha."})
        self.assertIn(r.status_code, (401, 403))
        # capabilities usa guarded_user: aberto local, login no túnel público
        with patch.object(main.config, "public_tunnel", lambda: False):
            r = client.get("/api/visual/capabilities")
        self.assertEqual(r.status_code, 200)
        self.assertIn("roadmap", r.json())


if __name__ == "__main__":
    unittest.main()


def _cand(title, url, kind="image", w=1920, h=1080, duration=None,
          license_name="Pixabay Content License", source="Pixabay",
          drive=False):
    c = {"title": title, "url": url, "thumb": "", "license": license_name,
         "creator": "Ana", "source": source, "page": "https://x/p",
         "width": w, "height": h, "kind": kind, "duration": duration}
    if drive:
        c.update({"drive_bank": True, "drive_file_id": url,
                  "license": "Própria (Drive do Teilon)",
                  "source": "Drive do Teilon (Banco de imagens)",
                  "creator": "Teilon", "_relevance": 0.8})
    return c


class TestVideoPreference(unittest.TestCase):
    """Decisão de 17 dez 2026: take de vídeo fiel > imagem parada."""

    SCRIPT = "Júpiter é o maior planeta do sistema solar conhecido."

    def _plan(self, drive_results, external):
        return visual_ai.plan_visuals(
            self.SCRIPT, aspect="16:9",
            search_fn=fake_search_factory(external),
            drive_search_fn=lambda q, a, limit=6: {
                "results": drive_results, "rejected_format": 0,
                "catalog_items": len(drive_results), "sync_error": None})

    def test_video_do_drive_nunca_e_usado(self):
        # regra do Teilon (17 dez 2026): take de vídeo nunca vem do
        # Drive; sem take externo fiel, fica a imagem do Drive
        plan = self._plan(
            [_cand("Jupiter planet", "img1", drive=True),
             _cand("Jupiter planet take", "vid1", kind="video",
                   duration=8.0, drive=True)],
            {"video": [], "image": []})
        scene = plan["scenes"][0]
        self.assertEqual(scene["chosen"]["kind"], "image")
        self.assertTrue(scene["chosen"]["drive_bank"])
        self.assertEqual(scene["drive_bank"]["videos_ignored"], 1)
        self.assertIn("nunca", plan["media_policy"]["video_source"])
        # com take externo fiel, ele vence mesmo havendo vídeo no Drive
        plan = self._plan(
            [_cand("Jupiter planet take", "vid1", kind="video",
                   duration=8.0, drive=True)],
            {"video": [_cand("Jupiter planet rotating", "https://x/j.mp4",
                             kind="video", duration=10.0)],
             "image": []})
        scene = plan["scenes"][0]
        self.assertEqual(scene["chosen"]["kind"], "video")
        self.assertFalse(scene["chosen"]["drive_bank"])
        self.assertTrue(scene["chosen"]["video_eligible"])
        self.assertIn("movimento do próprio clipe",
                      scene["framing"]["movement"])
        self.assertEqual(plan["media_policy"]["preference"].split(" (")[0],
                         "video > imagem")

    def test_video_externo_vence_imagem_drive(self):
        # cascata: sem vídeo no Drive, take externo fiel vem antes da
        # imagem parada do Drive; licença/origem registradas
        plan = self._plan(
            [_cand("Jupiter planet", "img1", drive=True)],
            {"video": [_cand("Jupiter planet rotating", "https://x/j.mp4",
                             kind="video", duration=10.0)],
             "image": []})
        scene = plan["scenes"][0]
        self.assertEqual(scene["chosen"]["kind"], "video")
        self.assertFalse(scene["chosen"]["drive_bank"])
        self.assertEqual(plan["attributions"][0]["license"],
                         "Pixabay Content License")

    def test_sem_take_fiel_fallback_ken_burns(self):
        # vídeo curto, torto, borrado ou fora de contexto não entra:
        # imagem do Drive com Ken Burns e motivo registrado
        ruins = [
            _cand("Jupiter planet", "https://x/curto.mp4", kind="video",
                  duration=1.0),
            _cand("Jupiter planet", "https://x/vertical.mp4", kind="video",
                  w=1080, h=1920, duration=8.0),
            _cand("Jupiter planet", "https://x/baixo.mp4", kind="video",
                  w=640, h=360, duration=8.0),
            _cand("Borboleta jardim", "https://x/fora.mp4", kind="video",
                  duration=8.0),
            _cand("Jupiter planet", "https://x/sem-dims.mp4", kind="video",
                  w=None, h=None, duration=8.0),
        ]
        plan = self._plan([_cand("Jupiter planet", "img1", drive=True)],
                          {"video": ruins, "image": []})
        scene = plan["scenes"][0]
        self.assertEqual(scene["chosen"]["kind"], "image")
        self.assertTrue(scene["chosen"]["drive_bank"])
        self.assertIn("Ken Burns", scene["framing"]["movement"])
        self.assertIn("sem take de vídeo fiel", scene["decision_reason"])
        self.assertTrue(scene["media_preference"]["video_rejected_reasons"])

    def test_video_gate_criterios(self):
        ok = _cand("Jupiter planet", "https://x/j.mp4", kind="video",
                   w=864, h=480, duration=3.0)
        eligible, reasons = visual_ai.video_gate(
            ok, "jupiter planet", "16:9", score=0.8)
        self.assertTrue(eligible, reasons)
        # tolerância de 6%: 864x480 (1,80) passa em 16:9; 4:3 não
        torto = dict(ok, width=1440, height=1080)
        eligible, reasons = visual_ai.video_gate(
            torto, "jupiter planet", "16:9", score=0.8)
        self.assertFalse(eligible)
        self.assertTrue(any("formato" in r for r in reasons))
        nc = dict(ok, license="CC BY-NC 4.0")
        eligible, reasons = visual_ai.video_gate(
            nc, "jupiter planet", "16:9", score=0.8)
        self.assertFalse(eligible)

    def test_capabilities_expoe_politica(self):
        caps = visual_ai.capabilities()
        self.assertIn("video > imagem",
                      caps["media_policy"]["preference"])
        self.assertEqual(
            caps["media_policy"]["video_gate"]["min_duration_seconds"], 3.0)


class TestVideoPreferenceMargin(unittest.TestCase):
    def test_imagem_drive_muito_melhor_nao_e_atropelada(self):
        # take externo fiel mas fraco x imagem do Drive excelente:
        # a margem de preferência mantém a imagem (Ken Burns)
        plan = visual_ai.plan_visuals(
            "Júpiter é o maior planeta do sistema solar conhecido.",
            aspect="16:9",
            search_fn=fake_search_factory({
                "video": [_cand("Jupiter planet", "https://x/fraco.mp4",
                                kind="video", w=864, h=480, duration=8.0)],
                "image": []}),
            drive_search_fn=lambda q, a, limit=6: {
                "results": [_cand("Jupiter planet", "img1", drive=True)],
                "rejected_format": 0, "catalog_items": 1,
                "sync_error": None})
        scene = plan["scenes"][0]
        self.assertEqual(scene["chosen"]["kind"], "image")
        self.assertTrue(scene["chosen"]["drive_bank"])
