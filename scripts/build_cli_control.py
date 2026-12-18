"""Build and stage the native CLI commands without replacing an active runtime."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import build

ROOT = build.ROOT
SOURCE = ROOT / 'codex-0.177.4'
build.WORKSPACE = SOURCE / 'codex-rs'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['build', 'test', 'stage'])
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--status', type=Path, help='Write a durable build status receipt')
    parser.add_argument('--hot', action='store_true', help='Build the process-preserving credential reload backend too')
    args = parser.parse_args()
    env = build.build_environment(None, 1)
    env['CODEX_BUILD_COMMIT'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=SOURCE, text=True).strip()
    if args.offline:
        env['CARGO_NET_OFFLINE'] = 'true'
    cargo = ROOT / '.toolchain/rustup/toolchains/1.99.1-x86_64-pc-windows-msvc/bin/cargo.exe'
    if args.action == 'build':
        status = {'state': 'running', 'pid': os.getpid(), 'startedAt': datetime.now(timezone.utc).isoformat()}
        if args.status:
            args.status.write_text(json.dumps(status), encoding='utf-8')
        try:
            command = [str(cargo), 'build', '--locked', '--profile', build.PROFILE, '-p', 'codex-cli', '--bin', 'codex']
            if args.hot:
                command += ['-p', 'codex-app-server', '--bin', 'codex-app-server', '--bin', 'exec-server']
            build.run(command, env)
            status['state'] = 'completed'
        except BaseException:
            status['state'] = 'failed'
            raise
        finally:
            status['finishedAt'] = datetime.now(timezone.utc).isoformat()
            if args.status:
                args.status.write_text(json.dumps(status), encoding='utf-8')
    elif args.action == 'test':
        subprocess.run(['node', '--test', str(ROOT / 'npm-cli/tests/control.test.cjs')], check=True)
        subprocess.run([sys.executable, str(ROOT / 'npm-cli/tests/validate_controls.py'), '--runtime',
            str(ROOT / 'runtime-0.177.4-cli-switch')], check=True)
    else:
        base = ROOT / 'runtime-0.177.4'
        destination = ROOT / ('runtime-0.177.4-hot' if args.hot else 'runtime-0.177.4-cli-switch')
        frontend = Path(env['CARGO_TARGET_DIR']) / build.PROFILE / 'codex.exe'
        if not frontend.is_file():
            raise RuntimeError('Build the native frontend first')
        # Hard link immutable helpers on this volume. Metadata and the changed frontend
        # are independent copies; do not modify linked helpers in place.
        for source in base.rglob('*'):
            relative = source.relative_to(base)
            target = destination / relative
            changed = ['bin/codex.exe', 'build-info.json', 'custom-build.json']
            if args.hot:
                changed += ['bin/codex-app-server.exe', 'bin/exec-server.exe']
            if not source.is_file() or relative.as_posix() in changed:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                os.link(source, target)
        shutil.copy2(frontend, destination / 'bin/codex.exe')
        if args.hot:
            for name in ['codex-app-server.exe', 'exec-server.exe']:
                shutil.copy2(Path(env['CARGO_TARGET_DIR']) / build.PROFILE / name, destination / 'bin' / name)
        manifest = json.loads((base / 'build-info.json').read_text(encoding='utf-8'))
        manifest['composition'] = 'Codexy native TUI commands; existing provider-resume backend and official helpers'
        manifest['codexyNativeControls'] = True
        manifest['codexyHotSwitch'] = args.hot
        manifest['frontendSourceCommit'] = env['CODEX_BUILD_COMMIT']
        manifest['frontendSourceDiffSHA256'] = hashlib.sha256(subprocess.check_output(['git', 'diff', 'HEAD'], cwd=SOURCE)).hexdigest()
        added = subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard'], cwd=SOURCE, text=True).splitlines()
        manifest['frontendAddedSourceSHA256'] = {name: hashlib.sha256((SOURCE / name).read_bytes()).hexdigest()
            for name in added if name.endswith('.rs')}
        with frontend.open('rb') as stream:
            manifest['sha256']['bin/codex.exe'] = hashlib.file_digest(stream, 'sha256').hexdigest()
        if args.hot:
            for name in ['codex-app-server.exe', 'exec-server.exe']:
                with (destination / 'bin' / name).open('rb') as stream:
                    manifest['sha256']['bin/' + name] = hashlib.file_digest(stream, 'sha256').hexdigest()
        (destination / 'build-info.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        print(destination, flush=True)


if __name__ == '__main__':
    main()
