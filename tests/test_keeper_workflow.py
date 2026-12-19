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


# --- decision rules (scripts/keeper_decide.py) ---
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timezone

_SPEC = importlib.util.spec_from_file_location(
    "keeper_decide", Path(__file__).resolve().parents[1] / "scripts" / "keeper_decide.py")
kd = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(kd)

NOW = int(datetime(2026, 12, 19, 20, 15, tzinfo=timezone.utc).timestamp())  # slot 20:07


def run(hhmm, status="completed", conclusion="success"):
    return {"created_at": f"2026-12-19T{hhmm}:00Z", "status": status, "conclusion": conclusion}


def test_slot_before_ten_past_is_previous_hour():
    t = int(datetime(2026, 12, 19, 20, 5, tzinfo=timezone.utc).timestamp())
    assert datetime.fromtimestamp(kd.slot_for(t), timezone.utc).strftime("%H:%M") == "19:07"


def test_missed_slot_dispatches():
    assert kd.decide([run("19:16")], NOW)[0] == "dispatch"


def test_successful_run_in_slot_waits():
    assert kd.decide([run("20:08")], NOW)[0] == "wait"


def test_failed_or_cancelled_run_is_retried():
    for c in ("failure", "cancelled", "timed_out", "startup_failure"):
        assert kd.decide([run("20:08", conclusion=c)], NOW)[0] == "dispatch", c


def test_never_dispatches_while_a_run_is_active():
    for s in ("queued", "in_progress", "waiting", "pending", "requested"):
        assert kd.decide([run("20:08", status=s, conclusion=None), run("19:16")], NOW)[0] == "wait", s
    # an active run from before the slot also blocks a new one
    assert kd.decide([run("19:59", status="in_progress", conclusion=None)], NOW)[0] == "wait"


def test_retry_cap_per_slot():
    runs = [run("20:08", conclusion="failure"), run("20:10", conclusion="failure"),
            run("20:12", conclusion="cancelled")]
    action, reason = kd.decide(runs, NOW)
    assert action == "wait" and "cap" in reason


def test_success_after_failure_waits():
    assert kd.decide([run("20:08", conclusion="failure"), run("20:11")], NOW)[0] == "wait"


def test_cli_reads_api_json():
    out = subprocess.run([sys.executable, str(Path(kd.__file__)), str(NOW)],
                         input=json.dumps({"workflow_runs": [run("20:08", conclusion="failure")]}),
                         capture_output=True, text=True, check=True).stdout
    assert out.startswith("dispatch ")


def test_workflow_uses_decision_script():
    text = WF.read_text()
    assert "python3 scripts/keeper_decide.py" in text
    assert "persist-credentials: false" in text
