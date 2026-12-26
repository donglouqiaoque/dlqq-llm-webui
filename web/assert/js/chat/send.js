// 此时当前用户消息已入历史。只取之前连续的完整问答，图片、工具步骤和失败回复不送入字符模型。
function localChatHistory(history) {
  const rows = [];
  const asText = value => Array.isArray(value)
    ? value.filter(p => p?.type === 'text' && typeof p.text === 'string').map(p => p.text).join('')
    : (typeof value === 'string' ? value : '');
  for (let i = history.length - 2; i > 0 && rows.length < 16; i -= 2) {
    const q = history[i - 1], a = history[i];
    if (q?.role !== 'user' || a?.role !== 'assistant' || a.failed) break;
    const question = asText(q.content), answer = asText(a.content);
    if (!question.trim() || !answer.trim()) break;
    rows.unshift({ role: 'user', content: question }, { role: 'assistant', content: answer });
  }
  return rows;
}

async function send() {
  const text = $('#chatInput').value.trim();
  if (!text && !imageDraft('chat').length && !fileDraft('chat').length) return;
  if (imagePending('chat') || filePending('chat')) {
    return toast('图片或文件还在读取，请稍候再发送');
  }
  const cfgName = $('#chatConfig').value;
  if (!cfgName) { toast('先选一个配置'); return; }
  const selected = CHAT_CONFIGS.find(x => x.name === cfgName) || {};
  if (!CURRENT_CHAT_SESSION) CURRENT_CHAT_SESSION = newSessionId();
  const state = chatEnsureState(CURRENT_CHAT_SESSION);
  if (!state) return;
  if (state.running || state.starting) return toast('该会话正在生成，请先停止');
  const remoteChat = ['ollama', 'openai', 'cli'].includes(selected.backend);
  if (state.webSearch && !remoteChat) {
    state.webSearch = false;
    syncChatWebSearchButton(state);
    return toast('联网工具只支持可调用工具的 API 或 Ollama 模型');
  }
  state.starting = true;
  renderComposerPrimary('chat');
  if (!remoteChat && !(await ensurePy('chat'))) {
    state.starting = false;
    renderComposerPrimary('chat');
    return;
  }
  if (imageDraft('chat').length && selected.backend !== 'ollama' &&
      selected.backend !== 'openai') {
    state.starting = false;
    renderComposerPrimary('chat');
    return toast('当前模型只支持文本');
  }
  state.loaded = true;
  state.config = cfgName;
  state.model = cfgName;
  state.thinking = ($('#chatThinking') && $('#chatThinking').value) || 'default';
  state.contextData = null;
  state.contextModel = cfgName;
  state.usage = null;
  state.usageModel = cfgName;
  chatSyncState(state);
  exitComposerFullscreen('chat');
  composerClearDraft('chat', state);
  $('#chatInput').value = '';
  $('#chatInput').style.height = 'auto';
  const userContent = userMessageContent(text, 'chat');
  const userTs = nowStamp();
  const userIndex = state.historyStart + state.history.length;
  state.history.push({ role: 'user', content: userContent, ts: userTs });
  state.historyTotal = Math.max(state.historyTotal, userIndex + 1);
  state.historyOutline = (state.historyOutline || []).concat([{
    index: userIndex, ts: userTs, prompt: text.slice(0, 80),
  }]);
  const root = chatStateRoot(state);
  if (root.parentNode !== $('#chatBox')) $('#chatBox').replaceChildren(root);
  agentMsg('user', userContent, userTs, userIndex, root, '用户');
  clearImages('chat');
  clearFiles('chat');
  updateChatContextMeter();
  renderConversationRail('chat');
  const out = agentMsg('assistant', '', null, null, root);
  out.turn.classList.add('running');
  out.title.textContent = '运行中…';
  state.running = true;
  state.abort = new AbortController();
  chatAbort = state.abort;
  chatRefreshControls(state);
  const sid = state.id;
  const isActive = () => CURRENT_CHAT_SESSION === sid;
  let acc = '';
  let sawDone = false;
  let sawError = false;
  const cards = [];
  try {
    // 新会话先保存首条问题与回退标题，标题模型请求在后台异步进行。
    if (!SESSIONS.some(s => s.id === sid)) await saveChatState(state);
    const localText = typeof userContent === 'string' ? userContent : text;
    const payload = remoteChat
      ? { config: cfgName, messages: state.history.map(({ steps, ...item }) => item),
          history_start: state.historyStart,
          session_id: sid, thinking: state.thinking,
          web_search: !!state.webSearch }
      : { config: cfgName, text: localText, history: localChatHistory(state.history) };
    const resp = await fetch(`/api/chat?t=${TOKEN}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: state.abort.signal });
    if (!resp.ok) {
      const a = agentEnsureAnswer(out);
      a.raw = '请求失败：' + (await resp.text());
      out.failed = true;
      flushStreamMarkdown(a.body, a.raw);
      return;
    }
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        const ev = /event: (\w+)\ndata: ([\s\S]*)/.exec(chunk);
        if (!ev) continue;
        const data = JSON.parse(ev[2]);
        const active = isActive();
        const stick = active ? chatAtBottom() : false;
        if (ev[1] === 'meta') { CHAT_INFO = data.info; }
        else if (ev[1] === 'compaction') {
          renderCompactionProgress(out, data);
          chatScrollIf(stick);
        }
        else if (ev[1] === 'inject') {
          agentRenderInjections(out, data.items || []);
          chatScrollIf(stick);
        }
        else if (ev[1] === 'context') {
          state.contextData = data;
          state.contextModel = state.model;
          if (active) {
            chatSyncState(state);
            updateChatContextMeter();
          }
        }
        else if (ev[1] === 'reasoning') {
          const think = agentEnsureThink(out);
          agentThinkText(think).textContent += data.text || '';
          agentUpdateThinkPreview(think);
          chatScrollIf(stick);
        } else if (ev[1] === 'tool') {
          flushAgentAnswers(out);
          let card = agentFindToolCard(cards, data);
          if (!card) {
            card = agentToolCard(data.name, data.arguments || {}, out,
                                 '执行中…', data.index);
            cards.push(card);
          } else {
            card.name = data.name || card.name;
            card.args = data.arguments || {};
            card.details._args = card.args;
            card.pre.textContent = JSON.stringify(card.args, null, 2);
          }
          agentToolStatus(card, '执行中…');
          chatScrollIf(stick);
        } else if (ev[1] === 'tool_result') {
          const card = agentFindToolCard(cards, data);
          if (card) {
            card.done = true;
            card.details.dataset.isError = data.is_error ? '1' : '0';
            renderAgentToolResult(card, data.name || card.name,
                                  data.text, data.is_error);
            if (data.is_error) {
              card.details.classList.add('err');
              agentToolStatus(card, '失败');
            } else {
              agentToolStatus(card, '完成');
            }
          }
          chatScrollIf(stick);
        } else if (ev[1] === 'token') {
          if (!data.text) {
            chatScrollIf(stick);
            continue;
          }
          if (data.commentary) {
            const progress = agentEnsureAnswer(out, true);
            progress.body.dataset.commentary = '1';
            progress.raw = progress.body.dataset.raw = data.text;
            flushStreamMarkdown(progress.body, progress.raw);
            chatScrollIf(stick);
            continue;
          }
          acc += data.text;
          const a = agentEnsureAnswer(out);
          a.raw += data.text;
          a.body.dataset.raw = a.raw;
          scheduleStreamMarkdown(a.body, a.raw);
          if (active) updateChatContextMeter(acc);
          chatScrollIf(stick);
        } else if (ev[1] === 'done') {
          sawDone = true;
          acc = data.text || acc;
          if (data.reasoning) {
            // 思考内容通常已经通过 reasoning 事件流式渲染。done 再带完整
            // reasoning 时不能直接追加新思考卡片：此时最后节点是回答，追加
            // 会让后面的 agentEnsureAnswer() 再建一个回答，出现重复回答。
            let think = out.flow.lastElementChild;
            if (think && think.classList.contains('agent-think')) {
              think = think._think || null;
            } else {
              const existing = [...out.flow.querySelectorAll('.agent-think')].pop();
              think = existing ? (existing._think || null) : null;
            }
            if (!think) {
              think = agentEnsureThink(out);
              const firstAnswer = out.flow.querySelector('.agent-answer');
              if (firstAnswer) out.flow.insertBefore(think.box, firstAnswer);
            }
            const text = agentThinkText(think);
            if (!text.textContent) text.textContent = data.reasoning;
            agentUpdateThinkPreview(think);
          }
          // done 汇总整轮正文。每个工具前后的回答都已经单独渲染。
          if (data.text && !out.answers.some(item => !item.body.dataset.commentary && item.raw)) {
            agentEnsureAnswer(out).raw = data.text;
          }
          flushAgentAnswers(out, true);
          if (data.usage) {
            out.usage = data.usage;
            state.usage = data.usage;
            state.usageModel = state.model;
            if (data.session_usage) {
              state.sessionUsage = data.session_usage;
              state.sessionUsageModel = state.model;
            }
            attachTurnUsage(out, data.usage);
            if (active) {
              chatSyncState(state);
              updateChatContextMeter();
            }
          }
          chatScrollIf(stick);
        } else if (ev[1] === 'error') {
          sawError = true;
          out.failed = true;
          const a = agentEnsureAnswer(out);
          const notice = '错误：' + (data.error || '未知错误');
          a.raw = a.raw ? a.raw + '\n\n' + notice : notice;
          a.body.dataset.raw = a.raw;
          flushStreamMarkdown(a.body, a.raw);
          chatScrollIf(stick);
        }
      }
    }
    if (!sawDone && !sawError) {
      out.failed = true;
      const a = agentEnsureAnswer(out);
      const notice = '连接中断：未收到完成事件';
      a.raw = a.raw ? a.raw + '\n\n' + notice : notice;
      flushStreamMarkdown(a.body, a.raw);
    }
    if (isActive()) updateChatContextMeter();
  } catch (e) {
    let a = out.answers[out.answers.length - 1];
    if (!a) a = agentEnsureAnswer(out);
    if (e.name === 'AbortError') {
      out.failed = 'stopped';
      a.raw = a.raw ? a.raw + '\n\n（已停止）' : '（已停止）';
      flushStreamMarkdown(a.body, a.raw);
    } else {
      out.failed = true;
      const notice = '出错：' + e.message;
      a.raw = a.raw ? a.raw + '\n\n' + notice : notice;
      flushStreamMarkdown(a.body, a.raw);
    }
  } finally {
    out.turn.classList.remove('running');
    const elapsed = agentDuration(Date.now() - out.startedAt);
    if (out.failed === 'stopped') out.title.textContent = `已停止 · 用时 ${elapsed}`;
    else if (out.failed) out.title.textContent = `失败 · 用时 ${elapsed}`;
    else if (acc) out.title.textContent = `已完成 · 用时 ${elapsed}`;
    else out.title.textContent = `未完成 · 用时 ${elapsed}`;
    flushAgentAnswers(out, true);
    const persistedSteps = (() => {
      try { return agentCollectSteps(out); }
      catch (e) { return []; }
    })();
    if (acc || persistedSteps.length) {
      state.history.push({
        role: 'assistant', content: acc, ts: nowStamp(),
        steps: persistedSteps, duration: elapsed,
        failed: out.failed || false,
        usage: out.usage || null,
      });
      state.historyTotal = Math.max(state.historyTotal,
        state.historyStart + state.history.length);
    }
    state.running = false;
    state.starting = false;
    state.abort = null;
    if (isActive()) {
      chatAbort = null;
      chatSyncState(state);
      chatRefreshControls(state);
      updateChatContextMeter();
    }
    renderChatSessions();
    renderConversationRail('chat');
    await saveChatState(state);
  }
}

$('#btnSend').onclick = () => composerPrimaryAction('chat');
$('#btnChatPlus').onclick = () => openPlusMenu('chat');
$('#btnChatModel').onclick = () => openModelMenu('chat');
$('#btnChatWebSearch').onclick = () => {
  const state = CURRENT_CHAT_SESSION
    ? CHAT_STATES.get(CURRENT_CHAT_SESSION) : null;
  if (!state) return;
  if (!chatWebSearchSupported()) {
    return toast('联网工具只支持可调用工具的 API 或 Ollama 模型');
  }
  state.webSearch = !state.webSearch;
  syncChatWebSearchButton(state);
  if (state.history.length) saveChatState(state);
};
$('#btnChatSideNew').onclick = newChatSession;
$('#btnChatRailNew').onclick = () => { setSideCollapsed('chat', false); newChatSession(); };
$('#btnAgentRailNew').onclick = () => { setSideCollapsed('agent', false); agentNewChat(); };
$('#chatInput').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
});
$('#chatInput').addEventListener('input', e => {
  composerAutoGrow('chat');
  composerNoteInput('chat');
});
emptyHint();
initConversationRails();
bindImageViewer();
