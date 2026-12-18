"""Add the validated official compatibility provider without changing defaults."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib

from build import ROOT


def main():
    fragment = (ROOT / "compat/openai-compat.toml").read_text(encoding="utf-8")
    provider = tomllib.loads(fragment)["model_providers"]["openai-compat"]
    validation = ROOT / ".validation/compat-provider-20261215-075042"
    if not json.loads((validation / "report.json").read_text(encoding="utf-8")).get("passed"):
        raise RuntimeError("live_validation_not_passed")
    checks = []
    binaries = [
        ("stock-0.164.0", Path.home() / ".codex/packages/standalone/releases/0.164.0-x86_64-pc-windows-msvc/bin/codex.exe", True),
        ("codexy-0.177.4", ROOT / "runtime-0.177.4-hot/bin/codex-app-server.exe", False),
    ]
    for name, binary, legacy in binaries:
        home = validation / name / "home"
        path = home / "config.toml"
        content = path.read_text(encoding="utf-8").replace("include_internal_metadata = true\n", "")
        path.write_text(content, encoding="utf-8", newline="\n")
        env = {**os.environ, "CODEX_HOME": str(home), "CODEX_MANAGED_CONFIG_PATH": str(home / "absent-managed.toml"), "RUST_LOG": "off"}
        if legacy:
            command = [str(binary), "app-server", "--strict-config", "--print-startup-config"]
            result = subprocess.run(command, env=env, capture_output=True, timeout=45)
        else:
            command = [str(binary), "--strict-config", "--listen", "stdio://"]
            initialization = {"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "codexy-config-check", "version": "0.177.4"}, "capabilities": {"experimentalApi": True}}}
            result = subprocess.run(command, env=env, input=(json.dumps(initialization) + "\n").encode("utf-8"), capture_output=True, timeout=45)
        checks.append({"runtime": name, "strict_config_exit_code": result.returncode})
        if result.returncode:
            raise RuntimeError("strict_configuration_check_failed_" + name)
    original_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config_path = original_home / "config.toml"
    original = config_path.read_bytes()
    bom = original.startswith(b"\xef\xbb\xbf")
    text = original.decode("utf-8-sig")
    before = tomllib.loads(text)
    existing = before.get("model_providers", {}).get("openai-compat")
    if existing is not None and existing != provider:
        raise RuntimeError("existing_compatibility_provider_has_different_settings")
    if existing is None:
        newline = "\r\n" if "\r\n" in text else "\n"
        addition = fragment.replace("\r\n", "\n").replace("\n", newline)
        updated = text.rstrip("\r\n") + newline + newline + addition
        expected = copy.deepcopy(before)
        expected.setdefault("model_providers", {})["openai-compat"] = provider
        if tomllib.loads(updated) != expected:
            raise RuntimeError("unexpected_configuration_change")
        encoded = (b"\xef\xbb\xbf" if bom else b"") + updated.encode("utf-8")
        descriptor, temporary = tempfile.mkstemp(prefix=".codexy-compat-", suffix=".tmp", dir=config_path.parent)
        temporary = Path(temporary)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(encoded)
            if config_path.read_bytes() != original:
                raise RuntimeError("configuration_changed_concurrently")
            os.replace(temporary, config_path)
        finally:
            if temporary.exists():
                temporary.unlink()
    after = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
    receipt = {
        "provider_added": existing is None, "provider_id": "openai-compat",
        "request_version": provider["http_headers"]["version"], "configuration": str(config_path),
        "other_settings_preserved": True, "default_provider": after.get("model_provider", "openai"),
        "default_model": after.get("model"), "default_verbosity": after.get("model_verbosity"),
        "strict_config_checks": checks, "binary_changes": False, "proxy_required": False,
        "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
    }
    (ROOT / "compat/install-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(receipt), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(json.dumps({"compat_provider_install_failed": str(error) if isinstance(error, RuntimeError) else type(error).__name__}), flush=True)
        raise SystemExit(1)
