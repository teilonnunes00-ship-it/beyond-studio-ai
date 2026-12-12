# Arquitetura — BEYOND STUDIO AI

## Viabilidade (resumo executivo)

Viável, com uma verdade central: **nenhum modelo aberto gera 5–30 minutos de uma vez**.
Os melhores modelos abertos geram clipes de ~5 s. A plataforma, portanto, é um
**orquestrador de produção**: roteiro → sequências → cenas de ~6 s → clipes individuais
com continuidade travada → áudio → montagem → QC. Um vídeo de 5 min = ~50 clipes;
30 min = ~300 clipes. O custo e o tempo são dominados pela GPU de difusão, não pelo backend.

Nesta máquina de desenvolvimento (4 CPU, ~8 GB RAM, **sem GPU**) o fluxo completo roda
com o motor de previz local. A geração por difusão roda em worker GPU separado via ComfyUI.

## Arquitetura definitiva

```
[Web Next.js/React]   [App Expo/React Native]
          \                  /
           \                /
        [API FastAPI]  auth · projetos · personagens · produções · progresso
              |
     [PostgreSQL]   usuários, projetos, bíblias, cenas, eventos
     [Redis]        fila de jobs (Celery/RQ) — MVP: fila em processo, mesma interface
     [Storage S3]   keyframes, clipes, MP4 final, SRT — MVP: disco local
              |
        [Workers CPU]  agentes, TTS, montagem FFmpeg, QC
        [Workers GPU]  ComfyUI + Wan 2.2 (TI2V-5B → A14B), FLUX.1-schnell p/ keyframes
```

Decisões e justificativas:

- **FastAPI/Python** no backend: ecossistema de IA é Python; a API já nasce pronta para
  Next.js e React Native consumirem (o MVP serve uma web responsiva própria para não
  acoplar a validação do pipeline ao build do Next).
- **SQLite → PostgreSQL**: o MVP usa SQLite com camada isolada (`db.py`); produção troca
  a implementação por PostgreSQL sem mudar rotas/agentes. `docker-compose.yml` já sobe
  PostgreSQL e Redis.
- **Fila em processo → Redis**: `pipeline.enqueue/resume_pending` é a fronteira; em produção
  vira Celery/RQ com workers CPU e GPU separados e autoscaling por tamanho da fila.
- **ComfyUI como motor de difusão**: API HTTP/WebSocket headless (`POST /prompt`,
  `GET /history/{id}`, `GET /view`), workflows reproduzíveis com seed. Licença GPL-3.0:
  rodar como serviço backend interno não dispara copyleft (GPL ≠ AGPL); não distribuir
  o código do ComfyUI embutido no produto sem revisar a licença.
- **Sem dependência de API comercial**: todos os modelos escolhidos têm pesos abertos
  (ver `docs/MODELS.md`). APIs comerciais podem entrar depois como motores adicionais
  atrás da mesma interface `generate_clip`.

## Pipeline de agentes (implementado)

1. **Roteirista** — ideia/roteiro → cenas (LLM Qwen3 via Ollama se configurado; senão
   motor local de estruturas narrativas; origem registrada).
2. **Diretor** — sequências em 3 atos, câmera e duração por cena.
3. **Diretor de Arte** — estilo, paleta e grade fixos para todas as cenas.
4. **Continuidade** — ficha de personagem injetada em todo prompt, seed-base do elenco,
   estado de entrada/saída de cada cena.
5. **Produtor Visual** — prompts finais + negative prompt; gera clipes no motor escolhido.
6. **Diretor de Áudio** — voz por personagem, clima musical por cena; TTS plugável.
7. **Editor** — concat FFmpeg, legendas SRT, MP4 com faststart.
8. **Controle de Qualidade** — ffprobe (duração, resolução, áudio), cenas completas,
   presença do personagem em todos os prompts; problemas críticos marcam falha.

## Consistência visual (estratégia em camadas)

1. **Bíblia de personagem** persistida (rosto, cabelo, figurino, idade visual, traços,
   personalidade, voz, referências) — já implementada e injetada em 100% dos prompts.
2. **Seed-base fixo** por elenco + variação por cena — implementado.
3. **Keyframe primeiro, depois image-to-video**: gerar o quadro-chave com FLUX.1-schnell
   usando a imagem de referência do personagem e animar com Wan I2V — próximo passo no
   worker GPU (reduz deriva de identidade vs. text-to-video puro).
4. **LoRA de personagem** para séries recorrentes (treino por personagem, reutilizável
   entre episódios) — fase de séries/novelas.
5. **Extensão nativa do último quadro** entre blocos da mesma cena contínua.

## Escala e custo (ordem de grandeza, ilustrativo)

- Clipes por vídeo: 5 min ≈ 50 · 10 min ≈ 100 · 30 min ≈ 300.
- Se um clipe de 6 s levar ~3 min numa RTX 4090 (Wan TI2V-5B), 5 min de vídeo ≈ 2,5 h de
  GPU; paralelizar em N GPUs divide o tempo por N (cenas são independentes).
- Backend/API/montagem: custo desprezível perto da GPU. A economia vem de: modelo 5B
  quantizado para rascunho, A14B só no render final, cache de cenas aprovadas e
  regeneração apenas da cena defeituosa.
- Infra econômica inicial: 1 GPU alugada por hora (4090 24 GB) ligada só durante a fila,
  API em VPS barata. Multiusuário: fila com prioridades e cotas por plano.

## Segurança

Senhas com PBKDF2, sessões por token, isolamento por dono em todas as rotas, ComfyUI
nunca exposto publicamente (ele não tem autenticação — só rede interna/VPN).
