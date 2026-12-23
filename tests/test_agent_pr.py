import base64
import json
import subprocess

import pytest

from scripts import agent_pr

ENV = {"GITHUB_REPOSITORY": "o/r", "PR_HEAD": "claude/x", "PR_TITLE": "t",
       "APP_ID": "1", "APP_PRIVATE_KEY": "k"}


def api(permissions=agent_pr.APPROVED, selection="selected", granted=agent_pr.APPROVED):
    calls = []

    def call(method, path, token, body=None):
        calls.append((method, path, token, body))
        if path == "/app":
            return {"permissions": permissions}
        if path.endswith("/installation"):
            return {"id": 7, "repository_selection": selection, "permissions": granted}
        if path.endswith("/access_tokens"):
            return {"token": "inst"}
        return {"html_url": "https://github.com/o/r/pull/1"}

    return call, calls


def run(env=ENV, **kw):
    call, calls = api(**kw)
    return agent_pr.open_pr(env, call=call, sign=lambda *a: "jwt", now=1), calls


def test_opens_a_draft_pr_with_a_narrowed_token():
    url, calls = run()
    assert url.endswith("/pull/1")
    assert calls[2][3] == {"repositories": ["r"],
                           "permissions": {"contents": "read", "pull_requests": "write"}}
    assert calls[3][2] == "inst" and calls[3][3]["draft"] and calls[3][3]["base"] == "main"


@pytest.mark.parametrize("kw", [
    {"permissions": {**agent_pr.APPROVED, "workflows": "write"}},
    {"permissions": {"metadata": "read"}},
    {"selection": "all"},
])
def test_refuses_wrong_permissions_or_scope(kw):
    with pytest.raises(SystemExit):
        run(**kw)


@pytest.mark.parametrize("head", ["main", "claude/../main", "other/x", "claude/x y"])
def test_refuses_other_heads(head):
    with pytest.raises(SystemExit):
        run({**ENV, "PR_HEAD": head})


def test_jwt_is_a_valid_rs256_signature(tmp_path):
    key = tmp_path / "k.pem"
    subprocess.run(["openssl", "genrsa", "-out", str(key), "2048"], check=True,
                   capture_output=True)
    head, claims, sig = agent_pr.app_jwt("42", key.read_text(), 1000).split(".")
    pad = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    assert json.loads(pad(claims)) == {"iat": 940, "exp": 1540, "iss": "42"}
    pub, signature = tmp_path / "p.pem", tmp_path / "s"
    subprocess.run(["openssl", "rsa", "-in", str(key), "-pubout", "-out", str(pub)],
                   check=True, capture_output=True)
    signature.write_bytes(pad(sig))
    subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature",
                    str(signature)], input=f"{head}.{claims}".encode(), check=True,
                   capture_output=True)


@pytest.mark.parametrize("granted", [
    {**agent_pr.APPROVED, "workflows": "write"},
    {"contents": "read", "pull_requests": "write", "metadata": "read"},
])
def test_installation_mismatch_prevents_token_creation(granted):
    call, calls = api(granted=granted)
    with pytest.raises(SystemExit, match="installation permissions"):
        agent_pr.open_pr(ENV, call=call, sign=lambda *a: "jwt", now=1)
    assert [c[0] for c in calls] == ["GET", "GET"]
