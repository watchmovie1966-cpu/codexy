"""Repeat the patched-identity tool probe in a fresh isolated session."""
import json
import os
from pathlib import Path
import sys
import tomllib
import uuid

from probe_version_identity import ProbeClient, ROOT, fingerprint, print_safe


def main(report_path):
    report_path = Path(report_path).resolve()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    run_root = report_path.parent
    original_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config_path = original_home / "config.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
    paths = {"config": config_path, "auth": original_home / "auth.json", "catalog": Path(config["model_catalog_json"])}
    before = {key: fingerprint(path) for key, path in paths.items()}
    home = run_root / ("tool-repeat-" + uuid.uuid4().hex[:8]) / "home"
    home.mkdir(parents=True)
    workspace = home.parent / "workspace"
    workspace.mkdir()
    (home / "config.toml").write_bytes((run_root / "version-strings-only/home/config.toml").read_bytes())
    tokens = json.loads(paths["auth"].read_text(encoding="utf-8-sig")).get("tokens", {})
    env = os.environ.copy()
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CHATGPT_ACCESS_TOKEN", "CODEXY_RUNTIME_ROOT"):
        env.pop(key, None)
    env["CODEX_MANAGED_CONFIG_PATH"] = str(home / "absent-managed.toml")
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    result = {"phase": "version-strings-only-tool-repeat"}
    client = None
    try:
        client = ProbeClient(run_root / "version-strings-only/bin/codex-app-server.exe", home, env, label=result["phase"])
        result["user_agent"] = client.start().get("userAgent")
        client.request("account/login/start", {"type": "chatgptAuthTokens", "accessToken": tokens["access_token"], "chatgptAccountId": tokens["account_id"]})
        thread = client.request("thread/start", {"model": "gpt-6.3-astra", "modelProvider": "openai", "cwd": str(workspace), "ephemeral": True,
            "baseInstructions": "Respond to the user directly. Use codexy_version_probe when asked for its result.",
            "dynamicTools": [{"type": "function", "name": "codexy_version_probe", "description": "Return the test nonce; no file or network access.",
                              "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}]})
        result["text"] = client.turn_probe(thread["thread"]["id"], False)
        result["tool"] = client.turn_probe(thread["thread"]["id"], True)
    except Exception as error:
        result["failure"] = type(error).__name__
    finally:
        if client:
            result["rpc_steps"] = client.steps
            client.close()
    result["persistent_auth_created"] = (home / "auth.json").exists()
    result["original_files_unchanged"] = {key: before[key] == fingerprint(path) for key, path in paths.items()}
    report["tool_repeat"] = result
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print_safe(result)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as error:
        print_safe({"repeat_failed": type(error).__name__})
        raise SystemExit(1)
