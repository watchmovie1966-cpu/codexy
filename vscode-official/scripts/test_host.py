from pathlib import Path
from datetime import datetime, timezone
import json
import os
import subprocess
import sys

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'vscode-extension/server'))
from runner import ProcessJob
from build import STAGE, VERSION
sys.path.insert(0, str(ROOT / 'scripts'))
from dev_env import runtime_root, code_executable

def main():
    public_namespace = sys.argv[sys.argv.index('--namespace') + 1] if '--namespace' in sys.argv else 'aiself'
    public_release = HERE / '.release' / public_namespace if public_namespace != 'agentself' else HERE / '.release'
    installed = '--installed' in sys.argv
    installed_extensions = Path.home() / '.vscode/extensions'
    codexy = installed_extensions / f'codexy-local.codexy-{VERSION}' if installed else STAGE
    if '--public' in sys.argv:
        codexy = Path(json.loads((public_release / 'package-info.json').read_text(encoding='utf-8'))['stage'])
    manifest = json.loads((codexy / 'package.json').read_text(encoding='utf-8'))
    extension_id = manifest['publisher'] + '.' + manifest['name']
    runtime_paths = {'python': sys.executable}
    shortcut = ROOT / 'shortcut-install.json'
    if shortcut.exists():
        runtime_paths.update(json.loads(shortcut.read_text(encoding='utf-8')))
    target_runtime = runtime_root()
    if '--runtime' in sys.argv:
        target_runtime = Path(sys.argv[sys.argv.index('--runtime') + 1]).resolve()
    root = ROOT / '.validation' / ('official-ui-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    profile = root / 'profile'
    home = root / 'scenario/home'
    workspace = root / 'scenario/workspace'
    for folder in [profile / 'User', home, workspace, root / 'extensions']:
        folder.mkdir(parents=True, exist_ok=True)
    (profile / 'User/settings.json').write_text(json.dumps({'telemetry.telemetryLevel': 'off', 'update.mode': 'none',
        'extensions.autoUpdate': False, 'extensions.ignoreRecommendations': True, 'workbench.startupEditor': 'none',
        'security.workspace.trust.enabled': False, 'chat.disableAIFeatures': True, 'codexy.codexHome': str(home),
        'codexy.backendPath': str(target_runtime / 'bin/codex-app-server.exe'),
        'codexy.pythonPath': runtime_paths['python'], 'codexy.cliExecutable': str(target_runtime / 'bin/codex.exe'),
        'codexWorkspaceChats.autoRefreshSeconds': 0, 'codexWorkspaceChats.codexExecutable': str(target_runtime / 'bin/codex.exe')}), encoding='utf-8')
    env = os.environ.copy()
    env.pop('ELECTRON_RUN_AS_NODE', None)
    env.update(CODEXY_TEST_MODE='1', CODEXY_E2E_ROOT=str(root), CODEX_HOME=str(home), NO_PROXY='localhost,127.0.0.1,::1',
        CODEXY_EXTENSION_ID=extension_id,
        CODEXY_TEST_MODEL='gpt-6.3-astra',
        CODEXY_PROCESS_PROBE_PYTHON=sys.executable,
        CODEXY_HOT_TEST='1' if '--hot' in sys.argv else '0',
        CODEX_APP_SERVER_MANAGED_CONFIG_PATH=str(home / 'managed_config.toml'))
    env['CODEXY_TEST_RUNTIME'] = str(target_runtime)
    if '--cli-package' in sys.argv:
        env['CODEXY_TEST_CLI_PACKAGE'] = str(Path(sys.argv[sys.argv.index('--cli-package') + 1]).resolve())
    if '--cli-cache' in sys.argv:
        env['CODEXY_TEST_RUNTIME_CACHE'] = str(Path(sys.argv[sys.argv.index('--cli-cache') + 1]).resolve())
    if any(flag in sys.argv for flag in ['--controls', '--projects', '--handoff', '--history', '--openai-headers']):
        for key in ['OPENAI_API_KEY', 'OPENAI_BASE_URL', 'CODEX_API_KEY', 'CHATGPT_ACCESS_TOKEN']:
            env.pop(key, None)
    test_file = HERE / ('tests/history_host.cjs' if '--history' in sys.argv else 'tests/handoff_host.cjs' if '--handoff' in sys.argv else 'tests/project_host.cjs' if '--projects' in sys.argv else 'tests/control_host.cjs' if '--controls' in sys.argv else 'tests/host.cjs')
    if '--openai-headers' in sys.argv:
        test_file = HERE / 'tests/openai_headers_host.cjs'
    args = [str(code_executable()), '--user-data-dir', str(profile), '--extensions-dir', str(root / 'extensions'),
        '--extensionDevelopmentPath', str(codexy), '--extensionTestsPath', str(test_file),
        '--enable-proposed-api', extension_id, '--disable-extensions', '--disable-gpu', '--skip-welcome', '--skip-release-notes',
        '--disable-workspace-trust', str(workspace)]
    if '--coexist' in sys.argv:
        official = next(p.parent for p in (Path.home() / '.vscode/extensions').glob('openai.chatgpt-*/package.json'))
        args.extend(['--extensionDevelopmentPath', str(official)])
        env['CODEXY_COEXIST_TEST'] = '1'
    if '--reasoning' in sys.argv:
        env['CODEXY_REASONING_TEST'] = '1'
    if '--ultra' in sys.argv:
        env['CODEXY_ULTRA_TEST'] = '1'
    if '--workspace-chats' in sys.argv:
        chats = installed_extensions / 'agentself.codex-workspace-chats-2.6.20' if installed else ROOT.parent / 'codex-workspace-chats-2.6.10-build'
        args.extend(['--extensionDevelopmentPath', str(chats)])
        env['CODEXY_WORKSPACE_CHATS_TEST'] = '1'
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    print('Official UI test: ' + str(root), flush=True)
    with (root / 'host.log').open('w', encoding='utf-8') as log:
        job = ProcessJob()
        try:
            child = subprocess.Popen(args, env=env, stdout=log, stderr=subprocess.STDOUT, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
            job.add(child)
            status = child.wait(timeout=900 if '--public' in sys.argv else 360)
        finally:
            job.close()
    report_path = root / 'report.json'
    report = json.loads(report_path.read_text(encoding='utf-8')) if report_path.exists() else {}
    print(json.dumps({'exit_code': status, 'report': report, 'root': str(root)}), flush=True)
    if status or not report.get('completed'):
        print((root / 'host.log').read_text(encoding='utf-8', errors='replace')[-12000:])
        raise SystemExit(1)
    provenance = json.loads((codexy / 'codexy-provenance.json').read_text(encoding='utf-8'))
    receipt = {**report, 'root': str(root), 'codexyVersion': VERSION,
        'extensionId': extension_id, 'sourceVersion': provenance['upstream_version'], 'installedFilesUsed': installed}
    receipt_root = public_release if '--public' in sys.argv else HERE / 'dist'
    receipt_root.mkdir(exist_ok=True)
    (receipt_root / 'gui-validation.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    if '--openai-headers' in sys.argv:
        (receipt_root / 'openai-headers-validation.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    if '--handoff' in sys.argv:
        (receipt_root / 'handoff-validation.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')

if __name__ == '__main__':
    main()
