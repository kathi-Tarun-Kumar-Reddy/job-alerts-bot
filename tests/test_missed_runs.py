"""The missed-run warning. No network, no real state."""
import unittest
from datetime import datetime, timedelta, timezone

from jobbot.tracking import pipeline_health

IST = timezone(timedelta(hours=5, minutes=30))


class MissedRunTests(unittest.TestCase):
    def test_overnight_gap_is_normal(self):
        last = datetime(2026, 12, 11, 0, 31, tzinfo=IST)
        self.assertEqual(pipeline_health.missed_runs(last, datetime(2026, 12, 11, 7, 32, tzinfo=IST)), 0)

    def test_skipped_daytime_runs_are_reported(self):
        last = datetime(2026, 12, 11, 7, 31, tzinfo=IST)
        now = datetime(2026, 12, 11, 11, 35, tzinfo=IST)
        self.assertEqual(pipeline_health.missed_runs(last, now), 3)
        self.assertIn("Hourly runs were skipped",
                      pipeline_health.missed_runs_message({"last_run_success_at": last.isoformat()}, now))
        self.assertIsNone(pipeline_health.missed_runs_message({}, now))


if __name__ == "__main__":
    unittest.main()
