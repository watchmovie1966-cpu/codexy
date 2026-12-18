'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { publishRuntime } = require('../lib/publish-runtime.cjs');
function fixture() {
  const cache = fs.mkdtempSync(path.join(os.tmpdir(), 'codexy-publish-'));
  const stage = fs.mkdtempSync(path.join(cache, 'codexy-build-'));
  const target = path.join(cache, 'test-version');
  fs.mkdirSync(path.join(stage, 'bin'));
  fs.writeFileSync(path.join(stage, 'bin/codex.exe'), 'validated-runtime');
  fs.writeFileSync(path.join(stage, '.codexy-ready.json'), '{"version":"test-version"}');
  return { cache, stage, target, marker: path.join(target, '.codexy-ready.json') };
}
const locked = () => { throw Object.assign(new Error('Directory held by Windows'), { code: 'EPERM' }); };
test('a Windows directory lock falls back to copying and marks the destination ready last', () => {
  const f = fixture(); let copies = 0;
  publishRuntime(f.stage, f.target, 'test-version', ['codex.exe'], { retryMs: 0, rename: locked,
    copy: (source, destination, options) => { assert.equal(fs.existsSync(f.marker), false); copies++; fs.cpSync(source, destination, options); } });
  assert.equal(copies, 1);
  assert.equal(fs.readFileSync(path.join(f.target, 'bin/codex.exe'), 'utf8'), 'validated-runtime');
  assert.equal(fs.existsSync(f.marker), true);
});
test('a ready runtime is never overwritten by a second installer', () => {
  const f = fixture(); fs.mkdirSync(path.join(f.target, 'bin'), { recursive: true });
  fs.writeFileSync(path.join(f.target, 'bin/codex.exe'), 'existing-verified-runtime'); fs.writeFileSync(f.marker, '{}');
  publishRuntime(f.stage, f.target, 'test-version', ['codex.exe'], { retryMs: 0, rename: locked });
  assert.equal(fs.readFileSync(path.join(f.target, 'bin/codex.exe'), 'utf8'), 'existing-verified-runtime');
});
test('an unknown incomplete directory is preserved instead of being deleted', () => {
  const f = fixture(); fs.mkdirSync(f.target); fs.writeFileSync(path.join(f.target, 'user-data'), 'preserve');
  assert.throws(() => publishRuntime(f.stage, f.target, 'test-version', ['codex.exe'], { retryMs: 0, waitMs: 0, rename: locked }), /incomplete/);
  assert.equal(fs.readFileSync(path.join(f.target, 'user-data'), 'utf8'), 'preserve');
});
test('an abandoned owned cache can recover after its installer exits', () => {
  const f = fixture(); fs.mkdirSync(f.target);
  fs.writeFileSync(path.join(f.target, '.codexy-installing.json'), JSON.stringify({ version: 'test-version', pid: 12345 }));
  publishRuntime(f.stage, f.target, 'test-version', ['codex.exe'], { retryMs: 0, rename: locked, alive: () => false });
  assert.equal(fs.existsSync(f.marker), true);
});
