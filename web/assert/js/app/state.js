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
let MCP_DEFAULTS = {};               // dlqq-mcp 切换传输时的表单预设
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
let AGENT_DISABLED_SERVERS = new Set(); // 暂时禁用的服务器保留会话勾选，不能发起调用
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
