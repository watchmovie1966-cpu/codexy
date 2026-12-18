"""Bundle the validated Windows runtime and compile its process-lifetime wrapper."""
from pathlib import Path
import hashlib
import argparse
import importlib.util
import json
import os
import shutil
import subprocess

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, help='Validated runtime to package')
    parser.add_argument('--brotli-quality', type=int, choices=range(4, 12), default=10)
    args = parser.parse_args()
    active = ROOT / 'active-runtime.json'
    runtime = ROOT / 'runtime'
    if active.exists():
        runtime = ROOT / json.loads(active.read_text(encoding='utf-8'))['directory']
    if args.runtime:
        runtime = args.runtime.resolve(strict=True)
    specification = importlib.util.spec_from_file_location('codex_build_environment', ROOT / 'scripts/build.py')
    build = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(build)
    work = HERE / '.build'
    work.mkdir(exist_ok=True)
    vendor = HERE / 'vendor'
    vendor.mkdir(exist_ok=True)
    env = build.build_environment(None, 1)
    compiler = shutil.which('cl.exe', path=env['PATH'])
    if not compiler:
        raise RuntimeError('The portable MSVC compiler is unavailable')
    subprocess.run([compiler, '/nologo', '/W4', '/O1', '/MT', '/utf-8',
        str(HERE / 'native/job-runner.c'), '/Fo:' + str(work / 'job-runner.obj'),
        '/Fe:' + str(vendor / 'job-runner.exe')], cwd=work, env=env, check=True)
    upstream = json.loads((runtime / 'build-info.json').read_text(encoding='utf-8'))
    manifest = json.loads((HERE / 'package.json').read_text(encoding='utf-8'))
    expected = manifest['dependencies']['@openai/codex-win32-x64'].rsplit('@', 1)[1]
    assert upstream['official_frontend']['version'] == expected
    base_version = upstream['upstream'].removeprefix('rust-v')
    print('Compressing the validated Windows runtime without changing its bytes', flush=True)
    cache_path = work / 'compressed-runtime.json'
    cache = json.loads(cache_path.read_text(encoding='utf-8')) if cache_path.exists() else {}
    compressed = {}
    for relative, expected in upstream['sha256'].items():
        if relative not in ['bin/codex-app-server.exe', 'bin/exec-server.exe'] and not (
                upstream.get('codexyNativeControls') and relative == 'bin/codex.exe'):
            continue
        source = runtime / relative
        with source.open('rb') as stream:
            actual = hashlib.file_digest(stream, 'sha256').hexdigest()
        if actual != expected:
            raise ValueError('Runtime differs from the validated build: ' + relative)
        target = vendor / 'patch-br' / (relative + '.br')
        target.parent.mkdir(parents=True, exist_ok=True)
        previous = cache.get(relative, {})
        valid = target.exists() and previous.get('sha256') == actual and previous.get('quality') == args.brotli_quality
        if valid:
            with target.open('rb') as stream:
                valid = hashlib.file_digest(stream, 'sha256').hexdigest() == previous.get('compressedSha256')
        if not valid:
            print('Compressing ' + relative, flush=True)
            subprocess.run(['node', str(HERE / 'scripts/compress_runtime.cjs'), str(source), str(target), str(args.brotli_quality)], check=True)
        with target.open('rb') as stream:
            packed_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
        compressed[relative] = {'sha256': actual, 'compressedSha256': packed_sha, 'quality': args.brotli_quality,
                                'compressedBytes': target.stat().st_size, 'uncompressedBytes': source.stat().st_size}
        cache[relative] = compressed[relative]
        cache_path.write_text(json.dumps(cache, indent=2) + '\n', encoding='utf-8')
        print(f'Compressed {relative}: {target.stat().st_size} bytes', flush=True)
    shutil.copy2(ROOT / 'codex-0.177.4/LICENSE', HERE / 'LICENSE')
    notice = (ROOT / 'codex-0.177.4/NOTICE').read_text(encoding='utf-8')
    (HERE / 'NOTICE').write_text(notice + '\nCodexy changes: same-thread provider switching, native provider/account/vscode slash commands, explicit in-process credential reload and VS Code continuation, built-in OpenAI request-header configuration; independent Node.js launcher and Windows Job Object cleanup.\n', encoding='utf-8')
    receipt = {'package': '@agentself/codexy', 'baseVersion': base_version, 'platform': 'win32-x64',
        'officialFrontend': upstream['official_frontend'], 'nativeControls': upstream.get('codexyNativeControls', False),
        'hotSwitch': upstream.get('codexyHotSwitch', False),
        'vscodeHandoffProtocol': upstream.get('vscodeHandoffProtocol'),
        'builtinOpenaiHeaders': upstream.get('builtinOpenaiHeaders', False),
        'configurationFile': 'CODEX_HOME/codexy.toml',
        'runtimeSHA256': upstream['sha256'], 'runtimeCompression': 'brotli', 'compressedRuntime': compressed}
    if upstream.get('codexyNativeControls'):
        receipt['nativeFrontend'] = {key: upstream[key] for key in [
            'frontendSourceCommit', 'frontendSourceDiffSHA256', 'frontendAddedSourceSHA256']}
    (HERE / 'provenance.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    (HERE / 'dist').mkdir(exist_ok=True)
    subprocess.run(['npm.cmd', 'pack', '--json', '--ignore-scripts', '--pack-destination', str(HERE / 'dist')], cwd=HERE, check=True)


if __name__ == '__main__':
    main()
