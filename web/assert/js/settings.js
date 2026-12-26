function updateChatBackend() {
  // 配置刷新/模型切换只更新模型信息，不能把当前会话已恢复的统计清空。
  const state = CURRENT_CHAT_SESSION
    ? CHAT_STATES.get(CURRENT_CHAT_SESSION) : null;
  if (state) {
    chatSyncState(state);
  } else {
    CHAT_CONTEXT_DATA = null;
    CHAT_USAGE = null;
    CHAT_SESSION_USAGE = null;
  }
  const c = selectedChatConfig($('#chatConfig').value);
  const remote = !!(c && ['ollama', 'openai', 'cli'].includes(c.backend));
  const sel = $('#chatThinking');
  if (sel) {
    const info = remote && c ? { ...(c.thinking || {}),
                                 reasoning_efforts: c.reasoning_efforts || null } : null;
    if (thinkingAvailable(info)) {
      fillThinkingSelect(sel, info);
      sel.disabled = false;
    } else {
      sel.innerHTML = '';
      sel.disabled = true;
    }
  }
  updateModelButton('chat');
  syncChatWebSearchButton(state);
  renderComposerPrimary('chat');
  updateChatContextMeter();
}

const PY = {
  chat:  { path: '', verified: false, info: null },
  train: { path: '', verified: false, info: null },
  srv:   { path: '', verified: false, info: null },
};
const PY_BTNS = { chat: [], srv: ['btnSrvStart'] };
let ENV_DETECTED = false;
let ENV_POLL = null;
let ENV_TERM = null;
let ENV_RAW_PENDING = '';
let ENV_TORCH_UNSUPPORTED = false;

function pyPass(info, needNumpy) {
  return !!(info && info.ok && info.torch && info.transformers && (!needNumpy || info.numpy));
}
function renderPy(page) {
  if (page === 'train') return Training.controls();
  const st = PY[page];
  const info = st.info;
  const ok = pyPass(info, false);
  const canStart = ok || !info;
  const running = {
    chat: !!chatAbort,
    srv: !$('#btnSrvStop').disabled,
  }[page];
  PY_BTNS[page].forEach(id => { $('#' + id).disabled = !canStart || running; });
  if (page === 'chat') renderComposerPrimary('chat');
  if (page === 'srv' && $('#btnSrvStart').textContent === '启动中…') {
    $('#btnSrvStart').disabled = true;
  }
}

let TORCH_CATEGORIES = [
  { id: 'cpu', label: 'CPU', sub_type: 'none', subs: [], channel: 'cpu' },
  { id: 'nvidia', label: 'GPU (NVIDIA)', sub_type: 'number', sub_label: 'CUDA',
    subs: [], channel: 'cu126' },
  { id: 'amd', label: 'GPU (AMD)', sub_type: 'number', sub_label: 'ROCm',
    subs: [], channel: 'rocm' },
  { id: 'apple', label: 'GPU (Apple)', sub_type: 'none', subs: [], channel: '' },
  { id: 'xpu', label: 'XPU', sub_type: 'none', subs: [], channel: 'xpu' },
  { id: 'npu', label: 'NPU', sub_type: 'none', subs: [], channel: '' },
  { id: 'hpu', label: 'HPU', sub_type: 'none', subs: [], channel: '' },
  { id: 'xla', label: 'XLA / TPU', sub_type: 'none', subs: [], channel: '' },
  { id: 'mtia', label: 'MTIA', sub_type: 'none', subs: [], channel: '' },
];

function torchChannelSub(id) {
  const m = /^cu(\d+)$/.exec(id || '');
  return m ? m[1].slice(0, -1) + '.' + m[1].slice(-1) : '';
}
function torchCategoryId(channel) {
  if (channel === 'cpu') return 'cpu';
  if (channel === 'xpu') return 'xpu';
  if (/^cu\d+$/.test(channel || '')) return 'nvidia';
  if (/^rocm/.test(channel || '')) return 'amd';
  return '';
}

// 统一计算 PyTorch CUDA 输入框的值：
// 已安装 torch 时优先填安装包自带的 +cuXXX；未安装时才按实际 CUDA
// 版本处理：<12.6 不可用；12.6~13.4 用实际版本；>13.4 按最高支持 13.4。
function cudaFieldValue(gpu, installedChannel) {
  const installed = /^cu(\d+)$/.exec(installedChannel || '');
  if (installed) {
    return installed[1].slice(0, -1) + '.' + installed[1].slice(-1);
  }
  const cuda = String((gpu && gpu.cuda) || '').trim();
  const cm = /^(\d+)(?:\.(\d+))?$/.exec(cuda);
  if (cm) {
    const num = Number(cm[1]) * 100 + Number(cm[2] || 0);
    if (num < 1206) return '';
    if (num > 1304) return '13.4';
    return cm[1] + '.' + (cm[2] || '0');
  }
  return '';
}

function firstAccelerator(r) {
  const list = (r && r.info && Array.isArray(r.info.devices) && r.info.devices) ||
    (r && r.system && Array.isArray(r.system.devices) && r.system.devices) || [];
  let hit = list.find(d => d && d.type && d.type !== 'cpu');
  if (!hit && r && r.system && r.system.chip &&
      r.system.chip.type && r.system.chip.type !== 'cpu') {
    hit = r.system.chip;
  }
  return hit || null;
}

function deviceCategory(device) {
  const t = String((device && device.type) || '').toLowerCase();
  const b = String((device && device.backend) || '').toLowerCase();
  if (t === 'cuda' || t === 'nvidia') return b === 'amd' ? 'amd' : 'nvidia';
  if (t === 'amd') return 'amd';
  if (t === 'mps' || t === 'apple') return 'apple';
  if (t === 'xpu') return 'xpu';
  if (t === 'npu' || t === 'hpu' || t === 'xla' || t === 'mtia') return t;
  return 'cpu';
}

function installedRocm(torchVersion) {
  const m = /\+rocm([0-9.]+)/.exec(torchVersion || '');
  return m ? m[1] : '';
}

function rocmFieldValue(device, torchVersion) {
  const installed = installedRocm(torchVersion);
  if (installed) return installed;
  const raw = String((device && device.version) || '').trim();
  const m = /[0-9]+\.[0-9]+/.exec(raw);
  return m ? m[0] : '';
}

function deviceSub(device, installedTorch, gpu) {
  const cat = deviceCategory(device);
  if (cat === 'nvidia') {
    const m = /\+(cu\d+)/.exec(installedTorch || '');
    return cudaFieldValue(gpu, m ? m[1] : '');
  }
  if (cat === 'amd') return rocmFieldValue(device, installedTorch);
  return '';
}
function updateTorchCategory(selectedSub, fillVersion) {
  const cat = TORCH_CATEGORIES.find(c => c.id === $('#envTorchCategory').value);
  const sub = $('#envTorchSub');
  const wrap = $('#envTorchSubWrap');
  const prefix = $('#envTorchPrefix');
  if (!cat) return;
  if (cat.sub_type === 'number') {
    wrap.style.display = 'inline-flex';
    prefix.textContent = cat.id === 'amd' ? 'rocm' : 'cu';
    sub.disabled = false;
    sub.placeholder = cat.id === 'amd' ? '例如 6.2' : '例如 12.6';
    const values = cat.subs.map(x => x.value);
    if (selectedSub) {
      // 检测环境即使还没装 torch，也会根据驱动推荐一个 CUDA 版本；
      // 这时 cat.subs 还是空的，也必须把推荐值写进输入框。
      sub.value = selectedSub;
    } else if (values.length && !values.includes(sub.value)) {
      sub.value = values[values.length - 1];
    }
    if (fillVersion && values.length) {
      const hit = cat.subs.find(x => x.value === sub.value);
      if (hit && hit.torch) $('#envTorchVersion').value = hit.torch;
    }
  } else {
    wrap.style.display = 'none';
    sub.value = '';
    sub.disabled = true;
    sub.placeholder = '—';
    if (fillVersion && cat.torch) $('#envTorchVersion').value = cat.torch;
  }
}
function fitEnvTerm() {
  if (!ENV_TERM) return;
  const el = $('#envLog');
  if (!el) return;
  const cols = Math.max(40, Math.floor((el.clientWidth - 16) / 7.2));
  // 和训练页一致：固定视口高度，滚动交给 xterm 自己的 viewport，
  // 外层不再出现第二条滚动条。
  const rows = Math.max(8, Math.floor((el.clientHeight - 16) / 16));
  try { ENV_TERM.resize(cols, rows); } catch (e) { /* 忽略 */ }
}

function initEnvTerm() {
  const el = $('#envLog');
  if (!el) return;
  if (!window.Terminal) {
    // 极端情况下 xterm.js 未加载：保留普通文本回退，不让环境页失效。
    return;
  }
  try {
    ENV_TERM = new Terminal({
      convertEol: false,
      cursorBlink: false,
      disableStdin: true,
      scrollback: 100000,
      fontSize: 12,
      fontFamily: 'Consolas, "Courier New", monospace',
      theme: (typeof window.dlqqTerminalTheme === 'function'
        ? window.dlqqTerminalTheme()
        : { background: '#0a0c10', foreground: '#d8dee9' }),
    });
    ENV_TERM.open(el);
    fitEnvTerm();
    window.addEventListener('resize', fitEnvTerm);
  } catch (e) {
    console.error('环境日志终端初始化失败：', e);
    ENV_TERM = null;
  }
}

function envWrite(data) {
  if (!data) return;
  // pip 的原生进度行用 \r 回到行首，但不会主动清除上一次更长的尾部；
  // 在裸 \r 后补一个 CSI K 清到行尾，避免短内容覆盖长内容时留下残影。
  data = ENV_RAW_PENDING + data;
  ENV_RAW_PENDING = '';
  let out = '';
  for (let i = 0; i < data.length; i++) {
    const ch = data[i];
    if (ch !== '\r') {
      out += ch;
      continue;
    }
    if (i + 1 >= data.length) {
      ENV_RAW_PENDING = '\r';
      break;
    }
    if (data[i + 1] === '\n') {
      out += '\r';                 // 正常 CRLF，不擦除本行
    } else {
      out += '\r\x1b[K';           // 进度刷新，先清空本行剩余内容
    }
  }
  if (!ENV_TERM) {
    $('#envLog').textContent += out;
    return;
  }
  // 直接写原始数据（保留 \r / ANSI），由 xterm 渲染 pip 原生进度条。
  // 用户主动向上翻时不要抢回滚动位置。
  const atBottom = termAtBottom(ENV_TERM);
  ENV_TERM.write(out, () => {
    if (atBottom) ENV_TERM.scrollToBottom();
  });
}

function envReset() {
  ENV_RAW_PENDING = '';
  if (ENV_TERM) {
    ENV_TERM.reset();
    fitEnvTerm();
    ENV_TERM.scrollToBottom();
  } else {
    $('#envLog').textContent = '';
  }
}

function applyRagflowEnvStatus(ragflow) {
  const el = document.getElementById('envRagflowState');
  if (!el || !ragflow) return;
  el.className = 'installed ' + (ragflow.ok ? 'ok' : 'missing');
  el.title = ragflow.error || '';
  if (ragflow.status === 'ok') {
    el.textContent = `已连接 · ${ragflow.dataset_count || 0} 个知识库`;
  } else if (ragflow.status === 'no_key') {
    el.textContent = `未配置环境变量 ${ragflow.api_key_env || 'RAGFLOW_API_KEY'}`;
  } else if (ragflow.status === 'error') {
    el.textContent = '连接失败：' + (ragflow.error || '未知错误');
  } else {
    el.textContent = '未检测';
  }
  const box = document.getElementById('envRagflowDatasets');
  if (box) {
    const names = (Array.isArray(ragflow.datasets) ? ragflow.datasets : [])
      .map(item => String(item.name || item.id || '')).filter(Boolean);
    if (ragflow.status === 'ok') {
      box.hidden = false;
      box.textContent = names.length
        ? `知识库：${names.join('、')}` : '没有可访问的知识库';
    } else {
      box.hidden = true;
      box.textContent = '';
    }
  }
}

async function detectRagflowEnv() {
  try {
    const r = await api('rag/probe');
    if (r.ok && r.ragflow) {
      applyRagflowEnvStatus(r.ragflow);
      if (typeof ragApplyProbeDatasets === 'function') {
        ragApplyProbeDatasets(r.ragflow.datasets || []);
      }
    }
  } catch (e) {
    applyRagflowEnvStatus({
      ok: false, status: 'error', error: e.message || '探测失败',
    });
  }
}

function renderEnv(r) {
  const info = r.info || null;
  const rec = r.system && r.system.torch_recommend;
  ENV_TORCH_UNSUPPORTED = !!(rec && rec.unsupported);
  const pathEl = $('#envPyPath');
  pathEl.textContent = r.python || '—';
  pathEl.title = r.python || '';
  const gpu = r.system && r.system.gpu;
  const set = (id, text) => { const el = document.getElementById(id); if (el) el.textContent = text; };
  if (r.system && r.system.ragflow) applyRagflowEnvStatus(r.system.ragflow);
  const installedTorch = (info && info.torch_version) || '';
  const activeDevice = firstAccelerator(r);
  const iv = /\+(cpu|cu\d+|xpu|rocm[0-9.]+)/.exec(installedTorch);
  const detectedSub = activeDevice
    ? deviceSub(activeDevice, installedTorch, gpu)
    : cudaFieldValue(gpu, iv ? iv[1] : '');
  if (iv) {
    const catId = torchCategoryId(iv[1]);
    const cat = TORCH_CATEGORIES.find(c => c.id === catId);
    if (cat && cat.sub_type === 'number') {
      const val = detectedSub;
      if (val && !cat.subs.some(x => x.value === val)) {
        cat.subs.push({ value: val, channel: iv[1],
                        torch: installedTorch.split('+')[0] });
      }
    }
    if (cat) {
      $('#envTorchCategory').value = catId;
      updateTorchCategory(cat.sub_type === 'number' ? detectedSub : '', false);
    }
  }
  if (activeDevice) {
    const catId = deviceCategory(activeDevice);
    const cat = TORCH_CATEGORIES.find(c => c.id === catId);
    if (cat) {
      $('#envTorchCategory').value = catId;
      updateTorchCategory(cat.sub_type === 'number' ? detectedSub : '', false);
    }
  } else if (gpu && gpu.nvidia) {
    $('#envTorchCategory').value = 'nvidia';
    updateTorchCategory(detectedSub, false);
  }
  if (ENV_TORCH_UNSUPPORTED) $('#envTorchSub').value = '';
  set('envPythonVersion', info ? [info.version, info.arch].filter(Boolean).join(' ') : '');
  const setInstallStatus = (id, installed, value) => {
    const el = document.getElementById(id);
    if (!el) return;
    if (!ENV_DETECTED) {
      el.className = 'installed pending';
      el.textContent = '未检测';
    } else if (installed) {
      el.className = 'installed ok';
      el.textContent = '已安装：' + (value || '版本未知');
    } else if (id === 'envTorchInstalled' && ENV_TORCH_UNSUPPORTED) {
      el.className = 'installed missing';
      el.textContent = '未安装-未找到可用的PyTorch版本';
    } else {
      el.className = 'installed missing';
      el.textContent = '未安装';
    }
  };
  if (ENV_DETECTED && info) {
    if (info.torch && info.torch_version) {
      $('#envTorchVersion').value = info.torch_version.split('+')[0];
    }
    if (info.numpy_version) $('#envNumpyVersion').value = info.numpy_version;
    if (info.transformers_version) {
      $('#envTransformersVersion').value = info.transformers_version;
    }
  }
  const torchInstalledText = (() => {
    if (!info || !info.torch) return '';
    const raw = info.torch_version || '';
    const base = raw.split('+', 1)[0] || '版本未知';
    const active = firstAccelerator(r);
    let chip = info.cuda ? 'GPU (NVIDIA)' : 'CPU';
    let driver = '';
    if (active) {
      const cat = deviceCategory(active);
      const labels = {
        nvidia: 'GPU (NVIDIA)', amd: 'GPU (AMD)', apple: 'GPU (Apple)',
        xpu: 'XPU', npu: 'NPU', hpu: 'HPU', xla: 'XLA / TPU',
        mtia: 'MTIA', cpu: 'CPU',
      };
      chip = labels[cat] || chip;
      if (cat === 'nvidia') {
        const m = /\+(cu\d+)/.exec(raw);
        if (m) driver = m[1].slice(2, -1) + '.' + m[1].slice(-1);
      } else if (cat === 'amd') {
        const rocm = installedRocm(raw) || rocmFieldValue(active, '');
        if (rocm) driver = 'ROCm ' + rocm;
      }
    } else {
      const m = /\+(cu\d+)/.exec(raw);
      if (m) {
        chip = 'GPU (NVIDIA)';
        driver = m[1].slice(2, -1) + '.' + m[1].slice(-1);
      } else if (/\+(xpu)/.test(raw)) {
        chip = 'XPU';
      }
    }
    return [base, chip, driver].filter(Boolean).join(' ');
  })();
  setInstallStatus('envTorchInstalled', info && info.torch, torchInstalledText);
  setInstallStatus('envNumpyInstalled', info && info.numpy, info && info.numpy_version);
  setInstallStatus('envTransformersInstalled', info && info.transformers,
    info && info.transformers_version);
  $('#envInstallState').textContent = r.installing ? '安装中…'
    : (ENV_TORCH_UNSUPPORTED ? '未安装-未找到可用的PyTorch版本' : '');
  $('#btnEnvInstall').disabled = !!r.installing || !r.python || ENV_TORCH_UNSUPPORTED;
  $('#btnEnvFinetune').disabled = !!r.installing || !r.python || !pyPass(info, true);
  if (r.finetune_missing) {
    const missing = r.finetune_missing;
    const badge = $('#envFinetuneInstalled');
    badge.className = 'installed ' + (missing.length ? 'pending' : 'ok');
    badge.textContent = missing.length ? '可选安装 · ' + missing.join('、') : '已安装 PEFT、Accelerate、GGUF 和 SentencePiece';
    if (!pyPass(info, true)) badge.textContent += '（请先安装并检测训练依赖）';
  }
  $('#btnEnvStop').disabled = !r.installing;
  $('#btnEnvDetect').disabled = !!r.installing;
  $('#envTorchVersion').disabled = !!r.installing;
  $('#envTorchCategory').disabled = !!r.installing;
  $('#envTorchSub').disabled = !!r.installing || !TORCH_CATEGORIES.some(c =>
    c.id === $('#envTorchCategory').value && c.sub_type === 'number');
  $('#envNumpyVersion').disabled = !!r.installing;
  $('#envTransformersVersion').disabled = !!r.installing;
  if (r.installing) startEnvPoll();
}

function applyEnv(r) {
  const info = r.info || (r.error ? { ok: false, error: r.error } : null);
  Object.keys(PY).forEach(page => {
    PY[page].path = r.python || '';
    PY[page].verified = !!r.verified;
    PY[page].info = info;
    renderPy(page);
  });
  renderEnv(r);
}

async function backfillEnvLog() {
  try {
    const r = await api('env/log');
    if (!r.ok) return;
    const raw = r.raw || '';
    if (!raw) return;
    envReset();
    // xterm 的 convertEol=false：单独一个 \n 只会下移、不会回到行首。
    // 历史日志是清洗后的普通文本，这里补成 CRLF，避免整段日志逐行右移。
    envWrite(raw.replace(/\r?\n/g, '\r\n'));
    requestAnimationFrame(fitEnvTerm);
  } catch (e) { /* 日志补页失败不阻断页面 */ }
}

async function refreshEnv(check) {
  try {
    const r = await api('env' + (check ? '?check=1' : ''));
    applyEnv(r);
    return r;
  } catch (e) {
    const r = { ok: false, error: e.message, info: null, installing: false };
    applyEnv(r);
    return r;
  }
}
async function loadPy(page) { await refreshEnv(false); }
async function loadAllPy() { await refreshEnv(false); }

function startEnvPoll() {
  if (ENV_POLL) return;
  ENV_POLL = setInterval(async () => {
    const r = await refreshEnv(false);
    if (!r.installing) {
      clearInterval(ENV_POLL);
      ENV_POLL = null;
    }
  }, 2000);
}

async function ensurePy(page) {
  const needNumpy = page === 'train';
  if (pyPass(PY[page].info, needNumpy)) return true;
  toast('请先在「环境」页检测环境并安装训练依赖');
  return false;
}
async function stopEnvInstall() {
  const btn = $('#btnEnvStop');
  btn.disabled = true;
  $('#envInstallState').textContent = '正在停止…';
  try {
    const r = await api('env/stop', { method: 'POST' });
    if (!r.ok) {
      toast('停止失败：' + (r.error || '未知错误'));
      btn.disabled = false;
      return;
    }
    startEnvPoll();
  } catch (e) {
    toast('停止失败：' + e.message);
    btn.disabled = false;
  }
}

async function installEnv() {
  if (ENV_TORCH_UNSUPPORTED) return toast('未找到可用的 PyTorch 版本');
  const cat = TORCH_CATEGORIES.find(c => c.id === $('#envTorchCategory').value);
  const sub = $('#envTorchSub').value.trim();
  const hit = cat && cat.subs.find(x => x.value === sub);
  if (!cat) return toast('请先选择 PyTorch 芯片类型');
  let torchIndex = hit ? hit.channel : cat.channel;
  if (!hit && cat.id === 'nvidia' && sub) {
    torchIndex = 'cu' + sub.replace(/\./g, '');
  } else if (!hit && cat.id === 'amd' && sub) {
    // ROCm wheel 源使用带小数点的版本，例如 rocm6.2。
    torchIndex = 'rocm' + sub;
  }
  if (!torchIndex && cat.id !== 'apple') {
    return toast('这个 PyTorch 芯片类型暂时没有可安装的构建');
  }
  if (cat.id === 'amd' && !sub) {
    return toast('请填写 ROCm 版本，例如 6.2');
  }
  const body = {
    torch_index: torchIndex,
    torch_category: cat.id,
    cuda_version: cat.subs.length ? sub : '',
    torch_version: $('#envTorchVersion').value.trim(),
    numpy_version: $('#envNumpyVersion').value.trim(),
    transformers_version: $('#envTransformersVersion').value.trim(),
    no_cache: $('#envNoCache').checked,
  };
  return startEnvInstall(body);
}

async function startEnvInstall(body) {
  envReset();
  const r = await api('env/install', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!r.ok) return toast('安装失败：' + (r.error || '未知错误'));
  if (r.skipped) {
    toast(r.message || '已安装，无需重复安装');
    return;
  }
  $('#envInstallState').textContent = '安装中…';
  renderEnv({ python: PY.train.path, info: PY.train.info, installing: true });
  startEnvPoll();
  toast(body.finetune_only ? '已开始安装微调扩展' : '已开始安装训练依赖，日志看「环境」页');
}

async function autoDetectEnv() {
  ENV_DETECTED = true;
  const r = await refreshEnv(true);
  const info = r.info || null;
  const gpu = r.system && r.system.gpu;
  const tv = (info && info.torch_version) || '';
  let catId = 'cpu';
  let sub = '';
  const active = firstAccelerator(r);
  if (active) {
    catId = deviceCategory(active);
    sub = deviceSub(active, tv, gpu);
    if (catId === 'nvidia' && !sub && !ENV_TORCH_UNSUPPORTED) {
      const idx = (r.system && r.system.torch_recommend && r.system.torch_recommend.index) || '';
      const m = /^cu(\d+)$/.exec(idx);
      if (m) sub = m[1].slice(0, -1) + '.' + m[1].slice(-1);
    }
  } else {
    const iv = /\+(cpu|cu\d+|xpu|rocm[0-9.]+)/.exec(tv);
    if (iv && /^cu\d+$/.test(iv[1])) {
      catId = 'nvidia';
      sub = iv[1].slice(2, -1) + '.' + iv[1].slice(-1);
    } else if (iv && /^rocm[0-9.]+$/.test(iv[1])) {
      catId = 'amd';
      sub = iv[1].slice(4);
    } else if (iv && iv[1] === 'xpu') {
      catId = 'xpu';
    } else if (/Mac/i.test(navigator.userAgent || '')) {
      catId = 'apple';
    }
  }
  const sel = $('#envTorchCategory');
  if ([...sel.options].some(o => o.value === catId)) sel.value = catId;
  updateTorchCategory(sub, false);
  if (ENV_TORCH_UNSUPPORTED) {
    $('#envTorchSub').value = '';
    $('#btnEnvInstall').disabled = true;
    toast('未找到可用的 PyTorch 版本');
  } else {
    const label = sel.options[sel.selectedIndex] ? sel.options[sel.selectedIndex].textContent : catId;
    const unit = catId === 'nvidia' ? ' / CUDA ' : (catId === 'amd' ? ' / ROCm ' : '');
    toast('已检测芯片类型：' + label + (sub ? unit + sub : ''));
  }
}

$('#btnEnvDetect').onclick = autoDetectEnv;
$('#mcpSelect').addEventListener('change', () => {
  mcpFillForm(MCP_SERVERS.find(s => s.id === $('#mcpSelect').value) || null);
});
$('#apiSelect').addEventListener('change', () => {
  apiFillForm(OPENAI_APIS.find(a => a.id === $('#apiSelect').value) || null);
});
$('#btnApiNew').onclick = () => {
  $('#apiSelect').value = '';
  apiFillForm(null);
};
$('#btnApiSave').onclick = saveApiConfig;
$('#btnApiDelete').onclick = deleteApiConfig;
$('#btnApiDetect').onclick = detectCurrentApi;
$('#btnApiModelSave').onclick = saveApiModel;
$('#btnApiModelReset').onclick = resetApiModel;
$('#apiModelReason').onchange = () => {
  if ($('#apiModelReason').checked) {
    if (!$('#apiModelReasonRows').children.length) {
      renderReasonRows({ off: null, low: 'low', medium: 'medium', high: 'high' });
    }
  } else {
    renderReasonRows(null);
  }
};
$('#btnApiModelAddReason').onclick = () => {
  $('#apiModelReason').checked = true;
  const used = [...$('#apiModelReasonRows').children].map(row =>
    row.querySelector('select').value || row.querySelector('.reason-name').value.trim());
  const level = API_REASON_LEVELS.find(v => !used.includes(v)) || '';
  addReasonRow(level, level === 'off' ? null : level);
};
$('#btnMcpNew').onclick = () => {
  $('#mcpSelect').value = '';
  mcpFillForm(null);
  $('#mcpState').textContent = '新配置未保存';
};
$('#btnMcpDetect').onclick = detectMcpServers;
$('#btnMcpRestart').onclick = restartMcpServer;
$('#btnMcpSave').onclick = saveMcpConfig;
$('#btnMcpDelete').onclick = deleteMcpConfig;
$('#btnMcpTest').onclick = testMcpConfig;
$('#mcpTransport').addEventListener('change', mcpTransportChanged);
$('#btnAgentWorkspaceAdd').onclick = addAgentWorkspace;
$('#btnAgentImportDsh').onclick = () => {
  const input = $('#agentDshFile');
  if (input) input.click();
};
$('#agentDshFile').onchange = e => {
  const file = e.target.files && e.target.files[0];
  importAgentDshSession(file);
};
$('#btnAgentSend').onclick = () => composerPrimaryAction('agent');
$('#btnAgentQueue').onclick = () => agentSend({ mode: 'queue' });
$('#btnAgentSteer').onclick = () => agentSend({ mode: 'steer' });
$('#btnAgentPlus').onclick = () => openPlusMenu('agent');
$('#btnAgentModel').onclick = () => openModelMenu('agent');
$('#btnAgentMcp').onclick = () => { openAgentMcpMenu(); };
$('#btnAgentMcpClose').onclick = () => { closePopover(true); };
$('#agentImageInput').onchange = e => { addImages('agent', e.target.files); e.target.value = ''; };
$('#agentFileInput').onchange = e => { addTextFiles('agent', e.target.files); e.target.value = ''; };
$('#chatImageInput').onchange = e => { addImages('chat', e.target.files); e.target.value = ''; };
$('#chatFileInput').onchange = e => { addTextFiles('chat', e.target.files); e.target.value = ''; };
$('#chatInput').addEventListener('paste', e => handleComposerPaste('chat', e));
$('#agentInput').addEventListener('paste', e => handleComposerPaste('agent', e));
$('#agentMcpEnabled').onchange = async () => {
  const state = ensureAgentComposerState();
  if (state) {
    state.mcpEnabled = $('#agentMcpEnabled').checked;
    // 总开关重新打开时恢复“全部服务器启用”，不能因为当前会话里
    // 逐服务器勾选被关过而出现“总开关开了但一个服务器都没开”。
    if (state.mcpEnabled) agentEnableAllMcpServers(state);
  }
  renderAgentMcpServers();
  renderAgentMcpButton();
  updateAgentContextMeter();
  if (state) {
    for (const sid of agentMcpEnabledServers(state)) {
      try { await agentEnsureServerToolsInState(state, sid); } catch (e) {}
    }
    if (composerState('agent') !== state) return;
    if (AGENT_TOOL_SERVER &&
        !agentMcpEnabledServers(state).includes(AGENT_TOOL_SERVER)) {
      AGENT_TOOL_SERVER = agentMcpEnabledServers(state)[0] ||
        (AGENT_SERVERS[0] ? AGENT_SERVERS[0].id : '');
    }
    fillAgentMcpToolSource();
    renderAgentMcpServers();
    renderAgentMcpButton();
    updateAgentContextMeter();
    if (AGENT_TOOL_SERVER) await loadAgentTools(AGENT_TOOL_SERVER);
    saveAgentState(state);
  }
};
$('#chatSession').onchange = () => openSession('chat', $('#chatSession').value);
$('#agentSession').onchange = () => openSession('agent', $('#agentSession').value);
$('#btnChatSessionDelete').onclick = () => deleteCurrentSession('chat');
$('#btnAgentSessionDelete').onclick = () => deleteCurrentSession('agent');
$('#btnAgentToolsAll').onclick = () => {
  agentVisibleTools().forEach(t => AGENT_SELECTED_TOOLS.add(t.name));
  syncAgentToolState();
  renderAgentTools();
};
$('#btnAgentToolsNone').onclick = () => {
  agentVisibleTools().forEach(t => AGENT_SELECTED_TOOLS.delete(t.name));
  syncAgentToolState();
  renderAgentTools();
};
$('#agentToolSearch').addEventListener('input', renderAgentTools);
$('#agentMcp').addEventListener('change', () => {
  // “工具来源”只切换当前编辑哪台服务器的工具，不改变其它服务器的开关。
  AGENT_TOOL_SERVER = $('#agentMcp').value;
  loadAgentTools(AGENT_TOOL_SERVER).then(() => {
    const state = ensureAgentComposerState();
    if (!state) return;
    state.server = agentMcpEnabledServers(state)[0] || '';
    state.tools = agentSelectedTools(state);
    saveAgentState(state);
  }).catch(() => {});
});
$('#agentModel').addEventListener('change', () => {
  const next = $('#agentModel').value;
  const state = CURRENT_AGENT_SESSION
    ? AGENT_STATES.get(CURRENT_AGENT_SESSION) : null;
  if (state) {
    const previous = state.model || '';
    if (previous && previous !== next) {
      // 换模型后旧模型的占用率/本轮缓存与 token 不能继续显示；
      // 会话累计 token 保留，但缓存命中由 agentSyncState 判为跨模型并显示“—”。
      state.contextData = null;
      state.contextModel = next;
      state.usage = null;
      state.usageModel = next;
      state.sessionUsageModel = state.sessionUsageModel || previous;
    }
    state.model = next;
  }
  updateAgentThinking();
  updateAgentToolCount();
  updateModelButton('agent');
});
$('#chatInput').addEventListener('input', () => {
  composerNoteInput('chat');
  renderComposerPrimary('chat');
});
$('#agentInput').addEventListener('input', () => {
  composerNoteInput('agent');
  renderComposerPrimary('agent');
});
$('#agentInput').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    agentSend({ mode: (e.ctrlKey || e.metaKey) ? 'steer' : 'queue' });
  }
});
$('#agentInput').addEventListener('input', e => {
  composerAutoGrow('agent');
  composerNoteInput('agent');
});
$('#chatComposerFullscreen').addEventListener('click', () => {
  toggleComposerFullscreen('chat');
});
$('#agentComposerFullscreen').addEventListener('click', () => {
  toggleComposerFullscreen('agent');
});
document.addEventListener('keydown', composerFullscreenEsc);
window.addEventListener('pagehide', () => {
  composerFlush('chat');
  composerFlush('agent');
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    composerFlush('chat');
    composerFlush('agent');
  }
});
$('#btnEnvInstall').onclick = installEnv;
$('#btnEnvFinetune').onclick = () => startEnvInstall({
  finetune_only:true, no_cache:$('#envNoCache').checked,
}).catch(e => toast('安装失败：' + e.message));
$('#btnEnvStop').onclick = stopEnvInstall;
$('#envTorchCategory').onchange = () => updateTorchCategory('', false);
$('#chatConfig').addEventListener('change', () => {
  const next = $('#chatConfig').value;
  const state = CURRENT_CHAT_SESSION
    ? CHAT_STATES.get(CURRENT_CHAT_SESSION) : null;
  if (state) {
    const previous = state.model || state.config || '';
    if (previous && previous !== next) {
      state.contextData = null;
      state.contextModel = next;
      state.usage = null;
      state.usageModel = next;
      state.sessionUsageModel = state.sessionUsageModel || previous;
    }
    state.model = next;
    state.config = next;
  }
  updateChatBackend();
  loadPy('chat');
});
$('#srvConfig').addEventListener('change', () => { fitSrvConfigWidth(); loadPy('srv'); });
// 每个配置键的中文解释（新增键时记得一起补）
const KEY_INFO = {
  data_path:       '语料目录，相对工程根。按问题或正文分组留出验证样本',
  data_format:     'auto 自动识别，txt 按正文读取，jsonl 按行解析 JSON',
  q_field:         '问答语料的问题字段，与 a_field 成对填写，留空自动识别',
  a_field:         '问答语料的回答字段，与 q_field 成对填写，留空自动识别',
  prompt:          '最后一步的采样预览提示，留空自动选择',
  model:           '模型名，权重存到标准目录 model/<名字>/（config.json + model.safetensors）',
  cache_dir:       '切词缓存根目录，缓存保存在 training/<指纹> 下，默认由缓存管理页统计',
  chat_mode:       'true = 按模型的对话模板生成，false = 纯文本续写',
  chat_temperature: '采样温度，越大越随机，越小越保守',
  chat_top_k:      '每个字只从概率最高的 K 个里采样，0 = 不截断',
  chat_repeat_penalty: '仅惩罚最近生成的 64 个字中已出现的字符，1 关闭，建议从 1.05 试起',
  chat_max_new:    '生成 token 上限，包含可选的思考和结构标记，遇到结束符提前停止',
  n_layer:         'Transformer 层数，增加层数会增加计算量和参数量',
  n_head:          '注意力头数，必须能整除 n_embd',
  n_embd:          '隐藏维度，决定模型宽度',
  block_size:      '上下文长度，一次最多能看多少个字',
  batch_size:      '每步并行多少段，显存不够就调小',
  qa_ratio_start:  '混合语料起始问答批次比例，0 到 1。单一语料自动使用全部可用样本',
  qa_ratio_end:    '混合语料末期问答批次比例，0 到 1',
  qa_ramp_start:   '从此进度开始调整问答比例，剩余步数的一半用于过渡。范围 [0, 1)',
  qa_focus_kinds:  '优先问答的 JSONL kind，英文逗号分隔，留空则统一采样',
  qa_focus_ratio:  '优先类型占问答批次和问答验证指标的权重，取 0 到 1 之间的值',
  max_iters:       '参数更新总步数，每步最多处理 batch_size × block_size × grad_accum 个位置',
  eval_interval:   '每多少步验证一次，最后一步也验证。有问答时按回答损失选择最佳模型',
  eval_iters:      '每个集合的固定评估批数预算。问答按组分配，正文对照和错配对照另计',
  lr:              '学习率，太大发散、太小收敛慢',
  weight_decay:    '权重衰减，正则化用',
  grad_clip:       '梯度裁剪阈值，防止梯度爆炸',
  dropout:         '随机丢弃比例，数据少时调大防止过拟合',
  seed:            '随机种子，固定后结果可复现',
  grad_accum:      '每次更新前累积多少个微批，按有效目标数加权。显存紧张时可减小 batch_size 并增大此值',
  warmup_iters:    '学习率线性预热的步数',
  lr_decay:        '学习率衰减方式：cosine 余弦退火 / none 恒定',
  min_lr_frac:     '退火终点 = 初始学习率 × 这个比例',
  grad_checkpoint: '梯度检查点，省显存但慢 20~30%',
  save_every:      '0 = 只存最优；>0 = 额外每 N 步强制存档（防止长时间无提升时中断白跑）',
  keep_best_checkpoints: '保留最近 N 个“验证变好”的 checkpoint；0 = 不保留，-1 = 不限制',
  keep_forced_checkpoints: '保留最近 N 个强制保存的 checkpoint；0 = 不保留，-1 = 不限制',
  save_dtype:      '根目录推理权重精度，完整断点始终保留训练精度',
  max_vocab:       '词表总上限，含问答的 6 个专用标记。0 表示最多 65,536 个',
  val_frac:        '按问题或正文分组留出的比例，取 0 到 1 之间的值。同题不同答案不会跨组',
};

const FT_KEY_INFO = {
  source: 'hf 读取本地模型目录，ollama 读取已下载的模型或 GGUF',
  base_model: 'HF 目录、Ollama 模型名或本地 GGUF 路径',
  data_path: '语料目录或单个 TXT、JSON、JSONL、NDJSON 文件',
  output_name: '保存到 model/finetune/<名称>/，不能与现有目录同名',
  method: 'lora 只更新适配器，full 更新全部参数',
  export: 'merged 导出完整模型，adapter 只保存 LoRA 适配器',
  epochs: '遍历语料的轮次',
  max_steps: '累计优化步数上限，0 表示仅按轮次结束',
  learning_rate: 'AdamW 学习率',
  max_length: '单条训练序列的 token 数上限',
  lora_rank: '低秩矩阵的秩',
  lora_alpha: 'LoRA 缩放系数',
  lora_dropout: 'LoRA 丢弃率，范围为 0 到 1（不含 1）',
  lora_targets: 'all-linear 或英文逗号分隔的模块名',
  device: 'auto / cpu / cuda',
  precision: 'auto / fp32 / bf16 / fp16',
};
function cfgItems() {
  return $('#cfgKind').value === 'finetune' ? FT_CONFIGS : CONFIGS;
}
let cfgBaseline = null;
function refreshCfgPicker(name) {
  setConfigOptions($('#cfgSelect'), cfgItems(), name);
  renderCfgForm();
}
function syncTrainPicker(name) {
  if ($('#cfgKind').value !== 'train') return;
  const form = $('#cfgForm');
  const edited = [...form.querySelectorAll('[data-k]')].some(el => el.value !== cfgBaseline?.[el.dataset.k]);
  if (!edited) {
    refreshCfgPicker(name);
    $('#cfgState').textContent = '';
  } else {
    setConfigOptions($('#cfgSelect'), CONFIGS);
    if ($('#cfgSelect').value === name) $('#cfgState').textContent = '配置页保留了未保存的修改';
  }
}
function renderCfgForm() {
  const c = cfgItems().find(x => x.name === $('#cfgSelect').value);
  const form = $('#cfgForm');
  form.replaceChildren();
  cfgBaseline = c?.props;
  $('#btnCfgSave').disabled = !c;
  if (!c) {
    form.textContent = '该目录暂无配置文件';
    return;
  }
  const isFt = $('#cfgKind').value === 'finetune';
  const values = isFt ? {...FT_DEFAULTS, ...c.props} : c.props;
  for (const [k, val] of Object.entries(values)) {
    const row = document.createElement('div');
    row.className = 'cfgrow';
    row.innerHTML = '<div class="cfgmeta"><div class="k"></div><div class="d"></div></div><div class="ctl"></div>';
    row.querySelector('.k').textContent = k;
    row.querySelector('.d').textContent = (isFt && FT_KEY_INFO[k]) || KEY_INFO[k] || '';
    const value = String(val);
    const flag = value === 'true' || value === 'false';
    const ctl = document.createElement(flag ? 'select' : 'input');
    if (flag) ctl.append(new Option('true'), new Option('false'));
    else ctl.type = 'text';
    ctl.dataset.k = k;
    ctl.value = value;
    row.querySelector('.ctl').appendChild(ctl);
    form.appendChild(row);
  }
}
$('#cfgKind').onchange = () => {
  $('#cfgState').textContent = '';
  refreshCfgPicker();
};
$('#cfgSelect').onchange = () => {
  $('#cfgState').textContent = '';
  renderCfgForm();
};
$('#btnCfgSave').onclick = async () => {
  const name = $('#cfgSelect').value, kind = $('#cfgKind').value;
  const updates = {};
  document.querySelectorAll('#cfgForm [data-k]').forEach(el => updates[el.dataset.k] = el.value);
  const r = await api('config/save', {method:'POST', headers:{'Content-Type':'application/json'},
                                      body: JSON.stringify({name, kind, updates,
                                        expected:kind === 'train' ? cfgBaseline : undefined})});
  $('#cfgState').textContent = r.ok ? '已保存，修改 ' + r.changed.length + ' 项，新增 ' + r.added.length + ' 项'
                                    : ('失败：' + r.error);
  if (!r.ok) return;
  if (kind === 'finetune') {
    await loadFineTuneConfigs();
    FineTune.configUpdated(name);
    if ($('#cfgKind').value === kind) refreshCfgPicker();
  } else {
    await loadTrainConfigs();
    Training.configUpdated(name);
    if ($('#cfgKind').value === kind) refreshCfgPicker();
    await loadChatConfigs();
  }
};

let MODELS = [];                    // /api/models 的缓存（签名页用）
async function loadModels() {
  const r = await api('models');
  MODELS = r.models || [];
}

let es = null;
function bindEvents() {
  if (es) es.close();
  es = new EventSource(`/api/events?t=${TOKEN}`);
  es.addEventListener('train-raw', e => Training.onRaw(JSON.parse(e.data)));
  es.addEventListener('finetune-raw', e => FineTune.onRaw(JSON.parse(e.data)));
  es.addEventListener('server-log', e => {
    const d = JSON.parse(e.data);
    const box = $('#srvLog'); box.textContent += d.line + '\n'; box.scrollTop = box.scrollHeight;
  });
  es.addEventListener('server-chat', e => {
    const d = JSON.parse(e.data);
    if (d.phase === 'start') srvStart(d);
    else if (d.phase === 'delta') srvDelta(d);
    else if (d.phase === 'reasoning') srvReasoning(d);
    else if (d.phase === 'done') srvDone(d);
    else if (d.phase === 'error') srvError(d);
    else {
      srvMsg('user', d.user, d.model, d.ms);
      srvMsg('assistant', d.assistant, d.model, d.ms, d.reasoning);
    }
  });
  es.addEventListener('server-embedding', e => {
    srvEmbed(JSON.parse(e.data));
  });
  es.addEventListener('mcp-status', e => {
    try { applyMcpStatusEvent(JSON.parse(e.data)); } catch (err) { /* 状态刷新不阻断其它事件 */ }
  });
  es.addEventListener('mcp-permissions', e => {
    WorkspacePermissions.changed(JSON.parse(e.data).workspace_id);
  });
  es.addEventListener('qq-log', e => {
    try { qqOnLog(JSON.parse(e.data)); } catch (err) { /* QQ 日志失败不阻断其它事件 */ }
  });
  es.addEventListener('qq-workspace-name', e => qqWorkspaceName(JSON.parse(e.data)));
  es.addEventListener('qq-turn', e => qqOnTurn(JSON.parse(e.data)));
  es.addEventListener('qq-inbox', e => qqRefreshUninjected(JSON.parse(e.data)));
  es.addEventListener('session-title', e => {
    try { applySessionTitleEvent(JSON.parse(e.data)); } catch (err) {
      /* 标题更新失败不阻断其它事件 */
    }
  });
  let connectedOnce = false;
  es.addEventListener('open', () => {
    if (connectedOnce) WorkspacePermissions.changed();
    if ($('#train').classList.contains('on')) Training.replay();
    if ($('#finetune').classList.contains('on')) FineTune.replay();
    connectedOnce = true;
    if ($('#qq').classList.contains('on')) qqRefreshTree().catch(e => qqSetState(e.message, false));
  });
  es.addEventListener('env-raw', e => {
    const d = JSON.parse(e.data);
    envWrite(d.data || '');
  });
}

