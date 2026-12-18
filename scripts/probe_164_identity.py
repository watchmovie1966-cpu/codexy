"""Probe retained stock 0.164.0 and a temporary version-string-only copy."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import tomllib
import uuid

from probe_version_identity import ProbeClient, ROOT, catalog_query, fingerprint, patch_version_strings, print_safe
from validate_live import ValidationError


class LegacyProbeClient(ProbeClient):
    def __init__(self, binary, home, env, label):
        self.label = label
        self.steps = []
        self.tool_calls = []
        self.nonce = "VERSION_TOOL_" + uuid.uuid4().hex
        self.client_version = "0.164.0"
        self.events = queue.Queue()
        self.pending = []
        self.sequence = 0
        self.process = subprocess.Popen(
            [str(binary), "app-server", "--listen", "stdio://"], cwd=home.parent,
            env={**env, "CODEX_HOME": str(home), "RUST_LOG": "off"},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
        )
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._discard_stderr, daemon=True).start()

    def start(self):
        result = self.request("initialize", {"clientInfo": {"name": "codex_cli_rs", "version": self.client_version},
                                            "capabilities": {"experimentalApi": True}})
        self.send({"method": "initialized", "params": {}})
        return result


def main():
    original_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    source_root = Path.home() / ".codex/packages/standalone/releases/0.164.0-x86_64-pc-windows-msvc"
    source = source_root / "bin/codex.exe"
    config_path = original_home / "config.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
    catalog_path = Path(config["model_catalog_json"])
    protected = {"config": config_path, "auth": original_home / "auth.json", "catalog": catalog_path,
                 "original_0_164_binary": source, "original_0_164_code_mode_host": source.parent / "codex-code-mode-host.exe",
                 "active_runtime": ROOT / "active-runtime.json"}
    before = {key: fingerprint(path) for key, path in protected.items()}
    tokens = json.loads(protected["auth"].read_text(encoding="utf-8-sig")).get("tokens", {})
    if not tokens.get("access_token") or not tokens.get("account_id"):
        raise ValidationError("official_login_tokens_unavailable")
    run_root = ROOT / ".validation" / ("version-identity-164-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    run_root.mkdir(parents=True)
    patched = run_root / "version-strings-only/bin/codex.exe"
    report = {"engine_version": "0.164.0", "scope": "Actual stock monolithic 0.164.0 app-server; original versus version literals only; same current Astra catalog and credentials",
              "run_directory": str(run_root), "patch": patch_version_strings(source, patched, "0.164.0", "0.177.4"), "results": []}
    helper = source.parent / "codex-code-mode-host.exe"
    shutil.copyfile(helper, patched.parent / helper.name)
    report["same_original_code_mode_host"] = fingerprint(helper) == fingerprint(patched.parent / helper.name)
    if not report["same_original_code_mode_host"]:
        raise ValidationError("helper_copy_mismatch")
    selected = next(model for model in json.loads(catalog_path.read_text(encoding="utf-8-sig"))["models"] if model["slug"] == "gpt-6.3-astra")
    catalog = run_root / "catalog.json"
    catalog.write_text(json.dumps({"models": [selected]}) + "\n", encoding="utf-8", newline="\n")
    baseline_ua = None
    for label, binary in (("original-0.164.0", source), ("version-strings-only", patched)):
        home, workspace = run_root / label / "home", run_root / label / "workspace"
        home.mkdir(parents=True)
        workspace.mkdir()
        (home / "config.toml").write_text(
            "model = 'gpt-6.3-astra'\nmodel_provider = 'openai'\nmodel_reasoning_effort = 'low'\n"
            f"model_catalog_json = {json.dumps(catalog.as_posix())}\n"
            "cli_auth_credentials_store = 'ephemeral'\napproval_policy = 'never'\nsandbox_mode = 'read-only'\nweb_search = 'disabled'\n"
            "[features]\napps = false\nplugins = false\nshell_tool = false\nunified_exec = false\ncode_mode = false\napply_patch_freeform = false\n"
            "[agents]\nenabled = false\n[shell_environment_policy]\ninherit = 'none'\n", encoding="utf-8", newline="\n")
        env = os.environ.copy()
        for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CHATGPT_ACCESS_TOKEN", "CODEXY_RUNTIME_ROOT"):
            env.pop(key, None)
        env["CODEX_MANAGED_CONFIG_PATH"] = str(home / "absent-managed.toml")
        env["NO_PROXY"] = "localhost,127.0.0.1,::1"
        client = None
        result = {"phase": label, "engine_version": "0.164.0", "text": None, "tool": None}
        try:
            client = LegacyProbeClient(binary, home, env, label)
            result["user_agent"] = client.start().get("userAgent")
            if label == "original-0.164.0":
                baseline_ua = result["user_agent"]
            client.request("account/login/start", {"type": "chatgptAuthTokens", "accessToken": tokens["access_token"], "chatgptAccountId": tokens["account_id"]})
            thread = client.request("thread/start", {"model": "gpt-6.3-astra", "modelProvider": "openai", "cwd": str(workspace), "ephemeral": True,
                "baseInstructions": "Respond to the user directly. Use codexy_version_probe when asked for its result.",
                "dynamicTools": [{"type": "function", "name": "codexy_version_probe", "description": "Return the test nonce; no file or network access.",
                                  "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}]})
            result["effective_model"] = thread.get("model")
            result["effective_provider"] = thread.get("modelProvider")
            if thread.get("model") != "gpt-6.3-astra" or thread.get("modelProvider") != "openai":
                raise ValidationError("effective_model_or_provider_mismatch")
            result["text"] = client.turn_probe(thread["thread"]["id"], False)
            if result["text"]["status"] == "completed" and result["text"]["expected_reply_received"]:
                result["tool"] = client.turn_probe(thread["thread"]["id"], True)
        except ValidationError as error:
            result["failure"] = str(error)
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
    print_safe({"phase": "catalog-query-only"})
    report["catalog_queries"] = [catalog_query(tokens, version, baseline_ua or "codex_cli_rs/0.164.0", "0.164.0") for version in ("0.164.0", "0.177.4")]
    report["original_files_unchanged"] = {key: before[key] == fingerprint(path) for key, path in protected.items()}
    (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print_safe(report)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print_safe({"probe_failed": type(error).__name__})
        raise SystemExit(1)
