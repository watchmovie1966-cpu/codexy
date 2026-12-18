"""Finish the local CLI build, validate its npm payload and activate only on success."""
from pathlib import Path
from datetime import datetime, timezone
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import time

ROOT = Path(__file__).resolve().parents[1]
STATUS = ROOT / 'logs/cli-control-finish-status.json'
BUILD_STATUS = ROOT / 'logs/cli-control-build-status.json'
PACKAGE_ROOT = ROOT / '.validation/cli-package-20261215-0149/node_modules/@agentself/codexy'
RUNTIME = ROOT / 'runtime-0.177.4-cli-switch'
state = {'state': 'running', 'startedAt': datetime.now(timezone.utc).isoformat()}


def phase(name):
    state['phase'] = name
    state['updatedAt'] = datetime.now(timezone.utc).isoformat()
    STATUS.write_text(json.dumps(state, indent=2) + '\n', encoding='utf-8')
    print(name, flush=True)


def run(command):
    subprocess.run(command, check=True)


def checksum(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    global PACKAGE_ROOT, RUNTIME
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-pid', type=int, help='Wait for this exact native build worker')
    parser.add_argument('--hot', action='store_true')
    args = parser.parse_args()
    if args.hot:
        PACKAGE_ROOT = ROOT / '.validation/cli-hot-package-20261215/node_modules/@agentself/codexy'
        RUNTIME = ROOT / 'runtime-0.177.4-hot'
    phase('waiting-for-native-build')
    deadline = time.monotonic() + 7200
    while time.monotonic() < deadline:
        try:
            build = json.loads(BUILD_STATUS.read_text(encoding='utf-8'))
        except json.JSONDecodeError:
            time.sleep(0.1)
            continue
        if args.build_pid and build.get('pid') != args.build_pid:
            time.sleep(1)
            continue
        if build['state'] != 'running':
            if build['state'] != 'completed':
                raise RuntimeError('Native CLI build did not complete successfully')
            break
        time.sleep(2)
    else:
        raise TimeoutError('Native CLI build did not finish within the build budget')
    phase('staging-runtime')
    run([sys.executable, str(ROOT / 'scripts/build_cli_control.py'), 'stage', '--offline', *(['--hot'] if args.hot else [])])
    phase('packing-local-npm-package')
    run([sys.executable, str(ROOT / 'npm-cli/scripts/build.py'), '--runtime', str(RUNTIME)])
    manifest = json.loads((ROOT / 'npm-cli/package.json').read_text(encoding='utf-8'))
    archive = ROOT / 'npm-cli/dist' / ('agentself-codexy-' + manifest['version'] + '.tgz')
    phase('extracting-exact-npm-payload')
    package_boundary = PACKAGE_ROOT.resolve()
    package_hashes = {}
    with tarfile.open(archive, 'r:gz') as bundle:
        for member in bundle:
            if member.isdir():
                continue
            if not member.isfile() or not member.name.startswith('package/'):
                raise RuntimeError('Unexpected npm tar entry')
            relative = Path(member.name.removeprefix('package/'))
            target = PACKAGE_ROOT / relative
            if not target.resolve().is_relative_to(package_boundary):
                raise RuntimeError('Invalid npm tar entry path')
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as source, target.open('wb') as destination:
                shutil.copyfileobj(source, destination, length=1024 * 1024)
            package_hashes[relative.as_posix()] = checksum(target)
    phase('validating-packaged-cli-in-real-terminal')
    run([sys.executable, '-u', str(ROOT / 'npm-cli/tests/validate_controls.py'), '--runtime', str(RUNTIME), '--package', str(PACKAGE_ROOT), *(['--hot'] if args.hot else [])])
    reports = sorted(ROOT.glob('.validation/cli-controls-*/report.json'), key=lambda p: p.stat().st_mtime)
    report_file = reports[-1]
    report = json.loads(report_file.read_text(encoding='utf-8'))
    if not report.get('completed') or report.get('package') != str(PACKAGE_ROOT):
        raise RuntimeError('The packaged CLI validation receipt is incomplete')
    if args.hot and not (report.get('backendProcessUnchanged') and report.get('frontendProcessUnchanged')):
        raise RuntimeError('The hot switch did not preserve both process identities')
    if args.hot:
        phase('checking-backend-reload-guards')
        run([sys.executable, '-u', str(ROOT / 'npm-cli/tests/validate_hot_backend.py'), '--runtime', str(RUNTIME)])
    phase('activating-validated-local-shortcut')
    active_file = ROOT / 'active-runtime.json'
    previous = json.loads(active_file.read_text(encoding='utf-8'))
    (ROOT / 'logs/active-runtime-before-cli-control.json').write_text(json.dumps(previous, indent=2) + '\n', encoding='utf-8')
    active = {**previous, 'directory': RUNTIME.name, 'cliPackageVersion': manifest['version'],
        'nativeControlValidation': str(report_file), 'activatedAt': datetime.now(timezone.utc).isoformat()}
    temporary = ROOT / 'active-runtime.cli-control.tmp'
    temporary.write_text(json.dumps(active, indent=2) + '\n', encoding='utf-8')
    temporary.replace(active_file)
    shortcut = ROOT / 'shortcut-install.json'
    if shortcut.is_file():
        info = json.loads(shortcut.read_text(encoding='utf-8'))
        info.update(activeRuntime=RUNTIME.name, cliPackageVersion=manifest['version'], node=shutil.which('node'))
        shortcut.write_text(json.dumps(info, indent=2) + '\n', encoding='utf-8')
    receipt = {'package': manifest['name'], 'version': manifest['version'], 'archive': str(archive),
        'sha256': checksum(archive), 'tested': True, 'validationReport': str(report_file),
        'publishedByThisRun': False, 'extractedFilesSHA256': package_hashes}
    for name in ['package-info.json', 'package-info-' + manifest['version'] + '.json']:
        (ROOT / 'npm-cli/dist' / name).write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    state.update(state='completed', artifact=str(archive), validationReport=str(report_file), runtime=str(RUNTIME))
    phase('completed')


if __name__ == '__main__':
    try:
        main()
    except BaseException as error:
        state.update(state='failed', error=str(error))
        phase('failed')
        raise
