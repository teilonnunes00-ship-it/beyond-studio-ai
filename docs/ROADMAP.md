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
