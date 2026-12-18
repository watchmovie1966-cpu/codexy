"""Configure the original OpenAI provider and activate the validated Codexy runtime."""
from datetime import datetime, timezone
from pathlib import Path
import argparse
import copy
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import tomllib

from build import ROOT


def write_checked(path, original, updated):
    if (path.read_bytes() if path.exists() else None) != original:
        raise RuntimeError('Configuration changed concurrently; retry instead of overwriting it')
    descriptor, name = tempfile.mkstemp(prefix='.codexy-openai-', suffix='.tmp', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(updated)
        if (path.read_bytes() if path.exists() else None) != original:
            raise RuntimeError('Configuration changed concurrently; retry instead of overwriting it')
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, default=ROOT / 'runtime-0.177.4-openai-headers')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    runtime = args.runtime.resolve()
    if runtime.parent != ROOT.resolve():
        raise RuntimeError('The runtime must be staged inside this project')
    validation = json.loads((ROOT / 'compat/openai-headers-validation.json').read_text(encoding='utf-8'))
    if not validation['completed'] or hashlib.sha256((runtime / 'bin/codex-app-server.exe').read_bytes()).hexdigest() != validation['binarySHA256']:
        raise RuntimeError('The staged runtime has not passed header validation')
    home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex')))
    path = home / 'config.toml'
    original = path.read_bytes()
    text = original.decode('utf-8-sig')
    before = tomllib.loads(text)
    expected = copy.deepcopy(before)
    providers = expected.setdefault('model_providers', {})
    overlay_path = home / 'codexy.toml'
    overlay_original = overlay_path.read_bytes() if overlay_path.exists() else None
    overlay_text = overlay_original.decode('utf-8-sig') if overlay_original else ''
    overlay_before = tomllib.loads(overlay_text)
    overlay_expected = copy.deepcopy(overlay_before)
    current = overlay_expected.setdefault('model_providers', {}).setdefault('openai', {}).setdefault('http_headers', {})
    version = current.get('version') or providers.get('openai-compat', {}).get('http_headers', {}).get('version') or '0.177.4'
    if not isinstance(version, str) or not re.fullmatch(r'[A-Za-z0-9._+-]{1,100}', version):
        raise RuntimeError('The configured version must be a plain version string')
    current['version'] = version
    database = home / 'state_5.sqlite'
    saved_compat = 0
    if database.exists():
        with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as connection:
            saved_compat = connection.execute("select count(*) from threads where model_provider='openai-compat'").fetchone()[0]
    legacy_compat = unreadable_metadata = 0
    for directory in [home / 'sessions', home / 'archived_sessions']:
        for rollout in directory.rglob('*.jsonl') if directory.exists() else []:
            try:
                with rollout.open('rb') as stream:
                    metadata = json.loads(stream.readline(16 * 1024 * 1024))
                if metadata.get('type') != 'session_meta':
                    unreadable_metadata += 1
                elif metadata.get('payload', {}).get('model_provider') == 'openai-compat':
                    legacy_compat += 1
            except (OSError, ValueError):
                unreadable_metadata += 1
    selections = []
    def selected(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key == 'model_provider' and child == 'openai-compat':
                    selections.append(key)
                selected(child)
        elif isinstance(value, list):
            for child in value:
                selected(child)
    selected(before)
    workspace_selections = 0
    storage = Path.home() / 'AppData/Roaming/Code/User/workspaceStorage'
    for state_file in storage.glob('*/state.vscdb'):
        try:
            with sqlite3.connect(state_file.resolve().as_uri() + '?mode=ro', uri=True) as connection:
                rows = connection.execute("select value from ItemTable where key in ('codexy-local.codexy','aiself.codexy','agentself.codexy')")
                for (raw,) in rows:
                    if json.loads(raw).get('codexy.officialUiProvider') == 'openai-compat':
                        workspace_selections += 1
        except (sqlite3.Error, ValueError):
            workspace_selections += 1
    remove_compat = 'openai-compat' in providers and not saved_compat and not legacy_compat and not unreadable_metadata and not selections and not workspace_selections
    if remove_compat:
        providers.pop('openai-compat')
        pattern = r'(?ms)^\[model_providers\.openai-compat(?:\.[^\]]+)?\][^\r\n]*\r?\n.*?(?=^\[(?!model_providers\.openai-compat(?:\.|\]))|\Z)'
        text, count = re.subn(pattern, '', text)
        if not count:
            raise RuntimeError('Could not locate the unused compatibility provider block safely')
    existing_version = overlay_before.get('model_providers', {}).get('openai', {}).get('http_headers', {}).get('version')
    if existing_version is None:
        if overlay_before.get('model_providers', {}).get('openai', {}).get('http_headers'):
            raise RuntimeError('OpenAI already has a header table; merge it explicitly to preserve its layout')
        overlay_text = overlay_text.rstrip('\r\n')
        if overlay_text:
            overlay_text += '\n\n'
        overlay_text += '[model_providers.openai.http_headers]\nversion = ' + json.dumps(version) + '\n'
    if tomllib.loads(text) != expected:
        raise RuntimeError('Unexpected configuration change; no configuration was written')
    if tomllib.loads(overlay_text) != overlay_expected:
        raise RuntimeError('Unexpected Codexy-only configuration change; no configuration was written')
    encoded = (b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b'') + text.encode('utf-8')
    backup = home / 'backups' / ('codexy-openai-headers-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    active_path = ROOT / 'active-runtime.json'
    active_original = active_path.read_bytes()
    settings_path = Path.home() / 'AppData/Roaming/Code/User/settings.json'
    settings_original = settings_path.read_bytes()
    settings_text = settings_original.decode('utf-8-sig')
    settings = json.loads(settings_text)
    additions = {'codexy.backendPath': str(runtime / 'bin/codex-app-server.exe')}
    for key, value in additions.items():
        literal = json.dumps(key)
        replacement = literal + ': ' + json.dumps(value)
        if key in settings:
            settings_text, count = re.subn(re.escape(literal) + r'\s*:\s*"(?:[^"\\]|\\.)*"', lambda match: replacement, settings_text)
            if count != 1:
                raise RuntimeError('Could not update the runtime setting uniquely')
        else:
            settings_text = settings_text.rstrip()
            if not settings_text.endswith('}'):
                raise RuntimeError('VS Code settings are not a JSON object')
            settings_text = settings_text[:-1].rstrip() + ',\n    ' + replacement + '\n}\n'
        settings[key] = value
    if json.loads(settings_text) != settings:
        raise RuntimeError('Unexpected VS Code configuration change')
    active = json.loads(active_original)
    active.update(directory=runtime.name, builtinOpenaiHeaders=True, openaiHeadersValidation=validation['report'])
    plan = {'provider': 'openai', 'requestVersion': version, 'runtime': str(runtime),
            'codexyConfiguration': str(overlay_path),
            'removedUnusedCompatibilityProvider': remove_compat, 'savedCompatibilityThreads': saved_compat,
            'legacyCompatibilityThreads': legacy_compat, 'unreadableRolloutMetadata': unreadable_metadata,
            'workspaceCompatibilityPreferences': workspace_selections,
            'defaultProvider': expected.get('model_provider', 'openai'), 'otherConfigurationPreserved': True}
    if args.dry_run:
        print(json.dumps({'dryRun': True, **plan}), flush=True)
        return
    backup.mkdir(parents=True)
    (backup / 'config.toml').write_bytes(original)
    (backup / 'active-runtime.json').write_bytes(active_original)
    (backup / 'vscode-settings.json').write_bytes(settings_original)
    if overlay_original is not None:
        (backup / 'codexy.toml').write_bytes(overlay_original)
    write_checked(path, original, encoded)
    write_checked(overlay_path, overlay_original, overlay_text.encode('utf-8'))
    write_checked(settings_path, settings_original, settings_text.encode('utf-8'))
    write_checked(active_path, active_original, (json.dumps(active, indent=2) + '\n').encode())
    shortcut = ROOT / 'shortcut-install.json'
    if shortcut.exists():
        previous = shortcut.read_bytes()
        data = json.loads(previous)
        data['activeRuntime'] = runtime.name
        write_checked(shortcut, previous, (json.dumps(data, indent=2) + '\n').encode())
    receipt = {**plan, 'backup': str(backup),
               'requiresNewBackendProcess': True, 'otherConfigurationPreserved': True, 'validation': validation['report']}
    (ROOT / 'compat/openai-install-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt), flush=True)


if __name__ == '__main__':
    main()
