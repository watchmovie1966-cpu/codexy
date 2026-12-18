"""Resume an anonymous public download in checked byte ranges, then verify SHA256."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import argparse
import hashlib
import json
import ipaddress
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit

import requests


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url')
    parser.add_argument('destination', type=Path)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--bytes', type=int, required=True)
    parser.add_argument('--workers', type=int, default=12)
    parser.add_argument('--chunk-bytes', type=int, default=1024 * 1024)
    parser.add_argument('--proxy')
    parser.add_argument('--curl', action='store_true', help='Use the system TLS stack, including CONNECT to a selected CDN address')
    parser.add_argument('--connect-address', help='Use this DNS-verified IP for the URL host; preserve TLS hostname verification')
    options = parser.parse_args()
    if options.connect_address:
        ipaddress.ip_address(options.connect_address)
        origin = urlsplit(options.url).hostname
        resolve = socket.getaddrinfo
        def getaddrinfo(host, port, *args, **kwargs):
            return resolve(options.connect_address if host == origin else host, port, *args, **kwargs)
        socket.getaddrinfo = getaddrinfo
    target = options.destination.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and target.stat().st_size == options.bytes and digest(target) == options.sha256:
        print('Existing public download matches SHA256', flush=True)
        return
    chunk_size = options.chunk_bytes
    if chunk_size <= 0:
        parser.error('--chunk-bytes must be positive')
    parts = target.with_name(target.name + '.parts-' + options.sha256[:16] + f'-c{chunk_size}')
    parts.mkdir(exist_ok=True)
    count = (options.bytes + chunk_size - 1) // chunk_size
    local = threading.local()

    def fetch(index):
        start = index * chunk_size
        end = min(options.bytes, start + chunk_size) - 1
        part = parts / f'{index:05}.part'
        size = end - start + 1
        if part.is_file() and part.stat().st_size == size:
            return size
        if not hasattr(local, 'http'):
            local.http = requests.Session()
            local.http.trust_env = False
            if options.proxy:
                local.http.proxies.update(http=options.proxy, https=options.proxy)
        for attempt in range(6):
            try:
                if options.curl:
                    temporary = part.with_suffix('.tmp')
                    headers = part.with_suffix('.headers')
                    command = ['curl.exe', '--silent', '--show-error', '--fail', '--connect-timeout', '10', '--max-time', '60',
                        '--range', f'{start}-{end}', '--header', 'Accept-Encoding: identity',
                        '--output', str(temporary), '--dump-header', str(headers)]
                    command += ['--proxy', options.proxy] if options.proxy else ['--noproxy', '*']
                    if options.connect_address:
                        command += ['--connect-to', f'{urlsplit(options.url).hostname}:443:{options.connect_address}:443']
                    result = subprocess.run([*command, options.url], capture_output=True)
                    correct_range = f'content-range: bytes {start}-{end}/{options.bytes}'
                    if (result.returncode or not temporary.is_file() or temporary.stat().st_size != size
                            or correct_range not in headers.read_text().lower()):
                        raise ValueError('Incomplete public byte range')
                    temporary.replace(part)
                    return size
                response = local.http.get(options.url, headers={
                    'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity',
                }, timeout=(15, 45))
                response.raise_for_status()
                if response.status_code != 206 or response.headers.get('Content-Range') != f'bytes {start}-{end}/{options.bytes}':
                    raise ValueError('Server did not return the requested public byte range')
                if len(response.content) != size:
                    raise ValueError('Incomplete public byte range')
                temporary = part.with_suffix('.tmp')
                temporary.write_bytes(response.content)
                temporary.replace(part)
                return size
            except (requests.RequestException, ValueError):
                if attempt == 5:
                    raise
                time.sleep(min(attempt + 1, 5))

    total = 0
    previous = 0
    with ThreadPoolExecutor(max_workers=options.workers) as pool:
        for completed in as_completed([pool.submit(fetch, i) for i in range(count)]):
            total += completed.result()
            if total // (16 * 1024 * 1024) != previous or total == options.bytes:
                previous = total // (16 * 1024 * 1024)
                print(json.dumps({'downloadedBytes': total, 'expectedBytes': options.bytes}), flush=True)
    temporary = target.with_suffix(target.suffix + '.assembling')
    with temporary.open('wb') as output:
        for index in range(count):
            output.write((parts / f'{index:05}.part').read_bytes())
    actual = digest(temporary)
    if actual != options.sha256:
        raise RuntimeError('Public download does not match the validated archive')
    temporary.replace(target)
    print(json.dumps({'publicDownloadVerified': True, 'bytes': options.bytes, 'sha256': actual, 'file': str(target)}), flush=True)


if __name__ == '__main__':
    main()
