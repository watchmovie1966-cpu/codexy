"""Run native slash commands in a real terminal against isolated relay/official mocks."""
from pathlib import Path
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import argparse
import base64
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import psutil
import time

from winpty import PtyProcess

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from validate_live import RpcClient


def auth(label):
    def encode(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip('=')
    header = encode({'alg': 'RS256', 'typ': 'JWT'})
    payload = {'sub': 'codexy-test-' + label, 'email': label + '@example.invalid', 'email_verified': True,
        'exp': int(time.time()) + 86400, 'https://api.openai.com/auth': {
            'chatgpt_account_id': '00000000-0000-4000-8000-00000000000' + label,
            'chatgpt_user_id': 'test-user-' + label, 'chatgpt_plan_type': 'pro'}}
    return {'OPENAI_API_KEY': None, 'tokens': {'id_token': header + '.' + encode(payload) + '.test',
        'access_token': header + '.' + encode({**payload, 'iat': int(time.time()) - 30,
            'scope': 'openid profile offline_access'}) + '.access-' + label,
        'refresh_token': 'unused-test-refresh-' + label,
        'account_id': payload['https://api.openai.com/auth']['chatgpt_account_id']},
        'last_refresh': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')}


def write_auth(home, value):
    temporary = home / 'auth.test.tmp'
    temporary.write_text(json.dumps(value), encoding='utf-8')
    temporary.replace(home / 'auth.json')


def last_user(body):
    users = [item for item in body.get('input', []) if item.get('role') == 'user']
    return ''.join(part.get('text', '') for part in users[-1].get('content', [])) if users else ''


class Endpoint(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, name, home):
        super().__init__(('127.0.0.1', 0), Handler)
        self.name, self.home, self.requests = name, home, []
        self.hold = threading.Event()
        self.hold.set()
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.headers.get('Upgrade', '').lower() == 'websocket':
            self.send_response(426)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        body = {'accounts': [{'id': self.headers.get('chatgpt-account-id') or auth('a')['tokens']['account_id'],
            'workspace_backend_origin': 'https://chatgpt.com', 'account_routing_override': 'NO_CONSTRAINT'}]} if '/accounts/check' in self.path else {}
        self.respond(json.dumps(body).encode())

    def respond(self, data, content_type='application/json'):
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        if self.path == '/oauth/token':
            self.respond(json.dumps(json.loads((self.server.home / 'auth.json').read_text())['tokens']).encode())
            return
        if not self.path.split('?')[0].endswith('/responses'):
            self.respond(b'{}')
            return
        body = json.loads(raw)
        prompt = last_user(body)
        self.server.requests.append({'body': body, 'auth': self.headers.get('Authorization'), 'prompt': prompt,
                                     'version': self.headers.get('version')})
        text = 'MOCK_' + self.server.name.upper() + '_' + prompt
        response_id = 'response-' + str(len(self.server.requests))
        events = [
            {'type': 'response.created', 'response': {'id': response_id}},
            {'type': 'response.output_item.done', 'item': {'type': 'message', 'role': 'assistant', 'id': 'message-' + response_id,
                'content': [{'type': 'output_text', 'text': text}]}},
            {'type': 'response.completed', 'response': {'id': response_id, 'usage': {'input_tokens': 10, 'output_tokens': 10, 'total_tokens': 20}}},
        ]
        chunks = [f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode() for event in events]
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(sum(map(len, chunks))))
        self.end_headers()
        for chunk in chunks[:-1]:
            self.wfile.write(chunk)
        self.wfile.flush()
        if prompt.startswith('HOLD_') and not self.server.hold.wait(45):
            raise TimeoutError('Mock response was not released')
        self.wfile.write(chunks[-1])


class Terminal:
    def __init__(self, command, env, workspace, run):
        self.process = PtyProcess.spawn(command, cwd=str(workspace), env=env, dimensions=(45, 150))
        self.events = queue.Queue()
        self.transcript = ''
        self.forced_shutdown = False
        self.run = run
        def read():
            try:
                while True:
                    self.events.put(self.process.read(65536))
            except (EOFError, OSError):
                self.events.put(None)
        threading.Thread(target=read, daemon=True).start()

    def wait(self, predicate, timeout=130):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            try:
                chunk = self.events.get(timeout=0.1)
            except queue.Empty:
                continue
            if chunk is None:
                raise RuntimeError('Terminal exited early: ' + self.plain()[-2500:])
            self.transcript += chunk
            if '\x1b[6n' in chunk:
                self.process.write('\x1b[1;1R')
            if '\x1b[?u' in chunk:
                self.process.write('\x1b[?0u')
        raise TimeoutError('Terminal condition timed out: ' + self.plain()[-3500:])

    def plain(self):
        return re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', self.transcript)

    def send(self, text):
        self.process.write(text)
        time.sleep(0.5)
        self.process.write('\r')

    def identities(self):
        children = psutil.Process(self.process.pid).children(recursive=True)
        return {name: sorted(p.pid for p in children if p.name().lower() == name)
            for name in ['codex.exe', 'codex-app-server.exe']}

    def switch(self, command):
        before = self.plain().count('Channel/account switch complete.')
        self.send(command)
        self.wait(lambda: self.plain().count('Channel/account switch complete.') > before)
        time.sleep(0.5)

    def turn(self, endpoint, prompt):
        self.send(prompt)
        self.wait(lambda: any(r['prompt'] == prompt for r in endpoint.requests))
        marker = 'MOCK_' + endpoint.name.upper() + '_' + prompt
        self.wait(lambda: marker in self.plain())
        self.wait(lambda: 'Worked for' in self.plain().rsplit(marker, 1)[-1])

    def close(self):
        closed = False
        if self.process.isalive():
            try:
                self.send('/quit')
                end = time.monotonic() + 10
                while self.process.isalive() and time.monotonic() < end:
                    time.sleep(0.1)
                closed = not self.process.isalive()
            except EOFError:
                closed = True
        if self.process.isalive():
            try:
                self.process.write('\x03')
            except EOFError:
                closed = True
            time.sleep(0.5)
            if not closed:
                try:
                    self.process.write('\x03')
                except EOFError:
                    closed = True
            end = time.monotonic() + 15
            while not closed and self.process.isalive() and time.monotonic() < end:
                time.sleep(0.1)
        if not closed and self.process.isalive():
            self.forced_shutdown = True
            self.process.terminate(force=True)
        (self.run / 'terminal.txt').write_text(self.transcript, encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--package', type=Path, help='Run an extracted npm package, including first-start runtime assembly')
    parser.add_argument('--hot', action='store_true', help='Require the same frontend and backend processes throughout')
    parser.add_argument('--openai-version', help='Validate the Codexy-only OpenAI request-version override')
    args = parser.parse_args()
    args.runtime = args.runtime.resolve()
    if args.package:
        args.package = args.package.resolve()
    run = ROOT / '.validation' / ('cli-controls-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    home, workspace, accounts = run / 'home', run / 'workspace with spaces', run / 'shared-accounts'
    for directory in [home, workspace, accounts]:
        directory.mkdir(parents=True, exist_ok=True)
    a, b, official = [Endpoint(name, home) for name in ['a', 'b', 'official']]
    credentials = {label: auth(label) for label in ['a', 'b']}
    write_auth(home, credentials['a'])
    for label in ['a', 'b']:
        (accounts / (label + '.json')).write_text(json.dumps({'id': 'account-' + label,
            'email': label + '@example.invalid', 'tokens': credentials[label]['tokens']}), encoding='utf-8')
    config = ("model='gpt-6.3-astra'\nmodel_reasoning_effort='high'\nmodel_provider='a'\ncli_auth_credentials_store='file'\n"
        "approval_policy='never'\nsandbox_mode='danger-full-access'\nweb_search='disabled'\n"
        f"chatgpt_base_url='http://127.0.0.1:{official.server_port}/backend-api'\nopenai_base_url='http://127.0.0.1:{official.server_port}/v1'\n"
        f"model_catalog_json={json.dumps(str(ROOT / 'codex-0.177.4/codex-rs/models-manager/models.json'))}\n"
        "[tui]\nscreen_reader_detection_done=true\n"
        "[features]\napps=false\nplugins=false\nshell_tool=false\nunified_exec=false\ncode_mode=false\nenable_request_compression=false\n"
        "[agents]\nenabled=false\n" + f"[projects.{json.dumps(str(workspace))}]\ntrust_level='trusted'\n")
    for endpoint in [a, b]:
        config += (f"[model_providers.{endpoint.name}]\nname='Mock {endpoint.name}'\nbase_url='http://127.0.0.1:{endpoint.server_port}/v1'\n"
            f"wire_api='responses'\nexperimental_bearer_token='fake-{endpoint.name}-only'\nsupports_websockets=false\nrequest_max_retries=0\nstream_max_retries=0\n")
    config += (f"[model_providers.openai-compat]\nname='OpenAI'\nbase_url='http://127.0.0.1:{official.server_port}/v1'\n"
        "wire_api='responses'\nrequires_openai_auth=true\nsupports_websockets=false\n")
    (home / 'config.toml').write_text(config, encoding='utf-8')
    if args.openai_version:
        (home / 'codexy.toml').write_text('[model_providers.openai.http_headers]\nversion=' + json.dumps(args.openai_version) + '\n', encoding='utf-8')
    env = {key: value for key, value in os.environ.items() if key not in ['OPENAI_API_KEY', 'CODEX_API_KEY', 'CODEX_AUTH_TOKEN', 'OPENAI_BASE_URL', 'CHATGPT_ACCESS_TOKEN',
        'CODEXY_CONTROL_ADDR', 'CODEXY_CONTROL_TOKEN', 'CODEXY_LOCAL_RPC_TOKEN', 'CODEX_PROVIDER_RESUME_RPC_TOKEN']}
    env.update(CODEX_HOME=str(home), CODEXY_RUNTIME_ROOT=str(args.runtime.resolve()), CODEXY_ACCOUNTS_DIR=str(accounts),
        NO_PROXY='localhost,127.0.0.1,::1', TERM='xterm-256color', CODEX_APP_SERVER_MANAGED_CONFIG_PATH=str(home / 'managed_config.toml'),
        CODEX_REFRESH_TOKEN_URL_OVERRIDE=f'http://127.0.0.1:{official.server_port}/oauth/token')
    backend = args.runtime / 'bin/codex-app-server.exe'
    report = {'completed': False, 'checks': []}
    package = args.package or ROOT / 'npm-cli'
    if args.package:
        env.pop('CODEXY_RUNTIME_ROOT', None)
        env['CODEXY_RUNTIME_CACHE'] = str(run / 'runtime-cache')
        assembled = Path(subprocess.check_output(['node', '-e',
            'process.stdout.write(require(process.argv[1]).runtimeRoot())', str(package / 'lib/runtime.cjs')], env=env, text=True).strip())
        for name in ['codex.exe', 'codex-app-server.exe']:
            with (assembled / 'bin' / name).open('rb') as actual, (args.runtime / 'bin' / name).open('rb') as expected:
                assert hashlib.file_digest(actual, 'sha256').digest() == hashlib.file_digest(expected, 'sha256').digest()
        backend = assembled / 'bin/codex-app-server.exe'
        report.update(packagedRuntimeAssembled=True, package=str(package))
    terminal = None
    def stage(message):
        print(message, flush=True)
        (run / 'progress.json').write_text(json.dumps({'stage': message}), encoding='utf-8')
    try:
        stage('Seed existing conversation')
        client = RpcClient(backend, home, env)
        try:
            client.initialize()
            thread_id = client.request('thread/start', {'modelProvider': 'a', 'cwd': str(workspace)})['thread']['id']
            client.turn(thread_id, 'CONTROL_SEED')
        finally:
            client.close()
        report['threadId'] = thread_id
        terminal = Terminal(['node', str(package / 'bin/codexy.cjs'), 'resume', thread_id, '--no-alt-screen'], env, workspace, run)
        terminal.wait(lambda: 'CONTROL_SEED' in terminal.plain())
        original_processes = terminal.identities()
        assert all(len(ids) == 1 for ids in original_processes.values()), 'Expected one frontend and one native backend'
        stage('Official provider is visible first in the native picker')
        terminal.send('/provider')
        terminal.wait(lambda: "Switch this conversation's provider" in terminal.plain())
        terminal.wait(lambda: re.search(r'1\.\s+openai\s', terminal.plain().split("Switch this conversation's provider")[-1]) is not None)
        terminal.process.write('\x1b')
        time.sleep(0.5)
        report['checks'].append('Official openai is the first provider row, not hidden below the initial eight-row viewport')
        stage('Provider alias and same-process round trip')
        terminal.switch('/model_provider b')
        terminal.turn(b, 'CHANNEL_B')
        terminal.switch('/provider a')
        report['checks'].append('Native provider commands retain the terminal process and resume the same thread')
        stage('Queue switch until current reply finishes and preserve the unsent draft')
        a.hold.clear()
        terminal.send('HOLD_CHANNEL_A')
        terminal.wait(lambda: any(r['prompt'] == 'HOLD_CHANNEL_A' for r in a.requests))
        before = terminal.plain().count('Channel/account switch complete.')
        terminal.send('/provider b')
        terminal.wait(lambda: 'Switch queued.' in terminal.plain())
        terminal.process.write('UNSENT_CLI_DRAFT')
        time.sleep(1)
        assert terminal.plain().count('Channel/account switch complete.') == before
        a.hold.set()
        terminal.wait(lambda: terminal.plain().count('Channel/account switch complete.') > before)
        # Appending and submitting proves that the editor retained the draft, rather
        # than merely finding its previous rendering in terminal scrollback.
        terminal.send('_AFTER_RECONNECT')
        terminal.wait(lambda: any(r['prompt'] == 'UNSENT_CLI_DRAFT_AFTER_RECONNECT' for r in b.requests))
        terminal.wait(lambda: 'MOCK_B_UNSENT_CLI_DRAFT_AFTER_RECONNECT' in terminal.plain())
        time.sleep(1)
        terminal.turn(b, 'AFTER_QUEUED_SWITCH')
        report['checks'].append('Busy switch waits for response completion; draft and history survive')
        stage('Account selection leaves the relay and activates official credentials')
        terminal.switch('/account account-a')
        terminal.turn(official, 'OFFICIAL_A')
        assert official.requests[-1]['auth'] == 'Bearer ' + credentials['a']['tokens']['access_token']
        if args.openai_version:
            assert official.requests[-1]['version'] == args.openai_version
            report['checks'].append('The native CLI uses the original openai provider with the configured Codexy-only request-version header')
        terminal.switch('/provider b')
        write_auth(home, credentials['b'])
        terminal.switch('/account reload')
        terminal.turn(official, 'OFFICIAL_B')
        assert official.requests[-1]['auth'] == 'Bearer ' + credentials['b']['tokens']['access_token']
        stage('Native shared-account selector')
        terminal.send('/account')
        terminal.wait(lambda: 'Switch official account' in terminal.plain())
        terminal.process.write('\x1b')
        time.sleep(0.5)
        terminal.switch('/account a@example.invalid')
        terminal.turn(official, 'OFFICIAL_A_AGAIN')
        assert official.requests[-1]['auth'] == 'Bearer ' + credentials['a']['tokens']['access_token']
        stage('Account reload retains an existing official-compatible provider')
        terminal.switch('/provider openai-compat')
        write_auth(home, credentials['b'])
        terminal.switch('/account reload')
        terminal.turn(official, 'OFFICIAL_COMPAT_B')
        assert official.requests[-1]['auth'] == 'Bearer ' + credentials['b']['tokens']['access_token']
        if args.hot:
            assert terminal.identities() == original_processes, 'A process was replaced during the hot switch'
            report.update(backendProcessUnchanged=True, frontendProcessUnchanged=True, nativeProcessIds=original_processes)
        report['checks'].append('Official auth routes A to B to A through /account reload and shared account selection')
        report['checks'].append('Account selection and reload select openai from a relay; an existing openai-compat route is retained')
        terminal.close()
        report['terminalExitCode'] = terminal.process.exitstatus
        assert not terminal.forced_shutdown, 'CLI did not exit and release its private backend normally'
        assert terminal.process.exitstatus in (None, 0)
        terminal = None
        stage('Verify stored thread and effective requests')
        client = RpcClient(backend, home, env)
        try:
            client.initialize()
            thread = client.request('thread/read', {'threadId': thread_id, 'includeTurns': True})['thread']
            assert thread['id'] == thread_id and thread['modelProvider'] == 'openai-compat'
        finally:
            client.close()
        requests = a.requests + b.requests + official.requests
        assert all(r['auth'] == 'Bearer fake-a-only' for r in a.requests)
        assert all(r['auth'] == 'Bearer fake-b-only' for r in b.requests)
        assert not any(r['prompt'].startswith(('/provider', '/model_provider', '/account')) for r in requests)
        assert all(r['body']['model'] == 'gpt-6.3-astra' for r in requests)
        assert all(r['body'].get('reasoning', {}).get('effort') == 'high' for r in requests)
        assert 'CONTROL_SEED' in json.dumps(official.requests[-1]['body']['input'])
        assert 'CHANNEL_B' in json.dumps(official.requests[-1]['body']['input'])
        assert not any(r['prompt'] == 'UNSENT_CLI_DRAFT' for r in requests)
        assert (home / 'config.toml').read_text(encoding='utf-8') == config
        report.update(completed=True, sameThreadId=True, historyPreserved=True, modelAndEffortPreserved=True,
            slashCommandsNeverSentToModel=True, globalConfigUnchanged=True, syntheticCredentialsOnly=True)
        print('Native CLI controls passed.', flush=True)
    finally:
        if terminal:
            terminal.close()
        for endpoint in [a, b, official]:
            endpoint.hold.set()
            endpoint.shutdown()
        (run / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(run, flush=True)


if __name__ == '__main__':
    main()
