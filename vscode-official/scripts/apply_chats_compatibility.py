"""Update the manifest and the local bridge of an existing Codexy 0.2.0 install."""
from pathlib import Path
import argparse
import json

HERE = Path(__file__).resolve().parents[1]

WATCHDOG_TIMING = b'let e=Date.now();this.timeout=setTimeout(()=>{this.timeout=void 0,this.onTimeout({elapsedMs:Date.now()-e,receivedWebviewMessage:this.receivedWebviewMessage,timeoutMs:3e4})},3e4)}markMessageReceived()'
LOCAL_WATCHDOG_TIMING = WATCHDOG_TIMING.replace(
    b'let e=Date.now();', b'let e=Date.now(),r=require("./codexy-runtime.cjs").rendererReadyTimeout;'
).replace(b'timeoutMs:3e4', b'timeoutMs:r').replace(b'},3e4)}markMessageReceived()', b'},r)}markMessageReceived()')


def update_watchdog(bundle):
    if bundle.count(WATCHDOG_TIMING) == 1:
        return bundle.replace(WATCHDOG_TIMING, LOCAL_WATCHDOG_TIMING)
    if bundle.count(LOCAL_WATCHDOG_TIMING) != 1:
        raise ValueError('Unexpected renderer startup watchdog in Codexy 0.2.0')
    return bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', action='store_true', help='Update the existing development installation')
    args = parser.parse_args()
    if args.stage:
        target = HERE / 'stage/extension'
    else:
        target = Path.home() / '.vscode/extensions/codexy-local.codexy-0.2.0'

    manifest = target / 'package.json'
    package = json.loads(manifest.read_text(encoding='utf-8'))
    if (package['publisher'], package['name'], package['version'], package['main']) != (
        'codexy-local', 'codexy', '0.2.0', './out/codexy-extension.cjs'
    ):
        raise ValueError(f'Unexpected extension manifest: {manifest}')

    command = 'codexy.switchProvider'
    contributes = package['contributes']
    switch_command = next(item for item in contributes['commands'] if item['command'] == command)
    switch_command.pop('icon', None)
    menus = contributes['menus']
    title_items = [item for item in menus.get('view/title', []) if item.get('command') != command]
    if title_items:
        menus['view/title'] = title_items
    else:
        menus.pop('view/title', None)

    files = {
        target / 'out/codexy-runtime.cjs': (HERE / 'src/runtime.cjs').read_bytes(),
        target / 'out/codexy-extension.cjs': (HERE / 'src/extension.cjs').read_bytes(),
        target / 'out/extension.js': update_watchdog((target / 'out/extension.js').read_bytes()),
        manifest: (json.dumps(package, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
    }
    for path, data in files.items():
        if path.read_bytes() != data:
            temporary = path.with_suffix(path.suffix + '.codexy-tmp')
            temporary.write_bytes(data)
            temporary.replace(path)
    print(f'Codexy compatibility updated at {target}')


if __name__ == '__main__':
    main()
