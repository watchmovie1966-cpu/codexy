'use strict';
const vscode = require('vscode');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { fixture } = require('../../vscode-extension/tests/fixture');

exports.run = async () => {
  const root = process.env.CODEXY_E2E_ROOT;
  const f = await fixture(path.join(root, 'scenario'));
  const file = path.join(f.home, 'codexy.toml');
  const content = '[model_providers.openai.http_headers]\nversion="configured-vscode-version"\n';
  fs.writeFileSync(file, content);
  const report = { completed: false, checks: [], syntheticEndpointsOnly: true };
  let api;
  try {
    const extension = vscode.extensions.getExtension(process.env.CODEXY_EXTENSION_ID);
    api = await extension.activate();
    assert.equal(extension.packageJSON.version, '0.12.0');
    await vscode.commands.executeCommand('codexy.configureOpenAI');
    assert.equal(path.resolve(vscode.window.activeTextEditor.document.uri.fsPath).toLowerCase(), path.resolve(file).toLowerCase());
    assert.equal(fs.readFileSync(file, 'utf8'), content);
    report.checks.push('the OpenAI configuration command opens the dedicated file and preserves existing settings');
    await vscode.commands.executeCommand('codexy.open');
    await api.ready();
    const configured = await api.request('config/read', { includeLayers: false });
    assert.equal(configured.config.model_providers.openai.http_headers.version, 'configured-vscode-version');
    const providers = await api.request('modelProvider/list', {});
    assert.ok(providers.data.some(provider => provider.id === 'openai'));
    assert.ok(!providers.data.some(provider => provider.id === 'openai-compat'));
    report.checks.push('the real VS Code backend applies the original openai header configuration without a compatibility provider');
    assert.equal(fs.readFileSync(path.join(f.home, 'config.toml'), 'utf8'), f.config);
    report.checks.push('shared Codex configuration remains byte-identical');
    report.completed = true;
  } finally {
    try { await api?.close(); }
    finally { await f.close(); fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2)); }
  }
};
