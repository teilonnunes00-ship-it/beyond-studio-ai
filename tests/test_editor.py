"""Editor de timeline: timings, deslocamento de legendas, recorte e troca."""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path

tmp = tempfile.mkdtemp(prefix="beyond-editor-test-")
os.environ["BEYOND_DATA_DIR"] = tmp
for _k in ("LLM_BASE_URL", "TTS_COMMAND", "MUSIC_COMMAND", "WHISPER_COMMAND"):
    os.environ[_k] = ""
os.environ["BEYOND_STOCK_BG"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import config, db, editor, pipeline, stock  # noqa: E402


def _make_clip(path, seconds, color="red", freq=440):
    subprocess.run([config.FFMPEG, "-y", "-f", "lavfi",
                    "-i", f"color=c={color}:s=720x1280:r=30:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    "-shortest", str(path)], capture_output=True, check=True)
    return path


def _seed_production():
    db.init()
    user = {"id": db.uid(), "email": f"ed{db.uid()}@beyond.ai", "name": "Ed",
            "password_hash": "x", "created_at": db.now()}
    db.insert("users", user)
    project = {"id": db.uid(), "owner_id": user["id"], "title": "Editor",
               "idea": "teste", "style": "cinematografico", "aspect": "9:16",
               "created_at": db.now(), "updated_at": db.now()}
    db.insert("projects", project)
    prod = {"id": db.uid(), "project_id": project["id"], "owner_id": user["id"],
            "title": "Editor teste", "idea": "teste", "script": "",
            "style": "cinematografico", "aspect": "9:16", "duration_seconds": 18,
            "engine": "local_preview", "status": "done", "progress": 100,
            "stage": "Vídeo pronto", "bible_json": None, "output_path": None,
            "srt_path": None, "qc_json": None, "error": None,
            "created_at": db.now(), "updated_at": db.now()}
    db.insert("productions", prod)
    workdir = config.STORAGE_DIR / prod["id"]
    workdir.mkdir(parents=True, exist_ok=True)
    scene_ids = []
    for i in range(3):
        clip = _make_clip(workdir / f"scene-{i:03d}.mp4", 6,
                          color=["red", "green", "blue"][i], freq=440 + i * 110)
        sid = db.uid()
        db.insert("scenes", {
            "id": sid, "production_id": prod["id"], "idx": i,
            "sequence_name": "Seq", "title": f"Cena {i+1}", "location": "cidade",
            "action": "ação", "narration": f"Narração da cena {i+1}", "dialogue": "",
            "camera": "fixa", "prompt": "prompt", "negative_prompt": "",
            "duration_seconds": 6.0, "character_names": "[]", "continuity": "",
            "status": "done", "clip_path": str(clip), "keyframe_path": None,
            "seed": i, "error": None})
        scene_ids.append(sid)
    output, srt = pipeline.assemble(prod["id"], prod)
    db.update("productions", prod["id"],
              {"output_path": str(output), "srt_path": str(srt)})
    return prod, scene_ids


class TestEditor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prod, cls.scene_ids = _seed_production()
        cls.bank = _make_clip(Path(tmp) / "banco.mp4", 12, color="yellow", freq=880)

    def test_timeline_timings(self):
        tl = editor.timeline(self.prod["id"])
        self.assertEqual(tl["total_duration"], 18.0)
        self.assertEqual([(s["start"], s["end"]) for s in tl["scenes"]],
                         [(0.0, 6.0), (6.0, 12.0), (12.0, 18.0)])
        self.assertTrue(all(s["origin"] == "generated" for s in tl["scenes"]))

    def test_trim_stock_clip(self):
        out = Path(tmp) / "recorte.mp4"
        audio_from = Path(config.STORAGE_DIR / self.prod["id"] / "scene-000.mp4")
        path, dur = editor.trim_stock_clip(self.bank, 5.0, 4.0, "9:16", out,
                                           audio_from=audio_from)
        self.assertEqual(dur, 4.0)
        self.assertAlmostEqual(editor._probe_duration(path), 4.0, delta=0.3)
        with self.assertRaises(ValueError):
            editor.trim_stock_clip(self.bank, 99.0, 4.0, "9:16", out)
        with self.assertRaises(ValueError):
            editor.trim_stock_clip(self.bank, 0.0, 60.0, "9:16", out)

    def test_replace_and_restore_shifts_subtitles(self):
        pid, sid = self.prod["id"], self.scene_ids[1]
        result = editor.replace_scene(
            pid, sid, in_point=5.0, duration=4.0, local_path=str(self.bank),
            meta={"title": "Banco teste", "creator": "Autor", "license": "CC0",
                  "source": "Wikimedia Commons", "page": "https://example.org"})
        self.assertEqual(result["duration"], 4.0)
        tl = editor.timeline(pid)
        self.assertEqual(tl["total_duration"], 16.0)  # 6 + 4 + 6
        self.assertEqual(tl["scenes"][1]["origin"], "stock_video")
        self.assertTrue(tl["scenes"][1]["can_restore"])
        self.assertEqual((tl["scenes"][2]["start"], tl["scenes"][2]["end"]), (10.0, 16.0))
        # legenda da cena 3 deslocou de 12s para 10s
        srt = Path(db.one("SELECT srt_path FROM productions WHERE id=?", (pid,))
                   ["srt_path"]).read_text(encoding="utf-8")
        self.assertIn("00:00:10,000 --> 00:00:16,000", srt)
        self.assertAlmostEqual(result["qc"]["duration_seconds"], 16.0, delta=0.6)
        self.assertTrue(result["qc"]["has_audio"])
        self.assertEqual((result["qc"]["width"], result["qc"]["height"]), (720, 1280))
        # diário registrou atribuição
        events = " ".join(e["message"] for e in
                          db.q("SELECT message FROM events WHERE production_id=?", (pid,)))
        self.assertIn("CC0", events)
        # desfazer volta ao original
        editor.restore_scene(pid, sid)
        tl = editor.timeline(pid)
        self.assertEqual(tl["total_duration"], 18.0)
        self.assertEqual(tl["scenes"][1]["origin"], "generated")
        self.assertFalse(tl["scenes"][1]["can_restore"])

    def test_validate_public_url_blocks_internal(self):
        with self.assertRaises(ValueError):
            stock.validate_public_url("http://127.0.0.1/video.mp4")
        with self.assertRaises(ValueError):
            stock.validate_public_url("file:///etc/passwd")


if __name__ == "__main__":
    unittest.main()
