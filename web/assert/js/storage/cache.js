/* 只向服务端提交分类和扫描摘要，路径始终由服务端决定。 */
let cacheBusy = false;
function cacheBytes(n) {
  const i = Math.max(0, Math.min(4, Math.floor(Math.log2(n || 1) / 10)));
  return (n / 1024 ** i).toFixed(i ? 2 : 0) + ' ' + ['B', 'KiB', 'MiB', 'GiB', 'TiB'][i];
}

function cacheConfirm(key, title, plan) {
  const dialog = $('#cacheConfirm');
  dialog.returnValue = '';
  $('#cacheConfirmText').textContent =
    `将清理「${title}」中的 ${plan.files} 个文件，预计释放 ${cacheBytes(plan.bytes)}。此操作无法撤销。`;
  dialog.onclose = () => {
    if (dialog.returnValue === 'clean') cacheRefresh({ action: key, revision: plan.revision });
  };
  dialog.showModal();
}

function renderCache(report) {
  const groups = $('#cacheGroups'), bar = $('#cacheTrack'), training = $('#cacheTraining');
  groups.replaceChildren();
  bar.replaceChildren();
  training.replaceChildren();
  const total = report.groups.reduce((n, item) => n + item.bytes, 0);
  $('#cacheSize').textContent = cacheBytes(total);
  $('#cacheCount').textContent = report.groups.reduce((n, item) => n + item.files, 0) + ' 个文件';
  const colors = ['#548dff', '#3ab499', '#a18bfa', '#e8ad5a', '#57bcdc', '#ce82c1',
                  '#8596b4', '#de896e', '#88b667', '#98a5b9'];
  function row(key, title, detail, size, color, fallback) {
    const line = el('div', 'cache-entry');
    const dot = el('i');
    dot.style.backgroundColor = color;
    const action = el('div', 'cache-action');
    const plan = report.actions[key];
    if (plan) {
      const btn = el('button', '', '清理 ' + cacheBytes(plan.bytes));
      btn.type = 'button';
      btn.onclick = () => cacheConfirm(key, title, plan);
      action.append(btn);
    } else action.textContent = fallback;
    line.append(dot, el('span', 'cache-name', title), el('span', 'cache-detail', detail),
                el('span', 'cache-value', cacheBytes(size)), action);
    return line;
  }
  report.groups.forEach((item, i) => {
    if (item.bytes) {
      const segment = el('span');
      segment.style.flex = String(item.bytes / total);
      segment.style.backgroundColor = colors[i];
      segment.title = item.label + ' · ' + cacheBytes(item.bytes);
      bar.append(segment);
    }
    const fallback = item.key === 'training' && report.busy ? '训练中' :
      ['training', 'temp', 'logs', 'detection'].includes(item.key) ? '无待清理文件' : '保留';
    groups.append(row(item.key, item.label, item.files + ' 个文件', item.bytes, colors[i], fallback));
  });
  $('#cacheTrainingStatus').textContent = report.busy ? '训练中，暂停清理' : report.training.length + ' 组';
  report.training.forEach(item => {
    const state = item.incomplete ? '文件不成对' : item.due ? '已达清理条件' : '完整';
    const when = new Date(item.last * 1000).toLocaleString();
    training.append(row('train-' + item.tag, item.tag, state + ' · ' + when, item.bytes,
                        item.incomplete ? 'var(--warn)' : 'var(--accent)', '训练中'));
  });
  const fields = $('#cachePolicy').elements;
  for (const [key, value] of Object.entries(report.policy)) {
    if (key === 'auto') fields[key].checked = value;
    else fields[key].value = value;
  }
  const issues = report.issues;
  $('#cacheIssues').textContent =
    `不完整训练缓存 ${issues.incomplete} 组 · 草稿目录 ${issues.drafts} 个 · 缺少会话信息的媒体目录 ${issues.orphan_media} 个 · 未迁移旧会话 ${issues.legacy} 个。草稿和会话相关文件仅报告，不自动删除。`;
}

async function cacheRefresh(request) {
  if (cacheBusy) return;
  cacheBusy = true;
  const box = $('#cache'), status = $('#cacheStatus');
  const controls = box.querySelectorAll('button, input');
  controls.forEach(control => { control.disabled = true; });
  status.textContent = !request ? '扫描中…' : request.action === 'policy' ? '正在保存…' : '正在清理…';
  try {
    const report = await api('cache', request ? {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(request),
    } : undefined);
    if (!report.ok) throw new Error(report.error || '缓存操作失败');
    renderCache(report);
    status.textContent = report.result
      ? `已释放 ${cacheBytes(report.result.freed)}，清理 ${report.result.removed} 个，跳过 ${report.result.skipped} 个`
      : request ? '保留策略已保存' : '已更新 · ' + new Date().toLocaleTimeString();
  } catch (e) {
    status.textContent = e.message;
  } finally {
    cacheBusy = false;
    controls.forEach(control => { control.disabled = false; });
  }
}
$('#cacheRefresh').onclick = () => cacheRefresh();
$('#cachePolicy').onsubmit = event => {
  event.preventDefault();
  const fields = event.currentTarget.elements;
  const policy = { auto: fields.auto.checked };
  for (const key of ['training_days', 'training_gib', 'log_keep', 'temp_days']) {
    policy[key] = fields[key].valueAsNumber;
  }
  cacheRefresh({ action: 'policy', policy });
};
