# Só vídeo narrado (decisão do Teilon, 14 dez 2026)

> "Esse negócio de personagem coexistente não funciona, não estou
> criando vídeos de personagem, apenas vídeo narrado — deve ser isso
> que está atrasando o código."

## O que mudou

O BEYOND STUDIO AI é, por padrão e como caminho principal, um estúdio
de **vídeo narrado** (documentário/curiosidades): ideia/roteiro →
narração → cenas do tema → música de fundo → legendas → MP4.

Saiu do caminho normal:

- **Ficha de personagem**: UI sem o passo "Personagens" (formulário de
  4 → 3 passos), presets sem Caio/Brasa/Fogo no Peito (agora:
  documentário espacial, mistério do oceano, "E se...?", educativo),
  app Android sem campo de personagem, criação de produção sem as
  chamadas `POST /characters` (eram até 3 por produção).
- **Protagonista automático**: o pipeline não consulta mais a tabela
  de personagens nem cria a ficha "Protagonista"; nem pedido explícito
  no roteiro ("Caio", "protagonista", "Fogo no Peito") reativa.
- **Continuidade de personagem**: virou coerência visual do tema
  (paleta/grade/enquadramento). Câmeras do Diretor são do tema
  (plano aberto, zoom, panorâmica, voo), nunca rosto/mãos/olhar.
- **Prompts**: sem bíblia de personagem, sem identidade/figurino;
  prompt manda `narration only, no character, no protagonist, no
  people` e o negative prompt barra pessoa/personagem/rosto/mãos.
  Beyond Visual AI idem (menção a personagem não vira mais sinal de
  "personagem fictício consistente").
- **Previz**: nunca desenha boneco nem placa com nome.
- **GPU/ComfyUI**: keyframe é do tema narrado (FLUX); imagem de
  referência de personagem não é mais procurada.
- **API**: `GET/POST/DELETE` de personagens respondem **403** sem a
  flag; `GET /api/health` declara `mode: "video_narrado"` e
  `characters_enabled: false`. Estilo padrão: `documentario`.
- **Editor**: já não tinha personagem; segue timeline/legenda/textos.

## Flag legada

`BEYOND_CHARACTERS=1` reativa o sistema antigo inteiro (ficha,
continuidade, boneco no previz, referência, endpoints). Padrão:
**desligada**. Dados de personagem já salvos **não foram apagados** —
continuam no banco, só ignorados fora do caminho quente.
Fogo no Peito e Espírito do Signo seguem como projetos externos,
não como função do estúdio.

## Ganho medido (CPU desta máquina, 14 dez 2026)

Planejamento de 10 cenas (roteirista → diretor → continuidade →
produtor visual → áudio → bíblia), mediana de 5×20 planos:

| caminho | ms/plano |
|---|---|
| legado com personagem | 5,06 |
| narrado (ficha ignorada) | 4,16 |
| narrado (sem ficha) | 4,13 |

≈ **18% mais rápido no planejamento** e prompt médio **654 → 474
caracteres (−28%)**. Honestidade: planejamento é milissegundo perto
do render (minutos); o ganho de verdade é **complexidade fora do
caminho** — menos um passo na UI, menos chamadas de API por
produção, nenhuma consulta/criação de ficha, nenhum ramo de
personagem em agentes/previz/GPU/editor para dar errado (era a fonte
do protagonista genérico escuro nas produções de documentário).

## Limites

- Código legado continua no repo atrás da flag (não foi apagado);
  removê-lo de vez é uma limpeza futura, se o Teilon confirmar que
  nunca volta.
- Tabela `characters` e coluna `character_names` continuam no schema
  (compatibilidade com produções antigas); no caminho narrado vão
  vazias.
- Se o roteiro narrado citar um nome, ele aparece no texto da cena
  (é o texto do usuário), mas nenhuma ficha/identidade é injetada e
  o prompt manda não gerar personagem/pessoas.
