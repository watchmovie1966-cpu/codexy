"""Resume a public artifact in bounded parallel ranges, verifying the complete SHA-256."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--prefix', type=Path)
    parser.add_argument('--prefix-bytes', type=int, help='Reuse a previously recorded prefix length when resuming saved ranges')
    parser.add_argument('--bytes', type=int, required=True)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    parsed = urlsplit(args.url)
    if parsed.scheme != 'https' or parsed.hostname not in ['registry.npmjs.org', 'openvsx.eclipsecontent.org', 'open-vsx.org'] or parsed.username:
        raise ValueError('Only the public package registries are allowed')
    output = args.output.resolve()
    if not output.is_relative_to(ROOT.resolve()):
        raise ValueError('The output must stay within the project')
    output.parent.mkdir(parents=True, exist_ok=True)
    parts = output.with_suffix(output.suffix + '.parts')
    parts.mkdir(exist_ok=True)
    prefix_bytes = min(args.prefix.stat().st_size, args.bytes) if args.prefix and args.prefix.is_file() else 0
    if args.prefix_bytes is not None:
        if args.prefix_bytes < 0 or args.prefix_bytes > prefix_bytes:
            raise ValueError('The saved prefix is not available')
        prefix_bytes = args.prefix_bytes
    block = 8 * 1024 * 1024
    ranges = [(start, min(args.bytes - 1, start + block - 1)) for start in range(prefix_bytes, args.bytes, block)]
    print(json.dumps({'stage': 'parallel-public-download', 'prefixBytes': prefix_bytes, 'remainingRanges': len(ranges), 'workers': args.workers}), flush=True)

    def fetch(bounds):
        start, end = bounds
        destination = parts / f'{start}-{end}.part'
        if destination.exists() and destination.stat().st_size == end - start + 1:
            return destination
        for attempt in range(3):
            result = subprocess.run(['curl.exe', '--http1.1', '--location', '--silent', '--show-error',
                '--connect-timeout', '15', '--max-time', '240', '--range', f'{start}-{end}',
                '--header', 'Accept-Encoding: identity', '--output', str(destination),
                '--write-out', '%{http_code}', args.url], capture_output=True, text=True, encoding='utf-8', errors='replace')
            if result.returncode == 0 and result.stdout.strip() == '206' and destination.stat().st_size == end - start + 1:
                return destination
            time.sleep(attempt + 1)
        raise RuntimeError('A public artifact range could not be downloaded completely')

    received = {}
    with ThreadPoolExecutor(max_workers=min(8, max(1, args.workers))) as pool:
        futures = {pool.submit(fetch, bounds): bounds for bounds in ranges}
        for future in as_completed(futures):
            bounds = futures[future]
            received[bounds[0]] = future.result()
            print(json.dumps({'completedRanges': len(received), 'totalRanges': len(ranges)}), flush=True)
    temporary = output.with_suffix(output.suffix + '.tmp')
    digest = hashlib.sha256()
    with temporary.open('wb') as target:
        if prefix_bytes:
            with args.prefix.open('rb') as source:
                remaining = prefix_bytes
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise RuntimeError('The existing public download changed while resuming')
                    target.write(chunk); digest.update(chunk); remaining -= len(chunk)
        for start in sorted(received):
            with received[start].open('rb') as source:
                while chunk := source.read(1024 * 1024):
                    target.write(chunk); digest.update(chunk)
    if temporary.stat().st_size != args.bytes or digest.hexdigest() != args.sha256:
        raise RuntimeError('The complete public artifact does not match the local release')
    temporary.replace(output)
    report = {'file': str(output), 'url': args.url, 'bytes': args.bytes, 'sha256': digest.hexdigest(), 'hashMatches': True}
    output.with_suffix(output.suffix + '.verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
