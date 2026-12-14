"""Item 9 — música ACE-Step opt-in (14 dez 2026).

Adapter p/ ACE-Step servido no Pod GPU: detecta env, monta prompt
por clima (instrumental; documentário/ambiente sem batida), chama
endpoint/comando com timeout, valida a saída e devolve None em
qualquer falha p/ a orquestra procedural assumir. Padrão continua
orchestra. Nenhum modelo é baixado e nenhuma GPU é ligada: o
"ACE-Step" daqui é um script fake que gera um WAV.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

tmp = tempfile.mkdtemp(prefix="beyond-ace-test-")
os.environ.setdefault("BEYOND_DATA_DIR", tmp)
for _k in ("BEYOND_ACE_STEP_URL", "BEYOND_ACE_STEP_CMD",
           "BEYOND_MUSIC_ENGINE"):
    os.environ.pop(_k, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import ace_step, orchestra, voice_humanize  # noqa: E402

NO_ACE = {"BEYOND_ACE_STEP_URL": "", "BEYOND_ACE_STEP_CMD": "",
          "BEYOND_MUSIC_ENGINE": ""}

FAKE_SCRIPT = '''
import json, math, os, struct, sys, wave
prompt_file, out_file, duration = sys.argv[1], sys.argv[2], float(sys.argv[3])
payload = json.load(open(prompt_file))
# ecoa o payload p/ o teste conferir o prompt que chegou
echo = os.environ.get("ACE_FAKE_ECHO")
if echo:
    open(echo, "w").write(json.dumps(payload))
sr = 44100
frames = b"".join(
    struct.pack("<hh", int(0.3 * 32767 * math.sin(2 * math.pi * 220 * i / sr)),
                int(0.3 * 32767 * math.sin(2 * math.pi * 220 * i / sr)))
    for i in range(int(duration * sr)))
with wave.open(out_file, "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
    w.writeframes(frames)
'''

SILENCE_SCRIPT = '''
import sys, wave
with wave.open(sys.argv[2], "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
    w.writeframes(b"\\x00\\x00\\x00\\x00" * 44100 * 3)
'''


def fake_cmd(script_text, cache_dir):
    script = Path(cache_dir) / "fake_ace.py"
    script.write_text(script_text, encoding="utf-8")
    return (f"{sys.executable} {script} {{prompt_file}} {{out_file}} "
            "{duration}")


class TestCapabilitiesHonestas(unittest.TestCase):
    def test_sem_env_nao_configurado_e_sem_fingir(self):
        with patch.dict(os.environ, NO_ACE):
            caps = ace_step.capabilities()
            self.assertFalse(caps["configured"])
            self.assertIsNone(caps["configured_via"])
            self.assertFalse(caps["installed_locally"])
            self.assertIn("Pod GPU", caps["runs_on"])
            self.assertIn("verificar", caps["license"])
            self.assertIn("procedural", caps["fallback"])
            self.assertFalse(ace_step.is_configured())

    def test_com_env_configurado_via_url_ou_cmd(self):
        with patch.dict(os.environ, {**NO_ACE,
                                     "BEYOND_ACE_STEP_URL": "http://pod:8000"}):
            caps = ace_step.capabilities()
            self.assertTrue(caps["configured"])
            self.assertEqual(caps["configured_via"], "url")
            self.assertIsNone(caps["reachable"])  # sem probe, sem chute
        with patch.dict(os.environ, {**NO_ACE,
                                     "BEYOND_ACE_STEP_CMD": "ace {out_file}"}):
            self.assertEqual(ace_step.capabilities()["configured_via"], "cmd")


class TestPromptPorClima(unittest.TestCase):
    def test_documentario_ambiente_sem_batida_instrumental(self):
        p = ace_step.build_prompt("documentario_neutro", 30, ambient=True)
        self.assertIn("instrumental", p["prompt"])
        self.assertIn("no vocals", p["prompt"])
        self.assertIn("no beat", p["prompt"])
        self.assertIn("no drums", p["prompt"])
        self.assertIn("drums", p["negative_prompt"])
        self.assertTrue(p["ambient_no_beat"])
        self.assertEqual(p["lyrics"], "")
        self.assertEqual(p["duration_seconds"], 30)

    def test_clima_muda_o_prompt(self):
        terror = ace_step.build_prompt("terror_suspense", 20)
        epico = ace_step.build_prompt("epico_espacial", 20, ambient=True)
        calmo = ace_step.build_prompt("calmo_natureza", 20)
        self.assertIn("horror", terror["prompt"])
        self.assertIn("orchestral", epico["prompt"])
        self.assertIn("no beat", epico["prompt"])  # ambiente manda
        self.assertIn("calm", calmo["prompt"])
        self.assertNotEqual(terror["prompt"], epico["prompt"])

    def test_clima_desconhecido_e_legado(self):
        self.assertEqual(ace_step.build_prompt("xyz", 10)["mood"],
                         "documentario_neutro")
        self.assertEqual(ace_step.build_prompt("tenso", 10)["mood"],
                         "misterioso")


class TestGenerateFallback(unittest.TestCase):
    def test_indisponivel_retorna_none(self):
        with tempfile.TemporaryDirectory() as td, \
                patch.dict(os.environ, NO_ACE):
            out = Path(td) / "cama.wav"
            self.assertIsNone(ace_step.generate(
                "epico_espacial", 6, out, ambient=True))
            path, meta = ace_step.generate_track(
                "epico_espacial", 6, out, ambient=True)
            self.assertIsNone(path)
            self.assertIn("não configurado", meta["error"])
            self.assertFalse(out.exists())

    def test_comando_fake_gera_wav_valido(self):
        with tempfile.TemporaryDirectory() as td:
            env = {**NO_ACE,
                   "BEYOND_ACE_STEP_CMD": fake_cmd(FAKE_SCRIPT, td),
                   "BEYOND_ACE_STEP_CACHE_DIR": str(Path(td) / "cache")}
            out = Path(td) / "cama.wav"
            with patch.dict(os.environ, env):
                path, meta = ace_step.generate_track(
                    "epico_espacial", 4, out, intensity=0.8,
                    ambient=True, seed=7)
            self.assertEqual(path, out)
            self.assertEqual(meta["source"], "ace_step")
            self.assertIn("verificar", meta["license"])
            data, sr = voice_humanize.read_wav(out)
            self.assertEqual(sr, 44100)
            self.assertAlmostEqual(len(data) / sr, 4, delta=0.2)
            self.assertGreater(float(np.sqrt(np.mean(data ** 2))), 0.01)
            # segunda chamada: cache, sem regerar no "Pod"
            with patch.dict(os.environ, {**env,
                                         "BEYOND_ACE_STEP_CMD": "false"}):
                # config mudou -> cache não reaproveita; volta a falhar
                path2, meta2 = ace_step.generate_track(
                    "epico_espacial", 4, Path(td) / "cama2.wav",
                    intensity=0.8, ambient=True, seed=7)
            self.assertIsNone(path2)
            self.assertIn("error", meta2)

    def test_comando_que_falha_ou_silencio_retorna_none(self):
        with tempfile.TemporaryDirectory() as td:
            for cmd in ("false", fake_cmd(SILENCE_SCRIPT, td),
                        "comando-que-nao-existe-xyz {out_file}"):
                env = {**NO_ACE, "BEYOND_ACE_STEP_CMD": cmd,
                       "BEYOND_ACE_STEP_CACHE_DIR": str(Path(td) / "c2")}
                with patch.dict(os.environ, env):
                    self.assertIsNone(ace_step.generate(
                        "misterioso", 4, Path(td) / "x.wav",
                        ambient=True), cmd)

    def test_prompt_chega_no_comando(self):
        with tempfile.TemporaryDirectory() as td:
            echo = Path(td) / "payload.json"
            env = {**NO_ACE,
                   "BEYOND_ACE_STEP_CMD": fake_cmd(FAKE_SCRIPT, td),
                   "BEYOND_ACE_STEP_CACHE_DIR": str(Path(td) / "cache"),
                   "ACE_FAKE_ECHO": str(echo)}
            out = Path(td) / "cama.wav"
            with patch.dict(os.environ, env):
                ace_step.generate("documentario_neutro", 3, out,
                                  ambient=True)
            payload = json.loads(echo.read_text(encoding="utf-8"))
            self.assertEqual(payload["mood"], "documentario_neutro")
            self.assertTrue(payload["instrumental"])
            self.assertEqual(payload["lyrics"], "")
            self.assertIn("no beat", payload["prompt"])
            self.assertEqual(payload["duration_seconds"], 3)
            self.assertTrue(out.exists())


class TestIntegracaoOrquestra(unittest.TestCase):
    SCENE = {"title": "Oceano", "narration": "O universo e as estrelas "
             "em órbita eterna no cosmos.", "music_mood": "epico_espacial",
             "music_intensity": 0.7}

    def test_padrao_e_orchestra(self):
        with patch.dict(os.environ, NO_ACE):
            self.assertEqual(orchestra.music_engine(), "orchestra")
        with patch.dict(os.environ, {"BEYOND_MUSIC_ENGINE": "ace-step"}):
            self.assertEqual(orchestra.music_engine(), "ace-step")
        with patch.dict(os.environ, {"BEYOND_MUSIC_ENGINE": "outro"}):
            self.assertEqual(orchestra.music_engine(), "orchestra")

    def test_ace_selecionado_mas_indisponivel_cai_pro_procedural(self):
        with tempfile.TemporaryDirectory() as td, \
                patch.dict(os.environ, {**NO_ACE,
                                        "BEYOND_MUSIC_ENGINE": "ace-step"}):
            out = Path(td) / "cena.wav"
            path, meta = orchestra.render_scene_audio(
                dict(self.SCENE), 4, out, ambient=True)
            self.assertTrue(path.exists())
            self.assertEqual(meta["source"], "composicao_propria")
            self.assertIn("ace_step_fallback", meta)
            self.assertIn("não configurado", meta["ace_step_fallback"])

    def test_ace_opt_in_com_comando_fake(self):
        with tempfile.TemporaryDirectory() as td:
            env = {**NO_ACE, "BEYOND_MUSIC_ENGINE": "ace-step",
                   "BEYOND_ACE_STEP_CMD": fake_cmd(FAKE_SCRIPT, td),
                   "BEYOND_ACE_STEP_CACHE_DIR": str(Path(td) / "cache")}
            out = Path(td) / "cena.wav"
            with patch.dict(os.environ, env):
                path, meta = orchestra.render_scene_audio(
                    dict(self.SCENE), 4, out, ambient=True)
            self.assertTrue(path.exists())
            self.assertEqual(meta["source"], "ace_step")
            self.assertIn("no beat", meta["prompt"])
            data, sr = voice_humanize.read_wav(path)
            self.assertAlmostEqual(len(data) / sr, 4, delta=0.2)

    def test_plano_reflete_motor_sem_mudar_padrao(self):
        with patch.dict(os.environ, NO_ACE):
            plan = orchestra.plan_orchestra("O universo e as estrelas",
                                            search_banks=False)
        self.assertEqual(plan["music_engine"], "orchestra")
        self.assertEqual(plan["track"]["decision"], "composicao_propria")
        self.assertFalse(plan["ace_step"]["configured"])
        with patch.dict(os.environ, {**NO_ACE,
                                     "BEYOND_MUSIC_ENGINE": "ace-step",
                                     "BEYOND_ACE_STEP_URL": "http://pod:8000"}):
            plan = orchestra.plan_orchestra("O universo e as estrelas",
                                            search_banks=False)
        self.assertEqual(plan["track"]["decision"], "ace_step")
        self.assertIn("verificar", plan["track"]["license"])
        with patch.dict(os.environ, {**NO_ACE,
                                     "BEYOND_MUSIC_ENGINE": "ace-step"}):
            plan = orchestra.plan_orchestra("O universo e as estrelas",
                                            search_banks=False)
        self.assertEqual(plan["track"]["decision"], "composicao_propria")
        self.assertIn("ace_step_fallback", plan["track"])


if __name__ == "__main__":
    unittest.main()
