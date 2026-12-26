function agentQueued(state) {
  if (!state) return [];
  if (!Array.isArray(state.queue)) state.queue = [];
  return state.queue;
}

function agentQueueParts(item) {
  // content 含完整正文和附件路径，旧会话的 text 可能只有截断的预览。
  const parts = contentParts(item.content);
  if (!parts.images.length && Array.isArray(item.images)) parts.images = item.images.slice();
  return parts;
}

function editAgentQueue(state, item) {
  const dialog = $('#agentQueueEditor');
  if (dialog.open || state.steeringItem === item) return;
  const input = $('#queueEditText'), files = $('#queueEditFiles');
  const add = $('#queueEditAdd'), save = $('#queueEditSave');
  const hint = $('#queueEditHint'), previews = $('#queueEditImages');
  const { text, images } = agentQueueParts(item);
  state.editingQueue = item;
  input.value = text;
  let reading = false;
  let replace = -1;
  const update = (error = '') => {
    $('#queueEditCount').textContent = `${input.value.length} 字符 · ${images.length}/4 张图片`;
    save.disabled = reading || (!input.value.trim() && !images.length);
    add.disabled = reading || images.length >= 4;
    hint.classList.toggle('error', !!error);
    hint.textContent = error || (reading ? '正在读取图片…' : '可粘贴或拖入图片 · 每张最多 6 MB');
    previews.querySelectorAll('button').forEach(b => { b.disabled = reading; });
  };
  const pick = index => {
    replace = index;
    files.multiple = index < 0;
    files.value = '';
    files.click();
  };
  const draw = () => {
    previews.replaceChildren();
    images.forEach((url, index) => {
      const card = el('div'), img = el('img');
      img.src = url;
      img.alt = `图片 ${index + 1}`;
      const swap = el('button', '', '替换'), remove = el('button', '', '移除');
      swap.type = remove.type = 'button';
      swap.onclick = () => pick(index);
      remove.onclick = () => { images.splice(index, 1); draw(); };
      card.append(img, swap, remove);
      previews.appendChild(card);
    });
    update();
  };
  const readImages = async (selection, index = -1) => {
    if (reading || !selection.length) return;
    if (selection.some(f => !f.type.startsWith('image/'))) return update('请选择图片文件');
    if (selection.some(f => f.size > 6 * 1024 * 1024)) return update('单张图片不能超过 6 MB');
    if (index < 0 && images.length + selection.length > 4) return update('最多添加 4 张图片');
    reading = true;
    update();
    try {
      const urls = await Promise.all(selection.map(file => new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = reader.onabort = reject;
        reader.readAsDataURL(file);
      })));
      if (index < 0) images.push(...urls);
      else images[index] = urls[0];
      reading = false;
      if (dialog.open && dialog.onclose === close) draw();
    } catch {
      reading = false;
      if (dialog.open && dialog.onclose === close) update('读取图片失败，请重新选择');
    }
  };
  const close = () => {
    state.editingQueue = null;
    dialog.onclose = dialog.onkeydown = dialog.onpaste = dialog.ondrop = dialog.ondragover = null;
    input.oninput = files.onchange = add.onclick = save.onclick = $('#queueEditCancel').onclick = null;
    input.value = files.value = '';
    previews.replaceChildren();
    if (state.queueDeferred) agentKickQueue(state);
  };
  dialog.onclose = close;
  input.oninput = () => update();
  add.onclick = () => pick(-1);
  files.onchange = () => readImages([...files.files], replace);
  dialog.onpaste = event => {
    const batch = clipboardFiles(event.clipboardData).filter(f => f.type.startsWith('image/'));
    if (!batch.length) return;
    if (!event.clipboardData.getData('text/plain')) event.preventDefault();
    readImages(batch);
  };
  dialog.ondragover = event => {
    if (event.dataTransfer.types.includes('Files')) event.preventDefault();
  };
  dialog.ondrop = event => {
    if (!event.dataTransfer.files.length) return;
    event.preventDefault();
    readImages([...event.dataTransfer.files]);
  };
  dialog.onkeydown = event => {
    if (event.key === 'Escape') event.stopPropagation();
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.isComposing) {
      event.preventDefault();
      save.click();
    }
  };
  $('#queueEditCancel').onclick = () => dialog.close();
  save.onclick = () => {
    if (save.disabled) return;
    if (!agentQueued(state).includes(item)) return update('队列已更新，请关闭后重新编辑');
    item.text = input.value;
    item.content = messageWithImages(item.text, images);
    // 图片只在 content 中保存一份，兼容旧版独立 images 字段。
    delete item.images;
    renderAgentQueue(state);
    dialog.close();
    if (!state.running && !state.backgroundRunning) saveAgentState(state);
  };
  draw();
  dialog.showModal();
  input.setSelectionRange(0, 0);
  input.scrollTop = 0;
}

function renderAgentQueue(state) {
  const bar = $('#agentQueueBar');
  if (!bar) return;
  if (!state || CURRENT_AGENT_SESSION !== state.id) {
    bar.hidden = true;
    bar.replaceChildren();
    return;
  }
  const items = agentQueued(state);
  bar.replaceChildren();
  bar.hidden = !items.length;
  if (!items.length) return;
  bar.appendChild(el('div', 'agent-queue-head', `排队消息 · ${items.length} 条`));
  items.forEach((item, index) => {
    const row = el('div', 'agent-queue-item');
    const parts = agentQueueParts(item);
    const label = el('span', 'agent-queue-text',
      `排队 ${index + 1}：${parts.text.slice(0, 100).replace(/\s+/g, ' ')}` +
      (parts.images.length ? ` · ${parts.images.length} 张图片` : ''));
    row.appendChild(label);
    const edit = el('button', '', '改');
    edit.type = 'button';
    edit.title = '编辑排队消息';
    edit.disabled = state.steeringItem === item;
    edit.onclick = () => editAgentQueue(state, item);
    row.appendChild(edit);
    const remove = el('button', '', '×');
    remove.type = 'button';
    remove.title = '删除排队消息';
    remove.disabled = state.steeringItem === item;
    remove.onclick = () => {
      items.splice(index, 1);
      renderAgentQueue(state);
    };
    row.appendChild(remove);
    if (state.running && state.id === CURRENT_AGENT_SESSION) {
      const steer = el('button', '', '插话');
      steer.type = 'button';
      steer.title = '把这条排队消息插话到当前运行轮次';
      steer.disabled = !!state.steeringItem;
      steer.onclick = async () => {
        if (state.steeringItem || !state.running || !items.includes(item)) return;
        if (parts.images.length && !modelHasImages('agent')) return toast('当前模型未声明图片输入');
        state.steeringItem = item;
        renderAgentQueue(state);
        const requestId = agentRequestId();
        const pending = state.turnOut
          ? agentSteerStep(state.turnOut, item.content, item.ts, true, requestId)
          : null;
        const posted = await agentPostSteer(
          state, item.content, item.ts, requestId);
        state.steeringItem = null;
        const delivered = pending && !pending.classList.contains('pending');
        if (posted?.accepted || delivered) {
          const pos = items.indexOf(item);
          if (pos >= 0) items.splice(pos, 1);
          toast(delivered ? '已注入' : '已插话，将在当前步骤结束后注入');
        } else {
          if (pending) pending.remove();
          toast(posted?.placement === 'queue'
            ? '本轮已停止接收插话，消息保留在队列中' : '插话请求失败，消息保留在队列中');
        }
        if (CURRENT_AGENT_SESSION === state.id) renderAgentQueue(state);
        if (state.queueDeferred) agentKickQueue(state);
      };
      row.appendChild(steer);
    }
    bar.appendChild(row);
  });
}

async function agentPostSteer(state, content, ts, requestId) {
  if (!state || !state.id) return null;
  const out = state.turnOut;
  if (out?.steerReady && (!(await out.steerReady) || state.turnOut !== out)) return null;
  try {
    const resp = await fetch(`/api/agent/inbox?t=${TOKEN}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: state.id, content, ts: ts || nowStamp(),
        request_id: requestId || '',
      }),
    });
    if (!resp.ok) return null;
    return await resp.json();
  } catch (e) {
    return null;
  }
}

function enqueueAgentMessage(state, text) {
  const content = userMessageContent(text, 'agent');
  const item = {
    text,
    content,
    ts: nowStamp(),
  };
  agentQueued(state).push(item);
  renderAgentQueue(state);
  return item;
}

function agentKickQueue(state) {
  if (!state || CURRENT_AGENT_SESSION !== state.id ||
      state.running || state.starting || state.backgroundRunning) return;
  setTimeout(() => {
    if (CURRENT_AGENT_SESSION !== state.id || state.running || state.starting ||
        state.backgroundRunning || state.deleted || !$('#agentModel')?.value) return;
    state.queueDeferred = !!(state.editingQueue || state.steeringItem);
    if (state.queueDeferred) return;
    const items = agentQueued(state);
    if (!items.length || (agentQueueParts(items[0]).images.length && !modelHasImages('agent'))) return;
    const next = items.shift();
    renderAgentQueue(state);
    agentSend({ queued: next });
  }, 0);
}
