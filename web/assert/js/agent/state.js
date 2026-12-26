function mergeSessionList(list) {
  if (!Array.isArray(list)) return;
  const byId = new Map((SESSIONS || []).map(s => [s.id, s]));
  list.forEach(s => {
    if (!s || !s.id) return;
    const old = byId.get(s.id);
    if (old && sessionTitleRank(old.title_source || '') >
               sessionTitleRank(s.title_source || '')) {
      s = { ...s, title: old.title, title_source: old.title_source };
    }
    byId.set(s.id, s);
  });
  SESSIONS = [...byId.values()].sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
}

function agentEnsureState(id) {
  if (!id) return null;
  let state = AGENT_STATES.get(id);
  if (!state) {
    state = {
      id, history: [], contextData: null, usage: null, sessionUsage: null,
      root: null, abort: null, running: false, loaded: false, status: '',
      backgroundRunning: false, backgroundTimer: null,
      workspaceId: '', model: '', server: '', mcpEnabled: true, tools: [],
      mcpServers: {}, mcpInitialized: false, localTools: null,
      contextModel: '', usageModel: '', sessionUsageModel: '',
      thinking: 'default', title: '', titleSource: '',
      historyStart: 0, historyTotal: 0, historyHasMore: false,
      historyOutline: [], historyLoading: false, needsRender: false,
      images: [], files: [], starting: false,
      draftText: '', draftCaretStart: 0, draftCaretEnd: 0, draftScrollTop: 0,
      imagePending: 0, filePending: 0,
      interrupted: null,
      queue: [],
      lazyArmed: false, lastScrollTop: 0, programmaticScroll: false,
    };
    AGENT_STATES.set(id, state);
  }
  return state;
}

function agentStateRoot(state) {
  if (!state.root) state.root = el('div', 'agent-view');
  return state.root;
}

function agentSyncState(state) {
  if (!state) return;
  AGENT_HISTORY = state.history;
  // 旧模型留下的 last_context / last_usage 不能当成新模型的当前轮统计；
  // 会话累计 token 保留（跨模型仍有效），但缓存命中率不再混用。
  AGENT_CONTEXT_DATA = (state.contextData &&
    (!state.contextData.model || !state.model ||
     state.contextData.model === state.model)) ? state.contextData : null;
  AGENT_USAGE = (state.usage &&
    (!state.usage.model || !state.model ||
     state.usage.model === state.model) &&
    (!state.usageModel || !state.model ||
     state.usageModel === state.model)) ? state.usage : null;
  let sessionUsage = state.sessionUsage;
  if (sessionUsage && state.sessionUsageModel && state.model &&
      state.sessionUsageModel !== state.model) {
    sessionUsage = { ...sessionUsage, cache_hit: null, cache_measured: false };
  }
  AGENT_SESSION_USAGE = sessionUsage;
  AGENT_ABORT = state.abort;
  renderAgentQueue(state);
}

function agentAttachState(state) {
  if (!state) return;
  const host = $('#agentBox');
  host.replaceChildren(agentStateRoot(state));
  WorkspacePermissions.sync('agent');
}

function agentSetStatus(state, text) {
  if (!state) return;
  state.status = text || '';
  const out = state.turnOut;
  if (out && out.status) {
    out.status.textContent = state.status;
    out.status.title = state.status;
  }
}

function agentClearInterruptedNotice(state) {
  if (!state || !state.root) return;
  state.root.querySelectorAll('.agent-interrupted').forEach(node => node.remove());
}

function agentRenderInterruptedNotice(state) {
  if (!state || !state.interrupted || !state.root) return;
  agentClearInterruptedNotice(state);
  const info = state.interrupted;
  const box = el('div', 'agent-interrupted');
  const text = (info.started_tool_calls
    ? `上次运行被中断，已保存到步骤边界（${info.started_tool_calls} 个工具调用可能未完成）。`
    : '上次运行被中断，已保存到步骤边界。') +
    '可以继续发送消息，未完成的工具结果会按“结果未知”处理。';
  box.appendChild(el('span', 'agent-interrupted-text', text));
  const cont = el('button', 'agent-continue', '继续执行');
  cont.type = 'button';
  cont.title = '用新的 Agent 轮次继续未完成任务';
  cont.onclick = () => {
    state.interrupted = null;
    agentClearInterruptedNotice(state);
    if (state.running || state.starting) return;
    agentSend({
      continueText: '继续执行未完成的任务。如果任务已经完成，请明确说明已完成，不要重复调用工具。',
    });
  };
  box.appendChild(cont);
  state.root.appendChild(box);
}

function agentRefreshControls(state) {
  if (!state || CURRENT_AGENT_SESSION !== state.id) return;
  const out = state.turnOut;
  if (out && out.status) {
    out.status.textContent = state.status || '';
    out.status.title = state.status || '';
  }
  renderComposerPrimary('agent');
  updateModelButton('agent');
}
