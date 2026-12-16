import json, os, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock

import numpy as np

from backend.app import cinematic, retention


def scene(narration="", dur=10.0, **kw):
    return {"title": kw.pop("title", ""), "narration": narration,
            "duration_seconds": dur, **kw}


def long_exposition(n=36):
    scenes = [scene("Are we alone in the universe? Nobody knows.",
                    sequence_name="Cap 1 The Mystery")]
    scenes += [scene("Stars and planets fill the observable universe "
                     "with light.", sequence_name="Cap 1 The Mystery")
               for _ in range(n - 1)]
    return scenes


class TestHook(unittest.TestCase):
    def test_gancho_forte_pergunta_impacto_zoom_texto(self):
        scenes = long_exposition(6)
        plan = retention.apply_retention(scenes, title="Are We Alone?")
        self.assertTrue(plan["hook"]["hook_sentence"])
        self.assertTrue(plan["hook"]["signals"]["question"])
        self.assertEqual(plan["audio_impacts"][0]["kind"], "boom")
        self.assertLessEqual(plan["audio_impacts"][0]["at_seconds"], 1.0)
        self.assertEqual(scenes[0]["movement"], "zoom_in")
        self.assertGreaterEqual(scenes[0]["movement_intensity"], 1.35)
        self.assertEqual(plan["popups"][0]["kind"], "hook")
        self.assertEqual(plan["qc"]["scores"]["gancho"], 100)

    def test_gancho_fraco_sinaliza_sem_reescrever(self):
        scenes = [scene("This video is about space and stars today."),
                  scene("More exposition follows here now.")]
        before = [s["narration"] for s in scenes]
        plan = retention.apply_retention(scenes, title="Space")
        self.assertEqual([s["narration"] for s in scenes], before)
        issues = [i for i in plan["issues"] if i["agent"] == "gancho"]
        self.assertTrue(issues)
        self.assertFalse(issues[0]["fixed"])
        self.assertIn("sem aprovação", issues[0]["suggestion"])

    def test_sem_narracao_inicial_sinaliza(self):
        scenes = [scene(""), scene("Why is the sky silent?")]
        plan = retention.plan_retention(scenes)
        self.assertTrue(any("silêncio inicial" in i["problem"]
                            for i in plan["issues"]))


class TestRhythm(unittest.TestCase):
    def test_teto_de_gap_em_trecho_expositivo_longo(self):
        scenes = long_exposition(36)  # 6 min sem interrupt natural
        plan = retention.apply_retention(scenes, title="Are We Alone?")
        self.assertLessEqual(plan["qc"]["max_gap_seconds"], 90)
        self.assertGreaterEqual(len(plan["inserted"]), 3)
        self.assertEqual(plan["qc"]["scores"]["ritmo"], 100)
        # reengate inserido vira transição forte na cena
        idx = plan["inserted"][0]["scene_index"]
        self.assertIn(scenes[idx]["transition_in"],
                      retention.STRONG_TRANSITIONS)

    def test_reengate_antes_de_segmento_forte(self):
        scenes = [scene("Are we alone?", sequence_name="Cap 1")]
        scenes += [scene("Exposition about telescopes and surveys.",
                         sequence_name="Cap 1") for _ in range(8)]
        scenes.append(scene("Then came the Wow signal from space.",
                            sequence_name="Cap 2 The Signal"))
        scenes += [scene("More analysis of the signal follows.",
                         sequence_name="Cap 2 The Signal")
                   for _ in range(3)]
        plan = retention.plan_retention(scenes, title="Are We Alone?")
        pre = [e for e in plan["inserted"]
               if e["kind"] == "pre_reengagement"]
        self.assertTrue(pre)
        self.assertLess(pre[0]["at_seconds"], 90)  # antes da cena forte
        self.assertTrue(pre[0]["text"].endswith("?"))
        self.assertTrue(any(p["kind"] == "question" and
                            p["text"] == pre[0]["text"]
                            for p in plan["popups"]))

    def test_video_curto_sem_reengate_forcado(self):
        scenes = [scene("What if the Sun vanished?", dur=10),
                  scene("Eight minutes of light remain.", dur=10)]
        plan = retention.plan_retention(scenes)
        self.assertEqual(plan["inserted"], [])


class TestMovementText(unittest.TestCase):
    def test_movimento_dinamico_e_grafico_mais_presente(self):
        scenes = [scene("Are we alone?", movement_intensity=0.3),
                  scene("The chart shows the data curve of transits.",
                        title="Graph", movement_intensity=0.4),
                  scene("A map of the galaxy.", movement_intensity=0.5)]
        plan = retention.apply_retention(scenes)
        self.assertTrue(all(s["movement_intensity"] >= 0.8
                            for s in scenes))
        self.assertGreaterEqual(scenes[1]["movement_intensity"], 1.25)
        self.assertTrue(plan["movement"][1]["graphic"])
        movements = [s["movement"] for s in scenes]
        self.assertTrue(all(a != b for a, b in
                            zip(movements, movements[1:])))

    def test_popup_numero_e_espacamento(self):
        scenes = [scene("Are we alone among 6477 confirmed planets?"),
                  scene("About 200 billion stars shine tonight."),
                  scene("Calm exposition without strong numbers here.")]
        plan = retention.plan_retention(scenes, title="Are We Alone?")
        numbers = [p for p in plan["popups"] if p["kind"] == "number"]
        self.assertTrue(numbers)
        ats = [p["at_seconds"] for p in plan["popups"]]
        self.assertTrue(all(b - a >= 6 for a, b in zip(ats, ats[1:])))

    def test_overlay_topo_longe_da_legenda(self):
        scenes = long_exposition(12)
        plan = retention.plan_retention(scenes, title="Are We Alone?")
        events, styles = retention.overlay_events(scenes, plan)
        self.assertTrue(events)
        self.assertTrue(all(e[2].startswith("Retencao")
                            for e in events))
        lines = retention.overlay_style_lines(1280)
        self.assertTrue(all(",8," in line for line in lines))  # topo


class TestQCAndControls(unittest.TestCase):
    def test_qc_pontua_e_relatorio_salva(self):
        scenes = long_exposition(36)
        plan = retention.apply_retention(scenes, title="Are We Alone?")
        qc = plan["qc"]
        self.assertEqual(set(qc["scores"]),
                         {"gancho", "ritmo", "movimento", "texto",
                          "efeitos"})
        self.assertTrue(0 <= qc["overall"] <= 100)
        self.assertIn("não é nota do vidIQ", qc["note"])
        with tempfile.TemporaryDirectory() as tmp:
            json_path, md_path = retention.write_report(tmp, plan)
            report = json.loads(Path(json_path).read_text())
            self.assertEqual(report["qc"]["overall"], qc["overall"])
            self.assertIn("QC de retenção", Path(md_path).read_text())

    def test_desligavel_env_e_producao_e_lock(self):
        scenes = long_exposition(12)
        with mock.patch.dict(os.environ, {"BEYOND_RETENTION": "0"}):
            plan = retention.apply_retention(scenes)
            self.assertFalse(plan["enabled"])
            self.assertNotIn("retention", scenes[0])
        scenes = long_exposition(12)
        scenes[3]["retention_lock"] = True
        retention.apply_retention(scenes)
        self.assertNotIn("retention", scenes[3])
        plan = retention.plan_retention(
            long_exposition(36), options={"rhythm": False})
        self.assertEqual(plan["inserted"], [])
        self.assertGreater(plan["qc"]["max_gap_seconds"], 90)

    def test_impacto_audio_mensuravel(self):
        sr = 44100
        silence = np.zeros((sr * 3, 2), dtype=np.float32)
        mixed = retention.add_impacts(
            silence, [{"at_seconds": 0.1, "kind": "boom"},
                      {"at_seconds": 2.0, "kind": "sting"}], sr=sr)
        self.assertGreater(float(np.max(np.abs(mixed[:sr]))), 0.05)
        self.assertGreater(float(np.max(np.abs(mixed[2 * sr:]))), 0.01)
        self.assertLessEqual(float(np.max(np.abs(mixed))), 0.98)

    def test_hook_zoom_no_filtergraph_e_render(self):
        graph = cinematic.video_filtergraph(640, 360, 5, hook_zoom=0.18)
        self.assertIn("min(1,t/5.000)", graph)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.mp4"
            out = Path(tmp) / "out.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                 "color=c=navy:s=640x360:d=3:r=24", "-f", "lavfi",
                 "-i", "sine=frequency=220:d=3", "-shortest",
                 "-c:v", "libx264", "-c:a", "aac", str(src)],
                check=True, capture_output=True)
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(src),
                 "-filter_complex", graph.replace("640:360", "640:360"),
                 "-map", "[v]", "-map", "0:a", "-t", "3",
                 "-c:v", "libx264", "-c:a", "aac", str(out)],
                check=True, capture_output=True)
            self.assertGreater(out.stat().st_size, 0)

    def test_capabilities_limites_honestos(self):
        caps = retention.capabilities()
        self.assertIn("gancho", caps["agents"])
        self.assertTrue(any("não é nota do vidIQ" in limit
                            for limit in caps["limits"]))


if __name__ == "__main__":
    unittest.main()
