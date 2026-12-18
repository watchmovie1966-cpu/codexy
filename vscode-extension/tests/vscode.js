'use strict';
const vscode = require('vscode');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { fixture, lastUser } = require('./fixture');

const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(predicate, seconds = 30) {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) { if (await predicate()) return; await delay(100); }
  throw new Error('VS Code test condition timed out');
}

async function seedCli(runtime, f, project) {
  const program = `import sys,json,os\nsys.path.insert(0,sys.argv[1])\nfrom validate_live import RpcClient\nfrom pathlib import Path\nc=RpcClient(Path(sys.argv[2]),Path(sys.argv[3]),os.environ.copy())\ntry:\n c.initialize()\n t=c.request('thread/start',{'modelProvider':'a','cwd':sys.argv[4]})['thread']['id']\n c.turn(t,'SEED_CLI_CONTEXT')\n print(json.dumps({'threadId':t}))\nfinally:\n c.close()\n`;
  const child = spawn(runtime.python, ['-u', '-c', program, path.join(project, 'scripts'), runtime.backend, f.home, f.workspace],
    { env: { ...process.env, CODEX_HOME: f.home, NO_PROXY: 'localhost,127.0.0.1,::1' }, windowsHide: true });
  let output = '', error = '';
  child.stdout.on('data', chunk => { output += chunk; }); child.stderr.on('data', chunk => { error += chunk; });
  const [status] = await once(child, 'exit');
  assert.equal(status, 0, error);
  return JSON.parse(output.trim()).threadId;
}

exports.run = async () => {
  const root = process.env.CODEXY_E2E_ROOT;
  const project = path.resolve(__dirname, '../..');
  const f = await fixture(path.join(root, 'scenario'));
  process.env.CODEX_HOME = f.home;
  process.env.NO_PROXY = 'localhost,127.0.0.1,::1';
  const extension = vscode.extensions.getExtension('codexy-local.codexy');
  assert.ok(extension, 'Independent extension was discovered');
  const runtime = JSON.parse(fs.readFileSync(path.join(extension.extensionPath, 'runtime-link.json'), 'utf8'));
  const report = { completed: false, extensionId: extension.id, checks: [] };
  const stage = label => fs.writeFileSync(path.join(root, 'progress.json'), JSON.stringify({ stage: label, time: new Date().toISOString() }));
  let session;
  try {
    stage('seed CLI');
    const id = await seedCli(runtime, f, project);
    report.threadId = id;
    stage('activate extension');
    const api = await extension.activate();
    stage('open sidebar');
    await vscode.commands.executeCommand('codexy.open');
    stage('wait for webview JavaScript');
    await Promise.race([api.waitForView(), delay(90000).then(() => { throw new Error('Webview did not load'); })]);
    stage('wait for backend connection');
    session = await api.ready();
    stage('probe connected renderer');
    await until(async () => (await api.inspectView()).connected);
    assert.ok(session.threads.some(x => x.id === id), 'CLI conversation visible in the IDE list');
    stage('resume CLI thread');
    await vscode.commands.executeCommand('codexy.resume', id);
    await until(async () => (await api.inspectView()).text.includes('SEED_CLI_CONTEXT'));
    report.checks.push('real VS Code activation, webview JavaScript loaded, CLI history visible and rendered');
    stage('switch to B');
    await api.inspectView({ type: 'provider', provider: 'b' });
    await until(() => session.provider === 'b' && !session.locked);
    assert.equal(session.thread.id, id);
    const completed = once(session, 'turnCompleted');
    await until(async () => (await api.inspectView()).provider === 'b');
    stage('send via composer B');
    await api.inspectView({ type: 'send', text: 'VSCODE_UI_HOP_B' });
    const [turn] = await completed;
    assert.equal(turn.status, 'completed');
    await until(async () => (await api.inspectView()).text.includes('MOCK_B'));
    const rendered = await api.inspectView();
    assert.equal(rendered.imageCount, 0);
    assert.match(rendered.text, /<img src=x/);
    report.checks.push('provider dropdown reconnects same ID, composer sends a turn, response rendered without HTML execution');
    stage('switch back to A');
    await api.inspectView({ type: 'provider', provider: 'a' });
    await until(() => session.provider === 'a' && !session.locked);
    const returned = once(session, 'turnCompleted');
    await api.inspectView({ type: 'send', text: 'VSCODE_UI_HOP_A' });
    assert.equal((await returned)[0].status, 'completed');
    assert.equal(session.thread.id, id);
    await until(async () => (await api.inspectView()).text.includes('VSCODE_UI_HOP_B'));
    const request = f.a.requests.find(x => lastUser(x.body) === 'VSCODE_UI_HOP_A');
    assert.match(JSON.stringify(request.body.input), /SEED_CLI_CONTEXT/);
    assert.match(JSON.stringify(request.body.input), /VSCODE_UI_HOP_B/);
    report.checks.push('actual sidebar A -> B -> A preserves CLI thread ID and all intermediate context');
    const document = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(f.workspace, 'README.md')));
    const editor = await vscode.window.showTextDocument(document);
    editor.selection = new vscode.Selection(0, 0, 0, 12);
    await vscode.commands.executeCommand('codexy.addSelection');
    await until(async () => (await api.inspectView()).prompt.includes('README.md:1'));
    report.checks.push('real editor selection is appended to the composer');
    for (const e of [f.a, f.b]) assert.ok(e.requests.every(x => x.auth === `Bearer fake-${e.name}-only`));
    assert.equal(fs.readFileSync(path.join(f.home, 'config.toml'), 'utf8'), f.config);
    report.completed = true;
    stage('passed');
  } finally {
    if (session) await session.close();
    await f.close();
    fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2));
  }
};
