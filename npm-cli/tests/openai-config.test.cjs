'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { spawnSync } = require('node:child_process');
const { openaiOverrides } = require('../lib/config.cjs');

function home() { return fs.mkdtempSync(path.join(os.tmpdir(), 'codexy-openai-')); }
test('an absent Codexy override leaves backend defaults and shared settings untouched', () => {
  const directory = home();
  fs.writeFileSync(path.join(directory, 'config.toml'), 'model_provider="openai"\n');
  assert.deepEqual(openaiOverrides({ CODEX_HOME: directory }), []);
  assert.equal(fs.readFileSync(path.join(directory, 'config.toml'), 'utf8'), 'model_provider="openai"\n');
});

test('CLI and VS Code parse the same provider headers into equivalent backend overrides', () => {
  const directory = home();
  fs.writeFileSync(path.join(directory, 'config.toml'), 'model_provider="openai"\n');
  fs.writeFileSync(path.join(directory, 'codexy.toml'), '[model_providers.openai.http_headers]\nversion="0.177.4-test"\n[model_providers.openai.env_http_headers]\nX-Codexy-Probe="HEADER_FROM_ENV"\n');
  const env = { ...process.env, CODEX_HOME: directory };
  const node = openaiOverrides(env);
  const project = path.resolve(__dirname, '../..');
  const prepared = path.join(project, '.build/dev-environment.json');
  const python = process.env.CODEXY_PROCESS_PROBE_PYTHON || process.env.PYTHON
    || (fs.existsSync(prepared) ? JSON.parse(fs.readFileSync(prepared, 'utf8')).python : 'python');
  const output = spawnSync(python, ['-c', 'import sys,json;sys.path.insert(0,sys.argv[1]);from codexy_config import openai_overrides;print(json.dumps(openai_overrides()))', path.join(project, 'scripts')], { env, encoding: 'utf8', windowsHide: true });
  assert.equal(output.status, 0, output.stderr);
  assert.deepEqual(JSON.parse(output.stdout), node);
  assert.deepEqual(node, ['-c', 'model_providers.openai.http_headers.version="0.177.4-test"', '-c', 'model_providers.openai.env_http_headers.X-Codexy-Probe="HEADER_FROM_ENV"']);
  assert.equal(fs.readFileSync(path.join(directory, 'config.toml'), 'utf8'), 'model_provider="openai"\n');
});

test('invalid override values fail before starting a backend', () => {
  const directory = home();
  fs.writeFileSync(path.join(directory, 'codexy.toml'), '[model_providers.openai.http_headers]\nversion=42\n');
  assert.throws(() => openaiOverrides({ CODEX_HOME: directory }), /single-line string values/);
});
