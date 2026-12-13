#!/usr/bin/env bash
# Deploy da "versão forte" DENTRO do Pod GPU (rodar 1x, no terminal/
# Jupyter do Pod, com o zip do projeto enviado para /workspace):
#   cd /workspace && unzip -o beyond-studio-ai.zip -d beyond-studio-ai-tmp
#   bash beyond-studio-ai-tmp/scripts/deploy_pod.sh
# Instala no volume persistente: backend Beyond completo (porta 8000,
# é nele que o app Android conecta com a GPU ligada) + ComfyUI com
# Wan 2.2/FLUX (scripts/setup_pod.sh). Idempotente.
set -eu
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST=/workspace/beyond-studio-ai
if [ "$SRC" != "$DEST" ]; then
  mkdir -p "$DEST"
  cp -a "$SRC"/. "$DEST"/
fi
cd "$DEST"

echo "== GPU =="
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || true

echo "== ffmpeg (editor monta o vídeo final; estático no volume) =="
if [ ! -x /workspace/bin/ffmpeg ] || [ ! -x /workspace/bin/ffprobe ]; then
  mkdir -p /workspace/bin
  curl -fsSL https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz \
    | tar -xJ -C /tmp && cp /tmp/ffmpeg-*-amd64-static/ffmpeg \
      /tmp/ffmpeg-*-amd64-static/ffprobe /workspace/bin/ \
    || { apt-get update -qq && apt-get install -y -qq ffmpeg; }
fi
export PATH="/workspace/bin:$PATH"

echo "== Backend Beyond (venv + dependências) =="
python3 -m venv .venv 2>/dev/null || true
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

echo "== Voz Kokoro (narração pt-BR/en-US) =="
mkdir -p models
[ -f models/kokoro-v1.0.onnx ] || curl -fsSL -o models/kokoro-v1.0.onnx \
  https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
[ -f models/voices-v1.0.bin ] || curl -fsSL -o models/voices-v1.0.bin \
  https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin

echo "== ComfyUI =="
if [ ! -d /workspace/ComfyUI ]; then
  git clone --depth 1 https://github.com/comfyanonymous/ComfyUI /workspace/ComfyUI
  pip install -q -r /workspace/ComfyUI/requirements.txt
fi
# ComfyUI atual exige torch 2.8 (comfy_kitchen usa list[int] em
# custom_op); imagem cuda12.4 traz torch 2.4 e o ComfyUI nem sobe.
# Upgrade cu126: roda em driver CUDA 12.6 (host Community típico).
# Blackwell (RTX 5090/5080, GPU reserva) exige cu128 — cu126 não tem
# kernel sm_120 e a placa nem é enxergada.
GPU_NAME="$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null || true)"
case "$GPU_NAME" in
  *5090*|*5080*|*Blackwell*) TORCH_INDEX=cu128 ;;
  *) TORCH_INDEX=cu126 ;;
esac
echo "torch index: $TORCH_INDEX (GPU: ${GPU_NAME:-desconhecida})"
if [ ! -x /workspace/comfy-venv/bin/python ]; then
  python3 -m venv --system-site-packages /workspace/comfy-venv
fi
/workspace/comfy-venv/bin/pip install -q -U "torch==2.8.0" "torchvision==0.23.0" \
  --index-url "https://download.pytorch.org/whl/$TORCH_INDEX"
/workspace/comfy-venv/bin/pip install -q -r /workspace/ComfyUI/requirements.txt

echo "== Modelos Wan 2.2 + FLUX (setup_pod.sh) =="
COMFYUI_DIR=/workspace/ComfyUI bash scripts/setup_pod.sh

cat <<'EOF'

Pronto. Para subir agora (e a cada start do Pod o entrypoint faz isso):
  bash /workspace/beyond-studio-ai/scripts/pod_entrypoint.sh

O app Android descobre a URL pelo controlador:
  https://{podId}-8000.proxy.runpod.net  (backend completo)
  https://{podId}-8188.proxy.runpod.net  (ComfyUI, debug)
Dados/produções/modelos vivem no volume /workspace: parar o Pod
(stop) preserva tudo; terminate apaga — o app nunca faz terminate.
EOF
