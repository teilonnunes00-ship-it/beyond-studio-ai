# Beyond Studio AI — app Android (APK)

App nativo leve (Java puro, sem AndroidX) que gera vídeo **100% no celular**:
roteiro local por template a partir da ideia, imagens reais buscadas na
internet nos bancos gratuitos sem chave (NASA Library, Wikimedia Commons e
Openverse), narração com o TextToSpeech do aparelho (pt-BR), legenda animada
(karaokê / bold viral / cinematográfico, fontes Anton, Montserrat e Playfair
Display empacotadas, licença OFL em `assets/fonts/OFL.txt`) e renderização
H.264 + AAC via MediaCodec/MediaMuxer em 720×1280 (9:16) ou 1280×720 (16:9),
24 fps, com barra de progresso em % por etapa e botão cancelar.

Ao terminar: player embutido, salvar na galeria (Movies/BeyondStudioAI via
MediaStore) e compartilhar. Permissões: apenas INTERNET e
ACCESS_NETWORK_STATE. minSdk 26, targetSdk 34, pacote `com.beyond.studio`.

## Instalar no celular (sideload)

1. Baixe `beyond-studio-ai.apk` para o aparelho.
2. Toque no arquivo; o Android vai pedir permissão para instalar apps do
   navegador/gerenciador de arquivos — permita ("Instalar mesmo assim" se
   aparecer o aviso de app desconhecido; é um APK debug assinado localmente,
   fora da Play Store).
3. Abra "Beyond Studio AI", escreva a ideia, escolha duração/formato/legenda
   e toque em **Gerar vídeo**. Mantenha o app aberto e com internet para as
   imagens; a barra mostra a % e a etapa atual.

## Build (reproduzível, sem Gradle)

Requer JDK 17 + Android SDK (platform 34, build-tools 34) em
`~/workspace/android-toolchain/` (ou defina `ANDROID_TOOLCHAIN`, `JAVA_HOME`
e `ANDROID_SDK`):

```bash
cd apps/android
./build.sh
# saída: build/beyond-studio-ai.apk (aapt2 -> javac -> d8 -> zipalign -> apksigner)
```

A chave `debug.keystore` é gerada localmente no primeiro build e não deve ser
versionada nem incluída no zip do projeto (assim como `build/` e o APK).

## Limitações honestas desta versão

- Sem GPU/difusão no celular: é montagem com imagens reais + movimento de
  câmera (Ken Burns) + narração + legendas animadas.
- Roteiro por template local simples (sem IA de texto no aparelho).
- A voz é a do TextToSpeech instalado no aparelho; sem voz pt-BR, o vídeo sai
  com silêncio nas cenas.
- Velocidade de renderização depende do processador; vídeos de 60s levam
  proporcionalmente mais. Sem internet, usa fundos gerados localmente.

## v2 — Estúdio conectado + GPU (versionCode 2)

Botão **"Estúdio conectado"** na tela inicial abre o app completo:
conexão com o servidor (URL do túnel temporário pré-preenchida, login
salvo), cartão **GPU RunPod** (ligar/desligar RTX 4090 Community
US$ 0,35/h com cronômetro, custo estimado, saldo e colar chave),
nova produção (estilo/formato/duração/qualidade/motor/legenda/título/
CTA/personagem + estimativa de custo), produções com progresso % e
diário dos agentes, player/download/galeria/compartilhar, editor de
timeline (trocar cena por vídeo de banco com recorte e desfazer),
legendas animadas (6 modelos) e textos na tela editáveis, bancos
livres (Pixabay/NASA/Wikimedia/Archive/Openverse) e modelos por etapa.

Com a GPU pronta o app troca automaticamente para a URL do Pod
(versão forte, `https://{podId}-8000.proxy.runpod.net`); o botão
DESLIGAR GPU fica na tela inicial. Arquitetura e deploy do Pod:
`docs/GPU_POD.md`. Servidor+túnel: `scripts/run_tunnel.sh`
(URL temporária em `data/tunnel-url.txt`).

## v3 — Conexão resiliente (versionCode 3)

Login, status e ligar/desligar GPU insistem automaticamente em queda
de túnel/rede (502/503/504): até 5 tentativas em ~30s com aviso
"Conexão caiu, tentando de novo (2/5)…", botão da GPU desabilitado
durante a tentativa (sem duplicar; o servidor também serializa
start/stop e é idempotente). Se a URL salva do túnel antigo morreu,
o app troca sozinho para a URL embutida na versão. No servidor,
`scripts/run_tunnel.sh` ganhou watchdog que religa backend/shim em
segundos preservando a URL pública (log em
`data/logs/tunnel-watchdog.log`).

## v4 — Auxiliar de ligação da GPU (versionCode 4)

Ao tocar **Ligar GPU**, o cartão vira um auxiliar de ligação: painel de
etapas com checklist (1 Criando o Pod → 2 Ligando a GPU → 3 Instalando a
versão forte → 4 Baixando modelos de IA → 5 GPU pronta), spinner na etapa
atual, barra de progresso com % (`progress_pct`; indeterminada quando o
backend ainda não sabe), `stage_label` + `detail` em português,
cronômetro, custo acumulado e saldo. O status é consultado a cada ~5s só
enquanto a GPU está ligando (`stage` creating/starting/installing/
downloading_models); o cronômetro anda localmente a cada 1s. Pronta: selo
verde "GPU pronta", botão **Usar o estúdio na GPU** (troca para a
`pod_url`; quem ligou pelo app entra sozinho) e **DESLIGAR** sempre
visível. Erro mostra a mensagem em português (nunca JSON cru) com botão
**Tentar de novo**; o retry automático 5x em 502/rede e a troca
automática de URL do túnel continuam. O `build.sh` lê
`../../data/tunnel-url.txt` no momento do build e embute essa URL como
fallback (numa cópia do fonte, sem sujar o git).
