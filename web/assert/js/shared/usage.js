function estimateTextTokens(text) {
  // 与服务端 _text_tokens 同口径，中文按码点计，ASCII 每四个字符约一个 token。
  let ascii = 0, other = 0;
  for (const ch of String(text || '')) {
    if (ch.charCodeAt(0) < 128) ascii++;
    else other++;
  }
  return other + Math.ceil(ascii / 4);
}

function estimateMessagesTokens(messages) {
  let n = 0;
  (messages || []).forEach(m => {
    const c = m && m.content;
    if (Array.isArray(c)) c.forEach(part => {
      if (part && part.type === 'image_url') n += 1200;
      else n += estimateTextTokens((part && part.text) || '');
    });
    else n += estimateTextTokens(c || '');
  });
  return n;
}

function usageTokenLabel(n) {
  if (typeof n !== 'number' || !isFinite(n)) return '—';
  if (n >= 1000000) return (n / 1000000).toFixed(1) + 'M';
  if (n >= 1000) return (n / 1000).toFixed(1) + 'K';
  return String(Math.round(n));
}

function usageInputTokens(usage) {
  if (!usage) return null;
  if (typeof usage.prompt_tokens === 'number') return usage.prompt_tokens;
  const uncached = typeof usage.uncached_input_tokens === 'number'
    ? usage.uncached_input_tokens : 0;
  const read = typeof usage.cache_read_tokens === 'number' ? usage.cache_read_tokens : 0;
  const write = typeof usage.cache_write_tokens === 'number' ? usage.cache_write_tokens : 0;
  if (uncached + read + write > 0) return uncached + read + write;
  return null;
}

function usageHitText(usage) {
  if (!usage || typeof usage.cache_hit !== 'number') return '缓存 —';
  const pct = Math.max(0, Math.min(100, usage.cache_hit * 100));
  const shown = usage.cache_hit >= 1 ? 100 : Math.min(99.9, pct);
  return '缓存命中 ' + (shown === 100 ? '100' : shown.toFixed(1)) + '%';
}

function usagePairHTML(usage) {
  if (!usage) return '';
  const input = usageInputTokens(usage);
  const output = typeof usage.completion_tokens === 'number'
    ? usage.completion_tokens : null;
  if (input === null && output === null) return '';
  return `<b>${usageTokenLabel(input)}</b> / <b>${usageTokenLabel(output)}</b>`;
}

function usageDockHTML(label, usage) {
  const pair = usagePairHTML(usage);
  return pair ? `${label} ${pair}` : '';
}

function cacheHitPercent(usage) {
  if (!usage || typeof usage.cache_hit !== 'number') return null;
  if (usage.cache_hit >= 1) return 100;
  return Math.min(99.9, Math.max(0, usage.cache_hit * 100));
}

function statusContextValues(kind) {
  const isChat = kind === 'chat';
  const isQq = kind === 'qq';
  const c = isChat
    ? (selectedChatConfig($('#chatConfig').value) || {})
    : (isQq
      ? ((typeof qqModels !== 'undefined'
          ? qqModels.find(x => x.name === $('#qqModel').value) : null) || {})
      : (AGENT_MODELS.find(x => x.name === $('#agentModel').value) || {}));
  const snapshot = isChat ? CHAT_CONTEXT_DATA
    : (isQq ? (typeof QQ_CONTEXT_DATA !== 'undefined' ? QQ_CONTEXT_DATA : null)
      : AGENT_CONTEXT_DATA);
  const data = snapshot?.model && c.name && snapshot.model !== c.name ? null : snapshot;
  const cli = c.backend === 'cli';
  const total = Number(data?.total || c.usable_context || c.context || 1000000);
  const configured = Number(c.output || (cli ? Math.min(256000, Math.floor(total / 4)) : 256000));
  const output = Number(data?.output || (c.backend === 'openai'
    ? Math.min(configured, Math.max(1, Math.floor(total / 2))) : configured));
  let used = Math.max(0, Number(data?.used) || 0);
  if (!data && isChat) used = estimateMessagesTokens(HISTORY);
  if (!data && kind === 'agent') {
    used = estimateMessagesTokens(AGENT_HISTORY);
    agentSelectedToolObjects().forEach(tool => {
      used += estimateTextTokens(JSON.stringify(tool));
    });
  }
  return {
    used, total, output, cli, window: c.context, maximum: c.max_context,
    measured: !!data, threshold: data?.threshold, limit: data?.limit,
    contextDefault: c.context_default !== false,
    outputDefault: c.output_default !== false,
  };
}

function usageDetailHTML(label, usage) {
  if (!usage) return '';
  const input = usageInputTokens(usage);
  const output = typeof usage.completion_tokens === 'number'
    ? usage.completion_tokens : null;
  const hit = typeof usage.cache_hit === 'number' ? usageHitText(usage) : '缓存 —';
  const rows = [
    `${label}输入 <b>${usageTokenLabel(input)}</b>，输出 <b>${usageTokenLabel(output)}</b>`,
    `缓存读 <b>${usageTokenLabel(usage.cache_read_tokens)}</b>，` +
      `未缓存输入 <b>${usageTokenLabel(usage.uncached_input_tokens)}</b>，` +
      `缓存写 <b>${usageTokenLabel(usage.cache_write_tokens)}</b>`,
  ];
  if (typeof usage.turns === 'number') rows.push(`累计 <b>${usage.turns}</b> 次请求`);
  rows.push(hit);
  return rows.join('<br>');
}

function openStatusDetail(kind, anchor, which) {
  const usage = kind === 'chat' ? CHAT_USAGE
    : (kind === 'qq' ? QQ_USAGE : AGENT_USAGE);
  const sessionUsage = kind === 'chat' ? CHAT_SESSION_USAGE
    : (kind === 'qq' ? QQ_SESSION_USAGE : AGENT_SESSION_USAGE);
  const pop = el('div', 'popmenu');
  const detail = el('div', 'popdetail');
  if (which === 'context') {
    const v = statusContextValues(kind);
    const pct = Math.max(0, Math.min(100, v.used / v.total * 100));
    pop.appendChild(el('div', 'pophead', '上下文占用'));
    detail.innerHTML =
      `已用 <b>${contextLabel(v.used, false)}</b> / ${v.cli ? '可用' : '上限'} ` +
      `<b>${contextLabel(v.total, v.contextDefault)}</b>（${pct.toFixed(1)}%）<br>` +
      (v.cli && v.window ? `CLI 窗口 <b>${contextLabel(v.window)}</b>` +
        (v.maximum ? ` · 目录最大 <b>${contextLabel(v.maximum)}</b>` : '') + '<br>' : '') +
      `输出预算 <b>${contextLabel(v.output, v.outputDefault)}</b><br>` +
      (v.threshold ? `自动压缩阈值 <b>${contextLabel(v.threshold)}</b> · 输入预算 <b>${contextLabel(v.limit)}</b><br>` : '') +
      '按请求内容估算，图片按固定视觉 token 计。实际用量以供应商返回值为准。';
  } else if (which === 'cache') {
    pop.appendChild(el('div', 'pophead', '缓存命中'));
    detail.innerHTML =
      (usageDetailHTML('本轮', usage) || '本轮暂无缓存统计') +
      '<br><br>' +
      (usageDetailHTML('会话', sessionUsage) || '会话暂无缓存统计') +
      '<br>命中率 = 缓存读 /（未缓存输入 + 缓存读 + 缓存写）。';
  } else {
    pop.appendChild(el('div', 'pophead', 'Token 用量'));
    detail.innerHTML =
      (usageDetailHTML('本轮', usage) || '本轮暂无用量统计') +
      '<br><br>' +
      (usageDetailHTML('会话', sessionUsage) || '会话暂无累计统计');
  }
  pop.appendChild(detail);
  openPopover(anchor, pop);
}

function renderContextMeter(id, used, total, output, contextDefault, outputDefault,
                            cacheUsage, sessionUsage) {
  if (id && id[0] !== '#') id = '#' + id;
  const box = $(id);
  if (!box) return;
  const kind = id.indexOf('chat') >= 0 ? 'chat'
    : (id.indexOf('qq') >= 0 ? 'qq' : 'agent');
  total = Number(total) || 1000000;
  used = Math.max(0, Number(used) || 0);
  const pct = Math.max(0, Math.min(100, used / total * 100));
  box.className = 'statusdock' + (pct >= 95 ? ' err' : (pct >= 80 ? ' warn' : ''));
  box.innerHTML = '';
  const pctText = pct >= 10 ? pct.toFixed(0) + '%' : pct.toFixed(1) + '%';
  const ctx = el('button', 'dockitem dockctx');
  ctx.type = 'button';
  ctx.title = `上下文 ≈ ${contextLabel(used, false)} / ` +
              `${contextLabel(total, contextDefault)}`;
  ctx.innerHTML = `<span class="ring" style="--pct:${pct.toFixed(2)}"></span>` +
                  `<span>${pctText}</span>`;
  ctx.onclick = () => openStatusDetail(kind, ctx, 'context');
  box.appendChild(ctx);
  const cachePct = cacheHitPercent(cacheUsage);
  const cachePctSession = cacheHitPercent(sessionUsage);
  const selected = kind === 'agent'
    ? (AGENT_MODELS.find(x => x.name === $('#agentModel').value) || {})
    : (kind === 'qq'
      ? ((typeof qqModels !== 'undefined'
          ? qqModels.find(x => x.name === $('#qqModel').value) : null) || {})
      : (selectedChatConfig($('#chatConfig').value) || {}));
  const ollamaBackend = selected.backend === 'ollama';
  box.appendChild(el('span', 'docksep'));
  const cache = el('button', 'dockitem dockcache');
  cache.type = 'button';
  cache.title = (cachePct !== null || cachePctSession !== null)
    ? '缓存命中率（本轮 / 会话）'
    : (ollamaBackend ? 'Ollama 不提供缓存命中统计'
      : '当前后端或本轮没有提供缓存统计');
  // 和输入/输出 token 一样并列显示本轮与会话，避免只有一个数字时看不出统计范围。
  const cacheText = pct => pct === null ? '—'
    : (pct >= 100 ? '100%' : pct.toFixed(1) + '%');
  cache.innerHTML = `缓存命中 本轮 <b>${cacheText(cachePct)}</b> · ` +
                    `会话 <b>${cacheText(cachePctSession)}</b>`;
  cache.onclick = () => openStatusDetail(kind, cache, 'cache');
  box.appendChild(cache);

  box.appendChild(el('span', 'docksep'));
  const usage = el('button', 'dockitem dockusage');
  usage.type = 'button';
  usage.title = '本轮 / 会话的输入 / 输出 token';
  // 三个指标固定渲染：没有本轮或会话数据时也保留占位。
  usage.innerHTML = (usageDockHTML('本轮', cacheUsage) || '本轮 <b>—</b>') +
                    ' · ' +
                    (usageDockHTML('会话', sessionUsage) || '会话 <b>—</b>');
  usage.onclick = () => openStatusDetail(kind, usage, 'usage');
  box.appendChild(usage);
}

function updateChatContextMeter(extra) {
  const v = statusContextValues('chat');
  renderContextMeter('#chatContextMeter', v.used + (v.measured ? 0 : estimateTextTokens(extra)),
                     v.total, v.output, v.contextDefault, v.outputDefault, CHAT_USAGE, CHAT_SESSION_USAGE);
}

function updateAgentContextMeter(extra) {
  const v = statusContextValues('agent');
  renderContextMeter('#agentContextMeter', v.used + (v.measured ? 0 : estimateTextTokens(extra)),
                     v.total, v.output, v.contextDefault, v.outputDefault, AGENT_USAGE, AGENT_SESSION_USAGE);
}

