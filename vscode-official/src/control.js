/* Codexy local commands. Shares the native webview API and composer. */
(() => {
  function parseCommand(text) {
    const match = /^\/(provider|model_provider|account)(?:\s+([\s\S]*))?$/i.exec(text.trim());
    if (!match) return null;
    const command = match[1].toLowerCase() === 'model_provider' ? 'provider' : match[1].toLowerCase();
    const argument = (match[2] || '').trim();
    return { command, argument, invalid: /[\r\n]/.test(text.trim()) || argument.length > 256 };
  }
  if (typeof module !== 'undefined') module.exports = { parseCommand };
  if (typeof window === 'undefined') return;
  const original = window.acquireVsCodeApi;
  let api, composer, conversationId = null, busy = false, lastContext, pendingRestore;
  let editGeneration = 0, latestUserDraft;
  let projectState, projectBar, projectMenuOpen = false, projectRenderQueued = false;
  let projectRenderKey;
  window.acquireVsCodeApi = (...args) => { api = original(...args); return api; };
  const post = message => api?.postMessage(message);
  function projectRender() {
    projectRenderQueued = false;
    const editor = editable();
    if (!editor) return;
    const location = document.querySelector('[data-composer-navigation-target="run-location"]');
    const form = editor.closest('form');
    const anchor = location?.parentElement || form?.parentElement || editor.parentElement;
    const next = location ? location.nextSibling : form || anchor?.firstChild;
    if (!anchor) return;
    if (!document.getElementById('codexy-project-style')) {
      const style = document.createElement('style');
      style.id = 'codexy-project-style';
      style.textContent = '.codexy-project-bar{position:relative;display:flex;align-items:center;gap:6px;margin:0 0 6px;font-size:12px;max-width:100%;color:var(--vscode-descriptionForeground)}.codexy-project-inline{display:inline-flex;vertical-align:middle;margin:0 0 0 6px;min-width:0;max-width:min(240px,45vw);flex:0 1 auto}.codexy-project-inline .codexy-project-button{border-color:transparent;padding:2px 5px}.codexy-project-button{font:inherit;color:inherit;background:transparent;border:1px solid var(--vscode-widget-border,transparent);border-radius:6px;padding:3px 7px;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;cursor:pointer}.codexy-project-button:disabled{cursor:default;opacity:.85}.codexy-project-menu{position:absolute;left:0;top:100%;z-index:10000;min-width:260px;max-width:min(520px,90vw);max-height:300px;overflow:auto;padding:5px;background:var(--vscode-dropdown-background,#252526);color:var(--vscode-dropdown-foreground,#ddd);border:1px solid var(--vscode-dropdown-border,#555);border-radius:7px;box-shadow:0 4px 12px #0006}.codexy-project-option{display:block;text-align:left;width:100%;padding:6px;border:0;background:transparent;color:inherit;font:inherit;cursor:pointer;border-radius:4px}.codexy-project-option:hover{background:var(--vscode-list-hoverBackground,#363636)}.codexy-project-path{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;opacity:.65;font-size:11px}';
      document.head.appendChild(style);
    }
    if (!projectBar) {
      projectBar = document.createElement('div');
      projectBar.className = 'codexy-project-bar';
      projectBar.setAttribute('data-codexy-project', 'true');
      projectBar.setAttribute('role', 'group');
      projectBar.setAttribute('aria-label', 'Conversation project');
    }
    const state = projectState?.threadId === conversationId ? projectState : null;
    const renderKey = JSON.stringify([conversationId, state, projectMenuOpen]);
    if (projectBar.parentElement === anchor && (!location || location.nextElementSibling === projectBar) && projectRenderKey === renderKey) return;
    projectRenderKey = renderKey;
    if (projectBar.parentElement !== anchor || (location && location.nextElementSibling !== projectBar)) anchor.insertBefore(projectBar, next);
    projectBar.classList.toggle('codexy-project-inline', !!location);
    projectBar.replaceChildren();
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'codexy-project-button';
    button.setAttribute('data-codexy-project-picker', 'true');
    const cwd = state?.cwd || '';
    const name = cwd.split(/[\\/]/).filter(Boolean).at(-1) || cwd;
    button.textContent = cwd ? `Project: ${name}${state?.locked ? '' : ' ▾'}` : state?.error ? 'Project unavailable' : state?.loading ? 'Loading projects…' : 'Choose project ▾';
    button.title = state?.locked ? `${cwd}\n此会话的工作目录已固定；新建会话时可选择其他项目。` : cwd || '为新会话选择独立的项目目录';
    button.disabled = !!conversationId || !!state?.locked || !state;
    button.setAttribute('aria-haspopup', 'menu');
    button.setAttribute('aria-expanded', String(projectMenuOpen && !button.disabled));
    button.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); projectMenuOpen = !projectMenuOpen; projectRender(); });
    projectBar.appendChild(button);
    if (!projectMenuOpen || button.disabled) return;
    const menu = document.createElement('div');
    menu.className = 'codexy-project-menu';
    menu.setAttribute('role', 'menu');
    menu.setAttribute('popover', 'manual');
    function option(label, detail, select) {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'codexy-project-option';
      item.setAttribute('role', 'menuitem');
      item.textContent = label;
      if (detail) {
        const description = document.createElement('span');
        description.className = 'codexy-project-path';
        description.textContent = detail;
        item.appendChild(description);
      }
      item.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); projectMenuOpen = false; select(); projectRender(); });
      menu.appendChild(item);
    }
    for (const entry of state.projects || []) option(entry.name, entry.cwd, () => post({ type: 'codexy-project-select', cwd: entry.cwd }));
    option('选择其他文件夹…', '', () => post({ type: 'codexy-project-browse' }));
    projectBar.appendChild(menu);
    // The native composer has clipping/scrolling ancestors. A top-layer popover
    // keeps every folder reachable even near the bottom of a narrow sidebar.
    menu.style.cssText = 'position:fixed;inset:auto;margin:0;max-width:calc(100vw - 16px);min-width:min(260px,calc(100vw - 16px));max-height:calc(100vh - 24px)';
    menu.showPopover();
    const box = button.getBoundingClientRect(), bounds = menu.getBoundingClientRect();
    menu.style.left = `${Math.max(8, Math.min(box.left, innerWidth - bounds.width - 8))}px`;
    menu.style.top = `${Math.max(8, box.top > bounds.height + 8 ? box.top - bounds.height - 4 : Math.min(box.bottom + 4, innerHeight - bounds.height - 8))}px`;
  }
  function scheduleProjectRender() {
    if (!projectRenderQueued) { projectRenderQueued = true; requestAnimationFrame(projectRender); }
  }
  const projectObserver = new MutationObserver(mutations => {
    if (mutations.some(mutation => !projectBar?.contains(mutation.target) && mutation.target !== projectBar)) scheduleProjectRender();
  });
  projectObserver.observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener('click', event => {
    if (projectMenuOpen && !projectBar?.contains(event.target)) { projectMenuOpen = false; projectRender(); }
  }, true);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && projectMenuOpen) { event.stopPropagation(); projectMenuOpen = false; projectRender(); }
  }, true);
  for (const event of ['resize', 'scroll']) window.addEventListener(event, () => {
    if (projectMenuOpen) { projectRenderKey = undefined; scheduleProjectRender(); }
  }, true);
  const current = () => {
    try { return composer?.view && !composer.view.isDestroyed && composer.view.dom.isConnected ? composer : null; }
    catch { return null; }
  };
  const editable = () => current()?.view.dom || document.querySelector('[data-codex-composer][contenteditable="true"],.ProseMirror[contenteditable="true"]');
  const text = () => current()?.getText() ?? editable()?.innerText ?? '';
  const snapshot = () => {
    const target = current();
    return target ? { conversationId, document: target.view.state.doc.toJSON(), text: target.getText(), editGeneration } : null;
  };
  document.addEventListener('input', event => {
    if (!editable()?.contains(event.target) && event.target !== editable()) return;
    editGeneration++;
    setTimeout(() => { latestUserDraft = snapshot(); }, 0);
  }, true);
  function clear() {
    const target = current();
    if (target) target.setText('');
    else {
      editable()?.focus();
      document.execCommand('selectAll', false);
      document.execCommand('delete', false);
    }
  }
  function restore() {
    const target = current();
    if (!pendingRestore || !target || pendingRestore.snapshot.conversationId !== conversationId) return;
    const request = pendingRestore;
    pendingRestore = undefined;
    const saved = latestUserDraft?.conversationId === conversationId && latestUserDraft.editGeneration > (request.snapshot.editGeneration ?? -1)
      ? latestUserDraft : request.snapshot;
    let rich = true;
    try {
      const view = target.view;
      const doc = view.state.schema.nodeFromJSON(saved.document);
      view.dispatch(view.state.tr.replaceWith(0, view.state.doc.content.size, doc.content));
    } catch {
      rich = false;
      target.setText(saved.text || '');
    }
    post({ type: 'codexy-state-result', id: request.id, result: { restored: true, rich } });
  }
  function control(command, argument = '', threadId = conversationId) {
    if (parseCommand(text())) clear();
    busy = true;
    post({ type: 'codexy-command', command, argument, threadId });
  }
  control.bindComposer = (value, id) => {
    composer = value;
    conversationId = typeof id === 'string' && /^[a-f\d-]{36}$/i.test(id) ? id : null;
    setTimeout(() => {
      if (lastContext !== conversationId) {
        lastContext = conversationId;
        post({ type: 'codexy-context', threadId: conversationId });
      }
      restore();
      if (conversationId) projectMenuOpen = false;
      scheduleProjectRender();
    }, 0);
  };
  control.bindEditor = value => { composer = value; setTimeout(restore, 0); };
  window.__codexyControl = control;
  control.useStatus = (React, threadId) => {
    const [state, setState] = React.useState(null);
    React.useEffect(() => {
      let pendingId, timer, disposed = false;
      const refresh = () => {
        clearTimeout(timer);
        pendingId = undefined;
        setState(null);
        if (busy) return;
        pendingId = crypto.randomUUID();
        post({ type: 'codexy-status-read', id: pendingId, threadId });
        timer = setTimeout(() => {
          pendingId = undefined;
          if (!disposed) setState({ error: '状态查询超时，请稍后重新打开 /status。', rateLimitRows: [] });
        }, 30000);
      };
      const receive = ({ data }) => {
        if (data?.type === 'codexy-switch-state') { refresh(); return; }
        if (data?.type !== 'codexy-status-result' || data.id !== pendingId) return;
        clearTimeout(timer);
        pendingId = undefined;
        if (!disposed) setState(data.result);
      };
      window.addEventListener('message', receive);
      refresh();
      return () => { disposed = true; clearTimeout(timer); window.removeEventListener('message', receive); };
    }, [threadId]);
    return state;
  };
  let previousHistory;
  control.historySnapshot = snapshot => {
    const serialized = JSON.stringify(snapshot);
    if (serialized !== previousHistory) { previousHistory = serialized; post({ type: 'codexy-history-snapshot', snapshot }); }
  };
  control.openHistoryEditor = () => post({ type: 'codexy-history-open-editor' });
  control.openHistoryPanel = () => post({ type: 'codexy-history-open-panel' });
  function submit(event, element = editable()) {
    if (!element) return;
    const parsed = parseCommand(element.innerText || '') || parseCommand(text());
    if (!parsed && !busy) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (parsed) {
      if (parsed.invalid) post({ type: 'codexy-command', command: 'invalid' });
      else control(parsed.command, parsed.argument);
    } else post({ type: 'codexy-command', command: 'busy' });
  }
  window.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    const editor = event.target.closest?.('[data-codex-composer][contenteditable="true"],.ProseMirror[contenteditable="true"]');
    if (editor) submit(event, editor);
  }, true);
  document.addEventListener('click', event => {
    const button = event.target.closest?.('button');
    if (!button || button.disabled || !editable()) return;
    const dialog = button.closest('[role="dialog"]');
    if (dialog && !dialog.contains(editable())) return;
    const form = button.closest('form');
    if (form && !form.contains(editable())) return;
    const labels = [button.getAttribute('aria-label'), button.title, button.innerText];
    if (labels.some(value => /^(send|send now|send message|submit|queue|queue message|queue follow-up|add to queue|发送|发送消息|立即发送|排队发送|加入队列|添加到队列|提交)$/i.test(value?.trim() || ''))) submit(event);
  }, true);
  window.addEventListener('message', ({ data }) => {
    if (data?.type === 'codexy-project-state' && data.threadId === conversationId) { projectState = data; scheduleProjectRender(); return; }
    if (data?.type === 'codexy-switch-state') { busy = data.busy; return; }
    if (data?.type === 'codexy-capture-draft') {
      post({ type: 'codexy-state-result', id: data.id, result: snapshot() });
    }
    if (data?.type === 'codexy-restore-draft') { pendingRestore = data; restore(); }
  });
})();
