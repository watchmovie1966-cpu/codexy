"""Validate a configurable first-party request-version override, without a proxy."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tomllib

from probe_164_identity import LegacyProbeClient
from probe_version_identity import ProbeClient, ROOT, fingerprint, print_safe


def main():
    original_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config_path = original_home / "config.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
    catalog_path = Path(config["model_catalog_json"])
    source_164 = Path.home() / ".codex/packages/standalone/releases/0.164.0-x86_64-pc-windows-msvc/bin/codex.exe"
    active_runtime = ROOT / json.loads((ROOT / "active-runtime.json").read_text(encoding="utf-8"))["directory"]
    protected = {"config": config_path, "auth": original_home / "auth.json", "catalog": catalog_path,
                 "original_164_binary": source_164, "current_backend": active_runtime / "bin/codex-app-server.exe"}
    before = {key: fingerprint(path) for key, path in protected.items()}
    tokens = json.loads(protected["auth"].read_text(encoding="utf-8-sig")).get("tokens", {})
    if not tokens.get("access_token") or not tokens.get("account_id"):
        raise RuntimeError("official_login_tokens_unavailable")
    provider_fragment = (ROOT / "compat/openai-compat.toml").read_text(encoding="utf-8")
    run_root = ROOT / ".validation" / ("compat-provider-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    run_root.mkdir(parents=True)
    model = next(item for item in json.loads(catalog_path.read_text(encoding="utf-8-sig"))["models"] if item["slug"] == "gpt-6.3-astra")
    catalog = run_root / "catalog.json"
    catalog.write_text(json.dumps({"models": [model]}) + "\n", encoding="utf-8", newline="\n")
    report = {"scope": "Direct upstream requests; no observation proxy, no binary edits; official auth in memory; configurable provider header only",
              "provider": "openai-compat", "request_version": "0.177.4", "results": []}
    print_safe({"report": str(run_root / "report.json")})
    for label, binary, legacy in (("stock-0.164.0", source_164, True), ("codexy-0.177.4", protected["current_backend"], False)):
        home, workspace = run_root / label / "home", run_root / label / "workspace"
        home.mkdir(parents=True)
        workspace.mkdir()
        (home / "config.toml").write_text(
            "model = 'gpt-6.3-astra'\nmodel_provider = 'openai-compat'\nmodel_reasoning_effort = 'low'\n"
            f"model_catalog_json = {json.dumps(catalog.as_posix())}\n"
            "cli_auth_credentials_store = 'ephemeral'\napproval_policy = 'never'\nsandbox_mode = 'read-only'\nweb_search = 'disabled'\n"
            "[features]\napps = false\nplugins = false\nshell_tool = false\nunified_exec = false\ncode_mode = false\napply_patch_freeform = false\n"
            "[agents]\nenabled = false\n[shell_environment_policy]\ninherit = 'none'\n" + provider_fragment,
            encoding="utf-8", newline="\n")
        env = os.environ.copy()
        for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CHATGPT_ACCESS_TOKEN", "CODEXY_RUNTIME_ROOT"):
            env.pop(key, None)
        env["CODEX_MANAGED_CONFIG_PATH"] = str(home / "absent-managed.toml")
        env["NO_PROXY"] = "localhost,127.0.0.1,::1"
        result = {"runtime": label, "text": None, "tool": None}
        client = None
        try:
            client = LegacyProbeClient(binary, home, env, label) if legacy else ProbeClient(binary, home, env, label=label)
            client.redactions = [tokens["access_token"], tokens["account_id"]]
            result["user_agent"] = client.start().get("userAgent")
            client.request("account/login/start", {"type": "chatgptAuthTokens", "accessToken": tokens["access_token"], "chatgptAccountId": tokens["account_id"]})
            thread = client.request("thread/start", {"model": "gpt-6.3-astra", "modelProvider": "openai-compat", "cwd": str(workspace), "ephemeral": True,
                "baseInstructions": "Respond to the user directly. Use codexy_version_probe when asked for its result.",
                "dynamicTools": [{"type": "function", "name": "codexy_version_probe", "description": "Return the test nonce; no file or network access.",
                                  "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}]})
            if thread.get("model") != "gpt-6.3-astra" or thread.get("modelProvider") != "openai-compat":
                raise RuntimeError("effective_model_or_provider_mismatch")
            result["text"] = client.turn_probe(thread["thread"]["id"], False)
            if result["text"]["status"] == "completed" and result["text"]["expected_reply_received"]:
                result["tool"] = client.turn_probe(thread["thread"]["id"], True)
        except Exception as error:
            result["failure"] = type(error).__name__
        finally:
            if client:
                result["rpc_steps"] = client.steps
                client.close()
        result["persistent_auth_created"] = (home / "auth.json").exists()
        report["results"].append(result)
        (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
        print_safe(result)
    report["original_files_unchanged"] = {key: before[key] == fingerprint(path) for key, path in protected.items()}
    report["passed"] = all((item.get("text") or {}).get("expected_reply_received") and (item.get("tool") or {}).get("expected_reply_received") for item in report["results"])
    (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print_safe({"report": str(run_root / "report.json"), "passed": report["passed"], "preserved": report["original_files_unchanged"]})


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print_safe({"compatibility_probe_failed": type(error).__name__})
        raise SystemExit(1)
