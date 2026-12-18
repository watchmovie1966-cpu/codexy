'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readStatus } = require('../src/status.cjs');

test('status reads the selected thread instead of the global provider and omits unrelated official credentials', async () => {
  const calls = [];
  const request = async (method, params) => {
    calls.push({ method, params });
    if (method === 'config/read') return { config: { model_provider: 'openai', model: 'global-model' } };
    if (method === 'thread/read') return { thread: { id: 'thread', modelProvider: 'relay', model: 'thread-model' } };
    if (method === 'account/rateLimits/read') throw Object.assign(new Error('usage is unavailable'), { data: { reason: 'usageUnavailable' } });
    throw new Error(`Unexpected request: ${method}`);
  };
  const result = await readStatus(request, 'thread', 'openai');
  assert.equal(result.provider, 'relay'); assert.equal(result.model, 'thread-model');
  assert.deepEqual(result.rateLimitRows, []); assert.match(result.usageMessage, /当前渠道未提供/);
  assert.equal(calls.some(call => call.method === 'account/read'), false);
  assert.equal(calls.find(call => call.method === 'account/rateLimits/read').params.threadId, 'thread');
});

test('official status reads backend account and fresh usage, retaining multi-window quota names', async () => {
  const result = await readStatus(async method => {
    if (method === 'config/read') return { config: { model_provider: 'relay' } };
    if (method === 'thread/read') return { thread: { id: 'thread', modelProvider: 'openai', model: 'm' } };
    if (method === 'accountSession/list') return { activeSessionId: 'b', sessions: [{ sessionId: 'b', isActive: true,
      email: 'b@example.invalid', selectedWorkspaceAccountId: 'workspace-b', workspaces: [] }] };
    if (method === 'account/rateLimits/read') return { rateLimitsByLimitId: { codex: { limitId: 'codex', primary: { usedPercent: 37, windowDurationMins: 300, resetsAt: 123 } } } };
  }, 'thread');
  assert.equal(result.account, 'b@example.invalid'); assert.equal(result.accountId, 'workspace-b');
  assert.equal(result.rateLimitRows[0].bucket.usedPercent, 37);
});
