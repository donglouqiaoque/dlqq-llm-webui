/* dlqq-mcp-server 的原生 structuredContent。字段值只写入文本节点，不解析 HTML 或 Markdown。 */
const DlqqResults = (() => {
  const fields = {
    file_path: '文件', dir_path: '目录', source_path: '来源', target_path: '目标', path: '路径',
    original_path: '原文件', output_path: '输出文件', markdown_path: 'Markdown 文件', new_name: '新名称',
    charset: '字符集', type: '类型', name: '名称', description: '说明', label: '名称', title: '标题',
    start_line: '起始行', end_line: '结束行', total_lines: '总行数', content: '内容', actual: '当前文件内容',
    old_line_count: '原行数', new_line_count: '新行数', added_count: '新增行', removed_count: '删除行',
    changes: '变更', dry_run: '仅预览', applied: '已写入', truncated: '结果已截断', mode: '模式',
    old_line: '旧行号', new_line: '新行号', text: '文本', line: '行号', context: '上下文',
    context_start_line: '上下文起始行', replacements: '替换次数', append: '追加写入',
    size: '大小', old_size: '原大小', new_size: '新大小', start_byte: '起始字节', end_byte: '结束字节',
    bytes_written: '写入字节', bytes_read: '读取字节', hex: '十六进制', is_directory: '目录',
    entries: '目录内容', children: '子项', file_count: '文件数', dir_count: '目录数', max_depth: '最大深度',
    paths: '路径', count: '数量', total: '总数', matches: '匹配行', scanned: '已扫描文件', modified: '已修改文件',
    failed_files: '读取失败', files: '文件列表', bom_count: 'BOM 数量', changed: '已变更',
    processed: '已处理', skipped: '已跳过', errors: '错误', message: '说明', code: '结果码',
    source_format: '源格式', target_format: '目标格式', format: '格式', width: '宽度', height: '高度',
    embedded_bitmap: '嵌入位图', screen_width: '屏幕宽度', screen_height: '屏幕高度', cursor_drawn: '绘制光标',
    original_size: '原始大小', compressed_size: '压缩后', saved_percent: '节省比例', source_count: '来源数',
    password_protected: '密码保护', zip_path: '压缩包', output_dir: '输出目录', extracted_size: '解压大小',
    has_more_files: '另有文件', workspace: '工作区', source: '来源', session_id: '会话标识',
    cwd: '进程工作目录', runtime_dir: '运行目录', cache_dir: '缓存目录', active_sessions: '活动会话',
    session_key: '会话键', agent_key: '代理键', workspace_key: '工作区键', cli_path: '客户端路径',
    permission_file: '权限文件', default_workspace: '默认工作区', resource_mode: '资源权限', operation_mode: '操作权限',
    tools: '可用工具', notified: '已通知', enabled_count: '已启用', disabled_count: '已禁用',
    key: '键名', value: '值', found: '已找到', properties: '属性', updated: '已更新', reset: '已重置',
    failed: '失败', cache: '缓存', log: '日志', runtime_data: '运行数据', deleted_entries: '删除条目',
    busy: '占用中', settings_preserved: '保留设置', scope: '范围', deleted_files: '删除文件',
    deleted_dirs: '删除目录', deleted_workspaces: '清理的工作区', deleted: '已删除',
    jar_path: 'JAR 路径', jar_exists: 'JAR 存在', build_time_utc: '构建时间 (UTC)', modified_ms: '修改时间 (ms)',
    version: '版本', vendor: '供应方', build_jdk: '构建 JDK', created_by: '构建工具',
    manifest_build_time_utc: '清单构建时间 (UTC)', read_error: '读取错误', os: '操作系统', os_version: '系统版本',
    java_version: 'Java 版本', java_vendor: 'Java 供应方', java_home: 'Java 目录',
    c: 'C 编译环境', java: 'Java', python: 'Python', node: 'Node.js', libraries: '依赖库', items: '列表',
    detected: '已检测到', compiler: '编译器', home: '目录', javac: 'Java 编译器', system: '系统环境', npm: 'npm',
    date_time: '日期与时间', timestamp: '时间戳 (s)', timestamp_ms: '时间戳 (ms)', weekday: '星期',
    timezone: '时区', offset: '偏移量', iso8601: 'ISO 8601', expression: '表达式', variables: '变量',
    result: '计算结果', is_exact: '精确值', dec: '十进制', oct: '八进制', bin: '二进制', confirmed: '已确认',
    query: '搜索词', requested_count: '请求条数', results: '搜索结果', untrusted: '外部内容',
    url: '网址', length: '原文长度', site_name: '站点', date: '日期', authority: '权威度',
    rerank_score: '相关度', snippet: '摘录', summary: '摘要', shell: '终端', background: '后台运行',
    wait_timed_out: '等待超时', exit_code: '退出码', output: '输出', id: '任务编号', pid: '进程号',
    log_file: '日志文件', status: '状态', start_time: '启动时间', command: '命令', programs: '任务列表',
    running: '运行中', terminated: '已终止', cleared: '已清理', steps: '执行步骤', operation: '操作',
    missing_script: '缺少脚本', script_path: '脚本', wait_seconds: '等待时间 (s)',
    x: '横坐标', y: '纵坐标', characters: '字符数', times: '次数', interval_ms: '间隔 (ms)', combo: '组合键',
    keys: '可用按键', target_x: '目标 X', target_y: '目标 Y', button: '按键', clicks: '点击次数',
    amount: '滚动量', start_x: '起点 X', start_y: '起点 Y', end_x: '终点 X', end_y: '终点 Y',
    duration_ms: '用时 (ms)', ports: '端口', open: '已打开', device: '设备', display_name: '显示名',
    scan_error: '扫描错误', baud: '波特率', logs: '日志', devices: '设备', state: '状态', ssid: '网络名称',
    signal: '信号', authentication: '认证方式', interfaces: '网卡', networks: '无线网络',
    uuid: '标识符', characteristics: '特征列表', instance_id: '实例标识', service: '服务',
    adapters: '适配器', address: '地址', rssi: '信号 (dBm)', connected: '已连接', services: '服务列表',
    characteristic: '特征', subscribed: '已订阅',
  };
  const codes = {
    SUCCESS: '成功', FAILURE: '失败', DENIED: '权限拒绝', CANCELLED: '已取消',
    TIMEOUT: '超时', INVALID_ARGUMENT: '参数无效', NOT_FOUND: '未找到',
  };
  const modes = {
    chat: '仅对话', readonly: '只读', workspace: '工作区修改', approval: '需批准',
    highrisk: '高危需批准', full: '完全权限',
  };
  const operations = {
    build: '构建', rebuild: '重新构建', chip_erase: '擦除', chip_download: '烧录', erase_download: '擦除并烧录',
    build_erase_download: '构建、擦除并烧录', rebuild_erase_download: '重新构建、擦除并烧录',
    run: '运行', debug: '调试', build_run: '构建并运行', build_debug: '构建并调试',
    rebuild_run: '重新构建并运行', rebuild_debug: '重新构建并调试',
  };
  const values = {
    code: codes, resource_mode: modes, operation_mode: modes, operation: operations, missing_script: operations,
    status: { running: '运行中', completed: '已完成', failed: '失败', killed: '已终止', modified: '已修改', skipped: '已跳过' },
    scope: { current: '当前', workspace: '工作区', all: '全部' },
    button: { left: '左键', middle: '中键', right: '右键' }, mode: { text: '文本', regex: '正则表达式' },
  };
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const label = key => Object.hasOwn(fields, key) ? fields[key] : key;
  const translate = (map, key) => Object.hasOwn(map, key) ? map[key] : String(key);
  const badge = (text, type = '') => el('span', 'dr-badge ' + type, text);
  const section = (parent, title, count) => {
    const heading = el('div', 'dr-subhead', title);
    if (count != null) heading.appendChild(el('span', '', count));
    parent.appendChild(heading);
  };

  // 长文件、目录和工具列表只挂载首屏。保留数组次序，按需继续展开。
  function pages(parent, count, row, size = 60) {
    let next = 0;
    function append() {
      const end = Math.min(next + size, count);
      while (next < end) parent.appendChild(row(next++));
      if (next >= count) return;
      const more = el('button', 'dr-more', '继续显示 · 剩余 ' + (count - next) + ' 项');
      more.type = 'button';
      more.onclick = () => { more.remove(); append(); };
      parent.appendChild(more);
    }
    append();
  }

  function lineRow(text, number, kind = '', oldNumber = null) {
    const item = el('div', 'dr-line ' + kind);
    if (oldNumber !== null) item.appendChild(el('span', 'dr-ln', oldNumber));
    item.appendChild(el('span', 'dr-ln', number));
    if (oldNumber !== null) item.appendChild(el('span', 'dr-sign',
      kind === 'added' ? '+' : kind === 'removed' ? '−' : ''));
    item.appendChild(el('span', 'dr-src', text));
    return item;
  }

  function lines(parent, values, start, hit) {
    const box = el('div', 'dr-code');
    pages(box, values.length, i => lineRow(values[i], start + i, start + i === hit ? 'hit' : ''), 250);
    parent.appendChild(box);
  }

  function edit(parent, changes) {
    if (!changes.length) {
      parent.appendChild(el('div', 'dr-empty', '内容没有变化'));
      return;
    }
    const box = el('div', 'dr-code');
    box.appendChild(lineRow('内容', '新', 'legend', '旧'));
    let old = 0, next = 0;
    pages(box, changes.length, i => {
      const row = changes[i];
      const gap = (row.old_line && old && row.old_line > old + 1) ||
                  (row.new_line && next && row.new_line > next + 1);
      if (row.old_line != null) old = row.old_line;
      if (row.new_line != null) next = row.new_line;
      // + / − 属于标记列。源码本身以符号或制表符开头时也逐字保留。
      const kind = ['removed', 'added', 'context'].includes(row.type) ? row.type : '';
      const item = lineRow(row.text, row.new_line ?? '', kind, row.old_line ?? '');
      if (gap) item.classList.add('gap');
      return item;
    }, 250);
    parent.appendChild(box);
  }

  function hexView(parent, data) {
    const src = data.hex.replaceAll(' ', '');
    const box = el('div', 'dr-code');
    pages(box, Math.ceil(src.length / 32), i => {
      const address = ((data.start_byte || 0) + i * 16).toString(16).toUpperCase().padStart(8, '0');
      const bytes = src.slice(i * 32, (i + 1) * 32).match(/.{1,2}/g) || [];
      const preview = bytes.map(byte => {
        const v = parseInt(byte, 16);
        return v >= 32 && v < 127 ? String.fromCharCode(v) : '·';
      }).join('');
      return lineRow(bytes.join(' ').padEnd(48, ' ') + '  ' + preview, address);
    }, 100);
    parent.appendChild(box);
  }

  function directory(parent, entries, depth = 0) {
    const list = el('div', 'dr-tree');
    pages(list, entries.length, i => {
      const item = entries[i];
      if (!object(item) || !['file', 'directory', 'error'].includes(item.type)) {
        return el('div', 'dr-leaf', JSON.stringify(item));
      }
      if (item.type === 'error') return el('div', 'dr-notice bad', item.message);
      const dir = item.type === 'directory';
      const nest = dir && Array.isArray(item.children) && item.children.length > 0;
      const row = el(nest ? 'summary' : 'div', 'dr-leaf');
      row.append(el('span', dir ? 'dr-dir' : '', (dir ? '▰  ' : '·  ') + item.name));
      if (!dir && item.size != null) row.appendChild(el('span', 'dr-size', bytes(item.size)));
      if (!nest) return row;
      const group = el('details', 'dr-branch');
      row.appendChild(badge(item.children.length));
      group.appendChild(row);
      const expand = () => {
        if (!group.open || group.childElementCount > 1) return;
        directory(group, item.children, depth + 1);
      };
      group.addEventListener('toggle', expand);
      group.open = depth === 0 && entries.length <= 10 && item.children.length <= 24;
      expand();
      return group;
    });
    parent.appendChild(list);
  }

  function bytes(n) {
    if (typeof n !== 'number') return String(n);
    const u = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
    let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(2) : n) + ' ' + u[i];
  }

  function scalar(key, value) {
    if (value === null) return '空值';
    if (value === '') return '空字符串';
    if (typeof value === 'boolean') return value ? '是' : '否';
    if (Object.hasOwn(values, key)) return translate(values[key], value);
    if (key === 'size' || key.endsWith('_size')) return bytes(value);
    if (key === 'saved_percent') return value + '%';
    if (['width', 'height', 'screen_width', 'screen_height'].includes(key)) return value + ' px';
    return String(value);
  }

  function fact(key, value, literal) {
    const cell = el('div', 'dr-fact');
    const k = literal ? key : label(key);
    const v = literal ? String(value) : scalar(key, value);
    const title = el('span', 'dr-key', k);
    title.title = key;
    const amount = el('span', 'dr-value', v);
    if (String(value) !== v) amount.title = String(value);
    if (key === 'exit_code') amount.classList.add(value === 0 ? 'good' : 'bad');
    if (key === 'added_count' || key === 'removed_count') {
      amount.classList.add(key === 'added_count' ? 'good' : 'bad');
    }
    if (key === 'resource_mode' || key === 'operation_mode') amount.classList.add('highlight');
    if (v.length > 24 || key === 'path' || key.endsWith('_path') || key.endsWith('_dir') ||
        ['workspace', 'cwd', 'description', 'command', 'expression', 'url', 'log_file'].includes(key)) {
      cell.classList.add('wide');
    }
    cell.append(title, amount);
    return cell;
  }

  function table(parent, rows, collectionKey) {
    const columns = [...new Set(rows.flatMap(row => Object.keys(row)))];
    const box = el('div', 'dr-table-scroll');
    const grid = el('table', 'dr-table');
    const header = grid.createTHead().insertRow();
    for (const key of columns) {
      const th = el('th', '', label(key));
      th.scope = 'col';
      th.title = key;
      header.appendChild(th);
    }
    const body = grid.createTBody();
    let offset = 0;
    const more = el('button', 'dr-more');
    more.type = 'button';
    function append() {
      const end = Math.min(rows.length, offset + 60);
      while (offset < end) {
        const row = rows[offset++];
        const tr = body.insertRow();
        for (const key of columns) {
          const td = tr.insertCell();
          if (!Object.hasOwn(row, key)) continue;
          const value = row[key];
          td.textContent = scalar(key, value);
          if (collectionKey === 'tools' && key === 'name') {
            const title = dlqqCatalogLabel(value, true);
            if (title && title !== value) td.prepend(el('div', 'dr-dir', title));
          }
          if (key === 'status') {
            if (value === 'completed' || value === 'modified') td.classList.add('good');
            if (value === 'failed') td.classList.add('bad');
          }
        }
      }
      more.hidden = offset === rows.length;
      more.textContent = '继续显示 · 剩余 ' + (rows.length - offset) + ' 项';
    }
    append();
    more.onclick = append;
    box.appendChild(grid);
    parent.appendChild(box);
    if (!more.hidden) parent.appendChild(more);
  }

  // 未知字段仍沿对象层次显示。仅按协议字段名和类型选择视图，绝不执行返回的数据。
  function collection(parent, key, rows, depth) {
    section(parent, label(key), rows.length);
    if (!rows.length) return;
    if (key === 'entries') return directory(parent, rows);
    if (key === 'logs') return lines(parent, rows, 1);
    const cards = ['matches', 'steps', 'results'].includes(key);
    if (!cards && rows.every(r => object(r) && Object.values(r).every(v => v === null || typeof v !== 'object'))) {
      return table(parent, rows, key);
    }
    const list = el('div', key === 'keys' ? 'dr-keys' : 'dr-list');
    pages(list, rows.length, i => {
      const row = rows[i];
      if (!object(row)) return el('div', 'dr-list-item', Array.isArray(row) ? JSON.stringify(row) : String(row));
      const card = el('div', 'dr-item');
      const rest = { ...row };
      const head = el('div', 'dr-item-title');
      head.appendChild(badge(i + 1));
      if (key === 'matches') {
        head.appendChild(el('span', 'dr-location', row.file_path));
        head.appendChild(badge('第 ' + row.line + ' 行', 'warn'));
        delete rest.file_path;
        delete rest.line;
        const context = row.context;
        if (Array.isArray(context) && context.length && Number.isInteger(row.context_start_line)) {
          lines(card, context, row.context_start_line, row.line);
          delete rest.context;
          delete rest.context_start_line;
          if (context[row.line - row.context_start_line] === row.text) delete rest.text;
        } else if (typeof row.text === 'string') {
          lines(card, [row.text], row.line, row.line);
          delete rest.text;
        }
      } else if (key === 'steps') {
        head.appendChild(el('strong', '', translate(operations, row.operation)));
        delete rest.operation;
        if (row.background) head.appendChild(badge('已转入后台', 'warn'));
        if (Number.isInteger(row.exit_code)) head.appendChild(badge('退出码 ' + row.exit_code, row.exit_code ? 'bad' : 'good'));
        delete rest.exit_code;
        delete rest.background;
      } else if (key === 'results') {
        head.appendChild(el('strong', '', row.title || row.site_name || '网页'));
        delete rest.title;
      }
      card.prepend(head);
      record(card, rest, '', depth + 1);
      return card;
    }, cards ? 15 : 60);
    parent.appendChild(list);
  }

  const longText = new Set(['content', 'actual', 'output', 'text', 'snippet', 'summary', 'message',
                            'read_error', 'scan_error']);
  function record(parent, data, tool = '', depth = 0, literal = false) {
    if (depth >= 8) {
      parent.appendChild(el('pre', 'dr-output', JSON.stringify(data, null, 2)));
      return;
    }
    const grid = el('div', 'dr-grid');
    const rest = [];
    for (const [key, value] of Object.entries(data)) {
      if (key === 'truncated' && !literal) {
        if (value) parent.appendChild(el('div', 'dr-notice warn', '返回内容已截断，统计值可能包含未显示的部分。'));
      } else if (Array.isArray(value) || object(value) || (!literal && typeof value === 'string' && (
        longText.has(key) || (key === 'hex' && ['dlqq_read_bin_file', 'dlqq_ble_read'].includes(tool))))) {
        rest.push([key, value]);
      } else {
        grid.appendChild(fact(key, value, literal));
      }
    }
    if (grid.childElementCount) parent.appendChild(grid);
    for (const [key, value] of rest) {
      if (key === 'changes' && Array.isArray(value) && value.every(object)) {
        section(parent, '变更明细');
        edit(parent, value);
      } else if (Array.isArray(value)) {
        collection(parent, key, value, depth);
      } else if (object(value)) {
        section(parent, label(key), Object.keys(value).length);
        record(parent, value, '', depth + 1, key === 'properties' || key === 'variables');
      } else if (key === 'content' && tool === 'dlqq_read_file' && Number.isInteger(data.start_line)) {
        if (data.total_lines === 0) parent.appendChild(el('div', 'dr-empty', '空文件'));
        else lines(parent, value.split('\n'), data.start_line);
      } else if (key === 'hex') {
        section(parent, '十六进制与字符预览');
        hexView(parent, data);
      } else {
        section(parent, label(key));
        const block = el('pre', 'dr-output', value);
        if (key === 'scan_error' || key === 'read_error') block.classList.add('bad');
        parent.appendChild(block);
      }
    }
  }

  function summary(obj) {
    const d = obj.data;
    if (!obj.success) return obj.code === 'FAILURE' ? '' : translate(codes, obj.code);
    if (Number.isInteger(d.added_count) && Number.isInteger(d.removed_count)) {
      return (d.dry_run ? '预览  ' : '') + '+' + d.added_count + '  −' + d.removed_count;
    }
    if (Number.isInteger(d.total_lines)) return d.total_lines ? '第 ' + d.start_line + '–' + d.end_line + ' 行' : '空文件';
    if (Array.isArray(d.entries)) return d.dir_count + ' 个目录 · ' + d.file_count + ' 个文件';
    if (Array.isArray(d.matches)) return d.total + ' 行命中';
    if (Array.isArray(d.results)) return d.results.length + ' 条结果';
    if (Array.isArray(d.steps)) return d.steps.length + ' 个步骤';
    if (d.resource_mode) return translate(modes, d.resource_mode) + ' / ' + translate(modes, d.operation_mode);
    if (d.background) return '后台运行';
    if (Number.isInteger(d.exit_code)) return '退出码 ' + d.exit_code;
    if (Number.isInteger(d.size)) return bytes(d.size);
    return '';
  }

  function render(obj) {
    const root = el('div', 'dlqq-result');
    const head = el('div', 'dr-header');
    const status = badge(translate(codes, obj.code), obj.success ? 'good' : 'bad');
    status.title = obj.code;
    head.appendChild(status);
    const data = { ...obj.data };
    if (data.untrusted === true) {
      head.appendChild(badge('外部内容 · 未验证', 'warn'));
      delete data.untrusted;
    }
    if (typeof data.applied === 'boolean') {
      head.appendChild(badge(data.dry_run ? '仅预览' : data.applied ? '已写入' : '未写入',
                             data.applied ? 'good' : 'warn'));
      delete data.applied;
      delete data.dry_run;
    }
    head.appendChild(el('span', 'dr-identity', obj.tool));
    const copy = el('button', 'dr-copy', '复制 JSON');
    copy.type = 'button';
    copy.onclick = () => copyMessageText(JSON.stringify(obj, null, 2));
    head.appendChild(copy);
    root.appendChild(head);
    if (obj.message) root.appendChild(el('div', 'dr-notice bad', obj.message));
    const body = el('div', 'dr-body');
    record(body, data, obj.tool);
    if (body.childElementCount) root.appendChild(body);
    const raw = el('details', 'dr-raw');
    raw.appendChild(el('summary', '', '查看原始 JSON'));
    raw.addEventListener('toggle', () => {
      if (raw.open && raw.childElementCount === 1) raw.appendChild(el('pre', 'dr-output', JSON.stringify(obj, null, 2)));
    });
    root.appendChild(raw);
    return root;
  }

  return { render, summary };
})();
