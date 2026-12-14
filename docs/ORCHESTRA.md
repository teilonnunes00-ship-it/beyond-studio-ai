# AGENTE DE ORQUESTRA — trilha no clima do conteúdo + voz mais humana

Pedido do Teilon (13 dez 2026): um agente de orquestra que produza
melodias livres durante a narração, combinando perfeitamente com o
conteúdo do vídeo — **nunca música animada num vídeo de terror** — e a
voz ~10% mais humana. Sem GPU, custo US$0.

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
2. **Composição própria** se nada servir: melodia original procedural
   (pads de acorde + baixo + melodia em passeio semeado na escala do
   clima, arco de intensidade, stereo, fades). 100% livre de direitos,
   registrada como "Composição original Beyond Studio AI".
3. Origem/licença/autor sempre registrados no plano (`attribution`).

No pipeline de produção o padrão é compor (rápido, sem rede por cena);
`BEYOND_ORCHESTRA_BANKS=1` tenta o banco antes. `MUSIC_COMMAND` legado
continua tendo prioridade se configurado.

### 3. Mixagem com ducking (`mix_with_ducking`)
A trilha fica a −16 dB nas pausas e abaixa mais 9 dB durante a fala
(envelope RMS de 50 ms, ataque rápido, release lento — sem bombear e
sem cobrir a primeira sílaba), com fades de entrada/saída.

### 4. Voz ~10% mais humana (`backend/app/voice_humanize.py`)
Pós-processamento conservador do Kokoro, ligado por padrão
(`BEYOND_VOICE_HUMANIZE=0.10`; `0` desliga):
- microvariação de pitch/ritmo por frase (±~1,2%, queda no fim de
  afirmação, subida em pergunta);
- pausas naturais em pontuação (vírgula 70 ms … reticências 260 ms);
- EQ de presença (+2,5 dB em 2–5 kHz, −2 dB de aspereza, corte <80 Hz);
- compressão suave 2:1 acima de −18 dB;
- reverberação de sala muito sutil (wet ~4%, decaimento 0,25 s).
Não muda a identidade da voz — só tira o "robô chapado".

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
- A voz continua Kokoro: humanização é pós-processamento leve, não
  clonagem nem atuação. Voz clonada (Chatterbox/Qwen3-TTS) é roadmap.
- Ducking é por energia da voz, não por palavra; clímax musical
  sincronizado com cortes da timeline é roadmap.
