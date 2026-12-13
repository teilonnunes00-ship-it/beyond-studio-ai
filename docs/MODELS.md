# Avaliação de modelos (licença, hardware, papel no BEYOND STUDIO AI)

Pesquisa feita em 12 dez 2026. Licenças devem ser reconferidas no repositório oficial
antes de uso comercial — pesos e código podem ter licenças diferentes.

## Vídeo

| Modelo | Licença | Hardware | Papel escolhido |
|---|---|---|---|
| **Wan 2.2 TI2V-5B** | Apache-2.0 | ComfyUI: ~8 GB VRAM com offloading; script oficial: 24 GB | **Motor principal de entrada** (T2V+I2V, 720p) |
| **Wan 2.2 T2V/I2V-A14B** | Apache-2.0 | Oficial: 80 GB; fp8/offload reduz bastante | Render final de qualidade |
| Wan 2.2 S2V / Animate | Apache-2.0 | Alto | Diálogo com lip-sync / animação de personagem (fases futuras) |
| LTX-2.x | Pesos: licença própria, grátis abaixo de US$ 10 mi/ano de receita; código Apache-2.0 | 32–80 GB | Alternativa rápida; atenção ao teto de receita |
| HunyuanVideo 1.5 | Tencent Community: **não vale na UE/Reino Unido/Coreia do Sul**; teto de 100 mi MAU | 14 GB+ com offload | Não adotado como principal pelo risco territorial |

Fontes: Wan 2.2 Apache-2.0 e requisitos de VRAM
(https://ai-opensource.com/models/wan-2-2/ ·
https://pixelrope.com/blog/comfyui-wan-2-2);
LTX licença e hardware (https://ltx.io/blog/deploying-ltx-on-premise);
HunyuanVideo restrições (https://vramfarm.com/en/blog/hunyuan-video-gpu/).

**Decisão:** Wan 2.2 é o único com licença limpa (Apache-2.0, sem teto de receita nem
exclusão territorial) e qualidade de ponta entre os pesos abertos. Começar pelo TI2V-5B
(cabe em GPU de consumo), evoluir para A14B no render final.

## Imagem (keyframes e fichas de personagem)

- **FLUX.1-schnell** — Apache-2.0, rápido (1–4 passos). Keyframes e character sheets.
  Atenção: FLUX.1-dev é não-comercial; usar só o schnell.
- Qwen-Image (versões Apache-2.0) como alternativa; conferir a versão exata.

## Linguagem (roteiro e planejamento)

- **Qwen3** (ex. 8B/14B) — Apache-2.0, multilíngue com bom português, roda via Ollama
  ou vLLM. É o LLM padrão do Roteirista (`LLM_BASE_URL`/`LLM_MODEL`).

## Voz (TTS)

- **Kokoro-82M** — Apache-2.0 (código e pesos), inclui português brasileiro, roda em CPU.
  TTS padrão recomendado via `TTS_COMMAND`.
- Piper — motor GPL-3.0 e cada voz tem licença própria do dataset; usar só vozes com
  cadeia comercial limpa.
- Qwen3-TTS — Apache-2.0, com clonagem de voz; candidato para vozes fixas de personagem.

Fontes TTS: https://www.assemblyai.com/blog/free-open-source-text-to-speech ·
https://webdiga.com/local-text-to-speech-models/

## Orquestração e montagem

- **ComfyUI** — GPL-3.0, API headless (`POST /prompt`, `/history`, `/view`, WebSocket).
  Rodar como serviço interno, sem exposição pública (não tem autenticação).
  Fonte: https://andrewaltimit.github.io/Documentation/docs/ai-ml/comfyui-guide.html
- **FFmpeg** — montagem, legendas, normalização, QC via ffprobe.

## Equipe completa: um modelo por etapa (catálogo no código)

O catálogo vivo fica em `backend/app/models_catalog.py` e é exposto em
`GET /api/models` (e na interface), com disponibilidade **real** por máquina:
modelo sem workflow/comando configurado aparece como "aguardando setup".

| Etapa | Modelo | Licença | Papel |
|---|---|---|---|
| Roteiro | Qwen3 | Apache-2.0 | Roteirista/planejador |
| Keyframe | FLUX.1-schnell | Apache-2.0 | Quadro-chave com referência do personagem |
| Vídeo | Wan 2.2 | Apache-2.0 | Motor principal |
| Vídeo | LTX-2.x | Grátis < US$ 10 mi/ano | Rápido, áudio sincronizado |
| Vídeo | CogVideoX-2B | Apache-2.0 (só 2B) | Rascunho barato |
| Vídeo | SkyReels-V2 | Skywork Community | Planos longos contínuos |
| Vídeo | HunyuanVideo 1.5 | Tencent (exclui UE/UK/Coreia) | Alternativa onde permitido |
| Vídeo | Previz local | Código próprio | Storyboard sem GPU / fallback |
| Voz | Kokoro-82M | Apache-2.0 | Narração pt-BR padrão |
| Voz | Chatterbox | MIT (marca d'água na saída) | Clonagem de voz |
| Voz | Qwen3-TTS | Apache-2.0 | Voz expressiva/clonagem |
| Música | ACE-Step v1 3.5B | Apache-2.0 | Trilha original (MusicGen descartado: pesos CC-BY-NC) |
| Legenda | Whisper large-v3-turbo | MIT | Legendas automáticas + QC |
| Upscale | Real-ESRGAN | BSD-3-Clause | 720p → 1080p/4K |
| Interpolação | RIFE | MIT | 24 → 48/60 fps |

**Modo automático de vídeo:** a produção pode pedir `engine: "auto"` e o
pipeline escolhe o primeiro motor disponível na cadeia
Wan → LTX → CogVideoX → SkyReels → Hunyuan → Previz local, registrando a
escolha no diário dos agentes. Assim, rascunho roda no modelo barato,
render final no melhor, e nada trava por falta de GPU.

## Ligado nesta máquina (12 dez 2026)

- **Voz Kokoro-82M pt-BR** (`scripts/tts_kokoro.py`, vozes pf_dora/pm_alex/pm_santa) via `TTS_COMMAND` no `.env`; velocidade ajustada p/ caber na cena.
- **Whisper base CPU int8** (`scripts/whisper_srt.py`) via `WHISPER_COMMAND` — legendas automáticas/QC.
- **Roteirista Qwen3-1.7B GGUF Q8_0** via llama.cpp (`scripts/start_llm.sh`, porta 8081, `LLM_BASE_URL` no `.env`). Modelo pequeno: se o JSON vier inválido, cai p/ motor local e a origem fica registrada.
- **Trilha de banco livre** (`scripts/music_stock.py`, Openverse/Freesound CC comercial+modificação) via `MUSIC_COMMAND`, por clima da cena, com atribuição impressa.
- **Bancos gratuitos** (`backend/app/stock.py`, `GET /api/stock/search?type=image|video|audio&q=...`, painel na interface e editor de timeline): busca unificada com resultados intercalados entre fontes, deduplicação e degradação graciosa (fonte fora do ar não derruba a busca). Fundo de cena pode vir do banco (`BEYOND_STOCK_BG=1`), com fallback p/ cenário desenhado.

| Fonte | Vídeo | Imagem | Chave | Licença típica |
|---|---|---|---|---|
| Wikimedia Commons | sim | sim | não | livre por arquivo (CC BY/BY-SA/domínio público) |
| NASA Library | sim | sim | não | domínio público em geral (crédito NASA) |
| Internet Archive | sim* | sim* | não | só itens PD/CC0/CC BY/CC BY-SA (*filtrado) |
| Openverse | não | sim (+áudio) | não | CC comercial+modificação |
| Pexels | sim | sim | gratuita (`PEXELS_API_KEY`) | Pexels License |
| Pixabay | sim | sim | gratuita (`PIXABAY_API_KEY`) | Pixabay Content License |

- **Ainda aguardando GPU/setup:** Wan/LTX/CogVideoX/SkyReels/Hunyuan/FLUX (workflow ComfyUI), ACE-Step (música gerada; hoje a trilha é de banco), Chatterbox/Qwen3-TTS (clonagem), Real-ESRGAN/RIFE.
- Modelos locais ficam em `models/` (fora do git/zip): kokoro-v1.0.onnx, voices-v1.0.bin, whisper/, qwen3-1.7b-q8_0.gguf.

## Aceleração GPU (preparado, aguardando medição)
- **LoRA LightX2V 4-steps** (Apache-2.0): destilação do Wan 2.2 **A14B**
  (pares high/low-noise, ~1,2 GB cada, arquivos Comfy-Org
  `wan2.2_i2v_lightx2v_4steps_lora_v1_*_noise.safetensors`). Não existe
  para o TI2V-5B — usar exige baixar os experts A14B fp8 (~14,3 GB cada)
  e o VAE do Wan 2.1. `scripts/setup_pod.sh --with-a14b` baixa tudo.
- **SageAttention** (Apache-2.0, pip): atenção quantizada, ganho esperado
  de 20–40%; setup tenta instalar com fallback e a medição é na sessão GPU.
- Presets/estimador em `backend/app/presets.py`: profissional medido
  (254 s/cena, 4090), rascunho/cinema estimados por escala.
