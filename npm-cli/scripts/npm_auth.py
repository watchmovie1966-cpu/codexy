"""Use the npm credential explicitly supplied in this conversation, in memory only."""
from pathlib import Path
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
import urllib.error

HERE = Path(__file__).resolve().parents[1]


def supplied_token():
    for name in ['CODEXY_NPM_TOKEN', 'NPM_TOKEN', 'NODE_AUTH_TOKEN']:
        if os.environ.get(name):
            return os.environ[name]
    raise RuntimeError('Set CODEXY_NPM_TOKEN or NPM_TOKEN in the publishing environment; credentials are not stored in this repository.')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['verify', 'publish', 'stage'])
    parser.add_argument('package', nargs='?', type=Path)
    args = parser.parse_args()
    token = supplied_token()
    request = urllib.request.Request('https://registry.npmjs.org/-/whoami', headers={'Authorization': 'Bearer ' + token})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            identity = json.load(response)
        print(json.dumps({'npmUser': identity['username'], 'credentialVerified': True}), flush=True)
    except urllib.error.HTTPError as error:
        print(json.dumps({'authenticationProbeHTTP': error.code}), flush=True)
        if args.action == 'verify':
            raise SystemExit(1)
        # The publish endpoint makes the final access decision. The account
        # profile probe must not prevent a valid package-scoped credential.
    if args.action in ['publish', 'stage']:
        if not args.package:
            raise ValueError('A validated package tarball is required')
        settings = HERE / '.build/publish.npmrc'
        settings.parent.mkdir(exist_ok=True)
        settings.write_text('//registry.npmjs.org/:_authToken=${CODEXY_NPM_TOKEN}\nregistry=https://registry.npmjs.org/\n', encoding='utf-8')
        env = {**os.environ, 'CODEXY_NPM_TOKEN': token, 'NPM_CONFIG_USERCONFIG': str(settings),
            'NPM_CONFIG_LOGS_MAX': '0'}
        command = ['npm.cmd', 'stage', 'publish'] if args.action == 'stage' else ['npm.cmd', 'publish']
        result = subprocess.run([*command, str(args.package.resolve()), '--access', 'public', '--tag', 'latest',
            '--registry=https://registry.npmjs.org/', '--ignore-scripts', '--logs-max=0'], cwd=HERE, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', errors='replace')
        print(result.stdout.replace(token, '[REDACTED]'), flush=True)
        raise SystemExit(result.returncode)


if __name__ == '__main__':
    main()
