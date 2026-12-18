'use strict';
const WebSocket = require('ws');

function connectionError(message) { return Object.assign(new Error(message), { code: 'CODEXY_RPC_CONNECTION' }); }

async function backendRequest(endpoint, token, method, params, options = {}) {
  if (!/^ws:\/\/127\.0\.0\.1:\d+$/.test(endpoint)) throw new Error('Invalid private backend endpoint.');
  const ws = new WebSocket(endpoint, { headers: { Authorization: 'Bearer ' + token }, perMessageDeflate: false,
    handshakeTimeout: options.handshakeTimeoutMs ?? 10_000, maxPayload: 4 * 1024 * 1024 });
  const pending = new Map();
  let sequence = 0;
  const fail = () => {
    for (const entry of pending.values()) { clearTimeout(entry.timer); entry.reject(connectionError('Private backend control connection closed.')); }
    pending.clear();
  };
  ws.on('error', fail);
  ws.on('close', fail);
  ws.on('message', data => {
    let message;
    try { message = JSON.parse(data.toString()); } catch { return; }
    const entry = pending.get(String(message.id));
    if (!entry || message.method) return;
    pending.delete(String(message.id));
    clearTimeout(entry.timer);
    if (message.error) entry.reject(new Error(message.error.message || 'Credential reload failed.'));
    else entry.resolve(message.result);
  });
  function request(method, params) {
    const id = String(++sequence);
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { pending.delete(id); reject(connectionError('Private backend control request timed out.')); }, options.requestTimeoutMs ?? 90_000);
      pending.set(id, { resolve, reject, timer });
      ws.send(JSON.stringify({ id, method, ...(params === undefined ? {} : { params }) }));
    });
  }
  try {
    await new Promise((resolve, reject) => {
      ws.once('open', resolve);
      ws.once('error', () => reject(connectionError('Cannot connect to the running private backend.')));
      ws.once('close', () => reject(connectionError('Private backend closed before completing its handshake.')));
    });
    await request('initialize', { clientInfo: { name: 'codexy-control', version: '0.177.4' },
      capabilities: { experimentalApi: true, requiredHumanApproval: true } });
    ws.send(JSON.stringify({ method: 'initialized' }));
    return await request(method, params);
  } finally {
    fail();
    ws.close();
  }
}

async function waitForBackend(endpoint, token, isRunning = () => true, { timeoutMs = 30_000, retryMs = 200 } = {}) {
  const deadline = Date.now() + timeoutMs;
  while (isRunning()) {
    try {
      await backendRequest(endpoint, token, 'thread/loaded/list', {}, { handshakeTimeoutMs: 2000, requestTimeoutMs: 3000 });
      if (!isRunning()) break;
      return;
    } catch (error) {
      if (error.code !== 'CODEXY_RPC_CONNECTION') throw error;
      if (!isRunning() || Date.now() >= deadline) break;
      await new Promise(resolve => setTimeout(resolve, retryMs));
    }
  }
  throw new Error('The local Codexy backend could not complete its authenticated startup handshake. Check the Codex configuration and retry; the saved conversation was not resumed or modified.');
}

async function reloadRuntime(endpoint, token, options) {
  const result = await backendRequest(endpoint, token, 'codexy/runtime/reload', options);
  if (!result?.runtimeReloaded || (options.reloadCredentials && !result.credentialsReloaded)) throw new Error('The running backend did not apply the switch.');
  return result;
}
module.exports = { backendRequest, waitForBackend, reloadRuntime, reloadCredentials: (endpoint, token) => reloadRuntime(endpoint, token, { reloadCredentials: true }) };
