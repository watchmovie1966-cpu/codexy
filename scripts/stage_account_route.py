"""Stage a changed CLI alongside the unchanged, validated hot-switch backend."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from build import ROOT


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    base = ROOT / "runtime-0.177.4-hot"
    destination = ROOT / "runtime-0.177.4-account-route"
    frontend = ROOT / ".build/target/dev-small/codex.exe"
    status = json.loads((ROOT / "logs/account-route-build-status.json").read_text(encoding="utf-8"))
    if status.get("state") != "completed":
        raise RuntimeError("native_build_not_completed")
    changed = {"bin/codex.exe", "build-info.json", "custom-build.json"}
    for source in base.rglob("*"):
        relative = source.relative_to(base)
        if not source.is_file() or relative.as_posix() in changed:
            continue
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            os.link(source, target)
    shutil.copy2(frontend, destination / "bin/codex.exe")
    manifest = json.loads((base / "build-info.json").read_text(encoding="utf-8"))
    source_root = ROOT / "codex-0.177.4"
    manifest.update(composition="Codexy account command selects official credentials and provider; existing hot backend",
                    frontendSourceCommit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source_root, text=True).strip(),
                    frontendSourceDiffSHA256=hashlib.sha256(subprocess.check_output(["git", "diff", "HEAD"], cwd=source_root)).hexdigest(),
                    stagedAt=datetime.now(timezone.utc).isoformat())
    added = subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard"], cwd=source_root, text=True).splitlines()
    manifest["frontendAddedSourceSHA256"] = {name: checksum(source_root / name) for name in added if name.endswith(".rs")}
    manifest["sha256"]["bin/codex.exe"] = checksum(destination / "bin/codex.exe")
    manifest["accountSelectsOfficialProvider"] = True
    for name in ("codex-app-server.exe", "exec-server.exe"):
        if checksum(destination / "bin" / name) != manifest["sha256"]["bin/" + name]:
            raise RuntimeError("backend_identity_changed")
    (destination / "build-info.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"runtime": str(destination), "backendUnchanged": True, "frontendSHA256": manifest["sha256"]["bin/codex.exe"]}), flush=True)


if __name__ == "__main__":
    main()
