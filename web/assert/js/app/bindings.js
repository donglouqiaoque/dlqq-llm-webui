$('#mcpSelect').addEventListener('change', () => {
  mcpFillForm(MCP_SERVERS.find(s => s.id === $('#mcpSelect').value) || null);
});
$('#apiSelect').addEventListener('change', () => {
  apiFillForm(OPENAI_APIS.find(a => a.id === $('#apiSelect').value) || null);
});
$('#btnApiNew').onclick = () => {
  $('#apiSelect').value = '';
  apiFillForm(null);
};
$('#btnApiSave').onclick = saveApiConfig;
$('#btnApiDelete').onclick = deleteApiConfig;
$('#btnApiDetect').onclick = detectCurrentApi;
$('#btnApiModelSave').onclick = saveApiModel;
$('#btnApiModelReset').onclick = resetApiModel;
$('#apiModelReason').onchange = () => {
  if ($('#apiModelReason').checked) {
    if (!$('#apiModelReasonRows').children.length) {
      renderReasonRows({ off: null, low: 'low', medium: 'medium', high: 'high' });
    }
  } else {
    renderReasonRows(null);
  }
};
$('#btnApiModelAddReason').onclick = () => {
  $('#apiModelReason').checked = true;
  const used = [...$('#apiModelReasonRows').children].map(row =>
    row.querySelector('select').value || row.querySelector('.reason-name').value.trim());
  const level = API_REASON_LEVELS.find(v => !used.includes(v)) || '';
  addReasonRow(level, level === 'off' ? null : level);
};
$('#btnMcpNew').onclick = () => {
  $('#mcpSelect').value = '';
  mcpFillForm(null);
  $('#mcpState').textContent = '新配置未保存';
};
$('#btnMcpDetect').onclick = detectMcpServers;
$('#btnMcpEnabled').onclick = toggleMcpEnabled;
$('#btnMcpCopyHttp').onclick = async () => {
  try {
    await navigator.clipboard.writeText($('#mcpHttpCommand').textContent);
    toast('已复制 HTTP 启动命令');
  } catch {
    toast('请选中启动命令并手动复制');
  }
};
$('#btnMcpRestart').onclick = reconnectMcpServer;
$('#btnMcpSave').onclick = saveMcpConfig;
$('#btnMcpDelete').onclick = deleteMcpConfig;
$('#btnMcpTest').onclick = testMcpConfig;
$('#mcpTransport').addEventListener('change', mcpTransportChanged);
$('#mcpUrl').addEventListener('input', mcpTransportChanged);
$('#btnAgentWorkspaceAdd').onclick = addAgentWorkspace;
$('#btnAgentImportDsh').onclick = () => {
  const input = $('#agentDshFile');
  if (input) input.click();
};
$('#agentDshFile').onchange = e => {
  const file = e.target.files && e.target.files[0];
  importAgentDshSession(file);
};
$('#btnAgentSend').onclick = () => composerPrimaryAction('agent');
$('#btnAgentQueue').onclick = () => agentSend({ mode: 'queue' });
$('#btnAgentSteer').onclick = () => agentSend({ mode: 'steer' });
$('#btnAgentPlus').onclick = () => openPlusMenu('agent');
$('#btnAgentModel').onclick = () => openModelMenu('agent');
$('#btnAgentMcp').onclick = () => { openAgentMcpMenu(); };
$('#btnAgentMcpClose').onclick = () => { closePopover(true); };
$('#agentImageInput').onchange = e => { addImages('agent', e.target.files); e.target.value = ''; };
$('#agentFileInput').onchange = e => { addTextFiles('agent', e.target.files); e.target.value = ''; };
$('#chatImageInput').onchange = e => { addImages('chat', e.target.files); e.target.value = ''; };
$('#chatFileInput').onchange = e => { addTextFiles('chat', e.target.files); e.target.value = ''; };
$('#chatInput').addEventListener('paste', e => handleComposerPaste('chat', e));
$('#agentInput').addEventListener('paste', e => handleComposerPaste('agent', e));
$('#agentMcpEnabled').onchange = async () => {
  const state = ensureAgentComposerState();
  if (state) {
    state.mcpEnabled = $('#agentMcpEnabled').checked;
    // 总开关重新打开时恢复“全部服务器启用”，不能因为当前会话里
    // 逐服务器勾选被关过而出现“总开关开了但一个服务器都没开”。
    if (state.mcpEnabled) agentEnableAllMcpServers(state);
  }
  renderAgentMcpServers();
  renderAgentMcpButton();
  updateAgentContextMeter();
  if (state) {
    for (const sid of agentMcpEnabledServers(state)) {
      try { await agentEnsureServerToolsInState(state, sid); } catch (e) {}
    }
    if (composerState('agent') !== state) return;
    if (AGENT_TOOL_SERVER &&
        !agentMcpEnabledServers(state).includes(AGENT_TOOL_SERVER)) {
      AGENT_TOOL_SERVER = agentMcpEnabledServers(state)[0] ||
        (AGENT_SERVERS[0] ? AGENT_SERVERS[0].id : '');
    }
    fillAgentMcpToolSource();
    renderAgentMcpServers();
    renderAgentMcpButton();
    updateAgentContextMeter();
    if (AGENT_TOOL_SERVER) await loadAgentTools(AGENT_TOOL_SERVER);
    saveAgentState(state);
  }
};
$('#chatSession').onchange = () => openSession('chat', $('#chatSession').value);
$('#agentSession').onchange = () => openSession('agent', $('#agentSession').value);
$('#btnChatSessionDelete').onclick = () => deleteCurrentSession('chat');
$('#btnAgentSessionDelete').onclick = () => deleteCurrentSession('agent');
$('#btnAgentToolsAll').onclick = () => {
  agentVisibleTools().forEach(t => AGENT_SELECTED_TOOLS.add(t.name));
  syncAgentToolState();
  renderAgentTools();
};
$('#btnAgentToolsNone').onclick = () => {
  agentVisibleTools().forEach(t => AGENT_SELECTED_TOOLS.delete(t.name));
  syncAgentToolState();
  renderAgentTools();
};
$('#agentToolSearch').addEventListener('input', renderAgentTools);
$('#agentMcp').addEventListener('change', () => {
  // “工具来源”只切换当前编辑哪台服务器的工具，不改变其它服务器的开关。
  AGENT_TOOL_SERVER = $('#agentMcp').value;
  loadAgentTools(AGENT_TOOL_SERVER).then(() => {
    const state = ensureAgentComposerState();
    if (!state) return;
    state.server = agentMcpEnabledServers(state)[0] || '';
    state.tools = agentSelectedTools(state);
    saveAgentState(state);
  }).catch(() => {});
});
$('#agentModel').addEventListener('change', () => {
  const next = $('#agentModel').value;
  const state = CURRENT_AGENT_SESSION
    ? AGENT_STATES.get(CURRENT_AGENT_SESSION) : null;
  if (state) {
    const previous = state.model || '';
    if (previous && previous !== next) {
      // 换模型后旧模型的占用率/本轮缓存与 token 不能继续显示；
      // 会话累计 token 保留，但缓存命中由 agentSyncState 判为跨模型并显示“—”。
      state.contextData = null;
      state.contextModel = next;
      state.usage = null;
      state.usageModel = next;
      state.sessionUsageModel = state.sessionUsageModel || previous;
    }
    state.model = next;
  }
  updateAgentThinking();
  updateAgentToolCount();
  updateModelButton('agent');
});
$('#chatInput').addEventListener('input', () => {
  composerNoteInput('chat');
  renderComposerPrimary('chat');
});
$('#agentInput').addEventListener('input', () => {
  composerNoteInput('agent');
  renderComposerPrimary('agent');
});
$('#agentInput').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    agentSend({ mode: (e.ctrlKey || e.metaKey) ? 'steer' : 'queue' });
  }
});
$('#agentInput').addEventListener('input', e => {
  composerAutoGrow('agent');
  composerNoteInput('agent');
});
$('#chatComposerFullscreen').addEventListener('click', () => {
  toggleComposerFullscreen('chat');
});
$('#agentComposerFullscreen').addEventListener('click', () => {
  toggleComposerFullscreen('agent');
});
document.addEventListener('keydown', composerFullscreenEsc);
window.addEventListener('pagehide', () => {
  composerFlush('chat');
  composerFlush('agent');
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    composerFlush('chat');
    composerFlush('agent');
  }
});
$('#btnEnvInstall').onclick = installEnv;
$('#btnEnvFinetune').onclick = () => startEnvInstall({
  finetune_only:true, no_cache:$('#envNoCache').checked,
}).catch(e => toast('安装失败：' + e.message));
$('#btnEnvStop').onclick = stopEnvInstall;
$('#envTorchCategory').onchange = () => updateTorchCategory('', false);
$('#chatConfig').addEventListener('change', () => {
  const next = $('#chatConfig').value;
  const state = CURRENT_CHAT_SESSION
    ? CHAT_STATES.get(CURRENT_CHAT_SESSION) : null;
  if (state) {
    const previous = state.model || state.config || '';
    if (previous && previous !== next) {
      state.contextData = null;
      state.contextModel = next;
      state.usage = null;
      state.usageModel = next;
      state.sessionUsageModel = state.sessionUsageModel || previous;
    }
    state.model = next;
    state.config = next;
  }
  updateChatBackend();
  loadPy('chat');
});
$('#srvConfig').addEventListener('change', () => { fitSrvConfigWidth(); loadPy('srv'); });
