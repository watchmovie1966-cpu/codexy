"""Observe real inference metadata for old/new isolated Codex backends."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tomllib

from probe_164_identity import LegacyProbeClient
from probe_version_identity import ProbeClient, ROOT, fingerprint, print_safe
from probe_tls_proxy import ObservingProxy


def main():
    original_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config_path = original_home / "config.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
    catalog_path = Path(config["model_catalog_json"])
    protected = {"config": config_path, "auth": original_home / "auth.json", "catalog": catalog_path, "active_runtime": ROOT / "active-runtime.json"}
    before = {key: fingerprint(path) for key, path in protected.items()}
    tokens = json.loads(protected["auth"].read_text(encoding="utf-8-sig")).get("tokens", {})
    if not tokens.get("access_token") or not tokens.get("account_id"):
        raise RuntimeError("official_login_tokens_unavailable")
    run_root = ROOT / ".validation" / ("request-diff-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    run_root.mkdir(parents=True)
    model = next(item for item in json.loads(catalog_path.read_text(encoding="utf-8-sig"))["models"] if item["slug"] == "gpt-6.3-astra")
    catalog = run_root / "catalog.json"
    catalog.write_text(json.dumps({"models": [model]}) + "\n", encoding="utf-8", newline="\n")
    source_164 = Path.home() / ".codex/packages/standalone/releases/0.164.0-x86_64-pc-windows-msvc/bin/codex.exe"
    source_174 = ROOT / "runtime/bin/codex-app-server.exe"
    patched_164 = ROOT / ".validation/version-identity-164-20261215-073313/version-strings-only/bin/codex.exe"
    report = {"model": "gpt-6.3-astra", "scope": "Live TLS observation; only allowlisted non-secret headers and structural/version metadata recorded; no system certificate or proxy changes", "results": []}
    cases = [("original-164", source_164, True, "0.164.0", {}), ("original-174", source_174, False, "0.174.0", {}),
             ("patched-164", patched_164, True, "0.177.4", {}),
             ("wire-version-177-on-164", source_164, True, "0.164.0", {"version": "0.177.4"}),
             ("wire-version-164-on-174", source_174, False, "0.174.0", {"version": "0.164.0"})]
    if len(sys.argv) > 1:
        cases = [case for case in cases if case[0] in sys.argv[1:]]
    print_safe({"report": str(run_root / "report.json")})
    for label, binary, legacy, initialize_version, overrides in cases:
        phase_root = run_root / label
        home, workspace = phase_root / "home", phase_root / "workspace"
        home.mkdir(parents=True)
        workspace.mkdir()
        (home / "config.toml").write_text(
            "model = 'gpt-6.3-astra'\nmodel_provider = 'openai'\nmodel_reasoning_effort = 'low'\n"
            f"model_catalog_json = {json.dumps(catalog.as_posix())}\n"
            "cli_auth_credentials_store = 'ephemeral'\napproval_policy = 'never'\nsandbox_mode = 'read-only'\nweb_search = 'disabled'\n"
            "[features]\napps = false\nplugins = false\nshell_tool = false\nunified_exec = false\ncode_mode = false\napply_patch_freeform = false\n"
            "[agents]\nenabled = false\n[shell_environment_policy]\ninherit = 'none'\n", encoding="utf-8", newline="\n")
        proxy = ObservingProxy(phase_root / "network", header_overrides=overrides)
        env = os.environ.copy()
        for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CHATGPT_ACCESS_TOKEN", "CODEXY_RUNTIME_ROOT"):
            env.pop(key, None)
        env.update(CODEX_MANAGED_CONFIG_PATH=str(home / "absent-managed.toml"), NO_PROXY="localhost,127.0.0.1,::1",
                   HTTPS_PROXY=proxy.address, HTTP_PROXY=proxy.address, ALL_PROXY=proxy.address,
                   CODEX_CA_CERTIFICATE=str(proxy.ca_path), SSL_CERT_FILE=str(proxy.ca_path))
        result = {"phase": label, "trace": str(proxy.directory / "trace.json"), "wire_header_overrides": overrides}
        client = None
        try:
            client = LegacyProbeClient(binary, home, env, label) if legacy else ProbeClient(binary, home, env, label=label)
            client.client_version = initialize_version
            client.redactions = [tokens["access_token"], tokens["account_id"]]
            result["user_agent"] = client.start().get("userAgent")
            client.request("account/login/start", {"type": "chatgptAuthTokens", "accessToken": tokens["access_token"], "chatgptAccountId": tokens["account_id"]})
            thread = client.request("thread/start", {"model": "gpt-6.3-astra", "modelProvider": "openai", "cwd": str(workspace), "ephemeral": True,
                "baseInstructions": "Respond to the user directly. Use codexy_version_probe when asked for its result.",
                "dynamicTools": [{"type": "function", "name": "codexy_version_probe", "description": "Return the test nonce; no file or network access.",
                                  "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}]})
            result["text"] = client.turn_probe(thread["thread"]["id"], False)
            if result["text"]["status"] == "completed" and result["text"]["expected_reply_received"]:
                result["tool"] = client.turn_probe(thread["thread"]["id"], True)
        except Exception as error:
            result["failure"] = type(error).__name__
            if isinstance(error, RuntimeError):
                result["stage"] = client.steps[-1]["method"] if client and client.steps else None
        finally:
            if client:
                result["rpc_steps"] = client.steps
                client.close()
            proxy.close()
        result["persistent_auth_created"] = (home / "auth.json").exists()
        result["network_record_count"] = len(proxy.records)
        report["results"].append(result)
        (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
        print_safe(result)
    report["original_files_unchanged"] = {key: before[key] == fingerprint(path) for key, path in protected.items()}
    (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print_safe({"report": str(run_root / "report.json"), "preserved": report["original_files_unchanged"]})


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print_safe({"capture_failed": type(error).__name__})
        raise SystemExit(1)
