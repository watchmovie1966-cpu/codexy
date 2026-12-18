"""Fetch a verified official Windows IDE snapshot into a versioned build directory."""
from pathlib import Path
import argparse
import concurrent.futures
import hashlib
import json
import re
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'\d+\.\d+\.\d+', args.version):
        raise ValueError('Expected an official extension version')
    url = 'https://open-vsx.org/api/openai/chatgpt/win32-x64/' + args.version
    with urllib.request.urlopen(url, timeout=30) as response:
        meta = json.load(response)
    assert (meta['namespace'], meta['name'], meta['version'], meta['targetPlatform']) == (
        'openai', 'chatgpt', args.version, 'win32-x64')
    with urllib.request.urlopen(meta['files']['sha256'], timeout=30) as response:
        expected = response.read().decode().split()[0]
    output = ROOT / '.build' / ('vscode-' + args.version)
    output.mkdir(parents=True, exist_ok=True)
    archive = output / 'upstream.vsix'
    valid = False
    if archive.exists():
        with archive.open('rb') as stream:
            valid = hashlib.file_digest(stream, 'sha256').hexdigest() == expected
    if not valid:
        request = urllib.request.Request(meta['files']['download'], headers={'Range': 'bytes=0-0'})
        with urllib.request.urlopen(request, timeout=45) as response:
            if response.status != 206:
                raise RuntimeError('The official registry did not support a ranged package download')
            size = int(response.headers['Content-Range'].rsplit('/', 1)[1])
        chunk_size = 4 * 1024 * 1024

        def fetch(start):
            end = min(start + chunk_size, size) - 1
            for attempt in range(4):
                try:
                    request = urllib.request.Request(meta['files']['download'], headers={'Range': f'bytes={start}-{end}'})
                    with urllib.request.urlopen(request, timeout=90) as response:
                        assert response.status == 206
                        assert response.headers['Content-Range'] == f'bytes {start}-{end}/{size}'
                        data = response.read()
                    assert len(data) == end - start + 1
                    return start, data
                except Exception:
                    if attempt == 3:
                        raise
                    time.sleep(attempt + 1)

        temporary = archive.with_suffix('.vsix.part')
        received = 0
        with temporary.open('wb') as stream, concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            stream.truncate(size)
            jobs = [pool.submit(fetch, start) for start in range(0, size, chunk_size)]
            for job in concurrent.futures.as_completed(jobs):
                start, data = job.result()
                stream.seek(start)
                stream.write(data)
                received += len(data)
                if received % (16 * 1024 * 1024) == 0 or received == size:
                    print(f'Official IDE download {received // 1024**2}/{size // 1024**2} MiB', flush=True)
        with temporary.open('rb') as stream:
            assert hashlib.file_digest(stream, 'sha256').hexdigest() == expected
        temporary.replace(archive)
    destination = output / 'upstream'
    with zipfile.ZipFile(archive) as package:
        for entry in package.infolist():
            name = entry.filename
            if entry.is_dir():
                continue
            if not (name.startswith(('extension/out/', 'extension/webview/', 'extension/resources/', 'extension/syntaxes/'))
                or name in ['extension/package.json', 'extension/LICENSE.md']):
                continue
            if not (destination / name).resolve().is_relative_to(destination.resolve()):
                raise ValueError('Unsafe official package entry')
            package.extract(entry, destination)
    (output / 'receipt.json').write_text(json.dumps({'version': args.version, 'sha256': expected,
        'registry': url, 'source': str(destination / 'extension')}, indent=2) + '\n', encoding='utf-8')
    print('Verified official IDE snapshot: ' + str(destination / 'extension'), flush=True)


if __name__ == '__main__':
    main()
