# Biblioteca de stickers/overlays (stickers.py)

Pedido do Teilon em 15 dez 2026, a partir da pesquisa que ele trouxe
do ChatGPT (Noto Emoji Animation, OpenMoji, Twemoji, AnimatEmojis).
Filtrado para vídeo narrado: conjunto curado pequeno e agente
automático ligado à retenção — não é um CapCut, sem UI/site (o
estúdio é operado pelo Sol), sem GPU.

## Fontes e licenças (verificadas nas oficiais em 15 dez 2026)

| fonte | uso | licença | verificação |
|---|---|---|---|
| Noto Emoji Animation (Google) | animados (GIF transparente) | CC BY 4.0 | googlefonts.github.io/noto-emoji-animation — "Animated Noto Emoji is licensed under CC BY 4.0" |
| Twemoji (Twitter, Inc. e contribuidores; mantido por jdecked/twemoji) | estáticos (SVG) | arte CC BY 4.0 (código MIT) | README + LICENSE-GRAPHICS do repositório oficial |

### O que ficou de fora e por quê
- **OpenMoji** (CC BY-SA 4.0, confirmado em openmoji.org/faq):
  share-alike obriga derivados a sair na mesma licença e pode
  contaminar redistribuição. Fora por padrão, sem adaptador
  embutido. Se um dia for necessário, entra como fonte opcional
  desligada, com aviso e crédito próprio.
- **AnimatEmojis**: licença não clara item a item na pesquisa.
  Fora até verificar a licença de cada arquivo na fonte.

CC BY exige atribuição: cada arquivo baixado está no registro
versionado `backend/app/assets/stickers/licenses.json` (autor,
licença, URL de origem, atribuição, sha256, tamanho) e os créditos
da produção incluem **automaticamente** a atribuição dos stickers
usados: `creditos-stickers.json` + `.md` junto à produção, com
bloco pronto para colar na descrição do vídeo. Rebaixar/atualizar o
conjunto: `scripts/fetch_stickers.py` (só fontes oficiais).

## Catálogo
39 itens curados (dezenas, não milhares): reações (surpresa,
pensando, explosão de cabeça, grito, olhos, cérebro, joinha),
espaço/ciência (foguete, alien, disco voador, estrela, planeta com
anéis, telescópio, satélite, Terra, Lua, Sol, Via Láctea, cometa,
DNA, microscópio, átomo, onda), destaques (seta, círculo, brilho,
check, X, interrogação, exclamação, fogo, raio, explosão, lâmpada,
lupa, alvo, sino) e balões (fala, pensamento). 18 têm versão
animada Noto (GIF); todos têm SVG Twemoji (fallback estático).
Busca por palavra-chave PT/EN sem acento: `stickers.search("foguete")`
ou `GET /api/stickers/catalog?q=foguete&category=espaco`.

## Agente de stickers (ligado à retenção)
Escolha automática com parcimônia, motivo registrado por cena
(`scene["sticker_plan"]` e no diário da produção):
- **Gancho**: interrogação animada na abertura (pergunta) ou brilho
  (promessa), junto ao impacto/pergunta do agente de gancho.
- **Reengate**: "pensando" na pergunta retórica do agente de ritmo.
- **Impacto/revelação** (Wow!, descoberta, explosão…): explosão.
- **Número forte**: check discreto no pop-up de destaque.
- **Contexto**: foguete/alien/telescópio/satélite/raio (sinal)/
  fogo/cérebro/planeta/estrela etc. quando a cena fala disso.
- **Teto de frequência anti-poluição**: no máximo 1 sticker por
  cena e 1 a cada 35s (configurável); prioridade gancho > reengate
  > impacto > número > contexto.
- **Horror/terror**: nenhum sticker automático fofo/animado que
  quebre o clima (forçado manual continua possível).

## Overlay (FFmpeg)
Posição fora da zona da legenda (rodapé ~16% nunca é usado):
`top_right` (padrão), `top_left`, `center_right/left`,
`above_caption_right/left`. Tamanho (fração da largura), rotação,
opacidade, duração e animação de entrada/saída `pop` (escala
60→100%), `fade` ou `slide` da borda. GIF animado em loop com
transparência; SVG rasterizado pelo FFmpeg (librsvg). Áudio copy.
Integrado ao `pipeline.assemble` (sempre) e ao
`editor.assemble_cached` (re-encode declarado só se houver evento;
stats com `stickers`, `sticker_credits`, `sticker_seconds`). Falha
de overlay nunca derruba a produção (registrada no diário).

## Controles
- Env: `BEYOND_STICKERS=0` desliga tudo, `BEYOND_STICKER_AGENT=0`
  desliga só o automático, `BEYOND_STICKER_MIN_GAP=segundos`.
- Por produção: `bible_json.stickers` (enabled/agent/
  min_gap_seconds/duration_seconds/size_ratio/opacity/animation/
  position).
- Por cena: `scene["sticker"] = "rocket"` ou dict
  `{id, position, size_ratio, opacity, rotation, animation,
  duration_seconds, offset_seconds, animated}` força;
  `"none"` desliga na cena. Forçado nunca é bloqueado pelo teto.
- API: `GET /api/stickers/capabilities` e
  `GET /api/stickers/catalog?q=&category=` (sem UI).

## Demo
`scripts/demo_stickers.py` gera `data/demo-stickers.mp4` (60s):
interrogação animada no gancho, pensando no reengate e explosão no
impacto do sinal Wow!, com créditos em
`data/demo-stickers/creditos-stickers.md`.

## Limites honestos
- Conjunto curado pequeno de propósito: emoji genérico não substitui
  imagem certa da cena; excesso polui e derruba a percepção de
  qualidade — por isso o teto de frequência e o padrão discreto.
- Animado é GIF do Noto em loop (o FFmpeg daqui não decodifica WebP
  animado); Lottie não é renderizado (exigiria motor novo).
- Balões são só o emoji de balão (sem texto dentro); seta/círculo
  são os símbolos Unicode, não desenhos livres tipo CapCut.
- Atribuição CC BY é automática nos créditos da produção, mas quem
  publica precisa colar o bloco na descrição (o pacote de publicação
  deve incluir `creditos-stickers.md`).
