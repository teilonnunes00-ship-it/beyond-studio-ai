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
