"""Read Codexy-only OpenAI header overrides without changing shared Codex settings."""
from pathlib import Path
import json
import os
import re
import tomllib


def openai_overrides(env=None):
    env = os.environ if env is None else env
    home = Path(env.get('CODEX_HOME') or Path.home() / '.codex')
    path = Path(env.get('CODEXY_CONFIG_FILE') or home / 'codexy.toml')
    if not path.exists():
        return []
    try:
        config = tomllib.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise RuntimeError('Cannot read the Codexy-only codexy.toml configuration') from error
    provider = config.get('model_providers', {}).get('openai', {})
    overrides = []
    for table in ['http_headers', 'env_http_headers']:
        headers = provider.get(table, {})
        if not isinstance(headers, dict):
            raise RuntimeError('Codexy OpenAI headers must be a TOML table')
        for name, value in headers.items():
            if not re.fullmatch(r'[A-Za-z0-9_-]+', name) or not isinstance(value, str) or '\r' in value or '\n' in value:
                raise RuntimeError('Codexy OpenAI headers require valid names and single-line string values')
            overrides.extend(['-c', 'model_providers.openai.' + table + '.' + name + '=' + json.dumps(value)])
    return overrides
