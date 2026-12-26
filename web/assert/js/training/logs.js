// ---- 训练日志：xterm.js 终端（保留 \r / ANSI） ----
let TRAIN_TERM = null;
let TRAIN_PROGRESS = null;
let TRAIN_PENDING = '';

function stripAnsi(s) {
  return (s || '').replace(/\x1b\[[0-?]*[ -/]*[@-~]/g, '');
}
function termAtBottom(term) {
  const b = term && term.buffer && term.buffer.active;
  if (!b) return false;
  return b.baseY - b.viewportY <= 2;
}
function updateTrainProgress() {
  if (!TRAIN_PROGRESS) return;
  // 只显示当前未以 \n 结束的那一行；有 \r 时取最后一个片段。
  const cut = TRAIN_PENDING.lastIndexOf('\r');
  const text = stripAnsi(TRAIN_PENDING.slice(cut + 1)).replace(/\r/g, '');
  if (!text) {
    TRAIN_PROGRESS.textContent = '';
    TRAIN_PROGRESS.style.display = 'none';
    return;
  }
  TRAIN_PROGRESS.textContent = text;
  TRAIN_PROGRESS.style.display = 'block';
}
function fitTrainTerm() {
  if (!TRAIN_TERM) return;
  const el = $('#trainLog');
  if (!el.clientWidth || !el.clientHeight) return;
  const cols = Math.max(20, Math.floor((el.clientWidth - 25) / 7.3));
  // 固定视口高度，交给 xterm 自己的 viewport 滚动；不再让终端高度
  // 跟内容无限增长，避免外层和 xterm 两套滚动条抢事件。
  const rows = Math.max(8, Math.floor((el.clientHeight - 16) / 16));
  try { TRAIN_TERM.resize(cols, rows); } catch (e) { /* 忽略 */ }
}
function initTrainTerm() {
  const el = $('#trainLog');
  if (!window.Terminal) {
    console.error('xterm.js 未加载');
    return;
  }
  try {
    TRAIN_TERM = new Terminal({
      convertEol: true,
      cursorBlink: false,
      disableStdin: true,
      scrollback: 100000,
      fontFamily: 'Consolas, "Courier New", monospace',
      fontSize: 12,
      theme: (typeof window.dlqqTerminalTheme === 'function'
        ? window.dlqqTerminalTheme()
        : { background: '#0a0c10', foreground: '#d8dee9' }),
    });
    TRAIN_TERM.open(el);
    TRAIN_PROGRESS = document.createElement('div');
    TRAIN_PROGRESS.className = 'xterm-progress';
    el.appendChild(TRAIN_PROGRESS);
    fitTrainTerm();
    new ResizeObserver(fitTrainTerm).observe(el);
    requestAnimationFrame(() => {
      fitTrainTerm();
      setTimeout(fitTrainTerm, 120);
    });
  } catch (e) {
    console.error('xterm 初始化失败：', e);
    TRAIN_TERM = null;
  }
}
function trainWrite(data) {
  if (!data) return;
  if (!TRAIN_TERM) {
    $('#trainLog').textContent += data;
    return;
  }
  // 连续回车刷新只保留当前帧，不能让整个训练区间的进度堆积在内存中。
  const records = (TRAIN_PENDING + data).split('\n');
  TRAIN_PENDING = records.pop();
  const cut = TRAIN_PENDING.lastIndexOf('\r', TRAIN_PENDING.length - 2);
  if (cut >= 0 && cut < TRAIN_PENDING.length - 1) TRAIN_PENDING = TRAIN_PENDING.slice(cut + 1);
  if (records.length) {
    const atBottom = termAtBottom(TRAIN_TERM);
    const lines = records.map(line => line.replace(/\r$/, '').split('\r').pop());
    TRAIN_TERM.write(lines.join('\n') + '\n', () => {
      if (atBottom) TRAIN_TERM.scrollToBottom();
    });
  }
  updateTrainProgress();
}
function trainReset() {
  TRAIN_PENDING = '';
  if (TRAIN_PROGRESS) {
    TRAIN_PROGRESS.textContent = '';
    TRAIN_PROGRESS.style.display = 'none';
  }
  if (TRAIN_TERM) {
    TRAIN_TERM.reset();
    fitTrainTerm();
    TRAIN_TERM.scrollToBottom();
  } else {
    $('#trainLog').textContent = '';
  }
}

// 训练和微调的磁盘快照、SSE 都使用同一份日志的 UTF-8 字节位置，刷新时保留已显示的滚动位置。
function createRunLog(kind, active, reset, write, fail) {
  let name = '', offset = 0, pending = null;
  const encoder = new TextEncoder(), decoder = new TextDecoder();

  function append(data, end) {
    if (end <= offset) return;
    const bytes = encoder.encode(data);
    if (end - offset < bytes.length) data = decoder.decode(bytes.subarray(bytes.length - (end - offset)));
    offset = end;
    write(data);
  }
  async function replay(events = [], recoverGap = true) {
    if (!active()) return;
    const buffer = pending = pending ? pending.concat(events) : events;
    try {
      const r = await api(kind + '/log');
      if (pending !== buffer || !active()) return;
      if (!r.ok) throw new Error(r.error || '无法读取日志');
      const raw = r.raw || '', end = r.offset || 0;
      if (name !== r.log || end < offset || end - offset > encoder.encode(raw).length) {
        name = r.log || '';
        offset = 0;
        reset(name);
      }
      append(raw, end);
    } catch (e) { if (pending === buffer) fail(e); }
    finally {
      if (pending === buffer) {
        pending = null;
        // 回填时的在途事件可能来自刚结束的旧任务，不能让它们清空新任务的指标。
        if (active()) for (const event of buffer) {
          if (event.log !== name) continue;
          if (event.start > offset) {
            // 快照响应在路上时也可能漏掉事件。至多补读一次，不能跨过缺口推进游标。
            if (recoverGap) await replay(buffer, false);
            break;
          }
          append(event.data, event.offset);
        }
      }
    }
  }
  function onRaw(event) {
    if (!active()) return;
    if (pending) pending.push(event);
    else if (event.log !== name || event.start > offset) replay([event]);
    else append(event.data, event.offset);
  }
  return {replay, onRaw, get name() { return name; }};
}
