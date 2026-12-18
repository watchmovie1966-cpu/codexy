"""Exercise the installed npm command through an actual Windows terminal."""
from pathlib import Path
from datetime import datetime, timezone
import argparse
import json
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from validate_launcher import Endpoint, terminal_phase
from validate_live import RpcClient


def last_user(request):
    users = [item for item in request['body'].get('input', []) if item.get('role') == 'user']
    return ''.join(part.get('text', '') for part in users[-1].get('content', [])) if users else ''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, required=True)
    args = parser.parse_args()
    installed = args.prefix / 'node_modules/@agentself/codexy'
    run = ROOT / '.validation' / ('npm-cli-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    home = run / 'home'
    workspace = run / 'workspace with spaces'
    home.mkdir(parents=True)
    workspace.mkdir()
    endpoints = [Endpoint('a'), Endpoint('b')]
    config = ("model='gpt-6.3-astra'\nmodel_provider='a'\ncli_auth_credentials_store='ephemeral'\n"
        "approval_policy='on-request'\nsandbox_mode='read-only'\nweb_search='disabled'\n"
        "[tui]\nscreen_reader_detection_done=true\n"
        "[features]\napps=false\nplugins=false\nshell_tool=false\nunified_exec=false\ncode_mode=false\n"
        "[agents]\nenabled=false\n"
        f"[projects.{json.dumps(str(workspace))}]\ntrust_level='trusted'\n")
    for endpoint in endpoints:
        config += (f"[model_providers.{endpoint.name}]\nname='Mock {endpoint.name}'\n"
            f"base_url='http://127.0.0.1:{endpoint.server_port}/v1'\nwire_api='responses'\n"
            f"experimental_bearer_token='fake-{endpoint.name}-only'\nsupports_websockets=false\n"
            "request_max_retries=0\nstream_max_retries=0\n")
    (home / 'config.toml').write_text(config, encoding='utf-8')
    env = {**os.environ, 'CODEX_HOME': str(home), 'NO_PROXY': 'localhost,127.0.0.1,::1', 'TERM': 'xterm-256color',
        'CODEXY_RUNTIME_CACHE': str(run / 'runtime-cache'),
        'CODEX_APP_SERVER_MANAGED_CONFIG_PATH': str(home / 'managed_config.toml')}
    runtime = subprocess.check_output(['node', '-e', "process.stdout.write(require(process.argv[1]).runtimeRoot())",
        str(installed / 'lib/runtime.cjs')], env=env, text=True, encoding='utf-8').strip()
    binary = Path(runtime) / 'bin/codex-app-server.exe'
    report = {'completed': False, 'phases': [], 'installedPackage': str(installed)}
    try:
        version = subprocess.check_output(['node', str(installed / 'bin/codexy.cjs'), '--version'],
            env=env, text=True, encoding='utf-8').strip()
        base_version = json.loads((installed / 'provenance.json').read_text(encoding='utf-8'))['baseVersion']
        assert version == 'codex-cli ' + base_version
        report['cliVersion'] = version
        client = RpcClient(binary, home, env)
        try:
            client.initialize()
            thread_id = client.request('thread/start', {'modelProvider': 'a', 'cwd': str(workspace)})['thread']['id']
            client.turn(thread_id, 'SEED_CONTEXT')
            report['threadId'] = thread_id
        finally:
            client.close()
        powershell = str(Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe')
        command = [powershell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(args.prefix / 'codexy.ps1')]
        for endpoint in [endpoints[1], endpoints[0]]:
            marker = 'NPM_HOP_' + endpoint.name.upper()
            print('Installed npm command phase ' + endpoint.name, flush=True)
            terminal_phase([*command, 'resume', thread_id, '-c', 'model_provider=' + endpoint.name,
                '--no-alt-screen', marker], env, workspace, endpoint, 'MOCK_' + endpoint.name.upper())
            client = RpcClient(binary, home, env)
            try:
                client.initialize()
                thread = client.request('thread/read', {'threadId': thread_id, 'includeTurns': True})['thread']
                assert thread['id'] == thread_id and thread['modelProvider'] == endpoint.name
            finally:
                client.close()
            requests = [request for request in endpoint.requests if last_user(request) == marker]
            assert len(requests) == 1
            assert requests[0]['body']['model'] == 'gpt-6.3-astra'
            assert 'SEED_CONTEXT' in json.dumps(requests[0]['body']['input'])
            assert all(request['auth'] == 'Bearer fake-' + endpoint.name + '-only' for request in endpoint.requests)
            report['phases'].append({'provider': endpoint.name, 'sameId': True, 'providerPersisted': True})
        assert 'NPM_HOP_B' in json.dumps(endpoints[0].requests[-1]['body']['input'])
        assert (home / 'config.toml').read_text(encoding='utf-8') == config
        report.update(completed=True, historyPreserved=True, authIsolation=True, configUnchanged=True)
        print('Installed npm command provider round trip passed.', flush=True)
    finally:
        (run / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        for endpoint in endpoints:
            endpoint.shutdown()
        print(run, flush=True)


if __name__ == '__main__':
    main()
