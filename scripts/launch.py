"""Run the official terminal against this project's patched local app-server."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from codexy_config import openai_overrides

ROOT = Path(__file__).resolve().parents[1]
active_runtime = ROOT / "active-runtime.json"
runtime_root = ROOT / "runtime"
if active_runtime.is_file():
    runtime_root = ROOT / json.loads(active_runtime.read_text(encoding="utf-8"))["directory"]
if os.environ.get("CODEXY_RUNTIME_ROOT"):
    runtime_root = Path(os.environ["CODEXY_RUNTIME_ROOT"]).resolve()
FRONTEND = runtime_root / "bin" / "codex.exe"
BACKEND = runtime_root / "bin" / "codex-app-server.exe"
TOKEN_ENV = "CODEX_PROVIDER_RESUME_RPC_TOKEN"


class ProcessJob:
    """Close all private child processes if the launcher exits or is terminated."""

    def __init__(self) -> None:
        class BasicLimits(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                        ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
                        ("max_working_set", ctypes.c_size_t), ("active_processes", wintypes.DWORD),
                        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                        ("scheduling", wintypes.DWORD)]

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in
                        ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("basic", BasicLimits), ("io", IoCounters),
                        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                        ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t)]

        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def add(self, process: subprocess.Popen) -> None:
        if not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            process.kill()
            process.wait()
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self) -> None:
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


class LocalBackend:
    def __init__(self, env: dict[str, str], job: ProcessJob, extra_args: list[str] | None = None):
        self.token = secrets.token_urlsafe(48)
        self.ready: queue.Queue[str | None] = queue.Queue()
        self.process = subprocess.Popen(
            [str(BACKEND), "--listen", "ws://127.0.0.1:0", "--session-source", "cli",
             "--ws-auth", "capability-token", "--ws-token-sha256",
             hashlib.sha256(self.token.encode()).hexdigest(), *openai_overrides(env), *(extra_args or [])],
            env={**env, "NO_COLOR": "1"}, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
        )
        job.add(self.process)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.process.stderr is not None
        for line in self.process.stderr:
            match = re.search(r"listening on:\s+(ws://127\.0\.0\.1:[0-9]+)", line)
            if match:
                self.ready.put(match.group(1))
        self.ready.put(None)

    def endpoint(self, timeout: float = 120) -> str:
        try:
            endpoint = self.ready.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeError("Local backend startup timed out.") from None
        if endpoint is None:
            raise RuntimeError("Local backend stopped during startup; check the local Codex configuration.")
        return endpoint

    def close(self) -> None:
        if self.process.poll() is None:
            # The frontend has disconnected. Completed turns and resume settings are
            # persisted by the server before their RPC completion notifications.
            time.sleep(0.3)
            self.process.terminate()
        self.process.wait(timeout=10)


def main(arguments: list[str]) -> int:
    if os.name != "nt":
        raise RuntimeError("This package is built for Windows x64.")
    if not FRONTEND.is_file() or not BACKEND.is_file():
        raise RuntimeError("Runtime missing. Run python scripts/build.py build first.")
    if any(arg in ("--remote", "--remote-auth-token-env", "--no-daemon") or
           arg.startswith(("--remote=", "--remote-auth-token-env=")) for arg in arguments):
        raise RuntimeError("The launcher manages the local backend; omit --remote and --no-daemon.")
    # These commands do not resume a thread and use the unmodified official CLI.
    management = {"login", "logout", "mcp", "features", "completion", "app-server", "debug", "cloud", "update"}
    if any(arg in ("--help", "-h", "--version", "-V") for arg in arguments) or (arguments and arguments[0] in management):
        return subprocess.call([str(FRONTEND), *arguments])
    env = os.environ.copy()
    # The native Codexy TUI and npm launcher share one explicit command controller.
    # Keep this development shortcut on the exact runtime selected by active-runtime.json.
    node = shutil.which("node")
    controller = ROOT / "npm-cli/lib/launch.cjs"
    runtime_info = runtime_root / "build-info.json"
    if not node and runtime_info.is_file() and json.loads(runtime_info.read_text(encoding="utf-8")).get("codexyNativeControls"):
        raise RuntimeError("Codexy channel/account commands require Node.js 22 or newer on PATH.")
    if node and controller.is_file():
        job = ProcessJob()
        previous_sigint = signal.getsignal(signal.SIGINT)
        try:
            frontend = subprocess.Popen([node, str(controller), *arguments],
                env={**env, "CODEXY_RUNTIME_ROOT": str(runtime_root)})
            job.add(frontend)
            signal.signal(signal.SIGINT, lambda *_: None)
            return frontend.wait()
        finally:
            signal.signal(signal.SIGINT, previous_sigint)
            job.close()
    job = ProcessJob()
    backend = None
    previous_sigint = signal.getsignal(signal.SIGINT)
    try:
        backend = LocalBackend(env, job)
        endpoint = backend.endpoint()
        child_env = {**env, TOKEN_ENV: backend.token}
        frontend = subprocess.Popen(
            [str(FRONTEND), "--remote", endpoint, "--remote-auth-token-env", TOKEN_ENV, *arguments],
            env=child_env,
        )
        job.add(frontend)
        # Let the terminal handle Ctrl+C. The launcher still owns child cleanup.
        signal.signal(signal.SIGINT, lambda *_: None)
        return frontend.wait()
    finally:
        signal.signal(signal.SIGINT, previous_sigint)
        try:
            if backend:
                backend.close()
        finally:
            job.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (RuntimeError, OSError) as error:
        print(f"Codex launcher: {error}", file=sys.stderr)
        raise SystemExit(1)
