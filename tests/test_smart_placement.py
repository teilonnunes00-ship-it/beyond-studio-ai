"""Posicionamento inteligente: saliência, escolha, fallback, render."""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import (cinematic, retention, smart_placement,  # noqa: E402
                         stickers, subtitles)


def scene_image(object_at="top_right", size=(1280, 720), bright_bottom=False):
    """Fundo espacial escuro + objeto brilhante detalhado num canto."""
    w, h = size
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:] = [8, 10, 28]
    rng = np.random.default_rng(3)
    # estrelas discretas
    for _ in range(300):
        img[rng.integers(0, h), rng.integers(0, w)] = [120, 130, 160]
    centers = {"top_right": (0.82, 0.21), "top_left": (0.18, 0.21),
               "center": (0.5, 0.45), "bottom": (0.5, 0.92)}
    cx, cy = centers[object_at]
    yy, xx = np.mgrid[0:h, 0:w]
    mask = (xx - cx * w) ** 2 + (yy - cy * h) ** 2 < (0.19 * h) ** 2
    img[mask] = [240, 180, 90]
    img[mask] = np.clip(
        img[mask].astype(int) + rng.integers(-70, 70, (mask.sum(), 3)),
        0, 255)
    if bright_bottom:
        img[int(h * 0.84):] = [235, 235, 220]
    return img


class SaliencyTest(unittest.TestCase):
    def test_salient_region_finds_object(self):
        analysis = smart_placement.analyze_array(scene_image("top_right"))
        bbox = analysis["summary"]["salient_bbox"]
        self.assertGreater(bbox["x"], 0.6)       # objeto à direita
        self.assertLess(bbox["y"], 0.25)         # e no topo
        centroid = analysis["summary"]["salient_centroid"]
        self.assertGreater(centroid["x"], 0.65)
        self.assertLess(centroid["y"], 0.35)
        # área livre escura fica longe do objeto
        self.assertEqual(analysis["summary"]["free_dark_cell"]["col"], 0)

    def test_caption_zone_validation(self):
        ok = smart_placement.analyze_array(scene_image())
        self.assertTrue(ok["summary"]["caption_zone"]["ok"])
        bright = smart_placement.analyze_array(
            scene_image(bright_bottom=True))
        zone = bright["summary"]["caption_zone"]
        self.assertFalse(zone["ok"])
        self.assertIn("contorno", zone["recommendation"])


class ChoiceTest(unittest.TestCase):
    def test_sticker_avoids_object_where_fixed_would_land(self):
        analysis = smart_placement.analyze_array(scene_image("top_right"))
        choice = smart_placement.choose_position(analysis, "sticker")
        self.assertNotEqual(choice["position"], "top_right")
        self.assertTrue(choice["position"].endswith("_left"))
        self.assertFalse(choice["fallback"])
        self.assertGreater(choice["score"], 60)
        self.assertIn("posição fixa top_right", choice["reason"])
        # retângulo escolhido não cobre o centro do objeto
        rect = choice["rect"]
        self.assertLess(rect[0] + rect[2], 0.65)

    def test_text_prefers_dark_uniform_background(self):
        img = scene_image("center")
        img[: int(720 * 0.3)] = [240, 240, 230]  # topo claro (ruim p/ texto)
        analysis = smart_placement.analyze_array(img)
        choice = smart_placement.choose_position(
            analysis, "popup", text="Are we alone in the universe?")
        self.assertFalse(choice["position"].startswith("top"))
        best = choice["candidates"][0]
        self.assertLess(best["luminance"], 0.35)

    def test_continuity_keeps_side(self):
        # imagem vazia e uniforme: sem motivo p/ trocar de lado
        img = np.zeros((720, 1280, 3), dtype=np.uint8)
        img[:] = [10, 12, 30]
        analysis = smart_placement.analyze_array(img)
        left = smart_placement.choose_position(
            analysis, "sticker", previous="top_left")
        right = smart_placement.choose_position(
            analysis, "sticker", previous="top_right")
        self.assertTrue(left["position"].endswith("_left"))
        self.assertTrue(right["position"].endswith("_right"))

    def test_collision_with_simultaneous_overlay(self):
        img = np.zeros((720, 1280, 3), dtype=np.uint8)
        img[:] = [10, 12, 30]
        analysis = smart_placement.analyze_array(img)
        rects = smart_placement.candidate_rects("sticker")
        choice = smart_placement.choose_position(
            analysis, "sticker", previous="top_left",
            occupied=[rects["top_left"], rects["center_left"],
                      rects["above_caption_left"]])
        self.assertTrue(choice["position"].endswith("_right"))

    def test_forced_and_fallback(self):
        analysis = smart_placement.analyze_array(scene_image())
        forced = smart_placement.choose_position(
            analysis, "sticker", forced="center_left")
        self.assertEqual(forced["position"], "center_left")
        self.assertTrue(forced["forced"])
        fallback = smart_placement.choose_position(None, "sticker")
        self.assertTrue(fallback["fallback"])
        self.assertEqual(fallback["position"], "top_right")
        off = smart_placement.choose_position(
            analysis, "popup", options={"enabled": False})
        self.assertTrue(off["fallback"])
        self.assertEqual(off["position"], "top_center")

    def test_vertical_safe_area(self):
        rects = smart_placement.candidate_rects("sticker", aspect="9:16")
        for rect in rects.values():
            self.assertLessEqual(rect[0] + rect[2], 0.82 + 1e-6)
            self.assertLessEqual(rect[1] + rect[3], 0.80 + 1e-6)
            self.assertGreaterEqual(rect[1], 0.09 - 1e-6)


class IntegrationTest(unittest.TestCase):
    def _base_video(self, tmp, seconds=6):
        base = tmp / "base.mp4"
        img_path = tmp / "scene.png"
        Image.fromarray(scene_image("top_right")).save(img_path)
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i",
             str(img_path), "-f", "lavfi", "-i",
             f"sine=frequency=440:d={seconds}", "-t", str(seconds),
             "-r", "24", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-shortest", str(base)], check=True)
        return base

    def test_place_overlays_on_real_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = self._base_video(tmp)
            scenes = [{"title": "Cena 1", "duration_seconds": 6.0,
                       "narration": "Are we alone? 6477 planets found."}]
            ret = retention.plan_retention(scenes, title="Are We Alone?")
            stk = stickers.plan_stickers(scenes, ret, title="Are We Alone?")
            report = smart_placement.place_overlays(
                base, scenes, stk["events"], ret,
                opening_title="ARE WE ALONE?", final_cta="SUBSCRIBE",
                aspect="16:9", workdir=tmp)
            kinds = {p["kind"] for p in report["placements"]}
            self.assertTrue({"title", "popup", "sticker", "cta"} <= kinds)
            sticker = stk["events"][0]
            self.assertNotEqual(sticker["position"], "top_right")
            self.assertIn("placement", sticker)
            self.assertTrue(report["caption_zone"]["ok"])
            json_path, md_path = smart_placement.write_report(tmp, report)
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertTrue(payload["placements"])
            self.assertIn("score", md_path.read_text(encoding="utf-8"))
            # render real com o sticker na coordenada inteligente
            out = tmp / "out.mp4"
            stickers.apply_overlays(base, out, stk["events"], 1280, 720)
            frame = tmp / "frame.png"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-ss", "1.2", "-i",
                 str(out), "-frames:v", "1", str(frame)], check=True)
            img = Image.open(frame).convert("RGB")
            # sticker (interrogação vermelha) longe do objeto (direita)
            left = np.asarray(img)[:, :400].astype(int)
            red = ((left[:, :, 0] > 150) & (left[:, :, 1] < 110)
                   & (left[:, :, 2] < 110)).sum()
            self.assertGreater(red, 30)

    def test_scene_placement_off_and_forced(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = self._base_video(tmp)
            scenes = [{"title": "Cena 1", "duration_seconds": 6.0,
                       "narration": "Are we alone?",
                       "placement": "off",
                       "sticker": {"id": "rocket",
                                   "position": "center_left"}}]
            stk = stickers.plan_stickers(scenes, options={"agent": False})
            report = smart_placement.place_overlays(
                base, scenes, stk["events"], None, aspect="16:9",
                workdir=tmp)
            # posição forçada do sticker vence o placement=off da cena
            self.assertEqual(stk["events"][0]["position"], "center_left")
            self.assertEqual(report["placements"][0]["position"],
                             "center_left")

    def test_ass_events_use_placement(self):
        scenes = [{"duration_seconds": 10.0,
                   "narration": "6477 planets confirmed so far."}]
        placement = {0: {"rect": [0.04, 0.05, 0.36, 0.14]}}
        events, _ = cinematic.overlay_events(
            scenes, placements=placement, play_w=1280, play_h=720)
        highlight = [e for e in events if e[2] == "DestaqueNumero"]
        self.assertTrue(highlight)
        self.assertIn("\\pos(", highlight[0][3])
        plan = {"popups": [{"kind": "question", "at_seconds": 1.0,
                            "end_seconds": 4.0, "scene_index": 0,
                            "text": "But why?",
                            "placement": {"rect": [0.1, 0.4, 0.6, 0.12]}}]}
        events, _ = retention.overlay_events(scenes, plan)
        self.assertIn("\\pos(512,288)", events[0][3])
        ass = subtitles.build_ass(
            scenes, subtitles.default_style(), [], aspect="16:9",
            opening_title="ARE WE ALONE?", final_cta="SUBSCRIBE",
            title_placement={"rect": [0.09, 0.55, 0.82, 0.16]},
            cta_placement={"rect": [0.15, 0.6, 0.7, 0.12]})
        self.assertIn("\\pos(640,396)", ass)   # título fora do topo fixo
        self.assertIn("ARE WE ALONE?", ass)

    def test_capabilities_document_technology_filter(self):
        caps = smart_placement.capabilities()
        tech = caps["technology_filter"]
        self.assertIn("AGPL", tech["yolo_ultralytics"])
        self.assertIn("roadmap", tech["sam2"])
        self.assertIn("roadmap", tech["mediapipe_bytetrack"])
        self.assertTrue(any("semântica" in limit
                            for limit in caps["limits"]))


if __name__ == "__main__":
    unittest.main()
