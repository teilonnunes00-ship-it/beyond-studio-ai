import tempfile
import unittest
from pathlib import Path

from backend.app import visual_ai, visual_audit


def cand(title, **extra):
    base = {"title": title, "url": "https://banco.example/img.jpg",
            "thumb": "https://banco.example/thumb.jpg",
            "source": "Pixabay", "creator": "Ana",
            "license": "Pixabay Content License",
            "page": "https://banco.example/pagina", "width": 1920}
    base.update(extra)
    return base


class TestAuditScene(unittest.TestCase):
    def test_sol_com_imagem_da_lua_bloqueia(self):
        audit = visual_audit.audit_scene(
            "O Sol domina o céu do meio-dia e aquece tudo.",
            cand("Full moon night sky"))
        self.assertEqual(audit["status"], "bloqueado")
        self.assertEqual(audit["esperado"], ["sol"])
        self.assertEqual(audit["detectado"], ["lua"])
        self.assertIn("conflito forte", audit["motivo"])
        self.assertIn("Sol", audit["sugestao_troca"])

    def test_casamento_ok_pt_en(self):
        audit = visual_audit.audit_scene(
            "Júpiter é o maior planeta do sistema solar.",
            cand("Jupiter planet NASA Juno", source="NASA"))
        self.assertEqual(audit["status"], "ok")
        self.assertIsNone(audit["sugestao_troca"])
        # buraco negro PT x black hole EN
        audit = visual_audit.audit_scene(
            "No centro existe um buraco negro supermassivo.",
            cand("Black hole event horizon"))
        self.assertEqual(audit["status"], "ok")

    def test_generico_nao_salva_conflito_especifico(self):
        # Saturno é um planeta, mas a narração pede Júpiter.
        audit = visual_audit.audit_scene(
            "Júpiter é o maior planeta do sistema solar.",
            cand("Saturn rings planet"))
        self.assertEqual(audit["status"], "bloqueado")

    def test_sem_evidencia_e_aviso(self):
        # Nome genérico do banco Drive: não confirma nem nega.
        audit = visual_audit.audit_scene(
            "Saturno mostra seus anéis gelados.",
            cand("Cena 07", url="https://drive.example/Cena-07.jpg",
                 source="Drive do Teilon"))
        self.assertEqual(audit["status"], "aviso")
        self.assertEqual(audit["detectado"], [])
        self.assertIn("sem evidência", audit["motivo"])

    def test_sem_candidato_e_aviso_com_sugestao(self):
        audit = visual_audit.audit_scene("A Lua cheia nasce no horizonte.",
                                         None)
        self.assertEqual(audit["status"], "aviso")
        self.assertIn("moon", audit["sugestao_troca"])

    def test_tags_e_descricao_contam_como_evidencia(self):
        audit = visual_audit.audit_scene(
            "Uma baleia azul cruza as águas frias.",
            cand("IMG_2041", tags=["whale", "ocean"],
                 description="blue whale swimming"))
        self.assertEqual(audit["status"], "ok")
        audit = visual_audit.audit_scene(
            "Uma baleia azul cruza as águas frias.",
            cand("shark underwater"))
        self.assertEqual(audit["status"], "bloqueado")

    def test_sugestao_aponta_alternativa_valida(self):
        audit = visual_audit.audit_scene(
            "O Sol domina o céu do meio-dia.",
            cand("Full moon"),
            alternatives=[cand("Sun solar flare")])
        self.assertEqual(audit["status"], "bloqueado")
        self.assertIn("Sun solar flare", audit["sugestao_troca"])

    def test_sinal_fraco_de_cor_nunca_bloqueia_sozinho(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            # Disco pálido/cinza em fundo escuro: cara de Lua.
            img = Image.new("RGB", (200, 200), (10, 10, 20))
            for x in range(60, 140):
                for y in range(60, 140):
                    img.putpixel((x, y), (200, 200, 205))
            path = Path(tmp) / "disco.jpg"
            img.save(path)
            # Metadado diz Sol, cor diz pálido: rebaixa p/ aviso, não bloqueia.
            audit = visual_audit.audit_scene(
                "O Sol domina o céu do meio-dia.",
                cand("Sun", path=str(path)))
            self.assertEqual(audit["status"], "aviso")
            self.assertIsNotNone(audit["sinal_visual_fraco"])
            self.assertIn("sinal fraco", audit["motivo"])
            # Sem metadado, cor sozinha não promove aviso a ok.
            audit = visual_audit.audit_scene(
                "A Lua cheia nasce no horizonte.",
                cand("Cena 03", path=str(path)))
            self.assertEqual(audit["status"], "aviso")

    def test_capabilities_declara_limites(self):
        caps = visual_audit.capabilities()
        self.assertTrue(any("metadados podem mentir" in limit
                            for limit in caps["limits"]))
        self.assertIn("US$0", caps["custo"])


class TestAuditPlanEIntegracao(unittest.TestCase):
    def test_audit_plan_resumo(self):
        plan = {"scenes": [
            {"index": 0, "narration": "O Sol domina o céu.",
             "decision": "banco", "chosen": cand("Sun"), "alternatives": []},
            {"index": 1, "narration": "A Lua aparece à noite.",
             "decision": "banco", "chosen": cand("Sunset sun"),
             "alternatives": []},
            {"index": 2, "narration": "Marte é o planeta vermelho.",
             "decision": "banco", "chosen": cand("Cena 09"),
             "alternatives": []},
        ]}
        report = visual_audit.audit_plan(plan)
        self.assertEqual(report["resumo"],
                         {"ok": 1, "aviso": 1, "bloqueado": 1, "total": 3})
        self.assertEqual(report["bloqueadas"], [1])
        self.assertEqual(len(report["cenas"]), 3)

    def test_plan_visuals_troca_bloqueada_pela_alternativa(self):
        # A Lua pontua mais (casa termos da busca), mas a auditoria
        # bloqueia e o plano troca pela alternativa do Sol.
        moon = cand("Moon sky meio dia", width=1920)
        sun = cand("Sun", width=800)

        def fake_search(media, query, limit=6):
            return {"results": [moon, sun], "errors": []}

        plan = visual_ai.plan_visuals(
            "O Sol domina o céu do meio-dia.",
            search_fn=fake_search, use_drive_bank=False)
        scene = plan["scenes"][0]
        self.assertEqual(scene["decision"], "banco")
        self.assertEqual(scene["chosen"]["title"], "Sun")
        self.assertEqual(scene["auditoria"]["status"], "ok")
        self.assertIn("auditoria_troca", scene)
        self.assertEqual(plan["auditoria_resumo"]["trocas"], [0])
        self.assertEqual(plan["auditoria_resumo"]["bloqueado"], 0)
        # atribuição acompanha a imagem final
        self.assertEqual(plan["attributions"][0]["title"], "Sun")

    def test_plan_visuals_sem_alternativa_mantem_sinalizada(self):
        def fake_search(media, query, limit=6):
            return {"results": [cand("Moon sky meio dia")], "errors": []}

        plan = visual_ai.plan_visuals(
            "O Sol domina o céu do meio-dia.",
            search_fn=fake_search, use_drive_bank=False)
        scene = plan["scenes"][0]
        self.assertEqual(scene["chosen"]["title"], "Moon sky meio dia")
        self.assertEqual(scene["auditoria"]["status"], "bloqueado")
        self.assertEqual(plan["auditoria_resumo"]["bloqueado"], 1)

    def test_plan_visuals_auditoria_pode_desligar(self):
        plan = visual_ai.plan_visuals(
            "O oceano guarda segredos profundos e antigos.",
            search_banks=False, audit=False)
        self.assertIsNone(plan["auditoria_resumo"])
        self.assertNotIn("auditoria", plan["scenes"][0])


if __name__ == "__main__":
    unittest.main()
