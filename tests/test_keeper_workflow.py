from pathlib import Path

import yaml

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "keeper.yml"


def test_keeper_uses_no_secret_and_least_privilege():
    text = WF.read_text()
    assert "secrets." not in text
    wf = yaml.safe_load(text)
    assert wf["permissions"] == {"actions": "write", "contents": "read"}
    assert wf["concurrency"] == {"group": "keeper", "cancel-in-progress": False}


def test_keeper_only_dispatches_collect_and_itself_on_main():
    text = WF.read_text()
    runs = [l.strip() for l in text.splitlines() if "gh workflow run" in l]
    assert runs and all(("collect.yml" in r or "keeper.yml" in r) and "--ref main" in r for r in runs)
