/* QQ 页共享状态、消息历史、引用和未注入消息。 */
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
