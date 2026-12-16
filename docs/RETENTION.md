# Agentes de retenção (retention.py)

Pedido do Teilon em 15 dez 2026, depois da análise do vidIQ no vídeo
Fermi (título 96, miniatura 75, conteúdo 85): gancho 0:00–0:30 lento,
pausa explicativa antes do sinal Wow! (10:00–11:30) e gráficos
estáticos sem pop-ups (5:00–7:00). Parte da crítica é genérica — o
Fermi já tinha narração desde o início e movimento em toda cena — mas
estes agentes garantem as qualidades de forma **mensurável antes do
render**, durante a criação. Sem UI/site (o estúdio é operado pelo
Sol), sem GPU.

## Os agentes

### Agente de Gancho (0:00–0:30)
- Narração começa na 1ª cena, sem silêncio inicial (sinaliza se não).
- Impacto sonoro procedural (boom grave, −18 dB sob a narração) em
  0:00 e zoom/push rápido na 1ª cena (`zoom_in` intensidade ≥ 1,35;
  na montagem, `hook_zoom` de +18% nos primeiros ~10s).
- Pergunta/título na tela nos primeiros segundos (topo-centro, longe
  da legenda).
- Verifica se a 1ª frase é gancho (pergunta, número ou promessa).
  Roteiro fraco é **sinalizado com sugestão** — roteiro fornecido
  nunca é reescrito sem aprovação.

### Agente de Ritmo/Reengate
- Pattern interrupt a cada ~45–90s (teto configurável): pergunta
  retórica em texto derivada do título do capítulo, destaque de
  número, mudança de escala/efeito/transição forte ou respiro
  musical (sting discreto −24 dB).
- Reengate explícito **antes** de segmento forte (capítulo novo ou
  revelação — sinal, segredo, descoberta…): pergunta na tela nos
  últimos segundos da cena anterior.
- Interrupts que o plano já tem (capítulo, transição forte, pergunta
  na narração, número forte, efeito pesado) contam; o agente só
  insere onde o trecho expositivo passaria do teto.

### Agente de Movimento/Texto
- Movimento dinâmico em toda cena (zoom/pan/push variados, nunca
  estático nem repetindo direção em cenas seguidas), intensidade
  mínima 0,8.
- Cena de gráfico/mapa/diagrama/dados: intensidade mínima 1,25
  (movimento mais presente, como o vidIQ pediu).
- Pop-ups de texto de destaque sincronizados (números fortes,
  perguntas de reengate, gancho) no topo/acima da legenda, com
  espaçamento mínimo para não poluir.

### QC de retenção pré-render
Pontua o **plano** (não o vídeo pronto) de 0–100 por eixo —
gancho, ritmo, movimento, texto, efeitos — com nota geral ponderada
(25/25/20/15/15), maior trecho sem reengate, problemas com timestamp
e correções aplicadas. Relatório `retention-qc.json` + `.md` salvo
junto à produção; nota registrada na bíblia (`retention_qc`) e no QC
final da produção. Correções automáticas são só as seguras
(movimento, transição fraca→forte no reengate, pop-up, impacto);
roteiro nunca é alterado.

## Integração
- `pipeline.plan`: agentes rodam no planejamento, nota na bíblia.
- `pipeline.run_production`/`assemble` e `editor.assemble_cached`:
  plano aplicado na montagem — hook zoom na 1ª cena, impactos/stings
  no áudio, pop-ups no ASS, relatório junto à produção, stats do
  editor com `retention_qc`.
- API: `GET /api/retention/capabilities` (sem UI).

## Controles
- Env: `BEYOND_RETENTION=0` desliga tudo;
  `BEYOND_RETENTION_HOOK/RHYTHM/MOVEMENT/QC=0` por agente;
  `BEYOND_RETENTION_MAX_GAP=segundos` ajusta o teto de gap.
- Por produção: `bible_json.retention` (enabled/hook/rhythm/
  movement_text/qc/max_gap_seconds/target_gap_seconds/impact_gain_db/
  sting_gain_db/question_popups).
- Por cena: `retention_lock=True` — a cena não é alterada.

## Demo
`scripts/demo_retention.py` gera `data/demo-retention.mp4` (60s):
abertura com gancho forte, gráfico em movimento com pop-up de número
e reengate com pergunta antes do segmento do sinal Wow!, com QC do
plano em `data/demo-retention/retention-qc.md`.

## Limites honestos
- A nota é do plano (qualidades mensuráveis de gancho/ritmo/
  movimento/texto/efeitos), **não é nota do vidIQ nem promessa de
  retenção real**, que depende do público, do tema e da miniatura.
- Impacto/sting são síntese procedural sob a narração, não gravação
  nem trilha comercial.
- A pergunta de reengate é derivada do título do capítulo/cena;
  pode soar genérica se o capítulo não tiver título bom.
- Pop-up de número depende de número forte detectável na narração.
- No editor, pop-up de retenção só é queimado quando a queima de
  legenda já acontece (não força re-encode do vídeo inteiro e não
  quebra o cache rápido); na criação pelo pipeline, sempre queima.
