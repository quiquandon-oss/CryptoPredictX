"""The workflows use only the stored keys that the owner agreed to (proposals 50 and 56, 24 Dec 2026)."""
import re
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).parents[1] / ".github" / "workflows"
KEYS = {
    "agent-pr.yml": {"CPX_AGENT_APP_ID", "CPX_AGENT_APP_PRIVATE_KEY"},
    "collect.yml": {"RESEARCH_READ_TOKEN", "CPX_READ_TOKEN_V1", "CPX_LINEAR_READ_KEY"},
    "private-backup.yml": {"RESEARCH_READ_TOKEN", "BACKUP_WRITE_TOKEN"},
}


def test_each_workflow_uses_only_its_agreed_keys():
    found = {f.name: set(re.findall(r"secrets\.(\w+)", f.read_text())) for f in WORKFLOWS.glob("*.y*ml")}
    assert {k: v for k, v in found.items() if v} == KEYS
    assert not any(re.search(r"secrets\s*\[|toJSON\(\s*secrets|secrets:\s*inherit", f.read_text()) for f in WORKFLOWS.glob("*.y*ml"))


def test_the_hourly_run_has_only_the_bitcoin_jobs():
    jobs = yaml.safe_load((WORKFLOWS / "collect.yml").read_text())["jobs"]
    assert list(jobs) == ["collect", "publish", "verify", "etf-alt-status"]
    assert [k for k, j in jobs.items() if j["permissions"].get("contents") == "write"] == ["publish"]
    assert jobs["publish"]["needs"] == "collect"
    assert jobs["publish"]["if"] == ("${{ !cancelled() && needs.collect.result == 'success' && "
                                     "needs.collect.outputs.has_changes == 'true' }}")
    # Every `needs.<job>` and `steps.<id>` that is still used must exist.
    for name, job in jobs.items():
        text, ids = yaml.safe_dump(job), {s.get("id") for s in job["steps"]}
        needs = {job["needs"]} if isinstance(job.get("needs"), str) else set(job.get("needs", []))
        assert set(re.findall(r"needs\.([\w-]+)\.", text)) <= needs, name
        assert set(re.findall(r"steps\.([\w-]+)\.", text)) <= ids, name
