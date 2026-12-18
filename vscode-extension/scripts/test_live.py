"""Validate the extension's real controller with isolated history and memory-only auth."""
from pathlib import Path
from datetime import datetime, timezone
import base64
import json
import os
import subprocess
import time
import tomllib

EXT = Path(__file__).resolve().parents[1]
ROOT = EXT.parent


def main():
    original = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config = tomllib.loads((original / "config.toml").read_text(encoding="utf-8-sig"))
    tokens = json.loads((original / "auth.json").read_text(encoding="utf-8-sig")).get("tokens", {})
    access = tokens.get("access_token", "")
    payload = access.split(".")[1]
    expires = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("exp", 0)
    if expires <= time.time():
        print(json.dumps({"completed": False, "reason": "cached_official_access_token_expired"}))
        return 2
    provider = config.get("model_providers", {}).get("RTOC", {})
    key = provider.get("experimental_bearer_token") or os.environ.get(provider.get("env_key", ""))
    if not key or not tokens.get("account_id"):
        raise RuntimeError("Required existing credentials unavailable")
    root = ROOT / ".validation" / ("vscode-live-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    home = root / "home"
    workspace = root / "workspace"
    home.mkdir(parents=True)
    workspace.mkdir()
    model = config.get("model", "gpt-6.1-sol")
    (home / "config.toml").write_text(f"model={json.dumps(model)}\nmodel_provider='openai'\n"
        "cli_auth_credentials_store='ephemeral'\napproval_policy='on-request'\nsandbox_mode='read-only'\nweb_search='disabled'\n"
        "[features]\napps=false\nplugins=false\ncode_mode=false\nshell_tool=false\nunified_exec=false\n"
        "[agents]\nenabled=false\n[shell_environment_policy]\ninherit='none'\n"
        f"[model_providers.RTOC]\nname='Validation relay'\nbase_url={json.dumps(provider['base_url'])}\n"
        "wire_api='responses'\nenv_key='CODEXY_VALIDATION_RELAY_API_KEY'\nsupports_websockets=false\n", encoding="utf-8")
    env = os.environ.copy()
    env.update(CODEXY_VALIDATION_RELAY_API_KEY=key, NO_PROXY="localhost,127.0.0.1,::1",
               HTTPS_PROXY="http://127.0.0.1:10809", HTTP_PROXY="http://127.0.0.1:10809")
    data = {"root": str(root), "home": str(home), "workspace": str(workspace), "model": model,
            "provider": "RTOC", "accessToken": access, "accountId": tokens["account_id"]}
    print("Validating real endpoints with the VS Code session controller: " + str(root), flush=True)
    result = subprocess.run(["node", str(EXT / "tests/live.js")], input=json.dumps(data), text=True,
                            encoding="utf-8", env=env, timeout=650)
    if (home / "auth.json").exists():
        raise RuntimeError("Unexpected persistent credentials")
    needles = [x.encode() for x in [key, access, tokens.get("refresh_token"), tokens.get("id_token")] if x]
    for file in root.rglob("*"):
        if file.is_file() and any(value in file.read_bytes() for value in needles):
            raise RuntimeError("Credential persistence detected")
    return result.returncode


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({"failureClass": type(error).__name__}))
        raise SystemExit(1)
