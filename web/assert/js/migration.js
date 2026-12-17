/* 同一份迁移选项用于预览和执行。后端核对预览摘要，客户端不提交具体文件路径。 */
let MIGRATION_SCAN = null;
let MIGRATION_RUNNING = false;
let MIGRATION_REVIEW = null;
const migrationPartLabels = { training: '训练切词缓存', logs: '历史日志', detection: '检测结果' };

function migrationFmtBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024 * 1024) return (n / (1024 * 1024 * 1024)).toFixed(2) + ' GB';
  if (n >= 1024 * 1024) return (n / (1024 * 1024)).toFixed(1) + ' MB';
  if (n >= 1024) return (n / 1024).toFixed(1) + ' KB';
  return n + ' B';
}


function migrationRuleBox(label) {
  return `<div class="mig-rule">
    <span>${label}</span>
    <label>方式<select data-rule="mode">
      <option value="copy">复制 · 保留来源</option><option value="move">移动 · 成功后删除来源</option>
    </select></label>
    <label>冲突<select data-rule="conflict">
      <option value="skip">跳过</option><option value="overwrite">覆盖</option>
    </select></label>
    <label hidden>失败或跳过<select data-rule="failed">
      <option value="keep">保留源文件</option><option value="delete">删除源文件</option>
    </select></label>
  </div>`;
}

function migrationCard(row) {
  const isWorkspace = row.key.startsWith('agent_') || row.key === 'qq';
  const isSession = isWorkspace || row.key === 'chat';
  const summary = [];
  if (row.workspaces) summary.push(row.workspaces + ' 个工作区');
  if (isSession) summary.push(row.sessions + ' 个会话');
  summary.push(row.count + ' 个文件', migrationFmtBytes(row.bytes));
  const label = row.key === 'agent_nondefault' ? '非默认工作区' : row.label;
  const stat = row.error ? esc(row.error) : row.exists ? summary.join(' · ') :
    row.incomplete ? `已跳过 ${row.incomplete} 组不完整的训练缓存` : '没有可迁移数据';
  const selected = row.exists && row.default;
  let extra = '';
  if (row.key === 'cache') {
    extra = '<div class="mig-parts">' + Object.entries(row.parts).map(([key, part], index) =>
      `<label><input type="checkbox" data-part="${key}" ${!index ? 'checked' : ''}>
      ${migrationPartLabels[key]} · ${migrationFmtBytes(part.bytes)}</label>`).join('') + '</div>';
    if (row.incomplete) extra += `<small>不完整的 ${row.incomplete} 组训练缓存已排除</small>`;
  }
  if (row.source) {
    extra += `<div class="mig-path">来源　${esc(row.source)}<br>目标　${esc(row.target)}</div>`;
    if (row.shared) extra += '<small>两端共用根目录，文件保持原样。</small>';
    else if (row.workspace_files) {
      extra += `<label class="mig-files"><input type="checkbox" data-include-files ${row.key === 'qq' ? 'checked' : ''}>
        同时迁移工作区文件 · ${row.workspace_files} 个 · ${migrationFmtBytes(row.workspace_bytes)}</label>
        ${migrationRuleBox('工作区文件')}`;
    } else if (!row.note) extra += '<small>工作区内没有可迁移文件。</small>';
  }
  if (row.key === 'agent_nondefault') extra += '<small>保留原路径和名称，不访问项目目录中的实际文件。</small>';
  if (row.key === 'config') extra += '<small>包含 API、CLI 模型设置、Ollama、MCP、QQ、RAG 和缓存策略。自动清理策略从下次普通启动起生效。</small>';
  if (row.note) extra += `<small>${esc(row.note)}</small>`;
  return `<div class="migrationcat${row.exists ? '' : ' disabled'}" data-key="${row.key}">
    <label class="mig-head"><input type="checkbox" data-migcat ${selected ? 'checked' : ''} ${row.exists ? '' : 'disabled'}>
      <b class="migrationcatlabel">${esc(label)}</b><span class="migrationcatstat">${stat}</span></label>
    <div class="mig-content" ${selected ? '' : 'hidden'}>
      ${migrationRuleBox(isWorkspace ? '会话与登记信息' : isSession ? '会话及附件' : '文件')}
      ${extra}
    </div>
  </div>`;
}

function migrationRenderCategories(scan) {
  const box = $('#migrationCats');
  box.hidden = !scan;
  if (!scan) { box.replaceChildren(); return; }
  box.innerHTML = scan.categories.map(row => {
    if (row.key === 'agent_nondefault') return '<div class="mig-agent"><strong>Agent</strong>' + migrationCard(row);
    if (row.key === 'agent_default') return migrationCard(row) + '</div>';
    return migrationCard(row);
  }).join('');
}

function migrationSettings(box) {
  const mode = box.querySelector('[data-rule="mode"]').value;
  return { mode, conflict: box.querySelector('[data-rule="conflict"]').value,
    failed: mode === 'move' ? box.querySelector('[data-rule="failed"]').value : 'keep' };
}

function migrationOptions() {
  const options = {};
  for (const card of document.querySelectorAll('#migrationCats [data-key]')) {
    if (!card.querySelector('[data-migcat]').checked) continue;
    const key = card.dataset.key;
    const rules = card.querySelectorAll('.mig-rule');
    const policy = migrationSettings(rules[0]);
    if (card.querySelector('[data-include-files]')?.checked) policy.files = migrationSettings(rules[1]);
    if (key === 'cache') {
      policy.include = [...card.querySelectorAll('[data-part]:checked')].map(el => el.dataset.part);
    }
    options[key] = policy;
  }
  return options;
}

function migrationRefreshButtons() {
  const busy = MIGRATION_RUNNING;
  for (const el of document.querySelectorAll('#migration > .row input, #migration > .row button, #migration .migrationmodes select')) {
    el.disabled = busy;
  }
  $('#migrationCats').inert = busy;
  for (const card of document.querySelectorAll('#migrationCats [data-key]')) {
    card.querySelector('.mig-content').hidden = !card.querySelector('[data-migcat]').checked;
    card.querySelectorAll('.mig-rule').forEach((rule, i) => {
      if (i) rule.hidden = !card.querySelector('[data-include-files]').checked;
      const move = rule.querySelector('[data-rule="mode"]').value === 'move';
      const failed = rule.querySelector('[data-rule="failed"]');
      failed.parentElement.hidden = !move;
      if (!move) failed.value = 'keep';
      rule.classList.toggle('mig-danger', move && failed.value === 'delete');
    });
  }
  const options = migrationOptions();
  const count = Object.keys(options).length;
  const ready = MIGRATION_SCAN && count && options.cache?.include.length !== 0;
  $('#btnMigrationRun').disabled = busy || !ready;
  $('#migrationApply').disabled = busy || !count;
  if (!busy) $('#migrationHint').textContent = options.cache?.include.length === 0
    ? '请选择训练缓存、历史日志或检测结果。'
    : '会话包含附件、媒体和恢复记录。只处理选中的数据，迁移前请退出来源程序。';
}

function migrationResetScan() {
  MIGRATION_SCAN = null;
  migrationRenderCategories(null);
  $('#migrationState').textContent = '请扫描来源工程';
  migrationRefreshButtons();
}

async function migrationBrowse() {
  if (MIGRATION_RUNNING) return;
  const btn = $('#btnMigrationBrowse');
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = '选择中…';
  try {
    const r = await api('workspaces/pick', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scope: 'migration' }),
    });
    if (!r.ok) throw new Error(r.error || '目录选择失败');
    if (r.path) {
      $('#migrationOldPath').value = r.path;
      migrationResetScan();
    }
  } catch (e) {
    toast(e.message || '目录选择失败');
  } finally {
    btn.textContent = old;
    migrationRefreshButtons();
  }
}


async function migrationRequest(action, data) {
  const response = await api('migrate/' + action, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
  });
  if (!response.ok) throw new Error(response.error || '迁移操作失败');
  return response;
}

async function migrationScan() {
  if (MIGRATION_RUNNING) return;
  const path = $('#migrationOldPath').value.trim();
  if (!path) return toast('请选择来源工程根目录');
  migrationResetScan();
  MIGRATION_RUNNING = true;
  migrationRefreshButtons();
  $('#migrationState').textContent = '正在扫描…';
  try {
    const report = await migrationRequest('scan', {path});
    MIGRATION_SCAN = report;
    migrationRenderCategories(report);
    const bytes = report.categories.reduce((sum, row) => sum + row.bytes, 0);
    const layout = report.schema === 'legacy' ? '旧版平铺数据 → 当前结构' : '存储版本 ' + report.schema;
    $('#migrationState').textContent = `${report.version} · ${layout} · ${migrationFmtBytes(bytes)}`;
  } catch (error) {
    $('#migrationState').textContent = error.message;
  } finally {
    MIGRATION_RUNNING = false;
    migrationRefreshButtons();
  }
}

function migrationShowRestart() {
  const mask = $('#restartMask');
  if (!mask) return;
  document.body.classList.add('restart-locked');
  document.querySelectorAll('button,input,select,textarea,a').forEach(el => {
    if (el.closest('#restartMask')) return;
    if ('disabled' in el) el.disabled = true;
    el.setAttribute('tabindex', '-1');
  });
  const allowRefresh = e => e.key === 'F5' ||
    ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === 'r');
  document.addEventListener('keydown', e => {
    if (allowRefresh(e)) return;
    e.preventDefault();
    e.stopPropagation();
  }, true);
  mask.hidden = false;
  const card = mask.querySelector('.restart-card');
  if (card) card.focus();
}

function migrationDescribe(rule) {
  return [rule.mode === 'move' ? '移动' : '复制', rule.conflict === 'skip' ? '跳过冲突' : '覆盖冲突',
    rule.mode === 'move' ? (rule.failed === 'delete' ? '删除失败和跳过的源文件' : '保留失败和跳过的源文件') : '保留来源'].join(' · ');
}

async function migrationPreview() {
  if (MIGRATION_RUNNING || !MIGRATION_SCAN) return;
  const request = { path: MIGRATION_SCAN.old_root, options: migrationOptions() };
  MIGRATION_RUNNING = true;
  migrationRefreshButtons();
  $('#migrationHint').textContent = '正在核对文件、冲突和磁盘空间…';
  try {
    const report = await migrationRequest('preview', request);
    const rules = Object.values(request.options).flatMap(o => o.files ? [o, o.files] : [o]);
    const discard = rules.some(rule => rule.failed === 'delete');
    const move = rules.some(rule => rule.mode === 'move');
    const confirm = discard ? '删除' : move ? '移动' : '迁移';
    const rows = report.categories.map(row => {
      const opt = request.options[row.key];
      const places = opt.files ? `<div class="mig-path">${esc(row.source)} → ${esc(row.target)}</div>
        工作区文件 · ${migrationDescribe(opt.files)}<br>` : '';
      return `<div class="mig-preview-row"><b>${esc(row.label)}</b> · ${migrationDescribe(opt)}<br>
        ${places}预计复制 ${migrationFmtBytes(row.copy_bytes)} · 冲突 ${row.conflicts} 组 · 跳过 ${row.skipped} 组
        ${row.remove ? ' · 成功后删除来源 ' + row.remove + ' 个' : ''}
        ${row.discard ? ' · 即使跳过也删除来源 ' + row.discard + ' 个' : ''}</div>`;
    }).join('');
    $('#migrationPreview').innerHTML = `<div class="mig-path">来源　${esc(request.path)}</div>${rows}
      <p>覆盖前会备份当前数据，模型、语料和缓存除外。请确保来源程序已退出，迁移完成后当前后端将自动重启。</p>
      ${move ? '<p class="mig-warning">移动会删除已成功迁入的源文件，并更新来源工程的关联记录。源文件无法通过目标备份恢复。</p>' : ''}
      ${discard ? '<p class="mig-warning">已选择删除失败或跳过的源文件。这些文件可能没有其他副本，删除后无法恢复。</p>' : ''}`;
    MIGRATION_REVIEW = { ...request, revision: report.revision, confirm };
    $('#migrationPrompt').textContent = `输入“${confirm}”确认以上操作`;
    $('#migrationConfirm').value = '';
    $('#migrationSubmit').disabled = true;
    $('#migrationSubmit').className = move ? 'danger' : 'primary';
    $('#migrationReview').showModal();
    $('#migrationConfirm').focus();
  } catch (e) {
    $('#migrationState').textContent = e.message;
  } finally {
    MIGRATION_RUNNING = false;
    migrationRefreshButtons();
  }
}

async function migrationRun(event) {
  event.preventDefault();
  const request = MIGRATION_REVIEW;
  if (!request || MIGRATION_RUNNING || $('#migrationConfirm').value.trim() !== request.confirm) return;
  $('#migrationReview').close();
  MIGRATION_REVIEW = null;
  MIGRATION_RUNNING = true;
  migrationRefreshButtons();
  $('#migrationState').textContent = '正在迁移…';
  $('#migrationHint').textContent = '正在备份、复制并校验，请勿关闭程序。';
  try {
    const r = await migrationRequest('run', request);
    const summary = `已写入 ${r.total_files} 个文件（${migrationFmtBytes(r.total_bytes)}），删除来源 ${r.total_deleted} 个。`;
    const lines = r.categories.map(row =>
      `${row.label}　写入 ${row.written} · 跳过 ${row.skipped} 组 · 失败 ${row.failed} 组 · 已删除 ${row.deleted} · 删除失败 ${row.delete_failed}`);
    if (r.backup_dir) lines.push('备份目录　' + r.backup_dir);
    if (r.issue_count) lines.push(`共 ${r.issue_count} 个问题`, ...r.issues);
    $('#restartTitle').textContent = r.issue_count ? '迁移存在未完成项，后端正在重启' : '迁移完成，后端正在重启';
    $('#restartDesc').textContent = [summary, ...lines, '请等后端重启后刷新页面。'].join('\n');
    $('#migrationState').textContent = summary;
    migrationShowRestart();
  } catch (error) {
    MIGRATION_RUNNING = false;
    migrationResetScan();
    $('#migrationState').textContent = '迁移未完成，请重新扫描';
    $('#migrationHint').textContent = error.message;
  }
}

$('#migrationOldPath').addEventListener('input', migrationResetScan);
$('#migrationOldPath').addEventListener('keydown', e => { if (e.key === 'Enter') migrationScan(); });
$('#btnMigrationBrowse').onclick = migrationBrowse;
$('#btnMigrationScan').onclick = migrationScan;
$('#btnMigrationRun').onclick = migrationPreview;
$('#migrationCats').addEventListener('change', migrationRefreshButtons);
$('#migrationApply').onclick = () => {
  for (const card of document.querySelectorAll('#migrationCats [data-key]')) {
    if (!card.querySelector('[data-migcat]').checked) continue;
    for (const rule of card.querySelectorAll('.mig-rule:not([hidden])')) {
      rule.querySelector('[data-rule="mode"]').value = $('#migrationMode').value;
      rule.querySelector('[data-rule="conflict"]').value = $('#migrationConflict').value;
      rule.querySelector('[data-rule="failed"]').value = 'keep';
    }
  }
  migrationRefreshButtons();
};
$('#migrationCancel').onclick = () => $('#migrationReview').close();
$('#migrationConfirm').oninput = event => {
  $('#migrationSubmit').disabled = event.target.value.trim() !== MIGRATION_REVIEW?.confirm;
};
$('#migrationConfirmForm').onsubmit = migrationRun;
migrationRefreshButtons();
