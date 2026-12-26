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
