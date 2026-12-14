"""Item 4 — roteirista mais forte (14 dez 2026).

Estrutura documental com retenção (gancho/promessa/marcos/respiros/
clímax/fechamento+CTA) em PT/EN quando só há ideia; roteiro pronto
preservado sem reescrita (nem pelo LLM); LLM maior via env
(BEYOND_LLM_URL/MODEL, aliases LLM_*) com timeout e fallback honesto
p/ o motor local quando indisponível/inválido. Sem GPU, sem rede:
LLM é sempre mockado aqui.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

tmp = tempfile.mkdtemp(prefix="beyond-roteirista-test-")
os.environ.setdefault("BEYOND_DATA_DIR", tmp)
os.environ.pop("BEYOND_CHARACTERS", None)
for _k in ("LLM_BASE_URL", "BEYOND_LLM_URL", "TTS_COMMAND",
           "MUSIC_COMMAND", "WHISPER_COMMAND"):
    os.environ[_k] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import agents  # noqa: E402

NO_LLM = {"BEYOND_LLM_URL": "", "LLM_BASE_URL": ""}
WITH_LLM = {"BEYOND_LLM_URL": "http://127.0.0.1:11434/v1",
            "BEYOND_LLM_MODEL": "qwen3:32b", "LLM_BASE_URL": ""}


class TestEstruturaDocumental(unittest.TestCase):
    def test_estrutura_completa_pt(self):
        with patch.dict(os.environ, NO_LLM):
            scenes, origin = agents.roteirista(
                "Mistérios do oceano profundo", "", 60, [], "documentario")
        self.assertEqual(origin, "motor_local_estruturas_narrativas")
        self.assertEqual(len(scenes), 10)
        phases = [s["structure_phase"] for s in scenes]
        self.assertEqual(phases[0], "gancho")
        self.assertEqual(phases[1], "promessa")
        self.assertEqual(phases[-2], "climax")
        self.assertEqual(phases[-1], "fechamento_cta")
        self.assertIn("marco", phases)
        self.assertIn("respiro", phases)
        # gancho = pergunta aberta; marcos numerados em escalada
        self.assertIn("?", scenes[0]["narration"])
        milestones = [s["milestone_number"] for s in scenes
                      if s["structure_phase"] == "marco"]
        self.assertEqual(milestones, sorted(milestones))
        self.assertEqual(milestones[0], 1)
        # loop aberto no meio e CTA no fechamento
        middle = " ".join(s["narration"] for s in scenes[2:-2]).lower()
        self.assertTrue(any(k in middle for k in
                            ("ainda não explica", "o que vem depois",
                             "volta no clímax", "ainda falta")))
        closing = scenes[-1]["narration"].lower()
        self.assertTrue(any(k in closing for k in
                            ("comenta", "comentários", "segue", "inscreve")))
        # só narração: nenhum personagem/protagonista
        for s in scenes:
            self.assertIn("no character", s["action"])
            self.assertNotIn("protagonista", s["narration"].lower())

    def test_estrutura_en_com_numero_da_ideia(self):
        with patch.dict(os.environ, NO_LLM):
            scenes, _ = agents.roteirista(
                "What if the Sun disappeared and you had 8 minutes",
                "", 60, [], "documentario")
        self.assertEqual(scenes[0]["language"], "en")
        self.assertEqual(scenes[0]["title"], "Hook")
        self.assertIn("8 minutes", scenes[0]["narration"])
        self.assertIn("?", scenes[0]["narration"])
        closing = scenes[-1]["narration"].lower()
        self.assertIn("subscribe", closing)
        self.assertIn("comments", closing)

    def test_video_curto_gancho_climax_cta(self):
        with patch.dict(os.environ, NO_LLM):
            scenes, _ = agents.roteirista(
                "O centro da galáxia", "", 18, [], "documentario")
        self.assertEqual([s["structure_phase"] for s in scenes],
                         ["gancho", "climax", "fechamento_cta"])

    def test_video_longo_sem_frase_repetida(self):
        with patch.dict(os.environ, NO_LLM):
            scenes, _ = agents.roteirista(
                "A história do universo", "", 300, [], "documentario")
        self.assertEqual(len(scenes), 50)
        narrations = [s["narration"] for s in scenes]
        self.assertGreaterEqual(len(set(narrations)), 45)

    def test_numero_nao_e_inventado(self):
        # sem número na ideia, gancho não ganha estatística fabricada
        with patch.dict(os.environ, NO_LLM):
            scenes, _ = agents.roteirista(
                "Mistérios do oceano profundo", "", 60, [], "documentario")
        self.assertNotRegex(scenes[0]["narration"], r"\d+\s*(%|mil|bilhões)")

    def test_detect_language(self):
        self.assertEqual(agents.detect_language(
            "What if the Earth stopped spinning tomorrow"), "en")
        self.assertEqual(agents.detect_language(
            "E se a Terra parasse de girar amanhã"), "pt")
        self.assertEqual(agents.detect_language("Oceano"), "pt")


class TestRoteiroProntoPreservado(unittest.TestCase):
    SCRIPT = ("O Sol some de repente. A luz demora oito minutos. "
              "A Terra segue em linha reta. O céu escurece para sempre. "
              "E a gente percebe o tamanho do silêncio.")

    def test_texto_preservado_na_ordem(self):
        with patch.dict(os.environ, NO_LLM):
            scenes, origin = agents.roteirista(
                "ideia qualquer", self.SCRIPT, 30, [], "documentario")
        self.assertEqual(origin, "roteiro_do_usuario")
        self.assertEqual([s["narration"] for s in scenes], [
            "O Sol some de repente.", "A luz demora oito minutos.",
            "A Terra segue em linha reta.", "O céu escurece para sempre.",
            "E a gente percebe o tamanho do silêncio."])
        joined = " ".join(s["narration"] for s in scenes)
        for trecho in ("O Sol some", "oito minutos", "linha reta",
                       "céu escurece", "tamanho do silêncio"):
            self.assertIn(trecho, joined)

    def test_llm_nao_reescreve_roteiro_pronto(self):
        with patch.dict(os.environ, WITH_LLM), \
                patch.object(agents, "_llm_scenes",
                             side_effect=AssertionError("LLM chamado")):
            scenes, origin = agents.roteirista(
                "ideia", self.SCRIPT, 30, [], "documentario")
        self.assertEqual(origin, "roteiro_do_usuario")
        self.assertIn("O Sol some", scenes[0]["narration"])

    def test_ideia_multilinha_e_roteiro(self):
        idea = "Primeira cena no oceano.\nSegunda cena na Lua.\nTerceira cena no Sol."
        with patch.dict(os.environ, NO_LLM):
            scenes, origin = agents.roteirista(
                idea, "", 30, [], "documentario")
        self.assertEqual(origin, "roteiro_do_usuario")
        self.assertIn("oceano", scenes[0]["narration"])
        # sem repetição p/ encher cena: 3 linhas = 3 cenas
        self.assertEqual(len(scenes), 3)

    def test_roteiro_curto_tambem_e_preservado(self):
        with patch.dict(os.environ, NO_LLM):
            scenes, origin = agents.roteirista(
                "ideia", "O oceano guarda um segredo.", 30, [],
                "documentario")
        self.assertEqual(origin, "roteiro_do_usuario")
        self.assertEqual(scenes[0]["narration"],
                         "O oceano guarda um segredo.")


class TestLlmFallback(unittest.TestCase):
    def test_llm_indisponivel_cai_pro_local_e_registra(self):
        with patch.dict(os.environ, WITH_LLM), \
                patch.object(agents, "_llm_scenes",
                             side_effect=ConnectionError("pod desligado")):
            scenes, origin = agents.roteirista(
                "Mistérios do oceano profundo", "", 60, [], "documentario")
        self.assertTrue(origin.startswith(
            "motor_local_estruturas_narrativas"))
        self.assertIn("fallback", origin)
        self.assertIn("qwen3:32b", origin)
        self.assertEqual(scenes[0]["structure_phase"], "gancho")
        self.assertEqual(scenes[-1]["structure_phase"], "fechamento_cta")

    def test_llm_invalido_cai_pro_local(self):
        for raw in ([], [{"narration": ""}], "lixo", None,
                    [{"narration": "só uma cena"}]):
            with patch.dict(os.environ, WITH_LLM), \
                    patch.object(agents, "_llm_scenes", return_value=raw):
                scenes, origin = agents.roteirista(
                    "O centro da galáxia", "", 60, [], "documentario")
            self.assertIn("fallback", origin, raw)
            self.assertEqual(len(scenes), 10)

    def test_llm_valido_e_usado_com_origem(self):
        raw = [{"title": f"Cena {i}", "location": "deep ocean",
                "action": "glowing jellyfish, vivid blue ocean",
                "narration": f"Narração da cena {i} sobre o oceano.",
                "dialogue": ""} for i in range(10)]
        with patch.dict(os.environ, WITH_LLM), \
                patch.object(agents, "_llm_scenes", return_value=raw):
            scenes, origin = agents.roteirista(
                "Mistérios do oceano", "", 60, [], "documentario")
        self.assertEqual(origin, "llm:qwen3:32b")
        self.assertEqual(len(scenes), 10)
        self.assertEqual(scenes[0]["structure_phase"], "gancho")
        self.assertEqual(scenes[-1]["structure_phase"], "fechamento_cta")

    def test_llm_config_aliases_e_timeout(self):
        with patch.dict(os.environ, {"BEYOND_LLM_URL": "http://x:8080/v1/",
                                     "BEYOND_LLM_MODEL": "qwen-maior",
                                     "BEYOND_LLM_TIMEOUT": "600",
                                     "LLM_BASE_URL": "http://velho/v1"}):
            cfg = agents.llm_config()
        self.assertEqual(cfg["url"], "http://x:8080/v1")
        self.assertEqual(cfg["model"], "qwen-maior")
        self.assertEqual(cfg["timeout_seconds"], 600)
        self.assertTrue(cfg["configured"])
        self.assertNotIn("key", json.dumps(cfg).lower())
        # alias antigo continua valendo; vazio explícito desliga
        with patch.dict(os.environ, {"LLM_BASE_URL": "http://127.0.0.1:11434/v1",
                                     "LLM_MODEL": "qwen3:8b"}):
            os.environ.pop("BEYOND_LLM_URL", None)
            os.environ.pop("BEYOND_LLM_MODEL", None)
            cfg = agents.llm_config()
        self.assertEqual(cfg["model"], "qwen3:8b")
        with patch.dict(os.environ, NO_LLM):
            self.assertFalse(agents.llm_config()["configured"])

    def test_prompt_do_llm_tem_estrutura_e_idioma(self):
        captured = {}

        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                scenes = [{"title": "Hook", "location": "space",
                           "action": "the Sun vanishing",
                           "narration": "What if the Sun vanished?",
                           "dialogue": ""}] * 10
                return {"choices": [{"message": {"content":
                        json.dumps({"scenes": scenes})}}]}

        class FakeClient:
            def __init__(self, trust_env=True):
                captured["trust_env"] = trust_env

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def post(self, url, json=None, headers=None, timeout=None):
                captured.update(url=url, payload=json, timeout=timeout)
                return FakeResponse()

        with patch.dict(os.environ, {**WITH_LLM,
                                     "BEYOND_LLM_TIMEOUT": "321"}), \
                patch.object(agents.httpx, "Client", FakeClient):
            raw = agents._llm_scenes(
                "What if the Sun disappeared", "", 10, [],
                "documentario", "en")
        self.assertEqual(len(raw), 10)
        self.assertEqual(captured["url"],
                         "http://127.0.0.1:11434/v1/chat/completions")
        self.assertEqual(captured["payload"]["model"], "qwen3:32b")
        self.assertEqual(captured["timeout"], 321)
        prompt = captured["payload"]["messages"][0]["content"]
        for trecho in ("gancho", "promessa", "loop", "clímax", "CTA",
                       "English", "NUNCA invente"):
            self.assertIn(trecho, prompt)


if __name__ == "__main__":
    unittest.main()
