'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { once } = require('node:events');

function lastUser(body) {
  const users = (body.input || []).filter(x => x.role === 'user');
  return (users.at(-1)?.content || []).map(x => x.text || '').join('\n');
}

async function endpoint(name) {
  const requests = [];
  let customEvents;
  const server = http.createServer(async (request, response) => {
    if (request.method !== 'POST') { response.writeHead(200, { 'Content-Type': 'application/json' }); response.end('{"data":[]}'); return; }
    let raw = '';
    for await (const part of request) raw += part;
    const body = JSON.parse(raw);
    requests.push({ body, auth: request.headers.authorization });
    const prompt = lastUser(body);
    const id = randomUUID();
    const created = { type: 'response.created', response: { id } };
    const completed = { type: 'response.completed', response: { id, usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0 } } };
    const message = name === 'b' ? 'MOCK_B <img src=x onerror="alert(1)">' : 'MOCK_A';
    let events;
    const custom = await customEvents?.({ body, prompt, id, created, completed });
    if (custom) events = custom;
    else if (prompt === 'TEST_TOOL' && !(body.input || []).some(x => x.type === 'function_call_output' && x.call_id === 'codexy-tool-call')) {
      events = [created, { type: 'response.output_item.done', item: { type: 'function_call',
        id: 'fc-local', call_id: 'codexy-tool-call', name: 'exec_command',
        arguments: JSON.stringify({ cmd: 'Write-Output CODEXY_TOOL_OK', login: false,
          sandbox_permissions: 'require_escalated', justification: 'Codexy isolated echo test', yield_time_ms: 1000 }) } }, completed];
    } else {
      events = [created,
        { type: 'response.output_item.added', output_index: 0, item: { type: 'message', id: 'msg-' + id, role: 'assistant', content: [] } },
        { type: 'response.output_text.delta', item_id: 'msg-' + id, output_index: 0, content_index: 0, delta: message.slice(0, 4) },
        { type: 'response.output_text.delta', item_id: 'msg-' + id, output_index: 0, content_index: 0, delta: message.slice(4) },
        { type: 'response.output_item.done', output_index: 0, item: { type: 'message', id: 'msg-' + id, role: 'assistant', content: [{ type: 'output_text', text: message }] } }, completed];
    }
    response.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' });
    for (const event of events) {
      if (response.destroyed) break;
      response.write(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`);
      await new Promise(resolve => setTimeout(resolve, prompt === 'TEST_BUSY' ? 700 : 15));
    }
    response.end();
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return { name, server, requests, port: server.address().port, setEvents: fn => { customEvents = fn; } };
}

async function fixture(root, includeTools = false) {
  fs.mkdirSync(root, { recursive: true });
  const home = path.join(root, 'home');
  const workspace = path.join(root, 'workspace');
  fs.mkdirSync(home, { recursive: true }); fs.mkdirSync(workspace, { recursive: true });
  fs.writeFileSync(path.join(workspace, 'README.md'), '# Isolated Codexy validation\n');
  const a = await endpoint('a'), b = await endpoint('b');
  let config = "model='gpt-5.4'\nmodel_provider='a'\ncli_auth_credentials_store='ephemeral'\napproval_policy='on-request'\nsandbox_mode='read-only'\nweb_search='disabled'\n";
  config += `[features]\napps=false\nplugins=false\ncode_mode=false\nshell_tool=${includeTools}\nunified_exec=${includeTools}\n[agents]\nenabled=false\n[shell_environment_policy]\ninherit='none'\n`;
  config += '[shell_environment_policy.set]\n';
  for (const key of ['SystemRoot', 'WINDIR', 'PATH', 'PATHEXT', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP', 'COMSPEC', 'HOMEDRIVE', 'HOMEPATH']) {
    if (process.env[key]) config += `${JSON.stringify(key)}=${JSON.stringify(process.env[key])}\n`;
  }
  for (const endpoint of [a, b]) config += `[model_providers.${endpoint.name}]\nname='Mock ${endpoint.name}'\nbase_url='http://127.0.0.1:${endpoint.port}/v1'\nwire_api='responses'\nexperimental_bearer_token='fake-${endpoint.name}-only'\nsupports_websockets=false\nrequest_max_retries=0\nstream_max_retries=0\n`;
  fs.writeFileSync(path.join(home, 'config.toml'), config);
  return { home, workspace, a, b, config, async close() {
    for (const endpoint of [a, b]) { endpoint.server.closeAllConnections(); endpoint.server.close(); }
  } };
}

async function turn(session, prompt) {
  let timer;
  const complete = new Promise((resolve, reject) => {
    timer = setTimeout(() => reject(new Error('Turn timed out')), 45000);
    session.once('turnCompleted', resolve);
  });
  try {
    await session.send(prompt);
    const result = await complete;
    if (result.status !== 'completed') throw new Error('Turn failed: ' + JSON.stringify(result.error));
    return result;
  } finally { clearTimeout(timer); }
}

module.exports = { fixture, turn, lastUser };
