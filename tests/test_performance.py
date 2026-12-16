"""Desempenho (15 dez 2026): otimizações medidas, comportamento igual.

- colorbalance (filtro mais caro medido) fora das cadeias: curves
  equivalente no lugar.
- _tone rápido + _pluck cacheado na orquestra.
- catálogo de stickers cacheado (cópias, sem mutar o cache).
- transcrição Whisper cacheada por hash do áudio.
- MUSIC_COMMAND legado com disjuntor (falha não trava nem repete).
- sticker + filtro extra (ASS) num pass só.
"""
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from backend.app import (caption_sync, config, effects, engines,
                         orchestra, stickers)

ROOT = Path(__file__).resolve().parents[1]


class TestBalanceCurves(unittest.TestCase):
    def test_nenhum_preset_usa_colorbalance(self):
        for preset in effects.PRESETS:
            chain = effects.effect_chain(preset, 0.7, 1280, 720)
            self.assertNotIn("colorbalance", chain, preset)

    def test_curves_equivalente_e_limitada(self):
        chain = effects.balance_curves(rs=-0.03, bs=0.04, rh=0.03)
        self.assertTrue(chain.startswith("curves=r="))
        import re
        pairs = re.findall(r"([0-9.]+)/([0-9.]+)", chain)
        self.assertGreaterEqual(len(pairs), 15)
        for x, y in pairs:
            self.assertTrue(0.0 <= float(x) <= 1.0)
            self.assertTrue(0.0 <= float(y) <= 1.0)

    def test_grade_cinematica_sem_colorbalance(self):
        from backend.app import cinematic
        graph = cinematic.video_filtergraph(
            1280, 720, 6, "none", "none",
            cinematic.normalize_options(), apply_grade=True)
        self.assertNotIn("colorbalance", graph)


class TestOrchestraFast(unittest.TestCase):
    def test_tone_finito_e_deterministico(self):
        import numpy as np
        a = orchestra._tone(220.0, 1.0, 44100, 0.3)
        b = orchestra._tone(220.0, 1.0, 44100, 0.3)
        self.assertTrue(np.isfinite(a).all())
        self.assertEqual(float(abs(a - b).max()), 0.0)
        self.assertGreater(float(abs(a).max()), 0.05)

    def test_pluck_cacheado(self):
        orchestra._pluck.cache_clear()
        a = orchestra._pluck(440.0, 1.0, 44100, 0.5)
        b = orchestra._pluck(440.0, 1.0, 44100, 0.5)
        self.assertIs(a, b)
        self.assertGreaterEqual(orchestra._pluck.cache_info().hits, 1)


class TestStickersCatalogCache(unittest.TestCase):
    def test_cache_e_copias(self):
        first = stickers.catalog()
        first[0]["id"] = "mutado"
        second = stickers.catalog()
        self.assertNotEqual(second[0]["id"], "mutado")
        self.assertIsNotNone(stickers.get(second[0]["id"]))


class TestCaptionCache(unittest.TestCase):
    def test_cache_hit_nao_transcreve(self):
        with tempfile.TemporaryDirectory() as td:
            audio = Path(td) / "a.wav"
            audio.write_bytes(b"fake-audio-content")
            cache = caption_sync._transcript_cache_path(audio, "en", 90)
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(
                [["hello", 0.0, 0.5], ["world", 0.6, 1.0]]),
                encoding="utf-8")
            try:
                words = caption_sync.transcribe_words(audio, "en")
            finally:
                cache.unlink(missing_ok=True)
            self.assertEqual(words, [("hello", 0.0, 0.5),
                                     ("world", 0.6, 1.0)])


class TestMusicCommandBreaker(unittest.TestCase):
    def test_falha_abre_disjuntor(self):
        old_cmd, old_failed = config.MUSIC_COMMAND, \
            engines._MUSIC_COMMAND_FAILED
        config.MUSIC_COMMAND = "false {mood} {duration} {out_file}"
        engines._MUSIC_COMMAND_FAILED = False
        try:
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "scene.wav"
                self.assertIsNone(engines._music_command_bed(
                    {"music_mood": "misterio"}, 4, out))
                self.assertTrue(engines._MUSIC_COMMAND_FAILED)
                started = time.perf_counter()
                self.assertIsNone(engines._music_command_bed(
                    {"music_mood": "misterio"}, 4, out))
                self.assertLess(time.perf_counter() - started, 0.5)
        finally:
            config.MUSIC_COMMAND = old_cmd
            engines._MUSIC_COMMAND_FAILED = old_failed


class TestCombinedOverlayPass(unittest.TestCase):
    def test_sticker_e_filtro_extra_um_pass(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            base = td / "base.mp4"
            subprocess.run(
                [config.FFMPEG, "-y", "-v", "error", "-f", "lavfi",
                 "-i", "color=c=0x102040:s=640x360:r=24:d=2",
                 "-f", "lavfi", "-i", "sine=frequency=220:d=2",
                 "-c:v", "libx264", "-preset", "ultrafast",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                 str(base)], check=True)
            events = [{"sticker": "question", "at_seconds": 0.2,
                       "end_seconds": 1.4, "duration_seconds": 1.2,
                       "position": "top_left", "size_ratio": 0.16,
                       "opacity": 1.0, "rotation": 0.0,
                       "animation": "pop", "animated": True}]
            out = td / "out.mp4"
            stickers.apply_overlays(base, out, events, 640, 360,
                                    extra_filter="eq=brightness=0.02")
            self.assertTrue(out.exists() and out.stat().st_size > 0)
            probe = subprocess.run(
                [config.FFPROBE, "-v", "quiet", "-print_format", "json",
                 "-show_format", str(out)], capture_output=True,
                text=True)
            duration = float(json.loads(probe.stdout)
                             ["format"]["duration"])
            self.assertAlmostEqual(duration, 2.0, delta=0.3)


if __name__ == "__main__":
    unittest.main()
