"""Install codexy.exe in the existing per-user Windows command directory."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone

from build import ROOT, build_environment


def c_wide_literal(value: str) -> str:
    return "L" + json.dumps(value, ensure_ascii=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    args = parser.parse_args()
    python = args.python.resolve(strict=True)
    launch = ROOT / "scripts" / "launch.py"
    output = ROOT / ".build" / "shortcut"
    output.mkdir(exist_ok=True)
    destination = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Links" / "codexy.exe"
    search_dirs = {os.path.normcase(os.path.abspath(path.strip('"'))) for path in os.get_exec_path() if path}
    if not destination.parent.is_dir() or os.path.normcase(str(destination.parent)) not in search_dirs:
        raise RuntimeError("The existing per-user WinGet command directory is not available in PATH")
    receipt = ROOT / "shortcut-install.json"
    previous = json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else {}
    if destination.exists():
        with destination.open("rb") as file:
            existing_hash = hashlib.file_digest(file, "sha256").hexdigest()
        if str(destination) != previous.get("command") or existing_hash != previous.get("sha256"):
            raise RuntimeError("An existing codexy.exe belongs to another installation; it was left untouched")
    (output / "codexy_config.h").write_text(
        f"#define CODEXY_PYTHON_PATH {c_wide_literal(str(python))}\n"
        f"#define CODEXY_LAUNCH_PATH {c_wide_literal(str(launch))}\n", encoding="ascii",
    )
    env = build_environment(None, 1)
    compiler = shutil.which("cl.exe", path=env["PATH"])
    if compiler is None:
        raise RuntimeError("Portable MSVC compiler is missing")
    built = output / "codexy.exe"
    subprocess.run([compiler, "/nologo", "/W4", "/O1", "/MT", "/utf-8", "/I" + str(output),
                    str(ROOT / "scripts" / "codexy.c"), "/Fo:" + str(output / "codexy.obj"),
                    "/Fe:" + str(built)], cwd=output, env=env, check=True)
    shutil.copy2(built, destination)
    with destination.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    result = subprocess.run([str(destination), "--version"], check=True, capture_output=True,
                            text=True, encoding="utf-8")
    active = ROOT / "active-runtime.json"
    expected_version = json.loads(active.read_text(encoding="utf-8"))["version"] if active.is_file() else "0.174.0"
    if result.stdout.strip() != "codex-cli " + expected_version:
        raise RuntimeError("Installed shortcut did not report the expected CLI version")
    receipt.write_text(json.dumps({"command": str(destination), "python": str(python),
        "launcher": str(launch), "sha256": digest, "version": result.stdout.strip(),
        "installed_at_utc": datetime.now(timezone.utc).isoformat()}, indent=2) + "\n", encoding="utf-8")
    print(f"Installed: {destination}")
    print(result.stdout.strip())


if __name__ == "__main__":
    main()
