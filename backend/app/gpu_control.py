"""Controle da GPU RunPod pelo app (ligar/desligar/status/custo).

O backend local é o "controlador": guarda a RUNPOD_API_KEY (só no .env
do servidor, nunca logada nem devolvida), cria/retoma um Pod Community
RTX 4090 (~US$ 0,34/h no catálogo) com volume persistente em /workspace
e para o Pod com 1 toque (stop, NUNCA terminate — encerrar apaga o
volume com modelos e produções).

API RunPod (verificado ao vivo em 13 dez 2026 nesta VM):
- REST v2 em https://api.runpod.io/v2 (Bearer) — é o que a chave
  restrita do usuário autoriza (pods:read/write + catalog:read).
  GET /v2/pods, POST /v2/pods, POST /v2/pods/{id}/action
  {"action": "start"|"stop"}.
- REST v1 (rest.runpod.io) foi aposentada e o host nem responde pelo
  proxy desta VM; GraphQL (api.runpod.io/graphql) retorna 401 para a
  chave restrita (acesso GraphQL é uma permissão separada, não dada).
- Saldo (/v2/billing/balance) exige billing:read, que a chave não tem:
  balance_usd volta None e o app mostra o custo da sessão estimado.
- Proxy HTTP do Pod: https://{podId}-{porta}.proxy.runpod.net — é
  assim que o app Android descobre a URL da "versão forte".

Sem RUNPOD_API_KEY nada é chamado: status retorna estado "no_key" com
as instruções para o usuário criar a chave no console.
"""
import json
import os
import threading
import time
from pathlib import Path

import httpx

from . import config

REST_BASE = "https://api.runpod.io/v2"
POD_NAME = os.getenv("RUNPOD_POD_NAME", "beyond-studio-gpu")
GPU_TYPE = os.getenv("RUNPOD_GPU_TYPE", "NVIDIA GeForce RTX 4090")
PRICE_USD_HOUR = float(os.getenv("RUNPOD_PRICE_USD_HOUR", "0.34"))
IMAGE = os.getenv(
    "RUNPOD_IMAGE",
    "runpod/pytorch:2.8.0-py3.11-cuda12.8.1-cudnn-devel-ubuntu22.04")
STATE_FILE = config.DATA_DIR / "gpu_state.json"
# Serializa start/stop: retry do app (túnel caiu no meio) nunca cria 2 Pods.
_ACTION_LOCK = threading.Lock()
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
    # do httpx ("Invalid port: ':1]'"). Proxy de saída vai explícito e
    # o verify usa o CA do proxy TLS (SSL_CERT_FILE).
    proxy = os.getenv("https_proxy") or os.getenv("HTTPS_PROXY") or None
    verify = os.getenv("SSL_CERT_FILE") or True
    return httpx.Client(timeout=30, trust_env=False, proxy=proxy,
                        verify=verify)


def api_key():
    key = os.getenv("RUNPOD_API_KEY", "").strip()
    if key:
        return key
    try:  # servidor pode ter subido antes da chave existir no .env
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith("RUNPOD_API_KEY="):
                return line.split("=", 1)[1].strip()
    except Exception:
        pass
    return ""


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


def _list_pods(http, key):
    r = _client(http).get(f"{REST_BASE}/pods", headers=_headers(key))
    if r.status_code != 200:
        raise RuntimeError(f"RunPod respondeu {r.status_code}: {r.text[:200]}")
    data = r.json()
    if isinstance(data, dict):
        return data.get("pods") or []
    return data or []


def _find_pod(http, key):
    """Pod pelo id salvo ou pelo nome conhecido (nunca outro Pod)."""
    pods = _list_pods(http, key)
    pod_id = _load_state().get("pod_id") or os.getenv("RUNPOD_POD_ID", "")
    for pod in pods:
        if pod_id and pod.get("id") == pod_id:
            return pod
    for pod in pods:
        if pod.get("name") == POD_NAME:
            return pod
    return None


def _balance(http, key):
    """Saldo se a chave tiver billing:read; senão None (sem erro)."""
    try:
        r = _client(http).get(f"{REST_BASE}/billing/balance",
                              headers=_headers(key))
        if r.status_code == 200:
            data = r.json()
            for field in ("balanceAmount", "balance", "clientBalance",
                          "amount"):
                if isinstance(data.get(field), (int, float)):
                    return data[field]
    except Exception:
        pass
    return None


def _pod_state(pod):
    st = (pod.get("status") or "").upper()
    if st == "RUNNING":
        return "ready" if pod.get("runtime") else "starting"
    if st in ("PROVISIONING", "STARTING", "RESTARTING"):
        return "starting"
    return "off"  # EXITED, ERROR, TERMINATED, desconhecido


def _session(state):
    started = state.get("started_at")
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
    if not pod:
        return {**base, "state": "off", "pod_id": None, "pod_url": None,
                "comfyui_url": None, "session_seconds": 0,
                "session_cost_usd": 0.0, "balance_usd": _balance(http, key),
                "detail": "GPU desligada. Nenhum Pod do Beyond criado ainda; "
                          "Ligar cria o Pod Community RTX 4090 com volume "
                          "persistente em /workspace."}
    st = _pod_state(pod)
    seconds, cost = _session(_load_state()) if st in ("ready", "starting") else (0, 0.0)
    pod_id = pod.get("id")
    return {**base, "state": st, "pod_id": pod_id,
            "pod_url": f"https://{pod_id}-8000.proxy.runpod.net" if pod_id else None,
            "comfyui_url": f"https://{pod_id}-8188.proxy.runpod.net" if pod_id else None,
            "cost_per_hr": pod.get("cost") or PRICE_USD_HOUR,
            "session_seconds": seconds, "session_cost_usd": cost,
            "balance_usd": _balance(http, key),
            "detail": {"ready": "GPU ligada e pronta.",
                       "starting": "GPU ligando (baixando imagem/modelos pode "
                                   "levar minutos na 1ª vez).",
                       "off": "GPU desligada (volume preservado; disco pode "
                              "custar centavos/dia)."}[st]}


def _action(http, key, pod_id, action):
    return _client(http).post(f"{REST_BASE}/pods/{pod_id}/action",
                              json={"action": action},
                              headers=_headers(key))


def start(http=None):
    """Liga: retoma o Pod existente ou cria um novo. Começa a cobrar.
    Idempotente e serializado: repetir (retry do app) retorna o mesmo Pod."""
    with _ACTION_LOCK:
        return _start_locked(http)


def _start_locked(http=None):
    key = api_key()
    if not key:
        return {"ok": False, "state": "no_key",
                "instructions": NO_KEY_INSTRUCTIONS}
    try:
        pod = _find_pod(http, key)
        if pod and _pod_state(pod) in ("ready", "starting"):
            return {"ok": True, "state": _pod_state(pod), "pod_id": pod["id"],
                    "detail": "GPU já estava ligada."}
        if pod:
            r = _action(http, key, pod["id"], "start")
            if r.status_code not in (200, 201, 202):
                return {"ok": False, "state": "error",
                        "detail": f"RunPod respondeu {r.status_code}: {r.text[:300]}"}
            pod_id = pod["id"]
            detail = "Retomando o Pod existente (volume/modelos preservados)."
        else:
            body = {
                "name": POD_NAME,
                "cloud": "COMMUNITY",
                "gpu": {"id": GPU_TYPE, "count": 1},
                "image": IMAGE,
                "disk": 50,
                "mounts": {"persistent": {"size": 100, "path": "/workspace"}},
                "ports": ["8000/http", "8188/http", "8888/http", "22/tcp"],
                "env": {"COMFYUI_URL": "http://127.0.0.1:8188",
                        "BEYOND_PUBLIC_TUNNEL": "1"},
                "args": (
                    "bash -lc 'if [ -x /workspace/beyond-studio-ai/scripts/"
                    "pod_entrypoint.sh ]; then bash /workspace/beyond-studio-ai/"
                    "scripts/pod_entrypoint.sh; else echo \"Beyond ainda nao "
                    "instalado no volume: rode scripts/deploy_pod.sh\"; "
                    "sleep infinity; fi'"),
            }
            r = _client(http).post(f"{REST_BASE}/pods", json=body,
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
    with _ACTION_LOCK:
        return _stop_locked(http)


def _stop_locked(http=None):
    key = api_key()
    if not key:
        return {"ok": False, "state": "no_key",
                "instructions": NO_KEY_INSTRUCTIONS}
    state = _load_state()
    seconds, cost = _session(state)
    try:
        pod = _find_pod(http, key)
        if not pod:
            return {"ok": True, "state": "off", "detail": "Nenhum Pod existe."}
        if _pod_state(pod) == "off":
            return {"ok": True, "state": "off", "pod_id": pod["id"],
                    "detail": "GPU já estava desligada."}
        r = _action(http, key, pod["id"], "stop")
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
