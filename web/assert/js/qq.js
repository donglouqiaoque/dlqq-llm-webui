/* ---------------- QQ 页：QQ 机器人配置、状态和对话日志 ---------------- */
let QQ_CFG = null;
let QQ_PANE = 'chat';
let QQ_LAST_ID = 0;
let QQ_RUNNING = false;
let qqPeers = [];
let qqModels = [];
const qqModelSaves = new Map();
let qqSelected = '';
let qqHistoryRequest = 0;
let qqLive = null;
let qqHistoryPending = null;
let qqInboxRequest = 0;
let qqInbox = [];
let qqTreeRequest = 0;
let qqNameVersion = 0;
let QQ_CONTEXT_DATA = null;
let QQ_USAGE = null;
let QQ_SESSION_USAGE = null;
const QQ_HISTORY_TURNS = 8;
let QQ_HISTORY_STATE = {
  id: '',
  historyStart: 0,
  historyTotal: 0,
  historyHasMore: false,
  historyOutline: [],
  historyLoading: false,
  programmaticScroll: false,
};
const qqNameUpdates = new Map();

function qqMergePeerName(peer) {
  const existing = qqPeers.find(p => p.id === peer.id);
  if (existing) {
    existing.display_name = peer.display_name;
    existing.title = existing.alias || peer.display_name || peer.title;
  } else {
    qqPeers.push(peer);
  }
}

function qqWorkspaceName(peer) {
  if (!peer || !peer.id) return;
  qqNameUpdates.set(peer.id, {version: ++qqNameVersion, peer});
  qqMergePeerName(peer);
  qqRenderTree();
}

function qqApplySnapshot(peers, startedVersion) {
  qqPeers = peers;
  // 资料推送可能早于正在传输的旧 HTTP 快照，保留此次请求期间到达的新名称。
  for (const {version, peer} of qqNameUpdates.values()) {
    if (version <= startedVersion) continue;
    qqMergePeerName(peer);
  }
}
const qqCollapsed = new Set();
const qqSessionCollapsed = new Set();

function qqTime(ts) {
  if (!ts) return '';
  if (typeof ts === 'string' && !Number.isFinite(Number(ts))) {
    // 兼容旧会话里没有毫秒的时间戳。
    return /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(ts) ? ts + '.000' : ts;
  }
  const n = Number(ts);
  try {
    const d = new Date(n * 1000);
    const p = (v, w = 2) => String(v).padStart(w, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
           `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.` +
           `${p(d.getMilliseconds(), 3)}`;
  } catch (e) {
    return '';
  }
}

function qqStepStamp(ts, messageStamp) {
  const raw = String(ts || '');
  if (/^\d{4}-\d{2}-\d{2} /.test(raw)) return qqTime(raw);
  const short = /^(\d{2}:\d{2}:\d{2})(\.\d{3})?$/.exec(raw);
  if (short) {
    const date = String(messageStamp || '').slice(0, 10) || nowStamp().slice(0, 10);
    return `${date} ${short[1]}${short[2] || '.000'}`;
  }
  return raw;
}

function qqNicknameFromContent(text) {
  const raw = String(text || '');
  const named = /^\[QQ用户[:：]\s*([^\]]*)\]/.exec(raw);
  if (named) return named[1].trim() || 'QQ用户';
  const old = /^\[QQ用户ID[:：]\s*([^\]]*)\]/.exec(raw);
  if (old) {
    const nick = /（([^）]*)）/.exec(old[1]);
    return (nick && nick[1].trim()) || 'QQ用户';
  }
  return 'QQ用户';
}

function qqSplitUserContent(text) {
  const lines = String(text || '').split(/\r?\n/);
  const parts = [];
  let block = [];
  const flush = () => {
    if (block.length && block.join('\n').trim()) parts.push(block.join('\n').trim());
    block = [];
  };
  lines.forEach(line => {
    if (/^\[QQ用户(?:ID)?[:：]/.test(line)) {
      flush();
      block = [line];
    } else {
      block.push(line);
    }
  });
  flush();
  return parts.length ? parts : [String(text || '').trim()].filter(Boolean);
}

function qqSplitQuotePart(text) {
  const lines = String(text || '').split(/\r?\n/);
  const at = lines.findIndex(line =>
    /^\[引用(?:消息|\s+QQ用户(?:ID)?[:：])/.test(line));
  if (at < 0) return { main: String(text || '').trim(), quote: '' };
  return {
    main: lines.slice(0, at).join('\n').trim(),
    quote: lines.slice(at).join('\n').trim(),
  };
}

function qqAppendQuoteBubble(text, images, box) {
  const lines = String(text || '').split(/\r?\n/);
  if (lines.length && /^\[引用/.test(lines[0])) lines.shift();
  const bodyText = lines.join('\n').trim();
  if (!bodyText && !(images && images.length)) return;
  const wrap = el('div', 'qq-quote-bubble');
  wrap.appendChild(el('div', 'qq-quote-head', '引用消息'));
  const body = el('div', 'qq-quote-body');
  if (bodyText) {
    if (typeof renderMarkdown === 'function') renderMarkdown(body, bodyText);
    else body.textContent = bodyText;
  }
  wrap.appendChild(body);
  if (images && images.length) {
    const imageBox = appendMessageImages(el('div'), images);
    if (imageBox) wrap.appendChild(imageBox);
  }
  box.appendChild(wrap);
}

function qqQuoteSegments(text) {
  const lines = String(text || '').split(/\r?\n/);
  if (lines.length && /^\[引用/.test(lines[0])) lines.shift();
  const body = lines.join('\n').trim();
  if (!body) return [];
  const chunks = [];
  let block = [];
  const flush = () => {
    const value = block.join('\n').trim();
    if (value) chunks.push(value);
    block = [];
  };
  lines.forEach(line => {
    if (/^(?:===\s*消息\s*\d+\s*===|---\s*第\d+条\s*---)$/.test(line.trim())) {
      flush();
    }
    block.push(line);
  });
  flush();
  return chunks.length ? chunks : [body];
}

function qqRenderUserPart(part, ts, box, images, splitQuote = true, historyIndex = null) {
  const split = qqSplitQuotePart(part);
  const who = qqNicknameFromContent(part);
  if (splitQuote && split.quote) {
    const qImages = images || [];
    const quoteParts = qqQuoteSegments(split.quote);
    if (!quoteParts.length && qImages.length) {
      agentMsg('user', qImages.map(url => ({
        type: 'image_url', image_url: { url },
      })), ts, null, box, '引用');
    }
    quoteParts.forEach((qbody, index) => {
      const last = index === quoteParts.length - 1;
      const attach = last ? qImages : [];
      const qPayload = attach.length
        ? [{ type: 'text', text: qbody }].concat(attach.map(url => ({
            type: 'image_url', image_url: { url },
          })))
        : qbody;
      agentMsg('user', qPayload, ts, null, box, '引用');
    });
  }
  const mainImages = splitQuote && split.quote ? [] : (images || []);
  const mainText = splitQuote ? split.main : part;
  if (mainText || mainImages.length) {
    const payload = mainImages.length
      ? [{ type: 'text', text: mainText }].concat(mainImages.map(url => ({
          type: 'image_url', image_url: { url },
        })))
      : mainText;
    agentMsg('user', payload, ts, historyIndex, box, who);
  }
}

function qqAppendUserHistory(content, ts, box, historyIndex = null) {
  const parts = contentParts(content);
  const segments = qqSplitUserContent(parts.text || '');
  if (!segments.length) {
    if (parts.images.length) {
      agentMsg('user', parts.images.map(url => ({
        type: 'image_url', image_url: { url },
      })), ts, historyIndex, box, 'QQ用户');
    }
    return;
  }
  segments.forEach((part, index) => {
    const images = index === segments.length - 1 ? parts.images : [];
    // 历史消息只在显示层拆分引用，不回写原始会话内容。
    qqRenderUserPart(part, ts, box, images, true, historyIndex);
  });
}

function qqHistoryPreview(content) {
  const parts = typeof contentParts === 'function'
    ? contentParts(content) : {text: String(content || '')};
  return String(parts.text || '').replace(/\s+/g, ' ').trim().slice(0, 80);
}

function qqBuildHistoryOutline(history, start) {
  const outline = [];
  (history || []).forEach((m, index) => {
    if (!m || m.role !== 'user') return;
    outline.push({
      index: start + index,
      ts: qqTime(m.ts),
      prompt: qqHistoryPreview(m.content),
    });
  });
  return outline;
}

function qqShowCodexReasoning(out, info) {
  if (!info) return;
  const parts = [];
  if (Number.isInteger(info.tokens)) parts.push('推理 ' + info.tokens + ' Token');
  if (!out.flow.querySelector('.agent-think')) parts.push('Codex 未返回思考摘要');
  out.status.textContent = parts.join(' · ');
  out.status.title = out.status.textContent;
}

function qqRenderHistoryMessages(container, history, startIndex, options) {
  options = options || {};
  history.forEach((m, i) => {
    if (!m || !['user', 'assistant'].includes(m.role)) return;
    const index = startIndex + i;
    m.ts = qqTime(m.ts);
    if (Array.isArray(m.steps)) {
      m.steps.forEach(step => {
        if (step && step.ts) step.ts = qqStepStamp(step.ts, m.ts);
      });
    }
    if (m.role === 'user') {
      qqAppendUserHistory(m.content, m.ts, container, index);
      return;
    }
    if (options.collectMeta) {
      if (m.context) QQ_CONTEXT_DATA = m.context;
      QQ_USAGE = m.usage || null;
      if (m.session_usage) QQ_SESSION_USAGE = m.session_usage;
    }
    const out = agentRenderSavedTurn(m, index, container);
    if (!m.qq_turn_id) return;
    qqShowCodexReasoning(out, m.codex_reasoning);
    const previous = options.previous;
    const expand = previous?.id === m.qq_turn_id
      ? !previous.out.turn.classList.contains('collapsed') : false;
    if (expand) {
      out.turn.classList.remove('collapsed');
      out.turn.querySelector('.agent-turn-head').setAttribute('aria-expanded', 'true');
    }
    if (options.collectLive && m.running) {
      qqLive = {id:m.qq_turn_id, seq:m.seq, out};
    }
  });
}

function qqRefreshHistoryMore(box) {
  if (!box) return;
  let more = box.querySelector('.history-more');
  if (!QQ_HISTORY_STATE.historyHasMore) {
    if (more) more.remove();
    return;
  }
  if (!more) {
    more = el('button', 'history-more', '加载更早消息');
    more.type = 'button';
    more.onclick = () => qqLoadOlderHistory().catch(e => toast(e.message));
  }
  more.textContent = QQ_HISTORY_STATE.historyLoading ? '加载中…' : '加载更早消息';
  more.disabled = !!QQ_HISTORY_STATE.historyLoading;
  if (box.firstChild !== more) box.insertBefore(more, box.firstChild);
}

function qqBindHistoryLazy() {
  const box = $('#qqChat');
  if (!box || box._qqLazyBound) return;
  box._qqLazyBound = true;
  box.addEventListener('scroll', () => {
    if (typeof updateRailActive === 'function') updateRailActive('qq');
    if (QQ_HISTORY_STATE.programmaticScroll ||
        QQ_HISTORY_STATE.historyLoading ||
        !QQ_HISTORY_STATE.historyHasMore) return;
    if (box.scrollTop < 80) {
      qqLoadOlderHistory().catch(e => console.error('[QQ] 加载更早消息失败', e));
    }
  }, { passive: true });
}

async function qqLoadOlderHistory() {
  const peer = qqSelectedPeer();
  const sid = qqSelected;
  const box = $('#qqChat');
  const state = QQ_HISTORY_STATE;
  if (!peer || !box || !state.historyHasMore ||
      state.historyLoading) return false;
  state.historyLoading = true;
  qqRefreshHistoryMore(box);
  const oldHeight = box.scrollHeight;
  const oldTop = box.scrollTop;
  try {
    const r = await api('qq/history?' + new URLSearchParams({
      workspace: peer.id,
      session: sid,
      history_page: '1',
      history_turns: String(QQ_HISTORY_TURNS),
      history_before: String(state.historyStart),
    }));
    if (sid !== qqSelected || state !== QQ_HISTORY_STATE || !r.ok) return false;
    const history = Array.isArray(r.history) ? r.history : [];
    const start = r.history_start ?? Math.max(0, state.historyStart - history.length);
    const frag = document.createDocumentFragment();
    qqRenderHistoryMessages(frag, history, start, {});
    state.historyStart = start;
    state.historyTotal = r.history_total ?? state.historyTotal;
    state.historyHasMore = !!r.history_has_more;
    state.historyOutline = Array.isArray(r.history_outline)
      ? r.history_outline : state.historyOutline;
    const empty = box.querySelector('.empty');
    if (empty) empty.remove();
    const more = box.querySelector('.history-more');
    if (more) box.insertBefore(frag, more.nextSibling);
    else box.insertBefore(frag, box.firstChild);
    qqRefreshHistoryMore(box);
    state.programmaticScroll = true;
    box.scrollTop = oldTop + Math.max(0, box.scrollHeight - oldHeight);
    requestAnimationFrame(() => {
      state.programmaticScroll = false;
    });
    if (typeof positionConversationRail === 'function') positionConversationRail('qq');
    if (typeof renderConversationRail === 'function') renderConversationRail('qq');
    if (typeof updateRailActive === 'function') updateRailActive('qq');
    return true;
  } finally {
    state.historyLoading = false;
    qqRefreshHistoryMore(box);
  }
}

function qqRenderInbox() {
  const button = $('#btnQqUninjected');
  button.disabled = !qqSelectedPeer();
  button.classList.toggle('has-items', !!qqInbox.length);
  $('#qqUninjectedCount').textContent = String(qqInbox.length);
  const list = $('#qqInboxList');
  if (!list) return;
  const scroll = list.scrollTop;
  const follow = list.scrollHeight - list.scrollTop - list.clientHeight < 32;
  list.replaceChildren();
  const labels = {waiting:'等待触发回复', steering:'等待插话注入',
                  starting:'等待本轮开始', recovered:'等待下次触发'};
  for (const item of qqInbox) {
    const entry = el('div', 'qq-inbox-entry');
    const head = el('small');
    head.append(el('b', '', labels[item.state] || '待注入'), el('time', '', qqTime(item.ts)));
    const parts = contentParts(item.content);
    entry.append(head, el('div', '', parts.text));
    if (parts.images.length) appendMessageImages(entry, parts.images);
    else if (item.images) entry.append(el('small', '', '图片附件 × ' + item.images));
    list.append(entry);
  }
  if (!qqInbox.length) list.append(el('div', 'popempty', '当前会话没有待注入的消息'));
  list.scrollTop = follow ? list.scrollHeight : scroll;
}

function qqOpenInbox() {
  const button = $('#btnQqUninjected');
  if (ACTIVE_POP_ANCHOR === button) return closePopover(true);
  const pop = el('div', 'popmenu qq-inbox');
  pop.setAttribute('role', 'dialog');
  pop.setAttribute('aria-label', '未注入历史会话');
  const head = el('div', 'row', '未注入历史会话');
  const close = el('button', '', '×');
  close.setAttribute('aria-label', '关闭');
  close.onclick = () => closePopover(true);
  head.append(close);
  const list = el('div', 'qq-inbox-list');
  list.id = 'qqInboxList';
  list.tabIndex = 0;
  pop.append(head, list);
  openPopover(button, pop);
  const top = button.getBoundingClientRect().top;
  pop.style.top = 'auto';
  pop.style.bottom = (window.innerHeight - top + 8) + 'px';
  pop.style.maxHeight = Math.min(520, top - 20) + 'px';
  qqRenderInbox();
  list.focus({preventScroll:true});
  qqRefreshUninjected();
}

async function qqRefreshUninjected(change) {
  const sid = qqSelected;
  const wid = qqSelectedPeer()?.id;
  if (!wid || !sid || (change && (change.session_id !== sid || change.workspace_id !== wid ||
      !$('#qq').classList.contains('on')))) return;
  const request = ++qqInboxRequest;
  try {
    const r = await api('qq/history?' + new URLSearchParams({
      workspace: wid, session: sid, pending_only: '1',
    }));
    if (request !== qqInboxRequest || sid !== qqSelected || wid !== qqSelectedPeer()?.id) return;
    if (!r.ok) throw new Error(r.error || '未注入消息读取失败');
    qqInbox = r.uninjected || [];
    qqRenderInbox();
    const box = $('#qqChat');
    if (box.dataset.session !== sid) return;
    const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 160;
    // 待触发的消息仅投影到时间线末尾，不能回写给模型或改变历史分页索引。
    box.querySelector('.qq-uninjected-tail')?.remove();
    const tail = el('div', 'qq-uninjected-tail');
    for (const item of qqInbox) {
      if (item.state !== 'steering') qqAppendUserHistory(item.content, qqTime(item.ts), tail);
    }
    if (tail.childElementCount) {
      box.querySelector(':scope > .empty')?.remove();
      box.append(tail);
    } else if (!box.querySelector('.msg, .empty')) {
      box.append(el('div', 'empty', '暂无消息'));
    }
    if (stick) box.scrollTop = box.scrollHeight;
  } catch (e) {
    if (request === qqInboxRequest) qqSetState(e.message, false);
  }
}

function qqUpdateContextMeter() {
  if (typeof statusContextValues !== 'function' ||
      typeof renderContextMeter !== 'function') return;
  const v = statusContextValues('qq');
  renderContextMeter('qqContextMeter', v.used, v.total, v.output,
                     v.contextDefault, v.outputDefault,
                     QQ_USAGE, QQ_SESSION_USAGE);
}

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

function qqFillModels(session) {
  const sel = $('#qqModel');
  const settings = session && (qqModelSaves.get(session.id) || session);
  const selected = settings?.model;
  const allowed = Array.isArray(settings?.allowed_models) ? settings.allowed_models : [];
  const available = allowed.length
    ? qqModels.filter(m => allowed.includes(m.name)) : qqModels.slice();
  const options = available.map(m => new Option(m.label || m.name, m.name));
  if (!selected || !options.some(o => o.value === selected)) {
    const text = selected ? selected + '（不可用）' :
      (options.length ? '选择模型' : '没有可用的 Agent 模型');
    const placeholder = new Option(text, selected || '');
    placeholder.disabled = true;
    options.unshift(placeholder);
  }
  sel.replaceChildren(...options);
  sel.value = selected || '';
  const model = qqModels.find(m => m.name === selected);
  const think = $('#qqThinking');
  const info = model && {...model.thinking, reasoning_efforts:model.reasoning_efforts};
  fillThinkingSelect(think, thinkingAvailable(info) ? info : null);
  const level = settings?.thinking || 'default';
  think.value = [...think.options].some(o => o.value === level) ? level : 'default';
  const button = $('#btnQqModel');
  button.disabled = !session || !available.length || qqModelSaves.has(session.id);
  setModelButtonLabel(button, sel, think);
  const allowedBtn = $('#btnQqAllowedModels');
  if (allowedBtn) {
    allowedBtn.disabled = !session;
    allowedBtn.textContent = allowed.length ? `可选模型 ${allowed.length}/${qqModels.length} ▾` : '可选模型 全部 ▾';
  }
}

function qqFillDefaultThinking(modelName, level) {
  const select = $('#qqDefaultThinking');
  if (!select) return;
  const model = qqModels.find(m => m.name === modelName);
  const info = model && {...model.thinking, reasoning_efforts: model.reasoning_efforts};
  fillThinkingSelect(select, thinkingAvailable(info) ? info : null);
  const values = [...select.options].map(o => o.value);
  select.disabled = !values.length;
  select.value = values.includes(level) ? level : (values.includes('default') ? 'default' : (values[0] || ''));
}

function qqDefaultModelButtonLabel() {
  const button = $('#btnQqDefaultModel');
  const select = $('#qqDefaultModel');
  const think = $('#qqDefaultThinking');
  if (!button || !select) return;
  const label = select.selectedOptions[0]?.textContent.trim() || '选择模型';
  const level = think && think.value && think.value !== 'default'
    ? ' · ' + thinkingLabel(think.value) : '';
  button.textContent = `新会话默认模型：${label}${level} ▾`;
  button.title = `新会话默认模型：${label}${level ? `（${thinkingLabel(think.value)}）` : ''}`;
}

function qqRenderDefaultModel() {
  const select = $('#qqDefaultModel');
  const think = $('#qqDefaultThinking');
  const button = $('#btnQqDefaultModel');
  if (!select) return;
  if (!qqModels.length) {
    select.replaceChildren();
    if (think) think.replaceChildren();
    select.disabled = true;
    if (think) think.disabled = true;
    if (button) {
      button.disabled = true;
      button.textContent = '新会话默认模型：没有可用模型';
    }
    return;
  }
  const previous = (QQ_CFG && QQ_CFG.default_model) || '';
  select.replaceChildren(...qqModels.map(m => new Option(m.label || m.name, m.name)));
  select.value = qqModels.some(m => m.name === previous) ? previous : qqModels[0].name;
  select.disabled = false;
  qqFillDefaultThinking(select.value, (QQ_CFG && QQ_CFG.default_thinking) || 'default');
  if (button) button.disabled = false;
  qqDefaultModelButtonLabel();
}

function qqOpenDefaultModelMenu() {
  const button = $('#btnQqDefaultModel');
  const modelSelect = $('#qqDefaultModel');
  const thinkSelect = $('#qqDefaultThinking');
  if (!button || !modelSelect || !modelSelect.options.length) return;
  showModelChoices(button, modelSelect, thinkSelect,
    model => qqDefaultModelChosen(model),
    level => qqDefaultThinkingChosen(level));
}

async function qqSaveDefaultModel(model, thinking) {
  if (!model) return false;
  closePopover(true);
  try {
    const r = await api('qq/default-model', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model, thinking }),
    });
    if (!r.ok) throw new Error(r.error || '保存新会话默认模型失败');
    QQ_CFG = r.config || { ...(QQ_CFG || {}), default_model: model, default_thinking: thinking };
    qqModels = Array.isArray(r.models) ? r.models : qqModels;
    qqRenderDefaultModel();
    toast('新会话默认模型和思考等级已保存');
    return true;
  } catch (e) {
    qqRenderDefaultModel();
    toast('保存新会话默认设置失败：' + e.message);
    return false;
  }
}

async function qqDefaultModelChosen(model) {
  const think = $('#qqDefaultThinking');
  qqFillDefaultThinking(model, (QQ_CFG && QQ_CFG.default_thinking) || 'default');
  const saved = await qqSaveDefaultModel(model, think?.value || 'default');
  // 与其它模型菜单一致：选完模型后可继续选择该模型的思考等级。
  if (saved && !ACTIVE_POP && $('#qq').classList.contains('on')) qqOpenDefaultModelMenu();
}

function qqDefaultThinkingChosen(level) {
  qqSaveDefaultModel($('#qqDefaultModel').value, level);
}

function qqOpenAllowedModelsMenu() {
  const peer = qqSelectedPeer();
  const session = peer?.sessions.find(s => s.id === qqSelected);
  if (!peer || !session || !qqModels.length) return;
  const selected = new Set(Array.isArray(session.allowed_models)
    ? session.allowed_models : qqModels.map(m => m.name));
  const pop = el('div', 'popmenu model-choices');
  pop.appendChild(el('div', 'pophead', '本会话可选模型'));
  pop.appendChild(el('div', 'popdetail',
    '勾选后本会话只能在这些模型之间切换；全部不勾选表示不限制。'));
  let page = 0;
  let filtered = qqModels.slice();
  const search = document.createElement('input');
  search.type = 'search';
  search.className = 'popsearch';
  search.placeholder = '搜索模型';
  pop.appendChild(search);
  const list = el('div', 'model-list');
  pop.appendChild(list);
  const pager = el('div', 'poprow model-pager');
  pop.appendChild(pager);
  const actions = el('div', 'poprow');
  const allBtn = el('button', '', '全选');
  const noneBtn = el('button', '', '清空');
  const saveBtn = el('button', 'primary', '保存');
  allBtn.type = noneBtn.type = saveBtn.type = 'button';
  actions.append(allBtn, noneBtn, saveBtn);
  pop.appendChild(actions);
  const render = () => {
    list.replaceChildren();
    pager.replaceChildren();
    const pageSize = 12;
    const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
    page = Math.max(0, Math.min(page, pages - 1));
    filtered.slice(page * pageSize, (page + 1) * pageSize).forEach(model => {
      const row = el('label', 'popitem');
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = selected.has(model.name);
      check.onchange = () => {
        if (check.checked) selected.add(model.name);
        else selected.delete(model.name);
      };
      row.append(check, el('span', '', model.label || model.name));
      list.appendChild(row);
    });
    if (pages > 1) {
      const prev = el('button', '', '上一页');
      prev.type = 'button';
      prev.disabled = page <= 0;
      prev.onclick = () => { page -= 1; render(); };
      const info = el('span', '', `${page + 1} / ${pages}`);
      const next = el('button', '', '下一页');
      next.type = 'button';
      next.disabled = page >= pages - 1;
      next.onclick = () => { page += 1; render(); };
      pager.append(prev, info, next);
    }
  };
  search.oninput = () => {
    const q = search.value.trim().toLowerCase();
    filtered = qqModels.filter(m => matchesModelName(m.label || m.name, q));
    page = 0;
    render();
  };
  allBtn.onclick = () => {
    qqModels.forEach(m => selected.add(m.name));
    render();
  };
  noneBtn.onclick = () => {
    selected.clear();
    render();
  };
  saveBtn.onclick = async () => {
    saveBtn.disabled = true;
    try {
      const allSelected = qqModels.every(m => selected.has(m.name));
      const values = allSelected ? [] :
        qqModels.filter(m => selected.has(m.name)).map(m => m.name);
      const r = await api('qq/session/allowed-models', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({workspace_id: peer.id, session_id: qqSelected,
                              models: values}),
      });
      if (!r.ok) throw new Error(r.error || '保存可选模型失败');
      closePopover(true);
      await qqRefreshTree();
      toast(values.length ? '本会话可选模型已保存' : '本会话已取消模型限制');
    } catch (e) {
      toast(e.message);
      saveBtn.disabled = false;
    }
  };
  render();
  openPopover($('#btnQqAllowedModels'), pop);
}

function qqOpenModelMenu() {
  const peer = qqSelectedPeer();
  if (!peer) return;
  const sid = qqSelected;
  const modelSelect = $('#qqModel');
  const thinkSelect = $('#qqThinking');
  showModelChoices($('#btnQqModel'), modelSelect, thinkSelect,
    model => qqSaveModelChoice(peer.id, sid, model),
    thinking => qqSaveModelChoice(peer.id, sid, modelSelect.value, thinking));
}

async function qqSaveModelChoice(wid, sid, model, thinking) {
  closePopover(true);
  if (sid !== qqSelected || qqModelSaves.has(sid)) return;
  qqModelSaves.set(sid, {model, thinking});
  $('#btnQqModel').disabled = true;
  let saved = false;
  try {
    const r = await api('qq/session/model', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({workspace_id:wid, session_id:sid, model, thinking})});
    if (!r.ok) throw new Error(r.error || '会话模型保存失败');
    await qqRefreshTree();
    saved = true;
  } catch (e) {
    toast(e.message);
  } finally {
    qqModelSaves.delete(sid);
    qqRenderTree();
  }
  // 与 Agent 页一致，选完模型可以在同一菜单继续选择该模型支持的档位。
  if (saved && thinking === undefined && sid === qqSelected && !ACTIVE_POP &&
      $('#qq').classList.contains('on')) qqOpenModelMenu();
}

function qqSelectedPeer() {
  return qqPeers.find(peer => peer.sessions.some(s => s.id === qqSelected));
}

function qqRenderTree() {
  const tree = $('#qqTree');
  tree.replaceChildren();
  if (!qqSelectedPeer()) qqSelected = qqPeers[0]?.current || '';
  for (const peer of qqPeers) {
    const group = el('div', 'wsgroup');
    const expanded = !qqCollapsed.has(peer.id);
    const header = el('div', 'wsrow');
    const head = el('button', 't', (expanded ? '▾ ' : '▸ ') + peer.title);
    head.title = peer.path;
    head.setAttribute('aria-expanded', String(expanded));
    head.onclick = () => {
      if (expanded) qqCollapsed.add(peer.id);
      else qqCollapsed.delete(peer.id);
      qqRenderTree();
    };
    const rename = el('button', '', '✎');
    rename.title = '设置聊天显示名';
    rename.setAttribute('aria-label', '设置聊天显示名');
    rename.onclick = async () => {
      const name = await askText({ title: '聊天显示名', value: peer.alias || peer.display_name || '',
        placeholder: '留空使用 QQ 名称', maxlength: 80 });
      if (name === null) return;
      try {
        const r = await api('qq/workspace/name', { method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({workspace_id: peer.id, name}) });
        if (!r.ok) throw new Error(r.error || '保存显示名失败');
        await qqRefreshTree();
      } catch (e) { toast(e.message); }
    };
    const acts = el('span', 'acts');
    const add = el('button', '', '＋');
    add.title = '在此工作区新建会话';
    add.setAttribute('aria-label', '在' + peer.title + '新建会话');
    add.onclick = () => qqSessionCommand(true, peer).catch(e => toast(e.message));
    acts.append(add, rename);
    header.append(head, acts);
    group.append(header);
    if (expanded) {
      const pathLabel = peer.path + (peer.display_name ? '（' + peer.display_name + '）' : '');
      group.append(el('div', 'wspath', pathLabel));
      const sessionsCollapsed = qqSessionCollapsed.has(peer.id);
      const section = el('div', 'session-section');
      section.append(el('span', 'caret', sessionsCollapsed ? '▸ ' : '▾ '),
                     el('span', '', `会话 (${peer.sessions.length})`));
      section.title = sessionsCollapsed ? '展开会话列表' : '收起会话列表';
      section.onclick = () => {
        if (sessionsCollapsed) qqSessionCollapsed.delete(peer.id);
        else qqSessionCollapsed.add(peer.id);
        qqRenderTree();
      };
      group.append(section);
      if (!sessionsCollapsed) for (const session of peer.sessions) {
        const name = session.title + (session.id === peer.current ? '（当前）' : '');
        const row = el('div', 'sessionrow child');
        const select = el('button', 't', name);
        select.title = name;
        row.classList.toggle('on', session.id === qqSelected);
        select.onclick = () => {
          qqSelected = session.id;
          $('#qqChat').replaceChildren();
          qqRenderTree();
          qqLoadHistory().catch(e => qqSetState(e.message, false));
        };
        const actions = el('span', 'acts');
        const edit = el('button', '', '✎');
        edit.title = '重命名会话';
        edit.setAttribute('aria-label', '重命名会话 ' + session.title);
        edit.onclick = () => qqEditSession(peer, session, 'rename').catch(e => toast(e.message));
        actions.append(edit);
        if (session.id !== peer.current) {
          const remove = el('button', '', '×');
          remove.title = '删除会话';
          remove.setAttribute('aria-label', '删除会话 ' + session.title);
          remove.onclick = () => qqEditSession(peer, session, 'delete').catch(e => toast(e.message));
          actions.append(remove);
        }
        row.append(select, actions);
        group.append(row);
      }
    }
    tree.append(group);
  }
  if (!qqPeers.length) tree.append(el('div', 'empty', '收到 QQ 消息后创建工作区'));
  const peer = qqSelectedPeer();
  qqFillModels(peer?.sessions.find(s => s.id === qqSelected));
  $('#btnQqUseSession').disabled = !peer || peer.current === qqSelected;
  $('#qqSessionTitle').textContent = peer
    ? peer.title + ' / ' + peer.sessions.find(s => s.id === qqSelected).title : '选择会话';
  WorkspacePermissions.sync('qq');
}

function qqOnTurn(change) {
  if (!$('#qq').classList.contains('on') || change.session_id !== qqSelected ||
      change.workspace_id !== qqSelectedPeer()?.id) return;
  if (qqHistoryPending) {
    qqHistoryPending.push(change);
    return;
  }
  const live = qqLive;
  if (live && live.id === change.turn_id && change.seq <= live.seq) return;
  if (!live || live.id !== change.turn_id || change.seq !== live.seq + 1 ||
      change.pending_tools || (change.tool && !change.tool.tool_id)) {
    qqLoadHistory().catch(e => qqSetState(e.message, false));
    return;
  }
  const box = $('#qqChat');
  const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 160;
  const out = live.out;
  live.seq = change.seq;
  if (change.context) {
    QQ_CONTEXT_DATA = change.context;
    qqUpdateContextMeter();
  }
  if (change.session_usage) QQ_SESSION_USAGE = change.session_usage;
  if (change.ended) {
    out.pendingBox?.remove();
    flushAgentAnswers(out, true);
    QQ_USAGE = change.usage || null;
    if (QQ_USAGE) attachTurnUsage(out, QQ_USAGE);
    qqShowCodexReasoning(out, change.codex_reasoning);
    out.turn.classList.remove('running');
    out.title.textContent = change.label;
    qqLive = null;
    qqUpdateContextMeter();
    qqRefreshUninjected(change);
  } else if (change.steer) {
    agentDeliverSteer(out, change.steer);
    qqRefreshUninjected(change);
  } else if (change.kind === 'think') {
    const think = agentEnsureThink(out);
    if (change.ts) {
      think.box.dataset.ts = change.ts;
      think.box.querySelector('.agent-step-time').textContent = change.ts;
    }
    const node = agentThinkText(think);
    const follow = think.flow.scrollHeight - think.flow.scrollTop - think.flow.clientHeight < 40;
    node.textContent += change.delta;
    agentUpdateThinkPreview(think);
    if (follow) think.flow.scrollTop = think.flow.scrollHeight;
  } else if (change.kind === 'answer') {
    if (!change.delta) return;
    const answer = agentEnsureAnswer(out, !!change.commentary);
    if (change.ts) answer.body.dataset.time = change.ts;
    if (change.commentary) answer.body.dataset.commentary = '1';
    answer.raw += change.delta;
    answer.body.dataset.raw = answer.raw;
    scheduleStreamMarkdown(answer.body, answer.raw);
  } else if (change.items) {
    agentRenderInjections(out, change.items);
  } else if (change.compaction) {
    renderCompactionProgress(out, change.compaction);
  } else if (change.tool) {
    agentRenderToolStep(out, change.tool);
  }
  if (stick) box.scrollTop = box.scrollHeight;
}

async function qqLoadHistory() {
  const request = ++qqHistoryRequest;
  const peer = qqSelectedPeer();
  const box = $('#qqChat');
  const sid = qqSelected;
  qqHistoryPending = null;
  ++qqInboxRequest;
  if (!peer || box.dataset.session !== sid) {
    if (ACTIVE_POP_ANCHOR === $('#btnQqUninjected')) closePopover();
    qqInbox = [];
    qqRenderInbox();
  }
  if (!peer) return box.replaceChildren();
  // 请求期间的增量可能已经包含在快照里，回放时按轮次和序号去重。
  const pending = [];
  qqHistoryPending = pending;
  let r;
  try {
    r = await api('qq/history?' + new URLSearchParams({
      workspace: peer.id,
      session: sid,
      history_page: '1',
      history_turns: String(QQ_HISTORY_TURNS),
    }));
  } finally {
    if (request === qqHistoryRequest) qqHistoryPending = null;
  }
  if (request !== qqHistoryRequest || sid !== qqSelected) return;
  if (!r.ok) throw new Error(r.error || '会话读取失败');
  const previous = qqLive;
  const sameSession = box.dataset.session === sid;
  const stick = !sameSession || box.scrollHeight - box.scrollTop - box.clientHeight < 160;
  const scroll = box.scrollTop;
  qqLive = null;
  box.dataset.session = sid;
  box.replaceChildren();
  QQ_CONTEXT_DATA = null;
  QQ_USAGE = null;
  QQ_SESSION_USAGE = null;
  const history = Array.isArray(r.history) ? r.history : [];
  const start = r.history_start ?? 0;
  QQ_HISTORY_STATE = {
    id: sid,
    historyStart: start,
    historyTotal: r.history_total ?? history.length,
    historyHasMore: !!r.history_has_more,
    historyOutline: Array.isArray(r.history_outline)
      ? r.history_outline : qqBuildHistoryOutline(history, start),
    historyLoading: false,
    programmaticScroll: false,
  };
  qqRenderHistoryMessages(box, history, start, {
    previous, collectMeta: true, collectLive: true,
  });
  if (!box.querySelector('.msg')) box.append(el('div', 'empty', '暂无消息'));
  qqRefreshHistoryMore(box);
  qqBindHistoryLazy();
  qqUpdateContextMeter();
  qqRefreshUninjected();
  box.scrollTop = stick ? box.scrollHeight : scroll;
  if (typeof positionConversationRail === 'function') positionConversationRail('qq');
  if (typeof renderConversationRail === 'function') renderConversationRail('qq');
  if (typeof updateRailActive === 'function') updateRailActive('qq');
  const last = history.at(-1);
  for (const change of pending) {
    if (change.turn_id === last?.qq_turn_id && change.seq <= last.seq) continue;
    qqOnTurn(change);
    if (qqHistoryPending) break;
  }
}

async function qqRefreshTree(followSession = '') {
  const request = ++qqTreeRequest;
  const nameVersion = qqNameVersion;
  const previous = qqSelected;
  const r = await api('qq/workspaces');
  if (request !== qqTreeRequest) return;
  if (!r.ok) throw new Error(r.error || '工作区读取失败');
  const previousPeer = qqSelectedPeer()?.id;
  qqApplySnapshot(r.workspaces, nameVersion);
  if (followSession && qqSelected === previous) qqSelected = followSession;
  if (!qqSelectedPeer() && previousPeer) {
    qqSelected = qqPeers.find(p => p.id === previousPeer)?.current || '';
  }
  qqRenderTree();
  await qqLoadHistory();
}

async function qqEditSession(peer, session, action) {
  const body = {workspace_id: peer.id, session_id: session.id};
  if (action === 'rename') {
    const title = await askText({title:'重命名会话', value:session.title, maxlength:80});
    if (title === null || title.trim() === session.title) return;
    if (!title.trim()) return toast('会话名称不能为空');
    body.title = title.trim();
  } else {
    if (!(await confirmSessionDelete({workspace:peer.title, name:session.title}))) return;
    body.confirm_workspace = peer.title;
    body.confirm_name = session.title;
  }
  const r = await api('qq/session/' + action, {method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body)});
  await qqRefreshTree();
  if (!r.ok) throw new Error(r.error || '会话更新失败');
}

async function qqSessionCommand(create, peer = qqSelectedPeer()) {
  const nameVersion = qqNameVersion;
  if (!peer) return;
  const index = peer.sessions.findIndex(s => s.id === qqSelected);
  const command = create ? 'new' : String(peer.sessions[index].number || index + 1);
  const r = await api('qq/session', { method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ workspace_id: peer.id, command }) });
  if (!r.ok) return toast(r.error || '会话切换失败');
  ++qqTreeRequest;
  qqApplySnapshot(r.workspaces, nameVersion);
  qqSelected = qqPeers.find(p => p.id === peer.id).current;
  qqCollapsed.delete(peer.id);
  qqRenderTree();
  await qqLoadHistory();
}

function qqConfirmMoveRoot(path) {
  const mask = $('#qqMoveModal');
  if (!mask || !mask.hidden) return Promise.resolve(null);
  $('#qqMoveFrom').textContent = $('#qqRoot').value || '（当前根工作区）';
  $('#qqMoveTo').textContent = path;
  const ok = $('#qqMoveOk');
  const cancel = $('#qqMoveCancel');
  const migrateModes = [...mask.querySelectorAll('input[name="qqMoveMigrate"]')];
  const conflictModes = [...mask.querySelectorAll('input[name="qqMoveMode"]')];
  const keepModes = [...mask.querySelectorAll('input[name="qqMoveKeep"]')];
  const failedModes = [...mask.querySelectorAll('input[name="qqMoveFailed"]')];
  const detail = $('#qqMoveDetail');
  const failedDetail = $('#qqMoveFailedDetail');
  const force = $('#qqMoveForce');
  if (migrateModes.length) migrateModes[0].checked = true;
  if (conflictModes.length) conflictModes[0].checked = true;
  if (keepModes.length) keepModes[0].checked = true;
  if (failedModes.length) failedModes[0].checked = true;
  if (force) force.checked = false;
  const syncMigrateMode = () => {
    const migrating =
      (mask.querySelector('input[name="qqMoveMigrate"]:checked') || {}).value === 'migrate';
    const moving = migrating &&
      (mask.querySelector('input[name="qqMoveKeep"]:checked') || {}).value === 'move';
    if (detail) detail.hidden = !migrating;
    if (failedDetail) failedDetail.hidden = !moving;
    conflictModes.forEach(mode => { mode.disabled = !migrating; });
    keepModes.forEach(mode => { mode.disabled = !migrating; });
    failedModes.forEach(mode => { mode.disabled = !moving; });
  };
  migrateModes.forEach(mode => { mode.onchange = syncMigrateMode; });
  keepModes.forEach(mode => { mode.onchange = syncMigrateMode; });
  syncMigrateMode();
  mask.hidden = false;
  return new Promise(resolve => {
    let done = false;
    const finish = value => {
      if (done) return;
      done = true;
      mask.hidden = true;
      ok.onclick = null;
      cancel.onclick = null;
      mask.onclick = null;
      mask.onkeydown = null;
      resolve(value);
    };
    const selected = () => {
      const migrating =
        (mask.querySelector('input[name="qqMoveMigrate"]:checked') || {}).value === 'migrate';
      const keepValue =
        (mask.querySelector('input[name="qqMoveKeep"]:checked') || {}).value || 'keep';
      const failedValue =
        (mask.querySelector('input[name="qqMoveFailed"]:checked') || {}).value || 'keep';
      return {
        mode: migrating
          ? ((mask.querySelector('input[name="qqMoveMode"]:checked') || {}).value || 'overwrite')
          : 'none',
        force: !!(force && force.checked),
        keep_source: !migrating || keepValue !== 'move',
        keep_failed: !migrating || keepValue === 'keep' || failedValue === 'keep',
      };
    };
    ok.onclick = () => finish(selected());
    cancel.onclick = () => finish(null);
    mask.onclick = e => { if (e.target === mask) finish(null); };
    mask.onkeydown = e => {
      if (e.key === 'Escape') { e.preventDefault(); finish(null); }
      else if (e.key === 'Enter' && !e.isComposing) {
        e.preventDefault();
        finish(document.activeElement === cancel ? null : selected());
      }
    };
    setTimeout(() => ok.focus(), 0);
  });
}

async function qqMoveRoot() {
  $('#btnQqMove').disabled = true;
  try {
    const pick = await api('workspaces/pick', { method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({scope:'qq'}) });
    if (!pick.ok) throw new Error(pick.error || '目录选择失败');
    const path = pick.path;
    if (!path || path === $('#qqRoot').value) return;
    const choice = await qqConfirmMoveRoot(path);
    if (!choice) return;
    const r = await api('qq/root', { method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({path, mode: choice.mode, force: choice.force,
                            keep_source: choice.keep_source,
                            keep_failed: choice.keep_failed}) });
    if (!r.ok) throw new Error(r.error || '移动失败');
    $('#qqRoot').value = r.root;
    await qqRefreshTree();
    const info = r.move || {};
    const failed = Number(info.failed_files) || 0;
    if (choice.mode === 'none') toast('QQ 根工作区路径已切换');
    else if (failed > 0) {
      toast(info.failed_kept
        ? `QQ 根工作区已切换，${failed} 个移动失败的文件保留在旧目录`
        : `QQ 根工作区已切换，已尽量删除 ${failed} 个移动失败的文件`);
    } else if (info.source_left && !choice.keep_source) {
      toast('QQ 根工作区已切换，旧目录部分文件未能删除，已保留');
    } else {
      toast(choice.keep_source ? 'QQ 根工作区已复制并切换' : 'QQ 根工作区已移动');
    }
  } catch (e) {
    toast(e.message);
  } finally {
    $('#btnQqMove').disabled = false;
  }
}

function qqFormConfig() {
  return {
    app_id_env: ($('#qqAppIdEnv') ? $('#qqAppIdEnv').value.trim() : 'QQ_BOT_APP_ID'),
    app_secret_env: ($('#qqAppSecretEnv') ? $('#qqAppSecretEnv').value.trim() : 'QQ_BOT_APP_SECRET'),
  };
}

async function qqLoadConfig() {
  try {
    const r = await api('qq/config');
    if (!r.ok) return;
    QQ_CFG = r.config || {};
    qqModels = (r.models || []).filter(m => m && m.tool_use !== 'none');
    qqRenderDefaultModel();
    $('#qqRoot').value = r.root;
    await qqRefreshTree();
    if ($('#qqAppIdEnv')) $('#qqAppIdEnv').value = QQ_CFG.app_id_env || 'QQ_BOT_APP_ID';
    if ($('#qqAppSecretEnv')) $('#qqAppSecretEnv').value = QQ_CFG.app_secret_env || 'QQ_BOT_APP_SECRET';
    qqRenderStatus(r.status);
    await qqLoadLogs();
  } catch (e) {
    qqSetState('读取配置失败', false);
  }
}

async function qqSaveConfig() {
  const cfg = qqFormConfig();
  try {
    const r = await api('qq/config', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(cfg),
    });
    if (!r.ok) return toast('保存 QQ 配置失败：' + (r.error || '未知错误'));
    QQ_CFG = r.config || cfg;
    qqRenderStatus(r.status);
    toast('QQ 配置已保存');
  } catch (e) {
    toast('保存 QQ 配置失败：' + e.message);
  }
}

async function qqStart() {
  const cfg = qqFormConfig();
  if ($('#btnQqStart')) $('#btnQqStart').disabled = true;
  qqSetState('启动中…', null);
  try {
    const r = await api('qq/start', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: cfg }),
    });
    if (!r.ok) {
      qqSetState('启动失败', false);
      return toast(r.error || 'QQ 服务启动失败');
    }
    qqRenderStatus(r.status);
    toast('QQ 服务已启动');
  } catch (e) {
    qqSetState('启动失败', false);
    toast('QQ 服务启动失败：' + e.message);
  } finally {
    if (!QQ_RUNNING && $('#btnQqStart')) $('#btnQqStart').disabled = false;
  }
}

async function qqStop() {
  try {
    const r = await api('qq/stop', { method: 'POST' });
    if (r.ok) {
      qqRenderStatus(r.status);
      toast('QQ 服务已停止');
    }
  } catch (e) {
    toast('停止 QQ 服务失败：' + e.message);
  }
}

async function qqClear() {
  try {
    await api('qq/logs/clear', { method: 'POST' });
    QQ_LAST_ID = 0;
    if ($('#qqLog')) $('#qqLog').textContent = '';
  } catch (e) {
    toast('清空 QQ 日志失败：' + e.message);
  }
}

async function qqActivate() {
  const previous = qqSelected;
  qqSetPane(QQ_PANE);
  await qqLoadConfig();
  if (previous && previous === qqSelected) WorkspacePermissions.sync('qq', true);
  if (typeof positionConversationRail === 'function') positionConversationRail('qq');
  if (typeof updateRailActive === 'function') updateRailActive('qq');
}

if ($('#btnQqStart')) {
  $('#btnQqUninjected').onclick = qqOpenInbox;
  $('#btnQqModel').onclick = qqOpenModelMenu;
  $('#btnQqAllowedModels').onclick = qqOpenAllowedModelsMenu;
  $('#btnQqUseSession').onclick = () => qqSessionCommand(false).catch(e => toast(e.message));
  $('#btnQqDefaultModel').onclick = qqOpenDefaultModelMenu;
  $('#btnQqMove').onclick = qqMoveRoot;
  $('#btnQqStart').addEventListener('click', qqStart);
  $('#btnQqStop').addEventListener('click', qqStop);
  $('#btnQqSave').addEventListener('click', qqSaveConfig);
  $('#btnQqClear').addEventListener('click', qqClear);
  document.querySelectorAll('.subtabs button[data-qq-pane]').forEach(btn => {
    btn.addEventListener('click', () => qqSetPane(btn.dataset.qqPane));
  });
}
