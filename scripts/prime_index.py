"""Fill the isolated Cargo 1.99 sparse-index cache from official crates.io metadata."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
import json
from pathlib import Path
import time
import tomllib
import urllib.request

from build import ROOT


def index_path(name: str) -> str:
    name = name.lower()
    if len(name) < 3:
        return f"{len(name)}/{name}"
    if len(name) == 3:
        return f"3/{name[0]}/{name}"
    return f"{name[:2]}/{name[2:4]}/{name}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy")
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args()
    lock = tomllib.loads((ROOT / "codex/codex-rs/Cargo.lock").read_text(encoding="utf-8"))
    packages: dict[str, dict[str, str]] = {}
    for package in lock["package"]:
        if package.get("source", "").startswith("registry+"):
            packages.setdefault(package["name"], {})[package["version"]] = package["checksum"]
    indexes = list((ROOT / ".toolchain/cargo/registry/index").glob("index.crates.io-*"))
    if len(indexes) != 1:
        raise RuntimeError("Run cargo fetch once to initialize the official sparse index")
    cache = indexes[0] / ".cache"
    header = b"\x03\x02\x00\x00\x00"
    sample = next(path for path in cache.rglob("*") if path.is_file())
    if not sample.read_bytes().startswith(header):
        raise RuntimeError("Unexpected Cargo sparse-cache format; use native cargo fetch")
    missing = [(name, versions) for name, versions in packages.items()
               if not (cache / index_path(name)).is_file()]
    print(f"Fetching {len(missing)} missing official index entries; source checksums remain pinned.", flush=True)

    def fetch(item: tuple[str, dict[str, str]]) -> str:
        name, versions = item
        handlers = [urllib.request.ProxyHandler({"https": args.proxy})] if args.proxy else []
        opener = urllib.request.build_opener(*handlers)
        request = urllib.request.Request("https://index.crates.io/" + index_path(name),
                                         headers={"Accept-Encoding": "gzip", "User-Agent": "cargo/1.99.1"})
        for attempt in range(3):
            try:
                with opener.open(request, timeout=35) as response:
                    raw = response.read()
                    if response.headers.get("Content-Encoding") == "gzip":
                        raw = gzip.decompress(raw)
                    etag = response.headers.get("ETag")
                if not etag:
                    raise RuntimeError("Official index response has no ETag")
                entries = [(json.loads(line), line) for line in raw.splitlines() if line]
                checksums = {entry["vers"]: entry["cksum"] for entry, _ in entries if entry["name"] == name}
                if any(checksums.get(version) != checksum for version, checksum in versions.items()):
                    raise RuntimeError("Official index does not match Cargo.lock checksums")
                contents = header + f"etag: {etag}\0".encode()
                contents += b"".join(entry["vers"].encode() + b"\0" + line + b"\0" for entry, line in entries)
                destination = cache / index_path(name)
                destination.parent.mkdir(parents=True, exist_ok=True)
                temporary = destination.with_suffix(".prime")
                temporary.write_bytes(contents)
                temporary.replace(destination)
                return name
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(attempt + 1)
        raise AssertionError("unreachable")

    completed = 0
    failures = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks = {pool.submit(fetch, item): item[0] for item in missing}
        for future in as_completed(tasks):
            try:
                future.result()
                completed += 1
                if completed % 50 == 0:
                    print(f"Validated index entries: {completed}/{len(missing)}", flush=True)
            except Exception as error:
                failures.append({"name": tasks[future], "error": type(error).__name__})
    print(json.dumps({"validated": completed, "failures": failures}), flush=True)
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
