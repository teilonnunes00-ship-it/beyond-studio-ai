/* BEYOND STUDIO AI — interface v2
   Ligada apenas aos endpoints existentes em backend/app/main.py.
   Todo dado vindo da API/usuário entra via textContent (sem innerHTML cru). */
'use strict';
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
};

let token = localStorage.getItem('beyond_token') || '';
let user = null;
try { user = JSON.parse(localStorage.getItem('beyond_user') || 'null'); } catch { user = null; }
let authMode = 'login';
let selectedStyle = 'cinematografico';
let selectedAspect = '16:9';
let stockType = 'image';
let currentId = null;
let pollTimer = null;
let playerKey = '';
let productionsCache = [];
const keyframeCache = new Map();
/* editor de timeline */
let editorTimeline = null;
let editorSceneId = null;
let editorVideo = null;
let editorSignature = '';

const DURATIONS = [0.5, 5, 10, 15, 20, 25, 30];
const STYLES = [
  ['cinematografico', 'Cinematográfico', 'Luz de cinema, câmera lenta, clima de filme'],
  ['live_action', 'Live action', 'Realista, atores e locações reais'],
  ['animacao_2d', 'Animação 2D', 'Desenho expressivo, ideal pra meme e série'],
  ['animacao_3d', 'Animação 3D', 'Personagens 3D com volume e luz'],
  ['documentario', 'Documentário', 'Narração, imagens reais, tom jornalístico'],
  ['serie', 'Série / novela', 'Episódios com gancho e continuidade'],
  ['educativo', 'Educativo', 'Explicativo, claro, passo a passo'],
];
const STYLE_LABEL = Object.fromEntries(STYLES.map(s => [s[0], s[1]]));
const STATUS_LABEL = {
  queued: 'Na fila', planning: 'Planejando', running: 'Gerando',
  assembling: 'Montando', done: 'Pronto', failed: 'Falhou',
  pending: 'Aguardando', processing: 'Processando', cancelled: 'Cancelado',
};
const statusLabel = s => STATUS_LABEL[s] || s || '—';
const STAGE_LABEL = {
  roteiro: 'Roteiro', keyframe: 'Quadro-chave', video: 'Vídeo', voz: 'Voz',
  musica: 'Música', legenda: 'Legenda', upscale: 'Upscale',
  interpolacao: 'Interpolação', banco_imagem: 'Banco de imagem',
  banco_video: 'Banco de vídeo', banco_audio: 'Banco de áudio',
};
const ENGINE_LABEL = {
  auto: 'Automático', local_preview: 'Previz local',
  comfyui_wan: 'Wan 2.2', comfyui_ltx: 'LTX-2.x', comfyui_cogvideox: 'CogVideoX-2B',
  comfyui_skyreels: 'SkyReels-V2', comfyui_hunyuan: 'HunyuanVideo 1.5',
};
const ENGINE_HINT = {
  auto: 'Escolhe o melhor motor ligado nesta máquina e cai para o previz local se nenhum motor de difusão estiver disponível. A escolha fica registrada no diário.',
  local_preview: 'Storyboard animado gerado nesta máquina (personagens da ficha, câmera, voz, música, legendas). Não é live action por difusão — é o animatic honesto sem GPU.',
  comfyui_wan: 'Difusão real via ComfyUI + Wan 2.2. Exige worker com GPU e workflow configurado; sem isso, a produção falha com o motivo no diário.',
  comfyui_ltx: 'Difusão via ComfyUI + LTX-2.x (GPU). Atenção: licença dos pesos é grátis abaixo de US$ 10 mi/ano de receita.',
  comfyui_cogvideox: 'Rascunho barato de difusão via ComfyUI + CogVideoX-2B (GPU modesta). Bom pra testar cena antes do render final.',
  comfyui_skyreels: 'Difusão via ComfyUI + SkyReels-V2 (GPU). Conferir a licença Skywork antes de uso comercial.',
  comfyui_hunyuan: 'Difusão via ComfyUI + HunyuanVideo 1.5 (GPU). Licença Tencent exclui UE, Reino Unido e Coreia do Sul.',
};
const VOICES = [
  ['pf_dora', 'Dora — feminina pt-BR'],
  ['pm_alex', 'Alex — masculina pt-BR'],
  ['pm_santa', 'Santa — masculina grave pt-BR'],
  ['narrador_ptbr', 'Narrador pt-BR (padrão)'],
];
const PRESETS = [
  {
    ico: '🔥', name: 'Fogo no Peito', desc: 'Novela de Áries com Caio, Brasa e Lia',
    title: 'Fogo no Peito — Episódio 1: A Mensagem',
    idea: 'Caio, um ariano de 23 anos, recebe uma mensagem misteriosa no celular: "Não confie na chama que acompanha você". Brasa, o espírito de fogo que vive no ombro esquerdo dele, desvia o olhar com um sorrisinho culpado. Lia, a melhor amiga investigadora, quer descobrir quem mandou — e quem Brasa protegia antes de Caio.',
    style: 'serie', aspect: '9:16', durationIdx: 0,
    characters: [
      { name: 'Caio', role: 'protagonista', age_visual: '23 anos',
        appearance: 'pele clara, cabelo castanho escuro ondulado bagunçado, barba leve, argolas pequenas nas orelhas',
        hair: 'castanho escuro, ondulado e bagunçado',
        wardrobe: 'moletom bordô com zíper sobre camiseta preta, colar com pingente de crânio de carneiro',
        personality: 'impulsivo, leal, coração quente', voice: 'pm_alex', color: '#b03050' },
      { name: 'Brasa', role: 'espírito de fogo', age_visual: 'espírito, ~20 cm',
        appearance: 'espírito de fogo 3D que flutua sobre o ombro esquerdo de Caio, chifres curvos de carneiro, corpo de chama com centro amarelo-dourado e exterior laranja/vermelho, bracinhos e perninhas, cauda de fogo, olhos grandes e expressivos',
        hair: 'chamas', wardrobe: '—', personality: 'sarcástico, protetor, esconde um segredo',
        voice: 'pm_santa', color: '#ff7a30' },
      { name: 'Lia', role: 'melhor amiga / investigadora', age_visual: '22 anos',
        appearance: 'pele marrom escura, tranças longas presas para trás, brincos prateados pequenos',
        hair: 'tranças longas presas para trás',
        wardrobe: 'jaqueta verde-petróleo sobre camiseta preta',
        personality: 'inteligente, racional, direta', voice: 'pf_dora', color: '#1f7a6d' },
    ],
  },
  {
    ico: '😂', name: 'Meme de signo', desc: 'Comédia 2D curta e compartilhável',
    title: 'Nunca desafie um ariano',
    idea: 'Comédia pesada em cenas curtas: o ariano briga com o despertador, sai pra comprar pão e volta de moto, e se o trem atrasa ele funda a própria ferrovia. O espírito de fogo no ombro só assiste — até o ariano pedir desculpa, aí ele desmaia.',
    style: 'animacao_2d', aspect: '9:16', durationIdx: 0,
    characters: [
      { name: 'Caio', role: 'protagonista', age_visual: '23 anos',
        appearance: 'pele clara, cabelo castanho escuro ondulado bagunçado, barba leve, argolas pequenas',
        hair: 'castanho escuro ondulado', wardrobe: 'moletom bordô com zíper, colar de crânio de carneiro',
        personality: 'impulsivo, exagerado, coração quente', voice: 'pm_alex', color: '#b03050' },
      { name: 'Brasa', role: 'espírito de fogo', age_visual: 'espírito, ~20 cm',
        appearance: 'chama 3D com chifres curvos de carneiro no ombro esquerdo de Caio, olhos grandes e expressivos',
        hair: 'chamas', wardrobe: '—', personality: 'sarcástico, comentarista da confusão',
        voice: 'pm_santa', color: '#ff7a30' },
    ],
  },
  {
    ico: '🌌', name: 'Documentário espacial', desc: 'Narração e imagens do cosmos',
    title: 'Amanhã à noite o céu explode',
    idea: 'Documentário narrado sobre a chuva de meteoros mais forte do ano: por que ela acontece, como assistir sem telescópio, e as descobertas da semana — candidatas a primeiras luas fora do Sistema Solar vistas pelo James Webb, a química da vida no asteroide Bennu e um padrão de 3,5 bilhões de anos nas rochas da Lua.',
    style: 'documentario', aspect: '16:9', durationIdx: 2,
    characters: [],
  },
  {
    ico: '📺', name: 'Série / novela', desc: 'Episódio com gancho no final',
    title: 'Minha série — Episódio 1',
    idea: 'Primeiro episódio de uma série: apresente o protagonista, o mundo dele e um mistério que só se resolve no próximo episódio. Termine com um gancho forte.',
    style: 'serie', aspect: '16:9', durationIdx: 1,
    characters: [
      { name: '', role: 'protagonista', age_visual: '', appearance: '', hair: '',
        wardrobe: '', personality: '', voice: 'narrador_ptbr', color: '#ffaa3c' },
    ],
  },
];

/* ---------- API ---------- */
async function api(path, opts = {}) {
  const r = await fetch(path, {
    ...opts,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...(opts.headers || {}),
    },
  });
  if (r.status === 401 && token && !path.startsWith('/api/auth/')) {
    logout('Sessão expirada. Entre de novo.');
    throw new Error('Sessão expirada');
  }
  if (!r.ok) {
    const body = await r.json().catch(() => ({}));
    throw new Error(body.detail || ('Erro ' + r.status));
  }
  return r.json();
}
async function blobUrl(path) {
  const r = await fetch(path, { headers: { Authorization: 'Bearer ' + token } });
  if (!r.ok) throw new Error('Download falhou (' + r.status + ')');
  return URL.createObjectURL(await r.blob());
}

/* ---------- toasts ---------- */
function toast(message, kind = 'info') {
  const t = el('div', 'toast ' + kind, message);
  t.setAttribute('role', 'status');
  $('toasts').appendChild(t);
  setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 350); }, 4200);
}

/* ---------- auth ---------- */
function setAuthMode(mode) {
  authMode = mode;
  $('tabLogin').classList.toggle('active', mode === 'login');
  $('tabRegister').classList.toggle('active', mode === 'register');
  $('tabLogin').setAttribute('aria-selected', mode === 'login');
  $('tabRegister').setAttribute('aria-selected', mode === 'register');
  $('authNameWrap').classList.toggle('hidden', mode === 'login');
  $('authSubmit').textContent = mode === 'login' ? 'Entrar no estúdio' : 'Criar conta e entrar';
  $('authPassword').autocomplete = mode === 'login' ? 'current-password' : 'new-password';
  $('authMsg').textContent = '';
}
$('tabLogin').onclick = () => setAuthMode('login');
$('tabRegister').onclick = () => setAuthMode('register');

$('authForm').onsubmit = async e => {
  e.preventDefault();
  const email = $('authEmail').value.trim();
  const password = $('authPassword').value;
  if (!email || password.length < 6) {
    $('authMsg').textContent = 'Informe o e-mail e uma senha de pelo menos 6 caracteres.';
    return;
  }
  $('authSubmit').disabled = true;
  try {
    const data = await api('/api/auth/' + authMode, {
      method: 'POST',
      body: JSON.stringify({ name: $('authName').value.trim(), email, password }),
    });
    token = data.token;
    user = data.user;
    localStorage.setItem('beyond_token', token);
    localStorage.setItem('beyond_user', JSON.stringify(user));
    toast(authMode === 'login' ? 'Bem-vindo de volta ao estúdio.' : 'Conta criada. Bora produzir.', 'success');
    showApp();
  } catch (err) {
    $('authMsg').textContent = err.message;
  } finally {
    $('authSubmit').disabled = false;
  }
};

function logout(message) {
  token = ''; user = null; currentId = null; playerKey = '';
  localStorage.removeItem('beyond_token');
  localStorage.removeItem('beyond_user');
  clearInterval(pollTimer);
  showApp();
  if (message) toast(message, 'error');
}
$('logoutBtn').onclick = () => logout('Você saiu. Até a próxima produção.');

function showApp() {
  $('authView').classList.toggle('hidden', !!token);
  $('appView').classList.toggle('hidden', !token);
  if (token) {
    const name = (user && (user.name || user.email)) || 'Produtor';
    $('userName').textContent = name;
    $('userEmail').textContent = (user && user.email) || '';
    $('userAvatar').textContent = name.trim().charAt(0).toUpperCase() || 'B';
    loadHealth(); loadModels(); loadProductions(); refreshGpu();
  }
}

/* ---------- navegação ---------- */
function showView(view) {
  document.querySelectorAll('.nav-item').forEach(b =>
    b.classList.toggle('active', b.dataset.view === view));
  ['studio', 'productions', 'models', 'stock'].forEach(v =>
    $('view-' + v).classList.toggle('hidden', v !== view));
  if (view === 'productions') loadProductions();
  if (view === 'models') loadModels();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}
document.querySelectorAll('.nav-item').forEach(b =>
  b.addEventListener('click', () => showView(b.dataset.view)));

/* ---------- motores (sidebar) ---------- */
async function loadHealth() {
  const list = $('engineList');
  try {
    const h = await api('/api/health');
    list.replaceChildren();
    for (const e of h.engines || []) {
      const row = el('div', 'engine-row');
      row.appendChild(el('span', 'dot' + (e.available ? ' on' : '')));
      row.appendChild(el('span', null,
        (ENGINE_LABEL[e.engine] || e.engine) + (e.available ? ' · online' : ' · offline')));
      if (e.detail) row.title = e.detail;
      list.appendChild(row);
    }
    $('engineMeta').textContent = 'Roteirista: ' + h.llm + ' · Voz: ' + h.tts;
  } catch {
    list.replaceChildren(el('p', 'muted small', 'backend offline'));
    $('engineMeta').textContent = '';
  }
}

/* ---------- estúdio: presets, estilo, formato, duração ---------- */
function buildPresets() {
  const grid = $('presetGrid');
  grid.replaceChildren();
  for (const p of PRESETS) {
    const btn = el('button', 'preset');
    btn.type = 'button';
    btn.appendChild(el('span', 'p-ico', p.ico));
    btn.appendChild(el('strong', null, p.name));
    btn.appendChild(el('span', null, p.desc));
    btn.onclick = () => applyPreset(p);
    grid.appendChild(btn);
  }
}
function applyPreset(p) {
  $('title').value = p.title;
  $('idea').value = p.idea;
  $('script').value = '';
  selectStyle(p.style);
  selectAspect(p.aspect);
  $('durationRange').value = p.durationIdx;
  updateDuration();
  $('charactersList').replaceChildren();
  for (const c of p.characters) addCharacter(c);
  toast('Preset "' + p.name + '" aplicado. Ajuste o que quiser e gere.', 'success');
  $('createForm').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function buildStyles() {
  const grid = $('styleGrid');
  grid.replaceChildren();
  for (const [value, label, desc] of STYLES) {
    const btn = el('button', 'style-card');
    btn.type = 'button';
    btn.dataset.style = value;
    btn.setAttribute('role', 'radio');
    btn.appendChild(el('div', 'style-swatch sw-' + value));
    const body = el('div', 's-body');
    body.appendChild(el('strong', null, label));
    body.appendChild(el('span', null, desc));
    btn.appendChild(body);
    btn.onclick = () => selectStyle(value);
    grid.appendChild(btn);
  }
  selectStyle(selectedStyle);
}
function selectStyle(value) {
  selectedStyle = value;
  document.querySelectorAll('.style-card').forEach(c => {
    const on = c.dataset.style === value;
    c.classList.toggle('selected', on);
    c.setAttribute('aria-checked', on);
  });
}

function buildAspects() {
  const grid = $('aspectGrid');
  grid.replaceChildren();
  for (const [value, label] of [['16:9', '16:9 · YouTube'], ['9:16', '9:16 · Reels'], ['1:1', '1:1 · Feed']]) {
    const btn = el('button', 'aspect-card');
    btn.type = 'button';
    btn.dataset.aspect = value;
    btn.setAttribute('role', 'radio');
    btn.appendChild(el('span', 'frame'));
    btn.appendChild(el('span', null, label));
    btn.onclick = () => selectAspect(value);
    grid.appendChild(btn);
  }
  selectAspect(selectedAspect);
}
function selectAspect(value) {
  selectedAspect = value;
  document.querySelectorAll('.aspect-card').forEach(c => {
    const on = c.dataset.aspect === value;
    c.classList.toggle('selected', on);
    c.setAttribute('aria-checked', on);
  });
}

function updateDuration() {
  const minutes = DURATIONS[Number($('durationRange').value)];
  const seconds = Math.round(minutes * 60);
  const scenes = Math.max(1, Math.round(seconds / 6));
  $('durationLabel').textContent = minutes < 1 ? '30 segundos (teste)' : minutes + ' minutos';
  $('durationEstimate').textContent =
    '≈ ' + scenes + ' cenas de ~6s, geradas uma a uma e montadas automaticamente.' +
    (minutes < 1 ? ' Modo teste pra validar o fluxo.' : '');
}
$('durationRange').addEventListener('input', () => { updateDuration(); updateCostEstimate(); });

async function updateCostEstimate() {
  const box = $('costEstimate');
  if (!box) return;
  if ($('engine').value === 'local_preview') {
    box.textContent = 'Previz local: custo de GPU US$ 0.';
    return;
  }
  try {
    const est = await api('/api/estimate', {
      method: 'POST',
      body: JSON.stringify({
        duration_minutes: DURATIONS[Number($('durationRange').value)],
        preset: $('preset').value, gpu: $('gpu').value, workers: 1,
      }),
    });
    box.textContent = 'Estimativa GPU: ~US$ ' + est.estimated_usd.toFixed(2) +
      ' (' + est.scenes + ' cenas × ~' + Math.round(est.seconds_per_scene / 60 * 10) / 10 +
      ' min, ' + est.gpu_label + ', ~' + est.wall_minutes + ' min de parede). ' + est.note;
  } catch (e) { box.textContent = ''; }
}
['preset', 'gpu', 'engine'].forEach(id => $(id).addEventListener('change', updateCostEstimate));

function updateEngineHint() {
  $('engineHint').textContent = ENGINE_HINT[$('engine').value] || '';
}
$('engine').addEventListener('change', updateEngineHint);

/* ---------- personagens dinâmicos ---------- */
let charSeq = 0;
function charField(labelText, key, value, placeholder) {
  const wrap = el('div', 'field');
  const id = 'char-' + (++charSeq) + '-' + key;
  const label = el('label', null, labelText);
  label.htmlFor = id;
  const input = el('input');
  input.id = id;
  input.dataset.key = key;
  input.value = value || '';
  if (placeholder) input.placeholder = placeholder;
  wrap.append(label, input);
  return wrap;
}
function addCharacter(data = {}) {
  const card = el('div', 'char-card');
  const head = el('div', 'char-head');
  const dot = el('span', 'char-dot');
  dot.style.background = data.color || '#ffaa3c';
  const namePreview = el('strong', null, data.name || 'Novo personagem');
  const remove = el('button', 'btn ghost small-btn', 'Remover');
  remove.type = 'button';
  remove.onclick = () => card.remove();
  head.append(dot, namePreview, remove);

  const grid = el('div', 'char-grid');
  grid.append(
    charField('Nome', 'name', data.name, 'Caio'),
    charField('Papel', 'role', data.role, 'protagonista'),
    charField('Idade visual', 'age_visual', data.age_visual, '23 anos'),
    charField('Aparência', 'appearance', data.appearance, 'pele, traços, marcas…'),
    charField('Cabelo', 'hair', data.hair, 'castanho ondulado bagunçado'),
    charField('Figurino fixo', 'wardrobe', data.wardrobe, 'moletom bordô, colar…'),
    charField('Personalidade', 'personality', data.personality, 'impulsivo, leal…'),
  );
  const voiceWrap = el('div', 'field');
  const voiceId = 'char-' + (++charSeq) + '-voice';
  const voiceLabel = el('label', null, 'Voz');
  voiceLabel.htmlFor = voiceId;
  const voice = el('select');
  voice.id = voiceId;
  voice.dataset.key = 'voice';
  for (const [v, label] of VOICES) {
    const opt = el('option', null, label);
    opt.value = v;
    voice.appendChild(opt);
  }
  voice.value = VOICES.some(v => v[0] === data.voice) ? data.voice : 'narrador_ptbr';
  voiceWrap.append(voiceLabel, voice);

  const colorWrap = el('div', 'field');
  const colorId = 'char-' + (++charSeq) + '-color';
  const colorLabel = el('label', null, 'Cor de identidade');
  colorLabel.htmlFor = colorId;
  const color = el('input');
  color.type = 'color';
  color.id = colorId;
  color.dataset.key = 'color';
  color.value = /^#[0-9a-f]{6}$/i.test(data.color || '') ? data.color : '#ffaa3c';
  color.addEventListener('input', () => { dot.style.background = color.value; });
  colorWrap.append(colorLabel, color);
  grid.append(voiceWrap, colorWrap);

  const nameInput = grid.querySelector('[data-key="name"]');
  nameInput.addEventListener('input', () => {
    namePreview.textContent = nameInput.value.trim() || 'Novo personagem';
  });

  card.append(head, grid);
  $('charactersList').appendChild(card);
  return card;
}
$('addCharBtn').onclick = () => {
  const card = addCharacter();
  card.querySelector('[data-key="name"]').focus();
};
function collectCharacters() {
  const out = [];
  document.querySelectorAll('#charactersList .char-card').forEach(card => {
    const c = {};
    card.querySelectorAll('[data-key]').forEach(input => { c[input.dataset.key] = input.value.trim(); });
    if (c.name) out.push(c);
  });
  return out;
}

/* ---------- criar produção ---------- */
$('createForm').onsubmit = async e => {
  e.preventDefault();
  const title = $('title').value.trim();
  const idea = $('idea').value.trim();
  if (!title || !idea) {
    toast('Dê um título e descreva a ideia pra equipe começar.', 'error');
    $(!title ? 'title' : 'idea').focus();
    return;
  }
  const btn = $('generateBtn');
  btn.disabled = true;
  btn.textContent = 'Criando projeto e colocando na fila…';
  try {
    const project = await api('/api/projects', {
      method: 'POST',
      body: JSON.stringify({ title, idea, style: selectedStyle, aspect: selectedAspect }),
    });
    for (const c of collectCharacters()) {
      await api('/api/projects/' + project.id + '/characters', {
        method: 'POST',
        body: JSON.stringify({
          name: c.name, role: c.role || 'personagem', age_visual: c.age_visual,
          appearance: c.appearance, hair: c.hair, wardrobe: c.wardrobe,
          personality: c.personality, voice: c.voice || 'narrador_ptbr', color: c.color,
        }),
      });
    }
    const prod = await api('/api/projects/' + project.id + '/productions', {
      method: 'POST',
      body: JSON.stringify({
        title, idea, script: $('script').value,
        style: selectedStyle, aspect: selectedAspect,
        duration_minutes: DURATIONS[Number($('durationRange').value)],
        engine: $('engine').value, preset: $('preset').value,
        gpu: $('gpu').value, use_keyframe: $('useKeyframe').checked,
        subtitle_style: $('subtitlePreset').value
          ? { preset: $('subtitlePreset').value, enabled: true } : {},
        opening_title: $('openingTitle').value.trim(),
        final_cta: $('finalCta').value.trim(),
      }),
    });
    toast('Produção "' + title + '" na fila. A equipe já está trabalhando.', 'success');
    showView('productions');
    await loadProductions();
    openProduction(prod.id);
  } catch (err) {
    toast('Não deu pra criar: ' + err.message, 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Gerar vídeo';
  }
};

/* ---------- produções ---------- */
const fmtMinutes = seconds => {
  const m = seconds / 60;
  return (Math.round(m * 10) / 10).toString().replace('.', ',');
};
async function loadProductions() {
  if (!token) return;
  const list = await api('/api/productions').catch(() => null);
  if (!list) return;
  productionsCache = list;
  $('navProdCount').textContent = list.length;
  $('statTotal').textContent = list.length;
  $('statDone').textContent = list.filter(p => p.status === 'done').length;
  $('statRunning').textContent =
    list.filter(p => ['queued', 'planning', 'running', 'assembling'].includes(p.status)).length;
  const doneSeconds = list.filter(p => p.status === 'done')
    .reduce((sum, p) => sum + (p.duration_seconds || 0), 0);
  $('statMinutes').textContent = fmtMinutes(doneSeconds);

  const box = $('productionList');
  box.replaceChildren();
  if (!list.length) {
    const empty = el('div', 'empty');
    empty.appendChild(el('p', null, 'Nenhuma produção ainda.'));
    const go = el('button', 'btn primary', 'Criar a primeira no Estúdio');
    go.type = 'button';
    go.onclick = () => showView('studio');
    empty.appendChild(go);
    box.appendChild(empty);
    return;
  }
  for (const p of list) {
    const item = el('button', 'prod-item' + (p.id === currentId ? ' selected' : ''));
    item.type = 'button';
    item.appendChild(el('span', 'prod-thumb', (p.title || 'B').trim().charAt(0).toUpperCase()));
    const info = el('span', 'prod-info');
    info.appendChild(el('strong', null, p.title));
    info.appendChild(el('span', null,
      fmtMinutes(p.duration_seconds) + ' min · ' + (STYLE_LABEL[p.style] || p.style) +
      ' · ' + p.aspect + ' · ' + (ENGINE_LABEL[p.engine] || p.engine) +
      (p.created_at ? ' · ' + p.created_at.slice(0, 10).split('-').reverse().join('/') : '')));
    item.appendChild(info);
    const prog = el('span', 'prod-progress');
    prog.appendChild(el('span', 'muted small', (p.progress || 0) + '%'));
    const bar = el('span', 'mini-bar');
    const fill = el('i');
    fill.style.width = Math.min(100, p.progress || 0) + '%';
    bar.appendChild(fill);
    prog.appendChild(bar);
    item.appendChild(prog);
    item.appendChild(el('span', 'badge ' + p.status, statusLabel(p.status)));
    item.onclick = () => openProduction(p.id);
    box.appendChild(item);
  }
}

function openProduction(id) {
  currentId = id;
  playerKey = '';
  clearInterval(pollTimer);
  document.querySelectorAll('.prod-item').forEach((item, i) =>
    item.classList.toggle('selected', productionsCache[i] && productionsCache[i].id === id));
  refreshDetail();
  pollTimer = setInterval(refreshDetail, 3000);
  $('detail').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function refreshDetail() {
  if (!currentId || !token) return;
  const p = await api('/api/productions/' + currentId).catch(() => null);
  if (!p) return;
  $('detail').classList.remove('hidden');
  $('detailTitle').textContent = p.title;
  $('detailMeta').textContent =
    fmtMinutes(p.duration_seconds) + ' min · ' + (STYLE_LABEL[p.style] || p.style) +
    ' · ' + p.aspect + ' · motor ' + (ENGINE_LABEL[p.engine] || p.engine) +
    ' · ' + (p.scenes ? p.scenes.length : 0) + ' cenas';
  const badge = $('detailBadge');
  badge.className = 'badge ' + p.status;
  badge.textContent = statusLabel(p.status);
  const progress = Math.min(100, p.progress || 0);
  $('progressBar').style.width = progress + '%';
  $('progressWrap').setAttribute('aria-valuenow', progress);
  $('detailStage').textContent =
    (p.stage || statusLabel(p.status)) + ' · ' + progress + '%' +
    (p.error ? ' · Erro: ' + p.error : '');

  const retry = $('retryBtn');
  retry.classList.toggle('hidden', p.status !== 'failed');
  retry.onclick = async () => {
    retry.disabled = true;
    try {
      await api('/api/productions/' + p.id + '/retry', { method: 'POST' });
      toast('Produção retomada de onde parou.', 'success');
      openProduction(p.id);
    } catch (err) { toast(err.message, 'error'); }
    retry.disabled = false;
  };

  const ready = p.status === 'done' && p.video_url;
  $('player').classList.toggle('hidden', !ready);
  $('downloadBtn').classList.toggle('hidden', !ready);
  $('shareBtn').classList.toggle('hidden', !ready);
  $('srtBtn').classList.toggle('hidden', !ready);
  if (ready) {
    const key = p.id + ':' + (p.updated_at || '');
    if (playerKey !== key) {
      playerKey = key;
      blobUrl(p.video_url)
        .then(url => { if (playerKey === key) $('player').src = url; })
        .catch(err => toast(err.message, 'error'));
    }
    $('downloadBtn').onclick = () => download(p.video_url, p.title + '.mp4');
    $('shareBtn').onclick = () => shareVideo(p);
    $('srtBtn').onclick = () => download('/api/productions/' + p.id + '/subtitles', 'legendas.srt');
  }

  $('qc').textContent = p.qc
    ? 'Controle de qualidade: ' + p.qc.duration_seconds + 's (alvo ' + p.qc.target_seconds +
      's) · ' + p.qc.width + '×' + p.qc.height + ' · ' + p.qc.file_size_mb + ' MB · cenas ' +
      p.qc.scenes_done + '/' + p.qc.scenes_total +
      (p.qc.issues && p.qc.issues.length ? ' · avisos: ' + p.qc.issues.join('; ') : ' · sem problemas')
    : '';

  renderEditor(p);
  loadCaptionPanel(p);

  const grid = $('sceneGrid');
  grid.replaceChildren();
  for (const s of p.scenes || []) {
    const card = el('div', 'scene');
    if (s.keyframe_url) {
      const img = el('img');
      img.alt = 'Quadro-chave da cena ' + (s.idx + 1);
      img.loading = 'lazy';
      const cacheKey = s.id + ':' + s.seed;
      if (keyframeCache.has(cacheKey)) {
        img.src = keyframeCache.get(cacheKey);
      } else {
        blobUrl(s.keyframe_url)
          .then(url => { keyframeCache.set(cacheKey, url); img.src = url; })
          .catch(() => img.replaceWith(el('div', 'no-frame', 'sem quadro-chave')));
      }
      card.appendChild(img);
    } else {
      card.appendChild(el('div', 'no-frame', 'gerando quadro…'));
    }
    const body = el('div', 'body');
    body.appendChild(el('strong', null, (s.idx + 1) + '. ' + (s.title || 'Cena')));
    const meta = el('div');
    meta.appendChild(el('span', 'badge ' + s.status, statusLabel(s.status)));
    meta.appendChild(el('span', 'muted', ' ' + s.duration_seconds + 's' +
      (s.character_names && s.character_names.length ? ' · ' + s.character_names.join(', ') : '')));
    body.appendChild(meta);
    if (s.location) body.appendChild(el('div', 'loc', s.location));
    if (s.dialogue) body.appendChild(el('p', 'dialogue', '“' + s.dialogue + '”'));
    if (s.error) body.appendChild(el('p', 'msg', s.error));
    const regen = el('button', 'btn ghost small-btn', 'Regenerar cena');
    regen.type = 'button';
    regen.onclick = async () => {
      regen.disabled = true;
      try {
        await api('/api/productions/' + p.id + '/scenes/' + s.id + '/regenerate', { method: 'POST' });
        keyframeCache.delete(s.id + ':' + s.seed);
        toast('Cena ' + (s.idx + 1) + ' regenerando com nova semente.', 'success');
        openProduction(p.id);
      } catch (err) { toast(err.message, 'error'); regen.disabled = false; }
    };
    body.appendChild(regen);
    card.appendChild(body);
    grid.appendChild(card);
  }
  if (!(p.scenes || []).length) {
    grid.appendChild(el('p', 'muted', 'As cenas aparecem aqui quando o Diretor terminar o planejamento.'));
  }

  const events = $('events');
  events.replaceChildren();
  for (const ev of p.events || []) {
    const li = el('li');
    li.appendChild(el('b', null, ev.agent + ': '));
    li.appendChild(document.createTextNode(ev.message));
    events.appendChild(li);
  }
  events.scrollTop = events.scrollHeight;

  if (['done', 'failed'].includes(p.status)) {
    clearInterval(pollTimer);
    loadProductions();
  }
}

async function download(path, filename) {
  try {
    const a = el('a');
    a.href = await blobUrl(path);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } catch (err) { toast(err.message, 'error'); }
}

/* ---------- editor de timeline ---------- */
async function renderEditor(p) {
  const ready = p.status === 'done' && (p.scenes || []).length;
  $('editor').classList.toggle('hidden', !ready);
  if (!ready) return;
  const sig = p.id + ':' + p.updated_at + ':' + p.scenes.map(s => s.duration_seconds + s.origin).join(',');
  if (sig === editorSignature) return;
  editorSignature = sig;
  const tl = await api('/api/productions/' + p.id + '/timeline').catch(() => null);
  if (!tl) return;
  editorTimeline = tl;
  const box = $('timeline');
  box.querySelectorAll('.tl-scene').forEach(n => n.remove());
  for (const s of tl.scenes) {
    const btn = el('button', 'tl-scene' + (s.origin === 'stock_video' ? ' stock' : ''));
    btn.type = 'button';
    btn.style.flex = Math.max(s.duration, 0.5) + ' 1 0';
    btn.setAttribute('role', 'option');
    btn.title = 'Cena ' + (s.idx + 1) + ' · ' + s.duration + 's · ' +
      (s.origin === 'stock_video' ? 'vídeo de banco' : 'gerada');
    if (s.keyframe_url) {
      const img = el('img'); img.alt = '';
      const cacheKey = s.scene_id + ':tl';
      if (keyframeCache.has(cacheKey)) img.src = keyframeCache.get(cacheKey);
      else blobUrl(s.keyframe_url).then(url => { keyframeCache.set(cacheKey, url); img.src = url; }).catch(() => {});
      btn.appendChild(img);
    }
    btn.appendChild(el('span', 'tl-label', (s.idx + 1) + ' · ' + s.duration + 's'));
    btn.onclick = ev => { ev.stopPropagation(); selectEditorScene(s); };
    box.appendChild(btn);
  }
  $('timelineInfo').textContent = 'Duração total: ' + tl.total_duration + 's · ' +
    tl.scenes.length + ' cenas. Clique numa cena para trocar por vídeo de banco.';
  box.onclick = ev => {
    const rect = box.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (ev.clientX - rect.left) / rect.width));
    const player = $('player');
    if (player.duration) { player.currentTime = ratio * player.duration; player.play().catch(() => {}); }
  };
  const player = $('player');
  player.ontimeupdate = () => {
    if (!player.duration) return;
    $('playhead').style.left = (100 * player.currentTime / player.duration) + '%';
  };
  if (editorSceneId) {
    const current = tl.scenes.find(s => s.scene_id === editorSceneId);
    if (current) selectEditorScene(current, true);
  }
}

function selectEditorScene(s, keepPanel) {
  editorSceneId = s.scene_id;
  document.querySelectorAll('.tl-scene').forEach((n, i) =>
    n.classList.toggle('selected', editorTimeline.scenes[i].scene_id === s.scene_id));
  const detail = $('sceneDetail');
  detail.classList.remove('hidden');
  detail.replaceChildren();
  detail.appendChild(el('strong', null, 'Cena ' + (s.idx + 1) + ' — ' + (s.title || 'sem título')));
  detail.appendChild(el('div', 'muted small',
    s.start + 's → ' + s.end + 's · duração ' + s.duration + 's · origem: ' +
    (s.origin === 'stock_video' ? 'vídeo de banco livre' : 'gerada pelo Beyond') +
    (s.location ? ' · ' + s.location : '')));
  if (s.dialogue || s.narration) detail.appendChild(el('p', 'dialogue', '“' + (s.dialogue || s.narration) + '”'));
  if (s.prompt) detail.appendChild(el('p', 'muted small', 'Prompt: ' + s.prompt));
  if (s.origin_meta) detail.appendChild(el('p', 'muted small',
    'Banco: ' + (s.origin_meta.title || '') + ' · ' + (s.origin_meta.creator || '') +
    ' · ' + (s.origin_meta.license || '') + ' · recorte de ' + s.origin_meta.in_point +
    's por ' + s.origin_meta.duration + 's'));
  $('replacePanel').classList.remove('hidden');
  $('restoreBtn').classList.toggle('hidden', !s.can_restore);
  const player = $('player');
  if (!keepPanel && player.duration) player.currentTime = s.start;
  updateReplaceSummary(s);
}

function updateReplaceSummary(scene) {
  const s = scene || (editorTimeline && editorTimeline.scenes.find(x => x.scene_id === editorSceneId));
  if (!s) return;
  const dur = parseFloat($('replaceDuration').value);
  $('replaceDurationLabel').textContent = dur + 's';
  const total = editorTimeline.total_duration - s.duration + dur;
  $('replaceSummary').textContent = editorVideo
    ? 'Pronto para substituir: cena ' + (s.idx + 1) + ' (' + s.duration + 's) sai; entra recorte de "' +
      editorVideo.title + '" começando aos ' + $('inPoint').value + 's, com ' + dur +
      's. Novo total do vídeo: ' + total.toFixed(1) + 's. Narração/trilha mantidas; legendas deslocam.'
    : 'Escolha um vídeo do banco acima para liberar a substituição.';
  $('replaceBtn').disabled = !editorVideo;
}

$('editorSearchForm').addEventListener('submit', async ev => {
  ev.preventDefault();
  const q = $('editorQuery').value.trim() || 'ocean waves';
  $('editorSearchBtn').disabled = true;
  $('editorSearchMsg').textContent = 'Buscando vídeos livres…';
  try {
    const data = await api('/api/editor/stock-videos?q=' + encodeURIComponent(q) + '&limit=12');
    const box = $('editorResults');
    box.replaceChildren();
    for (const v of data.results || []) {
      const card = el('div', 'stock-card');
      if (v.thumb) { const img = el('img'); img.src = v.thumb; img.alt = ''; img.loading = 'lazy'; card.appendChild(img); }
      const body = el('div', 'body');
      body.appendChild(el('strong', null, v.title));
      body.appendChild(el('div', 'muted small',
        v.source + ' · ' + v.license + (v.duration ? ' · ' + Math.round(v.duration) + 's' : '') +
        (v.width ? ' · ' + v.width + '×' + v.height : '') + ' · ' + (v.creator || '')));
      const use = el('button', 'btn ghost small-btn', 'Usar este vídeo');
      use.type = 'button';
      use.onclick = () => {
        editorVideo = v;
        $('trimPanel').classList.remove('hidden');
        const preview = $('trimPreview');
        preview.src = v.url;
        $('inPoint').value = 0;
        $('trimMeta').textContent = v.title + ' — ' + v.source + ', ' + v.license +
          (v.duration ? ', ' + Math.round(v.duration) + 's no total' : '') +
          '. Defina o início do recorte e a duração; o áudio do banco será removido.';
        updateReplaceSummary();
        $('trimPanel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      };
      body.appendChild(use);
      card.appendChild(body);
      box.appendChild(card);
    }
    $('editorSearchMsg').textContent = (data.results || []).length
      ? data.results.length + ' vídeos livres encontrados. Confira a licença e credite o autor ao publicar.'
      : 'Nenhum vídeo encontrado — tente termos em inglês (ex.: city night, forest river).';
  } catch (err) {
    $('editorSearchMsg').textContent = 'Erro na busca: ' + err.message;
  }
  $('editorSearchBtn').disabled = false;
});

$('replaceDuration').addEventListener('input', () => updateReplaceSummary());
$('inPoint').addEventListener('input', () => updateReplaceSummary());
$('previewTrimBtn').onclick = () => {
  const preview = $('trimPreview');
  const start = parseFloat($('inPoint').value) || 0;
  const dur = parseFloat($('replaceDuration').value);
  preview.currentTime = start;
  preview.play().catch(() => {});
  const stop = () => {
    if (preview.currentTime >= start + dur) { preview.pause(); preview.removeEventListener('timeupdate', stop); }
  };
  preview.addEventListener('timeupdate', stop);
};
$('replaceBtn').onclick = async () => {
  if (!editorVideo || !editorSceneId || !currentId) return;
  $('replaceBtn').disabled = true;
  try {
    await api('/api/productions/' + currentId + '/scenes/' + editorSceneId + '/replace', {
      method: 'POST',
      body: JSON.stringify({
        video_url: editorVideo.url,
        in_point: parseFloat($('inPoint').value) || 0,
        duration: parseFloat($('replaceDuration').value),
        title: editorVideo.title, creator: editorVideo.creator || '',
        license: editorVideo.license || '', source: editorVideo.source || '',
        page: editorVideo.page || '',
      }),
    });
    toast('Substituindo cena e re-renderizando… acompanhe no diário.', 'success');
    editorSignature = '';
    clearInterval(pollTimer);
    pollTimer = setInterval(refreshDetail, 3000);
    refreshDetail();
  } catch (err) { toast(err.message, 'error'); }
  $('replaceBtn').disabled = false;
};
$('restoreBtn').onclick = async () => {
  if (!editorSceneId || !currentId) return;
  try {
    await api('/api/productions/' + currentId + '/scenes/' + editorSceneId + '/restore', { method: 'POST' });
    toast('Restaurando a cena original…', 'success');
    editorSignature = '';
    clearInterval(pollTimer);
    pollTimer = setInterval(refreshDetail, 3000);
    refreshDetail();
  } catch (err) { toast(err.message, 'error'); }
};

/* ---------- modelos ---------- */
async function loadModels() {
  const data = await api('/api/models').catch(() => null);
  if (!data) return;
  $('navModelCount').textContent = data.available + '/' + data.total;
  $('modelsSummary').textContent =
    data.available + ' de ' + data.total + ' modelos ligados nesta máquina' +
    (data.video_fallback_chain && data.video_fallback_chain.length
      ? ' · cadeia de vídeo automática: ' +
        data.video_fallback_chain.map(e => ENGINE_LABEL[e] || e).join(' → ')
      : '');
  const groups = $('modelGroups');
  groups.replaceChildren();
  const byStage = new Map();
  for (const m of data.models) {
    if (!byStage.has(m.stage)) byStage.set(m.stage, []);
    byStage.get(m.stage).push(m);
  }
  for (const [stage, models] of byStage) {
    const section = el('section', 'model-group');
    section.appendChild(el('h3', 'section-title', STAGE_LABEL[stage] || stage));
    const grid = el('div', 'model-grid');
    for (const m of models) {
      const card = el('article', 'card model-card');
      const head = el('div', 'm-head');
      head.appendChild(el('h4', null, m.name));
      head.appendChild(el('span', 'badge ' + (m.available ? 'done' : ''),
        m.available ? 'ligado' : 'aguardando setup'));
      card.appendChild(head);
      if (m.license) card.appendChild(el('p', 'license', m.license));
      if (m.role) card.appendChild(el('p', null, m.role));
      if (m.detail) card.appendChild(el('p', 'detail-line', m.detail));
      if (m.hardware) card.appendChild(el('p', 'detail-line', m.hardware));
      grid.appendChild(card);
    }
    section.appendChild(grid);
    groups.appendChild(section);
  }
}

/* ---------- bancos livres ---------- */
const STOCK_CHIPS = ['fire city night', 'meteor shower sky', 'corridor hotel',
  'forest fog', 'ocean waves', 'lofi piano', 'rain window', 'desert road'];
function buildStockChips() {
  const box = $('stockChips');
  box.replaceChildren();
  for (const q of STOCK_CHIPS) {
    const chip = el('button', 'chip', q);
    chip.type = 'button';
    chip.onclick = () => { $('stockQuery').value = q; searchStock(); };
    box.appendChild(chip);
  }
}
document.querySelectorAll('.seg').forEach(btn => {
  btn.onclick = () => {
    stockType = btn.dataset.type;
    document.querySelectorAll('.seg').forEach(b => {
      const on = b === btn;
      b.classList.toggle('active', on);
      b.setAttribute('aria-checked', on);
    });
  };
});
$('stockForm').onsubmit = e => { e.preventDefault(); searchStock(); };

async function searchStock() {
  const q = $('stockQuery').value.trim() || 'cinematic city night';
  $('stockBtn').disabled = true;
  $('stockMsg').textContent = 'Buscando nos bancos livres…';
  $('stockResults').replaceChildren();
  try {
    const data = await api('/api/stock/search?type=' + encodeURIComponent(stockType) +
      '&q=' + encodeURIComponent(q) + '&limit=12');
    const results = data.results || [];
    $('stockMsg').textContent = results.length
      ? results.length + ' resultado(s) para "' + q + '". Confira a licença antes de publicar.'
      : 'Nada encontrado para "' + q + '". Tente termos em inglês.';
    const grid = $('stockResults');
    for (const r of results) {
      const card = el('article', 'stock-card');
      if (r.thumb) {
        const img = el('img');
        img.src = r.thumb;
        img.alt = r.title || 'Arquivo de banco livre';
        img.loading = 'lazy';
        img.onerror = () => img.replaceWith(el('div', 'no-frame', '▤'));
        card.appendChild(img);
      } else {
        card.appendChild(el('div', 'no-frame', stockType === 'audio' ? '♪' : '▤'));
      }
      const body = el('div', 'body');
      body.appendChild(el('strong', null, (r.title || 'Sem título').slice(0, 80)));
      if (r.license) body.appendChild(el('span', 'badge done', r.license));
      body.appendChild(el('span', 'src',
        [r.source, r.creator].filter(Boolean).join(' · ')));
      if (r.url) {
        const link = el('a', null, 'Abrir arquivo ↗');
        link.href = r.url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        body.appendChild(link);
      }
      card.appendChild(body);
      grid.appendChild(card);
    }
  } catch (err) {
    $('stockMsg').textContent = 'Busca falhou: ' + err.message;
    toast(err.message, 'error');
  } finally {
    $('stockBtn').disabled = false;
  }
}

/* ---------- início ---------- */
buildPresets();
buildStyles();
buildAspects();
buildStockChips();
updateDuration();
updateEngineHint();
updateCostEstimate();
addCharacter({
  name: 'Caio', role: 'protagonista', age_visual: '23 anos',
  appearance: 'pele clara, cabelo castanho escuro ondulado bagunçado, barba leve, argolas pequenas',
  hair: 'castanho escuro ondulado', wardrobe: 'moletom bordô com zíper, colar de crânio de carneiro',
  personality: 'impulsivo, leal, coração quente', voice: 'pm_alex', color: '#b03050',
});
setAuthMode('login');
showApp();


/* ---------- legendas animadas + textos na tela ---------- */
let captionCatalog = null;
let captionLoadedFor = '';
let screenTexts = [];

async function ensureCaptionCatalog() {
  if (captionCatalog) return captionCatalog;
  captionCatalog = await api('/api/subtitle-presets');
  const presetSel = $('capPreset');
  presetSel.replaceChildren();
  for (const pr of captionCatalog.presets) {
    const opt = el('option', null, pr.label);
    opt.value = pr.id;
    presetSel.appendChild(opt);
  }
  const fontSel = $('capFont');
  fontSel.replaceChildren();
  for (const f of captionCatalog.fonts) {
    const opt = el('option', null, f.label);
    opt.value = f.family;
    fontSel.appendChild(opt);
  }
  return captionCatalog;
}

function captionStyleFromForm() {
  return {
    preset: $('capPreset').value, font: $('capFont').value,
    size: Number($('capSize').value), color: $('capColor').value,
    highlight: $('capHighlight').value,
    outline_color: $('capOutlineColor').value,
    outline: Number($('capOutline').value),
    shadow: Number($('capShadow').value),
    position: $('capPosition').value,
    margin_v: Number($('capMargin').value),
    speed: Number($('capSpeed').value),
    animation: $('capAnimation').checked,
    enabled: $('capEnabled').checked,
  };
}

function applyStyleToForm(style) {
  $('capPreset').value = style.preset;
  $('capFont').value = style.font;
  $('capSize').value = style.size;
  $('capColor').value = style.color;
  $('capHighlight').value = style.highlight;
  $('capOutlineColor').value = style.outline_color;
  $('capOutline').value = style.outline;
  $('capShadow').value = style.shadow;
  $('capPosition').value = style.position;
  $('capMargin').value = style.margin_v;
  $('capSpeed').value = style.speed;
  $('capAnimation').checked = style.animation !== false;
  $('capEnabled').checked = style.enabled !== false;
  updateCaptionPreview();
}

function updateCaptionPreview() {
  const box = $('captionPreview');
  if (!$('capEnabled').checked) { box.classList.add('hidden'); return; }
  const st = captionStyleFromForm();
  const sample = st.preset === 'bold_viral' || st.preset === 'neon_caixa'
    ? 'NUNCA DESAFIE UM ARIANO' : 'A chama que acompanha você';
  box.replaceChildren();
  const words = sample.split(' ');
  words.forEach((w, i) => {
    const span = el('span', null, w + ' ');
    if (i === Math.floor(words.length / 2)) span.style.color = st.highlight;
    box.appendChild(span);
  });
  box.style.fontFamily = "'" + st.font + "', sans-serif";
  box.style.fontSize = Math.max(14, st.size * 0.55) + 'px';
  box.style.color = st.color;
  box.style.top = st.position === 'top' ? '6%' : st.position === 'center' ? '44%' : 'auto';
  box.style.bottom = st.position === 'bottom' ? '10%' : 'auto';
  box.style.background = st.preset === 'neon_caixa' ? 'rgba(0,20,28,.55)' : 'transparent';
  box.classList.remove('hidden');
}

function renderScreenTexts() {
  const list = $('screenTextsList');
  list.replaceChildren();
  screenTexts.forEach((item, i) => {
    const row = el('div', 'screen-text-row');
    row.appendChild(el('span', null,
      '"' + item.text + '" · ' + item.start + 's→' + item.end + 's · ' + item.position));
    const del = el('button', 'btn ghost small-btn', 'Remover');
    del.type = 'button';
    del.onclick = () => { screenTexts.splice(i, 1); renderScreenTexts(); };
    row.appendChild(del);
    list.appendChild(row);
  });
  if (!screenTexts.length) {
    list.appendChild(el('p', 'muted small',
      'Nenhum texto livre. Adicione título, nome de personagem ou CTA com tempo de entrada e saída.'));
  }
}

async function loadCaptionPanel(p) {
  if (!p || p.status !== 'done' || captionLoadedFor === p.id) return;
  captionLoadedFor = p.id;
  try {
    await ensureCaptionCatalog();
    const data = await api('/api/productions/' + p.id + '/subtitle-style');
    applyStyleToForm(data.style);
    screenTexts = data.screen_texts || [];
    $('capOpening').value = data.opening_title || '';
    $('capCta').value = data.final_cta || '';
    renderScreenTexts();
  } catch (err) {
    $('capMsg').textContent = 'Erro ao carregar legendas: ' + err.message;
  }
}

['capPreset', 'capFont', 'capSize', 'capColor', 'capHighlight',
 'capOutlineColor', 'capOutline', 'capShadow', 'capPosition', 'capMargin',
 'capSpeed', 'capAnimation', 'capEnabled'].forEach(id => {
  $(id).addEventListener('input', () => {
    if (id === 'capPreset' && captionCatalog) {
      const preset = captionCatalog.presets.find(pr => pr.id === $('capPreset').value);
      if (preset) applyStyleToForm({ ...preset.defaults, enabled: $('capEnabled').checked });
    }
    updateCaptionPreview();
  });
});

$('stAddBtn').addEventListener('click', () => {
  const text = $('stText').value.trim();
  if (!text) { toast('Escreva o texto primeiro.', 'error'); return; }
  screenTexts.push({
    text, start: Number($('stStart').value) || 0,
    end: Number($('stEnd').value) || 3,
    position: $('stPosition').value, preset: $('capPreset').value, kind: 'texto',
  });
  $('stText').value = '';
  renderScreenTexts();
});

$('capApplyBtn').addEventListener('click', async () => {
  if (!currentId) return;
  $('capApplyBtn').disabled = true;
  $('capMsg').textContent = 'Aplicando e re-renderizando…';
  try {
    const data = await api('/api/productions/' + currentId + '/subtitle-style', {
      method: 'PUT',
      body: JSON.stringify({
        style: captionStyleFromForm(), screen_texts: screenTexts,
        opening_title: $('capOpening').value.trim(),
        final_cta: $('capCta').value.trim(), apply: true,
      }),
    });
    $('capMsg').textContent = data.status === 'rendering'
      ? 'Re-renderizando com o novo estilo — acompanhe no diário.'
      : 'Estilo salvo.';
    editorSignature = '';
    captionLoadedFor = '';
    openProduction(currentId);
  } catch (err) {
    $('capMsg').textContent = 'Erro: ' + err.message;
  } finally {
    $('capApplyBtn').disabled = false;
  }
});

/* ---------- compartilhar vídeo (Web Share API) ---------- */
async function shareVideo(p) {
  try {
    const r = await fetch(p.video_url,
      { headers: { Authorization: 'Bearer ' + token } });
    const blob = await r.blob();
    const file = new File([blob], p.title + '.mp4', { type: 'video/mp4' });
    if (navigator.canShare && navigator.canShare({ files: [file] })) {
      await navigator.share({ title: p.title, files: [file] });
    } else if (navigator.share) {
      await navigator.share({ title: p.title, text: p.title });
    } else {
      download(p.video_url, p.title + '.mp4');
      toast('Compartilhar não suportado aqui; baixando o MP4.');
    }
  } catch (e) {
    if (e.name !== 'AbortError') toast('Erro ao compartilhar: ' + e.message, 'error');
  }
}

/* ---------- GPU RunPod: ligar/desligar + auxiliar de etapas ---------- */
let gpuStatus = null, gpuStatusAt = 0, gpuTimer = null, gpuBusy = false;
const GPU_STEP_ORDER = ['creating', 'starting', 'installing',
                        'downloading_models', 'ready'];

async function gpuApi(path, opts) {
  // retry curto em 502/rede (túnel oscilando), igual ao app Android
  let lastErr;
  for (let i = 0; i < 5; i++) {
    try { return await api(path, opts); }
    catch (e) {
      lastErr = e;
      if (!/502|503|fetch|network/i.test(e.message)) throw e;
      $('gpuDetail').textContent =
        'Conexão caiu, tentando de novo (' + (i + 2) + '/5)…';
      await new Promise(r => setTimeout(r, 3000));
    }
  }
  throw lastErr;
}

async function refreshGpu() {
  if (!token) return;
  try {
    gpuStatus = await gpuApi('/api/gpu/status');
    gpuStatusAt = Date.now();
  } catch (e) {
    $('gpuDetail').textContent = 'Sem conexão com o servidor: ' + e.message;
  }
  renderGpu();
}

function gpuTransitioning() {
  return gpuStatus && ['creating', 'starting', 'installing',
    'downloading_models'].includes(gpuStatus.stage);
}

function renderGpu() {
  const s = gpuStatus;
  if (!s) return;
  const price = s.price_usd_hour || 0.34;
  $('gpuTitle').textContent = 'GPU RunPod — ' + (s.gpu || 'RTX 4090 Community')
    + ' · US$ ' + price.toFixed(2) + '/h';
  const badge = $('gpuBadge');
  const labels = { ready: '🟢 pronta', starting: '🟡 ligando…',
    off: '⚪ desligada', error: '🔴 erro', no_key: '🔑 falta chave' };
  badge.textContent = labels[s.state] || s.state;
  $('gpuDetail').textContent = s.detail || s.stage_label || '';
  const stepIdx = GPU_STEP_ORDER.indexOf(s.stage);
  const showSteps = stepIdx >= 0 || s.state === 'error';
  $('gpuSteps').classList.toggle('hidden', !showSteps);
  document.querySelectorAll('#gpuSteps li').forEach((li, i) => {
    li.className = s.state === 'ready' || i < stepIdx ? 'done'
      : i === stepIdx ? (s.state === 'error' ? 'failed' : 'current') : '';
    li.textContent = (li.className === 'done' ? '✅ '
      : li.className === 'current' ? '▶ '
      : li.className === 'failed' ? '❌ ' : '○ ')
      + li.textContent.replace(/^[✅▶❌○]\s*/, '');
  });
  const pct = s.state === 'ready' ? 100 : s.progress_pct;
  $('gpuProgressWrap').classList.toggle('hidden', pct == null || !showSteps);
  if (pct != null) {
    $('gpuProgressBar').style.width = pct + '%';
    $('gpuProgressWrap').setAttribute('aria-valuenow', pct);
  }
  const btn = $('gpuToggleBtn');
  btn.disabled = gpuBusy || s.state === 'no_key';
  btn.classList.toggle('danger', s.state === 'ready' || gpuTransitioning());
  btn.textContent = gpuBusy ? 'Aguarde…'
    : s.state === 'ready' ? '🔴 DESLIGAR GPU'
    : gpuTransitioning() ? '🔴 DESLIGAR GPU (cancelar)'
    : s.state === 'error' ? '▶ Tentar ligar de novo'
    : '▶ LIGAR GPU (US$ ' + price.toFixed(2) + '/h)';
  $('gpuUseBtn').classList.toggle('hidden',
    !(s.state === 'ready' && s.pod_url));
  updateGpuTimer();
  clearInterval(gpuTimer);
  gpuTimer = setInterval(() => {
    updateGpuTimer();
    if (gpuTransitioning() && Date.now() - gpuStatusAt > 5000) refreshGpu();
  }, 1000);
}

function updateGpuTimer() {
  const s = gpuStatus;
  if (!s) return;
  const el = $('gpuTimer');
  const show = s.state === 'ready' || gpuTransitioning();
  el.classList.toggle('hidden', !show && s.balance_usd == null);
  const secs = (s.session_seconds || 0)
    + (show ? Math.floor((Date.now() - gpuStatusAt) / 1000) : 0);
  const cost = (s.session_cost_usd || 0)
    + Math.max(0, secs - (s.session_seconds || 0)) / 3600
      * (s.price_usd_hour || 0.34);
  const hh = String(Math.floor(secs / 3600)).padStart(2, '0');
  const mm = String(Math.floor(secs % 3600 / 60)).padStart(2, '0');
  const ss = String(secs % 60).padStart(2, '0');
  el.textContent = (show
    ? '⏱ ' + hh + ':' + mm + ':' + ss
      + ' · custo acumulado US$ ' + cost.toFixed(2) : '')
    + (s.balance_usd != null
      ? ' · saldo US$ ' + Number(s.balance_usd).toFixed(2) : '');
}

$('gpuRefreshBtn').addEventListener('click', refreshGpu);
$('gpuUseBtn').addEventListener('click', () => {
  if (gpuStatus && gpuStatus.pod_url) window.open(gpuStatus.pod_url, '_blank');
});
$('gpuToggleBtn').addEventListener('click', async () => {
  const s = gpuStatus || {};
  const turningOff = s.state === 'ready' || gpuTransitioning();
  const msg = turningOff
    ? 'Desligar a GPU? Para de cobrar na hora; volumes e modelos ficam salvos.'
    : 'Ligar a GPU? Vai começar a cobrar ~US$ 0,34/h (RTX 4090) até '
      + 'desligar. Sem GPU livre, liga uma reserva mais avançada '
      + '(até US$ 0,69/h) e o cartão mostra qual ligou.';
  if (!window.confirm(msg)) return;
  gpuBusy = true; renderGpu();
  try {
    const r = await gpuApi('/api/gpu/' + (turningOff ? 'stop' : 'start'),
                           { method: 'POST' });
    toast(r.detail || (turningOff ? 'GPU desligada.' : 'Ligando a GPU…'),
          r.ok === false ? 'error' : 'success');
  } catch (e) {
    toast('Erro: ' + e.message, 'error');
  } finally {
    gpuBusy = false;
    refreshGpu();
  }
});

/* ---------- PWA: service worker (instalável na tela inicial) ---------- */
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () =>
    navigator.serviceWorker.register('/sw.js').catch(() => {}));
}
