#!/usr/bin/env python3
"""Para o Pod RunPod (stop, nunca terminate) usando RUNPOD_API_KEY/POD_ID do .env.

Como criar a chave (você, no console — nunca cole a chave no chat):
  1. console.runpod.io -> Settings (engrenagem) -> API Keys
  2. Create API Key, copie o valor
  3. Cole em beyond-studio-ai/.env:  RUNPOD_API_KEY=<valor>
     e o ID do Pod:                 RUNPOD_POD_ID=<id>
     e ligue o automático:          RUNPOD_AUTO_STOP=1
Uso: .venv/bin/python scripts/runpod_stop.py [pod_id]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import config, runpod_client  # noqa: E402  (config carrega o .env)

if __name__ == "__main__":
    pod_id = sys.argv[1] if len(sys.argv) > 1 else config.RUNPOD_POD_ID
    result = runpod_client.stop_pod(pod_id, config.RUNPOD_API_KEY)
    print(("OK: " if result["ok"] else "NÃO PAROU: ") + result["detail"])
    sys.exit(0 if result["ok"] else 1)
