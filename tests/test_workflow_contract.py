from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WorkflowContractTests(unittest.TestCase):
    def test_collection_schedule_is_hourly_not_twice_per_hour(self):
        workflow = (ROOT / ".github" / "workflows" / "collect.yml").read_text()
        crons = re.findall(r'^\s*-\s*cron:\s*"([^"]+)"', workflow, flags=re.MULTILINE)
        self.assertEqual(crons, ["7 * * * *"])
        self.assertIn("workflow_dispatch", workflow)
        self.assertIn("cancel-in-progress: false", workflow)

    def test_collector_recovers_from_last_stored_bar_with_overlap(self):
        collector = (ROOT / "crates" / "cpx-ledger" / "src" / "main.rs").read_text()
        self.assertIn("const OVERLAP_BARS: i64 = 8;", collector)
        self.assertIn("Some(last) => last - OVERLAP_BARS * I", collector)
        self.assertIn("const BACKFILL_DAYS: i64 = 30;", collector)

    def test_hourly_pipeline_order_is_preserved(self):
        workflow = (ROOT / ".github" / "workflows" / "collect.yml").read_text()
        steps = [
            workflow.index("./target/release/cpx-collect ledger BTC"),
            workflow.index("./target/release/cpx-forecast ledger BTC"),
            workflow.index("Chronos + TimesFM challengers"),
            workflow.index("./target/release/cpx-report ledger BTC"),
            workflow.index("Commit and push new data"),
        ]
        self.assertEqual(steps, sorted(steps))


if __name__ == "__main__":
    unittest.main()
