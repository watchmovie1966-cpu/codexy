'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { brotliCompressSync } = require('node:zlib');
const { createHash } = require('node:crypto');
const { unpack } = require('../lib/unpack-runtime.cjs');

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'codexy-unpack-test-'));
  const stage = path.join(root, 'codexy-build-test');
  const directory = path.join(root, 'compressed');
  fs.mkdirSync(path.join(stage, 'bin'), { recursive: true });
  fs.mkdirSync(path.join(directory, 'bin'), { recursive: true });
  t.after(() => {
    assert.equal(path.dirname(path.resolve(root)), path.resolve(os.tmpdir()));
    assert.ok(path.basename(root).startsWith('codexy-unpack-test-'));
    fs.rmSync(root, { recursive: true, force: true });
  });
  const metadata = {}, originals = {};
  for (const name of ['codex.exe', 'codex-app-server.exe', 'exec-server.exe']) {
    const relative = 'bin/' + name;
    const content = Buffer.from('validated runtime bytes for ' + name);
    fs.writeFileSync(path.join(directory, relative + '.br'), brotliCompressSync(content));
    metadata[relative] = { sha256: createHash('sha256').update(content).digest('hex') };
    originals[relative] = content;
  }
  return { root, stage, directory, metadata, originals };
}

test('streaming decompression restores exactly the validated binaries', async t => {
  const f = fixture(t);
  await unpack(f.stage, f.metadata, f.directory);
  for (const [relative, bytes] of Object.entries(f.originals)) {
    assert.deepEqual(fs.readFileSync(path.join(f.stage, relative)), bytes);
  }
});

test('a digest mismatch leaves the existing binary intact and removes temporary output', async t => {
  const f = fixture(t);
  fs.writeFileSync(path.join(f.stage, 'bin/codex.exe'), 'original dependency');
  f.metadata['bin/codex.exe'].sha256 = '0'.repeat(64);
  await assert.rejects(unpack(f.stage, f.metadata, f.directory), /integrity check failed/);
  assert.equal(fs.readFileSync(path.join(f.stage, 'bin/codex.exe'), 'utf8'), 'original dependency');
  assert.deepEqual(fs.readdirSync(path.join(f.stage, 'bin')), ['codex.exe']);
});

test('unexpected manifest paths are rejected before writing', async t => {
  const f = fixture(t);
  f.metadata['../auth.json'] = { sha256: '0'.repeat(64) };
  await assert.rejects(unpack(f.stage, f.metadata, f.directory), /Invalid compressed/);
  assert.deepEqual(fs.readdirSync(path.join(f.stage, 'bin')), []);
});
