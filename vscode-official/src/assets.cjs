'use strict';
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');

async function ensure(context) {
  const root = context.extensionPath;
  if (!fs.existsSync(path.join(root, 'webview.tar.xz'))) return;
  const info = JSON.parse(fs.readFileSync(path.join(root, 'codexy-provenance.json'), 'utf8')).compressed_webview;
  try {
    const ready = JSON.parse(fs.readFileSync(path.join(root, 'codexy-assets.ready.json'), 'utf8'));
    if (ready.sha256 === info.sha256 && fs.existsSync(path.join(root, 'webview/index.html'))) return;
  } catch { /* First installation or interrupted preparation. */ }
  const python = vscode.workspace.getConfiguration('codexy').get('pythonPath');
  if (!python || !path.isAbsolute(python) || !fs.existsSync(python)) {
    throw new Error('请先在 VS Code 设置中配置 codexy.pythonPath，指向 Python 3.11 或以上版本。');
  }
  await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification,
    title: 'Codexy：正在准备首次启动的界面资源', cancellable: false }, progress => new Promise((resolve, reject) => {
    const child = spawn(python, ['-I', '-u', path.join(root, 'out/codexy-assets.py')], { windowsHide: true });
    const disposable = { dispose: () => { child.kill(); } };
    context.subscriptions.push(disposable);
    let pending = '', error = '', percentage = 0;
    child.stdout.on('data', data => {
      pending += data;
      const lines = pending.split('\n');
      pending = lines.pop();
      for (const line of lines) {
        try {
          const state = JSON.parse(line);
          const next = Math.min(100, Math.floor(state.files / info.files * 100));
          progress.report({ message: `${state.files} / ${info.files}`, increment: Math.max(0, next - percentage) });
          percentage = next;
        } catch { /* Ignore non-progress diagnostics. */ }
      }
    });
    child.stderr.on('data', data => { error = (error + data).slice(-1800); });
    child.once('error', reject);
    child.once('exit', code => {
      context.subscriptions.splice(context.subscriptions.indexOf(disposable), 1);
      if (code === 0) { progress.report({ message: '界面资源准备完成', increment: 100 - percentage }); resolve(); }
      else reject(new Error('界面资源准备失败：' + (error.trim() || `退出码 ${code}`)));
    });
  }));
}
module.exports = { ensure };
