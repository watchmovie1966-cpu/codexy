"""Build the 0.177.4 upgrade in its own checkout before activating a runtime."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess

import build

ROOT = build.ROOT
SOURCE = ROOT / 'codex-0.177.4'
VERSION = '0.177.4'
build.WORKSPACE = SOURCE / 'codex-rs'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['fetch', 'fmt', 'build', 'test', 'package'])
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    env = build.build_environment(None, 1)
    env['CODEX_BUILD_COMMIT'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=SOURCE, text=True).strip()
    if args.offline:
        env['CARGO_NET_OFFLINE'] = 'true'
    cargo = str(ROOT / '.toolchain/rustup/toolchains/1.99.1-x86_64-pc-windows-msvc/bin/cargo.exe')
    if args.action == 'fetch':
        build.prepare_prebuilt_v8_checkout(env)
        build.run([cargo, 'fetch', '--locked', '--target', 'x86_64-pc-windows-msvc'], env)
    elif args.action == 'fmt':
        build.run([cargo, 'fmt', '-p', 'codex-app-server', '--', '--check'], env)
    elif args.action in ['build', 'package']:
        if args.action == 'build':
            for binary in ['codex-app-server', 'exec-server']:
                build.run([cargo, 'build', '--locked', '--profile', build.PROFILE, '-p', 'codex-app-server', '--bin', binary], env)
        output = ROOT / 'runtime-0.177.4/bin'
        output.mkdir(parents=True, exist_ok=True)
        if args.action == 'package':
            official = ROOT / '.toolchain/official-frontend-0.177.4'
            provenance = json.loads((official / 'provenance.json').read_text(encoding='utf-8'))
            assert provenance['verified'] and provenance['version'] == VERSION + '-win32-x64'
            shutil.copytree(official / 'package/vendor/x86_64-pc-windows-msvc', output.parent, dirs_exist_ok=True)
        for binary in ['codex-app-server.exe', 'exec-server.exe']:
            shutil.copy2(Path(env['CARGO_TARGET_DIR']) / build.PROFILE / binary, output / binary)
        (output.parent / 'custom-build.json').write_text(json.dumps({'version': VERSION,
            'sourceCommit': env['CODEX_BUILD_COMMIT'], 'sourceCheckout': str(SOURCE)}, indent=2) + '\n', encoding='utf-8')
        if args.action == 'package':
            hashes = {}
            for artifact in output.parent.rglob('*'):
                if artifact.is_file() and artifact.name not in ['build-info.json', 'custom-build.json']:
                    with artifact.open('rb') as stream:
                        hashes[artifact.relative_to(output.parent).as_posix()] = hashlib.file_digest(stream, 'sha256').hexdigest()
            patch = subprocess.check_output(['git', 'diff', 'rust-v0.177.4', 'HEAD'], cwd=SOURCE)
            manifest = {'variant': 'provider-resume', 'official_frontend': provenance,
                'upstream': 'rust-v0.177.4', 'source_commit': env['CODEX_BUILD_COMMIT'],
                'patch_sha256': hashlib.sha256(patch).hexdigest(), 'toolchain': build.TOOLCHAIN,
                'profile': build.PROFILE, 'sha256': hashes}
            (output.parent / 'build-info.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    else:
        build.run([cargo, 'test', '--locked', '--profile', build.PROFILE, '-p', 'codex-app-server',
            '--lib', 'config_manager::provider_tests', '--', '--test-threads=1'], env)
        build.run([cargo, 'test', '--locked', '--profile', build.PROFILE, '-p', 'codex-app-server',
            '--test', 'codexy_provider_resume', '--', '--test-threads=1'], env)


if __name__ == '__main__':
    main()
