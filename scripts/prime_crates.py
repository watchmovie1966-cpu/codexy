"""Download locked crates from the official server and verify every Cargo.lock SHA256."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import time
import tomllib
import urllib.request

from build import ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy")
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args()
    lock = tomllib.loads((ROOT / "codex/codex-rs/Cargo.lock").read_text(encoding="utf-8"))
    packages = [package for package in lock["package"] if package.get("source", "").startswith("registry+")]
    indexes = list((ROOT / ".toolchain/cargo/registry/index").glob("index.crates.io-*"))
    if len(indexes) != 1:
        raise RuntimeError("The official sparse-index directory has not been initialized")
    cache = ROOT / ".toolchain/cargo/registry/cache" / indexes[0].name
    cache.mkdir(parents=True, exist_ok=True)

    def fetch(package: dict) -> int:
        filename = f"{package['name']}-{package['version']}.crate"
        destination = cache / filename
        expected = package["checksum"]
        if destination.is_file():
            with destination.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() == expected:
                    return 0
        handlers = [urllib.request.ProxyHandler({"https": args.proxy})] if args.proxy else []
        opener = urllib.request.build_opener(*handlers)
        url = f"https://static.crates.io/crates/{package['name']}/{filename}"
        for attempt in range(3):
            try:
                temporary = destination.with_suffix(".prime")
                digest = hashlib.sha256()
                size = 0
                with opener.open(url, timeout=40) as response, temporary.open("wb") as output:
                    while chunk := response.read(128 * 1024):
                        output.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
                if digest.hexdigest() != expected:
                    raise RuntimeError("Official crate SHA256 does not match Cargo.lock")
                temporary.replace(destination)
                return size
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(attempt + 1)
        raise AssertionError("unreachable")

    completed = size = 0
    failures = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks = {pool.submit(fetch, package): f"{package['name']} {package['version']}" for package in packages}
        for future in as_completed(tasks):
            try:
                size += future.result()
                completed += 1
                if completed % 100 == 0:
                    print(f"Verified crates: {completed}/{len(packages)}, downloaded {size // 1024 // 1024} MiB", flush=True)
            except Exception as error:
                failures.append({"package": tasks[future], "error": type(error).__name__})
    print(json.dumps({"verified": completed, "downloaded_bytes": size, "failures": failures}), flush=True)
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
