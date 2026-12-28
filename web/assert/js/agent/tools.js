function agentVisibleTools() {
  const input = $('#agentToolSearch');
  const q = (input ? input.value : '').trim().toLowerCase();
  if (!q) return AGENT_TOOLS;
  return AGENT_TOOLS.filter(t =>
    (t.name || '').toLowerCase().includes(q) ||
    (t.tool_label || '').toLowerCase().includes(q) ||
    (t.public_name || '').toLowerCase().includes(q) ||
    (t.description || '').toLowerCase().includes(q));
}

function agentLocalAvailableNames() {
  return (AGENT_LOCAL_TOOLS || []).map(t => String(t.name || '')).filter(Boolean);
}

function agentEnsureLocalToolState(state) {
  if (!state) return [];
  const available = agentLocalAvailableNames();
  if (!available.length) return [];
  if (!Array.isArray(state.localTools)) {
    // 没有配置时默认全选，保留用户已经保存的选择。
    state.localTools = available.slice();
  } else {
    const ok = new Set(available);
    state.localTools = state.localTools.filter(name => ok.has(name));
  }
  return state.localTools.slice();
}

function agentSelectedLocalTools(state) {
  return agentEnsureLocalToolState(state);
}

function agentLocalToolSupported(name) {
  if (WorkspacePermissions.localReason()) return false;
  if (name !== 'read_image') return true;
  const model = AGENT_MODELS.find(m => m.name === $('#agentModel').value);
  return (model?.input_modalities || []).includes('image');
}

function renderAgentLocalTools() {
  const box = $('#agentLocalToolList');
  if (!box) return;
  const state = composerState('agent');
  box.innerHTML = '';
  if (!AGENT_LOCAL_TOOLS.length) {
    box.innerHTML = '<div class="muted">没有可用的内置工具</div>';
    return;
  }
  const selected = new Set(agentEnsureLocalToolState(state));
  AGENT_LOCAL_TOOLS.forEach(t => {
    const row = el('label', 'agent-tool-item');
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.disabled = !agentLocalToolSupported(t.name);
    cb.checked = !cb.disabled && selected.has(t.name);
    cb.onchange = () => {
      if (!state) return;
      const current = new Set(agentSelectedLocalTools(state));
      if (cb.checked) current.add(t.name);
      else current.delete(t.name);
      state.localTools = [...current];
      saveAgentState(state);
      renderAgentLocalTools();
      renderAgentMcpButton();
      updateAgentContextMeter();
    };
    row.appendChild(cb);
    const reason = cb.disabled ? WorkspacePermissions.localReason() || '模型未启用图片输入' : '';
    row.appendChild(el('span', '', (t.label || t.name || '') + (reason ? '（' + reason + '）' : '')));
    row.title = t.description || t.name || '';
    box.appendChild(row);
  });
}

function renderAgentTools() {
  const box = $('#agentToolList');
  const tools = agentVisibleTools();
  box.innerHTML = '';
  if (!AGENT_TOOLS.length) {
    box.innerHTML = '<div class="muted">没有可用工具</div>';
  } else if (!tools.length) {
    box.innerHTML = '<div class="muted">没有匹配的工具</div>';
  } else {
    tools.forEach(t => {
      const row = el('label', 'agent-tool-item');
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = AGENT_SELECTED_TOOLS.has(t.name);
      cb.onchange = () => {
        if (cb.checked) AGENT_SELECTED_TOOLS.add(t.name);
        else AGENT_SELECTED_TOOLS.delete(t.name);
        syncAgentToolState();
        updateAgentToolCount();
      };
      row.appendChild(cb);
      row.appendChild(el('span', '', t.tool_label || t.public_name || t.name || ''));
      row.title = (t.description || '') +
        (t.name && t.public_name && t.public_name !== t.name
          ? '\nMCP 工具：' + t.name : '');
      box.appendChild(row);
    });
  }
  updateAgentToolCount();
}

function syncAgentToolState() {
  const state = composerState('agent');
  if (!state || !AGENT_TOOL_SERVER) return;
  const mcp = agentEnsureMcpState(state);
  let entry = mcp[AGENT_TOOL_SERVER];
  if (!entry) {
    entry = { enabled: false, tools: [], initialized: false };
    mcp[AGENT_TOOL_SERVER] = entry;
  }
  entry.tools = [...AGENT_SELECTED_TOOLS];
  entry.initialized = true;
  saveAgentState(state);
}

function updateAgentToolCount() {
  const total = AGENT_TOOLS.length;
  const picked = AGENT_SELECTED_TOOLS.size;
  const shown = agentVisibleTools().length;
  const searching = !!($('#agentToolSearch') && $('#agentToolSearch').value.trim());
  const meta = AGENT_TOOL_SERVER ? agentServerMeta(AGENT_TOOL_SERVER) : null;
  const prefix = meta ? `${meta.name || meta.id} · ` : '';
  $('#agentToolsCount').textContent = total
    ? `${prefix}已选 ${picked} / ${total}` + (searching ? ` · 匹配 ${shown}` : '')
    : (meta ? `${prefix}没有工具` : '');
  renderAgentMcpButton();
  renderComposerPrimary('agent');
  updateAgentContextMeter();
}

async function loadAgentTools(serverId) {
  AGENT_TOOL_SERVER = serverId || '';
  AGENT_TOOLS = [];
  AGENT_SELECTED_TOOLS = new Set();
  if ($('#agentToolSearch')) $('#agentToolSearch').value = '';
  if (!serverId) {
    renderAgentTools();
    return;
  }
  const state = composerState('agent');
  const sessionId = CURRENT_AGENT_SESSION;
  const tools = await agentLoadServerTools(serverId);
  // 等待期间可能已切换会话，旧会话的工具列表不能覆盖当前界面。
  if (sessionId !== CURRENT_AGENT_SESSION || AGENT_TOOL_SERVER !== serverId ||
      AGENT_DISABLED_SERVERS.has(serverId)) return;
  if (!tools) {
    renderAgentTools();
    return;
  }
  AGENT_TOOLS = tools;
  const mcp = state ? agentEnsureMcpState(state) : {};
  const entry = mcp[serverId];
  if (entry) {
    const oldAvailable = Array.isArray(entry.availableTools)
      ? entry.availableTools.slice() : null;
    if (!entry.initialized) {
      entry.tools = tools.map(t => t.name).filter(Boolean);
      entry.initialized = true;
    } else {
      const available = new Set(tools.map(t => t.name));
      const selected = (entry.tools || []).filter(name => available.has(name));
      if (oldAvailable) {
        tools.forEach(t => {
          if (t.name && !oldAvailable.includes(t.name) &&
              !selected.includes(t.name)) selected.push(t.name);
        });
      }
      entry.tools = selected;
    }
    entry.availableTools = tools.map(t => t.name).filter(Boolean);
    AGENT_SELECTED_TOOLS = new Set(entry.tools);
  } else {
    AGENT_SELECTED_TOOLS = new Set(tools.map(t => t.name));
  }
  renderAgentTools();
}

function updateAgentThinking() {
  // 配置加载/模型切换不能清空当前会话的上下文与 usage 快照；
  // 从当前 state 恢复后再渲染，避免状态栏数据无故消失。
  const state = CURRENT_AGENT_SESSION
    ? AGENT_STATES.get(CURRENT_AGENT_SESSION) : null;
  if (state) {
    agentSyncState(state);
  } else {
    AGENT_CONTEXT_DATA = null;
    AGENT_USAGE = null;
    AGENT_SESSION_USAGE = null;
  }
  const sel = $('#agentThinking');
  if (!sel) return;
  const m = AGENT_MODELS.find(x => x.name === $('#agentModel').value);
  const info = m ? { ...(m.thinking || {}),
                     reasoning_efforts: m.reasoning_efforts || null } : null;
  if (thinkingAvailable(info)) {
    fillThinkingSelect(sel, info);
    sel.disabled = false;
  } else {
    sel.innerHTML = '';
    sel.disabled = true;
  }
  updateModelButton('agent');
  renderAgentLocalTools();
  renderAgentMcpButton();
  updateAgentContextMeter();
  renderComposerPrimary('agent');
}

async function loadAgentConfigs() {
  const r = await api('agent/configs');
  const models = r.models || [];
  const servers = r.servers || [];
  AGENT_MODELS = models;
  AGENT_SERVERS = servers;
  AGENT_DISABLED_SERVERS = new Set(r.disabled_servers || []);
  AGENT_LOCAL_TOOLS = Array.isArray(r.local_tools) ? r.local_tools.slice() : [];
  MCP_STATUS = r.status || MCP_STATUS;
  const oldModel = $('#agentModel').value;
  const options = models.map(m => {
    const label = m.label || m.name;
    return new Option(m.backend === 'openai' ? label + '（API）' : label, m.name);
  });
  $('#agentModel').replaceChildren(...(options.length ? options : [new Option('（没有可用的 Agent 模型）', '')]));
  if (models.some(m => m.name === oldModel)) $('#agentModel').value = oldModel;
  const state = composerState('agent');
  if (state) {
    agentEnsureMcpState(state);
    for (const sid of agentMcpEnabledServers(state)) {
      await agentEnsureServerToolsInState(state, sid);
    }
    if (!AGENT_TOOL_SERVER || !agentMcpEnabledServers(state).includes(AGENT_TOOL_SERVER)) {
      AGENT_TOOL_SERVER = agentMcpEnabledServers(state)[0] ||
        (servers[0] ? servers[0].id : '');
    }
  }
  fillAgentMcpToolSource();
  renderAgentMcpServers();
  renderAgentLocalTools();
  updateAgentThinking();
  renderAgentMcpButton();
  if (AGENT_TOOL_SERVER && !AGENT_DISABLED_SERVERS.has(AGENT_TOOL_SERVER)) {
    await loadAgentTools(AGENT_TOOL_SERVER);
  } else {
    AGENT_TOOLS = [];
    AGENT_SELECTED_TOOLS = new Set();
    renderAgentTools();
  }
  renderAgentMcpButton();
  updateAgentContextMeter();
}

