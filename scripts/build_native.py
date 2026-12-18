"""Build the included Rust source using either the local portable or a standard MSVC toolchain."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess

import build
from dev_env import ROOT, runtime_root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--activate', action='store_true', help='Select the newly built private runtime after a successful build')
    parser.add_argument('--check', action='store_true', help='Check tool paths and show the build command without compiling')
    options = parser.parse_args()
    lock = json.loads((ROOT / 'dev-lock.json').read_text(encoding='utf-8'))
    environment = build.build_environment(None, 1)
    portable = ROOT / '.toolchain/rustup/toolchains' / (lock['rustToolchain'] + '-x86_64-pc-windows-msvc/bin/cargo.exe')
    cargo = str(portable) if portable.is_file() else shutil.which('cargo')
    if not cargo:
        raise RuntimeError('Install Rust through rustup, including toolchain ' + lock['rustToolchain'])
    command = [cargo]
    if not portable.is_file():
        command += ['+' + lock['rustToolchain']]
    command += ['build', '--locked', '--profile', 'dev-small', '-p', 'codex-cli', '--bin', 'codex',
        '-p', 'codex-app-server', '--bin', 'codex-app-server', '--bin', 'exec-server']
    environment['CODEX_BUILD_COMMIT'] = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip()
    print(subprocess.list2cmdline(command), flush=True)
    if options.check:
        return
    subprocess.run(command, cwd=ROOT / 'codex-0.177.4/codex-rs', env=environment, check=True)
    base = runtime_root()
    destination = ROOT / 'runtime-native'
    if base == destination:
        raise RuntimeError('Select the published development runtime before replacing runtime-native.')
    shutil.copytree(base, destination, dirs_exist_ok=True)
    manifest = json.loads((destination / 'build-info.json').read_text(encoding='utf-8'))
    for name in ['codex.exe', 'codex-app-server.exe', 'exec-server.exe']:
        source = Path(environment['CARGO_TARGET_DIR']) / 'dev-small' / name
        target = destination / 'bin' / name
        shutil.copy2(source, target)
        with target.open('rb') as stream:
            manifest['sha256']['bin/' + name] = hashlib.file_digest(stream, 'sha256').hexdigest()
    manifest.update(codexyNativeControls=True, codexyHotSwitch=True,
        frontendSourceCommit=environment['CODEX_BUILD_COMMIT'])
    diff = subprocess.check_output(['git', '-C', str(ROOT), 'diff', 'HEAD', '--', 'codex-0.177.4'])
    manifest['frontendSourceDiffSHA256'] = hashlib.sha256(diff).hexdigest()
    added = subprocess.check_output(['git', '-C', str(ROOT), 'ls-files', '--others', '--exclude-standard', '--', 'codex-0.177.4'], text=True).splitlines()
    manifest['frontendAddedSourceSHA256'] = {Path(name).relative_to('codex-0.177.4').as_posix(): hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
        for name in added if name.endswith('.rs')}
    (destination / 'build-info.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    if options.activate:
        file = ROOT / 'active-runtime.json'
        active = json.loads(file.read_text(encoding='utf-8'))
        active['directory'] = destination.name
        file.write_text(json.dumps(active, indent=2) + '\n', encoding='utf-8')
    print('Built runtime: ' + str(destination), flush=True)


if __name__ == '__main__':
    main()
