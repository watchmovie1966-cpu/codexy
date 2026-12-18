"""Test and build built-in OpenAI header configuration in the isolated Codexy checkout."""
from pathlib import Path
import argparse
import subprocess

import build

ROOT = build.ROOT
SOURCE = ROOT / 'codex-0.177.4'
build.WORKSPACE = SOURCE / 'codex-rs'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['test', 'build', 'fmt'])
    args = parser.parse_args()
    env = build.build_environment(None, 1)
    env['CODEX_BUILD_COMMIT'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=SOURCE, text=True).strip()
    env['CARGO_NET_OFFLINE'] = 'true'
    cargo = str(ROOT / '.toolchain/rustup/toolchains/1.99.1-x86_64-pc-windows-msvc/bin/cargo.exe')
    if args.action == 'fmt':
        command = [cargo, 'fmt', '-p', 'codex-model-provider-info', '-p', 'codex-config', '--', '--check']
    elif args.action == 'test':
        command = [cargo, 'test', '--locked', '--profile', build.PROFILE, '-p', 'codex-model-provider-info', '-p', 'codex-config',
                   '--lib', 'builtin_openai', '--', '--test-threads=1']
    else:
        command = [cargo, 'build', '--locked', '--profile', build.PROFILE,
                   '-p', 'codex-app-server', '--bin', 'codex-app-server']
    build.run(command, env)


if __name__ == '__main__':
    main()
