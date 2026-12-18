"""Compare real low/high verbosity in isolated, credential-ephemeral sessions."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import tomllib

from validate_live import ROOT, RpcClient, ValidationError


PROMPT = "解释 HTTP 长连接和连接池的区别，并说明高并发接口场景下如何选择。不要调用工具，直接用中文回答。"
INSTRUCTIONS = "你是一名技术讲解助手，使用中文直接回答问题，不使用任何工具。"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def collect_turn(client, thread_id, effort):
    started_at = time.monotonic()
    started = client.request("turn/start", {
        "threadId": thread_id, "effort": effort,
        "input": [{"type": "text", "text": PROMPT}],
    })
    turn_id = started["turn"]["id"]
    deadline = time.monotonic() + 600
    deltas, messages, usage = [], {}, None
    first_delta = None
    while True:
        event = client.pending.pop(0) if client.pending else client.next(deadline)
        params = event.get("params", {})
        method = event.get("method")
        if params.get("threadId") != thread_id:
            continue
        if method == "thread/tokenUsage/updated":
            usage = params.get("tokenUsage", {}).get("last")
        if method == "item/agentMessage/delta" and params.get("turnId") == turn_id:
            if first_delta is None:
                first_delta = time.monotonic() - started_at
            deltas.append(params.get("delta", ""))
        if method == "item/completed" and params.get("turnId") == turn_id:
            item = params.get("item", {})
            if item.get("type") == "agentMessage":
                messages[item["id"]] = item.get("text", "")
        if method == "turn/completed" and params.get("turn", {}).get("id") == turn_id:
            turn = params["turn"]
            if turn.get("status") != "completed":
                error = turn.get("error") or {}
                # Store only structured error categories; never raw payloads.
                raise ValidationError("turn_failed_" + json.dumps(error.get("codexErrorInfo", "unknown")))
            response = "\n\n".join(messages.values()) if messages else "".join(deltas)
            if not response.strip():
                raise ValidationError("empty_model_reply")
            return response, {
                "thread_id": thread_id, "turn_id": turn_id, "status": "completed",
                "characters": len(response),
                "non_whitespace_characters": sum(not c.isspace() for c in response),
                "duration_seconds": round(time.monotonic() - started_at, 2),
                "first_text_seconds": round(first_delta, 2) if first_delta is not None else None,
                "usage": usage,
            }


def main():
    original_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config_path = original_home / "config.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
    if config.get("model_provider", "openai") != "openai" or config.get("profile"):
        raise ValidationError("requires_unprofiled_official_provider")
    model = config["model"]
    effort = config.get("model_reasoning_effort", "xhigh")
    catalog = Path(config["model_catalog_json"])
    protected = {"config": config_path, "auth": original_home / "auth.json", "catalog": catalog}
    before = {name: digest(path) for name, path in protected.items()}
    runtime = json.loads((ROOT / "active-runtime.json").read_text(encoding="utf-8"))["directory"]
    binary = ROOT / runtime / "bin" / "codex-app-server.exe"
    run_root = ROOT / ".validation" / ("verbosity-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    home, workspace = run_root / "home", run_root / "workspace"
    home.mkdir(parents=True)
    workspace.mkdir()
    (home / "config.toml").write_text(
        f"model = {json.dumps(model)}\nmodel_provider = 'openai'\n"
        f"model_reasoning_effort = {json.dumps(effort)}\n"
        f"model_catalog_json = {json.dumps(str(catalog).replace(chr(92), '/'))}\n"
        "cli_auth_credentials_store = 'ephemeral'\napproval_policy = 'never'\n"
        "sandbox_mode = 'read-only'\nweb_search = 'disabled'\n"
        "[features]\napps = false\nplugins = false\nshell_tool = false\n"
        "unified_exec = false\ncode_mode = false\napply_patch_freeform = false\n"
        "[agents]\nenabled = false\n[shell_environment_policy]\ninherit = 'none'\n",
        encoding="utf-8", newline="\n",
    )
    env = os.environ.copy()
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CHATGPT_ACCESS_TOKEN", "CODEXY_RUNTIME_ROOT"):
        env.pop(key, None)
    env["CODEX_MANAGED_CONFIG_PATH"] = str(home / "absent-managed.toml")
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    report = {
        "model": model, "provider": "openai", "reasoning_effort": effort,
        "prompt": PROMPT, "base_instructions": INSTRUCTIONS,
        "runtime": str(binary), "run_directory": str(run_root),
        "scope": "One real request per level; separate ephemeral threads; same model, prompt and reasoning effort",
        "results": [], "completed": False,
    }
    client = None
    try:
        client = RpcClient(binary, home, env)
        client.initialize()
        tokens = json.loads(protected["auth"].read_text(encoding="utf-8-sig")).get("tokens", {})
        if not tokens.get("access_token") or not tokens.get("account_id"):
            raise ValidationError("official_login_tokens_unavailable")
        client.request("account/login/start", {
            "type": "chatgptAuthTokens", "accessToken": tokens["access_token"],
            "chatgptAccountId": tokens["account_id"],
        })
        del tokens
        for level in ("low", "high"):
            print(json.dumps({"phase": "starting", "verbosity": level, "report": str(run_root / "report.json")}), flush=True)
            thread = client.request("thread/start", {
                "model": model, "modelProvider": "openai", "cwd": str(workspace),
                "ephemeral": True, "baseInstructions": INSTRUCTIONS,
                "config": {"model_verbosity": level},
            })
            if thread.get("model") != model or thread.get("modelProvider") != "openai":
                raise ValidationError("effective_model_or_provider_mismatch")
            response, result = collect_turn(client, thread["thread"]["id"], effort)
            result["verbosity"] = level
            result["effective_model"] = thread["model"]
            result["effective_provider"] = thread["modelProvider"]
            (run_root / f"{level}.txt").write_text(response + "\n", encoding="utf-8", newline="\n")
            report["results"].append(result)
            (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
            print(json.dumps(result), flush=True)
        report["completed"] = True
    except ValidationError as error:
        report["failure"] = str(error)
    except Exception as error:
        report["failure"] = type(error).__name__
    finally:
        if client:
            client.close()
        report["original_files_unchanged"] = {name: before[name] == digest(path) for name, path in protected.items()}
        report["persistent_test_auth_created"] = (home / "auth.json").exists()
        report["default_verbosity_after"] = tomllib.loads(config_path.read_text(encoding="utf-8-sig")).get("model_verbosity")
        if not all(report["original_files_unchanged"].values()) or report["persistent_test_auth_created"]:
            report["completed"] = False
            report["verification_failure"] = "credential_or_config_preservation"
        (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report), flush=True)
    return 0 if report["completed"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({"validation_failed": type(error).__name__}), flush=True)
        raise SystemExit(1)
