# BEYOND VISUAL AI — Inteligência Visual Integrada

Módulo definido pelo Teilon em 13 dez 2026. O Beyond Visual AI é o
**diretor visual inteligente** do Beyond Studio AI: não gera imagens
simplesmente — decide quais imagens são necessárias, procura material
nos bancos disponíveis e gera somente o que estiver faltando.

> **Regra principal:** planejar primeiro, pesquisar nos bancos quando
> necessário, gerar quando necessário e permitir edição humana em todas
> as etapas visuais. Priorizar o material adequado, não gerar tudo por IA.

Não é um aplicativo independente nem ferramenta genérica de imagem: é
uma etapa nativa da produção, trabalhando com os agentes Writer,
Director, Art Director, Continuity, Visual Producer, Audio Director,
Editor e QC.

## Fluxo

### Etapa 1 — Roteiro do vídeo
Recebe a narração/roteiro e identifica o conteúdo de cada trecho.

### Etapa 2 — Planejamento visual inteligente
- Divide a narração em cenas (duração estimada pela narração).
- Define o que cada cena precisa mostrar.
- Escolhe o tipo de material: **foto real, vídeo de arquivo, imagem
  gerada por IA, ilustração, CGI/animação ou composição própria**.
- Determina duração, enquadramento (proporção/resolução) e movimento
  (ex.: zoom lento/Ken Burns, movimento do clipe).

### Etapa 3 — Busca e geração de materiais
- **Preferência por vídeo (decisão do Teilon, 17 dez 2026):** pequenos
  takes de vídeo dos bancos antes de imagem parada. **Regra de fonte
  (Teilon, 17 dez 2026): take de vídeo nunca vem do banco do Drive** —
  vídeo só de bancos externos (Mixkit, Pixabay, NASA, Internet Archive,
  Wikimedia); o Drive é a fonte das imagens geradas dele. Cascata por
  cena: vídeo de banco externo gratuito → imagem do Drive → imagem
  externa (imagem sempre com Ken Burns) → IA só no que faltar. MP4 do
  Drive é ignorado pelo diretor visual (`drive_bank.videos_ignored`). O take só é preferido se passar no portão de fidelidade/
  qualidade (`visual_ai.video_gate`): licença comercial registrada,
  relevância mínima ao conteúdo da cena, formato rígido do vídeo
  (16:9/9:16/1:1 com 6% de tolerância, dimensões conhecidas),
  resolução mínima (menor lado ≥480px, maior ≥854px) e duração mínima
  útil (≥3s). Sem take fiel, o fallback é imagem com Ken Burns e o
  motivo da recusa fica registrado na cena
  (`media_preference.video_rejected_reasons`). Vídeo fiel também não
  atropela imagem já conhecida muito melhor (margem de pontuação
  0,35, ex.: imagem excelente do Drive x take externo fraco).
- **Bancos de mídia:** imagem parada: Drive do Teilon primeiro, depois
  externos. Take de vídeo: só externos — NASA, Pixabay, Wikimedia
  Commons, Openverse, Internet Archive e Mixkit (Pexels quando a
  emissão de chaves reabrir); nunca MP4 do Drive.
- **Mixkit (Envato, 17 dez 2026):** sem API pública e os termos proíbem
  scripts/bots para baixar em massa ou raspar a biblioteca — não há
  busca automática. Item é escolhido um a um no navegador
  (`mixkit_browse_url`) e registrado via
  `POST /api/stock/mixkit/register`, que confere a licença na página
  pública do item. Só entra **Mixkit Stock Video Free License**: uso
  comercial incl. YouTube monetizado, sem atribuição obrigatória (crédito
  registrado mesmo assim). Item sob **Restricted License** (só uso
  pessoal/não comercial — comum nos clipes de espaço, com download
  grátis 720p pessoal e versão comercial via Envato) é rejeitado.
  Registrados ficam em `data/mixkit_registry.json` e entram na cascata
  dos externos com origem/autor/licença/página; formato rígido e
  portão do take valem igual. Não redistribuir item isolado como stock. Priorizar fontes
  confiáveis e material relevante; verificar licença e atribuição;
  **registrar a origem de cada material** (fonte, autor, licença,
  página). Não gerar por IA o que o banco já resolve bem.
- **Geração por IA:** FLUX e modelos abertos via ComfyUI, só para a cena
  sem material adequado. Estilo padrão: documentário cinematográfico
  Beyond Curious (brilhante, colorido, alto contraste). Lotes e
  resoluções configuráveis.
- O sistema compara os candidatos (relevância, licença, resolução,
  fonte) e escolhe o material adequado para cada cena; candidato fora
  de contexto ou com licença incompatível é descartado.

### Etapa 4 — Revisão e edição (storyboard)
- Visualizar todas as cenas em storyboard.
- Aprovar ou rejeitar cada cena.
- Substituir por outra imagem/vídeo do banco.
- Gerar nova imagem por IA (só aquela cena).
- Editar imagem existente com instruções de texto; image-to-image,
  inpainting e outpainting quando suportados pelos modelos.
- Ajustar enquadramento, proporção e resolução.
- Alterar uma cena preserva os demais elementos do vídeo.

### Produção do vídeo
Material aprovado segue para animação, montagem, narração, música e
legendas. Pode servir como cena estática com movimento de câmera,
keyframe de referência para geração de vídeo (FLUX → Wan I2V),
elemento de composição ou ilustração.

## Exemplo (Júpiter)
| Cena | Decisão |
|---|---|
| Imagem científica real de Júpiter | Buscar na NASA |
| Representação artística de um fenômeno | Gerar com IA (FLUX) |
| Animação de uma tempestade | Gerar/animar imagem (CGI/animação) |
| Comparação de dimensões planetárias | Composição visual própria |

## Recursos do editor
| Recurso | Função |
|---|---|
| Planejamento automático | Planeja todas as cenas antes da produção |
| Busca em bancos | Encontra imagens e vídeos reais relevantes |
| Geração de imagem | Cria o que não existe nos bancos |
| Edição por texto | Alterações descrevendo o que deseja |
| Image-to-image | Imagem existente como referência de outra |
| Substituição | Troca somente o material de uma cena |
| Consistência visual | Personagens, objetos e ambientes coerentes |
| Aprovação manual | Revisar antes de produzir o vídeo |

## Implementado (13 dez 2026)
- `backend/app/visual_ai.py` — planejador real:
  - `split_scenes`: narração → cenas com duração estimada/reescalada;
  - `classify`: tipo de material por heurísticas transparentes e
    nomeadas (composição, IA, ilustração, animação, vídeo, foto real),
    com o motivo registrado em cada cena;
  - busca de candidatos via `stock.search` (bancos reais), pontuação
    por relevância/licença/resolução/fonte e escolha do adequado,
    com preferência vídeo > imagem e portão do take (17 dez 2026;
    política exposta em `media_policy` do plano e em
    `GET /api/visual/capabilities`);
  - licença incompatível (NC/ND/desconhecida) é rejeitada;
  - cena sem material adequado → `gerar_ia` com prompt FLUX pronto
    (estilo padrão, prompt negativo, resolução por proporção);
  - registro de atribuição por cena (fonte/autor/licença/página).
- Endpoints autenticados:
  - `POST /api/visual/plan` — plano visual completo (com ou sem busca
    nos bancos; não gera imagem nem liga GPU);
  - `GET /api/visual/capabilities` — o que existe vs. roadmap.
- Testes em `tests/test_visual_ai.py` (planejamento, decisão banco vs
  IA, licença, registro de origem, endpoint).

## Roadmap (ainda NÃO existe — não fingir)
- Storyboard visual na interface (aprovar/rejeitar/substituir por cena)
  consumindo o plano de `POST /api/visual/plan`;
- edição por texto e image-to-image sobre o material escolhido;
- inpainting/outpainting conforme suporte dos modelos no ComfyUI;
- geração FLUX em lote direto do plano aprovado (GPU ligada pelo dono);
- consistência visual reforçada (referência/LoRA de personagem).
