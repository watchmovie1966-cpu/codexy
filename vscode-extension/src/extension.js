'use strict';

const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { randomBytes } = require('node:crypto');
const { Session, safeError } = require('./session');

let controller;
let view;
let initializing;
let readyResolve;
let viewReady = new Promise(resolve => { readyResolve = resolve; });

function configuredRuntime(context) {
  const config = vscode.workspace.getConfiguration('codexy');
  let link = {};
  try { link = JSON.parse(fs.readFileSync(path.join(context.extensionPath, 'runtime-link.json'), 'utf8')); } catch {}
  const backend = config.get('backendPath') || link.backend;
  const python = config.get('pythonPath') || link.python;
  for (const [name, value] of [['backendPath', backend], ['pythonPath', python]]) {
    if (!value || !path.isAbsolute(value) || !fs.existsSync(value)) {
      throw new Error(`请在设置中填写有效的 codexy.${name} 绝对路径。`);
    }
  }
  const home = config.get('codexHome') || undefined;
  if (home && (!path.isAbsolute(home) || !fs.existsSync(home))) throw new Error('codexy.codexHome 必须是已经存在的绝对目录。');
  const folder = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  return { backend, python, home, cwd: folder || os.homedir(), hasWorkspace: !!folder,
    historyLimit: config.get('historyLimit', 50), testMode: process.env.CODEXY_TEST_MODE === '1' };
}

async function handleRequest({ method, params = {} }) {
  if (method === 'item/commandExecution/requestApproval' || method === 'item/fileChange/requestApproval') {
    const file = method.includes('fileChange');
    const title = file ? 'Codexy 请求修改文件' : 'Codexy 请求运行命令';
    const changes = file ? controller?.items.get(params.itemId)?.text : undefined;
    const detail = [params.reason, changes, params.command, params.cwd, params.grantRoot && `写入目录：${params.grantRoot}`].filter(Boolean).join('\n\n');
    const available = params.availableDecisions;
    const allow = !available || available.includes('accept');
    const choices = [...(allow ? ['允许本次'] : []), '拒绝', '取消本轮'];
    const result = await vscode.window.showWarningMessage(title, { modal: true, detail: detail.slice(0, 12000) }, ...choices);
    return { decision: result === '允许本次' ? 'accept' : result === '拒绝' ? 'decline' : 'cancel' };
  }
  if (method === 'item/permissions/requestApproval') {
    const result = await vscode.window.showWarningMessage('Codexy 请求本轮额外权限', {
      modal: true, detail: `${params.reason || ''}\n${JSON.stringify(params.permissions, null, 2)}`,
    }, '允许本轮', '拒绝');
    return { permissions: result === '允许本轮' ? params.permissions : {}, scope: 'turn' };
  }
  if (method === 'item/tool/requestUserInput') {
    const answers = {};
    for (const question of params.questions || []) {
      let answer;
      if (question.options?.length && !question.isSecret) {
        const choices = question.options.map(x => ({ label: x.label, description: x.description }));
        if (question.isOther) choices.push({ label: '填写其他答案', other: true });
        const selected = await vscode.window.showQuickPick(choices, { title: question.header, placeHolder: question.question });
        if (selected?.other) answer = await vscode.window.showInputBox({ prompt: question.question });
        else answer = selected?.label;
      } else answer = await vscode.window.showInputBox({ title: question.header, prompt: question.question, password: !!question.isSecret });
      if (answer === undefined) throw new Error('用户已取消');
      answers[question.id] = { answers: [answer] };
    }
    return { answers };
  }
  throw new Error('暂不支持该服务端交互；已拒绝请求。');
}

function html(context, webview) {
  const nonce = randomBytes(24).toString('base64');
  const script = webview.asWebviewUri(vscode.Uri.joinPath(context.extensionUri, 'media', 'app.js'));
  const style = webview.asWebviewUri(vscode.Uri.joinPath(context.extensionUri, 'media', 'style.css'));
  return fs.readFileSync(path.join(context.extensionPath, 'media', 'index.html'), 'utf8')
    .replaceAll('{{CSP}}', webview.cspSource).replaceAll('{{NONCE}}', nonce)
    .replaceAll('{{SCRIPT}}', script.toString()).replaceAll('{{STYLE}}', style.toString());
}

function activate(context) {
  const output = vscode.window.createOutputChannel('Codexy');
  context.subscriptions.push(output);
  let publishTimer;
  const probes = new Map();
  let remembered = '';
  function publish(state) {
    clearTimeout(publishTimer);
    publishTimer = setTimeout(() => view?.webview.postMessage({ type: 'state', state }), 25);
    const metadata = { threadId: state.thread?.id || null, provider: state.provider, model: state.model };
    const encoded = JSON.stringify(metadata);
    if (remembered !== encoded) {
      remembered = encoded;
      context.workspaceState.update('session', metadata);
    }
  }
  function getSession() {
    if (!controller) {
      if (!vscode.workspace.isTrusted) throw new Error('请先信任当前工作区。');
      const saved = context.workspaceState.get('session', {});
      controller = new Session({ ...configuredRuntime(context), provider: saved.provider, model: saved.model, handleRequest });
      controller.on('state', publish);
      output.appendLine('Codexy 已准备使用独立的定制后端。');
    }
    return controller;
  }
  async function ready() {
    const session = getSession();
    if (!initializing && !session.connected) {
      const saved = context.workspaceState.get('session', {});
      initializing = session.initialize(saved.threadId).catch(error => {
        session.error = safeError(error);
        session.publish();
        throw error;
      }).finally(() => { initializing = null; });
    }
    if (initializing) await initializing;
    return session;
  }
  async function run(action) {
    try { return await action(); } catch (error) {
      const message = safeError(error);
      if (controller) { controller.error = message; controller.publish(); }
      else view?.webview.postMessage({ type: 'startupError', message });
      vscode.window.showErrorMessage(`Codexy：${message}`);
      return undefined;
    }
  }
  async function focus() {
    await vscode.commands.executeCommand('workbench.view.extension.codexy');
    await vscode.commands.executeCommand('codexy.chat.focus');
  }
  async function resume(id) {
    const session = await ready();
    session.requireIdle();
    if (typeof id !== 'string' || !id) {
      await session.refreshThreads();
      const choices = session.threads.map(x => ({ label: x.title.slice(0, 120),
        description: `${x.provider || ''} · ${x.id}`, detail: x.cwd, id: x.id }));
      choices.unshift({ label: '输入会话 ID…', manual: true });
      const selected = await vscode.window.showQuickPick(choices, { title: 'Codexy · 恢复本地会话', matchOnDescription: true });
      if (!selected) return;
      id = selected.manual ? await vscode.window.showInputBox({ prompt: '粘贴原会话 ID', ignoreFocusOut: true }) : selected.id;
    }
    if (!id) return;
    if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id.trim())) throw new Error('会话 ID 格式无效。');
    await session.resume(id.trim());
    await focus();
  }
  async function provider(id) {
    const session = await ready();
    session.requireIdle();
    if (!id) {
      const selected = await vscode.window.showQuickPick(session.providers.map(x => ({
        label: x.id === 'openai' ? '官方 · openai' : x.id, description: x.name, id: x.id,
      })), { title: '切换并重新连接当前会话', placeHolder: '会话 ID 和历史将保留' });
      if (!selected) return;
      id = selected.id;
    }
    await session.switchProvider(id);
  }
  async function selection() {
    const editor = vscode.window.activeTextEditor;
    if (!editor || editor.selection.isEmpty) throw new Error('请先在编辑器中选中代码。');
    const text = editor.document.getText(editor.selection);
    if (text.length > 50000) throw new Error('选中代码超过 50000 字符，请缩小范围。');
    const file = vscode.workspace.asRelativePath(editor.document.uri);
    await focus();
    view?.webview.postMessage({ type: 'append', text: `\n\n文件 ${file}:${editor.selection.start.line + 1}\n\`\`\`${editor.document.languageId}\n${text}\n\`\`\`\n` });
  }
  async function login() {
    const session = await ready();
    session.requireIdle();
    const result = await session.client.request('account/login/start', { type: 'chatgpt' });
    const uri = vscode.Uri.parse(result.authUrl);
    if (uri.scheme !== 'https' || !['auth.openai.com', 'auth0.openai.com'].includes(uri.authority)) throw new Error('后端返回了未知的登录地址。');
    await vscode.env.openExternal(uri);
  }
  const commands = {
    open: focus,
    newChat: async () => { await (await ready()).newChat(); await focus(); },
    resume, switchProvider: provider,
    stop: async () => { await (await ready()).stop(); },
    restart: async () => { if (controller) await controller.restart(); else await ready(); },
    addSelection: selection, login,
    openConfig: async () => {
      const home = configuredRuntime(context).home || process.env.CODEX_HOME || path.join(os.homedir(), '.codex');
      await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(home, 'config.toml'))));
    },
  };
  for (const [name, handler] of Object.entries(commands)) {
    context.subscriptions.push(vscode.commands.registerCommand(`codexy.${name}`, (...args) => run(() => handler(...args))));
  }
  context.subscriptions.push(vscode.window.registerWebviewViewProvider('codexy.chat', {
    resolveWebviewView(resolved) {
      view = resolved;
      view.webview.options = { enableScripts: true, localResourceRoots: [vscode.Uri.joinPath(context.extensionUri, 'media')] };
      view.webview.html = html(context, view.webview);
      view.webview.onDidReceiveMessage(message => run(async () => {
        if (!message || typeof message.type !== 'string') return;
        if (message.type === 'probeResult' && process.env.CODEXY_TEST_MODE === '1') {
          const resolve = probes.get(message.id);
          if (resolve) { probes.delete(message.id); resolve(message.result); }
          return;
        }
        if (message.type === 'ready') { readyResolve(); await ready(); controller.publish(); return; }
        const session = await ready();
        switch (message.type) {
          case 'send':
            if (typeof message.text !== 'string' || message.text.length > 1000000) throw new Error('消息内容无效或过长。');
            if (typeof message.model === 'string') session.setModel(message.model);
            await session.send(message.text);
            view?.webview.postMessage({ type: 'sent', text: message.text });
            break;
          case 'setModel': session.setModel(message.model); break;
          case 'provider': await provider(message.provider); break;
          case 'resume': {
            const id = message.id || await vscode.window.showInputBox({ prompt: '粘贴原会话 ID', ignoreFocusOut: true });
            if (id) await resume(id);
            break;
          }
          case 'refresh': await session.refreshThreads(); break;
          case 'moreThreads': await session.refreshThreads(true); break;
          case 'older': await session.loadHistory(true); break;
          case 'new': await session.newChat(); break;
          case 'stop': await session.stop(); break;
          case 'selection': await selection(); break;
          case 'login': await login(); break;
          case 'copyId': if (session.thread) await vscode.env.clipboard.writeText(session.thread.id); break;
          case 'copyText': if (typeof message.text === 'string' && message.text.length <= 1000000) await vscode.env.clipboard.writeText(message.text); break;
        }
      }), null, context.subscriptions);
      view.onDidDispose(() => { view = null; viewReady = new Promise(resolve => { readyResolve = resolve; }); });
    },
  }, { webviewOptions: { retainContextWhenHidden: true } }));
  const api = { ready, getSession, waitForView: () => viewReady, handleRequest };
  if (process.env.CODEXY_TEST_MODE === '1') api.inspectView = async (action) => {
    if (!view) throw new Error('Webview is not open');
    const id = randomBytes(12).toString('hex');
    let timer;
    try {
      return await new Promise((resolve, reject) => {
        probes.set(id, resolve);
        timer = setTimeout(() => { probes.delete(id); reject(new Error('Webview probe timed out')); }, 10000);
        view.webview.postMessage({ type: 'probe', id, action });
      });
    } finally { clearTimeout(timer); }
  };
  return api;
}

async function deactivate() {
  if (controller) await controller.close();
  controller = null;
}

module.exports = { activate, deactivate };
