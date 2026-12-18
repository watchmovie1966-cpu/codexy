"""Validate first-run asset preparation independently of real UI contents."""
from pathlib import Path
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

HELPER = Path(__file__).resolve().parents[1] / 'src/assets.py'


def prepare(root, files=None):
    files = files or {'webview/index.html': b'<main>Codexy</main>', 'webview/assets/app.js': b'window.ready=true'}
    (root / 'out').mkdir()
    shutil.copy2(HELPER, root / 'out/codexy-assets.py')
    tree = hashlib.sha256()
    with tarfile.open(root / 'webview.tar.xz', 'w:xz') as archive:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
            tree.update(name.encode() + b'\0' + hashlib.sha256(data).digest())
    info = {'files': len(files), 'uncompressed_bytes': sum(map(len, files.values())),
            'sha256': hashlib.sha256((root / 'webview.tar.xz').read_bytes()).hexdigest(), 'tree_sha256': tree.hexdigest()}
    (root / 'codexy-provenance.json').write_text(json.dumps({'compressed_webview': info}), encoding='utf-8')
    return [sys.executable, '-I', '-u', str(root / 'out/codexy-assets.py')]


class AssetPreparation(unittest.TestCase):
    def test_prepare_and_cached_start(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            command = prepare(root)
            subprocess.run(command, check=True, capture_output=True)
            index = root / 'webview/index.html'
            self.assertEqual(index.read_bytes(), b'<main>Codexy</main>')
            stamp = index.stat().st_mtime_ns
            subprocess.run(command, check=True, capture_output=True)
            self.assertEqual(index.stat().st_mtime_ns, stamp)

    def test_corruption_preserves_previous_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            command = prepare(root)
            (root / 'webview').mkdir()
            (root / 'webview/index.html').write_bytes(b'previous')
            (root / 'webview.tar.xz').write_bytes(b'corrupted')
            result = subprocess.run(command, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((root / 'webview/index.html').read_bytes(), b'previous')
            self.assertFalse((root / 'codexy-assets.ready.json').exists())

    def test_unsafe_archive_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            command = prepare(root, {'webview/../outside.txt': b'blocked'})
            result = subprocess.run(command, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((root / 'outside.txt').exists())
            self.assertFalse((root / 'codexy-assets.ready.json').exists())
            self.assertEqual(list(root.glob('.codexy-webview-*')), [])

    def test_concurrent_initialization(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            command = prepare(root)
            first = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            second = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for child in [first, second]:
                stdout, stderr = child.communicate(timeout=20)
                self.assertEqual(child.returncode, 0, stderr.decode(errors='replace'))
            self.assertEqual((root / 'webview/index.html').read_bytes(), b'<main>Codexy</main>')


if __name__ == '__main__':
    unittest.main()
