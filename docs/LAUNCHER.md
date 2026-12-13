# Launcher estático — site fixo, sem túnel (13 dez 2026)

Pedido do usuário: *"Não precisa criar túnel, só conecta a GPU; quando
eu não gerar nada eu logo e desligo ela pelo site — isso resolveria."*

## Arquitetura final

```
Site fixo gratuito (launcher/, página estática, PWA)
   │  navegador do usuário chama api.runpod.io direto
   │  (CORS liberado: Access-Control-Allow-Origin: *)
   ▼
LIGAR GPU ── cadeia reserva ──► Pod Community (volume persistente)
   │                              │ 1ª vez: baixa beyond-studio-ai.zip
   │                              │ do MESMO hosting estático e instala
   │                              ▼
   └──── etapas/%/custo/saldo   Estúdio da GPU (versão forte)
                                  https://{podId}-8000.proxy.runpod.net
                                  gera → baixa o MP4 → DESLIGAR no site
                                  (auto-stop ao fim da fila continua)
```

Não há controlador nesta VM, não há túnel, não há APK: o site é só
arquivos estáticos. O endereço **nunca muda** (GitHub Pages ou
Cloudflare Pages). A GPU só cobra ligada.

## O que o launcher faz (launcher/logic.js)

- Pede a chave de API do RunPod **uma vez** e guarda só no
  `localStorage` do aparelho; botão para apagar. A chave só é enviada
  para `api.runpod.io` e gravada no `.env` do próprio Pod (para o
  auto-stop funcionar).
- Saldo, estado, cronômetro e custo acumulado estimado.
- **LIGAR** com a mesma cadeia validada em `backend/app/gpu_control.py`:
  L40 padrão (US$ 0,69/h, pedido do usuário em 13 dez 2026) →
  RTX 4090 (0,34) → 5090 (0,69) → A6000 (0,33) → 5000 Ada (0,49) →
  3090 Ti (0,27). Community, teto rígido de
  US$ 0,69/h reconferido no catálogo, volume persistente de 100 GB,
  imagem CUDA 12.4 (12.8 na 5090/Blackwell), mesmos payloads.
- Etapas com barra %: criando → ligando → instalando a versão forte →
  baixando modelos → pronta. Reserva que liga mas não fica pronta
  (CUDA quebrado) é desligada, marcada para pular por 24 h e a cadeia
  tenta a próxima. Community sem capacidade: rodadas a cada 4 min
  (grátis enquanto não liga) — **a aba precisa ficar aberta**.
- Pod novo: instalação automática via `/exec`, baixando
  `beyond-studio-ai.zip` **do mesmo hosting estático** (antes vinha do
  controlador pelo túnel). Login do estúdio e chave Pixabay são
  campos opcionais do site, guardados só no aparelho e gravados no
  `.env` do Pod ao ligar.
- **DESLIGAR** sempre visível (stop, nunca terminate — volumes e
  modelos preservados). Auto-stop ao fim da fila continua no Pod.

## Publicar (grátis, URL fixa) — passos do usuário

O código já está pronto; criar conta é só ele quem pode.

### Opção A — GitHub Pages (recomendada, deploy automático)
1. Criar conta gratuita em github.com (se ainda não tiver).
2. Criar um repositório (pode ser privado? **Não**: Pages grátis exige
   repositório público — o código não tem chaves; `.env` nunca entra).
3. Subir o projeto para o repositório.
4. No repositório: **Settings → Pages → Source: GitHub Actions**.
5. O workflow `.github/workflows/launcher-pages.yml` já publica a
   pasta `launcher/` + o zip gerado. URL fixa:
   `https://SEU-USUARIO.github.io/SEU-REPOSITORIO/`
6. Abrir no celular → menu do Chrome → **Adicionar à tela inicial**.

### Opção B — Cloudflare Pages
1. Criar conta gratuita em cloudflare.com.
2. **Workers & Pages → Create → Pages → Upload assets** (ou conectar o
   GitHub): enviar a pasta `launcher/` já montada
   (`bash scripts/build_launcher.sh` gera o zip dentro dela).
   Se conectar ao Git: build command `bash scripts/build_launcher.sh`,
   output directory `launcher`.
3. URL fixa: `https://SEU-PROJETO.pages.dev/`

> Não há forma real e estável de publicar já sem conta dele: os
> serviços de "deploy anônimo" expiram ou mudam de URL — exatamente o
> problema do túnel. Por isso o deploy ficou pronto para 1 clique dele.

## Custos

- Hosting do site: **US$ 0** (Pages gratuito).
- GPU: só quando ligada — US$ 0,27–0,69/h conforme a placa que
  liberar; desligada, só o disco dos volumes (centavos/dia).
- Sem VPS, sem domínio obrigatório, sem mensalidade.

## Segurança da chave no navegador

- A chave fica no `localStorage` do aparelho dele; quem tiver acesso
  desbloqueado ao celular/navegador pode lê-la. Use chave restrita
  (pods:read/write + catalog:read + billing:read), sem permissão de
  cobrança — como a atual.
- O site não tem servidor nem analytics: nenhum dado sai do aparelho
  além das chamadas à RunPod e do download do zip pelo Pod.
- Apagar a chave: botão no próprio site; revogar de verdade: console
  do RunPod → Settings → API Keys.
- O zip publicado **não** contém `.env` nem chaves (verificado no
  build). Como o repositório do GitHub Pages gratuito é público, o
  código-fonte fica visível — sem segredos dentro.

## Limites honestos

- A aba do launcher precisa ficar aberta enquanto liga/instala
  (é ela quem acompanha e instala). Fechou no meio: reabra e toque
  Ligar — ele retoma do Pod que já existe.
- Primeira ligação num Pod reserva novo baixa ~45 GB de modelos
  (minutos cobrando a GPU); retomar Pod já instalado é rápido.
- Community pode ficar sem capacidade por um tempo; a cadeia tenta
  reservas e repete rodadas, mas não garante placa na hora.
- O estúdio dentro do Pod continua com login próprio; produções de
  Pods diferentes vivem em volumes diferentes.
- Sem o controlador, não há geração "sem GPU" (previz/bancos) neste
  site — isso continua no web app local/APK se ele quiser.
