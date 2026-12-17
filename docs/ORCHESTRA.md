# AGENTE DE ORQUESTRA — só música de fundo (voz preset v2 padrão)

Pedido do Teilon (13 dez 2026): um agente de orquestra que produza
melodias livres durante a narração, combinando perfeitamente com o
conteúdo do vídeo — **nunca música animada num vídeo de terror**.
Correção dele (14 dez 2026): **manter a voz original** (antes da
humanização), **sem personagem neste caminho — só narração** — e
**melhorar só a música de fundo**. Sem GPU, custo US$0. Atualização de
17 dez 2026: o preset de voz emocional limpa v2 foi aprovado e virou o
padrão da narração (ver `docs/VOICE.md`); a orquestra continua só na
música de fundo, sem processar a voz.

## Como funciona

### 1. Análise de clima (`backend/app/orchestra.py::classify_mood`)
Classificador transparente (palavras/temas nomeados em pt/en, sem
caixa-preta) lê roteiro e cenas e decide o clima:

| Clima | Sinais típicos | Música |
|---|---|---|
| Terror / suspense | fantasma, medo, escuro, grito | menor, 52 bpm, grave, dissonância leve |
| Épico espacial | universo, galáxia, órbita, eternidade | maior, 72 bpm, arpejos, brilhante |
| Calmo / natureza | oceano, recife, floresta, paz | pentatônica, 60 bpm, suave |
| Alegre | festa, vitória, risada | maior, 104 bpm, registro agudo |
| Triste / emocional | saudade, perda, despedida | menor natural, 58 bpm |
| Misterioso | segredo, sinal, desapareceu | dórico com trítono, 64 bpm |
| Ação | batalha, corrida, explosão | menor, 118 bpm, denso |
| Romântico | amor, beijo, casal | maior, 66 bpm, quente |
| Documentário neutro | ciência, história, dados | pentatônica, 68 bpm |

- **Intensidade** (0–1) pela força/concentração do sinal.
- **Arco por cena**: início (0,75×) → meio (0,9×) → clímax (1,15×) →
  fim (0,7×). Cena pode ter clima próprio só com sinal forte **e**
  compatível: dentro de um terror, nenhuma cena vira alegre/romântica/
  calma (tabela `INCOMPATIBLE`).

### 2. Escolha da trilha (`choose_bank_track` / `compose_melody`)
1. **Banco livre primeiro** (Openverse/Freesound CC, via `stock.search`):
   candidatos pontuados por tags do clima; faixa com termo incompatível
   (ex.: "happy upbeat" num terror) é **rejeitada**, não só penalizada;
   licença NC/ND/desconhecida também sai. Abaixo de 0,40, não serve.
2. **Composição própria** se nada servir — **gerador de melodia**
   (15 dez 2026; antes a cama ficava ~17 dB abaixo da fala e sumia,
   "só a narração"): pads em camadas com detune e filtro animado,
   progressões com extensões (7ª/9ª), inversões e variação entre
   ciclos, baixo com movimento (fundamental + quinta), **motivo
   melódico em frases que evoluem** (A → A' → B → A'', ancorado nos
   acordes, timbre dedilhado), **arpejos** que entram/saem ao longo
   da peça e **pulso sutil conforme o clima** — espaço/mistério:
   linha espaçosa e grave; terror: motivo curto descendente, sem
   arpejo, nunca animado; ação/alegre: pulso e arpejo presentes.
   A melodia toca **também sob a fala** (mais suave) e plena em
   intro/pausas/outro. Cama normalizada a **−18 dBFS RMS**, reverb
   de sala, 100% livre de direitos.
   Controles do motor (sem UI — o Teilon usa o estúdio via Sol):
   `BEYOND_MUSIC_MELODY=0` desliga a melodia, `BEYOND_MUSIC_VOLUME_DB`
   ajusta a cama, `BEYOND_MUSIC_INTENSITY` (0–1) densidade/presença;
   por cena: `music_melody`, `music_volume_db`, `music_intensity`.
3. Origem/licença/autor sempre registrados no plano (`attribution`).

No pipeline de produção o padrão é compor (rápido, sem rede por cena);
`BEYOND_ORCHESTRA_BANKS=1` tenta o banco antes. `MUSIC_COMMAND` legado
continua tendo prioridade se configurado.

### 3. Mixagem com ducking (`mix_with_ducking`)
Cama a −18 dB RMS, base **−9 dB** nas pausas/intro/outro (≈−27 RMS)
e duck de só **−6 dB** durante a fala (≈−33 RMS, ~8 dB abaixo da
voz — audível sem competir; medido no remix do buraco negro).
Mix final normalizado para **≈−15 LUFS** (teto de pico −1 dB).
com ducking suave: envelope de 25 ms, lookahead de 120 ms (abaixa
antes da sílaba), ataque ~90 ms e release ~650 ms em domínio dB,
ganho interpolado sem degrau — sem bombear e sem cobrir a voz.
Whoosh de transição discreto (−24 dB, envelope suave, estéreo
decorrelacionado) em `cinematic.py`; no pale blue dot a música quase
some (−24 dB relativos).

### 4. Voz: preset emocional limpa v2 por padrão (17 dez 2026)
A v2 do preset de voz foi aprovada pelo Teilon ouvindo o A/B/C e virou
o padrão (masculino emocional p/ ciência, feminina `af_heart` p/
mistério/emoção; detalhe em `docs/VOICE.md`). O Kokoro original volta
só com pedido explícito (`BEYOND_VOICE_PRESET=original`). O módulo
`backend/app/voice_humanize.py` (humanização legada) continua existindo
apenas como opção explícita junto do original
(`BEYOND_VOICE_HUMANIZE=0.10` + preset original):
- microvariação de pitch/ritmo por frase (±~1,2%, queda no fim de
  afirmação, subida em pergunta);
- pausas naturais em pontuação (vírgula 70 ms … reticências 260 ms);
- EQ de presença (+2,5 dB em 2–5 kHz, −2 dB de aspereza, corte <80 Hz);
- compressão suave 2:1 acima de −18 dB;
- reverberação de sala muito sutil (wet ~4%, decaimento 0,25 s).
Não muda a identidade da voz — mas só roda se for pedido.
Neste caminho também **não há personagem**: documentário/narração não
ganha protagonista nem ficha; personagem só com ficha cadastrada ou
pedido explícito no roteiro/projeto (ex.: Fogo no Peito, Espírito do
Signo).

## API
- `POST /api/orchestra/plan` (autenticado): `{script, scenes,
  duration_seconds, search_banks, humanize_amount}` → clima/arco,
  trilha escolhida ou composição, candidatos do banco com pontuação,
  parâmetros de mixagem e de humanização, atribuição. Não renderiza.
- `GET /api/orchestra/capabilities`: climas, o que existe e o roadmap.

## Demonstrações
- `data/orchestra-demo-terror.mp3` — 15 s, narração grave humanizada +
  melodia de terror (menor, lenta, grave) com ducking.
- `data/orchestra-demo-epico.mp3` — 15 s, narração humanizada +
  melodia épica espacial (maior, brilhante) com ducking.

## Limites honestos
- A composição é **síntese procedural** (pads/cordas sintéticas), não
  orquestra real nem modelo de música (ACE-Step/MusicGen = roadmap GPU).
- O classificador é por palavras: roteiro irônico ou muito metafórico
  pode cair no clima errado — o plano expõe `matched`/`scores` p/ conferir.
- A voz é a original do Kokoro, sem processamento por padrão;
  humanização opcional é pós-processamento leve, não clonagem nem
  atuação. Voz clonada (Chatterbox/Qwen3-TTS) é roadmap.
- Ducking é por energia da voz, não por palavra; clímax musical
  sincronizado com cortes da timeline é roadmap.
