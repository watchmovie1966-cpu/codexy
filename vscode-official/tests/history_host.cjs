'use strict';
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { fixture, lastUser } = require('../../vscode-extension/tests/fixture');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(predicate, seconds = 100) {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) { if (await predicate()) return; await delay(100); }
  throw new Error('Persistent chat history condition timed out');
}
exports.run = async () => {
  const root = process.env.CODEXY_E2E_ROOT;
  const f = await fixture(path.join(root, 'scenario'));
  f.config = f.config.replace("approval_policy='on-request'", "approval_policy='never'")
    .replace("sandbox_mode='read-only'", "sandbox_mode='danger-full-access'");
  fs.writeFileSync(path.join(f.home, 'config.toml'), f.config);
  let release;
  const hold = new Promise(resolve => { release = resolve; });
  f.a.setEvents(async ({ prompt }) => { if (prompt.trim() === 'HISTORY_RUNNING_A') await hold; return null; });
  const report = { completed: false, checks: [], syntheticEndpointsOnly: true };
  let api;
  const stage = name => {
    console.log('History validation: ' + name);
    fs.writeFileSync(path.join(root, 'progress.json'), JSON.stringify({ stage: name, time: new Date().toISOString() }));
  };
  try {
    const extension = vscode.extensions.getExtension(process.env.CODEXY_EXTENSION_ID);
    api = await extension.activate();
    assert.ok(extension.packageJSON.contributes.viewsContainers.panel.some(container => container.id === 'codexyHistoryPanel'));
    stage('wait for the original chat view before opening history surfaces');
    await vscode.commands.executeCommand('codexy.open');
    await api.ready();
    await until(async () => {
      try { return (await api.probe()).editables.some(item => item.visible); }
      catch (error) { if (/probe timed out/.test(error.message)) return false; throw error; }
    });
    stage('open history in a separate VS Code editor tab');
    await api.openHistoryEditor();
    await until(async () => (await api.probeHistory()).title === 'Chat history');
    const historyTabs = () => vscode.window.tabGroups.all.flatMap(group => group.tabs)
      .filter(tab => tab.input?.viewType?.includes('codexy.chatHistory'));
    assert.equal(historyTabs().length, 1);
    stage('open the same compact history beside Terminal in the bottom panel');
    await api.openHistoryPanel();
    await until(async () => (await api.probeHistoryPanel()).location === 'bottom');
    assert.equal((await api.probeHistory()).location, 'editor');
    await vscode.commands.executeCommand('codexy.open');
    await api.ready();
    stage('the chat area keeps its original layout and history menu');
    await until(async () => {
      try {
        const view = await api.probe();
        return view.editables.some(item => item.visible);
      }
      catch (error) { if (/probe timed out/.test(error.message)) return false; throw error; }
    });
    const documentId = (await api.probe()).documentIdentity;
    const backendPid = api.inspect().backendPid;
    assert.equal((await api.probe()).history.visible, false, 'there is no pinned history panel in the chat area');
    stage('open the original history popup');
    await api.probe({ type: 'click', pattern: 'Recent chats', pointer: true });
    fs.writeFileSync(path.join(root, 'history-menu.json'), JSON.stringify(await api.probe(), null, 2));
    stage('open the editor from the original history popup');
    await api.probe({ type: 'click', pattern: 'Open in editor' });
    assert.equal(historyTabs().length, 1, 'Open in editor reveals the existing tab rather than creating duplicates');
    await api.probe({ type: 'click', pattern: 'Recent chats', pointer: true });
    await api.probe({ type: 'click', pattern: 'Open in panel' });
    assert.equal((await api.probeHistoryPanel()).location, 'bottom');
    stage('start the first running conversation');
    await api.probe({ type: 'send', text: 'HISTORY_RUNNING_A' });
    await until(() => f.a.requests.some(item => lastUser(item.body).trim() === 'HISTORY_RUNNING_A'));
    await until(() => api.inspect().views.some(view => view.threadId));
    const firstId = api.inspect().views.find(view => view.threadId).threadId;
    stage('create a newer idle conversation while A is running');
    await vscode.commands.executeCommand('codexy.newChat');
    await until(() => api.inspect().views.every(view => !view.threadId));
    await api.probe({ type: 'send', text: 'HISTORY_IDLE_B' });
    await until(() => f.a.requests.some(item => lastUser(item.body).trim() === 'HISTORY_IDLE_B'));
    await until(() => api.inspect().views.some(view => view.threadId && view.threadId !== firstId));
    const secondId = api.inspect().views.find(view => view.threadId && view.threadId !== firstId).threadId;
    await until(() => !api.inspect().active.includes(secondId));
    let view;
    await until(async () => {
      view = await api.probeHistory();
      // Backend completion precedes the renderer clearing its pending-start
      // marker. Inspect a settled snapshot before asserting the running order.
      return view.rows.some(item => item.id === firstId && item.running)
        && view.rows.some(item => item.id === secondId && !item.running)
        && view.rows[0]?.id === firstId;
    });
    fs.writeFileSync(path.join(root, 'running-history.json'), JSON.stringify(view, null, 2));
    assert.equal(view.rows[0].id, firstId, 'an older running conversation stays above a newer completed one');
    assert.ok(view.rows[0].working);
    assert.ok(view.contentWidth <= 360 && view.headerHeight <= 40);
    assert.ok(view.rows.every(row => row.height <= 28), 'history uses compact single-line rows');
    let bottom;
    await until(async () => {
      bottom = await api.probeHistoryPanel();
      return bottom.rows[0]?.id === firstId && bottom.rows[0]?.running
        && bottom.rows.some(row => row.id === secondId && !row.running);
    });
    assert.equal(bottom.rows[0].id, firstId);
    assert.ok(bottom.contentWidth <= 360 && bottom.rows.every(row => row.height <= 28));
    report.checks.push('history is a separate editor tab; the original popup remains available and the chat area has no pinned list');
    stage('search in the editor without clearing the composer draft');
    await api.probe({ type: 'input', text: 'KEEP_HISTORY_DRAFT_B' });
    await until(async () => (await api.probeHistory()).rows.some(row => row.id === secondId && row.title.includes('HISTORY_IDLE_B')));
    await api.probeHistory({ type: 'search', text: 'HISTORY_IDLE_B' });
    await until(async () => {
      const rows = (await api.probeHistory()).rows;
      return rows.length === 1 && rows[0].id === secondId;
    });
    await api.probeHistory({ type: 'search', text: '' });
    assert.ok((await api.probe()).editables.some(item => item.visible && item.text.includes('KEEP_HISTORY_DRAFT_B')));
    await api.probeHistoryPanel({ type: 'refresh' });
    await delay(250);
    assert.ok((await api.probe()).composerFocused, 'background list updates do not steal composer focus');
    stage('open the running conversation from its editor row');
    await api.probeHistory({ type: 'open', threadId: firstId });
    await until(async () => (await api.probeHistory()).current === firstId && api.inspect().views.some(view => view.threadId === firstId));
    await api.probeHistoryPanel({ type: 'open', threadId: secondId });
    await until(() => api.inspect().views.some(view => view.threadId === secondId));
    await api.probeHistoryPanel({ type: 'open', threadId: firstId });
    await until(async () => (await api.probeHistoryPanel()).current === firstId && api.inspect().views.some(view => view.threadId === firstId));
    assert.ok(api.inspect().active.includes(firstId));
    assert.equal(historyTabs().length, 1);
    await api.probe({ type: 'input', text: 'KEEP_HISTORY_DRAFT_A' });
    stage('editor status keeps updating while the Codexy sidebar is hidden');
    await vscode.commands.executeCommand('workbench.action.closeAuxiliaryBar');
    if (api.inspect().views.some(view => view.role === 'sidebar' && view.visible)) await vscode.commands.executeCommand('workbench.action.closeSidebar');
    await until(() => api.inspect().views.filter(view => view.role === 'sidebar').every(view => !view.visible));
    release();
    await until(() => !api.inspect().active.includes(firstId));
    await until(async () => !(await api.probeHistory()).rows.find(item => item.id === firstId)?.running);
    await until(async () => !(await api.probeHistoryPanel()).rows.find(item => item.id === firstId)?.running);
    assert.equal((await api.probeHistory()).rows.find(item => item.id === firstId).working, false);
    await vscode.commands.executeCommand('codexy.openSidebar');
    view = await api.probe();
    assert.ok(view.editables.some(item => item.visible && item.text.includes('KEEP_HISTORY_DRAFT_A')));
    assert.equal(view.documentIdentity, documentId);
    assert.equal(api.inspect().backendPid, backendPid);
    assert.equal(view.history.visible, false);
    report.checks.push('running rows stay first; clicking opens the same conversation and editor status updates with the sidebar hidden');
    report.checks.push('search and live updates preserve the chat draft, Webview and backend');
    report.checks.push('editor and bottom panel share live state and open the same conversations using rows no taller than 28px and content no wider than 360px');
    report.completed = true;
    report.runningThreadId = firstId;
    report.idleThreadId = secondId;
    stage('passed');
  } catch (error) {
    let view;
    if (api) { try { view = await api.probe(); } catch {} }
    let editor;
    if (api) { try { editor = await api.probeHistory(); } catch {} }
    fs.writeFileSync(path.join(root, 'failure-state.json'), JSON.stringify({ error: String(error), view, editor, runtime: api?.inspect() }, null, 2));
    throw error;
  } finally {
    release();
    if (api) await api.close();
    await f.close();
    fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2));
  }
};
