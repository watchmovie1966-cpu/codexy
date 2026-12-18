"""Test catalog query versions and an isolated old backend with only version literals replaced."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import queue
import shutil
import struct
import sys
import time
import tomllib
import uuid

import requests

from validate_live import ROOT, RpcClient, ValidationError


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def print_safe(value):
    print(json.dumps(value, ensure_ascii=True), flush=True)


class ProbeClient(RpcClient):
    def __init__(self, *args, label, **kwargs):
        self.label = label
        self.steps = []
        self.tool_calls = []
        self.nonce = "VERSION_TOOL_" + uuid.uuid4().hex
        super().__init__(*args, **kwargs)

    def next(self, deadline):
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValidationError("rpc_timeout")
            try:
                event = self.events.get(timeout=remaining)
            except queue.Empty:
                raise ValidationError("rpc_timeout") from None
            if event is None:
                raise ValidationError("app_server_stopped")
            if "method" in event and "id" in event:
                params = event.get("params") or {}
                if event["method"] == "item/tool/call" and params.get("tool") == "codexy_version_probe":
                    self.tool_calls.append({"turn_id": params.get("turnId"), "tool": params["tool"]})
                    self.send({"id": event["id"], "result": {
                        "contentItems": [{"type": "inputText", "text": self.nonce}], "success": True,
                    }})
                else:
                    self.send({"id": event["id"], "error": {"code": -32000, "message": "Unavailable in isolated probe"}})
                continue
            return event

    def request(self, method, params):
        step = {"method": method, "status": "started"}
        self.steps.append(step)
        print_safe({"phase": self.label, "rpc": method, "status": "started"})
        self.sequence += 1
        request_id = self.sequence
        self.send({"id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + 45
        started = time.monotonic()
        try:
            while True:
                event = self.next(deadline)
                if event.get("id") == request_id:
                    if "error" in event:
                        raise ValidationError("rpc_error_" + str(event["error"].get("code", "unknown")))
                    step["status"] = "completed"
                    return event["result"]
                if "method" in event:
                    self.pending.append(event)
        except Exception:
            step["status"] = "failed"
            raise
        finally:
            step["seconds"] = round(time.monotonic() - started, 2)

    def start(self):
        result = self.request("initialize", {
            "clientInfo": {"name": "codex_cli_rs", "version": self.client_version},
            "capabilities": {"experimentalApi": True},
        })
        self.send({"method": "initialized", "params": {}})
        return result

    def turn_probe(self, thread_id, use_tool):
        prompt = ("Call codexy_version_probe exactly once. Then reply only with the exact text returned by that tool."
                  if use_tool else "Reply exactly VERSION_IDENTITY_OK. Do not call any tools.")
        started_at = time.monotonic()
        start = self.request("turn/start", {"threadId": thread_id, "effort": "low", "input": [{"type": "text", "text": prompt}]})
        turn_id = start["turn"]["id"]
        deadline = time.monotonic() + 90
        deltas, messages, methods, warnings = [], {}, {}, []
        while True:
            event = self.pending.pop(0) if self.pending else self.next(deadline)
            method = event.get("method", "response")
            methods[method] = methods.get(method, 0) + 1
            params = event.get("params") or {}
            if method == "warning":
                warnings.append({key: params[key] for key in ("message", "summary", "details") if key in params})
            if params.get("turnId") == turn_id:
                if method == "item/agentMessage/delta":
                    deltas.append(params.get("delta", ""))
                if method == "item/completed":
                    item = params.get("item") or {}
                    if item.get("type") == "agentMessage":
                        messages[item["id"]] = item.get("text", "")
            if method == "turn/completed" and params.get("turn", {}).get("id") == turn_id:
                turn = params["turn"]
                answer = "\n".join(messages.values()) if messages else "".join(deltas)
                error = turn.get("error") or {}
                error_message = error.get("message")
                if isinstance(error_message, str):
                    for secret in getattr(self, "redactions", []):
                        if secret:
                            error_message = error_message.replace(secret, "[redacted]")
                    error_message = error_message[:1200]
                return {
                    "status": turn.get("status"), "error_code": error.get("codexErrorInfo"),
                    "error_message": error_message,
                    "expected_reply_received": (self.nonce if use_tool else "VERSION_IDENTITY_OK") in answer,
                    "tool_calls": sum(call["turn_id"] == turn_id for call in self.tool_calls),
                    "seconds": round(time.monotonic() - started_at, 2), "notification_counts": methods,
                    "answer": answer, "warnings": warnings,
                }


def patch_version_strings(source, destination, source_version="0.174.0", reported_version="0.177.4"):
    original = source.read_bytes()
    old, new = source_version.encode("ascii"), reported_version.encode("ascii")
    if len(old) != len(new):
        raise ValidationError("version_strings_must_have_equal_length")
    pe = struct.unpack_from("<I", original, 0x3C)[0]
    if original[pe:pe + 4] != b"PE\0\0":
        raise ValidationError("invalid_pe")
    count = struct.unpack_from("<H", original, pe + 6)[0]
    optional_size = struct.unpack_from("<H", original, pe + 20)[0]
    section_start = pe + 24 + optional_size
    sections = []
    for index in range(count):
        at = section_start + index * 40
        name = original[at:at + 8].rstrip(b"\0").decode("ascii")
        size, offset = struct.unpack_from("<II", original, at + 16)
        flags = struct.unpack_from("<I", original, at + 36)[0]
        sections.append((name, offset, offset + size, flags))
    offsets, start = [], 0
    while (at := original.find(old, start)) >= 0:
        section = next((entry for entry in sections if entry[1] <= at and at + len(old) <= entry[2]), None)
        if not section or section[0] != ".rdata" or section[3] & 0x20000000:
            raise ValidationError("version_literal_outside_nonexecuting_rdata")
        offsets.append(at)
        start = at + len(old)
    if not offsets:
        raise ValidationError("no_version_literals")
    patched = original.replace(old, new)
    destination.parent.mkdir(parents=True)
    destination.write_bytes(patched)
    # Reversing only the recorded spans must recover the exact original executable.
    restored = bytearray(patched)
    for at in offsets:
        restored[at:at + len(old)] = old
    if bytes(restored) != original:
        raise ValidationError("unexpected_binary_changes")
    return {"source_sha256": hashlib.sha256(original).hexdigest(), "patched_sha256": hashlib.sha256(patched).hexdigest(),
            "replacements": len(offsets), "offsets": offsets, "section": ".rdata", "executable_code_unchanged": True,
            "change": f"{source_version} -> {reported_version} version string literals only; same string length"}


def catalog_query(tokens, client_version, user_agent, version_header="0.174.0"):
    try:
        response = requests.get("https://chatgpt.com/backend-api/codex/models", params={"client_version": client_version},
            headers={"Authorization": "Bearer " + tokens["access_token"], "ChatGPT-Account-ID": tokens["account_id"],
                     "User-Agent": user_agent, "version": version_header}, timeout=(10, 25), allow_redirects=False)
        result = {"client_version": client_version, "status": response.status_code}
        if response.status_code == 200:
            models = response.json().get("models", [])
            result.update(model_count=len(models), astra_63_present=any(model.get("slug") == "gpt-6.3-astra" for model in models))
        return result
    except Exception as error:
        return {"client_version": client_version, "failure": type(error).__name__}


def main():
    original_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config_path = original_home / "config.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
    source_catalog = Path(config["model_catalog_json"])
    source_binary = ROOT / "runtime/bin/codex-app-server.exe"
    protected = {"config": config_path, "auth": original_home / "auth.json", "catalog": source_catalog, "old_binary": source_binary}
    before = {key: fingerprint(path) for key, path in protected.items()}
    tokens = json.loads(protected["auth"].read_text(encoding="utf-8-sig")).get("tokens", {})
    if not tokens.get("access_token") or not tokens.get("account_id"):
        raise ValidationError("official_login_tokens_unavailable")
    run_root = ROOT / ".validation" / ("version-identity-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    run_root.mkdir(parents=True)
    patched = run_root / "version-strings-only/bin/codex-app-server.exe"
    report = {"scope": "Old 0.174.0 engine unchanged; compare original vs version literals 0.177.4; same credentials, metadata and prompts",
              "run_directory": str(run_root), "patch": patch_version_strings(source_binary, patched), "results": []}
    report["helpers"] = []
    for name in ("codex-code-mode-host.exe", "exec-server.exe"):
        helper_source, helper_target = source_binary.parent / name, patched.parent / name
        shutil.copyfile(helper_source, helper_target)
        identical = fingerprint(helper_source) == fingerprint(helper_target)
        if not identical:
            raise ValidationError("helper_copy_mismatch")
        report["helpers"].append({"name": name, "same_original_0_174_binary": identical})
    # The RPC client's version remains the real engine version for both phases.
    (patched.parent.parent / "codex-package.json").write_text('{"version":"0.174.0"}\n', encoding="utf-8")
    selected_model = next(model for model in json.loads(source_catalog.read_text(encoding="utf-8-sig"))["models"] if model["slug"] == "gpt-6.3-astra")
    catalog = run_root / "catalog.json"
    catalog.write_text(json.dumps({"models": [selected_model]}) + "\n", encoding="utf-8", newline="\n")
    baseline_ua = None
    for label, binary in (("original-0.174.0", source_binary), ("version-strings-only", patched)):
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
        result = {"phase": label, "engine_version": "0.174.0", "text": None, "tool": None}
        try:
            client = ProbeClient(binary, home, env, label=label)
            initialization = client.start()
            result["user_agent"] = initialization.get("userAgent")
            if label == "original-0.174.0":
                baseline_ua = result["user_agent"]
            client.request("account/login/start", {"type": "chatgptAuthTokens", "accessToken": tokens["access_token"], "chatgptAccountId": tokens["account_id"]})
            thread = client.request("thread/start", {"model": "gpt-6.3-astra", "modelProvider": "openai", "cwd": str(workspace), "ephemeral": True,
                "baseInstructions": "Respond to the user directly. Use codexy_version_probe when asked for its result.",
                "dynamicTools": [{"type": "function", "name": "codexy_version_probe", "description": "Return the test nonce; no file or network access.",
                                  "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}]})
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
    report["catalog_queries"] = [catalog_query(tokens, version, baseline_ua or "codex_cli_rs/0.174.0") for version in ("0.174.0", "0.177.4")]
    report["original_files_unchanged"] = {key: before[key] == fingerprint(path) for key, path in protected.items()}
    (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print_safe(report)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print_safe({"probe_failed": type(error).__name__})
        raise SystemExit(1)
