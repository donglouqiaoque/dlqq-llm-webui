// 权限来自 MCP。页面只保留当前选择的展示值，切换会话或工作区后丢弃过期响应。
const WorkspacePermissions = (() => {
  const buttons = { agent: $('#btnAgentPermissions'), qq: $('#btnQqPermissions') };
  const fields = { resource_mode: $('#permissionResource'), operation_mode: $('#permissionOperation') };
  const dialog = $('#permissionDialog');
  const status = $('#permissionStatus');
  const save = $('#permissionSave');
  const reload = $('#permissionRefresh');
  const current = {};
  let editor = null;

  function target(kind) {
    const qq = kind === 'qq';
    const workspace = qq ? qqSelectedPeer() : WORKSPACES.find(w => w.id === CURRENT_AGENT_WORKSPACE);
    const sid = qq ? qqSelected : CURRENT_AGENT_SESSION;
    if (!workspace || !sid) return null;
    return {
      kind, workspace, ids: {workspace_id: workspace.id, session_id: sid},
      key: JSON.stringify([workspace.id, sid, workspace.path]),
    };
  }

  function paint(kind) {
    const button = buttons[kind];
    const view = current[kind];
    const data = view?.data;
    button.disabled = !view;
    button.dataset.mode = view?.error ? 'error' : data?.resource_mode || '';
    let text = view ? '读取中…' : '';
    let operation = '';
    let title = view?.error || '当前工作区的 MCP 权限';
    if (data) {
      const resource = data.levels.resource_mode[data.resource_mode];
      operation = data.levels.operation_mode[data.operation_mode];
      text = resource;
      title = '资源权限 · ' + resource + '\n操作权限 · ' + (operation || '服务器未返回');
    } else if (view?.error) text = '未确认';
    button.replaceChildren('权限');
    if (text) button.append(el('span', 'permission-value', text));
    if (data) button.append(el('span', 'permission-value permission-operation', '/ ' + (operation || '—')));
    button.title = title;
    button.setAttribute('aria-label', '权限，' + title);
    if (kind === 'agent' && composerState('agent')) {
      renderAgentLocalTools();
      renderAgentMcpButton();
    }
  }

  function changes() {
    const result = {};
    for (const [key, input] of Object.entries(fields)) {
      if (input.value && input.value !== editor.data[key]) result[key] = input.value;
    }
    return result;
  }

  function updateChoice() {
    const mode = fields.resource_mode.value;
    $('#permissionHint').textContent = !mode ? '' : mode === 'chat'
      ? '对话模式下，内置工具仅可用于 QQ 文字回复。'
      : '只读及以上允许读取工作区外的本机图片。QQ 发送附件仍限当前工作区。';
    save.disabled = !editor.data || editor.saving || !Object.keys(changes()).length;
  }

  function fill(view) {
    if (editor !== view || !dialog.open) return;
    $('#permissionScope').textContent = view.workspace.title || '当前工作区';
    $('#permissionPath').textContent = view.workspace.path || '';
    for (const [key, input] of Object.entries(fields)) {
      input.replaceChildren();
      if (view.data) {
        if (!view.data[key]) input.add(new Option('服务器未返回，保持不变', ''));
        for (const [mode, label] of Object.entries(view.data.levels[key])) {
          input.add(new Option(label + '（' + mode + '）', mode));
        }
        input.value = view.data[key] || '';
      }
      input.disabled = !view.data || view.saving;
    }
    status.textContent = view.saving ? '正在提交给 MCP，提权时请在服务器窗口确认…'
      : view.loading ? '正在读取 MCP 权限…' : view.error || view.notice || '';
    status.classList.toggle('error', !view.loading && !view.saving && !!(view.error || view.notice));
    reload.disabled = view.loading || view.saving;
    updateChoice();
  }

  function isCurrent(view) {
    return current[view.kind] === view && target(view.kind)?.key === view.key;
  }

  async function sync(kind, force = false, notice = '') {
    const next = target(kind);
    const old = current[kind];
    if (editor?.kind === kind && editor.key !== next?.key) dialog.close();
    if (old && old.key === next?.key && (!force || old.loading || old.saving)) return;
    current[kind] = next;
    if (!next) { paint(kind); return; }
    next.loading = true;
    next.notice = notice;
    if (editor?.kind === kind && editor.key === next.key) editor = next;
    paint(kind);
    fill(next);
    try {
      const data = await api('mcp/permissions?' + new URLSearchParams(next.ids));
      if (!isCurrent(next)) return;
      if (!data.ok) throw new Error(data.error || '无法读取 MCP 权限');
      next.data = data;
    } catch (error) {
      next.error = error.message;
    } finally {
      next.loading = false;
      if (isCurrent(next)) {
        if (next.refreshPending) sync(kind, true, notice);
        else { paint(kind); fill(next); }
      }
    }
  }

  function open(kind) {
    if (!target(kind)) return;
    sync(kind, true);
    editor = current[kind];
    dialog.showModal();
    fill(editor);
  }

  async function apply() {
    const view = editor;
    if (!view?.data || view.saving || !isCurrent(view)) return;
    const diff = changes();
    if (!Object.keys(diff).length) return;
    view.saving = true;
    save.disabled = reload.disabled = true;
    for (const input of Object.values(fields)) input.disabled = true;
    status.classList.remove('error');
    status.textContent = '正在提交给 MCP，提权时请在服务器窗口确认…';
    try {
      const data = await api('mcp/permissions', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...view.ids, ...diff}),
      });
      if (!data.ok) throw new Error(data.error || '权限修改失败');
      if (!isCurrent(view)) return;
      view.data = data;
      paint(view.kind);
      if (editor === view) dialog.close();
      toast('已更新工作区权限');
    } catch (error) {
      if (!isCurrent(view)) return;
      if (editor !== view) toast(error.message);
      // 即便提权被拒绝或连接超时，也重新读取实际等级，避免显示未获批准的选项。
      view.saving = false;
      await sync(view.kind, true, error.message);
    } finally {
      view.saving = false;
      fill(view);
    }
  }

  for (const [kind, button] of Object.entries(buttons)) button.onclick = () => open(kind);
  for (const input of Object.values(fields)) input.onchange = updateChoice;
  save.onclick = apply;
  reload.onclick = () => sync(editor.kind, true);
  $('#permissionCancel').onclick = () => dialog.close();
  dialog.onclose = () => { if (!dialog.open) editor = null; };

  function changed(wid) {
    for (const [kind, view] of Object.entries(current)) {
      if (!view || (wid && view.ids.workspace_id !== wid)) continue;
      if (view.loading) view.refreshPending = true;
      else sync(kind, true);
    }
  }

  function localReason() {
    const view = current.agent;
    if (!view?.data) return view?.error ? '无法确认资源权限' : '正在读取权限';
    return view.data.resource_mode === 'chat' ? '至少需要只读权限' : '';
  }

  return {sync, changed, localReason};
})();
