"""Validate the exact new CLI archive with fresh runtime assembly and isolated accounts."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

from build import ROOT


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    manifest = json.loads((ROOT / "npm-cli/package.json").read_text(encoding="utf-8"))
    archive = ROOT / "npm-cli/dist" / ("agentself-codexy-" + manifest["version"] + ".tgz")
    run = ROOT / ".validation" / ("account-route-package-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    package = run / "node_modules/@agentself/codexy"
    boundary = package.resolve()
    files = {}
    with tarfile.open(archive, "r:gz") as bundle:
        for member in bundle:
            if member.isdir():
                continue
            if not member.isfile() or not member.name.startswith("package/"):
                raise RuntimeError("unexpected_archive_entry")
            relative = Path(member.name.removeprefix("package/"))
            target = package / relative
            if not target.resolve().is_relative_to(boundary):
                raise RuntimeError("archive_path_outside_test_package")
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as source, target.open("wb") as destination:
                shutil.copyfileobj(source, destination, length=1024 * 1024)
            files[relative.as_posix()] = checksum(target)
    dependencies = [
        (run / "node_modules/@openai/codex-win32-x64", ROOT / ".toolchain/official-frontend-0.177.4/package", "0.177.4-win32-x64"),
        (package / "node_modules/ws", ROOT / ".toolchain/npm-deps/ws-8.23.2", "8.23.2"),
    ]
    for target, source, version in dependencies:
        if json.loads((source / "package.json").read_text(encoding="utf-8"))["version"] != version:
            raise RuntimeError("unexpected_dependency_version")
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["node", "-e", "require('node:fs').symlinkSync(process.argv[1], process.argv[2], 'junction')", str(source), str(target)], check=True)
    receipt = {"version": manifest["version"], "archive": str(archive), "sha256": checksum(archive),
               "package": str(package), "files": files, "published": False, "completed": False}
    receipt_path = run / "receipt.json"
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("Testing exact CLI archive: " + str(archive), flush=True)
    subprocess.run([sys.executable, "-u", str(ROOT / "npm-cli/tests/validate_controls.py"), "--runtime", str(ROOT / "runtime-0.177.4-account-route"),
                    "--package", str(package), "--hot"], check=True)
    candidates = sorted(ROOT.glob(".validation/cli-controls-*/report.json"), key=lambda path: path.stat().st_mtime)
    validation_path = candidates[-1]
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    if not validation.get("completed") or validation.get("package") != str(package):
        raise RuntimeError("packaged_cli_validation_incomplete")
    receipt.update(completed=True, validation_report=str(validation_path))
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    (ROOT / "npm-cli/dist/account-route-validation.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"completed": True, "receipt": str(receipt_path), "validation_report": str(validation_path)}), flush=True)


if __name__ == "__main__":
    main()
