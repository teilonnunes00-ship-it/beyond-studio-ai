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
import logging
import os
import secrets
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
    # CUDA 12.4: hosts Community com driver 12.6 recusam imagem
    # cuda12.8 ("unsatisfied condition: cuda>=12.8", visto 13 dez 2026).
    "runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04")
# Cadeia de fallback (pedido do usuário 13 dez 2026): 1ª opção é sempre
# retomar o Pod RTX 4090 (volume/modelos prontos); se o host estiver sem
# GPU livre após tentativas curtas, cria Pod Community novo com GPU
# reserva um pouco mais avançada, nesta ordem. Teto de preço rígido:
# nada acima de US$ 0,69/h nem Secure sem ok explícito do usuário.
# Preços Community conferidos no catálogo RunPod em 13 dez 2026; na
# criação o preço é reconferido no catálogo e acima do teto é pulado.
PRICE_CAP_USD_HOUR = float(os.getenv("RUNPOD_PRICE_CAP_USD_HOUR", "0.69"))
IMAGE_BLACKWELL = os.getenv(
    "RUNPOD_IMAGE_BLACKWELL",
    # RTX 5090 (Blackwell) exige CUDA 12.8+; imagem/driver antigos não
    # enxergam a placa.
    "runpod/pytorch:2.8.0-py3.11-cuda12.8.1-cudnn-devel-ubuntu22.04")
GPU_CHAIN = [
    {"key": "rtx4090", "id": GPU_TYPE, "label": "RTX 4090",
     "price": PRICE_USD_HOUR, "name": POD_NAME, "reserve": False,
     "min_cuda": "12.4", "image": IMAGE},
    {"key": "rtx5090", "id": "NVIDIA GeForce RTX 5090",
     "label": "RTX 5090", "price": 0.69,
     "name": "beyond-studio-gpu-5090", "reserve": True,
     "min_cuda": "12.8", "image": IMAGE_BLACKWELL},
    {"key": "rtxa6000", "id": "NVIDIA RTX A6000",
     "label": "RTX A6000", "price": 0.33,
     "name": "beyond-studio-gpu-a6000", "reserve": True,
     "min_cuda": "12.4", "image": IMAGE},
    {"key": "rtx5000ada", "id": "NVIDIA RTX 5000 Ada Generation",
     "label": "RTX 5000 Ada", "price": 0.49,
     "name": "beyond-studio-gpu-5000ada", "reserve": True,
     "min_cuda": "12.4", "image": IMAGE},
    # Extras dentro do teto (13 dez 2026: as 3 primeiras reservas
    # também estavam sem instância Community; L40 48GB é avançada e
    # 3090 Ti 24GB segura o Wan TI2V-5B).
    {"key": "l40", "id": "NVIDIA L40", "label": "L40", "price": 0.69,
     "name": "beyond-studio-gpu-l40", "reserve": True,
     "min_cuda": "12.4", "image": IMAGE},
    {"key": "rtx3090ti", "id": "NVIDIA GeForce RTX 3090 Ti",
     "label": "RTX 3090 Ti", "price": 0.27,
     "name": "beyond-studio-gpu-3090ti", "reserve": True,
     "min_cuda": "12.4", "image": IMAGE},
]
PRIMARY_ATTEMPTS = 3        # tentativas na 4090 antes da reserva
PRIMARY_RETRY_SECONDS = 30  # 3 tentativas ≈ 90 s, não 15 min
STATE_FILE = config.DATA_DIR / "gpu_state.json"
LOG = logging.getLogger("beyond.gpu")
STAGES = {
    "off": ("GPU desligada", 0),
    "creating": ("Criando o Pod na RunPod…", 10),
    "starting": ("Ligando a GPU…", 25),
    "installing": ("Instalando a versão forte no Pod…", 45),
    "downloading_models": ("Baixando modelos de IA (Wan + FLUX)…", 70),
    "ready": ("GPU pronta!", 100),
    "error": ("Algo deu errado ao ligar", None),
    "no_key": ("Falta a chave do RunPod", None),
}
_aux_thread = None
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


def _set_stage(stage, detail=None, progress=None):
    state = _load_state()
    label, pct = STAGES.get(stage, (stage, None))
    state.update({"stage": stage, "stage_label": label,
                  "progress_pct": pct if progress is None else progress})
    if detail:
        state["stage_detail"] = detail
    _save_state(state)
    LOG.info("GPU etapa=%s %s", stage, detail or label)
    return state


def _stage_fields(state, default_stage):
    stage = state.get("stage") or default_stage
    label, pct = STAGES.get(stage, (stage, None))
    return {"stage": stage,
            "stage_label": state.get("stage_label") or label,
            "progress_pct": state.get("progress_pct", pct)}


def _exec(http, key, pod_id, command, timeout=20):
    """Roda comando no Pod via API v2 /exec (sem SSH)."""
    r = _client(http).post(
        f"{REST_BASE}/pods/{pod_id}/exec",
        json={"command": ["bash", "-lc", command],
              "timeoutSeconds": timeout},
        headers=_headers(key))
    if r.status_code != 200:
        raise RuntimeError(f"exec {r.status_code}: {r.text[:200]}")
    return r.json()


def _pod_health(http, pod_id):
    try:
        r = _client(http).get(
            f"https://{pod_id}-8000.proxy.runpod.net/api/health",
            timeout=6)
        return r.status_code == 200
    except Exception:
        return False


def _comfy_health(http, pod_id):
    """ComfyUI de pé = CUDA utilizável de verdade neste host.
    (13 dez 2026: host da reserva 5000 Ada subiu backend mas CUDA
    estava quebrado — /dev/nvidia3 sem nvidia0, alloc falhando.)"""
    try:
        r = _client(http).get(
            f"https://{pod_id}-8188.proxy.runpod.net/system_stats",
            timeout=6)
        return r.status_code == 200 and "devices" in r.text
    except Exception:
        return False


def package_token():
    tok = os.getenv("BEYOND_PACKAGE_TOKEN", "").strip()
    if not tok and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith("BEYOND_PACKAGE_TOKEN="):
                tok = line.split("=", 1)[1].strip()
    if not tok:
        tok = secrets.token_urlsafe(24)
        _write_env("BEYOND_PACKAGE_TOKEN", tok)
    return tok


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


def _entry_label(entry):
    return (f"{entry['label']} reserva Community" if entry["reserve"]
            else f"{entry['label']} Community")


def _known_pods(http, key):
    """Pods do Beyond por chave da cadeia (nome conhecido ou id salvo).
    Nunca toca em Pod de outro nome/projeto (ex.: o Secure antigo)."""
    pods = _list_pods(http, key)
    saved = _load_state().get("pods") or {}
    known = {}
    for entry in GPU_CHAIN:
        for pod in pods:
            if pod.get("name") == entry["name"] or \
                    (saved.get(entry["key"]) and
                     pod.get("id") == saved[entry["key"]]):
                known[entry["key"]] = pod
                break
    return known


def _entry_for_pod(pod, known=None):
    if known:
        for entry in GPU_CHAIN:
            if known.get(entry["key"], {}).get("id") == pod.get("id"):
                return entry
    for entry in GPU_CHAIN:
        if pod.get("name") == entry["name"]:
            return entry
    gpu_id = (pod.get("gpu") or {}).get("id")
    for entry in GPU_CHAIN:
        if gpu_id == entry["id"]:
            return entry
    return GPU_CHAIN[0]


def _catalog_price(http, key, gpu_id):
    """Preço Community atual no catálogo; None se não der para ler."""
    try:
        r = _client(http).get(f"{REST_BASE}/catalog/gpus",
                              headers=_headers(key))
        if r.status_code != 200:
            return None
        data = r.json()
        gpus = data.get("gpus") if isinstance(data, dict) else data
        for gpu in gpus or []:
            if gpu.get("id") == gpu_id:
                price = (gpu.get("price") or {}).get("community")
                return float(price) if price is not None else None
    except Exception:
        pass
    return None


def _is_capacity_error(text):
    t = (text or "").lower()
    return ("not enough free gpus" in t or "no instances" in t
            or "out of capacity" in t or "no gpu" in t
            or "capacity" in t and "gpu" in t)


def _remember_known(known):
    """Registra ids dos Pods conhecidos (4090 original continua 1ª
    opção nas próximas ligações mesmo se a reserva ligar agora)."""
    if not known:
        return
    state = _load_state()
    pods = state.get("pods") or {}
    for entry in GPU_CHAIN:
        pod = known.get(entry["key"])
        if pod and pod.get("id"):
            pods[entry["key"]] = pod["id"]
            if not entry["reserve"]:
                state["primary_pod_id"] = pod["id"]
    state["pods"] = pods
    _save_state(state)


def _record_active(entry, pod_id, price):
    state = _load_state()
    pods = state.get("pods") or {}
    pods[entry["key"]] = pod_id
    state.update({"pod_id": pod_id, "pods": pods,
                  "active_gpu_key": entry["key"],
                  "active_gpu_id": entry["id"],
                  "active_gpu_label": _entry_label(entry),
                  "active_price_usd_hour": price,
                  "active_reserve": entry["reserve"],
                  "started_at": time.time(), "last_action": "start"})
    if not entry["reserve"]:
        state["primary_pod_id"] = pod_id
    _save_state(state)
    _write_env("RUNPOD_POD_ID", pod_id)
    return state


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
    price = state.get("active_price_usd_hour") or PRICE_USD_HOUR
    seconds = max(0, int(time.time() - started))
    return seconds, round(seconds / 3600 * price, 4)


def status(http=None):
    key = api_key()
    state = _load_state()
    base = {"price_usd_hour": PRICE_USD_HOUR, "gpu": "RTX 4090 Community",
            "pod_name": POD_NAME, "configured": bool(key),
            "reserve": False, "price_cap_usd_hour": PRICE_CAP_USD_HOUR,
            "gpu_chain": [{"label": _entry_label(e), "price": e["price"],
                           "reserve": e["reserve"]} for e in GPU_CHAIN]}
    if not key:
        return {**base, "state": "no_key", **_stage_fields({}, "no_key"),
                "instructions": NO_KEY_INSTRUCTIONS,
                "pod_id": None, "pod_url": None, "comfyui_url": None,
                "session_seconds": 0, "session_cost_usd": 0.0,
                "balance_usd": None}
    try:
        known = _known_pods(http, key)
    except Exception as e:
        return {**base, "state": "error", "detail": str(e)[:300],
                "pod_id": None, "pod_url": None, "comfyui_url": None,
                "session_seconds": 0, "session_cost_usd": 0.0,
                "balance_usd": None}
    if not known:
        return {**base, "state": "off", **_stage_fields({}, "off"),
                "pod_id": None, "pod_url": None, "comfyui_url": None,
                "session_seconds": 0, "session_cost_usd": 0.0,
                "balance_usd": _balance(http, key),
                "detail": "GPU desligada. Nenhum Pod do Beyond criado ainda; "
                          "Ligar cria o Pod Community RTX 4090 com volume "
                          "persistente em /workspace."}
    # Pod ativo: o que estiver ligado; senão o último usado; senão a 4090.
    pod = None
    for entry in GPU_CHAIN:
        cand = known.get(entry["key"])
        if cand and _pod_state(cand) in ("ready", "starting"):
            pod = cand
            break
    if pod is None:
        for entry in GPU_CHAIN:
            cand = known.get(entry["key"])
            if cand and cand.get("id") == state.get("pod_id"):
                pod = cand
                break
    if pod is None:
        pod = known.get(GPU_CHAIN[0]["key"]) or next(iter(known.values()))
    entry = _entry_for_pod(pod, known)
    price = pod.get("cost") or state.get("active_price_usd_hour") \
        or entry["price"]
    base.update({"price_usd_hour": price, "gpu": _entry_label(entry),
                 "pod_name": pod.get("name") or entry["name"],
                 "reserve": entry["reserve"]})
    st = _pod_state(pod)
    if st == "off" and state.get("stage") in ("starting", "creating") and \
            globals().get("_fallback_thread") is not None and \
            _fallback_thread.is_alive():
        st = "starting"  # auxiliar na cadeia 4090 -> reserva
    elif st == "off" and state.get("stage") == "error":
        st = "error"
    pod_id = pod.get("id")
    if http is None and st in ("ready", "starting") and pod_id:
        if _pod_health(http, pod_id):
            st = "ready"
            if state.get("stage") != "ready":
                state = _set_stage("ready", "Versão forte no ar no Pod.")
        else:
            st = "starting"
    seconds, cost = _session(state) if st in ("ready", "starting") else (0, 0.0)
    detail = {"ready": f"GPU ligada e pronta ({_entry_label(entry)}).",
              "starting": state.get("stage_detail") or
                          "GPU ligando (baixando imagem/modelos pode "
                          "levar minutos na 1ª vez).",
              "off": "GPU desligada (volume preservado; disco pode "
                     "custar centavos/dia).",
              "error": state.get("stage_detail") or
                       "Algo deu errado ao ligar."}[st]
    return {**base, "state": st, "pod_id": pod_id,
            **(_stage_fields({}, "off") if st == "off" else
               _stage_fields(state, {"ready": "ready", "error": "error",
                                     "starting": "starting"}[st])),
            "pod_url": f"https://{pod_id}-8000.proxy.runpod.net" if pod_id else None,
            "comfyui_url": f"https://{pod_id}-8188.proxy.runpod.net" if pod_id else None,
            "cost_per_hr": price,
            "session_seconds": seconds, "session_cost_usd": cost,
            "balance_usd": _balance(http, key),
            "detail": detail}


def _action(http, key, pod_id, action):
    return _client(http).post(f"{REST_BASE}/pods/{pod_id}/action",
                              json={"action": action},
                              headers=_headers(key))


def _try_entry(http, key, entry, known):
    """Tenta ligar um elo da cadeia (retomar ou criar).
    Retorna (ok, pod_id, price, capacity, detail)."""
    pod = known.get(entry["key"])
    if pod:
        if _pod_state(pod) in ("ready", "starting"):
            return True, pod["id"], pod.get("cost") or entry["price"], \
                False, f"{_entry_label(entry)} já estava ligada."
        r = _action(http, key, pod["id"], "start")
        if r.status_code in (200, 201, 202):
            return True, pod["id"], pod.get("cost") or entry["price"], \
                False, (f"Retomando {_entry_label(entry)} "
                        "(volume/modelos preservados).")
        LOG.error("RunPod recusou retomar %s: %s %s", entry["label"],
                  r.status_code, r.text[:500])
        return False, pod["id"], entry["price"], \
            _is_capacity_error(r.text), \
            f"RunPod respondeu {r.status_code}: {r.text[:300]}"
    # Criar Pod novo: reconfere preço no catálogo e respeita o teto.
    price = _catalog_price(http, key, entry["id"])
    if price is None:
        price = entry["price"]
    if price > PRICE_CAP_USD_HOUR:
        LOG.error("%s a US$ %.2f/h acima do teto US$ %.2f/h; pulando",
                  entry["label"], price, PRICE_CAP_USD_HOUR)
        return False, None, price, True, \
            (f"{entry['label']} a US$ {price:.2f}/h passa do teto de "
             f"US$ {PRICE_CAP_USD_HOUR:.2f}/h; pulando.")
    body = {
        "name": entry["name"],
        "cloud": "COMMUNITY",
        "gpu": {"id": entry["id"], "count": 1,
                "minCudaVersion": entry["min_cuda"]},
        "image": entry["image"],
        "disk": 50,
        "mounts": {"persistent": {"size": 100, "path": "/workspace"}},
        "ports": ["8000/http", "8188/http", "8888/http", "22/tcp"],
        "env": {"COMFYUI_URL": "http://127.0.0.1:8188",
                "BEYOND_PUBLIC_TUNNEL": "1"},
        # args SIMPLES: o args longo com aspas aninhadas foi recusado
        # com 400 pela API em 13 dez 2026; a instalação automática é
        # feita pelo auxiliar (_aux_install) via /exec.
        "args": "bash -lc 'sleep infinity'",
    }
    _set_stage("creating",
               f"Criando Pod {_entry_label(entry)} "
               f"(US$ {price:.2f}/h)…")
    r = _client(http).post(f"{REST_BASE}/pods", json=body,
                           headers=_headers(key))
    if r.status_code in (200, 201, 202):
        return True, r.json().get("id"), price, False, \
            (f"Pod {_entry_label(entry)} criado. O auxiliar está "
             "instalando a versão forte automaticamente; acompanhe as "
             "etapas no app.")
    LOG.error("RunPod recusou criar %s: %s %s", entry["label"],
              r.status_code, r.text[:500])
    return False, None, price, \
        _is_capacity_error(r.text) or r.status_code in (400, 409, 503), \
        f"RunPod respondeu {r.status_code}: {r.text[:300]}"


def _activate(http, entry, pod_id, price, detail):
    _record_active(entry, pod_id, price)
    _set_stage("starting", detail)
    if http is None:  # produção: auxiliar instala/sobe a versão forte
        _start_aux(pod_id)
    return {"ok": True, "state": "starting", "pod_id": pod_id,
            **_stage_fields(_load_state(), "starting"),
            "pod_url": f"https://{pod_id}-8000.proxy.runpod.net",
            "gpu": _entry_label(entry), "reserve": entry["reserve"],
            "price_usd_hour": price, "detail": detail}


def _fallback_chain(http=None, primary_attempts_left=2, sleep_s=30,
                    rounds=8, round_sleep_s=240):
    for round_no in range(rounds if http is None else 1):
        result = _chain_round(http, primary_attempts_left, sleep_s)
        if result.get("ok") or http is not None:
            return result
        if round_no < rounds - 1:
            _set_stage("starting",
                       "Community sem GPU livre agora em toda a cadeia; "
                       f"nova rodada em {round_sleep_s // 60} min "
                       f"({round_no + 2}/{rounds}). Nada cobrando "
                       "enquanto não ligar.", 15)
            time.sleep(round_sleep_s)
            primary_attempts_left = 1
    return result


def _chain_round(http=None, primary_attempts_left=2, sleep_s=30):
    """4090 sem GPU livre -> tenta de novo curto -> reservas em ordem.
    Para na primeira que ligar; nunca dois Pods ligados ao mesmo tempo
    (a cadeia só avança com o elo anterior recusado/desligado)."""
    key = api_key()
    primary = GPU_CHAIN[0]
    for attempt in range(primary_attempts_left):
        if sleep_s:
            time.sleep(sleep_s)
        try:
            known = _known_pods(http, key)
            ok, pod_id, price, capacity, detail = _try_entry(
                http, key, primary, known)
        except Exception:
            LOG.exception("fallback: tentativa na 4090 falhou")
            continue
        if ok:
            return _activate(http, primary, pod_id, price, detail)
        if not capacity:
            break
        _set_stage("starting",
                   "RTX 4090 sem GPU livre no host; tentando de novo "
                   f"({attempt + 2}/{PRIMARY_ATTEMPTS})…", 15)
    last_detail = ""
    for entry in GPU_CHAIN[1:]:
        known0 = _known_pods(http, key) if http is None else {}
        cand0 = known0.get(entry["key"])
        broken = _load_state().get("broken_pods") or {}
        if cand0 and time.time() - broken.get(cand0["id"], 0) < 86400:
            LOG.warning("pulando %s: Pod %s com CUDA quebrado "
                        "nas últimas 24h", entry["label"], cand0["id"])
            continue
        _set_stage("starting",
                   f"RTX 4090 sem GPU livre, tentando reserva mais "
                   f"avançada: {entry['label']} "
                   f"(US$ {entry['price']:.2f}/h)…", 20)
        try:
            known = _known_pods(http, key)
            # segurança: se algo ligou nesse meio-tempo, não liga outro
            for e in GPU_CHAIN:
                cand = known.get(e["key"])
                if cand and _pod_state(cand) in ("ready", "starting"):
                    return _activate(http, e, cand["id"],
                                     cand.get("cost") or e["price"],
                                     f"{_entry_label(e)} já estava ligada.")
            ok, pod_id, price, capacity, detail = _try_entry(
                http, key, entry, known)
        except Exception as e:
            LOG.exception("fallback: reserva %s falhou", entry["label"])
            last_detail = str(e)[:200]
            continue
        if ok:
            result = _activate(
                http, entry, pod_id, price,
                f"RTX 4090 sem GPU livre; usando reserva mais avançada "
                f"{entry['label']} (US$ {price:.2f}/h). " + detail)
            if http is not None:
                return result
            if _wait_ready(pod_id):
                return result
            LOG.error("reserva %s não ficou pronta; desligando e "
                      "tentando a próxima", entry["label"])
            state = _load_state()
            broken = state.get("broken_pods") or {}
            broken[pod_id] = time.time()
            state["broken_pods"] = broken
            _save_state(state)
            try:
                _action(None, key, pod_id, "stop")
            except Exception:
                pass
            last_detail = (f"{entry['label']} ligou mas não ficou "
                           "pronta (ComfyUI/CUDA); desligada.")
            continue
        last_detail = detail
        LOG.warning("reserva %s não ligou: %s", entry["label"], detail)
    _set_stage("error",
               "Nenhuma GPU da cadeia liberou (" +
               ", ".join(e["label"] for e in GPU_CHAIN) +
               "). Toque Ligar de novo mais tarde; nada foi "
               "cobrado enquanto não ligar.")
    return {"ok": False, "state": "error", "stage": "error",
            "stage_label": STAGES["error"][0], "progress_pct": None,
            "detail": "Nenhuma GPU liberou agora. " + last_detail}


def _wait_ready(pod_id, timeout_s=1500):
    """Espera a etapa virar ready (backend+ComfyUI) ou error."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        stage = _load_state().get("stage")
        if stage == "ready":
            return True
        if stage == "error":
            return False
        time.sleep(10)
    _set_stage("error", "Reserva demorou demais para ficar pronta.")
    return False


_fallback_thread = None


def _start_fallback():
    global _fallback_thread
    if _fallback_thread and _fallback_thread.is_alive():
        return
    _fallback_thread = threading.Thread(
        target=_fallback_chain, daemon=True, name="gpu-fallback")
    _fallback_thread.start()


def start(http=None):
    """Liga pela cadeia: 4090 primeiro; sem GPU livre, reserva mais
    avançada. Idempotente e serializado: repetir (retry do app) nunca
    cria dois Pods nem liga dois ao mesmo tempo."""
    with _ACTION_LOCK:
        return _start_locked(http)


def _start_locked(http=None):
    key = api_key()
    if not key:
        return {"ok": False, "state": "no_key",
                "instructions": NO_KEY_INSTRUCTIONS}
    try:
        known = _known_pods(http, key)
        _remember_known(known)
        for entry in GPU_CHAIN:  # algo já ligado? retorna ele
            pod = known.get(entry["key"])
            if pod and _pod_state(pod) in ("ready", "starting"):
                if http is None and not _pod_health(http, pod["id"]):
                    _record_active(entry, pod["id"],
                                   pod.get("cost") or entry["price"])
                    _start_aux(pod["id"])
                return {"ok": True, "state": _pod_state(pod),
                        "pod_id": pod["id"],
                        **_stage_fields(_load_state(), "starting"),
                        "gpu": _entry_label(entry),
                        "reserve": entry["reserve"],
                        "price_usd_hour": pod.get("cost") or entry["price"],
                        "detail": f"{_entry_label(entry)} já estava ligada."}
        primary = GPU_CHAIN[0]
        ok, pod_id, price, capacity, detail = _try_entry(
            http, key, primary, known)
        if ok:
            return _activate(http, primary, pod_id, price, detail)
        if not capacity:
            _set_stage("error", detail)
            return {"ok": False, "state": "error", "stage": "error",
                    "stage_label": STAGES["error"][0],
                    "progress_pct": None, "detail": detail}
        # Host da 4090 sem GPU livre: cadeia de fallback.
        _set_stage("starting",
                   "RTX 4090 sem GPU livre no host; tentando de novo e, "
                   "se não liberar, reserva mais avançada…", 15)
        if http is not None:  # testes: cadeia síncrona, sem espera
            return _fallback_chain(http=http, primary_attempts_left=2,
                                   sleep_s=0)
        _start_fallback()
        return {"ok": True, "state": "starting", "pod_id": pod_id,
                **_stage_fields(_load_state(), "starting"),
                "gpu": _entry_label(primary), "reserve": False,
                "price_usd_hour": price,
                "detail": "A RTX 4090 está sem GPU livre neste host. O "
                          "auxiliar tenta de novo por ~90 s e, se não "
                          "liberar, liga uma reserva mais avançada "
                          "(RTX 5090 US$ 0,69/h). Nada é cobrado "
                          "enquanto não ligar."}
    except Exception as e:
        return {"ok": False, "state": "error", "detail": str(e)[:300]}


def stop(http=None):
    """Desliga (stop) qualquer Pod do Beyond ligado. Nunca terminate:
    volumes e modelos ficam para a próxima ligação."""
    with _ACTION_LOCK:
        return _stop_locked(http)


def _stop_locked(http=None):
    key = api_key()
    if not key:
        return {"ok": False, "state": "no_key",
                "instructions": NO_KEY_INSTRUCTIONS}
    state = _load_state()
    seconds, cost = _session(state)
    stopped = []
    try:
        known = _known_pods(http, key)
        if not known:
            return {"ok": True, "state": "off",
                    "detail": "Nenhum Pod existe."}
        for entry in GPU_CHAIN:
            pod = known.get(entry["key"])
            if not pod or _pod_state(pod) == "off":
                continue
            r = _action(http, key, pod["id"], "stop")
            if r.status_code not in (200, 201, 202, 204):
                return {"ok": False, "state": "error",
                        "detail": f"RunPod respondeu {r.status_code}: "
                                  f"{r.text[:300]}"}
            stopped.append(pod["id"])
    except Exception as e:
        return {"ok": False, "state": "error", "detail": str(e)[:300]}
    state.update({"started_at": None, "last_action": "stop",
                  "last_session_seconds": seconds,
                  "last_session_cost_usd": cost})
    _save_state(state)
    _set_stage("off", "GPU desligada pelo app.")
    if not stopped:
        return {"ok": True, "state": "off",
                "pod_id": state.get("pod_id"),
                "detail": "GPU já estava desligada."}
    return {"ok": True, "state": "off", "pod_id": stopped[0],
            "session_seconds": seconds, "session_cost_usd": cost,
            "detail": f"GPU desligada. Sessão de {seconds // 60} min, "
                      f"custo estimado US$ {cost:.2f}. Volumes "
                      "preservados."}


def _start_aux(pod_id):
    global _aux_thread
    if _aux_thread and _aux_thread.is_alive():
        return
    _aux_thread = threading.Thread(target=_aux_install, args=(pod_id,),
                                   daemon=True, name="gpu-aux-install")
    _aux_thread.start()


def _tunnel_url():
    try:
        return (config.DATA_DIR / "tunnel-url.txt").read_text().strip()
    except Exception:
        return os.getenv("BEYOND_TUNNEL_URL", "")


def _aux_install(pod_id):
    """Auxiliar de ligação: instala a versão forte no volume (1ª vez)
    e sobe backend+ComfyUI, atualizando stage/progress para o app."""
    key = api_key()
    try:
        # espera o contêiner aceitar exec
        for _ in range(60):
            try:
                out = _exec(None, key, pod_id, "echo ok", timeout=10)
                if "ok" in (out.get("stdout") or ""):
                    break
            except Exception:
                time.sleep(10)
        else:
            _set_stage("error", "Pod não respondeu para instalação.")
            return
        if _pod_health(None, pod_id) and _comfy_health(None, pod_id):
            _set_stage("ready")
            return
        check = _exec(None, key, pod_id,
                      "test -x /workspace/beyond-studio-ai/scripts/"
                      "pod_entrypoint.sh && test -d /workspace/ComfyUI "
                      "&& echo INSTALADO || echo FALTA")
        installed = "INSTALADO" in (check.get("stdout") or "")
        if not installed:
            _set_stage("installing",
                       "Baixando o pacote do Beyond e instalando no volume…")
            url = _tunnel_url()
            if not url:
                _set_stage("error", "URL do controlador desconhecida.")
                return
            pkg = f"{url}/api/gpu/package?token={package_token()}"
            cmd = (
                "cd /workspace && curl -fsSL -o beyond.zip "
                f"'{pkg}' && rm -rf beyond-tmp && mkdir beyond-tmp && "
                "python3 -m zipfile -e beyond.zip beyond-tmp && "
                "SRC=beyond-tmp; test -f $SRC/scripts/deploy_pod.sh || "
                "SRC=beyond-tmp/beyond-studio-ai; ls $SRC && "
                "nohup bash $SRC/scripts/deploy_pod.sh "
                "> /workspace/deploy.log 2>&1 & echo DEPLOY_INICIADO")
            out = _exec(None, key, pod_id, cmd, timeout=25)
            LOG.info("deploy iniciado: %s", (out.get("stdout") or "")[:200])
            # acompanha o deploy pelo log
            for _ in range(240):  # até ~40 min
                time.sleep(10)
                tail = _exec(None, key, pod_id,
                             "tail -c 600 /workspace/deploy.log 2>/dev/null; "
                             "pgrep -f '[d]eploy_pod.sh' >/dev/null && echo RODANDO "
                             "|| echo PAROU", timeout=15)
                txt = tail.get("stdout") or ""
                if "Modelos Wan" in txt or "baixando:" in txt:
                    _set_stage("downloading_models",
                               "Baixando Wan 2.2 + FLUX para o volume…")
                if "PAROU" in txt:
                    break
            check = _exec(None, key, pod_id,
                          "test -d /workspace/ComfyUI && echo OK || echo FALTA")
            if "OK" not in (check.get("stdout") or ""):
                _set_stage("error", "Instalação não completou; veja "
                                    "/workspace/deploy.log no Pod.")
                return
        # .env do Pod: mesmo login do controlador + chaves do servidor
        env = {}
        if ENV_FILE.exists():
            for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1); env[k.strip()] = v.strip()
        pod_env = {
            "BEYOND_ADMIN_EMAIL": env.get("BEYOND_ADMIN_EMAIL",
                                          "teilon@beyond.local"),
            "BEYOND_ADMIN_PASSWORD": env.get("BEYOND_ADMIN_PASSWORD",
                                             "beyond-4ee7fb"),
            "PIXABAY_API_KEY": env.get("PIXABAY_API_KEY", ""),
            "RUNPOD_API_KEY": key, "RUNPOD_POD_ID": pod_id,
            # Auto-stop desligado no Pod: ele disparava ao fim da fila
            # durante a própria instalação/retomada e derrubava o Pod
            # antes do auxiliar declarar "pronta" (visto 13 dez). Quem
            # desliga é o usuário no app (1 toque) / controlador.
            "RUNPOD_AUTO_STOP": "0",
            "COMFYUI_URL": "http://127.0.0.1:8188",
            "TTS_COMMAND": ("/workspace/beyond-studio-ai/.venv/bin/python "
                            "/workspace/beyond-studio-ai/scripts/tts_kokoro.py "
                            "{text_file} {out_file} {voice} {duration}"),
            "MUSIC_COMMAND": ("/workspace/beyond-studio-ai/.venv/bin/python "
                              "/workspace/beyond-studio-ai/scripts/music_stock.py "
                              "{mood} {duration} {out_file}"),
            "BEYOND_PUBLIC_TUNNEL": "1"}
        lines = "\n".join(f"{k}={v}" for k, v in pod_env.items() if v)
        _exec(None, key, pod_id,
              "cat > /workspace/beyond-studio-ai/.env <<'ENVEOF'\n"
              + lines + "\nENVEOF\necho ENV_OK", timeout=15)
        # sincroniza código atual do controlador (preserva .env/data)
        url = _tunnel_url()
        if url:
            try:
                pkg = f"{url}/api/gpu/package?token={package_token()}"
                _exec(None, key, pod_id,
                      "cd /workspace && curl -fsSL -o beyond.zip "
                      f"'{pkg}' && rm -rf beyond-tmp && mkdir beyond-tmp && "
                      "python3 -m zipfile -e beyond.zip beyond-tmp && "
                      "SRC=beyond-tmp; test -d $SRC/backend || "
                      "SRC=beyond-tmp/beyond-studio-ai; "
                      "cp -a $SRC/backend $SRC/scripts "
                      "$SRC/frontend $SRC/workflows "
                      "beyond-studio-ai/ 2>/dev/null; echo SYNC_OK",
                      timeout=25)
            except Exception:
                LOG.warning("sync de código para o Pod falhou; seguindo")
        _set_stage("starting", "Subindo backend + ComfyUI no Pod…", 85)
        _exec(None, key, pod_id,
              "cd /workspace/beyond-studio-ai && mkdir -p data/logs && "
              "pgrep -f '[u]vicorn backend.app.main' >/dev/null || "
              "nohup bash scripts/pod_entrypoint.sh "
              "> data/logs/entrypoint.log 2>&1 & echo SUBINDO", timeout=15)
        for _ in range(60):
            if _pod_health(None, pod_id):
                break
            time.sleep(10)
        else:
            _set_stage("error", "Backend do Pod não respondeu na porta 8000.")
            return
        # ComfyUI/CUDA: sem isso a GPU não gera nada neste host.
        for attempt in range(3):
            if _comfy_health(None, pod_id):
                _set_stage("ready", "Versão forte no ar. Gere pelo app!")
                return
            try:
                _exec(None, key, pod_id,
                      "pgrep -f '[m]ain.py.*8188' >/dev/null || "
                      "(cd /workspace/ComfyUI && nohup "
                      "/workspace/comfy-venv/bin/python main.py "
                      "--listen 0.0.0.0 --port 8188 > "
                      "/workspace/beyond-studio-ai/data/logs/comfyui.log "
                      "2>&1 &); echo COMFY_TENTANDO", timeout=15)
            except Exception:
                pass
            for _ in range(12):
                if _comfy_health(None, pod_id):
                    _set_stage("ready",
                               "Versão forte no ar. Gere pelo app!")
                    return
                time.sleep(10)
        _set_stage("error", "ComfyUI/CUDA não subiu neste host "
                            "(GPU inutilizável aqui).")
    except Exception as e:
        LOG.exception("auxiliar de instalação falhou")
        _set_stage("error", f"Auxiliar falhou: {str(e)[:200]}")


