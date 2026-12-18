"""Test the packaged extension in an isolated real VS Code extension host."""

from datetime import datetime, timezone
from pathlib import Path
import json
import os
import subprocess
import sys
import zipfile

EXT = Path(__file__).resolve().parents[1]
ROOT = EXT.parent
sys.path.insert(0, str(EXT / "server"))
from runner import ProcessJob


def main():
    root = ROOT / ".validation" / ("vscode-host-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    profile = root / "profile"
    extension_dir = root / "extensions"
    staged = root / "staged"
    workspace = root / "scenario/workspace"
    for folder in [profile / "User", extension_dir, staged, workspace, root / "scenario/home"]:
        folder.mkdir(parents=True, exist_ok=True)
    (profile / "User/settings.json").write_text(json.dumps({"telemetry.telemetryLevel": "off",
        "update.mode": "none", "extensions.autoUpdate": False, "extensions.ignoreRecommendations": True,
        "workbench.startupEditor": "none", "security.workspace.trust.enabled": False,
        "codexy.codexHome": str(root / "scenario/home"), "chat.disableAIFeatures": True}), encoding="utf-8")
    with zipfile.ZipFile(EXT / "dist/codexy-0.1.0.vsix") as vsix:
        vsix.extractall(staged)
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    env.update(CODEXY_TEST_MODE="1", CODEXY_E2E_ROOT=str(root), VSCODE_SKIP_PRELAUNCH="1")
    env["CODEX_APP_SERVER_MANAGED_CONFIG_PATH"] = str(root / "scenario/home/managed_config.toml")
    host = ROOT / ".toolchain/vscode-test/Code.exe"
    if not host.is_file():
        host = Path(r"E:\vscode\Microsoft VS Code\Code.exe")
    args = [str(host), "--user-data-dir", str(profile),
        "--extensions-dir", str(extension_dir), "--extensionDevelopmentPath", str(staged / "extension"),
        "--extensionTestsPath", str(EXT / "tests/vscode.js"), "--disable-extensions", "--disable-gpu",
        "--skip-welcome", "--skip-release-notes", "--disable-workspace-trust", str(workspace)]
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    print("Starting isolated VS Code host: " + str(root), flush=True)
    with (root / "host.log").open("w", encoding="utf-8") as log:
        job = ProcessJob()
        try:
            process = subprocess.Popen(args, env=env, stdout=log, stderr=subprocess.STDOUT,
                                       startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
            job.add(process)
            try:
                code = process.wait(timeout=180)
            except subprocess.TimeoutExpired:
                raise RuntimeError("Isolated extension-host tests timed out") from None
        finally:
            job.close()
    report_path = root / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    print(json.dumps({"exit_code": code, "report": report, "root": str(root)}, ensure_ascii=False), flush=True)
    if code or not report.get("completed"):
        print((root / "host.log").read_text(encoding="utf-8", errors="replace")[-10000:])
        raise SystemExit(1)


if __name__ == "__main__":
    main()
