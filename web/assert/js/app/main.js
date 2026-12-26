// ---- 刷新页面后把后端状态同步回来（训练/服务可能还在跑）----
async function syncState() {
  if ($('#train').classList.contains('on')) Training.sync();
  if ($('#finetune').classList.contains('on')) FineTune.sync();
  const sv = await api('server/status');
  if (sv.ok) {
    if (sv.running) {
      $('#btnSrvStart').disabled = true;
      $('#btnSrvStart').textContent = '启动服务';
      $('#btnSrvStop').disabled = false;
      $('#srvState').textContent = '运行中';
      $('#srvUrl').textContent = `http://127.0.0.1:${sv.port}/v1`;
    } else if ($('#btnSrvStart').disabled && !SRV_STARTING) {
      $('#btnSrvStart').disabled = false;
      $('#btnSrvStart').textContent = '启动服务';
      $('#btnSrvStop').disabled = true;
      $('#srvState').textContent = '已停止';
      $('#srvUrl').textContent = '';
    }
  }
}

const SIDE_MIN = 170;
const SIDE_MAX = 520;
const SIDE_DEFAULT = 210;

function applySideWidth(width) {
  const w = Math.max(SIDE_MIN, Math.min(SIDE_MAX, Math.round(width)));
  document.documentElement.style.setProperty('--side-w', w + 'px');
  try { localStorage.setItem('dlqq-side-width', String(w)); } catch (e) {}
}

function setSideCollapsed(kind, collapsed) {
  const layout = $('#' + kind + ' .chatlayout');
  if (!layout) return;
  layout.classList.toggle('side-collapsed', collapsed);
  try { localStorage.setItem('dlqq-side-collapsed-' + kind, collapsed ? '1' : '0'); } catch (e) {}
}

function initSidebar(kind) {
  const cap = kind.charAt(0).toUpperCase() + kind.slice(1);
  const section = $('#' + kind);
  const layout = section && section.querySelector('.chatlayout');
  const aside = section && section.querySelector('.chatside');
  const collapse = $('#btn' + cap + 'SideCollapse');
  const expand = $('#btn' + cap + 'SideExpand');
  const resizer = $('#' + kind + 'SideResizer');
  if (!layout || !aside || !collapse || !expand || !resizer) return;
  try {
    const savedCollapsed = localStorage.getItem('dlqq-side-collapsed-' + kind);
    const autoCollapse = window.innerWidth <= 1280;
    if (autoCollapse || savedCollapsed === '1') {
      layout.classList.add('side-collapsed');
    }
  } catch (e) {}
  collapse.onclick = () => setSideCollapsed(kind, true);
  expand.onclick = () => setSideCollapsed(kind, false);
  resizer.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    e.preventDefault();
    const startX = e.clientX;
    const startWidth = aside.getBoundingClientRect().width;
    resizer.setPointerCapture(e.pointerId);
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    const onMove = ev => {
      const maxW = Math.min(SIDE_MAX, Math.max(SIDE_MIN, window.innerWidth - 240));
      const w = Math.max(SIDE_MIN, Math.min(maxW, startWidth + ev.clientX - startX));
      document.documentElement.style.setProperty('--side-w', Math.round(w) + 'px');
    };
    const onUp = () => {
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      resizer.removeEventListener('pointermove', onMove);
      applySideWidth(aside.getBoundingClientRect().width);
    };
    resizer.addEventListener('pointermove', onMove);
    resizer.addEventListener('pointerup', onUp, { once: true });
    resizer.addEventListener('pointercancel', onUp, { once: true });
  });
  resizer.ondblclick = () => applySideWidth(SIDE_DEFAULT);
}

try {
  const savedWidth = parseInt(localStorage.getItem('dlqq-side-width'), 10);
  if (savedWidth) applySideWidth(savedWidth);
} catch (e) {}
initSidebar('chat');
initSidebar('agent');
initSidebar('qq');

let SIDE_WAS_NARROW = window.innerWidth <= 1280;
window.addEventListener('resize', () => {
  const narrow = window.innerWidth <= 1280;
  if (narrow && !SIDE_WAS_NARROW) {
    setSideCollapsed('chat', true);
    setSideCollapsed('agent', true);
    setSideCollapsed('qq', true);
  }
  SIDE_WAS_NARROW = narrow;
});

function dismissBootMask() {
  const mask = $('#bootMask');
  if (!mask || mask._dismissed) return;
  mask._dismissed = true;
  mask.classList.add('hide');
  setTimeout(() => mask.remove(), 260);
}

async function startupDetect(options) {
  options = options || {};
  const deferDismiss = !!options.deferDismiss;
  const statusEl = $('#bootStatus');
  const progressEl = $('#bootProgress');
  const skipBtn = $('#btnBootSkip');
  const total = 5 + (typeof options.restore === 'function' ? 1 : 0);
  let done = 0;
  let skipped = false;
  let resolveSkip = null;
  const skipPromise = new Promise(resolve => {
    resolveSkip = () => {
      skipped = true;
      resolve();
    };
  });
  if (skipBtn) {
    skipBtn.onclick = () => {
      if (statusEl) statusEl.textContent = '已跳过检测';
      if (resolveSkip) resolveSkip();
      dismissBootMask();
    };
  }
  const renderProgress = () => {
    if (progressEl) {
      progressEl.textContent = `已检测 ${done}/${total} 项，还剩 ${total - done} 项`;
    }
  };
  const runStep = async (label, fn) => {
    if (statusEl) statusEl.textContent = `正在检测：${label}`;
    renderProgress();
    try {
      await fn();
    } catch (e) {
      console.error(`[启动检测] ${label} 失败`, e);
    } finally {
      done += 1;
      renderProgress();
    }
  };
  try {
    ENV_DETECTED = true;
    renderProgress();
    const steps = [
      ['项目 Python 环境', () => refreshEnv(true)],
      ['RAGFlow（知识库列表）', () => detectRagflowEnv()],
      ['MCP 服务器', () => detectMcpServers()],
      ['API 模型', () => detectOpenAIApis()],
      ['CLI 环境和模型', () => detectCli(false)],
    ];
    for (const [label, fn] of steps) {
      if (skipped) break;
      await Promise.race([runStep(label, fn), skipPromise]);
    }
    if (typeof options.restore === 'function') {
      if (skipped) {
        try { await options.restore(); } catch (e) { /* 跳过检测也要完成页面初始化 */ }
      } else {
        await Promise.race([
          runStep('上次打开的页面', options.restore), skipPromise,
        ]);
      }
    }
    if (!skipped && statusEl) {
      statusEl.textContent = '检测完成';
      await new Promise(resolve => setTimeout(resolve, 150));
    }
  } finally {
    if (!deferDismiss) dismissBootMask();
  }
  return { skipped };
}

async function loadAppVersion() {
  const badge = $('#appVersion');
  if (!badge) return;
  try {
    const r = await api('version');
    if (!r.ok || !r.version) return;
    badge.textContent = `${r.version} · ${r.channel || (r.formal ? '正式版' : '预览版')}`;
    badge.classList.toggle('formal', !!r.formal);
    badge.classList.toggle('preview', !r.formal);
    badge.title = r.formal
      ? '正式版（稳定版本）'
      : '预览版：接口和行为可能调整，不建议直接用于生产环境';
    badge.hidden = false;
  } catch (e) {
    badge.hidden = true;
  }
}

async function waitForBootPage(tab, activationPromise) {
  if (activationPromise) {
    try { await activationPromise; } catch (e) { /* 页面初始化失败不阻塞启动 */ }
  }
  if (tab === 'chat' || tab === 'agent') {
    const sid = tab === 'chat' ? CURRENT_CHAT_SESSION : CURRENT_AGENT_SESSION;
    const state = sid && (tab === 'chat' ? CHAT_STATES : AGENT_STATES).get(sid);
    if (sid && (!state || !state.loaded)) {
      try { await openSession(tab, sid); } catch (e) { /* 保留启动流程 */ }
    }
  }
  // 等历史节点完成一次布局，避免启动遮罩刚消失时页面还在跳动。
  await new Promise(resolve => requestAnimationFrame(
    () => requestAnimationFrame(resolve)));
}

(async () => {
  updateTorchCategory('', false);   // 默认 CPU：不显示驱动版本输入
  initTrainTerm();            // xterm 必须在回填日志前初始化
  initEnvTerm();              // 环境页也用 xterm 渲染 pip 原生进度条
  let savedTab = 'train';
  try {
    await startupDetect({
      deferDismiss: true,
      restore: async () => {
        await loadAppVersion();
        await loadConfigs();
        await loadApiConfigs();
        await loadMcpConfigs();
        await loadRagConfig();
        await loadModels();
        await loadSessions();
        // 恢复上次的页签/会话：链接跳转返回、浏览器刷新或重新打开页面后，
        // 不应该重新落回训练页并丢掉 Agent 视图。
        savedTab = (location.hash || '').replace(/^#/, '');
        if (!TAB_IDS.has(savedTab)) {
          try { savedTab = localStorage.getItem('dlqq-active-tab') || 'train'; } catch (e) { savedTab = 'train'; }
        }
        const activation = activateTab(savedTab, { skipPersist: true });
        persistActiveTab(savedTab);
        await waitForBootPage(savedTab, activation);
      },
    });
    renderSignList();           // 签名页：列出所有标准模型目录及其签名状态
    await syncState();          // 先进来同步一次：训练/服务还在跑就把按钮和状态点亮
    await backfillEnvLog();     // 环境页安装日志也补回来（刷新/重启浏览器不丢）
    bindEvents();               // 然后才连 SSE，接后续增量
  } finally {
    dismissBootMask();
  }
  // 浏览器 bfcache / 会话恢复时重新拉一次日志并确保 SSE 仍在
  window.addEventListener('pageshow', async () => {
    if (!es || es.readyState === 2) bindEvents();
    if ($('#train').classList.contains('on')) await Training.activate();
    await backfillEnvLog();
  });
  setInterval(syncState, 5000);   // 每 5 秒和后端对一次，训练结束后按钮会自动恢复
})();
