async function signOne(mode, file) {
  $('#signState').textContent = '执行中…';
  const r = await api('sign', { method:'POST', headers:{'Content-Type':'application/json'},
                                body: JSON.stringify({ mode, file }) });
  $('#signState').textContent = r.ok ? '完成' : '失败';
  $('#signOut').textContent = (r.out || '') + (r.err ? '\n[stderr]\n' + r.err : '');
  await loadModels();            // 重新拉一次，签名状态才会更新
  renderSignList();
}
function renderSignList() {
  const box = $('#sigList');
  if (!MODELS.length) {
    box.innerHTML = '<div class="empty">model\\ 下还没有标准模型目录</div>';
    return;
  }
  box.innerHTML = MODELS.map(m => `
    <div class="sigrow">
      <div class="name">${esc(m.path)}
        <div class="muted">${m.size_mb} MB · ${m.mtime}</div>
      </div>
      <span class="state ${m.signed ? 'ok' : 'no'}">${m.signed ? '数字签名已生成' : '数字签名未生成'}</span>
      ${m.signed
        ? `<button data-sign="verify" data-file="${m.path}">校验签名</button>
           <button data-sign="compute" data-file="${m.path}">重新生成</button>`
        : `<button class="primary" data-sign="compute" data-file="${m.path}">生成数字签名</button>`}
    </div>`).join('');
  box.querySelectorAll('button[data-sign]').forEach(b =>
    b.onclick = () => signOne(b.dataset.sign, b.dataset.file));
}
$('#btnRefreshSign').onclick = async () => { await loadModels(); renderSignList(); };
