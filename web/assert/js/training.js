// 只解析训练引擎实际输出的步数和评估值。评估之间更新进度，不推算损失。
function trainingMonitor() {
  let partial = '', step = null, maximum = 0, sampling = false;
  const points = [];
  const number = n => n.toLocaleString('zh-CN');

  function progress() {
    const haveStep = step != null;
    const value = haveStep ? number(step) : '—';
    $('#trainStep').textContent = maximum ? value + ' / ' + number(maximum) : value;
    $('#trainStep').title = $('#trainStep').textContent;
    $('#trainProgressBox').hidden = !haveStep || !maximum;
    if (haveStep && maximum) {
      $('#trainProgress').max = maximum;
      $('#trainProgress').value = step;
      $('#trainPercent').textContent = (100 * step / maximum).toFixed(1) + '%';
    }
  }
  function plot() {
    if (points.length < 2) return;
    const first = points[0].step, last = points.at(-1).step;
    const values = points.flatMap(p => [p.train, p.val]);
    const lo = Math.min(...values), hi = Math.max(...values);
    for (const [id, key] of [['#trainLine', 'train'], ['#trainValLine', 'val']]) {
      const coords = points.map(p => {
        const x = 600 * (p.step - first) / (last - first);
        const y = hi === lo ? 48 : 96 * (hi - p[key]) / (hi - lo);
        return x.toFixed(2) + ',' + y.toFixed(2);
      });
      $(id).setAttribute('points', coords.join(' '));
    }
    $('#trainHigh').textContent = hi.toFixed(4);
    $('#trainLow').textContent = lo.toFixed(4);
    const range = '第 ' + number(first) + ' – ' + number(last) + ' 步 · 最近 ' + points.length + ' 次评估';
    $('#trainRange').textContent = range;
    $('#trainPlotTitle').textContent = range + '，训练与验证损失范围 ' + lo + ' 至 ' + hi;
    $('#trainCurve').hidden = false;
  }
  function reset(name) {
    trainReset();
    points.length = 0;
    sampling = false;
    partial = '';
    step = null;
    maximum = 0;
    $('#trainLoss').textContent = $('#trainVal').textContent = '—';
    $('#trainMetrics').hidden = $('#trainCurve').hidden = true;
    $('#trainLogName').textContent = $('#trainLogName').title = name;
    progress();
  }
  function parseProgress(line) {
    const match = line.match(/^\[训练进度\] step=(\d+)\/(\d+)$/);
    if (match && +match[2] >= +match[1]) {
      step = +match[1];
      maximum = +match[2];
    }
  }
  function write(data) {
    trainWrite(data);
    if (sampling) return;
    const lines = (partial + data).split(/[\r\n]/);
    partial = lines.pop().slice(-2048);
    let changed = false;
    for (const line of lines) {
      if (line.startsWith('===== 最后一步的采样预览')) { sampling = true; break; }
      parseProgress(line);
      const row = line.match(/^\s*step\s+(\d+) \| (.+)$/);
      if (!row) continue;
      const at = +row[1];
      if (row[2] === '定时存档') { step = at; continue; }
      const loss = row[2].match(/^train ([\d.]+) \| val ([\d.]+)/);
      if (!loss || !Number.isFinite(+loss[1]) || !Number.isFinite(+loss[2])) continue;
      step = at;
      if (points.length && points.at(-1).step >= at) continue;
      points.push({step:at, train:+loss[1], val:+loss[2]});
      if (points.length > 100) points.shift();
      changed = true;
      $('#trainLoss').textContent = loss[1];
      $('#trainVal').textContent = loss[2];
      const speed = row[2].match(/([\d.]+) tok\/s/), lr = row[2].match(/\| lr ([\d.e+-]+)/);
      const meta = ['第 ' + number(at) + ' 步评估'];
      if (speed) meta.push(speed[1] + ' tok/s');
      if (lr) meta.push('学习率 ' + lr[1]);
      if (row[2].includes('← 已保存')) meta.push('已保存最佳模型');
      $('#trainMetrics').textContent = meta.join(' · ');
      $('#trainMetrics').hidden = false;
    }
    // 进度帧以回车开头，最后一帧可能要等到下一次验证才有换行。
    if (!sampling && maximum && partial.endsWith('/' + maximum)) parseProgress(partial);
    progress();
    if (changed) plot();
  }
  return {reset, write, setMaximum(n) { if (n) { maximum = n; progress(); } }};
}

// 训练页的草稿独立于原始配置页和运行中的任务，轮询只刷新进程状态。
const Training = (() => {
  const form = $('#trainForm'), selector = $('#trainCfg');
  const fields = [...form.querySelectorAll('[name]')];
  const field = key => form.elements.namedItem(key);
  const active = () => $('#train').classList.contains('on');
  const initialNote = $('#trainNotice').textContent;
  const monitor = trainingMonitor();
  const log = createRunLog('train', active, monitor.reset, monitor.write, error);
  let selected = '', baseline = {}, initial = '', ready = false, dirty = false;
  let working = false, current = {}, requestId = 0, scanned = false;

  function notice(message, type = '') {
    $('#trainNotice').dataset.type = type;
    $('#trainNotice').textContent = message;
  }
  function revealNotice() {
    if (active()) $('#trainNotice').scrollIntoView({block:'nearest'});
  }
  function error(e) {
    notice(e.message || String(e), 'error');
    if (working) revealNotice();
  }
  async function post(path, body) {
    const r = await api(path, {method:'POST', headers:{'Content-Type':'application/json'},
                               body:JSON.stringify(body)});
    if (!r.ok) throw new Error(r.error || '操作失败');
    return r;
  }
  function controls() {
    const locked = !ready || working || !!current.running;
    const busy = locked || current.finetuning || current.installing;
    const missing = PY.train.info && !pyPass(PY.train.info, true);
    $('#trainFields').disabled = locked;
    selector.disabled = locked || !CONFIGS.length;
    $('#trainSave').disabled = locked || !selected || !dirty;
    $('#trainSaveAs').disabled = $('#trainCheck').disabled = locked;
    $('#trainReload').hidden = !dirty && !!selected && $('#trainNotice').dataset.type !== 'error';
    $('#trainReload').disabled = locked;
    $('#btnTrainStart').disabled = $('#btnTrainResume').disabled = !!(busy || !selected || missing);
    $('#btnTrainStart').textContent = dirty && selected ? '保存并从零训练' : '从零训练';
    $('#btnTrainResume').textContent = dirty && selected ? '保存并继续训练' : '继续训练';
    $('#btnTrainStop').disabled = working || !current.running;
    $('#trainDirty').textContent = dirty ? '有未保存的更改' : '';
    const state = $('#trainState');
    state.dataset.status = current.running ? 'running' : current.stopped || current.exit_code == null
      ? 'idle' : current.exit_code === 0 ? 'success' : 'error';
    const task = current.config ? ' · ' + current.config : '';
    state.textContent = current.running ? (current.resume ? '续训中' : '训练中') + task :
      current.finetuning ? '微调正在运行' : current.installing ? '正在安装依赖' :
      missing ? '请先检测环境并安装训练依赖' :
      current.stopped ? '已停止' + task : current.exit_code === 0 ? '训练完成' + task :
      current.exit_code != null ? '训练失败 · 退出码 ' + current.exit_code + task :
      log.name ? '未运行 · 最近一次训练记录' : '未运行';
    $('#trainHint').hidden = !!current.running;
  }
  async function action(fn) {
    if (working) return;
    working = true;
    ++requestId;
    controls();
    try { await fn(); }
    catch (e) { error(e); }
    finally { working = false; controls(); }
  }
  function values() {
    return Object.fromEntries(fields.map(el => [el.name,
      el.type === 'checkbox' ? String(el.checked) : el.value.trim()]));
  }
  function showOptions() {
    const v = values();
    const batch = +v.batch_size * +v.grad_accum, positions = batch * +v.block_size;
    const count = n => Number.isSafeInteger(n) && n > 0 ? n.toLocaleString('zh-CN') : '—';
    const modelName = v.model.replace(/\.(pt|pth)$/i, '');
    $('#trainTarget').textContent = '输出到 model/' + (modelName || '<模型名>') + '/';
    $('#trainBatchHint').textContent = '有效批量 ' + count(batch);
    $('#trainPositions').textContent = '每步最多 ' + count(positions) + ' 个位置，问答中的问题和填充不计入损失。';
    const badHead = +v.n_head > 0 && +v.n_embd % +v.n_head !== 0;
    $('#trainShape').dataset.type = badHead ? 'error' : '';
    $('#trainShape').textContent = badHead ? '隐藏维度必须能被注意力头数整除。' :
      '每个注意力头 ' + count(+v.n_embd / +v.n_head) + ' 维。启用梯度检查点可节省显存。';
    const pct = n => (+n * 100).toLocaleString('zh-CN', {maximumFractionDigits:2}) + '%';
    $('#trainMix').textContent = '混合语料从 ' + pct(v.qa_ramp_start) + ' 进度开始，将问答批次从 ' +
      pct(v.qa_ratio_start) + ' 过渡到 ' + pct(v.qa_ratio_end) + '。单一语料自动使用可用类型。';
    const noSave = +v.keep_best_checkpoints === 0 && (!+v.save_every || !+v.keep_forced_checkpoints);
    $('#trainRetention').dataset.type = noSave ? 'warn' : '';
    $('#trainRetention').textContent = noSave ? '当前设置不保留可续训的断点，仍会导出最佳推理权重。' :
      '间隔为 0 时不定时存档。保留数为 0 时不保留，-1 表示不限制。';
    $('#trainCorpora').value = v.data_path.replaceAll('\\', '/').replace(/\/$/, '');
    if ($('#trainCorpora').selectedIndex < 0) $('#trainCorpora').selectedIndex = 0;
    field('n_embd').setCustomValidity(badHead ? '隐藏维度必须能被注意力头数整除' : '');
    field('model').setCustomValidity(!modelName || /[\\/:*?"<>|]/.test(modelName) ||
      modelName.startsWith('.') || modelName.endsWith('.') || /^finetune$/i.test(modelName)
      ? '请填写独立的模型名称，不能使用路径或 finetune' : '');
    field('data_path').setCustomValidity(v.data_path ? '' : '请填写语料目录');
    field('cache_dir').setCustomValidity(v.cache_dir ? '' : '请填写缓存根目录');
    field('max_vocab').setCustomValidity(+v.max_vocab > 0 && +v.max_vocab < 8 ? '词表上限为 0 或 8 到 65536' : '');
    for (const key of ['lr', 'grad_clip']) {
      field(key).setCustomValidity(+v[key] <= 0 ? '请输入大于 0 的数值' : '');
    }
    for (const key of ['val_frac', 'qa_focus_ratio']) {
      field(key).setCustomValidity(+v[key] <= 0 || +v[key] >= 1 ? '比例必须大于 0、小于 1' : '');
    }
    for (const key of ['qa_ramp_start', 'dropout']) {
      field(key).setCustomValidity(+v[key] >= 1 ? '比例必须小于 1' : '');
    }
    for (const key of ['q_field', 'a_field']) {
      field(key).setCustomValidity(!v[key] && (v.q_field || v.a_field)
        ? '问题字段和回答字段需成对填写' : '');
    }
    return JSON.stringify(v);
  }
  function changed() {
    dirty = showOptions() !== initial;
    notice(initialNote);
    controls();
  }
  function showForm(show) {
    form.hidden = !show;
    $('#trainLayout').classList.toggle('wide', !show);
    $('#trainToggleForm').textContent = show ? '收起参数' : '展开参数';
    $('#trainToggleForm').setAttribute('aria-expanded', String(show));
    requestAnimationFrame(fitTrainTerm);
  }
  function fill(name) {
    setConfigOptions(selector, CONFIGS, name);
    const preset = CONFIGS.find(c => c.name === selector.value);
    selected = preset?.name || '';
    if (!selected) selector.replaceChildren(new Option('新配置 · 请另存为', ''));
    const description = $('#trainDescription');
    description.textContent = preset?.desc || '';
    description.hidden = !description.textContent;
    baseline = preset?.props || {};
    const data = {...TRAIN_DEFAULTS, ...baseline};
    if (!baseline.model && baseline.out_path) data.model = baseline.out_path.replace(/^model[\\/]/, '');
    for (const el of fields) {
      const value = data[el.name] ?? '';
      if (typeof TRAIN_DEFAULTS[el.name] === 'boolean') {
        const checked = /^(true|1|yes|y|on)$/i.test(String(value));
        if (el.type === 'checkbox') el.checked = checked;
        else el.value = String(checked);
      } else el.value = value;
    }
    dirty = false;
    ready = true;
    initial = showOptions();
    notice(selected ? initialNote : '填好参数后请先另存为训练配置。');
    controls();
  }
  function configUpdated(name) {
    if (!ready) return fill(name);
    if (name !== selected) return;
    if (!dirty && !working && !current.running) fill(name);
    else if (dirty) notice('配置页已更新同名配置。当前草稿已保留，请重新载入或另存为。');
  }
  async function scan() {
    const select = $('#trainCorpora');
    select.disabled = $('#trainRefresh').disabled = true;
    try {
      const r = await api('corpora');
      if (!r.ok) throw new Error(r.error || '语料列表读取失败');
      select.replaceChildren(new Option('从 res 选择语料目录', ''),
        ...(r.corpora || []).map(c => new Option(c.dir, c.dir)));
      scanned = true;
      showOptions();
    } catch (e) {
      select.replaceChildren(new Option('请手动填写或浏览语料目录', ''));
      error(e);
    } finally { select.disabled = $('#trainRefresh').disabled = false; }
  }
  async function persist(create, updates) {
    let name = selected;
    if (create) {
      name = await askText({title:'另存训练配置', message:'保存到 properties/train/。另存配置不会改变模型名称。',
                            placeholder:'例如 my_chat', confirmText:'另存为', maxlength:100});
      if (!name?.trim()) return;
      name = name.trim().replace(/\.properties$/i, '') + '.properties';
    }
    // 原文件未写出的可选参数继续继承引擎默认值，避免一次保存改写无关配置。
    const props = Object.fromEntries(Object.entries(updates).filter(([key, v]) =>
      create || key in baseline || key === 'model' || String(TRAIN_DEFAULTS[key]) !== v));
    await post('config/save', {kind:'train', name, updates:props, create, expected:create ? undefined : baseline});
    await loadTrainConfigs();
    fill(name);
    syncTrainPicker(name);
    notice('已保存至 properties/train/' + name, 'ok');
    await loadChatConfigs();
    revealNotice();
  }
  async function check(updates) {
    notice('正在核对语料目录、输出目录、断点和环境…');
    const plan = await post('train/check', {updates});
    const resume = plan.resume_step == null ? plan.resume_error :
      '发现第 ' + plan.resume_step + ' 步断点，启动时还会核对语料、词表和权重摘要。';
    const summary = plan.environment_error || '参数和依赖检查通过';
    notice(summary + '\n语料 ' + plan.files + ' 个文件 · ' + cacheBytes(plan.bytes) + ' · ' + plan.corpus +
      '\n输出 ' + plan.output + (plan.existing ? '（从零训练将替换同名推理权重）' : '') +
      '\n续训 ' + resume, plan.environment_error ? 'error' : plan.existing ? '' : 'ok');
    revealNotice();
    return plan;
  }
  function status(next) {
    const ended = !next.running && (current.running || (next.log && next.log !== current.log && !!current.log));
    current = next;
    // 「配置」页保存的新参数只对下一次运行生效，任务结束后再同步到表单。
    if (ended && !dirty && CONFIGS.some(c => c.name === selected && c.props !== baseline)) {
      fill(selected);
    } else if (next.running && !dirty && next.config !== selected && CONFIGS.some(c => c.name === next.config)) {
      fill(next.config);
    }
    controls();
    if (next.log === log.name) monitor.setMaximum(next.max_iters);
    if (next.running) notice('输出目录 ' + next.output);
    else if (ended && !dirty) {
      if (next.stopped) notice('已停止。继续训练将从最近的完整断点恢复。');
      else if (next.exit_code === 0) {
        notice('最佳模型已保存至 ' + next.output, 'ok');
        loadChatConfigs().catch(error);
      } else notice('训练未完成，请查看日志中的错误信息。', 'error');
    }
    return ended;
  }
  async function replay() {
    await log.replay();
    if (log.name === current.log) monitor.setMaximum(current.max_iters);
    controls();
  }
  async function sync(force = false) {
    if (!active() || working) return;
    const id = ++requestId;
    try {
      const r = await api('train/status');
      if (id !== requestId || !active() || working) return;
      if (!r.ok) throw new Error(r.error || '无法获取训练状态');
      const ended = status(r);
      if (force || ended || (r.log && r.log !== log.name)) await replay();
    } catch (e) { if (id === requestId) error(e); }
  }
  async function activate() {
    requestAnimationFrame(fitTrainTerm);
    if (!scanned) scan();
    await sync(true);
  }
  async function start(resume, updates) {
    const plan = await check(updates);
    if (plan.environment_error) return;
    if (resume && plan.resume_step == null) return notice(plan.resume_error, 'error');
    if (!resume && plan.existing && !window.confirm('从零训练保存时会替换已有模型的推理权重。\n' +
        plan.output + '\n要保留原模型，请取消并修改模型名称。确定从零训练吗？')) return;
    if (dirty) await persist(false, updates);
    const result = await post('train/start', {config:selected, resume, updates});
    status(result);
    if (!result.running && result.exit_code) notice('训练启动失败，请查看日志。', 'error');
    await replay();
    if (active()) $('#trainMonitor').scrollIntoView({block:'nearest'});
  }
  function withForm(fn) {
    if (!form.reportValidity()) return;
    const updates = values();
    return action(() => fn(updates));
  }
  for (const el of fields) {
    el.title = el.name + ' · ' + (KEY_INFO[el.name] || '');
    if (el.tagName === 'SELECT') el.required = true;
  }
  form.onsubmit = e => e.preventDefault();
  form.oninput = e => { if (e.target.name) changed(); };
  form.addEventListener('invalid', e => {
    if (form.hidden) showForm(true);
    const group = e.target.closest('details');
    if (group) group.open = true;
  }, true);
  selector.onchange = () => {
    if (dirty && !window.confirm('切换配置会放弃当前更改，继续切换吗？')) {
      selector.value = selected;
      return;
    }
    fill(selector.value);
    syncTrainPicker(selected);
    showForm(true);
  };
  $('#trainReload').onclick = () => action(async () => {
    if (dirty && !window.confirm('重新载入会放弃当前更改，继续吗？')) return;
    await loadTrainConfigs();
    fill(selected);
    syncTrainPicker(selected);
  });
  $('#trainToggleForm').onclick = () => {
    showForm(form.hidden);
    if (!form.hidden) form.scrollIntoView({block:'nearest'});
  };
  $('#trainEnv').onclick = () => activateTab('env');
  $('#trainRefresh').onclick = scan;
  $('#trainCorpora').onchange = e => {
    if (!e.target.value) return;
    field('data_path').value = e.target.value;
    changed();
  };
  $('#trainBrowse').onclick = () => action(async () => {
    const r = await post('train/pick', {});
    if (r.path) {
      field('data_path').value = r.path;
      changed();
    }
  });
  $('#trainSave').onclick = () => withForm(data => persist(false, data));
  $('#trainSaveAs').onclick = () => withForm(data => persist(true, data));
  $('#trainCheck').onclick = () => withForm(check);
  $('#btnTrainStart').onclick = () => withForm(data => start(false, data));
  $('#btnTrainResume').onclick = () => withForm(data => start(true, data));
  $('#btnTrainStop').onclick = () => action(async () => {
    status(await post('train/stop', {}));
    await replay();
  });
  return {activate, sync, replay, onRaw:log.onRaw, controls, configUpdated};
})();
