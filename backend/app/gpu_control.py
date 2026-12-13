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
        return {**base, "state": "no_key", **_stage_fields({}, "no_key"),
                "instructions": NO_KEY_INSTRUCTIONS,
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
        return {**base, "state": "off", **_stage_fields({}, "off"), "pod_id": None, "pod_url": None,
                "comfyui_url": None, "session_seconds": 0,
                "session_cost_usd": 0.0, "balance_usd": _balance(http, key),
                "detail": "GPU desligada. Nenhum Pod do Beyond criado ainda; "
                          "Ligar cria o Pod Community RTX 4090 com volume "
                          "persistente em /workspace."}
    st = _pod_state(pod)
    state = _load_state()
    if st == "off" and state.get("stage") == "starting" and \
            globals().get("_retry_thread") is not None and \
            _retry_thread.is_alive():
        st = "starting"  # auxiliar tentando retomar (host sem GPU livre)
    pod_id = pod.get("id")
    if http is None and st in ("ready", "starting") and pod_id:
        if _pod_health(http, pod_id):
            st = "ready"
            if state.get("stage") != "ready":
                state = _set_stage("ready", "Versão forte no ar no Pod.")
        elif state.get("stage") in ("installing", "downloading_models",
                                    "creating"):
            st = "starting"
        else:
            st = "starting"
            state = {**state, **_stage_fields(state, "starting")}
    seconds, cost = _session(state) if st in ("ready", "starting") else (0, 0.0)
    return {**base, "state": st, "pod_id": pod_id,
            **(_stage_fields({}, "off") if st == "off" else
               _stage_fields(state, {"ready": "ready",
                                     "starting": "starting"}[st])),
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
            if http is None and not _pod_health(http, pod["id"]):
                _start_aux(pod["id"])
            return {"ok": True, "state": _pod_state(pod), "pod_id": pod["id"],
                    **_stage_fields(_load_state(), "starting"),
                    "detail": "GPU já estava ligada."}
        if pod:
            r = _action(http, key, pod["id"], "start")
            if r.status_code not in (200, 201, 202):
                LOG.error("RunPod recusou retomar Pod: %s %s",
                          r.status_code, r.text[:500])
                if "not enough free GPUs" in r.text:
                    # Host Community sem GPU livre agora (o 400 que o
                    # usuário viu). Auxiliar tenta de novo sozinho.
                    _set_stage("starting",
                               "Host sem GPU livre agora; tentando de "
                               "novo automaticamente…", 15)
                    if http is None:
                        _start_retry(pod["id"])
                    return {"ok": True, "state": "starting",
                            "pod_id": pod["id"],
                            **_stage_fields(_load_state(), "starting"),
                            "detail": "A RunPod está sem GPU livre neste "
                                      "host agora. O auxiliar vai tentar "
                                      "de novo sozinho por alguns minutos; "
                                      "nada é cobrado enquanto não ligar."}
                _set_stage("error", f"RunPod respondeu {r.status_code}")
                return {"ok": False, "state": "error", "stage": "error",
                        "stage_label": STAGES["error"][0],
                        "progress_pct": None,
                        "detail": f"RunPod respondeu {r.status_code}: {r.text[:300]}"}
            pod_id = pod["id"]
            detail = "Retomando o Pod existente (volume/modelos preservados)."
        else:
            body = {
                "name": POD_NAME,
                "cloud": "COMMUNITY",
                "gpu": {"id": GPU_TYPE, "count": 1,
                        "minCudaVersion": "12.4"},
                "image": IMAGE,
                "disk": 50,
                "mounts": {"persistent": {"size": 100, "path": "/workspace"}},
                "ports": ["8000/http", "8188/http", "8888/http", "22/tcp"],
                "env": {"COMFYUI_URL": "http://127.0.0.1:8188",
                        "BEYOND_PUBLIC_TUNNEL": "1"},
                # args SIMPLES: o args longo com aspas aninhadas foi
                # recusado com 400 pela API em 13 dez 2026; a instalação
                # automática é feita pelo auxiliar (_aux_install) via
                # /exec, sem depender do comando de boot.
                "args": "bash -lc 'sleep infinity'",
            }
            _set_stage("creating")
            r = _client(http).post(f"{REST_BASE}/pods", json=body,
                                   headers=_headers(key))
            if r.status_code not in (200, 201, 202):
                LOG.error("RunPod recusou criar Pod: %s %s",
                          r.status_code, r.text[:500])
                _set_stage("error", f"RunPod respondeu {r.status_code}")
                return {"ok": False, "state": "error", "stage": "error",
                        "stage_label": STAGES["error"][0],
                        "progress_pct": None,
                        "detail": f"RunPod respondeu {r.status_code}: {r.text[:300]}"}
            pod_id = r.json().get("id")
            detail = ("Pod Community criado. O auxiliar está instalando "
                      "a versão forte automaticamente; acompanhe as etapas "
                      "no app.")
    except Exception as e:
        return {"ok": False, "state": "error", "detail": str(e)[:300]}
    state = _load_state()
    state.update({"pod_id": pod_id, "started_at": time.time(),
                  "last_action": "start"})
    _save_state(state)
    if pod_id:
        _write_env("RUNPOD_POD_ID", pod_id)
        _set_stage("starting", detail)
        if http is None:  # produção: auxiliar instala/sobe a versão forte
            _start_aux(pod_id)
    return {"ok": True, "state": "starting", "pod_id": pod_id,
            **_stage_fields(_load_state(), "starting"),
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
        if _pod_health(None, pod_id):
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
                "ls beyond-tmp && "
                "nohup bash beyond-tmp/scripts/deploy_pod.sh "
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
            "RUNPOD_AUTO_STOP": "1",
            "COMFYUI_URL": "http://127.0.0.1:8188",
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
                      "cp -a beyond-tmp/backend beyond-tmp/scripts "
                      "beyond-tmp/frontend beyond-tmp/workflows "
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
                _set_stage("ready", "Versão forte no ar. Gere pelo app!")
                return
            time.sleep(10)
        _set_stage("error", "Backend do Pod não respondeu na porta 8000.")
    except Exception as e:
        LOG.exception("auxiliar de instalação falhou")
        _set_stage("error", f"Auxiliar falhou: {str(e)[:200]}")


_retry_thread = None


def _start_retry(pod_id):
    global _retry_thread
    if _retry_thread and _retry_thread.is_alive():
        return
    _retry_thread = threading.Thread(target=_retry_resume, args=(pod_id,),
                                     daemon=True, name="gpu-retry-resume")
    _retry_thread.start()


def _retry_resume(pod_id):
    """Retoma o Pod quando o host liberar GPU (até ~15 min)."""
    key = api_key()
    for attempt in range(30):
        time.sleep(30)
        try:
            pod = _find_pod(None, key)
            if pod and _pod_state(pod) in ("ready", "starting"):
                _start_aux(pod_id)
                return
            r = _action(None, key, pod_id, "start")
            LOG.info("retry retomar Pod (%d): %s", attempt + 1, r.status_code)
            if r.status_code in (200, 201, 202):
                state = _load_state()
                state.update({"pod_id": pod_id, "started_at": time.time()})
                _save_state(state)
                _set_stage("starting", "GPU liberou; ligando…", 25)
                _start_aux(pod_id)
                return
        except Exception:
            LOG.exception("retry de retomada falhou")
    _set_stage("error", "Host continuou sem GPU livre por 15 min. "
                        "Toque Ligar de novo mais tarde; nada foi cobrado.")
