/* Testes do launcher estático (Node): node --test tests/launcher.test.mjs
   Mocks de fetch — nenhuma chamada real à RunPod, nenhum saldo gasto. */
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const L = require("../launcher/logic.js");

function mockFetch(routes) {
  const calls = [];
  const fetchFn = async (url, init = {}) => {
    const method = init.method || "GET";
    calls.push({ url, method, body: init.body || null,
                 auth: init.headers && init.headers.Authorization });
    for (const [match, handler] of routes) {
      if (url.includes(match)) {
        const r = typeof handler === "function"
          ? handler(url, init, calls) : handler;
        return { status: r.status, ok: r.status < 300,
                 text: async () => typeof r.body === "string"
                   ? r.body : JSON.stringify(r.body ?? {}) };
      }
    }
    return { status: 404, ok: false, text: async () => "{}" };
  };
  return { fetchFn, calls };
}
function memStorage() {
  const m = new Map();
  return { get: (k) => m.get(k) ?? null, set: (k, v) => m.set(k, v) };
}
const noSleep = async () => {};
const execOk = { status: 200, body: { stdout: "ok INSTALADO ENV_OK SYNC_OK SUBINDO" } };

test("cadeia e teto iguais ao gpu_control.py", () => {
  // L40 é o padrão (13 dez 2026); 4090 virou 1ª reserva
  assert.deepEqual(L.GPU_CHAIN.map((e) => e.label),
    ["L40", "RTX 4090", "RTX 5090", "RTX A6000", "RTX 5000 Ada", "RTX 3090 Ti"]);
  assert.equal(L.GPU_CHAIN[0].reserve, false);
  assert.equal(L.GPU_CHAIN[0].name, "beyond-studio-gpu-l40");
  assert.ok(L.GPU_CHAIN.slice(1).every((e) => e.reserve));
  assert.equal(L.PRICE_CAP_USD_HOUR, 0.69);
  assert.ok(L.GPU_CHAIN.every((e) => e.price <= 0.69));
  const body = L.createPodBody(L.GPU_CHAIN[0]);
  assert.equal(body.cloud, "COMMUNITY");
  assert.equal(body.gpu.minCudaVersion, "12.4");
  assert.deepEqual(body.mounts, { persistent: { size: 100, path: "/workspace" } });
  assert.ok(body.image.includes("cuda12.4"));
  assert.ok(L.createPodBody(L.GPU_CHAIN[2]).image.includes("cuda12.8"));
});

test("erro de capacidade reconhecido", () => {
  assert.ok(L.isCapacityError(
    '{"detail":"There are not enough free GPUs on the host machine"}'));
  assert.ok(!L.isCapacityError("invalid api key"));
});

test("status: saldo, pod desligado, sem terminate em lugar nenhum", async () => {
  const { fetchFn, calls } = mockFetch([
    ["/billing/balance", { status: 200, body: { balanceAmount: 8.24 } }],
    ["/pods", { status: 200, body: [
      { id: "p1", name: "beyond-studio-gpu", status: "EXITED", cost: 0.34 }] }],
  ]);
  const launcher = L.createLauncher({ fetch: fetchFn, sleep: noSleep,
                                      storage: memStorage() });
  const st = await launcher.status("rpa_teste");
  assert.equal(st.state, "off");
  assert.equal(st.balance, 8.24);
  assert.equal(st.podId, "p1");
  assert.ok(calls.every((c) => c.auth === "Bearer rpa_teste"));
  assert.ok(calls.every((c) => c.url.startsWith("https://api.runpod.io/v2")));
});

test("ligar: L40 sem GPU livre cai para a reserva 4090 e instala via exec", async () => {
  let created = null;
  let entrypointUp = false;
  const { fetchFn, calls } = mockFetch([
    ["/catalog/gpus", { status: 200, body: [
      { id: "NVIDIA GeForce RTX 4090", price: { community: 0.34 } }] }],
    ["/exec", (url, init) => {
      const cmd = JSON.parse(init.body).command[2];
      // Pod novo: health só responde depois do entrypoint subir
      if (cmd.includes("127.0.0.1:8000"))
        return { status: 200, body: { stdout: entrypointUp ? '{"status":"ok"}' : "" } };
      if (cmd.includes("127.0.0.1:8188"))
        return { status: 200, body: { stdout: entrypointUp ? '{"devices":[]}' : "" } };
      if (cmd.includes("pod_entrypoint")) entrypointUp = true;
      if (cmd.includes("INSTALADO")) return { status: 200, body: { stdout: "FALTA" } };
      if (cmd.includes("deploy.log")) return { status: 200, body: { stdout: "baixando: Wan PAROU" } };
      if (cmd.includes("test -d /workspace/ComfyUI")) return { status: 200, body: { stdout: "OK" } };
      return execOk;
    }],
    ["/pods/pl40/action", { status: 400, body:
      '{"detail":"There are not enough free GPUs on the host machine"}' }],
    ["/pods", (url, init) => {
      if ((init.method || "GET") === "POST") {
        created = JSON.parse(init.body);
        return { status: 201, body: { id: "p4090" } };
      }
      return { status: 200, body: [
        { id: "pl40", name: "beyond-studio-gpu-l40", status: "EXITED", cost: 0.69 }] };
    }],
  ]);
  const stages = [];
  const launcher = L.createLauncher({ fetch: fetchFn, sleep: noSleep,
    storage: memStorage(), packageUrl: "https://exemplo.test/beyond-studio-ai.zip",
    onStage: (i) => stages.push(i.stage) });
  const r = await launcher.start("rpa_teste",
    { adminEmail: "teilon@beyond.local", adminPassword: "x" });
  assert.equal(r.ok, true);
  assert.equal(r.podId, "p4090");
  assert.match(r.gpu, /RTX 4090 reserva/);
  assert.equal(created.gpu.id, "NVIDIA GeForce RTX 4090");
  assert.equal(created.cloud, "COMMUNITY");
  // pacote baixado do hosting estático, nunca de túnel/controlador
  const execCmds = calls.filter((c) => c.url.includes("/exec"))
    .map((c) => JSON.parse(c.body).command[2]).join("\n");
  assert.ok(execCmds.includes("https://exemplo.test/beyond-studio-ai.zip"));
  assert.ok(!execCmds.includes("hostc.app"));
  assert.ok(execCmds.includes("RUNPOD_AUTO_STOP=1"));
  assert.equal(stages.at(-1), "ready");
});

test("preço acima do teto é pulado, nunca cria Pod caro", async () => {
  let entrypointUp = false;
  const { fetchFn, calls } = mockFetch([
    ["/catalog/gpus", { status: 200, body: [
      { id: "NVIDIA GeForce RTX 4090", price: { community: 0.99 } },
      { id: "NVIDIA GeForce RTX 5090", price: { community: 0.99 } },
      { id: "NVIDIA RTX A6000", price: { community: 0.33 } }] }],
    ["/exec", (url, init) => {
      const cmd = JSON.parse(init.body).command[2];
      // Pod novo: health só responde depois do entrypoint subir
      if (cmd.includes("127.0.0.1:8000"))
        return { status: 200, body: { stdout: entrypointUp ? '{"status":"ok"}' : "" } };
      if (cmd.includes("127.0.0.1:8188"))
        return { status: 200, body: { stdout: entrypointUp ? '{"devices":[]}' : "" } };
      if (cmd.includes("pod_entrypoint")) entrypointUp = true;
      if (cmd.includes("INSTALADO")) return { status: 200, body: { stdout: "FALTA" } };
      if (cmd.includes("deploy.log")) return { status: 200, body: { stdout: "baixando: Wan PAROU" } };
      if (cmd.includes("test -d /workspace/ComfyUI")) return { status: 200, body: { stdout: "OK" } };
      return execOk;
    }],
    ["/pods/pl40/action", { status: 400, body: "not enough free gpus" }],
    ["/pods", (url, init) => (init.method || "GET") === "POST"
      ? { status: 201, body: { id: "pa6000" } }
      : { status: 200, body: [
          { id: "pl40", name: "beyond-studio-gpu-l40", status: "EXITED" }] }],
  ]);
  const launcher = L.createLauncher({ fetch: fetchFn, sleep: noSleep,
    storage: memStorage(), packageUrl: "https://exemplo.test/beyond-studio-ai.zip" });
  const r = await launcher.start("rpa_teste", {});
  assert.equal(r.ok, true);
  assert.match(r.gpu, /A6000/);
  const creates = calls.filter((c) => c.method === "POST"
    && c.url.endsWith("/pods")).map((c) => JSON.parse(c.body).gpu.id);
  assert.deepEqual(creates, ["NVIDIA RTX A6000"]);
});

test("desligar para todos os Pods do Beyond (stop, nunca terminate)", async () => {
  const { fetchFn, calls } = mockFetch([
    ["/action", { status: 200, body: {} }],
    ["/pods", { status: 200, body: [
      { id: "p1", name: "beyond-studio-gpu", status: "RUNNING", runtime: {} },
      { id: "p2", name: "beyond-studio-gpu-l40", status: "RUNNING", runtime: {} },
      { id: "outro", name: "projeto-alheio", status: "RUNNING", runtime: {} }] }],
  ]);
  const launcher = L.createLauncher({ fetch: fetchFn, sleep: noSleep,
                                      storage: memStorage() });
  const r = await launcher.stop("rpa_teste");
  assert.equal(r.ok, true);
  const actions = calls.filter((c) => c.url.includes("/action"));
  assert.equal(actions.length, 2);
  assert.ok(actions.every((c) => JSON.parse(c.body).action === "stop"));
  assert.ok(!calls.some((c) => c.url.includes("outro")));
});

test("pixabay: chave padrão já preenchida, valor salvo vence", async () => {
  const { readFileSync } = await import("node:fs");
  const app = readFileSync(new URL("../launcher/app.js", import.meta.url), "utf8");
  const m = app.match(/DEFAULT_PIXABAY_KEY = "([^"]+)"/);
  assert.ok(m && m[1].length > 10, "chave padrão presente");
  assert.ok(app.includes("s.pixabayKey !== undefined"),
    "só usa padrão quando não há valor salvo");
  const html = readFileSync(new URL("../launcher/index.html", import.meta.url), "utf8");
  assert.ok(html.includes("pública"), "aviso de chave pública na interface");
});
