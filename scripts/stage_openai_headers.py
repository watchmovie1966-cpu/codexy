"""Stage the changed backend beside the existing validated Codexy frontend and helpers."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import shutil

from build import ROOT


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    active = json.loads((ROOT / 'active-runtime.json').read_text(encoding='utf-8'))
    source = ROOT / active['directory']
    output = ROOT / 'runtime-0.177.4-openai-headers'
    if output.exists():
        raise RuntimeError('The destination runtime already exists; do not overwrite an active runtime')
    binary = ROOT / '.build/target/dev-small/codex-app-server.exe'
    verified = json.loads((ROOT / 'compat/openai-headers-validation.json').read_text(encoding='utf-8'))
    if not verified['completed'] or digest(binary) != verified['binarySHA256']:
        raise RuntimeError('The newly built backend has not passed request-header validation')
    for file in source.rglob('*'):
        if not file.is_file():
            continue
        relative = file.relative_to(source)
        if relative.as_posix() in ['bin/codex-app-server.exe', 'build-info.json', 'custom-build.json']:
            continue
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(file, target)
    shutil.copy2(binary, output / 'bin/codex-app-server.exe')
    manifest = json.loads((source / 'build-info.json').read_text(encoding='utf-8'))
    manifest.update(composition='Existing Codexy frontend and helpers; backend with built-in OpenAI header configuration',
                    builtinOpenaiHeaders=True, stagedAt=datetime.now(timezone.utc).isoformat(),
                    headerValidation=verified['report'])
    manifest['sha256']['bin/codex-app-server.exe'] = digest(output / 'bin/codex-app-server.exe')
    (output / 'build-info.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'runtime': str(output), 'backendSHA256': manifest['sha256']['bin/codex-app-server.exe'],
                      'headerValidation': verified['report']}), flush=True)


if __name__ == '__main__':
    main()
