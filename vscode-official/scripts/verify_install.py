"""Verify the completed VSIX against its installed copy and original extension."""
from pathlib import Path
import argparse
from datetime import datetime, timezone
import hashlib
import json
import zipfile
from build import VERSION

HERE = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--official-baseline', type=Path, default=HERE.parent / '.build/vscode-official-before.json')
    options = parser.parse_args()
    package_info = json.loads((HERE / 'dist/package-info.json').read_text(encoding='utf-8'))
    vsix = Path(package_info['vsix'])
    assert digest(vsix) == package_info['sha256']
    installed = next(p.parent for p in (Path.home() / '.vscode/extensions').glob(f'codexy-local.codexy-{VERSION}*/package.json'))
    count = 0
    print('Comparing installed extension with completed VSIX', flush=True)
    with zipfile.ZipFile(vsix) as archive:
        for entry in archive.infolist():
            if not entry.filename.startswith('extension/') or entry.is_dir():
                continue
            relative = entry.filename.removeprefix('extension/')
            file = installed / relative
            assert file.is_file(), relative
            if relative == 'package.json':
                actual = json.loads(file.read_text(encoding='utf-8'))
                actual.pop('__metadata', None)
                assert actual == json.loads(archive.read(entry)), 'Installed manifest differs'
            else:
                with archive.open(entry) as stream:
                    expected = hashlib.file_digest(stream, 'sha256').hexdigest()
                assert digest(file) == expected, 'Installed file differs: ' + relative
            count += 1
    before = json.loads(options.official_baseline.read_text(encoding='utf-8'))
    assert all(digest(Path(path)) == expected for path, expected in before.items())
    gui = json.loads((HERE / 'dist/gui-validation.json').read_text(encoding='utf-8'))
    assert gui['completed'] and gui['codexyVersion'] == VERSION and gui['installedFilesUsed']
    assert gui['sourceVersion'] == package_info['upstream_version']
    report = {**package_info, 'installedPath': str(installed), 'installedFilesVerified': count,
        'verifiedAt': datetime.now(timezone.utc).isoformat(), 'officialExtensionUnmodified': True,
        'runtimeArgvAuthorization': 'codexy-local.codexy',
        'guiValidation': str(HERE / 'dist/gui-validation.json'), 'guiValidationRoot': gui['root'],
        'officialBaseline': str(options.official_baseline.resolve())}
    (HERE / 'install-info.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
