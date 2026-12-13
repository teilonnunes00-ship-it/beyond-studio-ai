"""Testes da preparação GPU (sem GPU): presets, custo, pool, RunPod, workflows."""
import json, os, sys, tempfile, unittest
from pathlib import Path

tmp = tempfile.mkdtemp(prefix="beyond-test-gpu-")
os.environ["BEYOND_DATA_DIR"] = tmp
for _k in ("LLM_BASE_URL", "TTS_COMMAND", "MUSIC_COMMAND", "WHISPER_COMMAND",
           "RUNPOD_API_KEY", "RUNPOD_POD_ID", "RUNPOD_AUTO_STOP",
           "UPSCALE_COMMAND", "INTERPOLATE_COMMAND"):
    os.environ[_k] = ""
os.environ["BEYOND_STOCK_BG"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import presets, runpod_client  # noqa: E402
from backend.app.engines import ComfyUIEngine, WorkerPool  # noqa: E402
from backend.app.models_catalog import catalog_with_status  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCENE = {"idx": 0, "prompt": "Caio no corredor", "negative_prompt": "blurry",
         "seed": 42, "duration_seconds": 6}


class TestPresets(unittest.TestCase):
    def test_profissional_is_measured_config(self):
        p = presets.PRESETS["profissional"]
        self.assertEqual((p["frames"], p["steps"]), (65, 16))
        self.assertEqual(p["input_sizes"]["9:16"], (576, 1024))  # metade da saída
        self.assertTrue(p["measured"])
        self.assertEqual(p["seconds_per_scene"], 254)

    def test_estimate_scales_and_workers(self):
        one = presets.estimate_cost(50, "profissional", "rtx4090_community", 1)
        two = presets.estimate_cost(50, "profissional", "rtx4090_community", 2)
        self.assertAlmostEqual(one["estimated_usd"], 50 * 254 / 3600 * 0.361, places=2)
        self.assertAlmostEqual(two["wall_minutes"], one["wall_minutes"] / 2, places=1)
        self.assertAlmostEqual(two["estimated_usd"], one["estimated_usd"], places=2)
        b300 = presets.estimate_cost(50, "profissional", "b300", 1)
        self.assertGreater(b300["estimated_usd"], one["estimated_usd"] * 10)
        self.assertIn("Estimativa", one["note"])

    def test_scene_count(self):
        self.assertEqual(presets.scene_count(300), 50)
        self.assertEqual(presets.scene_count(20), 3)


class FakeWorker:
    def __init__(self, url, fail=False, online=True):
        self.url, self.fail, self.online = url, fail, online
        self.calls = 0

    def health(self):
        return self.online

    def upload_image(self, path):
        return Path(path).name

    def run_workflow(self, workflow):
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        return [{"filename": "out.mp4", "subfolder": "", "type": "output"}]

    def download(self, file_info, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"fake-mp4")
        return dest


class TestPool(unittest.TestCase):
    def _engine(self, workers):
        return ComfyUIEngine(pool=WorkerPool(workers=workers))

    def test_failing_worker_falls_to_next(self):
        bad, good = FakeWorker("http://bad", fail=True), FakeWorker("http://good")
        eng = self._engine([bad, good])
        out = eng.generate_clip(dict(SCENE), [], "9:16", Path(tmp),
                                preset="rascunho", use_keyframe=False)
        self.assertEqual(out["worker"], "http://good")
        self.assertTrue(Path(out["clip_path"]).exists())

    def test_offline_worker_skipped_all_fail_raises(self):
        eng = self._engine([FakeWorker("http://off", online=False)])
        with self.assertRaises(RuntimeError):
            eng.generate_clip(dict(SCENE), [], "9:16", Path(tmp))

    def test_preset_applied_to_workflow(self):
        eng = self._engine([FakeWorker("http://good")])
        wf = json.loads((ROOT / "workflows/wan22_api_workflow.json").read_text())
        filled = eng._fill(wf, dict(SCENE), "9:16", preset="cinema")
        ks = filled["8"]["inputs"]
        self.assertEqual((ks["steps"], ks["cfg"]), (20, 5.0))
        self.assertEqual(filled["7"]["inputs"]["width"], 704)
        self.assertEqual(filled["7"]["inputs"]["length"], 81)


class FakeResponse:
    def __init__(self, status_code, text="{}"):
        self.status_code, self.text = status_code, text


class FakeHTTP:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def post(self, url, json=None, headers=None):
        self.calls.append((url, json, headers))
        return self.responses.pop(0)


class TestRunPod(unittest.TestCase):
    def test_no_key_no_call(self):
        http = FakeHTTP([])
        r = runpod_client.stop_pod("pod123", "", http=http)
        self.assertFalse(r["ok"])
        self.assertEqual(http.calls, [])

    def test_stop_via_rest_never_terminate(self):
        http = FakeHTTP([FakeResponse(200)])
        r = runpod_client.stop_pod("pod123", "chave-teste", http=http)
        self.assertTrue(r["ok"])
        url, body, headers = http.calls[0]
        self.assertIn("/v2/pods/pod123/action", url)
        self.assertEqual(body, {"action": "stop"})
        self.assertEqual(headers["Authorization"], "Bearer chave-teste")

    def test_graphql_fallback(self):
        http = FakeHTTP([FakeResponse(404), FakeResponse(200, '{"data":{}}')])
        r = runpod_client.stop_pod("pod123", "k", http=http)
        self.assertTrue(r["ok"])
        self.assertIn("podStop", http.calls[1][1]["query"])
        self.assertNotIn("podTerminate", http.calls[1][1]["query"])

    def test_maybe_auto_stop_disabled(self):
        r = runpod_client.maybe_auto_stop(0, http=FakeHTTP([]))
        self.assertFalse(r["ok"])


class TestWorkflowsAndCatalog(unittest.TestCase):
    def test_workflow_jsons_valid(self):
        for name in ("wan22_api_workflow.json", "wan22_i2v_api_workflow.json",
                     "flux_keyframe_api_workflow.json"):
            wf = json.loads((ROOT / "workflows" / name).read_text())
            nodes = {k: v for k, v in wf.items() if not k.startswith("_")}
            self.assertTrue(nodes, name)
            for node in nodes.values():
                self.assertIn("class_type", node)
        i2v = json.loads((ROOT / "workflows/wan22_i2v_api_workflow.json").read_text())
        self.assertEqual(i2v["7"]["inputs"]["start_image"], ["12", 0])
        flux = json.loads((ROOT / "workflows/flux_keyframe_api_workflow.json").read_text())
        self.assertEqual(flux["2"]["class_type"], "DualCLIPLoader")
        self.assertIn("VALIDACAO", flux["_comment"])

    def test_acceleration_catalog_honest(self):
        cat = {m["id"]: m for m in catalog_with_status()}
        for mid in ("lightx2v-lora", "sageattention"):
            self.assertIn(mid, cat)
            self.assertFalse(cat[mid]["available"])
            self.assertIn("aguardando sessão GPU", cat[mid]["detail"])
        self.assertIn("A14B", cat["lightx2v-lora"]["hardware"])


if __name__ == "__main__":
    unittest.main()
