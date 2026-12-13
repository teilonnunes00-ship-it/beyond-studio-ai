import os, sys, tempfile, unittest
from pathlib import Path

tmp = tempfile.mkdtemp(prefix="beyond-tunnel-test-")
os.environ["BEYOND_DATA_DIR"] = tmp
os.environ["BEYOND_PUBLIC_TUNNEL"] = "1"
for _k in ("LLM_BASE_URL", "TTS_COMMAND", "MUSIC_COMMAND", "WHISPER_COMMAND"):
    os.environ[_k] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from backend.app import auth, db  # noqa: E402
from backend.app.main import app  # noqa: E402


class TestTunnelGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        cls.client = TestClient(app)
        user = {"id": db.uid(), "email": "tunel@beyond.ai", "name": "Túnel",
                "password_hash": auth.hash_password("senha-teste-123"),
                "created_at": db.now()}
        db.insert("users", user)
        cls.token = auth.create_session(user["id"])

    def test_register_closed(self):
        r = self.client.post("/api/auth/register",
                             json={"email": "x@x.com", "password": "123456"})
        self.assertEqual(r.status_code, 403)

    def test_queries_require_login(self):
        for path in ("/api/models", "/api/presets", "/api/subtitle-presets",
                     "/api/stock/search?type=image&q=ocean&limit=1"):
            self.assertEqual(self.client.get(path).status_code, 401, path)
        r = self.client.post("/api/estimate", json={"duration_minutes": 1})
        self.assertEqual(r.status_code, 401)

    def test_queries_with_login_and_health_sanitized(self):
        h = {"Authorization": f"Bearer {self.token}"}
        self.assertEqual(self.client.get("/api/models", headers=h).status_code, 200)
        self.assertEqual(
            self.client.get("/api/subtitle-presets", headers=h).status_code, 200)
        health = self.client.get("/api/health").json()
        self.assertEqual(health["comfyui_workers"], [])

    def test_login_still_works(self):
        r = self.client.post("/api/auth/login", json={
            "email": "tunel@beyond.ai", "password": "senha-teste-123"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["token"])


if __name__ == "__main__":
    unittest.main()
