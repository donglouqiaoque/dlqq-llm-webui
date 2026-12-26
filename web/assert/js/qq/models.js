function qqFillModels(session) {
  const sel = $('#qqModel');
  const settings = session && (qqModelSaves.get(session.id) || session);
  const selected = settings?.model;
  const allowed = Array.isArray(settings?.allowed_models) ? settings.allowed_models : [];
  const available = allowed.length
    ? qqModels.filter(m => allowed.includes(m.name)) : qqModels.slice();
  const options = available.map(m => new Option(m.label || m.name, m.name));
  if (!selected || !options.some(o => o.value === selected)) {
    const text = selected ? selected + '（不可用）' :
      (options.length ? '选择模型' : '没有可用的 Agent 模型');
    const placeholder = new Option(text, selected || '');
    placeholder.disabled = true;
    options.unshift(placeholder);
  }
  sel.replaceChildren(...options);
  sel.value = selected || '';
  const model = qqModels.find(m => m.name === selected);
  const think = $('#qqThinking');
  const info = model && {...model.thinking, reasoning_efforts:model.reasoning_efforts};
  fillThinkingSelect(think, thinkingAvailable(info) ? info : null);
  const level = settings?.thinking || 'default';
  think.value = [...think.options].some(o => o.value === level) ? level : 'default';
  const button = $('#btnQqModel');
  button.disabled = !session || !available.length || qqModelSaves.has(session.id);
  setModelButtonLabel(button, sel, think);
  const allowedBtn = $('#btnQqAllowedModels');
  if (allowedBtn) {
    allowedBtn.disabled = !session;
    allowedBtn.textContent = allowed.length ? `可选模型 ${allowed.length}/${qqModels.length} ▾` : '可选模型 全部 ▾';
  }
}

function qqFillDefaultThinking(modelName, level) {
  const select = $('#qqDefaultThinking');
  if (!select) return;
  const model = qqModels.find(m => m.name === modelName);
  const info = model && {...model.thinking, reasoning_efforts: model.reasoning_efforts};
  fillThinkingSelect(select, thinkingAvailable(info) ? info : null);
  const values = [...select.options].map(o => o.value);
  select.disabled = !values.length;
  select.value = values.includes(level) ? level : (values.includes('default') ? 'default' : (values[0] || ''));
}

function qqDefaultModelButtonLabel() {
  const button = $('#btnQqDefaultModel');
  const select = $('#qqDefaultModel');
  const think = $('#qqDefaultThinking');
  if (!button || !select) return;
  const label = select.selectedOptions[0]?.textContent.trim() || '选择模型';
  const level = think && think.value && think.value !== 'default'
    ? ' · ' + thinkingLabel(think.value) : '';
  button.textContent = `新会话默认模型：${label}${level} ▾`;
  button.title = `新会话默认模型：${label}${level ? `（${thinkingLabel(think.value)}）` : ''}`;
}

function qqRenderDefaultModel() {
  const select = $('#qqDefaultModel');
  const think = $('#qqDefaultThinking');
  const button = $('#btnQqDefaultModel');
  if (!select) return;
  if (!qqModels.length) {
    select.replaceChildren();
    if (think) think.replaceChildren();
    select.disabled = true;
    if (think) think.disabled = true;
    if (button) {
      button.disabled = true;
      button.textContent = '新会话默认模型：没有可用模型';
    }
    return;
  }
  const previous = (QQ_CFG && QQ_CFG.default_model) || '';
  select.replaceChildren(...qqModels.map(m => new Option(m.label || m.name, m.name)));
  select.value = qqModels.some(m => m.name === previous) ? previous : qqModels[0].name;
  select.disabled = false;
  qqFillDefaultThinking(select.value, (QQ_CFG && QQ_CFG.default_thinking) || 'default');
  if (button) button.disabled = false;
  qqDefaultModelButtonLabel();
}

function qqOpenDefaultModelMenu() {
  const button = $('#btnQqDefaultModel');
  const modelSelect = $('#qqDefaultModel');
  const thinkSelect = $('#qqDefaultThinking');
  if (!button || !modelSelect || !modelSelect.options.length) return;
  showModelChoices(button, modelSelect, thinkSelect,
    model => qqDefaultModelChosen(model),
    level => qqDefaultThinkingChosen(level));
}

async function qqSaveDefaultModel(model, thinking) {
  if (!model) return false;
  closePopover(true);
  try {
    const r = await api('qq/default-model', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model, thinking }),
    });
    if (!r.ok) throw new Error(r.error || '保存新会话默认模型失败');
    QQ_CFG = r.config || { ...(QQ_CFG || {}), default_model: model, default_thinking: thinking };
    qqModels = Array.isArray(r.models) ? r.models : qqModels;
    qqRenderDefaultModel();
    toast('新会话默认模型和思考等级已保存');
    return true;
  } catch (e) {
    qqRenderDefaultModel();
    toast('保存新会话默认设置失败：' + e.message);
    return false;
  }
}

async function qqDefaultModelChosen(model) {
  const think = $('#qqDefaultThinking');
  qqFillDefaultThinking(model, (QQ_CFG && QQ_CFG.default_thinking) || 'default');
  const saved = await qqSaveDefaultModel(model, think?.value || 'default');
  // 与其它模型菜单一致：选完模型后可继续选择该模型的思考等级。
  if (saved && !ACTIVE_POP && $('#qq').classList.contains('on')) qqOpenDefaultModelMenu();
}

function qqDefaultThinkingChosen(level) {
  qqSaveDefaultModel($('#qqDefaultModel').value, level);
}

function qqOpenAllowedModelsMenu() {
  const peer = qqSelectedPeer();
  const session = peer?.sessions.find(s => s.id === qqSelected);
  if (!peer || !session || !qqModels.length) return;
  const selected = new Set(Array.isArray(session.allowed_models)
    ? session.allowed_models : qqModels.map(m => m.name));
  const pop = el('div', 'popmenu model-choices');
  pop.appendChild(el('div', 'pophead', '本会话可选模型'));
  pop.appendChild(el('div', 'popdetail',
    '勾选后本会话只能在这些模型之间切换；全部不勾选表示不限制。'));
  let page = 0;
  let filtered = qqModels.slice();
  const search = document.createElement('input');
  search.type = 'search';
  search.className = 'popsearch';
  search.placeholder = '搜索模型';
  pop.appendChild(search);
  const list = el('div', 'model-list');
  pop.appendChild(list);
  const pager = el('div', 'poprow model-pager');
  pop.appendChild(pager);
  const actions = el('div', 'poprow');
  const allBtn = el('button', '', '全选');
  const noneBtn = el('button', '', '清空');
  const saveBtn = el('button', 'primary', '保存');
  allBtn.type = noneBtn.type = saveBtn.type = 'button';
  actions.append(allBtn, noneBtn, saveBtn);
  pop.appendChild(actions);
  const render = () => {
    list.replaceChildren();
    pager.replaceChildren();
    const pageSize = 12;
    const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
    page = Math.max(0, Math.min(page, pages - 1));
    filtered.slice(page * pageSize, (page + 1) * pageSize).forEach(model => {
      const row = el('label', 'popitem');
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = selected.has(model.name);
      check.onchange = () => {
        if (check.checked) selected.add(model.name);
        else selected.delete(model.name);
      };
      row.append(check, el('span', '', model.label || model.name));
      list.appendChild(row);
    });
    if (pages > 1) {
      const prev = el('button', '', '上一页');
      prev.type = 'button';
      prev.disabled = page <= 0;
      prev.onclick = () => { page -= 1; render(); };
      const info = el('span', '', `${page + 1} / ${pages}`);
      const next = el('button', '', '下一页');
      next.type = 'button';
      next.disabled = page >= pages - 1;
      next.onclick = () => { page += 1; render(); };
      pager.append(prev, info, next);
    }
  };
  search.oninput = () => {
    const q = search.value.trim().toLowerCase();
    filtered = qqModels.filter(m => matchesModelName(m.label || m.name, q));
    page = 0;
    render();
  };
  allBtn.onclick = () => {
    qqModels.forEach(m => selected.add(m.name));
    render();
  };
  noneBtn.onclick = () => {
    selected.clear();
    render();
  };
  saveBtn.onclick = async () => {
    saveBtn.disabled = true;
    try {
      const allSelected = qqModels.every(m => selected.has(m.name));
      const values = allSelected ? [] :
        qqModels.filter(m => selected.has(m.name)).map(m => m.name);
      const r = await api('qq/session/allowed-models', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({workspace_id: peer.id, session_id: qqSelected,
                              models: values}),
      });
      if (!r.ok) throw new Error(r.error || '保存可选模型失败');
      closePopover(true);
      await qqRefreshTree();
      toast(values.length ? '本会话可选模型已保存' : '本会话已取消模型限制');
    } catch (e) {
      toast(e.message);
      saveBtn.disabled = false;
    }
  };
  render();
  openPopover($('#btnQqAllowedModels'), pop);
}

function qqOpenModelMenu() {
  const peer = qqSelectedPeer();
  if (!peer) return;
  const sid = qqSelected;
  const modelSelect = $('#qqModel');
  const thinkSelect = $('#qqThinking');
  showModelChoices($('#btnQqModel'), modelSelect, thinkSelect,
    model => qqSaveModelChoice(peer.id, sid, model),
    thinking => qqSaveModelChoice(peer.id, sid, modelSelect.value, thinking));
}

async function qqSaveModelChoice(wid, sid, model, thinking) {
  closePopover(true);
  if (sid !== qqSelected || qqModelSaves.has(sid)) return;
  qqModelSaves.set(sid, {model, thinking});
  $('#btnQqModel').disabled = true;
  let saved = false;
  try {
    const r = await api('qq/session/model', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({workspace_id:wid, session_id:sid, model, thinking})});
    if (!r.ok) throw new Error(r.error || '会话模型保存失败');
    await qqRefreshTree();
    saved = true;
  } catch (e) {
    toast(e.message);
  } finally {
    qqModelSaves.delete(sid);
    qqRenderTree();
  }
  // 与 Agent 页一致，选完模型可以在同一菜单继续选择该模型支持的档位。
  if (saved && thinking === undefined && sid === qqSelected && !ACTIVE_POP &&
      $('#qq').classList.contains('on')) qqOpenModelMenu();
}
