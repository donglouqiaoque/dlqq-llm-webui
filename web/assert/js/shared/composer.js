/* 对话与 Agent 共用的输入区、浮层、会话草稿和发送按钮。 */
let ACTIVE_POP = null;
let ACTIVE_POP_ANCHOR = null;

function popOutside(event) {
  if (!ACTIVE_POP) return;
  if (ACTIVE_POP.contains(event.target)) return;
  if (ACTIVE_POP_ANCHOR && ACTIVE_POP_ANCHOR.contains(event.target)) return;
  closePopover();
}

function popEsc(event) {
  if (event.key !== 'Escape') return;
  event.preventDefault();
  closePopover(true);
}

function closePopover(restoreFocus) {
  if (!ACTIVE_POP) return;
  const node = ACTIVE_POP;
  const anchor = ACTIVE_POP_ANCHOR;
  ACTIVE_POP = null;
  ACTIVE_POP_ANCHOR = null;
  document.removeEventListener('mousedown', popOutside, true);
  document.removeEventListener('keydown', popEsc, true);
  // MCP/工具全屏面板是常驻节点，只隐藏；＋/模型菜单是临时节点，直接移除。
  if (node.id === 'agentMcpPop') node.hidden = true;
  else node.remove();
  if (node.id === 'agentMcpPop') {
    document.body.classList.remove('tool-fullscreen-open');
  }
  if (restoreFocus && anchor && anchor.isConnected) anchor.focus();
}

function openPopover(anchor, node) {
  if (!anchor || !node) return;
  closePopover();
  if (!node.isConnected) document.body.appendChild(node);
  node.hidden = false;
  node.style.visibility = 'hidden';
  if (node.classList.contains('tool-fullscreen')) {
    // 工具列表使用全屏面板，不再跟随输入区按钮定位。
    node.style.left = '';
    node.style.top = '';
    node.style.visibility = '';
    node.scrollTop = 0;
    const panel = node.querySelector('.tool-panel');
    if (panel) panel.scrollTop = 0;
    document.body.classList.add('tool-fullscreen-open');
  } else {
    const r = anchor.getBoundingClientRect();
    const w = node.offsetWidth;
    const h = node.offsetHeight;
    const left = Math.max(12, Math.min(window.innerWidth - w - 12, r.left));
    let top = r.top - h - 8;
    if (top < 12) top = r.bottom + 8;
    node.style.left = left + 'px';
    node.style.top = Math.max(12, Math.min(window.innerHeight - h - 12, top)) + 'px';
    node.style.visibility = '';
  }
  ACTIVE_POP = node;
  ACTIVE_POP_ANCHOR = anchor;
  setTimeout(() => {
    document.addEventListener('mousedown', popOutside, true);
    document.addEventListener('keydown', popEsc, true);
  }, 0);
}

function composerState(kind) {
  return kind === 'chat' ? CHAT_STATES.get(CURRENT_CHAT_SESSION)
                         : AGENT_STATES.get(CURRENT_AGENT_SESSION);
}

function composerRunning(kind) {
  const state = composerState(kind);
  if (state && (state.running || state.starting || state.backgroundRunning)) return true;
  return kind === 'chat' && !!chatAbort;
}

function composerHasContent(kind) {
  const input = $(kind === 'chat' ? '#chatInput' : '#agentInput');
  return !!((input && input.value.trim()) ||
            imageDraft(kind).length || fileDraft(kind).length);
}

function composerModelReady(kind) {
  return kind === 'chat' ? !!$('#chatConfig').value : !!$('#agentModel').value;
}

function composerEnvReady(kind) {
  if (kind !== 'chat') return true;
  const c = selectedChatConfig($('#chatConfig').value);
  if (c && ['ollama', 'openai', 'cli'].includes(c.backend)) return true;
  if (!ENV_DETECTED || !PY.chat.info) return true;
  return pyPass(PY.chat.info, false);
}

function composerPendingTotal(kind) {
  return imagePending(kind) + filePending(kind);
}

var COMPOSER_FULLSCREEN = null;

function composerInput(kind) {
  return $(kind === 'chat' ? '#chatInput' : '#agentInput');
}

function composerBox(kind) {
  const input = composerInput(kind);
  return input ? input.closest('.composer') : null;
}

function composerFullscreenButton(kind) {
  return $(kind === 'chat'
    ? '#chatComposerFullscreen' : '#agentComposerFullscreen');
}

function composerAutoGrow(kind) {
  const input = composerInput(kind);
  if (!input) return;
  if (COMPOSER_FULLSCREEN && COMPOSER_FULLSCREEN.kind === kind) return;
  // 空闲时至少留 3 行，避免空输入框缩成一条细线；内容多了再自动长高。
  const minHeight = 68;
  input.style.height = 'auto';
  input.style.height = Math.min(Math.max(input.scrollHeight, minHeight), 150) + 'px';
}

function syncComposerFullscreenButton(kind) {
  const btn = composerFullscreenButton(kind);
  if (!btn) return;
  const active = !!(COMPOSER_FULLSCREEN && COMPOSER_FULLSCREEN.kind === kind);
  btn.setAttribute('aria-expanded', active ? 'true' : 'false');
  btn.title = active ? '退出全屏（Esc）' : '全屏输入（Esc 退出）';
  btn.textContent = active ? '⤡' : '⛶';
}

function enterComposerFullscreen(kind) {
  const input = composerInput(kind);
  const box = composerBox(kind);
  if (!input || !box || COMPOSER_FULLSCREEN) return;
  COMPOSER_FULLSCREEN = {
    kind,
    height: input.style.height,
    start: input.selectionStart,
    end: input.selectionEnd,
    scrollTop: input.scrollTop,
    boxScrollTop: box.scrollTop,
  };
  const saved = COMPOSER_FULLSCREEN;
  input.style.height = '';
  box.classList.add('fullscreen');
  document.body.classList.add('composer-fullscreen');
  syncComposerFullscreenButton(kind);
  setTimeout(() => {
    if (COMPOSER_FULLSCREEN !== saved) return;
    input.focus();
    try {
      input.setSelectionRange(saved.start, saved.end);
    } catch (e) {}
  }, 0);
}

function exitComposerFullscreen(kind) {
  if (!COMPOSER_FULLSCREEN) return;
  if (kind && COMPOSER_FULLSCREEN.kind !== kind) return;
  const saved = COMPOSER_FULLSCREEN;
  COMPOSER_FULLSCREEN = null;
  const input = composerInput(saved.kind);
  const box = composerBox(saved.kind);
  if (box) {
    box.classList.remove('fullscreen');
    box.scrollTop = saved.boxScrollTop || 0;
  }
  document.body.classList.remove('composer-fullscreen');
  if (input) {
    input.style.height = saved.height || 'auto';
    if (!saved.height) composerAutoGrow(saved.kind);
    input.focus();
    try { input.setSelectionRange(saved.start, saved.end); } catch (e) {}
    input.scrollTop = saved.scrollTop || 0;
  }
  syncComposerFullscreenButton(saved.kind);
}

function toggleComposerFullscreen(kind) {
  if (COMPOSER_FULLSCREEN && COMPOSER_FULLSCREEN.kind === kind) {
    exitComposerFullscreen(kind);
  } else {
    exitComposerFullscreen();
    enterComposerFullscreen(kind);
  }
}

function composerFullscreenEsc(event) {
  if (event.key !== 'Escape' || !COMPOSER_FULLSCREEN) return;
  if (event.isComposing || event.keyCode === 229) return;
  if (event.defaultPrevented) return;
  const viewer = $('#imageViewer');
  if (viewer && !viewer.hidden) return;
  if (document.querySelector('.modal-mask:not([hidden])')) return;
  if (ACTIVE_POP) return;
  event.preventDefault();
  exitComposerFullscreen();
}

/* ---------------- 会话级草稿：文本/光标/滚动 ---------------- */
function composerDraftKey(kind, id) {
  return `dlqq-${kind}-draft.${id}`;
}

function composerDraftSessionKey(kind) {
  return `dlqq-last-${kind}-draft-session`;
}

function composerRememberDraftSession(kind, state) {
  if (!state || !state.id) return;
  const hasDraft = !!state.draftText ||
    (Array.isArray(state.files) && state.files.length > 0);
  if (!hasDraft) return;
  try { localStorage.setItem(composerDraftSessionKey(kind), state.id); } catch (e) {}
}

function composerForgetDraftSession(kind, id) {
  try {
    if (!id || localStorage.getItem(composerDraftSessionKey(kind)) === id) {
      localStorage.removeItem(composerDraftSessionKey(kind));
    }
  } catch (e) {}
}

function composerRestoreDraftSessionId(kind) {
  try {
    const id = localStorage.getItem(composerDraftSessionKey(kind)) || '';
    if (!id) return '';
    // 已保存的会话走正常会话恢复；只有尚未落盘的草稿会话才用指针恢复。
    if ((SESSIONS || []).some(session => session.id === id)) return '';
    if (!localStorage.getItem(composerDraftKey(kind, id))) return '';
    return id;
  } catch (e) {
    return '';
  }
}

function composerReadStoredDraft(kind, id) {
  if (!id) return null;
  try {
    const raw = localStorage.getItem(composerDraftKey(kind, id));
    if (!raw) return null;
    const data = JSON.parse(raw);
    if (typeof data.text !== 'string') return null;
    return {
      text: data.text,
      files: Array.isArray(data.files)
        ? data.files.filter(f => f && f.path).map(f => ({
            name: String(f.name || '附件'),
            path: String(f.path),
            size: Number(f.size) || 0,
          }))
        : [],
    };
  } catch (e) {
    return null;
  }
}

function composerSaveStoredDraft(kind, id, text, files) {
  if (!id) return;
  const safeFiles = Array.isArray(files)
    ? files.filter(f => f && f.path).map(f => ({
        name: String(f.name || '附件'),
        path: String(f.path),
        size: Number(f.size) || 0,
      }))
    : [];
  try {
    if (!text && !safeFiles.length) {
      localStorage.removeItem(composerDraftKey(kind, id));
    } else {
      localStorage.setItem(composerDraftKey(kind, id), JSON.stringify({
        version: 1, text: text || '', files: safeFiles,
        updatedAt: Date.now(),
      }));
    }
  } catch (e) {}
}

function composerFlush(kind) {
  const state = composerState(kind);
  const input = composerInput(kind);
  if (!state || !input) return;
  state.draftText = input.value;
  state.draftCaretStart = input.selectionStart || 0;
  state.draftCaretEnd = input.selectionEnd || 0;
  state.draftScrollTop = input.scrollTop || 0;
  composerSaveStoredDraft(kind, state.id, state.draftText, state.files);
  composerRememberDraftSession(kind, state);
}

async function composerValidateRestoredFiles(kind, state) {
  const files = (state.files || []).filter(f => f && f.path);
  if (!files.length) return;
  try {
    const r = await api('attachments/check', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paths: files.map(f => f.path) }),
    });
    const valid = new Map((r.items || [])
      .filter(item => item && item.ok).map(item => [item.path, item.resolved || item.path]));
    const before = state.files.length;
    state.files = state.files.filter(f => !f.path || valid.has(f.path));
    state.files.forEach(f => { if (f.path) f.path = valid.get(f.path); });
    if (state.files.length !== before) {
      if (composerState(kind) === state) {
        renderFileChips(kind);
        renderComposerPrimary(kind);
      }
      toast('部分恢复的附件已不存在，已从草稿中移除');
    }
  } catch (e) {}
}

function composerActivate(kind, state) {
  if (!state) return;
  const input = composerInput(kind);
  if (!input) return;
  if (!state._draftLoaded) {
    state._draftLoaded = true;
    const saved = composerReadStoredDraft(kind, state.id);
    if (saved) {
      if (!state.draftText) state.draftText = saved.text;
      if (!state.files || !state.files.length) {
        state.files = saved.files.slice();
        if (state.files.length) composerValidateRestoredFiles(kind, state);
      }
    }
  }
  input.value = state.draftText || '';
  input.scrollTop = state.draftScrollTop || 0;
  try {
    input.setSelectionRange(state.draftCaretStart || 0,
                            state.draftCaretEnd || 0);
  } catch (e) {}
  composerAutoGrow(kind);
  renderImagePreviews(kind);
  renderFileChips(kind);
  renderComposerPrimary(kind);
}

function composerNoteInput(kind) {
  const state = composerState(kind);
  const input = composerInput(kind);
  if (!state || !input) return;
  state.draftText = input.value;
  state.draftCaretStart = input.selectionStart || 0;
  state.draftCaretEnd = input.selectionEnd || 0;
  state.draftScrollTop = input.scrollTop || 0;
  clearTimeout(state._draftTimer);
  state._draftTimer = setTimeout(() => {
    if (composerState(kind) === state) {
      composerSaveStoredDraft(kind, state.id, state.draftText, state.files);
      composerRememberDraftSession(kind, state);
    }
  }, 200);
}

function composerClearDraft(kind, state) {
  if (!state) return;
  state.draftText = '';
  state.draftCaretStart = 0;
  state.draftCaretEnd = 0;
  state.draftScrollTop = 0;
  clearTimeout(state._draftTimer);
  composerSaveStoredDraft(kind, state.id, '');
  composerForgetDraftSession(kind, state.id);
}

function composerClearForState(kind, state) {
  if (!state) return;
  if (Array.isArray(state.images)) state.images.length = 0;
  if (Array.isArray(state.files)) state.files.length = 0;
  composerClearDraft(kind, state);
  const input = composerInput(kind);
  if (input && composerState(kind) === state) {
    input.value = '';
    input.style.height = 'auto';
  }
  if (composerState(kind) === state) {
    renderImagePreviews(kind);
    renderFileChips(kind);
    renderComposerPrimary(kind);
  }
}

// 同一个位置两态：空闲显示 ↑（发送），生成中显示 ■（停止）。
function renderComposerPrimary(kind) {
  const btn = $(kind === 'chat' ? '#btnSend' : '#btnAgentSend');
  if (!btn) return;
  const state = composerState(kind);
  if (kind === 'agent') {
    const busy = composerRunning('agent');
    const has = composerHasContent('agent');
    const pending = composerPendingTotal('agent') > 0;
    const ready = composerModelReady('agent') && composerEnvReady('agent');
    [$('#btnAgentQueue'), $('#btnAgentSteer')].forEach((action, index) => {
      if (!action) return;
      action.hidden = !busy;
      action.disabled = !busy || !has || pending || !ready;
      action.title = index === 0
        ? '排队发送（Enter；当前轮次结束后自动发送）'
        : '插话发送（Ctrl+Enter；在当前步骤边界注入）';
    });
  }
  // 提交前的准备阶段（例如本地模型检测环境）还没有 AbortController，显示加载而不是停止。
  if (state && state.starting && !state.running && !state.abort) {
    btn.classList.remove('stop');
    btn.classList.add('primary');
    btn.textContent = '…';
    btn.title = '正在开始…';
    btn.disabled = true;
    return;
  }
  btn.classList.remove('stop');
  if (composerRunning(kind)) {
    btn.textContent = '■';
    btn.title = kind === 'agent'
      ? '停止生成（输入框 Enter 排队，Ctrl+Enter 插话）' : '停止生成';
    btn.disabled = false;
    btn.classList.remove('primary');
    btn.classList.add('stop');
    return;
  }
  btn.classList.add('primary');
  if (composerPendingTotal(kind) > 0) {
    btn.textContent = '…';
    btn.title = '正在读取图片或文件';
    btn.disabled = true;
    return;
  }
  btn.textContent = '↑';
  btn.title = '发送';
  btn.disabled = !composerHasContent(kind) || !composerModelReady(kind) ||
                 !composerEnvReady(kind);
}

function composerPrimaryAction(kind) {
  const state = composerState(kind);
  if (state && (state.running || state.starting || state.backgroundRunning)) {
    // 客户端断开 SSE 不再等同于停止；显式停止必须通知后端取消运行中的轮次。
    if (kind === 'agent' && state.id) {
      // 先向后端要回尚未 claim 的插话并转为排队，再 abort 本地 SSE。
      agentStopTurn(state);
      if (state.backgroundRunning && !state.abort) {
        state.status = '正在停止后台任务…';
        toast('正在停止后台任务…');
        return;
      }
    }
    if (state.abort) state.abort.abort();
    else if (kind === 'chat' && chatAbort) chatAbort.abort();
    else if (kind === 'agent' && AGENT_ABORT) AGENT_ABORT.abort();
    return;
  }
  if (composerPendingTotal(kind) > 0) return;
  if (kind === 'chat') send();
  else agentSend();
}
