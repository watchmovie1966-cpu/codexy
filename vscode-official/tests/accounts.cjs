'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { selectAccount, sameAccount } = require('../src/accounts.cjs');

test('explicit selection applies an already-global account without a credential rewrite; cancellation stays a no-op', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'codexy-account-'));
  const manager = path.join(root, 'storage/wannanbigpig.codex-accounts-manager');
  const home = path.join(root, 'home');
  fs.mkdirSync(manager, { recursive: true }); fs.mkdirSync(home);
  const previousHome = process.env.CODEX_HOME;
  process.env.CODEX_HOME = home;
  const a = { id: 'a', email: 'same@example.invalid', accountId: 'workspace-a', userId: 'user', isActive: false };
  const b = { id: 'b', email: 'same@example.invalid', accountId: 'workspace-b', userId: 'user', isActive: true };
  fs.writeFileSync(path.join(manager, 'accounts-index.json'), JSON.stringify({ accounts: [a, b] }));
  const file = path.join(home, 'auth.json');
  fs.writeFileSync(file, JSON.stringify({ tokens: { account_id: b.accountId } }));
  const before = fs.statSync(file).mtimeMs;
  let calls = 0, cancel = false, fail = false;
  const vscode = {
    commands: { getCommands: async () => ['codexAccounts.switchAccount'], executeCommand: async (name, account) => {
      calls++; assert.equal(name, 'codexAccounts.switchAccount'); assert.equal(account.id, 'b'); assert.equal(account.isActive, true);
      if (fail) fs.writeFileSync(file, JSON.stringify({ tokens: { account_id: a.accountId } }));
    } },
    window: { showQuickPick: async entries => cancel ? undefined : entries.find(entry => entry.account.id === 'b') },
  };
  try {
    const options = { vscode, context: { globalStorageUri: { fsPath: path.join(root, 'storage/codexy-local.codexy') } }, home };
    assert.equal(await selectAccount(options), true);
    assert.equal(calls, 1);
    assert.equal(fs.statSync(file).mtimeMs, before);
    cancel = true;
    assert.equal(await selectAccount(options), false);
    assert.equal(calls, 1);
    cancel = false; fail = true;
    await assert.rejects(selectAccount(options), /所选账号或工作区不符/);
    assert.equal(sameAccount(a, { ...a, accountId: b.accountId }), false);
    assert.equal(sameAccount(a, { accountId: a.accountId, userId: 'someone-else' }), false);
  } finally {
    if (previousHome === undefined) delete process.env.CODEX_HOME; else process.env.CODEX_HOME = previousHome;
    fs.rmSync(root, { recursive: true, force: true });
  }
});
