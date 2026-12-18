'use strict';
const vscode = require('vscode');
const fs = require('node:fs/promises');
const path = require('node:path');
const runtime = require('./codexy-runtime.cjs');
const { api } = runtime;
let upstream;
let nativeContext;
let stopping;
let cliReceiver;
let historyEditor;

async function stopNative() {
  if (stopping) return stopping;
  const previousContext = nativeContext;
  const previousModule = upstream;
  nativeContext = undefined;
  upstream = undefined;
  stopping = (async () => {
    await runtime.close();
    if (previousContext) {
      for (const subscription of previousContext.subscriptions.splice(0).reverse()) subscription.dispose();
    }
    await previousModule?.deactivate?.();
  })();
  try { await stopping; }
  finally { stopping = undefined; }
}

async function activate(context) {
  async function startNative() {
    nativeContext = Object.create(context);
    Object.defineProperty(nativeContext, 'subscriptions', { value: [] });
    // Upstream caches its output channel and RPC imports at module scope.
    // Re-evaluate those bindings after disposing the previous host.
    delete require.cache[require.resolve('./extension.js')];
    upstream = require('./extension.js');
    await upstream.activate(nativeContext);
  }
  runtime.configure(context, async threadId => {
    const saved = await runtime.captureUiState();
    await stopNative();
    await startNative();
    await runtime.restoreUiState(saved, threadId);
  });
  await vscode.commands.executeCommand('setContext', 'codexy.projectsAvailable', true);
  async function openSession(threadId, modelProvider) {
    if (typeof threadId !== 'string' || !/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(threadId)) {
      throw new Error('会话 ID 格式无效。');
    }
    try {
      await vscode.commands.executeCommand('codexy.openSidebar');
      if (modelProvider) return await api.switchProvider(modelProvider, threadId);
      const { thread } = await api.request('thread/read', { threadId });
      if (thread?.id !== threadId) throw new Error('Codexy 未找到该会话。');
      await api.navigate(threadId);
      return { threadId };
    } catch (error) {
      if (process.env.CODEXY_TEST_MODE === '1') console.error(error.stack);
      throw new Error(runtime.safeError(error));
    }
  }
  historyEditor = new (require('./codexy-history-editor.cjs').HistoryEditor)(context, api, async id => {
    await openSession(id);
    await api.waitForDisplayedThread(id);
  }, runtime.safeError);
  context.subscriptions.push({ dispose: () => historyEditor?.dispose() });
  const run = action => Promise.resolve().then(action).catch(error => {
    vscode.window.showErrorMessage(`Codexy：${runtime.safeError(error)}`);
  });
  context.subscriptions.push(vscode.commands.registerCommand('codexy.open', () => vscode.commands.executeCommand('codexy.openSidebar')));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.configureOpenAI', () => run(async () => {
    const file = path.join(runtime.home(), 'codexy.toml');
    try { await fs.access(file); }
    catch (error) {
      if (error.code !== 'ENOENT') throw error;
      await fs.mkdir(path.dirname(file), { recursive: true });
      await fs.writeFile(file, '# Codexy-only OpenAI request headers. Restart the backend after editing.\n[model_providers.openai.http_headers]\n# version = "0.177.4"\n', { flag: 'wx' });
    }
    await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(vscode.Uri.file(file)), { preview: false });
  })));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.openHistory', () => run(() => historyEditor.show())));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.openHistoryPanel', () => run(() => historyEditor.showBottom())));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.resume', id => run(async () => {
    id ||= await vscode.window.showInputBox({ prompt: '输入原会话 ID' });
    if (id) { await vscode.commands.executeCommand('codexy.openSidebar'); await api.navigate(id.trim()); }
  })));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.switchProvider', target => run(() => api.switchProvider(target))));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.switchAccount', mode => run(() => api.switchAccount(mode))));
  context.subscriptions.push(vscode.window.registerTreeDataProvider('codexy.projects', runtime.projectTree()));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.addProject', value => run(() => api.addProject(value))));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.newProjectChat', value => run(() => api.newProjectChat(value))));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.refreshProjects', () => api.refreshProjects()));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.showProjects', () => vscode.commands.executeCommand('codexy.projects.focus')));
  context.subscriptions.push(vscode.commands.registerCommand('codexy.openProjectThread', id => run(() => openSession(id))));
  context.subscriptions.push({ dispose: () => { runtime.disposeChanges(); void stopNative(); } });
  await startNative();
  cliReceiver = await require('./codexy-vscode-handoff.cjs').startReceiver({
    env: { ...process.env, CODEX_HOME: runtime.home() },
    info: () => ({ extensionId: context.extension.id, focused: vscode.window.state.focused,
      workspaces: (vscode.workspace.workspaceFolders || []).map(folder => folder.uri.fsPath) }),
    open: async id => {
      await openSession(id);
      await api.waitForDisplayedThread(id);
    },
  });
  context.subscriptions.push(cliReceiver);
  return { ...api, openSession, openHistoryEditor: () => historyEditor.show(), openHistoryPanel: () => historyEditor.showBottom(),
    probeHistory: action => historyEditor.probe(action), probeHistoryPanel: action => historyEditor.probe(action, 'bottom'),
    close: async () => { historyEditor?.dispose(true); cliReceiver?.dispose(); cliReceiver = null; await api.close(); } };
}

async function deactivate() {
  historyEditor?.dispose();
  cliReceiver?.dispose();
  cliReceiver = null;
  runtime.disposeChanges();
  await stopNative();
}
module.exports = { activate, deactivate };
