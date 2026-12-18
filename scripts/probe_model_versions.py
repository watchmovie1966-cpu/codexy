"""Compare retained Codexy runtimes using identical current model metadata and auth."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import tomllib

from validate_live import ROOT, RpcClient, ValidationError


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def probe(client, workspace):
    thread = client.request("thread/start", {
        "model": "gpt-6.3-astra", "modelProvider": "openai", "cwd": str(workspace),
        "ephemeral": True,
        "baseInstructions": "Answer the user's text request directly without calling tools.",
    })
    started_at = time.monotonic()
    started = client.request("turn/start", {
        "threadId": thread["thread"]["id"], "effort": "low",
        "input": [{"type": "text", "text": "Reply exactly VERSION_MODEL_CHECK_OK. Do not call any tools."}],
    })
    turn_id = started["turn"]["id"]
    deltas = []
    deadline = time.monotonic() + 180
    while True:
        event = client.pending.pop(0) if client.pending else client.next(deadline)
        params = event.get("params", {})
        if event.get("method") == "item/agentMessage/delta" and params.get("turnId") == turn_id:
            deltas.append(params.get("delta", ""))
        if event.get("method") == "turn/completed" and params.get("turn", {}).get("id") == turn_id:
            turn = params["turn"]
            error = turn.get("error") or {}
            return {
                "status": turn.get("status"), "model": thread.get("model"),
                "provider": thread.get("modelProvider"),
                "error_code": error.get("codexErrorInfo"),
                "expected_marker_received": "VERSION_MODEL_CHECK_OK" in "".join(deltas),
                "duration_seconds": round(time.monotonic() - started_at, 2),
            }


def main():
    original_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config = tomllib.loads((original_home / "config.toml").read_text(encoding="utf-8-sig"))
    catalog_path = Path(config["model_catalog_json"])
    model = next(m for m in json.loads(catalog_path.read_text(encoding="utf-8-sig"))["models"] if m["slug"] == "gpt-6.3-astra")
    paths = {"config": original_home / "config.toml", "auth": original_home / "auth.json", "catalog": catalog_path}
    before = {key: fingerprint(path) for key, path in paths.items()}
    tokens = json.loads(paths["auth"].read_text(encoding="utf-8-sig")).get("tokens", {})
    if not tokens.get("access_token") or not tokens.get("account_id"):
        raise ValidationError("official_login_tokens_unavailable")
    run_root = ROOT / ".validation" / ("model-version-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    run_root.mkdir(parents=True)
    catalog = run_root / "catalog.json"
    catalog.write_text(json.dumps({"models": [model]}) + "\n", encoding="utf-8", newline="\n")
    report = {"scope": "Same current account, exact model catalog, prompt, low effort and disabled tools; separate ephemeral homes; no token refresh", "model": "gpt-6.3-astra", "minimum_client_version_in_catalog": model.get("minimal_client_version"), "results": []}
    for runtime in ("runtime", "runtime-0.177.4-hot"):
        home, workspace = run_root / runtime / "home", run_root / runtime / "workspace"
        home.mkdir(parents=True)
        workspace.mkdir()
        (home / "config.toml").write_text(
            "model = 'gpt-6.3-astra'\nmodel_provider = 'openai'\nmodel_reasoning_effort = 'low'\n"
            f"model_catalog_json = {json.dumps(catalog.as_posix())}\n"
            "cli_auth_credentials_store = 'ephemeral'\napproval_policy = 'never'\nsandbox_mode = 'read-only'\nweb_search = 'disabled'\n"
            "[features]\napps = false\nplugins = false\nshell_tool = false\nunified_exec = false\ncode_mode = false\napply_patch_freeform = false\n"
            "[agents]\nenabled = false\n[shell_environment_policy]\ninherit = 'none'\n",
            encoding="utf-8", newline="\n",
        )
        binary = ROOT / runtime / "bin" / "codex-app-server.exe"
        env = os.environ.copy()
        for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CHATGPT_ACCESS_TOKEN", "CODEXY_RUNTIME_ROOT"):
            env.pop(key, None)
        env["CODEX_MANAGED_CONFIG_PATH"] = str(home / "absent-managed.toml")
        env["NO_PROXY"] = "localhost,127.0.0.1,::1"
        client = None
        result = {"runtime": runtime, "version": json.loads((binary.parent.parent / "codex-package.json").read_text(encoding="utf-8"))["version"]}
        print(json.dumps({"phase": "starting", "version": result["version"], "report": str(run_root / "report.json")}), flush=True)
        try:
            client = RpcClient(binary, home, env)
            client.initialize()
            client.request("account/login/start", {"type": "chatgptAuthTokens", "accessToken": tokens["access_token"], "chatgptAccountId": tokens["account_id"]})
            result.update(probe(client, workspace))
        except ValidationError as error:
            result["failure"] = str(error)
        except Exception as error:
            result["failure"] = type(error).__name__
        finally:
            if client:
                client.close()
        result["persistent_auth_created"] = (home / "auth.json").exists()
        report["results"].append(result)
        (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(json.dumps(result), flush=True)
    report["original_files_unchanged"] = {key: before[key] == fingerprint(path) for key, path in paths.items()}
    (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"probe_failed": type(error).__name__}), flush=True)
        raise SystemExit(1)
