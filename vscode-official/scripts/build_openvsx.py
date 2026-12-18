"""Create a public release without machine-specific runtime locations."""
from pathlib import Path
import argparse
import hashlib
import json
import io
import re
import shutil
import tarfile
import zipfile

HERE = Path(__file__).resolve().parents[1]


def webview_bundle(archive, release, version, source_sha, publisher):
    bundle = release / f'webview-{version}.tar.xz'
    receipt = bundle.with_suffix('.json')
    if bundle.exists() and receipt.exists():
        cached = json.loads(receipt.read_text(encoding='utf-8'))
        if cached['source_sha256'] == source_sha and cached.get('publisher', 'agentself') == publisher:
            with bundle.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() == cached['sha256']:
                    return bundle, cached
    # A runtime-only release does not need to recompress unchanged UI assets.
    # Compare every transformed asset byte before reusing an earlier archive.
    identity = hashlib.sha256()
    source_files = source_bytes = 0
    for entry in archive.infolist():
        if not entry.filename.startswith('extension/webview/') or entry.is_dir():
            continue
        data = archive.read(entry)
        if entry.filename.endswith(('.js', '.json', '.html')):
            data = data.replace(b'codexy-local.codexy', (publisher + '.codexy').encode())
        name = entry.filename.removeprefix('extension/')
        identity.update(name.encode('utf-8') + b'\0' + hashlib.sha256(data).digest())
        source_files += 1
        source_bytes += len(data)
    for previous_receipt in sorted(release.glob('webview-*.tar.json')):
        previous = json.loads(previous_receipt.read_text(encoding='utf-8'))
        previous_bundle = previous_receipt.with_suffix('.xz')
        if (previous.get('publisher', 'agentself') != publisher
                or previous.get('tree_sha256') != identity.hexdigest()
                or previous.get('files') != source_files
                or previous.get('uncompressed_bytes') != source_bytes
                or not previous_bundle.is_file()):
            continue
        with previous_bundle.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != previous['sha256']:
                continue
        if previous_bundle != bundle:
            reusable = bundle.with_suffix('.xz.tmp')
            shutil.copyfile(previous_bundle, reusable)
            reusable.replace(bundle)
        previous.update(source_sha256=source_sha, publisher=publisher)
        receipt.write_text(json.dumps(previous, indent=2) + '\n', encoding='utf-8')
        print(f'Reused byte-identical UI archive: {source_files} assets verified', flush=True)
        return bundle, previous
    temp = bundle.with_suffix('.xz.tmp')
    tree = hashlib.sha256()
    files = total = 0
    print('Compressing complete webview assets into one lossless XZ archive', flush=True)
    with tarfile.open(temp, 'w:xz', preset=6, format=tarfile.PAX_FORMAT) as target:
        for entry in archive.infolist():
            if not entry.filename.startswith('extension/webview/') or entry.is_dir():
                continue
            data = archive.read(entry)
            if entry.filename.endswith(('.js', '.json', '.html')):
                data = data.replace(b'codexy-local.codexy', (publisher + '.codexy').encode())
            name = entry.filename.removeprefix('extension/')
            member = tarfile.TarInfo(name)
            member.size = len(data)
            member.mode = 0o644
            target.addfile(member, io.BytesIO(data))
            tree.update(name.encode('utf-8') + b'\0' + hashlib.sha256(data).digest())
            files += 1
            total += len(data)
            if files % 2000 == 0:
                print(f'Compressed {files} webview files', flush=True)
    temp.replace(bundle)
    with bundle.open('rb') as stream:
        sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    info = {'source_sha256': source_sha, 'publisher': publisher, 'sha256': sha, 'files': files,
            'uncompressed_bytes': total, 'tree_sha256': tree.hexdigest()}
    receipt.write_text(json.dumps(info, indent=2) + '\n', encoding='utf-8')
    print(f'Lossless asset archive: {bundle.stat().st_size} bytes, {files} files', flush=True)
    return bundle, info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publisher', default='aiself', help='Open VSX namespace owned by the publishing account')
    parser.add_argument('--skip-assets', action='store_true', help='Reuse extracted UI assets after a metadata-only change')
    parser.add_argument('--compression-level', type=int, choices=range(10), default=9)
    parser.add_argument('--unpacked-assets', action='store_true', help='Keep webview files unpacked for registries with a larger size limit')
    args = parser.parse_args()
    publisher = args.publisher
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9$+~-]*', publisher):
        raise ValueError('Invalid publisher namespace')
    extension_id = publisher + '.codexy'
    info = json.loads((HERE / 'dist/package-info.json').read_text(encoding='utf-8'))
    version = info['version']
    source = Path(info['vsix'])
    with source.open('rb') as stream:
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == info['sha256']
    release = HERE / '.release'
    if publisher != 'agentself':
        release = release / publisher
    release.mkdir(parents=True, exist_ok=True)
    output = release / f'codexy-{version}-win32-x64.vsix'
    temporary = output.with_suffix('.vsix.tmp')
    stage = release / (version + ('' if args.unpacked_assets else '-bundled'))
    readme = (HERE / 'README.openvsx.md').read_bytes()
    for previous in ['agentself', 'aiself']:
        readme = readme.replace((previous + '.codexy').encode(), extension_id.encode()).replace(('由 ' + previous + ' 发布').encode(), ('由 ' + publisher + ' 发布').encode())
    print(f'Preparing {extension_id} {version}, compression level {args.compression_level}', flush=True)
    with zipfile.ZipFile(source) as archive, zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED, compresslevel=args.compression_level) as target:
        if not args.unpacked_assets:
            bundle, bundle_info = webview_bundle(archive, release, version, info['sha256'], publisher)
            target.write(bundle, 'extension/webview.tar.xz', compress_type=zipfile.ZIP_STORED)
            for name in ['assets.cjs', 'assets.py']:
                target.write(HERE / 'src' / name, 'extension/out/codexy-' + name)
        for entry in archive.infolist():
            name = entry.filename
            if not args.unpacked_assets and name.startswith('extension/webview/'):
                continue
            if name == 'extension/package.json':
                package = json.loads(archive.read(entry))
                package.pop('__metadata', None)
                package['publisher'] = publisher
                package['displayName'] = 'Codexy'
                package['description'] = '连接外置 Codexy 定制运行时，在同一聊天中切换官方和自定义模型来源。Windows x64，需配置运行时及实验 API。'
                prop = package['contributes']['configuration']['properties']['codexy.cliExecutable']
                prop['description'] = 'Codexy CLI 的绝对路径，指向匹配运行时 bin 目录中的 codex.exe。'
                data = json.dumps(package, ensure_ascii=False, indent=2).encode('utf-8')
            elif name == 'extension/out/codexy-runtime.json':
                data = json.dumps({'backend': '', 'cli': '', 'python': ''}, indent=2).encode('utf-8')
            elif name == 'extension/codexy-provenance.json':
                provenance = json.loads(archive.read(entry))
                provenance['source'] = f"Official Open VSX {provenance['upstream_version']} win32-x64 snapshot"
                provenance['release_extension'] = extension_id
                # Detailed asset hashes remain in the local audit receipt. A hash
                # next to a vendor icon name can resemble an API token to scanners.
                provenance.pop('source_stats', None)
                provenance.pop('source_sha256', None)
                if not args.unpacked_assets:
                    provenance['compressed_webview'] = {key: value for key, value in bundle_info.items() if key != 'source_sha256'}
                data = json.dumps(provenance, indent=2).encode('utf-8')
            elif name == 'extension/README.md':
                data = readme
            elif name == 'extension/out/codexy-runtime.cjs':
                data = (HERE / 'src/runtime.cjs').read_bytes()
            elif name == 'extension/out/codexy-vscode-handoff.cjs':
                data = (HERE.parent / 'npm-cli/lib/vscode-handoff.cjs').read_bytes()
            elif name == 'extension/out/codexy-extension.cjs' and not args.unpacked_assets:
                data = archive.read(entry)
                anchor = b'async function activate(context) {'
                assert data.count(anchor) == 1
                data = data.replace(anchor, anchor + b'\n  await require("./codexy-assets.cjs").ensure(context);')
            elif name == '[Content_Types].xml' and not args.unpacked_assets:
                data = archive.read(entry)
                if b'Extension="xz"' not in data:
                    assert data.count(b'</Types>') == 1
                    data = data.replace(b'</Types>', b'<Default Extension="xz" ContentType="application/x-xz"/></Types>')
            elif name.endswith(('.js', '.cjs', '.json', '.html', '.vsixmanifest')):
                data = archive.read(entry)
            else:
                with archive.open(entry) as src, target.open(name, 'w') as dst:
                    shutil.copyfileobj(src, dst)
                continue
            data = data.replace(b'codexy-local.codexy', extension_id.encode())
            if name == 'extension.vsixmanifest':
                data = data.replace(b'Publisher="codexy-local"', ('Publisher="' + publisher + '"').encode())
            target.writestr(name, data)
    temporary.replace(output)
    print(f'Public package: {output.stat().st_size} bytes; extracting clean version stage', flush=True)
    with zipfile.ZipFile(output) as archive:
        for entry in archive.infolist():
            if entry.filename.startswith('extension/'):
                if args.skip_assets and entry.filename.startswith(('extension/webview/', 'extension/resources/', 'extension/syntaxes/')):
                    continue
                archive.extract(entry, stage)
    with output.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    (release / 'package-info.json').write_text(json.dumps({'publisher': publisher, 'version': version,
        'vsix': str(output), 'sha256': digest, 'stage': str(stage / 'extension')}, indent=2) + '\n', encoding='utf-8')
    print(output, flush=True)


if __name__ == '__main__':
    main()
