import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import pages_push_budget as m  # noqa: E402


def ev(day, ref, typ="PushEvent"):
    return {"type": typ, "created_at": f"{day}T10:00:00Z", "payload": {"ref": f"refs/heads/{ref}"}}


class PushBudget(unittest.TestCase):
    def test_ledger_and_non_push_events_are_excluded(self):
        events = [ev("2026-12-20", "ledger"), ev("2026-12-20", "main"),
                  ev("2026-12-20", "feat/x", typ="IssueCommentEvent"), ev("2026-12-21", "feat/x")]
        self.assertEqual(m.non_ledger_pushes(events),
                         [("2026-12-20", "main"), ("2026-12-21", "feat/x")])

    def test_summary_scales_by_factor(self):
        events = [ev("2026-12-20", "a"), ev("2026-12-21", "a"), ev("2026-12-22", "b")]
        r = m.summarise(events, 2.0)
        self.assertEqual(r["non_ledger_pushes"], 3)
        self.assertEqual(r["estimated_builds"], 6.0)
        self.assertAlmostEqual(r["feed_span_days"], 2.0, places=3)
        self.assertAlmostEqual(r["monthly_projection"], 6.0 / 2.0 * 30, places=3)
        self.assertEqual(r["top_branches"][0], ("a", 2))

    def test_recent_projection_uses_only_the_window(self):
        events = [ev("2026-12-01", "a")] * 10 + [ev("2026-12-21", "a"), ev("2026-12-22", "a")]
        # window of 2 days ending 2026-12-22T10:00: 2 pushes (the 12-21 and 12-22 ones)
        self.assertAlmostEqual(m.recent_projection(events, 2.0, 2.0), 2 * 2.0 / 2.0 * 30, places=3)
        self.assertIsNone(m.recent_projection([], 2.0, 2.0))

    def test_unrelated_events_extend_the_feed_span_on_purpose(self):
        # Pushes on days 1 and 2; then three quiet days that hold only comments.
        pushes = [ev("2026-12-01", "a"), ev("2026-12-02", "a")]
        quiet = [ev("2026-12-05", "x", typ="IssueCommentEvent")]
        with_quiet = m.summarise(pushes + quiet, 1.0)
        without = m.summarise(pushes, 1.0)
        self.assertAlmostEqual(with_quiet["feed_span_days"], 4.0, places=3)
        self.assertAlmostEqual(without["feed_span_days"], 1.0, places=3)
        # Same two pushes over a longer covered period => a lower projection.
        self.assertLess(with_quiet["monthly_projection"], without["monthly_projection"])

    def test_recent_window_with_only_newer_unrelated_events_is_empty(self):
        events = [ev("2026-12-01", "a"), ev("2026-12-02", "a"),
                  ev("2026-12-10", "x", typ="IssueCommentEvent")]
        # The last 2 days of the feed contain no pushes: zero, not a guess.
        self.assertEqual(m.recent_projection(events, 1.8, 2.0), 0.0)

    def test_single_timestamp_or_zero_span_gives_no_projection(self):
        self.assertIsNone(m.feed_bounds([ev("2026-12-01", "a")]))
        self.assertIsNone(m.feed_bounds([ev("2026-12-01", "a"), ev("2026-12-01", "b")]))
        self.assertIsNone(m.summarise([ev("2026-12-01", "a")], 1.8)["monthly_projection"])
        self.assertIsNone(m.recent_projection([ev("2026-12-01", "a")], 1.8, 2.0))

    def test_malformed_timestamps_are_skipped_not_fatal(self):
        bad = {"type": "PushEvent", "created_at": "not-a-date", "payload": {"ref": "refs/heads/a"}}
        missing = {"type": "PushEvent", "payload": {"ref": "refs/heads/a"}}
        events = [bad, missing, ev("2026-12-01", "a"), ev("2026-12-03", "a")]
        r = m.summarise(events, 1.0)
        self.assertEqual(r["non_ledger_pushes"], 2)
        self.assertAlmostEqual(r["feed_span_days"], 2.0, places=3)

    def test_empty_feed_does_not_crash(self):
        r = m.summarise([], 1.8)
        self.assertEqual(r["non_ledger_pushes"], 0)
        self.assertIsNone(r["monthly_projection"])

    def test_bad_input_file_is_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"not": "a list"}, fh)
        try:
            with self.assertRaises(ValueError):
                m.load_events([fh.name])
        finally:
            os.unlink(fh.name)


if __name__ == "__main__":
    unittest.main()
