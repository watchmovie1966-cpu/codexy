'use strict';
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { fixture, lastUser } = require('../../vscode-extension/tests/fixture');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const key = value => path.normalize(value).toLowerCase();
async function until(predicate, seconds = 120) {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) { if (await predicate()) return; await delay(120); }
  throw new Error('Project UI condition timed out');
}
function toolOutputText(value) {
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) return value.map(toolOutputText).join('\n');
  if (value?.text) return value.text;
  if (value?.content) return toolOutputText(value.content);
  return JSON.stringify(value);
}

exports.run = async () => {
  const root = process.env.CODEXY_E2E_ROOT;
  const project = path.resolve(__dirname, '../..');
  const f = await fixture(path.join(root, 'scenario'), true);
  const second = path.join(root, '第二项目 with spaces');
  const third = path.join(root, 'third project');
  fs.mkdirSync(second, { recursive: true });
  fs.mkdirSync(third, { recursive: true });
  fs.writeFileSync(path.join(second, 'AGENTS.md'), 'Project instruction marker: SECOND_PROJECT_RULE.\n');
  fs.writeFileSync(path.join(second, 'second-only-file.txt'), 'The second project file.\n');
  fs.writeFileSync(path.join(third, 'third-only-file.txt'), 'The third project file.\n');
  f.config = f.config.replace("approval_policy='on-request'", "approval_policy='never'")
    .replace("sandbox_mode='read-only'", "sandbox_mode='danger-full-access'")
    .replace('[features]\n', '[features]\ncode_mode_host=false\nenable_request_compression=false\n');
  fs.writeFileSync(path.join(f.home, 'config.toml'), f.config);
  const toolResults = new Map();
  f.a.setEvents(({ body, prompt, id, created, completed }) => {
    prompt = prompt.trim();
    if (!prompt.startsWith('PROJECT_CWD_PROBE_')) return null;
    const callId = 'cwd-' + prompt;
    const result = (body.input || []).find(item => item.type === 'function_call_output' && item.call_id === callId);
    if (!result) return [created, { type: 'response.output_item.done', item: { type: 'function_call',
      id: 'fc-' + callId, call_id: callId, name: 'exec_command',
      arguments: JSON.stringify({ cmd: '[Console]::OutputEncoding = [Text.UTF8Encoding]::new(); (Get-Location).Path', login: false,
        sandbox_permissions: 'use_default', yield_time_ms: 1000, max_output_tokens: 1000 }) } }, completed];
    toolResults.set(prompt, toolOutputText(result.output));
    return [created, { type: 'response.output_item.done', item: { type: 'message', role: 'assistant', id: 'm-' + id,
      content: [{ type: 'output_text', text: 'CWD_TOOL_COMPLETE_' + prompt }] } }, completed];
  });
  const report = { completed: false, checks: [], syntheticEndpointsOnly: true };
  const stage = value => {
    console.log('Project validation: ' + value);
    fs.writeFileSync(path.join(root, 'progress.json'), JSON.stringify({ stage: value, time: new Date().toISOString() }));
  };
  let api;
  async function cwdProbe(marker) {
    await api.probe({ type: 'send', text: marker });
    await until(async () => toolResults.has(marker) || (await api.probe()).buttons.some(item => /allow once/i.test(item.text || item.label || '')), 45);
    if (!toolResults.has(marker)) await api.probe({ type: 'click', pattern: '^Allow once$' });
    await until(() => toolResults.has(marker) && !api.inspect().active.length, 45);
  }
  try {
    const extension = vscode.extensions.getExtension(process.env.CODEXY_EXTENSION_ID || 'codexy-local.codexy');
    assert.ok(extension.packageJSON.contributes.views.explorer.some(item => item.id === 'codexy.projects'));
    api = await extension.activate();
    await vscode.commands.executeCommand('codexy.open');
    await api.ready();
    stage('create a chat in the Explorer project');
    await api.addProject(f.workspace);
    await api.newProjectChat(f.workspace);
    await until(async () => (await api.probe()).project?.title?.includes(f.workspace) && !(await api.probe()).project.disabled);
    await api.probe({ type: 'send', text: 'PROJECT_A_START' });
    await until(() => f.a.requests.some(item => lastUser(item.body).includes('PROJECT_A_START')));
    await until(() => api.inspect().views.some(item => item.threadId));
    const firstId = api.inspect().views.find(item => item.threadId).threadId;
    await until(() => !api.inspect().active.length);
    const layout = await api.probe();
    fs.writeFileSync(path.join(root, 'project-layout.json'), JSON.stringify(layout.project, null, 2));
    assert.match(layout.project.text, /^Project: /);
    assert.ok(layout.project.besideRunLocation && layout.project.sameRow, 'Project appears to the right of Work locally on the same row');
    report.checks.push('English Project label appears beside Work locally, leaving the composer text area clear');
    const first = (await api.request('thread/read', { threadId: firstId })).thread;
    assert.equal(key(first.cwd), key(f.workspace));
    report.firstThreadId = firstId;
    const documentId = (await api.probe()).documentIdentity;

    stage('choose a different project in the new-chat selector without changing Explorer');
    await api.addProject(second);
    await api.addProject(third);
    await vscode.commands.executeCommand('codexy.newChat');
    await until(async () => (await api.probe()).project && !(await api.probe()).project.disabled);
    await api.probe({ type: 'input', text: 'PROJECT_B_START' });
    await api.probe({ type: 'click', selector: '[data-codexy-project-picker]', pattern: 'Project' });
    await until(async () => (await api.probe()).options.some(item => item.text.includes('第二项目')));
    assert.equal((await api.probe()).project.menuPosition, 'fixed');
    assert.equal((await api.probe()).project.menuClipped, false, 'project menu is visible within the Webview');
    await api.probe({ type: 'click', selector: '.codexy-project-option', pattern: '第二项目' });
    await until(async () => (await api.probe()).project.title?.includes(second));
    assert.ok((await api.probe()).editables.some(item => item.visible && item.text.includes('PROJECT_B_START')), 'directory selection preserves the unsubmitted prompt');
    await api.probe({ type: 'send', text: 'PROJECT_B_START' });
    await until(() => api.inspect().views.some(item => item.threadId && item.threadId !== firstId));
    const secondId = api.inspect().views.find(item => item.threadId && item.threadId !== firstId).threadId;
    await until(() => f.a.requests.some(item => lastUser(item.body).includes('PROJECT_B_START')) && !api.inspect().active.length);
    const secondThread = (await api.request('thread/read', { threadId: secondId })).thread;
    assert.equal(key(secondThread.cwd), key(second));
    assert.ok(secondThread.projectId, 'new chat uses a persisted native backend project');
    assert.ok(JSON.stringify(f.a.requests.find(item => lastUser(item.body).includes('PROJECT_B_START')).body).includes('SECOND_PROJECT_RULE'), 'project instructions come from the selected directory');
    assert.equal(key(vscode.workspace.workspaceFolders[0].uri.fsPath), key(f.workspace), 'the Explorer root is unchanged');
    report.secondThreadId = secondId;
    report.checks.push('new conversation chooses a directory outside Explorer, preserving its draft and persisting native project membership');

    stage('verify a real tool command inherits the chosen cwd');
    await cwdProbe('PROJECT_CWD_PROBE_B');
    assert.ok(toolResults.get('PROJECT_CWD_PROBE_B').toLowerCase().includes(second.toLowerCase()), 'Get-Location runs in the selected project');
    report.actualToolDirectory = toolResults.get('PROJECT_CWD_PROBE_B');

    stage('verify old chats retain their own directory');
    await api.navigate(firstId);
    await until(async () => (await api.probe()).project.title?.includes(f.workspace) && (await api.probe()).project.disabled);
    await cwdProbe('PROJECT_CWD_PROBE_A');
    assert.ok(toolResults.get('PROJECT_CWD_PROBE_A').toLowerCase().includes(f.workspace.toLowerCase()));
    await api.navigate(secondId);
    await until(async () => (await api.probe()).project.title?.includes(second) && (await api.probe()).project.disabled);
    assert.equal(key((await api.request('thread/read', { threadId: secondId })).thread.cwd), key(second));
    assert.equal((await api.probe()).documentIdentity, documentId, 'changing project/chat does not reload the Webview document');
    report.checks.push('real exec_command uses each saved cwd; old chats remain fixed when navigating between projects');

    stage('verify file search uses the selected directory');
    await api.probe({ type: 'input', text: '@second-only' });
    await until(async () => (await api.probe()).text.includes('second-only-file.txt'), 30);
    await api.probe({ type: 'input', text: '' });
    report.checks.push('file mentions search the selected project outside Explorer, and project instructions load from that directory');

    stage('verify per-project history');
    const entries = await api.projectEntries();
    const entry = entries.find(item => key(item.cwd) === key(second));
    const history = await api.projectThreads(entry);
    assert.ok(history.data.some(item => item.id === secondId));
    assert.ok(!history.data.some(item => item.id === firstId));
    assert.equal(entries.filter(item => key(item.cwd) === key(second)).length, 1);
    assert.equal(key(api.inspect().selectedProject), key(second));
    report.checks.push('projects and their conversation lists are independent of the Explorer folder');
    report.completed = true;
    stage('passed');
  } catch (error) {
    if (api) {
      let view;
      try { view = await api.probe(); } catch { /* Keep the original failure. */ }
      fs.writeFileSync(path.join(root, 'failure-state.json'), JSON.stringify({ error: String(error), view, runtime: api.inspect(), toolResults: [...toolResults] }, null, 2));
    }
    throw error;
  } finally {
    if (api) await api.close();
    await f.close();
    fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2));
  }
};
