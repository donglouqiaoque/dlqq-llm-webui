/* ---------------- MCP 配置 ---------------- */
function mcpTransportChanged() {
  const selected = $('#mcpTransport').value;
  for (const kind of ['http', 'stdio', 'managed']) {
    document.querySelectorAll('.mcp-' + kind).forEach(row => {
      row.style.display = selected === kind ? 'flex' : 'none';
    });
  }
}

function mcpReadForm() {
  const transport = $('#mcpTransport').value;
  return {
    id: MCP_EDIT_ID,
    name: $('#mcpName').value.trim(),
    transport: transport === 'managed' ? 'http' : transport,
    managed: transport === 'managed',
    command: $('#mcpCommand').value.trim(),
    args: $('#mcpArgs').value.trim(),
    cwd: $('#mcpCwd').value.trim(),
    url: $('#mcpUrl').value.trim(),
  };
}

function mcpStatusText(st) {
  if (!st || !st.state) return st && st.ok ? '已连接' : '未检测';
  return { connected: '已连接', reconnecting: '重连中',
           failed: '重连失败', stopped: '已停止' }[st.state] || st.state;
}

function mcpApplyStatus(id) {
  const st = MCP_STATUS[id] || {};
  if (st.ok) {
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
