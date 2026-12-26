function qqSetState(text, ok) {
  const el = $('#qqState');
  if (!el) return;
  el.textContent = text;
  el.style.color = ok === true ? 'var(--ok)' : (ok === false ? 'var(--err)' : '');
}

function qqSetPane(name) {
  const valid = ['config', 'chat', 'log'];
  QQ_PANE = valid.includes(name) ? name : 'config';
  document.querySelectorAll('.subtabs button[data-qq-pane]').forEach(btn => {
    btn.classList.toggle('on', btn.dataset.qqPane === QQ_PANE);
  });
  if ($('#qqConfigPane')) {
    $('#qqConfigPane').style.display = QQ_PANE === 'config' ? '' : 'none';
  }
  $('#qqLayout').style.display = QQ_PANE === 'chat' ? '' : 'none';
  if ($('#qqContextMeter')) {
    $('#qqContextMeter').style.display = QQ_PANE === 'chat' ? '' : 'none';
  }
  if (QQ_PANE === 'chat') qqUpdateContextMeter();
  $('#btnQqClear').hidden = QQ_PANE !== 'log';
  if ($('#qqLog')) $('#qqLog').style.display = QQ_PANE === 'log' ? '' : 'none';
}

function qqAppendLog(entry) {
  const box = $('#qqLog');
  if (!box) return;
  const line = document.createElement('div');
  line.className = 'qqlogline ' + (entry.level || 'info');
  line.textContent = `[${qqTime(entry.ts)}] [${entry.level || 'info'}] ${entry.text || ''}`;
  box.appendChild(line);
  box.scrollTop = box.scrollHeight;
}

function qqOnLog(entry) {
  if (!entry || typeof entry !== 'object') return;
  const id = Number(entry.id) || 0;
  if (id && id <= QQ_LAST_ID) return;
  if (id) QQ_LAST_ID = Math.max(QQ_LAST_ID, id);
  if ($('#qq').classList.contains('on') && ['chat', 'session', 'workspace'].includes(entry.level)) {
    const sid = entry.data && entry.data.session_id;
    if (entry.level !== 'chat' || sid !== qqSelected) {
      const peer = qqSelectedPeer();
      const follow = entry.level === 'session' && peer && peer.id === entry.data.workspace_id
        && peer.current === qqSelected;
      qqRefreshTree(follow ? sid : '').catch(e => qqSetState(e.message, false));
    }
  }
  qqAppendLog(entry);
}

async function qqLoadLogs() {
  try {
    const r = await api('qq/logs?since=0');
    if (!r.ok) return;
    qqRenderStatus(r.status);
    const logs = Array.isArray(r.logs) ? r.logs : [];
    const log = $('#qqLog');
    if (log) log.textContent = '';
    QQ_LAST_ID = 0;
    logs.forEach(entry => {
      qqAppendLog(entry);
      QQ_LAST_ID = Math.max(QQ_LAST_ID, Number(entry.id) || 0);
    });
  } catch (e) {
    /* 日志读取失败不阻断页面 */
  }
}

function qqRenderStatus(status) {
  if (!status) return;
  QQ_RUNNING = !!status.running;
  if ($('#btnQqStart')) $('#btnQqStart').disabled = QQ_RUNNING;
  if ($('#btnQqStop')) $('#btnQqStop').disabled = !QQ_RUNNING;
  qqSetState(QQ_RUNNING ? `运行中 · 内置 ${status.local_tool_count || 0} 个 · MCP ${status.mcp_tool_count || 0} 个工具` : '未运行',
             QQ_RUNNING ? true : null);
}
