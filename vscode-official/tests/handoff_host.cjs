'use strict';
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { fixture, lastUser } = require('../../vscode-extension/tests/fixture');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(predicate, seconds = 150) {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) { if (await predicate()) return; await delay(100); }
  throw new Error('CLI to VS Code handoff timed out');
}

exports.run = async () => {
  const root = process.env.CODEXY_E2E_ROOT, project = path.resolve(__dirname, '../..');
  const f = await fixture(path.join(root, 'scenario'));
  const cwd = path.join(root, 'CLI project with spaces');
  fs.mkdirSync(cwd, { recursive: true });
  f.config = f.config.replace("model='gpt-5.4'", "model='gpt-6.3-astra'")
    .replace("approval_policy='on-request'", "approval_policy='never'")
    .replace("sandbox_mode='read-only'", "sandbox_mode='danger-full-access'")
    .replace('[features]\n', '[features]\nenable_request_compression=false\n');
  f.config += `\n[tui]\nscreen_reader_detection_done=true\n[projects.${JSON.stringify(cwd)}]\ntrust_level='trusted'\n`;
  fs.writeFileSync(path.join(f.home, 'config.toml'), f.config);
  const configBefore = fs.readFileSync(path.join(f.home, 'config.toml'));
  let release;
  const hold = new Promise(resolve => { release = resolve; });
  f.a.setEvents(async ({ prompt }) => {
    if (prompt.trim() !== 'HOLD_HANDOFF') return null;
    fs.writeFileSync(path.join(root, 'model-held.json'), '{}');
    await hold;
    return null;
  });
  const report = { completed: false, checks: [], syntheticEndpointsOnly: true };
  let api, driver;
  const stage = name => {
    console.log('Handoff validation: ' + name);
    fs.writeFileSync(path.join(root, 'progress.json'), JSON.stringify({ stage: name, time: new Date().toISOString() }));
  };
  try {
    stage('activate receiver in the real Codexy extension');
    const extension = vscode.extensions.getExtension(process.env.CODEXY_EXTENSION_ID);
    assert.equal(extension.packageJSON.codexyHandoffProtocol, 1);
    api = await extension.activate();
    await vscode.commands.executeCommand('codexy.open');
    await api.ready();
    await until(async () => (await api.probe()).editables.some(item => item.visible));
    const beforeDocument = (await api.probe()).documentIdentity;
    const backendPid = api.inspect().backendPid;
    stage('create and continue a real CLI conversation');
    driver = spawn(process.env.CODEXY_PROCESS_PROBE_PYTHON, ['-u', path.join(project, 'npm-cli/tests/drive_vscode_handoff.py'),
      root, f.home, cwd, process.env.CODEXY_TEST_RUNTIME || path.join(project, 'runtime-0.177.4-vscode-handoff')], { env: { ...process.env, CODEX_HOME: f.home }, windowsHide: true });
    let output = '', error = '', driverStatus;
    const driverExit = once(driver, 'exit').then(([code]) => { driverStatus = code; return code; });
    driver.stdout.on('data', data => { output += data; });
    driver.stderr.on('data', data => { error += data; });
    await until(() => {
      if (driverStatus !== undefined) throw new Error('CLI stopped before handoff: ' + error);
      return fs.existsSync(path.join(root, 'handoff-queued.json'));
    });
    const id = JSON.parse(fs.readFileSync(path.join(root, 'cli-thread.json'), 'utf8')).threadId;
    report.threadId = id;
    assert.ok(!api.inspect().views.some(view => view.threadId === id), 'VS Code does not take the thread while the CLI reply is running');
    report.checks.push('/vscode queues during an active CLI answer and stays local, without sending the command to the model');
    stage('release the reply and receive the same thread');
    release();
    await until(() => driverStatus !== undefined);
    assert.equal(await driverExit, 0, error + output);
    const cliReport = JSON.parse(fs.readFileSync(path.join(root, 'cli-handoff-report.json'), 'utf8'));
    assert.ok(cliReport.completed && cliReport.sourceProcessesStopped);
    await until(async () => (await api.probe()).text.includes('CLI_HANDOFF_HISTORY') && api.inspect().views.some(view => view.threadId === id));
    assert.equal((await api.probe()).documentIdentity, beforeDocument);
    assert.equal(api.inspect().backendPid, backendPid);
    assert.equal(vscode.workspace.workspaceFolders[0].uri.fsPath.toLowerCase(), f.workspace.toLowerCase());
    report.checks.push('CLI releases its private backend before the extension renders the original ID and history, keeping its Webview and backend');
    stage('send a follow-up in the VS Code composer');
    await api.probe({ type: 'send', text: 'VSCODE_HANDOFF_CONTINUE' });
    await until(() => f.a.requests.some(item => lastUser(item.body).includes('VSCODE_HANDOFF_CONTINUE')) && !api.inspect().active.length);
    const thread = (await api.request('thread/read', { threadId: id, includeTurns: true })).thread;
    assert.equal(thread.id, id);
    assert.equal(thread.cwd.toLowerCase(), cwd.toLowerCase());
    assert.equal(thread.modelProvider, 'a');
    assert.ok(JSON.stringify(thread).includes('CLI_HANDOFF_HISTORY') && JSON.stringify(thread).includes('VSCODE_HANDOFF_CONTINUE'));
    assert.ok(!f.a.requests.some(item => lastUser(item.body).trim() === '/vscode'));
    assert.ok(fs.readFileSync(path.join(f.home, 'config.toml')).equals(configBefore));
    report.checks.push('the VS Code follow-up extends the same saved history/provider/cwd, leaving Explorer and configuration unchanged');
    report.completed = true;
    stage('passed');
  } catch (error) {
    let view;
    if (api) { try { view = await api.probe(); } catch {} }
    fs.writeFileSync(path.join(root, 'failure-state.json'), JSON.stringify({ error: String(error), view, runtime: api?.inspect() }, null, 2));
    throw error;
  } finally {
    release();
    if (driver && driver.exitCode === null) driver.kill();
    if (api) await api.close();
    await f.close();
    fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2));
  }
};
