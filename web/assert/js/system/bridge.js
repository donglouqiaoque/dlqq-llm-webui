/* ---------------- 服务页：会话 / 日志 两个子页 ---------------- */
const SRV_STREAMS = new Map();

function srvMsg(role, text, model, ms, reasoning) {
  const box = $('#srvChat');
  const empty = box.querySelector('.empty');
  if (empty) empty.remove();
  const wrap = el('div', 'msg ' + (role === 'user' ? 'user' : 'bot'));
  wrap.appendChild(el('div', 'avatar', role === 'user' ? '用户' : 'AI'));
  const bubble = el('div', 'bubble');
  let think = null;
  if (role !== 'user' && reasoning) {
    think = el('details', 'thinking');
    think.open = true;
    const summary = el('summary');
    summary.appendChild(el('span', '', '思考过程'));
    summary.appendChild(el('span', 'msgtime', nowStamp()));
    think.appendChild(summary);
    think.appendChild(el('pre', '', reasoning));
    bubble.appendChild(think);
  }
  const body = el('div', 'body');
  if (role === 'user') {
    if (typeof renderMarkdown === 'function') renderMarkdown(body, text || '');
    else body.textContent = text || '';
    body.dataset.raw = text || '';
  } else {
    body.dataset.raw = text || '';
    if (typeof renderMarkdown === 'function') renderMarkdown(body, text || '');
    else body.textContent = text || '';
  }
  bubble.appendChild(body);
  const meta = el('div', 'meta');
  meta.appendChild(el('span', '', nowStamp()));
  if (model) meta.appendChild(el('span', '', model + (ms ? ' · ' + ms + 'ms' : '')));
  bubble.appendChild(meta);
  wrap.appendChild(bubble);
  if (role === 'user') addUserMessageActions(bubble, body);
  else attachAnswerActions(body);
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
  return { body, bubble, meta, think };
}

function srvEnsureThink(st) {
  if (st.think) return st.think;
  const box = el('details', 'thinking');
  box.open = true;
  const summary = el('summary');
  summary.appendChild(el('span', '', '思考过程'));
  summary.appendChild(el('span', 'msgtime', nowStamp()));
  box.appendChild(summary);
  const pre = el('pre', '');
  box.appendChild(pre);
  st.bubble.insertBefore(box, st.body);
  st.think = { box, pre };
  return st.think;
}

function srvStart(d) {
  if (!d.id) return;
  srvMsg('user', d.user, d.model);
  const st = srvMsg('assistant', '', d.model);
  st.text = '';
  st.reasoning = '';
  SRV_STREAMS.set(d.id, st);
}

function srvDelta(d) {
  const st = SRV_STREAMS.get(d.id);
  if (!st || !d.text) return;
  st.text += d.text;
  st.body.textContent = st.text;
  st.body.dataset.raw = st.text;
  $('#srvChat').scrollTop = $('#srvChat').scrollHeight;
}

function srvReasoning(d) {
  const st = SRV_STREAMS.get(d.id);
  if (!st || !d.text) return;
  const think = srvEnsureThink(st);
  think.pre.textContent += d.text;
  $('#srvChat').scrollTop = $('#srvChat').scrollHeight;
}

function srvDone(d) {
  const st = SRV_STREAMS.get(d.id);
  if (!st) {
    // 兼容旧版服务只发最终事件
    srvMsg('user', d.user, d.model, d.ms);
    srvMsg('assistant', d.assistant, d.model, d.ms, d.reasoning);
    return;
  }
  if (d.reasoning && !st.reasoning) {
    const think = srvEnsureThink(st);
    think.pre.textContent = d.reasoning;
  }
  if (d.assistant != null) st.text = d.assistant;
  st.body.dataset.raw = st.text || '';
  if (typeof renderMarkdown === 'function') renderMarkdown(st.body, st.text || '');
  else st.body.textContent = st.text || '';
  if (d.ms && st.meta) {
    st.meta.appendChild(el('span', '', d.ms + 'ms'));
  }
  SRV_STREAMS.delete(d.id);
  $('#srvChat').scrollTop = $('#srvChat').scrollHeight;
}

function srvError(d) {
  const st = d.id && SRV_STREAMS.get(d.id);
  if (st) {
    st.body.textContent = '错误：' + (d.error || '未知错误');
    SRV_STREAMS.delete(d.id);
  }
}

function srvEmbed(d) {
  const box = $('#srvEmbed');
  const empty = box.querySelector('.empty');
  if (empty) empty.remove();
  const card = el('div', 'embedcard');
  const top = el('div', 'etop');
  top.appendChild(el('span', 'emodel', d.model || 'embedding'));
  top.appendChild(el('span', 'etime',
    new Date().toLocaleTimeString('zh-CN', { hour12: false })));
  card.appendChild(top);
  const count = d.count || 1;
  const dims = d.dimensions || 0;
  const ms = d.ms || 0;
  const tokens = d.tokens || 0;
  card.appendChild(el('div', 'emeta',
    `${count} 条 · ${dims} 维 · ${ms}ms` +
    (tokens ? ` · ${tokens} tokens` : '') +
    (d.encoding ? ` · ${d.encoding}` : '')));
  card.appendChild(el('div', 'einput', d.input_preview || '（空）'));
  if (Array.isArray(d.vector) && d.vector.length) {
    const details = el('details', 'thinking');
    details.appendChild(el('summary', '',
      `向量数据（${dims} 维）` + (d.vector_truncated ? ' · 第 1 条' : '')));
    details.appendChild(el('pre', '', JSON.stringify(d.vector)));
    card.appendChild(details);
  }
  box.appendChild(card);
  box.scrollTop = box.scrollHeight;
}
document.querySelectorAll('.subtabs button[data-srv]').forEach(b => b.onclick = () => {
  document.querySelectorAll('.subtabs button[data-srv]').forEach(x => x.classList.remove('on'));
  b.classList.add('on');
  const which = b.dataset.srv;
  $('#srvChat').style.display = which === 'chat' ? 'block' : 'none';
  $('#srvEmbed').style.display = which === 'embed' ? 'flex' : 'none';
  $('#srvLog').style.display = which === 'log' ? 'block' : 'none';
});
$('#btnClearSrv').onclick = () => {
  $('#srvChat').innerHTML = '<div class="empty">这里显示模型对话内容</div>';
  $('#srvLog').textContent = '';
  $('#srvEmbed').innerHTML = '<div class="empty">这里显示 embedding 请求摘要</div>';
};

$('#btnSrvStart').onclick = async () => {
  const btn = $('#btnSrvStart');
  const cfg = $('#srvConfig').value;
  const cfgObj = cfg ? selectedServiceConfig(cfg) : null;
  const needPy = cfgObj ? cfgObj.backend !== 'ollama'
                        : SERVICE_CONFIGS.some(c => c.backend !== 'ollama');
  btn.disabled = true;
  btn.textContent = '启动中…';
  SRV_STARTING = true;
  $('#srvState').textContent = '启动中…';
  $('#srvUrl').textContent = '';
  let started = false;
  try {
    if (needPy && !(await ensurePy('srv'))) return;
    const r = await api('server/start', {method:'POST', headers:{'Content-Type':'application/json'},
                                         body: JSON.stringify({port: +$('#srvPort').value,
                                                               configs: cfg ? [cfg] : []})});
    if (!r.ok) { toast('启动失败：' + r.error); return; }
    started = true;
    $('#btnSrvStart').disabled = true;
    $('#btnSrvStop').disabled = false;
    $('#srvState').textContent = '运行中';
    $('#srvUrl').textContent = `http://127.0.0.1:${r.port}/v1`;
  } catch (e) {
    toast('启动失败：' + e.message);
  } finally {
    SRV_STARTING = false;
    if (!started) {
      btn.disabled = false;
      btn.textContent = '启动服务';
      $('#srvState').textContent = '未运行';
    }
  }
};
$('#btnSrvStop').onclick = async () => {
  await api('server/stop', {method:'POST'});
  $('#btnSrvStart').disabled = false;
  $('#btnSrvStart').textContent = '启动服务';
  $('#btnSrvStop').disabled = true;
  $('#srvState').textContent = '已停止'; $('#srvUrl').textContent = '';
};
