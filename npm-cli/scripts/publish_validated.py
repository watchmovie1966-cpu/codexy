"""Publish the tested tarball with the user's existing credential kept in memory."""
from datetime import datetime, timezone
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import quote, urlsplit

import requests

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = "https://registry.npmjs.org"


def prior_user_credential():
    from npm_auth import supplied_token
    return supplied_token()


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--defer-download', action='store_true', help='Verify the public version first; download verification is completed separately')
    parser.add_argument('--direct', action='store_true', help='Bypass proxy configuration only for the npm publish child process')
    options = parser.parse_args()
    info = json.loads((ROOT / "npm-cli/dist/package-info.json").read_text(encoding="utf-8"))
    archive = Path(info["archive"])
    version = info["version"]
    validation = json.loads(Path(info["validationReport"]).read_text(encoding="utf-8"))
    if not info.get("tested") or not validation.get("completed") or sha256(archive) != info["sha256"]:
        raise RuntimeError("publication_candidate_not_validated")
    token = prior_user_credential()
    http = requests.Session()
    http.trust_env = False
    identity = http.get(REGISTRY + "/-/whoami", headers={"Authorization": "Bearer " + token}, timeout=(10, 30), allow_redirects=False)
    if identity.status_code != 200 or identity.json().get("username") != "agentself":
        raise RuntimeError("npm_credential_does_not_authorize_agentself")
    http.cookies.clear()
    run = ROOT / ".validation" / ("npm-release-" + version + "-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    run.mkdir(parents=True)
    receipt = {"package": "@agentself/codexy", "version": version, "npmUser": "agentself", "sha256": info["sha256"],
               "archive": str(archive), "runtimeValidation": info["validationReport"], "published": False, "publicDownloadVerified": False}
    receipt_path = ROOT / "npm-cli/dist" / ("publication-" + version + ".json")
    if receipt_path.exists():
        previous = json.loads(receipt_path.read_text(encoding="utf-8"))
        if previous.get("submissionAccepted") and previous.get("sha256") == info["sha256"]:
            receipt.update(previous)

    def stage(name):
        receipt["stage"] = name
        receipt["updatedAt"] = datetime.now(timezone.utc).isoformat()
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(json.dumps({"stage": name, "version": version}), flush=True)

    def metadata():
        response = http.get(REGISTRY + "/@agentself%2Fcodexy", params={"release_check": str(time.time_ns())}, timeout=(10, 30))
        response.raise_for_status()
        return response.json()

    existing = metadata()
    if version not in existing.get("versions", {}) and not receipt.get("submissionAccepted"):
        # The file contains a public environment-variable placeholder, never a credential.
        userconfig = run / "auth-template.npmrc"
        userconfig.write_text("registry=https://registry.npmjs.org/\n//registry.npmjs.org/:_authToken=${CODEXY_NPM_PUBLISH_TOKEN}\n", encoding="utf-8", newline="\n")
        env = {key: value for key, value in os.environ.items() if key.upper() not in {"NPM_CONFIG_USERCONFIG", "NODE_AUTH_TOKEN", "NPM_TOKEN"}}
        env.update(NPM_CONFIG_USERCONFIG=str(userconfig), CODEXY_NPM_PUBLISH_TOKEN=token, NPM_CONFIG_LOGS_MAX='0')
        if options.direct:
            env = {key: value for key, value in env.items() if key.upper() not in {'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NPM_CONFIG_PROXY', 'NPM_CONFIG_HTTPS_PROXY'}}
            env.update(NPM_CONFIG_PROXY='', NPM_CONFIG_HTTPS_PROXY='', NPM_CONFIG_NOPROXY='registry.npmjs.org', NO_PROXY='registry.npmjs.org')
        stage("publishing-validated-tarball")
        result = subprocess.run(["npm.cmd", "publish", str(archive), "--registry=" + REGISTRY + "/", "--access=public", "--tag=latest", "--ignore-scripts", "--json"],
                                cwd=ROOT / "npm-cli", env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
        output = (result.stdout + "\n" + result.stderr).replace(token, "[REDACTED]").replace(quote(token), "[REDACTED]")
        output = re.sub(r"npm_[A-Za-z0-9]+", "[REDACTED]", output)
        (run / "publish-result.txt").write_text(output, encoding="utf-8", newline="\n")
        receipt["publishExitCode"] = result.returncode
        if result.returncode:
            receipt["publishError"] = output[-2500:]
            stage("publish-command-failed")
            print(json.dumps({"publish_error": receipt["publishError"]}), flush=True)
            return 1
        receipt["submissionAccepted"] = True
    elif version in existing.get("versions", {}):
        receipt["alreadyPresent"] = True
    else:
        receipt["resumedAcceptedSubmission"] = True
    stage("checking-public-version-and-latest-tag")
    deadline = time.monotonic() + 1200
    last_update = time.monotonic()
    while True:
        data = metadata()
        published = data.get("versions", {}).get(version)
        if published and data.get("dist-tags", {}).get("latest") == version:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("public_version_or_latest_tag_not_visible")
        if time.monotonic() - last_update >= 30:
            print(json.dumps({"stage": "registry-processing", "version": version, "target_visible": bool(published), "latest": data.get("dist-tags", {}).get("latest")}), flush=True)
            last_update = time.monotonic()
        time.sleep(5)
    distribution = published["dist"]
    url = distribution["tarball"]
    if urlsplit(url).scheme != "https" or urlsplit(url).hostname != "registry.npmjs.org":
        raise RuntimeError("unexpected_public_download_host")
    receipt.update(published=True, publicDistTags=data["dist-tags"], publicDistribution=distribution,
                   packageUrl="https://www.npmjs.com/package/@agentself/codexy/v/" + version)
    if options.defer_download:
        stage("published-public-download-pending")
        print(json.dumps({"published": True, "version": version, "public_download_verified": False, "receipt": str(receipt_path)}), flush=True)
        return 0
    stage("verifying-anonymous-public-download")
    downloaded = run / archive.name
    digest = hashlib.sha256()
    with http.get(url, stream=True, timeout=(15, 90)) as response:
        response.raise_for_status()
        with downloaded.open("wb") as stream:
            for chunk in response.iter_content(1024 * 1024):
                if chunk:
                    stream.write(chunk)
                    digest.update(chunk)
    if digest.hexdigest() != info["sha256"]:
        raise RuntimeError("public_download_differs_from_validated_archive")
    receipt.update(publicDownloadVerified=True, publicDownloadSHA256=digest.hexdigest(), publicDownload=str(downloaded))
    stage("published-and-download-verified")
    (ROOT / "npm-cli/dist/publication.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    info.update(publishedByThisRun=True, publicationReceipt=str(receipt_path))
    (ROOT / "npm-cli/dist/package-info.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"published": True, "version": version, "public_download_verified": True, "receipt": str(receipt_path)}), flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({"publication_failed": type(error).__name__}), flush=True)
        raise SystemExit(1)
