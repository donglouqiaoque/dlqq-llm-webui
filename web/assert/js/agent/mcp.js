function agentServerMeta(serverId) {
  return AGENT_SERVERS.find(s => s.id === serverId) || { id: serverId, name: serverId };
}

// 每个会话保存一份 { serverId: { enabled, tools, initialized } }；每台服务器独立开关。
function agentEnsureMcpState(state) {
  if (!state) return {};
  if (!state.mcpServers || typeof state.mcpServers !== 'object') state.mcpServers = {};
  const known = new Set([...AGENT_SERVERS.map(s => s.id), ...AGENT_DISABLED_SERVERS]);
  if (known.size) {
    Object.keys(state.mcpServers).forEach(sid => {
      if (!known.has(sid)) delete state.mcpServers[sid];
    });
  }
  if (!state.mcpInitialized) {
    if (!AGENT_SERVERS.length) return state.mcpServers;
    state.mcpInitialized = true;
    const legacyServer = state.server || '';
    if (legacyServer && known.has(legacyServer)) {
      state.mcpServers[legacyServer] = {
        enabled: state.mcpEnabled !== false,
        tools: Array.isArray(state.tools) ? state.tools.slice() : [],
        initialized: true,
      };
    } else {
      // 新会话只使用全局已启用的服务器，首次加载工具后默认全选。
      const enabledDefault = state.mcpEnabled !== false;
      AGENT_SERVERS.forEach(server => {
        const cached = agentServerToolNames(server.id);
        state.mcpServers[server.id] = {
          enabled: enabledDefault,
          tools: cached,
          initialized: cached.length > 0,
        };
      });
    }
  }
  return state.mcpServers;
}

function agentEnableAllMcpServers(state) {
  const mcp = agentEnsureMcpState(state);
  AGENT_SERVERS.forEach(server => {
    let entry = mcp[server.id];
    if (!entry) {
      entry = { enabled: true, tools: [], initialized: false };
      mcp[server.id] = entry;
    }
    entry.enabled = true;
  });
}

function agentMcpEnabledServers(state) {
  const st = state || composerState('agent');
  const mcp = agentEnsureMcpState(st);
  return Object.keys(mcp).filter(sid =>
    mcp[sid]?.enabled && !AGENT_DISABLED_SERVERS.has(sid) && AGENT_SERVERS.some(s => s.id === sid));
}

function agentServerToolNames(serverId) {
  const status = MCP_STATUS[serverId];
  if (status && Array.isArray(status.tools)) {
    return status.tools.map(t => t.name).filter(Boolean);
  }
  return [];
}

async function agentLoadServerTools(serverId) {
  if (!serverId || AGENT_DISABLED_SERVERS.has(serverId)) return null;
  let status = MCP_STATUS[serverId];
  if (status?.state === 'reconnecting' && !status.tools?.length) return null;
  if (!status || !Array.isArray(status.tools) ||
      !status.tools.every(t => t && t.public_name)) {
    try {
      const r = await api('agent/tools?server=' + encodeURIComponent(serverId));
      if (AGENT_DISABLED_SERVERS.has(serverId)) return null;
      if (MCP_STATUS[serverId] === status) {
        MCP_STATUS[serverId] = { ok: !!r.ok, tools: r.tools || [], error: r.error || '' };
      }
    } catch (e) {
      if (AGENT_DISABLED_SERVERS.has(serverId)) return null;
      if (MCP_STATUS[serverId] === status) {
        MCP_STATUS[serverId] = { ok: false, tools: [], error: e.message };
      }
    }
    status = MCP_STATUS[serverId];
  }
  // 暂无有效目录和成功获取到空目录含义不同。前者不能清空会话的工具勾选。
  if (!Array.isArray(status?.tools) || (status.ok === false && !status.tools.length)) return null;
  return status.tools;
}

// 确保某台服务器的工具已加载；第一次启用时默认全选，已初始化则按保存的勾选过滤。
async function agentEnsureServerToolsInState(state, serverId) {
  const tools = await agentLoadServerTools(serverId);
  if (!state || !tools || AGENT_DISABLED_SERVERS.has(serverId)) return tools || [];
  const mcp = agentEnsureMcpState(state);
  let entry = mcp[serverId];
  if (!entry) {
    entry = { enabled: false, tools: [], initialized: false };
    mcp[serverId] = entry;
  }
  const names = tools.map(t => t.name).filter(Boolean);
  const oldAvailable = Array.isArray(entry.availableTools)
    ? entry.availableTools.slice() : null;
  if (!entry.initialized) {
    entry.tools = names.slice();
    entry.initialized = true;
  } else {
    const available = new Set(names);
    const selected = (entry.tools || []).filter(name => available.has(name));
    // 服务器重连/刷新后新增的工具默认勾选，保证 Agent 能立即看到并使用；
    // 移除的工具从勾选中删掉。
    if (oldAvailable) {
      names.forEach(name => {
        if (!oldAvailable.includes(name) && !selected.includes(name)) {
          selected.push(name);
        }
      });
    }
    entry.tools = selected;
  }
  entry.availableTools = names;
  return tools;
}

// MCP 重连/刷新后同步 Agent 侧缓存、工具勾选和工具来源面板。
function syncAgentServerToolState(serverId, tools, oldTools) {
  if (!serverId || !Array.isArray(tools)) return;
  const names = tools.map(t => t.name).filter(Boolean);
  const oldNames = Array.isArray(oldTools)
    ? oldTools.map(t => t && t.name).filter(Boolean) : null;
  let changed = false;
  AGENT_STATES.forEach(state => {
    const mcp = state.mcpServers || {};
    const entry = mcp[serverId];
    if (!entry) return;
    const previousAvailable = Array.isArray(entry.availableTools)
      ? entry.availableTools.slice() : oldNames;
    const available = new Set(names);
    let selected = (entry.tools || []).filter(name => available.has(name));
    if (!entry.initialized) {
      selected = names.slice();
      entry.initialized = true;
    } else if (previousAvailable) {
      names.forEach(name => {
        if (!previousAvailable.includes(name) && !selected.includes(name)) {
          selected.push(name);
        }
      });
    }
    if (selected.length !== (entry.tools || []).length ||
        selected.some((name, i) => name !== (entry.tools || [])[i])) {
      changed = true;
    }
    entry.tools = selected;
    entry.availableTools = names;
  });
  const state = composerState('agent');
  if (state) {
    fillAgentMcpToolSource();
    renderAgentMcpServers();
    renderAgentMcpButton();
    if (AGENT_TOOL_SERVER === serverId) loadAgentTools(serverId);
    renderAgentTools();
    updateAgentContextMeter();
    if (changed) saveAgentState(state).catch(() => {});
  }
  if (MCP_EDIT_ID === serverId) mcpApplyStatus(serverId);
}

async function applyMcpStatusEvent(data) {
  if (!data || !data.server_id) return;
  const sid = data.server_id;
  const old = MCP_STATUS[sid] || {};
  const oldTools = old.ok !== false && Array.isArray(old.tools) ? old.tools : null;
  const next = Object.assign({}, old);
  ['ok', 'state', 'tools', 'error', 'attempts', 'last_error'].forEach(key => {
    if (key in data) next[key] = data[key];
  });
  MCP_STATUS[sid] = next;
  if (typeof data.enabled === 'boolean') mcpSyncEnabled(sid, data.enabled);
  const active = AGENT_SERVERS.some(s => s.id === sid);
  const enabled = data.enabled ?? (next.state !== 'disabled');
  if (!enabled) AGENT_DISABLED_SERVERS.add(sid);
  else if (active) AGENT_DISABLED_SERVERS.delete(sid);
  if (old.state !== next.state && (next.state === 'connected' || !enabled) &&
      (sid === 'dlqq-mcp-stdio' || sid === 'dlqq-mcp-http' ||
       AGENT_SERVERS.some(s => s.id === sid && s.name === 'dlqq-mcp'))) {
    WorkspacePermissions.changed();
  }
  // 全局禁用仅暂停使用，不能把空目录同步成用户主动取消的工具选择。
  if (enabled && next.ok !== false && Array.isArray(data.tools)) {
    syncAgentServerToolState(sid, data.tools, oldTools);
  }
  if (MCP_EDIT_ID === sid) mcpApplyStatus(sid);
  if (active !== enabled) {
    await loadAgentConfigs();
  }
}

async function agentRefreshMcpFromState(state) {
  if (!state || composerState('agent') !== state) return;
  if ($('#agentMcpEnabled')) {
    $('#agentMcpEnabled').checked = state.mcpEnabled !== false;
  }
  agentEnsureMcpState(state);
  let enabled = agentMcpEnabledServers(state);
  if (!AGENT_TOOL_SERVER || !enabled.includes(AGENT_TOOL_SERVER)) {
    AGENT_TOOL_SERVER = enabled[0] ||
      (AGENT_SERVERS[0] ? AGENT_SERVERS[0].id : '');
  }
  fillAgentMcpToolSource();
  renderAgentMcpServers();
  renderAgentMcpButton();
  updateAgentContextMeter();
  if (!enabled.length) return;
  try {
    await Promise.all(enabled.map(sid => agentEnsureServerToolsInState(state, sid)));
  } catch (e) {
    return;
  }
  if (composerState('agent') !== state) return;
  enabled = agentMcpEnabledServers(state);
  fillAgentMcpToolSource();
  renderAgentMcpServers();
  renderAgentMcpButton();
  updateAgentContextMeter();
  if (!AGENT_TOOL_SERVER) return;
  try {
    await loadAgentTools(AGENT_TOOL_SERVER);
  } catch (e) {
    return;
  }
  if (composerState('agent') !== state) return;
  fillAgentMcpToolSource();
  renderAgentMcpButton();
  updateAgentContextMeter();
}

function agentSelectedTools(state) {
  const st = state || composerState('agent');
  const out = [];
  agentMcpEnabledServers(st).forEach(sid => {
    const entry = agentEnsureMcpState(st)[sid];
    (entry.tools || []).forEach(name => {
      if (!out.includes(name)) out.push(name);
    });
  });
  return out;
}

function agentSelectedToolObjects(state) {
  const st = state || composerState('agent');
  const out = [];
  agentMcpEnabledServers(st).forEach(sid => {
    const selected = new Set((agentEnsureMcpState(st)[sid].tools) || []);
    agentServerToolNames(sid).forEach(tool => {
      if (selected.has(tool.name) && !out.some(t => t.name === tool.name)) out.push(tool);
    });
  });
  return out;
}

function fillAgentMcpToolSource() {
  const sel = $('#agentMcp');
  if (!sel) return;
  const state = composerState('agent');
  const enabled = agentMcpEnabledServers(state);
  const ids = enabled.length ? enabled : AGENT_SERVERS.map(s => s.id);
  sel.innerHTML = ids.length
    ? ids.map(sid => {
        const meta = agentServerMeta(sid);
        return `<option value="${esc(sid)}">${esc(meta.name || sid)}` +
               `${enabled.includes(sid) ? '' : '（未启用）'}</option>`;
      }).join('')
    : '<option value="">（没有 MCP 服务器）</option>';
  if (ids.includes(AGENT_TOOL_SERVER)) sel.value = AGENT_TOOL_SERVER;
  else if (ids.length) {
    AGENT_TOOL_SERVER = ids[0];
    sel.value = AGENT_TOOL_SERVER;
  } else {
    AGENT_TOOL_SERVER = '';
  }
}

function renderAgentMcpButton() {
  const btn = $('#btnAgentMcp');
  if (!btn) return;
  const state = composerState('agent');
  const cb = $('#agentMcpEnabled');
  // 有会话状态时以 state 为准，避免隐藏复选框还停留在上一个会话，
  // 把新会话错误显示成“MCP 关”，甚至反向覆盖 state.mcpEnabled。
  let enabled;
  if (state) {
    enabled = state.mcpEnabled !== false;
    if (cb) cb.checked = enabled;
  } else {
    enabled = cb ? cb.checked : true;
  }
  if (state) state.mcpEnabled = enabled;
  const total = AGENT_SERVERS.length;
  const localSelected = state ? agentSelectedLocalTools(state) : [];
  const localCount = localSelected.filter(agentLocalToolSupported).length;
  const enabledIds = enabled ? agentMcpEnabledServers(state) : [];
  const picked = enabledIds.reduce(
    (sum, sid) => sum + ((agentEnsureMcpState(state)[sid] || {}).tools || []).length, 0);
  const totalTools = localCount + picked;
  btn.textContent = `工具 · ${totalTools}`;
  btn.classList.toggle('off', totalTools === 0);
  btn.disabled = false;
  btn.title = `工具列表：已选 ${totalTools} 个（内置 ${localCount}，MCP ${picked}）`;
  if ($('#agentMcpState')) {
    $('#agentMcpState').textContent = !total
      ? '没有 MCP 服务器'
      : (enabled ? `MCP 开 · ${enabledIds.length}/${total} 台 · ${picked} 个工具`
                 : 'MCP 关');
  }
  if ($('#agentToolList')) $('#agentToolList').classList.toggle('off', !enabled);
}

function renderAgentMcpServers() {
  const box = $('#agentMcpServerList');
  if (!box) return;
  const state = composerState('agent');
  const mcp = state ? agentEnsureMcpState(state) : {};
  const masterOn = $('#agentMcpEnabled') ? $('#agentMcpEnabled').checked : true;
  box.innerHTML = '';
  if (!AGENT_SERVERS.length) {
    box.innerHTML = '<div class="popempty">没有已启用的 MCP 服务器</div>';
    return;
  }
  AGENT_SERVERS.forEach(server => {
    const entry = mcp[server.id] || { enabled: false, tools: [] };
    const row = el('label', 'mcp-server-row' + (entry.enabled ? '' : ' disabled'));
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = !!entry.enabled;
    cb.disabled = !state || !masterOn;
    cb.onchange = async () => {
      if (!state) return;
      const entries = agentEnsureMcpState(state);
      let current = entries[server.id];
      if (!current) {
        current = { enabled: false, tools: [], initialized: false };
        entries[server.id] = current;
      }
      current.enabled = cb.checked;
      // 先按用户点击立即刷新，避免工具列表请求稍慢时看起来“勾了还是关闭”。
      fillAgentMcpToolSource();
      renderAgentMcpServers();
      renderAgentMcpButton();
      updateAgentContextMeter();
      if (cb.checked) await agentEnsureServerToolsInState(state, server.id);
      if (composerState('agent') !== state) return;
      fillAgentMcpToolSource();
      renderAgentMcpServers();
      renderAgentMcpButton();
      updateAgentContextMeter();
      if (AGENT_TOOL_SERVER) await loadAgentTools(AGENT_TOOL_SERVER);
      saveAgentState(state);
    };
    row.appendChild(cb);
    row.appendChild(el('span', 'sname', server.name || server.id));
    row.appendChild(el('span', 'scount',
      entry.enabled ? `${(entry.tools || []).length} 工具` : '已关闭'));
    row.title = server.name || server.id;
    box.appendChild(row);
  });
}

async function openAgentMcpMenu() {
  const anchor = $('#btnAgentMcp');
  const pop = $('#agentMcpPop');
  if (!anchor || !pop) return;
  if (!pop.dataset.closeBound) {
    pop.dataset.closeBound = '1';
    pop.addEventListener('click', e => {
      if (e.target === pop) closePopover(true);
    });
  }
  // MCP 开关需要挂在具体会话状态上；还没开始对话时先建立草稿会话。
  let state = composerState('agent');
  if (!state) {
    agentNewChat();
    state = composerState('agent');
  }
  if ($('#agentMcpEnabled')) {
    $('#agentMcpEnabled').checked = state ? state.mcpEnabled !== false : true;
  }
  if (state) agentEnsureMcpState(state);
  const enabled = agentMcpEnabledServers(state);
  for (const sid of enabled) await agentEnsureServerToolsInState(state, sid);
  if (!AGENT_TOOL_SERVER || !enabled.includes(AGENT_TOOL_SERVER)) {
    AGENT_TOOL_SERVER = enabled[0] || (AGENT_SERVERS[0] ? AGENT_SERVERS[0].id : '');
  }
  fillAgentMcpToolSource();
  renderAgentMcpServers();
  renderAgentLocalTools();
  renderAgentMcpButton();
  if (AGENT_TOOL_SERVER) await loadAgentTools(AGENT_TOOL_SERVER);
  else renderAgentTools();
  openPopover(anchor, pop);
}
