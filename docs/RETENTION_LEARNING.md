# Loop de aprendizado de retenção

Pedido do Teilon em 16 dez 2026, a partir da pesquisa do ChatGPT
(YouTube Scout, TubeScope, YouTube Channel Analyzer, RetentionDNA,
YouTube Analytics MCP, yt-analytics) e do print real do
documentário "What If You Flew Straight Through the Universe
Forever?" (15:00, duração média 4:42, retenção média 4:38 = 30,9%,
queda forte no início até ~33% e platô até o fim). Sem UI/site
(site aposentado; entrega é relatório/diagnóstico via Sol), sem
GPU, nada publicado, nenhuma alteração em vídeo publicado.

## Filtro dos projetos (verificado em 16 dez 2026)

| Projeto | Licença/estado | Decisão |
|---|---|---|
| YouTube Scout (AgriciDaniel) | MIT, ativo | Conceito outlier/momentum público; código não embutido (exige chave Data API, igual ao nosso adaptador). O próprio projeto declara: retenção/CTR de terceiros não existem em API nenhuma |
| TubeScope (konnen916) | MIT, extensão Firefox | Não embutido (browser, fora do motor); mesma matemática pública no nosso módulo |
| YouTube Channel Analyzer (2gosooclass) | MIT, pequeno | Não embutido; a "retenção" dele é OAuth do próprio canal, não de concorrente |
| RetentionDNA (jozai193) | MIT, hackathon | Conceito curva→quedas/picos→sugestões implementado do nosso jeito, sem código dele |
| YouTube Analytics MCP (gomcpgo) | MIT verificado, Go | Retenção verdadeira só do canal autorizado via OAuth; caminho adotado no nosso adaptador oficial, sem código dele |
| yt-analytics (anarchydata) | **Sem licença declarada** | Código não embutido; dashboard Streamlit fora do desenho; SQLite local adotado |

Regra que não muda: **retenção real de concorrente é dado privado**
— nenhuma ferramenta revela, e este módulo nunca promete nem estima
isso. Concorrente só com dado público.

## Caminho principal: YouTube Analytics API oficial (OAuth dele)

`backend/app/youtube_analytics.py` chama `reports.query` oficial e
traz, do canal que o Teilon conceder: curva de retenção por vídeo
(`audienceWatchRatio` × `elapsedVideoTimeRatio`), duração média,
% médio, tempo de exibição, views e fontes de tráfego
(`insightTrafficSourceType`). Histórico em SQLite local
(`data/retention-learning/history.db`) para comparar vídeos e
acompanhar a evolução; comparação é relatório, sem painel.

### O passo único do Teilon (quando ele quiser)

1. Num projeto Google Cloud dele (grátis), ativar **YouTube
   Analytics API** e **YouTube Data API v3** e criar um cliente
   OAuth "Desktop app". Client ID/secret vão para o ambiente/cofre
   (`YOUTUBE_OAUTH_CLIENT_ID`/`YOUTUBE_OAUTH_CLIENT_SECRET`) —
   **nunca no chat**.
2. `python3 scripts/retention_learning.py --auth-url` gera o link;
   ele abre logado na conta do canal Beyond Curious e autoriza uma
   vez (escopos somente leitura: `yt-analytics.readonly` +
   `youtube.readonly`). Nenhuma conta nova, nenhuma senha no chat.
3. O refresh token fica no cofre/ambiente
   (`YOUTUBE_OAUTH_REFRESH_TOKEN`) ou em arquivo 0600 apontado por
   `YOUTUBE_OAUTH_TOKEN_FILE` — nunca impresso, nunca commitado.

Enquanto ele não autorizar, nada quebra: a reserva abaixo funciona.

Limites da API: CTR/impressões não existem na Analytics API (só no
Studio/Reporting API) e não são prometidos; dados dos últimos 2–3
dias chegam atrasados; vídeo com poucas views pode não ter curva.

## Reserva: ingestão manual (CSV/print)

`backend/app/retention_learning.py`:

- **CSV** exportado do Studio (Analytics → Envolvimento → Retenção
  de público → exportar), tolerante a delimitador e cabeçalho PT/EN;
- **JSON**, incluindo a resposta oficial `reports.query`
  (`columnHeaders` + `rows`);
- **Marcos manuais** de print: `[(segundos ou "MM:SS", % retida)]`.
- Validação: pelo menos 2 pontos, timestamps dentro da duração,
  retenção 0–200% (replay pode passar de 100%).

## Análise e diagnóstico

Duração média estimada (integral da curva), % médio, marcos
0:30/25%/50%/75%/fim, ponto de 50%, quedas mais bruscas em janelas
de 30s/60s, perda no 1º minuto, platôs, picos de replay e perda por
capítulo/cena quando o plano existe. Diagnóstico e sugestões em
português, sempre para os **próximos** vídeos (gancho, reengate
antes da queda, encurtar trecho expositivo, pattern interrupt) —
nunca mexer no vídeo publicado.

Exemplo real (print de 16 dez 2026), gerado por
`python3 scripts/retention_learning.py --example-documentary` em
`data/demo-retention-learning/retention-learning.md`: queda inicial
forte (−52pp no 1º minuto, metade sai até ~01:00), platô de núcleo
fiel até o fim → problema é a porta de entrada (gancho/embalagem),
não o miolo. Marcos de print são aproximados (média calculada
32,7% × reportada 30,9%); o CSV é a fonte precisa. Números de
exemplo da pesquisa do ChatGPT (68%, 05:42) são fictícios e não são
usados como dado em lugar nenhum.

## Loop com os agentes de retenção

Regras aprendidas de curvas reais (`hook_drop`, `faithful_core`,
`chapter_drop`) são salvas em `data/retention-learning/rules.json`
(`--save-rules` ou `save_rules: true` na API) e o QC pré-render
(`retention.py`) passa a considerá-las como **aviso** com timestamp
— ex.: 1ª frase sem pergunta/número/promessa quando curva anterior
perdeu muito no 1º minuto; trecho sem reengate acima do alvo
aprendido. Aviso não reescreve roteiro nem muda nota sozinho;
roteiro fornecido continua intocável sem aprovação.

## Coração do loop: últimos 10 vídeos + briefing

Intenção confirmada por Teilon: os agentes estudam a retenção dos
**últimos 10 vídeos do canal**, longos e Shorts separados por
formato (janela rolante em `retention_briefing.py`), para melhorar
a criação do próximo e evoluir no nicho dele. Padrões agregados da
janela: onde cai em média (perda no 1º minuto, ponto típico da
maior queda), qual abertura segura mais aos 0:30, duração média vs
duração do vídeo, temas/estruturas e faixas de duração com melhor
retenção, vencedores e piores.

Antes de cada nova produção, o **briefing de retenção**
(`data/retention-learning/briefing-long|short.json/.md`) traz metas
concretas — segurar X% aos 0:30, reengate antes do ponto típico de
queda, teto de trecho sem pattern interrupt —, o que repetir dos
vencedores e o que evitar dos piores, com cobertura honesta
("N/10 vídeos com dados") e nível de confiança. Agentes de
roteiro/ritmo consultam; o QC pré-render cobra as metas como aviso
com timestamp. Briefing orienta, QC cobra, roteiro nunca é
reescrito sem aprovação dele.

Atualização: a cada novo vídeo publicado, com OAuth autorizado,
`sync_latest_videos` (API/CLI `--sync-latest`) puxa os últimos
vídeos, grava no SQLite e regenera briefings + regras sozinho. Sem
OAuth, entrada manual por vídeo (CSV/print, `register-manual`) e o
briefing avisa quantos dos 10 já têm dados. Estado inicial:
documentário registrado manualmente = **1/10 longos**.

## Concorrentes: só dado público

Views, idade, views/dia, outlier vs mediana do canal, duração,
título — via YouTube Data API oficial com chave do próprio Teilon
(`YOUTUBE_API_KEY`). Sem chave, adaptador **desligado**: sem
scraping, sem fingir dado, respeitando quota/termos.

## API e CLI

- `GET /api/retention/learning/capabilities`
- `POST /api/retention/learning/analyze` (CSV/JSON/marcos)
- `POST /api/retention/learning/public-analysis` (dado público)
- `GET /api/retention/learning/analytics/status`
- `POST /api/retention/learning/analytics/fetch` (token só por
  ambiente/cofre; sem autorização → `not_authorized`)
- `GET /api/retention/learning/history` (SQLite + comparação)
- `GET /api/retention/learning/briefing?fmt=long|short`
- `POST /api/retention/learning/sync-latest` (janela dos 10)
- `POST /api/retention/learning/register-manual` (CSV/print)
- CLI: `scripts/retention_learning.py` (`--example-documentary`,
  arquivo CSV/JSON, `--auth-url`, `--exchange-code-env`,
  `--fetch-video ID --duration SEG`, `--history`, `--save-rules`,
  `--briefing long|short`, `--sync-latest`)

## Limites honestos

- Amostra pequena de views torna a curva ruidosa (o documentário
  tinha ~23 views na checagem: cada espectador move vários pp).
- Correlação não é causa: diagnóstico é hipótese de edição,
  validada só na próxima curva.
- Marcos de print são aproximados; CSV/API são as fontes precisas.
- Nada aqui altera título/thumbnail/descrição de vídeo publicado,
  publica ou agenda sem o ok do Teilon (loop de resultado cauteloso,
  `docs/RESULT_LOOP.md`).
