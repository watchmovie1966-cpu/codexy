"""Validate real provider round trips with isolated history and memory-only credentials.

This version-pinned test harness uses app-server's experimental external-token bridge.
It does not copy auth.json, refresh credentials, or migrate the user's history database.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import tomllib
from urllib.parse import urlsplit
import uuid

from build import ROOT


class ValidationError(Exception):
    pass


class RpcClient:
    def __init__(self, binary: Path, home: Path, env: dict[str, str], *, extra_args=None, command=None):
        package = binary.parent.parent / "codex-package.json"
        self.client_version = "0.174.0"
        if package.is_file():
            self.client_version = json.loads(package.read_text(encoding="utf-8"))["version"]
        self.events: queue.Queue = queue.Queue()
        self.pending: list[dict] = []
        self.sequence = 0
        self.process = subprocess.Popen(
            command or [str(binary), "--listen", "stdio://", "--session-source", "cli",
             "--disable-plugin-startup-tasks-for-tests", *(extra_args or [])],
            cwd=home.parent, env={**env, "CODEX_HOME": str(home), "RUST_LOG": "off"},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
        )
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._discard_stderr, daemon=True).start()

    def initialize(self) -> None:
        self.request("initialize", {"clientInfo": {"name": "codex_cli_rs", "version": self.client_version},
                                    "capabilities": {"experimentalApi": True}})
        self.send({"method": "initialized", "params": {}})

    def _read_stdout(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            try:
                self.events.put(json.loads(line))
            except ValueError:
                pass
        self.events.put(None)

    def _discard_stderr(self) -> None:
        assert self.process.stderr is not None
        for _ in self.process.stderr:
            pass

    def send(self, value: dict) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(value, ensure_ascii=False) + "\n")
        self.process.stdin.flush()

    def next(self, deadline: float) -> dict:
        while True:
            try:
                event = self.events.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                raise ValidationError("rpc_timeout") from None
            if event is None:
                raise ValidationError("app_server_stopped")
            if "method" in event and "id" in event:
                # Validation never approves commands, refreshes logins, or invokes tools.
                self.send({"id": event["id"], "error": {"code": -32000, "message": "Unavailable in isolated validation"}})
                continue
            return event

    def request(self, method: str, params: dict) -> dict:
        self.sequence += 1
        request_id = self.sequence
        self.send({"id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + 180
        while True:
            event = self.next(deadline)
            if event.get("id") == request_id:
                if "error" in event:
                    raise ValidationError(f"rpc_error_{event['error'].get('code', 'unknown')}")
                return event["result"]
            if "method" in event:
                self.pending.append(event)

    def turn(self, thread_id: str, marker: str) -> dict:
        started = self.request("turn/start", {"threadId": thread_id, "input": [{
            "type": "text", "text": f"Reply exactly {marker}. Do not call any tools.",
        }]})
        turn_id = started["turn"]["id"]
        deadline = time.monotonic() + 240
        response = []
        while True:
            event = self.pending.pop(0) if self.pending else self.next(deadline)
            params = event.get("params", {})
            if event.get("method") == "item/agentMessage/delta" and params.get("turnId") == turn_id:
                response.append(params.get("delta", ""))
            if event.get("method") == "turn/completed" and params.get("threadId") == thread_id and params.get("turn", {}).get("id") == turn_id:
                turn = params["turn"]
                status = turn.get("status")
                if status != "completed":
                    error = json.dumps(turn.get("error", {})).lower()
                    kind = "model_turn_failed"
                    if "encrypted" in error:
                        kind = "encrypted_context_rejected"
                    elif "401" in error or "unauthorized" in error or "authentication" in error:
                        kind = "authentication_failed"
                    elif "rate limit" in error or "usage_limit" in error:
                        kind = "usage_limit_reached"
                    elif "model_not_found" in error or "not supported" in error:
                        kind = "model_unavailable"
                    raise ValidationError(kind)
                return {"status": status, "expected_marker_received": marker in "".join(response)}

    def close(self) -> None:
        if self.process.stdin:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", default="RTOC")
    parser.add_argument("--model")
    parser.add_argument("--proxy")
    parser.add_argument("--runtime", type=Path, help="Validate a staged runtime without activating it")
    args = parser.parse_args()
    binary = (args.runtime or ROOT / "runtime") / "bin/codex-app-server.exe"
    if not binary.is_file():
        raise ValidationError("custom_binary_not_built")
    original_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config = tomllib.loads((original_home / "config.toml").read_text(encoding="utf-8-sig"))
    provider = config.get("model_providers", {}).get(args.provider, {})
    base_url = provider.get("base_url", "")
    parsed = urlsplit(base_url)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValidationError("relay_requires_plain_https_base_url")
    relay_key = provider.get("experimental_bearer_token") or os.environ.get(provider.get("env_key", ""))
    if not relay_key:
        raise ValidationError("relay_credential_unavailable")
    model = args.model or config.get("model", "gpt-6.1-sol")
    run_root = ROOT / ".validation" / ("live-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    home = run_root / "home"
    workspace = run_root / "workspace"
    home.mkdir(parents=True)
    workspace.mkdir()
    # Provider credentials stay in the child environment; official tokens stay in memory.
    (home / "config.toml").write_text(
        f"model = {json.dumps(model)}\nmodel_provider = 'openai'\n"
        "cli_auth_credentials_store = 'ephemeral'\napproval_policy = 'on-request'\n"
        "sandbox_mode = 'read-only'\nweb_search = 'disabled'\n"
        "[features]\napps = false\nplugins = false\nshell_tool = false\n"
        "unified_exec = false\ncode_mode = false\napply_patch_freeform = false\n"
        "[agents]\nenabled = false\n[shell_environment_policy]\ninherit = 'none'\n"
        f"[model_providers.{json.dumps(args.provider)}]\nname = 'Validation relay'\n"
        f"base_url = {json.dumps(base_url)}\nwire_api = 'responses'\n"
        "env_key = 'CODEX_VALIDATION_RELAY_API_KEY'\nsupports_websockets = false\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["CODEX_VALIDATION_RELAY_API_KEY"] = relay_key
    if args.proxy:
        env["HTTPS_PROXY"] = env["HTTP_PROXY"] = args.proxy
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    report = {"scope": "isolated live endpoints; memory-only external-token auth; OAuth refresh excluded",
              "model": model, "phases": [], "completed": False}
    thread_id = None
    try:
        for index, destination in enumerate(["openai", args.provider, "openai", None]):
            print(f"Live validation phase {index + 1}: {destination or 'restore saved provider'}", flush=True)
            client = RpcClient(binary, home, env)
            try:
                client.initialize()
                tokens = json.loads((original_home / "auth.json").read_text(encoding="utf-8-sig")).get("tokens", {})
                if not tokens.get("access_token") or not tokens.get("account_id"):
                    raise ValidationError("official_login_tokens_unavailable")
                client.request("account/login/start", {"type": "chatgptAuthTokens",
                    "accessToken": tokens["access_token"], "chatgptAccountId": tokens["account_id"]})
                params = {"model": model, "cwd": str(workspace), "excludeTurns": True}
                if destination:
                    params["modelProvider"] = destination
                if thread_id:
                    params["threadId"] = thread_id
                    resumed = client.request("thread/resume", params)
                else:
                    params.pop("excludeTurns")
                    resumed = client.request("thread/start", params)
                    thread_id = resumed["thread"]["id"]
                    report["thread_id"] = thread_id
                if resumed["thread"]["id"] != thread_id or resumed["modelProvider"] != (destination or "openai"):
                    raise ValidationError("thread_identity_or_provider_mismatch")
                phase = {"provider": resumed["modelProvider"], "same_thread_id": True}
                report["phases"].append(phase)
                if index < 3:
                    phase.update(client.turn(thread_id, "PROVIDER_RESUME_" + uuid.uuid4().hex[:12]))
                    if not phase["expected_marker_received"]:
                        raise ValidationError("unexpected_model_reply")
            finally:
                client.close()
            if (home / "auth.json").exists():
                raise ValidationError("unexpected_persistent_auth_file")
        report["completed"] = True
    except ValidationError as error:
        report["failure"] = str(error)
    (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report), flush=True)
    return 0 if report["completed"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        # Never print raw RPC payloads, environment variables, or credential exceptions.
        print(json.dumps({"validation_failed": type(error).__name__}), flush=True)
        raise SystemExit(1)
