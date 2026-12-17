# Voz do narrador — preset "emocional limpa" (+ narradora feminina)

Pedido do Teilon (16 dez 2026): voz com menos ruído e toques de emoção,
igual à atualização do ElevenLabs, com modelos abertos e sem API
comercial. **Padrão continua Kokoro original** (decisão de 14 dez); o
preset é opt-in até ele aprovar ouvindo o A/B/C.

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

- **Masculino** `am_michael` — atual.
- **Feminino** `af_heart` — a voz en-US mais natural do Kokoro para
  documentário (`af_bella` fica como alternativa registrada).
- Seleção por produção: `BEYOND_VOICE_NARRATOR=masculino|feminino`;
  preset: `BEYOND_VOICE_PRESET=emocional_limpa`. Padrão inalterado.

Recomendação (decisão do Teilon): feminino combina com mistério,
emoção e temas de origem/vida; masculino com ciência dura, engenharia
e espaço profundo. Alternar narrador entre vídeos também vira teste de
retenção no loop dos últimos 10.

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
