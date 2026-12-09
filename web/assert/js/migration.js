/* 数据迁移页：扫描旧版应用目录、勾选分类、二次确认后迁移。
   后端接口：POST /api/migrate/scan、POST /api/migrate/run。 */
let MIGRATION_SCAN = null;       // 最近一次扫描结果
let MIGRATION_RUNNING = false;   // 迁移进行中：禁用路径输入和所有操作按钮

function migrationFmtBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024 * 1024) return (n / (1024 * 1024 * 1024)).toFixed(2) + ' GB';
  if (n >= 1024 * 1024) return (n / (1024 * 1024)).toFixed(1) + ' MB';
  if (n >= 1024) return (n / 1024).toFixed(1) + ' KB';
  return n + ' B';
}

function migrationCheckedKeys() {
  return [...document.querySelectorAll('#migrationCats input[data-migcat]:checked')]
    .map(el => el.dataset.migcat);
}

function migrationSyncDefaultOptions() {
  const box = $('#migrationDefaultOpts');
  if (!box) return;
  const enabled = migrationCheckedKeys().includes('agent_default_files');
  box.hidden = !enabled;
  const keepSource = $('#migrationKeepDefaultSource');
  const keepFailed = $('#migrationKeepDefaultFailed');
  if (keepSource) keepSource.disabled = !enabled;
  if (keepFailed) {
    keepFailed.disabled = !enabled || !!(keepSource && keepSource.checked);
  }
}

function migrationConflictMode() {
  const el = document.querySelector('input[name="migrationConflict"]:checked');
  return el ? el.value : 'overwrite';
}

function migrationRefreshButtons() {
  migrationSyncDefaultOptions();
  const hasScan = !!MIGRATION_SCAN;
  const selected = migrationCheckedKeys();
  const setDisabled = (sel, value) => { const el = $(sel); if (el) el.disabled = value; };
  setDisabled('#migrationOldPath', MIGRATION_RUNNING);
  setDisabled('#btnMigrationBrowse', MIGRATION_RUNNING);
  setDisabled('#btnMigrationScan', MIGRATION_RUNNING);
  setDisabled('#btnMigrationRun', MIGRATION_RUNNING || !hasScan || !selected.length);
  if (MIGRATION_RUNNING) return;
  const hint = $('#migrationHint');
  if (!hint) return;
  if (!hasScan) hint.textContent = '先选择旧版应用目录并扫描。';
  else if (!selected.length) hint.textContent = '至少勾选一个迁移分类。';
  else hint.textContent =
    `已选择 ${selected.length} 类，同名文件按「${migrationConflictMode() === 'overwrite' ? '覆盖' : '跳过'}」处理；点击「开始迁移」后需要输入“迁移”确认。`;
}

function migrationResetScan() {
  MIGRATION_SCAN = null;
  const box = $('#migrationCats');
  if (box) { box.hidden = true; box.innerHTML = ''; }
  const result = $('#migrationResult');
  if (result) { result.hidden = true; result.innerHTML = ''; }
  const state = $('#migrationState');
  if (state) state.textContent = '';
  migrationRefreshButtons();
}

function migrationRenderCategories(scan) {
  const box = $('#migrationCats');
  if (!box) return;
  if (!scan || !Array.isArray(scan.categories)) {
    box.hidden = true;
    box.innerHTML = '';
    migrationRefreshButtons();
    return;
  }
  box.hidden = false;
  box.innerHTML = scan.categories.map((cat, index) => {
    const exists = !!cat.exists;
    const checked = exists && !!cat.default;
    const tag = cat.large ? '<span class="migrationtag">体积大，可选</span>' : '';
    const count = Number(cat.count) || 0;
    const stat = exists
      ? `<span class="migrationcatstat">${count} 个文件 · ${migrationFmtBytes(cat.bytes)}</span>`
      : '<span class="migrationcatmissing">旧版目录中未找到</span>';
    return `<label class="migrationcat${exists ? '' : ' disabled'}">
      <input type="checkbox" data-migcat="${esc(String(cat.key || ''))}"
             ${checked ? 'checked' : ''} ${exists ? '' : 'disabled'}>
      <span class="migrationcatbody">
        <span class="migrationcatlabel">${esc(String(cat.label || cat.key || ''))}${tag}</span>
        <span class="migrationcatpath">${esc(String(cat.path || ''))}</span>
      </span>
      ${stat}
    </label>`;
  }).join('');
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

async function migrationScan() {
  if (MIGRATION_RUNNING) return;
  const path = ($('#migrationOldPath').value || '').trim();
  if (!path) return toast('请先选择旧版应用根目录');
  const state = $('#migrationState');
  const result = $('#migrationResult');
  if (result) { result.hidden = true; result.innerHTML = ''; }
  MIGRATION_SCAN = null;
  $('#btnMigrationScan').disabled = true;
  $('#btnMigrationRun').disabled = true;
  state.textContent = '正在扫描…';
  try {
    const r = await api('migrate/scan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    if (!r.ok) throw new Error(r.error || '扫描失败');
    MIGRATION_SCAN = r;
    migrationRenderCategories(r);
    const categories = Array.isArray(r.categories) ? r.categories : [];
    const available = categories.filter(cat => cat.exists);
    const files = available.reduce((sum, cat) => sum + (Number(cat.count) || 0), 0);
    const bytes = available.reduce((sum, cat) => sum + (Number(cat.bytes) || 0), 0);
    state.textContent = available.length
      ? `扫描完成：可迁移 ${available.length} 类，共 ${files} 个文件，${migrationFmtBytes(bytes)}`
      : '扫描完成：没有找到可迁移数据';
    if (!available.length) {
      $('#migrationHint').textContent =
        '旧版目录里没有白名单内的数据，请确认选择的是旧版应用根目录。';
    }
  } catch (e) {
    MIGRATION_SCAN = null;
    migrationRenderCategories(null);
    state.textContent = '扫描失败';
    toast(e.message || '扫描失败');
  } finally {
    $('#btnMigrationScan').disabled = false;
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

function migrationRenderResult(r) {
  const box = $('#migrationResult');
  if (!box) return;
  const categories = (Array.isArray(r.categories) ? r.categories : []).map(cat => {
    const skipped = Number(cat.skipped)
      ? ` · 跳过 ${cat.skipped} 个已存在文件` : '';
    const note = cat.note
      ? `<div class="migrationsumnote">${esc(String(cat.note))}</div>` : '';
    const label = esc(String(cat.label || cat.key || ''));
    const stat = `${Number(cat.files) || 0} 个文件 · ` +
                 `${migrationFmtBytes(cat.bytes)}${skipped}`;
    return `<div class="migrationsum">
      <span class="migrationsumlabel">${label}</span>
      <span class="migrationsumstat">${stat}</span>
      ${note}
    </div>`;
  }).join('');
  const backup = r.backup_dir
    ? `<div class="migrationbackup">迁移前备份目录：<code>${esc(String(r.backup_dir))}</code></div>`
    : '<div class="migrationbackup">当前没有需要覆盖的数据，未生成备份。</div>';
  const defaultInfo = r.default_workspace
    ? `<div class="migrationbackup">默认工作区：<code>${esc(String(r.default_workspace.source || ''))}</code>` +
      ` → <code>${esc(String(r.default_workspace.target || ''))}</code></div>`
    : '';
  const summary = `迁移完成：共 ${Number(r.total_files) || 0} 个文件，` +
                  `${migrationFmtBytes(r.total_bytes)}。`;
  box.innerHTML = `
    <div class="migrationok">${summary}</div>
    ${defaultInfo}
    ${backup}
    <div class="migrationrestart">${r.restarting
      ? '后端正在自动重启。请等待服务器重启完成，再手动刷新页面或重新打开浏览器。'
      : '请重启 WebUI 后使用迁移后的数据。'}</div>
    <div class="migrationstats">${categories}</div>`;
  box.hidden = false;
}

async function migrationRun() {
  if (MIGRATION_RUNNING) return;
  const scan = MIGRATION_SCAN;
  if (!scan) return toast('请先扫描旧版应用目录');
  const categories = migrationCheckedKeys();
  if (!categories.length) return toast('至少选择一个迁移分类');
  const path = ($('#migrationOldPath').value || '').trim() || scan.old_root || '';
  const conflict = migrationConflictMode();
  const keepDefaultSource = !!($('#migrationKeepDefaultSource') || {}).checked;
  const keepDefaultFailed = !!($('#migrationKeepDefaultFailed') || {}).checked;
  const hasLarge = categories.includes('model') || categories.includes('res')
    || categories.includes('cache');
  const message = '将把旧版应用的所选数据迁移到当前 WebUI 目录；'
    + `同名文件将按「${conflict === 'overwrite' ? '覆盖' : '跳过'}」处理。`
    + '迁移前会备份当前将被覆盖的数据'
    + (hasLarge ? '，模型/语料/缓存体积大且不参与备份' : '')
    + '。迁移完成后需要重启 WebUI。请输入“迁移”确认。';
  const answer = await askText({
    title: '确认数据迁移',
    message,
    placeholder: '输入“迁移”以开始',
    confirmText: '开始迁移',
  });
  if (answer === null) return;
  if (answer.trim() !== '迁移') return toast('未输入“迁移”，已取消迁移');

  const state = $('#migrationState');
  const result = $('#migrationResult');
  if (result) { result.hidden = true; result.innerHTML = ''; }
  if (state) state.textContent = '迁移中…';
  $('#migrationHint').textContent =
    '正在复制数据，大批量文件可能需要较长时间，请勿关闭页面。';
  MIGRATION_RUNNING = true;
  migrationRefreshButtons();
  let hintText = '';
  try {
    const r = await api('migrate/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        path, categories,
        overwrite: conflict === 'overwrite',
        keep_default_source: keepDefaultSource,
        keep_default_failed: keepDefaultFailed,
      }),
    });
    if (!r.ok) throw new Error(r.error || '迁移失败');
    if (state) state.textContent = '迁移完成';
    migrationRenderResult(r);
    if (r.restarting) {
      hintText = '迁移完成，后端正在重启；请重新打开浏览器或刷新网页。';
      migrationShowRestart();
    } else {
      hintText = '迁移已完成。';
    }
  } catch (e) {
    if (state) state.textContent = '迁移失败';
    hintText = '迁移失败：' + (e.message || '未知错误');
    toast(e.message || '迁移失败');
  } finally {
    MIGRATION_RUNNING = false;
    migrationRefreshButtons();
    if (hintText) $('#migrationHint').textContent = hintText;
  }
}

if ($('#migrationOldPath')) {
  $('#migrationOldPath').addEventListener('input', () => {
    if (MIGRATION_RUNNING || !MIGRATION_SCAN) return;
    migrationResetScan();
  });
  $('#migrationOldPath').addEventListener('keydown', e => {
    if (e.key === 'Enter') {
      e.preventDefault();
      migrationScan();
    }
  });
  $('#btnMigrationBrowse').onclick = migrationBrowse;
  $('#btnMigrationScan').onclick = migrationScan;
  $('#btnMigrationRun').onclick = migrationRun;
  $('#migrationCats').addEventListener('change', migrationRefreshButtons);
  document.querySelectorAll('input[name="migrationConflict"]').forEach(el => {
    el.addEventListener('change', migrationRefreshButtons);
  });
  ['#migrationKeepDefaultSource', '#migrationKeepDefaultFailed'].forEach(sel => {
    const el = $(sel);
    if (el) el.addEventListener('change', migrationRefreshButtons);
  });
  migrationRefreshButtons();
}
