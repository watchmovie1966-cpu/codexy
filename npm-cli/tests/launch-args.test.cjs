'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');
const { spawnSync } = require('node:child_process');
const { isManagementCommand } = require('../lib/launch-args.cjs');

const cases = [
  [['app-server', '--listen', 'stdio://'], true],
  [['-c', 'model_provider="RTOC"', 'app-server', '--listen', 'stdio://'], true],
  [['--config', 'model_provider="RTOC"', '--disable', 'plugins', 'app-server'], true],
  [['--config=model_provider="RTOC"', 'app-server'], true],
  [['-cmodel_provider="RTOC"', 'app-server'], true],
  [['-p', 'app-server', 'resume', 'existing-thread'], false],
  [['-C', 'app-server'], false],
  [['-c', 'model_provider="RTOC"', 'resume', 'existing-thread'], false],
  [['--', 'app-server'], false],
  [['Explain', 'app-server'], false],
  [['-c', 'model_provider="RTOC"', 'Explain app-server'], false],
  [[], false],
];

test('management commands accept preceding options while prompts and option values remain interactive', () => {
  for (const [args, expected] of cases) assert.equal(isManagementCommand(args), expected, JSON.stringify(args));
});

test('the Python development shortcut uses the same command routing', () => {
  const root = path.resolve(__dirname, '../..');
  const receipt = path.join(root, '.build/dev-environment.json');
  const python = process.env.PYTHON || (fs.existsSync(receipt) ? JSON.parse(fs.readFileSync(receipt, 'utf8')).python : 'python');
  const script = 'import json,sys;sys.path.insert(0,sys.argv[1]);from launch_args import is_management_command;print(json.dumps([is_management_command(a) for a in json.load(sys.stdin)]))';
  const child = spawnSync(python, ['-c', script, path.join(root, 'scripts')], {
    input: JSON.stringify(cases.map(([args]) => args)), encoding: 'utf8', timeout: 10000,
  });
  assert.equal(child.status, 0, child.stderr);
  assert.deepEqual(JSON.parse(child.stdout), cases.map(([, expected]) => expected));
});

test('the launcher forwards a provider-prefixed app-server invocation without creating a remote TUI backend', async () => {
  const args = ['-c', 'model_provider="RTOC"', 'app-server', '--listen', 'stdio://'];
  const calls = [];
  const errors = [];
  const fakeProcess = { argv: ['node', 'launch.cjs', ...args], env: {}, on() {}, exitCode: undefined };
  const root = path.resolve('routing-fixture');
  const source = fs.readFileSync(path.join(__dirname, '../lib/launch.cjs'), 'utf8');
  const context = {
    process: fakeProcess, Buffer, setTimeout, clearTimeout,
    console: { error(message) { errors.push(message); } },
    require(name) {
      if (name === 'node:fs') return { existsSync: () => true, readFileSync: () => '{"codexyHotSwitch":true}' };
      if (name === './runtime.cjs') return { runtimeRoot: () => root };
      if (name === './config.cjs') return { openaiOverrides: () => [] };
      if (name === './launch-args.cjs') return require('../lib/launch-args.cjs');
      if (name === 'node:child_process') return { spawn(file, forwarded, options) {
        calls.push({ file, args: forwarded, options });
        const child = new EventEmitter();
        queueMicrotask(() => child.emit('exit', 0));
        return child;
      } };
      throw new Error('Unexpected backend/control dependency: ' + name);
    },
  };
  // Keep the real built-in helpers while intercepting process creation.
  const intercept = context.require;
  context.require = name => name.startsWith('node:') && !['node:fs', 'node:child_process'].includes(name) ? require(name) : intercept(name);
  vm.runInNewContext(source, context, { filename: 'launch.cjs' });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(errors, []);
  assert.equal(fakeProcess.exitCode, 0);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].file, path.join(root, 'bin/codex.exe'));
  assert.deepEqual(Array.from(calls[0].args), args);
  assert.equal(calls[0].options.stdio, 'inherit');
});
