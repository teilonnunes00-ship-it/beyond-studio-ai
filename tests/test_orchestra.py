import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from backend.app import orchestra, voice_humanize

TERROR = ("Na casa assombrada, o fantasma sussurra no escuro. "
          "O medo cresce a cada passo e um grito corta a noite.")
EPICO = ("O universo é imenso: bilhões de estrelas, galáxias e planetas "
         "em órbita eterna. A Terra é só um ponto azul no cosmos.")
CALMO = "O oceano calmo, o recife de coral e os peixes nadando na natureza."


def fake_bank(results):
    return lambda q: {"results": results, "errors": []}


HAPPY_TRACK = {"title": "Happy Upbeat Sunny Day", "url": "https://x/h.mp3",
               "creator": "Alguém", "license": "CC BY 4.0",
               "source": "Openverse/freesound", "page": "https://x/h"}
DARK_TRACK = {"title": "Dark Horror Ambient Drone", "url": "https://x/d.mp3",
              "creator": "Outra Pessoa", "license": "CC BY 4.0",
              "source": "Openverse/freesound", "page": "https://x/d"}
NC_TRACK = {"title": "Dark Horror Drone", "url": "https://x/n.mp3",
            "creator": "Terceiro", "license": "CC BY-NC 4.0",
            "source": "Openverse/freesound", "page": "https://x/n"}


class TestMoodClassification(unittest.TestCase):
    def test_terror_nao_vira_alegre(self):
        a = orchestra.classify_mood(TERROR)
        self.assertEqual(a["mood"], "terror_suspense")
        self.assertIn("alegre", a["incompatible_blocked"])

    def test_epico_espacial_e_calmo(self):
        self.assertEqual(orchestra.classify_mood(EPICO)["mood"], "epico_espacial")
        self.assertEqual(orchestra.classify_mood(CALMO)["mood"], "calmo_natureza")

    def test_cena_alegre_dentro_de_terror_e_bloqueada(self):
        scenes = [{"narration": TERROR},
                  {"narration": "De repente uma festa feliz, alegria e "
                                "diversão, risada e celebração!"}]
        a = orchestra.classify_mood(TERROR, scenes)
        self.assertTrue(all(e["mood"] != "alegre" for e in a["arc"]))

    def test_arco_tem_fases_e_intensidade(self):
        scenes = [{"narration": EPICO} for _ in range(5)]
        arc = orchestra.classify_mood(EPICO, scenes)["arc"]
        self.assertEqual([e["phase"] for e in arc],
                         ["inicio", "meio", "meio", "climax", "fim"])
        self.assertGreater(arc[3]["intensity"], arc[0]["intensity"])

    def test_sem_sinal_vira_documentario(self):
        self.assertEqual(orchestra.classify_mood("O relatório foi entregue "
                                                 "na terça-feira.")["mood"],
                         "documentario_neutro")


class TestBankChoice(unittest.TestCase):
    def test_faixa_alegre_rejeitada_no_terror(self):
        score, why = orchestra.score_bank_track(HAPPY_TRACK, "terror_suspense")
        self.assertEqual(score, 0.0)
        self.assertIn("incompativel", why)

    def test_faixa_do_clima_escolhida_com_origem(self):
        plan = orchestra.plan_orchestra(
            TERROR, search_fn=fake_bank([HAPPY_TRACK, DARK_TRACK]))
        self.assertEqual(plan["track"]["decision"], "banco_livre")
        self.assertEqual(plan["track"]["title"], DARK_TRACK["title"])
        self.assertIn("CC BY", plan["attribution"])

    def test_licenca_nc_e_sem_faixa_compoe(self):
        plan = orchestra.plan_orchestra(TERROR, search_fn=fake_bank([NC_TRACK]))
        self.assertEqual(plan["track"]["decision"], "composicao_propria")
        self.assertIn("livre de direitos", plan["track"]["license"])

    def test_banco_fora_do_ar_nao_derruba_plano(self):
        def boom(q):
            raise RuntimeError("rede fora")
        plan = orchestra.plan_orchestra(EPICO, search_fn=boom)
        self.assertEqual(plan["track"]["decision"], "composicao_propria")


class TestComposition(unittest.TestCase):
    def test_compoe_audio_valido_por_clima(self):
        with tempfile.TemporaryDirectory() as tmp:
            for mood in ("terror_suspense", "epico_espacial", "calmo_natureza"):
                out = Path(tmp) / f"{mood}.wav"
                path, meta = orchestra.compose_melody(mood, 6, out_path=out)
                data, sr = voice_humanize.read_wav(path)
                self.assertEqual(sr, 44100)
                self.assertAlmostEqual(len(data) / sr, 6, delta=0.2)
                self.assertGreater(float(np.sqrt(np.mean(data ** 2))), 0.01)
                self.assertLessEqual(float(np.max(np.abs(data))), 0.96)
                self.assertEqual(meta["source"], "composicao_propria")

    def test_terror_mais_grave_e_lento_que_epico(self):
        # energia espectral média menor no terror (registro grave/lento)
        def centroid(mood):
            _, meta = orchestra.compose_melody(mood, 8, seed=3)
            x = meta["samples"][:, 0]
            mag = np.abs(np.fft.rfft(x))
            freqs = np.fft.rfftfreq(len(x), 1 / 44100)
            return float((freqs * mag).sum() / mag.sum())
        self.assertLess(centroid("terror_suspense"), centroid("epico_espacial"))


class TestDucking(unittest.TestCase):
    def test_trilha_abaixa_sob_a_voz(self):
        sr = 44100
        voice = np.zeros((sr * 4, 2), dtype=np.float32)
        t = np.arange(sr * 2) / sr
        voice[sr:sr * 3] = (0.5 * np.sin(2 * np.pi * 220 * t)).reshape(-1, 1)
        gain = orchestra.ducking_gain(voice)
        self.assertLess(float(np.mean(gain[sr * 2:sr * 3])),
                        float(np.mean(gain[:sr // 2])) * 0.6)

    def test_mix_gera_arquivo_na_duracao(self):
        with tempfile.TemporaryDirectory() as tmp:
            voice_path = Path(tmp) / "voz.wav"
            sr = 24000  # voz Kokoro vem a 24 kHz: mix reamostra
            t = np.arange(sr * 3) / sr
            voice_humanize.write_wav(
                voice_path, (0.4 * np.sin(2 * np.pi * 180 * t)).astype(np.float32), sr)
            _, meta = orchestra.compose_melody("epico_espacial", 5)
            out = Path(tmp) / "mix.wav"
            orchestra.mix_with_ducking(voice_path, meta["samples"], out,
                                       duration=5)
            data, out_sr = voice_humanize.read_wav(out)
            self.assertEqual(out_sr, 44100)
            self.assertAlmostEqual(len(data) / out_sr, 5, delta=0.1)


class TestVoiceHumanize(unittest.TestCase):
    def _voice(self, sr=24000, seconds=4):
        t = np.arange(sr * seconds) / sr
        # "voz" sintética com harmônicos e pausas entre frases
        y = (0.35 * np.sin(2 * np.pi * 140 * t)
             + 0.15 * np.sin(2 * np.pi * 280 * t)
             + 0.08 * np.sin(2 * np.pi * 700 * t)).astype(np.float32)
        y[sr * 2:sr * 2 + sr // 4] = 0
        return y, sr

    def test_humaniza_sem_quebrar_duracao_nem_formato(self):
        y, sr = self._voice()
        out = voice_humanize.humanize_samples(
            y, sr, amount=0.10,
            text="O universo é imenso. E nós somos parte dele, afinal.")
        self.assertAlmostEqual(len(out) / sr, len(y) / sr, delta=0.6)
        self.assertLessEqual(float(np.max(np.abs(out))), 0.99)
        self.assertFalse(np.allclose(out[:len(y)], y))  # alterou de verdade

    def test_amount_zero_devolve_original(self):
        y, sr = self._voice()
        out = voice_humanize.humanize_samples(y, sr, amount=0.0, text="Oi.")
        self.assertTrue(np.array_equal(out, y))

    def test_arquivo_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            y, sr = self._voice()
            path = Path(tmp) / "voz.wav"
            voice_humanize.write_wav(path, y, sr)
            voice_humanize.humanize_file(path, amount=0.10,
                                         text="Primeira frase. Segunda frase!")
            data, out_sr = voice_humanize.read_wav(path)
            self.assertEqual(out_sr, sr)
            self.assertGreater(len(data), 0)


class TestEndpoint(unittest.TestCase):
    def test_plan_exige_login(self):
        from fastapi.testclient import TestClient
        from backend.app.main import app
        client = TestClient(app, raise_server_exceptions=False)
        r = client.post("/api/orchestra/plan", json={"script": TERROR})
        self.assertIn(r.status_code, (401, 403))


if __name__ == "__main__":
    unittest.main()


class TestCorrecaoTeilon1408(unittest.TestCase):
    """14 dez 2026: voz original padrão, sem personagem, só música melhor."""

    def test_voz_original_e_padrao(self):
        import os
        from backend.app import config
        if not os.getenv("BEYOND_VOICE_HUMANIZE"):
            self.assertEqual(config.VOICE_HUMANIZE, 0.0)
        plan = orchestra.plan_orchestra(EPICO, search_banks=False)
        self.assertEqual(plan["voice_humanize"]["amount"], 0.0)

    def test_documentario_sem_personagem(self):
        from backend.app import agents
        self.assertTrue(agents.narration_only(
            "documentario", "O mistério dos oceanos", ""))
        # 14 dez 2026: nem pedido explícito reativa personagem sem a
        # flag legada — Fogo no Peito é projeto externo ao estúdio.
        self.assertTrue(agents.narration_only(
            "serie", "Fogo no Peito: Caio e Brasa", ""))
        scenes, _ = agents.roteirista(
            "Mistérios do oceano profundo", "", 30, [], "documentario")
        scenes = agents.diretor(scenes, 30)
        scenes = agents.continuidade(scenes, [])
        scenes = agents.produtor_visual(
            scenes, [], agents.diretor_de_arte("documentario", "16:9"))
        for s in scenes:
            self.assertEqual(s["character_names"], [])
            self.assertIn("no character", s["prompt"])
            self.assertNotIn("Protagonista", s["prompt"] + s["narration"])

    def test_musica_melhorada_metadados_e_loudness(self):
        _, meta = orchestra.compose_melody(
            "epico_espacial", 12, ambient=True,
            speech_windows=[(0.0, 8.0)])
        q = meta["quality"]
        self.assertTrue(q["layered_pads_detune"])
        self.assertTrue(q["animated_lowpass"])
        self.assertTrue(q["chord_extensions_inversions"])
        self.assertTrue(q["progression_variation"])
        self.assertTrue(q["room_reverb"])
        self.assertTrue(q["melody_generator"])
        self.assertAlmostEqual(q["loudness_rms_dbfs"], -18.0, delta=1.5)
        self.assertLessEqual(float(np.max(np.abs(meta["samples"]))), 0.96)

    def test_gerador_de_melodia_toca_sob_a_fala_e_desliga(self):
        # 15 dez 2026: melodia presente também sob a fala (suave),
        # não mais só nas pausas; desligar volta à cama de pads.
        _, meta = orchestra.compose_melody(
            "misterioso", 30, ambient=True, speech_windows=[(0.0, 30.0)])
        self.assertGreater(meta["quality"]["melody_notes"], 5)
        _, meta = orchestra.compose_melody(
            "misterioso", 30, ambient=True, melody=False)
        self.assertEqual(meta["quality"]["melody_notes"], 0)
        self.assertEqual(meta["quality"]["arpeggio_notes"], 0)

    def test_mix_audivel_e_loudness_alvo(self):
        # música sob a fala ~8 dB abaixo da voz (antes ~17: sumia)
        sr = 44100
        voice = np.zeros((sr * 6, 2), dtype=np.float32)
        t = np.arange(sr * 4) / sr
        voice[sr:sr * 5] = (0.35 * np.sin(2 * np.pi * 160 * t)
                            + 0.15 * np.sin(2 * np.pi * 320 * t)).reshape(-1, 1)
        _, meta = orchestra.compose_melody("misterioso", 6, ambient=True)
        with tempfile.TemporaryDirectory() as tmp:
            vp = Path(tmp) / "voz.wav"
            voice_humanize.write_wav(vp, voice, sr)
            out = Path(tmp) / "mix.wav"
            orchestra.mix_with_ducking(vp, meta["samples"], out, duration=6)
            mix, _ = voice_humanize.read_wav(out)
        lufs = orchestra.measure_lufs(mix)
        self.assertAlmostEqual(lufs, -15.0, delta=1.5)
        # ganho sob fala vs pausa: duck de só ~6 dB
        gain = orchestra.ducking_gain(voice)
        ratio_db = 20 * np.log10(np.mean(gain[sr * 2:sr * 4])
                                 / np.mean(gain[:sr // 2]))
        self.assertGreater(ratio_db, -8.0)
        self.assertLess(ratio_db, -4.0)

    def test_controles_sem_ui(self):
        c = orchestra.music_controls({"music_melody": False,
                                      "music_volume_db": 3,
                                      "music_intensity": 0.4})
        self.assertFalse(c["melody"])
        self.assertEqual(c["volume_db"], 3.0)
        self.assertEqual(c["intensity"], 0.4)

    def test_ducking_suave_sem_degrau(self):
        sr = 44100
        voice = np.zeros((sr * 4, 2), dtype=np.float32)
        t = np.arange(sr * 2) / sr
        voice[sr:sr * 3] = (0.5 * np.sin(2 * np.pi * 220 * t)).reshape(-1, 1)
        gain = orchestra.ducking_gain(voice)
        self.assertLess(float(np.max(np.abs(np.diff(gain)))), 0.002)
        # lookahead: já abaixou um pouco antes da fala começar
        self.assertLess(float(gain[sr - int(sr * 0.05)]),
                        float(gain[sr // 2]))

    def test_whoosh_discreto(self):
        from backend.app import cinematic
        w = cinematic.synth_whoosh()
        self.assertLessEqual(float(np.max(np.abs(w))),
                             10 ** (-23 / 20.0))
        self.assertEqual(cinematic.DEFAULT_OPTIONS["whoosh_gain_db"], -24.0)
