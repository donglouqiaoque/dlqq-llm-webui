/* ---------------- 流式 Markdown：约 100ms 节流渲染，done 后再完整渲染 KaTeX ---------------- */
const STREAM_MD_TIMERS = new WeakMap();
const STREAM_MD_RAWS = new WeakMap();

function keepStreamBottom(target) {
  const box = target && target.closest ? target.closest('.msgs') : null;
  if (!box) return;
  if (box.scrollHeight - box.scrollTop - box.clientHeight < 160) {
    box.scrollTop = box.scrollHeight;
  }
}

function scheduleStreamMarkdown(target, raw) {
  if (!target) return;
  STREAM_MD_RAWS.set(target, raw);
  if (typeof renderMarkdown !== 'function') {
    target.textContent = raw;
    return;
  }
  if (STREAM_MD_TIMERS.has(target)) return;
  const timer = setTimeout(() => {
    STREAM_MD_TIMERS.delete(target);
    const latest = STREAM_MD_RAWS.get(target) || '';
    renderMarkdown(target, latest, { streaming: true });
    keepStreamBottom(target);
  }, 100);
  STREAM_MD_TIMERS.set(target, timer);
}

function flushStreamMarkdown(target, raw) {
  if (!target) return;
  target.dataset.raw = raw || '';
  const timer = STREAM_MD_TIMERS.get(target);
  if (timer) {
    clearTimeout(timer);
    STREAM_MD_TIMERS.delete(target);
  }
  STREAM_MD_RAWS.delete(target);
  if (typeof renderMarkdown === 'function') renderMarkdown(target, raw || '');
  else target.textContent = raw || '';
}

function flushAgentAnswers(out, final = false) {
  if (!out) return;
  out.answers.forEach(seg => {
    seg.body.dataset.raw = seg.raw;
    flushStreamMarkdown(seg.body, seg.raw);
    attachAnswerActions(seg.body, { collapsed: true });
  });
  if (final) finalizeAnswerActions(out);
}

function copyMessageText(text) {
  const raw = String(text == null ? '' : text);
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(raw).then(() => toast('已复制原文')).catch(() => {});
    return;
  }
  const area = document.createElement('textarea');
  area.value = raw;
  area.style.position = 'fixed';
  area.style.left = '-9999px';
  document.body.appendChild(area);
  area.select();
  try { document.execCommand('copy'); toast('已复制原文'); }
  catch (e) { toast('复制失败'); }
  area.remove();
}

function syncAnswerHeadToggle(bar) {
  if (!bar || !bar._headToggle) return;
  bar._headToggle.classList.toggle('on', bar.classList.contains('expanded'));
}

function bindAnswerToggle(body, bar) {
  if (!body || !bar || body._answerToggleHandler) return;
  body._answerToggleHandler = ev => {
    if (ev.target.closest('a, button, input, textarea, select, summary, pre, code, img, .msgimages')) return;
    const open = !bar.classList.contains('expanded');
    bar.classList.toggle('expanded', open);
    body.classList.toggle('answer-actions-open', open);
    syncAnswerHeadToggle(bar);
    ev.preventDefault();
    ev.stopPropagation();
  };
  body.addEventListener('click', body._answerToggleHandler);
}

function unbindAnswerToggle(body) {
  if (!body || !body._answerToggleHandler) return;
  body.removeEventListener('click', body._answerToggleHandler);
  body._answerToggleHandler = null;
}

function messageActionBar(body, opts = {}) {
  const bar = el('div', 'msg-actions');
  bar._body = body;
  const group = el('div', 'msg-action-group');
  const rawBtn = el('button', 'msg-action', '显示原文');
  const mdBtn = el('button', 'msg-action on', '显示 Markdown');
  const copyBtn = el('button', 'msg-action', '复制原文');
  rawBtn.type = mdBtn.type = copyBtn.type = 'button';
  const raw = () => String(body.dataset.raw || '');
  const images = body.querySelector('.msgimages');
  let mode = 'md';
  const apply = next => {
    mode = next;
    if (mode === 'raw') {
      body.classList.remove('md-body');
      body.classList.add('raw-text');
      body.textContent = raw();
    } else if (typeof renderMarkdown === 'function') {
      body.classList.remove('raw-text');
      renderMarkdown(body, raw());
    } else {
      body.classList.remove('raw-text');
      body.textContent = raw();
    }
    if (images) body.appendChild(images);
    rawBtn.classList.toggle('on', mode === 'raw');
    mdBtn.classList.toggle('on', mode === 'md');
  };
  rawBtn.onclick = () => apply('raw');
  mdBtn.onclick = () => apply('md');
  copyBtn.onclick = () => copyMessageText(raw());
  group.append(rawBtn, mdBtn, copyBtn);
  bar.appendChild(group);
  if (opts.collapsed) {
    bar.classList.add('collapsed');
    body.classList.add('has-answer-toggle');
    bindAnswerToggle(body, bar);
  }
  const attach = opts.attach || body;
  attach.appendChild(bar);
  return bar;
}

function expandAnswerActions(bar) {
  if (!bar) return;
  bar.classList.remove('collapsed', 'expanded');
  if (bar._body) {
    bar._body.classList.remove('has-answer-toggle', 'answer-actions-open');
    unbindAnswerToggle(bar._body);
  }
}

function collapseAnswerActions(bar) {
  if (!bar) return;
  bar.classList.remove('expanded');
  bar.classList.add('collapsed');
  if (bar._body && !bar._headToggle) {
    bar._body.classList.add('has-answer-toggle');
    bar._body.classList.remove('answer-actions-open');
    bindAnswerToggle(bar._body, bar);
  }
}

function addUserMessageActions(bubble, body) {
  if (!bubble || !body || body._actions) return;
  const wrap = bubble.parentNode;
  if (!wrap) return;
  const meta = bubble.querySelector(':scope > .meta');
  const images = body.querySelector('.msgimages');
  if (images) images.remove();
  if (meta) meta.remove();
  let column = bubble._userColumn;
  if (!column) {
    column = el('div', 'user-msgcol');
    wrap.insertBefore(column, bubble);
    column.appendChild(bubble);
    bubble._userColumn = column;
  }
  // 正文留在 bubble；操作栏、缩略图、时间都放到 bubble 外的时间线列里。
  body._actions = messageActionBar(body, { attach: column, collapsed: true });
  if (meta) column.appendChild(meta);
  if (images) column.insertBefore(images, meta || null);
  body.classList.add('has-answer-toggle');
  bindAnswerToggle(body, body._actions);
}

function ensureAnswerTime(body) {
  if (!body) return;
  let node = body._time;
  if (!node) {
    node = el('div', 'answer-time');
    body._time = node;
  }
  node.textContent = body.dataset.time || '';
  if (!node.parentNode) {
    const bar = body._actions;
    if (bar && bar.parentNode) bar.parentNode.insertBefore(node, bar.nextSibling);
    else if (body.parentNode) body.parentNode.insertBefore(node, body.nextSibling);
  }
}

function attachAnswerActions(body, opts = {}) {
  if (!body) return;
  const collapsed = opts.collapsed !== false;
  if (body.dataset.actionsAttached === '1') {
    const bar = body._actions;
    if (bar) {
      if (collapsed) collapseAnswerActions(bar);
      else expandAnswerActions(bar);
    }
    ensureAnswerTime(body);
    return;
  }
  const parent = body.parentNode;
  if (!parent) return;
  body.dataset.actionsAttached = '1';
  const bar = messageActionBar(body, { collapsed });
  body._actions = bar;
  parent.insertBefore(bar, body.nextSibling);
  ensureAnswerTime(body);
}

function finalizeAnswerActions(out) {
  if (!out || !out.answers || !out.answers.length) return;
  out.answers.forEach(seg => attachAnswerActions(seg.body, { collapsed: true }));
}

function answerStatsText(usage, sessionUsage) {
  const hit = typeof cacheHitPercent === 'function' ? cacheHitPercent(usage) : null;
  const input = typeof usageInputTokens === 'function' ? usageInputTokens(usage) : null;
  const output = usage && typeof usage.completion_tokens === 'number'
    ? usage.completion_tokens : null;
  const token = (v) => typeof usageTokenLabel === 'function'
    ? usageTokenLabel(v) : (v == null ? '—' : String(v));
  const hitText = hit == null ? '—'
    : (hit >= 100 ? '100%' : hit.toFixed(1) + '%');
  return `本轮缓存命中 ${hitText} · 输入 ${token(input)} / 输出 ${token(output)}`;
}

function attachAnswerStats(answer, usage) {
  if (!answer || !answer.body) return;
  const body = answer.body;
  const text = answerStatsText(usage);
  // 有回合标题时，把本轮统计放到“已完成”后面，不再压在回答底部。
  const turn = body.closest('.agent-turn');
  const head = turn && turn.querySelector('.agent-turn-head');
  const title = head && head.querySelector('.agent-turn-title');
  if (head && title) {
    let node = head._answerStats;
    if (!node) {
      node = el('span', 'agent-turn-stats');
      head._answerStats = node;
      title.after(node);
    }
    node.textContent = text;
    node.title = '本轮缓存命中率和输入/输出 Token；统计来自模型返回的 usage。';
    node.onclick = ev => ev.stopPropagation();
    return;
  }
  const parent = body.parentNode;
  if (!parent) return;
  let node = body._stats;
  if (!node) {
    node = el('div', 'answer-stats');
    body._stats = node;
    attachAnswerActions(body, {
      collapsed: !body._actions || body._actions.classList.contains('collapsed'),
    });
    if (body._actions && body._actions.parentNode === parent) {
      parent.insertBefore(node, body._actions.nextSibling);
    } else {
      parent.insertBefore(node, body.nextSibling);
    }
  }
  node.textContent = text;
  node.title = '本轮缓存命中率和输入/输出 Token；统计来自模型返回的 usage。';
}

function attachTurnUsage(out, usage) {
  if (!out || !out.answers || !out.answers.length) return;
  attachAnswerStats(out.answers[out.answers.length - 1], usage || null);
}
