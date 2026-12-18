"""Stage the /vscode frontend with the existing validated backend and helpers."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import os
import shutil
import subprocess

from build import ROOT


def checksum(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    status = json.loads((ROOT / 'logs/vscode-handoff-build-status.json').read_text(encoding='utf-8'))
    if status.get('state') != 'completed':
        raise RuntimeError('The native /vscode build has not completed')
    base = ROOT / 'runtime-0.177.4-account-route'
    destination = ROOT / 'runtime-0.177.4-vscode-handoff'
    for source in base.rglob('*'):
        relative = source.relative_to(base)
        if not source.is_file() or relative.as_posix() in ['bin/codex.exe', 'build-info.json', 'custom-build.json']:
            continue
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            os.link(source, target)
    shutil.copy2(ROOT / '.build/target/dev-small/codex.exe', destination / 'bin/codex.exe')
    manifest = json.loads((base / 'build-info.json').read_text(encoding='utf-8'))
    source_root = ROOT / 'codex-0.177.4'
    manifest.update(composition='Codexy /vscode handoff frontend; existing account-route hot backend',
                    vscodeHandoffProtocol=1, stagedAt=datetime.now(timezone.utc).isoformat(),
                    frontendSourceDiffSHA256=hashlib.sha256(subprocess.check_output(['git', 'diff', 'HEAD'], cwd=source_root)).hexdigest())
    added = subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard'], cwd=source_root, text=True).splitlines()
    manifest['frontendAddedSourceSHA256'] = {name: checksum(source_root / name) for name in added if name.endswith('.rs')}
    manifest['sha256']['bin/codex.exe'] = checksum(destination / 'bin/codex.exe')
    for name in ['codex-app-server.exe', 'exec-server.exe']:
        assert checksum(destination / 'bin' / name) == manifest['sha256']['bin/' + name]
    (destination / 'build-info.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(json.dumps({'runtime': str(destination), 'backendUnchanged': True}), flush=True)


if __name__ == '__main__':
    main()
