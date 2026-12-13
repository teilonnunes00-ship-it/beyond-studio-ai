"""Controle da GPU RunPod pelo app (ligar/desligar/status/custo).

O backend local é o "controlador": guarda a RUNPOD_API_KEY (só no .env
do servidor, nunca logada nem devolvida), cria/retoma um Pod Community
RTX 4090 (~US$ 0,34–0,35/h) com volume persistente em /workspace e para
o Pod com 1 toque (stop, NUNCA terminate — encerrar apaga o volume com
modelos e produções).

API RunPod (docs conferidas em 13 dez 2026): REST v1 em
https://rest.runpod.io/v1 (Bearer), GraphQL em
https://api.runpod.io/graphql para saldo. Proxy HTTP do Pod:
https://{podId}-{porta}.proxy.runpod.net — é assim que o app Android
descobre a URL da "versão forte" (backend completo rodando no Pod).

Sem RUNPOD_API_KEY nada é chamado: status retorna estado "no_key" com
as instruções para o usuário criar a chave no console.
"""
import json
import os
import time
from pathlib import Path

import httpx

from . import config

REST_BASE = "https://rest.runpod.io/v1"
GRAPHQL_URL = "https://api.runpod.io/graphql"
POD_NAME = os.getenv("RUNPOD_POD_NAME", "beyond-studio-gpu")
GPU_TYPE = os.getenv("RUNPOD_GPU_TYPE", "NVIDIA GeForce RTX 4090")
PRICE_USD_HOUR = float(os.getenv("RUNPOD_PRICE_USD_HOUR", "0.35"))
IMAGE = os.getenv(
    "RUNPOD_IMAGE",
    "runpod/pytorch:2.8.0-py3.11-cuda12.8.1-cudnn-devel-ubuntu22.04")
STATE_FILE = config.DATA_DIR / "gpu_state.json"
ENV_FILE = Path(os.getenv("BEYOND_ENV_FILE", config.ROOT / ".env"))

NO_KEY_INSTRUCTIONS = (
    "Falta a chave da API do RunPod. No console do RunPod (runpod.io), "
    "abra Settings → API Keys → Create API Key, copie a chave e cole "
    "aqui no app (ela fica só no servidor, mascarada). Depois disso o "
    "botão Ligar GPU passa a funcionar.")


def _headers(api_key):
    return {"Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"}


def _client(http):
    if http:
        return http
    # trust_env=False: NO_PROXY desta VM traz "[::1]" e quebra o parser
    # do httpx ("Invalid port: ':1]'"). Proxy de saída vai explícito.
    proxy = os.getenv("https_proxy") or os.getenv("HTTPS_PROXY") or None
    return httpx.Client(timeout=30, trust_env=False, proxy=proxy)


def api_key():
    return os.getenv("RUNPOD_API_KEY", "").strip()


def _load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state), encoding="utf-8")


def _write_env(name, value):
    """Grava/atualiza variável no .env do servidor (sem logar o valor)."""
    lines = []
    if ENV_FILE.exists():
        lines = [l for l in ENV_FILE.read_text(encoding="utf-8").splitlines()
                 if not l.startswith(name + "=")]
    lines.append(f"{name}={value}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[name] = value


def set_api_key(key):
    key = (key or "").strip()
    if len(key) < 10:
        return {"ok": False, "detail": "Chave muito curta; confira a cópia."}
    _write_env("RUNPOD_API_KEY", key)
    return {"ok": True, "detail": "Chave salva no servidor (mascarada).",
            "masked": key[:4] + "…" + key[-2:]}


def _find_pod(http, key):
    """Pod pelo id salvo ou pelo nome conhecido."""
    state = _load_state()
    client = _client(http)
    pod_id = state.get("pod_id") or os.getenv("RUNPOD_POD_ID", "")
    if pod_id:
        r = client.get(f"{REST_BASE}/pods/{pod_id}", headers=_headers(key))
        if r.status_code == 200:
            return r.json()
    r = client.get(f"{REST_BASE}/pods", headers=_headers(key))
    if r.status_code != 200:
        raise RuntimeError(f"RunPod respondeu {r.status_code}: {r.text[:200]}")
    pods = r.json()
    if isinstance(pods, dict):
        pods = pods.get("pods") or pods.get("data") or []
    for pod in pods:
        if pod.get("name") == POD_NAME:
            return pod
    return None


def _balance(http, key):
    try:
        r = _client(http).post(
            GRAPHQL_URL,
            json={"query": "query { myself { clientBalance } }"},
            headers=_headers(key))
        if r.status_code == 200:
            return r.json()["data"]["myself"]["clientBalance"]
    except Exception:
        pass
    return None


def _session(state, pod):
    started = state.get("started_at")
    if not started and pod and pod.get("lastStartedAt"):
        started = None  # formato da API varia; usa só o registro local
    if not started:
        return 0, 0.0
    seconds = max(0, int(time.time() - started))
    return seconds, round(seconds / 3600 * PRICE_USD_HOUR, 4)


def status(http=None):
    key = api_key()
    base = {"price_usd_hour": PRICE_USD_HOUR, "gpu": "RTX 4090 Community",
            "pod_name": POD_NAME, "configured": bool(key)}
    if not key:
        return {**base, "state": "no_key", "instructions": NO_KEY_INSTRUCTIONS,
                "pod_id": None, "pod_url": None, "comfyui_url": None,
                "session_seconds": 0, "session_cost_usd": 0.0,
                "balance_usd": None}
    try:
        pod = _find_pod(http, key)
    except Exception as e:
        return {**base, "state": "error", "detail": str(e)[:300],
                "pod_id": None, "pod_url": None, "comfyui_url": None,
                "session_seconds": 0, "session_cost_usd": 0.0,
                "balance_usd": None}
    state = _load_state()
    if not pod:
        return {**base, "state": "off", "pod_id": None, "pod_url": None,
                "comfyui_url": None, "session_seconds": 0,
                "session_cost_usd": 0.0, "balance_usd": _balance(http, key),
                "detail": "Nenhum Pod criado ainda; Ligar cria o Pod Community "
                          "com volume persistente em /workspace."}
    desired = (pod.get("desiredStatus") or "").upper()
    runtime = pod.get("runtime") or {}
    if desired == "RUNNING" and runtime:
        st = "ready"
    elif desired == "RUNNING":
        st = "starting"
    elif desired in ("EXITED", "STOPPED", "TERMINATED"):
        st = "off"
    else:
        st = "starting"
    seconds, cost = _session(state, pod) if st in ("ready", "starting") else (0, 0.0)
    pod_id = pod.get("id")
    return {**base, "state": st, "pod_id": pod_id,
            "pod_url": f"https://{pod_id}-8000.proxy.runpod.net" if pod_id else None,
            "comfyui_url": f"https://{pod_id}-8188.proxy.runpod.net" if pod_id else None,
            "cost_per_hr": pod.get("costPerHr") or PRICE_USD_HOUR,
            "session_seconds": seconds, "session_cost_usd": cost,
            "balance_usd": _balance(http, key),
            "detail": {"ready": "GPU ligada e pronta.",
                       "starting": "GPU ligando (baixando imagem/modelos pode "
                                   "levar minutos na 1ª vez).",
                       "off": "GPU desligada (volume preservado; disco pode "
                              "custar centavos/dia)."}[st]}


def start(http=None):
    """Liga: retoma o Pod existente ou cria um novo. Começa a cobrar."""
    key = api_key()
    if not key:
        return {"ok": False, "state": "no_key",
                "instructions": NO_KEY_INSTRUCTIONS}
    client = _client(http)
    try:
        pod = _find_pod(http, key)
        if pod and (pod.get("desiredStatus") or "").upper() == "RUNNING":
            return {"ok": True, "state": "ready", "pod_id": pod["id"],
                    "detail": "GPU já estava ligada."}
        if pod:
            r = client.post(f"{REST_BASE}/pods/{pod['id']}/start",
                            headers=_headers(key))
            if r.status_code not in (200, 201, 202):
                return {"ok": False, "state": "error",
                        "detail": f"RunPod respondeu {r.status_code}: {r.text[:300]}"}
            pod_id = pod["id"]
            detail = "Retomando o Pod existente (volume/modelos preservados)."
        else:
            body = {
                "name": POD_NAME,
                "imageName": IMAGE,
                "cloudType": "COMMUNITY",
                "gpuTypeIds": [GPU_TYPE],
                "gpuCount": 1,
                "containerDiskInGb": 50,
                "volumeInGb": 100,
                "volumeMountPath": "/workspace",
                "ports": ["8000/http", "8188/http", "8888/http", "22/tcp"],
                "env": {"COMFYUI_URL": "http://127.0.0.1:8188",
                        "BEYOND_PUBLIC_TUNNEL": "1"},
                "dockerStartCmd": (
                    "bash -lc 'if [ -x /workspace/beyond-studio-ai/scripts/"
                    "pod_entrypoint.sh ]; then bash /workspace/beyond-studio-ai/"
                    "scripts/pod_entrypoint.sh; else echo \"Beyond ainda nao "
                    "instalado no volume: rode scripts/deploy_pod.sh\"; "
                    "sleep infinity; fi'"),
            }
            r = client.post(f"{REST_BASE}/pods", json=body,
                            headers=_headers(key))
            if r.status_code not in (200, 201, 202):
                return {"ok": False, "state": "error",
                        "detail": f"RunPod respondeu {r.status_code}: {r.text[:300]}"}
            pod_id = r.json().get("id")
            detail = ("Pod Community criado com volume persistente em "
                      "/workspace. Na 1ª vez, instale a versão forte com "
                      "scripts/deploy_pod.sh (ver docs/GPU_POD.md).")
    except Exception as e:
        return {"ok": False, "state": "error", "detail": str(e)[:300]}
    state = _load_state()
    state.update({"pod_id": pod_id, "started_at": time.time(),
                  "last_action": "start"})
    _save_state(state)
    if pod_id:
        _write_env("RUNPOD_POD_ID", pod_id)
    return {"ok": True, "state": "starting", "pod_id": pod_id,
            "pod_url": f"https://{pod_id}-8000.proxy.runpod.net",
            "price_usd_hour": PRICE_USD_HOUR, "detail": detail}


def stop(http=None):
    """Desliga (stop). Nunca terminate: volume e modelos ficam."""
    key = api_key()
    if not key:
        return {"ok": False, "state": "no_key",
                "instructions": NO_KEY_INSTRUCTIONS}
    state = _load_state()
    seconds, cost = _session(state, None)
    try:
        pod = _find_pod(http, key)
        if not pod:
            return {"ok": True, "state": "off", "detail": "Nenhum Pod existe."}
        if (pod.get("desiredStatus") or "").upper() != "RUNNING":
            return {"ok": True, "state": "off", "pod_id": pod["id"],
                    "detail": "GPU já estava desligada."}
        r = _client(http).post(f"{REST_BASE}/pods/{pod['id']}/stop",
                               headers=_headers(key))
        if r.status_code not in (200, 201, 202, 204):
            return {"ok": False, "state": "error",
                    "detail": f"RunPod respondeu {r.status_code}: {r.text[:300]}"}
    except Exception as e:
        return {"ok": False, "state": "error", "detail": str(e)[:300]}
    state.update({"pod_id": pod["id"], "started_at": None,
                  "last_action": "stop",
                  "last_session_seconds": seconds,
                  "last_session_cost_usd": cost})
    _save_state(state)
    return {"ok": True, "state": "off", "pod_id": pod["id"],
            "session_seconds": seconds, "session_cost_usd": cost,
            "detail": f"GPU desligada. Sessão de {seconds // 60} min, "
                      f"custo estimado US$ {cost:.2f}. Volume preservado."}
