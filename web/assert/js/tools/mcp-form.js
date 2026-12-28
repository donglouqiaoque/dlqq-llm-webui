/* ---------------- MCP 配置 ---------------- */
function mcpTransportChanged() {
  const selected = $('#mcpTransport').value;
  for (const kind of ['http', 'stdio']) {
    document.querySelectorAll('.mcp-' + kind).forEach(row => {
      row.style.display = selected === kind ? '' : 'none';
    });
  }
  const item = MCP_SERVERS.find(s => s.id === MCP_EDIT_ID);
  $('#mcpHttpPreset').hidden = !(selected === 'http' && item?.result_format === 'json' &&
    $('#mcpUrl').value.trim() === MCP_DEFAULTS.url && MCP_DEFAULTS.http_command);
  $('#mcpHttpCommand').textContent = MCP_DEFAULTS.http_command || '';
}

function mcpIsEnabled() {
  return $('#btnMcpEnabled').getAttribute('aria-checked') === 'true';
}

function mcpShowEnabled(enabled) {
  const button = $('#btnMcpEnabled');
  button.setAttribute('aria-checked', String(enabled));
  button.textContent = enabled ? '已启用' : '已禁用';
  button.title = MCP_EDIT_ID ? (enabled ? '立即禁用并断开此连接' : '立即启用已保存的配置')
    : '新配置保存后生效';
  $('#btnMcpRestart').disabled = !MCP_EDIT_ID || !enabled;
  $('#btnMcpTest').disabled = !enabled;
}

function mcpReadForm() {
  const transport = $('#mcpTransport').value;
  const item = { id: MCP_EDIT_ID, name: $('#mcpName').value.trim(), transport, enabled: mcpIsEnabled() };
  if (transport === 'http') return { ...item, url: $('#mcpUrl').value.trim() };
  return {
    ...item,
    command: $('#mcpCommand').value.trim(),
    args: $('#mcpArgs').value.trim(),
    cwd: $('#mcpCwd').value.trim(),
  };
}

function mcpStatusText(st) {
  if (!st || !st.state) return st && st.ok ? '已连接' : '未检测';
  return { connected: '已连接', connecting: '连接中', reconnecting: '重连中', disabled: '已禁用', disconnected: '未连接',
           failed: '重连失败', stopped: '已停止' }[st.state] || st.state;
}

function mcpApplyStatus(id) {
  const st = MCP_STATUS[id] || {};
  if (!mcpIsEnabled()) {
    MCP_TOOLS = [];
    mcpRenderTools([]);
    $('#mcpTestState').textContent = '已禁用，不会连接或自动重连';
  } else if (st.ok) {
    MCP_TOOLS = st.tools || [];
    mcpRenderTools(MCP_TOOLS);
    $('#mcpTestState').textContent = `${mcpStatusText(st)} · ${MCP_TOOLS.length} 个工具`;
  } else if (st.error) {
    MCP_TOOLS = [];
    mcpRenderTools([]);
    $('#mcpTestState').textContent = `${mcpStatusText(st)}：${st.error}`;
  } else {
    MCP_TOOLS = [];
    mcpRenderTools([]);
    const label = mcpStatusText(st);
    $('#mcpTestState').textContent = label === '未检测' ? '未检测' : label;
  }
}
