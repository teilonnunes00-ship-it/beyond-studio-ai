# Ligando o ComfyUI + Wan 2.2 (motor de difusão)

O backend não inventa um workflow: ele usa o workflow **real da sua instalação**
do ComfyUI, exportado em formato API, com placeholders substituídos por cena.

## Passo a passo (worker com GPU NVIDIA)

1. Instale o ComfyUI e os modelos do Wan 2.2 TI2V-5B (template oficial do ComfyUI:
   *Video → Wan 2.2 TI2V-5B*). Em GPU de 8–12 GB use offloading; 24 GB é o confortável.
2. Rode o ComfyUI **só na rede interna** (ele não tem autenticação):
   `python main.py --listen 127.0.0.1 --port 8188`
3. No ComfyUI, monte/abra o workflow Wan, troque os valores por placeholders:
   - prompt positivo → `{{PROMPT}}`
   - prompt negativo → `{{NEGATIVE}}`
   - seed → `{{SEED}}` (número inteiro, sem aspas no JSON final)
   - largura/altura → `{{WIDTH}}` / `{{HEIGHT}}`
   - frames → `{{FRAMES}}`
   - prefixo do arquivo de saída → `{{FILENAME_PREFIX}}`
4. Exporte em **formato API** (menu Workflow → Export (API)) e salve como
   `workflows/wan22_api_workflow.json` (ou aponte `COMFYUI_WORKFLOW` para o arquivo).
5. Configure o backend: `COMFYUI_URL=http://127.0.0.1:8188` e escolha o motor
   "ComfyUI + Wan 2.2 (GPU)" ao criar a produção.

O backend envia `POST /prompt`, acompanha `GET /history/{prompt_id}` e baixa o
vídeo com `GET /view`. Se o ComfyUI estiver offline ou o workflow não existir,
a produção falha com a causa explícita — sem fingir geração.

## Consistência de personagem no workflow

Para séries, o workflow recomendado é: keyframe com FLUX.1-schnell usando a imagem
de referência do personagem (ficha em `characters.reference_notes`) → Wan I2V a partir
desse quadro. O prompt já chega com a ficha completa do personagem e seed fixo do elenco.

## Workflows versionados (12 dez 2026)
- `wan22_api_workflow.json` — T2V validado no Pod (placeholders de prompt,
  seed, tamanho de ENTRADA = metade da saída, frames, steps, cfg, sampler).
- `wan22_i2v_api_workflow.json` — mesmo grafo + `LoadImage`
  (`{{START_IMAGE}}`) ligado ao `start_image` do WanImageToVideo.
- `flux_keyframe_api_workflow.json` — FLUX.1-schnell (UNETLoader +
  DualCLIPLoader type flux + ae.safetensors, 4 steps, CFG 1).
  **Precisa validação na próxima sessão GPU** antes de uso em produção.
- Setup completo do Pod: `scripts/setup_pod.sh` (volume persistente +
  Community Cloud primeiro; sem volume, parar o Pod apaga os modelos).
