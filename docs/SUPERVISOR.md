# Supervisor — agente monitorador dos agentes

Pedido do Teilon (16 dez 2026): *"um agente monitorador que monitora os
agentes para garantir que eles consigam entregar um bom resultado sem
cometer erros"*.

Código: `backend/app/supervisor.py` · Testes: `tests/test_supervisor.py`
(erros plantados dos tipos reais do canal).

## Desenho

Cada agente/etapa reporta início, saída e autoverificação
(`Supervisor.stage()` / `record()`). O supervisor **não confia no
autorrelato**: valida a saída contra critérios objetivos.

| Agente | Critério objetivo |
|---|---|
| Roteiro | sem placeholder, sem cena vazia, soma de durações no alvo, gancho na 1ª cena |
| Visual/banco | imagem não repetida sem declaração |
| Auditoria visual | imagem coerente com a narração (metadados; Urano ≠ Netuno) |
| Efeitos/transições | sem monotonia (>2 iguais seguidas), glitch ≤1/6 das cenas |
| Stickers/posicionamento | overlay fora da faixa da legenda (termina acima de 82% da altura) |
| Melodia | loudness −18..−12 LUFS; melodia no máximo 12 dB abaixo da voz |
| Legenda | ≥85% das palavras casadas com a voz; estimativa proporcional não passa calada |
| Retenção/QC | QC do plano ≥70; cobertura do briefing dos últimos 10 declarada |
| Créditos | autor + licença + origem de cada item usado; licença NC bloqueia |
| Montagem | arquivo existe, abre (ffprobe), duração/resolução/formato/áudio conferem |

Exceção de etapa opcional (sticker, whoosh, posicionamento) vira
registro (`note_optional_failure`) — nunca erro silencioso.

## Correção automática segura (com limite de tentativas)

- trocar imagem bloqueada pela alternativa do banco que passa na
  auditoria (revalida depois);
- mover overlay para fora da faixa da legenda;
- registrar ganho de melodia/loudness para o remix.

O que não é seguro vira **escalação** para Teilon/Sol com causa e
opção (ex.: imagem incoerente sem alternativa, legenda
dessincronizada, crédito faltando). Nunca trava em silêncio, nunca
anuncia sucesso sem verificar, **nunca publica, gasta ou liga GPU**.

## Nota, relatório e aprendizado

- Nota 0–100 por severidade dos problemas abertos
  (crítico −25, alto −12, médio −5, baixo −2) e veredito:
  `aprovado` / `aprovado_com_ressalvas` / `precisa_decisao`.
- Por produção: `supervisor.json` + `supervisor.md` junto ao vídeo
  (quem fez, o que conferiu, o que corrigiu, o que escalou).
- Histórico em `data/supervisor/history.jsonl`; erro que se repete
  ≥3 vezes vira **regra de prevenção** (`recurring_rules()`), para os
  agentes consultarem antes de repetir o erro.

## Integração

- Pipeline: roda no QC final (`pipeline.quality_control`), resumo no
  `qc_json` e evento "Supervisor" no diário da produção.
- API: `GET /api/supervisor/capabilities`,
  `POST /api/supervisor/check` (valida um contexto),
  `GET /api/supervisor/status` (regras aprendidas).
- Controles: `BEYOND_SUPERVISOR=0` desliga;
  `BEYOND_SUPERVISOR_MAX_ATTEMPTS` (padrão 2); opções por produção na
  bíblia, chave `supervisor` (limiares ajustáveis).

## Melhorias incorporadas junto

1. **Erro silencioso eliminado como categoria**: etapa opcional que
   falha é registrada e entra na nota.
2. **Imagem repetida** sem declaração vira aviso (antes passava).
3. **Licença NC** em crédito bloqueia (risco real de canal).
4. **Placeholder** no roteiro é crítico, não detalhe.
5. **Briefing incompleto** (ex.: 1/10 vídeos) aparece como ressalva,
   para a meta não parecer mais confiável do que é.
6. **Regras de prevenção** a partir do histórico de erros.

Dependem de decisão do Teilon (não implementadas): modelo de visão
local para enxergar a imagem de verdade (peso/GPU), remix automático
de áudio aplicado sem revisão (hoje registra o ganho), e bloquear a
entrega quando o veredito é `precisa_decisao` (hoje entrega com o
alerta destacado).

## Limites honestos

- Sem modelo de visão grande local, coerência de imagem é validada
  por metadados (nome/tags/descrição) + sinal fraco de cor. Metadado
  mentiroso pode passar — nome descritivo no banco continua essencial.
- A nota mede critérios objetivos, não qualidade artística nem
  retenção real.
- Correção de áudio é registrada como ajuste para remix; o supervisor
  não re-renderiza vídeo por conta própria.

## Calibragem 17 dez 2026 — respiro de cena e melodia pós-ducking

O vídeo "What If the Sun Vanished? The First 24 Hours" levou nota
0/100 (longo) e 61/100 (Short) por dois critérios mal medidos, não
por defeito confirmado. Correção sem afrouxar a régua:

1. **Pausas**: cada respiro de virada de cena (narração ~8,5s em cena
   de 10s) virava aviso médio, dezenas de vezes. Agora o agente de
   áudio classifica o gap: cruzando virada de cena é respiro
   planejado — ok até 2,0s (`scene_breath_max_s`), aviso médio
   (`respiro_longo`) até 2,8s e silêncio morto alto
   (`silencio_morto`) acima de 2,8s (`dead_silence_s`). Pausa no meio
   da fala continua aviso acima de 0,9s e alto acima de 2,8s. O
   supervisor fiscaliza a classificação (`pauses`/`breaths` do
   relatório de fala) em vez de punir todo gap > 0,9s; relatório
   antigo sem classificação mantém a régua conservadora.
2. **Melodia**: o RMS bruto da cama contínua (−19,5 dB) era comparado
   ao RMS da voz com silêncios (−25,2 dB) e virava "cobre a fala".
   Na mixagem a cama é normalizada (−18 dB) e duckada sob a fala
   (base −9 + duck −6): medida pós-ducking nas janelas de fala, a
   melodia fica a −32,2 dB contra voz ativa a −23,2 dB — gap de
   9,1 dB, audível sem cobrir. Agora `check_audio`/`check_music`
   julgam nessa ordem de evidência: medição pós-ducking
   (`music_under_voice_rms_db` × `voice_active_rms_db`, helper
   `audio_agent.measure_under_voice`), ganho de ducking conhecido
   sobre a cama normalizada, e RMS bruto só sem ducking. Ducking
   declarado sem medição/ganho vira aviso
   `melodia_nao_medida_pos_ducking` — não condena nem absolve. Os
   dois lados continuam pegando: gap pós-ducking < 3 dB é
   `melodia_cobre_voz` (alto, escalação p/ remix) e gap > 12 dB é
   `melodia_inaudivel` (crítico, o erro real do buraco negro).

Testes dos dois lados em `tests/test_audio_agent.py` e
`tests/test_supervisor.py` (respiro ok × silêncio morto pego;
ducking ok × música alta sem ducking/cobrindo pós-ducking pega).
