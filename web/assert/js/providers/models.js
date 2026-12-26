function contextLabel(n, isDefault) {
  const v = n === 0 ? 0 : (Number(n) || 1000000);
  let text;
  if (v === 1050000) text = '1.05M';
  else if (v >= 1000000) text = (v / 1000000).toFixed(v % 1000000 ? 1 : 0) + 'M';
  else if (v >= 1000) text = (v / 1000).toFixed(v % 1000 ? 1 : 0) + 'K';
  else text = String(v);
  return text + (isDefault ? '（默认）' : '');
}

function modelCapacityLabel(n, isDefault) {
  return isDefault ? '未知（供应商默认）' : contextLabel(n, false);
}

function renderApiModels(models, ok, error) {
  const box = $('#apiModels');
  const search = $('#apiModelSearch');
  const render = () => {
    const filtered = (models || []).filter(m => matchesModelName(m.name, search.value));
    if (!error && models?.length && !filtered.length) {
      box.replaceChildren(el('div', 'empty', '没有匹配的模型'));
      return;
    }
    renderProviderModels(box, filtered, error, true);
  };
  search.oninput = render;
  render();
}

function renderProviderModels(box, models, error, editable) {
  box.innerHTML = '';
  if (error) {
    box.appendChild(el('div', 'muted', '检测失败：' + error));
    return;
  }
  models = models || [];
  if (!models.length) {
    box.innerHTML = '<div class="empty">启动时自动检测，或点【检测模型】</div>';
    return;
  }
  models.forEach(m => {
    const row = el('div', 'sigrow');
    const name = el('span', 'name', m.title || m.name || '');
    if (m.kind === 'special') {
      row.classList.add('special-model');
      row.append(name, el('span', 'muted', '专用接口 · 不用于对话或嵌入'));
      box.appendChild(row);
      return;
    }
    const tool = el('span', 'muted',
      m.kind === 'embedding' ? '类型：嵌入' :
      ('类型：对话 · 工具：' + (m.tool_use === 'native' ? '支持' :
        (m.tool_use === 'none' ? '不支持' : '未知'))));
    const input = (m.input_modalities || ['text']).includes('image')
      ? '输入：文本+图片' : '输入：文本';
    const think = m.thinking || {};
    let thinkText;
    if (m.kind === 'embedding') {
      thinkText = '思考：不适用';
    } else if (m.reasoning_efforts && Object.keys(m.reasoning_efforts).length) {
      thinkText = '思考：' + Object.keys(m.reasoning_efforts).map(thinkingLabel).join('/');
    } else if (think.supported === false) {
      thinkText = '思考：不支持';
    } else if (think.values && think.values.length) {
      thinkText = '思考：' + think.values.map(thinkingLabel).join('/');
    } else if (think.supported === true) {
      thinkText = '思考：未配置档位';
    } else {
      thinkText = '思考：未知';
    }
    const thinkEl = el('span', 'muted', thinkText);
    const cli = m.backend === 'cli';
    const ctxEl = el('span', 'muted',
      '上下文：' + modelCapacityLabel(m.context, m.context_default) +
      (cli && m.max_context ? ' / 最大 ' + contextLabel(m.max_context, false) : ''));
    const outEl = el('span', 'muted',
      (cli ? '输出预算：' : '输出：') + (cli && !m.output ? '自动' : modelCapacityLabel(m.output, m.output_default)));
    if (m.context_source === 'openai' || m.context_source === 'openai_family') {
      ctxEl.title = (m.context_source === 'openai' ? 'OpenAI 规格' : '沿用基础模型规格') +
        ' · ' + m.context.toLocaleString() + ' tokens';
    }
    row.appendChild(name);
    row.appendChild(tool);
    row.appendChild(el('span', 'muted', input));
    row.appendChild(thinkEl);
    row.appendChild(ctxEl);
    row.appendChild(outEl);
    if (editable) {
      if ((cli ? cliSelected : API_MODEL_SELECTED) === m.name) row.classList.add('selected');
      if (cli && (m.overridden || m.override_error)) name.textContent += m.override_error ? ' · 设置无效' : ' · 已自定义';
      row.title = '点击编辑模型能力';
      row.onclick = () => cli ? selectCliModel(m) : selectApiModel(m);
      row.tabIndex = 0;
      row.setAttribute('role', 'button');
      row.onkeydown = e => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); row.click(); }
      };
    }
    box.appendChild(row);
  });
}

function modelEffortMap(m) {
  if (m && m.reasoning_efforts && typeof m.reasoning_efforts === 'object') {
    return { ...m.reasoning_efforts };
  }
  const info = (m && m.thinking) || {};
  if (Array.isArray(info.values) && info.values.length) {
    const out = Object.create(null);
    info.values.forEach(v => { out[v] = v === 'off' ? null : v; });
    return out;
  }
  return null;
}

function selectApiModel(m, toggle = true) {
  const card = $('#apiModelEdit');
  const item = OPENAI_APIS.find(a => a.id === API_EDIT_ID);
  if (toggle && API_MODEL_SELECTED === m.name && card.style.display !== 'none') {
    API_MODEL_SELECTED = null;
    card.style.display = 'none';
    renderApiModels((item || {}).models || []);
    return;
  }
  API_MODEL_SELECTED = m.name;
  card.style.display = '';
  $('#apiModelLabel').textContent = m.name;
  const ov = (API_MODEL_OVERRIDES || {})[m.name] || {};
  const context = ov.context != null ? ov.context : (m.context_default ? '' : m.context);
  const output = ov.output != null ? ov.output : (m.output_default ? '' : m.output);
  $('#apiModelContext').value = context;
  $('#apiModelContext').placeholder = m.context_default ? '供应商默认' : contextLabel(m.context, false);
  $('#apiModelOutput').value = output;
  $('#apiModelOutput').placeholder = m.output_default ? '供应商默认' : contextLabel(m.output, false);
  const responses = m.output_field === 'max_output_tokens';
  const field = $('#apiModelOutputField');
  field.querySelector('[value="max_output_tokens"]').hidden = !responses;
  field.disabled = responses;
  bindCustomChoice(field, $('#apiModelCustomOutputField'),
                   responses ? m.output_field : ov.output_field || m.output_field || 'max_tokens');
  $('#apiModelReasonHint').textContent = responses
    ? 'OpenAI Responses 使用 max_output_tokens 和 reasoning.effort。Default 由模型决定，支持关闭的模型用 off 发送 none。'
    : '选择“自定义…”可以输入档位名称。右侧的 API 参数值写入 reasoning_effort，off 省略该字段。';
  $('#apiModelTool').value = ov.tool_use || m.tool_use || 'unknown';
  const inputs = ov.input_modalities || m.input_modalities || ['text'];
  $('#apiModelText').checked = inputs.includes('text');
  $('#apiModelImage').checked = inputs.includes('image');
  const efforts = !responses && Object.hasOwn(ov, 'reasoning_efforts') ? ov.reasoning_efforts : modelEffortMap(m);
  $('#apiModelReason').checked = !!efforts;
  renderReasonRows(efforts);
  renderApiModels((OPENAI_APIS.find(a => a.id === API_EDIT_ID) || {}).models || []);
}

const API_REASON_LEVELS = ['off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'];

function bindCustomChoice(select, custom, value, onChange) {
  const preset = [...select.options].some(option => !option.hidden && option.value && option.value === value);
  select.value = preset ? value : '';
  custom.value = preset ? '' : value;
  custom.hidden = preset;
  select.onchange = () => {
    custom.hidden = !!select.value;
    if (!custom.hidden) custom.focus();
    if (onChange) onChange();
  };
  custom.oninput = onChange || null;
}

function addReasonRow(level, value, prefix = 'api') {
  const box = $('#' + prefix + 'ModelReasonRows');
  const row = el('div', 'reasonrow');
  const sel = el('select', '', '');
  sel.setAttribute('aria-label', '档位名称');
  API_REASON_LEVELS.forEach(v => sel.add(new Option(v, v)));
  sel.add(new Option('自定义…', ''));
  const custom = el('input', 'reason-name');
  custom.type = 'text';
  custom.placeholder = '自定义档位名称';
  custom.setAttribute('aria-label', custom.placeholder);
  const input = el('input', 'reason-value');
  input.type = 'text';
  input.placeholder = prefix === 'cli' ? 'CLI 参数值' : 'API 参数值';
  input.setAttribute('aria-label', input.placeholder);
  input.value = value ?? '';
  input.disabled = level === 'off';
  let previous = level;
  bindCustomChoice(sel, custom, level, () => {
    const next = sel.value || custom.value.trim();
    input.disabled = next === 'off';
    if (input.disabled) input.value = '';
    else if (!input.value || input.value === previous) input.value = next;
    previous = next;
  });
  const del = el('button', '', '删除');
  del.onclick = () => row.remove();
  row.appendChild(sel);
  row.appendChild(custom);
  row.appendChild(input);
  row.appendChild(del);
  box.appendChild(row);
  $('#' + prefix + 'ModelReasonState').textContent = '已配置';
}

function renderReasonRows(efforts, prefix = 'api') {
  const box = $('#' + prefix + 'ModelReasonRows');
  const state = $('#' + prefix + 'ModelReasonState');
  box.innerHTML = '';
  if (!efforts) {
    state.textContent = '未启用';
    return;
  }
  Object.entries(efforts).forEach(([level, value]) => {
    if (level !== 'default') addReasonRow(level, value, prefix);
  });
  if (!box.children.length) addReasonRow('off', null, prefix);
  state.textContent = '已启用';
}

function readReasonRows(prefix = 'api') {
  const out = Object.create(null);
  $('#' + prefix + 'ModelReasonRows').querySelectorAll('.reasonrow').forEach(row => {
    const level = row.querySelector('select').value || row.querySelector('.reason-name').value.trim();
    if (!level) throw new Error('请填写自定义档位名称');
    if (level === 'default') throw new Error('default 是供应商默认档位，请换一个名称');
    if (Object.hasOwn(out, level)) throw new Error('档位名称重复：' + level);
    out[level] = level === 'off' ? null : row.querySelector('.reason-value').value.trim() || null;
  });
  if (!Object.keys(out).length) throw new Error('请添加档位，或取消启用推理等级');
  return out;
}

async function saveApiModel() {
  if (!API_EDIT_ID || !API_MODEL_SELECTED) return toast('先选择一个模型');
  const outputField = $('#apiModelOutputField').value || $('#apiModelCustomOutputField').value.trim();
  if (!outputField) return toast('请填写最大输出的请求字段名');
  let efforts = null;
  if ($('#apiModelReason').checked) {
    try { efforts = readReasonRows(); }
    catch (err) { return toast(err.message); }
  }
  const modalities = [];
  if ($('#apiModelText').checked) modalities.push('text');
  if ($('#apiModelImage').checked) modalities.push('image');
  const override = {
    context: $('#apiModelContext').value.trim() || null,
    output: $('#apiModelOutput').value.trim() || null,
    output_field: outputField,
    tool_use: $('#apiModelTool').value,
    input_modalities: modalities,
    reasoning_efforts: efforts,
  };
  if (!override.input_modalities.length) return toast('至少选择一种输入类型');
  return persistApiModel(override);
}

function resetApiModel() {
  return persistApiModel(null);
}

async function persistApiModel(override) {
  const apiId = API_EDIT_ID;
  const modelName = API_MODEL_SELECTED;
  if (!apiId || !modelName) return toast('先选择一个模型');
  const r = await api('openai/model', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ api_id: apiId, model: modelName, override: override || {} }),
  });
  if (!r.ok) return toast((override ? '保存失败：' : '恢复失败：') + (r.error || '未知错误'));
  const item = OPENAI_APIS.find(a => a.id === apiId);
  if (item) {
    item.models = r.models || item.models;
    item.model_overrides = r.overrides || {};
    if (apiId === API_EDIT_ID) {
      API_MODEL_OVERRIDES = item.model_overrides;
      const model = item.models.find(m => m.name === modelName);
      if (!override && model && API_MODEL_SELECTED === modelName) selectApiModel(model, false);
      else renderApiModels(item.models);
    }
  }
  await loadChatConfigs();
  await loadAgentConfigs();
  toast(override ? '模型设置已保存' : '已恢复检测值');
}

function apiFillForm(item) {
  $('#apiModelSearch').value = '';
  API_EDIT_ID = item ? (item.id || '') : '';
  API_MODEL_SELECTED = null;
  API_MODEL_OVERRIDES = (item && item.model_overrides) || {};
  const card = $('#apiModelEdit');
  if (card) card.style.display = 'none';
  $('#apiName').value = item ? (item.name || '') : '';
  $('#apiBaseURL').value = item ? (item.base_url || '') : '';
  $('#apiKeyEnv').value = item ? (item.api_key_env || '') : '';
  $('#apiKeyState').textContent = item
    ? (item.api_key_env
        ? (item.key_set ? '环境变量已设置' : '环境变量未设置')
        : '无需 Key')
    : '';
  renderApiModels(item ? (item.models || []) : [], item ? item.ok : false,
                  item ? item.error : '');
  $('#apiTestState').innerHTML = '';
  $('#apiState').textContent = item
    ? (item.ok ? `已检测 ${ (item.models || []).length } 个模型`
               : (item.error ? '检测失败' : '未检测'))
    : '新配置未保存';
}

function apiReadForm() {
  return {
    id: API_EDIT_ID,
    name: $('#apiName').value.trim(),
    base_url: $('#apiBaseURL').value.trim(),
    api_key_env: $('#apiKeyEnv').value.trim(),
  };
}

async function loadApiConfigs(preferredId) {
  const r = await api('openai/configs');
  OPENAI_APIS = r.apis || [];
  const sel = $('#apiSelect');
  const old = preferredId !== undefined ? preferredId : sel.value;
  sel.innerHTML = '<option value="">（新配置）</option>' + OPENAI_APIS.map(a =>
    `<option value="${a.id}">${a.name}</option>`).join('');
  const pick = OPENAI_APIS.some(a => a.id === old) ? old
    : (OPENAI_APIS[0] ? OPENAI_APIS[0].id : '');
  sel.value = pick;
  apiFillForm(OPENAI_APIS.find(a => a.id === pick) || null);
}

async function detectOpenAIApis() {
  try {
    const r = await api('openai/detect', { method: 'POST' });
    if (!r.ok) toast('API 检测失败：' + (r.error || '未知错误'));
  } catch (e) {
    toast('API 检测失败：' + e.message);
  }
}

async function saveApiConfig() {
  const item = apiReadForm();
  if (!item.name) return toast('请填写 API 名称');
  if (!item.base_url) return toast('请填写 Base URL');
  const list = OPENAI_APIS.map(a => ({
    id: a.id, name: a.name, base_url: a.base_url, api_key_env: a.api_key_env,
  }));
  const idx = API_EDIT_ID ? list.findIndex(x => x.id === API_EDIT_ID) : -1;
  if (idx >= 0) list[idx] = item;
  else list.push(item);
  const r = await api('openai/configs', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ apis: list }),
  });
  if (!r.ok) return toast('保存失败：' + (r.error || '未知错误'));
  OPENAI_APIS = r.apis || [];
  const saved = OPENAI_APIS.find(a => a.name === item.name);
  await loadApiConfigs(saved ? saved.id : '');
  await loadChatConfigs();
  await loadAgentConfigs();
  toast('API 配置已保存并检测模型');
}

async function deleteApiConfig() {
  if (!API_EDIT_ID) return toast('当前不是已保存的 API');
  if (!confirm('删除这个 API 配置？')) return;
  const list = OPENAI_APIS.filter(a => a.id !== API_EDIT_ID);
  const r = await api('openai/configs', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ apis: list.map(a => ({
      id: a.id, name: a.name, base_url: a.base_url, api_key_env: a.api_key_env,
    })) }),
  });
  if (!r.ok) return toast('删除失败：' + (r.error || '未知错误'));
  await loadApiConfigs('');
  await loadChatConfigs();
  await loadAgentConfigs();
  toast('已删除');
}

async function detectCurrentApi() {
  const item = apiReadForm();
  const box = $('#apiTestState');
  box.textContent = '检测中…';
  try {
    const r = await api('openai/test', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ api: item }),
    });
    if (!r.ok) {
      box.textContent = '失败：' + (r.error || '未知错误');
      return;
    }
    const models = r.models || [];
    renderApiModels(models, true, '');
    box.textContent = models.length
      ? `检测成功，可用模型 ${models.length} 个`
      : '检测成功，但 /models 没有返回模型';
    if (item.id) {
      // 三段刷新互相独立：Agent 配置失败不能阻止 Chat/API 模型列表刷新。
      try { await loadApiConfigs(item.id); }
      catch (e) { console.error('[api-detect] reload api', e && (e.stack || e)); }
      try { await loadChatConfigs(); }
      catch (e) { console.error('[api-detect] reload chat', e && (e.stack || e)); }
      try { await loadAgentConfigs(); }
      catch (e) { console.error('[api-detect] reload agent', e && (e.stack || e)); }
    }
  } catch (e) {
    console.error('[api-detect]', e && (e.stack || e));
    box.textContent = '失败：' + e.message;
  }
}
