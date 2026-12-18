'use strict';

const { EventEmitter } = require('node:events');
const { randomUUID } = require('node:crypto');
const { Backend } = require('./backend');

function safeError(error) {
  const value = String(error?.message || error || '未知错误');
  if (/401|unauthorized|invalid.api.key|authentication|token.expired/i.test(value)) return '认证失败，请检查官方登录或中转凭据。';
  if (/encrypted/i.test(value)) return '目标服务无法读取当前会话的加密上下文；历史记录已保留。';
  return value.replace(/Bearer\s+[^\s"',]+/gi, 'Bearer [已隐藏]')
    .replace(/\b(?:sk|gsk)-[\w-]{8,}/g, '[已隐藏密钥]')
    .replace(/((?:api[_ -]?key|access[_ -]?token|refresh[_ -]?token|authorization)\s*[:=]\s*)[^\s,;]+/gi, '$1[已隐藏]');
}

function displayItem(item, turnId) {
  const common = { id: item.id || randomUUID(), turnId, status: item.status || '' };
  switch (item.type) {
    case 'userMessage': return { ...common, role: 'user', text: (item.content || []).map(x => x.text || (x.path ? `[文件：${x.path}]` : '')).join('\n') };
    case 'agentMessage': return { ...common, role: 'assistant', text: item.text || '' };
    case 'plan': return { ...common, role: 'plan', text: item.text || '' };
    case 'reasoning': return { ...common, role: 'reasoning', text: [...(item.summary || []), ...(item.content || [])].join('\n') };
    case 'commandExecution': return { ...common, role: 'tool', title: '运行命令', text: item.command || '', output: item.aggregatedOutput || '', exitCode: item.exitCode };
    case 'fileChange': return { ...common, role: 'tool', title: '文件修改', text: (item.changes || []).map(x => `${x.path}\n${x.diff || ''}`).join('\n\n') };
    case 'mcpToolCall': return { ...common, role: 'tool', title: `工具 · ${item.server || ''}/${item.tool || ''}`, text: item.status || '' };
    case 'webSearch': return { ...common, role: 'tool', title: '网页搜索', text: item.query || '' };
    default: return null;
  }
}

class Session extends EventEmitter {
  constructor(options) {
    super();
    this.options = options;
    this.client = null;
    this.items = new Map();
    this.threads = [];
    this.providers = [];
    this.thread = null;
    this.threadLoaded = false;
    this.provider = options.provider || '';
    this.model = options.model || '';
    this.cwd = options.cwd;
    this.busy = false;
    this.locked = false;
    this.error = '';
    this.activeTurnId = null;
    this.turnStarted = false;
    this.stopRequested = false;
    this.historyCursor = null;
    this.threadCursor = null;
    this.connected = false;
    this.account = 'unknown';
  }

  snapshot() {
    return { connected: this.connected, busy: this.busy, locked: this.locked, error: this.error,
      provider: this.provider, model: this.model, providers: this.providers, stopping: this.stopRequested,
      thread: this.thread && { id: this.thread.id, title: this.thread.name || this.thread.preview || '当前会话' },
      cwd: this.cwd, account: this.account, items: [...this.items.values()], threads: this.threads,
      hasOlder: !!this.historyCursor, hasMoreThreads: !!this.threadCursor,
      approvalPolicy: this.approvalPolicy || '', sandbox: this.sandbox || '' };
  }

  publish() { this.emit('state', this.snapshot()); }

  async exclusive(action) {
    if (this.locked) throw new Error('正在连接或切换会话，请稍候。');
    this.locked = true;
    this.error = '';
    this.publish();
    try { return await action(); } catch (error) {
      this.error = safeError(error);
      this.publish();
      throw error;
    } finally { this.locked = false; this.publish(); }
  }

  requireIdle() {
    if (this.busy) throw new Error('请等待当前回答结束，或先点击“停止”。');
  }

  async connect() {
    if (this.client && !this.client.closed) return;
    const client = new Backend({ ...this.options, cwd: this.cwd || this.options.cwd });
    this.client = client;
    client.on('notification', message => { if (this.client === client) this.notification(message); });
    client.on('closed', error => {
      if (this.client !== client) return;
      this.connected = false;
      this.threadLoaded = false;
      this.busy = false;
      this.activeTurnId = null;
      this.error = safeError(error);
      this.publish();
    });
    client.on('request', async message => {
      try {
        if (!this.options.handleRequest) { client.reject(message.id); return; }
        const result = await this.options.handleRequest(message);
        if (!client.closed) client.respond(message.id, result);
      } catch {
        if (!client.closed) client.reject(message.id, '请求已取消或当前客户端不支持此交互。');
      }
    });
    await client.start();
    this.connected = true;
    const providers = await client.request('modelProvider/list', {});
    this.providers = providers.data.map(x => ({ id: x.id, name: x.name }));
    if (!this.provider || !this.providers.some(x => x.id === this.provider)) this.provider = providers.defaultProviderId || 'openai';
    try {
      const config = await client.request('config/read', { includeLayers: false, cwd: this.cwd });
      if (!this.model) this.model = config.config?.model || '';
    } catch { /* A resumed thread supplies its own model if this optional read is unavailable. */ }
    try {
      const account = await client.request('account/read', { refreshToken: false });
      this.account = account.account?.type === 'chatgpt' ? 'chatgpt' : account.account?.type || 'none';
    } catch { this.account = 'unknown'; }
    this.error = '';
    this.publish();
  }

  async initialize(lastThreadId) {
    return this.exclusive(async () => {
      await this.connect();
      await this.refreshThreads();
      if (lastThreadId) await this._resume(lastThreadId);
    });
  }

  async refreshThreads(more = false) {
    await this.connect();
    const result = await this.client.request('thread/list', {
      limit: this.options.historyLimit || 50, sortKey: 'updated_at', sortDirection: 'desc', modelProviders: [],
      ...(more && this.threadCursor ? { cursor: this.threadCursor } : {}),
    });
    const data = result.data.map(x => ({ id: x.id, title: x.name || x.preview || '未命名会话',
      provider: x.modelProvider, cwd: x.cwd, updatedAt: x.updatedAt }));
    this.threads = more ? [...this.threads, ...data] : data;
    this.threadCursor = result.nextCursor;
    this.publish();
    return this.threads;
  }

  async disconnect() {
    const client = this.client;
    this.client = null;
    this.connected = false;
    this.threadLoaded = false;
    if (client) await client.close();
  }

  applyThread(result) {
    this.thread = result.thread;
    this.threadLoaded = true;
    this.provider = result.modelProvider || result.thread.modelProvider;
    this.model = result.model || this.model;
    this.cwd = result.cwd || result.thread.cwd || this.cwd;
    this.approvalPolicy = typeof result.approvalPolicy === 'string' ? result.approvalPolicy : 'managed';
    this.sandbox = result.sandbox?.type || result.sandbox || '';
  }

  async _resume(id, provider) {
    this.requireIdle();
    await this.disconnect();
    await this.connect();
    const params = { threadId: id, excludeTurns: true };
    if (provider) { params.modelProvider = provider; if (this.model) params.model = this.model; }
    const result = await this.client.request('thread/resume', params);
    if (result.thread.id !== id) throw new Error('后端返回了不同的会话 ID，已停止操作。');
    this.applyThread(result);
    this.items.clear();
    this.historyCursor = null;
    await this.loadHistory();
    this.publish();
    return result;
  }

  async resume(id) { return this.exclusive(() => this._resume(id)); }

  async switchProvider(provider) {
    this.requireIdle();
    if (!this.providers.some(x => x.id === provider)) throw new Error('该 Provider 未配置。');
    return this.exclusive(async () => {
      if (this.thread) await this._resume(this.thread.id, provider);
      else this.provider = provider;
      this.publish();
    });
  }

  async loadHistory(older = false) {
    if (!this.thread) return;
    const page = await this.client.request('thread/items/list', {
      threadId: this.thread.id, limit: 100, sortDirection: 'desc',
      ...(older && this.historyCursor ? { cursor: this.historyCursor } : {}),
    });
    const history = page.data.slice().reverse().map(x => displayItem(x.item, x.turnId)).filter(Boolean);
    const entries = history.map(x => [x.id, x]);
    this.items = older ? new Map([...entries, ...this.items]) : new Map(entries);
    this.historyCursor = page.nextCursor;
    this.publish();
  }

  async newChat() {
    this.requireIdle();
    return this.exclusive(async () => {
      await this.disconnect();
      this.thread = null;
      this.items.clear();
      this.historyCursor = null;
      this.cwd = this.options.cwd;
      this.activeTurnId = null;
      await this.connect();
    });
  }

  async send(text) {
    this.requireIdle();
    if (!String(text).trim()) return;
    return this.exclusive(async () => {
      if (!this.thread && !this.options.hasWorkspace) throw new Error('请先在 VS Code 中打开项目文件夹。');
      await this.connect();
      if (this.thread && !this.threadLoaded) {
        const model = this.model;
        await this._resume(this.thread.id);
        this.model = model;
      }
      if (!this.thread) {
        const params = { cwd: this.cwd, modelProvider: this.provider };
        if (this.model) params.model = this.model;
        this.applyThread(await this.client.request('thread/start', params));
      }
      const id = randomUUID();
      this.pendingUser = id;
      this.items.set(id, { id, role: 'user', text, temporary: true });
      this.busy = true;
      this.turnStarted = false;
      this.stopRequested = false;
      this.publish();
      try {
        const params = { threadId: this.thread.id, clientUserMessageId: id,
          input: [{ type: 'text', text }], turnTrigger: 'codexy_vscode' };
        if (this.model) params.model = this.model;
        const result = await this.client.request('turn/start', params);
        if (this.busy) this.activeTurnId = result.turn.id;
        return result;
      } catch (error) { this.busy = false; this.activeTurnId = null; throw error; }
    });
  }

  async stop() {
    if (!this.busy) return;
    this.stopRequested = true;
    if (this.turnStarted) await this.interruptActive();
    this.publish();
  }

  async interruptActive() {
    if (!this.client || !this.thread || !this.activeTurnId) return;
    try {
      await this.client.request('turn/interrupt', { threadId: this.thread.id, turnId: this.activeTurnId });
    } catch (error) {
      if (!/no active turn/i.test(error.message)) throw error;
    }
  }

  setModel(value) {
    if (typeof value !== 'string' || value.length > 200 || /[\r\n]/.test(value)) throw new Error('模型名无效。');
    this.model = value.trim();
    this.publish();
  }

  notification({ method, params: p = {} }) {
    if (method === 'account/login/completed') {
      this.account = p.success ? 'chatgpt' : 'none';
      if (!p.success) this.error = safeError(p.error || '登录未完成');
      this.publish();
      return;
    }
    if (!this.thread || p.threadId !== this.thread.id) return;
    if (method === 'turn/started') {
      this.activeTurnId = p.turn.id;
      this.busy = true;
      this.turnStarted = true;
      if (this.stopRequested) this.interruptActive().catch(error => { this.error = safeError(error); this.publish(); });
    }
    if (method === 'item/started' || method === 'item/completed') {
      const item = displayItem(p.item, p.turnId);
      if (item) {
        if (item.role === 'user' && this.pendingUser) { this.items.delete(this.pendingUser); this.pendingUser = null; }
        const previous = this.items.get(item.id);
        this.items.set(item.id, { ...previous, ...item });
      }
    }
    if (method === 'item/agentMessage/delta' || method === 'item/reasoning/summaryTextDelta' || method === 'item/plan/delta') {
      const role = method.includes('reasoning') ? 'reasoning' : method.includes('plan') ? 'plan' : 'assistant';
      const item = this.items.get(p.itemId) || { id: p.itemId, turnId: p.turnId, role, text: '' };
      item.text += p.delta || '';
      this.items.set(item.id, item);
    }
    if (method === 'item/commandExecution/outputDelta') {
      const item = this.items.get(p.itemId) || { id: p.itemId, role: 'tool', title: '运行命令', text: '', output: '' };
      item.output = ((item.output || '') + (p.delta || '')).slice(-100000);
      this.items.set(item.id, item);
    }
    if (method === 'turn/completed') {
      this.busy = false;
      this.activeTurnId = null;
      this.turnStarted = false;
      this.stopRequested = false;
      if (p.turn.error) this.error = safeError(p.turn.error);
      this.emit('turnCompleted', p.turn);
      this.refreshThreads().catch(() => {});
    }
    if (method === 'error') this.error = safeError(p.error);
    this.publish();
  }

  async restart() {
    this.requireIdle();
    return this.exclusive(async () => {
      if (this.thread) return this._resume(this.thread.id);
      await this.disconnect();
      await this.connect();
    });
  }

  async close() { await this.disconnect(); }
}

module.exports = { Session, displayItem, safeError };
