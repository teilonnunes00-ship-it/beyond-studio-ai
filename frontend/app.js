const $ = id => document.getElementById(id);
let token = localStorage.getItem('beyond_token') || '';
let currentId = null, pollTimer = null;

async function api(path, opts = {}) {
  const r = await fetch(path, {...opts, headers: {
    'Content-Type': 'application/json',
    ...(token ? {Authorization: 'Bearer ' + token} : {}), ...(opts.headers || {})}});
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}
async function blobUrl(path) {
  const r = await fetch(path, {headers: {Authorization: 'Bearer ' + token}});
  if (!r.ok) throw new Error('download falhou');
  return URL.createObjectURL(await r.blob());
}
function showApp() {
  $('authView').classList.toggle('hidden', !!token);
  $('appView').classList.toggle('hidden', !token);
  $('logoutBtn').classList.toggle('hidden', !token);
  if (token) loadProductions();
}
async function auth(mode) {
  try {
    const data = await api('/api/auth/' + mode, {method: 'POST', body: JSON.stringify({
      name: $('authName').value, email: $('authEmail').value, password: $('authPassword').value})});
    token = data.token; localStorage.setItem('beyond_token', token); showApp();
  } catch (e) { $('authMsg').textContent = e.message; }
}
$('loginBtn').onclick = () => auth('login');
$('registerBtn').onclick = () => auth('register');
$('logoutBtn').onclick = () => { token = ''; localStorage.removeItem('beyond_token'); showApp(); };

async function loadHealth() {
  try {
    const h = await api('/api/health');
    $('engineStatus').textContent = h.engines.map(e =>
      `${e.engine}: ${e.available ? 'online' : 'offline'}`).join(' · ') + ` · LLM: ${h.llm}`;
  } catch { $('engineStatus').textContent = 'backend offline'; }
}

$('createForm').onsubmit = async e => {
  e.preventDefault();
  const btn = e.target.querySelector('button[type=submit]');
  btn.disabled = true; btn.textContent = 'Criando produção…';
  try {
    const project = await api('/api/projects', {method: 'POST', body: JSON.stringify({
      title: $('title').value, idea: $('idea').value,
      style: $('style').value, aspect: $('aspect').value})});
    if ($('charName').value.trim()) {
      await api(`/api/projects/${project.id}/characters`, {method: 'POST', body: JSON.stringify({
        name: $('charName').value, age_visual: $('charAge').value,
        appearance: $('charAppearance').value, wardrobe: $('charWardrobe').value,
        personality: $('charPersonality').value, voice: $('charVoice').value || 'narrador_ptbr'})});
    }
    const prod = await api(`/api/projects/${project.id}/productions`, {method: 'POST',
      body: JSON.stringify({title: $('title').value, idea: $('idea').value,
        script: $('script').value, style: $('style').value, aspect: $('aspect').value,
        duration_minutes: parseFloat($('duration').value), engine: $('engine').value})});
    await loadProductions(); openProduction(prod.id);
  } catch (err) { alert(err.message); }
  btn.disabled = false; btn.textContent = '🎬 Gerar vídeo';
};

async function loadProductions() {
  const list = await api('/api/productions').catch(() => []);
  $('productionList').innerHTML = list.length ? '' :
    '<p class="muted">Nenhuma produção ainda. Crie a primeira ao lado.</p>';
  for (const p of list) {
    const div = document.createElement('div');
    div.className = 'item';
    div.innerHTML = `<b></b><span class="badge ${p.status}">${p.status}</span>
      <span class="muted">${Math.round(p.duration_seconds/60*10)/10} min · ${p.style} · ${p.aspect} · ${p.progress}%</span>`;
    div.querySelector('b').textContent = p.title;
    div.onclick = () => openProduction(p.id);
    $('productionList').appendChild(div);
  }
}

async function openProduction(id) {
  currentId = id;
  clearInterval(pollTimer);
  await refreshDetail();
  pollTimer = setInterval(refreshDetail, 3000);
}
async function refreshDetail() {
  if (!currentId) return;
  const p = await api('/api/productions/' + currentId).catch(() => null);
  if (!p) return;
  $('detail').classList.remove('hidden');
  $('detailTitle').textContent = p.title;
  $('progressBar').style.width = p.progress + '%';
  $('detailStage').textContent = `${p.stage || ''} · ${p.progress}%` +
    (p.error ? ` · Erro: ${p.error}` : '');
  $('retryBtn').classList.toggle('hidden', !['failed'].includes(p.status));
  $('retryBtn').onclick = async () => { await api(`/api/productions/${p.id}/retry`, {method:'POST'}); refreshDetail(); };
  if (p.video_url && p.status === 'done') {
    if ($('player').dataset.pid !== p.id) {
      $('player').dataset.pid = p.id;
      $('player').src = await blobUrl(p.video_url);
    }
    $('player').classList.remove('hidden');
    $('downloadBtn').classList.remove('hidden');
    $('srtBtn').classList.remove('hidden');
    $('downloadBtn').onclick = async () => {
      const a = document.createElement('a');
      a.href = await blobUrl(p.video_url); a.download = p.title + '.mp4'; a.click(); };
    $('srtBtn').onclick = async () => {
      const a = document.createElement('a');
      a.href = await blobUrl(`/api/productions/${p.id}/subtitles`);
      a.download = 'legendas.srt'; a.click(); };
    clearInterval(pollTimer); loadProductions();
  }
  $('qc').textContent = p.qc ? `QC: ${p.qc.duration_seconds}s (alvo ${p.qc.target_seconds}s) · ` +
    `${p.qc.width}×${p.qc.height} · ${p.qc.file_size_mb} MB · cenas ${p.qc.scenes_done}/${p.qc.scenes_total}` +
    (p.qc.issues.length ? ` · avisos: ${p.qc.issues.join('; ')}` : ' · sem problemas') : '';
  const grid = $('sceneGrid'); grid.innerHTML = '';
  for (const s of p.scenes) {
    const div = document.createElement('div'); div.className = 'scene';
    div.innerHTML = `<img alt=""><div class="body"><b></b><br>
      <span class="badge ${s.status === 'done' ? 'done' : s.status === 'failed' ? 'failed' : 'running'}">${s.status}</span>
      ${s.duration_seconds}s · seed ${s.seed}<br><span class="loc"></span><br>
      <button class="ghost">↻ Regenerar cena</button></div>`;
    div.querySelector('b').textContent = `${s.idx + 1}. ${s.title}`;
    div.querySelector('.loc').textContent = s.location;
    if (s.keyframe_url) blobUrl(s.keyframe_url).then(u => div.querySelector('img').src = u).catch(() => {});
    div.querySelector('button').onclick = async () => {
      await api(`/api/productions/${p.id}/scenes/${s.id}/regenerate`, {method: 'POST'});
      $('player').dataset.pid = ''; openProduction(p.id); };
    grid.appendChild(div);
  }
  $('events').innerHTML = '';
  for (const ev of p.events) {
    const li = document.createElement('li');
    li.textContent = `${ev.agent}: ${ev.message}`;
    $('events').appendChild(li);
  }
  if (['done', 'failed'].includes(p.status)) { clearInterval(pollTimer); loadProductions(); }
}
async function loadModels() {
  const data = await api('/api/models').catch(() => null);
  if (!data) return;
  const stages = {roteiro:'✍️ Roteiro', keyframe:'🖼️ Keyframe', video:'🎥 Vídeo',
    voz:'🎙️ Voz', musica:'🎵 Música', legenda:'💬 Legenda', upscale:'🔍 Upscale',
    interpolacao:'🎞️ Interpolação', banco_imagem:'🏦 Banco de imagem', banco_video:'🏦 Banco de vídeo', banco_audio:'🏦 Banco de áudio'};
  $('modelList').innerHTML = '';
  for (const m of data.models) {
    const div = document.createElement('div');
    div.className = 'item';
    div.innerHTML = `<b></b><span class="badge ${m.available ? 'done' : ''}">${m.available ? 'ligado' : 'aguardando setup'}</span>
      <span class="muted">${stages[m.stage] || m.stage} · ${m.license}</span>
      <div class="muted small"></div>`;
    div.querySelector('b').textContent = m.name;
    div.querySelector('.small').textContent = `${m.role} — ${m.detail}`;
    $('modelList').appendChild(div);
  }
}
$('stockBtn').onclick = async () => {
  const q = $('stockQuery').value.trim() || 'cinematic city night';
  const type = $('stockType').value;
  $('stockResults').innerHTML = '<p class="muted">Buscando…</p>';
  try {
    const data = await api(`/api/stock/search?type=${type}&q=${encodeURIComponent(q)}&limit=8`);
    $('stockResults').innerHTML = data.results.length ? '' :
      '<p class="muted">Nada encontrado. Tente termos em inglês.</p>';
    for (const r of data.results) {
      const div = document.createElement('div'); div.className = 'scene';
      div.innerHTML = `${r.thumb ? '<img alt="">' : ''}<div class="body"><b></b><br>
        <span class="badge done"></span><br><span class="src muted"></span><br>
        <a target="_blank" rel="noopener">Abrir arquivo ↗</a></div>`;
      if (r.thumb) div.querySelector('img').src = r.thumb;
      div.querySelector('b').textContent = (r.title || '').slice(0, 60);
      div.querySelector('.badge').textContent = r.license;
      div.querySelector('.src').textContent = `${r.source} · ${r.creator}`;
      div.querySelector('a').href = r.url;
      $('stockResults').appendChild(div);
    }
  } catch (e) { $('stockResults').innerHTML = `<p class="msg">${e.message}</p>`; }
};
loadHealth(); loadModels(); showApp();
