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

