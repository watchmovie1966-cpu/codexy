"""Check the reload API rejects active answers and bad credentials without a restart."""
from pathlib import Path
from datetime import datetime, timezone
import argparse
import json
import os
import sys
import time

from validate_controls import Endpoint, auth, write_auth

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from validate_live import RpcClient, ValidationError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    args = parser.parse_args()
    run = ROOT / '.validation' / ('backend-hot-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    home, workspace = run / 'home', run / 'workspace'
    home.mkdir(parents=True)
    workspace.mkdir()
    endpoint = Endpoint('a', home)
    endpoint.hold.clear()
    config = ("model='gpt-5.4'\nmodel_provider='a'\ncli_auth_credentials_store='file'\napproval_policy='never'\nsandbox_mode='danger-full-access'\nweb_search='disabled'\n"
        f"chatgpt_base_url='http://127.0.0.1:{endpoint.server_port}/backend-api'\nopenai_base_url='http://127.0.0.1:{endpoint.server_port}/v1'\n"
        "[features]\napps=false\nplugins=false\nshell_tool=false\nunified_exec=false\ncode_mode=false\nenable_request_compression=false\n"
        f"[model_providers.a]\nname='Mock A'\nbase_url='http://127.0.0.1:{endpoint.server_port}/v1'\nwire_api='responses'\nexperimental_bearer_token='fake-only'\nsupports_websockets=false\n")
    (home / 'config.toml').write_text(config, encoding='utf-8')
    write_auth(home, auth('a'))
    env = {k: v for k, v in os.environ.items() if k not in ['OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENAI_BASE_URL', 'CHATGPT_ACCESS_TOKEN']}
    env.update(CODEX_HOME=str(home), NO_PROXY='localhost,127.0.0.1,::1', CODEX_APP_SERVER_MANAGED_CONFIG_PATH=str(home / 'managed_config.toml'))
    report = {'completed': False, 'syntheticCredentialsOnly': True}
    client = RpcClient(args.runtime / 'bin/codex-app-server.exe', home, env)
    try:
        client.initialize()
        pid = client.process.pid
        thread_id = client.request('thread/start', {'cwd': str(workspace)})['thread']['id']
        client.request('turn/start', {'threadId': thread_id, 'input': [{'type': 'text', 'text': 'HOLD_BUSY_RELOAD'}]})
        deadline = time.monotonic() + 30
        while not endpoint.requests and time.monotonic() < deadline:
            time.sleep(0.05)
        assert endpoint.requests
        try:
            client.request('codexy/runtime/reload', {'reloadCredentials': True})
            raise AssertionError('An active answer must prevent credential reload')
        except ValidationError:
            pass
        assert client.request('thread/read', {'threadId': thread_id, 'includeTurns': False})['thread']['status']['type'] == 'active'
        endpoint.hold.set()
        deadline = time.monotonic() + 30
        while True:
            event = client.pending.pop(0) if client.pending else client.next(deadline)
            if event.get('method') == 'turn/completed':
                assert event['params']['turn']['status'] == 'completed'
                break
        (home / 'auth.json').write_text('{bad-json', encoding='utf-8')
        try:
            client.request('codexy/runtime/reload', {'reloadCredentials': True})
            raise AssertionError('Invalid credentials must be rejected')
        except ValidationError:
            pass
        assert client.request('thread/read', {'threadId': thread_id, 'includeTurns': False})['thread']['status']['type'] == 'idle'
        write_auth(home, auth('b'))
        result = client.request('codexy/runtime/reload', {'reloadCredentials': True})
        assert result['credentialsReloaded'] and result['backendProcessId'] == pid
        restored = client.request('thread/resume', {'threadId': thread_id})
        assert restored['thread']['id'] == thread_id and 'HOLD_BUSY_RELOAD' in json.dumps(restored['thread'])
        assert (home / 'config.toml').read_text(encoding='utf-8') == config
        report.update(completed=True, activeAnswerNotInterrupted=True, malformedFileRejected=True, backendProcessUnchanged=True, historyPreserved=True)
    finally:
        endpoint.hold.set()
        client.close()
        endpoint.shutdown()
        (run / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(run, flush=True)


if __name__ == '__main__':
    main()
