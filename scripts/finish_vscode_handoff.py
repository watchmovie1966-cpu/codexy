"""Activate /vscode only after exact CLI payload and installed extension acceptance."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def checksum(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(file, value):
    temporary = file.with_suffix(file.suffix + '.vscode-handoff.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8', newline='\n')
    temporary.replace(file)


def main():
    gui = json.loads((ROOT / 'vscode-official/dist/handoff-validation.json').read_text(encoding='utf-8'))
    installed = json.loads((ROOT / 'vscode-official/install-info.json').read_text(encoding='utf-8'))
    assert gui['completed'] and gui['installedFilesUsed'] and gui['codexyVersion'] == installed['version'] == '0.8.0'
    run = Path(gui['root'])
    assert run.resolve().is_relative_to((ROOT / '.validation').resolve())
    cli = json.loads((run / 'cli-handoff-report.json').read_text(encoding='utf-8'))
    candidate = json.loads((ROOT / 'npm-cli/dist/vscode-handoff-candidate.json').read_text(encoding='utf-8'))
    assert cli['completed'] and cli['packagedRuntimeAssembled'] and cli['sourceProcessesStopped']
    assert cli['package'] == candidate['package'] and cli['threadId'] == gui['threadId']
    assert checksum(Path(candidate['archive'])) == candidate['sha256']
    for relative, expected in candidate['files'].items():
        assert checksum(Path(candidate['package']) / relative) == expected, relative
    runtime = ROOT / 'runtime-0.177.4-vscode-handoff'
    manifest = json.loads((runtime / 'build-info.json').read_text(encoding='utf-8'))
    assert manifest['vscodeHandoffProtocol'] == 1
    assert checksum(runtime / 'bin/codex.exe') == manifest['sha256']['bin/codex.exe']
    control_path = ROOT / '.validation/cli-controls-20261216-051117/report.json'
    control = json.loads(control_path.read_text(encoding='utf-8'))
    assert control['completed'] and control['backendProcessUnchanged'] and control['frontendProcessUnchanged']
    package_info = {**candidate, 'tested': True, 'validationReport': str(run / 'report.json'),
                    'cliValidationReport': str(run / 'cli-handoff-report.json'), 'runtime': str(runtime)}
    write_json(ROOT / 'npm-cli/dist/package-info.json', package_info)
    active_file = ROOT / 'active-runtime.json'
    active = json.loads(active_file.read_text(encoding='utf-8'))
    assert active['directory'] in ['runtime-0.177.4-account-route', runtime.name], 'Active runtime changed independently'
    backup = ROOT / 'logs/active-runtime-before-vscode-handoff.json'
    if not backup.exists():
        write_json(backup, active)
    active.update(directory=runtime.name, cliPackageVersion=candidate['version'],
                  vscodeHandoffValidation=str(run / 'report.json'), nativeControlValidation=str(control_path),
                  activatedAt=datetime.now(timezone.utc).isoformat())
    write_json(active_file, active)
    shortcut_file = ROOT / 'shortcut-install.json'
    shortcut = json.loads(shortcut_file.read_text(encoding='utf-8'))
    shortcut.update(activeRuntime=runtime.name, cliPackageVersion=candidate['version'])
    write_json(shortcut_file, shortcut)
    version = subprocess.check_output([shortcut['command'], '--version'], text=True).strip()
    assert '0.177.4' in version
    receipt = {'completed': True, 'cliPackageVersion': candidate['version'], 'extensionVersion': installed['version'],
               'activeRuntime': runtime.name, 'commandVersion': version, 'validation': str(run / 'report.json'),
               'cliArchive': candidate['archive'], 'cliArchiveSHA256': candidate['sha256'], 'published': False}
    write_json(ROOT / 'logs/vscode-handoff-activation.json', receipt)
    print(json.dumps(receipt), flush=True)


if __name__ == '__main__':
    main()
