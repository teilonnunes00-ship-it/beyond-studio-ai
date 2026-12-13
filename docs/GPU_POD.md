# GPU pelo app — controlador + versão forte no Pod

## Arquitetura

```
App Android ──► Backend controlador (esta máquina, via túnel temporário)
                  │  GET /api/gpu/status · POST /api/gpu/start|stop
                  │  POST /api/gpu/api-key (grava só no .env, mascarada)
                  ▼
                RunPod API REST v2 (api.runpod.io/v2)
                  │  cria/retoma Pod Community RTX 4090 ~US$ 0,35/h
                  ▼
App Android ──► Pod GPU: https://{podId}-8000.proxy.runpod.net
                  backend Beyond COMPLETO (geração Wan/FLUX via ComfyUI
                  na 8188, editor, legendas, bancos, produções)
```

- **Controlador** (aqui): liga/desliga, status, cronômetro e custo da
  sessão, saldo (GraphQL `myself.clientBalance` quando a API responde).
- **Versão forte** (Pod): o mesmo backend, com GPU. A interface web do
  Pod é só operacional/debug; tudo é editável pelo app Android, que
  troca a URL ativa automaticamente quando o status vira `ready`
  (fallback manual na tela de conexão).
- **Desligar é stop, nunca terminate**: volume `/workspace` (modelos,
  produções, banco) é preservado. Disco parado pode custar centavos/dia.
- **Auto-stop**: ao fim da fila de produções GPU o pipeline chama
  `runpod_client.maybe_auto_stop` (exige `RUNPOD_AUTO_STOP=1` +
  chave + pod id; o start grava o pod id no `.env`).

## Chave do RunPod (passo do usuário)

1. Console runpod.io → **Settings → API Keys → Create API Key**.
2. No app: cartão GPU → colar a chave → **Salvar chave** (vai só para o
   `.env` do servidor, mascarada; nunca no chat, nunca logada).
   Alternativa manual: `RUNPOD_API_KEY=...` no `.env` do controlador.
3. Botão **Ligar GPU** (o app avisa: começa a cobrar ~US$ 0,35/h).

Sem chave, os endpoints retornam `state: "no_key"` com instruções —
nenhuma chamada externa é feita e nada é cobrado.

## Pod criado pelo botão Ligar

- Community Cloud, `NVIDIA GeForce RTX 4090`, 1 GPU.
- Volume persistente 100 GB em `/workspace`, disco do contêiner 50 GB.
- Portas HTTP 8000 (backend), 8188 (ComfyUI), 8888 (Jupyter), 22/tcp.
- `dockerStartCmd` roda `scripts/pod_entrypoint.sh` se o projeto já
  estiver no volume; senão o Pod fica de pé aguardando o deploy.

## Deploy da versão forte (1ª vez, dentro do Pod)

1. Enviar `beyond-studio-ai.zip` para `/workspace` (Jupyter/upload).
2. `cd /workspace && unzip -o beyond-studio-ai.zip -d beyond-studio-ai-tmp`
3. `bash beyond-studio-ai-tmp/scripts/deploy_pod.sh`
   (backend + ComfyUI + Wan 2.2/FLUX via `setup_pod.sh`; idempotente).
4. `bash /workspace/beyond-studio-ai/scripts/pod_entrypoint.sh`

Nas próximas ligadas o entrypoint sobe sozinho. Login no backend do
Pod é o mesmo usuário de teste (banco próprio no volume — produções
criadas na GPU ficam lá; as do controlador ficam aqui).

## Custos e limites honestos

- ~US$ 0,34–0,35/h com a GPU ligada (preço Community pode variar;
  o status mostra `costPerHr` real quando a API informa).
- Community pode ficar sem capacidade ou não retomar no mesmo host;
  nesse caso o app mostra o erro da API e dá para tentar de novo.
- Estimativa de custo da sessão = tempo desde o start × US$ 0,35/h
  (aproximada; o saldo real é o do console RunPod).

Login no Pod: defina no `.env` do Pod `BEYOND_ADMIN_EMAIL` e
`BEYOND_ADMIN_PASSWORD` com o mesmo login do controlador; o backend
cria esse usuário na subida (cadastro público continua fechado).
