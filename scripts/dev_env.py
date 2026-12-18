"""Resolve generated development paths without machine-specific install receipts."""
from pathlib import Path
import argparse
import json
import os
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]


def runtime_root():
    if os.environ.get('CODEXY_RUNTIME_ROOT'):
        return Path(os.environ['CODEXY_RUNTIME_ROOT']).resolve()
    active = ROOT / 'active-runtime.json'
    if active.is_file():
        return (ROOT / json.loads(active.read_text(encoding='utf-8'))['directory']).resolve()
    raise RuntimeError('Run python scripts/bootstrap_dev.py to prepare the development runtime.')


def code_executable():
    configured = os.environ.get('CODEXY_VSCODE_TEST_EXE')
    if configured:
        return Path(configured).resolve(strict=True)
    bundled = ROOT / '.toolchain/vscode-test/Code.exe'
    if bundled.is_file():
        return bundled
    command = shutil.which('code')
    if command:
        candidate = Path(command).resolve().parent.parent / 'Code.exe'
        if candidate.is_file():
            return candidate
    candidate = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'Programs/Microsoft VS Code/Code.exe'
    if candidate.is_file():
        return candidate
    raise RuntimeError('Install VS Code and its code command, or set CODEXY_VSCODE_TEST_EXE to Code.exe.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', action='store_true')
    parser.add_argument('--code', action='store_true')
    args = parser.parse_args()
    print(code_executable() if args.code else runtime_root())
