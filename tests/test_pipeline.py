"""End-to-end pipeline tests with every external call mocked."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from jobbot import check_new_jobs
from jobbot import job_agent
from jobbot.tracking import pipeline_health
from jobbot.matching.semantic_matcher import JobMatcher
from jobbot.telegram.telegram_notifier import job_key
from tests.testing_support import DEVOPS_DESCRIPTION, JAVA_DESCRIPTION, FakeEncoder, FakeTelegram, make_config, profile

NOW = datetime.now(timezone.utc)


def iso(delta_hours):
    return (NOW - timedelta(hours=delta_hours)).isoformat()


def job(job_id, title="DevOps Engineer", description=DEVOPS_DESCRIPTION, location="Hyderabad, India",
        posted=None, **kw):
    base = {"id": job_id, "title": title, "company": "Acme", "location": location, "description": description,
            "url": f"https://jobs.example.com/{job_id}", "apply_url": f"https://jobs.example.com/{job_id}/apply",
            "source": "Greenhouse", "source_key": "greenhouse", "posted": posted, "details_loaded": True,
            "discovery_quality": "employer_api"}
    base.update(kw)
    return base


class FilterTests(unittest.TestCase):
    def test_filtering_rules(self):
        config = make_config()
        jobs = [
            job("gh:a:1"),
            job("gh:a:1"),                                                    # duplicate id
            job("gh:a:2", title="Java Developer"),                            # role
            job("gh:a:3", title="SRE", location="Berlin, Germany"),                        # foreign
            job("gh:a:4", title="Platform Engineer", location="Remote"),                                 # employer, no India marker
            job("li:1", title="Cloud Engineer", location="", description="Acme | AWS, Kubernetes", discovery_quality="email_alert_snippet",
                source="LinkedIn email alert", source_key="email_alerts", company="Not stated"),  # unknown kept
            job("gh:a:5", title="DevOps Engineer III", description="Requires 10+ years of experience"),    # experience
            job("gh:a:6", company="ACME"),                                    # same title+company as gh:a:1
            job("gh:a:7", title="Senior SRE"),                                                    # already notified
        ]
        state = {"gh:a:7": {"notified": True}}
        eligible, counters = check_new_jobs.filter_jobs(jobs, state, config)
        self.assertEqual([j["id"] for j in eligible], ["gh:a:1", "li:1"])
        self.assertEqual(counters["role_rejected"], 1)
        self.assertEqual(counters["location_rejected"], 2)
        self.assertEqual(counters["location_unknown_review"], 1)
        self.assertEqual(counters["experience_rejected"], 1)
        self.assertEqual(counters["duplicate_listing"], 1)
        self.assertEqual(counters["already_tracked"], 1)
        self.assertTrue(eligible[0]["experience_match"])
        self.assertIsNone(eligible[1]["experience_match"])
        self.assertEqual(eligible[1]["location"], "", "location is never invented")

    def test_detail_fetch_budget_and_failure(self):
        config = make_config(discovery__max_detail_fetches_per_run=1)
        jobs = [job("gh:a:1", details_loaded=False, description=""),
                job("gh:a:2", title="SRE", details_loaded=False, description="")]

        def fetch(j, cfg):
            j["description"] = DEVOPS_DESCRIPTION
            j["details_loaded"] = True
        eligible, counters = check_new_jobs.filter_jobs(jobs, {}, config, fetch=fetch)
        self.assertEqual(len(eligible), 1)
        self.assertEqual(counters["detail_fetch_deferred"], 1)

        def broken(j, cfg):
            raise OSError("timeout")
        fresh = [job("gh:a:9", details_loaded=False, description="")]
        eligible, counters = check_new_jobs.filter_jobs(fresh, {}, config, fetch=broken)
        self.assertEqual((eligible, counters["detail_fetch_failed"]), ([], 1))

    def test_removed_listings(self):
        state = {"gh:acme:1": {"notified": True}, "gh:acme:2": {}, "gh:other:3": {}}
        report = {"greenhouse": {"ok_companies": ["acme"]}}
        changed = check_new_jobs.mark_removed_listings(state, [{"id": "gh:acme:2"}], report, make_config())
        self.assertEqual(changed, 1)
        self.assertEqual(state["gh:acme:1"]["listing_status"], "REMOVED")
        self.assertNotIn("listing_status", state["gh:other:3"], "failed/unknown board is not judged")


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.queue = self.dir / "eligible_jobs.json"
        self.state = self.dir / "state_v2.json"
        self.state.write_text("{}", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_agent(self, jobs, delivered=True, dry_run=False, max_per_run=10, urgent=True, review="digest"):
        self.queue.write_text(json.dumps(jobs), encoding="utf-8")
        config = make_config(notifications__max_notifications_per_run=max_per_run,
                             notifications__send_interval_seconds=0, notifications__review_delivery=review)
        config["urgent"]["enabled"] = urgent
        fake_matcher = lambda: JobMatcher(profile=profile(), config=config, encoder=FakeEncoder())
        with patch.object(job_agent, "QUEUE_FILE", self.queue), \
                patch.object(job_agent, "STATE_FILE", self.state), \
                patch.object(job_agent, "APPS_FILE", self.dir / "applications.json"), \
                patch.object(job_agent, "DRY_RUN", dry_run), \
                patch.object(job_agent, "CONFIG", config), \
                patch.object(job_agent, "JobMatcher", side_effect=fake_matcher), \
                patch("jobbot.job_agent.send_text", return_value=delivered) as send:
            counts = job_agent.main()
        return counts, send, json.loads(self.state.read_text(encoding="utf-8"))

    def test_notifies_best_and_freshest_first_with_buttons(self):
        jobs = [job("gh:a:old", posted=iso(30)), job("gh:a:new", posted=iso(0.5)),
                job("gh:a:java", title="Java Developer", description=JAVA_DESCRIPTION, posted=iso(1))]
        counts, send, state = self.run_agent(jobs)
        self.assertEqual(send.call_count, 2)
        first_markup = send.call_args_list[0].kwargs["reply_markup"]
        self.assertIn(f"s:{job_key('gh:a:new')}", json.dumps(first_markup))
        self.assertEqual(first_markup["inline_keyboard"][0][0]["url"], "https://jobs.example.com/gh:a:new/apply")
        self.assertEqual(send.call_args_list[0].kwargs["parse_mode"], "HTML")
        new = state["gh:a:new"]
        self.assertTrue(new["notified"])
        self.assertEqual(new["ai_status"], "NOTIFIED")
        self.assertEqual(new["freshness"], "IMMEDIATE")
        self.assertNotIn("notification_message", new)
        self.assertEqual(state["gh:a:java"]["priority"], "LOW_MATCH")
        self.assertFalse(state["gh:a:java"]["notified"])
        self.assertEqual(state["gh:a:java"]["ai_status"], "AI_REVIEWED")

    def test_stale_jobs_not_alerted(self):
        counts, send, state = self.run_agent([job("gh:a:1", posted=iso(24 * 30))])
        send.assert_not_called()
        self.assertEqual(state["gh:a:1"]["suppressed_reason"], "STALE_POSTING")

    def test_cap_defers_and_next_run_sends(self):
        jobs = [job(f"gh:a:{i}", title=f"DevOps Engineer {i}", posted=iso(i)) for i in range(3)]
        counts, send, state = self.run_agent(jobs, max_per_run=2, urgent=False)
        self.assertEqual(send.call_count, 2)
        pending = [k for k, r in state.items() if r["ai_status"] == "NOTIFICATION_PENDING"]
        self.assertEqual(len(pending), 1)
        self.assertIn("notification_markup", state[pending[0]])
        counts, send, state = self.run_agent([], max_per_run=2, urgent=False)
        self.assertEqual(send.call_count, 1, "deferred alert is sent by the next run's sweep")
        self.assertTrue(all(r["notified"] for r in state.values()))
        counts, send, state = self.run_agent(jobs, max_per_run=2, urgent=False)
        send.assert_not_called()

    def test_failed_delivery_is_retried_not_duplicated(self):
        counts, send, state = self.run_agent([job("gh:a:1", posted=iso(1))], delivered=False)
        self.assertEqual(state["gh:a:1"]["ai_status"], "NOTIFICATION_PENDING")
        self.assertEqual(state["gh:a:1"]["notification_attempts"], 1)
        counts, send, state = self.run_agent([job("gh:a:1", posted=iso(1))], delivered=True)
        self.assertEqual(send.call_count, 1)
        self.assertTrue(state["gh:a:1"]["notified"])
        counts, send, state = self.run_agent([job("gh:a:1", posted=iso(1))], delivered=True)
        send.assert_not_called()

    def test_dry_run_never_sends(self):
        counts, send, state = self.run_agent([job("gh:a:1", posted=iso(1))], dry_run=True)
        send.assert_not_called()
        self.assertFalse(state["gh:a:1"]["notified"])
        self.assertIn("dry_run_tested_at", state["gh:a:1"])

    def test_tracking_fields_persisted(self):
        counts, send, state = self.run_agent([job("gh:a:1", posted=iso(2))])
        rec = state["gh:a:1"]
        for key in ("company", "title", "url", "apply_url", "match_score", "posted_at", "discovered_at",
                    "notified_at", "status", "score_breakdown", "callback_key", "description"):
            self.assertIn(key, rec, key)
        self.assertEqual(rec["status"], "NEW")


class HealthTests(unittest.TestCase):
    def test_incident_alerts_are_deduplicated(self):
        config = make_config()
        bot_state = {"source_health": {"lever": {"status": "FAILED", "consecutive_failures": 1}}}
        t0 = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)
        self.assertEqual(pipeline_health.incident_messages(bot_state, config, t0), [], "one blip is ignored")
        bot_state["source_health"]["lever"]["consecutive_failures"] = 2
        self.assertEqual(len(pipeline_health.incident_messages(bot_state, config, t0)), 1)
        for minutes in (10, 20, 60, 600):
            self.assertEqual(pipeline_health.incident_messages(bot_state, config, t0 + timedelta(minutes=minutes)), [])
        reminder = pipeline_health.incident_messages(bot_state, config, t0 + timedelta(hours=12))
        self.assertIn("Still failing", reminder[0])
        bot_state["source_health"]["lever"].update(status="OK", consecutive_failures=0)
        recovered = pipeline_health.incident_messages(bot_state, config, t0 + timedelta(hours=13))
        self.assertIn("Recovered", recovered[0])
        self.assertEqual(bot_state["incidents"], {})

    def test_daily_summary_once_per_day(self):
        config = make_config()
        config["reminders"]["naukri_refresh"]["enabled"] = False    # covered in test_hardening
        evening = datetime(2026, 12, 10, 16, 0, tzinfo=timezone.utc)   # 21:30 IST
        state = {"a": {"discovered_at": "2026-12-10T05:00:00+00:00", "priority": "HIGH",
                       "notified_at": "2026-12-10T05:01:00+00:00"},
                 "b": {"status": "APPLIED", "applied_at": "2026-12-10T09:00:00+00:00"}}
        bot_state = {"daily": {"2026-12-10": {"runs": 90, "discovered": 700000, "eligible": 4,
                                              "source_failures": 1}}}
        client = FakeTelegram()
        sent = pipeline_health.run(config, state, bot_state, client, dry_run=False, now=evening)
        self.assertEqual(len(sent), 1)
        text = client.sent[0]["text"]
        for expected in ("Daily job summary", "High priority: 1", "Marked applied today: 1", "Source failures today: 1"):
            self.assertIn(expected, text)
        self.assertEqual(pipeline_health.run(config, state, bot_state, client, False,
                                             now=evening + timedelta(minutes=10)), [])
        morning = datetime(2026, 12, 11, 2, 0, tzinfo=timezone.utc)      # 07:30 IST next day
        self.assertEqual(pipeline_health.run(config, state, bot_state, client, False, now=morning), [])

    def test_dry_run_health_never_sends(self):
        client = FakeTelegram()
        bot_state = {"source_health": {"x": {"status": "FAILED", "consecutive_failures": 3}}}
        sent = pipeline_health.run(make_config(), {}, bot_state, client, dry_run=True)
        self.assertTrue(sent)
        self.assertEqual(client.sent, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
