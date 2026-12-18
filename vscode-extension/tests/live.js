'use strict';
// Called by the local Python harness. Credentials arrive only over stdin and child env.
const fs = require('node:fs');
const path = require('node:path');
const { once } = require('node:events');
const { randomUUID } = require('node:crypto');
const { Session } = require('../src/session');

async function main() {
  let input = '';
  for await (const part of process.stdin) input += part;
  const data = JSON.parse(input);
  input = '';
  const runtime = JSON.parse(fs.readFileSync(path.join(__dirname, '../runtime-link.json'), 'utf8'));
  const report = { completed: false, model: data.model, phases: [], auth: 'memory-only external-token bridge; OAuth refresh excluded' };
  const session = new Session({ ...runtime, home: data.home, cwd: data.workspace, hasWorkspace: true,
    provider: 'openai', testMode: true, handleRequest: async () => { throw new Error('No interactive tools in validation'); },
    prepareClient: client => client.request('account/login/start', { type: 'chatgptAuthTokens', accessToken: data.accessToken, chatgptAccountId: data.accountId }) });
  try {
    await session.initialize();
    for (const provider of ['openai', data.provider, 'openai']) {
      if (session.provider !== provider) await session.switchProvider(provider);
      let timer;
      const completed = Promise.race([once(session, 'turnCompleted'), new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Turn timeout')), 180000); })]);
      const marker = 'CODEXY_VSCODE_' + randomUUID().replaceAll('-', '').slice(0, 12);
      try {
        await session.send(`Reply exactly ${marker}. Do not call tools.`);
        const [turn] = await completed;
        const sameId = !report.threadId || report.threadId === session.thread.id;
        report.threadId = session.thread.id;
        const reply = [...session.items.values()].filter(x => x.role === 'assistant').at(-1)?.text || '';
        const ok = turn.status === 'completed' && sameId && reply.includes(marker);
        report.phases.push({ provider: session.provider, sameId, status: turn.status, markerMatched: reply.includes(marker) });
        if (!ok) throw new Error('Live phase failed');
      } finally { clearTimeout(timer); }
    }
    report.completed = true;
  } catch (error) {
    report.failureClass = error.name;
    if (error.code) report.code = error.code;
  } finally {
    await session.close();
    fs.writeFileSync(path.join(data.root, 'report.json'), JSON.stringify(report, null, 2));
  }
  console.log(JSON.stringify(report));
  if (!report.completed) process.exitCode = 1;
}

main().catch(error => { console.log(JSON.stringify({ failureClass: error.name })); process.exitCode = 1; });
