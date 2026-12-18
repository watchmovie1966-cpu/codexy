"""Compare native VS Code clipboard pastes into Codexy with Win32 key reports off/on."""
from pathlib import Path
from datetime import datetime, timezone
import json
import argparse
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'vscode-extension/server'))
from runner import ProcessJob
sys.path.insert(0, str(ROOT / 'scripts'))
from dev_env import runtime_root, code_executable


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path)
    parser.add_argument('--fixed-only', action='store_true')
    options = parser.parse_args()
    run = ROOT / '.validation' / ('vscode-terminal-paste-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    profile = run / 'profile'
    extension = run / 'probe-extension'
    for directory in [profile / 'User', extension, run / 'extensions', run / 'workspace']:
        directory.mkdir(parents=True)
    (extension / 'package.json').write_text(json.dumps({
        'name': 'codexy-terminal-paste-probe', 'publisher': 'codexy-test', 'version': '0.0.1',
        'engines': {'vscode': '^1.96.0'}, 'main': './extension.cjs',
        'enabledApiProposals': ['terminalDataWriteEvent'],
    }), encoding='utf-8')
    (extension / 'extension.cjs').write_text('exports.activate = () => {};\n', encoding='utf-8')
    shutil.copyfile(Path(__file__).with_name('vscode_paste_host.cjs'), extension / 'test.cjs')
    settings = {'telemetry.telemetryLevel': 'off', 'update.mode': 'none', 'extensions.autoUpdate': False,
        'extensions.ignoreRecommendations': True, 'workbench.startupEditor': 'none', 'security.workspace.trust.enabled': False,
        'chat.disableAIFeatures': True, 'editor.accessibilitySupport': 'off',
        'terminal.integrated.enableKittyKeyboardProtocol': False, 'terminal.integrated.ignoreBracketedPasteMode': False,
        'terminal.integrated.enableMultiLinePasteWarning': 'never', 'terminal.integrated.enablePersistentSessions': False}
    (profile / 'User/settings.json').write_text(json.dumps(settings), encoding='utf-8')
    env = os.environ.copy()
    env.pop('ELECTRON_RUN_AS_NODE', None)
    env.update(CODEXY_PASTE_TEST_ROOT=str(run), CODEXY_PROJECT_ROOT=str(ROOT), CODEXY_NODE_EXE=shutil.which('node'),
        CODEXY_PROCESS_PROBE_PYTHON=sys.executable,
        CODEXY_TEST_RUNTIME=str(runtime_root()))
    if options.package:
        env['CODEXY_TEST_CLI_PACKAGE'] = str(options.package.resolve(strict=True))
    if options.fixed_only:
        env['CODEXY_PASTE_FIXED_ONLY'] = '1'
    code = code_executable()
    args = [str(code), '--user-data-dir', str(profile), '--extensions-dir', str(run / 'extensions'),
        '--extensionDevelopmentPath', str(extension), '--extensionTestsPath', str(extension / 'test.cjs'),
        '--enable-proposed-api', 'codexy-test.codexy-terminal-paste-probe', '--disable-extensions', '--disable-gpu',
        '--skip-welcome', '--skip-release-notes', '--disable-workspace-trust', str(run / 'workspace')]
    print('Native VS Code terminal test: ' + str(run), flush=True)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    with (run / 'host.log').open('w', encoding='utf-8') as log:
        job = ProcessJob()
        try:
            child = subprocess.Popen(args, env=env, stdout=log, stderr=subprocess.STDOUT,
                startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
            job.add(child)
            status = child.wait(timeout=300)
        finally:
            job.close()
    report = json.loads((run / 'report.json').read_text(encoding='utf-8')) if (run / 'report.json').exists() else {}
    print(json.dumps({'exit': status, 'root': str(run), 'report': report}, ensure_ascii=False), flush=True)
    if status or not report.get('completed'):
        print((run / 'host.log').read_text(encoding='utf-8', errors='replace')[-8000:])
        raise SystemExit(1)


if __name__ == '__main__':
    main()
