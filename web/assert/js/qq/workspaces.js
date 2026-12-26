function qqSelectedPeer() {
  return qqPeers.find(peer => peer.sessions.some(s => s.id === qqSelected));
}

function qqRenderTree() {
  const tree = $('#qqTree');
  tree.replaceChildren();
  if (!qqSelectedPeer()) qqSelected = qqPeers[0]?.current || '';
  for (const peer of qqPeers) {
    const group = el('div', 'wsgroup');
    const expanded = !qqCollapsed.has(peer.id);
    const header = el('div', 'wsrow');
    const head = el('button', 't', (expanded ? '▾ ' : '▸ ') + peer.title);
    head.title = peer.path;
    head.setAttribute('aria-expanded', String(expanded));
    head.onclick = () => {
      if (expanded) qqCollapsed.add(peer.id);
      else qqCollapsed.delete(peer.id);
      qqRenderTree();
    };
    const rename = el('button', '', '✎');
    rename.title = '设置聊天显示名';
    rename.setAttribute('aria-label', '设置聊天显示名');
    rename.onclick = async () => {
      const name = await askText({ title: '聊天显示名', value: peer.alias || peer.display_name || '',
        placeholder: '留空使用 QQ 名称', maxlength: 80 });
      if (name === null) return;
      try {
        const r = await api('qq/workspace/name', { method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({workspace_id: peer.id, name}) });
        if (!r.ok) throw new Error(r.error || '保存显示名失败');
        await qqRefreshTree();
      } catch (e) { toast(e.message); }
    };
    const acts = el('span', 'acts');
    const add = el('button', '', '＋');
    add.title = '在此工作区新建会话';
    add.setAttribute('aria-label', '在' + peer.title + '新建会话');
    add.onclick = () => qqSessionCommand(true, peer).catch(e => toast(e.message));
    acts.append(add, rename);
    header.append(head, acts);
    group.append(header);
    if (expanded) {
      const pathLabel = peer.path + (peer.display_name ? '（' + peer.display_name + '）' : '');
      group.append(el('div', 'wspath', pathLabel));
      const sessionsCollapsed = qqSessionCollapsed.has(peer.id);
      const section = el('div', 'session-section');
      section.append(el('span', 'caret', sessionsCollapsed ? '▸ ' : '▾ '),
                     el('span', '', `会话 (${peer.sessions.length})`));
      section.title = sessionsCollapsed ? '展开会话列表' : '收起会话列表';
      section.onclick = () => {
        if (sessionsCollapsed) qqSessionCollapsed.delete(peer.id);
        else qqSessionCollapsed.add(peer.id);
        qqRenderTree();
      };
      group.append(section);
      if (!sessionsCollapsed) for (const session of peer.sessions) {
        const name = session.title + (session.id === peer.current ? '（当前）' : '');
        const row = el('div', 'sessionrow child');
        const select = el('button', 't', name);
        select.title = name;
        row.classList.toggle('on', session.id === qqSelected);
        select.onclick = () => {
          qqSelected = session.id;
          $('#qqChat').replaceChildren();
          qqRenderTree();
          qqLoadHistory().catch(e => qqSetState(e.message, false));
        };
        const actions = el('span', 'acts');
        const edit = el('button', '', '✎');
        edit.title = '重命名会话';
        edit.setAttribute('aria-label', '重命名会话 ' + session.title);
        edit.onclick = () => qqEditSession(peer, session, 'rename').catch(e => toast(e.message));
        actions.append(edit);
        if (session.id !== peer.current) {
          const remove = el('button', '', '×');
          remove.title = '删除会话';
          remove.setAttribute('aria-label', '删除会话 ' + session.title);
          remove.onclick = () => qqEditSession(peer, session, 'delete').catch(e => toast(e.message));
          actions.append(remove);
        }
        row.append(select, actions);
        group.append(row);
      }
    }
    tree.append(group);
  }
  if (!qqPeers.length) tree.append(el('div', 'empty', '收到 QQ 消息后创建工作区'));
  const peer = qqSelectedPeer();
  qqFillModels(peer?.sessions.find(s => s.id === qqSelected));
  $('#btnQqUseSession').disabled = !peer || peer.current === qqSelected;
  $('#qqSessionTitle').textContent = peer
    ? peer.title + ' / ' + peer.sessions.find(s => s.id === qqSelected).title : '选择会话';
  WorkspacePermissions.sync('qq');
}

function qqOnTurn(change) {
  if (!$('#qq').classList.contains('on') || change.session_id !== qqSelected ||
      change.workspace_id !== qqSelectedPeer()?.id) return;
  if (qqHistoryPending) {
    qqHistoryPending.push(change);
    return;
  }
  const live = qqLive;
  if (live && live.id === change.turn_id && change.seq <= live.seq) return;
  if (!live || live.id !== change.turn_id || change.seq !== live.seq + 1 ||
      change.pending_tools || (change.tool && !change.tool.tool_id)) {
    qqLoadHistory().catch(e => qqSetState(e.message, false));
    return;
  }
  const box = $('#qqChat');
  const stick = box.scrollHeight - box.scrollTop - box.clientHeight < 160;
  const out = live.out;
  live.seq = change.seq;
  if (change.context) {
    QQ_CONTEXT_DATA = change.context;
    qqUpdateContextMeter();
  }
  if (change.session_usage) QQ_SESSION_USAGE = change.session_usage;
  if (change.ended) {
    out.pendingBox?.remove();
    flushAgentAnswers(out, true);
    QQ_USAGE = change.usage || null;
    if (QQ_USAGE) attachTurnUsage(out, QQ_USAGE);
    qqShowCodexReasoning(out, change.codex_reasoning);
    out.turn.classList.remove('running');
    out.title.textContent = change.label;
    qqLive = null;
    qqUpdateContextMeter();
    qqRefreshUninjected(change);
  } else if (change.steer) {
    agentDeliverSteer(out, change.steer);
    qqRefreshUninjected(change);
  } else if (change.kind === 'think') {
    const think = agentEnsureThink(out);
    if (change.ts) {
      think.box.dataset.ts = change.ts;
      think.box.querySelector('.agent-step-time').textContent = change.ts;
    }
    const node = agentThinkText(think);
    const follow = think.flow.scrollHeight - think.flow.scrollTop - think.flow.clientHeight < 40;
    node.textContent += change.delta;
    agentUpdateThinkPreview(think);
    if (follow) think.flow.scrollTop = think.flow.scrollHeight;
  } else if (change.kind === 'answer') {
    if (!change.delta) return;
    const answer = agentEnsureAnswer(out, !!change.commentary);
    if (change.ts) answer.body.dataset.time = change.ts;
    if (change.commentary) answer.body.dataset.commentary = '1';
    answer.raw += change.delta;
    answer.body.dataset.raw = answer.raw;
    scheduleStreamMarkdown(answer.body, answer.raw);
  } else if (change.items) {
    agentRenderInjections(out, change.items);
  } else if (change.compaction) {
    renderCompactionProgress(out, change.compaction);
  } else if (change.tool) {
    agentRenderToolStep(out, change.tool);
  }
  if (stick) box.scrollTop = box.scrollHeight;
}

async function qqLoadHistory() {
  const request = ++qqHistoryRequest;
  const peer = qqSelectedPeer();
  const box = $('#qqChat');
  const sid = qqSelected;
  qqHistoryPending = null;
  ++qqInboxRequest;
  if (!peer || box.dataset.session !== sid) {
    if (ACTIVE_POP_ANCHOR === $('#btnQqUninjected')) closePopover();
    qqInbox = [];
    qqRenderInbox();
  }
  if (!peer) return box.replaceChildren();
  // 请求期间的增量可能已经包含在快照里，回放时按轮次和序号去重。
  const pending = [];
  qqHistoryPending = pending;
  let r;
  try {
    r = await api('qq/history?' + new URLSearchParams({
      workspace: peer.id,
      session: sid,
      history_page: '1',
      history_turns: String(QQ_HISTORY_TURNS),
    }));
  } finally {
    if (request === qqHistoryRequest) qqHistoryPending = null;
  }
  if (request !== qqHistoryRequest || sid !== qqSelected) return;
  if (!r.ok) throw new Error(r.error || '会话读取失败');
  const previous = qqLive;
  const sameSession = box.dataset.session === sid;
  const stick = !sameSession || box.scrollHeight - box.scrollTop - box.clientHeight < 160;
  const scroll = box.scrollTop;
  qqLive = null;
  box.dataset.session = sid;
  box.replaceChildren();
  QQ_CONTEXT_DATA = null;
  QQ_USAGE = null;
  QQ_SESSION_USAGE = null;
  const history = Array.isArray(r.history) ? r.history : [];
  const start = r.history_start ?? 0;
  QQ_HISTORY_STATE = {
    id: sid,
    historyStart: start,
    historyTotal: r.history_total ?? history.length,
    historyHasMore: !!r.history_has_more,
    historyOutline: Array.isArray(r.history_outline)
      ? r.history_outline : qqBuildHistoryOutline(history, start),
    historyLoading: false,
    programmaticScroll: false,
  };
  qqRenderHistoryMessages(box, history, start, {
    previous, collectMeta: true, collectLive: true,
  });
  if (!box.querySelector('.msg')) box.append(el('div', 'empty', '暂无消息'));
  qqRefreshHistoryMore(box);
  qqBindHistoryLazy();
  qqUpdateContextMeter();
  qqRefreshUninjected();
  box.scrollTop = stick ? box.scrollHeight : scroll;
  if (typeof positionConversationRail === 'function') positionConversationRail('qq');
  if (typeof renderConversationRail === 'function') renderConversationRail('qq');
  if (typeof updateRailActive === 'function') updateRailActive('qq');
  const last = history.at(-1);
  for (const change of pending) {
    if (change.turn_id === last?.qq_turn_id && change.seq <= last.seq) continue;
    qqOnTurn(change);
    if (qqHistoryPending) break;
  }
}

async function qqRefreshTree(followSession = '') {
  const request = ++qqTreeRequest;
  const nameVersion = qqNameVersion;
  const previous = qqSelected;
  const r = await api('qq/workspaces');
  if (request !== qqTreeRequest) return;
  if (!r.ok) throw new Error(r.error || '工作区读取失败');
  const previousPeer = qqSelectedPeer()?.id;
  qqApplySnapshot(r.workspaces, nameVersion);
  if (followSession && qqSelected === previous) qqSelected = followSession;
  if (!qqSelectedPeer() && previousPeer) {
    qqSelected = qqPeers.find(p => p.id === previousPeer)?.current || '';
  }
  qqRenderTree();
  await qqLoadHistory();
}

async function qqEditSession(peer, session, action) {
  const body = {workspace_id: peer.id, session_id: session.id};
  if (action === 'rename') {
    const title = await askText({title:'重命名会话', value:session.title, maxlength:80});
    if (title === null || title.trim() === session.title) return;
    if (!title.trim()) return toast('会话名称不能为空');
    body.title = title.trim();
  } else {
    if (!(await confirmSessionDelete({workspace:peer.title, name:session.title}))) return;
    body.confirm_workspace = peer.title;
    body.confirm_name = session.title;
  }
  const r = await api('qq/session/' + action, {method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body)});
  await qqRefreshTree();
  if (!r.ok) throw new Error(r.error || '会话更新失败');
}

async function qqSessionCommand(create, peer = qqSelectedPeer()) {
  const nameVersion = qqNameVersion;
  if (!peer) return;
  const index = peer.sessions.findIndex(s => s.id === qqSelected);
  const command = create ? 'new' : String(peer.sessions[index].number || index + 1);
  const r = await api('qq/session', { method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ workspace_id: peer.id, command }) });
  if (!r.ok) return toast(r.error || '会话切换失败');
  ++qqTreeRequest;
  qqApplySnapshot(r.workspaces, nameVersion);
  qqSelected = qqPeers.find(p => p.id === peer.id).current;
  qqCollapsed.delete(peer.id);
  qqRenderTree();
  await qqLoadHistory();
}

function qqConfirmMoveRoot(path) {
  const mask = $('#qqMoveModal');
  if (!mask || !mask.hidden) return Promise.resolve(null);
  $('#qqMoveFrom').textContent = $('#qqRoot').value || '（当前根工作区）';
  $('#qqMoveTo').textContent = path;
  const ok = $('#qqMoveOk');
  const cancel = $('#qqMoveCancel');
  const migrateModes = [...mask.querySelectorAll('input[name="qqMoveMigrate"]')];
  const conflictModes = [...mask.querySelectorAll('input[name="qqMoveMode"]')];
  const keepModes = [...mask.querySelectorAll('input[name="qqMoveKeep"]')];
  const failedModes = [...mask.querySelectorAll('input[name="qqMoveFailed"]')];
  const detail = $('#qqMoveDetail');
  const failedDetail = $('#qqMoveFailedDetail');
  const force = $('#qqMoveForce');
  if (migrateModes.length) migrateModes[0].checked = true;
  if (conflictModes.length) conflictModes[0].checked = true;
  if (keepModes.length) keepModes[0].checked = true;
  if (failedModes.length) failedModes[0].checked = true;
  if (force) force.checked = false;
  const syncMigrateMode = () => {
    const migrating =
      (mask.querySelector('input[name="qqMoveMigrate"]:checked') || {}).value === 'migrate';
    const moving = migrating &&
      (mask.querySelector('input[name="qqMoveKeep"]:checked') || {}).value === 'move';
    if (detail) detail.hidden = !migrating;
    if (failedDetail) failedDetail.hidden = !moving;
    conflictModes.forEach(mode => { mode.disabled = !migrating; });
    keepModes.forEach(mode => { mode.disabled = !migrating; });
    failedModes.forEach(mode => { mode.disabled = !moving; });
  };
  migrateModes.forEach(mode => { mode.onchange = syncMigrateMode; });
  keepModes.forEach(mode => { mode.onchange = syncMigrateMode; });
  syncMigrateMode();
  mask.hidden = false;
  return new Promise(resolve => {
    let done = false;
    const finish = value => {
      if (done) return;
      done = true;
      mask.hidden = true;
      ok.onclick = null;
      cancel.onclick = null;
      mask.onclick = null;
      mask.onkeydown = null;
      resolve(value);
    };
    const selected = () => {
      const migrating =
        (mask.querySelector('input[name="qqMoveMigrate"]:checked') || {}).value === 'migrate';
      const keepValue =
        (mask.querySelector('input[name="qqMoveKeep"]:checked') || {}).value || 'keep';
      const failedValue =
        (mask.querySelector('input[name="qqMoveFailed"]:checked') || {}).value || 'keep';
      return {
        mode: migrating
          ? ((mask.querySelector('input[name="qqMoveMode"]:checked') || {}).value || 'overwrite')
          : 'none',
        force: !!(force && force.checked),
        keep_source: !migrating || keepValue !== 'move',
        keep_failed: !migrating || keepValue === 'keep' || failedValue === 'keep',
      };
    };
    ok.onclick = () => finish(selected());
    cancel.onclick = () => finish(null);
    mask.onclick = e => { if (e.target === mask) finish(null); };
    mask.onkeydown = e => {
      if (e.key === 'Escape') { e.preventDefault(); finish(null); }
      else if (e.key === 'Enter' && !e.isComposing) {
        e.preventDefault();
        finish(document.activeElement === cancel ? null : selected());
      }
    };
    setTimeout(() => ok.focus(), 0);
  });
}

async function qqMoveRoot() {
  $('#btnQqMove').disabled = true;
  try {
    const pick = await api('workspaces/pick', { method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({scope:'qq'}) });
    if (!pick.ok) throw new Error(pick.error || '目录选择失败');
    const path = pick.path;
    if (!path || path === $('#qqRoot').value) return;
    const choice = await qqConfirmMoveRoot(path);
    if (!choice) return;
    const r = await api('qq/root', { method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({path, mode: choice.mode, force: choice.force,
                            keep_source: choice.keep_source,
                            keep_failed: choice.keep_failed}) });
    if (!r.ok) throw new Error(r.error || '移动失败');
    $('#qqRoot').value = r.root;
    await qqRefreshTree();
    const info = r.move || {};
    const failed = Number(info.failed_files) || 0;
    if (choice.mode === 'none') toast('QQ 根工作区路径已切换');
    else if (failed > 0) {
      toast(info.failed_kept
        ? `QQ 根工作区已切换，${failed} 个移动失败的文件保留在旧目录`
        : `QQ 根工作区已切换，已尽量删除 ${failed} 个移动失败的文件`);
    } else if (info.source_left && !choice.keep_source) {
      toast('QQ 根工作区已切换，旧目录部分文件未能删除，已保留');
    } else {
      toast(choice.keep_source ? 'QQ 根工作区已复制并切换' : 'QQ 根工作区已移动');
    }
  } catch (e) {
    toast(e.message);
  } finally {
    $('#btnQqMove').disabled = false;
  }
}
