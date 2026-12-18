"""Fetch the exact official Windows frontend; verify npm's SHA512 integrity."""

from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import tarfile
import time
import urllib.request

from build import ROOT

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy")
    parser.add_argument("--release", default="0.174.0", help="Official CLI release to fetch")
    args = parser.parse_args()
    version = args.release + "-win32-x64"
    metadata_url = f"https://registry.npmjs.org/@openai/codex/{version}"
    handler = urllib.request.ProxyHandler({"https": args.proxy} if args.proxy else {})
    opener = urllib.request.build_opener(handler)
    downloads = ROOT / ".downloads"
    downloads.mkdir(exist_ok=True)
    with opener.open(metadata_url, timeout=60) as response:
        metadata = json.load(response)
    if metadata["name"] != "@openai/codex" or metadata["version"] != version:
        raise RuntimeError("Official package version did not match")
    dist = metadata["dist"]
    integrity = dist["integrity"]
    if not integrity.startswith("sha512-"):
        raise RuntimeError("Expected SHA512 package integrity")
    expected = base64.b64decode(integrity.removeprefix("sha512-"), validate=True)
    url = dist["tarball"]
    if not url.startswith("https://registry.npmjs.org/@openai/codex/-/"):
        raise RuntimeError("Unexpected official package host")
    archive = downloads / f"codex-{version}.tgz"
    valid = False
    if archive.is_file():
        with archive.open("rb") as cached:
            valid = hashlib.file_digest(cached, "sha512").digest() == expected
    if not valid:
        temporary = archive.with_suffix(".part")
        with opener.open(urllib.request.Request(url, headers={"Range": "bytes=0-0"}), timeout=60) as response:
            if response.status != 206:
                raise RuntimeError("Official registry did not support download ranges")
            size = int(response.headers["Content-Range"].rsplit("/", 1)[1])
        chunk_size = 4 * 1024 * 1024

        def fetch(start: int) -> tuple[int, bytes]:
            end = min(start + chunk_size, size) - 1
            for attempt in range(4):
                try:
                    request = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}"})
                    with opener.open(request, timeout=90) as response:
                        if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                            raise RuntimeError("Unexpected package download range")
                        data = response.read()
                    if len(data) != end - start + 1:
                        raise RuntimeError("Truncated package range")
                    return start, data
                except Exception:
                    if attempt == 3:
                        raise
                    time.sleep(attempt + 1)
            raise AssertionError("unreachable")

        total = 0
        with temporary.open("wb") as output, ThreadPoolExecutor(max_workers=12) as pool:
            output.truncate(size)
            tasks = [pool.submit(fetch, start) for start in range(0, size, chunk_size)]
            for task in as_completed(tasks):
                start, data = task.result()
                output.seek(start)
                output.write(data)
                total += len(data)
                print(f"Downloaded {total // (1024 * 1024)}/{size // (1024 * 1024)} MiB", flush=True)
        with temporary.open("rb") as source:
            if hashlib.file_digest(source, "sha512").digest() != expected:
                raise RuntimeError("Official frontend SHA512 did not match")
        temporary.replace(archive)
    destination = ROOT / ".toolchain" / ("official-frontend" if args.release == "0.174.0" else "official-frontend-" + args.release)
    destination.mkdir(exist_ok=True)
    with tarfile.open(archive, "r:gz") as package:
        for member in package.getmembers():
            target = (destination / member.name).resolve()
            if not target.is_relative_to(destination.resolve()) or not (member.isfile() or member.isdir()):
                raise RuntimeError("Unsafe package archive entry")
        package.extractall(destination, filter="data")
    record = {"name": metadata["name"], "version": version, "metadata_url": metadata_url,
              "tarball": url, "integrity": integrity, "verified": True}
    (destination / "provenance.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print("Official Windows frontend SHA512 verified and extracted.")
    for path in sorted(destination.rglob("*.exe")):
        print(path.relative_to(destination))


if __name__ == "__main__":
    main()
