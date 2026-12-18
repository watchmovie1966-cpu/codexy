"""Exercise the actual PowerShell launcher and official TUI against two local endpoints."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

from winpty import PtyProcess

from build import ROOT
from validate_live import RpcClient


class Endpoint(ThreadingHTTPServer):
    def __init__(self, name: str):
        super().__init__(("127.0.0.1", 0), Handler)
        self.name = name
        self.requests: list[dict] = []
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        body = b'{"data":[]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
        text = "MOCK_" + self.server.name.upper()
        events = [
            {"type": "response.created", "response": {"id": "resp-local"}},
            {"type": "response.output_item.done", "item": {"type": "message", "role": "assistant",
                "id": "msg-local", "content": [{"type": "output_text", "text": text}]}},
            {"type": "response.completed", "response": {"id": "resp-local", "usage": {
                "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}}},
        ]
        payload = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def terminal_phase(command: list[str], env: dict[str, str], workspace: Path,
                   endpoint: Endpoint, expected: str, prompt: str | None = None) -> str:
    process = PtyProcess.spawn(command, cwd=str(workspace), env=env, dimensions=(40, 140))
    events: queue.Queue[str | None] = queue.Queue()

    def read():
        try:
            while True:
                events.put(process.read(16384))
        except (EOFError, OSError):
            events.put(None)

    threading.Thread(target=read, daemon=True).start()
    transcript = ""
    sent = prompt is None
    before = len(endpoint.requests)
    deadline = time.monotonic() + 120
    try:
        while time.monotonic() < deadline:
            try:
                chunk = events.get(timeout=0.2)
            except queue.Empty:
                continue
            if chunk is None:
                raise RuntimeError("Terminal exited before the test turn completed: " + transcript[-2500:])
            transcript += chunk
            if "\x1b[6n" in chunk:
                process.write("\x1b[1;1R")
            if "\x1b[?u" in chunk:
                process.write("\x1b[?0u")
            if not sent and "SEED_CONTEXT" in transcript:
                process.write(prompt)
                # TUI paste-burst detection needs a separate Enter event.
                time.sleep(0.4)
                process.write("\r")
                sent = True
            if len(endpoint.requests) > before and expected in transcript:
                break
        else:
            raise RuntimeError("Terminal test turn timed out: " + transcript[-2500:])
        time.sleep(0.5)
        process.write("\x03")
        time.sleep(0.4)
        process.write("\x03")
        deadline = time.monotonic() + 15
        while process.isalive() and time.monotonic() < deadline:
            time.sleep(0.1)
        if process.isalive():
            raise RuntimeError("Launcher did not exit after the terminal closed")
        if process.exitstatus not in (None, 0):
            raise RuntimeError(f"Launcher returned {process.exitstatus}")
        return transcript
    finally:
        if process.isalive():
            process.terminate(force=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher", type=Path, help="Use an installed native shortcut for the first resume")
    parser.add_argument("--runtime", type=Path, help="Validate a staged runtime without activating it")
    parser.add_argument("--seed-runtime", type=Path, help="Create the initial history with an older runtime")
    parser.add_argument("--model", help="Model selected explicitly during resumed CLI turns")
    args = parser.parse_args()
    run_root = ROOT / ".validation" / ("launcher-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    home = run_root / "home"
    workspace = run_root / "workspace"
    home.mkdir(parents=True)
    workspace.mkdir()
    a, b = Endpoint("a"), Endpoint("b")
    config = ("model='gpt-5.4'\nmodel_provider='a'\ncli_auth_credentials_store='ephemeral'\n"
              "approval_policy='on-request'\nsandbox_mode='read-only'\nweb_search='disabled'\n"
              "[features]\napps=false\nplugins=false\nshell_tool=false\nunified_exec=false\ncode_mode=false\n"
              "[agents]\nenabled=false\n"
              f"[projects.{json.dumps(str(workspace))}]\ntrust_level='trusted'\n")
    for endpoint in (a, b):
        config += (f"[model_providers.{endpoint.name}]\nname='Mock {endpoint.name}'\n"
                   f"base_url='http://127.0.0.1:{endpoint.server_port}/v1'\nwire_api='responses'\n"
                   f"experimental_bearer_token='fake-{endpoint.name}-only'\nsupports_websockets=false\n"
                   "request_max_retries=0\nstream_max_retries=0\n")
    (home / "config.toml").write_text(config, encoding="utf-8")
    env = {**os.environ, "CODEX_HOME": str(home), "NO_PROXY": "localhost,127.0.0.1,::1", "TERM": "xterm-256color"}
    selected_runtime = args.runtime or ROOT / "runtime"
    if args.runtime:
        env["CODEXY_RUNTIME_ROOT"] = str(args.runtime.resolve())
    binary = selected_runtime / "bin/codex-app-server.exe"
    seed_binary = (args.seed_runtime or selected_runtime) / "bin/codex-app-server.exe"
    client = RpcClient(seed_binary, home, env)
    try:
        client.initialize()
        result = client.request("thread/start", {"modelProvider": "a", "cwd": str(workspace)})
        thread_id = result["thread"]["id"]
        client.turn(thread_id, "SEED_CONTEXT")
    finally:
        client.close()
    powershell = str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")
    ps = [powershell, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    report = {"thread_id": thread_id, "phases": [], "completed": False,
              "native_shortcut": str(args.launcher) if args.launcher else None}
    try:
        for endpoint in (b, a):
            print(f"PowerShell + official TUI phase: {endpoint.name}", flush=True)
            if endpoint is b:
                prefix = [str(args.launcher)] if args.launcher else [*ps, str(ROOT / "codex-custom.ps1")]
                command = [*prefix, "resume", thread_id, "-c", "model_provider=b",
                           "--no-alt-screen", "LAUNCHER_HOP_B"]
                if args.model:
                    command.extend(["--model", args.model])
                prompt = None
            else:
                command = [*ps, str(ROOT / "Resume-Codex.ps1"), "-SessionId", thread_id, "-Provider", "a"]
                if args.model:
                    command.extend(["-Model", args.model])
                prompt = "LAUNCHER_HOP_A"
            terminal_phase(command, env, workspace, endpoint, "MOCK_" + endpoint.name.upper(), prompt)
            client = RpcClient(binary, home, env)
            try:
                client.initialize()
                read = client.request("thread/read", {"threadId": thread_id, "includeTurns": True})
                assert read["thread"]["id"] == thread_id
                assert read["thread"]["modelProvider"] == endpoint.name
                report["phases"].append({"provider": endpoint.name, "same_id": True, "saved_provider": True})
            finally:
                client.close()
        def last_user(request: dict) -> str:
            users = [item for item in request["body"].get("input", []) if item.get("role") == "user"]
            return "".join(part.get("text", "") for part in users[-1].get("content", [])) if users else ""

        report["requests"] = {endpoint.name: [{"path": request["path"], "last_user": last_user(request)[-300:]}
                                               for request in endpoint.requests] for endpoint in (a, b)}
        a_turns = [request for request in a.requests if last_user(request) == "LAUNCHER_HOP_A"]
        b_turns = [request for request in b.requests if last_user(request) == "LAUNCHER_HOP_B"]
        assert len(a_turns) == 1 and len(b_turns) == 1
        for endpoint in (a, b):
            assert all(request["auth"] == f"Bearer fake-{endpoint.name}-only" for request in endpoint.requests)
        for request in (a_turns[0], b_turns[0]):
            assert "SEED_CONTEXT" in json.dumps(request["body"]["input"])
            if args.model:
                assert request["body"]["model"] == args.model
        assert "LAUNCHER_HOP_B" in json.dumps(a_turns[0]["body"]["input"])
        report.update(completed=True, auth_isolation=True, history_preserved=True,
                      model=args.model, seed_runtime=str(args.seed_runtime or selected_runtime))
        print("PowerShell + official TUI cross-provider round trip passed.", flush=True)
    finally:
        (run_root / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        a.shutdown()
        b.shutdown()


if __name__ == "__main__":
    main()
