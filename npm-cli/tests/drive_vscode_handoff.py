"""Drive /vscode through a real Windows terminal while a VS Code test host receives it."""
from pathlib import Path
import json
import os
import sys
import time
import psutil
import subprocess
import hashlib

from validate_controls import Terminal

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from validate_live import RpcClient


def main():
    run, home, workspace, runtime = map(Path, sys.argv[1:5])
    env = {name: value for name, value in os.environ.items() if name not in [
        'OPENAI_API_KEY', 'OPENAI_BASE_URL', 'CODEX_API_KEY', 'CHATGPT_ACCESS_TOKEN',
        'CODEXY_CONTROL_ADDR', 'CODEXY_CONTROL_TOKEN', 'CODEXY_LOCAL_RPC_TOKEN']}
    env.update(CODEX_HOME=str(home), CODEXY_RUNTIME_ROOT=str(runtime), TERM='xterm-256color')
    report = {'completed': False}
    package = Path(env.get('CODEXY_TEST_CLI_PACKAGE', str(ROOT / 'npm-cli')))
    if 'CODEXY_TEST_CLI_PACKAGE' in env:
        env.pop('CODEXY_RUNTIME_ROOT', None)
        env['CODEXY_RUNTIME_CACHE'] = env.get('CODEXY_TEST_RUNTIME_CACHE') or str(run / 'cli-runtime-cache')
        assembled = Path(subprocess.check_output(['node', '-e', 'process.stdout.write(require(process.argv[1]).runtimeRoot())',
            str(package / 'lib/runtime.cjs')], env=env, text=True).strip())
        for name in ['codex.exe', 'codex-app-server.exe', 'exec-server.exe']:
            with (assembled / 'bin' / name).open('rb') as actual, (runtime / 'bin' / name).open('rb') as expected:
                assert hashlib.file_digest(actual, 'sha256').digest() == hashlib.file_digest(expected, 'sha256').digest()
        report.update(packagedRuntimeAssembled=True, package=str(package))
    terminal = None
    try:
        client = RpcClient(runtime / 'bin/codex-app-server.exe', home, env)
        try:
            client.initialize()
            thread_id = client.request('thread/start', {'modelProvider': 'a', 'cwd': str(workspace)})['thread']['id']
            client.turn(thread_id, 'CLI_HANDOFF_HISTORY')
        finally:
            client.close()
        report['threadId'] = thread_id
        (run / 'cli-thread.json').write_text(json.dumps({'threadId': thread_id}), encoding='utf-8')
        terminal = Terminal(['node', str(package / 'bin/codexy.cjs'), 'resume', thread_id, '--no-alt-screen'], env, workspace, run)
        terminal.wait(lambda: 'CLI_HANDOFF_HISTORY' in terminal.plain())
        identities = terminal.identities()
        terminal.send('HOLD_HANDOFF')
        terminal.wait(lambda: (run / 'model-held.json').exists())
        terminal.send('/vscode')
        terminal.wait(lambda: 'VS Code handoff queued.' in terminal.plain())
        (run / 'handoff-queued.json').write_text(json.dumps({'threadId': thread_id}), encoding='utf-8')
        terminal.wait(lambda: 'continued the same conversation in VS Code.' in terminal.plain(), 180)
        deadline = time.monotonic() + 10
        while terminal.process.isalive() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not terminal.process.isalive(), 'CLI handoff did not release its terminal'
        assert all(not psutil.pid_exists(pid) for pids in identities.values() for pid in pids), 'CLI backend still owns the transferred thread'
        report.update(completed=True, sourceProcessesStopped=True, queuedUntilReplyCompleted=True)
    finally:
        if terminal:
            terminal.close()
        (run / 'cli-handoff-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
