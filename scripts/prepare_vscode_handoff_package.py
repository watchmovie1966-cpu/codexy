"""Extract the exact CLI archive for the VS Code handoff acceptance test."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import subprocess
import shutil
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def checksum(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    manifest = json.loads((ROOT / 'npm-cli/package.json').read_text(encoding='utf-8'))
    archive = ROOT / 'npm-cli/dist' / ('agentself-codexy-' + manifest['version'] + '.tgz')
    run = ROOT / '.validation' / ('vscode-handoff-package-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    package = run / 'node_modules/@agentself/codexy'
    boundary = package.resolve()
    files = {}
    with tarfile.open(archive) as bundle:
        for member in bundle:
            if member.isdir():
                continue
            if not member.isfile() or not member.name.startswith('package/'):
                raise RuntimeError('Unexpected archive entry')
            relative = member.name.removeprefix('package/')
            target = package / relative
            assert target.resolve().is_relative_to(boundary)
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            files[relative] = checksum(target)
    for target, source in [
        (run / 'node_modules/@openai/codex-win32-x64', ROOT / '.toolchain/official-frontend-0.177.4/package'),
        (package / 'node_modules/ws', ROOT / '.toolchain/npm-deps/ws-8.23.2'),
        (package / 'node_modules/smol-toml', ROOT / 'npm-cli/node_modules/smol-toml')]:
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['node', '-e', "require('node:fs').symlinkSync(process.argv[1],process.argv[2],'junction')", str(source), str(target)], check=True)
    assert json.loads((package / 'provenance.json').read_text())['vscodeHandoffProtocol'] == 1
    receipt = {'version': manifest['version'], 'archive': str(archive), 'sha256': checksum(archive),
               'package': str(package), 'files': files, 'tested': False, 'published': False}
    (ROOT / 'npm-cli/dist/vscode-handoff-candidate.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'package': str(package), 'files': len(files)}), flush=True)


if __name__ == '__main__':
    main()
