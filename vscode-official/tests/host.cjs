'use strict';
const vscode = require('vscode');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { fixture, lastUser } = require('../../vscode-extension/tests/fixture');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(action, seconds = 120) {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) { if (await action()) return; await delay(150); }
  throw new Error('Official UI condition timed out');
}
async function seed(runtime, f, project) {
  const program = `import sys,json,os\nsys.path.insert(0,sys.argv[1])\nfrom validate_live import RpcClient\nfrom pathlib import Path\nc=RpcClient(Path(sys.argv[2]),Path(sys.argv[3]),os.environ.copy())\ntry:\n c.initialize()\n t=c.request('thread/start',{'modelProvider':'a','cwd':sys.argv[4]})['thread']['id']\n c.turn(t,'SEED_OFFICIAL_UI_CONTEXT')\n print(json.dumps({'threadId':t}))\nfinally:\n c.close()\n`;
  const child = spawn(runtime.python, ['-u', '-c', program, path.join(project, 'scripts'), runtime.backend, f.home, f.workspace], { env: { ...process.env, CODEX_HOME: f.home }, windowsHide: true });
  let output = '', error = '';
  child.stdout.on('data', data => { output += data; }); child.stderr.on('data', data => { error += data; });
  assert.equal((await once(child, 'exit'))[0], 0, error);
  return JSON.parse(output.trim()).threadId;
}

async function workspaceChatsMessages(id) {
  const extension = vscode.extensions.getExtension('agentself.codex-workspace-chats');
  assert.ok(extension);
  await extension.activate();
  const controllerPath = path.join(extension.extensionPath, 'dist/webviewController.js').toLowerCase();
  const loaded = Object.values(require.cache).find(module => module.filename.toLowerCase() === controllerPath);
  assert.ok(loaded, 'Workspace Chats loaded its webview controller');
  const controller = loaded.exports;
  const wire = controller.wireWebview;
  let onMessage;
  const testView = { cspSource: 'self', postMessage: async () => true,
    onDidReceiveMessage: listener => { onMessage = listener; return new vscode.Disposable(() => {}); } };
  let provider;
  let actions;
  controller.wireWebview = (webview, tree, metadata, handlers) => {
    provider = tree;
    actions = handlers;
    return wire(testView, tree, metadata, handlers);
  };
  try {
    await vscode.commands.executeCommand('codexWorkspaceChats.openInEditor');
  } finally {
    controller.wireWebview = wire;
  }
  assert.equal(typeof onMessage, 'function');
  assert.equal(actions.codexOpenOptions().codexyAvailable, true);
  await vscode.commands.executeCommand('codexWorkspaceChats.refresh');
  assert.equal(provider.findThread(id)?.id, id, 'Workspace Chats lists the pre-existing Codex session');
  return onMessage;
}

exports.run = async () => {
  const ultraTest = process.env.CODEXY_ULTRA_TEST === '1';
  const root = process.env.CODEXY_E2E_ROOT;
  const project = path.resolve(__dirname, '../..');
  const f = await fixture(path.join(root, 'scenario'));
  // This mock-model test registers no executable tools. Avoid native Windows sandbox
  // onboarding in the isolated home; production user permissions are never overridden.
  f.config = f.config.replace("sandbox_mode='read-only'", "sandbox_mode='danger-full-access'").replace("approval_policy='on-request'", "approval_policy='never'");
  if (process.env.CODEXY_TEST_MODEL) f.config = f.config.replace("model='gpt-5.4'", `model='${process.env.CODEXY_TEST_MODEL}'`);
  fs.writeFileSync(path.join(f.home, 'config.toml'), f.config);
  const report = { completed: false, checks: [] };
  const stage = label => fs.writeFileSync(path.join(root, 'progress.json'), JSON.stringify({ stage: label, time: new Date().toISOString() }));
  let api;
  try {
    const extension = vscode.extensions.getExtension(process.env.CODEXY_EXTENSION_ID || 'codexy-local.codexy');
    assert.ok(extension);
    const manifest = extension.packageJSON.contributes;
    assert.ok(manifest.commands.some(item => item.command === 'codexy.switchProvider' && !item.icon));
    assert.ok(!manifest.menus['view/title']?.some(item => item.command === 'codexy.switchProvider'));
    const defaults = JSON.parse(fs.readFileSync(path.join(extension.extensionPath, 'out/codexy-runtime.json'), 'utf8'));
    const settings = vscode.workspace.getConfiguration('codexy');
    const runtime = { ...defaults, backend: settings.get('backendPath') || defaults.backend,
      python: settings.get('pythonPath') || defaults.python };
    stage('seed');
    const id = await seed(runtime, f, project);
    report.threadId = id;
    stage('activate');
    api = await extension.activate();
    if (process.env.CODEXY_COEXIST_TEST === '1') {
      const official = vscode.extensions.getExtension('openai.chatgpt');
      assert.ok(official);
      await official.activate();
      const commands = await vscode.commands.getCommands(true);
      assert.ok(commands.includes('chatgpt.openSidebar') && commands.includes('codexy.openSidebar'));
      report.checks.push('official and Codexy extensions activate together with distinct command registrations');
    }
    let chatsMessage;
    async function invokeChats(message) {
      const open = api.openSession;
      let opened;
      let openError;
      api.openSession = async (...args) => {
        try { return opened = await open(...args); }
        catch (error) { openError = error; throw error; }
      };
      try { await chatsMessage(message); }
      finally { api.openSession = open; }
      if (openError) throw openError;
      assert.equal(opened?.threadId, id);
      return opened;
    }
    if (process.env.CODEXY_WORKSPACE_CHATS_TEST === '1') {
      stage('load Workspace Chats');
      chatsMessage = await workspaceChatsMessages(id);
    } else {
      await vscode.commands.executeCommand('codexy.open');
    }
    stage('ready');
    await api.ready();
    stage('navigate existing CLI history');
    if (chatsMessage) {
      await invokeChats({ type: 'open', id, target: 'codexy' });
    }
    else await api.navigate(id);
    await until(async () => {
      const view = await api.probe();
      fs.writeFileSync(path.join(root, 'current-ui.json'), JSON.stringify(view, null, 2));
      return view.text.includes('MOCK_A') && view.editables.some(x => x.visible && x.editable !== 'false');
    });
    report.checks.push('official React UI loaded and rendered existing CLI history');
    if (process.env.CODEXY_REASONING_TEST === '1') {
      stage('inspect reasoning menu');
      const models = await api.request('model/list', { includeHidden: true });
      const model = models.data.find(x => x.model === process.env.CODEXY_TEST_MODEL);
      assert.ok(model.supportedReasoningEfforts.some(x => x.reasoningEffort === 'max'));
      assert.ok(model.supportedReasoningEfforts.some(x => x.reasoningEffort === 'persistent'));
      if (ultraTest) assert.ok(model.supportedReasoningEfforts.some(x => x.reasoningEffort === 'ultra'));
      await until(async () => (await api.probe()).buttons.some(x => x.text.includes('6.3 Astra')));
      await api.probe({ type: 'click', pattern: '6\\.3 Astra' });
      await api.probe({ type: 'click', selector: '[role="menuitemradio"]', pattern: '^6\\.3 Astra$' });
      const menu = await api.probe({ type: 'click', pattern: '6\\.3 Astra' });
      fs.writeFileSync(path.join(root, 'reasoning-menu.json'), JSON.stringify(menu, null, 2));
      const persistent = await api.probe({ type: 'click', selector: '[aria-label="Persistent"]', pattern: '^Persistent$' });
      fs.writeFileSync(path.join(root, 'reasoning-persistent.json'), JSON.stringify(persistent, null, 2));
      assert.match(persistent.text, /Persistent/i, 'backend-supported Persistent is selectable');
      await api.probe({ type: 'key', selector: '[data-reasoning-slider]', key: 'Escape' });
      await api.probe({ type: 'send', text: 'OFFICIAL_UI_PERSISTENT' });
      await until(() => f.a.requests.some(x => lastUser(x.body).includes('OFFICIAL_UI_PERSISTENT')));
      const request = f.a.requests.find(x => lastUser(x.body).includes('OFFICIAL_UI_PERSISTENT'));
      assert.equal(request.body.model, process.env.CODEXY_TEST_MODEL);
      assert.equal(request.body.reasoning.effort, 'disabled', 'Persistent uses the official backend request mapping');
      const trace = api.inspect().trace.filter(x => x.method === 'turn/start').at(-1);
      assert.equal(trace.effort ?? trace.collaborationEffort, 'persistent');
      report.checks.push('original infinity control selects Persistent; turn/start and backend request mapping verified');
      await until(() => api.inspect().active.length === 0);
      await api.probe({ type: 'click', pattern: '6\\.3 Astra' });
      let max = await api.probe({ type: 'click', selector: '[aria-label="Persistent"]', pattern: '^Persistent$' });
      for (let step = 0; step < 8 && !max.text.includes('\nMax'); step++) max = await api.probe({ type: 'key', key: 'ArrowRight' });
      fs.writeFileSync(path.join(root, 'reasoning-max.json'), JSON.stringify(max, null, 2));
      assert.match(max.text, /Max/i, 'backend-supported Max is selectable');
      await api.probe({ type: 'key', key: 'Escape' });
      report.checks.push('backend-supported Max and Persistent visible in original reasoning menu');
    }
    if (chatsMessage) report.checks.push('Workspace Chats lists and opens the same CLI session in Codexy');
    stage('send from original composer');
    await api.probe({ type: 'send', text: 'OFFICIAL_UI_HOP_A' });
    await until(async () => {
      fs.writeFileSync(path.join(root, 'current-ui.json'), JSON.stringify({ ...(await api.probe()), runtime: api.inspect() }, null, 2));
      return f.a.requests.some(x => lastUser(x.body).includes('OFFICIAL_UI_HOP_A'));
    });
    await until(() => api.inspect().active.length === 0);
    if (process.env.CODEXY_REASONING_TEST === '1') {
      const request = f.a.requests.find(x => lastUser(x.body).includes('OFFICIAL_UI_HOP_A'));
      assert.equal(request.body.reasoning.effort, 'max');
      report.checks.push('original slider selects Max and sends reasoning.effort=max to provider A');
    }
    report.checks.push('original composer sends a real backend turn');
    stage('switch B');
    if (chatsMessage) {
      assert.equal((await invokeChats({ type: 'openWithProvider', id, target: 'codexy', providerKey: 'b' })).provider, 'b');
      assert.equal(api.inspect().provider, 'b');
    } else {
      assert.equal((await api.switchProvider('b')).threadId, id);
    }
    stage('B re-render');
    await until(async () => (await api.probe()).text.includes('OFFICIAL_UI_HOP_A'));
    await api.probe({ type: 'send', text: 'OFFICIAL_UI_HOP_B' });
    await until(() => f.b.requests.some(x => lastUser(x.body).includes('OFFICIAL_UI_HOP_B')));
    await until(() => api.inspect().active.length === 0);
    if (process.env.CODEXY_REASONING_TEST === '1') {
      await until(async () => (await api.probe()).buttons.some(x => x.text.includes('6.3 Astra')));
      await api.probe({ type: 'click', pattern: '6\\.3 Astra' });
      await api.probe({ type: 'click', selector: '[role="menuitemradio"]', pattern: '^6\\.3 Astra$' });
      let selection = await api.probe({ type: 'click', pattern: '6\\.3 Astra' });
      if (ultraTest) {
        for (let step = 0; step < 8 && !selection.text.includes('\nUltra'); step++) selection = await api.probe({ type: 'key', key: 'ArrowRight' });
        assert.match(selection.text, /Ultra/, 'Ultra is selectable in the original slider');
        fs.writeFileSync(path.join(root, 'reasoning-ultra.json'), JSON.stringify(selection, null, 2));
      } else {
        await api.probe({ type: 'click', selector: '[aria-label="Persistent"]', pattern: '^Persistent$' });
      }
      await api.probe({ type: 'key', selector: '[data-reasoning-slider]', key: 'Escape' });
      const marker = ultraTest ? 'OFFICIAL_UI_ULTRA_B' : 'OFFICIAL_UI_PERSISTENT_B';
      await api.probe({ type: 'send', text: marker });
      await until(() => f.b.requests.some(x => lastUser(x.body).includes(marker)));
      if (ultraTest) {
        const request = f.b.requests.find(x => lastUser(x.body).includes(marker));
        assert.equal(request.body.reasoning.effort, 'xhigh', 'Ultra uses GPT-6.3 Astra native request effort');
        const trace = api.inspect().trace.filter(x => x.method === 'turn/start').at(-1);
        assert.equal(trace.effort ?? trace.collaborationEffort, 'ultra');
      }
      await until(() => api.inspect().active.length === 0);
    }
    stage('switch A');
    assert.deepEqual(await vscode.commands.executeCommand('codexy.switchProvider', 'a'), { threadId: id, provider: 'a' });
    await until(async () => (await api.probe()).text.includes('OFFICIAL_UI_HOP_B'));
    if (process.env.CODEXY_REASONING_TEST === '1') {
      const label = ultraTest ? 'Ultra' : 'Persistent';
      const marker = ultraTest ? 'OFFICIAL_UI_ULTRA_RETURN_A' : 'OFFICIAL_UI_PERSISTENT_RETURN_A';
      await until(async () => (await api.probe()).buttons.some(x => x.text.includes(label)));
      await api.probe({ type: 'send', text: marker });
      await until(() => f.a.requests.some(x => lastUser(x.body).includes(marker)));
      const request = f.a.requests.find(x => lastUser(x.body).includes(marker));
      assert.equal(request.body.model, process.env.CODEXY_TEST_MODEL);
      assert.equal(request.body.reasoning.effort, ultraTest ? 'xhigh' : 'disabled');
      const trace = api.inspect().trace.filter(x => x.method === 'turn/start').at(-1);
      assert.equal(trace.effort ?? trace.collaborationEffort, ultraTest ? 'ultra' : 'persistent');
      await until(() => api.inspect().active.length === 0);
      report.checks.push(`${label} selection survives provider B -> A and sends its correct backend request`);
    }
    report.checks.push('original UI A -> B -> A, same conversation ID and full history after cold reconnect');
    if (process.env.CODEXY_TEST_MODEL) {
      for (const [endpoint, marker] of [[f.a, 'OFFICIAL_UI_HOP_A'], [f.b, 'OFFICIAL_UI_HOP_B']]) {
        const request = endpoint.requests.find(x => lastUser(x.body).includes(marker));
        assert.equal(request.body.model, process.env.CODEXY_TEST_MODEL);
        if (process.env.CODEXY_REASONING_TEST === '1') assert.equal(request.body.reasoning.effort, 'max', 'provider switch preserves Max');
      }
      report.checks.push(`composer and provider switch preserve ${process.env.CODEXY_TEST_MODEL}`);
    }
    for (const endpoint of [f.a, f.b]) assert.ok(endpoint.requests.every(x => x.auth === `Bearer fake-${endpoint.name}-only`));
    assert.equal(fs.readFileSync(path.join(f.home, 'config.toml'), 'utf8'), f.config);
    report.checks.push('isolated auth routes and no global config writes');
    report.completed = true;
    stage('passed');
  } finally {
    try {
      if (api) await api.close();
    } finally {
      await f.close();
      fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2));
    }
  }
};
