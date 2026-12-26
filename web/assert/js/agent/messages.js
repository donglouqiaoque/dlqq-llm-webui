function agentMsg(role, text, ts, historyIndex, container, avatar) {
  const parts = contentParts(text);
  text = parts.text;
  const state = container ? null : AGENT_STATES.get(CURRENT_AGENT_SESSION);
  const host = container || $('#agentBox');
  const box = state ? agentStateRoot(state) : host;
  if (state && CURRENT_AGENT_SESSION === state.id) {
    if (box.parentNode !== host) host.replaceChildren(box);
  }
  const empty = box.querySelector('.empty');
  if (empty) empty.remove();
  const wrap = el('div', 'msg ' + (role === 'user' ? 'user' : 'bot agent-msg'));
  if (historyIndex !== undefined && historyIndex !== null) {
    wrap.dataset.historyIndex = String(historyIndex);
  }
  wrap.appendChild(el('div', 'avatar', avatar ||
    (role === 'user' ? (container ? 'QQ' : '用户') : 'AI')));
  let body = null;
  let bubble = null;
  let turn = null;
  let title = null;
  let status = null;
  let meta = null;
  let flow = null;
  if (role === 'user') {
    bubble = el('div', 'bubble');
    body = el('div', 'body');
    if (typeof renderMarkdown === 'function') {
      renderMarkdown(body, text || '');
    } else {
      body.textContent = text || '';
    }
    body.dataset.raw = text || '';
    appendMessageImages(body, parts.images);
    bubble.appendChild(body);
    const umeta = el('div', 'meta');
    umeta.appendChild(el('span', '', ts || (container ? '' : nowStamp())));
    bubble.appendChild(umeta);
    wrap.appendChild(bubble);
    addUserMessageActions(bubble, body);
  } else {
    turn = el('div', 'agent-turn collapsed');
    const head = el('button', 'agent-turn-head');
    head.type = 'button';
    head.title = '折叠/展开思考和工具调用';
    head.setAttribute('aria-expanded', 'false');
    head.appendChild(el('span', 'agent-turn-caret'));
    title = el('span', 'agent-turn-title', '运行中…');
    status = el('span', 'agent-turn-status');
    meta = el('span', 'agent-turn-meta');
    head.appendChild(title);
    head.appendChild(status);
    head.appendChild(meta);
    head.onclick = () => {
      turn.classList.toggle('collapsed');
      head.setAttribute('aria-expanded',
        turn.classList.contains('collapsed') ? 'false' : 'true');
    };
    turn.appendChild(head);
    flow = el('div', 'agent-flow');
    turn.appendChild(flow);
    wrap.appendChild(turn);
  }
  box.appendChild(wrap);
  host.scrollTop = host.scrollHeight;
  return { body, bubble, turn, title, status, meta, flow, answers: [],
           startedAt: Date.now(), qq: !!container };
}

function agentEnsureThink(out) {
  let last = out.flow.lastElementChild;
  if (!last || !last.classList.contains('agent-think')) {
    const details = el('details', 'agent-step agent-think');
    details.open = false;
    const ts = nowStamp();
    details.dataset.ts = ts;
    const summary = el('summary', 'agent-step-head');
    summary.appendChild(el('span', 'agent-step-icon', '🧠'));
    summary.appendChild(el('span', 'agent-step-label', '思考'));
    summary.appendChild(el('span', 'agent-step-time', ts));
    details.appendChild(summary);
    const flow = el('div', 'think-flow');
    details.appendChild(flow);
    details._think = { box: details, flow };
    out.flow.appendChild(details);
    last = details;
  }
  return last._think;
}

function agentEnsureAnswer(out, separate = false) {
  let last = out.flow.lastElementChild;
  while (last && (last.classList.contains('msg-actions') ||
                  last.classList.contains('answer-stats') ||
                  last.classList.contains('answer-time'))) {
    last = last.previousElementSibling;
  }
  if (separate || !last || !last.classList.contains('agent-answer') || last.dataset.commentary) {
    last = el('div', 'agent-step agent-answer body');
    last.dataset.raw = '';
    last.dataset.time = nowStamp();
    out.flow.appendChild(last);
    out.answers.push({ body: last, raw: '' });
  }
  return out.answers[out.answers.length - 1];
}

function agentThinkText(think) {
  let last = think.flow.lastElementChild;
  if (!last || !last.classList.contains('think-text')) {
    last = el('div', 'think-text');
    think.flow.appendChild(last);
  }
  return last;
}

// 折叠状态只显示思考内容的最后一行；展开后交给完整 think-flow。
function agentThinkPreviewText(think) {
  if (!think || !think.flow) return '';
  // 先保留原始换行，按行取最后一条非空内容。不能先把换行折叠成空格，
  // 也不能按句号/问号切分，否则预览会显示半句话并随标点跳变。
  const text = Array.from(think.flow.querySelectorAll('.think-text'))
    .map(node => node.textContent || '').join('\n');
  const lines = text.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  let last = lines.length ? lines[lines.length - 1] : text.trim();
  if (!last) return '';
  // 长行保留开头并在末尾省略，和输入框/代码预览的阅读方向一致。
  return last.length > 110 ? last.slice(0, 110) + '…' : last;
}

function agentUpdateThinkPreview(think) {
  if (!think || !think.box) return;
  const summary = think.box.querySelector('summary');
  if (!summary) return;
  let preview = summary.querySelector('.agent-think-preview');
  if (!preview) {
    preview = el('span', 'agent-think-preview');
    const time = summary.querySelector('.agent-step-time');
    summary.insertBefore(preview, time || null);
    think.box._preview = preview;
  }
  preview.textContent = agentThinkPreviewText(think);
  preview.title = preview.textContent;
}
