# Biblioteca de filtros e efeitos visuais

Pedido do Teilon (15 dez 2026), a partir de conselhos do ChatGPT
(frei0r/Natron/FFmpeg/Blender, efeitos por categoria e biblioteca
inteligente por clima da cena), adaptado às decisões dele: estúdio
só de vídeo narrado, usado só através de Sol (**sem interface tipo
CapCut** — Sol ajusta por opções/cena/env), recurso só se melhora o
resultado nos vídeos, custo US$0/sem GPU. Implementação:
`backend/app/effects.py`, ligado ao pipeline (`pipeline.assemble`),
ao editor (`editor._render_scene_segment`) e ao render de imagem do
cinematic. API: `GET /api/effects/capabilities`.

## O que o ambiente suporta de verdade (verificado 15 dez 2026)

- **FFmpeg 8.1.2** com centenas de filtros nativos e compilado com
  `--enable-frei0r` (filtro `frei0r` presente em `ffmpeg -filters`).
- **Nenhum plugin frei0r instalado** (diretórios de plugins vazios).
  Logo, todos os presets abaixo rodam com **filtros nativos do
  FFmpeg** (eq, colorbalance, curves, huesaturation, vignette,
  noise, rgbashift, chromashift, tmix, gblur+blend em RGB, drawbox).
  `geq` foi testado e descartado: lento demais em CPU para 720p.
- **frei0r = adaptador opcional** detectado em runtime
  (`effects.frei0r_status()`/`frei0r_chain()`): só devolve cadeia se
  o plugin existir no sistema (`FREI0R_PATH` ou diretórios padrão);
  sem plugin, devolve `None` — nunca finge que rodou.
  **Licença: frei0r e seus plugins são GPL.** Nenhum código GPL é
  embutido neste repo. Chamar plugin instalado via FFmpeg é uso de
  programa externo; distribuir o conjunto comercialmente exige
  revisar a implicação GPL antes.
- **Natron e Blender: não instalados, não são dependência.**
  Roadmap honesto: Natron (composição por nós, máscaras/camadas) e
  Blender (3D/partículas) só entram se um vídeo narrado precisar de
  verdade — hoje não precisa, e são pesados para o fluxo sem GPU.
  `effects.external_tools_status()` só detecta presença.

## Presets (intensidade 0–1 por cena)

| Categoria | Presets |
|---|---|
| Color grading | `cinema`, `teal_orange`, `vintage`, `hdr_vivid`, `mystery`, `horror` |
| Iluminação | `glow` (bloom split+blend screen em RGB), `lens_flare`, `light_leak` (vazamento quente discreto do canto) |
| Texturas | `film_grain`, `dust_scratches`, `vignette` |
| Glitch | `glitch` (RGB split + chroma + ruído), `rgb_split` — impacto raro |
| Movimento | `motion_blur` (tmix), `shake` leve; zoom/push é o Ken Burns do cinematic, integrado |

Regra do Teilon embutida: **imagem brilhante e legível** — nenhum
preset usa brightness negativo; contraste/vinheta vêm acompanhados
de brilho/gama. Glow/light leak/lens flare são aproximações
procedurais discretas, não simulação óptica (sem anéis falsos de
flare, sem partículas 3D).

Transições ampliadas no diretor do cinematic: **`zoom_blur`**
(zoom + desfoque forte nas pontas) e **`wipe`** (caixa preta que
recua/avança via drawbox — crop não avalia largura por frame no
FFmpeg 8.1, verificado), somando a push-through/dissolução/fade/
flash/corte/zoom punch/whip pan/foco que já existiam.

## Diretor de efeitos inteligente

`effects.plan_effects(scenes, options)` / `apply_effect_director`:
escolhe preset+intensidade pelo **clima da cena** (`music_mood`
explícito > palavras do texto, PT/EN), com rodízio por clima e
motivo registrado por cena (`effect_preset`, `effect_intensity`,
`effect_mood`, `effect_reason`):

- **suspense** → mystery/vignette/cinema/film_grain (vinheta +
  contraste + luz dramática legível)
- **científica** → hdr_vivid/glow/cinema/teal_orange (brilho e
  nitidez; o zoom é do Ken Burns)
- **ação** → hdr_vivid/motion_blur/teal_orange/shake/glitch raro
- **descoberta** → glow/hdr_vivid/lens_flare/light_leak
- **contemplativa** → cinema/light_leak/vintage/respiro sem efeito
- **terror** → horror/mystery/film_grain/vignette — **nunca efeito
  animado/alegre em terror**
- **neutra** → cinema discreto ou respiro

Anti-monotonia: nunca o mesmo efeito **pesado** (vintage, horror,
lens_flare, light_leak, dust_scratches, glitch, rgb_split, shake)
em cenas seguidas; glitch no máximo 1 a cada 6 cenas.

## Controles (sem UI, Sol ajusta)

- `BEYOND_EFFECTS=0` desliga tudo; `BEYOND_EFFECT_DIRECTOR=0`
  desliga só o diretor; `BEYOND_EFFECT_INTENSITY=0..1` escala a
  intensidade global.
- Por produção: `bible_json.effects` com `enabled`, `intensity`,
  `preset` (forçado) e `director`.
- Por cena: `effect_preset`/`effect_intensity` explícitos vencem o
  diretor; `effect_preset="none"` desliga na cena.

## Demonstração e testes

- `scripts/demo_effects.py` → `data/demo-effects.mp4` (6 cenas,
  15s, 1280×720, um clima por cena com diretor + transições) e
  `data/demo-effects-antes-depois.jpg` (antes/depois por cena).
  Conferência visual feita em 15 dez 2026: corrigiu-se o blend em
  YUV (deslocava a cor para roxo/verde) para blend em RGB (`gbrp`)
  e clarearam-se os grades.
- `tests/test_effects.py`: catálogo, cadeia de todo preset,
  render real de todo preset no FFmpeg, diretor (clima, terror sem
  animado, anti-monotonia, glitch raro, explícito, env), transições
  novas renderizando e adaptadores honestos.

## Limites honestos

- Sem plugins frei0r instalados, nenhum efeito frei0r roda hoje;
  o adaptador existe e foi testado no caminho "sem plugin".
- Partículas, composição por nós e 3D (Blender/Natron) são roadmap,
  não recurso entregue.
- Efeito é aplicado por cena na normalização, antes da grade única
  do cinematic e da legenda; trocar efeito re-renderiza a cena
  (cache do editor inclui o filtergraph na assinatura).
