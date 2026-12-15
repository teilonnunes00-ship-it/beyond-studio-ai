import os, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock

from backend.app import cinematic, effects


def scene(narration="", **kw):
    return {"title": "", "narration": narration,
            "duration_seconds": 4.0, **kw}


class TestPresets(unittest.TestCase):
    def test_catalogo_por_categoria(self):
        cats = {m["category"] for m in effects.PRESETS.values()}
        self.assertTrue({"grade", "light", "texture", "glitch",
                         "motion"} <= cats)
        for name in ("cinema", "teal_orange", "vintage", "hdr_vivid",
                     "mystery", "horror", "glow", "lens_flare",
                     "light_leak", "film_grain", "dust_scratches",
                     "vignette", "glitch", "rgb_split", "motion_blur",
                     "shake"):
            self.assertIn(name, effects.PRESETS)

    def test_cadeia_todo_preset_e_intensidade(self):
        for name in effects.PRESETS:
            chain = effects.effect_chain(name, 0.6, 1280, 720, 10)
            if name == "none":
                self.assertEqual(chain, "")
            else:
                self.assertTrue(chain, name)
        self.assertEqual(effects.effect_chain("cinema", 0), "")
        self.assertEqual(effects.effect_chain("inexistente", 0.5), "")
        # intensidade maior = parâmetro maior (contraste do cinema)
        fraco = effects.effect_chain("cinema", 0.2)
        forte = effects.effect_chain("cinema", 1.0)
        self.assertNotEqual(fraco, forte)

    def test_nenhum_preset_escurece_demais(self):
        # regra do Teilon: imagem brilhante/legível
        for name in effects.PRESETS:
            chain = effects.effect_chain(name, 1.0)
            self.assertNotIn("brightness=-", chain, name)

    def test_todo_preset_renderiza_no_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                 "testsrc2=s=320x180:r=24:d=0.5", "-c:v", "libx264",
                 str(src)], check=True)
            for name in effects.PRESETS:
                if name == "none":
                    continue
                graph = cinematic.video_filtergraph(
                    320, 180, 0.5, effect=(name, 0.7))
                out = Path(tmp) / f"{name}.mp4"
                r = subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-i", str(src),
                     "-filter_complex", graph, "-map", "[v]",
                     "-c:v", "libx264", "-preset", "ultrafast", str(out)],
                    capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, f"{name}: {r.stderr[-300:]}")


class TestDiretor(unittest.TestCase):
    def test_clima_por_conteudo(self):
        self.assertEqual(effects.detect_mood(
            scene("um sinal misterioso no silencio")), "suspense")
        self.assertEqual(effects.detect_mood(
            scene("explosao, velocidade e colisao")), "acao")
        self.assertEqual(effects.detect_mood(
            scene("o telescopio webb observou a galaxia")), "cientifica")
        self.assertEqual(effects.detect_mood(
            scene("fantasma assombrado no pesadelo")), "terror")

    def test_terror_nunca_animado(self):
        scenes = [scene("terror e fantasma na escuridao")] * 8
        for d in effects.plan_effects(scenes):
            self.assertNotIn(d["preset"], effects.ANIMATED)
            self.assertTrue(d["reason"])

    def test_anti_monotonia_pesados_e_glitch_raro(self):
        scenes = [scene("explosao velocidade batalha")] * 18
        plan = effects.plan_effects(scenes)
        for a, b in zip(plan, plan[1:]):
            if a["preset"] in effects.HEAVY:
                self.assertNotEqual(a["preset"], b["preset"])
        glitches = [d["index"] for d in plan if d["preset"] == "glitch"]
        for a, b in zip(glitches, glitches[1:]):
            self.assertGreaterEqual(b - a, 6)

    def test_explicito_vence_e_none_desliga(self):
        plan = effects.plan_effects([
            scene("galaxia", effect_preset="vintage",
                  effect_intensity=0.8),
            scene("galaxia", effect_preset="none"),
        ])
        self.assertEqual(plan[0]["preset"], "vintage")
        self.assertAlmostEqual(plan[0]["intensity"], 0.8)
        self.assertEqual(plan[1]["preset"], "none")

    def test_env_desliga_e_escala(self):
        with mock.patch.dict(os.environ, {"BEYOND_EFFECTS": "0"}):
            plan = effects.plan_effects([scene("galaxia")])
            self.assertEqual(plan[0]["preset"], "none")
        with mock.patch.dict(os.environ,
                             {"BEYOND_EFFECT_INTENSITY": "0.5"}):
            plan = effects.plan_effects(
                [scene("x", effect_preset="cinema",
                       effect_intensity=0.8)])
            self.assertAlmostEqual(plan[0]["intensity"], 0.4)

    def test_apply_grava_na_cena(self):
        scenes = [scene("um sinal misterioso")]
        effects.apply_effect_director(scenes)
        self.assertEqual(scenes[0]["effect_preset"], "mystery")
        self.assertIn("suspense", scenes[0]["effect_reason"])


class TestTransicoesNovas(unittest.TestCase):
    def test_zoom_blur_e_wipe_no_diretor(self):
        self.assertIn("zoom_blur", cinematic.TRANSITION_KINDS)
        self.assertIn("wipe", cinematic.TRANSITION_KINDS)
        scenes = [scene(f"cena {i}", duration_seconds=4.0)
                  for i in range(12)]
        kinds = [d["kind"] for d in cinematic.plan_transitions(scenes)]
        self.assertTrue(set(kinds) <= set(cinematic.TRANSITION_KINDS))

    def test_wipe_e_zoom_blur_renderizam(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                 "testsrc2=s=320x180:r=24:d=1", "-c:v", "libx264",
                 str(src)], check=True)
            for kind_in, kind_out in (("wipe", "zoom_blur"),
                                      ("zoom_blur", "wipe")):
                graph = cinematic.video_filtergraph(
                    320, 180, 1.0, kind_in, kind_out,
                    effect=("glow", 0.5))
                out = Path(tmp) / f"{kind_in}.mp4"
                r = subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-i", str(src),
                     "-filter_complex", graph, "-map", "[v]",
                     "-c:v", "libx264", "-preset", "ultrafast", str(out)],
                    capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr[-300:])


class TestAdaptadores(unittest.TestCase):
    def test_frei0r_sem_plugin_nao_finge(self):
        status = effects.frei0r_status()
        self.assertIn("GPL", status["license"])
        if status["plugins_installed"] == 0:
            self.assertIsNone(effects.frei0r_chain("glow"))

    def test_capabilities_honesto(self):
        caps = effects.capabilities()
        self.assertIn("cinema", caps["presets"])
        self.assertTrue(any("roadmap" in limit
                            for limit in caps["limits"]))


if __name__ == "__main__":
    unittest.main()
