# Voz do narrador — preset "emocional limpa" (+ narradora feminina)

Pedido do Teilon (16 dez 2026): voz com menos ruído e toques de emoção,
igual à atualização do ElevenLabs, com modelos abertos e sem API
comercial. **Decisão de 17 dez 2026: a v2 corrigida foi APROVADA
ouvindo o A/B/C e virou o novo padrão** — narrador masculino emocional
para ciência, narradora feminina (`af_heart`) para mistério/emoção.
O Kokoro original continua como opção explícita
(`BEYOND_VOICE_PRESET=original` ou `voice_preset="original"` na
produção/cena), sem processamento nenhum. O supervisor continua
validando piso de ruído/SNR do relatório de voz
(`scene_*_voice_report.json`, pior cena no QC) e o agente de áudio
continua conferindo fala × roteiro.

## Filtro ElevenLabs × aberto

O Eleven v3 dirige a atuação com **tags inline** (`[whispers]`,
`[excited]`, `[curious]`, `[sighs]`), pontuação/ reticências como pausa
e peso, maiúsculas como ênfase, e estabilidade criativa/natural/robusta.
É modelo fechado, pago por caractere, com clonagem — fora do desenho do
estúdio (aberto, custo US$0, sem API comercial).

Equivalente nosso, em CPU (`backend/app/voice.py`):

- **Limpeza mensurável**: portão espectral com perfil de ruído estimado
  dos silêncios, de-esser dinâmico (5,5–9 kHz), EQ de presença,
  compressão suave. SNR e piso de ruído medidos antes/depois; o
  supervisor valida (piso ≤ −45 dB, SNR ≥ 25 dB).
- **Emoção por clima**: a direção de entrega segue o clima da cena do
  diretor existente — ritmo, pitch, energia e pausas variam (suspense
  lento/grave/pausas longas ≈ `[whispers]`; descoberta com energia ≈
  `[amazed]`; ação rápida ≈ `[excited]`; contemplativo calmo ≈
  `[calmly]`), ênfase em números/perguntas, queda afirmativa e subida
  de pergunta. É prosódia/pós-processo, **não atuação humana**: não gera
  risada, suspiro nem sussurro de verdade, e não é clonagem.
- **TTS aberto**: Kokoro-82M (Apache-2.0) segue sendo o melhor custo/
  qualidade em CPU para inglês neste desenho. Alternativas avaliadas e
  não importadas: Chatterbox (MIT, clonagem/emoção, mas pesado p/ CPU e
  clonagem fora do escopo), Piper (leve, menos natural), XTTS/F5
  (licença/peso). Sem peso morto: melhora vem do pós-processo.

## Narradores

- **Masculino emocional** `am_michael` (pt-BR: `pm_alex`) — ciência,
  documentário, engenharia, espaço profundo.
- **Feminino** `af_heart` (pt-BR: `pf_dora`) — mistério/emoção; a voz
  en-US mais natural do Kokoro para documentário (`af_bella` fica como
  alternativa registrada).
- Seleção por produção: `BEYOND_VOICE_NARRATOR=auto|masculino|feminino`
  (padrão `auto`: o clima dominante da produção decide — misterioso,
  terror/suspense, triste/emocional e romântico vão de narradora
  feminina; os demais climas, de narrador masculino — sem alternar no
  meio do vídeo). Pedido explícito sempre vence o clima.
- Preset: `BEYOND_VOICE_PRESET=emocional_limpa` é o padrão aprovado;
  `=original` volta ao Kokoro sem processamento. Humanização legada
  (`BEYOND_VOICE_HUMANIZE>0`) só roda junto do original explícito.

Alternar narrador entre vídeos também vira teste de retenção no loop
dos últimos 10.

## A/B/C — abertura da Voyager (mesmo trecho)

Em `data/demo-voice/`:

| | Arquivo | Duração | Loudness | Piso de ruído | SNR |
|---|---|---|---|---|---|
| A original | `ab-A-original.wav` | 21,7s | −23,9 LUFS | −63,8 dB | 44,1 dB |
| B masculino limpa | `ab-B-masculino-emocional-limpa.wav` | 23,8s | −23,5 LUFS | −63,6 dB | 44,4 dB |
| C feminina limpa | `ab-C-feminina-emocional-limpa.wav` | 22,1s | −22,0 LUFS | −83,5 dB | 66,5 dB |

Honestidade da medição: a voz sintética do Kokoro já nasce limpa
(piso ≈ −64 dB), então no masculino a limpeza quase não tem o que tirar
— o ganho ali é de-esser/EQ e a prosódia (pausas e ênfase alongam o
trecho em ~2s). Na feminina o portão derrubou o piso em 16,8 dB. Em
material com ruído real (teste plantado), a redução passa de 3 dB de
SNR com folga. O que muda ao ouvido é principalmente entrega: pausas
respiradas, ênfase nos números (49 anos, 26 bilhões, 1.500×) e energia
de descoberta no clima épico espacial.

## Limites

Emoção é direção de prosódia, não atuação; limpeza não inventa detalhe
que o TTS não gerou; alongar pausas muda a duração da cena (o pipeline
já ajusta velocidade ao alvo). API: `GET /api/voice/capabilities`.

## Correção das "falhas nas falas" (16 dez 2026, noite)

Teilon ouviu o A/B/C e apontou falhas. Diagnóstico com transcrição
Whisper + medição, e correção:

| Falha | Evidência | Causa | Correção |
|---|---|---|---|
| Pausa no meio da frase | silêncio de ~0,7 s depois de "Because" no B; cortes proporcionais caíam dentro da palavra | fronteiras de frase proporcionais aos caracteres, sem olhar o áudio | cortes só no silêncio real (`_phrase_bounds_audio`); sem silêncio perto, frases se fundem e não há corte |
| Fala picotada | lista "distance, fuel, energy" com 0,5–0,8 s entre itens; B com 23,7% de silêncio | pausas do Kokoro + pausas inseridas pelo preset | teto de silêncio (0,45 s; 0,65 s em clima sombrio), pausa extra com teto de 0,12 s |
| "TNT" como "T and T" | transcrição do A/B masculino | sigla lida arrastada no contexto | `normalize_text_for_tts`: sigla fonética ("tee en tee"), número por extenso, travessão vira vírgula |
| "S" comido/mole | banda de sibilância −5,8 dB no B | de-esser forte (6 dB) + EQ −2 dB na mesma banda | de-esser suave (limiar −22 dB, máx. 3 dB), EQ 0,4 |
| Artefato em voz limpa | SNR medido piorava 44→41 dB ao processar | portão espectral em voz sintética já limpa (piso −64 dB) | limpeza só quando piso > −52 dB; portão mais conservador e suavizado em tempo+frequência |
| Cliques/aspereza nas emendas | salto de pitch/ganho por frase sem fade; interpolação linear | reamostragem linear + ganho seco | reamostragem por FFT, fade de 12 ms nas bordas, variação de ritmo ≤ ±2,5% |

A/B/C corrigido ao lado dos antigos (nada apagado):
`ab-A-original-v2.wav` (20,5 s), `ab-B-masculino-emocional-limpa-v2.wav`
(20,8 s), `ab-C-feminina-emocional-limpa-v2.wav` (18,5 s). Verificação
do agente de áudio (transcrição em blocos × roteiro): ratio 1,00 /
1,00 / 1,00, sem palavra comida; o B antigo caía para 0,67 na
transcrição de arquivo inteiro. Relatório completo em
`data/demo-voice/falhas-corrigidas.md`.

Limite que resta: o Kokoro ainda hesita em alguns números/nomes e a
emoção é prosódia, não atuação. Quem garante a fala é o agente de
áudio (`docs/AUDIO_AGENT.md`): checa cada fala contra o roteiro e
regenera/escala quando diverge.
