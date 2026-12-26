/* 界面主题：跟随系统 / 深色 / 浅色。
   首次绘制由 index.html 的 head 内联脚本设置，本文件负责下拉框、
   系统主题变化监听和 xterm 终端配色。 */
(function () {
  const KEY = 'dlqq-theme';
  const MODES = new Set(['system', 'dark', 'light']);
  const media = window.matchMedia
    ? window.matchMedia('(prefers-color-scheme: light)') : null;

  function readMode() {
    try {
      const saved = localStorage.getItem(KEY) || 'system';
      return MODES.has(saved) ? saved : 'system';
    } catch (e) {
      return 'system';
    }
  }

  function resolveLight(mode) {
    if (mode === 'light') return true;
    if (mode === 'dark') return false;
    return !!(media && media.matches);
  }

  function terminalTheme() {
    const light = document.documentElement.dataset.theme === 'light';
    return light ? {
      background: '#fbfcfe',
      foreground: '#253247',
      cursor: '#2563eb',
      selectionBackground: '#bfdbfe',
      black: '#1f2937',
      red: '#b91c1c',
      green: '#15803d',
      yellow: '#a16207',
      blue: '#1d4ed8',
      magenta: '#7e22ce',
      cyan: '#0e7490',
      white: '#64748b',
      brightWhite: '#334155',
      brightBlack: '#64748b',
    } : {
      background: '#0a0c10',
      foreground: '#d8dee9',
      cursor: '#d8dee9',
      selectionBackground: '#334155',
    };
  }

  function refreshTerminals() {
    const theme = terminalTheme();
    const terms = [];
    try {
      if (typeof TRAIN_TERM !== 'undefined' && TRAIN_TERM) terms.push(TRAIN_TERM);
      if (typeof FineTune !== 'undefined' && FineTune.terminal) terms.push(FineTune.terminal);
    } catch (e) {}
    try {
      if (typeof ENV_TERM !== 'undefined' && ENV_TERM) terms.push(ENV_TERM);
    } catch (e) {}
    terms.forEach(term => {
      try {
        term.options.theme = theme;
        term.refresh(0, Math.max(0, term.rows - 1));
      } catch (e) {}
    });
  }

  function apply(mode, persist) {
    if (!MODES.has(mode)) mode = 'system';
    const light = resolveLight(mode);
    document.documentElement.dataset.theme = light ? 'light' : 'dark';
    document.documentElement.dataset.themeMode = mode;
    const select = typeof $ === 'function'
      ? $('#themeSelect') : document.getElementById('themeSelect');
    if (select) select.value = mode;
    if (persist) {
      try { localStorage.setItem(KEY, mode); } catch (e) {}
    }
    refreshTerminals();
  }

  window.dlqqTerminalTheme = terminalTheme;

  function init() {
    const select = document.getElementById('themeSelect');
    if (select) {
      select.value = readMode();
      select.addEventListener('change', () => apply(select.value, true));
    }
    apply(readMode(), false);
    if (media) {
      const onChange = () => {
        if (readMode() === 'system') apply('system', false);
      };
      if (media.addEventListener) media.addEventListener('change', onChange);
      else if (media.addListener) media.addListener(onChange);
    }
    window.addEventListener('storage', event => {
      if (event.key === KEY) apply(readMode(), false);
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
  window.dlqqApplyTheme = (mode) => apply(mode, true);
})();
