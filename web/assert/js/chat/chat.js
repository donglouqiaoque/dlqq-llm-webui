/* 对话页的会话状态和消息渲染。 */
let chatAbort = null;
let CHAT_INFO = null;
let SRV_STARTING = false;
let HISTORY = [];                       // {role:'user'|'assistant', content}
let CHAT_CONTEXT_DATA = null;

function el(tag, cls, text) {
  const d = document.createElement(tag);
  if (cls) d.className = cls;
  if (text != null) d.textContent = text;
  return d;
}
function emptyHint() {
  if (!$('#chatBox').childElementCount) {
    $('#chatBox').appendChild(el('div', 'empty', '选一个模型，输入问题开始对话'));
  }
}
function chatThinkPreviewText(think) {
  if (!think || !think.pre) return '';
  const lines = String(think.pre.textContent || '')
    .split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  const last = lines.length ? lines[lines.length - 1] : '';
  return last.length > 110 ? last.slice(0, 110) + '…' : last;
}

function updateChatThinkPreview(think) {
  if (!think || !think.preview) return;
  think.preview.textContent = chatThinkPreviewText(think);
  think.preview.title = think.preview.textContent;
}

function renderMsg(role, text, ts, historyIndex) {
  const parts = contentParts(text);
  text = parts.text;
  const state = CHAT_STATES.get(CURRENT_CHAT_SESSION);
  const box = state ? chatStateRoot(state) : $('#chatBox');
  if (state && CURRENT_CHAT_SESSION === state.id) {
    const host = $('#chatBox');
    if (box.parentNode !== host) host.replaceChildren(box);
  }
  const empty = box.querySelector('.empty');
  if (empty) empty.remove();
  const wrap = el('div', 'msg ' + (role === 'user' ? 'user' : 'bot'));
  if (historyIndex !== undefined && historyIndex !== null) {
    wrap.dataset.historyIndex = String(historyIndex);
  }
  const av = el('div', 'avatar', role === 'user' ? '用户' : 'AI');
  const bubble = el('div', 'bubble');
  let think = null;
  if (role !== 'user') {
    const boxEl = el('details', 'thinking');
    boxEl.style.display = 'none';
    const summary = el('summary');
    summary.appendChild(el('span', 'think-label', '思考过程'));
    const preview = el('span', 'think-preview', '');
    summary.appendChild(preview);
    summary.appendChild(el('span', 'msgtime', nowStamp()));
    boxEl.appendChild(summary);
    const pre = el('pre', '');
    boxEl.appendChild(pre);
    bubble.appendChild(boxEl);
    think = { box: boxEl, pre, preview };
  }
  const body = el('div', 'body');
  if (role === 'user' && typeof renderMarkdown === 'function') {
    renderMarkdown(body, text || '');
  } else {
    body.textContent = text || '';
  }
  body.dataset.raw = text || '';
  appendMessageImages(body, parts.images);
  const meta = el('div', 'meta');
  meta.appendChild(el('span', '', ts || nowStamp()));
  if (role !== 'user') {
    const cp = el('a', '', '复制');
    cp.onclick = () => navigator.clipboard.writeText(body.dataset.raw || body.textContent).then(() => toast('已复制'));
    meta.appendChild(cp);
  }
  bubble.appendChild(body);
  bubble.appendChild(meta);
  wrap.appendChild(av);
  wrap.appendChild(bubble);
  if (role === 'user') addUserMessageActions(bubble, body);
  else attachAnswerActions(body);
  box.appendChild(wrap);
  $('#chatBox').scrollTop = $('#chatBox').scrollHeight;
  return { body, bubble, think };
}

function chatAtBottom() {
  const box = $('#chatBox');
  return box.scrollHeight - box.scrollTop - box.clientHeight < 80;
}

function chatScrollIf(stick) {
  if (!stick) return;
  const box = $('#chatBox');
  box.scrollTop = box.scrollHeight;
}

function chatEnsureState(id) {
  if (!id) return null;
  let state = CHAT_STATES.get(id);
  if (!state) {
    state = {
      id, history: [], contextData: null, usage: null, sessionUsage: null,
      root: null, abort: null, running: false, loaded: false,
      config: '', model: '', contextModel: '', usageModel: '',
      sessionUsageModel: '', thinking: 'default', title: '', titleSource: '',
      webSearch: false,
      historyStart: 0, historyTotal: 0, historyHasMore: false,
      historyOutline: [], historyLoading: false, needsRender: false,
      images: [], files: [], starting: false,
      draftText: '', draftCaretStart: 0, draftCaretEnd: 0, draftScrollTop: 0,
      imagePending: 0, filePending: 0,
      lazyArmed: false, lastScrollTop: 0, programmaticScroll: false,
    };
    CHAT_STATES.set(id, state);
  }
  return state;
}

function chatStateRoot(state) {
  if (!state.root) state.root = el('div', 'chat-view');
  return state.root;
}

function chatSyncState(state) {
  if (!state) return;
  HISTORY = state.history;
  CHAT_CONTEXT_DATA = (state.contextData &&
    (!state.contextData.model || !state.model ||
     state.contextData.model === state.model)) ? state.contextData : null;
  CHAT_USAGE = (state.usage &&
    (!state.usage.model || !state.model ||
     state.usage.model === state.model) &&
    (!state.usageModel || !state.model ||
     state.usageModel === state.model)) ? state.usage : null;
  let sessionUsage = state.sessionUsage;
  if (sessionUsage && state.sessionUsageModel && state.model &&
      state.sessionUsageModel !== state.model) {
    sessionUsage = { ...sessionUsage, cache_hit: null, cache_measured: false };
  }
  CHAT_SESSION_USAGE = sessionUsage;
  chatAbort = state.abort;
}

function chatAttachState(state) {
  if (!state) return;
  $('#chatBox').replaceChildren(chatStateRoot(state));
}

function chatRefreshControls(state) {
  if (!state || CURRENT_CHAT_SESSION !== state.id) return;
  $('#chatState').textContent = state.running ? '生成中…' : '';
  renderComposerPrimary('chat');
  updateModelButton('chat');
  syncChatWebSearchButton(state);
}

function chatWebSearchSupported() {
  const c = selectedChatConfig($('#chatConfig').value);
  return !!(c && ['ollama', 'openai'].includes(c.backend) &&
    c.tool_use !== 'none');
}

function syncChatWebSearchButton(state) {
  const btn = $('#btnChatWebSearch');
  if (!btn) return;
  const current = state || CHAT_STATES.get(CURRENT_CHAT_SESSION);
  const supported = chatWebSearchSupported();
  if (!supported && current) current.webSearch = false;
  const on = supported && !!(current && current.webSearch);
  btn.classList.toggle('off', !on);
  btn.textContent = on ? '联网工具 · 开' : '联网工具';
  btn.disabled = !supported || !!(current && (current.running || current.starting));
  btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  btn.title = supported
    ? (on ? '联网搜索和网页抓取已开启；再次点击关闭'
          : '开启联网搜索和网页抓取（dlqq MCP）')
    : '联网工具只支持可调用工具的 API 或 Ollama 模型';
}

async function saveChatState(state) {
  if (!state || !state.id || !state.history.length || state.deleted) return;
  try {
    const r = await api('sessions', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        id: state.id, kind: 'chat', workspace_id: '',
        history: state.history, history_start: state.historyStart,
        config: state.config || '',
        thinking: state.thinking || 'default',
        web_search: !!state.webSearch,
      }),
    });
    if (r.sessions) mergeSessionList(r.sessions);
    if (r.session && r.session.title) {
      applySessionTitle(state, r.session.title, r.session.title_source);
    }
    if (CURRENT_CHAT_SESSION === state.id && state.title) {
      $('#chatSessionTitle').textContent = state.title;
    }
  } catch (e) {
    /* 后台会话保存失败不应影响其他会话 */
  }
  renderChatSessions();
}

function chatApplyStateOptions(state) {
  if (!state) return;
  if (state.config && [...$('#chatConfig').options].some(o => o.value === state.config)) {
    $('#chatConfig').value = state.config;
  }
  if (state.thinking) $('#chatThinking').value = state.thinking;
  updateChatBackend();
  chatSyncState(state);
}

function chatShowState(state) {
  if (!state) return;
  composerFlush('chat');
  exitComposerFullscreen('chat');
  CURRENT_CHAT_SESSION = state.id;
  try { localStorage.setItem('dlqq-chat-session', state.id); } catch (e) {}
  const meta = SESSIONS.find(s => s.id === state.id);
  if (meta && meta.title) applySessionTitle(state, meta.title, meta.title_source);
  chatAttachState(state);
  chatSyncState(state);
  if (state.needsRender) {
    renderHistoryPreservingLive('chat', state);
    state.needsRender = false;
  }
  fillSessionSelect('chat', state.id);
  $('#chatSessionTitle').textContent = state.title || '';
  chatApplyStateOptions(state);
  chatRefreshControls(state);
  updateChatContextMeter();
  renderImagePreviews('chat');
  renderFileChips('chat');
  composerActivate('chat', state);
  const box = $('#chatBox');
  box.scrollTop = box.scrollHeight;
  renderChatSessions();
  renderConversationRail('chat');
  scrollConversationToBottom('chat');
}
