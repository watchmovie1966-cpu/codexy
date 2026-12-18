/* The webview only renders safe display data. Credentials never enter this context. */
(() => {
  'use strict';
  const api = acquireVsCodeApi();
  const $ = id => document.getElementById(id);
  let state = {};
  let signature = '';
  let providerSignature = '';
  const post = (type, values = {}) => api.postMessage({ type, ...values });
  const labels = { user: '你', assistant: 'Codexy', plan: '计划', reasoning: '思考摘要', tool: '工具' };
  function appendText(parent, text) {
    const parts = String(text || '').split(/```([^\n]*)\n([\s\S]*?)```/g);
    parts.forEach((part, i) => {
      if (i % 3 === 1) return;
      if (i % 3 === 2) {
        const pre = document.createElement('pre');
        const copy = document.createElement('button');
        copy.className = 'copy-code'; copy.textContent = '复制';
        copy.addEventListener('click', () => post('copyText', { text: part }));
        const code = document.createElement('code'); code.textContent = part;
        pre.append(copy, code); parent.append(pre);
      } else if (part) { const span = document.createElement('div'); span.className = 'text'; span.textContent = part; parent.append(span); }
    });
  }
  function renderItems(items) {
    const messages = $('messages');
    const nearBottom = messages.scrollHeight - messages.scrollTop - messages.clientHeight < 90;
    const expanded = new Set([...messages.querySelectorAll('details[open]')].map(x => x.dataset.id));
    messages.replaceChildren();
    for (const item of items) {
      if (item.role === 'tool' || item.role === 'reasoning') {
        if (!item.text && !item.output) continue;
        const detail = document.createElement('details'); detail.className = item.role; detail.dataset.id = item.id;
        detail.open = expanded.has(item.id);
        const summary = document.createElement('summary');
        summary.textContent = `${item.title || labels[item.role]}${item.status ? ' · ' + item.status : ''}`;
        const pre = document.createElement('pre'); pre.textContent = [item.text, item.output].filter(Boolean).join('\n\n');
        detail.append(summary, pre); messages.append(detail);
      } else {
        const article = document.createElement('article'); article.className = 'message ' + item.role;
        const label = document.createElement('div'); label.className = 'message-label'; label.textContent = labels[item.role] || 'Codexy';
        article.append(label); appendText(article, item.text); messages.append(article);
      }
    }
    if (nearBottom) messages.scrollTop = messages.scrollHeight;
  }
  function render(next) {
    state = next;
    $('status').textContent = state.locked ? '连接中' : state.busy ? '工作中' : state.connected ? '已连接' : '未连接';
    $('status').classList.toggle('connected', !!state.connected);
    const options = JSON.stringify(state.providers || []);
    if (options !== providerSignature) {
      providerSignature = options;
      $('provider').replaceChildren();
      for (const item of state.providers || []) {
        const option = document.createElement('option'); option.value = item.id;
        option.textContent = item.id === 'openai' ? '官方 · openai' : item.id;
        $('provider').append(option);
      }
    }
    $('provider').value = state.provider || '';
    if (document.activeElement !== $('model')) $('model').value = state.model || '';
    $('provider').disabled = state.busy || state.locked;
    $('model').disabled = state.busy || state.locked;
    $('send').disabled = state.busy || state.locked || !state.connected;
    $('new').disabled = state.busy || state.locked;
    $('resume').disabled = state.busy || state.locked;
    $('stop').hidden = !state.busy;
    $('activity').textContent = state.stopping ? '正在停止…' : state.busy ? '正在处理…' : state.locked ? '正在连接…' : '';
    $('copyId').textContent = state.thread?.id || '新会话 · 首次发送后创建';
    $('cwd').textContent = state.cwd || '';
    $('error').hidden = !state.error; $('error').textContent = state.error || '';
    $('older').hidden = !state.hasOlder;
    $('moreThreads').hidden = !state.hasMoreThreads;
    $('login').hidden = state.account === 'chatgpt';
    $('permissions').textContent = [state.approvalPolicy && `审批：${state.approvalPolicy}`,
      typeof state.sandbox === 'string' && state.sandbox && `沙盒：${state.sandbox}`, '共享本机会话 · 定制后端 0.174.0'].filter(Boolean).join(' · ');
    const content = JSON.stringify(state.items || []);
    if (content !== signature && state.items?.length) { signature = content; renderItems(state.items); }
    else if (content !== signature && !state.items?.length) {
      signature = content;
      $('messages').replaceChildren();
      const welcome = document.createElement('section'); welcome.className = 'welcome';
      const title = document.createElement('h2'); title.textContent = '在项目里继续工作';
      const description = document.createElement('p'); description.textContent = '直接提问，或从历史会话继续。切换 Provider 会重新连接，并保留会话 ID 和历史。';
      welcome.append(title, description); $('messages').append(welcome);
    }
    $('threadList').replaceChildren();
    for (const thread of state.threads || []) {
      const button = document.createElement('button'); button.className = 'thread'; button.disabled = state.busy || state.locked;
      if (thread.id === state.thread?.id) button.classList.add('active-thread');
      const title = document.createElement('span'); title.className = 'thread-title'; title.textContent = thread.title;
      const meta = document.createElement('span'); meta.className = 'thread-meta'; meta.textContent = `${thread.provider || ''} · ${thread.cwd || ''}`;
      button.append(title, meta); button.addEventListener('click', () => { post('resume', { id: thread.id }); $('history').hidden = true; });
      $('threadList').append(button);
    }
  }
  const send = () => { if ($('prompt').value.trim() && !state.busy && !state.locked) post('send', { text: $('prompt').value, model: $('model').value }); };
  $('send').addEventListener('click', send);
  $('prompt').addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); send(); } });
  $('provider').addEventListener('change', () => post('provider', { provider: $('provider').value }));
  $('model').addEventListener('change', () => post('setModel', { model: $('model').value }));
  for (const id of ['new', 'stop', 'refresh', 'moreThreads', 'older', 'selection', 'login', 'copyId', 'resume']) $(id).addEventListener('click', () => post(id));
  $('historyButton').addEventListener('click', () => { $('history').hidden = !$('history').hidden; if (!$('history').hidden) post('refresh'); });
  window.addEventListener('message', ({ data }) => {
    if (data.type === 'probe') {
      const action = data.action;
      if (action?.type === 'send') { $('prompt').value = action.text; $('send').click(); }
      if (action?.type === 'provider') { $('provider').value = action.provider; $('provider').dispatchEvent(new Event('change')); }
      if (action?.type === 'stop') $('stop').click();
      api.postMessage({ type: 'probeResult', id: data.id, result: {
        text: $('messages').textContent, provider: $('provider').value,
        prompt: $('prompt').value, imageCount: document.querySelectorAll('img').length,
        connected: $('status').classList.contains('connected'), error: $('error').textContent,
      } });
    }
    if (data.type === 'state') render(data.state);
    if (data.type === 'sent') { if ($('prompt').value === data.text) $('prompt').value = ''; $('prompt').focus(); }
    if (data.type === 'append') { $('prompt').value += data.text; $('prompt').focus(); }
    if (data.type === 'startupError') { $('error').textContent = data.message; $('error').hidden = false; $('status').textContent = '连接失败'; }
  });
  post('ready');
})();
