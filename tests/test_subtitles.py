"""Legendas animadas + textos na tela: presets, ASS, timings, persistência."""
import os, tempfile, unittest
from pathlib import Path

os.environ.setdefault("BEYOND_DATA_DIR", tempfile.mkdtemp(prefix="beyond-test-"))
os.environ.setdefault("TTS_COMMAND", "")
os.environ.setdefault("MUSIC_COMMAND", "")

from backend.app import db, subtitles  # noqa: E402

SCENES = [
    {"idx": 0, "duration_seconds": 5.0,
     "narration": "Nunca desafie um ariano de verdade", "dialogue": ""},
    {"idx": 1, "duration_seconds": 5.0,
     "narration": "Ele sai para comprar pão e volta de moto", "dialogue": ""},
]


class TestPresets(unittest.TestCase):
    def test_seven_presets_and_fonts(self):
        cat = subtitles.catalog()
        self.assertEqual(len(cat["presets"]), 7)
        ids = {p["id"] for p in cat["presets"]}
        self.assertEqual(ids, {"karaoke", "pop", "typewriter",
                               "cinematografico", "bold_viral", "neon_caixa",
                               "netflix"})
        self.assertGreaterEqual(len(cat["fonts"]), 6)
        for font in ("Anton-Regular.ttf", "BebasNeue-Regular.ttf",
                     "ArchivoBlack-Regular.ttf"):
            self.assertTrue((subtitles.FONTS_DIR / font).exists(), font)

    def test_normalize_clamps_and_validates(self):
        style = subtitles.normalize_style(
            {"preset": "inexistente", "font": "Comic Sans", "size": 999,
             "color": "vermelho", "position": "meio", "speed": 99})
        self.assertEqual(style["preset"], "karaoke")
        self.assertEqual(style["size"], 110)
        self.assertEqual(style["position"], "bottom")
        self.assertEqual(style["speed"], 2.5)
        self.assertRegex(style["color"], r"^#[0-9A-Fa-f]{6}$")


class TestWordTimings(unittest.TestCase):
    def test_proportional_and_covering(self):
        timings = subtitles.word_timings("um dois três quatro", 10.0, 4.0)
        self.assertEqual(len(timings), 4)
        self.assertAlmostEqual(timings[0][1], 10.0)
        self.assertAlmostEqual(timings[-1][2], 14.0)
        # palavra maior ganha mais tempo que palavra curta
        spans = [end - ini for _, ini, end in timings]
        self.assertGreater(spans[3], spans[0])


class TestBuildAss(unittest.TestCase):
    def test_each_preset_generates_animation_tags(self):
        expectations = {
            "karaoke": "\\k", "pop": "\\fscx55", "typewriter": "▌",
            "cinematografico": "\\fad", "bold_viral": "NUNCA",
            "neon_caixa": "\\blur", "netflix": "\\kf",
        }
        for preset, needle in expectations.items():
            ass = subtitles.build_ass(SCENES, {"preset": preset}, aspect="9:16")
            self.assertIn("[V4+ Styles]", ass, preset)
            self.assertIn("Dialogue:", ass, preset)
            self.assertIn(needle, ass, preset)

    def test_netflix_preset_is_low_bottom_band(self):
        # pedido do Teilon: legenda bem embaixo, tipo filme Netflix
        style = subtitles.normalize_style({"preset": "netflix"})
        self.assertEqual(style["position"], "bottom")
        self.assertLessEqual(style["margin_v"], 40)
        ass = subtitles.build_ass(SCENES, {"preset": "netflix"},
                                  aspect="16:9")
        legenda = next(l for l in ass.splitlines()
                       if l.startswith("Style: Legenda"))
        fields = legenda.split(",")
        # Alignment 2 = base central; MarginV pequeno = bem embaixo
        self.assertEqual(fields[-5], "2")
        self.assertLessEqual(int(fields[-2]), 60)
        self.assertIn("\\kf", ass)          # karaokê palavra a palavra
        self.assertNotIn("\\fscx88", ass)   # sem pop, discreto

    def test_screen_texts_opening_and_cta(self):
        ass = subtitles.build_ass(
            SCENES, {"preset": "karaoke"},
            screen_texts=[{"text": "Caio, 23 — Áries", "start": 1, "end": 4,
                           "position": "top", "preset": "pop"}],
            aspect="9:16", opening_title="Nunca desafie um ariano",
            final_cta="Comenta CHAMA")
        self.assertIn("Caio, 23", ass)
        self.assertIn("NUNCA DESAFIE UM ARIANO", ass)
        self.assertIn("COMENTA CHAMA", ass)
        # CTA entra no fim (total 10s -> começa ~6.8s)
        self.assertIn("0:00:06.80", ass)

    def test_escape_and_animation_off(self):
        scenes = [{"idx": 0, "duration_seconds": 3.0,
                   "narration": "olha {isso} aqui", "dialogue": ""}]
        ass = subtitles.build_ass(
            scenes, {"preset": "pop", "animation": False}, aspect="9:16")
        self.assertIn("\\{isso\\}", ass)
        self.assertNotIn("\\fscx55", ass)


class TestPersistenceColumns(unittest.TestCase):
    def test_migration_columns_exist(self):
        db.init()
        cols = {r["name"] for r in db.q("PRAGMA table_info(productions)")}
        for col in ("subtitle_style_json", "screen_texts_json",
                    "opening_title", "final_cta"):
            self.assertIn(col, cols)


if __name__ == "__main__":
    unittest.main()
