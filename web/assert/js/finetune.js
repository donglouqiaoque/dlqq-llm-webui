// 微调使用独立配置和日志。未保存的表单不因切换页面或轮询而丢失。
const FineTune = (() => {
  const form = $('#ftForm'), selector = $('#ftConfig'), models = $('#ftModels');
  const field = key => form.elements.namedItem(key);
  const active = () => $('#finetune').classList.contains('on');
  const initialNote = $('#ftNotice').textContent;
  let selected = '', ready = false, dirty = false, working = false, current = {};
  let terminal = null, partial = '', listId = 0;
  let stateId = 0;
  const lastBase = {};

  function notice(message, type = '') {
    $('#ftNotice').dataset.type = type;
    $('#ftNotice').textContent = message;
  }
  function error(e) { notice(e.message || String(e), 'error'); }
  async function post(path, body) {
    const r = await api(path, {method:'POST', headers:{'Content-Type':'application/json'},
                               body:JSON.stringify(body)});
    if (!r.ok) throw new Error(r.error || '操作失败');
    return r;
  }
  function controls() {
    const locked = working || current.running;
    $('#ftFields').disabled = !!locked;
    selector.disabled = !!locked || !FT_CONFIGS.length;
    $('#ftSave').disabled = !!locked || !selected;
    $('#ftSaveAs').disabled = $('#ftCheck').disabled = !!locked;
    $('#ftStart').disabled = !!(locked || current.training || current.installing || !selected);
    $('#ftStart').textContent = dirty && selected ? '保存并开始微调' : '开始微调';
    $('#ftStop').disabled = working || !current.running;
    $('#ftDirty').textContent = dirty ? '有未保存的更改' : '';
  }
  async function action(fn) {
    if (working) return;
    working = true;
    controls();
    try { await fn(); }
    catch (e) { error(e); }
    finally { working = false; controls(); }
  }
  function values() {
    const data = {};
    for (const el of form.querySelectorAll('[name]')) {
      const skip = el.name.startsWith('lora_') && field('method').value === 'full';
      if (skip && (!el.value.trim() || el.validity?.valid === false)) data[el.name] = FT_DEFAULTS[el.name];
      else data[el.name] = el.type === 'checkbox' ? String(el.checked) : el.value.trim();
    }
    return data;
  }
  function showOptions() {
    const isOllama = field('source').value === 'ollama', lora = field('method').value === 'lora';
    $('#ftBaseLabel').textContent = isOllama ? '模型名或 GGUF 文件' : '模型目录';
    $('#ftBase').placeholder = isOllama ? '例如 qwen3:0.6b 或本地 .gguf 路径' : '例如 model/chat_demo';
    $('#ftBrowseModel').textContent = isOllama ? '选择文件' : '浏览目录';
    $('#ftSourceHint').textContent = isOllama
      ? '读取本机 Ollama 仓库的单文件 GGUF。解量化后可能需要数倍内存，原模型保持不变。'
      : '选择含 config.json、权重和分词器的本地目录，支持本项目的 chars.json。';
    $('#ftLora').hidden = !lora;
    for (const key of ['lora_rank', 'lora_alpha', 'lora_dropout', 'lora_targets']) {
      field(key).disabled = !lora;
    }
    field('export').querySelector('[value="adapter"]').disabled = !lora;
    if (!lora) field('export').value = 'merged';
    $('#ftTarget').textContent = 'model/finetune/' + (field('output_name').value.trim() || '<名称>') +
      '/ · ' + (field('export').value === 'adapter' ? '使用时需配合原底座。' : '已有同名目录时会停止，不覆盖。');
    $('#ftBatchHint').textContent = '有效批量 ' +
      (Number(field('batch_size').value) * Number(field('grad_accum').value) || '—');
    models.value = field('base_model').value;
    if (models.selectedIndex < 0) models.selectedIndex = 0;
  }
  function changed() {
    dirty = true;
    notice(initialNote);
    showOptions();
    controls();
  }
  async function scan() {
    const id = ++listId;
    models.replaceChildren(new Option('查找本地模型…', ''));
    try {
      const r = await api('finetune/models?source=' + encodeURIComponent(field('source').value));
      if (id !== listId) return;
      if (!r.ok) throw new Error(r.error);
      const list = r.models || [];
      models.replaceChildren(new Option(list.length ? '选择已发现的模型（' + list.length + '）' : '未发现模型，可在下方指定路径', ''),
                             ...list.map(value => new Option(value, value)));
      showOptions();
    } catch (e) {
      if (id !== listId) return;
      models.replaceChildren(new Option('请手动填写模型路径', ''));
      error(e);
    }
  }
  function fill(name) {
    setConfigOptions(selector, FT_CONFIGS, name);
    const config = FT_CONFIGS.find(c => c.name === selector.value);
    selected = config?.name || '';
    if (!selected) selector.replaceChildren(new Option('新配置 · 请另存为', ''));
    const data = {...FT_DEFAULTS, ...config?.props};
    for (const el of form.querySelectorAll('[name]')) {
      if (el.type === 'checkbox') el.checked = /^(true|1|yes|on)$/i.test(String(data[el.name]));
      else el.value = data[el.name] ?? '';
    }
    lastBase.hf = lastBase.ollama = '';
    lastBase[data.source] = data.base_model;
    ready = true;
    dirty = false;
    notice(selected ? initialNote : '填好参数后请先另存为微调配置。');
    controls();
    showOptions();
    return scan();
  }
  function configUpdated(name) {
    if (!ready) return;
    setConfigOptions(selector, FT_CONFIGS, selected);
    if (name === selected && !dirty && !current.running) fill(name);
    else if (name === selected && dirty) notice('配置页更新了同名配置。此处保留了草稿，请核对后再保存。');
  }
  async function persist(create, updates) {
    let name = selected;
    if (create) {
      name = await askText({title:'另存微调配置', message:'保存到 properties/finetune/，文件名可以省略扩展名。',
                            placeholder:'例如 qwen_lora', confirmText:'另存为', maxlength:100});
      if (!name?.trim()) return false;
      name = name.trim().replace(/\.properties$/i, '') + '.properties';
    }
    await post('config/save', {kind:'finetune', name, updates, create});
    await loadFineTuneConfigs();
    selected = name;
    setConfigOptions(selector, FT_CONFIGS, name);
    if ($('#cfgKind').value === 'finetune') refreshCfgPicker();
    dirty = false;
    notice('已保存至 properties/finetune/' + name, 'ok');
    return true;
  }
  async function check(updates) {
    notice('正在检查本地模型、语料和依赖…');
    const plan = await post('finetune/check', {updates});
    const info = '底座  ' + plan.model + '\n语料  ' + plan.files + ' 个文件 · ' + plan.corpus +
                 '\n输出  ' + plan.output;
    if (plan.missing.length) {
      notice('请先到环境页安装或更新 ' + plan.missing.join('、') + '\n' + info, 'error');
      return false;
    }
    notice('文件和依赖检查通过。模型架构与可用内存将在加载时确认。\n' + info, 'ok');
    return true;
  }
  async function browse(purpose, el) {
    const r = await post('finetune/pick', {purpose});
    if (r.path) {
      el.value = r.path;
      if (el === $('#ftBase')) lastBase[field('source').value] = el.value;
      changed();
    }
  }

  function fit() {
    if (!terminal || !active()) return;
    const box = $('#ftLog');
    terminal.resize(Math.max(20, Math.floor((box.clientWidth - 25) / 7.3)),
                    Math.max(6, Math.floor((box.clientHeight - 16) / 16)));
  }
  function openLog() {
    if (!terminal && window.Terminal) {
      terminal = new Terminal({convertEol:true, cursorBlink:false, disableStdin:true,
        scrollback:30000, fontFamily:'Consolas, "Courier New", monospace', fontSize:12,
        theme:window.dlqqTerminalTheme?.()});
      terminal.open($('#ftLog'));
      new ResizeObserver(fit).observe($('#ftLog'));
    }
    requestAnimationFrame(fit);
  }
  function resetLog(name) {
    partial = '';
    $('#ftLogName').textContent = name;
    $('#ftLogName').title = name;
    for (const id of ['#ftEpoch','#ftStep','#ftLoss']) $(id).textContent = '—';
    if (terminal) terminal.reset();
    else $('#ftLog').textContent = '';
  }
  function write(data) {
    if (!data) return;
    if (terminal) terminal.write(data);
    else $('#ftLog').textContent += data;
    const lines = (partial + data).split(/[\r\n]/);
    partial = lines.pop().slice(-300);
    for (const line of lines) {
      const m = line.match(/\[微调\] epoch=(\d+\/\d+) step=(\d+) loss=([0-9.e+-]+)/);
      if (m) {
        $('#ftEpoch').textContent = m[1];
        $('#ftStep').textContent = m[2];
        $('#ftLoss').textContent = m[3];
      }
    }
  }
  const log = createRunLog('finetune', active, resetLog, write, error);
  const {onRaw, replay} = log;
  function renderStatus(r) {
    const ended = current.running && !r.running;
    current = r;
    const label = $('#ftState');
    label.dataset.status = r.running ? 'running' : r.stopped || r.exit_code == null ? 'idle' :
                           r.exit_code === 0 ? 'success' : 'error';
    label.textContent = r.running ? '微调中 · ' + r.config :
      r.training ? '训练正在运行' : r.installing ? '正在安装依赖' :
      r.stopped ? '已停止' : r.exit_code === 0 ? '微调完成' :
      r.exit_code != null ? '微调失败 · 退出码 ' + r.exit_code : '未运行';
    controls();
    if (ended || (!dirty && r.log && log.name !== r.log)) {
      if (r.exit_code === 0 && !r.stopped) notice('已保存至 ' + r.output, 'ok');
      else if (r.stopped) notice('已停止微调，未改动底座。');
      else if (!r.running) notice('微调未完成，请查看日志。', 'error');
      if (ended) { replay(); scan(); }
    }
  }
  async function sync() {
    const id = ++stateId;
    try {
      const r = await api('finetune/status');
      if (id !== stateId || working || !r.ok) return;
      const switched = r.log && log.name !== r.log;
      renderStatus(r);
      if (switched && active()) await replay();
    } catch (e) { if (active()) error(e); }
  }
  async function activate() {
    openLog();
    try {
      const id = ++stateId;
      const status = await api('finetune/status');
      if (!status.ok) throw new Error(status.error || '无法获取微调状态');
      if (id !== stateId || working) return;
      if (!ready || (!dirty && status.running && status.config !== selected)) {
        // 先回填参数，再展示已有任务结果，避免表单的默认提示覆盖保存位置。
        fill(status.config || selected);
      }
      renderStatus(status);
      await replay();
    } catch (e) { error(e); }
  }
  form.onsubmit = e => e.preventDefault();
  form.oninput = e => {
    if (!e.target.name) return;
    if (e.target === $('#ftBase')) lastBase[field('source').value] = e.target.value;
    changed();
  };
  field('source').onchange = () => {
    field('base_model').value = lastBase[field('source').value] || '';
    changed();
    scan();
  };
  models.onchange = () => {
    if (!models.value) return;
    lastBase[field('source').value] = field('base_model').value = models.value;
    changed();
  };
  selector.onchange = () => {
    if (dirty && !window.confirm('切换配置会放弃当前更改，继续切换吗？')) {
      selector.value = selected;
      return;
    }
    fill(selector.value);
  };
  $('#ftRefresh').onclick = scan;
  $('#ftBrowseModel').onclick = () => action(() => browse(field('source').value === 'hf' ? 'hf' : 'gguf', $('#ftBase')));
  $('#ftBrowseData').onclick = () => action(() => browse('corpus', $('#ftData')));
  $('#ftPickFile').onclick = () => action(() => browse('data', $('#ftData')));
  $('#ftEnv').onclick = () => activateTab('env');
  function withForm(fn) {
    if (form.reportValidity()) action(() => fn(values()));
  }
  $('#ftSave').onclick = () => withForm(data => persist(false, data));
  $('#ftSaveAs').onclick = () => withForm(data => persist(true, data));
  $('#ftCheck').onclick = () => withForm(check);
  $('#ftStart').onclick = () => withForm(async updates => {
    if (!await check(updates)) return;
    if (dirty) await persist(false, updates);
    ++stateId;
    const r = await post('finetune/start', {config:selected, updates});
    renderStatus(r);
    if (r.running) notice('输出目录  ' + r.output);
    await replay();
  });
  $('#ftStop').onclick = () => action(async () => {
    ++stateId;
    const r = await post('finetune/stop', {});
    renderStatus(r);
  });
  return {activate, sync, replay, onRaw, configUpdated, get terminal() { return terminal; }};
})();
