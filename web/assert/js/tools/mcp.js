function mcpFillForm(item) {
  MCP_EDIT_ID = item ? (item.id || '') : '';
  $('#mcpName').value = item ? (item.name || '') : '';
  const defaults = item && [MCP_DEFAULTS.id, MCP_DEFAULTS.http_id].includes(item.id) ? MCP_DEFAULTS : {};
  const stdio = item?.transport === 'stdio' ? item : defaults;
  $('#mcpTransport').value = item?.transport || 'stdio';
  $('#mcpCommand').value = stdio.command || '';
  $('#mcpArgs').value = stdio.args || '';
  $('#mcpCwd').value = stdio.cwd || '';
  $('#mcpUrl').value = item?.url || defaults.url || '';
  $('#btnMcpEnabled').disabled = false;
  $('#btnMcpDelete').disabled = !MCP_EDIT_ID;
  $('#mcpState').textContent = item ? '' : '新配置未保存';
  mcpShowEnabled(item?.enabled === true);
  mcpTransportChanged();
  mcpApplyStatus(MCP_EDIT_ID);
}

function mcpOptionLabel(server) {
  return server.name + ' · ' + server.transport.toUpperCase() + (server.enabled ? '' : '（已禁用）');
}

function mcpSyncEnabled(sid, enabled) {
  const server = MCP_SERVERS.find(s => s.id === sid);
  if (!server || server.enabled === enabled) return;
  server.enabled = enabled;
  const option = Array.from($('#mcpSelect').options).find(o => o.value === sid);
  if (option) option.textContent = mcpOptionLabel(server);
  if (sid === MCP_EDIT_ID) {
    mcpShowEnabled(enabled);
  }
}

async function toggleMcpEnabled() {
  const sid = MCP_EDIT_ID;
  const enabled = !mcpIsEnabled();
  if (!sid) {
    mcpShowEnabled(enabled);
    mcpApplyStatus('');
    return;
  }
  const button = $('#btnMcpEnabled');
  button.disabled = true;
  try {
    const r = await api('mcp/enabled', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: sid, enabled }),
    });
    if (!r.ok) return toast(r.error || '修改 MCP 启用状态失败');
    const current = r.server.enabled;
    if (!current) MCP_STATUS[sid] = { ok: false, state: 'disabled', tools: [] };
    else if (MCP_STATUS[sid]?.state === 'disabled') MCP_STATUS[sid] = { ok: false, state: 'connecting' };
    mcpSyncEnabled(sid, current);
    if (MCP_EDIT_ID === sid) mcpApplyStatus(sid);
    await loadAgentConfigs();
    if (MCP_EDIT_ID === sid) mcpApplyStatus(sid);
    WorkspacePermissions.changed();
  } catch (e) {
    toast(e.message);
  } finally {
    if (MCP_EDIT_ID === sid) button.disabled = false;
  }
}

function mcpRenderTools(tools) {
  const box = $('#mcpTools');
  box.innerHTML = '';
  if (!tools.length) {
    box.appendChild(el('div', 'empty', mcpIsEnabled() ? '还没有获取到工具' : '启用服务器后可查看工具列表'));
    return;
  }
  tools.forEach(t => {
    const row = el('div', 'sigrow');
    const name = el('div', 'name', t.tool_label || t.name || '');
    if (t.tool_label) name.appendChild(el('div', 'muted', t.name));
    row.appendChild(name);
    row.appendChild(el('div', 'muted', t.description || ''));
    box.appendChild(row);
  });
}

async function loadMcpConfigs(preferredId) {
  const r = await api('mcp/configs');
  MCP_SERVERS = r.servers || [];
  MCP_DEFAULTS = r.defaults || {};
  MCP_STATUS = r.status || {};
  const sel = $('#mcpSelect');
  const old = preferredId !== undefined ? preferredId : sel.value;
  sel.replaceChildren(new Option('（新配置）', ''), ...MCP_SERVERS.map(s => new Option(mcpOptionLabel(s), s.id)));
  const pick = MCP_SERVERS.some(s => s.id === old) ? old
    : (MCP_SERVERS[0] ? MCP_SERVERS[0].id : '');
  sel.value = pick;
  mcpFillForm(MCP_SERVERS.find(s => s.id === pick) || null);
  await loadAgentConfigs();
}

async function detectMcpServers() {
  const r = await api('mcp/detect', { method: 'POST' });
  if (!r.ok) return toast('MCP 检测失败：' + (r.error || '未知错误'));
  MCP_STATUS = r.status || {};
  mcpApplyStatus(MCP_EDIT_ID);
  await loadAgentConfigs();
}

async function reconnectMcpServer() {
  if (!MCP_EDIT_ID) return toast('先选择一个已保存的 MCP 服务器');
  if (!mcpIsEnabled()) return;
  const sid = MCP_EDIT_ID;
  $('#mcpTestState').textContent = '重连中…';
  try {
    const r = await api('mcp/restart', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: sid }),
    });
    if (MCP_EDIT_ID !== sid || !mcpIsEnabled()) return;
    if (!r.ok) {
      $('#mcpTestState').textContent = '重连失败：' + (r.error || '未知错误');
      return;
    }
    const oldTools = (MCP_STATUS[sid] || {}).tools;
    MCP_STATUS[sid] = { ok: true, state: 'connected',
                        tools: r.tools || [], error: '' };
    mcpApplyStatus(sid);
    syncAgentServerToolState(sid, r.tools || [], oldTools);
    await loadAgentConfigs();
  } catch (e) {
    if (MCP_EDIT_ID === sid && mcpIsEnabled()) $('#mcpTestState').textContent = '重连失败：' + e.message;
  }
}

async function saveMcpConfig() {
  const item = mcpReadForm();
  if (!item.name) return toast('请填写 MCP 名称');
  if (item.transport === 'stdio' && !item.command) return toast('请填写 STDIO 命令');
  if (item.transport === 'http' && !item.url) return toast('请填写 HTTP URL');
  const list = MCP_SERVERS.slice();
  const idx = MCP_EDIT_ID ? list.findIndex(x => x.id === MCP_EDIT_ID) : -1;
  if (idx >= 0) list[idx] = item;
  else list.push(item);
  const r = await api('mcp/configs', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ servers: list }),
  });
  if (!r.ok) return toast('保存失败：' + (r.error || '未知错误'));
  const saved = (r.servers || [])[idx >= 0 ? idx : list.length - 1];
  await loadMcpConfigs(saved ? saved.id : '');
  toast('MCP 配置已保存');
}

async function deleteMcpConfig() {
  if (!MCP_EDIT_ID) return toast('当前不是已保存的服务器');
  if (!confirm('删除这个 MCP 服务器配置？')) return;
  const list = MCP_SERVERS.filter(s => s.id !== MCP_EDIT_ID);
  const r = await api('mcp/configs', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ servers: list }),
  });
  if (!r.ok) return toast('删除失败：' + (r.error || '未知错误'));
  await loadMcpConfigs('');
  toast('已删除');
}

async function testMcpConfig() {
  const item = mcpReadForm();
  if (!item.enabled) return;
  if (!item.name) return toast('请填写 MCP 名称');
  if (item.transport === 'stdio' && !item.command) return toast('请填写 STDIO 命令');
  if (item.transport === 'http' && !item.url) return toast('请填写 HTTP URL');
  const btn = $('#btnMcpTest');
  btn.disabled = true;
  $('#mcpTestState').textContent = '连接中…';
  try {
    const r = await api('mcp/test', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ server: item }),
    });
    if (MCP_EDIT_ID !== item.id || !mcpIsEnabled()) return;
    if (JSON.stringify(mcpReadForm()) !== JSON.stringify(item)) {
      $('#mcpTestState').textContent = '配置已更改，请重新连接';
      return;
    }
    if (!r.ok) {
      $('#mcpTestState').textContent = '失败：' + (r.error || '未知错误');
      return;
    }
    MCP_TOOLS = r.tools || [];
    mcpRenderTools(MCP_TOOLS);
    $('#mcpTestState').textContent = `已连接 · ${MCP_TOOLS.length} 个工具`;
    if (r.persistent && MCP_EDIT_ID) {
      const oldTools = (MCP_STATUS[MCP_EDIT_ID] || {}).tools;
      MCP_STATUS[MCP_EDIT_ID] = { ok: true, state: 'connected',
                                  tools: MCP_TOOLS, error: '' };
      syncAgentServerToolState(MCP_EDIT_ID, MCP_TOOLS, oldTools);
      await loadAgentConfigs();
    }
  } catch (e) {
    if (MCP_EDIT_ID === item.id && mcpIsEnabled()) $('#mcpTestState').textContent = '失败：' + e.message;
  } finally {
    btn.disabled = !mcpIsEnabled();
  }
}

