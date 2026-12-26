const TOKEN = new URLSearchParams(location.search).get('t') || '';
const $ = s => document.querySelector(s);
const api = (p, opt) => fetch(`/api/${p}${p.includes('?') ? '&' : '?'}t=${TOKEN}`, opt).then(r => r.json());
function toast(msg, ms = 3000) {
  const t = $('#toast'); t.textContent = msg; t.style.display = 'block';
  clearTimeout(t._h); t._h = setTimeout(() => t.style.display = 'none', ms);
}

function nowStamp() {
  const d = new Date();
  const p = (n, w = 2) => String(n).padStart(w, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
         `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.` +
         `${p(d.getMilliseconds(), 3)}`;
}

/* ---------------- 聊天图片查看器：点击消息里的图片放大 ---------------- */
function openImageViewer(src) {
  const viewer = $('#imageViewer');
  const img = $('#imageViewerImg');
  if (!viewer || !img || !src) return;
  img.src = src;
  viewer.hidden = false;
}

function closeImageViewer() {
  const viewer = $('#imageViewer');
  const img = $('#imageViewerImg');
  if (!viewer) return;
  viewer.hidden = true;
  if (img) img.removeAttribute('src');
}

function bindImageViewer() {
  const viewer = $('#imageViewer');
  if (!viewer) return;
  $('#imageViewerClose').onclick = closeImageViewer;
  viewer.addEventListener('click', e => {
    if (e.target === viewer) closeImageViewer();
  });
  // 事件委托同时覆盖聊天图片、Markdown 图片和输入框待发送图片预览。
  document.addEventListener('click', e => {
    const img = e.target && e.target.closest
      ? e.target.closest('.msgs img, .imagepreviews img') : null;
    if (!img || !img.src) return;
    e.preventDefault();
    openImageViewer(img.src);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !viewer.hidden) {
      e.preventDefault();
      closeImageViewer();
    }
  });
}

// 模型输出里的链接不能在当前 WebUI 页面里跳转：外部链接新标签打开，
// 相对/file/未知地址只提示无法跳转，避免进入 404 后浏览器返回时整页重载。
document.addEventListener('click', e => {
  const a = e.target && e.target.closest ? e.target.closest('a') : null;
  if (!a) return;
  const blocked = a.getAttribute('data-md-link-blocked');
  if (blocked) {
    e.preventDefault();
    toast('无法跳转：' + blocked + '（不是 WebUI 可访问的外部链接）', 6000);
    return;
  }
  if (!a.closest('.md-body')) return;
  const href = String(a.getAttribute('href') || '').trim();
  if (!href || href.charAt(0) === '#') return;
  if (/^https?:/i.test(href)) {
    if (a.target !== '_blank') {
      e.preventDefault();
      window.open(href, '_blank', 'noopener,noreferrer');
    }
    return;
  }
  if (/^mailto:/i.test(href)) return;
  e.preventDefault();
  toast('无法跳转：' + href + '（不是 WebUI 可访问的外部链接）', 6000);
});
document.addEventListener('keydown', e => {
  if (e.key !== 'Enter') return;
  const a = e.target && e.target.closest
    ? e.target.closest('a[data-md-link-blocked]') : null;
  if (!a) return;
  e.preventDefault();
  toast('无法跳转：' + a.getAttribute('data-md-link-blocked') +
    '（不是 WebUI 可访问的外部链接）', 6000);
});

function askChoice(opts = {}) {
  const mask = $('#choiceModal');
  const select = $('#choiceModalSelect');
  if (!mask || !select || !mask.hidden) return Promise.resolve(null);
  $('#choiceModalTitle').textContent = opts.title || '选择';
  const desc = $('#choiceModalDesc');
  desc.textContent = opts.message || '';
  desc.style.display = opts.message ? '' : 'none';
  select.innerHTML = (opts.options || []).map(o =>
    `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join('');
  if (opts.value != null) select.value = opts.value;
  $('#choiceModalOk').textContent = opts.confirmText || '确定';
  mask.hidden = false;
  return new Promise(resolve => {
    let done = false;
    const finish = value => {
      if (done) return;
      done = true;
      mask.hidden = true;
      select.onkeydown = null;
      $('#choiceModalOk').onclick = null;
      $('#choiceModalCancel').onclick = null;
      mask.onclick = null;
      resolve(value);
    };
    $('#choiceModalOk').onclick = () => finish(select.value);
    $('#choiceModalCancel').onclick = () => finish(null);
    mask.onclick = e => { if (e.target === mask) finish(null); };
    select.onkeydown = e => {
      if (e.key === 'Enter') { e.preventDefault(); finish(select.value); }
      else if (e.key === 'Escape') { e.preventDefault(); finish(null); }
    };
    setTimeout(() => select.focus(), 0);
  });
}

function askText(opts = {}) {
  const mask = $('#textModal');
  const input = $('#textModalInput');
  if (!mask || !input || !mask.hidden) return Promise.resolve(null);
  $('#textModalTitle').textContent = opts.title || '输入';
  const desc = $('#textModalDesc');
  desc.textContent = opts.message || '';
  desc.style.display = opts.message ? '' : 'none';
  input.value = opts.value || '';
  if (opts.maxlength) input.maxLength = opts.maxlength;
  else input.removeAttribute('maxlength');
  input.placeholder = opts.placeholder || '';
  $('#textModalOk').textContent = opts.confirmText || '确定';
  const browse = $('#textModalBrowse');
  browse.style.display = opts.browse ? '' : 'none';
  mask.hidden = false;
  return new Promise(resolve => {
    let done = false;
    const finish = value => {
      if (done) return;
      done = true;
      mask.hidden = true;
      input.onkeydown = null;
      browse.onclick = null;
      $('#textModalOk').onclick = null;
      $('#textModalCancel').onclick = null;
      mask.onclick = null;
      resolve(value);
    };
    browse.onclick = async () => {
      const old = browse.textContent;
      browse.disabled = true;
      browse.textContent = '选择中…';
      try {
        const r = await api('workspaces/pick', { method: 'POST' });
        if (r.ok && r.path) {
          input.value = r.path;
          input.focus();
          input.setSelectionRange(input.value.length, input.value.length);
        } else if (!r.ok) {
          toast(r.error || '目录选择失败');
        }
      } catch (e) {
        toast('目录选择失败');
      } finally {
        browse.disabled = false;
        browse.textContent = old;
      }
    };
    const submit = () => finish(input.value.trim());
    $('#textModalOk').onclick = submit;
    $('#textModalCancel').onclick = () => finish(null);
    mask.onclick = e => { if (e.target === mask) finish(null); };
    input.onkeydown = e => {
      if (e.key === 'Enter') { e.preventDefault(); submit(); }
      else if (e.key === 'Escape') { e.preventDefault(); finish(null); }
    };
    setTimeout(() => { input.focus(); input.select(); }, 0);
  });
}
function esc(s) { return (s || '').replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])); }
