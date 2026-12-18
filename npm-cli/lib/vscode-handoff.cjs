'use strict';
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const http = require('node:http');
const { randomBytes, randomUUID, timingSafeEqual } = require('node:crypto');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const UUID = /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i;
const PROTOCOL = 1;
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const key = value => process.platform === 'win32' ? path.resolve(value).toLowerCase() : path.resolve(value);
const homeDirectory = env => path.resolve(env.CODEX_HOME || path.join(os.homedir(), '.codex'));
const registryDirectory = env => path.join(homeDirectory(env), 'codexy', 'vscode-receivers');

function validReceiver(value, env) {
  return value?.protocol === PROTOCOL && Number.isInteger(value.port) && value.port > 0 && value.port < 65536
    && /^[A-Za-z0-9_-]{64}$/.test(value.token || '') && typeof value.home === 'string'
    && key(value.home) === key(homeDirectory(env));
}
function call(receiver, method, route, body, timeoutMs = 5000) {
  return new Promise((resolve, reject) => {
    const data = body === undefined ? undefined : Buffer.from(JSON.stringify(body));
    const request = http.request({ hostname: '127.0.0.1', port: receiver.port, method, path: route,
      headers: { Authorization: 'Bearer ' + receiver.token, ...(data ? { 'Content-Type': 'application/json', 'Content-Length': data.length } : {}) } }, response => {
      let raw = '';
      response.on('data', chunk => { raw += chunk; if (raw.length > 65536) request.destroy(new Error('Invalid Codexy receiver response.')); });
      response.on('end', () => {
        try {
          const result = JSON.parse(raw);
          if (response.statusCode !== 200) throw new Error(result.error || 'Codexy could not open this conversation.');
          resolve(result);
        } catch (error) { reject(error); }
      });
      response.on('error', reject);
    });
    const timer = setTimeout(() => request.destroy(new Error('The Codexy VS Code extension did not respond in time.')), timeoutMs);
    request.once('close', () => clearTimeout(timer));
    request.once('error', reject);
    request.end(data);
  });
}

async function startReceiver({ env = process.env, info, open }) {
  const token = randomBytes(48).toString('base64url');
  const operations = new Map();
  let queue = Promise.resolve();
  const server = http.createServer(async (request, response) => {
    const supplied = Buffer.from(request.headers.authorization || ''), expected = Buffer.from('Bearer ' + token);
    function reply(status, value) {
      if (response.destroyed) return;
      const body = JSON.stringify(value);
      response.writeHead(status, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body), Connection: 'close' });
      response.end(body);
    }
    if (supplied.length !== expected.length || !timingSafeEqual(supplied, expected)) return reply(401, { error: 'Unauthorized' });
    if (request.method === 'GET' && request.url === '/status') return reply(200, { ...info(), protocol: PROTOCOL, home: homeDirectory(env) });
    if (request.method !== 'POST' || request.url !== '/open') return reply(404, { error: 'Unknown handoff request.' });
    try {
      let raw = '';
      for await (const chunk of request) {
        raw += chunk;
        if (Buffer.byteLength(raw) > 8192) throw new Error('Handoff request is too large.');
      }
      const body = JSON.parse(raw);
      if (!UUID.test(body.threadId || '') || !UUID.test(body.transferId || '') || typeof body.home !== 'string'
          || key(body.home) !== key(homeDirectory(env))) throw new Error('Invalid conversation handoff.');
      let operation = operations.get(body.transferId);
      if (operation && operation.threadId !== body.threadId) throw new Error('Handoff ID already belongs to another conversation.');
      if (!operation) {
        if (operations.size >= 128) operations.delete(operations.keys().next().value);
        const result = queue.catch(() => {}).then(() => open(body.threadId));
        queue = result.catch(() => {});
        operation = { threadId: body.threadId, result };
        operations.set(body.transferId, operation);
      }
      await operation.result;
      reply(200, { opened: true, threadId: body.threadId });
    } catch (error) { reply(400, { error: error.message || 'Could not open this conversation.' }); }
  });
  server.requestTimeout = 180000;
  server.headersTimeout = 10000;
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const directory = registryDirectory(env);
  fs.mkdirSync(directory, { recursive: true });
  const file = path.join(directory, randomUUID() + '.json');
  const record = { protocol: PROTOCOL, port: server.address().port, token, home: homeDirectory(env) };
  try { fs.writeFileSync(file, JSON.stringify(record), { flag: 'wx', mode: 0o600 }); }
  catch (error) { server.close(); throw error; }
  let closed = false;
  return { server, record, dispose() {
    if (closed) return;
    closed = true;
    server.closeAllConnections();
    server.close();
    try { fs.unlinkSync(file); } catch (error) { if (error.code !== 'ENOENT') throw error; }
  } };
}

async function receivers(env) {
  const directory = registryDirectory(env);
  let files;
  try { files = fs.readdirSync(directory).filter(name => UUID.test(name.slice(0, -5)) && name.endsWith('.json')).slice(-64); }
  catch { return []; }
  const results = await Promise.allSettled(files.map(async name => {
    const file = path.join(directory, name);
    if (fs.statSync(file).size > 8192) return null;
    const record = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (!validReceiver(record, env)) return null;
    const status = await call(record, 'GET', '/status', undefined, 2000);
    if (status.protocol !== PROTOCOL || key(status.home) !== key(record.home)) return null;
    return { ...record, ...status, token: record.token, port: record.port };
  }));
  return results.filter(item => item.status === 'fulfilled' && item.value).map(item => item.value);
}

function installedExtension(env) {
  const directory = path.join(env.USERPROFILE || os.homedir(), '.vscode', 'extensions');
  const extensions = JSON.parse(fs.readFileSync(path.join(directory, 'extensions.json'), 'utf8'));
  const candidates = extensions.filter(item => ['aiself.codexy', 'agentself.codexy', 'codexy-local.codexy'].includes(item.identifier?.id));
  for (const item of candidates) {
    const location = item.relativeLocation && path.resolve(directory, item.relativeLocation);
    if (!location || path.dirname(location) !== directory) continue;
    const manifest = JSON.parse(fs.readFileSync(path.join(location, 'package.json'), 'utf8'));
    if (manifest.codexyHandoffProtocol === PROTOCOL) return item.identifier.id;
  }
  throw new Error('Install or update the Codexy VS Code extension (0.8.0 or newer), then run /vscode again.');
}
async function launchInstalledVscode(env) {
  let extension;
  try { extension = installedExtension(env); }
  catch { throw new Error('Install or update the Codexy VS Code extension (0.8.0 or newer), then run /vscode again.'); }
  const candidates = [env.CODEXY_VSCODE_COMMAND, ...(env.PATH || '').split(path.delimiter).map(folder => path.join(folder.replace(/^"|"$/g, ''), 'code.cmd'))].filter(Boolean);
  for (const candidate of candidates) {
    const directory = path.extname(candidate).toLowerCase() === '.cmd' ? path.resolve(candidate, '../..') : path.dirname(candidate);
    const executable = path.join(directory, 'Code.exe'), cli = path.join(directory, 'resources', 'app', 'out', 'cli.js');
    if (!fs.existsSync(executable) || !fs.existsSync(cli)) continue;
    const child = spawn(executable, [cli, '--reuse-window', '--open-url', `vscode://${extension}/handoff`], {
      env: { ...env, ELECTRON_RUN_AS_NODE: '1' }, stdio: 'ignore', windowsHide: true,
    });
    const [code] = await once(child, 'exit');
    if (code !== 0) throw new Error('VS Code could not start. Open Codexy in VS Code and retry /vscode.');
    return;
  }
  throw new Error('VS Code was not found on PATH. Open its Codexy sidebar and retry /vscode.');
}
async function prepareHandoff(threadId, cwd, env = process.env, { launchVscode = launchInstalledVscode, timeoutMs = 150000 } = {}) {
  if (!UUID.test(threadId || '') || !path.isAbsolute(cwd || '')) throw new Error('The current conversation is not ready to hand off.');
  let available = await receivers(env);
  if (!available.length) {
    await launchVscode(env);
    const end = Date.now() + timeoutMs;
    do { available = await receivers(env); if (available.length) break; await delay(300); } while (Date.now() < end);
  }
  if (!available.length) throw new Error('Codexy is not ready in VS Code. Both clients must use the same CODEX_HOME. Your terminal conversation is still open.');
  available.sort((a, b) => Number(b.focused === true) - Number(a.focused === true)
    || Number((b.workspaces || []).some(folder => key(folder) === key(cwd))) - Number((a.workspaces || []).some(folder => key(folder) === key(cwd))));
  return { receiver: available[0], body: { threadId, transferId: randomUUID(), home: homeDirectory(env) } };
}
async function openHandoff(prepared) {
  const result = await call(prepared.receiver, 'POST', '/open', prepared.body, 180000);
  if (!result.opened || result.threadId !== prepared.body.threadId) throw new Error('VS Code did not confirm the original conversation.');
  return result;
}
module.exports = { startReceiver, prepareHandoff, openHandoff, homeDirectory };
