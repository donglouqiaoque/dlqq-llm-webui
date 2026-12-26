function updateChatBackend() {
  // 配置刷新/模型切换只更新模型信息，不能把当前会话已恢复的统计清空。
  const state = CURRENT_CHAT_SESSION
    ? CHAT_STATES.get(CURRENT_CHAT_SESSION) : null;
  if (state) {
    chatSyncState(state);
  } else {
    CHAT_CONTEXT_DATA = null;
    CHAT_USAGE = null;
    CHAT_SESSION_USAGE = null;
  }
  const c = selectedChatConfig($('#chatConfig').value);
  const remote = !!(c && ['ollama', 'openai', 'cli'].includes(c.backend));
  const sel = $('#chatThinking');
  if (sel) {
    const info = remote && c ? { ...(c.thinking || {}),
                                 reasoning_efforts: c.reasoning_efforts || null } : null;
    if (thinkingAvailable(info)) {
      fillThinkingSelect(sel, info);
      sel.disabled = false;
    } else {
      sel.innerHTML = '';
      sel.disabled = true;
    }
  }
  updateModelButton('chat');
  syncChatWebSearchButton(state);
  renderComposerPrimary('chat');
  updateChatContextMeter();
}
