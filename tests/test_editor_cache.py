"""Editor rápido 1080p: cache por cena, concat copy, queima declarada.

Produção sintética 16:9 com 6 cenas curtas no molde do importado
(transições/grade/whoosh já assados nos clipes -> desligados na bíblia).
"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

tmp = tempfile.mkdtemp(prefix="beyond-editor-cache-test-")
os.environ["BEYOND_DATA_DIR"] = tmp
for _k in ("LLM_BASE_URL", "TTS_COMMAND", "MUSIC_COMMAND", "WHISPER_COMMAND"):
    os.environ[_k] = ""
os.environ["BEYOND_STOCK_BG"] = "0"
os.environ["BEYOND_CAPTION_SYNC"] = "0"  # sem Whisper: estimativa proporcional
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import config, db, editor, subtitles  # noqa: E402

SCENES, SCENE_SECONDS = 6, 1.5


def _make_clip(path, seconds, color, freq):
    subprocess.run([config.FFMPEG, "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"color=c={color}:s=1280x720:r=24:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    "-shortest", str(path)], capture_output=True, check=True)
    return path


def _probe(path):
    r = subprocess.run([config.FFPROBE, "-v", "quiet", "-print_format", "json",
                        "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def _seed_production():
    db.init()
    user = {"id": db.uid(), "email": f"cache{db.uid()}@beyond.ai", "name": "Cache",
            "password_hash": "x", "created_at": db.now()}
    db.insert("users", user)
    project = {"id": db.uid(), "owner_id": user["id"], "title": "Cache",
               "idea": "teste", "style": "documentario", "aspect": "16:9",
               "created_at": db.now(), "updated_at": db.now()}
    db.insert("projects", project)
    bible = {"characters": [], "cinematic": {
        "transitions": False, "grade": False, "whoosh": False, "grain": 0,
        "vignette": False, "counter": False, "highlights": False}}
    prod = {"id": db.uid(), "project_id": project["id"], "owner_id": user["id"],
            "title": "Cache teste", "idea": "teste", "script": "",
            "style": "documentario", "aspect": "16:9",
            "duration_seconds": int(SCENES * SCENE_SECONDS),
            "engine": "imported_external", "status": "done", "progress": 100,
            "stage": "Vídeo pronto", "bible_json": db.dumps(bible),
            "output_path": None, "srt_path": None, "qc_json": None,
            "error": None, "created_at": db.now(), "updated_at": db.now()}
    db.insert("productions", prod)
    workdir = config.STORAGE_DIR / prod["id"]
    workdir.mkdir(parents=True, exist_ok=True)
    colors = ["red", "green", "blue", "yellow", "magenta", "cyan"]
    scene_ids = []
    for i in range(SCENES):
        clip = _make_clip(workdir / f"scene_{i:03d}.mp4", SCENE_SECONDS,
                          colors[i], 440 + i * 110)
        sid = db.uid()
        db.insert("scenes", {
            "id": sid, "production_id": prod["id"], "idx": i,
            "sequence_name": "Seq", "title": f"Cena {i+1}", "location": "",
            "action": "", "narration": f"Narração da cena {i+1}.",
            "dialogue": "", "camera": "", "prompt": "prompt",
            "negative_prompt": "", "duration_seconds": SCENE_SECONDS,
            "character_names": "[]", "continuity": "", "status": "done",
            "clip_path": str(clip), "keyframe_path": None, "seed": i,
            "error": None})
        scene_ids.append(sid)
    return prod, scene_ids


class TestEditorCache(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prod, cls.scene_ids = _seed_production()
        cls.bank = _make_clip(Path(tmp) / "banco.mp4", 4, "orange", 880)

    def _prod(self):
        return db.one("SELECT * FROM productions WHERE id=?", (self.prod["id"],))

    def test_cache_key_muda_com_parametros(self):
        base = {"source_sha256": "a" * 64, "duration": 10.0, "aspect": "16:9",
                "width": 1920, "height": 1080}
        self.assertEqual(editor.scene_cache_key(base),
                         editor.scene_cache_key(dict(base)))
        for change in ({"duration": 4.0}, {"aspect": "9:16"},
                       {"source_sha256": "b" * 64}, {"width": 1280}):
            self.assertNotEqual(editor.scene_cache_key(base),
                                editor.scene_cache_key({**base, **change}))
        self.assertEqual(editor.target_size("16:9"), (1920, 1080))
        self.assertEqual(editor.target_size("9:16"), (720, 1280))

    def test_concat_fallback_quando_nao_uniforme(self):
        workdir = Path(tmp) / "concat-fallback"
        workdir.mkdir(exist_ok=True)
        small = _make_clip(workdir / "small.mp4", 0.5, "red", 440)
        # small é 1280x720; big sai do trim do editor em 1920x1080
        big, _ = editor.trim_stock_clip(self.bank, 0.0, 1.0, "16:9",
                                        workdir / "big.mp4")
        probe_big = _probe(big)
        video = next(s for s in probe_big["streams"]
                     if s["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"]), (1920, 1080))
        segments = [small, big]
        signatures = [editor._segment_signature(_probe(p)) for p in segments]
        mode, reason = editor._concat_segments(
            segments, signatures, workdir / "concat.txt", workdir / "out.mp4")
        self.assertEqual(mode, "reencode")
        self.assertIn("não uniformes", reason)
        self.assertAlmostEqual(
            float(_probe(workdir / "out.mp4")["format"]["duration"]), 1.5,
            delta=0.4)

    def test_fluxo_cache_troca_restore_e_legenda(self):
        pid = self.prod["id"]
        # 1) cache frio: renderiza as 6, concat copy, final 1920x1080
        output, _srt, stats = editor.assemble_cached(pid, self._prod())
        self.assertEqual((stats["cache_misses"], stats["cache_hits"]), (6, 0))
        self.assertEqual(stats["rendered_scene_idx"], list(range(6)))
        self.assertEqual(stats["concat_mode"], "copy")
        self.assertFalse(stats["caption_burn"])
        info = _probe(output)
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"]), (1920, 1080))
        self.assertEqual(video["codec_name"], "h264")
        self.assertTrue(any(s["codec_type"] == "audio" for s in info["streams"]))
        self.assertAlmostEqual(float(info["format"]["duration"]),
                               SCENES * SCENE_SECONDS, delta=0.5)
        cache_dir = editor.scene_cache_dir(pid)
        self.assertEqual(cache_dir, config.STORAGE_DIR / pid / "scene_cache")
        mtimes = {p.name: p.stat().st_mtime_ns for p in cache_dir.glob("*.mp4")}
        self.assertEqual(len(mtimes), 6)

        # 2) cache hit: nada re-renderiza (mtimes intactos), concat copy
        output, _srt, stats = editor.assemble_cached(pid, self._prod())
        self.assertEqual((stats["cache_misses"], stats["cache_hits"]), (0, 6))
        self.assertEqual(stats["rendered_scene_idx"], [])
        self.assertEqual(stats["concat_mode"], "copy")
        self.assertEqual(mtimes, {p.name: p.stat().st_mtime_ns
                                  for p in cache_dir.glob("*.mp4")})

        # 3) trocar 1 cena: só ela renderiza; final segue 1080p
        result = editor.replace_scene(
            pid, self.scene_ids[2], in_point=0.0, duration=SCENE_SECONDS,
            local_path=str(self.bank),
            meta={"title": "Banco", "creator": "Autor", "license": "CC0",
                  "source": "teste", "page": ""})
        self.assertEqual(result["render"]["rendered_scene_idx"], [2])
        self.assertEqual((result["render"]["cache_misses"],
                          result["render"]["cache_hits"]), (1, 5))
        self.assertEqual(result["render"]["concat_mode"], "copy")
        self.assertEqual((result["qc"]["width"], result["qc"]["height"]),
                         (1920, 1080))
        self.assertAlmostEqual(result["qc"]["duration_seconds"],
                               SCENES * SCENE_SECONDS, delta=0.5)

        # 4) desfazer: segmento original ainda está no cache -> 0 renders
        result = editor.restore_scene(pid, self.scene_ids[2])
        self.assertEqual((result["render"]["cache_misses"],
                          result["render"]["cache_hits"]), (0, 6))
        self.assertEqual((result["qc"]["width"], result["qc"]["height"]),
                         (1920, 1080))

        # 5) legenda queimada: etapa separada/declarada, cenas do cache
        db.update("productions", pid, {
            "subtitle_style_json": db.dumps(subtitles.default_style()),
            "opening_title": "TÍTULO TESTE"})
        result = editor.rerender_only(pid)
        self.assertEqual((result["render"]["cache_misses"],
                          result["render"]["cache_hits"]), (0, 6))
        self.assertEqual(result["render"]["concat_mode"], "copy")
        self.assertTrue(result["render"]["caption_burn"])
        self.assertGreater(result["render"]["caption_burn_seconds"], 0)
        self.assertEqual((result["qc"]["width"], result["qc"]["height"]),
                         (1920, 1080))
        workdir = config.STORAGE_DIR / pid
        self.assertTrue((workdir / "final_base.mp4").exists())
        self.assertTrue((workdir / "legendas.ass").exists())

        # stats/capabilities p/ integração
        stats_cache = editor.cache_stats(pid)
        self.assertGreaterEqual(stats_cache["entries"], 7)  # 6 + variante banco
        self.assertGreater(stats_cache["bytes"], 0)
        self.assertEqual(stats_cache["last_render"]["concat_mode"], "copy")
        caps = editor.capabilities()
        self.assertEqual(caps["target_sizes"]["16:9"], [1920, 1080])
        self.assertTrue(any("queima" in limit for limit in caps["limits"]))


if __name__ == "__main__":
    unittest.main()
