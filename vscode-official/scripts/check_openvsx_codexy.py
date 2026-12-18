"""Check public Codexy visibility independently from submission acceptance."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import argparse
import hashlib
import json
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parents[1]


def inspect(url, head=False):
    result = {'url': url}
    try:
        request = urllib.request.Request(url, headers={'Cache-Control': 'no-cache'}, method='HEAD' if head else 'GET')
        with urllib.request.urlopen(request, timeout=35) as response:
            result['status'] = response.status
            if head:
                result['contentLength'] = response.headers.get('Content-Length')
            else:
                data = json.load(response)
                result.update({key: data[key] for key in ['namespace', 'name', 'version', 'active', 'downloadable',
                              'warning', 'error', 'files', 'timestamp', 'totalSize'] if key in data})
                if 'extensions' in data:
                    result['extensions'] = [{key: value.get(key) for key in ['namespace', 'name', 'version', 'url']}
                                            for value in data['extensions']]
    except urllib.error.HTTPError as error:
        result.update(status=error.code, body=error.read(2048).decode(errors='replace'))
    except Exception as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download', action='store_true')
    parser.add_argument('--namespace', default='aiself')
    args = parser.parse_args()
    namespace = args.namespace
    release = HERE / '.release' / namespace if namespace != 'agentself' else HERE / '.release'
    package = json.loads((release / 'package-info.json').read_text(encoding='utf-8'))
    version = package['version']
    base = f'https://open-vsx.org/api/{namespace}/codexy'
    urls = [base, base + '/win32-x64/' + version,
            f'https://open-vsx.org/api/-/search?query={namespace}.codexy&size=10']
    with ThreadPoolExecutor(max_workers=3) as pool:
        metadata = list(pool.map(inspect, urls))
    cdn = f'https://openvsx.eclipsecontent.org/{namespace}/codexy/win32-x64/{version}/{namespace}.codexy-{version}@win32-x64.vsix'
    report = {'id': namespace + '.codexy', 'version': version,
              'checkedAt': datetime.now(timezone.utc).isoformat(), 'metadata': metadata,
              'localSHA256': package['sha256'], 'cdn': inspect(cdn, True),
              'publicMetadataVisible': metadata[1].get('status') == 200,
              'publicLatestVisible': metadata[0].get('version') == version,
              'publicSearchVisible': any(item.get('namespace') == namespace and item.get('name') == 'codexy' and item.get('version') == version
                                         for item in metadata[2].get('extensions', []))}
    previous_path = release / f'codexy-publication-{version}.json'
    previous = json.loads(previous_path.read_text(encoding='utf-8')) if previous_path.exists() else {}
    if previous.get('hashMatches') and previous.get('localSHA256') == package['sha256']:
        for key in ['download', 'downloadSHA256', 'hashMatches', 'verifiedBytes', 'downloadVerifiedAt', 'downloadFile', 'publicDownloadVerified']:
            if key in previous:
                report[key] = previous[key]
    elif args.download and report['cdn'].get('status') == 200:
        url = metadata[1].get('files', {}).get('download') or cdn
        destination = release / 'downloads' / f'codexy-{version}-win32-x64.vsix'
        destination.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        total = 0
        print('Downloading the public Codexy package for SHA-256 verification', flush=True)
        with urllib.request.urlopen(url, timeout=90) as response, destination.open('wb') as output:
            while content := response.read(1024 * 1024):
                digest.update(content)
                output.write(content)
                total += len(content)
                if total % (32 * 1024 * 1024) < len(content):
                    print(f'Downloaded {total // (1024 * 1024)} MiB for verification', flush=True)
        report.update(download=url, downloadSHA256=digest.hexdigest(), verifiedBytes=total,
                      hashMatches=digest.hexdigest() == package['sha256'],
                      downloadFile=str(destination), publicDownloadVerified=digest.hexdigest() == package['sha256'],
                      downloadVerifiedAt=datetime.now(timezone.utc).isoformat())
    submission = Path(package['vsix']).with_suffix('.submission.json')
    if submission.exists():
        receipt = json.loads(submission.read_text(encoding='utf-8'))
        report['submissionAccepted'] = receipt.get('submissionAccepted', False)
    previous_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
