# BEYOND STUDIO AI — Esqueleto do projeto

Plataforma própria de VÍDEO NARRADO com IA: transforma uma ideia ou
roteiro em vídeo narrado completo (5–30 min ou testes de 30s–1min),
documentário/curiosidades, com narração, cenas do tema, música,
legendas animadas e edição. SEM PERSONAGEM (14 dez 2026): ficha/
protagonista/continuidade de personagem fora do escopo, atrás da
flag legada BEYOND_CHARACTERS=1 desligada por padrão
(docs/NARRATED_ONLY.md). Fogo no Peito/Espírito do Signo são
projetos externos.
Modelos abertos/gratuitos, sem depender de uma única API comercial.
Dono e único usuário: Teilon.

## Arquitetura (3 peças)
1. LAUNCHER (site fixo, estático, GitHub Pages)
   - Página única HTML/CSS/JS (PWA), sem servidor.
   - Pede a chave do RunPod 1x, guarda só no navegador do usuário.
   - Botões LIGAR/DESLIGAR GPU, saldo, timer, custo acumulado,
     etapas com % e botão "Entrar no estúdio da GPU".
   - Chama a API do RunPod direto do navegador (api.runpod.io/v2).
2. ESTÚDIO NA GPU (versão forte, dentro do Pod RunPod)
   - Backend FastAPI (Python) + fila de produções + SQLite.
   - ComfyUI com Wan 2.2 (vídeo) e FLUX.1-schnell (keyframes).
   - Modelos (~45GB) em volume persistente: baixa 1x por Pod.
   - Auto-desliga ao fim da fila; desligar manual sempre disponível.
3. MODO SEM GPU (local, custo US$0)
   - Bancos livres: Pixabay, NASA, Wikimedia, Internet Archive, Openverse.
   - Imagens/vídeos reais + Ken Burns + filtro de cor saturado/brilhante.
   - Previz animado para storyboard.

## GPU (RunPod Community, teto US$0,69/h)
Cadeia: L40 48GB (padrão, já instalada) → RTX 4090 → RTX 5090 →
RTX A6000 → RTX 5000 Ada → RTX 3090 Ti.
Regras: nunca Secure, nunca duas ligadas, nunca apagar Pod original,
preço conferido no catálogo antes de criar, cobrança por hora ligada.

## Os 8 agentes
Roteirista · Diretor · Diretor de Arte · Continuidade (coerência
visual do tema, sem personagem) · Produtor Visual · Diretor de
Áudio · Editor · QC.

## Modelos por etapa
- Roteiro: Qwen3 (GGUF local) com fallback de motor local
- Vídeo: Wan 2.2 TI2V-5B/A14B (Apache-2.0); fallback LTX → CogVideoX
  → SkyReels → Hunyuan → previz/bancos
- Keyframes do tema narrado: FLUX.1-schnell (Apache-2.0) → image-to-video
- Voz: Kokoro-82M (pt-BR e en-US) ORIGINAL por padrão, sem
  humanização (opção explícita desligada); só narração, sem
  personagem (flag legada desligada);
  clonagem futura Chatterbox/Qwen3-TTS
- Legendas: Whisper + 6 presets animados ASS/libass editáveis
  (karaokê, pop zoom, máquina de escrever, cinematográfico, bold viral,
  caixa neon) + textos na tela editáveis sem regenerar
- Música: Agente de Orquestra (abaixo); ACE-Step no roadmap
- Upscale/interpolação: Real-ESRGAN / RIFE (roadmap GPU)

## Beyond Visual AI (diretor visual inteligente)
Módulo nativo (docs/BEYOND_VISUAL_AI.md). Regra: planejar primeiro,
pesquisar nos bancos, gerar só o necessário, edição humana sempre.
- Planejamento: roteiro/narração → cenas com tipo de material (foto
  real, vídeo de arquivo, imagem IA, ilustração, CGI/animação,
  composição), duração, enquadramento e movimento.
- Bancos primeiro: pasta "Banco de imagens" do Drive do Teilon é a
  fonte oficial (docs/DRIVE_BANK.md, sincroniza sozinha conforme a
  pasta cresce, filtro rígido de formato: 16:9 só em 16:9, 9:16 só em
  9:16), depois NASA, Pixabay, Wikimedia, Openverse, Internet Archive: candidato pontuado por relevância/licença/resolução/fonte;
  origem/autor/licença registrados; IA não substitui material real bom.
- Geração só do que falta: FLUX/ComfyUI, estilo documentário
  cinematográfico Beyond Curious, prompt pronto por cena.
- Storyboard: aprovar/rejeitar, substituir por banco, regenerar,
  edição por texto, image-to-image/inpainting/outpainting (roadmap UI).
- Aprovado → animação/montagem/narração/música/legendas; keyframe
  para vídeo ou composição.
- Código: backend/app/visual_ai.py · POST /api/visual/plan ·
  GET /api/visual/capabilities · testes tests/test_visual_ai.py.

## Agente de Orquestra (trilha no clima do conteúdo)
Regra: música encaixa no vídeo — nunca animada num terror; faixa
incompatível é rejeitada, não só penalizada (docs/ORCHESTRA.md).
- Análise de clima do roteiro/cenas: terror/suspense, épico espacial,
  calmo/natureza, alegre, triste/emocional, misterioso, ação,
  romântico, documentário neutro; intensidade + arco por cena.
- Trilha: banco livre (Openverse/Freesound CC) pontuado por
  clima/tags/licença ou composição procedural original por clima
  (escala/modo/bpm/timbre), livre de direitos, origem registrada.
- Mixagem: ducking suave com lookahead sob a narração original,
  fades, loudness consistente; whoosh discreto nas transições.
- Música de fundo melhorada: pads em camadas com detune, filtro
  animado, progressão com extensões/inversões/variação, melodia
  esparsa só fora da fala, reverb de sala.
- Voz: preset emocional limpa v2 por padrão (aprovado em 17 dez 2026; masculino p/ ciência, feminina af_heart p/ mistério/emoção); Kokoro original/humanização só como opção explícita. Diretor visual prefere takes de vídeo fiéis dos bancos à imagem parada (fallback Ken Burns).
- Código: backend/app/orchestra.py + backend/app/voice_humanize.py ·
  POST /api/orchestra/plan · GET /api/orchestra/capabilities ·
  testes tests/test_orchestra.py · demos data/orchestra-demo-*.mp3.
- Limite: síntese procedural, não orquestra real nem ACE-Step (roadmap).

## Editor
Timeline com miniaturas, playhead, troca de cena por vídeo de banco
com recorte (início+duração), re-render mantendo narração/trilha/
legendas, desfazer. Presets de geração: rascunho/profissional/cinema
+ estimador de custo por produção.

## Regras do produto
- Cenas brilhantes e coloridas; nada escuro sem motivo.
- Custo/saldo visíveis antes e durante; GPU só com ordem do dono.
- Chaves nunca no chat; chave que gasta saldo só no aparelho.
- Honestidade: nada de tela fingindo funcionar; limites declarados.
- Cada plataforma (YouTube/Instagram/Facebook/TikTok) recebe
  legenda e estratégia próprias.

## Estado atual (13 dez 2026)
Funcionando: launcher publicado, L40 instalada e testada, produções
GPU e sem GPU entregues e publicadas, editor, legendas, bancos.
Pendente: chave RunPod no celular do dono, Pexels (emissão pausada),
A14B+LightX2V, voz clonada do narrador, música gerada,
storyboard visual na interface, edição por texto/inpainting.
Repo: github.com/teilonnunes00-ship-it/beyond-studio-ai (público)
Site: teilonnunes00-ship-it.github.io/beyond-studio-ai

## Agente de Sincronia + Título/CTA animados
- Legenda enquadrada com o áudio: Whisper local (word timestamps) ouve a
  narração e alinha o roteiro à voz real, palavra a palavra; texto exibido
  é o do roteiro. Sem Whisper/alinhamento fraco, estimativa proporcional
  registrada no diário. Padrão sem GPU; BEYOND_CAPTION_SYNC=0 desliga.
- 15 fontes livres (display/condensada/serifada/moderna/script, OFL) e
  7 animações de título/CTA: fade+zoom, slide up, pop elástico, máquina
  de escrever, brilho/varredura, letras caindo, sublinhado animado —
  combináveis com os 6 presets de legenda, com auto-ajuste de tamanho.

## Linguagem cinematográfica sem GPU (14 dez 2026)
- Ken Burns em TODAS as imagens (zoom in/out, panorâmicas discretas).
- Agente/diretor de transições anti-monotonia: push-through,
  dissolução, fade preto, flash só supernova, corte seco, zoom punch,
  whip pan discreto, desfoque de foco — por clima/conteúdo/ritmo, sem
  repetir a mesma muitas vezes, respiros calmos, Ken Burns variando
  direção/intensidade, overlay alternando, motivo por cena.
- Contador "Light travel time from Earth" por marcos configuráveis;
  destaques nos números fortes sincronizados à narração.
- Grade única + grão leve + vinheta, sem glow/3D. Música ambiente sem
  batida, duck especial no pale blue dot, whoosh nas transições.

## Atualização geral (14 dez 2026) — só vídeo narrado
- Auditoria de imagem pré-render (visual_audit.py): Sol x Lua bloqueia e
  troca pela alternativa; aviso sem evidência; limites declarados.
- Storyboard aprovável (storyboard.py + API /api/storyboard): aprovar,
  trocar, rejeitar cena antes do render; UI visual é roadmap.
- Roteirista com estrutura de documentário/retenção PT/EN, roteiro pronto
  preservado, LLM maior no Pod via BEYOND_LLM_URL/BEYOND_LLM_MODEL com
  fallback local honesto.
- Editor com cache por cena: troca re-renderiza só a cena, concat copy,
  final 1920x1080 no 16:9; queima de legenda ainda é etapa total.
- ACE-Step adapter opt-in p/ GPU (BEYOND_MUSIC_ENGINE=ace-step), fallback
  orquestra procedural; não testado contra modelo real.
- Drive: 90x 16:9, 0 verticais; prompts 9:16 prontos p/ o Teilon gerar.
- Cloudflare Pages+Access preparado (docs/CLOUDFLARE_LOCK.md), aguardando
  ele; loop de resultado só leitura (docs/RESULT_LOOP.md).
- Sem servidor próprio (decisão dele), sem personagem.
