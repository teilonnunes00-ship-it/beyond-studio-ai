# Posicionamento inteligente de overlays (smart_placement.py)

Pedido do Teilon em 15 dez 2026, a partir da pesquisa que ele trouxe
do ChatGPT (computer vision + visual saliency + automatic layout,
estilo SmartOverlays). Filtrado para vídeo narrado sem GPU e só o
necessário — sem UI/site (o estúdio é operado pelo Sol), nada
publicado.

## O problema real nosso
Stickers, pop-ups de texto (gancho/pergunta de reengate/número forte),
título de abertura e CTA iam para **posições fixas** e podiam cair
sobre o objeto principal da cena (planeta, rosto, telescópio) ou
sobre área clara/movimentada sem contraste para o texto. Agora cada
elemento é posicionado pela análise do frame da própria cena.

## Filtro de tecnologias (verificado no ambiente em 15 dez 2026)
| tecnologia | decisão | por quê |
|---|---|---|
| OpenCV | **não instalado** no venv; saliência leve com **numpy/PIL** | nenhuma dependência pesada baixada sem necessidade; gradiente + contraste local + saturação + desvio de brilho resolvem o problema nosso |
| Haar de rosto (OpenCV) | adaptador opcional detectado em tempo de execução | se o OpenCV um dia entrar no ambiente, o rosto ganha proteção extra automaticamente; sem ele, o rosto é protegido como região saliente. Nunca finge detecção |
| YOLO (Ultralytics) | **fora, sem código no repo** | licença **AGPL** incompatível com o uso pretendido sem licença comercial |
| SAM 2 | roadmap | pesado/GPU e desnecessário para imagem parada com Ken Burns |
| MediaPipe / ByteTrack | roadmap | rastreamento de pessoa não é o caso do vídeo narrado (sem personagem); só faria sentido se o estúdio voltar a ter personagem em movimento |

## Como funciona
1. **Análise de cena** — na montagem (`pipeline.assemble` e
   `editor.assemble_cached`), 1 frame é extraído da base por cena que
   tem overlay. Mapa de atenção clássico: gradiente (detalhe/borda)
   34% + contraste local 26% + saturação 20% + desvio de brilho 20%,
   com prior leve de centro. Saem também a região saliente (bbox/
   centroide), a área livre e escura para texto, rostos (se houver
   OpenCV) e a validação de contraste da zona da legenda.
2. **Pontuação de posicionamento** — candidatos nomeados (cantos,
   topo, laterais, centro, acima da legenda) dentro da área segura do
   aspecto (16:9: rodapé da legenda reservado; 9:16: também topo e
   trilho direito de botões do Shorts). Score 0–100:
   - evitar região saliente/rosto: **40**
   - contraste/legibilidade do fundo (texto pede fundo escuro e
     uniforme; sticker pede fundo calmo): **25**
   - distância da legenda: **10**
   - equilíbrio (sticker no canto, texto centrado): **10**
   - continuidade entre cenas vizinhas (não pular de lado sem
     motivo): **15**
   - colisão com outro overlay simultâneo: **desconta até 30**
3. **Aplicação** — sticker vai para a coordenada exata do retângulo
   escolhido (FFmpeg), pop-up/destaque/título/CTA via `\pos` no ASS.
   Score e motivo ficam registrados por cena em
   `smart-placement.json` + `.md` junto à produção (e no diário;
   no editor, também nas stats).
4. **Fallback declarado** — se a análise falhar ou o recurso estiver
   desligado, volta para a posição fixa atual e o motivo diz isso.
   Posicionamento nunca derruba a produção.
5. **Legenda** — continua na zona segura inferior, sem mover; só
   validamos o fundo (luminância/detalhe) e recomendamos contorno
   forte ou caixa semitransparente quando o fundo é claro/movimentado.

## Controles
- Env: `BEYOND_SMART_PLACEMENT=0` desliga tudo.
- Por produção: `bible_json.smart_placement` — bool ou dict
  (`enabled`, `face_protection`, `caption_check`, `continuity`,
  `title_position`, `cta_position` forçados).
- Por cena: `scene["placement"] = "top_left"` força a posição,
  dict por elemento (`{"sticker": "center_left", "popup": "top_left"}`)
  ou `"off"` desliga na cena. Posição de sticker forçada na cena
  (`scene["sticker"] = {"id": ..., "position": ...}`) é respeitada.
- API: `GET /api/smart-placement/capabilities` (sem UI).

## Demo
`scripts/demo_smart_placement.py` gera `data/demo-smart-placement.mp4`
(24s): as mesmas 3 cenas de imagens locais duas vezes — antes com
posição fixa caindo sobre o objeto, depois desviando pela saliência —
mais `data/demo-smart-placement-frames.jpg` (antes/depois) e o
relatório em `data/demo-smart-placement/smart-placement.md`. As cenas
são escolhidas justamente onde o sticker fixo cairia na região mais
saliente.

## Roadmap (adaptadores futuros opcionais, com licenças)
- **YOLO**: só com licença comercial da Ultralytics ou modelo de
  detecção com licença permissiva equivalente, como adaptador
  opcional desligado — nunca embutir código/pesos AGPL.
- **SAM 2** (Apache 2.0): segmentação fina de objeto; só se um dia
  houver clipe real com objeto atravessando a tela e GPU disponível.
- **MediaPipe** (Apache 2.0) / **ByteTrack** (MIT): rosto/postura/
  rastreamento; só se voltar vídeo de personagem.
- **OpenCV** (Apache 2.0): se entrar por outro motivo, Haar de rosto
  e saliência espectral ligam como refinamento, sem mudar a API.

## Limites honestos
- **Saliência clássica não é detecção semântica**: o motor não sabe o
  que é um planeta ou um rosto; sabe onde estão detalhe, contraste e
  atenção visual — e desvia disso. Objeto grande, liso e sem contraste
  com o fundo pode ser subestimado.
- Análise de **1 frame por cena** com overlay (imagem parada com Ken
  Burns muda pouco); objeto que atravessa a tela em clipe real não é
  rastreado.
- Sem OpenCV no ambiente, **não há detecção de rosto dedicada** — o
  rosto é protegido como região saliente (detalhe/contraste).
- Posição boa não salva imagem errada nem retenção: é direção de arte
  automática, não garantia de clique.
