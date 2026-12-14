# Cadeado do site — migração para Cloudflare Pages + Access

Preparação feita em 14 dez 2026. **Nenhuma conta foi criada** e nada
foi conectado: criar a conta e autorizar são passos do Teilon, com o
ok dele. Este documento é o passo a passo para quando ele aprovar.

## Estado hoje e limite honesto

- O launcher está no **GitHub Pages** (URL fixa atual) e continua
  **público**: quem tiver o link abre a página. Link não é cadeado.
- O GitHub Pages **ignora** `launcher/_headers` — os headers de
  segurança preparados no repo só passam a valer no Cloudflare Pages.
- O cadeado de verdade é o **Cloudflare Access**: antes de abrir o
  site, a Cloudflare pede login (código no e-mail dele / Google) e só
  deixa passar quem estiver na lista (só ele).
- Até a migração ser feita e conferida, **nada muda**: site público
  como hoje, GPU desligada, custo US$ 0.

## O que já está pronto no repo (sem conta nenhuma)

- `launcher/_headers` — headers de segurança (CSP limitada ao próprio
  site + `api.runpod.io`, anti-iframe, `nosniff`, HSTS etc.). A CSP foi
  calibrada pelo que o launcher usa hoje: sem script/estilo inline,
  sem fonte externa. Se um dia entrar recurso externo, revisar a CSP
  antes, senão a página quebra em silêncio.
- `wrangler.toml` (raiz) — aponta o Pages para a pasta `launcher/`
  (`pages_build_output_dir`), **sem segredos**: nada de `account_id`,
  token ou chave. Conta e Access são ligados no painel, não no código.
- Build continua o mesmo: `bash scripts/build_launcher.sh` gera o
  `launcher/beyond-studio-ai.zip` sem `.env`/chaves, igual ao
  workflow atual do GitHub Pages.

## Decisão importante: o zip precisa continuar baixável sem login

O Pod, na primeira instalação, baixa `beyond-studio-ai.zip` **do mesmo
site, sem login** (a URL do pacote é derivada do endereço do launcher).
Se o Access travar o site inteiro, Pod novo não instala.

| Opção | Efeito |
|---|---|
| **A (recomendada)** Access no site + bypass só em `/beyond-studio-ai.zip` | Launcher (página, `app.js`, lógica de ligar GPU) atrás de login. Zip continua público, como hoje: é o código do estúdio, sem `.env` e sem chave do RunPod. |
| B Access em tudo, sem bypass | Cadeado total, mas **quebra a instalação em Pod novo** (o download do zip recebe tela de login). Pod já instalado segue funcionando. |
| C Manter zip no GitHub Pages e travar só o resto | Exige mudar a URL do pacote no código (integração separada, com ok dele) e mantém um pedaço público no endereço antigo. |

Limite da opção A, dito sem rodeio: o zip contém o código do repo,
incluindo `launcher/app.js`. Se a chave Pixabay pré-preenchida
continuar no `app.js`, quem baixar o zip ainda a vê — exatamente como
hoje no site público. É chave gratuita de banco de imagens (risco já
aceito por ele); remover o pré-preenchimento antes de travar é
decisão dele, em integração separada. A chave do RunPod **não** está
no zip nem no site: fica só no navegador do aparelho dele.

## Passo a passo (Teilon, ~15 min, sem cartão para este uso)

Pré-requisito: ok dele para migrar. Login sempre pelo Google, como ele
prefere em cadastro novo. **Nunca colar senha ou chave no chat** —
login e código são digitados direto na Cloudflare.

1. **Conta Cloudflare**: cloudflare.com → Sign up → **Continuar com
   Google** (a conta Google dele). Se pedir cartão para o plano
   gratuito de Pages/Access com 1 usuário, parar e avisar — não é o
   esperado.
2. **Projeto Pages a partir do GitHub**: Workers & Pages → Create →
   Pages → **Connect to Git** → autorizar o GitHub → escolher o repo
   `beyond-studio-ai` → configurações de build:
   - Build command: `bash scripts/build_launcher.sh`
   - Build output directory: `launcher`
   - (O `wrangler.toml` do repo já declara a pasta de saída.)
3. **Conferir antes de travar**: abrir a URL nova
   (`https://<projeto>.pages.dev/`) no celular, ver o launcher abrir e
   o estado da GPU aparecer. **Não ligar a GPU só para testar o
   cadeado** — testar login não precisa gastar saldo.
4. **Access (o cadeado)**: Zero Trust → Access → Applications → Add an
   application → Self-hosted → domínio `<projeto>.pages.dev` →
   política **Allow** com o e-mail dele (preencher só no painel da
   Cloudflare, nunca commitar esse e-mail no repo). Duração de sessão
   sugerida: 24 h a 1 semana (menos login no celular × aparelho
   perdido fica logado por mais tempo — escolha dele). Se aparecer
   opção de proteger também os *preview deployments*, ativar.
5. **Bypass do zip (opção A)**: segunda aplicação Access, mesmo
   domínio, caminho `/beyond-studio-ai.zip`, política **Bypass /
   Everyone**. É o caminho mais específico, então vale só para o zip;
   o resto do site continua pedindo login.
6. **Testar em aba anônima** (sem login salvo):
   - abrir a URL nova → tem que pedir login da Cloudflare;
   - entrar com o e-mail dele → launcher abre normal;
   - baixar `/beyond-studio-ai.zip` sem login → baixa (esperado,
     opção A);
   - abrir `app.js` sem login → redireciona para o login.
7. **Trocar a URL de uso**: atualizar favorito/tela inicial do celular
   para a URL nova. Só depois de usar a nova por uns dias, desligar o
   GitHub Pages (repo → Settings → Pages → desativar) e conferir que
   a URL antiga saiu do ar. O repo no GitHub continua sendo a fonte
   do deploy da Cloudflare.
8. **Opcional, depois**: com o GitHub Pages desligado, o repo pode
   virar privado (a integração Git da Cloudflare continua via
   autorização do GitHub). Conferir um deploy depois da mudança antes
   de considerar pronto.

## O que o cadeado não faz

- Não protege a chave do RunPod guardada no navegador: quem pegar o
  celular desbloqueado e logado ainda abre o launcher. Apagar a chave
  no botão do site e revogar no console do RunPod continuam valendo.
- Não muda o estúdio dentro do Pod (login próprio dele continua).
- Não esconde o código do zip na opção A (ver limite acima).

## Voltar atrás

- Desativar a aplicação Access no painel da Cloudflare libera o site
  na hora, sem mexer em código.
- Reativar o GitHub Pages volta a URL antiga; o workflow
  `.github/workflows/launcher-pages.yml` continua no repo.

## Custo

Pages + Access para 1 usuário: plano gratuito (US$ 0), a confirmar na
tela no momento da criação. GPU continua cobrando só ligada, como
hoje — o cadeado não liga nada.
