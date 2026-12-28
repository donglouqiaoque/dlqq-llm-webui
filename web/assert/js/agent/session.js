function agentApplyStateOptions(state) {
  if (state.model && [...$('#agentModel').options].some(o => o.value === state.model)) {
    $('#agentModel').value = state.model;
  }
  if (state.thinking) $('#agentThinking').value = state.thinking;
  if ($('#agentMcpEnabled')) {
    $('#agentMcpEnabled').checked = state.mcpEnabled !== false;
  }
  agentEnsureMcpState(state);
  const enabled = agentMcpEnabledServers(state);
  if (!AGENT_TOOL_SERVER || !enabled.includes(AGENT_TOOL_SERVER)) {
    AGENT_TOOL_SERVER = enabled[0] || (AGENT_SERVERS[0] ? AGENT_SERVERS[0].id : '');
  }
  fillAgentMcpToolSource();
  renderAgentMcpServers();
  renderAgentLocalTools();
  updateAgentThinking();
  updateModelButton('agent');
  renderAgentMcpButton();
  agentSyncState(state);
  // 预加载所有已启用服务器的工具，保证按钮计数和上下文估算准确。
  Promise.all(enabled.map(sid => agentEnsureServerToolsInState(state, sid)))
    .then(() => {
      if (CURRENT_AGENT_SESSION !== state.id) return;
      renderAgentMcpButton();
      updateAgentContextMeter();
    }).catch(() => {});
  if (AGENT_TOOL_SERVER) {
    loadAgentTools(AGENT_TOOL_SERVER).catch(() => {});
  } else {
    AGENT_TOOLS = [];
    AGENT_SELECTED_TOOLS = new Set();
    renderAgentTools();
  }
}

function agentHasUserMessage(state) {
  return !!(state && Array.isArray(state.history) &&
    state.history.some(m => m && m.role === 'user'));
}

async function saveAgentState(state) {
  if (!state || !state.id || state.deleted) return;
  // 空草稿不落盘：只有真正发送过用户消息的 Agent 会话才保存。修改
  // MCP/模型等设置不应在列表里制造“新会话”。
  if (!agentHasUserMessage(state)) return;
  const mcp = agentEnsureMcpState(state);
  const enabledServers = Object.keys(mcp).filter(sid =>
    mcp[sid] && mcp[sid].enabled && AGENT_SERVERS.some(s => s.id === sid));
  const mcpTools = {};
  const mcpAvailableTools = {};
  Object.keys(mcp).forEach(sid => {
    const entry = mcp[sid] || {};
    const tools = entry.tools || [];
    // 只保存已初始化的工具选择：空数组表示“启用但一个都没选”，未初始化则留空让下次默认全选。
    if (entry.initialized || tools.length) mcpTools[sid] = tools.slice();
    if (Array.isArray(entry.availableTools)) {
      mcpAvailableTools[sid] = entry.availableTools.slice();
    }
  });
  const flatTools = [];
  enabledServers.forEach(sid => {
    (mcp[sid].tools || []).forEach(name => {
      if (!flatTools.includes(name)) flatTools.push(name);
    });
  });
  state.server = enabledServers[0] || '';
  state.tools = flatTools;
  const payload = (history, queue) => ({
    id: state.id,
    kind: 'agent',
    workspace_id: state.workspaceId || CURRENT_AGENT_WORKSPACE,
    history,
    history_start: state.historyStart,
    queue,
    model: state.model || '',
    server: state.server,
    servers: enabledServers,
    tools: flatTools,
    mcp_enabled: state.mcpEnabled !== false,
    // 保存会话选择时保留全局暂停的服务器。实际发送只使用 enabledServers。
    mcp_servers: Object.keys(mcp).filter(sid => mcp[sid]?.enabled &&
      (enabledServers.includes(sid) || AGENT_DISABLED_SERVERS.has(sid))),
    mcp_tools: mcpTools,
    mcp_available_tools: mcpAvailableTools,
    local_tools: agentSelectedLocalTools(state),
    thinking: state.thinking || 'default',
  });
  const post = async (history, queue) => api('sessions', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload(history, queue)),
  });
  const stripSteps = list => (Array.isArray(list) ? list.map(m => {
    if (!m || typeof m !== 'object') return m;
    const copy = { ...m };
    delete copy.steps;
    return copy;
  }) : []);
  let r = null;
  try {
    r = await post(state.history, agentQueued(state));
  } catch (e) {
    console.error('Agent 会话保存失败，准备去掉 UI steps 重试', e);
  }
  if (!r || !Array.isArray(r.sessions)) {
    // 某些历史步骤里可能残留不可序列化/DOM 引用；会话本身必须保住。
    try {
      r = await post(stripSteps(state.history), agentQueued(state));
    } catch (e) {
      console.error('Agent 会话保存失败', e);
    }
  }
  if (r) {
    if (r.sessions) mergeSessionList(r.sessions);
    if (r.workspaces) WORKSPACES = r.workspaces;
    if (r.session && r.session.title) {
      applySessionTitle(state, r.session.title, r.session.title_source);
    }
    if (CURRENT_AGENT_SESSION === state.id && state.title) {
      $('#agentSessionTitle').textContent = state.title;
    }
  }
  renderAgentWorkspaces();
}

function agentShowState(state) {
  if (!state) return;
  composerFlush('agent');
  exitComposerFullscreen('agent');
  CURRENT_AGENT_SESSION = state.id;
  try { localStorage.setItem('dlqq-agent-session', state.id); } catch (e) {}
  if (state.workspaceId) CURRENT_AGENT_WORKSPACE = state.workspaceId;
  const meta = SESSIONS.find(s => s.id === state.id);
  if (meta && meta.title) applySessionTitle(state, meta.title, meta.title_source);
  agentAttachState(state);
  agentSyncState(state);
  if (state.needsRender) {
    renderHistoryPreservingLive('agent', state);
    state.needsRender = false;
  }
  fillSessionSelect('agent', state.id);
  $('#agentSessionTitle').textContent = state.title || '';
  agentApplyStateOptions(state);
  agentRefreshControls(state);
  updateAgentContextMeter();
  renderImagePreviews('agent');
  renderFileChips('agent');
  composerActivate('agent', state);
  agentRenderInterruptedNotice(state);
  renderAgentMcpButton();
  renderAgentLocalTools();
  const box = $('#agentBox');
  box.scrollTop = box.scrollHeight;
  renderAgentWorkspaces();
  renderConversationRail('agent');
  scrollConversationToBottom('agent');
}

function agentDuration(ms) {
  const sec = Math.max(0, Math.floor(ms / 1000));
  if (sec < 60) return `${sec} 秒`;
  return `${Math.floor(sec / 60)} 分 ${sec % 60} 秒`;
}
