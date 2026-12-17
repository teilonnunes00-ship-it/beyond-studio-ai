# Banco Drive do Teilon — pasta "Banco de imagens"

Fonte oficial de imagens e takes de vídeo do Beyond Studio AI (decisão do Teilon,
14 dez 2026): a pasta **"Banco de imagens"** do Google Drive dele
(60 imagens espaciais JPG 1920×1080 16:9 na conexão, Cena 01–60, e
crescendo com o tempo).

## Regras
1. **Primeiro o Drive em cada tipo de material**, depois bancos
   externos (NASA, Pixabay, Wikimedia, Openverse, Internet Archive),
   IA só no que faltar. Preferência por vídeo (17 dez 2026): take de
   vídeo fiel da pasta vem antes da imagem parada; sem vídeo fiel na
   pasta, o diretor visual tenta vídeo externo gratuito antes de cair
   para imagem (Ken Burns) — cascata completa em
   `docs/BEYOND_VISUAL_AI.md`.
2. **Filtro de formato rígido**: a proporção da imagem precisa combinar
   com a do vídeo — 16:9 só em vídeo 16:9, 9:16 só em 9:16, 1:1 em 1:1
   (tolerância de 6%). Imagem quadrada com ≥720px no menor lado pode
   servir em qualquer formato (recorte central seguro). Imagem sem
   dimensões conhecidas é recusada. Sem imagem no formato certo, o plano
   cai para banco externo/IA e registra o motivo na cena
   (`drive_bank.rejected_format`).
3. **A pasta cresce sozinha**: o catálogo (só metadados: nome, tags do
   nome descritivo, dimensões, proporção) é relistado com cache curto
   (5 min) ou via `POST /api/drive-bank/sync`. Imagem nova entra sem
   recadastro. Só o material escolhido é baixado, sob demanda. Imagens e clipes de vídeo da pasta entram no catálogo (14 dez 2026, noite: 90 imagens + 20 clipes); o clipe de vídeo fiel é preferido à imagem parada (17 dez 2026, com portão de formato rígido 6%/resolução/duração mínima/relevância no diretor visual), e o filtro de formato vale igual para vídeo.
4. Origem sempre registrada: fonte "Drive do Teilon (Banco de
   imagens)", licença "Própria (Drive do Teilon)", autor Teilon,
   página do arquivo.

## Acesso
Pelo conector Google Drive suportado (`hatch_gws_cli drive ...`).
**Conectar o Drive é passo do Teilon**: sem conexão,
`GET /api/drive-bank/status` devolve `connected: false` e a URL de
conexão, e o Visual AI segue com os bancos externos (nada quebra,
nada é fingido). Nenhuma credencial passa pelo código.

Configuração por ambiente (opcional): `BEYOND_DRIVE_BANK_FOLDER_ID`
(troca a pasta), `BEYOND_DRIVE_CLI`, `BEYOND_DRIVE_BANK_CACHE`.

## Endpoints
- `GET /api/drive-bank/status` (autenticado) — conexão + catálogo.
- `POST /api/drive-bank/sync` (autenticado) — relista a pasta agora.
- `GET /api/drive-bank/capabilities` — o que existe e os limites.

## Limites honestos
- No Pod GPU o conector do Drive não existe: lá o banco oficial fica
  indisponível e o plano usa bancos externos/IA (o status declara).
- Tags vêm do nome descritivo; imagem com nome vago pode não ser achada
  pela busca (nomear como `Cena NN - Assunto (detalhes) - 16x9 WxH`).
