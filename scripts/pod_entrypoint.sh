#!/usr/bin/env bash
# Entrypoint do Pod GPU ("versão forte"): sobe ComfyUI + backend Beyond
# completo no Pod. Chamado automaticamente a cada start do Pod (via
# dockerStartCmd) quando o projeto já está no volume /workspace.
# Portas (proxy do RunPod): 8000 = backend/app, 8188 = ComfyUI.
set -u
cd /workspace/beyond-studio-ai || { echo "projeto não está no volume"; sleep infinity; }
mkdir -p data/logs

# ComfyUI (instalado pelo deploy_pod.sh no volume)
export PATH="/workspace/bin:$PATH"
COMFYUI_DIR="${COMFYUI_DIR:-/workspace/ComfyUI}"
# venv do ComfyUI no volume: torch 2.8 sobrevive a stop/start
COMFY_PY=/workspace/comfy-venv/bin/python
[ -x "$COMFY_PY" ] || COMFY_PY=python3
if [ -d "$COMFYUI_DIR" ] && ! pgrep -f "[m]ain.py.*8188" >/dev/null; then
  (cd "$COMFYUI_DIR" && nohup "$COMFY_PY" main.py --listen 0.0.0.0 --port 8188 \
     > /workspace/beyond-studio-ai/data/logs/comfyui.log 2>&1 &)
  echo "ComfyUI subindo na 8188"
fi

export COMFYUI_URL="${COMFYUI_URL:-http://127.0.0.1:8188}"
export BEYOND_PUBLIC_TUNNEL=1
# auto-stop ao fim da fila (precisa RUNPOD_API_KEY/POD_ID no .env do Pod)
# Auto-stop desligado por padrão: disparava ao fim da fila e derrubava
# o Pod antes de baixar o vídeo / durante a retomada (13 dez). Quem
# desliga é o usuário no app ou o controlador.
export RUNPOD_AUTO_STOP="${RUNPOD_AUTO_STOP:-0}"
echo "Backend Beyond (versão forte) na porta 8000 — GPU: $(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null || echo '?')"
exec .venv/bin/uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
