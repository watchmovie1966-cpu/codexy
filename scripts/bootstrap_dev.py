"""Prepare ignored native tools and the pinned official UI for a fresh Windows checkout."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def digest(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache-dir', type=Path, help='Optional shared cache containing the filenames listed in dev-lock.json')
    parser.add_argument('--proxy', help='Proxy used only by this preparation process')
    parser.add_argument('--skip-ui', action='store_true', help='Prepare only CLI development tools')
    options = parser.parse_args()
    if os.name != 'nt' or sys.version_info < (3, 11):
        raise RuntimeError('The current native distribution requires Windows x64 and Python 3.11+.')
    if not shutil.which('node') or not shutil.which('npm.cmd'):
        raise RuntimeError('Install Node.js 22+ and npm first.')
    lock = json.loads((ROOT / 'dev-lock.json').read_text(encoding='utf-8'))
    build = ROOT / '.build'
    build.mkdir(exist_ok=True)
    cache = (options.cache_dir or build / 'dev-downloads').resolve()
    cache.mkdir(parents=True, exist_ok=True)
    userconfig = build / 'bootstrap-anonymous.npmrc'
    userconfig.write_text('registry=https://registry.npmjs.org/\n', encoding='utf-8')
    globalconfig = build / 'bootstrap-empty-global.npmrc'
    globalconfig.write_text('', encoding='utf-8')
    env = {k: v for k, v in os.environ.items() if k.upper() not in {
        'NPM_TOKEN', 'NODE_AUTH_TOKEN', 'CODEXY_NPM_TOKEN', 'CODEXY_NPM_PUBLISH_TOKEN',
        'NPM_CONFIG_USERCONFIG', 'NPM_CONFIG_GLOBALCONFIG', 'CODEXY_RUNTIME_ROOT'}}
    env.update(NPM_CONFIG_USERCONFIG=str(userconfig), NPM_CONFIG_GLOBALCONFIG=str(globalconfig), NPM_CONFIG_LOGS_MAX='0')
    if options.proxy:
        env.update(HTTPS_PROXY=options.proxy, HTTP_PROXY=options.proxy)
    for directory in [ROOT / 'npm-cli', ROOT / 'vscode-official/tools']:
        print('Installing pinned dependencies: ' + str(directory.relative_to(ROOT)), flush=True)
        subprocess.run(['npm.cmd', 'ci', '--ignore-scripts', '--no-audit', '--no-fund'], cwd=directory, env=env, check=True)

    def artifact(specification):
        file = cache / specification['file']
        if not file.is_file() or file.stat().st_size != specification['bytes'] or digest(file) != specification['sha256']:
            command = [sys.executable, str(ROOT / 'scripts/verified_download.py'), specification['url'], str(file),
                '--sha256', specification['sha256'], '--bytes', str(specification['bytes'])]
            if options.proxy:
                command += ['--proxy', options.proxy]
            subprocess.run(command, env=env, check=True)
        if digest(file) != specification['sha256']:
            raise RuntimeError('Development artifact failed its pinned SHA256 check')
        return file

    archive = artifact(lock['runtimePackage'])
    vendor = ROOT / 'npm-cli/vendor'
    with tarfile.open(archive, 'r:gz') as package:
        for member in package:
            if not member.isfile() or not member.name.startswith('package/vendor/'):
                continue
            target = vendor / member.name.removeprefix('package/vendor/')
            if not target.resolve().is_relative_to(vendor.resolve()):
                raise RuntimeError('Unsafe native tool archive entry')
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.extractfile(member) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output)
    env['CODEXY_RUNTIME_CACHE'] = str(build / 'runtimes')
    runtime = Path(subprocess.check_output(['node', '-e',
        'process.stdout.write(require(process.argv[1]).runtimeRoot())', str(ROOT / 'npm-cli/lib/runtime.cjs')],
        cwd=ROOT, env=env, text=True).strip())
    provenance = json.loads((ROOT / 'npm-cli/provenance.json').read_text(encoding='utf-8'))
    for relative, expected in provenance['runtimeSHA256'].items():
        file = runtime / relative
        if not file.is_file() or digest(file) != expected:
            raise RuntimeError('Development runtime differs from the source provenance: ' + relative)
    native = provenance.get('nativeFrontend', {})
    (runtime / 'build-info.json').write_text(json.dumps({
        'upstream': 'rust-v' + provenance['baseVersion'], 'official_frontend': provenance['officialFrontend'],
        'sha256': provenance['runtimeSHA256'], 'codexyNativeControls': provenance['nativeControls'],
        'codexyHotSwitch': provenance['hotSwitch'], 'builtinOpenaiHeaders': provenance.get('builtinOpenaiHeaders', False),
        'vscodeHandoffProtocol': provenance.get('vscodeHandoffProtocol'), **native,
    }, indent=2) + '\n', encoding='utf-8')
    active = ROOT / 'active-runtime.json'
    if not active.exists():
        active.write_text(json.dumps({'version': provenance['baseVersion'],
            'directory': runtime.relative_to(ROOT).as_posix(), 'cliPackageVersion': lock['runtimePackage']['version']}, indent=2) + '\n', encoding='utf-8')

    if not options.skip_ui:
        specification = lock['officialUi']
        archive = artifact(specification)
        destination = build / ('vscode-' + specification['version']) / 'upstream'
        with zipfile.ZipFile(archive) as package:
            for entry in package.infolist():
                name = entry.filename
                if entry.is_dir() or not (name.startswith(('extension/out/', 'extension/webview/', 'extension/resources/', 'extension/syntaxes/'))
                        or name in ['extension/package.json', 'extension/LICENSE.md']):
                    continue
                if not (destination / name).resolve().is_relative_to(destination.resolve()):
                    raise RuntimeError('Unsafe official UI archive entry')
                package.extract(entry, destination)
        (destination.parent / 'receipt.json').write_text(json.dumps({'version': specification['version'],
            'sha256': specification['sha256'], 'source': str(destination / 'extension'),
            'registry': 'https://open-vsx.org/api/openai/chatgpt/win32-x64/' + specification['version']}, indent=2) + '\n', encoding='utf-8')
    report = {'completed': True, 'runtime': str(runtime), 'runtimeFilesVerified': len(provenance['runtimeSHA256']),
        'uiPrepared': not options.skip_ui, 'python': sys.executable, 'node': shutil.which('node')}
    (build / 'dev-environment.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
