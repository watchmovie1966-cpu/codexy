'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { fixTerminal, readSettings, settingsPath, startupHint, command } = require('../lib/terminal-paste.cjs');

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'codexy-paste-'));
  const file = path.join(root, 'settings.json');
  t.after(() => { assert.equal(path.dirname(root), os.tmpdir()); fs.rmSync(root, { force: true, recursive: true }); });
  return { root, file };
}

test('repair preserves JSONC comments, unrelated values and exact original bytes in a backup', t => {
  const { file } = fixture(t);
  const original = '\uFEFF{\r\n    // keep this comment\r\n    "private.example": "unchanged",\r\n    "terminal.integrated.enableWin32InputMode": false,\r\n}\r\n';
  fs.writeFileSync(file, original);
  const result = fixTerminal(file);
  assert.equal(result.changed, true);
  assert.deepEqual(fs.readFileSync(result.backup), Buffer.from(original));
  const updated = fs.readFileSync(file, 'utf8');
  assert.ok(updated.startsWith('\uFEFF')); assert.ok(updated.includes('// keep this comment'));
  assert.ok(updated.includes('"private.example": "unchanged"'));
  assert.deepEqual(readSettings(file).values, { 'terminal.integrated.enableWin32InputMode': true, 'terminal.integrated.ignoreBracketedPasteMode': false });
  assert.equal(fixTerminal(file).changed, false);
  assert.equal(fs.readdirSync(path.dirname(file)).filter(name => name.includes('backup')).length, 1);
});

test('repair refuses malformed and duplicate settings without rewriting the file', t => {
  const { file } = fixture(t);
  for (const text of ['{broken', '{"terminal.integrated.enableWin32InputMode":false,"terminal.integrated.enableWin32InputMode":true}']) {
    fs.writeFileSync(file, text); assert.throws(() => fixTerminal(file)); assert.equal(fs.readFileSync(file, 'utf8'), text);
  }
});

test('explicit settings paths and portable VS Code paths stay inside their selected profile', t => {
  const { root, file } = fixture(t);
  assert.equal(settingsPath({ VSCODE_PORTABLE: root }), path.join(root, 'user-data/User/settings.json'));
  assert.equal(settingsPath({ APPDATA: root }), path.join(root, 'Code/User/settings.json'));
  assert.equal(settingsPath({ APPDATA: root, VSCODE_EXEC_PATH: 'Code - Insiders.exe' }), path.join(root, 'Code - Insiders/User/settings.json'));
  const messages = []; assert.equal(command(['--settings', file], {}, value => messages.push(value)), 0);
  assert.ok(messages.some(message => message.includes(file)));
  assert.equal(readSettings(file).values['terminal.integrated.enableWin32InputMode'], true);
});

test('startup hint is read-only and limited to VS Code terminals', t => {
  const { root } = fixture(t);
  const env = { APPDATA: root, TERM_PROGRAM: 'vscode' };
  const hints = []; startupHint(env, text => hints.push(text)); assert.equal(hints.length, 1);
  assert.equal(fs.existsSync(settingsPath(env)), false);
  fixTerminal(settingsPath(env)); startupHint(env, text => hints.push(text)); assert.equal(hints.length, 1);
  startupHint({ APPDATA: root, TERM_PROGRAM: 'WindowsTerminal' }, text => hints.push(text)); assert.equal(hints.length, 1);
});

test('repair retries a temporary Windows file lock while retaining an exact backup', t => {
  const { file } = fixture(t); fs.writeFileSync(file, '{}');
  const rename = fs.renameSync; let attempts = 0;
  t.mock.method(fs, 'renameSync', (source, target) => {
    if (target === file && ++attempts < 3) throw Object.assign(new Error('locked'), { code: 'EPERM' });
    return rename(source, target);
  });
  const result = fixTerminal(file); assert.equal(attempts, 3);
  assert.equal(fs.readFileSync(result.backup, 'utf8'), '{}');
  assert.equal(readSettings(file).values['terminal.integrated.enableWin32InputMode'], true);
});

test('a concurrent settings edit is preserved during a file-lock retry', t => {
  const { file } = fixture(t); fs.writeFileSync(file, '{}');
  t.mock.method(fs, 'renameSync', () => {
    fs.writeFileSync(file, '{"another-setting":true}');
    throw Object.assign(new Error('locked'), { code: 'EBUSY' });
  });
  assert.throws(() => fixTerminal(file), /settings changed during repair/);
  assert.equal(fs.readFileSync(file, 'utf8'), '{"another-setting":true}');
});
