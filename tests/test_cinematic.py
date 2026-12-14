import os, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock

from backend.app import cinematic, orchestra, subtitles


def scene(title, narration="", dur=4.0, **kw):
    return {"title": title, "narration": narration,
            "duration_seconds": dur, **kw}


class TestKenBurns(unittest.TestCase):
    def test_nenhuma_imagem_parada(self):
        moves = {cinematic.movement_for_scene(scene("x"), i)
                 for i in range(8)}
        self.assertTrue(moves <= set(cinematic.MOVEMENTS))
        self.assertGreaterEqual(len(moves), 4)  # zoom in/out + pans

    def test_movimento_explicito_e_camera(self):
        self.assertEqual(cinematic.movement_for_scene(
            scene("x", movement="pan left")), "pan_left")
        self.assertEqual(cinematic.movement_for_scene(
            scene("x", camera="zoom out lento")), "zoom_out")

    def test_filtro_zoompan_discreto(self):
        f = cinematic.ken_burns_filter(1280, 720, 4, "zoom_in")
        self.assertIn("zoompan", f)
        self.assertIn("1.0+0.12", f)  # zoom lento, discreto
        pan = cinematic.ken_burns_filter(1280, 720, 4, "pan_right")
        self.assertIn("iw*0.045", pan)


class TestTransitions(unittest.TestCase):
    def test_push_through_e_a_principal(self):
        a, b = scene("Terra"), scene("Lua")
        self.assertEqual(cinematic.transition_between(a, b),
                         "push_through")

    def test_flash_branco_so_na_supernova(self):
        a = scene("Estrela")
        self.assertEqual(cinematic.transition_between(
            a, scene("A supernova explode")), "flash_white")
        self.assertNotEqual(cinematic.transition_between(
            a, scene("Nebulosa colorida")), "flash_white")

    def test_fade_preto_entre_capitulos(self):
        a = scene("Terra", sequence_name="Capítulo 1")
        b = scene("Galáxia", sequence_name="Capítulo 2")
        self.assertEqual(cinematic.transition_between(a, b), "fade_black")

    def test_dissolucao_em_cena_calma(self):
        a = scene("Terra")
        b = scene("Pale blue dot", "um ponto azul pálido, silêncio")
        self.assertEqual(cinematic.transition_between(a, b), "dissolve")

    def test_desligar_transicoes(self):
        self.assertEqual(cinematic.transition_between(
            scene("a"), scene("b"), {"transitions": False}), "none")
        with mock.patch.dict(os.environ, {"BEYOND_CINEMATIC": "0"}):
            self.assertFalse(cinematic.normalize_options()["whoosh"])


class TestCounter(unittest.TestCase):
    def test_formato_marcos(self):
        self.assertEqual(cinematic.format_light_time(1.3), "1.3 seconds")
        self.assertEqual(cinematic.format_light_time(500), "8 min 20 s")
        self.assertEqual(
            cinematic.format_light_time(26000 * 365.25 * 86400),
            "26,000 years")

    def test_detecta_marcos_crescentes(self):
        scenes = [scene("Lua", "a luz da Lua leva 1,3 segundos"),
                  scene("Sol", "o Sol está a 8 minutos-luz"),
                  scene("Centro", "o centro da galáxia, 26 mil anos-luz")]
        marks = cinematic.detect_milestones(scenes)
        self.assertEqual([m["display"] for m in marks],
                         ["1.3 seconds", "8 min 20 s", "26,000 years"])
        self.assertEqual([m["at_seconds"] for m in marks], [0.0, 4.0, 8.0])

    def test_marco_explicito_configuravel(self):
        scenes = [scene("X", light_travel_seconds=42,
                        milestone_label="Marco")]
        marks = cinematic.detect_milestones(scenes)
        self.assertEqual(marks[0]["display"], "42 seconds")

    def test_contador_nao_cobre_legenda(self):
        scenes = [scene("Lua", "Lua", dur=3),
                  scene("Sol", "Sol", dur=3)]
        events, styles = cinematic.overlay_events(scenes)
        counter = [e for e in events if e[2].startswith("Contador")]
        self.assertTrue(counter)
        self.assertTrue(all("\\pos(48," in e[3] for e in counter))
        # sobe: valores intermediários animados entre marcos
        values = [e[3] for e in counter if e[2] == "ContadorValor"]
        self.assertGreater(len(values), 4)


class TestHighlights(unittest.TestCase):
    def test_numeros_fortes(self):
        s = scene("Vênus", "A superfície chega a 465 °C, quente o "
                           "bastante para derreter chumbo.")
        self.assertIn("465 °C", cinematic.extract_highlights(s))
        s2 = scene("Vazio", "Há cerca de 1 átomo por metro cúbico aqui.")
        self.assertTrue(any("átomo" in h
                            for h in cinematic.extract_highlights(s2)))
        s3 = scene("Longe", "São 16 bilhões de anos-luz de distância.")
        self.assertTrue(cinematic.extract_highlights(s3))

    def test_numero_fraco_nao_vira_destaque(self):
        s = scene("x", "Ele tinha 3 gatos e 2 cachorros.")
        self.assertEqual(cinematic.extract_highlights(s), [])

    def test_destaque_sincronizado_a_voz(self):
        scenes = [scene("Vênus", "Chega a 465 graus aqui", dur=4)]
        synced = {0: [{"word": "Chega", "start": 0.1, "end": 0.4},
                      {"word": "465", "start": 1.7, "end": 2.1}]}
        events, _ = cinematic.overlay_events(
            scenes, {"counter": False}, synced_timings=synced)
        destaque = [e for e in events if e[2] == "DestaqueNumero"]
        self.assertTrue(destaque)
        self.assertAlmostEqual(destaque[0][0], 1.7, places=2)


class TestGradeAndSound(unittest.TestCase):
    def test_grade_unica_com_grao_e_vinheta_sem_glow(self):
        g = cinematic.grade_filter()
        self.assertIn("eq=saturation", g)
        self.assertIn("noise=alls=", g)
        self.assertIn("vignette", g)
        self.assertNotIn("glow", g)
        self.assertEqual(cinematic.grade_filter({"grade": False}), "")

    def test_whoosh_sintetizado_nas_transicoes(self):
        import numpy as np
        base = np.zeros((44100 * 4, 2), dtype=np.float32)
        out = cinematic.add_whooshes(base, [2.0])
        self.assertGreater(float(abs(out).max()), 0.01)
        self.assertEqual(float(abs(out[:44100]).max()), 0.0)

    def test_ambiente_sem_batida(self):
        _, meta = orchestra.compose_melody("misterioso", 6, ambient=True)
        self.assertTrue(meta["ambient_no_beat"])
        self.assertIn("Ambiente", meta["title"])

    def test_pale_blue_dot_musica_quase_some(self):
        import numpy as np
        scenes = [scene("Terra", dur=3),
                  scene("Pale blue dot", "ponto azul", dur=3)]
        self.assertEqual(cinematic.pale_blue_windows(scenes), [(3.0, 6.0)])
        with tempfile.TemporaryDirectory() as tmp:
            voice = Path(tmp) / "voice.wav"
            from backend.app.voice_humanize import write_wav, read_wav
            write_wav(voice, np.zeros((44100 * 6, 2), dtype=np.float32),
                      44100)
            music = np.ones((44100 * 6, 2), dtype=np.float32) * 0.2
            out = Path(tmp) / "mix.wav"
            orchestra.mix_with_ducking(
                voice, music, out, duration=6,
                quiet_windows=[(3.0, 6.0)], quiet_db=-24.0)
            mixed, _ = read_wav(out)
            antes = float(abs(mixed[44100:2 * 44100]).mean())
            durante = float(abs(mixed[int(4.3 * 44100):int(4.7 * 44100)]).mean())
            self.assertLess(durante, antes * 0.35)


class TestRender(unittest.TestCase):
    def test_render_imagem_push_through_e_grade(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / "img.jpg"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                            "-i", "testsrc2=size=1280x720:duration=1",
                            "-frames:v", "1", str(img)], check=True)
            out = Path(tmp) / "clip.mp4"
            cinematic.render_image_clip(
                img, out, 2.0, aspect="16:9", movement="zoom_in",
                kind_in="push_through", kind_out="push_through",
                apply_grade=True)
            probe = subprocess.run(
                ["ffprobe", "-v", "quiet", "-show_entries",
                 "format=duration", "-of", "csv=p=0", str(out)],
                capture_output=True, text=True)
            self.assertAlmostEqual(float(probe.stdout.strip()), 2.0,
                                   delta=0.3)

    def test_ass_com_overlay(self):
        scenes = [scene("Lua", "A Lua leva 1,3 segundos de luz", dur=3),
                  scene("Sol", "O Sol, 8 minutos e 465 °C na superfície",
                        dur=3)]
        events, _ = cinematic.overlay_events(scenes)
        ass = subtitles.build_ass(
            scenes, subtitles.default_style(), aspect="16:9",
            overlay_events=events,
            overlay_style_lines=cinematic.overlay_style_lines(1280))
        self.assertIn("Light travel time from Earth", ass)
        self.assertIn("Style: Contador", ass)
        self.assertIn("465", ass)


if __name__ == "__main__":
    unittest.main()
