"""Agente de Sincronia + fontes/animações de título e CTA."""
import os, subprocess, tempfile, unittest
from pathlib import Path

os.environ.setdefault("BEYOND_DATA_DIR", tempfile.mkdtemp(prefix="beyond-test-"))
os.environ.setdefault("TTS_COMMAND", "")
os.environ.setdefault("MUSIC_COMMAND", "")

from backend.app import caption_sync, subtitles  # noqa: E402

SCENES = [
    {"idx": 0, "duration_seconds": 5.0,
     "narration": "The ocean hides a deep secret", "dialogue": ""},
    {"idx": 1, "duration_seconds": 5.0,
     "narration": "Nobody knows what lives below", "dialogue": ""},
]


class TestAlign(unittest.TestCase):
    def test_exact_match_uses_heard_times(self):
        heard = [("the", 0.10, 0.30), ("ocean", 0.30, 0.80),
                 ("hides", 0.80, 1.20), ("a", 1.20, 1.35),
                 ("deep", 1.35, 1.80), ("secret", 1.80, 2.50)]
        timings, ratio = caption_sync.align_words(
            "The ocean hides a deep secret".split(), heard)
        self.assertEqual(ratio, 1.0)
        self.assertEqual(timings[1], ("ocean", 0.30, 0.80))
        self.assertEqual(timings[-1][0], "secret")  # texto é o do roteiro

    def test_recognition_error_keeps_script_word_and_time(self):
        heard = [("the", 0.0, 0.2), ("ocean", 0.2, 0.7), ("hides", 0.7, 1.1),
                 ("a", 1.1, 1.25), ("deep", 1.25, 1.7), ("seagull", 1.7, 2.4)]
        timings, ratio = caption_sync.align_words(
            "The ocean hides a deep secret".split(), heard)
        self.assertEqual(timings[-1], ("secret", 1.7, 2.4))
        self.assertGreaterEqual(ratio, 0.8)

    def test_missing_and_extra_words_interpolated_monotonic(self):
        heard = [("ocean", 1.0, 1.5), ("um", 1.5, 1.7), ("secret", 3.0, 3.6)]
        timings, ratio = caption_sync.align_words(
            "The ocean hides a deep secret".split(), heard)
        self.assertEqual(len(timings), 6)
        starts = [t[1] for t in timings]
        self.assertEqual(starts, sorted(starts))
        self.assertTrue(all(f > i for _w, i, f in timings))
        self.assertLess(ratio, 0.6)

    def test_accents_and_punctuation_normalized(self):
        self.assertEqual(caption_sync.normalize_word("Oceano,"), "oceano")
        self.assertEqual(caption_sync.normalize_word("é"), "e")


class TestSyncScenes(unittest.TestCase):
    def test_fallback_when_whisper_unavailable(self):
        original = caption_sync.transcribe_words
        caption_sync.transcribe_words = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("sem modelo"))
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav") as f:
                synced, report = caption_sync.sync_scenes(SCENES, f.name)
        finally:
            caption_sync.transcribe_words = original
        self.assertIsNone(synced)
        self.assertEqual(report["method"], "estimativa_proporcional")
        self.assertIn("Whisper indisponível", report["detail"])

    def test_fallback_when_alignment_weak(self):
        original = caption_sync.transcribe_words
        caption_sync.transcribe_words = lambda *a, **k: [("xyz", 0.0, 0.5)]
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav") as f:
                synced, report = caption_sync.sync_scenes(SCENES, f.name)
        finally:
            caption_sync.transcribe_words = original
        self.assertIsNone(synced)
        self.assertIn("alinhamento fraco", report["detail"])

    def test_synced_timings_split_per_scene(self):
        words = ("the ocean hides a deep secret nobody knows what "
                 "lives below").split()
        heard = [(w, i * 0.4, i * 0.4 + 0.35) for i, w in enumerate(words)]
        original = caption_sync.transcribe_words
        caption_sync.transcribe_words = lambda *a, **k: heard
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav") as f:
                synced, report = caption_sync.sync_scenes(SCENES, f.name)
        finally:
            caption_sync.transcribe_words = original
        self.assertEqual(report["method"], "whisper_word_timestamps")
        self.assertEqual([len(s) for s in synced], [6, 5])
        self.assertAlmostEqual(synced[1][0][1], 2.4, places=2)

    @unittest.skipUnless(
        (Path(__file__).resolve().parents[1] / "models" / "whisper").exists(),
        "modelo Whisper local ausente")
    def test_real_short_audio(self):
        """Áudio curto real (tom + silêncio não tem voz): o agente não
        pode quebrar; sem palavras ouvidas, cai no fallback honesto."""
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "tom.wav"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                 "-i", "sine=frequency=220:duration=2", "-ar", "16000",
                 "-ac", "1", str(wav)], check=True)
            synced, report = caption_sync.sync_scenes(SCENES, wav, language="en")
        self.assertIn(report["method"],
                      ("estimativa_proporcional", "whisper_word_timestamps"))
        if synced is None:
            self.assertTrue(report["detail"])


class TestTitleAnimationsAndFonts(unittest.TestCase):
    def test_all_animations_generate_valid_ass(self):
        for anim in subtitles.TITLE_ANIMATIONS:
            style = subtitles.normalize_style(
                {"preset": "bold_viral", "title_animation": anim,
                 "cta_animation": anim, "title_font": "Cinzel",
                 "cta_font": "Russo One"})
            ass = subtitles.build_ass(
                SCENES, style, aspect="9:16",
                opening_title="Ocean Mystery", final_cta="Follow for more")
            self.assertIn("[Events]", ass)
            plain = __import__("re").sub(r"\{[^}]*\}", "", ass)
            if anim not in ("letras_caindo", "maquina_escrever"):
                self.assertIn("OCEAN MYSTERY", plain)
            self.assertIn("Cinzel", ass)
            self.assertIn("Russo One", ass)

    def test_animation_specific_tags(self):
        def ass_for(anim):
            style = subtitles.normalize_style(
                {"preset": "karaoke", "title_animation": anim})
            return subtitles.build_ass(SCENES, style,
                                       opening_title="Deep Secret")
        self.assertIn("\\move(", ass_for("slide_up"))
        self.assertIn("\\kf", ass_for("brilho_varredura"))
        self.assertIn("─", ass_for("sublinhado"))
        self.assertIn("▌", ass_for("maquina_escrever"))
        self.assertIn("\\t(0,220,", ass_for("pop_elastico"))

    def test_fonts_catalog_has_license_and_files(self):
        cat = subtitles.catalog()
        self.assertGreaterEqual(len(cat["fonts"]), 13)
        categories = {f["category"] for f in cat["fonts"]}
        self.assertTrue({"display", "condensada", "serifada", "moderna"}
                        <= categories)
        for font in cat["fonts"]:
            self.assertTrue(font["license"], font)
            if font["file"]:
                self.assertTrue((subtitles.FONTS_DIR / font["file"]).exists(),
                                font["file"])
        self.assertEqual(len(cat["title_animations"]), 7)

    def test_synced_timings_used_in_ass(self):
        synced = [[("THE", 0.11, 0.33), ("OCEAN", 0.33, 0.99),
                   ("HIDES", 0.99, 1.40), ("A", 1.40, 1.55),
                   ("DEEP", 1.55, 2.00), ("SECRET", 2.00, 2.80)],
                  [("NOBODY", 5.10, 5.70), ("KNOWS", 5.70, 6.20),
                   ("WHAT", 6.20, 6.60), ("LIVES", 6.60, 7.10),
                   ("BELOW", 7.10, 7.90)]]
        style = subtitles.normalize_style({"preset": "karaoke"})
        ass = subtitles.build_ass(SCENES, style, synced_timings=synced)
        self.assertIn("0:00:00.11", ass)  # início real da 1ª palavra


if __name__ == "__main__":
    unittest.main()
