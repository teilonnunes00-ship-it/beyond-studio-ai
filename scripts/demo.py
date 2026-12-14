"""Demo ponta a ponta via API: sobe o backend, cria conta/projeto e gera
um vídeo NARRADO de teste de 30 s (sem personagem). Uso: .venv/bin/python scripts/demo.py"""
import subprocess, sys, time
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8017"
httpx = httpx.Client(trust_env=False)  # ignora proxy do ambiente p/ localhost

def main():
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app",
         "--host", "127.0.0.1", "--port", "8017"], cwd=ROOT)
    try:
        for _ in range(60):
            try:
                if httpx.get(BASE + "/api/health", timeout=2).status_code == 200:
                    break
            except Exception:
                time.sleep(0.5)
        print(httpx.get(BASE + "/api/health").json())
        email = f"demo{int(time.time())}@beyond.ai"
        auth = httpx.post(BASE + "/api/auth/register", json={
            "email": email, "password": "demo1234", "name": "Demo"}).json()
        h = {"Authorization": "Bearer " + auth["token"]}
        project = httpx.post(BASE + "/api/projects", headers=h, json={
            "title": "Mistérios do oceano profundo",
            "idea": "Documentário narrado sobre os sons e a vida no fundo do oceano",
            "style": "documentario", "aspect": "16:9"}).json()
        prod = httpx.post(f"{BASE}/api/projects/{project['id']}/productions", headers=h,
                          json={"title": project["title"],
                                "idea": project["idea"], "style": "documentario", "aspect": "16:9",
                                "duration_minutes": 0.5, "engine": "local_preview"}).json()
        print("Produção:", prod["id"])
        while True:
            p = httpx.get(f"{BASE}/api/productions/{prod['id']}", headers=h).json()
            print(f"  {p['status']} {p['progress']}% — {p['stage']}")
            if p["status"] in ("done", "failed"):
                break
            time.sleep(3)
        if p["status"] == "done":
            out = ROOT / "data" / "demo-final.mp4"
            out.write_bytes(httpx.get(BASE + p["video_url"], headers=h).content)
            print("QC:", p["qc"])
            print("Vídeo salvo em", out)
        else:
            print("Falhou:", p["error"])
    finally:
        server.terminate()

if __name__ == "__main__":
    main()
