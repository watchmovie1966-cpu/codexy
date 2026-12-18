"""Prepare the complete, byte-preserved webview shipped in the public VSIX."""
from pathlib import Path, PurePosixPath
import contextlib
import hashlib
import json
import os
import shutil
import tarfile
import tempfile
import time


def ready(root, info):
    try:
        marker = json.loads((root / 'codexy-assets.ready.json').read_text(encoding='utf-8'))
        return marker.get('sha256') == info['sha256'] and (root / 'webview/index.html').is_file()
    except (OSError, ValueError):
        return False


def remove_owned(path, root):
    if path.resolve().parent != root or path.is_symlink():
        raise ValueError('Asset staging path is outside the extension directory')
    shutil.rmtree(path)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    root = Path(__file__).resolve().parents[1]
    info = json.loads((root / 'codexy-provenance.json').read_text(encoding='utf-8'))['compressed_webview']
    with (root / 'codexy-assets.lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0, 2)
            if not lock.tell():
                lock.write(b'0')
                lock.flush()
            while True:
                try:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.2)
        if ready(root, info):
            return
        with (root / 'webview.tar.xz').open('rb') as stream:
            require(hashlib.file_digest(stream, 'sha256').hexdigest() == info['sha256'], 'Asset archive checksum mismatch')
        for old in root.glob('.codexy-webview-*'):
            if old.is_dir() and not old.is_symlink():
                remove_owned(old, root)
        stage = Path(tempfile.mkdtemp(prefix='.codexy-webview-', dir=root))
        try:
            count = size = 0
            tree = hashlib.sha256()
            with tarfile.open(root / 'webview.tar.xz', 'r|xz') as archive:
                for member in archive:
                    name = PurePosixPath(member.name)
                    require(member.isfile() and not name.is_absolute() and bool(name.parts) and name.parts[0] == 'webview', 'Unexpected asset archive entry')
                    require(len(name.parts) > 1 and all(part not in ('', '.', '..') and ':' not in part and '\\' not in part for part in name.parts), 'Unsafe asset archive path')
                    count += 1
                    size += member.size
                    require(member.size >= 0 and count <= info['files'] and size <= info['uncompressed_bytes'], 'Asset archive size mismatch')
                    output = stage.joinpath(*name.parts)
                    output.parent.mkdir(parents=True, exist_ok=True)
                    digest = hashlib.sha256()
                    with contextlib.closing(archive.extractfile(member)) as source, output.open('wb') as target:
                        while data := source.read(1024 * 1024):
                            target.write(data)
                            digest.update(data)
                    tree.update(member.name.encode('utf-8') + b'\0' + digest.digest())
                    if count % 100 == 0:
                        print(json.dumps({'files': count}), flush=True)
            require(count == info['files'] and size == info['uncompressed_bytes'], 'Asset archive is incomplete')
            require(tree.hexdigest() == info['tree_sha256'], 'Extracted asset tree checksum mismatch')
            target = root / 'webview'
            if target.exists():
                remove_owned(target, root)
            require(target.resolve().parent == root, 'Asset destination is outside the extension directory')
            (stage / 'webview').replace(target)
            marker = root / 'codexy-assets.ready.json.tmp'
            marker.write_text(json.dumps({'sha256': info['sha256'], 'files': count}), encoding='utf-8')
            marker.replace(root / 'codexy-assets.ready.json')
            print(json.dumps({'files': count}), flush=True)
        finally:
            remove_owned(stage, root)


if __name__ == '__main__':
    main()
