'use strict';
const assert = require('node:assert/strict');
const { isTransientHandoff } = require('../src/handoff.cjs');
const ids = new Set(['current']);
assert.equal(isTransientHandoff({ method: 'thread/closed', params: { threadId: 'current' } }, ids), true);
assert.equal(isTransientHandoff({ method: 'thread/started', params: { thread: { id: 'current' } } }, ids), true);
for (const type of ['notLoaded', 'idle']) assert.equal(isTransientHandoff({ method: 'thread/status/changed', params: { threadId: 'current', status: { type } } }, ids), true);
for (const method of ['thread/deleted', 'thread/archived', 'turn/started', 'turn/completed', 'account/updated']) {
  assert.equal(isTransientHandoff({ method, params: { threadId: 'current' } }, ids), false);
}
assert.equal(isTransientHandoff({ method: 'thread/closed', params: { threadId: 'other' } }, ids), false);
assert.equal(isTransientHandoff({ method: 'thread/status/changed', params: { threadId: 'current', status: { type: 'active' } } }, ids), false);
console.log('Scoped runtime handoff hides only transient lifecycle notifications; account, turn and permanent events remain visible.');
