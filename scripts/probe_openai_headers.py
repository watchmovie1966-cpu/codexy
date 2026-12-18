"""Observe built-in OpenAI request headers on an isolated local Responses endpoint."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse
import hashlib
import json
import os
import threading
import uuid
import subprocess
import sys

from validate_live import ROOT, RpcClient
from codexy_config import openai_overrides


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(426 if self.headers.get('Upgrade') else 200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{"data":[]}')

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        json.loads(raw)
        self.server.requests.append({'path': self.path, 'version': self.headers.get('version'),
                                     'testHeader': self.headers.get('x-codexy-probe')})
        response_id, message_id = 'resp-' + uuid.uuid4().hex, 'msg-' + uuid.uuid4().hex
        message = {'type': 'message', 'id': message_id, 'role': 'assistant',
                   'content': [{'type': 'output_text', 'text': 'OPENAI_HEADER_PROBE_OK'}]}
        events = [
            {'type': 'response.created', 'response': {'id': response_id}},
            {'type': 'response.output_item.added', 'output_index': 0,
             'item': {'type': 'message', 'id': message_id, 'role': 'assistant', 'content': []}},
            {'type': 'response.output_text.delta', 'item_id': message_id, 'output_index': 0,
             'content_index': 0, 'delta': 'OPENAI_HEADER_PROBE_OK'},
            {'type': 'response.output_item.done', 'output_index': 0, 'item': message},
            {'type': 'response.completed', 'response': {'id': response_id, 'output': [message],
             'usage': {'input_tokens': 0, 'output_tokens': 0, 'total_tokens': 0}}},
        ]
        body = ''.join('event: ' + event['type'] + '\ndata: ' + json.dumps(event) + '\n\n' for event in events).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run_case(binary, root, label, headers, expected, wrapper=None):
    server = ThreadingHTTPServer(('127.0.0.1', 0), Endpoint)
    server.requests = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = root / label / 'home'
    workspace = root / label / 'workspace'
    home.mkdir(parents=True)
    workspace.mkdir()
    config = ("model='gpt-5.4'\nmodel_provider='openai'\ncli_auth_credentials_store='ephemeral'\n"
              "approval_policy='never'\nsandbox_mode='read-only'\nweb_search='disabled'\n"
              f'openai_base_url="http://127.0.0.1:{server.server_port}/v1"\n'
              '[features]\napps=false\nplugins=false\nshell_tool=false\nunified_exec=false\ncode_mode=false\n'
              '[agents]\nenabled=false\n')
    (home / 'config.toml').write_text(config, encoding='utf-8')
    if headers:
        (home / 'codexy.toml').write_text(headers, encoding='utf-8')
    env = os.environ.copy()
    for key in ['OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENAI_BASE_URL', 'CHATGPT_ACCESS_TOKEN', 'CODEXY_RUNTIME_ROOT']:
        env.pop(key, None)
    env.update(OPENAI_API_KEY='fake-local-header-test', NO_PROXY='127.0.0.1,localhost,::1',
               CODEX_MANAGED_CONFIG_PATH=str(home / 'absent.toml'), CODEX_HOME=str(home))
    command = [sys.executable, str(wrapper), '--backend', str(binary), '--skip-plugin-startup'] if wrapper else None
    client = RpcClient(binary, home, env, extra_args=openai_overrides(env), command=command)
    try:
        client.initialize()
        thread = client.request('thread/start', {'modelProvider': 'openai', 'cwd': str(workspace),
                                                'model': 'gpt-5.4', 'ephemeral': True})
        assert thread['modelProvider'] == 'openai'
        result = client.turn(thread['thread']['id'], 'OPENAI_HEADER_PROBE_OK')
        assert result['expected_marker_received']
        assert server.requests and all(item['version'] == expected for item in server.requests), server.requests
        if headers:
            assert all(item['testHeader'] == 'configured-on-openai' for item in server.requests)
        return {'label': label, 'provider': thread['modelProvider'], 'turnCompleted': True,
                'observedVersion': server.requests[-1]['version'], 'requests': len(server.requests),
                'persistentAuthCreated': (home / 'auth.json').exists(), 'sharedConfigHasNoOpenaiOverride': '[model_providers.openai' not in config}
    finally:
        client.close()
        server.shutdown()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--vscode-wrapper', type=Path)
    args = parser.parse_args()
    root = ROOT / '.validation' / ('openai-headers-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    root.mkdir(parents=True)
    report = {'completed': False, 'scope': 'Isolated real backend requests against local mock Responses endpoint',
              'binarySHA256': hashlib.sha256(args.binary.read_bytes()).hexdigest(), 'cases': []}
    for label, headers, expected in [
        ('default', '', '0.177.4'),
        ('configured', '[model_providers.openai.http_headers]\nversion="configured-version-probe"\nX-Codexy-Probe="configured-on-openai"\n', 'configured-version-probe'),
    ]:
        print('Probing built-in OpenAI headers: ' + label, flush=True)
        report['cases'].append(run_case(args.binary, root, label, headers, expected))
        (root / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if args.vscode_wrapper:
        report['cases'].append(run_case(args.binary, root, 'vscode-wrapper',
            '[model_providers.openai.http_headers]\nversion="configured-version-probe"\nX-Codexy-Probe="configured-on-openai"\n',
            'configured-version-probe', args.vscode_wrapper))
    report['completed'] = True
    (root / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    (ROOT / 'compat/openai-headers-validation.json').write_text(json.dumps({'report': str(root / 'report.json'), **report}, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'report': str(root / 'report.json'), **report}), flush=True)


if __name__ == '__main__':
    main()
