'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { scopedParams, existingDirectory, directoryKey, projectCreationKey } = require('../src/project-routing.cjs');

test('a selected project changes new-thread scope without changing model, permissions or input', () => {
  const original = { cwd: 'D:\\Explorer', runtimeWorkspaceRoots: ['D:\\Explorer'], model: 'model', approvalPolicy: 'on-request', sandbox: 'workspace-write', config: { cwd: 'D:\\Explorer', model_verbosity: 'high' } };
  const result = scopedParams('thread/start', original, 'D:\\Project B', 'project-b');
  assert.equal(result.cwd, 'D:\\Project B');
  assert.deepEqual(result.runtimeWorkspaceRoots, ['D:\\Project B']);
  assert.equal(result.projectId, 'project-b');
  assert.equal(result.model, original.model);
  assert.equal(result.sandbox, original.sandbox);
  assert.equal(result.approvalPolicy, original.approvalPolicy);
  assert.deepEqual(result.config, { model_verbosity: 'high' });
  assert.equal(original.config.cwd, 'D:\\Explorer');
});
test('resume and turn requests retain backend scope rather than the current Explorer directory', () => {
  const original = { threadId: 'saved', cwd: 'D:\\Explorer', runtimeWorkspaceRoots: ['D:\\Explorer'], input: [{ type: 'text', text: 'unchanged prompt' }], config: { cwd: 'D:\\Explorer', model_reasoning_effort: 'high' } };
  for (const method of ['thread/resume', 'turn/start', 'turn/steer']) {
    const result = scopedParams(method, original);
    assert.ok(!('cwd' in result));
    assert.ok(!('runtimeWorkspaceRoots' in result));
    assert.deepEqual(result.input, original.input);
    assert.deepEqual(result.config, { model_reasoning_effort: 'high' });
  }
  assert.equal(original.cwd, 'D:\\Explorer');
});
test('file search follows the selected project', () => {
  assert.deepEqual(scopedParams('fuzzyFileSearch/sessionStart', { sessionId: 'search', roots: ['D:\\Explorer'] }, 'D:\\Project B'), { sessionId: 'search', roots: ['D:\\Project B'] });
});
test('project paths are existing directories and idempotency keys normalize equivalent paths', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'codexy-project-path-'));
  try {
    const folder = path.join(root, '项目 with spaces');
    fs.mkdirSync(folder);
    assert.equal(directoryKey(await existingDirectory(folder)), directoryKey(folder));
    assert.equal(projectCreationKey(folder), projectCreationKey(path.join(folder, '.')));
    assert.match(projectCreationKey(folder), /^[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-8[0-9a-f]{3}-[0-9a-f]{12}$/);
    await assert.rejects(existingDirectory(path.join(root, 'missing')));
    fs.writeFileSync(path.join(root, 'file'), 'not a directory');
    await assert.rejects(existingDirectory(path.join(root, 'file')));
  } finally {
    assert.equal(path.dirname(path.resolve(root)), path.resolve(os.tmpdir()));
    assert.ok(path.basename(root).startsWith('codexy-project-path-'));
    fs.rmSync(root, { recursive: true, force: true });
  }
});
