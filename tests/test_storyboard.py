import json
import tempfile
import unittest
from pathlib import Path

from backend.app import storyboard


def cand(title, **extra):
    base = {"title": title, "url": f"https://banco.example/{title}.jpg",
            "thumb": f"https://banco.example/{title}-thumb.jpg",
            "source": "NASA", "creator": "NASA/JPL",
            "license": "Domínio público (NASA)",
            "page": "https://banco.example/pagina", "width": 1920}
    base.update(extra)
    return base


def make_plan():
    return {
        "title": "Sol e Lua", "aspect": "16:9",
        "scenes": [
            {"index": 0, "narration": "O Sol domina o céu do meio-dia.",
             "duration_seconds": 5.0, "material_type": "foto_real",
             "decision": "banco", "chosen": cand("Sun"),
             "alternatives": [cand("Moon"), cand("Sun solar flare")],
             "flux": None},
            {"index": 1, "narration": "A Lua cheia nasce no horizonte.",
             "duration_seconds": 5.0, "material_type": "foto_real",
             "decision": "banco", "chosen": cand("Moon"),
             "alternatives": [], "flux": None},
            {"index": 2, "narration": "E se o Sol sumisse de repente?",
             "duration_seconds": 5.0, "material_type": "imagem_ia",
             "decision": "gerar_ia", "chosen": None, "alternatives": [],
             "flux": {"prompt": "céu escurecendo de repente"}},
        ],
    }


class TestBuild(unittest.TestCase):
    def test_monta_storyboard_do_plano(self):
        sb = storyboard.build_storyboard(make_plan())
        self.assertEqual(len(sb["scenes"]), 3)
        scene = sb["scenes"][0]
        self.assertEqual(scene["id"], "cena-001")
        self.assertEqual(scene["status"], "aguardando_aprovacao")
        self.assertEqual(scene["thumb_url"],
                         "https://banco.example/Sun-thumb.jpg")
        self.assertEqual(scene["origem"]["source"], "NASA")
        self.assertEqual(scene["licenca"], "Domínio público (NASA)")
        self.assertTrue(scene["transicao_sugerida"])
        self.assertEqual(scene["auditoria"]["status"], "ok")
        # cena gerar_ia sem imagem: sem miniatura, auditoria aviso
        self.assertEqual(sb["scenes"][2]["thumb_url"], "")
        self.assertEqual(sb["scenes"][2]["auditoria"]["status"], "aviso")
        self.assertFalse(sb["render_ready"])
        self.assertEqual(sb["summary"]["aguardando_aprovacao"], 3)

    def test_monta_de_lista_de_cenas(self):
        sb = storyboard.build_storyboard(
            [{"narration": "Marte é o planeta vermelho.",
              "chosen": cand("Mars planet"), "alternatives": []}],
            title="Marte")
        self.assertEqual(sb["title"], "Marte")
        self.assertEqual(sb["scenes"][0]["auditoria"]["status"], "ok")

    def test_serializavel_em_json(self):
        sb = storyboard.build_storyboard(make_plan())
        restored = json.loads(json.dumps(sb, ensure_ascii=False))
        self.assertEqual(restored["scenes"][0]["id"], "cena-001")


class TestApproveRejectSwap(unittest.TestCase):
    def test_funcoes_puras_nao_mutam_original(self):
        sb = storyboard.build_storyboard(make_plan())
        approved = storyboard.approve(sb, "cena-001")
        self.assertEqual(sb["scenes"][0]["status"], "aguardando_aprovacao")
        self.assertEqual(approved["scenes"][0]["status"], "aprovada")
        self.assertTrue(approved["scenes"][0]["historico"])

    def test_render_ready_so_com_tudo_tratado(self):
        sb = storyboard.build_storyboard(make_plan())
        self.assertFalse(storyboard.render_ready(sb))
        sb = storyboard.approve(sb, "cena-001")
        sb = storyboard.approve(sb, "cena-002")
        self.assertFalse(storyboard.render_ready(sb))  # falta a 3ª
        # rejeitada sem tratamento trava
        sb = storyboard.reject(sb, "cena-003", reason="prompt fraco")
        self.assertFalse(storyboard.render_ready(sb))
        report = storyboard.render_report(sb)
        self.assertEqual(report["pendentes"], ["cena-003"])
        # rejeitada tratada (remover) libera
        sb = storyboard.reject(sb, "cena-003", treatment="remover")
        self.assertTrue(storyboard.render_ready(sb))
        self.assertTrue(sb["render_ready"])
        # cena removida sai das cenas de render
        self.assertEqual(len(storyboard.render_scenes(sb)), 2)

    def test_rejeitada_gerar_ia_entra_no_render(self):
        sb = storyboard.build_storyboard(make_plan())
        sb = storyboard.approve_all(sb)
        sb = storyboard.reject(sb, "cena-001", treatment="gerar_ia")
        self.assertTrue(storyboard.render_ready(sb))
        scenes = storyboard.render_scenes(sb)
        self.assertEqual(scenes[0]["decision"], "gerar_ia")
        self.assertIsNone(scenes[0]["chosen"])

    def test_buscar_outra_ainda_trava(self):
        sb = storyboard.build_storyboard(make_plan())
        sb = storyboard.approve_all(sb)
        sb = storyboard.reject(sb, "cena-001", treatment="buscar_outra")
        self.assertFalse(storyboard.render_ready(sb))

    def test_swap_troca_reaudita_e_pede_nova_aprovacao(self):
        sb = storyboard.build_storyboard(make_plan())
        sb = storyboard.approve(sb, "cena-001")
        # alternativa 0 é a Lua: troca p/ ela bloqueia na auditoria
        swapped = storyboard.swap(sb, "cena-001", alternative_index=0)
        scene = swapped["scenes"][0]
        self.assertEqual(scene["chosen"]["title"], "Moon")
        self.assertEqual(scene["thumb_url"],
                         "https://banco.example/Moon-thumb.jpg")
        self.assertEqual(scene["auditoria"]["status"], "bloqueado")
        self.assertEqual(scene["status"], "aguardando_aprovacao")
        # imagem antiga volta como alternativa (dá para destrocar)
        self.assertEqual(scene["alternatives"][0]["title"], "Sun")
        back = storyboard.swap(swapped, "cena-001", alternative_index=0)
        self.assertEqual(back["scenes"][0]["chosen"]["title"], "Sun")
        self.assertEqual(back["scenes"][0]["auditoria"]["status"], "ok")

    def test_swap_sem_alternativa_levanta(self):
        sb = storyboard.build_storyboard(make_plan())
        with self.assertRaises(ValueError):
            storyboard.swap(sb, "cena-002")

    def test_cena_inexistente_e_tratamento_invalido(self):
        sb = storyboard.build_storyboard(make_plan())
        with self.assertRaises(KeyError):
            storyboard.approve(sb, "cena-999")
        with self.assertRaises(ValueError):
            storyboard.reject(sb, "cena-001", treatment="ignorar")

    def test_aprovar_bloqueada_sinaliza_alerta(self):
        sb = storyboard.build_storyboard(make_plan())
        sb = storyboard.swap(sb, "cena-001", alternative_index=0)  # Lua
        sb = storyboard.approve_all(sb)
        self.assertTrue(storyboard.render_ready(sb))
        report = storyboard.render_report(sb)
        self.assertEqual(report["aprovadas_com_auditoria_bloqueada"],
                         ["cena-001"])


class TestPersistencia(unittest.TestCase):
    def test_save_load_roundtrip(self):
        sb = storyboard.build_storyboard(make_plan())
        sb = storyboard.approve(sb, "cena-001")
        with tempfile.TemporaryDirectory() as tmp:
            path = storyboard.save(sb, data_dir=tmp)
            self.assertTrue(Path(path).exists())
            loaded = storyboard.load(storyboard_id=sb["id"], data_dir=tmp)
            self.assertEqual(loaded["scenes"][0]["status"], "aprovada")
            self.assertEqual(loaded["summary"]["aprovada"], 1)
            loaded2 = storyboard.load(path=path)
            self.assertEqual(loaded2["id"], sb["id"])

    def test_capabilities_declara_sem_ui(self):
        caps = storyboard.capabilities()
        self.assertTrue(any("sem UI" in limit for limit in caps["limits"]))
        self.assertIn("US$0", caps["custo"])


if __name__ == "__main__":
    unittest.main()
