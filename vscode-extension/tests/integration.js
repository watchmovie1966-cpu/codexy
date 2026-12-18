'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { once } = require('node:events');
const { Session } = require('../src/session');
const { fixture, turn, lastUser } = require('./fixture');

async function main() {
  const extension = path.resolve(__dirname, '..');
  const project = path.dirname(extension);
  const root = path.join(project, '.validation', 'vscode-node-' + new Date().toISOString().replace(/[:.]/g, '-'));
  const f = await fixture(root, true);
  const runtime = JSON.parse(fs.readFileSync(path.join(extension, 'runtime-link.json'), 'utf8'));
  const approved = [];
  const options = { ...runtime, cwd: f.workspace, home: f.home, hasWorkspace: true, testMode: true,
    env: { NO_PROXY: '127.0.0.1,localhost,::1', CODEX_APP_SERVER_MANAGED_CONFIG_PATH: path.join(f.home, 'managed_config.toml') }, handleRequest: async request => {
      assert.equal(request.method, 'item/commandExecution/requestApproval');
      assert.match(request.params.command, /CODEXY_TOOL_OK/);
      approved.push(request.method);
      return { decision: 'accept' };
    } };
  let session = new Session(options);
  const report = { completed: false, checks: [] };
  try {
    await session.initialize();
    assert.ok(session.providers.some(x => x.id === 'a') && session.providers.some(x => x.id === 'b'));
    await turn(session, 'SEED_EXTENSION_CONTEXT');
    const id = session.thread.id;
    report.threadId = id;
    await session.switchProvider('b');
    assert.equal(session.thread.id, id);
    assert.equal(session.provider, 'b');
    assert.ok([...session.items.values()].some(x => x.text?.includes('SEED_EXTENSION_CONTEXT')));
    report.checks.push('same ID and history after A -> B');
    await session.close();
    session = new Session({ ...options, provider: 'a' });
    await session.initialize(id);
    assert.equal(session.provider, 'b');
    report.checks.push('switch persists without sending a new turn; omitted provider restores B');
    let streamed = false;
    session.on('state', state => { if (state.busy && state.items.some(x => x.role === 'assistant' && x.text === 'MOCK')) streamed = true; });
    await turn(session, 'HOP_EXTENSION_B');
    assert.ok(streamed, 'actual delta events reached the controller');
    const busyComplete = once(session, 'turnCompleted');
    await session.send('TEST_BUSY');
    await assert.rejects(session.switchProvider('a'), /停止|回答/);
    await session.stop();
    const [interrupted] = await busyComplete;
    assert.equal(interrupted.status, 'interrupted');
    report.checks.push('streamed replies; busy switch refused; interruption completed');
    await session.switchProvider('a');
    await turn(session, 'HOP_EXTENSION_A');
    assert.equal(session.thread.id, id);
    assert.ok([...session.items.values()].some(x => x.text?.includes('HOP_EXTENSION_B')));
    await session.refreshThreads();
    assert.ok(session.threads.some(x => x.id === id));
    for (const endpoint of [f.a, f.b]) assert.ok(endpoint.requests.every(x => x.auth === `Bearer fake-${endpoint.name}-only`));
    const returned = f.a.requests.find(x => lastUser(x.body) === 'HOP_EXTENSION_A');
    assert.match(JSON.stringify(returned.body.input), /HOP_EXTENSION_B/);
    report.checks.push('A -> B -> A, distinct auth, shared history and history listing');
    await turn(session, 'TEST_TOOL');
    assert.equal(approved.length, 1);
    const toolResult = f.a.requests.find(x => (x.body.input || []).some(y => y.type === 'function_call_output' && JSON.stringify(y.output).includes('CODEXY_TOOL_OK')));
    assert.ok(toolResult, 'real command output was returned to the model');
    report.checks.push('real harmless PowerShell command, one explicit approval, result returned');
    await session.disconnect();
    await turn(session, 'RECONNECT_SAME_ID');
    assert.equal(session.thread.id, id);
    report.checks.push('transport reconnect resumes the same thread before sending');
    const requirements = path.join(f.home, 'requirements.toml');
    fs.writeFileSync(requirements, "model_provider='a'\n");
    await assert.rejects(session.switchProvider('b'), error => error.code === -32600);
    assert.equal(session.thread.id, id);
    await turn(session, 'RECOVER_AFTER_REJECTED_SWITCH');
    assert.equal(session.thread.id, id);
    assert.equal(session.provider, 'a');
    fs.unlinkSync(requirements);
    report.checks.push('managed provider rejection preserves original ID; next send recovers original provider');
    assert.equal(fs.readFileSync(path.join(f.home, 'config.toml'), 'utf8'), f.config);
    assert.ok(!fs.existsSync(path.join(f.home, 'auth.json')));
    assert.ok(!JSON.stringify(session.snapshot()).includes('fake-a-only'));
    assert.ok(!JSON.stringify(session.snapshot()).includes('fake-b-only'));
    report.checks.push('global defaults untouched; no auth file copied');
    report.completed = true;
    console.log(JSON.stringify(report, null, 2));
  } finally {
    await session.close(); await f.close();
    report.requests = [...f.a.requests, ...f.b.requests].map(x => ({ lastUser: lastUser(x.body).slice(-120) }));
    report.toolOutputs = f.a.requests.flatMap(x => (x.body.input || []).filter(y => y.type === 'function_call_output').map(y => y.output));
    fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2));
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
