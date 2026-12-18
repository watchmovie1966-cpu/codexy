'use strict';
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { fixture, lastUser } = require('../../vscode-extension/tests/fixture');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const authValues = new Map();
async function until(test, seconds = 120) {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) { if (await test()) return; await delay(150); }
  throw new Error('Control UI condition timed out');
}
function auth(label) {
  if (authValues.has(label)) return authValues.get(label);
  const payload = { sub: `codexy-test-${label}`, email: `${label}@example.invalid`, email_verified: true,
    exp: Math.floor(Date.now() / 1000) + 86400, 'https://api.openai.com/auth': {
      chatgpt_account_id: `00000000-0000-4000-8000-00000000000${label}`, chatgpt_user_id: `test-user-${label}`, chatgpt_plan_type: 'pro',
    } };
  const header = Buffer.from('{"alg":"RS256","typ":"JWT"}').toString('base64url');
  const id = header + '.' + Buffer.from(JSON.stringify(payload)).toString('base64url') + '.test';
  const value = { OPENAI_API_KEY: null, tokens: { id_token: id, access_token: header + '.' + Buffer.from(JSON.stringify({ ...payload, scope: 'openid profile offline_access', iat: Math.floor(Date.now() / 1000) - 30 })).toString('base64url') + '.access-' + label,
    refresh_token: `unused-test-refresh-${label}`, account_id: payload['https://api.openai.com/auth'].chatgpt_account_id }, last_refresh: new Date().toISOString() };
  authValues.set(label, value);
  return value;
}
function writeAuth(home, label) {
  const temp = path.join(home, 'auth.command.tmp');
  fs.writeFileSync(temp, JSON.stringify(auth(label)));
  fs.renameSync(temp, path.join(home, 'auth.json'));
}
async function nativeBackendPid(parent) {
  const child = spawn(process.env.CODEXY_PROCESS_PROBE_PYTHON, ['-c',
    'import psutil,sys,json;print(json.dumps([p.pid for p in psutil.Process(int(sys.argv[1])).children(recursive=True) if p.name().lower()=="codex-app-server.exe"]))', String(parent)], { windowsHide: true });
  let output = '';
  child.stdout.on('data', chunk => { output += chunk; });
  assert.equal((await once(child, 'exit'))[0], 0);
  const ids = JSON.parse(output);
  assert.equal(ids.length, 1);
  return ids[0];
}
exports.run = async () => {
  const root = process.env.CODEXY_E2E_ROOT;
  const project = path.resolve(__dirname, '../..');
  const f = await fixture(path.join(root, 'scenario'));
  let holdNextReply = false;
  const endpointHandlers = f.a.server.listeners('request');
  f.a.server.removeAllListeners('request');
  f.a.server.on('upgrade', (request, socket) => {
    socket.end('HTTP/1.1 426 Upgrade Required\r\nContent-Length: 0\r\nConnection: close\r\n\r\n');
  });
  f.a.server.on('request', (request, response) => {
    const route = request.url.split('?')[0];
    if (route === '/oauth/token') {
      const { tokens } = JSON.parse(fs.readFileSync(path.join(f.home, 'auth.json'), 'utf8'));
      request.resume();
      response.writeHead(200, { 'Content-Type': 'application/json' });
      response.end(JSON.stringify(tokens));
      return;
    }
    if (request.method === 'GET' && route.endsWith('/accounts/check')) {
      response.writeHead(200, { 'Content-Type': 'application/json' });
      response.end(JSON.stringify({ accounts: [{ id: request.headers['chatgpt-account-id'] || auth('a').tokens.account_id,
        workspace_backend_origin: 'https://chatgpt.com', account_routing_override: 'NO_CONSTRAINT' }] }));
      return;
    }
    if (request.method === 'GET' && route.endsWith('/usage')) {
      const label = request.headers.authorization === 'Bearer ' + auth('b').tokens.access_token ? 'b' : 'a';
      response.writeHead(200, { 'Content-Type': 'application/json' });
      response.end(JSON.stringify({ account_id: auth(label).tokens.account_id, user_id: `test-user-${label}`, plan_type: 'pro', rate_limit: { allowed: true, limit_reached: false,
        primary_window: { used_percent: label === 'a' ? 11 : 73, limit_window_seconds: 18000, reset_after_seconds: 1800, reset_at: Math.floor(Date.now() / 1000) + 1800 },
      } }));
      return;
    }
    if (route !== '/v1/responses') {
      request.resume();
      response.writeHead(200, { 'Content-Type': 'application/json' });
      response.end('{}');
      return;
    }
    if (request.method === 'POST' && holdNextReply) {
      holdNextReply = false;
      const write = response.write.bind(response);
      const end = response.end.bind(response);
      let completion;
      response.write = (chunk, ...args) => {
        if (String(chunk).startsWith('event: response.completed\n')) { completion = chunk; return true; }
        return write(chunk, ...args);
      };
      response.end = (...args) => {
        if (!completion) return end(...args);
        setTimeout(() => {
          if (!response.destroyed) { write(completion); end(...args); }
        }, 4500);
        return response;
      };
    }
    for (const handler of endpointHandlers) handler(request, response);
  });
  f.config = f.config.replace("model='gpt-5.4'", "model='gpt-6.3-astra'")
    .replace("cli_auth_credentials_store='ephemeral'", "cli_auth_credentials_store='file'")
    .replace("approval_policy='on-request'", "approval_policy='never'")
    .replace("sandbox_mode='read-only'", "sandbox_mode='danger-full-access'")
    .replace('[features]\n', '[features]\nenable_request_compression=false\n');
  f.config = `chatgpt_base_url='http://127.0.0.1:${f.a.port}/backend-api'\nopenai_base_url='http://127.0.0.1:${f.a.port}/v1'\nmodel_catalog_json=${JSON.stringify(path.join(project, 'codex-0.177.4/codex-rs/models-manager/models.json'))}\n` + f.config;
  f.config += `\n[model_providers.openai-compat]\nname='OpenAI'\nbase_url='http://127.0.0.1:${f.a.port}/v1'\nwire_api='responses'\nrequires_openai_auth=true\nsupports_websockets=false\n`;
  // The fixture lives under the checkout's Git root. Predeclare that trust so
  // VS Code startup does not append an unrelated trust entry during this test.
  f.config += `\n[projects.${JSON.stringify(project)}]\ntrust_level='trusted'\n`;
  process.env.CODEX_REFRESH_TOKEN_URL_OVERRIDE = `http://127.0.0.1:${f.a.port}/oauth/token`;
  fs.writeFileSync(path.join(f.home, 'config.toml'), f.config);
  writeAuth(f.home, 'a');
  const report = { completed: false, checks: [] };
  const stage = value => fs.writeFileSync(path.join(root, 'progress.json'), JSON.stringify({ stage: value, time: new Date().toISOString() }));
  let api;
  try {
    const extension = vscode.extensions.getExtension(process.env.CODEXY_EXTENSION_ID || 'codexy-local.codexy');
    const defaults = JSON.parse(fs.readFileSync(path.join(extension.extensionPath, 'out/codexy-runtime.json'), 'utf8'));
    const options = vscode.workspace.getConfiguration('codexy');
    const runtime = { python: options.get('pythonPath') || defaults.python, backend: options.get('backendPath') || defaults.backend };
    stage('seed');
    const program = `import sys,json,os\nsys.path.insert(0,sys.argv[1])\nfrom validate_live import RpcClient\nfrom pathlib import Path\nc=RpcClient(Path(sys.argv[2]),Path(sys.argv[3]),os.environ.copy())\ntry:\n c.initialize()\n t=c.request('thread/start',{'modelProvider':'a','cwd':sys.argv[4]})['thread']['id']\n c.turn(t,'CONTROL_SEED')\n print(json.dumps({'id':t}))\nfinally:\n c.close()\n`;
    const child = spawn(runtime.python, ['-u', '-c', program, path.join(project, 'scripts'), runtime.backend, f.home, f.workspace], { env: { ...process.env, CODEX_HOME: f.home }, windowsHide: true });
    let output = '', error = '';
    child.stdout.on('data', chunk => { output += chunk; }); child.stderr.on('data', chunk => { error += chunk; });
    assert.equal((await once(child, 'exit'))[0], 0, error);
    const id = JSON.parse(output.trim()).id;
    report.threadId = id;
    stage('activate');
    api = await extension.activate();
    await vscode.commands.executeCommand('codexy.open');
    await api.ready();
    await api.navigate(id);
    await until(async () => {
      const view = await api.probe();
      fs.writeFileSync(path.join(root, 'current-ui.json'), JSON.stringify({ ...view, runtime: api.inspect() }, null, 2));
      return view.text.includes('MOCK_A') && view.editables.some(x => x.visible && x.editable === 'true');
    });
    const hot = process.env.CODEXY_HOT_TEST === '1';
    const originalProxyPid = api.inspect().backendPid;
    const originalNativePid = hot ? await nativeBackendPid(originalProxyPid) : null;
    const originalDocument = (await api.probe()).documentIdentity;
    async function assertHotIdentity() {
      if (!hot) return;
      assert.equal(api.inspect().backendPid, originalProxyPid, 'the native host bridge remains alive');
      assert.equal(await nativeBackendPid(originalProxyPid), originalNativePid, 'the actual native app-server remains alive');
      assert.equal((await api.probe()).documentIdentity, originalDocument, 'the webview document was not reloaded');
    }
    async function assertStatus(provider, account, remaining, keepOpen = false) {
      await api.probe({ type: 'input', text: '/status' });
      await until(async () => (await api.probe()).text.includes('Status'));
      await api.probe({ type: 'key', selector: '[data-codex-composer][contenteditable="true"],.ProseMirror[contenteditable="true"]', key: 'Enter' });
      await until(async () => {
        const view = await api.probe();
        fs.writeFileSync(path.join(root, `status-${provider}-${account || 'relay'}.json`), JSON.stringify(view, null, 2));
        return view.text.includes(`Provider:\n${provider}\n`) && (!account || view.text.includes(account)) && (!remaining || view.text.includes(remaining));
      }, 20);
      const text = (await api.probe()).text;
      if (!account) assert.match(text, /当前渠道未提供额度查询/);
      if (!keepOpen) await api.probe({ type: 'click', pattern: '^(Close|关闭)$' });
      return text;
    }
    stage('native slash menu');
    const menu = await api.probe({ type: 'input', text: '/pro' });
    fs.writeFileSync(path.join(root, 'slash-menu.json'), JSON.stringify(menu, null, 2));
    await until(async () => (await api.probe()).text.includes('Provider'));
    await api.probe({ type: 'send', text: '/model_provider b' });
    await until(() => api.inspect().provider === 'b' && api.inspect().pendingChanges === 0);
    await until(async () => (await api.probe()).text.includes('CONTROL_SEED'));
    await api.probe({ type: 'send', text: 'CONTROL_B' });
    await until(() => f.b.requests.some(x => lastUser(x.body).includes('CONTROL_B')));
    await until(() => !api.inspect().active.length);
    await assertHotIdentity();
    await assertStatus('b');
    assert.ok(!f.a.requests.concat(f.b.requests).some(x => /^\/(provider|model_provider|account)/.test(lastUser(x.body))));
    report.checks.push('native slash menu and /model_provider switch without sending commands to the model');
    stage('draft preservation');
    await api.probe({ type: 'input', text: 'UNSENT_CONTROL_DRAFT' });
    await api.switchProvider('a', id);
    await until(async () => (await api.probe()).editables.some(x => x.visible && x.text.includes('UNSENT_CONTROL_DRAFT')));
    report.checks.push('unsent composer draft survives backend reconnect');
    await assertHotIdentity();
    stage('busy deferred provider');
    holdNextReply = true;
    await api.probe({ type: 'send', text: 'TEST_BUSY' });
    await until(() => api.inspect().active.length > 0);
    const before = api.inspect().backendPid;
    const queued = api.switchProvider('b', id);
    await delay(350);
    assert.equal(api.inspect().backendPid, before);
    assert.ok(api.inspect().pendingChanges > 0);
    await queued;
    assert.equal(api.inspect().provider, 'b');
    await assertHotIdentity();
    await until(async () => (await api.probe()).text.includes('TEST_BUSY'));
    report.checks.push('channel change waits for the active reply to finish');
    stage('official provider');
    await api.probe({ type: 'send', text: '/provider openai' });
    await until(() => api.inspect().provider === 'openai' && api.inspect().pendingChanges === 0);
    stage('official provider history');
    await until(async () => (await api.probe()).text.includes('CONTROL_B'));
    stage('official model request');
    await api.probe({ type: 'send', text: 'OFFICIAL_A' });
    await until(() => f.a.requests.some(x => lastUser(x.body).includes('OFFICIAL_A')));
    await until(() => !api.inspect().active.length);
    assert.ok(f.a.requests.find(x => lastUser(x.body).includes('OFFICIAL_A')).auth === 'Bearer ' + auth('a').tokens.access_token, 'official turn uses account A');
    await assertStatus('openai', 'a@example.invalid', '89%');
    stage('explicit credential application');
    const oldPid = api.inspect().backendPid;
    writeAuth(f.home, 'b');
    await delay(1200);
    assert.equal(api.inspect().backendPid, oldPid, 'file changes alone never trigger a restart');
    assert.equal(api.inspect().credentialReloads, 0);
    await api.probe({ type: 'monitor-chat', marker: 'OFFICIAL_A' });
    await api.probe({ type: 'send', text: '/account reload' });
    await until(() => api.inspect().credentialReloads === 1 && api.inspect().pendingChanges === 0);
    await delay(200);
    const continuity = (await api.probe()).continuity;
    fs.writeFileSync(path.join(root, 'chat-continuity.json'), JSON.stringify(continuity, null, 2));
    assert.equal(continuity.historyDisappeared, false, 'existing chat history stays visible during credential reload');
    assert.equal(continuity.editorDetached, false, 'the existing composer stays mounted during credential reload');
    Object.assign(report, { chatHistoryStayedVisible: true, composerStayedMounted: true });
    await until(async () => (await api.probe()).text.includes('OFFICIAL_A'));
    await api.probe({ type: 'send', text: 'OFFICIAL_B' });
    await until(() => f.a.requests.some(x => lastUser(x.body).includes('OFFICIAL_B')));
    await until(() => !api.inspect().active.length);
    assert.ok(f.a.requests.find(x => lastUser(x.body).includes('OFFICIAL_B')).auth === 'Bearer ' + auth('b').tokens.access_token, 'official turn uses account B');
    await assertHotIdentity();
    report.checks.push('no auth-file listener; /account reload applies the actual new official credential');
    stage('Accounts Manager command integration');
    let managerCalls = 0;
    const managerStorage = path.join(root, 'profile/User/globalStorage/wannanbigpig.codex-accounts-manager');
    fs.mkdirSync(managerStorage, { recursive: true });
    function accountIndex(first) {
      fs.writeFileSync(path.join(managerStorage, 'accounts-index.json'), JSON.stringify({ accounts: [first, first === 'a' ? 'b' : 'a'].map(label => ({
        id: label, email: `${label}@example.invalid`, accountId: auth(label).tokens.account_id,
        userId: `test-user-${label}`, planType: 'pro', isActive: label === 'b',
      })) }));
    }
    async function pickAccount(label, cancel = false) {
      accountIndex(label);
      const before = managerCalls;
      await until(() => api.inspect().pendingChanges > 0 && !api.inspect().active.length, 15);
      await delay(600);
      await until(async () => {
        await vscode.commands.executeCommand(cancel ? 'workbench.action.closeQuickOpen' : 'workbench.action.acceptSelectedQuickOpenItem');
        await delay(150);
        return cancel ? api.inspect().pendingChanges === 0 : managerCalls > before;
      }, 8);
    }
    const command = vscode.commands.registerCommand('codexAccounts.switchAccount', selected => {
      managerCalls++;
      assert.ok(selected, 'Codexy passes the explicitly selected account to the manager');
      if (selected.isActive) return; // Real manager: already active globally, no auth.json rewrite.
      writeAuth(f.home, selected.id);
    });
    try {
      holdNextReply = true;
      await api.probe({ type: 'send', text: 'TEST_BUSY' });
      await until(() => api.inspect().active.length > 0);
      const activePid = api.inspect().backendPid;
      const firstPick = pickAccount('a');
      await until(async () => {
        const typed = await api.probe({ type: 'input', text: '/account' });
        return typed.editables.some(editor => editor.visible && editor.text.includes('/account'));
      }, 8);
      const entered = await api.probe({ type: 'key', selector: '[data-codex-composer][contenteditable="true"],.ProseMirror[contenteditable="true"]', key: 'Enter' });
      fs.writeFileSync(path.join(root, 'account-command.json'), JSON.stringify({ entered, runtime: api.inspect() }, null, 2));
      await delay(350);
      assert.equal(managerCalls, 0, 'account selection starts after the current reply');
      assert.equal(api.inspect().backendPid, activePid);
      await until(() => managerCalls > 0, 15);
      await firstPick;
      await until(() => api.inspect().credentialReloads === 2 && api.inspect().pendingChanges === 0);
      await until(async () => (await api.probe()).text.includes('OFFICIAL_B'));
      await api.probe({ type: 'send', text: 'OFFICIAL_ACCOUNT_PICKER_A' });
      await until(() => f.a.requests.some(x => lastUser(x.body).includes('OFFICIAL_ACCOUNT_PICKER_A')));
      await until(() => !api.inspect().active.length);
      assert.ok(f.a.requests.find(x => lastUser(x.body).includes('OFFICIAL_ACCOUNT_PICKER_A')).auth === 'Bearer ' + auth('a').tokens.access_token, 'account picker restores official account A');
      assert.equal(managerCalls, 1);
      await assertHotIdentity();
      stage('account picker without chat remount');
      writeAuth(f.home, 'b'); // CLI switches first; the VS Code backend still holds A.
      const cliAuthRevision = fs.statSync(path.join(f.home, 'auth.json')).mtimeMs;
      await delay(500);
      await api.probe({ type: 'monitor-chat', marker: 'OFFICIAL_ACCOUNT_PICKER_A' });
      const secondPick = pickAccount('b');
      await api.probe({ type: 'send', text: '/account' });
      await until(() => api.inspect().credentialReloads === 3 && api.inspect().pendingChanges === 0);
      await secondPick;
      assert.equal(fs.statSync(path.join(f.home, 'auth.json')).mtimeMs, cliAuthRevision, 'already-global B is applied even when the manager does not rewrite credentials');
      await delay(200);
      const pickerContinuity = (await api.probe()).continuity;
      fs.writeFileSync(path.join(root, 'picker-chat-continuity.json'), JSON.stringify(pickerContinuity, null, 2));
      assert.equal(pickerContinuity.historyDisappeared, false, 'account picker retains existing history');
      assert.equal(pickerContinuity.editorDetached, false, 'account picker keeps the original composer mounted');
      await api.probe({ type: 'send', text: 'OFFICIAL_ACCOUNT_PICKER_B' });
      await until(() => f.a.requests.some(x => lastUser(x.body).includes('OFFICIAL_ACCOUNT_PICKER_B')));
      await until(() => !api.inspect().active.length);
      assert.equal(f.a.requests.find(x => lastUser(x.body).includes('OFFICIAL_ACCOUNT_PICKER_B')).auth, 'Bearer ' + auth('b').tokens.access_token);
      assert.equal(managerCalls, 2);
      await assertHotIdentity();
      await assertStatus('openai', 'b@example.invalid', '27%');
      report.checks.push('CLI selects B first; selecting B once in VS Code applies its actual request credential without rewriting auth.json');
      report.checks.push('/status reads the current thread provider and live backend account/usage instead of cached global provider data');
      stage('canceling does not apply credentials changed by the CLI');
      writeAuth(f.home, 'a');
      const cancelStalePick = pickAccount('b', true);
      const canceledSelection = api.switchAccount('', id);
      await cancelStalePick;
      assert.equal(await canceledSelection, undefined);
      assert.equal(managerCalls, 2);
      assert.equal(api.inspect().credentialReloads, 3);
      await api.probe({ type: 'send', text: 'CANCELED_SELECTION_STILL_B' });
      await until(() => f.a.requests.some(x => lastUser(x.body).includes('CANCELED_SELECTION_STILL_B')));
      await until(() => !api.inspect().active.length);
      assert.equal(f.a.requests.find(x => lastUser(x.body).includes('CANCELED_SELECTION_STILL_B')).auth, 'Bearer ' + auth('b').tokens.access_token);
      await assertStatus('openai', 'b@example.invalid', '27%', true);
      writeAuth(f.home, 'b');
      stage('open status refreshes on provider changes');
      await api.switchProvider('b', id);
      await until(async () => {
        const view = await api.probe();
        fs.writeFileSync(path.join(root, 'status-open-during-switch.json'), JSON.stringify(view, null, 2));
        return view.text.includes('Provider:\nb\n') && view.text.includes('当前渠道未提供额度查询') && !view.text.includes('b@example.invalid');
      }, 15);
      await api.probe({ type: 'click', pattern: '^(Close|关闭)$' });
      report.checks.push('canceling after a CLI credential change retains backend B; an already-open /status refreshes when its provider changes');
      stage('same official account selection activates the official route from a relay');
      const canceledPick = pickAccount('b', true);
      await api.probe({ type: 'send', text: '/account' });
      await canceledPick;
      assert.equal(managerCalls, 2);
      assert.equal(api.inspect().credentialReloads, 3);
      assert.equal(api.inspect().provider, 'b', 'canceling the account picker leaves the relay untouched');
      const samePick = pickAccount('b');
      await api.probe({ type: 'send', text: '/account' });
      await until(() => api.inspect().credentialReloads === 4 && api.inspect().pendingChanges === 0);
      await samePick;
      assert.equal(managerCalls, 3);
      assert.equal(api.inspect().provider, 'openai');
      await api.probe({ type: 'send', text: 'SAME_ACCOUNT_FROM_RELAY_B' });
      await until(() => f.a.requests.some(x => lastUser(x.body).includes('SAME_ACCOUNT_FROM_RELAY_B')));
      await until(() => !api.inspect().active.length);
      assert.equal(f.a.requests.find(x => lastUser(x.body).includes('SAME_ACCOUNT_FROM_RELAY_B')).auth, 'Bearer ' + auth('b').tokens.access_token);
      assert.ok(!f.b.requests.some(x => lastUser(x.body).includes('SAME_ACCOUNT_FROM_RELAY_B')));
      await assertHotIdentity();
    } finally { command.dispose(); }
    stage('account reload from a relay uses the official route');
    await api.switchProvider('b', id);
    writeAuth(f.home, 'a');
    await api.probe({ type: 'monitor-chat', marker: 'OFFICIAL_ACCOUNT_PICKER_B' });
    const routed = await api.switchAccount('reload', id);
    assert.equal(routed.provider, 'openai');
    assert.equal(api.inspect().provider, 'openai');
    const routedView = await api.probe();
    assert.equal(routedView.continuity.historyDisappeared, false);
    assert.equal(routedView.continuity.editorDetached, false);
    await api.probe({ type: 'send', text: 'ACCOUNT_FROM_RELAY_A' });
    await until(() => f.a.requests.some(x => lastUser(x.body).includes('ACCOUNT_FROM_RELAY_A')));
    await until(() => !api.inspect().active.length);
    assert.equal(f.a.requests.find(x => lastUser(x.body).includes('ACCOUNT_FROM_RELAY_A')).auth, 'Bearer ' + auth('a').tokens.access_token);
    assert.ok(!f.b.requests.some(x => lastUser(x.body).includes('ACCOUNT_FROM_RELAY_A')));
    await assertHotIdentity();
    stage('account reload preserves official-compatible routes');
    await api.switchProvider('openai-compat', id);
    writeAuth(f.home, 'b');
    const compatible = await api.switchAccount('reload', id);
    assert.equal(compatible.provider, 'openai-compat');
    assert.equal(api.inspect().provider, 'openai-compat');
    await api.probe({ type: 'send', text: 'ACCOUNT_COMPAT_B' });
    await until(() => f.a.requests.some(x => lastUser(x.body).includes('ACCOUNT_COMPAT_B')));
    await until(() => !api.inspect().active.length);
    assert.equal(f.a.requests.find(x => lastUser(x.body).includes('ACCOUNT_COMPAT_B')).auth, 'Bearer ' + auth('b').tokens.access_token);
    await assertHotIdentity();
    report.checks.push('account reload activates official credentials from a relay, retaining an existing openai-compat provider');
    const current = await api.request('thread/read', { threadId: id, includeTurns: true });
    assert.equal(current.thread.id, id);
    assert.match(JSON.stringify(current.thread), /CONTROL_SEED/);
    assert.match(JSON.stringify(current.thread), /OFFICIAL_B/);
    assert.equal(current.thread.modelProvider, 'openai-compat');
    assert.ok(!f.a.requests.concat(f.b.requests).some(x => /^\/(provider|model_provider|account)/.test(lastUser(x.body))));
    assert.equal(fs.readFileSync(path.join(f.home, 'config.toml'), 'utf8'), f.config);
    report.checks.push('/account invokes the Accounts Manager command and applies its selected credentials after the active turn');
    report.checks.push('same conversation ID/history/provider and unchanged global configuration');
    report.completed = true;
    if (hot) Object.assign(report, { backendProcessUnchanged: true, hostBridgeUnchanged: true, webviewDocumentUnchanged: true, nativeBackendPid: originalNativePid });
    stage('passed');
  } catch (error) {
    if (api) {
      let view;
      fs.writeFileSync(path.join(root, 'failure-state.json'), JSON.stringify({ runtime: api.inspect(), error: String(error) }, null, 2));
      if (api.inspect().views.some(x => x.ready)) {
        try { view = await api.probe(); } catch { /* Preserve the original error. */ }
      }
      fs.writeFileSync(path.join(root, 'failure-state.json'), JSON.stringify({ view, runtime: api.inspect(), error: String(error), requests: f.a.requests.concat(f.b.requests).map(x => ({ model: x.body.model, prompt: lastUser(x.body) })) }, null, 2));
    }
    throw error;
  } finally {
    if (api) await api.close();
    await f.close();
    fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2));
  }
};
