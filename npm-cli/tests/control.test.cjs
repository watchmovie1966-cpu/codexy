'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { startControl, writeAuth } = require('../lib/control.cjs');

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'codexy-control-test-'));
  const env = { CODEX_HOME: path.join(root, 'home'), CODEXY_ACCOUNTS_DIR: path.join(root, 'accounts') };
  fs.mkdirSync(env.CODEXY_ACCOUNTS_DIR);
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return { root, env };
}

async function request(control, command, token = control.env.CODEXY_CONTROL_TOKEN) {
  const response = await fetch('http://' + control.env.CODEXY_CONTROL_ADDR + '/switch', {
    method: 'POST', headers: { Authorization: 'Bearer ' + token }, body: JSON.stringify(command),
  });
  return { status: response.status, body: await response.json() };
}

function close(t, control) {
  t.after(() => { control.server.closeAllConnections(); control.server.close(); });
}

test('explicit reload applies current credentials; no file watcher triggers replacement', async t => {
  const { env } = fixture(t);
  let calls = 0;
  const control = await startControl(async options => { assert.equal(options.authFile, true); calls++; return 'ws://127.0.0.1:12345'; }, env);
  close(t, control);
  writeAuth({ tokens: { access_token: 'test-A' } }, env);
  await new Promise(resolve => setTimeout(resolve, 50));
  assert.equal(calls, 0);
  assert.equal((await request(control, { kind: 'reload' })).status, 200);
  writeAuth({ tokens: { access_token: 'test-B' } }, env);
  assert.equal(calls, 1);
  assert.equal((await request(control, { kind: 'reload' })).status, 200);
  assert.equal(calls, 2);
});

test('account selection uses the shared mirror and writes the selected auth before replacement', async t => {
  const { env } = fixture(t);
  const selected = { id: 'account-B', email: 'test@example.invalid', account_id: 'workspace-B',
    tokens: { id_token: 'test-id', access_token: 'test-access', refresh_token: 'test-refresh' } };
  fs.writeFileSync(path.join(env.CODEXY_ACCOUNTS_DIR, 'b.json'), JSON.stringify(selected));
  const control = await startControl(async options => {
    assert.equal(options.authFile, true);
    const auth = JSON.parse(fs.readFileSync(path.join(env.CODEX_HOME, 'auth.json')));
    assert.equal(auth.tokens.account_id, 'workspace-B');
    assert.equal(auth.tokens.access_token, 'test-access');
    return 'ws://127.0.0.1:12345';
  }, env);
  close(t, control);
  const result = await request(control, { kind: 'account', value: 'account-B' });
  assert.equal(result.status, 200);
  assert.deepEqual(result.body, { endpoint: 'ws://127.0.0.1:12345' });
  assert.equal(fs.readdirSync(env.CODEXY_ACCOUNTS_DIR).length, 1);
});

test('failed in-process reload preserves previous credentials and reports failure', async t => {
  const { env } = fixture(t);
  writeAuth({ tokens: { access_token: 'original' } }, env);
  fs.writeFileSync(path.join(env.CODEXY_ACCOUNTS_DIR, 'b.json'), JSON.stringify({ id: 'B', tokens: { id_token: 'test', access_token: 'new' } }));
  const control = await startControl(async () => { throw new Error('simulated backend failure'); }, env);
  close(t, control);
  assert.equal((await request(control, { kind: 'account', value: 'B' })).status, 400);
  assert.equal(JSON.parse(fs.readFileSync(path.join(env.CODEX_HOME, 'auth.json'))).tokens.access_token, 'original');
});

test('control endpoint authenticates callers, rejects unknown commands and serializes replacements', async t => {
  const { env } = fixture(t);
  let finish;
  let calls = 0;
  const control = await startControl(() => { calls++; return new Promise(resolve => { finish = resolve; }); }, env);
  close(t, control);
  assert.equal((await request(control, { kind: 'provider' }, 'wrong')).status, 401);
  assert.equal((await request(control, { kind: 'unknown' })).status, 400);
  const pending = request(control, { kind: 'provider', value: 'test-provider' });
  for (let i = 0; !finish && i < 100; i++) await new Promise(resolve => setTimeout(resolve, 5));
  assert.equal((await request(control, { kind: 'reload' })).status, 409);
  finish('ws://127.0.0.1:12345');
  assert.equal((await pending).status, 200);
  assert.equal(calls, 1);
});
