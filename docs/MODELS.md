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
