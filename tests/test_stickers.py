"""Biblioteca de stickers: catálogo, licenças, agente, overlay real."""
import hashlib, json, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import retention, stickers  # noqa: E402


def scenes(n=12, dur=10.0, mood="suspense"):
    return [{"title": f"Cena {i + 1}", "sequence_name": "Cap 1",
             "music_mood": mood, "duration_seconds": dur,
             "narration": "Are we alone in the universe? "
                          "The signal never returned."}
            for i in range(n)]


class CatalogTest(unittest.TestCase):
    def test_catalog_curated_and_available(self):
        items = stickers.catalog()
        self.assertGreaterEqual(len(items), 30)
        self.assertLess(len(items), 80)  # dezenas, não milhares
        self.assertTrue(all(i["available"] for i in items))
        self.assertTrue(all(i["static_available"] for i in items))
        self.assertGreaterEqual(
            sum(1 for i in items if i["animated"]), 10)

    def test_search_pt_en(self):
        self.assertEqual([i["id"] for i in stickers.search("foguete")],
                         ["rocket"])
        self.assertIn("alien",
                      [i["id"] for i in stickers.search("extraterrestre")])
        self.assertTrue(stickers.search("", category="espaco"))
        self.assertFalse(stickers.search("xyzzy-inexistente"))


class LicenseRegistryTest(unittest.TestCase):
    def test_every_asset_registered_with_license(self):
        registry = stickers.registry()
        registered = {f["file"]: f for f in registry["files"]}
        on_disk = {str(p.relative_to(stickers.ASSETS_DIR))
                   for p in stickers.ASSETS_DIR.rglob("*")
                   if p.is_file() and p.name != "licenses.json"}
        self.assertEqual(on_disk, set(registered))
        for entry in registry["files"]:
            self.assertEqual(entry["license"], "CC BY 4.0")
            self.assertTrue(entry["author"])
            self.assertTrue(entry["origin_url"].startswith("https://"))
            self.assertIn("CC BY 4.0", entry["attribution"])
            data = (stickers.ASSETS_DIR / entry["file"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(),
                             entry["sha256"])

    def test_excluded_sources_documented(self):
        caps = stickers.capabilities()
        self.assertIn("openmoji", caps["excluded"])
        self.assertIn("animatemojis", caps["excluded"])
        self.assertEqual(set(caps["sources"]), {"noto", "twemoji"})

    def test_credits_grouped_by_source(self):
        events = [{"sticker": "question"}, {"sticker": "rocket"},
                  {"sticker": "telescope"}]
        credits = stickers.credits_for(events)
        self.assertEqual(len(credits["lines"]), 2)  # noto + twemoji
        self.assertIn("Noto Emoji Animation by Google",
                      credits["text_block"])
        self.assertIn("Twemoji", credits["text_block"])


class AgentTest(unittest.TestCase):
    def test_hook_question_and_frequency_cap(self):
        plan = stickers.plan_stickers(scenes(12), title="Are We Alone?")
        events = plan["events"]
        self.assertTrue(events)
        self.assertEqual(events[0]["sticker"], "question")
        self.assertLess(events[0]["at_seconds"], 1.0)
        gap = stickers.DEFAULT_OPTIONS["min_gap_seconds"]
        for a, b in zip(events, events[1:]):
            self.assertGreaterEqual(b["at_seconds"] - a["at_seconds"],
                                    gap)
        self.assertEqual(len({e["scene_index"] for e in events}),
                         len(events))  # 1 por cena
        self.assertTrue(all(e["reason"] for e in events))

    def test_reengagement_and_impact(self):
        sc = scenes(12)
        sc[8]["narration"] = "Then the Wow signal arrived, a discovery."
        ret = retention.plan_retention(sc, title="Are We Alone?")
        plan = stickers.plan_stickers(
            sc, ret, {"min_gap_seconds": 10}, title="Are We Alone?")
        reasons = " ".join(e["reason"] for e in plan["events"])
        self.assertIn("gancho", reasons)
        self.assertTrue(any(e["sticker"] == "collision"
                            for e in plan["events"]))

    def test_horror_no_auto_sticker(self):
        plan = stickers.plan_stickers(scenes(6, mood="horror"))
        self.assertEqual(plan["events"], [])

    def test_forced_and_none_and_disabled(self):
        sc = scenes(4)
        sc[1]["sticker"] = {"id": "rocket", "position": "top_left",
                            "rotation": -10}
        sc[2]["sticker"] = "none"
        plan = stickers.plan_stickers(sc, options={"agent": False})
        self.assertEqual(len(plan["events"]), 1)
        self.assertEqual(plan["events"][0]["sticker"], "rocket")
        self.assertEqual(plan["events"][0]["position"], "top_left")
        off = stickers.plan_stickers(sc, options={"enabled": False})
        self.assertEqual(off["events"], [])


class OverlayRenderTest(unittest.TestCase):
    def test_real_render_gif_and_svg(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base, out = tmp / "base.mp4", tmp / "out.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                 "color=c=0x123456:s=640x360:r=24:d=5", "-f", "lavfi",
                 "-i", "sine=frequency=440:d=5", "-c:v", "libx264",
                 "-c:a", "aac", "-shortest", str(base)], check=True)
            events = [
                {"sticker": "question", "scene_index": 0,
                 "at_seconds": 0.4, "end_seconds": 2.6,
                 "position": "top_right", "size_ratio": 0.16,
                 "opacity": 0.95, "rotation": 0, "animation": "pop",
                 "animated": True, "reason": "teste", "source": "noto"},
                {"sticker": "rocket", "scene_index": 0,
                 "at_seconds": 2.8, "end_seconds": 4.8,
                 "position": "above_caption_left", "size_ratio": 0.18,
                 "opacity": 0.9, "rotation": -12, "animation": "slide",
                 "animated": False, "reason": "teste",
                 "source": "twemoji"},
            ]
            stickers.apply_overlays(base, out, events, 640, 360)
            self.assertTrue(out.exists() and out.stat().st_size > 0)
            # sticker visível: frame difere da base sólida
            frame = tmp / "frame.png"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-ss", "1.4", "-i",
                 str(out), "-frames:v", "1", str(frame)], check=True)
            from PIL import Image
            img = Image.open(frame).convert("RGB")
            colors = img.getcolors(maxcolors=100000)
            self.assertGreater(len(colors), 5)
            # créditos gravados
            plan = {"events": events,
                    "credits": stickers.credits_for(events)}
            json_path, md_path = stickers.write_credits(tmp, plan)
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertIn("CC BY 4.0",
                          payload["credits"]["text_block"])
            self.assertIn("question", md_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
