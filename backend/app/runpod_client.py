"""Cliente RunPod mínimo: PARAR o Pod ao fim da produção (nunca encerrar).

API pública (docs RunPod, conferido em 12 dez 2026):
- REST v2: POST https://api.runpod.io/v2/pods/{id}/action {"action":"stop"}
  com header Authorization: Bearer <RUNPOD_API_KEY>.
- GraphQL (fallback): mutation { podStop(input:{podId:"..."}) { id desiredStatus } }
  em https://api.runpod.io/graphql, mesmo header Bearer.

Sem RUNPOD_API_KEY/RUNPOD_POD_ID a função fica desativada e apenas avisa.
A chave nunca é hardcoded nem registrada em log. NÃO existe função de
terminate aqui de propósito: encerrar apaga volume/disco e modelos.
"""
import os
import httpx

REST_BASE = "https://api.runpod.io/v2"
GRAPHQL_URL = "https://api.runpod.io/graphql"


def _headers(api_key):
    return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}


def stop_pod(pod_id, api_key, http=None):
    """Para o Pod (stop). Retorna dict com ok/detail; nunca levanta por HTTP."""
    if not api_key:
        return {"ok": False, "detail": "RUNPOD_API_KEY não definida; auto-stop desativado"}
    if not pod_id:
        return {"ok": False, "detail": "RUNPOD_POD_ID não definido; auto-stop desativado"}
    client = http or httpx.Client(trust_env=False, timeout=30)
    try:
        r = client.post(f"{REST_BASE}/pods/{pod_id}/action",
                        json={"action": "stop"}, headers=_headers(api_key))
        if r.status_code in (200, 201, 202, 204):
            return {"ok": True, "detail": f"Pod {pod_id} parado via REST v2"}
        if r.status_code not in (404, 405):
            return {"ok": False, "detail": f"REST v2 respondeu {r.status_code}: {r.text[:200]}"}
        # Fallback GraphQL para contas/rotas sem REST v2.
        query = ('mutation { podStop(input: {podId: "%s"}) '
                 '{ id desiredStatus } }' % pod_id)
        r = client.post(GRAPHQL_URL, json={"query": query}, headers=_headers(api_key))
        if r.status_code == 200 and "errors" not in r.text:
            return {"ok": True, "detail": f"Pod {pod_id} parado via GraphQL podStop"}
        return {"ok": False, "detail": f"GraphQL respondeu {r.status_code}: {r.text[:200]}"}
    except Exception as e:  # rede fora etc.: avisa, não derruba a produção
        return {"ok": False, "detail": f"Falha ao parar o Pod: {e}"}


def auto_stop_status():
    enabled = os.getenv("RUNPOD_AUTO_STOP", "") == "1"
    has_key = bool(os.getenv("RUNPOD_API_KEY", ""))
    has_pod = bool(os.getenv("RUNPOD_POD_ID", ""))
    return {"enabled": enabled, "api_key_configured": has_key,
            "pod_id_configured": has_pod,
            "ready": enabled and has_key and has_pod}


def maybe_auto_stop(active_productions=0, http=None):
    """Para o Pod se auto-stop ligado e nenhuma produção GPU ativa."""
    status = auto_stop_status()
    if not status["enabled"]:
        return {"ok": False, "detail": "RUNPOD_AUTO_STOP desligado (defina =1 para ligar)"}
    if active_productions > 0:
        return {"ok": False,
                "detail": f"{active_productions} produção(ões) ativa(s); Pod mantido ligado"}
    return stop_pod(os.getenv("RUNPOD_POD_ID", ""), os.getenv("RUNPOD_API_KEY", ""), http=http)
