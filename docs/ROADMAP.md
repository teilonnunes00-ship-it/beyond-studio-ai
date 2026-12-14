# Roadmap por etapas

## Fase 0 — MVP funcional (esta versão) ✅
Backend FastAPI, usuários, projetos, personagens, 8 agentes, fila com retomada,
motor de previz local, integração ComfyUI, interface web responsiva, MP4 + SRT + QC.
Vídeo de teste (30 s) e de 5 min pelo mesmo fluxo.

## Fase 1 — Difusão real em GPU
- Worker GPU com ComfyUI + Wan 2.2 TI2V-5B; workflow API versionado no repo.
- Keyframe FLUX.1-schnell com referência do personagem → Wan I2V (consistência).
- Kokoro-82M pt-BR como TTS padrão; Qwen3 via Ollama como Roteirista padrão.
- Validar 5 min ponta a ponta em 9:16 e 16:9; medir tempo/custo por clipe.

## Fase 2 — Qualidade e séries
- Wan A14B (fp8) para render final; LoRA por personagem recorrente.
- Editor de cenas: reordenar, trocar diálogo, regenerar com novo seed/prompt.
- Biblioteca de personagens reutilizável entre projetos/episódios.
- Música gerada (MusicGen/ACE-Step) e efeitos sonoros por cena.

## Fase 3 — Produto multiusuário
- PostgreSQL + Redis/Celery, storage S3, cotas e planos, fila com prioridades.
- Web em Next.js; app Expo publicado (Android/iOS) sobre a mesma API.
- 10/15/20/30 min com render distribuído em múltiplas GPUs.

## Fase 4 — Estúdio completo
- Lip-sync (Wan S2V), dublagem multilíngue, legendas automáticas por idioma.
- Colaboração em tempo real, comentários por cena, versionamento de episódios.
- Marketplace de personagens/estilos e API pública para criadores.

## Checklist da próxima sessão GPU (em ordem)
1. [Usuário] Criar API key no console RunPod (Settings → API Keys) e colar
   no `.env` (`RUNPOD_API_KEY`), junto de `RUNPOD_POD_ID` e
   `RUNPOD_AUTO_STOP=1` quando o Pod existir. Nunca enviar a chave no chat.
2. Ligar Pod **Community Cloud** (4090 ~US$0,34/h) com **volume persistente**
   em `/workspace` (sem volume, parar apaga os modelos) e template ComfyUI.
3. Rodar `scripts/setup_pod.sh` no Pod (Wan 5B + FLUX; `--with-a14b` p/
   LightX2V). Conferir checklist e `/models/*` na API.
4. Medir: 1 cena preset profissional (meta ~254 s), 1 com SageAttention,
   1 rascunho e 1 cinema — atualizar `seconds_per_scene` com valores reais.
5. Validar keyframe FLUX → Wan I2V (nomes de nós/arquivos) com a referência
   oficial Caio/Brasa; só então ligar `use_keyframe` em produção.
6. Se A14B + LightX2V: medir 4 steps/CFG 1 vs profissional (tempo e
   qualidade) antes de virar preset padrão.
7. LoRA de personagem (Caio/Brasa/Lia) na RTX PRO 6000 96GB.
8. Confirmar auto-stop ao fim da fila e saldo no Billing.

## Editor de timeline ✅ (13 dez 2026, sem GPU)
Timeline com ponteiro, seleção de cena, busca de VÍDEO em banco livre,
recorte com in-point + duração definida pelo usuário, prévia do trecho,
substituição com re-render (áudio da produção mantido, legendas deslocadas),
desfazer para a cena original e atribuição registrada no diário.
Exemplo real: `data/editor-teste-substituicao.mp4` (cena 2 trocada por
"Ocean surface waves 09" CC0, recorte 5s→4s, total 30s→28s).
Próximo: arrastar bordas na timeline, múltiplas trocas em lote, Pexels/Pixabay
com chave do usuário para catálogo maior.

## Legendas animadas + textos na tela ✅ (13 dez 2026, sem GPU)
6 modelos ASS (karaokê, pop, typewriter, cinematográfico, bold viral,
caixa neon), fontes OFL empacotadas, painel editável com prévia sobre o
player, textos livres com entrada/saída/posição, título de abertura e CTA
final já na criação, re-render sem regenerar cenas (base sem legenda
guardada). Exemplos: `data/legenda-karaoke.mp4`, `data/legenda-bold_viral.mp4`,
`data/legenda-neon_caixa.mp4`. Próximo: word timestamps do Whisper como
padrão quando houver voz, arrastar textos na tela, presets por canal.

## Atualização geral ✅ (14 dez 2026, sem GPU)
Auditoria de imagem pré-render, storyboard aprovável via API, roteirista
estruturado PT/EN + LLM maior no Pod (env), editor com cache por cena e
final 1080p, adapter ACE-Step opt-in p/ GPU, prompts verticais prontos
(Drive segue 90x 16:9), Cloudflare lock preparado aguardando o Teilon,
loop de resultado só leitura. Detalhes em SYSTEM_PROMPT.md.
