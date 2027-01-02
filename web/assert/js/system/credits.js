// Each tab owns its request and DOM so responses can arrive in either order.
const loadCredits = (() => {
  const tabs = Array.from(document.querySelectorAll('#credits [data-credit]'));
  const requests = new Map();

  function disclosure(title) {
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = title;
    details.append(summary);
    return details;
  }

  function packages(rows, items) {
    const fragment = document.createDocumentFragment();
    for (const pkg of items) {
      const tr = document.createElement('tr');
      for (const value of [pkg.name, pkg.version, pkg.license]) tr.insertCell().textContent = value;
      const details = disclosure('版权与许可文件（' + pkg.files.length + '）');
      const credits = pkg.copyright.length ? pkg.copyright : ['作者（包元数据） ' + pkg.author];
      for (const entry of [...credits, ...pkg.files]) {
        const line = document.createElement('div');
        line.textContent = entry;
        details.append(line);
      }
      tr.insertCell().append(details);
      fragment.append(tr);
    }
    rows.replaceChildren(fragment);
  }

  function documents(container, files, runtime) {
    const libraries = disclosure('库许可证');
    const fragment = document.createDocumentFragment();
    for (const file of files) {
      const details = disclosure(file.path);
      if (file.path === runtime + '/THIRD-PARTY-NOTICES.txt') details.open = true;
      const pre = document.createElement('pre');
      pre.textContent = file.text;
      details.append(pre);
      if (file.path.includes('licenses/')) libraries.append(details);
      else fragment.append(details);
    }
    if (libraries.childElementCount > 1) fragment.append(libraries);
    container.replaceChildren(fragment);
  }

  async function fetchCredits(component, panel) {
    const status = panel.querySelector('.credit-status');
    status.textContent = '正在读取本机许可证…';
    try {
      const data = await api('licenses?component=' + component);
      if (!data.ok || data.component !== component) throw new Error(data.error || '无法获取许可清单');
      panel.querySelector('.credit-runtime').textContent = data.runtime;
      documents(panel.querySelector('.credit-docs'), data.files, data.runtime);
      if (component === 'mcp') {
        $('#creditMcpVersion').textContent = data.bundled === false
          ? '（此安装包未包含内置 MCP）' : data.version;
      } else {
        packages(panel.querySelector('.credit-python'), data.packages);
        panel.querySelector('.credit-count').textContent = '共 ' + data.packages.length + ' 个包。';
      }
      status.textContent = data.missing.length ? '缺少或无法读取 ' + data.missing.join('、') : '';
      if (!data.missing.length) panel.dataset.loaded = '1';
    } catch (error) {
      status.textContent = '读取许可信息失败，点击选项卡重试。' + error.message;
    } finally {
      requests.delete(component);
    }
  }

  function select(tab) {
    for (const item of tabs) {
      const active = item === tab;
      item.classList.toggle('on', active);
      item.setAttribute('aria-selected', String(active));
      item.tabIndex = active ? 0 : -1;
      document.getElementById(item.getAttribute('aria-controls')).hidden = !active;
    }
    const panel = document.getElementById(tab.getAttribute('aria-controls'));
    const component = tab.dataset.credit;
    if (panel.dataset.loaded) return Promise.resolve();
    if (!requests.has(component)) requests.set(component, fetchCredits(component, panel));
    return requests.get(component);
  }

  tabs.forEach((tab, i) => {
    tab.addEventListener('click', () => select(tab));
    tab.addEventListener('keydown', event => {
      let next;
      switch (event.key) {
        case 'ArrowRight': next = (i + 1) % tabs.length; break;
        case 'ArrowLeft': next = (i + tabs.length - 1) % tabs.length; break;
        case 'Home': next = 0; break;
        case 'End': next = tabs.length - 1; break;
        default: return;
      }
      event.preventDefault();
      tabs[next].focus();
      select(tabs[next]);
    });
  });
  return () => select(tabs.find(tab => tab.getAttribute('aria-selected') === 'true') || tabs[0]);
})();
