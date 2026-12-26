const TOKEN = new URLSearchParams(location.search).get('t') || '';
const $ = s => document.querySelector(s);
const api = (p, opt) => fetch(`/api/${p}${p.includes('?') ? '&' : '?'}t=${TOKEN}`, opt).then(r => r.json());
function toast(msg, ms = 3000) {
  const t = $('#toast'); t.textContent = msg; t.style.display = 'block';
  clearTimeout(t._h); t._h = setTimeout(() => t.style.display = 'none', ms);
}

function nowStamp() {
  const d = new Date();
  const p = (n, w = 2) => String(n).padStart(w, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
         `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.` +
         `${p(d.getMilliseconds(), 3)}`;
}

/* ---------------- 聊天图片查看器：点击消息里的图片放大 ---------------- */
function openImageViewer(src) {
  const viewer = $('#imageViewer');
  const img = $('#imageViewerImg');
  if (!viewer || !img || !src) return;
  img.src = src;
  viewer.hidden = false;
}

function closeImageViewer() {
  const viewer = $('#imageViewer');
  const img = $('#imageViewerImg');
  if (!viewer) return;
  viewer.hidden = true;
  if (img) img.removeAttribute('src');
}

function bindImageViewer() {
  const viewer = $('#imageViewer');
  if (!viewer) return;
  $('#imageViewerClose').onclick = closeImageViewer;
  viewer.addEventListener('click', e => {
    if (e.target === viewer) closeImageViewer();
  });
  // 事件委托同时覆盖聊天图片、Markdown 图片和输入框待发送图片预览。
  document.addEventListener('click', e => {
    const img = e.target && e.target.closest
      ? e.target.closest('.msgs img, .imagepreviews img') : null;
    if (!img || !img.src) return;
    e.preventDefault();
    openImageViewer(img.src);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !viewer.hidden) {
      e.preventDefault();
      closeImageViewer();
    }
  });
}

// 模型输出里的链接不能在当前 WebUI 页面里跳转：外部链接新标签打开，
// 相对/file/未知地址只提示无法跳转，避免进入 404 后浏览器返回时整页重载。
document.addEventListener('click', e => {
  const a = e.target && e.target.closest ? e.target.closest('a') : null;
  if (!a) return;
  const blocked = a.getAttribute('data-md-link-blocked');
  if (blocked) {
    e.preventDefault();
    toast('无法跳转：' + blocked + '（不是 WebUI 可访问的外部链接）', 6000);
    return;
  }
  if (!a.closest('.md-body')) return;
  const href = String(a.getAttribute('href') || '').trim();
  if (!href || href.charAt(0) === '#') return;
  if (/^https?:/i.test(href)) {
    if (a.target !== '_blank') {
      e.preventDefault();
      window.open(href, '_blank', 'noopener,noreferrer');
    }
    return;
  }
  if (/^mailto:/i.test(href)) return;
  e.preventDefault();
  toast('无法跳转：' + href + '（不是 WebUI 可访问的外部链接）', 6000);
});
document.addEventListener('keydown', e => {
  if (e.key !== 'Enter') return;
  const a = e.target && e.target.closest
    ? e.target.closest('a[data-md-link-blocked]') : null;
  if (!a) return;
  e.preventDefault();
  toast('无法跳转：' + a.getAttribute('data-md-link-blocked') +
    '（不是 WebUI 可访问的外部链接）', 6000);
});

function askChoice(opts = {}) {
  const mask = $('#choiceModal');
  const select = $('#choiceModalSelect');
  if (!mask || !select || !mask.hidden) return Promise.resolve(null);
  $('#choiceModalTitle').textContent = opts.title || '选择';
  const desc = $('#choiceModalDesc');
  desc.textContent = opts.message || '';
  desc.style.display = opts.message ? '' : 'none';
  select.innerHTML = (opts.options || []).map(o =>
    `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join('');
  if (opts.value != null) select.value = opts.value;
  $('#choiceModalOk').textContent = opts.confirmText || '确定';
  mask.hidden = false;
  return new Promise(resolve => {
    let done = false;
    const finish = value => {
      if (done) return;
      done = true;
      mask.hidden = true;
      select.onkeydown = null;
      $('#choiceModalOk').onclick = null;
      $('#choiceModalCancel').onclick = null;
      mask.onclick = null;
      resolve(value);
    };
    $('#choiceModalOk').onclick = () => finish(select.value);
    $('#choiceModalCancel').onclick = () => finish(null);
    mask.onclick = e => { if (e.target === mask) finish(null); };
    select.onkeydown = e => {
      if (e.key === 'Enter') { e.preventDefault(); finish(select.value); }
      else if (e.key === 'Escape') { e.preventDefault(); finish(null); }
    };
    setTimeout(() => select.focus(), 0);
  });
}

function askText(opts = {}) {
  const mask = $('#textModal');
  const input = $('#textModalInput');
  if (!mask || !input || !mask.hidden) return Promise.resolve(null);
  $('#textModalTitle').textContent = opts.title || '输入';
  const desc = $('#textModalDesc');
  desc.textContent = opts.message || '';
  desc.style.display = opts.message ? '' : 'none';
  input.value = opts.value || '';
  if (opts.maxlength) input.maxLength = opts.maxlength;
  else input.removeAttribute('maxlength');
  input.placeholder = opts.placeholder || '';
  $('#textModalOk').textContent = opts.confirmText || '确定';
  const browse = $('#textModalBrowse');
  browse.style.display = opts.browse ? '' : 'none';
  mask.hidden = false;
  return new Promise(resolve => {
    let done = false;
    const finish = value => {
      if (done) return;
      done = true;
      mask.hidden = true;
      input.onkeydown = null;
      browse.onclick = null;
      $('#textModalOk').onclick = null;
      $('#textModalCancel').onclick = null;
      mask.onclick = null;
      resolve(value);
    };
    browse.onclick = async () => {
      const old = browse.textContent;
      browse.disabled = true;
      browse.textContent = '选择中…';
      try {
        const r = await api('workspaces/pick', { method: 'POST' });
        if (r.ok && r.path) {
          input.value = r.path;
          input.focus();
          input.setSelectionRange(input.value.length, input.value.length);
        } else if (!r.ok) {
          toast(r.error || '目录选择失败');
        }
      } catch (e) {
        toast('目录选择失败');
      } finally {
        browse.disabled = false;
        browse.textContent = old;
      }
    };
    const submit = () => finish(input.value.trim());
    $('#textModalOk').onclick = submit;
    $('#textModalCancel').onclick = () => finish(null);
    mask.onclick = e => { if (e.target === mask) finish(null); };
    input.onkeydown = e => {
      if (e.key === 'Enter') { e.preventDefault(); submit(); }
      else if (e.key === 'Escape') { e.preventDefault(); finish(null); }
    };
    setTimeout(() => { input.focus(); input.select(); }, 0);
  });
}
function esc(s) { return (s || '').replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])); }

// ---- 训练日志：xterm.js 终端（保留 \r / ANSI） ----
let TRAIN_TERM = null;
let TRAIN_PROGRESS = null;
let TRAIN_PENDING = '';

function stripAnsi(s) {
  return (s || '').replace(/\x1b\[[0-?]*[ -/]*[@-~]/g, '');
}
function termAtBottom(term) {
  const b = term && term.buffer && term.buffer.active;
  if (!b) return false;
  return b.baseY - b.viewportY <= 2;
}
function updateTrainProgress() {
  if (!TRAIN_PROGRESS) return;
  // 只显示当前未以 \n 结束的那一行；有 \r 时取最后一个片段。
  const cut = TRAIN_PENDING.lastIndexOf('\r');
  const text = stripAnsi(TRAIN_PENDING.slice(cut + 1)).replace(/\r/g, '');
  if (!text) {
    TRAIN_PROGRESS.textContent = '';
    TRAIN_PROGRESS.style.display = 'none';
    return;
  }
  TRAIN_PROGRESS.textContent = text;
  TRAIN_PROGRESS.style.display = 'block';
}
function fitTrainTerm() {
  if (!TRAIN_TERM) return;
  const el = $('#trainLog');
  if (!el.clientWidth || !el.clientHeight) return;
  const cols = Math.max(20, Math.floor((el.clientWidth - 25) / 7.3));
  // 固定视口高度，交给 xterm 自己的 viewport 滚动；不再让终端高度
  // 跟内容无限增长，避免外层和 xterm 两套滚动条抢事件。
  const rows = Math.max(8, Math.floor((el.clientHeight - 16) / 16));
  try { TRAIN_TERM.resize(cols, rows); } catch (e) { /* 忽略 */ }
}
function initTrainTerm() {
  const el = $('#trainLog');
  if (!window.Terminal) {
    console.error('xterm.js 未加载');
    return;
  }
  try {
    TRAIN_TERM = new Terminal({
      convertEol: true,
      cursorBlink: false,
      disableStdin: true,
      scrollback: 100000,
      fontFamily: 'Consolas, "Courier New", monospace',
      fontSize: 12,
      theme: (typeof window.dlqqTerminalTheme === 'function'
        ? window.dlqqTerminalTheme()
        : { background: '#0a0c10', foreground: '#d8dee9' }),
    });
    TRAIN_TERM.open(el);
    TRAIN_PROGRESS = document.createElement('div');
    TRAIN_PROGRESS.className = 'xterm-progress';
    el.appendChild(TRAIN_PROGRESS);
    fitTrainTerm();
    new ResizeObserver(fitTrainTerm).observe(el);
    requestAnimationFrame(() => {
      fitTrainTerm();
      setTimeout(fitTrainTerm, 120);
    });
  } catch (e) {
    console.error('xterm 初始化失败：', e);
    TRAIN_TERM = null;
  }
}
function trainWrite(data) {
  if (!data) return;
  if (!TRAIN_TERM) {
    $('#trainLog').textContent += data;
    return;
  }
  // 连续回车刷新只保留当前帧，不能让整个训练区间的进度堆积在内存中。
  const records = (TRAIN_PENDING + data).split('\n');
  TRAIN_PENDING = records.pop();
  const cut = TRAIN_PENDING.lastIndexOf('\r', TRAIN_PENDING.length - 2);
  if (cut >= 0 && cut < TRAIN_PENDING.length - 1) TRAIN_PENDING = TRAIN_PENDING.slice(cut + 1);
  if (records.length) {
    const atBottom = termAtBottom(TRAIN_TERM);
    const lines = records.map(line => line.replace(/\r$/, '').split('\r').pop());
    TRAIN_TERM.write(lines.join('\n') + '\n', () => {
      if (atBottom) TRAIN_TERM.scrollToBottom();
    });
  }
  updateTrainProgress();
}
function trainReset() {
  TRAIN_PENDING = '';
  if (TRAIN_PROGRESS) {
    TRAIN_PROGRESS.textContent = '';
    TRAIN_PROGRESS.style.display = 'none';
  }
  if (TRAIN_TERM) {
    TRAIN_TERM.reset();
    fitTrainTerm();
    TRAIN_TERM.scrollToBottom();
  } else {
    $('#trainLog').textContent = '';
  }
}

// 训练和微调的磁盘快照、SSE 都使用同一份日志的 UTF-8 字节位置，刷新时保留已显示的滚动位置。
function createRunLog(kind, active, reset, write, fail) {
  let name = '', offset = 0, pending = null;
  const encoder = new TextEncoder(), decoder = new TextDecoder();

  function append(data, end) {
    if (end <= offset) return;
    const bytes = encoder.encode(data);
    if (end - offset < bytes.length) data = decoder.decode(bytes.subarray(bytes.length - (end - offset)));
    offset = end;
    write(data);
  }
  async function replay(events = [], recoverGap = true) {
    if (!active()) return;
    const buffer = pending = pending ? pending.concat(events) : events;
    try {
      const r = await api(kind + '/log');
      if (pending !== buffer || !active()) return;
      if (!r.ok) throw new Error(r.error || '无法读取日志');
      const raw = r.raw || '', end = r.offset || 0;
      if (name !== r.log || end < offset || end - offset > encoder.encode(raw).length) {
        name = r.log || '';
        offset = 0;
        reset(name);
      }
      append(raw, end);
    } catch (e) { if (pending === buffer) fail(e); }
    finally {
      if (pending === buffer) {
        pending = null;
        // 回填时的在途事件可能来自刚结束的旧任务，不能让它们清空新任务的指标。
        if (active()) for (const event of buffer) {
          if (event.log !== name) continue;
          if (event.start > offset) {
            // 快照响应在路上时也可能漏掉事件。至多补读一次，不能跨过缺口推进游标。
            if (recoverGap) await replay(buffer, false);
            break;
          }
          append(event.data, event.offset);
        }
      }
    }
  }
  function onRaw(event) {
    if (!active()) return;
    if (pending) pending.push(event);
    else if (event.log !== name || event.start > offset) replay([event]);
    else append(event.data, event.offset);
  }
  return {replay, onRaw, get name() { return name; }};
}

const TAB_IDS = new Set(['train', 'finetune', 'chat', 'agent', 'qq', 'api', 'cli', 'server', 'env',
                         'config', 'cache', 'migration', 'tool', 'mcp', 'rag', 'credits']);

function persistActiveTab(tab) {
  if (!TAB_IDS.has(tab)) return;
  try { localStorage.setItem('dlqq-active-tab', tab); } catch (e) {}
  if (location.hash !== '#' + tab) {
    try { history.replaceState(null, '', '#' + tab); } catch (e) {}
  }
}

function activateTab(tab, options) {
  options = options || {};
  let pending = null;
  if (!TAB_IDS.has(tab)) tab = 'train';
  if (COMPOSER_FULLSCREEN && COMPOSER_FULLSCREEN.kind !== tab) {
    exitComposerFullscreen();
  }
  const b = document.querySelector(`nav button[data-tab="${tab}"]`);
  if (!b) return null;
  document.querySelectorAll('nav button').forEach(x => x.classList.remove('on'));
  document.querySelectorAll('section').forEach(x => x.classList.remove('on'));
  b.classList.add('on'); $('#' + b.dataset.tab).classList.add('on');
  if (tab === 'train') pending = Training.activate();
  if (tab === 'finetune') pending = FineTune.activate();
  if (b.dataset.tab === 'env') {
    requestAnimationFrame(fitEnvTerm);
  }
  if (b.dataset.tab === 'rag') {
    ragActivate();
  }
  if (tab === 'cache') pending = cacheRefresh();
  if (tab === 'credits') pending = loadCredits();
  if (b.dataset.tab === 'qq') {
    pending = qqActivate().catch(e => console.error('[QQ] 页面初始化失败', e));
  }
  if (!options.skipPersist) persistActiveTab(tab);
  if (b.dataset.tab === 'chat' || b.dataset.tab === 'agent') {
    const kind = b.dataset.tab;
    requestAnimationFrame(() => {
      // 页签初始隐藏时 textarea 的 scrollHeight 为 0；切回来必须重新量高度。
      composerAutoGrow(kind);
      positionConversationRail(kind);
      renderConversationRail(kind);
      scrollConversationToBottom(kind);
      if (kind === 'agent') {
        // 首次打开 Agent 时优先恢复最后一个活跃会话；只有确实没有历史
        // 会话时才建立新的草稿，不能直接落到空对话。
        const hadState = !!composerState('agent');
        if (!hadState) {
          const latest = latestAgentSession();
          if (latest) {
            openSession('agent', latest.id).then(() => {
              const state = composerState('agent');
              if (state) agentRefreshMcpFromState(state).catch(() => {});
              else ensureAgentComposerState();
            }).catch(() => {
              if (!composerState('agent')) ensureAgentComposerState();
            });
            return;
          }
        }
        // 首次打开 Agent 时可能还没有草稿会话，按钮会停留在静态文案；
        // 先建立会话并按当前 MCP 配置同步，避免必须点开 MCP 面板才刷新。
        const state = ensureAgentComposerState();
        if (hadState && state) {
          WorkspacePermissions.sync('agent', !options.skipPersist);
          agentRefreshMcpFromState(state).catch(() => {});
        }
      }
    });
  }
  return pending;
}

document.querySelectorAll('nav button').forEach(b => b.onclick = () => {
  activateTab(b.dataset.tab);
});

window.addEventListener('hashchange', () => {
  const tab = (location.hash || '').replace(/^#/, '');
  if (TAB_IDS.has(tab)) activateTab(tab, { skipPersist: true });
});

let CONFIGS = [], TRAIN_DEFAULTS = {};
let FT_CONFIGS = [], FT_DEFAULTS = {};
let CHAT_CONFIGS = [];               // 本地 + 仅对话 Ollama 模型
let SERVICE_CONFIGS = [];            // 本地 + API + CLI + 全部 Ollama 模型（含 embedding）
let MCP_SERVERS = [];                // MCP 服务器配置
let MCP_STATUS = {};                 // 启动时/手动检测结果
let MCP_EDIT_ID = '';
let MCP_TOOLS = [];
let SESSIONS = [];
let WORKSPACES = [];
let DEFAULT_WORKSPACE_ID = '';
let AGENT_COLLAPSED = new Set();
let CURRENT_CHAT_SESSION = '';
let CURRENT_AGENT_SESSION = '';
let CURRENT_AGENT_WORKSPACE = '';
let SESSION_LOADING = false;
let CHAT_IMAGES = [];
let AGENT_IMAGES = [];
const IMAGE_PENDING = { chat: 0, agent: 0 };
let OPENAI_APIS = [];                // OpenAI 兼容 API 配置
let API_EDIT_ID = '';
let API_MODEL_SELECTED = null;
let API_MODEL_OVERRIDES = {};
let AGENT_MODELS = [];
let AGENT_SERVERS = [];
let AGENT_LOCAL_TOOLS = [];
let AGENT_TOOLS = [];
let AGENT_TOOL_SERVER = '';
let AGENT_SELECTED_TOOLS = new Set();
let AGENT_HISTORY = [];
let AGENT_ABORT = null;
const AGENT_STATES = new Map();
let AGENT_CONTEXT_DATA = null;
let CHAT_USAGE = null;
let AGENT_USAGE = null;
let CHAT_SESSION_USAGE = null;
let AGENT_SESSION_USAGE = null;
const CHAT_STATES = new Map();
const HISTORY_TURNS = 5;
const FILE_PENDING = { chat: 0, agent: 0 };
let HISTORY_RENDER_LOCK = false;
// 配置文件第一行常是 "# ====" 这种装饰线，不能拿来当说明
function cleanDesc(desc) {
  const d = (desc || '').trim();
  if (!d) return '';
  if (/^[=\-#*~\s]+$/.test(d)) return '';
  return d;
}

function contentParts(content) {
  if (!Array.isArray(content)) return { text: String(content || ''), images: [] };
  const texts = [];
  const images = [];
  content.forEach(part => {
    if (!part || typeof part !== 'object') return;
    if (part.type === 'text') texts.push(part.text || '');
    if (part.type === 'image_url') {
      const url = part.image_url && part.image_url.url;
      if (url) images.push(url);
    }
  });
  return { text: texts.join('\n'), images };
}

function appendMessageImages(node, images) {
  if (!images || !images.length) return null;
  const box = el('div', 'msgimages');
  images.forEach(url => {
    const img = el('img');
    img.src = url;
    img.alt = '图片';
    img.title = '点击查看大图';
    img.loading = 'lazy';
    box.appendChild(img);
  });
  node.appendChild(box);
  return box;
}
function setConfigOptions(select, configs, preferred = select.value) {
  select.replaceChildren(...configs.map(c => new Option(c.name, c.name)));
  if (configs.some(c => c.name === preferred)) select.value = preferred;
}
async function loadFineTuneConfigs() {
  const r = await api('configs?kind=finetune');
  if (!r.ok) throw new Error(r.error || '无法读取微调配置');
  FT_CONFIGS = r.configs || [];
  FT_DEFAULTS = r.defaults || {};
}
async function loadTrainConfigs() {
  const r = await api('configs?kind=train');
  if (!r.ok) throw new Error(r.error || '无法读取训练配置');
  CONFIGS = r.configs || [];
  TRAIN_DEFAULTS = r.defaults || {};
}
async function loadConfigs() {
  await Promise.all([loadTrainConfigs(), loadFineTuneConfigs()]);
  Training.configUpdated();
  refreshCfgPicker();
  await loadAllPy();
  await loadChatConfigs();
}

async function loadChatConfigs() {
  const oldChat = $('#chatConfig').value;
  const oldSrv = $('#srvConfig').value;
  const [chatRes, serviceRes] = await Promise.all([
    api('chat/configs'), api('service/configs')]);
  CHAT_CONFIGS = chatRes.configs || [];
  SERVICE_CONFIGS = serviceRes.configs || [];
  const chatLabel = c => c.backend === 'openai' ? `${c.label || c.name}（API）`
    : c.backend === 'cli' ? c.label
    : c.backend === 'ollama' ? `${c.name}（Ollama）`
    : `${c.name}（本地）`;
  const serviceLabel = c => {
    if (c.backend === 'openai') {
      return `${c.label || c.name}（API${c.kind === 'embedding' ? ' · 嵌入' : ''}）`;
    }
    if (c.backend === 'cli') return c.label || `${c.name}（CLI）`;
    if (c.backend !== 'ollama') return `${c.name}（本地）`;
    if (c.kind === 'embedding') return `${c.name}（嵌入）`;
    if (c.kind === 'chat') return `${c.name}（对话）`;
    return `${c.name}（Ollama）`;
  };
  $('#chatConfig').replaceChildren(...CHAT_CONFIGS.map(c => new Option(chatLabel(c), c.name)));
  $('#srvConfig').innerHTML = '<option value="">全部配置</option>' + SERVICE_CONFIGS.map(c =>
    `<option value="${c.name}">${serviceLabel(c)}</option>`).join('');
  if (oldChat && [...$('#chatConfig').options].some(o => o.value === oldChat)) {
    $('#chatConfig').value = oldChat;
  }
  if ([...$('#srvConfig').options].some(o => o.value === oldSrv)) {
    $('#srvConfig').value = oldSrv;
  }
  updateChatBackend();
  fitSrvConfigWidth();
}

function fitSrvConfigWidth() {
  const sel = document.getElementById('srvConfig');
  const wrap = sel && sel.closest('.select-scroll');
  if (!sel || !wrap) return;
  const opt = sel.selectedOptions[0];
  const text = opt ? opt.textContent.trim() : '';
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  ctx.font = getComputedStyle(sel).font || '13px sans-serif';
  const content = Math.ceil(ctx.measureText(text).width) + 38;
  const min = 140;
  const max = 230;
  sel.style.width = Math.max(min, content) + 'px';
  wrap.style.width = Math.min(max, Math.max(min, content)) + 'px';
}

/* ---------------- MCP 配置 ---------------- */
function mcpTransportChanged() {
  const http = $('#mcpTransport').value === 'http';
  document.querySelectorAll('.mcp-stdio').forEach(x => x.style.display = http ? 'none' : 'flex');
  document.querySelectorAll('.mcp-http').forEach(x => x.style.display = http ? 'flex' : 'none');
}

function mcpReadForm() {
  const transport = $('#mcpTransport').value;
  return {
    id: MCP_EDIT_ID,
    name: $('#mcpName').value.trim(),
    transport,
    command: $('#mcpCommand').value.trim(),
    args: $('#mcpArgs').value.trim(),
    cwd: $('#mcpCwd').value.trim(),
    url: $('#mcpUrl').value.trim(),
  };
}

function mcpStatusText(st) {
  if (!st || !st.state) return st && st.ok ? '已连接' : '未检测';
  return { connected: '已连接', reconnecting: '重连中',
           failed: '重连失败', stopped: '已停止' }[st.state] || st.state;
}

function mcpApplyStatus(id) {
  const st = MCP_STATUS[id] || {};
  if (st.ok) {
    MCP_TOOLS = st.tools || [];
    mcpRenderTools(MCP_TOOLS);
    $('#mcpTestState').textContent = `${mcpStatusText(st)} · ${MCP_TOOLS.length} 个工具`;
  } else if (st.error) {
    MCP_TOOLS = [];
    mcpRenderTools([]);
    $('#mcpTestState').textContent = `${mcpStatusText(st)}：${st.error}`;
  } else {
    MCP_TOOLS = [];
    mcpRenderTools([]);
    const label = mcpStatusText(st);
    $('#mcpTestState').textContent = label === '未检测' ? '未检测' : label;
  }
}

function newSessionId() {
  const bytes = new Uint8Array(16);
  if (window.crypto && crypto.getRandomValues) crypto.getRandomValues(bytes);
  else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
  return [...bytes].map(b => b.toString(16).padStart(2, '0')).join('');
}

function sessionTitleRank(source) {
  return source === 'manual' ? 3 : source === 'model' ? 2 :
    source === 'fallback' ? 1 : 0;
}

function applySessionTitle(state, title, source) {
  if (!state || !title) return;
  source = source || '';
  if (sessionTitleRank(source) < sessionTitleRank(state.titleSource || '')) return;
  state.title = title;
  state.titleSource = source;
  if (state.id === CURRENT_CHAT_SESSION) {
    const box = $('#chatSessionTitle');
    if (box) box.textContent = title;
  }
  if (state.id === CURRENT_AGENT_SESSION) {
    const box = $('#agentSessionTitle');
    if (box) box.textContent = title;
  }
}

function applySessionTitleEvent(data) {
  const s = data && data.session;
  if (!s || !s.id) return;
  mergeSessionList([s]);
  const kind = s.kind === 'agent' ? 'agent' : 'chat';
  const state = kind === 'chat' ? CHAT_STATES.get(s.id) : AGENT_STATES.get(s.id);
  if (state) applySessionTitle(state, s.title, s.title_source);
  fillSessionSelect(kind, kind === 'chat' ? CURRENT_CHAT_SESSION : CURRENT_AGENT_SESSION);
  if (kind === 'chat') renderChatSessions();
  else renderAgentWorkspaces();
}

function fillSessionSelect(kind, preferred) {
  const sel = $('#' + kind + 'Session');
  if (!sel) return;
  const list = SESSIONS.filter(s => s.kind === kind);
  sel.innerHTML = '<option value="">（未保存会话）</option>' + list.map(s =>
    `<option value="${s.id}">${esc(s.title || '新会话')}</option>`).join('');
  const current = preferred !== undefined ? preferred
    : (kind === 'chat' ? CURRENT_CHAT_SESSION : CURRENT_AGENT_SESSION);
  sel.value = list.some(s => s.id === current) ? current : '';
}

function renderChatSessions() {
  const box = $('#chatSessionList');
  if (!box) return;
  const list = SESSIONS.filter(s => s.kind === 'chat');
  box.innerHTML = '';
  if (!list.length) {
    box.innerHTML = '<div class="wsnew">暂无会话</div>';
    return;
  }
  list.forEach(s => {
    const row = el('div', 'sessionrow');
    row.title = s.title || '新会话';
    const chatState = CHAT_STATES.get(s.id);
    if (chatState && chatState.running) row.classList.add('running');
    if (s.id === CURRENT_CHAT_SESSION) row.classList.add('on');
    const t = el('span', 't', s.title || '新会话');
    row.appendChild(t);
    const acts = el('span', 'acts');
    const ren = el('button', '', '改名');
    ren.type = 'button';
    ren.onclick = e => { e.stopPropagation(); renameSession(s.id); };
    const del = el('button', '', '删除');
    del.type = 'button';
    del.onclick = e => { e.stopPropagation(); deleteSession(s.id); };
    acts.appendChild(ren);
    acts.appendChild(del);
    row.appendChild(acts);
    row.onclick = () => openSession('chat', s.id);
    box.appendChild(row);
  });
}

function renderAgentWorkspaces() {
  const box = $('#agentWorkspaceList');
  if (!box) return;
  box.innerHTML = '';
  WORKSPACES.forEach(w => {
    const group = el('div', 'wsgroup');
    const row = el('div', 'wsrow');
    row.title = w.path || '';
    const expanded = !AGENT_COLLAPSED.has(w.id);
    if (w.id === CURRENT_AGENT_WORKSPACE) row.classList.add('on');
    const caret = el('span', 'caret', expanded ? '▾' : '▸');
    caret.title = expanded ? '收起会话' : '展开会话';
    caret.onclick = e => {
      e.stopPropagation();
      if (expanded) AGENT_COLLAPSED.add(w.id);
      else AGENT_COLLAPSED.delete(w.id);
      renderAgentWorkspaces();
    };
    row.appendChild(caret);
    row.appendChild(el('span', 'ticon', '📁'));
    row.appendChild(el('span', 't', w.title || w.path || '工作区'));
    const acts = el('span', 'acts');
    const isDefaultWorkspace = w.id === DEFAULT_WORKSPACE_ID;
    const add = el('button', '', '＋');
    add.type = 'button';
    add.title = '在此工作区新建会话';
    add.onclick = e => { e.stopPropagation(); agentNewChat(w.id); };
    const ren = el('button', '', '改名');
    ren.type = 'button';
    ren.disabled = isDefaultWorkspace;
    ren.title = isDefaultWorkspace ? '默认工作区不允许改名' : '重命名工作区';
    ren.onclick = e => {
      e.stopPropagation();
      if (!isDefaultWorkspace) renameWorkspace(w);
    };
    const del = el('button', '', '删除');
    del.type = 'button';
    del.disabled = isDefaultWorkspace;
    del.title = isDefaultWorkspace ? '默认工作区不允许删除' : '删除工作区';
    del.onclick = e => {
      e.stopPropagation();
      if (!isDefaultWorkspace) deleteWorkspace(w);
    };
    acts.appendChild(add);
    acts.appendChild(ren);
    acts.appendChild(del);
    row.appendChild(acts);
    row.onclick = () => setAgentWorkspace(w.id);
    group.appendChild(row);

    const list = SESSIONS.filter(s => s.kind === 'agent' && s.workspace_id === w.id);
    if (expanded) {
      if (w.id === CURRENT_AGENT_WORKSPACE) {
        group.appendChild(el('div', 'wspath', w.path || ''));
      }
      if (!list.length) group.appendChild(el('div', 'wsempty', '暂无会话'));
      list.forEach(s => {
        const sr = el('div', 'sessionrow child');
        sr.title = s.title || '新会话';
        const runState = AGENT_STATES.get(s.id);
        if ((runState && (runState.running || runState.backgroundRunning)) || s.running) {
          sr.classList.add('running');
        }
        if (s.id === CURRENT_AGENT_SESSION) sr.classList.add('on');
        sr.appendChild(el('span', 't', s.title || '新会话'));
        const sacts = el('span', 'acts');
        const smove = el('button', '', '移动');
        smove.type = 'button';
        smove.onclick = e => { e.stopPropagation(); moveSession(s); };
        const sren = el('button', '', '改名');
        sren.type = 'button';
        sren.onclick = e => { e.stopPropagation(); renameSession(s.id); };
        const sdel = el('button', '', '删除');
        sdel.type = 'button';
        sdel.onclick = e => { e.stopPropagation(); deleteSession(s.id); };
        sacts.appendChild(smove);
        sacts.appendChild(sren);
        sacts.appendChild(sdel);
        sr.appendChild(sacts);
        sr.onclick = () => openSession('agent', s.id);
        group.appendChild(sr);
      });
    } else if (list.length) {
      group.appendChild(el('div', 'wscount', `${list.length} 个会话`));
    }
    box.appendChild(group);
  });
}

function renderAgentSessions() {
  renderAgentWorkspaces();
}

function renderSessionLists() {
  renderChatSessions();
  renderAgentWorkspaces();
}

function latestAgentSession() {
  const list = (SESSIONS || [])
    .filter(s => s && s.kind === 'agent')
    .sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
  return list.find(s => !s.empty) || list[0] || null;
}

async function loadSessions() {
  try {
    const r = await api('sessions');
    SESSIONS = r.sessions || [];
    WORKSPACES = r.workspaces || [];
    const def = r.workspace || {};
    DEFAULT_WORKSPACE_ID = def.id || '';
    if (!CURRENT_AGENT_WORKSPACE) {
      const lastWs = r.last_agent_workspace;
      CURRENT_AGENT_WORKSPACE = WORKSPACES.some(w => w.id === lastWs)
        ? lastWs : (def.id || (WORKSPACES[0] || {}).id || '');
    }
    fillSessionSelect('chat');
    fillSessionSelect('agent');
    renderSessionLists();
    let savedChat = '';
    let savedAgent = '';
    try {
      savedChat = localStorage.getItem('dlqq-chat-session') || '';
      savedAgent = localStorage.getItem('dlqq-agent-session') || '';
    } catch (e) {}
    if (!CURRENT_CHAT_SESSION) {
      const preferredChat = SESSIONS.some(s => s.id === savedChat)
        ? savedChat : r.last_chat_session;
      if (preferredChat) await openSession('chat', preferredChat);
    }
    const lastAgent = (r.last_agent_session || {})[CURRENT_AGENT_WORKSPACE];
    const savedAgentSession = SESSIONS.find(s => s.id === savedAgent &&
      !s.empty);
    const lastAgentSession = SESSIONS.find(s => s.id === lastAgent &&
      !s.empty);
    const latest = latestAgentSession();
    const preferredAgent = (savedAgentSession && savedAgentSession.id) ||
      (lastAgentSession && lastAgentSession.id) ||
      (latest && latest.id) || '';
    if (!CURRENT_AGENT_SESSION && preferredAgent) {
      await openSession('agent', preferredAgent);
    } else if (!CURRENT_AGENT_SESSION && CURRENT_AGENT_WORKSPACE) {
      // 首次启动也用正式草稿 ID 查询该工作区的权限，首条消息前不写入空会话。
      ensureAgentComposerState();
    }
  } catch (e) {
    /* 旧后端没有会话接口时不阻塞页面 */
  }
}

