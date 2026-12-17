# BEYOND STUDIO AI

**Visão:** transformar uma ideia em uma produção audiovisual completa usando inteligência artificial.

Plataforma própria de **vídeo narrado** longo (5–30 min, documentário/curiosidades)
com agentes especializados, geração cena a cena, montagem automática e exportação
em MP4. **Sem personagem** (decisão 14 dez 2026): o sistema antigo de ficha/
protagonista/continuidade fica atrás da flag legada `BEYOND_CHARACTERS=1`,
desligada por padrão — ver `docs/NARRATED_ONLY.md`.

## O que já funciona nesta versão (MVP 0.1)

- **Motor sem site** (15 dez 2026): Teilon usa o estúdio só através do Sol;
  launcher/frontend/apps foram removidos (histórico no Git). O backend/API
  é o produto: pipeline, agentes, banco Drive, editor via API e testes.
- **Gerador de melodia** no Agente de Orquestra: motivo em frases que
  evoluem + arpejos + pulso por clima, melodia audível sob a narração
  (cama −18 dB RMS, duck −6 dB, mix ≈−15 LUFS) — ver `docs/ORCHESTRA.md`.

- Cadastro/login e projetos de vídeo narrado. (Fichas de personagem antigas
  continuam salvas no banco, fora do caminho; endpoints fechados sem a flag.)
- Criação de produção: ideia ou roteiro, estilo (live action, 2D, 3D, cinematográfico,
  documentário (padrão), educativo, cinematográfico), formato 16:9 / 9:16 / 1:1, duração de 5 a 30 min
  (mais modo teste de 30 s).
- **8 agentes** em pipeline auditável: Roteirista → Diretor → Diretor de Arte →
  Continuidade → Produtor Visual → Diretor de Áudio → Editor → Controle de Qualidade.
  Cada etapa grava eventos visíveis na interface.
- Divisão automática em sequências (3 atos) e cenas de ~6 s; um vídeo de 5 min vira ~50 cenas,
  30 min viram ~300 cenas. Nunca se gera o vídeo inteiro de uma vez.
- Fila de geração com progresso, retomada após reinício (cenas prontas não regeneram),
  regeneração de cena individual e histórico de produções.
- **Motor local (sem GPU):** previz animado real (v2) — cenas do tema narrado
  sem boneco/personagem, cenários por
  locação (corredor em perspectiva, praça com cordão de luzes, ponte, estação, floresta,
  quarto, cidade), expressões que variam por cena, vinheta + grão de filme, câmera com
  pan/zoom suaves, cama musical gerada, legendas + `.srt`, montagem FFmpeg e QC com ffprobe.
  É o animatic/storyboard da plataforma, **não** live action por difusão.
- **Motor ComfyUI + Wan 2.2 (GPU):** integração real via API do ComfyUI (envia workflow,
  acompanha a fila, baixa o clipe). Requer worker com GPU e workflow exportado — ver
  `workflows/README.md`.
- Roteirista com LLM opcional (Ollama/API compatível com OpenAI, ex. Qwen3) e TTS opcional
  (ex. Kokoro-82M pt-BR) por variáveis de ambiente. Sem eles, o sistema degrada de forma
  explícita e registra a origem na bíblia da produção — nunca finge ter usado um modelo.

## Como executar

```bash
cd beyond-studio-ai
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
# requer ffmpeg e ffprobe no PATH
.venv/bin/uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

Abra http://localhost:8000, crie uma conta e gere um vídeo de teste (30 s) para validar
o fluxo em ~1 minuto. Depois gere 5 minutos.

Demo por linha de comando (cria usuário, projeto e produção narrada de teste):

```bash
.venv/bin/python scripts/demo.py
```

## Configuração (variáveis de ambiente)

| Variável | Uso |
|---|---|
| `COMFYUI_URL` | URL do servidor ComfyUI (padrão `http://127.0.0.1:8188`) |
| `COMFYUI_WORKFLOW` | Workflow Wan em formato API com placeholders (ver `workflows/README.md`) |
| `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | Roteirista via LLM (ex. Ollama `http://127.0.0.1:11434/v1`, `qwen3:8b`) |
| `TTS_COMMAND` | Comando de TTS com `{text_file} {out_file} {voice} {duration}` (Kokoro ligado via `.env`) |
| `BEYOND_DATA_DIR` | Onde ficam banco e vídeos (padrão `./data`) |
| `DATABASE_URL` / `REDIS_URL` | Produção: PostgreSQL + fila Redis (ver `docs/ARCHITECTURE.md`) |

## Estrutura

```
backend/app/   FastAPI: auth, projetos, personagens, produções, agentes, motores, pipeline
workflows/     Como ligar o ComfyUI + Wan 2.2
docs/          Arquitetura, avaliação de modelos/licenças e roadmap
tests/         Testes automatizados do pipeline
scripts/       Demo ponta a ponta
docker-compose.yml  API + PostgreSQL + Redis (+ perfil GPU para ComfyUI)
```

## Limitações honestas do MVP

- Sem GPU nesta máquina, o motor local gera **previz animado**, não atores fotorrealistas.
  Live action/animação por difusão exige o worker ComfyUI + Wan 2.2 (GPU de 8–24 GB+).
- Banco SQLite e fila em processo: corretos para 1 servidor; multiusuário em escala pede
  PostgreSQL + Redis + workers separados (desenho pronto em `docs/ARCHITECTURE.md`).
- Voz: sem `TTS_COMMAND`, o áudio é cama musical + legendas. Kokoro-82M (Apache-2.0)
  é o TTS recomendado, com o preset emocional limpa v2 por padrão (aprovado em
  17 dez 2026: masculino emocional p/ ciência, feminina `af_heart` p/ mistério/
  emoção; Kokoro original só com `BEYOND_VOICE_PRESET=original`). Diretor visual
  prefere takes de vídeo fiéis dos bancos à imagem parada (fallback Ken Burns).
  Detalhes em `docs/VOICE.md` e `docs/BEYOND_VISUAL_AI.md`.
- Consistência visual do tema por difusão depende de keyframe no workflow
  do ComfyUI; a plataforma já injeta a ficha completa + seed fixo em todos os prompts.


## Complementos ligados (voz, música, legendas, bancos)

Com o `.env` desta máquina, o Beyond já usa: **Kokoro-82M** (voz pt-BR),
**Whisper base** (legendas automáticas), **Qwen3-1.7B local** (roteirista,
suba com `scripts/start_llm.sh`), **trilha de banco livre** por clima e
**bancos gratuitos de imagem/vídeo/áudio** (Wikimedia + NASA + Internet Archive filtrado + Openverse sem chave;
Pexels/Pixabay com chave gratuita; Mixkit por registro de item escolhido,
só Free License comercial — sem API/scraping) em `GET /api/stock/search` e no painel
"Bancos gratuitos" da interface. Fundo de cena pode vir do banco com
`BEYOND_STOCK_BG=1`. Detalhes e licenças em `docs/MODELS.md`.

## Preparação GPU (12 dez 2026, sem GPU ligada)

Depois da primeira sessão RunPod (RTX 4090, Wan 2.2 TI2V-5B, ~254 s/cena
na config validada), o Beyond ganhou, tudo testado sem GPU:

- **Presets** `rascunho` / `profissional` (medido) / `cinema` (estimado) —
  frames/steps/cfg/resolução de entrada já compensando o VAE do Wan 2.2,
  que devolve o dobro do tamanho pedido (`backend/app/presets.py`,
  `GET /api/presets`).
- **Estimador de custo** `POST /api/estimate` + exibição na interface antes
  de gerar (placas 4090 Community/Secure, PRO 6000, B300; é estimativa).
- **Pool de workers**: `COMFYUI_URLS` com vários endpoints; cenas em
  paralelo, uma por placa, com fallback se um worker cair.
- **Auto-stop RunPod**: ao fim da fila GPU, para o Pod (stop, nunca
  terminate) se `RUNPOD_AUTO_STOP=1` + `RUNPOD_API_KEY` + `RUNPOD_POD_ID`
  no `.env`. Script manual: `scripts/runpod_stop.py`.
- **Keyframe FLUX → Wan I2V** atrás de flag (`use_keyframe` na produção ou
  `BEYOND_KEYFRAME=1`): keyframe do tema narrado ou
  keyframe FLUX.1-schnell vira imagem inicial da cena. Workflows em
  `workflows/flux_keyframe_api_workflow.json` e `wan22_i2v_api_workflow.json`
  — **precisam validação na próxima sessão GPU**.
- **Setup do Pod** idempotente: `scripts/setup_pod.sh` baixa Wan 5B +
  FLUX schnell (e A14B + LoRA LightX2V com `--with-a14b`), tenta
  SageAttention e imprime checklist. LightX2V só existe para o A14B,
  não para o TI2V-5B.
- **Pós-produção opcional**: `INTERPOLATE_COMMAND` (RIFE) e
  `UPSCALE_COMMAND` (Real-ESRGAN), desativados por padrão; falha mantém
  o vídeo original.

## Editor de timeline — troca de cena por vídeo de banco livre

Depois que o vídeo é gerado, abra a produção pronta: o **Editor** mostra a
timeline com as cenas (largura proporcional à duração), ponteiro/playhead
acompanhando o player (clique na régua busca o tempo) e clique numa cena
para selecionar (detalhes: timing, origem, prompt, fala).

Fluxo de substituição, em passos na tela:
1. **Buscar vídeo** nos bancos livres (Wikimedia, NASA e Internet Archive sem chave;
   Pexels/Pixabay com chave gratuita) — resultados com duração, resolução,
   licença e autor. Termos em inglês rendem mais.
2. **Recorte**: defina o ponto de início (ex.: começar aos 12s do vídeo
   original) e a **duração da cena substituta** (slider 2–10s). Pré-visualize
   exatamente o trecho.
3. **Pronto para substituir**: o resumo mostra cena que sai, recorte que
   entra e novo total. Ao substituir, o sistema baixa (com cache), recorta,
   adapta ao formato da produção (crop/escala, 30fps), **remove o áudio do
   banco e mantém narração/trilha da cena**, desloca legendas e cenas
   seguintes conforme a nova duração e re-renderiza o final. A cena
   original fica guardada: **Desfazer** volta a ela. Fonte/autor/licença
   ficam registrados no diário da produção.

Limitações honestas: sem chave, o catálogo de vídeo é Wikimedia+NASA+Internet Archive
(mais documental/espacial que Pexels/Pixabay); se a cena nova for mais curta
que a narração, o áudio é cortado (mais longa = silêncio no fim) — prefira
duração ≥ fala; a pré-visualização do recorte usa o arquivo original do
banco, o enquadramento final é crop central no formato da produção.

## Legendas animadas e textos na tela

Seis modelos de legenda queimada (ASS/libass via FFmpeg), editáveis no
editor da produção pronta e já na criação (título de abertura, CTA final
e modelo de legenda entram na geração):

- **Karaokê** palavra a palavra (destaque acende com a narração)
- **Pop** — grupos curtos com zoom elástico
- **Máquina de escrever** — texto digitado com cursor
- **Cinematográfico** — frase elegante, caixa baixa, fade
- **Bold viral** — fonte pesada, caixa alta, palavra-chave colorida
- **Caixa neon** — caixa semitransparente + brilho

No painel **Legendas animadas e textos na tela**: modelo, fonte (Anton,
Archivo Black, Bebas Neue, Montserrat, Poppins, Playfair Display — Google
Fonts OFL em `assets/fonts/` — mais Noto/DejaVu do sistema), tamanho, cores
(texto/destaque/contorno), contorno, sombra, posição (topo/centro/baixo),
margem, animação liga/desliga e velocidade, com **prévia ao vivo sobre o
player**. Textos livres por tempo (título, número forte, CTA) têm
entrada/saída e posição próprias. Aplicar re-renderiza só a queima ASS
sobre a base sem legenda (`final_base.mp4`) — sem regenerar cenas e sem
empilhar legenda sobre legenda.

Limitações honestas: o timing palavra a palavra é estimado pela duração
da cena (proporcional ao tamanho das palavras), sem alinhamento forçado
com a voz; a prévia no navegador simula o estilo, o render final é o ASS.
