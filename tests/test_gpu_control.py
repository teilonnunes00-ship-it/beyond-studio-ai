import os, sys, tempfile, unittest
from pathlib import Path

tmp = tempfile.mkdtemp(prefix="beyond-gpu-test-")
os.environ["BEYOND_DATA_DIR"] = tmp
os.environ["BEYOND_ENV_FILE"] = tmp + "/.env"
os.environ.pop("RUNPOD_API_KEY", None)
os.environ.pop("RUNPOD_POD_ID", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import gpu_control  # noqa: E402


class Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text or str(self._payload)

    def json(self):
        return self._payload


class FakeHTTP:
    """Roteia por (método, trecho da URL); registra chamadas."""
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def _go(self, method, url, json=None, headers=None):
        self.calls.append((method, url, json, headers))
        for (m, frag), resp in self.routes.items():
            if m == method and frag in url:
                return resp.pop(0) if isinstance(resp, list) else resp
        return Resp(404, {}, "not found")

    def get(self, url, headers=None):
        return self._go("GET", url, headers=headers)

    def post(self, url, json=None, headers=None):
        return self._go("POST", url, json=json, headers=headers)


POD_OFF = {"id": "pod123", "name": "beyond-studio-gpu",
           "desiredStatus": "EXITED", "costPerHr": 0.34}
POD_ON = {"id": "pod123", "name": "beyond-studio-gpu",
          "desiredStatus": "RUNNING", "costPerHr": 0.34,
          "runtime": {"uptimeInSeconds": 60}}
BALANCE = Resp(200, {"data": {"myself": {"clientBalance": 9.15}}})


class TestGpuControl(unittest.TestCase):
    def setUp(self):
        os.environ.pop("RUNPOD_API_KEY", None)
        os.environ.pop("RUNPOD_POD_ID", None)
        gpu_control._save_state({})

    def test_no_key_status_and_no_calls(self):
        http = FakeHTTP({})
        st = gpu_control.status(http=http)
        self.assertEqual(st["state"], "no_key")
        self.assertFalse(st["configured"])
        self.assertIn("API Keys", st["instructions"])
        self.assertEqual(http.calls, [])
        self.assertFalse(gpu_control.start(http=http)["ok"])
        self.assertFalse(gpu_control.stop(http=http)["ok"])
        self.assertEqual(http.calls, [])

    def test_start_creates_community_pod_with_volume(self):
        os.environ["RUNPOD_API_KEY"] = "chave-teste"
        http = FakeHTTP({
            ("GET", "/pods"): Resp(200, []),
            ("POST", "/pods"): Resp(201, {"id": "novo1"}),
        })
        r = gpu_control.start(http=http)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["state"], "starting")
        self.assertEqual(r["pod_url"],
                         "https://novo1-8000.proxy.runpod.net")
        create = [c for c in http.calls if c[0] == "POST"][0]
        body = create[2]
        self.assertEqual(body["cloudType"], "COMMUNITY")
        self.assertEqual(body["gpuTypeIds"], ["NVIDIA GeForce RTX 4090"])
        self.assertEqual(body["volumeMountPath"], "/workspace")
        self.assertIn("8000/http", body["ports"])
        self.assertIn("8188/http", body["ports"])
        self.assertEqual(gpu_control._load_state()["pod_id"], "novo1")

    def test_start_resumes_existing_and_stop_never_terminate(self):
        os.environ["RUNPOD_API_KEY"] = "chave-teste"
        gpu_control._save_state({"pod_id": "pod123"})
        http = FakeHTTP({
            ("GET", "/pods/pod123"): Resp(200, POD_OFF),
            ("POST", "/pods/pod123/start"): Resp(200, POD_ON),
        })
        r = gpu_control.start(http=http)
        self.assertTrue(r["ok"], r)

        http2 = FakeHTTP({
            ("GET", "/pods/pod123"): Resp(200, POD_ON),
            ("POST", "/pods/pod123/stop"): Resp(200, POD_OFF),
        })
        r = gpu_control.stop(http=http2)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["state"], "off")
        urls = [c[1] for c in http2.calls]
        self.assertTrue(any(u.endswith("/stop") for u in urls))
        self.assertFalse(any("terminate" in u for u in urls))

    def test_status_ready_with_balance_and_session_cost(self):
        os.environ["RUNPOD_API_KEY"] = "chave-teste"
        import time
        gpu_control._save_state({"pod_id": "pod123",
                                 "started_at": time.time() - 3600})
        http = FakeHTTP({
            ("GET", "/pods/pod123"): Resp(200, POD_ON),
            ("POST", "graphql"): BALANCE,
        })
        st = gpu_control.status(http=http)
        self.assertEqual(st["state"], "ready")
        self.assertEqual(st["balance_usd"], 9.15)
        self.assertGreaterEqual(st["session_seconds"], 3590)
        self.assertAlmostEqual(st["session_cost_usd"], 0.35, places=2)
        self.assertEqual(st["comfyui_url"],
                         "https://pod123-8188.proxy.runpod.net")

    def test_set_api_key_masked(self):
        r = gpu_control.set_api_key("rpa_1234567890abcdef")
        self.assertTrue(r["ok"])
        self.assertNotIn("1234567890", r["masked"])
        self.assertEqual(os.environ["RUNPOD_API_KEY"],
                         "rpa_1234567890abcdef")
        os.environ.pop("RUNPOD_API_KEY", None)


if __name__ == "__main__":
    unittest.main()
