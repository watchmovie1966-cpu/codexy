"""Verify the public release by anonymous download, installation and runtime assembly."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
PUBLIC_HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    package = json.loads((HERE / 'package.json').read_text(encoding='utf-8'))
    version = package['version']
    archive = HERE / 'dist' / f'agentself-codexy-{version}.tgz'
    expected = digest(archive)
    run = ROOT / '.validation' / ('npm-public-' + version + '-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    run.mkdir(parents=True)
    url = 'https://registry.npmjs.org/@agentself%2fcodexy'
    deadline = time.monotonic() + 600
    while True:
        request = urllib.request.Request(url + '?release_check=' + str(time.time_ns()), headers={'Cache-Control': 'no-cache'})
        with PUBLIC_HTTP.open(request, timeout=35) as response:
            metadata = json.load(response)
        published = metadata.get('versions', {}).get(version)
        if published and metadata.get('dist-tags', {}).get('latest') == version:
            break
        print(json.dumps({'stage': 'waiting-for-public-registry', 'version': version, 'latest': metadata.get('dist-tags', {}).get('latest')}), flush=True)
        if time.monotonic() >= deadline:
            raise RuntimeError('The new npm version or latest tag is not public')
        time.sleep(15)
    distribution = published['dist']
    download = run / archive.name
    prior_path = HERE / 'dist' / ('publication-' + version + '.json')
    prior = json.loads(prior_path.read_text(encoding='utf-8')) if prior_path.exists() else {}
    prior_download = Path(prior.get('publicDownload', ''))
    if prior.get('publicDownloadVerified') and prior_download.is_file() and digest(prior_download) == expected:
        download = prior_download
        print('Reusing the already hash-verified anonymous public download', flush=True)
    else:
        print('Downloading the published npm archive without credentials', flush=True)
        with PUBLIC_HTTP.open(distribution['tarball'], timeout=90) as response, download.open('wb') as stream:
            while chunk := response.read(1024 * 1024):
                stream.write(chunk)
    if digest(download) != expected:
        raise RuntimeError('The public npm archive differs from the tested release')
    project = run / 'install'
    project.mkdir()
    (project / 'package.json').write_text('{"private":true}\n', encoding='utf-8')
    userconfig = run / 'anonymous.npmrc'
    userconfig.write_text('registry=https://registry.npmjs.org/\n', encoding='utf-8')
    globalconfig = run / 'empty-global.npmrc'
    globalconfig.write_text('', encoding='utf-8')
    env = {key: value for key, value in os.environ.items() if key.upper() not in ['NPM_TOKEN', 'NODE_AUTH_TOKEN',
           'CODEXY_NPM_TOKEN', 'CODEXY_NPM_PUBLISH_TOKEN', 'NPM_CONFIG_USERCONFIG', 'NPM_CONFIG_GLOBALCONFIG',
           'CODEXY_RUNTIME_ROOT']}
    env.update(NPM_CONFIG_USERCONFIG=str(userconfig), NPM_CONFIG_GLOBALCONFIG=str(globalconfig),
               NPM_CONFIG_LOGS_MAX='0', CODEXY_RUNTIME_CACHE=str(run / 'runtime-cache'))
    print('Installing the public archive and dependencies with an empty npm authentication configuration', flush=True)
    install = subprocess.run(['npm.cmd', 'install', str(download), '--ignore-scripts',
                              '--no-audit', '--no-fund', '--registry=https://registry.npmjs.org/'],
                             cwd=project, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=600)
    if install.returncode:
        raise RuntimeError('Anonymous npm installation failed: ' + install.stderr[-1600:])
    installed = project / 'node_modules/@agentself/codexy'
    repair_verified = False
    if (installed / 'lib/terminal-paste.cjs').exists():
        repair_settings = run / 'repair-profile/settings.json'
        repair_settings.parent.mkdir()
        repair_settings.write_text('// keep this comment\n{"example": "retained", "terminal.integrated.enableWin32InputMode": false}\n', encoding='utf-8')
        repair = subprocess.run(['node', str(installed / 'bin/codexy.cjs'), 'fix-terminal', '--settings', str(repair_settings)],
            cwd=project, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
        if repair.returncode:
            raise RuntimeError('The published terminal repair command failed')
        repaired = repair_settings.read_text(encoding='utf-8')
        if '// keep this comment' not in repaired or '"retained"' not in repaired:
            raise RuntimeError('The published repair command did not preserve unrelated settings')
        result = subprocess.check_output(['node', '-e',
            'process.stdout.write(JSON.stringify(require(process.argv[1]).readSettings(process.argv[2]).values))',
            str(installed / 'lib/terminal-paste.cjs'), str(repair_settings)], cwd=project, env=env, text=True)
        values = json.loads(result)
        if values.get('terminal.integrated.enableWin32InputMode') is not True or values.get('terminal.integrated.ignoreBracketedPasteMode') is not False:
            raise RuntimeError('The published repair command did not configure terminal paste')
        repair_verified = True
    print('Assembling the runtime from the anonymously installed package', flush=True)
    runtime = Path(subprocess.check_output(['node', '-e', 'process.stdout.write(require(process.argv[1]).runtimeRoot())',
                                          str(installed / 'lib/runtime.cjs')], cwd=project, env=env, text=True).strip())
    provenance = json.loads((installed / 'provenance.json').read_text(encoding='utf-8'))
    if not provenance.get('builtinOpenaiHeaders'):
        raise RuntimeError('The public package does not declare OpenAI header support')
    checked = {}
    for relative, expected_hash in provenance['runtimeSHA256'].items():
        actual = runtime / relative
        if actual.is_file():
            actual_hash = digest(actual)
            if actual_hash != expected_hash:
                raise RuntimeError('Public runtime file mismatch: ' + relative)
            checked[relative] = actual_hash
    report = {'version': version, 'package': '@agentself/codexy', 'published': True,
              'latest': metadata['dist-tags']['latest'], 'publicDownloadVerified': True, 'sha256': expected,
              'distribution': distribution, 'anonymousInstallPassed': True, 'installedPackage': str(installed),
              'runtime': str(runtime), 'runtimeFilesVerified': len(checked), 'builtinOpenaiHeaders': True,
              'terminalPasteRepairVerified': repair_verified,
              'verifiedAt': datetime.now(timezone.utc).isoformat()}
    (HERE / 'dist' / f'public-release-{version}.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    (HERE / 'dist/public-install-result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
