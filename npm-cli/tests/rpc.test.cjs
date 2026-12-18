'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { once } = require('node:events');
const { WebSocketServer } = require('ws');
const { reloadCredentials, waitForBackend } = require('../lib/rpc.cjs');

async function fixture(t, response) {
  const server = new WebSocketServer({ host: '127.0.0.1', port: 0 });
  await once(server, 'listening');
  const methods = [];
  server.on('connection', (socket, request) => {
    assert.equal(request.headers.authorization, 'Bearer test-local-capability');
    socket.on('message', data => {
      const message = JSON.parse(data);
      methods.push(message.method);
      if (message.method === 'initialize') socket.send(JSON.stringify({ id: message.id, result: {} }));
      if (message.method === 'codexy/runtime/reload') socket.send(JSON.stringify({ id: message.id, ...response }));
    });
  });
  t.after(async () => { for (const client of server.clients) client.terminate(); await new Promise(resolve => server.close(resolve)); });
  return { endpoint: 'ws://127.0.0.1:' + server.address().port, methods };
}

test('credential reload authenticates to the existing backend and returns its native process identity', async t => {
  const f = await fixture(t, { result: { runtimeReloaded: true, credentialsReloaded: true, backendProcessId: 12345 } });
  const result = await reloadCredentials(f.endpoint, 'test-local-capability');
  assert.equal(result.backendProcessId, 12345);
  assert.deepEqual(f.methods, ['initialize', 'initialized', 'codexy/runtime/reload']);
});

test('a busy or unsupported backend is reported as failure without a restart fallback', async t => {
  const f = await fixture(t, { error: { code: -32600, message: 'An answer is still running' } });
  await assert.rejects(reloadCredentials(f.endpoint, 'test-local-capability'), /answer is still running/);
  assert.equal(f.methods.filter(method => method === 'codexy/runtime/reload').length, 1);
});

test('startup retries an incomplete WebSocket handshake and waits for authenticated RPC readiness', async t => {
  const server = new WebSocketServer({ host: '127.0.0.1', port: 0 });
  await once(server, 'listening');
  let attempts = 0;
  const methods = [];
  server.on('headers', (headers, request) => assert.equal(request.headers.authorization, 'Bearer startup-capability'));
  server.on('connection', socket => {
    if (++attempts < 3) { socket.terminate(); return; }
    socket.on('message', data => {
      const message = JSON.parse(data); methods.push(message.method);
      if (message.id) socket.send(JSON.stringify({ id: message.id, result: message.method === 'thread/loaded/list' ? { data: [] } : {} }));
    });
  });
  t.after(async () => { for (const client of server.clients) client.terminate(); await new Promise(resolve => server.close(resolve)); });
  await waitForBackend('ws://127.0.0.1:' + server.address().port, 'startup-capability', () => true, { retryMs: 5, timeoutMs: 2000 });
  assert.equal(attempts, 3);
  assert.deepEqual(methods, ['initialize', 'initialized', 'thread/loaded/list']);
});

test('startup stops when the backend exits instead of starting the frontend or modifying a thread', async () => {
  await assert.rejects(waitForBackend('ws://127.0.0.1:1', 'unused', () => false), /saved conversation was not resumed or modified/);
});
