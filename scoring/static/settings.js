/* 只在应用时切换 URL。评审人和外观保存在浏览器，重命名单独写库。 */
(function () {
  const dialog = document.getElementById('settings');
  const byId = id => document.getElementById(id);
  const apply = byId('settings-apply');
  const reset = byId('settings-default');
  const reviewer = byId('reviewer');
  const selected = {
    chain: byId('chain-select'), snapshot: byId('snapshot-select'), rules: byId('rules-select')
  };
  const keys = Object.keys(selected);
  const original = Object.fromEntries(keys.map(key => [key, selected[key].value]));
  const defaults = {snapshot: '__current__', rules: dialog.dataset.activeRules};
  let savedName = '';
  let editing = false;

  function showName() {
    if (reviewer) reviewer.value = savedName;
    document.querySelectorAll('[data-reviewer-label]').forEach(label => {
      label.textContent = savedName || '未设置';
      label.title = savedName;
    });
  }
  function readName() {
    try { savedName = localStorage.getItem('rv-reviewer') || ''; } catch (e) {}
    showName();
  }
  readName();
  window.addEventListener('pageshow', event => { if (event.persisted) readName(); });

  function idFor(key) {
    const select = selected[key];
    return select.value === '__current__' ? select.dataset.current : select.value;
  }
  function refresh() {
    const history = selected.snapshot.value !== defaults.snapshot || selected.rules.value !== defaults.rules;
    const changed = keys.some(key => selected[key].value !== original[key]);
    const mode = byId('settings-mode');
    mode.textContent = history ? '历史只读' : '当前标准';
    mode.dataset.history = String(history);
    const warning = byId('settings-warning');
    const messages = [];
    if (history) messages.push('固定快照或选用历史规则时仅可查看。历史权重可能不完整。');
    if (changed && document.querySelector('#concl[data-draft]')) {
      messages.push('切换视角会离开当前页面，请先保留未提交的评分。');
    }
    warning.hidden = !messages.length;
    warning.textContent = messages.join(' ');
    reset.disabled = editing || !history;
    apply.disabled = editing;
    dialog.querySelectorAll('[data-dismiss]').forEach(button => { button.disabled = editing; });
    keys.forEach(key => {
      const opt = selected[key].selectedOptions[0];
      const unavailable = !idFor(key) || opt.hasAttribute('data-unregistered');
      byId(key + '-view-btn').disabled = unavailable;
      byId(key + '-name-btn').disabled = editing || unavailable;
    });
  }
  function setView(values) {
    Object.keys(values).forEach(key => { selected[key].value = values[key]; });
    refresh();
  }
  byId('settings-open').addEventListener('click', () => {
    setView(original);
    showName();
    dialog.showModal();
    dialog.querySelector('.rv-settings-content').scrollTop = 0;
  });
  reset.addEventListener('click', () => setView(defaults));
  dialog.querySelectorAll('[data-dismiss]').forEach(btn => btn.addEventListener('click', () => dialog.close()));
  dialog.addEventListener('cancel', event => {
    if (editing) {
      event.preventDefault();
      dialog.querySelector('.rv-rename button:last-child').click();
    }
  });
  dialog.addEventListener('close', () => {
    setView(original);
    showName();
    byId('judge-help').open = false;
  });
  apply.addEventListener('click', () => {
    const url = new URL(location.href);
    for (const key of keys) {
      const value = selected[key].value;
      if (value === original[key]) continue;
      if (key !== 'chain' && value === defaults[key]) url.searchParams.delete(key);
      else url.searchParams.set(key, value);
      url.searchParams.delete('page');
      if (key === 'snapshot') url.searchParams.delete('standard_fp');
    }
    if (reviewer) {
      savedName = reviewer.value.trim();
      try { localStorage.setItem('rv-reviewer', savedName); } catch (e) {}
      showName();
    }
    dialog.dispatchEvent(new Event('settingsapply'));
    dialog.close();
    if (url.href !== location.href) location.assign(url.href);
  });

  const nameKeys = {chain: 'chain_sha', snapshot: 'evalset_version', rules: 'rules_sha'};
  keys.forEach(key => {
    const select = selected[key];
    select.addEventListener('change', refresh);
    byId(key + '-view-btn').addEventListener('click', () => {
      window.open('/detail/' + key + '/' + encodeURIComponent(idFor(key)), '_blank', 'noopener');
    });
    // 「跟随当前快照」与对应的固定版本使用同一条命名记录。
    const option = id => Array.from(select.options).find(o => o.value === id);
    rvRename({
      btn: byId(key + '-name-btn'), host: select, getId: () => idFor(key),
      getLabel: () => option(idFor(key))?.dataset.name || '',
      url: '/api/' + key + '/rename', key: nameKeys[key], field: 'name',
      placeholder: '留空恢复默认名称',
      onEdit: active => { editing = active; refresh(); },
      onSave: (id, name) => {
        const opt = option(id);
        const fallback = {chain: '未命名', snapshot: id, rules: '规则'}[key];
        const previous = opt.dataset.name || fallback;
        opt.textContent = (name || fallback) + opt.textContent.slice(previous.length);
        opt.dataset.name = name;
        if (key === 'chain' && id === original.chain) {
          byId('chain-summary').textContent = name || '未命名';
          byId('chain-summary').parentNode.title = (name || '判定配置') + ' · ' + id;
        }
      }
    });
  });
})();
