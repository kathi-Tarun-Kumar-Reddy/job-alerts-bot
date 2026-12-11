"""Naukri tips and the missed-run warning. No network, no real state."""
import unittest
from datetime import datetime, timedelta, timezone

from jobbot.tracking import naukri_tips, pipeline_health
from tests.testing_support import make_config

IST = timezone(timedelta(hours=5, minutes=30))
PROFILE = {
    "candidate": {"experience_years": 3, "target_roles": ["Java Developer"]},
    "technical_skills": {"primary": ["Java", "Spring Boot"], "secondary": ["SQL"]},
    "certifications": [],
}


class NaukriTipsTests(unittest.TestCase):
    def test_headline_from_profile(self):
        self.assertEqual(naukri_tips.suggested_headline(PROFILE, "Pune"),
                         "Java Developer | 3+ yrs | Java, Spring Boot | Pune")

    def test_skills_in_demand_from_recent_alerts(self):
        now = datetime(2026, 12, 11, 4, tzinfo=timezone.utc)
        recent, old = (now - timedelta(days=2)).isoformat(), (now - timedelta(days=30)).isoformat()
        state = {"a": {"notified": True, "discovered_at": recent, "missing_skills": ["Kafka", "Docker"]},
                 "b": {"notified": True, "discovered_at": recent, "missing_skills": ["Kafka", "Java"]},
                 "c": {"notified": True, "discovered_at": old, "missing_skills": ["Rust"]}}
        self.assertEqual(naukri_tips.skills_in_demand(state, PROFILE, now), ["Kafka", "Docker"])

    def test_tips_are_sourced_generic_and_rotate(self):
        all_tips = naukri_tips.tips(PROFILE, {}, "Pune")
        for title, body, source in all_tips:
            self.assertTrue(source.startswith("https://"), title)
            self.assertNotIn("Hyderabad", body, "no city is hard-coded")
        day = datetime(2026, 12, 11, 4, tzinfo=timezone.utc)
        titles = {naukri_tips.tip_of_the_day(PROFILE, {}, "Pune", day + timedelta(days=i))[0]
                  for i in range(len(all_tips))}
        self.assertEqual(len(titles), len(all_tips))

    def test_reminder_contains_tip(self):
        text, _ = pipeline_health.naukri_reminder({}, make_config(), datetime(2026, 12, 11, 9, 5, tzinfo=IST),
                                                  state={}, profile=PROFILE)
        self.assertIn("Naukri tip of the day", text)
        self.assertIn("Source</a>", text)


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
