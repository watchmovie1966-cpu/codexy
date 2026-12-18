'use strict';
const vscode = require('vscode');
const { randomBytes } = require('node:crypto');
const UUID = /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i;
const stamp = value => Number.isFinite(value) ? (value < 1e12 ? value * 1000 : value) : 0;

class HistoryEditor {
  constructor(context, api, open, safeError) {
    this.context = context; this.api = api; this.openThread = open; this.safeError = safeError;
    this.rows = []; this.current = null; this.native = false; this.disposed = false; this.pending = new Map();
    this.subscriptions = [api.onHistorySnapshot((snapshot, source) => this.receive(snapshot, source)),
      api.onHistoryEvent(message => this.event(message)),
      vscode.window.registerWebviewPanelSerializer('codexy.chatHistory', {
        deserializeWebviewPanel: async panel => { this.attach(panel); await this.refresh(); },
      }), vscode.window.registerWebviewViewProvider('codexy.historyPanel', this, { webviewOptions: { retainContextWhenHidden: true } })];
  }
  targets() { return [this.panel, this.bottom].filter(Boolean); }
  visible() { return this.targets().some(view => view.visible); }
  receive(snapshot, source) {
    if (!Array.isArray(snapshot?.rows) || (this.nativeRole === 'sidebar' && source.role !== 'sidebar')) return;
    this.native = true; this.nativeRole = source.role;
    const previous = new Map(this.rows.map(row => [row.id, row]));
    this.rows = snapshot.rows.slice(0, 1000).filter(row => typeof row.id === 'string').map(row => ({
      id: row.id.slice(0, 128), hostId: String(row.hostId || 'local').slice(0, 128),
      title: String(row.title || previous.get(row.id)?.title || 'New chat').slice(0, 512),
      cwd: String(row.cwd || previous.get(row.id)?.cwd || '').slice(0, 4096),
      running: !!row.running, updatedAt: stamp(row.updatedAt),
    }));
    this.current = typeof snapshot.current === 'string' ? snapshot.current : null;
    this.publish();
    if (this.visible() && this.rows.some(row => UUID.test(row.id) && !row.cwd)) this.schedule();
  }
  event(message) {
    const id = message.params?.threadId || message.params?.thread?.id;
    if (message.method === 'thread/archived') { this.rows = this.rows.filter(row => row.id !== id); this.publish(); }
    if (message.method === 'turn/started' || message.method === 'turn/completed') {
      this.rows = this.rows.map(row => row.id === id ? { ...row, running: message.method === 'turn/started' } : row);
      this.publish();
    }
    if (this.visible()) this.schedule();
  }
  schedule() {
    if (this.refreshTimer || this.disposed) return;
    this.refreshTimer = setTimeout(() => { this.refreshTimer = null; void this.refresh(); }, 150);
  }
  async refresh() {
    if (this.disposed || !this.targets().length) return;
    if (this.refreshing) return this.refreshing;
    this.refreshing = (async () => {
      try {
        this.error = null;
        const result = await this.api.request('thread/list', { limit: 100, archived: false, modelProviders: [], sortKey: 'updated_at' });
        const rows = result.data.filter(thread => !thread.ephemeral && (thread.name || thread.preview));
        const metadata = new Map(rows.map(thread => [thread.id, thread]));
        if (this.native) {
          this.rows = this.rows.map(row => ({ ...row, cwd: metadata.get(row.id)?.cwd || row.cwd,
            title: metadata.get(row.id)?.name || row.title,
            updatedAt: Math.max(row.updatedAt, stamp(metadata.get(row.id)?.updatedAt), stamp(metadata.get(row.id)?.recencyAt)) }));
        } else {
          const active = new Set(this.api.activeThreadIds());
          this.rows = rows.map(thread => ({ id: thread.id, hostId: 'local', title: thread.name || thread.preview || 'New chat',
            cwd: thread.cwd, updatedAt: stamp(thread.updatedAt), running: active.has(thread.id) || thread.status?.type === 'active' }));
        }
      } catch (error) { this.error = this.safeError(error); }
      this.publish();
    })().finally(() => { this.refreshing = null; });
    return this.refreshing;
  }
  publish() {
    if (this.disposed) return;
    const rows = [...this.rows].sort((a, b) => Number(b.running) - Number(a.running) || b.updatedAt - a.updatedAt);
    for (const view of this.targets()) void Promise.resolve(view.webview.postMessage({ type: 'history-state', rows, current: this.current, error: this.error || null })).catch(() => {});
  }
  polling() {
    clearInterval(this.pollTimer);
    if (this.visible()) this.pollTimer = setInterval(() => { void this.refresh(); }, 5000);
  }
  attach(panel, location = 'editor') {
    const field = location === 'bottom' ? 'bottom' : 'panel';
    this[field] = panel;
    panel.title = location === 'bottom' ? 'Codexy Chats' : 'Codexy · Chat history';
    const root = vscode.Uri.joinPath(this.context.extensionUri, 'webview');
    panel.webview.options = { enableScripts: true, localResourceRoots: [root] };
    const script = panel.webview.asWebviewUri(vscode.Uri.joinPath(root, 'codexy-history-editor.js'));
    const style = panel.webview.asWebviewUri(vscode.Uri.joinPath(root, 'codexy-history-editor.css'));
    const nonce = randomBytes(16).toString('hex');
    const test = process.env.CODEXY_TEST_MODE === '1' ? `<script nonce="${nonce}">window.__CODEXY_HISTORY_TEST__=true;</script>` : '';
    panel.webview.html = `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${panel.webview.cspSource}; script-src 'nonce-${nonce}';"><link rel="stylesheet" href="${style}"><title>Chat history</title></head><body data-location="${location}"><header><div class="heading"><input id="search" type="search" placeholder="Search chats" aria-label="Search chats"><span id="count" aria-live="polite"></span><button id="refresh" type="button" title="Refresh" aria-label="Refresh">↻</button></div><p id="message" role="status">Loading chats…</p></header><main id="rows" aria-label="Conversations"></main>${test}<script nonce="${nonce}" src="${script}"></script></body></html>`;
    panel.onDidDispose(() => { if (this[field] === panel) { this[field] = null; this.polling(); } });
    const changed = () => { this.polling(); if (panel.visible) { this.publish(); void this.refresh(); } };
    if (location === 'bottom') panel.onDidChangeVisibility(changed);
    else panel.onDidChangeViewState(changed);
    panel.webview.onDidReceiveMessage(async message => {
      if (message.type === 'ready') { this.publish(); void this.refresh(); }
      if (message.type === 'refresh') await this.refresh();
      if (message.type === 'open' && UUID.test(message.threadId || '')) {
        try {
          await this.openThread(message.threadId);
          this.current = message.threadId; this.publish();
          await panel.webview.postMessage({ type: 'open-result', threadId: message.threadId });
        } catch (error) { await panel.webview.postMessage({ type: 'open-result', threadId: message.threadId, error: this.safeError(error) }); }
      }
      if (message.type === 'history-probe-result' && process.env.CODEXY_TEST_MODE === '1') {
        const pending = this.pending.get(message.id);
        if (pending) { this.pending.delete(message.id); clearTimeout(pending.timer); pending.resolve(message.result); }
      }
    });
    this.polling(); this.publish();
  }
  async show() {
    if (this.panel) this.panel.reveal(this.panel.viewColumn);
    else this.attach(vscode.window.createWebviewPanel('codexy.chatHistory', 'Codexy · Chat history', vscode.ViewColumn.Active,
      { enableScripts: true, retainContextWhenHidden: true }));
    await this.refresh();
  }
  async resolveWebviewView(view) { this.attach(view, 'bottom'); await this.refresh(); }
  async showBottom() {
    await vscode.commands.executeCommand('workbench.view.extension.codexyHistoryPanel');
    await vscode.commands.executeCommand('codexy.historyPanel.focus');
    await this.refresh();
  }
  probe(action, location = 'editor') {
    const target = location === 'bottom' ? this.bottom : this.panel;
    if (process.env.CODEXY_TEST_MODE !== '1' || !target) throw new Error('History test view is unavailable');
    const id = randomBytes(12).toString('hex');
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { this.pending.delete(id); reject(new Error('History editor probe timed out')); }, 10000);
      this.pending.set(id, { resolve, reject, timer });
      void target.webview.postMessage({ type: 'history-probe', id, action });
    });
  }
  dispose(closePanel = false) {
    if (this.disposed) return;
    this.disposed = true;
    clearInterval(this.pollTimer); clearTimeout(this.refreshTimer);
    for (const subscription of this.subscriptions) subscription.dispose();
    for (const pending of this.pending.values()) { clearTimeout(pending.timer); pending.reject(new Error('History editor closed')); }
    this.pending.clear();
    if (closePanel) this.panel?.dispose();
  }
}
module.exports = { HistoryEditor };
