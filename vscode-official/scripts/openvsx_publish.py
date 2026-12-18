"""Use the user's PAT in a child environment without echoing or retaining it."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import shutil
import sys
import tarfile
import urllib.parse
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parents[1]
WORKSPACE = HERE.parents[1]


def scan_stream(stream, token, name):
    tail = b''
    while chunk := stream.read(1024 * 1024):
        data = tail + chunk
        if token in data:
            raise ValueError('PAT found in package entry ' + name)
        tail = data[-len(token):]


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['verify', 'publish'])
    parser.add_argument('packages', nargs='*', type=Path)
    parser.add_argument('--namespace', default='agentself', help='Expected namespace for the selected packages')
    parser.add_argument('--curl', action='store_true', help='Use the registry upload API through the configured HTTP proxy')
    args = parser.parse_args()
    token = os.environ.get('OVSX_PAT', '').strip()
    if not token or any(ch.isspace() for ch in token):
        raise ValueError('Set OVSX_PAT to one Open VSX personal access token in the publishing environment')
    commands = [['verify-pat', args.namespace]] if args.action == 'verify' else []
    if args.action == 'publish':
        for package in args.packages:
            previous_submission = package.with_suffix('.submission.json')
            if previous_submission.exists():
                previous = json.loads(previous_submission.read_text(encoding='utf-8'))
                with zipfile.ZipFile(package) as archive:
                    candidate = json.loads(archive.read('extension/package.json'))
                if previous.get('namespace') == candidate['publisher'] and previous.get('name') == candidate['name'] and previous.get('version') == candidate['version']:
                    with package.open('rb') as stream:
                        current_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
                    if previous.get('packageSHA256') and previous['packageSHA256'] != current_sha:
                        raise ValueError('This immutable extension version was already submitted with different bytes; increment the version')
                    print(json.dumps({'alreadySubmitted': True, 'extension': candidate['publisher'] + '.' + candidate['name'], 'version': candidate['version'], 'publicAvailabilityMustBeCheckedSeparately': True}), flush=True)
                    continue
            print('Checking public package and embedded UI assets for credentials', flush=True)
            with zipfile.ZipFile(package) as archive:
                manifest = json.loads(archive.read('extension/package.json'))
                assert manifest['publisher'] == args.namespace
                assert manifest['name'] in ['codexy', 'codex-workspace-chats']
                for entry in archive.infolist():
                    assert Path(entry.filename).name.lower() not in ['key.txt', 'auth.json', '.env']
                    with archive.open(entry) as stream:
                        scan_stream(stream, token.encode(), entry.filename)
                    if entry.filename == 'extension/webview.tar.xz':
                        with archive.open(entry) as stream, tarfile.open(fileobj=stream, mode='r|xz') as assets:
                            for member in assets:
                                assert Path(member.name).name.lower() not in ['key.txt', 'auth.json', '.env']
                                if member.isfile():
                                    with assets.extractfile(member) as content:
                                        scan_stream(content, token.encode(), member.name)
            print('Public package credential check passed', flush=True)
            commands.append(['publish', str(package.resolve())])
    env = {**os.environ, 'OVSX_PAT': token, 'OVSX_TIMEOUT': '180000'}
    proxies = urllib.request.getproxies()
    for name in ['https', 'http']:
        if proxies.get(name):
            env.setdefault(name.upper() + '_PROXY', proxies[name])
    for command in commands:
        if args.curl and command[0] == 'publish':
            config = 'header = ' + json.dumps('Authorization: Bearer ' + token) + '\n'
            result = subprocess.run(['curl.exe', '--config', '-', '--http1.1', '--fail-with-body', '--silent', '--show-error',
                '--connect-timeout', '15', '--max-time', '1800', '--header', 'Content-Type: application/octet-stream',
                '--request', 'POST', '--upload-file', command[1], 'https://open-vsx.org/api/-/publish'],
                input=config, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
            output = result.stdout.replace(token, '[REDACTED]').replace(urllib.parse.quote(token), '[REDACTED]')
            if result.returncode:
                print(output, flush=True)
                raise SystemExit(result.returncode)
            response = json.loads(output)
            if response.get('error'):
                print(response['error'], flush=True)
                raise SystemExit(1)
            receipt = {key: response[key] for key in ['namespace', 'name', 'version', 'targetPlatform', 'active', 'downloadable', 'warning', 'files'] if key in response}
            with Path(command[1]).open('rb') as stream:
                receipt['packageSHA256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
            receipt['submissionAccepted'] = True
            Path(command[1]).with_suffix('.submission.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(json.dumps({'published': response.get('namespace', 'agentself') + '.' + response.get('name', ''),
                'version': response.get('version'), 'targetPlatform': response.get('targetPlatform'), 'warning': response.get('warning')}), flush=True)
            continue
        executable = shutil.which('ovsx')
        if not executable:
            raise RuntimeError('Install the ovsx CLI, or use --curl to publish through the registry API.')
        result = subprocess.run([executable, '--registryUrl', 'https://open-vsx.org', *command],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
        output = result.stdout.replace(token, '[REDACTED]').replace(urllib.parse.quote(token), '[REDACTED]')
        print(output, flush=True)
        if result.returncode:
            raise SystemExit(result.returncode)


if __name__ == '__main__':
    main()
