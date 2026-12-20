import unittest

from scripts.keeper_recovery import recovery_decision


SLOT = 1_799_971_200


def run(created_at, status="completed", conclusion="failure"):
    return {"created_at": created_at, "run_started_at": created_at, "head_branch": "main",
            "status": status, "conclusion": conclusion}


class KeeperRecoveryTests(unittest.TestCase):
    def test_no_run_after_slot_dispatches(self):
        self.assertEqual(recovery_decision({"workflow_runs": []}, SLOT), ("dispatch", 0))

    def test_old_run_does_not_satisfy_current_slot(self):
        self.assertEqual(
            recovery_decision({"workflow_runs": [run("2027-01-14T23:59:00Z", conclusion="success")]}, SLOT),
            ("dispatch", 0),
        )

    def test_queued_or_running_collect_is_never_duplicated(self):
        for status in ("queued", "in_progress", "waiting", "requested"):
            self.assertEqual(
                recovery_decision({"workflow_runs": [run("2027-01-15T00:00:00Z", status=status)]}, SLOT),
                ("wait", 1),
            )

    def test_completed_success_satisfies_slot(self):
        self.assertEqual(
            recovery_decision({"workflow_runs": [run("2027-01-15T00:00:00Z", conclusion="success")]}, SLOT),
            ("complete", 1),
        )

    def test_failed_attempt_gets_one_bounded_retry(self):
        self.assertEqual(
            recovery_decision({"workflow_runs": [run("2027-01-15T00:00:00Z")]}, SLOT),
            ("dispatch", 1),
        )

    def test_two_failed_or_cancelled_attempts_exhaust_retry_budget(self):
        runs = [
            run("2027-01-15T00:00:00Z", conclusion="failure"),
            run("2027-01-15T00:10:00Z", conclusion="cancelled"),
        ]
        self.assertEqual(recovery_decision({"workflow_runs": runs}, SLOT), ("exhausted", 2))

    def test_successful_attempt_is_not_undone_by_later_failed_duplicate(self):
        runs = [
            run("2027-01-15T00:00:00Z", conclusion="success"),
            run("2027-01-15T00:30:00Z", conclusion="failure"),
        ]
        self.assertEqual(recovery_decision({"workflow_runs": runs}, SLOT), ("complete", 2))

    def test_in_progress_attempt_waits_even_if_an_earlier_attempt_failed(self):
        runs = [
            run("2027-01-15T00:00:00Z", conclusion="failure"),
            run("2027-01-15T00:10:00Z", status="in_progress", conclusion=None),
        ]
        self.assertEqual(recovery_decision({"workflow_runs": runs}, SLOT), ("wait", 2))

    def test_old_queued_run_that_starts_after_slot_is_counted(self):
        row = run("2027-01-14T23:59:00Z", status="in_progress", conclusion=None)
        row["run_started_at"] = "2027-01-15T00:01:00Z"
        self.assertEqual(recovery_decision({"workflow_runs": [row]}, SLOT), ("wait", 1))

    def test_non_main_success_does_not_satisfy_production_slot(self):
        row = run("2027-01-15T00:00:00Z", conclusion="success")
        row["head_branch"] = "feature/test"
        self.assertEqual(recovery_decision({"workflow_runs": [row]}, SLOT), ("dispatch", 0))

    def test_malformed_timestamp_is_ignored(self):
        self.assertEqual(
            recovery_decision({"workflow_runs": [run("not-a-date", conclusion="success")]}, SLOT),
            ("dispatch", 0),
        )

    def test_main_run_active_since_before_the_slot_blocks_dispatch(self):
        # Created and started before the slot, still running: never duplicate it.
        row = run("2027-01-14T23:50:00Z", status="in_progress", conclusion=None)
        self.assertEqual(recovery_decision({"workflow_runs": [row]}, SLOT), ("wait", 0))
        failed = run("2027-01-15T00:01:00Z")
        self.assertEqual(recovery_decision({"workflow_runs": [failed, row]}, SLOT), ("wait", 1))

    def test_active_non_main_run_does_not_block_production_recovery(self):
        row = run("2027-01-14T23:50:00Z", status="in_progress", conclusion=None)
        row["head_branch"] = "feature/test"
        self.assertEqual(recovery_decision({"workflow_runs": [row]}, SLOT), ("dispatch", 0))

    def test_invalid_api_shape_fails_closed(self):
        with self.assertRaises(ValueError):
            recovery_decision({}, SLOT)


if __name__ == "__main__":
    unittest.main()
