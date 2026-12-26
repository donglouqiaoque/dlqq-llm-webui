function selectedChatConfig(name) {
  return CHAT_CONFIGS.find(c => c.name === name) || null;
}
function selectedServiceConfig(name) {
  return SERVICE_CONFIGS.find(c => c.name === name) || null;
}

function thinkingLabel(value) {
  const labels = { default: 'Default', off: '关闭', on: '开启',
                   low: '低', medium: '中', high: '高',
                   minimal: '最低', max: '最高', xhigh: '超高' };
  return Object.hasOwn(labels, value) ? labels[value] : value;
}

function thinkingAvailable(info) {
  if (!info || info.supported === false) return false;
  if (info.reasoning_efforts && Object.keys(info.reasoning_efforts).length) return true;
  if (Array.isArray(info.values) && info.values.length) return true;
  return false;
}

function fillThinkingSelect(select, info) {
  if (!select) return;
  const old = select.value;
  if (!info || info.supported === false) {
    select.innerHTML = '';
    return;
  }
  let values = info.reasoning_efforts && Object.keys(info.reasoning_efforts).length
    ? Object.keys(info.reasoning_efforts)
    : (Array.isArray(info.values) ? info.values.map(String) : []);
  values = [...new Set(values.filter(v => v && v !== 'default'))];
  if (!values.length) {
    select.innerHTML = '';
    return;
  }
  // Default 表示不传思考等级，总是放在第一项，和 DSH 的模型菜单一致。
  values.unshift('default');
  select.replaceChildren(...values.map(v => new Option(thinkingLabel(v), v)));
  select.value = old && values.includes(old) ? old : 'default';
}
