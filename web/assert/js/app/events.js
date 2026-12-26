let es = null;
function bindEvents() {
  if (es) es.close();
  es = new EventSource(`/api/events?t=${TOKEN}`);
  es.addEventListener('train-raw', e => Training.onRaw(JSON.parse(e.data)));
  es.addEventListener('finetune-raw', e => FineTune.onRaw(JSON.parse(e.data)));
  es.addEventListener('server-log', e => {
    const d = JSON.parse(e.data);
    const box = $('#srvLog'); box.textContent += d.line + '\n'; box.scrollTop = box.scrollHeight;
  });
  es.addEventListener('server-chat', e => {
    const d = JSON.parse(e.data);
    if (d.phase === 'start') srvStart(d);
    else if (d.phase === 'delta') srvDelta(d);
    else if (d.phase === 'reasoning') srvReasoning(d);
    else if (d.phase === 'done') srvDone(d);
    else if (d.phase === 'error') srvError(d);
    else {
      srvMsg('user', d.user, d.model, d.ms);
      srvMsg('assistant', d.assistant, d.model, d.ms, d.reasoning);
    }
  });
  es.addEventListener('server-embedding', e => {
    srvEmbed(JSON.parse(e.data));
  });
  es.addEventListener('mcp-status', e => {
    try { applyMcpStatusEvent(JSON.parse(e.data)); } catch (err) { /* 状态刷新不阻断其它事件 */ }
  });
  es.addEventListener('mcp-permissions', e => {
    WorkspacePermissions.changed(JSON.parse(e.data).workspace_id);
  });
  es.addEventListener('qq-log', e => {
    try { qqOnLog(JSON.parse(e.data)); } catch (err) { /* QQ 日志失败不阻断其它事件 */ }
  });
  es.addEventListener('qq-workspace-name', e => qqWorkspaceName(JSON.parse(e.data)));
  es.addEventListener('qq-turn', e => qqOnTurn(JSON.parse(e.data)));
  es.addEventListener('qq-inbox', e => qqRefreshUninjected(JSON.parse(e.data)));
  es.addEventListener('session-title', e => {
    try { applySessionTitleEvent(JSON.parse(e.data)); } catch (err) {
      /* 标题更新失败不阻断其它事件 */
    }
  });
  let connectedOnce = false;
  es.addEventListener('open', () => {
    if (connectedOnce) WorkspacePermissions.changed();
    if ($('#train').classList.contains('on')) Training.replay();
    if ($('#finetune').classList.contains('on')) FineTune.replay();
    connectedOnce = true;
    if ($('#qq').classList.contains('on')) qqRefreshTree().catch(e => qqSetState(e.message, false));
  });
  es.addEventListener('env-raw', e => {
    const d = JSON.parse(e.data);
    envWrite(d.data || '');
  });
}

