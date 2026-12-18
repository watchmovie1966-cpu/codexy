"""Compile the isolated shallow-fetch adapter for Cargo's pinned Git dependencies."""

from pathlib import Path
import shutil
import subprocess

from build import ROOT, build_environment


def main() -> None:
    env = build_environment(None, 2)
    output = ROOT / ".toolchain" / "shims"
    output.mkdir(exist_ok=True)
    compiler = shutil.which("cl.exe", path=env["PATH"])
    if compiler is None:
        raise RuntimeError("Portable MSVC compiler is missing")
    subprocess.run([
        compiler, "/nologo", "/O1", "/MT",
        str(Path(__file__).with_name("git_shallow.c")),
        "/Fe:" + str(output / "git.exe"),
        "/Fo:" + str(output / "git_shallow.obj"),
    ], cwd=output, env=env, check=True)
    subprocess.run([
        compiler, "/nologo", "/O1", "/MT",
        str(Path(__file__).with_name("rustc_memory.c")),
        "/Fe:" + str(output / "rustc-memory.exe"),
        "/Fo:" + str(output / "rustc_memory.obj"),
    ], cwd=output, env=env, check=True)
    rust_lld = ROOT / ".toolchain" / "rustup" / "toolchains" / "1.99.1-x86_64-pc-windows-msvc" / "lib" / "rustlib" / "x86_64-pc-windows-msvc" / "bin" / "rust-lld.exe"
    if rust_lld.is_file():
        shutil.copy2(rust_lld, output / "lld-link.exe")
    print(f"Build-local Git adapter ready: {output / 'git.exe'}")


if __name__ == "__main__":
    main()
