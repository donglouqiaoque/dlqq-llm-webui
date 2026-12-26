let cliProviders = [];
let cliSelected = null;

function selectCliModel(m, toggle = true) {
  cliSelected = toggle && cliSelected === m.name ? null : m.name;
  renderCliProvider();
  if (!cliSelected) return;
  $('#cliModelLabel').textContent = m.title || m.model;
  const context = $('#cliModelContext');
  context.value = m.context ?? '';
  context.placeholder = m.detected_context || 'CLI 默认';
  $('#btnCliUseMax').hidden = !m.max_context;
  $('#btnCliUseMax').onclick = () => { context.value = m.max_context; };
  $('#cliModelOutput').value = m.output ?? '';
  $('#cliIdleTimeout').value = m.idle_timeout;
  $('#cliLimits').textContent = (m.override_error ? m.override_error + ' · 已恢复检测值 · ' : '') +
    '目录默认 ' + (m.detected_context || '未知') + ' · 目录最大 ' + (m.max_context || '未知') +
    ' · 当前可用 ' + (m.usable_context || '未知') + '（' + m.context_percent + '%） · 上下文留空跟随 CLI 默认';
  $('#cliModelTool').value = m.tool_use;
  $('#cliModelImage').checked = m.input_modalities.includes('image');
  const efforts = modelEffortMap(m);
  $('#cliModelReason').checked = !!efforts;
  renderReasonRows(efforts, 'cli');
}

$('#cliModelReason').onchange = () => {
  renderReasonRows($('#cliModelReason').checked ? { low: 'low', medium: 'medium', high: 'high' } : null, 'cli');
};
$('#btnCliModelAddReason').onclick = () => {
  $('#cliModelReason').checked = true;
  const used = [...$('#cliModelReasonRows').children].map(row =>
    row.querySelector('select').value || row.querySelector('.reason-name').value.trim());
  const level = API_REASON_LEVELS.find(v => !used.includes(v)) || '';
  addReasonRow(level, level === 'off' ? null : level, 'cli');
};

async function persistCliModel(reset) {
  const name = cliSelected;
  const model = cliProviders.flatMap(p => p.models).find(m => m.name === name);
  if (!model) return;
  const override = {};
  try {
    if (!reset) {
      const timeout = $('#cliIdleTimeout');
      if (!timeout.reportValidity()) return;
      const context = $('#cliModelContext').value.trim();
      const output = $('#cliModelOutput').value.trim();
      if (context && context !== String(model.detected_context)) override.context = context;
      if (output) override.output = output;
      override.idle_timeout = Number(timeout.value);
      override.tool_use = $('#cliModelTool').value;
      override.input_modalities = $('#cliModelImage').checked ? ['text', 'image'] : ['text'];
      override.reasoning_efforts = $('#cliModelReason').checked ? readReasonRows('cli') : null;
    }
    $('#btnCliModelSave').disabled = $('#btnCliModelReset').disabled = true;
    const r = await api('cli/model', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: name, override }),
    });
    if (!r.ok) throw new Error(r.error || '保存失败');
    cliProviders = r.tools;
    const updated = cliProviders.flatMap(p => p.models).find(m => m.name === name);
    if (updated && name === cliSelected) selectCliModel(updated, false);
    else renderCliProvider();
    await Promise.all([loadChatConfigs(), loadAgentConfigs()]);
    toast(reset ? '已恢复 CLI 检测值' : 'CLI 模型设置已保存');
  } catch (err) { toast(err.message); }
  finally { $('#btnCliModelSave').disabled = $('#btnCliModelReset').disabled = false; }
}
$('#btnCliModelSave').onclick = () => persistCliModel(false);
$('#btnCliModelReset').onclick = () => persistCliModel(true);

function renderCliProvider() {
  const provider = cliProviders.find(item => item.name === $('#cliSelect').value);
  if (!provider) return;
  $('#cliStatus').textContent = provider.available
    ? [provider.login, `${provider.models.length} 个模型`].join(' · ')
    : '未找到可执行文件，请检查安装和 PATH';
  $('#cliModelEdit').hidden = !cliSelected || $('#cliModelsRow').hidden;
  const scroll = $('#cliModels').scrollTop;
  renderProviderModels($('#cliModels'), provider.models, provider.error, true);
  $('#cliModels').scrollTop = scroll;
  if (!provider.models.length && !provider.error) {
    $('#cliModels').replaceChildren(el('div', 'empty', '没有检测到可用模型'));
  }
}

async function detectCli(refreshMenus = true) {
  const button = $('#btnCliDetect');
  if (button.disabled) return;
  button.disabled = true;
  const status = $('#cliStatus');
  status.textContent = '正在检测…';
  try {
    const result = await api('cli');
    if (!result.ok) throw new Error(result.error || '检测失败');
    cliProviders = result.tools;
    cliSelected = null;
    const select = $('#cliSelect');
    const previous = select.value;
    select.replaceChildren(...cliProviders.map(p => new Option(p.label, p.name)));
    if (cliProviders.some(p => p.name === previous)) select.value = previous;
    renderCliProvider();
    if (refreshMenus) await Promise.all([loadChatConfigs(), loadAgentConfigs()]);
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

$('#cliSelect').addEventListener('change', () => { cliSelected = null; renderCliProvider(); });
$('#btnCliDetect').addEventListener('click', () => detectCli());

const cliLogBox = $('#cliLog');
const cliLogCall = $('#cliLogCall');
let cliTerminal = null;
let cliLogId = '', cliLogCursor = 0, cliCallList = '';
let cliLogBusy = false, cliLogTimer;

function showCliLogs(show) {
  $('#cliModelsRow').hidden = show;
  $('#cliModelEdit').hidden = show || !cliSelected;
  $('#cliLogControls').hidden = cliLogBox.hidden = !show;
  for (const [button, active] of [[$('#btnCliModels'), !show], [$('#btnCliLogs'), show]]) {
    button.classList.toggle('on', active);
    button.setAttribute('aria-pressed', String(active));
  }
  refreshCliLog();
}

function fitCliLog() {
  if (!cliLogBox.clientWidth || !cliLogBox.clientHeight) return;
  if (!cliTerminal) {
    cliTerminal = new Terminal({
      convertEol: true, disableStdin: true, scrollback: 10000, fontSize: 12,
      fontFamily: 'Consolas, "Courier New", monospace',
      theme: { background: '#0a0c10', foreground: '#d8dee9' },
    });
    cliTerminal.open(cliLogBox);
  }
  const screen = cliLogBox.querySelector('.xterm-screen');
  const width = screen.clientWidth / cliTerminal.cols;
  const height = screen.clientHeight / cliTerminal.rows;
  if (width && height) {
    const viewport = cliLogBox.querySelector('.xterm-viewport');
    cliTerminal.resize(Math.max(2, Math.floor((viewport.clientWidth - 16) / width)),
                       Math.max(1, Math.floor((cliLogBox.clientHeight - 16) / height)));
  }
}

function renderCliCalls(calls, requested) {
  const list = JSON.stringify(calls);
  if (cliCallList === list) return;
  cliCallList = list;
  const options = calls.map(c => new Option(`${c.started} · ${c.title} · ${c.status}`, c.id));
  const latest = options.length ? '跟随最新调用 · ' + options[0].text : '跟随最新调用';
  cliLogCall.replaceChildren(new Option(latest, ''), ...options);
  if (calls.some(c => c.id === requested)) cliLogCall.value = requested;
}

async function refreshCliLog() {
  clearTimeout(cliLogTimer);
  if (cliLogBusy || !cliLogBox.clientWidth || document.hidden) return;
  cliLogBusy = true;
  const requested = cliLogCall.value;
  let delay = 500;
  try {
    const query = new URLSearchParams({call: requested, previous: cliLogId, cursor: cliLogCursor});
    const data = await api('cli/logs?' + query);
    if (!data.ok) throw new Error(data.error || '读取日志失败');
    if (!cliLogBox.clientWidth || document.hidden) return;
    if (requested !== cliLogCall.value) {
      delay = 0;
      return;
    }
    renderCliCalls(data.calls, requested);
    $('#cliLogNotice').textContent = data.id ? '' : '暂无 CLI 调用';
    let text = data.text || '';
    if (cliLogId !== data.id || (data.id && cliLogCursor !== data.start)) {
      // xterm.reset() 会保留未结束的 OSC 序列。回放另一段输出时换一个解析器。
      if (cliTerminal && cliLogId) {
        cliTerminal.dispose();
        cliTerminal = null;
      }
      if (data.start > 0) text = '〔早期输出已移出缓冲区〕\r\n' + text;
    }
    if (!cliTerminal) fitCliLog();
    // 交给同一个终端解析器连续写入，保留跨请求的回车、退格、颜色和光标状态。
    if (text) await new Promise(resolve => cliTerminal.write(text, resolve));
    cliLogId = data.id;
    cliLogCursor = data.next || 0;
    if (data.more || cliLogCall.value !== requested) delay = 0;
  } catch (error) {
    $('#cliLogNotice').textContent = '日志读取失败：' + error.message;
    delay = 2000;
  } finally {
    cliLogBusy = false;
    if (cliLogBox.clientWidth && !document.hidden) cliLogTimer = setTimeout(refreshCliLog, delay);
  }
}

$('#btnCliModels').addEventListener('click', () => showCliLogs(false));
$('#btnCliLogs').addEventListener('click', () => showCliLogs(true));
cliLogCall.addEventListener('change', refreshCliLog);
new ResizeObserver(() => {
  if (cliLogBox.clientWidth) fitCliLog();
  refreshCliLog();
}).observe(cliLogBox);
document.addEventListener('visibilitychange', refreshCliLog);
