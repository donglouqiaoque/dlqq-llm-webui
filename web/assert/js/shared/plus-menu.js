function exportConversation(kind) {
  const state = composerState(kind);
  if (!state || !state.history.length) return toast('当前会话还没有内容');
  const lines = state.history.map(msg => {
    const parts = contentParts(msg.content);
    const role = msg.role === 'user' ? '用户' : '助手';
    const ts = msg.ts ? ` · ${msg.ts}` : '';
    let text = `## ${role}${ts}\n\n${parts.text || ''}`;
    if (parts.images.length) text += `\n\n（含 ${parts.images.length} 张图片）`;
    return text;
  });
  const blob = new Blob([`# ${state.title || '会话'}\n\n` + lines.join('\n\n') + '\n'],
                        { type: 'text/markdown;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = (state.title || '会话') + '.md';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function openPlusMenu(kind) {
  const anchor = $(kind === 'chat' ? '#btnChatPlus' : '#btnAgentPlus');
  if (!anchor) return;
  const pop = el('div', 'popmenu');
  const add = (icon, label, fn) => {
    const item = el('button', 'popitem');
    item.type = 'button';
    item.appendChild(el('span', 'ico', icon));
    item.appendChild(el('span', '', label));
    item.onclick = fn;
    pop.appendChild(item);
  };
  add('🖼', '图片', () => {
    closePopover();
    $(kind === 'chat' ? '#chatImageInput' : '#agentImageInput').click();
  });
  add('📄', '文本文件（.txt / .md）', () => {
    closePopover();
    $(kind === 'chat' ? '#chatFileInput' : '#agentFileInput').click();
  });
  pop.appendChild(el('div', 'popsep'));
  pop.appendChild(el('div', 'pophead', '指令'));
  if (kind === 'agent') {
    add('✂', '压缩上下文', () => {
      closePopover();
      agentCompact();
    });
  }
  add('⤓', '导出会话 Markdown', () => {
    closePopover();
    exportConversation(kind);
  });
  add('⚙', '模型与思考等级', () => {
    closePopover();
    openModelMenu(kind);
  });
  openPopover(anchor, pop);
}
