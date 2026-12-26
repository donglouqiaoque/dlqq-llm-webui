function qqFormConfig() {
  return {
    app_id_env: ($('#qqAppIdEnv') ? $('#qqAppIdEnv').value.trim() : 'QQ_BOT_APP_ID'),
    app_secret_env: ($('#qqAppSecretEnv') ? $('#qqAppSecretEnv').value.trim() : 'QQ_BOT_APP_SECRET'),
  };
}

async function qqLoadConfig() {
  try {
    const r = await api('qq/config');
    if (!r.ok) return;
    QQ_CFG = r.config || {};
    qqModels = (r.models || []).filter(m => m && m.tool_use !== 'none');
    qqRenderDefaultModel();
    $('#qqRoot').value = r.root;
    await qqRefreshTree();
    if ($('#qqAppIdEnv')) $('#qqAppIdEnv').value = QQ_CFG.app_id_env || 'QQ_BOT_APP_ID';
    if ($('#qqAppSecretEnv')) $('#qqAppSecretEnv').value = QQ_CFG.app_secret_env || 'QQ_BOT_APP_SECRET';
    qqRenderStatus(r.status);
    await qqLoadLogs();
  } catch (e) {
    qqSetState('读取配置失败', false);
  }
}

async function qqSaveConfig() {
  const cfg = qqFormConfig();
  try {
    const r = await api('qq/config', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(cfg),
    });
    if (!r.ok) return toast('保存 QQ 配置失败：' + (r.error || '未知错误'));
    QQ_CFG = r.config || cfg;
    qqRenderStatus(r.status);
    toast('QQ 配置已保存');
  } catch (e) {
    toast('保存 QQ 配置失败：' + e.message);
  }
}

async function qqStart() {
  const cfg = qqFormConfig();
  if ($('#btnQqStart')) $('#btnQqStart').disabled = true;
  qqSetState('启动中…', null);
  try {
    const r = await api('qq/start', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: cfg }),
    });
    if (!r.ok) {
      qqSetState('启动失败', false);
      return toast(r.error || 'QQ 服务启动失败');
    }
    qqRenderStatus(r.status);
    toast('QQ 服务已启动');
  } catch (e) {
    qqSetState('启动失败', false);
    toast('QQ 服务启动失败：' + e.message);
  } finally {
    if (!QQ_RUNNING && $('#btnQqStart')) $('#btnQqStart').disabled = false;
  }
}

async function qqStop() {
  try {
    const r = await api('qq/stop', { method: 'POST' });
    if (r.ok) {
      qqRenderStatus(r.status);
      toast('QQ 服务已停止');
    }
  } catch (e) {
    toast('停止 QQ 服务失败：' + e.message);
  }
}

async function qqClear() {
  try {
    await api('qq/logs/clear', { method: 'POST' });
    QQ_LAST_ID = 0;
    if ($('#qqLog')) $('#qqLog').textContent = '';
  } catch (e) {
    toast('清空 QQ 日志失败：' + e.message);
  }
}

async function qqActivate() {
  const previous = qqSelected;
  qqSetPane(QQ_PANE);
  await qqLoadConfig();
  if (previous && previous === qqSelected) WorkspacePermissions.sync('qq', true);
  if (typeof positionConversationRail === 'function') positionConversationRail('qq');
  if (typeof updateRailActive === 'function') updateRailActive('qq');
}

if ($('#btnQqStart')) {
  $('#btnQqUninjected').onclick = qqOpenInbox;
  $('#btnQqModel').onclick = qqOpenModelMenu;
  $('#btnQqAllowedModels').onclick = qqOpenAllowedModelsMenu;
  $('#btnQqUseSession').onclick = () => qqSessionCommand(false).catch(e => toast(e.message));
  $('#btnQqDefaultModel').onclick = qqOpenDefaultModelMenu;
  $('#btnQqMove').onclick = qqMoveRoot;
  $('#btnQqStart').addEventListener('click', qqStart);
  $('#btnQqStop').addEventListener('click', qqStop);
  $('#btnQqSave').addEventListener('click', qqSaveConfig);
  $('#btnQqClear').addEventListener('click', qqClear);
  document.querySelectorAll('.subtabs button[data-qq-pane]').forEach(btn => {
    btn.addEventListener('click', () => qqSetPane(btn.dataset.qqPane));
  });
}
