// MCP 显示名由实际连接给出。公开名继续用于路由、工具勾选及排查重名。
const LOCAL_TOOL_LABELS = {
  read_image: '读取图片', ragflow_llm_search: 'RAGFlow 大模型检索',
  ragflow_search: '检索 RAGFlow', ragflow_list_datasets: 'RAGFlow 知识库',
  tool_search: '检索工具', qq_send_file: '发送 QQ 文件', qq_send_reply: '回复 QQ 消息',
};

// 旧会话没有保存短名时，只从检测过的 dlqq 工具目录补标题。此查询不参与结果识别。
function dlqqCatalogLabel(name, raw = false) {
  for (const server of Object.values(MCP_STATUS)) {
    const entry = server?.tools?.find(t => t.dlqq_tool && (raw ? t.name : t.public_name) === name);
    if (entry?.tool_label) return entry.tool_label;
  }
  return '';
}

function agentToolLabel(name, info = {}) {
  if (info.dlqq_tool && info.tool_label) return info.tool_label;
  if (Object.hasOwn(LOCAL_TOOL_LABELS, name)) return LOCAL_TOOL_LABELS[name];
  if (info.type === 'tool' && typeof name === 'string') {
    const chat = name === 'dlqq_deepseek_web_search' || name === 'dlqq_deepseek_web_fetch';
    const old = dlqqCatalogLabel(name, chat);
    if (old) return old;
  }
  const match = String(name || '').match(/^mcp__(.+?)__(.+)$/);
  return match ? match[2] + ' · ' + match[1] : (name || '工具');
}

function agentToolPath(args) {
  if (!args || typeof args !== 'object') return '';
  for (const key of ['file_path', 'path', 'dir_path', 'directory',
                     'source_path', 'target_path', 'file']) {
    const value = args[key];
    if (typeof value === 'string' && value.trim()) return value.trim();
  }
  return '';
}

function agentToolShortPath(path) {
  const parts = String(path || '').split(/[\\/]/).filter(Boolean);
  return parts.length ? parts[parts.length - 1] : '';
}

function agentToolArgHint(name, args) {
  if (!args || typeof args !== 'object') return '';
  if (args.command) return String(args.command).replace(/\s+/g, ' ').slice(0, 46);
  if (args.question) return String(args.question).slice(0, 46);
  if (args.query) return String(args.query).slice(0, 46);
  if (args.pattern) return String(args.pattern).slice(0, 46);
  if (args.ssid) return String(args.ssid).slice(0, 46);
  const path = agentToolPath(args);
  return path ? agentToolShortPath(path) : '';
}

function renderAgentToolResult(card, data) {
  const target = card.result;
  const saved = { text: String(data.text ?? '') };
  const native = data.dlqq_result;
  const valid = native && typeof native === 'object' &&
    native.tool === data.dlqq_tool && typeof native.tool === 'string' && native.tool.startsWith('dlqq_') &&
    typeof native.success === 'boolean' && native.success !== !!(data.is_error ?? data.isError) &&
    typeof native.code === 'string' && native.data && typeof native.data === 'object' && !Array.isArray(native.data);
  if (valid) saved.dlqq_result = native;
  else if (native && !saved.text) saved.text = JSON.stringify(native);
  if (card.name === 'read_image' && /^\/session-media\/[0-9a-f]{32}\/read-[0-9a-f]{64}\.(png|jpg|webp|gif)$/.test(data.image_preview)) {
    saved.image_preview = data.image_preview;
  }
  // 保存结构化对象，折叠的历史步骤不提前创建大表格，也无需把 JSON 放入 HTML 属性。
  card.details._toolResult = saved;
  target.replaceChildren();
  if (!valid) {
    target.appendChild(el('pre', 'tool-text', saved.text));
    if (saved.image_preview) {
      const image = el('img', 'read-image-preview');
      image.loading = 'lazy';
      image.alt = saved.text;
      image.src = saved.image_preview;
      target.appendChild(image);
    }
    return;
  }
  const draw = () => {
    if (!card.details.open) return;
    card.details.removeEventListener('toggle', draw);
    if (card.details._toolResult !== saved) return;
    target.appendChild(DlqqResults.render(native));
  };
  if (card.details.open) draw();
  else card.details.addEventListener('toggle', draw);
}
