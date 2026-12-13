/* Interface do launcher estático. Lógica em logic.js.
   Chave e ajustes ficam só no localStorage deste aparelho. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const LS = {
    get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } },
    set(k, v) { localStorage.setItem(k, JSON.stringify(v)); },
    del(k) { localStorage.removeItem(k); },
  };
  // Pacote da versão forte hospedado JUNTO do launcher (mesma pasta).
  const packageUrl = new URL("beyond-studio-ai.zip", location.href).href;

  // Chave Pixabay padrão já preenchida (decisão do dono, 13 dez 2026):
  // ela é PÚBLICA neste site — qualquer pessoa pode vê-la/usá-la.
  // Pode ser trocada ou apagada no campo; valor salvo no aparelho vence.
  const DEFAULT_PIXABAY_KEY = "59147137-51706fd4d7f5121a317084d4b";

  let busy = false;
  let lastStatus = null;

  const launcher = BeyondLauncher.createLauncher({
    storage: LS,
    packageUrl,
    onStage(info) { renderStage(info.stage, info.progressPct, info.detail); },
  });

  function settings() {
    return {
      adminEmail: $("admin-email").value.trim(),
      adminPassword: $("admin-password").value,
      pixabayKey: $("pixabay-key").value.trim(),
    };
  }
  function saveSettings() { LS.set("beyond-launcher-settings", settings()); }
  function loadSettings() {
    const s = LS.get("beyond-launcher-settings") || {};
    $("admin-email").value = s.adminEmail || "";
    $("admin-password").value = s.adminPassword || "";
    $("pixabay-key").value = s.pixabayKey !== undefined
      ? s.pixabayKey : DEFAULT_PIXABAY_KEY;
  }
  function apiKey() { return (LS.get("beyond-launcher-key") || "").trim(); }
  function msg(text) { $("msg").textContent = text || ""; }
  function fmtTime(sec) {
    const h = String(Math.floor(sec / 3600)).padStart(2, "0");
    const m = String(Math.floor(sec % 3600 / 60)).padStart(2, "0");
    const s = String(sec % 60).padStart(2, "0");
    return `${h}:${m}:${s}`;
  }

  const STAGE_LIST = [
    ["creating", "Criando o Pod"], ["starting", "Ligando a GPU"],
    ["installing", "Instalando a versão forte"],
    ["downloading_models", "Baixando modelos de IA"],
    ["ready", "GPU pronta"],
  ];
  function renderStage(stage, pct, detail) {
    const idx = STAGE_LIST.findIndex(([k]) => k === stage);
    $("stages").innerHTML = STAGE_LIST.map(([k, label], i) => {
      const cls = stage === "ready" || i < idx ? "done"
        : i === idx ? "current" : "";
      const mark = cls === "done" ? "✅" : cls === "current" ? "▶" : "○";
      return `<li class="${cls}">${mark} ${label}</li>`;
    }).join("");
    if (pct != null) $("bar-fill").style.width = pct + "%";
    if (detail) $("gpu-detail").textContent = detail;
  }

  function renderStatus(st) {
    lastStatus = st;
    const icons = { ready: "🟢 pronta", starting: "🟡 ligando…",
                    off: "⚪ desligada", error: "🔴 erro" };
    $("gpu-title").textContent =
      `GPU RunPod — ${st.gpu} · US$ ${Number(st.price).toFixed(2)}/h`;
    $("gpu-state").textContent = icons[st.state] || st.state;
    renderStage(st.stage || st.state, st.progressPct, st.detail);
    const bal = st.balance == null ? "saldo indisponível"
      : `saldo US$ ${Number(st.balance).toFixed(2)}`;
    $("gpu-meta").textContent = st.state === "off" ? bal
      : `⏱ ${fmtTime(st.sessionSeconds || 0)} · custo acumulado ` +
        `US$ ${Number(st.sessionCost || 0).toFixed(2)} · ${bal}`;
    $("btn-start").hidden = st.state !== "off" && st.state !== "error";
    $("btn-start").disabled = busy;
    $("btn-stop").hidden = st.state === "off";
    $("btn-stop").disabled = busy;
    const studio = $("btn-studio");
    studio.hidden = !(st.state === "ready" && st.podUrl);
    if (st.podUrl) studio.href = st.podUrl;
  }

  async function refresh() {
    const key = apiKey();
    if (!key) return;
    try {
      renderStatus(await launcher.status(key));
    } catch (e) {
      msg("Não consegui falar com a RunPod: " + e.message);
    }
  }

  function renderKeyBox() {
    const key = apiKey();
    $("key-saved").hidden = !key;
    $("key-form").hidden = !!key;
    $("gpu-box").hidden = !key;
    if (key) $("key-masked").textContent =
      key.slice(0, 4) + "…" + key.slice(-2);
  }

  $("key-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const key = $("api-key").value.trim();
    if (key.length < 10) { msg("Chave muito curta; confira a cópia."); return; }
    LS.set("beyond-launcher-key", key);
    saveSettings();
    $("api-key").value = "";
    renderKeyBox();
    msg("Chave salva neste aparelho. Consultando a GPU…");
    await refresh();
  });
  $("key-delete").addEventListener("click", () => {
    LS.del("beyond-launcher-key");
    renderKeyBox();
    msg("Chave apagada deste aparelho.");
  });
  for (const id of ["admin-email", "admin-password", "pixabay-key"])
    $(id).addEventListener("change", saveSettings);


  // Confirmação na própria página (confirm() nativo falha em alguns navegadores)
  function askConfirm(text) {
    return new Promise((resolve) => {
      const box = document.createElement("div");
      box.className = "confirm-box";
      box.innerHTML = "<p></p><div class='confirm-btns'>" +
        "<button class='confirm-yes'>Sim, continuar</button>" +
        "<button class='confirm-no'>Cancelar</button></div>";
      box.querySelector("p").textContent = text;
      document.body.appendChild(box);
      box.querySelector(".confirm-yes").onclick = () => { box.remove(); resolve(true); };
      box.querySelector(".confirm-no").onclick = () => { box.remove(); resolve(false); };
    });
  }

  $("btn-refresh").addEventListener("click", refresh);
  $("btn-start").addEventListener("click", async () => {
    if (busy) return;
    if (!(await askConfirm("Ligar a GPU começa a cobrar por hora " +
        "(L40 padrão US$ 0,69/h; reservas de US$ 0,27 a 0,69/h) até desligar. " +
        "Continuar?"))) return;
    busy = true; saveSettings();
    $("btn-start").disabled = true;
    msg("Ligando… mantenha esta aba aberta.");
    const poll = setInterval(refresh, 8000);
    try {
      const r = await launcher.start(apiKey(), settings());
      msg(r.ok ? "GPU pronta! Entre no estúdio e gere o vídeo. 🎬"
               : "Não ligou: " + (r.detail || "erro desconhecido"));
    } catch (e) {
      msg("Erro ao ligar: " + e.message);
    } finally {
      clearInterval(poll);
      busy = false;
      await refresh();
    }
  });
  $("btn-stop").addEventListener("click", async () => {
    if (busy && !(await askConfirm("Parar a tentativa de ligar e desligar a GPU?")))
      return;
    busy = true;
    try {
      const r = await launcher.stop(apiKey());
      msg(r.detail || "GPU desligada.");
    } catch (e) {
      msg("Erro ao desligar: " + e.message);
    } finally {
      busy = false;
      await refresh();
    }
  });

  loadSettings();
  renderKeyBox();
  refresh();
  setInterval(() => { if (!busy) refresh(); }, 30000);
  if ("serviceWorker" in navigator)
    navigator.serviceWorker.register("sw.js").catch(() => {});
})();
