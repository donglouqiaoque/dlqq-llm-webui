function agentToolCard(name, args, out, status, index, info) {
  const details = el('details', 'agent-step agent-tool-step');
  details.dataset.ts = nowStamp();
  details.open = false;
  const summary = el('summary', 'agent-step-head');
  const label = el('span', 'agent-step-label');
  const statusEl = el('span', 'agent-step-status', status || '');
  summary.appendChild(el('span', 'agent-step-icon', '🔧'));
  summary.appendChild(label);
  const summaryText = el('span', 'agent-tool-summary');
  summary.appendChild(summaryText);
  summary.appendChild(statusEl);
  summary.appendChild(el('span', 'agent-step-time', details.dataset.ts));
  const argsBox = el('details', 'agent-tool-args-wrap');
  argsBox.appendChild(el('summary', '', '调用参数'));
  const pre = el('pre', 'agent-tool-args');
  argsBox.appendChild(pre);
  const result = el('div', 'agent-tool-result');
  details.appendChild(summary);
  details.appendChild(argsBox);
  details.appendChild(result);
  out.flow.appendChild(details);
  const card = { details, summary, label, summaryText, statusEl, pre, result, index };
  agentSetToolArgs(card, name, args, info);
  return card;
}

function agentSetToolArgs(card, name, args, info = {}) {
  card.name = card.details.dataset.tool = name || '';
  card.args = card.details._args = args || {};
  card.details._toolInfo = info.dlqq_tool ?
    { dlqq_tool: info.dlqq_tool, tool_label: info.tool_label } : {};
  const hint = agentToolArgHint(card.name, card.args);
  card.label.textContent = '调用工具 · ' + agentToolLabel(card.name, info) + (hint ? ' · ' + hint : '');
  card.label.title = [card.name, hint].filter(Boolean).join('\n');
  card.pre.textContent = JSON.stringify(card.args, null, 2);
}

function agentToolStatus(card, status) {
  card.statusEl.textContent = status || '';
  card.statusEl.className = 'agent-step-status' +
    (status === '完成' ? ' ok' : status === '失败' ? ' err' : '');
  if (card.details) card.details.dataset.status = status || '';
}

function agentFinishToolCard(card, data, status) {
  const failed = !!(data.is_error ?? data.isError);
  card.done = true;
  card.details.dataset.isError = failed ? '1' : '0';
  card.details.classList.toggle('err', failed);
  agentToolStatus(card, status || (failed ? '失败' : '完成'));
  renderAgentToolResult(card, data);
  const obj = card.details._toolResult.dlqq_result;
  if (obj) card.summaryText.textContent = DlqqResults.summary(obj);
}

// 对话和 Agent 使用相同的 SSE 事件。参数分片与结果按调用下标配对，完成后可复用下标。
function agentToolEvent(out, cards, event, data) {
  const pending = event === 'tool_pending';
  const status = pending ? '准备中…' : '执行中…';
  let card = agentFindToolCard(cards, data);
  if (!card) {
    card = agentToolCard(data.name, data.arguments, out, status, data.index, data);
    cards.push(card);
  } else {
    if (card.index == null) card.index = data.index;
    const info = card.details._toolInfo;
    if (event === 'tool' || (data.name && data.name !== card.name) || (data.dlqq_tool && !info.dlqq_tool)) {
      agentSetToolArgs(card, data.name || card.name, data.arguments ?? card.args,
        data.dlqq_tool ? data : info);
    }
  }
  if (event === 'tool_result') agentFinishToolCard(card, data);
  else agentToolStatus(card, status);
}

// 上下文注入行：顶部显示本轮 Agent 请求注入的系统提示词、工具、AGENTS.md、工作区、时间等。
function agentInjectCard(item) {
  const compaction = item.kind === 'compaction';
  const kindClass = item.kind === 'system_prompt' ? ' agent-system-prompt-step'
    : item.kind === 'tool_definitions' ? ' agent-tool-definitions-step'
      : item.kind === 'tools' ? ' agent-tool-change-step' : '';
  const details = el('details', 'agent-step agent-inject-step' +
    (compaction ? ' agent-compaction-step' : '') + kindClass);
  if (item.status === 'ok' || item.ok === true) details.classList.add('ok');
  if (item.status === 'error' || item.ok === false ||
      item.is_error === true) details.classList.add('err');
  // DSH 的 compaction marker 默认折叠；摘要正文展开后按 Markdown 显示。
  details.open = false;
  if (item.id) details.dataset.compactionId = String(item.id);
  const compactionRunning = compaction && item.status === 'running';
  const compactionFailed = compaction && item.status === 'error';
  const ts = item.ts || nowStamp();
  item.ts = ts;
  details.dataset.ts = ts;
  details._injectItem = item;
  const filter = el('summary', 'agent-step-head');
  let mark = '📥';
  let label = '上下文注入 · ' + (item.label || item.kind || '上下文');
  if (compaction) {
    const mode = item.mode || 'summary';
    mark = compactionRunning ? '⏳' : (compactionFailed ? '⚠️' :
      (mode === 'prune' ? '✂️' : '🗜️'));
    label = compactionRunning ? '上下文压缩'
      : compactionFailed ? '上下文压缩失败'
        : mode === 'prune' ? '工具结果裁剪'
          : mode === 'trim' ? '历史裁剪'
            : '上下文压缩';
  } else if (item.kind === 'system_prompt') {
    mark = '📄';
    label = '上下文注入 · 系统提示词';
  } else if (item.kind === 'tool_definitions') {
    mark = '🧰';
    label = '上下文注入 · 工具定义';
  } else if (item.kind === 'tools') {
    mark = '🧰';
    label = '上下文注入 · 工具变更';
  } else if (item.kind === 'web_search') {
    mark = item.status === 'error' ? '⚠️' : '🌐';
  } else if (item.kind === 'model_switch') {
    mark = '🔁';
    label = '上下文注入 · 模型切换';
  }
  filter.appendChild(el('span', 'agent-step-icon', mark));
  filter.appendChild(el('span', 'agent-step-label', label));
  if (compaction) {
    const mode = item.mode || 'summary';
    const counts = compactionRunning ? (item.tag || '压缩中…')
      : compactionFailed ? (item.tag || '失败')
        : mode === 'summary'
          ? (item.items
              ? `已压缩 ${item.items} 项` + (item.tokens ? ` · 约 ${usageTokenLabel(item.tokens)}` : '')
              : '模型上下文 checkpoint')
          : (mode === 'prune'
              ? (item.pruned_items ? `已裁剪 ${item.pruned_items} 项` : '仅裁剪工具结果')
              : '未生成摘要');
    filter.appendChild(el('span', 'agent-inject-tag', counts));
    if (Number.isFinite(item.before) && Number.isFinite(item.after)) {
      filter.appendChild(el('span', 'agent-inject-size',
        usageTokenLabel(item.before) + ' → ' + usageTokenLabel(item.after) + ' tokens'));
    }
  } else {
    filter.appendChild(el('span', 'agent-inject-tag',
      item.tag || (item.added === false ? '历史前缀' : '本次注入')));
  }
  const content = String(item.content || '');
  if (!compaction) {
    filter.appendChild(el('span', 'agent-inject-size',
      content ? `${content.length} 字符` : '无内容'));
  }
  filter.appendChild(el('span', 'agent-step-time', ts));
  details.appendChild(filter);
  if (item.note) details.appendChild(el('div', 'agent-inject-note', item.note));
  if (compaction) {
    const body = el('div', 'agent-inject-body agent-compaction-body body');
    if (content && typeof renderMarkdown === 'function') {
      renderMarkdown(body, content);
    } else {
      body.textContent = content || '（无内容）';
    }
    details.appendChild(body);
  } else {
    details.appendChild(el('pre', 'agent-inject-body', content || '（无内容）'));
  }
  return details;
}

function agentUpsertInjectCard(out, item) {
  if (!out || !out.flow || !item || typeof item !== 'object') return null;
  const id = item.id ? String(item.id) : '';
  if (id) {
    const existing = [...out.flow.querySelectorAll('.agent-inject-step')]
      .find(node => node.dataset.compactionId === id);
    if (existing) {
      const fresh = agentInjectCard(item);
      existing.replaceWith(fresh);
      return fresh;
    }
  }
  const card = agentInjectCard(item);
  out.flow.appendChild(card);
  return card;
}

function renderCompactionProgress(out, data) {
  if (!data.id) return;
  const id = String(data.id);
  if (data.status === 'none') {
    out.flow.querySelectorAll('.agent-inject-step').forEach(node => {
      if (node.dataset.compactionId === id) node.remove();
    });
    return;
  }
  const failed = data.status === 'error';
  agentUpsertInjectCard(out, {
    kind: 'compaction', id, status: data.status || 'running',
    mode: data.mode || 'summary', label: '上下文压缩',
    content: failed ? '上下文压缩失败' : '正在压缩上下文…',
    tag: failed ? '失败' : '压缩中',
  });
}

function agentRenderInjections(out, items) {
  if (!out || !out.flow) return;
  if (!Array.isArray(items) || !items.length) return;
  items.forEach(item => {
    if (item && typeof item === 'object') agentUpsertInjectCard(out, item);
  });
}

function agentRequestId() {
  if (window.crypto && typeof window.crypto.randomUUID === 'function') {
    return window.crypto.randomUUID();
  }
  return 'steer-' + Date.now().toString(36) + '-' +
    Math.random().toString(36).slice(2, 10);
}

function agentPendingHost(out) {
  if (!out) return null;
  if (!out.pendingBox) {
    out.pendingBox = el('div', 'agent-pending-steers');
    // pending 插话放在当前回答 flow 之后，不进入 answer flow，避免
    // agentEnsureAnswer() 把插话当成 segment 边界。
    if (out.turn) out.turn.appendChild(out.pendingBox);
    else out.flow.appendChild(out.pendingBox);
  }
  return out.pendingBox;
}

function agentSteerStep(out, content, ts, pending, requestId) {
  if (!out || !out.flow) return null;
  const wrap = el('div', 'agent-step agent-steer-step' + (pending ? ' pending' : ''));
  const stamp = ts || nowStamp();
  wrap.dataset.ts = stamp;
  if (requestId) wrap.dataset.requestId = requestId;
  wrap._content = content;
  wrap._out = out;
  const avatar = el('div', 'avatar', out.qq ? 'QQ' : '用户');
  const main = el('div', 'agent-steer-main');
  const head = el('div', 'agent-steer-head');
  const status = el('span', 'agent-steer-status',
    pending ? '插话注入中' : '插话已注入');
  head.appendChild(status);
  main.appendChild(head);
  const body = el('div', 'agent-steer-body body');
  const parts = contentParts(content);
  body.dataset.raw = parts.text || '';
  if (parts.text) {
    const text = el('div', '');
    if (typeof renderMarkdown === 'function') {
      renderMarkdown(text, parts.text);
    } else {
      text.textContent = parts.text;
    }
    body.appendChild(text);
  }
  const imageBox = appendMessageImages(el('div'), parts.images);
  main.appendChild(body);
  const time = el('div', 'agent-steer-time', stamp);
  main.appendChild(time);
  const bar = messageActionBar(body, { attach: main, collapsed: true });
  main.appendChild(time);
  if (imageBox) main.insertBefore(imageBox, time);
  body.classList.add('has-answer-toggle');
  bindAnswerToggle(body, bar);
  wrap.append(main, avatar);
  const host = pending ? agentPendingHost(out) : out.flow;
  host.appendChild(wrap);
  return wrap;
}

function agentMarkSteerDelivered(wrap, ts, requestId) {
  if (!wrap) return;
  wrap.classList.remove('pending');
  if (requestId) wrap.dataset.requestId = requestId;
  if (ts) {
    wrap.dataset.ts = ts;
    const time = wrap.querySelector('.agent-steer-time');
    if (time) time.textContent = ts;
  }
  const status = wrap.querySelector('.agent-steer-status');
  if (status) status.textContent = '插话已注入';
  // claim 后把插话移入真实 transcript 末尾，后续 token 才会从插话下面开始。
  const out = wrap._out;
  if (out && out.flow && wrap.parentNode !== out.flow) {
    out.flow.appendChild(wrap);
  }
}

function agentFindPendingSteer(out, data) {
  if (!out || !out.flow) return null;
  const host = out.turn || out.flow;
  const bubbles = [...host.querySelectorAll('.agent-steer-step.pending')];
  const id = String(data.id || '');
  if (id) {
    return bubbles.find(wrap => wrap.dataset.requestId === id) || null;
  }
  const ts = String(data.ts || '');
  const content = data.content;
  return bubbles.find(wrap => (ts && wrap.dataset.ts === ts) ||
    (contentParts(wrap._content).text === contentParts(content).text)) || null;
}

function agentDeliverSteer(out, data) {
  flushAgentAnswers(out);
  const pending = agentFindPendingSteer(out, data);
  if (pending) {
    agentMarkSteerDelivered(pending, data.ts || '', data.id || '');
  } else {
    agentSteerStep(out, data.content || '', data.ts || '', false, data.id || '');
  }
}

// 把实时时间线序列化到 assistant 历史项里，只供 UI 重开时重建，不参与模型上下文。
function agentCollectSteps(out) {
  const steps = [];
  if (!out || !out.flow) return steps;
  Array.from(out.flow.children).forEach(node => {
    if (!node || !node.classList) return;
    if (node.classList.contains('agent-inject-step') && node._injectItem) {
      steps.push({
        type: 'inject', item: node._injectItem,
        ts: node.dataset.ts || node._injectItem.ts || '',
      });
    } else if (node.classList.contains('agent-think')) {
      const text = Array.from(node.querySelectorAll('.think-text'))
        .map(item => item.textContent || '').join('\n\n');
      if (text) steps.push({ type: 'think', text, ts: node.dataset.ts || '' });
    } else if (node.classList.contains('agent-tool-step')) {
      steps.push({
        type: 'tool', name: node.dataset.tool || '',
        args: node._args || {},
        ...node._toolInfo, ...node._toolResult,
        isError: node.dataset.isError === '1',
        status: node.dataset.status ||
          (node.classList.contains('err') ? '失败' : '完成'),
        ts: node.dataset.ts || '',
      });
    } else if (node.classList.contains('agent-answer')) {
      const raw = node.dataset.raw || '';
      if (raw) steps.push({ type: 'answer', raw, ts: node.dataset.time || '' });
    } else if (node.classList.contains('agent-steer-step')) {
      // pending 插话还没进入模型上下文；等 SSE steer 确认后再写入可恢复步骤。
      if (!node.classList.contains('pending')) {
        steps.push({ type: 'user', content: node._content || '', ts: node.dataset.ts || '' });
      }
    }
  });
  return steps;
}

function agentAppendSavedAnswer(out, raw, ts, forceNew) {
  let a = null;
  if (forceNew) {
    const body = el('div', 'agent-step agent-answer body');
    body.dataset.raw = '';
    body.dataset.time = ts || '';
    out.flow.appendChild(body);
    a = { body, raw: '' };
    out.answers.push(a);
  } else {
    a = agentEnsureAnswer(out);
  }
  a.raw = raw || '';
  a.body.dataset.raw = a.raw;
  a.body.dataset.time = ts || '';
  if (typeof renderMarkdown === 'function') renderMarkdown(a.body, a.raw);
  else a.body.textContent = a.raw;
  attachAnswerActions(a.body);
}

function agentRenderToolStep(out, step) {
  // 一轮内的快照和增量共用同一张卡。旧历史没有 ID，仍逐条按原顺序回放。
  const id = step.tool_id;
  const cards = id ? (out.toolCards ??= new Map()) : null;
  const name = step.name || '工具';
  const status = step.status || (step.isError ? '失败' : '完成');
  let card = cards?.get(id);
  if (!card) {
    card = agentToolCard(name, step.args, out, status, 0, step);
    cards?.set(id, card);
    card.details.dataset.ts = step.ts || card.details.dataset.ts;
    card.summary.querySelector('.agent-step-time').textContent = step.ts || '';
  } else {
    if (card.done) return;
    agentSetToolArgs(card, name, step.args, step);
  }
  if (step.dlqq_result || step.text != null || !['准备中…', '调用中', '执行中…'].includes(status)) {
    agentFinishToolCard(card, step, status);
  } else agentToolStatus(card, status);
}

function agentRenderSavedSteps(out, steps) {
  steps.forEach(step => {
    if (!step || typeof step !== 'object') return;
    if (step.type === 'inject') {
      const item = Object.assign({}, step.item || {});
      if (step.ts) item.ts = step.ts;
      out.flow.appendChild(agentInjectCard(item));
    } else if (step.type === 'think') {
      const ts = step.ts || nowStamp();
      const details = el('details', 'agent-step agent-think');
      details.open = false;
      details.dataset.ts = ts;
      const summary = el('summary', 'agent-step-head');
      summary.appendChild(el('span', 'agent-step-icon', '🧠'));
      summary.appendChild(el('span', 'agent-step-label', '思考'));
      summary.appendChild(el('span', 'agent-step-time', ts));
      details.appendChild(summary);
      const flow = el('div', 'think-flow');
      flow.appendChild(el('div', 'think-text', step.text || ''));
      details.appendChild(flow);
      details._think = { box: details, flow };
      out.flow.appendChild(details);
      agentUpdateThinkPreview(details._think);
    } else if (step.type === 'tool') {
      agentRenderToolStep(out, step);
    } else if (step.type === 'image') {
      const wrap = el('div', 'agent-step agent-image-step');
      const image = el('img');
      image.src = step.url || '';
      image.alt = '导入图片';
      image.title = '点击查看大图';
      image.loading = 'lazy';
      wrap.appendChild(image);
      out.flow.appendChild(wrap);
    } else if (step.type === 'user') {
      agentSteerStep(out, step.content || '', step.ts || '', false, step.id || '');
    } else if (step.type === 'answer') {
      if (!step.raw) return;
      agentAppendSavedAnswer(out, step.raw, step.ts, true);
      if (step.commentary) out.answers.at(-1).body.dataset.commentary = '1';
    }
  });
}

function agentRenderSavedTurn(m, index, container) {
  const out = agentMsg('assistant', '', m.ts, index, container);
  agentRenderSavedSteps(out, m.steps || []);
  if (!out.answers.length && m.content) {
    agentAppendSavedAnswer(out, m.content, m.ts);
  }
  if (m.usage && out.answers.length) {
    attachAnswerStats(out.answers[out.answers.length - 1], m.usage);
  }
  finalizeAnswerActions(out);
  const duration = m.duration ? ` · 用时 ${m.duration}` : '';
  if (m.running && m.qq_turn_id) out.turn.classList.add('running');
  else if (m.label) out.title.textContent = m.label;
  else if (m.failed === 'stopped') out.title.textContent = `已停止${duration}`;
  else if (m.failed) out.title.textContent = `失败${duration}`;
  else out.title.textContent = `已完成${duration}`;
  return out;
}

function agentFindToolCard(cards, data) {
  if (data.index !== undefined && data.index !== null) {
    return cards.find(c => c.index === data.index && !c.done) ||
      cards.find(c => c.index == null && c.name === data.name && !c.done);
  }
  return [...cards].reverse().find(c => c.name === data.name && !c.done);
}

function agentAtBottom() {
  const box = $('#agentBox');
  return box.scrollHeight - box.scrollTop - box.clientHeight < 80;
}

function agentScrollIf(stick) {
  if (!stick) return;
  const box = $('#agentBox');
  box.scrollTop = box.scrollHeight;
}
