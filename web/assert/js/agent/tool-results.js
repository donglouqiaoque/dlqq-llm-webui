const TOOL_LABELS = {
  dlqq_deepseek_web_search: '联网搜索',
  dlqq_deepseek_web_fetch: '网页抓取',
  read_image: '读取图片', ragflow_llm_search: 'RAGFlow 大模型检索',
  ragflow_search: '检索 RAGFlow', ragflow_list_datasets: 'RAGFlow 知识库',
  dlqq_read_file: '读取文件', dlqq_read_bin_file: '读取二进制',
  dlqq_read_office_file: '读取 Office',
  dlqq_create_file: '创建文件', dlqq_overwrite_file: '覆盖文件',
  dlqq_append_file: '追加内容', dlqq_clear_file: '清空文件',
  dlqq_delete_file: '删除文件', dlqq_rename_file: '重命名文件',
  dlqq_move_file: '移动文件', dlqq_copy_file: '复制文件',
  dlqq_replace_text_in_file: '替换文本', dlqq_remove_text_in_file: '删除文本',
  dlqq_replace_lines_in_file: '替换行', dlqq_remove_lines_in_file: '删除行',
  dlqq_insert_text_in_file: '插入文本', dlqq_replace_text_in_dir: '批量替换',
  dlqq_list_dir_files: '列出目录', dlqq_list_dir_tree: '目录树',
  dlqq_search_file: '查找文件', dlqq_search_dir: '查找目录',
  dlqq_search_text_in_file: '搜索文件', dlqq_search_text_in_dir: '搜索目录',
  dlqq_run_command: '执行命令', dlqq_run_powershell: 'PowerShell',
  dlqq_run_pwsh: 'PowerShell 7', dlqq_build_project: '构建项目',
  dlqq_get_tool_list: '工具列表', dlqq_get_mcp_properties: 'MCP 配置',
  tool_search: '检索工具', dlqq_workspace_permission_get: '读取工作区权限',
  dlqq_workspace_permission_set: '设置工作区权限',
  dlqq_set_mcp_properties: '设置 MCP 配置',
  dlqq_get_current_time: '当前时间', dlqq_get_tools_env: '开发环境',
  dlqq_get_cwd_path: '当前目录', dlqq_get_command_list: '后台命令',
  dlqq_get_command_log: '命令日志',
  dlqq_write_bin_file: '写入二进制', dlqq_convert_office_file: '转换 Office',
  dlqq_zip: '压缩', dlqq_unzip: '解压',
};

function agentToolLabel(name) {
  // 模型侧 MCP 工具名是 mcp__<server>__<raw>；TOOL_LABELS 的键是原始工具名。
  // 必须先解析公共名再查表，否则已知工具永远命中不到中文映射。
  let raw = String(name || '');
  let server = '';
  if (raw.startsWith('mcp__')) {
    const rest = raw.slice(5);
    const sep = rest.indexOf('__');
    if (sep > 0) {
      server = rest.slice(0, sep);
      raw = rest.slice(sep + 2);
    }
  }
  const label = TOOL_LABELS[raw];
  if (label) return label;
  // 未知工具仍显示原始名；多服务器重名时再补充服务器名，避免默认把
  // 已知中文标题拉长成“读取文件 · dlqq-mcp”。
  if (server) return `${raw} · ${server}`;
  // 未知工具保留原始下划线；把下划线替换成空格会让 qq_send_file
  // 之类的工具名看起来像少了标识符分隔符。
  return raw.replace(/^dlqq_/, '') || '工具';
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

function toolResultHead(icon, title, meta, badges) {
  const head = el('div', 'tool-result-head');
  head.appendChild(el('span', 'agent-step-icon', icon || '📄'));
  const name = el('span', 'tool-result-title', title || '返回结果');
  name.title = title || '';
  head.appendChild(name);
  (badges || []).forEach(item => {
    if (!item || !item.text) return;
    head.appendChild(el('span', 'tool-result-badge' +
      (item.kind ? ' ' + item.kind : ''), item.text));
  });
  if (meta) head.appendChild(el('span', 'tool-result-meta', meta));
  return head;
}

function toolRawDetails(text) {
  const wrap = el('details', 'tool-raw');
  wrap.appendChild(el('summary', '', '查看原始返回'));
  const pre = el('pre', 'tool-text');
  pre.textContent = String(text || '');
  wrap.appendChild(pre);
  return wrap;
}

function toolDiffLines(text) {
  const lines = String(text || '').split(/\r?\n/);
  const body = [];
  let adds = 0;
  let dels = 0;
  for (const line of lines) {
    let m = /^([+-])\s*(\d+)\s*\|\s?(.*)$/.exec(line);
    if (m) {
      body.push({ kind: m[1] === '+' ? 'add' : 'del', ln: m[2], text: m[3],
                  sign: m[1] });
      if (m[1] === '+') adds += 1; else dels += 1;
      continue;
    }
    m = /^\s+(\d+)\s*\|\s?(.*)$/.exec(line);
    if (m) {
      body.push({ kind: 'ctx', ln: m[1], text: m[2], sign: '' });
      continue;
    }
    if (/^@@/.test(line)) {
      body.push({ kind: 'hunk', ln: '', text: line, sign: '' });
      continue;
    }
    if (line.trim()) body.push({ kind: 'meta', ln: '', text: line, sign: '' });
  }
  return body.some(item => item.kind === 'add' || item.kind === 'del')
    ? { body, adds, dels } : null;
}

function renderToolDiff(name, args, text, diff) {
  const box = document.createElement('div');
  const path = agentToolPath(args);
  box.appendChild(toolResultHead('📝', path || agentToolLabel(name),
    `${diff.adds} 增加 / ${diff.dels} 删除`,
    [{ text: '+' + diff.adds, kind: 'add' }, { text: '-' + diff.dels, kind: 'del' }]));
  const wrap = el('div', 'tool-diff');
  const body = el('div', 'tool-diff-body');
  const maxLines = 1600;
  diff.body.slice(0, maxLines).forEach(item => {
    const row = el('div', 'tool-diff-line ' + item.kind);
    row.appendChild(el('span', 'ln', item.ln || ''));
    row.appendChild(el('span', 'sign', item.sign || ''));
    row.appendChild(el('span', '', item.text));
    body.appendChild(row);
  });
  if (diff.body.length > maxLines) {
    body.appendChild(el('div', 'tool-diff-line meta',
      `…… 仅展示前 ${maxLines} 行，完整内容见原始返回`));
  }
  wrap.appendChild(body);
  box.appendChild(wrap);
  box.appendChild(toolRawDetails(text));
  return box;
}

function renderToolSearch(name, args, text) {
  if (!/^找到\s+\d+\s+处匹配/m.test(text) &&
      !/^\[\d+\]\s+\S+/m.test(text)) return null;
  const blocks = text.split(/\r?\n(?=\[\d+\]\s)/);
  const hits = [];
  blocks.forEach(block => {
    const head = /^\[(\d+)\]\s*(.+)$/m.exec(block);
    if (!head) return;
    const line = /第\s*(\d+)\s*行[:：]\s*(.*)/m.exec(block);
    const ctx = /上下文[:：]\s*\n([\s\S]*)$/m.exec(block);
    hits.push({
      index: head[1],
      path: head[2].trim(),
      lineNo: line ? line[1] : '',
      lineText: line ? line[2] : '',
      context: ctx ? ctx[1].replace(/\s+$/, '') : '',
    });
  });
  if (!hits.length) return null;
  const total = /找到\s+(\d+)\s+处匹配/m.exec(text);
  const box = document.createElement('div');
  box.appendChild(toolResultHead('🔎', agentToolArgHint('', args) || '搜索结果',
    total ? `共 ${total[1]} 处匹配` : `${hits.length} 处匹配`));
  const list = el('div', 'tool-search');
  hits.forEach(hit => {
    const card = el('div', 'tool-search-hit');
    card.appendChild(el('div', 'tool-search-path', hit.path));
    if (hit.lineNo) {
      card.appendChild(el('div', 'tool-search-line',
        `第 ${hit.lineNo} 行${hit.lineText ? '：' + hit.lineText : ''}`));
    }
    if (hit.context) {
      const pre = el('pre', 'tool-search-context', hit.context);
      card.appendChild(pre);
    }
    list.appendChild(card);
  });
  box.appendChild(list);
  box.appendChild(toolRawDetails(text));
  return box;
}

function renderToolTree(name, args, text) {
  if (!/[├└]──|目录结构[:：]/.test(text)) return null;
  const dir = agentToolPath(args) ||
    (/目录结构[:：]\s*(.+)/.exec(text) || [])[1] || '目录树';
  const stat = /统计[:：]\s*(.+)/.exec(text);
  const box = document.createElement('div');
  box.appendChild(toolResultHead('📁', dir, stat ? stat[1] : ''));
  const pre = el('pre', 'tool-tree');
  pre.textContent = text;
  box.appendChild(pre);
  return box;
}

function looksLineNumbered(text) {
  const lines = String(text || '').split(/\r?\n/).filter(line => line.trim()).slice(0, 20);
  if (!lines.length) return false;
  let hits = 0;
  lines.forEach(line => { if (/^\s*\d+\s*\|/.test(line)) hits += 1; });
  return hits >= Math.min(3, lines.length);
}

function renderToolRead(name, args, text) {
  const bin = name === 'dlqq_read_bin_file';
  if (!bin && !looksLineNumbered(text)) return null;
  const path = agentToolPath(args);
  const lineCount = String(text || '').split(/\r?\n/).filter(line => line.trim()).length;
  let range = '';
  if (args && (args.start_line != null || args.end_line != null)) {
    range = `第 ${args.start_line || 1}–${args.end_line || '末尾'} 行`;
  }
  const box = document.createElement('div');
  box.appendChild(toolResultHead(bin ? '🧬' : '📄', path || agentToolLabel(name),
    [range, bin ? `${text.length} 字符 HEX` : `${lineCount} 行`].filter(Boolean).join(' · ')));
  const pre = el('pre', 'tool-code');
  pre.textContent = text;
  box.appendChild(pre);
  return box;
}

function renderToolJson(text) {
  const trimmed = String(text || '').trim();
  if (!trimmed || !(trimmed.startsWith('{') || trimmed.startsWith('['))) return null;
  let value = null;
  try { value = JSON.parse(trimmed); } catch (e) { return null; }
  const box = document.createElement('div');
  const keys = value && typeof value === 'object' && !Array.isArray(value)
    ? Object.keys(value).length : (Array.isArray(value) ? value.length : 0);
  box.appendChild(toolResultHead('{}', 'JSON 返回',
    Array.isArray(value) ? `${keys} 项` : `${keys} 个字段`));
  const pre = el('pre', 'tool-json', JSON.stringify(value, null, 2));
  box.appendChild(pre);
  return box;
}

function renderToolKeyValue(text) {
  const lines = String(text || '').split(/\r?\n/).filter(line => line.trim());
  if (lines.length < 3) return null;
  const rows = [];
  for (const line of lines) {
    const m = /^([^:：]{1,50})[:：]\s*(.+)$/.exec(line);
    if (!m) return null;
    rows.push({ key: m[1].trim(), value: m[2] });
  }
  const box = document.createElement('div');
  box.appendChild(toolResultHead('🧾', '返回字段', `${rows.length} 项`));
  const table = el('div', 'tool-kv');
  rows.forEach(row => {
    const item = el('div', 'tool-kv-row');
    item.appendChild(el('span', 'tool-kv-key', row.key));
    item.appendChild(el('span', 'tool-kv-value', row.value));
    table.appendChild(item);
  });
  box.appendChild(table);
  box.appendChild(toolRawDetails(text));
  return box;
}

function renderAgentToolResult(card, name, text, isError) {
  const result = card.result;
  result.innerHTML = '';
  const raw = String(text || '');
  result.dataset.raw = raw;
  if (isError) {
    const box = el('div', 'tool-result-error');
    box.textContent = raw || '工具调用失败。';
    result.appendChild(box);
    return;
  }
  if (!raw.trim()) {
    result.appendChild(el('div', 'tool-empty', '工具没有返回内容。'));
    return;
  }
  if (name === 'read_image') {
    const match = raw.match(/\n(\/session-media\/[0-9a-f]{32}\/read-[0-9a-f]{64}\.(?:png|jpg|webp|gif))$/);
    if (match) {
      const description = raw.slice(0, match.index);
      const image = el('img', 'read-image-preview');
      image.loading = 'lazy';
      image.alt = description;
      image.src = match[1];
      result.append(el('div', 'muted', description), image);
      return;
    }
  }
  const diff = toolDiffLines(raw);
  if (diff) {
    result.appendChild(renderToolDiff(name, card.args, raw, diff));
    return;
  }
  const search = renderToolSearch(name, card.args, raw);
  if (search) {
    result.appendChild(search);
    return;
  }
  const tree = renderToolTree(name, card.args, raw);
  if (tree) {
    result.appendChild(tree);
    return;
  }
  const read = renderToolRead(name, card.args, raw);
  if (read) {
    result.appendChild(read);
    return;
  }
  const json = renderToolJson(raw);
  if (json) {
    result.appendChild(json);
    return;
  }
  const kv = renderToolKeyValue(raw);
  if (kv) {
    result.appendChild(kv);
    return;
  }
  result.appendChild(toolResultHead('📃', agentToolLabel(name),
    `${raw.length} 字符`));
  const pre = el('pre', 'tool-text', raw);
  result.appendChild(pre);
}
