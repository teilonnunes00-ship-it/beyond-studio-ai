/* Beyond Studio AI — LAUNCHER estático (sem túnel, sem controlador).
 *
 * Arquitetura (pedido do usuário, 13 dez 2026): um site fixo e
 * gratuito que fala DIRETO com a API do RunPod a partir do navegador
 * dele (a API responde CORS `Access-Control-Allow-Origin: *` com
 * Authorization liberado — verificado). O site liga a GPU pela mesma
 * cadeia reserva validada em backend/app/gpu_control.py, instala a
 * "versão forte" no Pod novo baixando o pacote hospedado junto deste
 * launcher (beyond-studio-ai.zip no mesmo hosting estático), e o
 * usuário gera dentro do estúdio do Pod e desliga pelo site.
 *
 * A chave de API fica SÓ no localStorage do aparelho dele e só é
 * enviada para api.runpod.io (e gravada no .env do próprio Pod, para
 * o auto-stop ao fim da fila funcionar).
 *
 * Este arquivo é o núcleo testável (Node: tests/launcher.test.mjs).
 * A interface fica em app.js.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.BeyondLauncher = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const REST_BASE = "https://api.runpod.io/v2";
  const PRICE_CAP_USD_HOUR = 0.69; // teto rígido, igual ao gpu_control.py
  const IMAGE = "runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04";
  const IMAGE_BLACKWELL =
    "runpod/pytorch:2.8.0-py3.11-cuda12.8.1-cudnn-devel-ubuntu22.04";
  // Mesma cadeia/preços/payloads validados em gpu_control.py (13 dez 2026).
  // L40 é o padrão (pedido do usuário, 13 dez 2026): Pod já instalado
  // e 48GB de VRAM. Custa US$ 0,69/h (o dobro da 4090); as reservas
  // seguintes são mais baratas e só entram sem GPU livre na L40.
  const GPU_CHAIN = [
    { key: "l40", id: "NVIDIA L40", label: "L40", price: 0.69,
      name: "beyond-studio-gpu-l40", reserve: false,
      minCuda: "12.4", image: IMAGE },
    { key: "rtx4090", id: "NVIDIA GeForce RTX 4090", label: "RTX 4090",
      price: 0.34, name: "beyond-studio-gpu", reserve: true,
      minCuda: "12.4", image: IMAGE },
    { key: "rtx5090", id: "NVIDIA GeForce RTX 5090", label: "RTX 5090",
      price: 0.69, name: "beyond-studio-gpu-5090", reserve: true,
      minCuda: "12.8", image: IMAGE_BLACKWELL },
    { key: "rtxa6000", id: "NVIDIA RTX A6000", label: "RTX A6000",
      price: 0.33, name: "beyond-studio-gpu-a6000", reserve: true,
      minCuda: "12.4", image: IMAGE },
    { key: "rtx5000ada", id: "NVIDIA RTX 5000 Ada Generation",
      label: "RTX 5000 Ada", price: 0.49,
      name: "beyond-studio-gpu-5000ada", reserve: true,
      minCuda: "12.4", image: IMAGE },
    { key: "rtx3090ti", id: "NVIDIA GeForce RTX 3090 Ti",
      label: "RTX 3090 Ti", price: 0.27,
      name: "beyond-studio-gpu-3090ti", reserve: true,
      minCuda: "12.4", image: IMAGE },
  ];
  const STAGES = {
    off: ["GPU desligada", 0],
    creating: ["Criando o Pod na RunPod…", 10],
    starting: ["Ligando a GPU…", 25],
    installing: ["Instalando a versão forte no Pod…", 45],
    downloading_models: ["Baixando modelos de IA (Wan + FLUX)…", 70],
    ready: ["GPU pronta!", 100],
    error: ["Algo deu errado ao ligar", null],
  };

  function entryLabel(e) {
    return e.reserve ? `${e.label} reserva Community`
                     : `${e.label} Community`;
  }
  function isCapacityError(text) {
    const t = String(text || "").toLowerCase();
    return t.includes("not enough free gpus") || t.includes("no instances")
      || t.includes("out of capacity") || t.includes("no gpu")
      || (t.includes("capacity") && t.includes("gpu"));
  }
  function podState(pod) {
    const st = String((pod && pod.status) || "").toUpperCase();
    if (st === "RUNNING") return pod.runtime ? "ready" : "starting";
    if (["PROVISIONING", "STARTING", "RESTARTING"].includes(st))
      return "starting";
    return "off";
  }
  function createPodBody(entry) {
    return {
      name: entry.name,
      cloud: "COMMUNITY",
      gpu: { id: entry.id, count: 1, minCudaVersion: entry.minCuda },
      image: entry.image,
      disk: 50,
      mounts: { persistent: { size: 100, path: "/workspace" } },
      ports: ["8000/http", "8188/http", "8888/http", "22/tcp"],
      env: { COMFYUI_URL: "http://127.0.0.1:8188",
             BEYOND_PUBLIC_TUNNEL: "1" },
      // args simples: o longo com aspas aninhadas foi recusado com 400
      // pela API (13 dez 2026); a instalação é via /exec, como no
      // auxiliar do controlador.
      args: "bash -lc 'sleep infinity'",
    };
  }
  function knownPods(pods) {
    const known = {};
    for (const entry of GPU_CHAIN) {
      const pod = (pods || []).find((p) => p.name === entry.name);
      if (pod) known[entry.key] = pod;
    }
    return known;
  }
  function entryForPod(pod, known) {
    if (known) for (const e of GPU_CHAIN)
      if (known[e.key] && known[e.key].id === pod.id) return e;
    return GPU_CHAIN.find((e) => e.name === pod.name)
      || GPU_CHAIN.find((e) => pod.gpu && e.id === pod.gpu.id)
      || GPU_CHAIN[0];
  }
  function shellQuote(s) {
    return "'" + String(s).replace(/'/g, "'\\''") + "'";
  }

  function createLauncher(opts) {
    opts = opts || {};
    const fetchFn = opts.fetch || (typeof fetch !== "undefined" ? fetch : null);
    const sleep = opts.sleep || ((ms) => new Promise((r) => setTimeout(r, ms)));
    const now = opts.now || (() => Date.now());
    const onStage = opts.onStage || (() => {});
    const storage = opts.storage || null; // {get(k), set(k,v)} JSON
    const packageUrl = opts.packageUrl || ""; // zip junto do launcher
    let cancelled = false;

    function loadState() {
      try { return (storage && storage.get("beyond-launcher-state")) || {}; }
      catch (e) { return {}; }
    }
    function saveState(patch) {
      const s = Object.assign(loadState(), patch);
      if (storage) storage.set("beyond-launcher-state", s);
      return s;
    }
    function setStage(stage, detail, progress) {
      const [label, pct] = STAGES[stage] || [stage, null];
      const info = { stage, stageLabel: label,
                     progressPct: progress == null ? pct : progress,
                     detail: detail || label };
      saveState({ stage, stageDetail: info.detail,
                  progressPct: info.progressPct });
      onStage(info);
      return info;
    }
    async function api(key, path, init) {
      const r = await fetchFn(REST_BASE + path, Object.assign({}, init, {
        headers: { Authorization: `Bearer ${key}`,
                   "Content-Type": "application/json" },
      }));
      const text = await r.text();
      let data = null;
      try { data = JSON.parse(text); } catch (e) { /* texto puro */ }
      return { status: r.status, ok: r.ok, data, text };
    }
    async function listPods(key) {
      const r = await api(key, "/pods");
      if (!r.ok) throw new Error(`RunPod respondeu ${r.status}: ${r.text.slice(0, 200)}`);
      return Array.isArray(r.data) ? r.data : (r.data && r.data.pods) || [];
    }
    async function balance(key) {
      try {
        const r = await api(key, "/billing/balance");
        if (r.ok && r.data) {
          for (const f of ["balanceAmount", "balance", "clientBalance", "amount"])
            if (typeof r.data[f] === "number") return r.data[f];
        }
      } catch (e) { /* saldo é opcional */ }
      return null;
    }
    async function catalogPrice(key, gpuId) {
      try {
        const r = await api(key, "/catalog/gpus");
        if (!r.ok) return null;
        const gpus = Array.isArray(r.data) ? r.data : (r.data && r.data.gpus) || [];
        const gpu = gpus.find((g) => g.id === gpuId);
        const price = gpu && gpu.price && gpu.price.community;
        return price == null ? null : Number(price);
      } catch (e) { return null; }
    }
    async function exec(key, podId, command, timeoutSeconds) {
      const r = await api(key, `/pods/${podId}/exec`, {
        method: "POST",
        body: JSON.stringify({ command: ["bash", "-lc", command],
                               timeoutSeconds: timeoutSeconds || 20 }),
      });
      if (!r.ok) throw new Error(`exec ${r.status}: ${r.text.slice(0, 200)}`);
      return r.data || {};
    }
    async function podAction(key, podId, action) {
      return api(key, `/pods/${podId}/action`, {
        method: "POST", body: JSON.stringify({ action }),
      });
    }
    // Health pelo /exec (curl local no Pod): evita depender de CORS
    // do proxy do Pod; a API do RunPod já tem CORS liberado.
    async function localHealth(key, podId, url, needle) {
      try {
        const out = await exec(key, podId,
          `curl -fsS -m 5 ${shellQuote(url)} | head -c 400`, 12);
        return (out.stdout || "").includes(needle);
      } catch (e) { return false; }
    }
    const backendHealth = (key, podId) =>
      localHealth(key, podId, "http://127.0.0.1:8000/api/health", "ok");
    const comfyHealth = (key, podId) =>
      localHealth(key, podId, "http://127.0.0.1:8188/system_stats", "devices");

    async function status(key) {
      const known = knownPods(await listPods(key));
      const saved = loadState();
      let pod = null;
      for (const e of GPU_CHAIN) {
        const c = known[e.key];
        if (c && ["ready", "starting"].includes(podState(c))) { pod = c; break; }
      }
      if (!pod) for (const e of GPU_CHAIN) {
        const c = known[e.key];
        if (c && c.id === saved.podId) { pod = c; break; }
      }
      if (!pod) pod = known[GPU_CHAIN[0].key]
        || Object.values(known)[0] || null;
      const bal = await balance(key);
      if (!pod) return { state: "off", stage: "off",
        stageLabel: STAGES.off[0], progressPct: 0, podId: null,
        gpu: "L40 Community", price: GPU_CHAIN[0].price,
        balance: bal, sessionSeconds: 0, sessionCost: 0,
        detail: "GPU desligada. Ligar cria/retoma o Pod Community " +
                "L40 com volume persistente." };
      const entry = entryForPod(pod, known);
      const price = pod.cost || saved.price || entry.price;
      let state = podState(pod);
      if (state === "off" && saved.stage === "error") state = "error";
      const startedAt = saved.startedAt || null;
      const seconds = state !== "off" && startedAt
        ? Math.max(0, Math.floor((now() - startedAt) / 1000)) : 0;
      return { state, podId: pod.id, gpu: entryLabel(entry),
        reserve: entry.reserve, price, balance: bal,
        stage: state === "off" ? "off" : (saved.stage || state),
        stageLabel: state === "off" ? STAGES.off[0]
          : (saved.stageLabel || STAGES[state]?.[0] || state),
        progressPct: state === "off" ? 0 : saved.progressPct,
        podUrl: `https://${pod.id}-8000.proxy.runpod.net`,
        comfyUrl: `https://${pod.id}-8188.proxy.runpod.net`,
        sessionSeconds: seconds,
        sessionCost: Math.round(seconds / 3600 * price * 10000) / 10000,
        detail: state === "off"
          ? "GPU desligada (volume preservado; disco pode custar centavos/dia)."
          : (saved.stageDetail || "GPU ligando…") };
    }

    async function tryEntry(key, entry, known) {
      const pod = known[entry.key];
      if (pod) {
        if (["ready", "starting"].includes(podState(pod)))
          return { ok: true, podId: pod.id, price: pod.cost || entry.price,
                   detail: `${entryLabel(entry)} já estava ligada.` };
        const r = await podAction(key, pod.id, "start");
        if ([200, 201, 202].includes(r.status))
          return { ok: true, podId: pod.id, price: pod.cost || entry.price,
                   detail: `Retomando ${entryLabel(entry)} (volume/modelos preservados).` };
        return { ok: false, podId: pod.id, price: entry.price,
                 capacity: isCapacityError(r.text),
                 detail: `RunPod respondeu ${r.status}: ${r.text.slice(0, 300)}` };
      }
      let price = await catalogPrice(key, entry.id);
      if (price == null) price = entry.price;
      if (price > PRICE_CAP_USD_HOUR)
        return { ok: false, podId: null, price, capacity: true,
                 detail: `${entry.label} a US$ ${price.toFixed(2)}/h passa do ` +
                         `teto de US$ ${PRICE_CAP_USD_HOUR.toFixed(2)}/h; pulando.` };
      setStage("creating",
        `Criando Pod ${entryLabel(entry)} (US$ ${price.toFixed(2)}/h)…`);
      const r = await api(key, "/pods", { method: "POST",
        body: JSON.stringify(createPodBody(entry)) });
      if ([200, 201, 202].includes(r.status))
        return { ok: true, podId: r.data && r.data.id, price,
                 detail: `Pod ${entryLabel(entry)} criado. Instalando a ` +
                         "versão forte automaticamente…" };
      return { ok: false, podId: null, price,
               capacity: isCapacityError(r.text)
                 || [400, 409, 503].includes(r.status),
               detail: `RunPod respondeu ${r.status}: ${r.text.slice(0, 300)}` };
    }

    function recordActive(entry, podId, price) {
      saveState({ podId, gpuKey: entry.key, price,
                  startedAt: now(), stage: "starting" });
    }

    /* Auxiliar de instalação: réplica do _aux_install do controlador,
       rodando no navegador. Pacote vem do hosting estático do
       launcher (packageUrl), não mais do túnel/controlador. */
    async function auxInstall(key, podId, settings) {
      settings = settings || {};
      for (let i = 0; i < 60 && !cancelled; i++) {
        try {
          const out = await exec(key, podId, "echo ok", 10);
          if ((out.stdout || "").includes("ok")) break;
        } catch (e) { await sleep(10000); }
        if (i === 59) { setStage("error", "Pod não respondeu para instalação."); return false; }
      }
      if (await backendHealth(key, podId) && await comfyHealth(key, podId)) {
        setStage("ready"); return true;
      }
      const check = await exec(key, podId,
        "test -x /workspace/beyond-studio-ai/scripts/pod_entrypoint.sh " +
        "&& test -d /workspace/ComfyUI && echo INSTALADO || echo FALTA");
      const installed = (check.stdout || "").includes("INSTALADO");
      if (!installed) {
        if (!packageUrl) {
          setStage("error", "Pacote do Beyond não encontrado junto do " +
            "launcher (beyond-studio-ai.zip). Publique o zip no mesmo " +
            "hosting — veja docs/LAUNCHER.md.");
          return false;
        }
        setStage("installing",
          "Baixando o pacote do Beyond e instalando no volume…");
        const cmd = "cd /workspace && curl -fsSL -o beyond.zip " +
          shellQuote(packageUrl) +
          " && rm -rf beyond-tmp && mkdir beyond-tmp && " +
          "python3 -m zipfile -e beyond.zip beyond-tmp && " +
          "SRC=beyond-tmp; test -f $SRC/scripts/deploy_pod.sh || " +
          "SRC=beyond-tmp/beyond-studio-ai; ls $SRC && " +
          "nohup bash $SRC/scripts/deploy_pod.sh " +
          "> /workspace/deploy.log 2>&1 & echo DEPLOY_INICIADO";
        await exec(key, podId, cmd, 25);
        for (let i = 0; i < 240 && !cancelled; i++) {
          await sleep(10000);
          const tail = await exec(key, podId,
            "tail -c 600 /workspace/deploy.log 2>/dev/null; " +
            "pgrep -f '[d]eploy_pod.sh' >/dev/null && echo RODANDO || echo PAROU", 15);
          const txt = tail.stdout || "";
          if (txt.includes("Modelos Wan") || txt.includes("baixando:"))
            setStage("downloading_models",
              "Baixando Wan 2.2 + FLUX para o volume…");
          if (txt.includes("PAROU")) break;
        }
        const ok = await exec(key, podId,
          "test -d /workspace/ComfyUI && echo OK || echo FALTA");
        if (!(ok.stdout || "").includes("OK")) {
          setStage("error", "Instalação não completou; veja " +
            "/workspace/deploy.log no Pod.");
          return false;
        }
      }
      // .env do Pod: login do estúdio + chave p/ auto-stop + Pixabay.
      const podEnv = {
        BEYOND_ADMIN_EMAIL: settings.adminEmail || "teilon@beyond.local",
        BEYOND_ADMIN_PASSWORD: settings.adminPassword || "",
        PIXABAY_API_KEY: settings.pixabayKey || "",
        RUNPOD_API_KEY: key, RUNPOD_POD_ID: podId,
        RUNPOD_AUTO_STOP: "1", COMFYUI_URL: "http://127.0.0.1:8188",
        TTS_COMMAND: "/workspace/beyond-studio-ai/.venv/bin/python " +
          "/workspace/beyond-studio-ai/scripts/tts_kokoro.py " +
          "{text_file} {out_file} {voice} {duration}",
        MUSIC_COMMAND: "/workspace/beyond-studio-ai/.venv/bin/python " +
          "/workspace/beyond-studio-ai/scripts/music_stock.py " +
          "{mood} {duration} {out_file}",
        BEYOND_PUBLIC_TUNNEL: "1",
      };
      const lines = Object.entries(podEnv).filter(([, v]) => v)
        .map(([k, v]) => `${k}=${v}`).join("\n");
      await exec(key, podId,
        "cat > /workspace/beyond-studio-ai/.env <<'ENVEOF'\n" + lines +
        "\nENVEOF\necho ENV_OK", 15);
      // Sincroniza o código atual do pacote (preserva .env/data).
      if (packageUrl) {
        try {
          await exec(key, podId,
            "cd /workspace && curl -fsSL -o beyond.zip " +
            shellQuote(packageUrl) +
            " && rm -rf beyond-tmp && mkdir beyond-tmp && " +
            "python3 -m zipfile -e beyond.zip beyond-tmp && " +
            "SRC=beyond-tmp; test -d $SRC/backend || " +
            "SRC=beyond-tmp/beyond-studio-ai; " +
            "cp -a $SRC/backend $SRC/scripts $SRC/frontend " +
            "$SRC/workflows beyond-studio-ai/ 2>/dev/null; echo SYNC_OK", 25);
        } catch (e) { /* segue com o código do volume */ }
      }
      setStage("starting", "Subindo backend + ComfyUI no Pod…", 85);
      await exec(key, podId,
        "cd /workspace/beyond-studio-ai && mkdir -p data/logs && " +
        "pgrep -f '[u]vicorn backend.app.main' >/dev/null || " +
        "nohup bash scripts/pod_entrypoint.sh " +
        "> data/logs/entrypoint.log 2>&1 & echo SUBINDO", 15);
      let backendUp = false;
      for (let i = 0; i < 60 && !cancelled; i++) {
        if (await backendHealth(key, podId)) { backendUp = true; break; }
        await sleep(10000);
      }
      if (!backendUp) {
        setStage("error", "Backend do Pod não respondeu na porta 8000.");
        return false;
      }
      for (let attempt = 0; attempt < 3 && !cancelled; attempt++) {
        if (await comfyHealth(key, podId)) {
          setStage("ready", "Versão forte no ar. Gere pelo estúdio!");
          return true;
        }
        try {
          await exec(key, podId,
            "pgrep -f '[m]ain.py.*8188' >/dev/null || " +
            "(cd /workspace/ComfyUI && nohup " +
            "/workspace/comfy-venv/bin/python main.py " +
            "--listen 0.0.0.0 --port 8188 > " +
            "/workspace/beyond-studio-ai/data/logs/comfyui.log " +
            "2>&1 &); echo COMFY_TENTANDO", 15);
        } catch (e) { /* tenta de novo */ }
        for (let i = 0; i < 12 && !cancelled; i++) {
          if (await comfyHealth(key, podId)) {
            setStage("ready", "Versão forte no ar. Gere pelo estúdio!");
            return true;
          }
          await sleep(10000);
        }
      }
      setStage("error", "ComfyUI/CUDA não subiu neste host " +
        "(GPU inutilizável aqui).");
      return false;
    }

    async function activate(key, entry, podId, price, detail, settings) {
      recordActive(entry, podId, price);
      setStage("starting", detail);
      const ready = await auxInstall(key, podId, settings);
      return { ok: ready, state: ready ? "ready" : "error", podId,
               gpu: entryLabel(entry), reserve: entry.reserve, price,
               podUrl: `https://${podId}-8000.proxy.runpod.net`,
               detail: loadState().stageDetail || detail };
    }

    async function chainRound(key, settings, primaryAttemptsLeft) {
      const primary = GPU_CHAIN[0];
      for (let attempt = 0; attempt < primaryAttemptsLeft && !cancelled; attempt++) {
        await sleep(30000);
        try {
          const known = knownPods(await listPods(key));
          const r = await tryEntry(key, primary, known);
          if (r.ok) return activate(key, primary, r.podId, r.price, r.detail, settings);
          if (!r.capacity) break;
        } catch (e) { /* tenta de novo */ }
        setStage("starting", "L40 sem GPU livre no host; tentando " +
          `de novo (${attempt + 2}/3)…`, 15);
      }
      let lastDetail = "";
      for (const entry of GPU_CHAIN.slice(1)) {
        if (cancelled) break;
        const known0 = knownPods(await listPods(key));
        const cand0 = known0[entry.key];
        const broken = loadState().brokenPods || {};
        if (cand0 && now() - (broken[cand0.id] || 0) < 86400000) continue;
        setStage("starting", "L40 sem GPU livre, tentando reserva: " +
          `${entry.label} (US$ ${entry.price.toFixed(2)}/h)…`, 20);
        let r;
        try {
          const known = knownPods(await listPods(key));
          for (const e of GPU_CHAIN) {
            const c = known[e.key];
            if (c && ["ready", "starting"].includes(podState(c)))
              return activate(key, e, c.id, c.cost || e.price,
                `${entryLabel(e)} já estava ligada.`, settings);
          }
          r = await tryEntry(key, entry, known);
        } catch (e) { lastDetail = String(e).slice(0, 200); continue; }
        if (r.ok) {
          const result = await activate(key, entry, r.podId, r.price,
            "L40 sem GPU livre; usando reserva " +
            `${entry.label} (US$ ${r.price.toFixed(2)}/h). ` + r.detail,
            settings);
          if (result.ok) return result;
          // Reserva ligou mas não ficou pronta (CUDA quebrado etc.):
          // desliga, marca p/ pular por 24h e tenta a próxima.
          const state = loadState();
          const brokenPods = state.brokenPods || {};
          brokenPods[r.podId] = now();
          saveState({ brokenPods });
          try { await podAction(key, r.podId, "stop"); } catch (e) {}
          lastDetail = `${entry.label} ligou mas não ficou pronta ` +
            "(ComfyUI/CUDA); desligada.";
          continue;
        }
        lastDetail = r.detail;
      }
      setStage("error", "Nenhuma GPU da cadeia liberou (" +
        GPU_CHAIN.map((e) => e.label).join(", ") +
        "). Toque Ligar de novo mais tarde; nada foi cobrado " +
        "enquanto não ligar.");
      return { ok: false, state: "error",
               detail: "Nenhuma GPU liberou agora. " + lastDetail };
    }

    async function start(key, settings) {
      cancelled = false;
      const known = knownPods(await listPods(key));
      for (const entry of GPU_CHAIN) {
        const pod = known[entry.key];
        if (pod && ["ready", "starting"].includes(podState(pod))) {
          recordActive(entry, pod.id, pod.cost || entry.price);
          if (await backendHealth(key, pod.id)
              && await comfyHealth(key, pod.id)) {
            setStage("ready");
            return { ok: true, state: "ready", podId: pod.id,
                     gpu: entryLabel(entry), price: pod.cost || entry.price,
                     podUrl: `https://${pod.id}-8000.proxy.runpod.net`,
                     detail: `${entryLabel(entry)} já estava ligada e pronta.` };
          }
          return activate(key, entry, pod.id, pod.cost || entry.price,
            `${entryLabel(entry)} já estava ligada; subindo o estúdio…`,
            settings);
        }
      }
      const primary = GPU_CHAIN[0];
      const r = await tryEntry(key, primary, known);
      if (r.ok)
        return activate(key, primary, r.podId, r.price, r.detail, settings);
      if (!r.capacity) {
        setStage("error", r.detail);
        return { ok: false, state: "error", detail: r.detail };
      }
      setStage("starting", "L40 sem GPU livre no host; tentando de " +
        "novo e, se não liberar, reserva…", 15);
      // Rodadas enquanto a Community estiver sem capacidade (grátis
      // enquanto não liga). A aba precisa ficar aberta.
      let result = await chainRound(key, settings, 2);
      for (let round = 2; round <= 8 && !result.ok && !cancelled; round++) {
        setStage("starting", "Community sem GPU livre agora em toda a " +
          `cadeia; nova rodada em 4 min (${round}/8). Nada cobrando ` +
          "enquanto não ligar.", 15);
        await sleep(240000);
        result = await chainRound(key, settings, 1);
      }
      return result;
    }

    async function stop(key) {
      cancelled = true;
      const saved = loadState();
      const seconds = saved.startedAt
        ? Math.max(0, Math.floor((now() - saved.startedAt) / 1000)) : 0;
      const cost = Math.round(seconds / 3600 * (saved.price || 0.69) * 100) / 100;
      const known = knownPods(await listPods(key));
      const stopped = [];
      for (const entry of GPU_CHAIN) {
        const pod = known[entry.key];
        if (!pod || podState(pod) === "off") continue;
        const r = await podAction(key, pod.id, "stop");
        if (![200, 201, 202, 204].includes(r.status))
          return { ok: false, state: "error",
                   detail: `RunPod respondeu ${r.status}: ${r.text.slice(0, 300)}` };
        stopped.push(pod.id);
      }
      saveState({ startedAt: null, stage: "off",
                  stageDetail: "GPU desligada pelo site." });
      setStage("off", "GPU desligada pelo site.");
      if (!stopped.length)
        return { ok: true, state: "off", detail: "GPU já estava desligada." };
      return { ok: true, state: "off", podId: stopped[0],
               sessionSeconds: seconds, sessionCost: cost,
               detail: `GPU desligada. Sessão de ${Math.floor(seconds / 60)} min, ` +
                       `custo estimado US$ ${cost.toFixed(2)}. Volumes preservados.` };
    }

    return { status, start, stop, auxInstall, setStage,
             cancel: () => { cancelled = true; } };
  }

  return { REST_BASE, PRICE_CAP_USD_HOUR, GPU_CHAIN, STAGES,
           entryLabel, isCapacityError, podState, createPodBody,
           knownPods, entryForPod, createLauncher };
});
