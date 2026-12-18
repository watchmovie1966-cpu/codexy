'use strict';
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { spawn: nativeSpawn } = require('node:child_process');
const { randomBytes } = require('node:crypto');
const accounts = require('./codexy-accounts.cjs');
const { readStatus } = require('./codexy-status.cjs');
const { isTransientHandoff } = require('./codexy-handoff.cjs');
const { Projects } = require('./codexy-projects.cjs');
const { scopedParams, directoryKey } = require('./codexy-project-routing.cjs');
const CONTROL = 'codexycontrol';
const rendererReadyTimeout = 180_000;
const connections = new Set();
const views = new Map();
const pending = new Map();
const active = new Set();
const historySnapshots = new Set();
const historyEvents = new Set();
const requests = new Map();
const resumeSettings = new Map();
const trace = [];
const changes = [];
const heldNativeRequests = [];
let draining = false;
let drainTimer;
let shuttingDown = false;
let credentialReloads = 0;
const idleWaiters = new Set();
let context;
let preferred;
let connection;
let ui;
let focused;
let latestThread;
let switching = false;
let retiringConnection;
let hotHandoff;
let restartInterface;
let sequence = 0;
let projects;

function safeError(error) {
  const text = String(error?.message || error);
  if (/401|unauthorized|invalid.api.key|authentication/i.test(text)) return '认证失败，请检查官方登录或中转凭据。';
  return text.replace(/Bearer\s+[^\s"',]+/gi, 'Bearer [已隐藏]').replace(/\b(?:sk|gsk)-[\w-]{8,}/g, '[已隐藏密钥]').replace(/\beyJ[\w-]+\.[\w-]+\.[\w-]+\b/g, '[已隐藏凭证]');
}
function settings() {
  const configured = vscode.workspace.getConfiguration('codexy');
  const saved = JSON.parse(fs.readFileSync(path.join(__dirname, 'codexy-runtime.json'), 'utf8'));
  return { backend: configured.get('backendPath') || saved.backend,
    python: configured.get('pythonPath') || saved.python, cli: configured.get('cliExecutable') || saved.cli,
    home: configured.get('codexHome') || process.env.CODEX_HOME || path.join(os.homedir(), '.codex') };
}
function configure(value, restart) {
  context = value;
  restartInterface = restart;
  preferred = context.workspaceState.get('codexy.officialUiProvider') || null;
  projects = new Projects(context, request, () => {
    for (const record of views.values()) void projectState(record);
  });
  shuttingDown = false;
}
function cliPath() { return settings().cli; }
function home() { return settings().home; }
function registerUi(provider) { ui = provider; return provider; }
function uriHandler(original) {
  return { handleUri: uri => uri.path === '/handoff'
    ? vscode.commands.executeCommand('codexy.openSidebar') : original.handleUri(uri) };
}
function sidebarViews() { return [...(ui?.sidebarViews || [])]; }
async function restoreSidebarViews(saved) {
  for (const view of saved) {
    if (!ui.sidebarViews.has(view)) await ui.resolveWebviewView(view);
  }
}

function controlState() {
  const busy = draining || changes.length > 0;
  for (const record of views.values()) void Promise.resolve(record.webview.postMessage({ type: 'codexy-switch-state', busy })).catch(() => {});
}
function activityChanged() {
  if (!active.size) { for (const resolve of idleWaiters) resolve(); idleWaiters.clear(); }
  if (!drainTimer && !shuttingDown) drainTimer = setTimeout(() => { drainTimer = undefined; void drainChanges(); }, 0);
}
async function drainChanges() {
  if (draining || active.size || switching || shuttingDown || !changes.length) return;
  draining = true;
  controlState();
  try {
    while (changes.length && !active.size && !shuttingDown) {
      const item = changes.shift();
      try { item.progress.report({ message: '正在应用切换…' }); item.resolve(await item.action(item.progress)); }
      catch (error) { item.reject(error); }
    }
  } finally { draining = false; controlState(); }
}
function enqueueChange(title, action) {
  if (shuttingDown) return Promise.reject(new Error('Codexy 已停止。'));
  return vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title, cancellable: false }, progress => new Promise((resolve, reject) => {
    progress.report({ message: active.size ? '已排队，等待当前回答结束…' : '准备切换…' });
    changes.push({ action, progress, resolve, reject });
    controlState();
    activityChanged();
  }));
}
async function waitForIdle(progress) {
  for (;;) {
    if (shuttingDown) throw new Error('Codexy 已停止。');
    if (!active.size) return;
    progress?.report({ message: '等待当前回答结束…' });
    await new Promise(resolve => idleWaiters.add(resolve));
  }
}
function disposeChanges() {
  shuttingDown = true;
  clearTimeout(drainTimer);
  for (const item of changes.splice(0)) item.reject(new Error('Codexy 已停止。'));
  for (const resolve of idleWaiters) resolve();
  idleWaiters.clear();
}
function spawn(file, args, options) {
  if (!args.includes('app-server')) return nativeSpawn(file, args, { ...options, windowsHide: true });
  const current = settings();
  for (const required of [current.backend, current.python]) {
    if (!required || !path.isAbsolute(required) || !fs.existsSync(required)) throw new Error('Codexy 运行时路径无效，请检查扩展设置。');
  }
  const config = [];
  for (let i = 0; i < args.length; i++) {
    if (args[i] === '-c' || args[i] === '--config') {
      const value = args[++i];
      if (!['features.code_mode_host=true', 'features.windows_sandbox_service=true'].includes(value)) config.push(value);
    } else if (!['app-server', '--analytics-default-enabled'].includes(args[i])) throw new Error(`不支持的后端启动参数：${args[i]}`);
  }
  if (preferred) config.push(`model_provider=${JSON.stringify(preferred)}`);
  const childArgs = ['-u', path.join(__dirname, 'codexy-server.py'), '--backend', current.backend];
  for (const value of config) childArgs.push('--config', value);
  if (process.env.CODEXY_TEST_MODE === '1') childArgs.push('--skip-plugin-startup');
  return nativeSpawn(current.python, childArgs, { ...options, windowsHide: true,
    env: { ...options.env, CODEX_HOME: current.home } });
}

function attachConnection(value) {
  connection = value;
  if (connections.has(value)) return;
  connections.add(value);
  value.registerProvider(CONTROL, {
    onResult(response) {
      const entry = pending.get(String(response.id));
      if (!entry) return;
      clearTimeout(entry.timer);
      pending.delete(String(response.id));
      if (response.error) entry.reject(Object.assign(new Error(response.error.message), response.error));
      else entry.resolve(response.result);
    },
    onRawNotification(message) {
      if (message.method === 'turn/started') active.add(message.params.threadId);
      if (message.method === 'turn/completed') { active.delete(message.params.threadId); activityChanged(); }
      if (message.method === 'thread/started') projects?.observeThread(message.params.thread);
      if (['project/changed', 'thread/project/updated', 'thread/name/updated', 'turn/completed'].includes(message.method)) projects?.refresh();
      if (['thread/started', 'thread/name/updated', 'thread/status/changed', 'thread/archived', 'thread/unarchived', 'turn/started', 'turn/completed'].includes(message.method)) {
        for (const listener of historyEvents) listener(message);
      }
    },
    onFatalError(error) {
      active.clear();
      activityChanged();
      for (const entry of pending.values()) { clearTimeout(entry.timer); entry.reject(error); }
      pending.clear();
    },
  });
  const send = value.sendProviderRequest.bind(value);
  value.sendProviderRequest = (provider, id, method, params, ...rest) => {
    if (provider !== CONTROL) {
      if (method === 'thread/start' && params?.cwd) {
        const project = projects.cache?.find(item => item.roots.some(root => directoryKey(root.path) === directoryKey(params.cwd)));
        params = scopedParams(method, params, params.cwd, project?.id);
      } else if (['thread/resume', 'turn/start', 'turn/steer'].includes(method)) params = scopedParams(method, params);
    }
    if (process.env.CODEXY_TEST_MODE === '1') {
      trace.push({ direction: 'out', method, ...(params?.cwd ? { cwd: params.cwd } : {}), ...(params?.projectId ? { projectId: params.projectId } : {}), ...(method === 'turn/start' ? {
        model: params?.model, effort: params?.effort,
        collaborationEffort: params?.collaborationMode?.settings?.reasoning_effort,
      } : {}) });
      if (trace.length > 60) trace.shift();
    }
    if (provider !== CONTROL) {
      if (switching && value === retiringConnection) {
        heldNativeRequests.push(() => value.sendProviderRequest(provider, id, method, params, ...rest));
        return;
      }
      if (preferred && method === 'thread/start' && params) params = { ...params, modelProvider: preferred };
      if (preferred && method === 'model/list' && !params?.modelProvider) params = { ...params, modelProvider: preferred };
      // A default channel is not an explicit request to rewrite another saved chat.
      // Only the dedicated switch command sends a provider override on resume.
      if (method === 'thread/resume' && params) {
        params = { ...params };
        delete params.modelProvider;
        if (params.config?.model_provider !== undefined) {
          params.config = { ...params.config };
          delete params.config.model_provider;
        }
        const saved = resumeSettings.get(params.threadId);
        if (saved) {
          params.model = saved.model;
          params.config = { ...params.config, ...saved.config };
        }
      }
      const ephemeral = params?.threadId && value.ephemeralThreadTimeouts.has(params.threadId);
      if (!ephemeral && ['turn/start', 'turn/steer', 'thread/resume'].includes(method) && params?.threadId) latestThread = params.threadId;
      if (!ephemeral && method === 'turn/start' && params?.threadId) active.add(params.threadId);
      requests.set(`${provider}:${id}`, { method, threadId: params?.threadId, prewarm: rest[0] });
    }
    return send(provider, id, method, params, ...rest);
  };
  const incoming = value.handleIncomingMessage.bind(value);
  value.handleIncomingMessage = message => {
    if (process.env.CODEXY_TEST_MODE === '1' && message.method && (hotHandoff || message.method === 'account/updated')) {
      trace.push({ direction: 'handoff-notification', method: message.method, protected: !!hotHandoff,
        id: message.params?.threadId || message.params?.thread?.id || message.params?.msg?.session_id,
        event: message.params?.msg?.type });
    }
    if (hotHandoff?.connection === value && isTransientHandoff(message, hotHandoff.threadIds)) {
      if (process.env.CODEXY_TEST_MODE === '1') trace.push({ direction: 'internal-handoff', method: message.method });
      return { routeKind: 'notification_dropped_codexy_runtime_handoff', method: message.method };
    }
    if (message.method === 'turn/started' && !value.ephemeralThreadTimeouts.has(message.params.threadId)) active.add(message.params.threadId);
    if (message.method === 'turn/completed') { active.delete(message.params.threadId); activityChanged(); }
    if (process.env.CODEXY_TEST_MODE === '1' && message.error) { trace.push({ direction: 'error', code: message.error.code }); if (trace.length > 60) trace.shift(); }
    if (message.id !== undefined) {
      const request = requests.get(String(message.id));
      if (request) {
        requests.delete(String(message.id));
        if (message.error && request.method === 'turn/start') { active.delete(request.threadId); activityChanged(); }
        if (!message.error && message.result?.thread) projects?.observeThread(message.result.thread);
        if (!message.error && request.method === 'thread/start' && !request.prewarm && message.result?.thread?.id) latestThread = message.result.thread.id;
        if (!message.error && request.method === 'thread/resume') resumeSettings.delete(request.threadId);
      }
    }
    return incoming(message);
  };
  const sendMessage = value.sendMessage.bind(value);
  value.sendMessage = (message, ...args) => {
    if (switching && value === retiringConnection && (!value.proc || !value.initialized) && message.method !== 'initialize') return false;
    return sendMessage(message, ...args);
  };
}

async function ready(timeout = 120000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (connection?.initialized && connection.proc && !connection.proc.killed) return connection;
    if (connection?.fatalError) throw connection.fatalError;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw new Error('定制后端连接超时。');
}
async function request(method, params) {
  const c = await ready();
  const id = String(++sequence);
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(new Error(`后端请求超时：${method}`)); }, 90000);
    pending.set(id, { resolve, reject, timer });
    c.sendRequest(CONTROL, id, method, params);
  });
}

function attachWebview(provider, webview, role, onDispose, owner) {
  ui = provider;
  if (!provider.__codexyObserved) {
    provider.__codexyObserved = true;
    const original = provider.handleMessage.bind(provider);
    provider.handleMessage = async (view, message) => {
      const record = views.get(view);
      if (message.type === 'ready' && record) { record.ready++; focused ||= record; controlState(); void projectState(record); }
      if (message.type === 'view-focused') focused = record;
      if (message.type === 'codexy-history-snapshot') {
        for (const listener of historySnapshots) listener(message.snapshot, { role: record?.role });
        return;
      }
      if (message.type === 'codexy-history-open-editor' || message.type === 'codexy-history-open-panel') {
        void vscode.commands.executeCommand(message.type === 'codexy-history-open-panel' ? 'codexy.openHistoryPanel' : 'codexy.openHistory').catch(error => vscode.window.showErrorMessage(safeError(error)));
        return;
      }
      if (message.type === 'mcp-request') {
        const { method, params } = message.request || {};
        if (params?.threadId && ['thread/resume', 'thread/items/list', 'thread/turns/list', 'turn/start', 'turn/steer'].includes(method)) {
          if (record && !record.contextReported) record.threadId = params.threadId;
        }
      }
      if (message.type === 'codexy-context') {
        if (record) {
          const previousThread = record.threadId;
          record.contextReported = true;
          record.threadId = validThreadId(message.threadId) ? message.threadId : null;
          record.displayedThreadId = record.threadId;
          if (previousThread && !record.threadId) record.draftProjectCwd = projects.defaultCwd();
          void projectState(record);
        }
        return;
      }
      if (message.type === 'codexy-project-select' || message.type === 'codexy-project-browse') {
        if (record) focused = record;
        void selectDraftProject(record, message.type === 'codexy-project-browse' ? null : message.cwd).catch(error =>
          vscode.window.showErrorMessage(`Codexy：${safeError(error)}`));
        return;
      }
      if (message.type === 'codexy-command') {
        if (record) focused = record;
        const id = validThreadId(message.threadId) ? message.threadId : record?.threadId;
        if (process.env.CODEXY_TEST_MODE === '1') trace.push({ direction: 'control', command: message.command });
        void executeControl(message.command, message.argument, id).catch(error => {
          const text = safeError(error);
          if (process.env.CODEXY_TEST_MODE === '1') console.error('Codexy control failed:', text);
          return vscode.window.showErrorMessage(`Codexy：${text}`);
        }).finally(controlState);
        return;
      }
      if (message.type === 'codexy-status-read') {
        const threadId = validThreadId(message.threadId) ? message.threadId : record?.threadId;
        void readStatus(request, threadId, preferred).then(result =>
          view.postMessage({ type: 'codexy-status-result', id: message.id, result })
        ).catch(() => view.postMessage({ type: 'codexy-status-result', id: message.id,
          result: { error: '无法读取当前会话状态，请稍后重新打开 /status。', rateLimitRows: [] } }));
        return;
      }
      if (message.type === 'codexy-probe-result' || message.type === 'codexy-state-result') {
        const entry = pending.get(message.id);
        if (entry) {
          pending.delete(message.id); clearTimeout(entry.timer);
          if (message.result?.probeError) entry.reject(new Error(message.result.probeError));
          else entry.resolve(message.result);
        }
        return;
      }
      if (record && ['mcp-request', 'thread-prewarm-start'].includes(message.type)) {
        try { message = await projectRequest(record, message); }
        catch (error) {
          const requestId = message.request?.id;
          record.pendingStarts.delete(String(requestId));
          void projectState(record);
          if (requestId !== undefined) await record.webview.postMessage({ type: 'mcp-response', hostId: message.hostId || 'local',
            message: { id: requestId, error: { code: -32602, message: safeError(error) } } });
          return;
        }
      }
      return original(view, message);
    };
  }
  const record = { webview, role, ready: 0, threadId: null, owner, draftProjectCwd: projects.defaultCwd(),
    pendingStarts: new Set(), fileSearches: new Map(), projectRevision: 0 };
  views.set(webview, record);
  if (!webview.__codexyProjectObserver) {
    webview.__codexyProjectObserver = true;
    const send = webview.postMessage.bind(webview);
    webview.postMessage = (message, ...rest) => {
      const current = views.get(webview);
      const response = message?.type === 'mcp-response' ? message.message : null;
      if (response?.result?.thread) projects.observeThread(response.result.thread);
      if (current && response && current.pendingStarts.delete(String(response.id))) {
        projects.refresh();
        void projectState(current);
      }
      if (current && message?.type === 'mcp-request-delivery' && message.update?.type === 'failed') {
        current.pendingStarts.delete(String(message.update.delivery?.requestId));
        void projectState(current);
      }
      return send(message, ...rest);
    };
  }
  onDispose(() => { views.delete(webview); if (focused === record) focused = null; });
}

async function projectState(record) {
  if (!record?.ready || !views.has(record.webview) || shuttingDown) return;
  const revision = ++record.projectRevision;
  const threadId = record.contextReported ? record.threadId : null;
  let cwd = threadId ? projects.threadCwds.get(threadId) || null : record.draftProjectCwd || projects.defaultCwd();
  const base = { type: 'codexy-project-state', threadId, cwd, locked: !!threadId || record.pendingStarts.size > 0 };
  await record.webview.postMessage({ ...base, loading: true, projects: [] });
  try {
    if (threadId) cwd = await projects.cwdForThread(threadId);
    const entries = await projects.entries();
    if (record.projectRevision !== revision || !views.has(record.webview)) return;
    await record.webview.postMessage({ ...base, cwd, loading: false, projects: entries });
  } catch (error) {
    if (record.projectRevision === revision) await record.webview.postMessage({ ...base, loading: false, projects: [], error: safeError(error) });
  }
}

async function selectDraftProject(record, value) {
  if (!record || record.threadId || record.pendingStarts.size) throw new Error('此会话的目录已经固定，请先新建会话再选择项目。');
  const cwd = value || await projects.browse();
  if (!cwd) return;
  const selected = await projects.select(cwd);
  record.draftProjectCwd = selected.cwd;
  await projectState(record);
  return selected;
}

async function projectRequest(record, message) {
  const prewarm = message.type === 'thread-prewarm-start';
  const request = message.request;
  if (!request?.params) return message;
  const method = prewarm ? 'thread/start' : request.method;
  let params = request.params;
  if (method === 'thread/start') {
    const cwd = record.draftProjectCwd || projects.defaultCwd() || params.cwd;
    if (cwd) {
      const selected = await projects.ensure(cwd);
      record.draftProjectCwd = selected.cwd;
      params = scopedParams(method, params, selected.cwd, selected.projectId);
    }
    if (!prewarm && !params.ephemeral) record.pendingStarts.add(String(request.id));
    void projectState(record);
  } else if (['thread/resume', 'turn/start', 'turn/steer'].includes(method)) {
    params = scopedParams(method, params);
  } else if (method.startsWith('fuzzyFileSearch')) {
    const cwd = record.threadId ? await projects.cwdForThread(record.threadId) : record.draftProjectCwd || projects.defaultCwd();
    if (method === 'fuzzyFileSearch/sessionStart') {
      params = scopedParams(method, params, cwd);
      record.fileSearches.set(params.sessionId, { ...params });
    } else if (method === 'fuzzyFileSearch/sessionUpdate') {
      const previous = record.fileSearches.get(params.sessionId);
      if (cwd && previous && previous.roots.some(root => directoryKey(root) !== directoryKey(cwd))) {
        await projects.request('fuzzyFileSearch/sessionStop', { sessionId: params.sessionId });
        const replacement = { ...previous, roots: [cwd] };
        await projects.request('fuzzyFileSearch/sessionStart', replacement);
        record.fileSearches.set(params.sessionId, replacement);
      }
    } else if (method === 'fuzzyFileSearch/sessionStop') record.fileSearches.delete(params.sessionId);
    else params = scopedParams(method, params, cwd);
  }
  return { ...message, request: { ...request, params } };
}

async function addProject(value) {
  const cwd = typeof value === 'string' ? value : value?.cwd || value?.fsPath || await projects.browse();
  if (!cwd) return;
  return projects.select(cwd);
}
async function newProjectChat(value) {
  const selected = await projects.choose(value);
  if (!selected) return;
  await vscode.commands.executeCommand('codexy.openSidebar');
  await viewRecord();
  const record = [...views.values()].find(view => view.role === 'sidebar' && view.ready);
  if (!record) throw new Error('Codexy 侧栏尚未准备好。');
  record.draftProjectCwd = selected.cwd;
  await vscode.commands.executeCommand('codexy.newChat');
  return selected;
}

// Current official UI dispatches conversation actions through its native RPC
// manager, independently of legacy mcp-request messages. Give each view its own
// capability wrapper so prewarm keys, configuration and new-thread inputs agree.
function projectManagers(hosted, webview, Capability, Subscription) {
  const scope = result => {
    if (result.status !== 'ready') return result;
    const manager = result.manager;
    // RpcTarget only exposes prototype methods/getters. Retain the native
    // instance (including its private fields and disposal), adding one layer.
    const prototype = Object.create(Object.getPrototypeOf(manager));
    Object.setPrototypeOf(manager, prototype);
    for (const name of ['prepareThreadStart', 'prewarmConversation', 'startConversation']) {
      const original = manager[name].bind(manager);
      Object.defineProperty(prototype, name, { value: async (options, ...rest) => {
        const record = views.get(webview);
        const cwd = record?.draftProjectCwd || projects.defaultCwd() || options.cwd;
        const selected = cwd ? await projects.ensure(cwd) : null;
        if (selected) options = { ...options, cwd: selected.cwd, workspaceRoots: [selected.cwd], workspaceKind: 'project' };
        const token = 'manager:' + randomBytes(8).toString('hex');
        if (record && name === 'startConversation') { record.pendingStarts.add(token); void projectState(record); }
        try { return await original(options, ...rest); }
        finally {
          if (record && name === 'startConversation') { record.pendingStarts.delete(token); projects.refresh(); void projectState(record); }
        }
      } });
    }
    const sendRequest = manager.sendRequest.bind(manager);
    Object.defineProperty(prototype, 'sendRequest', { value: async (method, params, ...rest) => {
      const record = views.get(webview);
      if (record) ({ request: { params } } = await projectRequest(record, { type: 'mcp-request', request: { method, params } }));
      return sendRequest(method, params, ...rest);
    } });
    return result;
  };
  return new class extends Capability {
    open(hostId) { return scope(hosted.open(hostId)); }
    openAccount(hostId) { return hosted.openAccount(hostId); }
    subscribe(hostId, listener) {
      const unsubscribe = Subscription.subscribe(listener, send => {
        const changed = () => send(this.open(hostId));
        hosted.listeners.add(changed);
        try { changed(); } catch (error) { hosted.listeners.delete(changed); throw error; }
        return () => { hosted.listeners.delete(changed); };
      });
      return typeof unsubscribe === 'function' ? new Subscription(unsubscribe) : unsubscribe;
    }
  }();
}

function html(value) {
  value += `\n<!-- codexy-view-${randomBytes(8).toString('hex')} -->`;
  const base = /<base href=["']([^"']+)/.exec(value)?.[1];
  if (!base) throw new Error('Unable to locate the official webview asset base');
  value = value.replace(/<script\s+type="module"/, `<script src="${base}codexy-control.js"></script><script src="${base}codexy-history.js"></script><script type="module"`);
  return process.env.CODEXY_TEST_MODE === '1' ? value.replace(/<script\s+type="module"/, `<script src="${base}codexy-probe.js"></script><script type="module"`) : value;
}

function validThreadId(id) { return typeof id === 'string' && /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i.test(id); }
function frameRequest(record, type, payload = {}) {
  const id = 'state-' + randomBytes(12).toString('hex');
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(new Error('界面状态读取超时。')); }, 15000);
    pending.set(id, { timer, resolve, reject });
    const failed = () => { pending.delete(id); clearTimeout(timer); reject(new Error('界面已关闭或尚未加载。')); };
    void Promise.resolve(record.webview.postMessage({ type, id, ...payload })).then(sent => { if (!sent) failed(); }, failed);
  });
}
async function captureUiState() {
  const saved = { sidebar: [...(ui?.sidebarViews || [])], panels: [...(ui?.editorPanels || [])], focusedOwner: focused?.owner, drafts: [] };
  await Promise.all([...views.values()].filter(record => record.ready).map(async record => {
    try { const snapshot = await frameRequest(record, 'codexy-capture-draft'); if (snapshot?.text) saved.drafts.push({ owner: record.owner, snapshot }); }
    catch { /* A hidden or disposed view has no mounted composer. */ }
  }));
  return saved;
}
async function restoreUiState(saved, threadId) {
  await ready();
  const deadline = Date.now() + rendererReadyTimeout;
  while (!ui) {
    if (shuttingDown || Date.now() >= deadline) throw new Error('Codexy 界面恢复超时。');
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  await restoreSidebarViews(saved.sidebar);
  for (const [panel, info] of saved.panels) {
    try {
      const draft = saved.drafts.find(item => item.owner === panel);
      const panelId = panel === saved.focusedOwner && threadId ? threadId : draft?.snapshot.conversationId;
      ui.editorPanels.set(panel, { ...info, ready: false, pendingMessages: [], initialRoute: panelId ? `/local/${panelId}` : info.initialRoute });
      ui.registerOnDidDisposeForWebviewPanel(panel);
      await ui.initializeWebview(panel);
    } catch { /* The editor may have been closed while the change was queued. */ }
  }
  const focusedPanel = saved.panels.find(([panel]) => panel === saved.focusedOwner);
  if (focusedPanel) { ui.focusedView = { kind: 'panel', panel: focusedPanel[0] }; }
  else if (threadId) { await vscode.commands.executeCommand('codexy.openSidebar'); await navigate(threadId); }
  for (const draft of saved.drafts) {
    const record = [...views.values()].find(item => item.owner === draft.owner);
    if (!record) continue;
    try { await frameRequest(record, 'codexy-restore-draft', { snapshot: draft.snapshot }); }
    catch { void vscode.window.showWarningMessage('Codexy：会话已恢复，但草稿恢复超时，请检查输入框。'); }
  }
}

async function viewRecord() {
  const deadline = Date.now() + rendererReadyTimeout;
  while (Date.now() < deadline) {
    const candidates = [...views.values()];
    const target = focused && views.has(focused.webview) ? focused : candidates.find(x => x.role === 'sidebar') || candidates.at(-1);
    if (target?.ready) return target;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw new Error('官方界面尚未完成加载。');
}
async function navigate(id) {
  if (!/^[0-9a-f-]{36}$/i.test(id)) throw new Error('会话 ID 格式无效。');
  const view = await viewRecord();
  view.threadId = id;
  latestThread = id;
  ui.navigateToRoute(`/local/${id}`);
}

async function waitForDisplayedThread(id) {
  const deadline = Date.now() + rendererReadyTimeout;
  while (!shuttingDown && Date.now() < deadline) {
    if ([...views.values()].some(record => record.role === 'sidebar' && record.ready && record.displayedThreadId === id)) return;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw new Error('Codexy 尚未显示目标会话，可用“按 ID 恢复会话”继续。');
}

function modelSettings(snapshot) {
  return { model: snapshot.model, config: snapshot.reasoningEffort == null ? {} : {
    model_reasoning_effort: snapshot.reasoningEffort,
  } };
}

function releaseNativeRequests() {
  for (const send of heldNativeRequests.splice(0)) send();
}
async function restoreHotDrafts(saved) {
  for (const draft of saved.drafts) {
    const record = [...views.values()].find(item => item.owner === draft.owner);
    if (record) await frameRequest(record, 'codexy-restore-draft', { snapshot: draft.snapshot });
  }
}

function switchProvider(target, threadId) { return enqueueChange('Codexy：切换渠道', progress => switchProviderNow(target, threadId, progress)); }
async function switchProviderNow(target, threadId, progress) {
  if (switching) throw new Error('正在切换，请稍候。');
  if (active.size) throw new Error('请先等待当前工作结束，或停止正在运行的回答。');
  const c = await ready();
  const record = await viewRecord();
  const id = threadId || (record.contextReported ? record.threadId : record.threadId || latestThread);
  const providers = await request('modelProvider/list', {});
  if (typeof target !== 'string') {
    const selected = await vscode.window.showQuickPick(providers.data.map(x => ({
      label: x.id === 'openai' ? '官方 · openai' : x.id, description: x.name, id: x.id,
    })), { title: 'Codexy · 切换当前会话渠道', placeHolder: `保留会话 ${id}` });
    if (!selected) return;
    target = selected.id;
  }
  if (!providers.data.some(x => x.id === target)) throw new Error('目标 provider 未配置。');
  if (switching) throw new Error('正在切换，请稍候。');
  await waitForIdle(progress);
  const savedUi = await captureUiState();
  switching = true;
  retiringConnection = c;
  const previous = preferred;
  let admitted = false;
  let settings;
  try {
    if (!id) {
      await request('model/list', { modelProvider: target, limit: 1 });
      preferred = target;
      await context.workspaceState.update('codexy.officialUiProvider', target);
      switching = false; retiringConnection = undefined; releaseNativeRequests();
      await restoreHotDrafts(savedUi);
      admitted = true;
      return { threadId: null, provider: target };
    }
    // Read the loaded session before cold resume replaces its effective config.
    const current = await request('thread/resume', { threadId: id, excludeTurns: true });
    settings = modelSettings(current);
    for (const otherId of new Set([...views.values()].map(view => view.threadId).filter(other => validThreadId(other) && other !== id))) {
      const snapshot = await request('thread/resume', { threadId: otherId, excludeTurns: true });
      resumeSettings.set(otherId, modelSettings(snapshot));
    }
    hotHandoff = { connection: c, threadIds: new Set([id]) };
    await request('codexy/runtime/reload', { threadId: id, reloadCredentials: false });
    const result = await request('thread/resume', { threadId: id, modelProvider: target, excludeTurns: true, ...settings });
    if (result.thread.id !== id || result.modelProvider !== target) throw new Error('恢复结果与目标会话或 provider 不符。');
    admitted = true;
    // Keep the native host and its webviews alive; subsequent attachment uses these settings.
    resumeSettings.set(id, modelSettings(result));
    preferred = target;
    await context.workspaceState.update('codexy.officialUiProvider', target);
    switching = false; retiringConnection = undefined; releaseNativeRequests();
    await restoreHotDrafts(savedUi);
    return { threadId: id, provider: target };
  } catch (error) {
    if (!admitted) {
      preferred = previous;
      await context.workspaceState.update('codexy.officialUiProvider', previous);
      try {
        if (id) {
          await request('thread/resume', { threadId: id, excludeTurns: true, ...settings });
          if (settings) resumeSettings.set(id, settings);
        }
        switching = false; retiringConnection = undefined; releaseNativeRequests();
        await restoreHotDrafts(savedUi);
      } catch { /* Retain the original error and never fork or erase the chat. */ }
    }
    throw error;
  } finally { hotHandoff = undefined; switching = false; retiringConnection = undefined; releaseNativeRequests(); }
}

async function reloadCredentialsNow(threadId, progress) {
  await waitForIdle(progress);
  const c = await ready();
  const record = await viewRecord();
  const id = threadId || (record.contextReported ? record.threadId : record.threadId || latestThread);
  const configuration = await request('config/read', {});
  const providers = await request('modelProvider/list', {});
  const selected = id ? await request('thread/resume', { threadId: id, excludeTurns: true }) : null;
  const previousProvider = selected?.modelProvider || preferred || configuration.config.model_provider || 'openai';
  const definition = configuration.config.model_providers?.[previousProvider];
  const provider = previousProvider === 'openai' || previousProvider === 'openai-compat'
    || definition?.requires_openai_auth === true
    || providers.data.find(item => item.id === previousProvider)?.settings?.type === 'openai'
    ? previousProvider : 'openai';
  if (!providers.data.some(item => item.id === provider)) throw new Error('当前配置不允许使用官方渠道，未应用账号切换。');
  const savedUi = await captureUiState();
  switching = true;
  retiringConnection = c;
  try {
    const threadIds = new Set([id, ...[...views.values()].map(view => view.threadId)].filter(validThreadId));
    for (const currentId of threadIds) {
      const current = await request('thread/resume', { threadId: currentId, excludeTurns: true });
      resumeSettings.set(currentId, modelSettings(current));
    }
    progress?.report({ message: `在运行中的后端应用官方凭证，目标渠道 ${provider}…` });
    hotHandoff = { connection: c, threadIds, reloadCredentials: true };
    const applied = await request('codexy/runtime/reload', { reloadCredentials: true });
    if (!applied.credentialsReloaded) throw new Error('后端未确认凭证已应用。');
    for (const currentId of threadIds) {
      const result = await request('thread/resume', { threadId: currentId, excludeTurns: true, ...resumeSettings.get(currentId),
        ...(currentId === id ? { modelProvider: provider } : {}) });
      if (result.thread.id !== currentId || (currentId === id && result.modelProvider !== provider)) throw new Error('凭证切换未恢复原会话或官方渠道。');
    }
    preferred = provider;
    await context.workspaceState.update('codexy.officialUiProvider', provider);
    switching = false; retiringConnection = undefined; releaseNativeRequests();
    await restoreHotDrafts(savedUi);
    credentialReloads++;
    return { threadId: id, credentialsApplied: true, provider, previousProvider };
  } finally { hotHandoff = undefined; switching = false; retiringConnection = undefined; releaseNativeRequests(); }
}
async function selectAccount(progress) {
  return accounts.selectAccount({ vscode, context, home: home(), progress });
}
function switchAccount(argument = '', threadId) {
  if (argument && argument !== 'reload') return Promise.reject(new Error('请使用 /account 选择账号，或 /account reload 应用当前凭证。'));
  return enqueueChange('Codexy：切换官方账号', async progress => {
    if (!argument && !await selectAccount(progress)) {
      return;
    }
    return reloadCredentialsNow(threadId, progress);
  });
}
async function executeControl(command, argument = '', threadId) {
  if (command === 'busy') { void vscode.window.showInformationMessage('Codexy：切换请求已排队，请在切换完成后发送新消息。'); return; }
  if (typeof argument !== 'string' || argument.length > 256 || /[\r\n]/.test(argument)) throw new Error('切换命令须单独发送。');
  let result;
  if (command === 'provider') result = await switchProvider(argument || undefined, threadId);
  else if (command === 'account') result = await switchAccount(argument, threadId);
  else throw new Error('请使用 /provider [渠道名]、/account 或 /account reload。');
  if (result) void vscode.window.showInformationMessage(command === 'provider' ? `Codexy：已切换渠道 ${result.provider}，会话已恢复。` : `Codexy：已应用当前官方凭证，当前渠道 ${result.provider}，会话已恢复。`);
  controlState();
  return result;
}

async function probe(action) {
  if (process.env.CODEXY_TEST_MODE !== '1') throw new Error('Test probes are disabled');
  const record = await viewRecord();
  const id = 'probe-' + randomBytes(12).toString('hex');
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(new Error('Official webview probe timed out')); }, 10000);
    pending.set(id, { resolve, reject, timer });
    record.webview.postMessage({ type: 'codexy-probe', id, action });
  });
}
async function close() {
  const processes = [...connections].map(c => c.proc).filter(Boolean);
  for (const c of connections) {
    // The owning extension context disposes the RPC manager after this process.
    // A backend disconnect must not call into an already disposed webview import.
    for (const provider of c.providers.values()) provider.onDisconnected = undefined;
    c.teardownProcess();
  }
  connections.clear();
  for (const entry of pending.values()) {
    clearTimeout(entry.timer);
    entry.reject(new Error('Codexy 后端连接已关闭。'));
  }
  pending.clear();
  requests.clear();
  views.clear();
  connection = ui = focused = undefined;
  active.clear();
  const deadline = Date.now() + 5000;
  while (processes.some(child => child.exitCode === null && child.signalCode === null) && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 25));
  }
}

const api = { ready, request, navigate, waitForDisplayedThread, switchProvider, switchAccount, close, probe,
  onHistorySnapshot: listener => { historySnapshots.add(listener); return { dispose: () => historySnapshots.delete(listener) }; },
  onHistoryEvent: listener => { historyEvents.add(listener); return { dispose: () => historyEvents.delete(listener) }; },
  activeThreadIds: () => [...active],
  addProject, newProjectChat,
  projectEntries: () => projects.entries(),
  projectThreads: entry => projects.threads(entry),
  refreshProjects: () => projects.refresh(),
  inspect: () => ({ initialized: !!connection?.initialized, active: [...active], provider: preferred,
    trace, pendingChanges: changes.length + Number(draining), credentialReloads, backendPid: connection?.proc?.pid,
    selectedProject: projects?.defaultCwd(),
    views: [...views.values()].map(x => ({ role: x.role, ready: x.ready, threadId: x.threadId, visible: !!x.owner?.visible,
      projectCwd: x.threadId ? projects?.threadCwds.get(x.threadId) : x.draftProjectCwd })) }) };
module.exports = { configure, cliPath, home, spawn, attachConnection, attachWebview, html, safeError, close, api, rendererReadyTimeout,
  preserveAccountView: () => hotHandoff?.reloadCredentials === true,
  registerUi, sidebarViews, restoreSidebarViews, captureUiState, restoreUiState, disposeChanges,
  uriHandler, projectManagers, projectTree: () => projects };
