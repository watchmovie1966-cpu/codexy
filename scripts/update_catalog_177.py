"""Add the official GPT-6.3 Astra descriptor to a configured custom catalog."""
from pathlib import Path
import json
import os
import shutil
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def main():
    home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex')))
    config = tomllib.loads((home / 'config.toml').read_text(encoding='utf-8-sig'))
    catalog = config.get('model_catalog_json')
    if not catalog:
        print(json.dumps({'customCatalogUpdated': False, 'usesBuiltinCatalog': True}))
        return
    path = Path(catalog).expanduser()
    if not path.is_absolute():
        path = home / path
    timestamp = path.stat().st_mtime_ns
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if any(model.get('slug') == 'gpt-6.3-astra' for model in data['models']):
        print(json.dumps({'customCatalogUpdated': False, 'alreadyContainsGPT63': True}))
        return
    source = ROOT / 'codex-0.177.4/codex-rs/models-manager/models.json'
    models = json.loads(source.read_text(encoding='utf-8'))['models']
    model = next(entry for entry in models if entry['slug'] == 'gpt-6.3-astra')
    activation = ROOT / 'active-runtime.json'
    receipt = json.loads(activation.read_text(encoding='utf-8'))
    backup = Path(receipt['historySnapshot']) / 'model-catalog.json'
    shutil.copy2(path, backup)
    data['models'].insert(0, model)
    temporary = path.with_suffix('.json.codexy-tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if path.stat().st_mtime_ns != timestamp:
        raise RuntimeError('The model catalog changed during the upgrade; retry the merge')
    temporary.replace(path)
    receipt['modelCatalogBackup'] = str(backup)
    receipt['modelCatalogAdded'] = 'gpt-6.3-astra'
    activation.write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'customCatalogUpdated': True, 'added': 'gpt-6.3-astra', 'modelCount': len(data['models'])}))


if __name__ == '__main__':
    main()
