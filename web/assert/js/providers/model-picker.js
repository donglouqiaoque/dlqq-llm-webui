function thinkingSelect(kind) {
  return kind === 'chat' ? $('#chatThinking') : $('#agentThinking');
}

function updateModelButton(kind) {
  const btn = $(kind === 'chat' ? '#btnChatModel' : '#btnAgentModel');
  if (!btn) return;
  const sel = kind === 'chat' ? $('#chatConfig') : $('#agentModel');
  setModelButtonLabel(btn, sel, thinkingSelect(kind));
}

function setModelButtonLabel(btn, sel, think) {
  const opt = sel && sel.selectedOptions && sel.selectedOptions[0];
  let label = opt ? opt.textContent.trim() : '选择模型';
  if (!sel || !sel.value) label = '选择模型';
  // 关闭仍沿用旧行为不在按钮上占位；Default 要显示，表示当前不传思考参数。
  const level = think && think.value && think.value !== 'off'
    ? ' · ' + thinkingLabel(think.value) : '';
  btn.textContent = label + level + ' ▾';
  btn.title = label + (level ? '（推理等级' + level.replace(' · ', '') + '）' : '');
}

function openModelMenu(kind) {
  const anchor = $(kind === 'chat' ? '#btnChatModel' : '#btnAgentModel');
  const sel = kind === 'chat' ? $('#chatConfig') : $('#agentModel');
  const think = thinkingSelect(kind);
  if (!anchor || !sel) return;
  showModelChoices(anchor, sel, think, value => {
    sel.value = value;
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    const state = composerState(kind);
    if (state) {
      if (kind === 'chat') state.config = value;
      else state.model = value;
    }
    updateModelButton(kind);
    closePopover();
    openModelMenu(kind);
  }, value => {
    think.value = value;
    const state = composerState(kind);
    if (state) state.thinking = value;
    if (kind === 'chat') {
      if (state) chatSyncState(state);
      updateChatContextMeter();
    } else {
      if (state) agentSyncState(state);
      updateAgentContextMeter();
    }
    updateModelButton(kind);
    if (state && state.history && state.history.length) {
      if (kind === 'chat') saveChatState(state);
      else saveAgentState(state);
    }
    closePopover(true);
  });
}

function matchesModelName(name, query) {
  const text = String(name || '').toLowerCase();
  const q = String(query || '').trim().toLowerCase();
  if (!q || text.includes(q)) return true;
  const compact = value => value.replace(/[\s_-]+/g, '');
  return !!compact(q) && compact(text).includes(compact(q));
}

function showModelChoices(anchor, sel, think, chooseModel, chooseLevel) {
  const pop = el('div', 'popmenu model-choices');
  pop.appendChild(el('div', 'pophead', '模型'));
  const allOptions = [...sel.options].filter(o => o.value && !o.disabled);
  const hasLevels = think && [...think.options].some(opt => opt.value && opt.value !== 'default');
  // 长列表会把底部的推理等级挤到视口外，未配置提示放在搜索框上方。
  if (think && sel.value && allOptions.length && !hasLevels) {
    pop.appendChild(el('div', 'thinking-empty', '模型未配置思考等级，使用模型默认的思考等级。'));
  }
  if (!allOptions.length) {
    pop.appendChild(el('div', 'popempty', '没有可用模型'));
  } else {
    const pageSize = 12;
    let page = 0;
    let filtered = allOptions;
    let search = null;
    if (allOptions.length > 8) {
      search = document.createElement('input');
      search.type = 'search';
      search.className = 'popsearch';
      search.placeholder = '搜索模型';
      pop.appendChild(search);
    }
    const list = el('div', 'model-list');
    pop.appendChild(list);
    const pager = el('div', 'poprow model-pager');
    pop.appendChild(pager);
    const render = () => {
      list.replaceChildren();
      pager.replaceChildren();
      const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
      page = Math.max(0, Math.min(page, pages - 1));
      const slice = filtered.slice(page * pageSize, (page + 1) * pageSize);
      if (!slice.length) list.appendChild(el('div', 'popempty', '没有匹配模型'));
      slice.forEach(opt => {
        const item = el('button', 'popitem' + (opt.value === sel.value ? ' on' : ''));
        item.type = 'button';
        item.appendChild(el('span', '', opt.textContent.trim()));
        if (opt.value === sel.value) item.appendChild(el('span', 'tag', '当前'));
        item.onclick = () => chooseModel(opt.value);
        list.appendChild(item);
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
    if (search) {
      search.oninput = () => {
        const q = search.value.trim().toLowerCase();
        filtered = allOptions.filter(opt => matchesModelName(opt.textContent, q));
        page = 0;
        render();
      };
    }
    render();
  }
  if (hasLevels) {
    pop.appendChild(el('div', 'popsep'));
    pop.appendChild(el('div', 'pophead', '推理等级'));
    [...think.options].forEach(opt => {
      const item = el('button', 'popitem' + (opt.value === think.value ? ' on' : ''));
      item.type = 'button';
      item.appendChild(el('span', '', opt.textContent.trim()));
      if (opt.value === think.value) item.appendChild(el('span', 'tag', '当前'));
      item.onclick = () => chooseLevel(opt.value);
      pop.appendChild(item);
    });
  }
  openPopover(anchor, pop);
}
