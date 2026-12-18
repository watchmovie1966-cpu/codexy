(() => {
  const api = acquireVsCodeApi();
  const search = document.getElementById('search'), list = document.getElementById('rows');
  const message = document.getElementById('message'), count = document.getElementById('count');
  let rows = [], current, opening, error;
  search.value = api.getState()?.query || '';
  api.setState({ query: search.value });
  function age(timestamp) {
    if (!timestamp) return '';
    const minutes = Math.max(0, Math.floor((Date.now() - timestamp) / 60000));
    return minutes < 1 ? 'now' : minutes < 60 ? `${minutes}m` : minutes < 1440 ? `${Math.floor(minutes / 60)}h` : `${Math.floor(minutes / 1440)}d`;
  }
  function render() {
    const focused = document.hasFocus() ? document.activeElement?.dataset?.threadId : null;
    const query = search.value.trim().toLocaleLowerCase();
    const visible = rows.filter(row => !query || `${row.title} ${row.cwd || ''}`.toLocaleLowerCase().includes(query));
    const activeCount = rows.filter(row => row.running).length;
    count.textContent = activeCount ? `${activeCount} running · ${rows.length}` : String(rows.length);
    count.title = `${rows.length} chats · ${activeCount} running`;
    message.textContent = error || (opening ? 'Opening conversation…' : visible.length ? '' : query ? 'No matching chats' : 'No chats yet');
    const fragment = document.createDocumentFragment();
    for (const row of visible) {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'chat-row'; button.dataset.threadId = row.id;
      button.dataset.running = String(row.running); button.classList.toggle('selected', row.id === current);
      button.disabled = !/^[a-f\d-]{36}$/i.test(row.id) || row.hostId !== 'local';
      button.title = [row.title, row.cwd, row.running ? 'Running' : ''].filter(Boolean).join('\n');
      const indicator = document.createElement('span'); indicator.className = row.running ? 'spinner' : 'idle';
      indicator.setAttribute('aria-label', row.running ? 'Working' : 'Idle');
      const content = document.createElement('span'); content.className = 'chat-content';
      const title = document.createElement('span'); title.className = 'chat-title'; title.textContent = row.title;
      const status = document.createElement('span'); status.className = 'chat-status'; status.textContent = age(row.updatedAt);
      content.append(title); button.append(indicator, content, status);
      button.addEventListener('click', () => { opening = row.id; error = ''; render(); api.postMessage({ type: 'open', threadId: row.id }); });
      fragment.append(button);
    }
    list.replaceChildren(fragment);
    if (focused) [...list.children].find(row => row.dataset.threadId === focused)?.focus({ preventScroll: true });
  }
  search.addEventListener('input', () => { api.setState({ query: search.value }); render(); });
  document.getElementById('refresh').addEventListener('click', () => api.postMessage({ type: 'refresh' }));
  window.addEventListener('message', async ({ data }) => {
    if (data?.type === 'history-state') { rows = data.rows; current = data.current; error = data.error; render(); }
    if (data?.type === 'open-result') { opening = null; error = data.error || ''; render(); }
    if (data?.type === 'history-probe' && window.__CODEXY_HISTORY_TEST__) {
      const action = data.action;
      if (action?.type === 'search') { search.value = action.text; search.dispatchEvent(new Event('input')); }
      if (action?.type === 'open') {
        const row = [...list.children].find(row => row.dataset.threadId === action.threadId);
        row?.focus(); row?.click();
      }
      if (action?.type === 'refresh') document.getElementById('refresh').click();
      await new Promise(resolve => setTimeout(resolve, 100));
      api.postMessage({ type: 'history-probe-result', id: data.id, result: {
        title: document.title, location: document.body.dataset.location, query: search.value, current, message: message.textContent,
        contentWidth: list.getBoundingClientRect().width, headerHeight: document.querySelector('header').getBoundingClientRect().height,
        rows: [...list.children].map(row => ({ id: row.dataset.threadId, running: row.dataset.running === 'true',
          title: row.querySelector('.chat-title').textContent, working: !!row.querySelector('.spinner'), height: row.getBoundingClientRect().height })),
      } });
    }
  });
  api.postMessage({ type: 'ready' });
})();
