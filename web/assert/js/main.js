/* ---------------- 对话：侧栏 + 消息流 + 底部输入 ---------------- */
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

function renderChatHistory(state) {
  if (!state) return;
  HISTORY_RENDER_LOCK = true;
  const root = chatStateRoot(state);
  root.innerHTML = '';
  if (!state.history.length) {
    root.innerHTML = '<div class="empty">选择对话模型后开始对话</div>';
    HISTORY_RENDER_LOCK = false;
    return;
  }
  if (state.historyHasMore) {
    const more = el('button', 'history-more',
      state.historyLoading ? '加载中…' : '加载更早消息');
    more.type = 'button';
    more.onclick = () => loadOlderHistory('chat');
    root.appendChild(more);
  }
  state.history.forEach((m, i) => {
    const index = state.historyStart + i;
    if (m.role === 'assistant') {
      if (Array.isArray(m.steps) && m.steps.length) {
        agentRenderSavedTurn(m, index, root);
      } else {
        const out = agentMsg('assistant', '', m.ts, index, root);
        const a = agentEnsureAnswer(out);
        a.raw = m.content || '';
        a.body.dataset.raw = a.raw;
        if (typeof renderMarkdown === 'function') renderMarkdown(a.body, a.raw);
        else a.body.textContent = a.raw;
        attachAnswerActions(a.body);
        if (m.usage) attachAnswerStats(a, m.usage);
        out.turn.classList.remove('running');
        out.title.textContent = m.duration ? `已完成 · 用时 ${m.duration}` : '已完成';
      }
    } else {
      agentMsg('user', m.content || '', m.ts, index, root, '用户');
    }
  });
  HISTORY_RENDER_LOCK = false;
}

function renderAgentHistory(state) {
  if (!state) return;
  HISTORY_RENDER_LOCK = true;
  const root = agentStateRoot(state);
  root.innerHTML = '';
  if (!state.history.length) {
    root.innerHTML = '<div class="empty">选择支持工具调用的模型和 MCP 服务器</div>';
    HISTORY_RENDER_LOCK = false;
    return;
  }
  if (state.historyHasMore) {
    const more = el('button', 'history-more',
      state.historyLoading ? '加载中…' : '加载更早消息');
    more.type = 'button';
    more.onclick = () => loadOlderHistory('agent');
    root.appendChild(more);
  }
  state.history.forEach((m, i) => {
    const index = state.historyStart + i;
    if (m.role === 'assistant') {
      if (Array.isArray(m.steps) && m.steps.length) {
        agentRenderSavedTurn(m, index);
      } else {
        const out = agentMsg('assistant', '', m.ts, index);
        const a = agentEnsureAnswer(out);
        a.raw = m.content || '';
        a.body.dataset.raw = a.raw;
        if (typeof renderMarkdown === 'function') renderMarkdown(a.body, a.raw);
        else a.body.textContent = a.raw;
        attachAnswerActions(a.body);
        if (m.usage) attachAnswerStats(a, m.usage);
        out.turn.classList.remove('running');
        out.title.textContent = m.duration ? `已完成 · 用时 ${m.duration}` : '已完成';
      }
    } else {
      agentMsg('user', m.content || '', m.ts, index);
    }
  });
  HISTORY_RENDER_LOCK = false;
}

function historyLiveNodes(root) {
  if (!root) return [];
  return [...root.children].filter(node =>
    node && !node.classList.contains('history-more') &&
    node.dataset.historyIndex === undefined);
}

// 运行中补历史页时只前插旧消息，保留当前 live turn 的 DOM（以及滚动和
// pending 插话）；否则整体重渲染会把正在输出的回答节点一起清掉。
function renderHistoryPreservingLive(kind, state) {
  if (!state) return;
  const root = kind === 'chat' ? chatStateRoot(state) : agentStateRoot(state);
  const live = historyLiveNodes(root);
  if (kind === 'chat') renderChatHistory(state);
  else renderAgentHistory(state);
  // 轮次已经完成并写入 history 时，live 节点就是 history 里同一轮，
  // 再追加会渲染出第二份回答；只有仍在运行的轮次才保留 live DOM。
  const keepLive = !!state.running || !!state.turnOut;
  if (live.length && keepLive) {
    const empty = root.querySelector('.empty');
    if (empty) empty.remove();
    live.forEach(node => root.appendChild(node));
  }
}

function conversationBox(kind) {
  if (kind === 'chat') return $('#chatBox');
  if (kind === 'qq') return $('#qqChat');
  return $('#agentBox');
}

function ensureConversationRail(kind) {
  const main = document.querySelector('#' + kind + ' .chatmain');
  if (!main) return null;
  let rail = main.querySelector('.conversation-rail');
  if (!rail) {
    rail = el('div', 'conversation-rail');
    main.appendChild(rail);
  }
  return rail;
}

function positionConversationRail(kind) {
  const rail = ensureConversationRail(kind);
  const box = conversationBox(kind);
  if (!rail || !box) return;
  // 轨道对齐消息区（不是整个 chatmain）的垂直中线，高度也按消息区收紧。
  rail.style.top = ((box.offsetTop || 0) + (box.clientHeight || 0) / 2) + 'px';
  rail.style.transform = 'translateY(-50%)';
  const max = Math.max(120, Math.min(440, (box.clientHeight || 400) - 140));
  rail.style.maxHeight = max + 'px';
}

function conversationState(kind) {
  if (kind === 'chat') return CHAT_STATES.get(CURRENT_CHAT_SESSION);
  if (kind === 'qq') return (typeof QQ_HISTORY_STATE !== 'undefined')
    ? QQ_HISTORY_STATE : null;
  return AGENT_STATES.get(CURRENT_AGENT_SESSION);
}

function updateRailActive(kind) {
  const state = conversationState(kind);
  const box = conversationBox(kind);
  const rail = ensureConversationRail(kind);
  if (!state || !box || !rail) return;
  let visibleIndex = -1;
  const rows = box.querySelectorAll('.msg[data-history-index]');
  for (const row of rows) {
    if ((row.offsetTop || 0) <= box.scrollTop + 24) {
      visibleIndex = Number(row.dataset.historyIndex);
    } else {
      break;
    }
  }
  let active = null;
  (state.historyOutline || []).forEach(entry => {
    if (entry.index <= visibleIndex) active = entry.index;
  });
  rail.querySelectorAll('.conversation-mark').forEach(mark => {
    mark.classList.toggle('on', mark.dataset.index === String(active));
  });
  const activeMark = rail.querySelector('.conversation-mark.on');
  if (activeMark) {
    const target = activeMark.offsetTop - (rail.clientHeight - activeMark.offsetHeight) / 2;
    rail.scrollTop = Math.max(0, target);
  }
}

function renderConversationRail(kind) {
  const state = conversationState(kind);
  const rail = ensureConversationRail(kind);
  if (!state || !rail) return;
  rail.innerHTML = '';
  const outline = state.historyOutline || [];
  if (outline.length < 2) {
    rail.style.display = 'none';
    return;
  }
  rail.style.display = '';
  positionConversationRail(kind);
  outline.forEach(entry => {
    const mark = el('button', 'conversation-mark');
    mark.type = 'button';
    mark.dataset.index = String(entry.index);
    mark.title = (entry.ts ? entry.ts + ' ' : '') + (entry.prompt || '');
    mark.onclick = () => jumpToHistory(kind, entry.index);
    rail.appendChild(mark);
  });
  updateRailActive(kind);
}

// 程序化滚动期间不触发懒加载，避免“打开会话就自动补完所有历史”。
function withProgrammaticScroll(kind, fn) {
  const state = conversationState(kind);
  const box = conversationBox(kind);
  if (state) state.programmaticScroll = true;
  try {
    fn();
  } finally {
    requestAnimationFrame(() => {
      if (!state) return;
      state.programmaticScroll = false;
      state.lastScrollTop = box ? box.scrollTop : 0;
    });
  }
}

async function loadOlderHistory(kind) {
  if (kind === 'qq') {
    return typeof qqLoadOlderHistory === 'function'
      ? qqLoadOlderHistory() : false;
  }
  const state = conversationState(kind);
  if (!state || HISTORY_RENDER_LOCK || SESSION_LOADING ||
      state.historyLoading || !state.historyHasMore) {
    return false;
  }
  state.historyLoading = true;
  state.lazyArmed = false;
  const box = conversationBox(kind);
  const oldHeight = box ? box.scrollHeight : 0;
  const oldTop = box ? box.scrollTop : 0;
  try {
    const r = await api('sessions?id=' + encodeURIComponent(state.id) +
      `&history_page=1&history_turns=${HISTORY_TURNS}&history_before=${state.historyStart}`);
    if (!r.ok || !r.session) return false;
    state.history = (r.session.history || []).concat(state.history);
    state.historyStart = r.history_start ?? 0;
    state.historyTotal = r.history_total ?? state.history.length;
    state.historyHasMore = !!r.history_has_more;
    state.historyOutline = r.history_outline || state.historyOutline;
    const active = conversationState(kind) === state;
    if (active) {
      withProgrammaticScroll(kind, () => {
        renderHistoryPreservingLive(kind, state);
        if (box) box.scrollTop = oldTop + Math.max(0, box.scrollHeight - oldHeight);
      });
      renderConversationRail(kind);
    } else {
      state.needsRender = true;
    }
    return true;
  } catch (e) {
    return false;
  } finally {
    state.historyLoading = false;
  }
}

async function jumpToHistory(kind, index) {
  const state = conversationState(kind);
  if (!state) return;
  let guard = 0;
  while (state.historyStart > index && state.historyHasMore && guard < 100) {
    guard += 1;
    const ok = await loadOlderHistory(kind);
    if (!ok) break;
  }
  const box = conversationBox(kind);
  const row = box && box.querySelector(`.msg[data-history-index="${index}"]`);
  if (row) {
    if (state) {
      state.lazyArmed = false;
      state.programmaticScroll = true;
    }
    row.scrollIntoView({ block: 'start', behavior: 'smooth' });
    updateRailActive(kind);
    setTimeout(() => {
      if (!state) return;
      state.programmaticScroll = false;
      state.lastScrollTop = box ? box.scrollTop : 0;
    }, 520);
  }
}

function scrollConversationToBottom(kind) {
  const box = conversationBox(kind);
  if (!box) return;
  const state = conversationState(kind);
  if (state) state.programmaticScroll = true;
  const apply = () => {
    box.scrollTop = box.scrollHeight;
    positionConversationRail(kind);
    updateRailActive(kind);
  };
  const done = () => {
    apply();
    if (!state) return;
    state.programmaticScroll = false;
    state.lazyArmed = false;
    state.lastScrollTop = box.scrollTop;
  };
  requestAnimationFrame(() => {
    apply();
    requestAnimationFrame(apply);
  });
  setTimeout(apply, 80);
  setTimeout(done, 260);
}

function armLazyLoad(kind) {
  const state = conversationState(kind);
  if (state && !state.programmaticScroll) state.lazyArmed = true;
}

function initConversationRails() {
  ['chat', 'agent'].forEach(kind => {
    ensureConversationRail(kind);
    positionConversationRail(kind);
    const box = conversationBox(kind);
    if (!box) return;
    box.addEventListener('scroll', () => {
      updateRailActive(kind);
      const state = conversationState(kind);
      if (!state) return;
      const top = box.scrollTop;
      if (state.programmaticScroll) {
        state.lastScrollTop = top;
        return;
      }
      const upward = top < state.lastScrollTop - 2;
      state.lastScrollTop = top;
      // 只有“用户主动向上滚动 + 接近顶部 + 已加载过初始页”才补更早历史。
      // 初始页不足一屏时保持不动，把「加载更早消息」按钮留在顶部给用户点。
      if (!state.lazyArmed || !upward || top >= 48) return;
      loadOlderHistory(kind);
    }, { passive: true });
    ['wheel', 'touchstart', 'pointerdown'].forEach(evt => {
      box.addEventListener(evt, () => armLazyLoad(kind), { passive: true });
    });
  });
  window.addEventListener('resize', () => {
    ['chat', 'agent'].forEach(kind => {
      positionConversationRail(kind);
      updateRailActive(kind);
    });
    positionConversationRail('qq');
    updateRailActive('qq');
  });
  if (typeof ResizeObserver !== 'undefined') {
    ['chat', 'agent'].forEach(kind => {
      const main = document.querySelector('#' + kind + ' .chatmain');
      if (main) new ResizeObserver(() => {
        positionConversationRail(kind);
        updateRailActive(kind);
      }).observe(main);
    });
  }
}

// 把历史拼成一条提示词：第一条用户话直接给，后面的轮次自带「用户：」「助手：」标记，
// 后端会在末尾补上「助手：」，正好拼成模型训练时的格式。
function promptText() {
  if (!HISTORY.length) return '';
  let t = HISTORY[0].content;
  for (let i = 1; i < HISTORY.length; i++) {
    t += '\n' + (HISTORY[i].role === 'assistant' ? '助手：' : '用户：') + HISTORY[i].content;
  }
  const limit = ((CHAT_INFO && CHAT_INFO.block_size) || 256) * 3;
  while (t.length > limit && HISTORY.length > 2) {
    HISTORY.shift();                      // 丢最早的一问一答
    HISTORY.shift();
    t = promptText();
  }
  return t;
}

async function send() {
  const text = $('#chatInput').value.trim();
  if (!text && !imageDraft('chat').length && !fileDraft('chat').length) return;
  if (imagePending('chat') || filePending('chat')) {
    return toast('图片或文件还在读取，请稍候再发送');
  }
  const cfgName = $('#chatConfig').value;
  if (!cfgName) { toast('先选一个配置'); return; }
  const selected = CHAT_CONFIGS.find(x => x.name === cfgName) || {};
  if (!CURRENT_CHAT_SESSION) CURRENT_CHAT_SESSION = newSessionId();
  const state = chatEnsureState(CURRENT_CHAT_SESSION);
  if (!state) return;
  if (state.running || state.starting) return toast('该会话正在生成，请先停止');
  state.starting = true;
  renderComposerPrimary('chat');
  const remoteChat = ['ollama', 'openai', 'cli'].includes(selected.backend);
  if (state.webSearch && !remoteChat) {
    state.webSearch = false;
    syncChatWebSearchButton(state);
    return toast('联网工具只支持可调用工具的 API 或 Ollama 模型');
  }
  if (!remoteChat && !(await ensurePy('chat'))) {
    state.starting = false;
    renderComposerPrimary('chat');
    return;
  }
  if (imageDraft('chat').length && selected.backend !== 'ollama' &&
      selected.backend !== 'openai') {
    state.starting = false;
    renderComposerPrimary('chat');
    return toast('当前模型只支持文本');
  }
  state.loaded = true;
  state.config = cfgName;
  state.model = cfgName;
  state.thinking = ($('#chatThinking') && $('#chatThinking').value) || 'default';
  state.contextData = null;
  state.contextModel = cfgName;
  state.usage = null;
  state.usageModel = cfgName;
  chatSyncState(state);
  exitComposerFullscreen('chat');
  composerClearDraft('chat', state);
  $('#chatInput').value = '';
  $('#chatInput').style.height = 'auto';
  const userContent = userMessageContent(text, 'chat');
  const userTs = nowStamp();
  const userIndex = state.historyStart + state.history.length;
  state.history.push({ role: 'user', content: userContent, ts: userTs });
  state.historyTotal = Math.max(state.historyTotal, userIndex + 1);
  state.historyOutline = (state.historyOutline || []).concat([{
    index: userIndex, ts: userTs, prompt: text.slice(0, 80),
  }]);
  const root = chatStateRoot(state);
  if (root.parentNode !== $('#chatBox')) $('#chatBox').replaceChildren(root);
  agentMsg('user', userContent, userTs, userIndex, root, '用户');
  clearImages('chat');
  clearFiles('chat');
  updateChatContextMeter();
  renderConversationRail('chat');
  const out = agentMsg('assistant', '', null, null, root);
  out.turn.classList.add('running');
  out.title.textContent = '运行中…';
  state.running = true;
  state.abort = new AbortController();
  chatAbort = state.abort;
  chatRefreshControls(state);
  const sid = state.id;
  const isActive = () => CURRENT_CHAT_SESSION === sid;
  let acc = '';
  let sawDone = false;
  let sawError = false;
  const cards = [];
  try {
    // 新会话先保存首条问题与回退标题，标题模型请求在后台异步进行。
    if (!SESSIONS.some(s => s.id === sid)) await saveChatState(state);
    // 本地字符级模型只接收当前一句；附件路径已经拼进 userContent，必须一起给它。
    const localText = typeof userContent === 'string' ? userContent : text;
    const modelHistory = remoteChat
      ? state.history.map(({ steps, ...item }) => item)
      : state.history;
    const payload = remoteChat
      ? { config: cfgName, messages: modelHistory,
          history_start: state.historyStart,
          session_id: sid, thinking: state.thinking,
          web_search: !!state.webSearch }
      : { config: cfgName, text: localText };
    const resp = await fetch(`/api/chat?t=${TOKEN}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      // 本地小模型默认只发当前这一句；Ollama/API 后端发送完整 messages
      body: JSON.stringify(payload),
      signal: state.abort.signal });
    if (!resp.ok) {
      const a = agentEnsureAnswer(out);
      a.raw = '请求失败：' + (await resp.text());
      out.failed = true;
      flushStreamMarkdown(a.body, a.raw);
      return;
    }
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        const ev = /event: (\w+)\ndata: ([\s\S]*)/.exec(chunk);
        if (!ev) continue;
        const data = JSON.parse(ev[2]);
        const active = isActive();
        const stick = active ? chatAtBottom() : false;
        if (ev[1] === 'meta') { CHAT_INFO = data.info; }
        else if (ev[1] === 'compaction') {
          renderCompactionProgress(out, data);
          chatScrollIf(stick);
        }
        else if (ev[1] === 'inject') {
          agentRenderInjections(out, data.items || []);
          chatScrollIf(stick);
        }
        else if (ev[1] === 'context') {
          state.contextData = data;
          state.contextModel = state.model;
          if (active) {
            chatSyncState(state);
            updateChatContextMeter();
          }
        }
        else if (ev[1] === 'reasoning') {
          const think = agentEnsureThink(out);
          agentThinkText(think).textContent += data.text || '';
          agentUpdateThinkPreview(think);
          chatScrollIf(stick);
        } else if (ev[1] === 'tool') {
          flushAgentAnswers(out);
          let card = agentFindToolCard(cards, data);
          if (!card) {
            card = agentToolCard(data.name, data.arguments || {}, out,
                                 '执行中…', data.index);
            cards.push(card);
          } else {
            card.name = data.name || card.name;
            card.args = data.arguments || {};
            card.details._args = card.args;
            card.pre.textContent = JSON.stringify(card.args, null, 2);
          }
          agentToolStatus(card, '执行中…');
          chatScrollIf(stick);
        } else if (ev[1] === 'tool_result') {
          const card = agentFindToolCard(cards, data);
          if (card) {
            card.done = true;
            card.details.dataset.isError = data.is_error ? '1' : '0';
            renderAgentToolResult(card, data.name || card.name,
                                  data.text, data.is_error);
            if (data.is_error) {
              card.details.classList.add('err');
              agentToolStatus(card, '失败');
            } else {
              agentToolStatus(card, '完成');
            }
          }
          chatScrollIf(stick);
        } else if (ev[1] === 'token') {
          if (!data.text) {
            chatScrollIf(stick);
            continue;
          }
          if (data.commentary) {
            const progress = agentEnsureAnswer(out, true);
            progress.body.dataset.commentary = '1';
            progress.raw = progress.body.dataset.raw = data.text;
            flushStreamMarkdown(progress.body, progress.raw);
            chatScrollIf(stick);
            continue;
          }
          acc += data.text;
          const a = agentEnsureAnswer(out);
          a.raw += data.text;
          a.body.dataset.raw = a.raw;
          scheduleStreamMarkdown(a.body, a.raw);
          if (active) updateChatContextMeter(acc);
          chatScrollIf(stick);
        } else if (ev[1] === 'done') {
          sawDone = true;
          acc = data.text || acc;
          if (data.reasoning) {
            // 思考内容通常已经通过 reasoning 事件流式渲染。done 再带完整
            // reasoning 时不能直接追加新思考卡片：此时最后节点是回答，追加
            // 会让后面的 agentEnsureAnswer() 再建一个回答，出现重复回答。
            let think = out.flow.lastElementChild;
            if (think && think.classList.contains('agent-think')) {
              think = think._think || null;
            } else {
              const existing = [...out.flow.querySelectorAll('.agent-think')].pop();
              think = existing ? (existing._think || null) : null;
            }
            if (!think) {
              think = agentEnsureThink(out);
              const firstAnswer = out.flow.querySelector('.agent-answer');
              if (firstAnswer) out.flow.insertBefore(think.box, firstAnswer);
            }
            const text = agentThinkText(think);
            if (!text.textContent) text.textContent = data.reasoning;
            agentUpdateThinkPreview(think);
          }
          // done 汇总整轮正文。每个工具前后的回答都已经单独渲染。
          if (data.text && !out.answers.some(item => !item.body.dataset.commentary && item.raw)) {
            agentEnsureAnswer(out).raw = data.text;
          }
          flushAgentAnswers(out, true);
          if (data.usage) {
            out.usage = data.usage;
            state.usage = data.usage;
            state.usageModel = state.model;
            if (data.session_usage) {
              state.sessionUsage = data.session_usage;
              state.sessionUsageModel = state.model;
            }
            attachTurnUsage(out, data.usage);
            if (active) {
              chatSyncState(state);
              updateChatContextMeter();
            }
          }
          chatScrollIf(stick);
        } else if (ev[1] === 'error') {
          sawError = true;
          out.failed = true;
          const a = agentEnsureAnswer(out);
          const notice = '错误：' + (data.error || '未知错误');
          a.raw = a.raw ? a.raw + '\n\n' + notice : notice;
          a.body.dataset.raw = a.raw;
          flushStreamMarkdown(a.body, a.raw);
          chatScrollIf(stick);
        }
      }
    }
    if (!sawDone && !sawError) {
      out.failed = true;
      const a = agentEnsureAnswer(out);
      const notice = '连接中断：未收到完成事件';
      a.raw = a.raw ? a.raw + '\n\n' + notice : notice;
      flushStreamMarkdown(a.body, a.raw);
    }
    if (isActive()) updateChatContextMeter();
  } catch (e) {
    let a = out.answers[out.answers.length - 1];
    if (!a) a = agentEnsureAnswer(out);
    if (e.name === 'AbortError') {
      out.failed = 'stopped';
      a.raw = a.raw ? a.raw + '\n\n（已停止）' : '（已停止）';
      flushStreamMarkdown(a.body, a.raw);
    } else {
      out.failed = true;
      const notice = '出错：' + e.message;
      a.raw = a.raw ? a.raw + '\n\n' + notice : notice;
      flushStreamMarkdown(a.body, a.raw);
    }
  } finally {
    out.turn.classList.remove('running');
    const elapsed = agentDuration(Date.now() - out.startedAt);
    if (out.failed === 'stopped') out.title.textContent = `已停止 · 用时 ${elapsed}`;
    else if (out.failed) out.title.textContent = `失败 · 用时 ${elapsed}`;
    else if (acc) out.title.textContent = `已完成 · 用时 ${elapsed}`;
    else out.title.textContent = `未完成 · 用时 ${elapsed}`;
    flushAgentAnswers(out, true);
    const persistedSteps = (() => {
      try { return agentCollectSteps(out); }
      catch (e) { return []; }
    })();
    if (acc || persistedSteps.length) {
      state.history.push({
        role: 'assistant', content: acc, ts: nowStamp(),
        steps: persistedSteps, duration: elapsed,
        failed: out.failed || false,
        usage: out.usage || null,
      });
      state.historyTotal = Math.max(state.historyTotal,
        state.historyStart + state.history.length);
    }
    state.running = false;
    state.starting = false;
    state.abort = null;
    if (isActive()) {
      chatAbort = null;
      chatSyncState(state);
      chatRefreshControls(state);
      updateChatContextMeter();
    }
    renderChatSessions();
    renderConversationRail('chat');
    await saveChatState(state);
  }
}

$('#btnSend').onclick = () => composerPrimaryAction('chat');
$('#btnChatPlus').onclick = () => openPlusMenu('chat');
$('#btnChatModel').onclick = () => openModelMenu('chat');
$('#btnChatWebSearch').onclick = () => {
  const state = CURRENT_CHAT_SESSION
    ? CHAT_STATES.get(CURRENT_CHAT_SESSION) : null;
  if (!state) return;
  if (!chatWebSearchSupported()) {
    return toast('联网工具只支持可调用工具的 API 或 Ollama 模型');
  }
  state.webSearch = !state.webSearch;
  syncChatWebSearchButton(state);
  if (state.history.length) saveChatState(state);
};
$('#btnChatSideNew').onclick = newChatSession;
$('#btnChatRailNew').onclick = () => { setSideCollapsed('chat', false); newChatSession(); };
$('#btnAgentRailNew').onclick = () => { setSideCollapsed('agent', false); agentNewChat(); };
$('#chatInput').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
});
$('#chatInput').addEventListener('input', e => {
  composerAutoGrow('chat');
  composerNoteInput('chat');
});
emptyHint();
initConversationRails();
bindImageViewer();

/* ---------------- 服务页：会话 / 日志 两个子页 ---------------- */
const SRV_STREAMS = new Map();

function srvMsg(role, text, model, ms, reasoning) {
  const box = $('#srvChat');
  const empty = box.querySelector('.empty');
  if (empty) empty.remove();
  const wrap = el('div', 'msg ' + (role === 'user' ? 'user' : 'bot'));
  wrap.appendChild(el('div', 'avatar', role === 'user' ? '用户' : 'AI'));
  const bubble = el('div', 'bubble');
  let think = null;
  if (role !== 'user' && reasoning) {
    think = el('details', 'thinking');
    think.open = true;
    const summary = el('summary');
    summary.appendChild(el('span', '', '思考过程'));
    summary.appendChild(el('span', 'msgtime', nowStamp()));
    think.appendChild(summary);
    think.appendChild(el('pre', '', reasoning));
    bubble.appendChild(think);
  }
  const body = el('div', 'body');
  if (role === 'user') {
    if (typeof renderMarkdown === 'function') renderMarkdown(body, text || '');
    else body.textContent = text || '';
    body.dataset.raw = text || '';
  } else {
    body.dataset.raw = text || '';
    if (typeof renderMarkdown === 'function') renderMarkdown(body, text || '');
    else body.textContent = text || '';
  }
  bubble.appendChild(body);
  const meta = el('div', 'meta');
  meta.appendChild(el('span', '', nowStamp()));
  if (model) meta.appendChild(el('span', '', model + (ms ? ' · ' + ms + 'ms' : '')));
  bubble.appendChild(meta);
  wrap.appendChild(bubble);
  if (role === 'user') addUserMessageActions(bubble, body);
  else attachAnswerActions(body);
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
  return { body, bubble, meta, think };
}

function srvEnsureThink(st) {
  if (st.think) return st.think;
  const box = el('details', 'thinking');
  box.open = true;
  const summary = el('summary');
  summary.appendChild(el('span', '', '思考过程'));
  summary.appendChild(el('span', 'msgtime', nowStamp()));
  box.appendChild(summary);
  const pre = el('pre', '');
  box.appendChild(pre);
  st.bubble.insertBefore(box, st.body);
  st.think = { box, pre };
  return st.think;
}

function srvStart(d) {
  if (!d.id) return;
  srvMsg('user', d.user, d.model);
  const st = srvMsg('assistant', '', d.model);
  st.text = '';
  st.reasoning = '';
  SRV_STREAMS.set(d.id, st);
}

function srvDelta(d) {
  const st = SRV_STREAMS.get(d.id);
  if (!st || !d.text) return;
  st.text += d.text;
  st.body.textContent = st.text;
  st.body.dataset.raw = st.text;
  $('#srvChat').scrollTop = $('#srvChat').scrollHeight;
}

function srvReasoning(d) {
  const st = SRV_STREAMS.get(d.id);
  if (!st || !d.text) return;
  const think = srvEnsureThink(st);
  think.pre.textContent += d.text;
  $('#srvChat').scrollTop = $('#srvChat').scrollHeight;
}

function srvDone(d) {
  const st = SRV_STREAMS.get(d.id);
  if (!st) {
    // 兼容旧版服务只发最终事件
    srvMsg('user', d.user, d.model, d.ms);
    srvMsg('assistant', d.assistant, d.model, d.ms, d.reasoning);
    return;
  }
  if (d.reasoning && !st.reasoning) {
    const think = srvEnsureThink(st);
    think.pre.textContent = d.reasoning;
  }
  if (d.assistant != null) st.text = d.assistant;
  st.body.dataset.raw = st.text || '';
  if (typeof renderMarkdown === 'function') renderMarkdown(st.body, st.text || '');
  else st.body.textContent = st.text || '';
  if (d.ms && st.meta) {
    st.meta.appendChild(el('span', '', d.ms + 'ms'));
  }
  SRV_STREAMS.delete(d.id);
  $('#srvChat').scrollTop = $('#srvChat').scrollHeight;
}

function srvError(d) {
  const st = d.id && SRV_STREAMS.get(d.id);
  if (st) {
    st.body.textContent = '错误：' + (d.error || '未知错误');
    SRV_STREAMS.delete(d.id);
  }
}

function srvEmbed(d) {
  const box = $('#srvEmbed');
  const empty = box.querySelector('.empty');
  if (empty) empty.remove();
  const card = el('div', 'embedcard');
  const top = el('div', 'etop');
  top.appendChild(el('span', 'emodel', d.model || 'embedding'));
  top.appendChild(el('span', 'etime',
    new Date().toLocaleTimeString('zh-CN', { hour12: false })));
  card.appendChild(top);
  const count = d.count || 1;
  const dims = d.dimensions || 0;
  const ms = d.ms || 0;
  const tokens = d.tokens || 0;
  card.appendChild(el('div', 'emeta',
    `${count} 条 · ${dims} 维 · ${ms}ms` +
    (tokens ? ` · ${tokens} tokens` : '') +
    (d.encoding ? ` · ${d.encoding}` : '')));
  card.appendChild(el('div', 'einput', d.input_preview || '（空）'));
  if (Array.isArray(d.vector) && d.vector.length) {
    const details = el('details', 'thinking');
    details.appendChild(el('summary', '',
      `向量数据（${dims} 维）` + (d.vector_truncated ? ' · 第 1 条' : '')));
    details.appendChild(el('pre', '', JSON.stringify(d.vector)));
    card.appendChild(details);
  }
  box.appendChild(card);
  box.scrollTop = box.scrollHeight;
}
document.querySelectorAll('.subtabs button[data-srv]').forEach(b => b.onclick = () => {
  document.querySelectorAll('.subtabs button[data-srv]').forEach(x => x.classList.remove('on'));
  b.classList.add('on');
  const which = b.dataset.srv;
  $('#srvChat').style.display = which === 'chat' ? 'block' : 'none';
  $('#srvEmbed').style.display = which === 'embed' ? 'flex' : 'none';
  $('#srvLog').style.display = which === 'log' ? 'block' : 'none';
});
$('#btnClearSrv').onclick = () => {
  $('#srvChat').innerHTML = '<div class="empty">这里显示模型对话内容</div>';
  $('#srvLog').textContent = '';
  $('#srvEmbed').innerHTML = '<div class="empty">这里显示 embedding 请求摘要</div>';
};

$('#btnSrvStart').onclick = async () => {
  const btn = $('#btnSrvStart');
  const cfg = $('#srvConfig').value;
  const cfgObj = cfg ? selectedServiceConfig(cfg) : null;
  const needPy = cfgObj ? cfgObj.backend !== 'ollama'
                        : SERVICE_CONFIGS.some(c => c.backend !== 'ollama');
  btn.disabled = true;
  btn.textContent = '启动中…';
  SRV_STARTING = true;
  $('#srvState').textContent = '启动中…';
  $('#srvUrl').textContent = '';
  let started = false;
  try {
    if (needPy && !(await ensurePy('srv'))) return;
    const r = await api('server/start', {method:'POST', headers:{'Content-Type':'application/json'},
                                         body: JSON.stringify({port: +$('#srvPort').value,
                                                               configs: cfg ? [cfg] : []})});
    if (!r.ok) { toast('启动失败：' + r.error); return; }
    started = true;
    $('#btnSrvStart').disabled = true;
    $('#btnSrvStop').disabled = false;
    $('#srvState').textContent = '运行中';
    $('#srvUrl').textContent = `http://127.0.0.1:${r.port}/v1`;
  } catch (e) {
    toast('启动失败：' + e.message);
  } finally {
    SRV_STARTING = false;
    if (!started) {
      btn.disabled = false;
      btn.textContent = '启动服务';
      $('#srvState').textContent = '未运行';
    }
  }
};
$('#btnSrvStop').onclick = async () => {
  await api('server/stop', {method:'POST'});
  $('#btnSrvStart').disabled = false;
  $('#btnSrvStart').textContent = '启动服务';
  $('#btnSrvStop').disabled = true;
  $('#srvState').textContent = '已停止'; $('#srvUrl').textContent = '';
};

async function signOne(mode, file) {
  $('#signState').textContent = '执行中…';
  const r = await api('sign', { method:'POST', headers:{'Content-Type':'application/json'},
                                body: JSON.stringify({ mode, file }) });
  $('#signState').textContent = r.ok ? '完成' : '失败';
  $('#signOut').textContent = (r.out || '') + (r.err ? '\n[stderr]\n' + r.err : '');
  await loadModels();            // 重新拉一次，签名状态才会更新
  renderSignList();
}
function renderSignList() {
  const box = $('#sigList');
  if (!MODELS.length) {
    box.innerHTML = '<div class="empty">model\\ 下还没有标准模型目录</div>';
    return;
  }
  box.innerHTML = MODELS.map(m => `
    <div class="sigrow">
      <div class="name">${esc(m.path)}
        <div class="muted">${m.size_mb} MB · ${m.mtime}</div>
      </div>
      <span class="state ${m.signed ? 'ok' : 'no'}">${m.signed ? '数字签名已生成' : '数字签名未生成'}</span>
      ${m.signed
        ? `<button data-sign="verify" data-file="${m.path}">校验签名</button>
           <button data-sign="compute" data-file="${m.path}">重新生成</button>`
        : `<button class="primary" data-sign="compute" data-file="${m.path}">生成数字签名</button>`}
    </div>`).join('');
  box.querySelectorAll('button[data-sign]').forEach(b =>
    b.onclick = () => signOne(b.dataset.sign, b.dataset.file));
}
$('#btnRefreshSign').onclick = async () => { await loadModels(); renderSignList(); };

// ---- 刷新页面后把后端状态同步回来（训练/服务可能还在跑）----
async function backfillTrainLog() {
  try {
    const lg = await api('train/log');
    if (!lg.ok) return;
    const raw = lg.raw || (lg.lines && lg.lines.length ? lg.lines.join('\n') + '\n' : '');
    if (!raw) return;
    trainReset();
    trainWrite(raw);
  } catch (e) { /* 忽略 */ }
}

async function syncState() {
  const [tr, sv] = await Promise.all([api('train/status'), api('server/status')]);
  if (tr.ok) {
    if (tr.running) {
      $('#btnTrainStart').disabled = true;
      $('#btnTrainResume').disabled = true;
      $('#btnTrainStop').disabled = false;
      $('#trainState').textContent = '训练中 · ' + (tr.config || '');
      if (tr.config && tr.config !== syncState._applied) {
        applyConfigSelection(tr.config);      // 只在状态变化时切一次，避免每 5 秒抢用户的选择
        syncState._applied = tr.config;
      }
    } else if (!$('#btnTrainStart').disabled) {
      syncState._applied = null;
      $('#trainState').textContent = '未运行';
    } else {
      // 之前是"训练中"，现在停了：把按钮恢复
      $('#btnTrainStart').disabled = false;
      $('#btnTrainResume').disabled = false;
      $('#btnTrainStop').disabled = true;
      $('#trainState').textContent = '已结束';
      syncState._applied = null;
    }
  }
  if (sv.ok) {
    if (sv.running) {
      $('#btnSrvStart').disabled = true;
      $('#btnSrvStart').textContent = '启动服务';
      $('#btnSrvStop').disabled = false;
      $('#srvState').textContent = '运行中';
      $('#srvUrl').textContent = `http://127.0.0.1:${sv.port}/v1`;
    } else if ($('#btnSrvStart').disabled && !SRV_STARTING) {
      $('#btnSrvStart').disabled = false;
      $('#btnSrvStart').textContent = '启动服务';
      $('#btnSrvStop').disabled = true;
      $('#srvState').textContent = '已停止';
      $('#srvUrl').textContent = '';
    }
  }
}

const SIDE_MIN = 170;
const SIDE_MAX = 520;
const SIDE_DEFAULT = 210;

function applySideWidth(width) {
  const w = Math.max(SIDE_MIN, Math.min(SIDE_MAX, Math.round(width)));
  document.documentElement.style.setProperty('--side-w', w + 'px');
  try { localStorage.setItem('dlqq-side-width', String(w)); } catch (e) {}
}

function setSideCollapsed(kind, collapsed) {
  const layout = $('#' + kind + ' .chatlayout');
  if (!layout) return;
  layout.classList.toggle('side-collapsed', collapsed);
  try { localStorage.setItem('dlqq-side-collapsed-' + kind, collapsed ? '1' : '0'); } catch (e) {}
}

function initSidebar(kind) {
  const cap = kind.charAt(0).toUpperCase() + kind.slice(1);
  const section = $('#' + kind);
  const layout = section && section.querySelector('.chatlayout');
  const aside = section && section.querySelector('.chatside');
  const collapse = $('#btn' + cap + 'SideCollapse');
  const expand = $('#btn' + cap + 'SideExpand');
  const resizer = $('#' + kind + 'SideResizer');
  if (!layout || !aside || !collapse || !expand || !resizer) return;
  try {
    const savedCollapsed = localStorage.getItem('dlqq-side-collapsed-' + kind);
    const autoCollapse = window.innerWidth <= 1280;
    if (autoCollapse || savedCollapsed === '1') {
      layout.classList.add('side-collapsed');
    }
  } catch (e) {}
  collapse.onclick = () => setSideCollapsed(kind, true);
  expand.onclick = () => setSideCollapsed(kind, false);
  resizer.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    e.preventDefault();
    const startX = e.clientX;
    const startWidth = aside.getBoundingClientRect().width;
    resizer.setPointerCapture(e.pointerId);
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    const onMove = ev => {
      const maxW = Math.min(SIDE_MAX, Math.max(SIDE_MIN, window.innerWidth - 240));
      const w = Math.max(SIDE_MIN, Math.min(maxW, startWidth + ev.clientX - startX));
      document.documentElement.style.setProperty('--side-w', Math.round(w) + 'px');
    };
    const onUp = () => {
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      resizer.removeEventListener('pointermove', onMove);
      applySideWidth(aside.getBoundingClientRect().width);
    };
    resizer.addEventListener('pointermove', onMove);
    resizer.addEventListener('pointerup', onUp, { once: true });
    resizer.addEventListener('pointercancel', onUp, { once: true });
  });
  resizer.ondblclick = () => applySideWidth(SIDE_DEFAULT);
}

try {
  const savedWidth = parseInt(localStorage.getItem('dlqq-side-width'), 10);
  if (savedWidth) applySideWidth(savedWidth);
} catch (e) {}
initSidebar('chat');
initSidebar('agent');
initSidebar('qq');

let SIDE_WAS_NARROW = window.innerWidth <= 1280;
window.addEventListener('resize', () => {
  const narrow = window.innerWidth <= 1280;
  if (narrow && !SIDE_WAS_NARROW) {
    setSideCollapsed('chat', true);
    setSideCollapsed('agent', true);
    setSideCollapsed('qq', true);
  }
  SIDE_WAS_NARROW = narrow;
});

function dismissBootMask() {
  const mask = $('#bootMask');
  if (!mask || mask._dismissed) return;
  mask._dismissed = true;
  mask.classList.add('hide');
  setTimeout(() => mask.remove(), 260);
}

async function startupDetect(options) {
  options = options || {};
  const deferDismiss = !!options.deferDismiss;
  const statusEl = $('#bootStatus');
  const progressEl = $('#bootProgress');
  const skipBtn = $('#btnBootSkip');
  const total = 5 + (typeof options.restore === 'function' ? 1 : 0);
  let done = 0;
  let skipped = false;
  let resolveSkip = null;
  const skipPromise = new Promise(resolve => {
    resolveSkip = () => {
      skipped = true;
      resolve();
    };
  });
  if (skipBtn) {
    skipBtn.onclick = () => {
      if (statusEl) statusEl.textContent = '已跳过检测';
      if (resolveSkip) resolveSkip();
      dismissBootMask();
    };
  }
  const renderProgress = () => {
    if (progressEl) {
      progressEl.textContent = `已检测 ${done}/${total} 项，还剩 ${total - done} 项`;
    }
  };
  const runStep = async (label, fn) => {
    if (statusEl) statusEl.textContent = `正在检测：${label}`;
    renderProgress();
    try {
      await fn();
    } catch (e) {
      console.error(`[启动检测] ${label} 失败`, e);
    } finally {
      done += 1;
      renderProgress();
    }
  };
  try {
    ENV_DETECTED = true;
    renderProgress();
    const steps = [
      ['项目 Python 环境', () => refreshEnv(true)],
      ['RAGFlow（知识库列表）', () => detectRagflowEnv()],
      ['MCP 服务器', () => detectMcpServers()],
      ['API 模型', () => detectOpenAIApis()],
      ['CLI 环境和模型', () => detectCli(false)],
    ];
    for (const [label, fn] of steps) {
      if (skipped) break;
      await Promise.race([runStep(label, fn), skipPromise]);
    }
    if (typeof options.restore === 'function') {
      if (skipped) {
        try { await options.restore(); } catch (e) { /* 跳过检测也要完成页面初始化 */ }
      } else {
        await Promise.race([
          runStep('上次打开的页面', options.restore), skipPromise,
        ]);
      }
    }
    if (!skipped && statusEl) {
      statusEl.textContent = '检测完成';
      await new Promise(resolve => setTimeout(resolve, 150));
    }
  } finally {
    if (!deferDismiss) dismissBootMask();
  }
  return { skipped };
}

async function loadAppVersion() {
  const badge = $('#appVersion');
  if (!badge) return;
  try {
    const r = await api('version');
    if (!r.ok || !r.version) return;
    badge.textContent = `${r.version} · ${r.channel || (r.formal ? '正式版' : '预览版')}`;
    badge.classList.toggle('formal', !!r.formal);
    badge.classList.toggle('preview', !r.formal);
    badge.title = r.formal
      ? '正式版（稳定版本）'
      : '预览版：接口和行为可能调整，不建议直接用于生产环境';
    badge.hidden = false;
  } catch (e) {
    badge.hidden = true;
  }
}

async function waitForBootPage(tab, activationPromise) {
  if (activationPromise) {
    try { await activationPromise; } catch (e) { /* 页面初始化失败不阻塞启动 */ }
  }
  if (tab === 'chat' || tab === 'agent') {
    const sid = tab === 'chat' ? CURRENT_CHAT_SESSION : CURRENT_AGENT_SESSION;
    const state = sid && (tab === 'chat' ? CHAT_STATES : AGENT_STATES).get(sid);
    if (sid && (!state || !state.loaded)) {
      try { await openSession(tab, sid); } catch (e) { /* 保留启动流程 */ }
    }
  }
  // 等历史节点完成一次布局，避免启动遮罩刚消失时页面还在跳动。
  await new Promise(resolve => requestAnimationFrame(
    () => requestAnimationFrame(resolve)));
}

(async () => {
  updateTorchCategory('', false);   // 默认 CPU：不显示驱动版本输入
  initTrainTerm();            // xterm 必须在回填日志前初始化
  initEnvTerm();              // 环境页也用 xterm 渲染 pip 原生进度条
  let savedTab = 'train';
  try {
    await startupDetect({
      deferDismiss: true,
      restore: async () => {
        await loadAppVersion();
        await loadConfigs();
        await loadApiConfigs();
        await loadMcpConfigs();
        await loadRagConfig();
        await loadModels();
        await loadSessions();
        // 恢复上次的页签/会话：链接跳转返回、浏览器刷新或重新打开页面后，
        // 不应该重新落回训练页并丢掉 Agent 视图。
        savedTab = (location.hash || '').replace(/^#/, '');
        if (!TAB_IDS.has(savedTab)) {
          try { savedTab = localStorage.getItem('dlqq-active-tab') || 'train'; } catch (e) { savedTab = 'train'; }
        }
        const activation = activateTab(savedTab, { skipPersist: true });
        persistActiveTab(savedTab);
        await waitForBootPage(savedTab, activation);
      },
    });
    renderSignList();           // 签名页：列出所有标准模型目录及其签名状态
    await syncState();          // 先进来同步一次：训练/服务还在跑就把按钮和状态点亮
    await backfillTrainLog();   // 再把之前的训练日志补回来
    await backfillEnvLog();     // 环境页安装日志也补回来（刷新/重启浏览器不丢）
    bindEvents();               // 然后才连 SSE，接后续增量
  } finally {
    dismissBootMask();
  }
  // 浏览器 bfcache / 会话恢复时重新拉一次日志并确保 SSE 仍在
  window.addEventListener('pageshow', async () => {
    if (!es || es.readyState === 2) bindEvents();
    await backfillTrainLog();
    await backfillEnvLog();
  });
  setInterval(syncState, 5000);   // 每 5 秒和后端对一次，训练结束后按钮会自动恢复
})();
