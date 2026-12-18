'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { randomUUID } = require('node:crypto');
const { startReceiver, prepareHandoff, openHandoff } = require('../lib/vscode-handoff.cjs');
const { startControl } = require('../lib/control.cjs');

test('handoff prepares without opening; waits for the display acknowledgment and deduplicates retries', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'codexy-vscode-test-'));
  const env = { CODEX_HOME: root };
  let release, notifyOpen, opens = 0;
  const displayed = new Promise(resolve => { release = resolve; });
  const started = new Promise(resolve => { notifyOpen = resolve; });
  const receiver = await startReceiver({ env, info: () => ({ focused: true, workspaces: [root] }), open: async () => { opens++; notifyOpen(); await displayed; } });
  t.after(() => { receiver.dispose(); assert.ok(path.basename(root).startsWith('codexy-vscode-test-')); fs.rmSync(root, { recursive: true, force: true }); });
  const id = randomUUID();
  const prepared = await prepareHandoff(id, root, env);
  assert.equal(opens, 0);
  let acknowledged = false;
  const first = openHandoff(prepared).then(result => { acknowledged = true; return result; });
  const second = openHandoff(prepared);
  await started;
  assert.equal(acknowledged, false);
  assert.equal(opens, 1);
  release();
  assert.deepEqual(await first, { opened: true, threadId: id });
  assert.deepEqual(await second, { opened: true, threadId: id });
  assert.equal(opens, 1);
});

test('receivers authenticate callers, reject malformed IDs and isolate different CODEX_HOME profiles', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'codexy-vscode-test-'));
  const env = { CODEX_HOME: root };
  let opens = 0;
  const receiver = await startReceiver({ env, info: () => ({ focused: true }), open: async () => { opens++; } });
  t.after(() => { receiver.dispose(); assert.ok(path.basename(root).startsWith('codexy-vscode-test-')); fs.rmSync(root, { recursive: true, force: true }); });
  const prepared = await prepareHandoff(randomUUID(), root, env);
  await assert.rejects(openHandoff({ ...prepared, receiver: { ...prepared.receiver, token: 'invalid' } }), /Unauthorized/);
  await assert.rejects(openHandoff({ ...prepared, body: { ...prepared.body, threadId: 'invalid' } }), /Invalid conversation/);
  await assert.rejects(prepareHandoff(randomUUID(), root, { CODEX_HOME: path.join(root, 'different') }, { timeoutMs: 0, launchVscode: async () => {} }), /same CODEX_HOME/);
  assert.equal(opens, 0);
});

test('a failed preparation retains the source controller and does not reload credentials or its backend', async t => {
  let reloads = 0, attempts = 0;
  const control = await startControl(async () => { reloads++; }, process.env, { prepareVscode: async () => { attempts++; throw new Error('Receiver unavailable'); } });
  t.after(() => { control.server.closeAllConnections(); control.server.close(); });
  const response = await new Promise((resolve, reject) => {
    const request = http.request({ host: '127.0.0.1', port: control.server.address().port, path: '/switch', method: 'POST', headers: { Authorization: 'Bearer ' + control.env.CODEXY_CONTROL_TOKEN } }, response => {
      let raw = ''; response.on('data', data => { raw += data; }); response.on('end', () => resolve({ status: response.statusCode, body: JSON.parse(raw) }));
    });
    request.on('error', reject); request.end(JSON.stringify({ kind: 'vscode', threadId: randomUUID() }));
  });
  assert.equal(response.status, 400);
  assert.equal(response.body.error, 'Receiver unavailable');
  assert.equal(attempts, 1);
  assert.equal(reloads, 0);
  assert.ok(control.server.listening);
});
