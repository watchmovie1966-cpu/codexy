'use strict';
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { fixture, lastUser } = require(path.join(process.env.CODEXY_PROJECT_ROOT, 'vscode-extension/tests/fixture.js'));
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(test, seconds = 90) {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) { if (await test()) return; await delay(100); }
  throw new Error('VS Code terminal paste condition timed out');
}
exports.run = async () => {
  const root = process.env.CODEXY_PASTE_TEST_ROOT;
  const project = process.env.CODEXY_PROJECT_ROOT;
  const runtime = process.env.CODEXY_TEST_RUNTIME;
  const cliPackage = process.env.CODEXY_TEST_CLI_PACKAGE || path.join(project, 'npm-cli');
  const report = { completed: false, package: cliPackage, cases: [], syntheticServicesOnly: true };
  const clipboard = await vscode.env.clipboard.readText();
  const payload = '中文第一行 CODEXY_PASTE_LINE_1\r\n第二行 CODEXY_PASTE_LINE_2\r\nthird line CODEXY_PASTE_LINE_3';
  try {
    for (const enabled of process.env.CODEXY_PASTE_FIXED_ONLY === '1' ? [true] : [false, true]) {
      const name = enabled ? 'win32-enabled' : 'win32-disabled';
      const f = await fixture(path.join(root, name));
      const modelRequests = () => f.a.requests.filter(entry => !lastUser(entry.body).startsWith('Generate a concise, single-line task title'));
      let terminal, transcript = '', subscription;
      const scenario = { name, enableWin32InputMode: enabled };
      report.cases.push(scenario);
      try {
        let config = f.config.replace("model='gpt-5.4'", "model='gpt-6.3-astra'")
          .replace("approval_policy='on-request'", "approval_policy='never'")
          .replace("sandbox_mode='read-only'", "sandbox_mode='danger-full-access'")
          .replace('[features]\n', '[features]\nenable_request_compression=false\n');
        config = `model_catalog_json=${JSON.stringify(path.join(project, 'codex-0.177.4/codex-rs/models-manager/models.json'))}\n` + config;
        config += `\n[tui]\nscreen_reader_detection_done=true\n[projects.${JSON.stringify(f.workspace)}]\ntrust_level='trusted'\n`;
        fs.writeFileSync(path.join(f.home, 'config.toml'), config);
        const env = { ...process.env, CODEX_HOME: f.home, CODEXY_RUNTIME_ROOT: runtime,
          CODEX_APP_SERVER_MANAGED_CONFIG_PATH: path.join(f.home, 'managed_config.toml') };
        for (const key of ['OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENAI_BASE_URL', 'CHATGPT_ACCESS_TOKEN']) delete env[key];
        const program = `import sys,json,os\nsys.path.insert(0,sys.argv[1])\nfrom validate_live import RpcClient\nfrom pathlib import Path\nc=RpcClient(Path(sys.argv[2]),Path(sys.argv[3]),os.environ.copy())\ntry:\n c.initialize()\n t=c.request('thread/start',{'modelProvider':'a','cwd':sys.argv[4]})['thread']['id']\n c.turn(t,'CODEXY_PASTE_BASELINE')\n print(json.dumps({'id':t}))\nfinally:\n c.close()\n`;
        const child = spawn(process.env.CODEXY_PROCESS_PROBE_PYTHON, ['-u', '-c', program, path.join(project, 'scripts'),
          path.join(runtime, 'bin/codex-app-server.exe'), f.home, f.workspace], { env, windowsHide: true });
        let output = '', error = '';
        child.stdout.on('data', data => { output += data; }); child.stderr.on('data', data => { error += data; });
        assert.equal((await once(child, 'exit'))[0], 0, error);
        const id = JSON.parse(output.trim()).id;
        scenario.threadId = id;
        await vscode.workspace.getConfiguration('terminal.integrated').update('enableWin32InputMode', false, vscode.ConfigurationTarget.Global);
        if (enabled) {
          const settings = path.join(root, 'profile/User/settings.json');
          const fixer = spawn(process.env.CODEXY_NODE_EXE, [path.join(cliPackage, 'bin/codexy.cjs'), 'fix-terminal', '--settings', settings], { env, windowsHide: true });
          let message = '', error = '';
          fixer.stdout.on('data', data => { message += data; }); fixer.stderr.on('data', data => { error += data; });
          assert.equal((await once(fixer, 'exit'))[0], 0, error);
          assert.match(message, /enabled reliable multiline paste/);
          await until(() => vscode.workspace.getConfiguration('terminal.integrated').get('enableWin32InputMode') === true, 15);
          scenario.fixCommandApplied = true;
        }
        subscription = vscode.window.onDidWriteTerminalData(event => { if (event.terminal === terminal) transcript += event.data; });
        terminal = vscode.window.createTerminal({ name: 'Codexy paste ' + name,
          shellPath: process.env.CODEXY_NODE_EXE, shellArgs: [path.join(cliPackage, 'bin/codexy.cjs'), 'resume', id, '--no-alt-screen'],
          cwd: f.workspace, env: { ...env, OPENAI_API_KEY: null, CODEX_API_KEY: null, OPENAI_BASE_URL: null, CHATGPT_ACCESS_TOKEN: null } });
        terminal.show();
        await until(() => transcript.includes('CODEXY_PASTE_BASELINE'));
        await delay(800);
        terminal.show(false);
        await until(() => vscode.window.activeTerminal === terminal, 10);
        await vscode.commands.executeCommand('workbench.action.terminal.focus');
        await delay(500);
        terminal.sendText('CODEXY_INPUT_READY', false);
        await until(() => transcript.includes('CODEXY_INPUT_READY'), 10);
        terminal.sendText('\x15', false);
        await delay(300);
        const baseline = modelRequests().length;
        await vscode.env.clipboard.writeText(payload);
        scenario.clipboardAvailable = await vscode.env.clipboard.readText() === payload;
        if (scenario.clipboardAvailable) {
          scenario.inputMethod = 'native clipboard paste command';
          await vscode.commands.executeCommand('workbench.action.terminal.paste');
        } else {
          // An unattended/locked Windows desktop can reject clipboard writes.
          // Exercise the same framed terminal byte stream and report that limit.
          scenario.inputMethod = 'framed terminal input; system clipboard unavailable';
          terminal.sendText('\x1b[200~' + payload + '\x1b[201~', false);
        }
        await delay(2000);
        scenario.requestsBeforeExplicitEnter = modelRequests().length - baseline;
        scenario.pasteStayedInComposer = scenario.requestsBeforeExplicitEnter === 0;
        if (scenario.pasteStayedInComposer) {
          terminal.sendText('\r', false);
          await until(() => modelRequests().length > baseline, 20);
          const prompt = lastUser(modelRequests().at(-1).body);
          scenario.submittedText = prompt;
          scenario.multilinePreserved = prompt === payload.replace(/\r\n/g, '\n');
          scenario.singleSubmission = modelRequests().length === baseline + 1;
          await delay(800);
          const pacedBaseline = modelRequests().length;
          const pacedText = 'delayed first line\n第二行 delayed\nlast line delayed';
          for (const chunk of ['\x1b[200~delayed first line', '\r第二行 delayed', '\rlast line delayed', '\x1b[201~']) {
            await vscode.commands.executeCommand('workbench.action.terminal.sendSequence', { text: chunk });
            await delay(250);
          }
          await delay(1200);
          scenario.pacedRequestsBeforeExplicitEnter = modelRequests().length - pacedBaseline;
          scenario.framedPasteStayedInComposer = scenario.pacedRequestsBeforeExplicitEnter === 0;
          if (scenario.framedPasteStayedInComposer) {
            await vscode.commands.executeCommand('workbench.action.terminal.sendSequence', { text: '\r' });
            await until(() => modelRequests().length > pacedBaseline, 20);
            scenario.pacedSubmittedText = lastUser(modelRequests().at(-1).body);
            scenario.pacedMultilinePreserved = scenario.pacedSubmittedText === pacedText;
          } else scenario.pacedAutomaticPrompts = modelRequests().slice(pacedBaseline).map(entry => lastUser(entry.body));
        } else {
          scenario.automaticPrompts = modelRequests().slice(baseline).map(entry => lastUser(entry.body));
        }
        fs.writeFileSync(path.join(root, name + '.terminal.txt'), transcript);
        fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2));
      } catch (error) {
        scenario.error = String(error);
        fs.writeFileSync(path.join(root, name + '.terminal.txt'), transcript);
        throw error;
      } finally { terminal?.dispose(); subscription?.dispose(); await f.close(); }
    }
    const fixed = report.cases.find(test => test.enableWin32InputMode);
    assert.equal(fixed.pasteStayedInComposer, true);
    assert.equal(fixed.multilinePreserved, true);
    assert.equal(fixed.singleSubmission, true);
    assert.equal(fixed.framedPasteStayedInComposer, true);
    assert.equal(fixed.pacedMultilinePreserved, true);
    report.completed = true;
  } finally {
    if (await vscode.env.clipboard.readText() === payload) await vscode.env.clipboard.writeText(clipboard);
    fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(report, null, 2));
  }
};
