"""Check the cloned manifest and all original interface assets without credentials."""
from pathlib import Path
import argparse
import hashlib
import json
import re
from build import HERE, STAGE, rename_ids, adapt_frontend, FRONTEND_PATCHES


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--official-baseline', type=Path, default=HERE.parent / '.build/vscode-official-before.json')
    parser.add_argument('--skip-installed-baseline', action='store_true', help='Audit source assets without a local installed-extension baseline')
    options = parser.parse_args()
    stage = STAGE
    provenance = json.loads((stage / 'codexy-provenance.json').read_text(encoding='utf-8'))
    source = Path(provenance['source'])
    original = json.loads((source / 'package.json').read_text(encoding='utf-8'))
    package = json.loads((stage / 'package.json').read_text(encoding='utf-8'))
    old = original['contributes']
    new = package['contributes']
    assert not set(old['configuration']['properties']) & set(new['configuration']['properties'])
    assert not {x['command'] for x in old['commands']} & {x['command'] for x in new['commands']}
    assert not {x['type'] for x in old['chatSessions']} & {x['type'] for x in new['chatSessions']}
    assert not set(old['views']) & set(new['views'])
    assert not {x['id'] for group in old['views'].values() for x in group} & {x['id'] for group in new['views'].values() for x in group}
    main_js = (stage / 'out/extension.js').read_text(encoding='utf-8')
    wrapper = (stage / 'out/codexy-extension.cjs').read_text(encoding='utf-8')
    for command in new['commands']:
        assert command['command'] in main_js or command['command'] in wrapper, command
    unchanged = 0
    namespaced = 0
    adapted = 0
    print('Checking every original UI asset and preserved service identifiers', flush=True)
    for relative, expected_hash in provenance['source_sha256'].items():
        input_file = source / relative
        output_file = stage / relative
        assert digest(input_file) == expected_hash, 'Official source changed: ' + relative
        if relative == 'out/extension.js':
            continue
        if relative in provenance['namespaced_files'] or relative in FRONTEND_PATCHES:
            original_text = input_file.read_text(encoding='utf-8')
            expected = adapt_frontend(relative, rename_ids(original_text, frontend=relative.startswith('webview/'))).encode('utf-8')
            actual = output_file.read_bytes()
            assert actual == expected, relative
            assert len(re.findall(r'chatgpt\.com(?![A-Za-z0-9_-])', original_text)) == len(re.findall(r'chatgpt\.com(?![A-Za-z0-9_-])', actual.decode('utf-8'))), relative
            for service_id in ['x-openai-codex-', '"chatgpt"']:
                assert original_text.count(service_id) == actual.decode('utf-8').count(service_id), (relative, service_id)
            namespaced += relative in provenance['namespaced_files']
            adapted += relative in FRONTEND_PATCHES
        else:
            assert digest(output_file) == expected_hash, relative
            unchanged += 1
    if not options.skip_installed_baseline:
        baseline = json.loads(options.official_baseline.read_text(encoding='utf-8'))
        assert all(digest(Path(path)) == expected for path, expected in baseline.items()), 'Official installed extension changed'
    report = {'completed': True, 'sourceVersion': provenance['upstream_version'],
        'unchangedFiles': unchanged, 'namespacedUiFiles': namespaced, 'adaptedHostFiles': 1,
        'adaptedFrontendFiles': adapted,
        'manifestNamespacesDistinct': True, 'originalInstalledExtensionUnmodified': None if options.skip_installed_baseline else True,
        'serviceDomainsAuthEnumsAndHeadersPreserved': True,
        'officialBaseline': str(options.official_baseline.resolve())}
    output = HERE / 'dist/asset-audit.json'
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
