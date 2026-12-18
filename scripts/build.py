"""Build and test the local Codex fork without changing the global installation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone


ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "codex" / "codex-rs"
PROFILE = "dev-small"
TOOLCHAIN = "1.99.1"


def build_environment(proxy: str | None, jobs: int) -> dict[str, str]:
    env = os.environ.copy()
    tools = ROOT / ".toolchain"
    if not (tools / 'msvc/VC/Tools/MSVC').exists():
        if not shutil.which('cl.exe'):
            raise RuntimeError('Open a VS 2022 x64 Native Tools/Developer PowerShell with the C++ build tools and Windows SDK installed.')
        env.update(CARGO_TARGET_DIR=str(ROOT / '.build/target'), CARGO_BUILD_JOBS=str(jobs),
                   CARGO_INCREMENTAL='0', CARGO_NET_GIT_FETCH_WITH_CLI='true',
                   CARGO_HTTP_MULTIPLEXING='false', V8_FROM_SOURCE='0')
        if proxy:
            env.update(HTTPS_PROXY=proxy, HTTP_PROXY=proxy)
        return env
    env.update(
        RUSTUP_HOME=str(tools / "rustup"),
        CARGO_HOME=str(tools / "cargo"),
        CARGO_TARGET_DIR=str(ROOT / ".build" / "target"),
        CARGO_BUILD_JOBS=str(jobs),
        CARGO_INCREMENTAL="0",
        CARGO_NET_GIT_FETCH_WITH_CLI="true",
        CARGO_HTTP_MULTIPLEXING="false",
        CARGO_HTTP_TIMEOUT="120",
        CARGO_TERM_COLOR="never",
        GIT_TERMINAL_PROMPT="0",
        RUST_BACKTRACE="1",
        CMAKE_GENERATOR="Ninja",
        V8_FROM_SOURCE="0",
    )
    temp = tools / "tmp"
    temp.mkdir(exist_ok=True)
    env["TEMP"] = env["TMP"] = str(temp)
    git_settings = [("http.version", "HTTP/1.1"), ("http.lowSpeedLimit", "1024"), ("http.lowSpeedTime", "60")]
    if proxy:
        env["HTTPS_PROXY"] = env["HTTP_PROXY"] = proxy
        git_settings.append(("http.proxy", proxy))
    git_index = int(env.get("GIT_CONFIG_COUNT", "0"))
    for key, value in git_settings:
        env[f"GIT_CONFIG_KEY_{git_index}"] = key
        env[f"GIT_CONFIG_VALUE_{git_index}"] = value
        git_index += 1
    env["GIT_CONFIG_COUNT"] = str(git_index)
    real_git = shutil.which("git")
    if real_git:
        env["CODEX_BUILD_REAL_GIT"] = real_git

    native_rust = tools / "rustup" / "toolchains" / f"{TOOLCHAIN}-x86_64-pc-windows-msvc" / "bin"
    env["RUSTC"] = str(native_rust / "rustc.exe")
    env["RUSTDOC"] = str(native_rust / "rustdoc.exe")
    memory_wrapper = tools / "shims" / "rustc-memory.exe"
    if memory_wrapper.is_file():
        env["RUSTC_WRAPPER"] = str(memory_wrapper)
    lld = tools / "shims" / "lld-link.exe"
    if lld.is_file():
        env["CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_LINKER"] = str(lld)

    msvc = tools / "msvc"
    versions = sorted((msvc / "VC" / "Tools" / "MSVC").glob("*"))
    sdk_versions = sorted((msvc / "Windows Kits" / "10" / "Include").glob("*"))
    if not versions or not sdk_versions:
        raise RuntimeError("Portable MSVC and Windows SDK have not been prepared in .toolchain/msvc")
    vc = versions[-1]
    sdk = msvc / "Windows Kits" / "10"
    sdk_version = sdk_versions[-1].name
    env.update(
        VSCMD_ARG_HOST_ARCH="x64",
        VSCMD_ARG_TGT_ARCH="x64",
        VCToolsVersion=vc.name,
        VCToolsInstallDir=str(vc) + "\\",
        VCINSTALLDIR=str(msvc / "VC") + "\\",
        WindowsSDKVersion=sdk_version + "\\",
        WindowsSdkDir=str(sdk) + "\\",
        WindowsSdkBinPath=str(sdk / "bin") + "\\",
        CC="cl.exe",
        CXX="cl.exe",
    )
    env["INCLUDE"] = ";".join(str(path) for path in [
        vc / "include",
        *(sdk / "Include" / sdk_version / part for part in ("ucrt", "shared", "um", "winrt", "cppwinrt")),
    ])
    env["LIB"] = ";".join(str(path) for path in [
        vc / "lib" / "x64", sdk / "Lib" / sdk_version / "ucrt" / "x64", sdk / "Lib" / sdk_version / "um" / "x64",
    ])
    binaries = [
        tools / "shims",
        native_rust, tools / "cargo" / "bin", vc / "bin" / "Hostx64" / "x64",
        sdk / "bin" / sdk_version / "x64", sdk / "bin" / sdk_version / "x64" / "ucrt",
        tools / "python-deps" / "cmake" / "data" / "bin",
        tools / "python-deps" / "bin",
    ]
    env["PATH"] = os.pathsep.join(map(str, binaries)) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = str(tools / "python-deps") + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHON"] = sys.executable
    env["CODEX_BUILD_COMMIT"] = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT / "codex", text=True,
    ).strip()
    return env


def run(command: list[str], env: dict[str, str]) -> None:
    print("Running: " + subprocess.list2cmdline(command), flush=True)
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    log_path = logs / (datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f") + "-" + command[1] + ".log")
    warnings = 0
    passed_tests = 0
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=WORKSPACE, env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        assert process.stdout is not None
        for line in process.stdout:
            log.write(line)
            log.flush()
            if match := re.search(r"test result: ok\. (\d+) passed;", line):
                passed_tests += int(match.group(1))
            if "can't set `imports_granularity = Item`" in line:
                warnings += 1
                if warnings > 1:
                    continue
            print(line, end="", flush=True)
        status = process.wait()
    if warnings:
        print(f"Stable rustfmt emitted {warnings} upstream nightly-only import-setting warnings.", flush=True)
    print(f"Log: {log_path}", flush=True)
    if status:
        raise subprocess.CalledProcessError(status, command)
    if command[1] == "test" and passed_tests == 0:
        raise RuntimeError("The requested test command did not execute any passing tests")


def prepare_prebuilt_v8_checkout(env: dict[str, str]) -> bool:
    """Use the pinned Rust sources with upstream's precompiled V8 artifact mode."""
    revision = "90a65f887a0c0f048f3784afbcb320b373c8a2e0"
    checkouts = ROOT / ".toolchain" / "cargo" / "git" / "checkouts"
    for checkout in checkouts.glob("rusty_v8-*/" + revision[:7]):
        if (checkout / ".cargo-ok").is_file():
            return False
        git = env["CODEX_BUILD_REAL_GIT"]
        actual = subprocess.check_output([git, "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip()
        if actual != revision:
            raise RuntimeError("Cached V8 source does not match the upstream pinned revision")
        subprocess.run([git, "-C", str(checkout), "diff", "--exit-code", "--ignore-submodules=all"],
                       check=True, stdout=subprocess.DEVNULL)
        # Cargo recursively downloads source-build-only Chromium submodules. The build.rs
        # prebuilt path consumes the root Rust sources and matching released artifacts.
        (checkout / ".cargo-ok").touch()
        print("Verified pinned V8 root sources; using precompiled libraries and bindings.", flush=True)
        return True
    return False


def package(env: dict[str, str]) -> None:
    official = ROOT / ".toolchain" / "official-frontend"
    provenance_path = official / "provenance.json"
    if not provenance_path.is_file():
        raise RuntimeError("Fetch the official frontend with python scripts/prepare_frontend.py first")
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    if provenance.get("version") != "0.174.0-win32-x64" or not provenance.get("verified"):
        raise RuntimeError("Official frontend version or integrity was not verified")
    upstream_package = official / "package" / "vendor" / "x86_64-pc-windows-msvc"
    output = ROOT / "runtime"
    shutil.copytree(upstream_package, output, dirs_exist_ok=True)
    build_dir = Path(env["CARGO_TARGET_DIR"]) / PROFILE
    hashes = {}
    for name in ["codex-app-server.exe", "exec-server.exe"]:
        source = build_dir / name
        if not source.is_file():
            raise RuntimeError(f"Expected build artifact is missing: {source}")
        shutil.copy2(source, output / "bin" / name)
    for source in sorted(output.rglob("*")):
        if source.is_file() and source.name != "build-info.json":
            with source.open("rb") as artifact:
                hashes[source.relative_to(output).as_posix()] = hashlib.file_digest(artifact, "sha256").hexdigest()
    patch = subprocess.check_output(["git", "diff", "rust-v0.174.0"], cwd=ROOT / "codex")
    manifest = {
        "variant": "provider-resume",
        "composition": "official frontend and helpers; locally patched app-server; local exec-server",
        "official_frontend": provenance,
        "upstream": "rust-v0.174.0",
        "source_commit": env["CODEX_BUILD_COMMIT"],
        "source_snapshot_commit": env["CODEX_BUILD_COMMIT"],
        "patch_sha256": hashlib.sha256(patch).hexdigest(),
        "toolchain": TOOLCHAIN,
        "profile": PROFILE,
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "sha256": hashes,
    }
    (output / "build-info.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Custom binaries are ready in {output}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["fmt", "fetch", "build", "package", "test", "check"])
    parser.add_argument("--proxy", help="Optional process-local download proxy")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--offline", action="store_true", help="Use the already verified local dependency cache")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    env = build_environment(args.proxy, args.jobs)
    if args.offline:
        env["CARGO_NET_OFFLINE"] = "true"
    cargo = str(ROOT / ".toolchain" / "rustup" / "toolchains" / f"{TOOLCHAIN}-x86_64-pc-windows-msvc" / "bin" / "cargo.exe")
    if args.action == "fmt":
        run([cargo, "fmt", "--all", "--", "--check"], env)
    elif args.action == "fetch":
        command = [cargo, "fetch", "--locked", "--target", "x86_64-pc-windows-msvc"]
        try:
            run(command, env)
        except subprocess.CalledProcessError:
            if not prepare_prebuilt_v8_checkout(env):
                raise
            run(command, env)
    elif args.action == "build":
        for package_name, binary_name in [
            ("codex-app-server", "codex-app-server"), ("codex-app-server", "exec-server"),
        ]:
            run([cargo, "build", "--locked", "--profile", PROFILE, "-p", package_name, "--bin", binary_name], env)
        package(env)
    elif args.action == "package":
        package(env)
    elif args.action == "check":
        run([cargo, "check", "--locked", "--profile", PROFILE, "-p", "codex-app-server", "--tests"], env)
    else:
        run([cargo, "test", "--locked", "--profile", PROFILE, "-p", "codex-app-server", "--lib",
             "config_manager::provider_tests", "--", "--test-threads=1"], env)
        run([cargo, "test", "--locked", "--profile", PROFILE, "-p", "codex-app-server", "--test", "provider_resume",
             "--", "--test-threads=1"], env)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Build failed: {error}", file=sys.stderr)
        raise SystemExit(1)
