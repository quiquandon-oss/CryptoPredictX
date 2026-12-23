#!/usr/bin/env python3
"""Open a draft PR as the cpx-agent-pr GitHub App (QUI-41, condition O).

Reads APP_ID, APP_PRIVATE_KEY, GITHUB_REPOSITORY, PR_HEAD, PR_TITLE, PR_BODY.
Fails closed unless the App's permissions are exactly the approved set and the
installation covers selected repositories only. The key and tokens are never
printed. Standard library plus the `openssl` binary.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
APPROVED = {"contents": "write", "pull_requests": "write", "metadata": "read"}
HEAD_RE = re.compile(r"(claude|antigravity)/[A-Za-z0-9._/-]{1,100}")


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def app_jwt(app_id: str, key: str, now: int) -> str:
    head = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = b64(json.dumps({"iat": now - 60, "exp": now + 540, "iss": app_id}).encode())
    signing = f"{head}.{claims}"
    with tempfile.NamedTemporaryFile("w") as pem:  # mode 0600, removed on close
        pem.write(key)
        pem.flush()
        done = subprocess.run(["openssl", "dgst", "-sha256", "-sign", pem.name],
                              input=signing.encode(), capture_output=True)
    if done.returncode != 0:
        raise SystemExit("could not sign with the App private key")
    return f"{signing}.{b64(done.stdout)}"


def request(method: str, path: str, token: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        API + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": "cpx-agent-pr"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as err:
        raise SystemExit(f"{method} {path}: HTTP {err.code}") from None


def open_pr(env: dict, call=request, sign=app_jwt, now=None) -> str:
    repo, head, title = env["GITHUB_REPOSITORY"], env["PR_HEAD"], env["PR_TITLE"].strip()
    if not HEAD_RE.fullmatch(head) or ".." in head:
        raise SystemExit("head must be a claude/ or antigravity/ branch")
    if not title:
        raise SystemExit("title is empty")
    jwt = sign(env["APP_ID"], env["APP_PRIVATE_KEY"], int(now or time.time()))
    granted = call("GET", "/app", jwt)["permissions"]
    if granted != APPROVED:
        raise SystemExit(f"App permissions {granted} differ from the approved {APPROVED}")
    install = call("GET", f"/repos/{repo}/installation", jwt)
    if install["repository_selection"] != "selected":
        raise SystemExit("the App must be installed on selected repositories only")
    if install["permissions"] != APPROVED:
        raise SystemExit(f"installation permissions {install['permissions']} differ from the approved {APPROVED}")
    token = call("POST", f"/app/installations/{install['id']}/access_tokens", jwt, {
        "repositories": [repo.split("/", 1)[1]],
        "permissions": {"contents": "read", "pull_requests": "write"}})["token"]
    pr = call("POST", f"/repos/{repo}/pulls", token, {
        "title": title, "head": head, "base": "main",
        "body": env.get("PR_BODY", ""), "draft": True})
    return pr["html_url"]


if __name__ == "__main__":
    print(open_pr(dict(os.environ)), file=sys.stdout)
