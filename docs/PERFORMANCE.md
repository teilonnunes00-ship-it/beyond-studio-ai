# Desempenho — check geral (15 dez 2026)

Medições na VM do estúdio (4 CPU, sem GPU), mesmo material antes e
depois: imagem real do banco (`011.jpg`), 120 cenas sintéticas de
plano, demo real de 24 s com narração p/ Whisper. Só otimização de
baixo risco, sem trocar qualidade por velocidade.

## Antes / depois (segundos)

| Medição | Antes | Depois | O que mudou |
|---|---|---|---|
| Plano de stickers, 120 cenas | 1,008 | 0,028 | catálogo cacheado no processo (antes: `stat` de 57 arquivos por candidato) |
| Render cena 10 s 720p (glow + grade) | 19,733 | 14,061 | grade sem `colorbalance` |
| Render 4 cenas × 6 s (mystery) sequencial | 47,507 | 23,410 | preset sem `colorbalance` |
| Concat da montagem, 12 s | 4,067 (re-encode) | 0,099 (stream copy) | encode uniforme nas cenas + concat copy verificado, fallback re-encode |
| Sticker + legenda queimada, 12 s | 9,206 (2 passes) | 5,484 (1 pass) | ASS entra na mesma cadeia do overlay |
| Compor melodia, 60 s | 11,213 | 2,895 | `_tone` float32 + identidade trigonométrica; `_pluck` cacheado |
| Áudio de cena 10 s sem voz | 1,856 | 0,640 | idem |
| Whisper 24 s, modelo frio | 18,417 | 12,358 | `beam_size=1` (52 palavras, igual) |
| Whisper 24 s, modelo quente | 11,882 | 10,395 | idem |
| Whisper 24 s, mesmo áudio de novo | 11,882 | 0,007 | cache de transcrição por hash do áudio |
| Import frio do backend | 1,929 | 1,346 | sem mudança estrutural (variação de cache do SO) |
| Plano retenção / efeitos / auditoria, 120 cenas | 0,019 / 0,003 / 0,010 | igual | já eram rápidos |
| Saliência, 1 imagem | 0,039 | 0,038 | — |
| Catálogo Drive: carregar / buscar | 0,001 / 0,004 | igual | cache local já existia |

Estimativa p/ vídeo de 20 min (extrapolação linear das medições):
render de cenas ~39 → ~28 min; concat economiza ~6,5 min; pass
único sticker+legenda economiza ~6 min; re-render no editor com o
mesmo áudio não retranscreve (era ~0,5 s por segundo de vídeo).

## Gargalos encontrados e corrigidos

1. **`colorbalance` era o filtro mais caro da cadeia** (+3,9 s por
   cena de 6 s a 720p, medido filtro a filtro). Substituído por
   `curves` equivalente (`effects.balance_curves`, diferença média
   medida de 0,87/255 por canal num frame estático) na grade
   cinematográfica e em todos os presets de efeito. Nenhum preset
   usa mais `colorbalance` (teste garante).
2. **Concat do pipeline re-encodava o vídeo inteiro**; o editor já
   fazia stream copy. Cenas normalizadas agora têm encode uniforme
   (24 fps, GOP 48, yuv420p, AAC 48 kHz estéreo) e o concat é copy
   com duração conferida; qualquer divergência cai p/ re-encode.
   Bônus: sem perda de geração na montagem.
3. **Sticker e legenda queimada eram 2 re-encodes** do vídeo
   inteiro. Com queima de legenda, o filtro ASS entra na mesma
   cadeia do overlay (`stickers.apply_overlays(extra_filter=...)`),
   no pipeline e no editor. Falha do overlay mantém o fallback:
   queima só a legenda e registra no diário.
4. **Orquestra**: `_tone` era 80% do tempo de composição. Versão
   float32 com identidade trigonométrica p/ as camadas de detune
   (~4× no protótipo, diferença máxima de amostra 0,0003 — inaudível)
   e `_pluck` com `lru_cache` (notas repetem na melodia/arpejo).
5. **Whisper**: `beam_size=1` por padrão (`BEYOND_WHISPER_BEAM=5`
   volta) — p/ alinhar tempo de palavra do roteiro, busca larga não
   mudou as palavras ouvidas no material de teste. Transcrição
   cacheada por sha256 do áudio + modelo/idioma/bloco/beam em
   `data/caption_cache/` (`BEYOND_CAPTION_CACHE=0` desliga).
6. **`MUSIC_COMMAND` legado podia travar/derrubar a produção**:
   timeout de 180 s sem captura por cena (visto ao vivo: busca de
   banco travada derrubava a montagem). Agora timeout configurável
   (`BEYOND_MUSIC_COMMAND_TIMEOUT`, padrão 60 s), falha abre
   disjuntor p/ o processo (orquestra procedural assume), sucesso
   cacheado por clima+duração.
7. **Editor re-hasheava todos os clipes-fonte** a cada montagem,
   mesmo com cache de cena quente. Hash cacheado por
   caminho+tamanho+mtime.

## Funcionalidade

- Smoke de 19 endpoints GET (capacidades de efeitos, retenção,
  stickers, posicionamento inteligente, editor, Drive, visual,
  storyboard, orquestra, presets, saúde): todos 200; projetos e
  produções sem login: 401, como esperado.
- Fallbacks que nunca derrubam produção (whoosh, stickers,
  posicionamento, sincronia) já registram no diário da produção —
  mantidos. O único caminho silencioso e fatal era o
  `MUSIC_COMMAND` (item 6).
- Pipeline e editor alinhados: mesmo pass único sticker+legenda,
  mesmo posicionamento inteligente, mesmos planos de
  retenção/efeitos/stickers.

## O que continua lento, e por quê

- **Render de cena em CPU** segue limitado por filtro (~1,4× o tempo
  real por cena a 720p com efeito; 1080p no editor é mais lento).
  Paralelizar cenas NÃO ajuda nesta VM: 4 cenas em 1/2/4 workers
  mediram 23,4 / 22,9 / 23,5 s — o FFmpeg já satura a CPU.
- **Queima de legenda** continua sendo 1 re-encode do vídeo inteiro
  (o pass único eliminou o segundo, não o primeiro).
- **Whisper base em CPU**: ~0,43× o tempo real com modelo quente;
  a primeira transcrição de 20 min leva minutos. O cache resolve
  re-renders, não a primeira vez.
- **Composição procedural** ficou em ~0,05 s por segundo de música;
  o salto qualitativo é ACE-Step em GPU (adaptador pronto, não
  testado no modelo real).
- **Suíte de testes** leva ~5,5 min (renders reais em vários testes).

## Opções NÃO aplicadas (decisão do Teilon: qualidade × velocidade)

- Preset x264 `superfast`/`ultrafast`: ~6–12% mais rápido no render
  com efeito, arquivo 3–7× maior na mesma qualidade nominal (CRF).
- Reduzir o oversample do Ken Burns (2× → 1,25×): ganho pequeno
  medido (~11% na base), risco de serrilhado no zoom.
- Whisper `tiny`: bem mais rápido, alinhamento de palavra pior.
