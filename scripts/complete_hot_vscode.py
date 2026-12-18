"""Validate and install the hot-switch extension after the shared CLI runtime passes."""
from pathlib import Path
from datetime import datetime, timezone
import json
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / 'vscode-official'
sys.path.insert(0, str(HERE / 'scripts'))
from build import VERSION
STATUS = ROOT / 'logs/vscode-hot-status.json'
state = {'state': 'running', 'startedAt': datetime.now(timezone.utc).isoformat()}


def phase(name):
    state.update(phase=name, updatedAt=datetime.now(timezone.utc).isoformat())
    STATUS.write_text(json.dumps(state, indent=2) + '\n', encoding='utf-8')
    print(name, flush=True)


def run(command):
    subprocess.run(command, check=True)


def main():
    phase('waiting-for-shared-hot-runtime-validation')
    deadline = time.monotonic() + 7200
    while time.monotonic() < deadline:
        try:
            shared = json.loads((ROOT / 'logs/cli-control-finish-status.json').read_text(encoding='utf-8'))
        except json.JSONDecodeError:
            time.sleep(0.2)
            continue
        if shared['state'] == 'failed':
            raise RuntimeError('Shared hot runtime validation failed')
        if shared['state'] == 'completed' and shared.get('runtime', '').endswith('runtime-0.177.4-hot'):
            break
        time.sleep(2)
    else:
        raise TimeoutError('Shared runtime is not ready')
    phase('preparing-hot-extension')
    run([sys.executable, str(HERE / 'scripts/build.py'), '--dev'])
    phase('validating-live-interface-without-reloads')
    run([sys.executable, '-u', str(HERE / 'scripts/test_host.py'), '--controls', '--hot'])
    dev = json.loads((HERE / 'dist/gui-validation.json').read_text(encoding='utf-8'))
    if not all(dev.get(k) for k in ['backendProcessUnchanged', 'hostBridgeUnchanged', 'webviewDocumentUnchanged', 'chatHistoryStayedVisible', 'composerStayedMounted']):
        raise RuntimeError('Hot switch did not preserve the backend, host bridge and document')
    phase('building-vsix')
    run([sys.executable, str(HERE / 'scripts/build.py')])
    run([sys.executable, str(HERE / 'scripts/audit.py')])
    phase('installing-validated-extension')
    run(['node', str(HERE / 'scripts/enable_api.cjs')])
    info = json.loads((HERE / 'dist/package-info.json').read_text(encoding='utf-8'))
    run([shutil.which('code'), '--install-extension', info['vsix'], '--force'])
    phase('validating-installed-hot-extension')
    run([sys.executable, '-u', str(HERE / 'scripts/test_host.py'), '--controls', '--hot', '--installed'])
    installed = json.loads((HERE / 'dist/gui-validation.json').read_text(encoding='utf-8'))
    if not all(installed.get(k) for k in ['backendProcessUnchanged', 'hostBridgeUnchanged', 'webviewDocumentUnchanged', 'chatHistoryStayedVisible', 'composerStayedMounted']):
        raise RuntimeError('Installed extension did not preserve hot-switch identities')
    run([sys.executable, str(HERE / 'scripts/verify_install.py')])
    state.update(state='completed', version=VERSION, validationReport=installed['root'], vsix=info['vsix'])
    phase('completed')


if __name__ == '__main__':
    try:
        main()
    except BaseException as error:
        state.update(state='failed', error=str(error))
        phase('failed')
        raise
