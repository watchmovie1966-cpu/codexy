"""Activate the verified versioned CLI after taking consistent history snapshots."""
from pathlib import Path
from datetime import datetime, timezone
import json
import os
import sqlite3
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    runtime = ROOT / 'runtime-0.177.4'
    manifest = json.loads((runtime / 'build-info.json').read_text(encoding='utf-8'))
    assert manifest['upstream'] == 'rust-v0.177.4'
    output = subprocess.check_output([str(runtime / 'bin/codex.exe'), '--version'], text=True, encoding='utf-8').strip()
    assert output == 'codex-cli 0.177.4'
    home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex')))
    backup = home / 'backups' / ('codexy-upgrade-0.177.4-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    backup.mkdir(parents=True, exist_ok=False)
    databases = []
    for source in home.glob('*.sqlite'):
        started = time.monotonic()
        uri = source.resolve().as_uri() + '?mode=ro'
        def progress(status, remaining, total):
            if time.monotonic() - started > 90:
                raise TimeoutError('History snapshot timed out: ' + source.name)
        with sqlite3.connect(uri, uri=True) as reader, sqlite3.connect(backup / source.name) as writer:
            reader.backup(writer, pages=256, progress=progress)
        databases.append(source.name)
    receipt = {'version': '0.177.4', 'directory': runtime.name, 'historySnapshot': str(backup), 'databases': databases}
    temporary = ROOT / 'active-runtime.json.tmp'
    temporary.write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    temporary.replace(ROOT / 'active-runtime.json')
    shortcut = ROOT / 'shortcut-install.json'
    if shortcut.exists():
        metadata = json.loads(shortcut.read_text(encoding='utf-8'))
        metadata['version'] = output
        metadata['activeRuntime'] = runtime.name
        shortcut.write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt), flush=True)


if __name__ == '__main__':
    main()
