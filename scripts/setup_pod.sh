#!/usr/bin/env bash
# Setup do Pod GPU do BEYOND STUDIO AI — rodar DENTRO do Pod (RunPod),
# no terminal/Jupyter, na próxima sessão. Idempotente: pula o que já existe.
#
# ANTES de ligar o Pod (checklist do console):
#   1. Community Cloud primeiro (RTX 4090 ~US$0,34/h vs Secure ~US$0,89/h).
#   2. VOLUME PERSISTENTE (network/instance volume) montado em /workspace —
#      sem volume, parar o Pod APAGA os modelos (aconteceu em 12 dez 2026).
#   3. Template oficial ComfyUI (CUDA 12.8). Disco/volume >= 100 GB
#      (Wan 5B ~18 GB + FLUX schnell ~30 GB + A14B opcional ~31 GB).
#
# Uso:  bash setup_pod.sh [--with-a14b] [--with-flux]
# Variáveis: COMFYUI_DIR (padrão: detecta /workspace/runpod-slim/ComfyUI,
# /workspace/ComfyUI, ~/ComfyUI), HF_TOKEN se algum repo pedir login.
set -u
WITH_A14B=0; WITH_FLUX=1
for arg in "$@"; do
  case "$arg" in
    --with-a14b) WITH_A14B=1 ;;
    --without-flux) WITH_FLUX=0 ;;
  esac
done

COMFYUI_DIR="${COMFYUI_DIR:-}"
if [ -z "$COMFYUI_DIR" ]; then
  for d in /workspace/runpod-slim/ComfyUI /workspace/ComfyUI "$HOME/ComfyUI" ./ComfyUI; do
    [ -d "$d/models" ] && COMFYUI_DIR="$d" && break
  done
fi
if [ -z "$COMFYUI_DIR" ]; then
  echo "ERRO: ComfyUI não encontrado. Defina COMFYUI_DIR=/caminho/ComfyUI" >&2; exit 1
fi
MODELS="$COMFYUI_DIR/models"
mkdir -p "$MODELS/diffusion_models" "$MODELS/vae" "$MODELS/text_encoders" "$MODELS/loras"
echo "== ComfyUI em $COMFYUI_DIR"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>/dev/null \
  || echo "AVISO: nvidia-smi indisponível (sem GPU?)"
python3 -c "import torch; print('torch', torch.__version__, 'cuda', torch.version.cuda)" 2>/dev/null \
  || echo "AVISO: torch não importável neste python"
df -h "$MODELS" | tail -1

fetch() {  # fetch <pasta> <url>
  local dest="$MODELS/$1/$(basename "$2")"
  if [ -s "$dest" ]; then echo "ok (já existe): $dest"; return 0; fi
  echo "baixando: $2"
  wget -q --show-progress -O "$dest.part" "$2" && mv "$dest.part" "$dest" \
    || { echo "FALHOU: $2" >&2; rm -f "$dest.part"; return 1; }
}

HF=https://huggingface.co
WAN22=$HF/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files
WAN21=$HF/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files

echo "== Wan 2.2 TI2V-5B (Apache-2.0) — motor principal validado"
fetch diffusion_models "$WAN22/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors"
fetch vae              "$WAN22/vae/wan2.2_vae.safetensors"
fetch text_encoders    "$WAN21/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"

if [ "$WITH_FLUX" = 1 ]; then
  echo "== FLUX.1-schnell (Apache-2.0) — keyframe por cena"
  fetch diffusion_models "$HF/Comfy-Org/flux1-schnell/resolve/main/flux1-schnell.safetensors"
  fetch text_encoders    "$HF/comfyanonymous/flux_text_encoders/resolve/main/t5xxl_fp8_e4m3fn.safetensors"
  fetch text_encoders    "$HF/comfyanonymous/flux_text_encoders/resolve/main/clip_l.safetensors"
  fetch vae              "$HF/black-forest-labs/FLUX.1-schnell/resolve/main/ae.safetensors"
fi

if [ "$WITH_A14B" = 1 ]; then
  echo "== Wan 2.2 A14B fp8 + LoRA LightX2V 4-steps (Apache-2.0)"
  echo "   ATENÇÃO: LightX2V só existe p/ A14B (par high/low), não p/ TI2V-5B."
  for f in high low; do
    fetch diffusion_models "$WAN22/diffusion_models/wan2.2_i2v_${f}_noise_14B_fp8_scaled.safetensors"
    fetch loras            "$WAN22/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_${f}_noise.safetensors"
  done
  fetch vae "$WAN21/vae/wan_2.1_vae.safetensors"  # A14B usa o VAE do Wan 2.1
fi

echo "== SageAttention (aceleração; falha aqui NÃO bloqueia a produção)"
if python3 -c "import sageattention" 2>/dev/null; then
  echo "ok: sageattention já instalado"
else
  pip install -q sageattention \
    && echo "ok: sageattention instalado (reinicie o ComfyUI com --use-sage-attention)" \
    || echo "AVISO: sageattention não instalou; seguir sem ele e medir depois"
fi

echo "== Checklist final"
for f in diffusion_models/wan2.2_ti2v_5B_fp16.safetensors vae/wan2.2_vae.safetensors \
         text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors; do
  [ -s "$MODELS/$f" ] && echo "  [x] $f" || echo "  [ ] FALTANDO: $f"
done
echo "Próximos passos: reiniciar o ComfyUI, conferir /models/* na API,"
echo "medir 1 cena preset profissional (meta ~254s) e 1 com SageAttention."
echo "Lembrete: ao terminar, PARAR o Pod (stop). Com volume, modelos persistem."
