function modelHasImages(kind) {
  if (kind === 'chat') {
    const c = CHAT_CONFIGS.find(x => x.name === $('#chatConfig').value) || {};
    return (c.input_modalities || ['text']).includes('image');
  }
  const m = AGENT_MODELS.find(x => x.name === $('#agentModel').value) || {};
  return (m.input_modalities || ['text']).includes('image');
}

function imageDraft(kind, create = false) {
  const state = kind === 'chat'
    ? CHAT_STATES.get(CURRENT_CHAT_SESSION)
    : AGENT_STATES.get(CURRENT_AGENT_SESSION);
  if (state) {
    if (!Array.isArray(state.images)) state.images = [];
    return state.images;
  }
  if (create) {
    if (!CURRENT_CHAT_SESSION && kind === 'chat') CURRENT_CHAT_SESSION = newSessionId();
    if (!CURRENT_AGENT_SESSION && kind === 'agent') CURRENT_AGENT_SESSION = newSessionId();
    const st = kind === 'chat'
      ? chatEnsureState(CURRENT_CHAT_SESSION)
      : agentEnsureState(CURRENT_AGENT_SESSION);
    st.loaded = true;
    st.images = [];
    return st.images;
  }
  return kind === 'chat' ? CHAT_IMAGES : AGENT_IMAGES;
}

function composerSessionId(kind) {
  let id = kind === 'chat' ? CURRENT_CHAT_SESSION : CURRENT_AGENT_SESSION;
  if (!id) {
    id = newSessionId();
    if (kind === 'chat') CURRENT_CHAT_SESSION = id;
    else CURRENT_AGENT_SESSION = id;
  }
  return id;
}

function fileState(kind, create = false) {
  const id = kind === 'chat' ? CURRENT_CHAT_SESSION : CURRENT_AGENT_SESSION;
  let state = id ? (kind === 'chat' ? CHAT_STATES.get(id) : AGENT_STATES.get(id)) : null;
  if (!state && create) {
    state = kind === 'chat'
      ? chatEnsureState(composerSessionId('chat'))
      : agentEnsureState(composerSessionId('agent'));
    state.loaded = true;
  }
  if (state && !Array.isArray(state.files)) state.files = [];
  return state;
}

function fileDraft(kind, create = false) {
  const state = fileState(kind, create);
  return state ? state.files : [];
}

function clearFiles(kind) {
  const files = fileDraft(kind);
  files.length = 0;
  renderFileChips(kind);
}

function renderFileChips(kind) {
  const box = $('#' + kind + 'Files');
  if (!box) return;
  const files = fileDraft(kind);
  box.innerHTML = '';
  files.forEach((file, i) => {
    const chip = el('div', 'filechip');
    chip.appendChild(el('span', 'fname', file.name || '附件'));
    const path = el('span', 'fpath', file.path || '');
    path.title = file.path || '';
    chip.appendChild(path);
    const del = el('button', '', '×');
    del.type = 'button';
    del.title = '移除附件';
    del.onclick = () => {
      files.splice(i, 1);
      renderFileChips(kind);
      renderComposerPrimary(kind);
    };
    chip.appendChild(del);
    box.appendChild(chip);
  });
}

// 浏览器不能提供普通文件的原始绝对路径，只能先缓存到 .cache 再追加缓存路径。
async function addTextFiles(kind, files) {
  const list = [...(files || [])].filter(Boolean);
  if (!list.length) return;
  const accepted = [];
  list.forEach(file => {
    const name = file.name || '';
    if (!/\.(txt|md)$/i.test(name)) {
      toast('只支持 .txt / .md 文本文件：' + name);
      return;
    }
    if (file.size > 1024 * 1024) {
      toast('文本文件不能超过 1MB：' + name);
      return;
    }
    accepted.push(file);
  });
  if (!accepted.length) return;
  const targetState = fileState(kind, true);
  const draft = targetState.files;
  const sid = targetState.id;
  const bump = delta => {
    targetState.filePending = Math.max(0,
      (targetState.filePending || 0) + delta);
  };
  bump(accepted.length);
  if (composerState(kind) === targetState) renderComposerPrimary(kind);
  for (const file of accepted) {
    try {
      const content = await file.text();
      const r = await api('attachments', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sid, name: file.name, content }),
      });
      if (!r.ok) {
        toast(r.error || '文件缓存失败：' + file.name);
        continue;
      }
      draft.push({ name: r.name || file.name, path: r.path || '', size: r.size || 0 });
    } catch (e) {
      toast('文件读取失败：' + file.name);
    } finally {
      bump(-1);
      // 异步返回时可能已切到别的会话；只更新发起附件的会话 DOM。
      if (composerState(kind) === targetState) {
        renderFileChips(kind);
        renderComposerPrimary(kind);
      }
    }
  }
}

function filePending(kind) {
  const state = composerState(kind);
  if (state && typeof state.filePending === 'number') return state.filePending;
  return FILE_PENDING[kind] || 0;
}

function attachmentLines(kind) {
  return fileDraft(kind).filter(f => f.path)
    .map(f => `[附件] ${f.path}`);
}

function userMessageContent(text, kind) {
  let full = String(text || '');
  const lines = attachmentLines(kind);
  if (lines.length) {
    full = full ? `${full}\n\n${lines.join('\n')}` : lines.join('\n');
  }
  return messageWithImages(full, imageDraft(kind));
}

function messageWithImages(full, images) {
  if (!images.length) return full;
  const content = [];
  if (full) content.push({ type: 'text', text: full });
  images.forEach(url => content.push({ type: 'image_url',
                                       image_url: { url } }));
  return content;
}

function renderImagePreviews(kind) {
  const box = $('#' + kind + 'Images');
  const images = imageDraft(kind);
  box.innerHTML = '';
  images.forEach((url, i) => {
    const thumb = el('div', 'imgthumb');
    const img = el('img');
    img.src = url;
    img.alt = '待发送图片';
    img.title = '点击查看大图';
    thumb.appendChild(img);
    const del = el('button', '', '×');
    del.type = 'button';
    del.title = '移除图片';
    del.onclick = () => {
      images.splice(i, 1);
      renderImagePreviews(kind);
    };
    thumb.appendChild(del);
    box.appendChild(thumb);
  });
  renderComposerPrimary(kind);
}

function imagePending(kind) {
  const state = composerState(kind);
  if (state && typeof state.imagePending === 'number') return state.imagePending;
  return IMAGE_PENDING[kind] || 0;
}

function addImages(kind, files) {
  if (!modelHasImages(kind)) {
    toast('当前模型未声明图片输入');
    return;
  }
  let targetState = composerState(kind);
  const images = imageDraft(kind, true);
  if (!targetState) targetState = composerState(kind);
  if (!targetState) return;
  const incoming = [...(files || [])].filter(
    file => file && file.type && file.type.startsWith('image/'));
  if (!incoming.length) return;
  const remaining = Math.max(0, 4 - images.length);
  if (incoming.length > remaining) {
    toast(remaining > 0 ? '最多只能添加 4 张图片' : '已经有 4 张待发送图片');
  }
  const accepted = incoming.slice(0, remaining);
  if (!accepted.length) return;
  const batch = new Array(accepted.length);
  let left = accepted.length;
  const bump = delta => {
    targetState.imagePending = Math.max(0,
      (targetState.imagePending || 0) + delta);
  };
  bump(accepted.length);
  if (composerState(kind) === targetState) renderComposerPrimary(kind);
  const finish = () => {
    if (left > 0) return;
    const valid = batch.filter(Boolean);
    if (valid.length) images.push(...valid);
    if (composerState(kind) === targetState) renderImagePreviews(kind);
  };
  accepted.forEach((file, index) => {
    if (file.size > 6 * 1024 * 1024) {
      toast('图片不能超过 6MB');
      left -= 1;
      bump(-1);
      finish();
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      batch[index] = String(reader.result || '');
      left -= 1;
      bump(-1);
      finish();
    };
    reader.onerror = () => {
      left -= 1;
      bump(-1);
      finish();
    };
    reader.readAsDataURL(file);
  });
}

function clipboardFiles(dt) {
  const files = [];
  if (!dt) return files;
  for (const item of dt.items || []) {
    if (item.kind !== 'file') continue;
    const file = item.getAsFile();
    if (file) files.push(file);
  }
  if (!files.length) {
    for (const file of dt.files || []) files.push(file);
  }
  return files;
}

function handleComposerPaste(kind, event) {
  const dt = event.clipboardData;
  if (!dt) return;
  // 生成的会话也允许粘贴附件：附件先进入当前草稿，发送/排队/插话时
  // 继续走 userMessageContent() 的附件链路；发送按钮的 pending 校验会
  // 阻止“附件还没读完就发送”。不再用 busy 直接拦截粘贴。
  const files = clipboardFiles(dt);
  const images = files.filter(f => f.type && f.type.startsWith('image/'));
  const texts = files.filter(f => /\.(txt|md)$/i.test(f.name || ''));
  if (images.length) {
    const hasText = [...(dt.items || [])].some(
      item => item.kind === 'string' && item.type === 'text/plain');
    if (!hasText) event.preventDefault();
    addImages(kind, images);
  }
  if (texts.length) {
    event.preventDefault();
    addTextFiles(kind, texts);
  }
}

function clearImages(kind) {
  const images = imageDraft(kind);
  images.length = 0;
  renderImagePreviews(kind);
}

