'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const http = require('node:http');
const { randomBytes, timingSafeEqual } = require('node:crypto');

function accountsDirectory(env = process.env) {
  return path.resolve(env.CODEXY_ACCOUNTS_DIR || path.join(
    (env.AIDECK_DATA_DIR || path.join(os.homedir(), '.ai_deck')).replace(/^['"]|['"]$/g, ''),
    'accounts/codex/accounts'));
}

function readAccount(id, env = process.env) {
  const directory = accountsDirectory(env);
  for (const name of fs.existsSync(directory) ? fs.readdirSync(directory) : []) {
    if (!name.endsWith('.json')) continue;
    let entry;
    try { entry = JSON.parse(fs.readFileSync(path.join(directory, name), 'utf8')); }
    catch { continue; }
    if (entry.id !== id) continue;
    const tokens = entry.tokens;
    if (!tokens || typeof tokens.access_token !== 'string' || !tokens.access_token
        || typeof tokens.id_token !== 'string' || !tokens.id_token) {
      throw new Error('The selected shared account has no usable credentials. Sign in with Codex Accounts Manager first.');
    }
    return { OPENAI_API_KEY: null, tokens: {
      id_token: tokens.id_token, access_token: tokens.access_token,
      refresh_token: typeof tokens.refresh_token === 'string' ? tokens.refresh_token : '',
      account_id: tokens.account_id || entry.account_id || null,
    }, last_refresh: new Date().toISOString() };
  }
  throw new Error('The selected shared account no longer exists. Open /account again.');
}

function authPath(env = process.env) {
  return path.join(path.resolve(env.CODEX_HOME || path.join(os.homedir(), '.codex')), 'auth.json');
}

function writeAuth(auth, env = process.env) {
  return writeAuthBytes(Buffer.from(JSON.stringify(auth, null, 2) + '\n'), env);
}

function writeAuthBytes(data, env) {
  const target = authPath(env);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  const temporary = target + '.codexy-' + randomBytes(12).toString('hex');
  try {
    fs.writeFileSync(temporary, data, { mode: 0o600, flag: 'wx' });
    fs.renameSync(temporary, target);
    return data;
  } finally {
    if (fs.existsSync(temporary)) fs.unlinkSync(temporary);
  }
}

async function startControl(applyToBackend, env = process.env, { prepareVscode } = {}) {
  const token = randomBytes(48).toString('base64url');
  let switching = false;
  const server = http.createServer(async (request, response) => {
    const supplied = Buffer.from(request.headers.authorization || '');
    const expected = Buffer.from('Bearer ' + token);
    function reply(status, value) {
      const body = JSON.stringify(value);
      response.writeHead(status, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body), 'Connection': 'close' });
      response.end(body);
    }
    if (supplied.length !== expected.length || !timingSafeEqual(supplied, expected)) return reply(401, { error: 'Unauthorized' });
    if (request.method !== 'POST' || request.url !== '/switch') return reply(404, { error: 'Unknown control command' });
    if (switching) return reply(409, { error: 'A switch is already in progress.' });
    switching = true;
    try {
      let raw = '';
      for await (const chunk of request) {
        raw += chunk;
        if (Buffer.byteLength(raw) > 8192) throw new Error('Control request is too large.');
      }
      let command;
      try { command = JSON.parse(raw); } catch { throw new Error('Invalid control request.'); }
      if (!['provider', 'account', 'reload', 'vscode'].includes(command.kind)) throw new Error('Unknown switch command.');
      if (command.kind === 'vscode') {
        if (!prepareVscode) throw new Error('Update the Codexy launcher to use /vscode.');
        await prepareVscode(command.threadId);
        reply(200, { prepared: true });
        return;
      }
      let selected;
      if (command.kind === 'account') {
        if (typeof command.value !== 'string' || !command.value) throw new Error('Select an account first.');
        selected = readAccount(command.value, env);
      }
      if (command.kind === 'reload') {
        let auth;
        try { auth = JSON.parse(fs.readFileSync(authPath(env), 'utf8')); } catch { throw new Error('The current auth.json cannot be read.'); }
        if (!auth.tokens?.access_token && !auth.OPENAI_API_KEY) throw new Error('The current auth.json has no credentials.');
      }
      // Apply to the existing server only. No process replacement is permitted here.
      const target = authPath(env);
      const previous = selected && fs.existsSync(target) ? fs.readFileSync(target) : null;
      const written = selected ? writeAuth(selected, env) : null;
      try {
        const endpoint = await applyToBackend({ authFile: command.kind === 'account' || command.kind === 'reload', threadId: command.threadId });
        reply(200, { endpoint });
      } catch {
        if (selected && fs.existsSync(target) && fs.readFileSync(target).equals(written)) {
          if (previous) {
            writeAuthBytes(previous, env);
          } else if (fs.existsSync(target)) fs.unlinkSync(target);
        }
        throw new Error('The running backend could not apply the switch; no backend restart was performed.');
      }
    } catch (error) {
      reply(400, { error: error.message });
    } finally {
      switching = false;
    }
  });
  server.requestTimeout = 180_000;
  server.headersTimeout = 10_000;
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return { server, env: { CODEXY_CONTROL_ADDR: '127.0.0.1:' + server.address().port, CODEXY_CONTROL_TOKEN: token,
    CODEXY_ACCOUNTS_DIR: accountsDirectory(env) } };
}

module.exports = { startControl, readAccount, writeAuth, accountsDirectory };
