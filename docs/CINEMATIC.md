# Linguagem cinematográfica sem GPU

Pedido do Teilon (14 dez 2026): verificar e atualizar o gerador com
movimento, transições, contador, destaques, grade e som ambiente.
Implementação: `backend/app/cinematic.py`, ligado ao pipeline
(`pipeline.assemble`), ao previz local (`engines.LocalPreviewEngine`),
às legendas (`subtitles.build_ass` com overlay) e à orquestra
(modo ambiente + duck especial). API: `GET /api/cinematic/capabilities`.

## O que já existia × o que foi adicionado

| Função | Já tinha | Adicionado |
|---|---|---|
| Ken Burns | zoom in/out alternado + pan horizontal no previz | rodízio zoom in/out + panorâmicas 4 direções em TODAS as imagens, movimento explícito/câmera respeitado, nunca parado |
| Push-through | — | zoom rápido + desfoque nas pontas (cauda acelera, cabeça começa ampliada/desfocada e se acomoda) |
| Outras transições | fade in/out fixo por cena | dissolução em cena calma, fade preto entre capítulos/sequências, flash branco SÓ na supernova (detectado no texto) |
| Diretor de transições | — | agente anti-monotonia: varia push-through/dissolução/fade/flash/corte seco/zoom punch/whip pan discreto/desfoque de foco por clima/conteúdo/ritmo; nunca a mesma muitas vezes seguidas; respiro calmo após momentos fortes; Ken Burns varia direção/intensidade; contador/destaque alternam sem poluir; arco de energia; motivo registrado por cena |
| Contador | — | "Light travel time from Earth" topo-esquerdo, sobe animado (log) a cada marco; marcos conhecidos (Lua 1,3s, Sol 8min20s, centro da galáxia 26.000 anos, pale blue dot...) ou configuráveis por cena (`light_travel_seconds`/`milestone`) |
| Números fortes | legenda sincronizada (Agente de Sincronia) | destaque tipográfico curto (465 °C, 1 átomo por metro cúbico, 16 bilhões de anos-luz) sincronizado à palavra falada; explícito via `scene["highlights"]` |
| Visual | filtro saturado ad-hoc nos scripts | UMA grade consistente (eq + colorbalance discretos) + grão de filme leve + vinheta; sem glow/3D |
| Som | orquestra por clima + ducking sob voz | modo ambiente SEM batida (pads longos, sem melodia ritmada), duck especial −24 dB na cena pale blue dot, whoosh sintetizado a cada transição |

## Como funciona

- Transições são assadas nas pontas de cada cena (zoom/desfoque/fade),
  preservando duração total e sincronia de áudio/legenda na
  concatenação. Dissolução = fade cruzado das pontas (não é xfade com
  overlap de cenas — limite honesto).
- Contador só aparece quando há marcos detectados/configurados e
  sempre sobe (marco menor que o anterior é ignorado). Fica no
  topo-esquerdo para não cobrir a legenda.
- Destaque usa os tempos reais do Whisper (Agente de Sincronia);
  sem sincronia, cai para posição proporcional na cena.
- Grade é aplicada uma vez por clipe na normalização, com os mesmos
  parâmetros para o vídeo todo (consistência), antes da legenda.
- **Diretor de transições** (`plan_transitions`/`apply_transition_director`):
  decisão por cena com `kind/reason/energy/movement/movement_intensity/
  overlay/whoosh`, gravada nas cenas e na bíblia da produção. Obrigatórias
  (explícita, supernova, capítulo) nunca são trocadas; o resto varia por
  conteúdo (impacto=corte/zoom punch, ação=whip/corte, revelação=zoom
  punch, mistério=foco/dissolução, viagem=push-through variando, calma=
  dissolução/foco), com teto de repetição (`max_same_transition=2`),
  respiro após 2 momentos fortes e destaque no máximo em cenas
  alternadas. Voz original e narração sem personagem não mudam.

## Flags (desligar)

`BEYOND_CINEMATIC=0` desliga tudo. Individuais: `BEYOND_KEN_BURNS`,
`BEYOND_TRANSITIONS`, `BEYOND_LIGHT_COUNTER`,
`BEYOND_NUMBER_HIGHLIGHTS`, `BEYOND_CINEMATIC_GRADE`,
`BEYOND_AMBIENT_MUSIC`, `BEYOND_WHOOSH`, `BEYOND_TRANSITION_DIRECTOR`
(todos `=0`).
Por produção: `bible_json.cinematic` com as mesmas chaves de
`cinematic.DEFAULT_OPTIONS` (incl. `transition` forçada, `grain`,
`whoosh_gain_db`, `pale_blue_duck_db`, `counter_label`).

## Demonstração

`scripts/demo_push_through.py` → `data/demo-push-through.mp4` (20s,
16:9, imagens do banco Drive do Teilon): Lua → Vênus (465 °C) → Sol →
pale blue dot (dissolução + música quase some) → centro da galáxia
(fade preto de capítulo, contador 26.000 anos) → supernova (flash
branco). Créditos/transições/marcos em
`data/demo-push-through-creditos.json`.

## Limites honestos

- Whoosh e ambiente são síntese procedural, não gravação/orquestra real.
- Detecção de marco/supernova/calma é por palavras do roteiro;
  marco explícito na cena sempre vence.
- Push-through em vídeo de difusão usa zoom avaliado por frame
  (scale/crop), não câmera 3D real.
