# Agente de Áudio — verifica, orquestra e corrige o som

Pedido do Teilon (16 dez 2026), depois do A/B/C das vozes com
"falhas nas falas". Módulo: `backend/app/audio_agent.py`.
Divisão: o **supervisor fiscaliza** a produção inteira; o **agente de
áudio executa, verifica e corrige** o som cena a cena. O relatório
dele entra no contexto do supervisor (`audio_agent_report` /
`speech_report`), que transforma problema aberto em escalação.

## Responsabilidades

1. **Verificar áudios e músicas**
   - Narração: transcrição Whisper × roteiro palavra a palavra
     (palavra comida/trocada com timestamp), pronúncia de
     números/nomes via equivalência de tokens (`49` = `forty-nine`,
     `TNT` = `tee en tee`), pausas longas no meio da fala,
     artefatos (cliques de emenda, silêncio demais), ruído/SNR.
   - Melodia: audível sob a voz (gap medido, teto 12 dB), clima
     certo — **nunca animada em terror/suspense/mistério** —,
     ducking presente, transição entre cenas sem corte brusco de
     nível (>9 dB).
   - Mix final: LUFS −18..−12, true peak ≤ −1 dBTP, voz inteligível.
2. **Orquestrar com o visual** (`orchestrate`): evento na tela →
   resposta do áudio. Entrada de capítulo (sobe intensidade, pausa
   antes), revelação/pattern interrupt (impacto suave + respiro),
   número forte/pergunta (duck extra), troca de era/planeta
   (transição suave). Intensidade da música por clima da cena.
   Divergência áudio×imagem (música animada em cena sombria) é
   sinalizada como erro crítico.
3. **Garantir falas corretas**: `verify_speech` checa cada fala
   contra o roteiro antes da entrega; correção segura com limite de
   tentativas — normalizar o texto para o TTS
   (`voice.normalize_text_for_tts`: número por extenso, sigla
   fonética, travessão sem pausa longa) e regenerar o trecho via
   callback do pipeline. O resto escala para Teilon/Sol com causa,
   palavras e timestamps. Nunca publica, gasta ou liga GPU.

## Transcrição em blocos

`transcribe_speech_file` usa blocos de ~15 s (via `caption_sync`,
modelo local + cache). Motivo medido: o Whisper no arquivo inteiro
derrubava um trecho inteiro da transcrição com o áudio presente
(última frase do A/B/C); em blocos, recupera.

## Integração e controles

- Pipeline: `quality_control` roda o agente sobre as cenas
  (orquestração + clima) e passa o relatório ao supervisor;
  plano de áudio fica no `qc_json` (`audio_agent.plan`).
- API: `GET /api/audio-agent/capabilities`,
  `POST /api/audio-agent/check` (cenas, fala × roteiro com palavras
  ouvidas, melodia, mix, níveis por cena).
- Controles: `BEYOND_AUDIO_AGENT=0` desliga;
  `BEYOND_AUDIO_AGENT_MAX_ATTEMPTS`; bíblia `audio_agent` com
  limiares (`speech_min_ratio` 0,88, `max_pause_s` 1,25 etc.).

## Limites honestos

Transcrição é do Whisper base local e pode errar a palavra — limiar
tolerante + escalação, não bloqueio cego. Clima da melodia é julgado
por plano/metadados e energia medida, não por ouvido musical.
Sincronia fina palavra×imagem depende dos timestamps do Whisper.

## Calibragem 17 dez 2026 — respiro de cena e melodia pós-ducking

Motivo: nota 0/100 do vídeo do Sol por medição errada (ver
`docs/SUPERVISOR.md`). No agente de áudio:

- `check_speech(..., scene_boundaries=[...])` ou `scene_seconds=10`:
  gap cruzando virada de cena é respiro planejado (ok até 2,0s, vai
  p/ `breaths`, não p/ `pauses`); 2,0–2,8s é `respiro_longo` médio;
  acima de 2,8s é `silencio_morto` alto. Meio de fala: > 1,25s aviso (timestamps do Whisper inflam ~0,45s sobre o silêncio acústico; pausa de frase natural de 0,55s lê 1,0–1,1s),
  > 2,8s alto. Sem fronteiras, tudo é meio de fala (conservador).
- `check_music` julga a melodia pós-ducking: medição sob a fala
  (`measure_under_voice(voz, cama_duckada, sr)` — RMS nas janelas de
  fala ativa), ou ganho conhecido (`bed_rms_db + ducking_gain_db`),
  ou RMS bruto só sem ducking. Gap < 3 dB cobre a voz (alto);
  gap > 12 dB inaudível (crítico). Ducking sem medição vira aviso
  `melodia_nao_medida_pos_ducking`, nunca veredito inventado.
- Produções devem passar `scene_seconds`/fronteiras na checagem de
  fala e a medição pós-ducking na de melodia (o `build.py` do vídeo
  do Sol é o exemplo).
