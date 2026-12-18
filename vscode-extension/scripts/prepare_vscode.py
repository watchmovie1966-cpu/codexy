"""Prepare an official portable VS Code 1.148.0 test host with SHA256 verification."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import argparse
import hashlib
import json
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
METADATA = "https://update.code.visualstudio.com/api/versions/1.148.0/win32-x64-archive/stable"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy")
    args = parser.parse_args()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": args.proxy} if args.proxy else {}))
    with opener.open(METADATA, timeout=45) as response:
        metadata = json.load(response)
    if metadata["productVersion"] != "1.148.0" or not metadata["url"].startswith("https://vscode.download.prss.microsoft.com/"):
        raise RuntimeError("Unexpected official test-host release")
    archive = ROOT / ".downloads/vscode-test-1.148.0.zip"
    digest = metadata["sha256hash"]
    valid = False
    if archive.exists():
        with archive.open("rb") as file:
            valid = hashlib.file_digest(file, "sha256").hexdigest() == digest
    if not valid:
        url = metadata["url"]
        with opener.open(urllib.request.Request(url, headers={"Range": "bytes=0-0"}), timeout=90) as response:
            if response.status != 206:
                raise RuntimeError("Official download server did not support ranges")
            size = int(response.headers["Content-Range"].rsplit("/", 1)[1])
        block = 4 * 1024 * 1024

        def fetch(start):
            end = min(start + block, size) - 1
            for attempt in range(4):
                try:
                    with opener.open(urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}"}), timeout=90) as response:
                        if response.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                            raise RuntimeError("Test-host archive download range did not match")
                        data = response.read()
                    if len(data) != end - start + 1:
                        raise RuntimeError("Truncated test-host download")
                    return start, data
                except Exception:
                    if attempt == 3:
                        raise
            raise AssertionError("unreachable")

        temporary = archive.with_suffix(".part")
        done = 0
        with temporary.open("wb") as output, ThreadPoolExecutor(max_workers=12) as pool:
            output.truncate(size)
            for task in as_completed([pool.submit(fetch, start) for start in range(0, size, block)]):
                start, data = task.result()
                output.seek(start)
                output.write(data)
                done += len(data)
                print(f"Portable test host: {done // (1024*1024)}/{size // (1024*1024)} MiB", flush=True)
        with temporary.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                raise RuntimeError("Official VS Code SHA256 did not match")
        temporary.replace(archive)
    target = ROOT / ".toolchain/vscode-test"
    target.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as package:
        for member in package.infolist():
            if not (target / member.filename).resolve().is_relative_to(target.resolve()):
                raise RuntimeError("Unexpected archive path")
        package.extractall(target)
    (target / "codexy-test-host-provenance.json").write_text(json.dumps({"metadata": METADATA,
        "version": metadata["productVersion"], "commit": metadata["version"], "sha256": digest}, indent=2) + "\n", encoding="utf-8")
    print("Official portable test host verified: " + str(target / "Code.exe"), flush=True)


if __name__ == "__main__":
    main()
