"""Tests for urgent alerts, batching, the Telegram bot run, lifecycle, email
security, health reporting and workflow validation. Every external call is mocked."""
import json
import os
import ssl
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from jobbot.tracking import application_tracker as tracker
from jobbot.core import config_loader
from jobbot.sources import email_alerts_adapter as ea
from jobbot import job_agent
from jobbot.tracking import pipeline_health
from jobbot.sources import source_discovery
from jobbot.core import state_store
from jobbot.telegram import telegram_bot
from jobbot import validate_boards
from jobbot.matching import walkin
from jobbot.core.http_utils import FetchError
from jobbot.matching.semantic_matcher import JobMatcher
from jobbot.telegram.telegram_notifier import TelegramError, build_job_message, build_keyboard, job_key
from tests.testing_support import DEVOPS_DESCRIPTION, FakeEncoder, FakeTelegram, make_config, profile

NOW = datetime.now(timezone.utc)
REPO = Path(__file__).resolve().parent.parent


def iso(minutes_ago):
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


def job(job_id, title="DevOps Engineer", location="Hyderabad, India", posted_min=None, description=DEVOPS_DESCRIPTION):
    return {"id": job_id, "title": title, "company": "Acme", "location": location, "description": description,
            "url": f"https://jobs.example.com/{job_id}", "apply_url": f"https://jobs.example.com/{job_id}/apply",
            "source": "Greenhouse", "source_key": "greenhouse",
            "posted": iso(posted_min) if posted_min is not None else None, "details_loaded": True,
            "discovery_quality": "employer_api"}


class TempFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.state_file = self.dir / "state_v2.json"
        self.apps_file = self.dir / "applications.json"
        self.bot_file = self.dir / "bot_state.json"
        self.queue = self.dir / "eligible_jobs.json"
        self.state_file.write_text("{}", encoding="utf-8")
        self.env = patch.dict(os.environ, {"JOB_STATE_FILE": str(self.state_file),
                                           "APPLICATIONS_FILE": str(self.apps_file),
                                           "BOT_STATE_FILE": str(self.bot_file),
                                           "HEALTH_FILE": str(self.dir / "health.json")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()


# ============================================================== urgent alerts
class UrgentClassificationTests(unittest.TestCase):
    C = make_config()

    def u(self, score=85, priority="HIGH", loc="PREFERRED_CITY", minutes=30):
        posted = iso(minutes) if minutes is not None else None
        return job_agent.is_urgent(score, priority, loc, posted, self.C)

    def test_rules(self):
        self.assertTrue(self.u())
        self.assertTrue(self.u(minutes=59))
        self.assertFalse(self.u(minutes=61), "older than 60 minutes")
        self.assertFalse(self.u(minutes=None), "unknown posting time is never urgent")
        self.assertFalse(self.u(score=79.9, priority="GOOD_MATCH"))
        self.assertFalse(self.u(priority="GOOD_MATCH"), "capped priority is not urgent")
        self.assertFalse(self.u(loc="UNKNOWN"))
        self.assertFalse(self.u(loc="FOREIGN"))
        for loc in ("INDIA_CITY", "REMOTE_INDIA", "INDIA"):
            self.assertTrue(self.u(loc=loc), loc)

    def test_disabled(self):
        c = make_config()
        c["urgent"]["enabled"] = False
        self.assertFalse(job_agent.is_urgent(95, "HIGH", "PREFERRED_CITY", iso(5), c))

    def test_priority_order(self):
        records = {
            "review": {"priority": "REVIEW", "location_status": "PREFERRED_CITY", "freshness": "IMMEDIATE"},
            "good": {"priority": "GOOD_MATCH", "location_status": "PREFERRED_CITY", "freshness": "IMMEDIATE"},
            "remote_high": {"priority": "HIGH", "location_status": "REMOTE_INDIA", "freshness": "IMMEDIATE"},
            "pune_high": {"priority": "HIGH", "location_status": "INDIA_CITY", "freshness": "IMMEDIATE"},
            "hyd_high": {"priority": "HIGH", "location_status": "PREFERRED_CITY", "freshness": "HIGH"},
            "urgent_pune": {"priority": "HIGH", "location_status": "INDIA_CITY", "urgent": True},
        }
        order = sorted(records, key=lambda k: job_agent.order_key(records[k]))
        self.assertEqual(order, ["urgent_pune", "hyd_high", "pune_high", "remote_high", "good", "review"])


class AgentHarness(TempFiles):
    def run_agent(self, jobs, delivered=True, apps=None, **cfg):
        self.queue.write_text(json.dumps(jobs), encoding="utf-8")
        if apps is not None:
            self.apps_file.write_text(json.dumps(apps), encoding="utf-8")
        config = make_config(notifications__send_interval_seconds=0)
        for key, value in cfg.items():
            section, _, field = key.partition("__")
            config[section][field] = value
        sleeps = []
        with patch.object(job_agent, "QUEUE_FILE", self.queue), \
                patch.object(job_agent, "STATE_FILE", self.state_file), \
                patch.object(job_agent, "APPS_FILE", self.apps_file), \
                patch.object(job_agent, "DRY_RUN", False), \
                patch.object(job_agent, "CONFIG", config), \
                patch.object(job_agent, "_sleep", sleeps.append), \
                patch.object(job_agent, "JobMatcher",
                             side_effect=lambda: JobMatcher(profile=profile(), config=config, encoder=FakeEncoder())), \
                patch("jobbot.job_agent.send_text", return_value=delivered) as send:
            counts = job_agent.main()
        return counts, send, json.loads(self.state_file.read_text(encoding="utf-8")), sleeps

    def force_score(self, score):
        original = JobMatcher.match

        def match(self_, j):
            result = original(self_, j)
            result["score"] = score
            return result
        return patch.object(JobMatcher, "match", match)


class AgentLaneTests(AgentHarness):
    def test_previously_stale_job_alerted_after_limit_raised(self):
        self.state_file.write_text(json.dumps({"gh:s:1": {
            "title": "DevOps Engineer", "ai_status": "AI_REVIEWED", "notified": False,
            "suppressed_reason": "STALE_POSTING", "posted_at": iso(10 * 24 * 60)}}), encoding="utf-8")
        with self.force_score(85):
            counts, send, state, _ = self.run_agent([job("gh:s:1", posted_min=10 * 24 * 60)],
                                                    freshness__max_age_days_to_notify=15)
        self.assertEqual(send.call_count, 1)
        self.assertTrue(state["gh:s:1"]["notified"])
        self.assertNotIn("suppressed_reason", state["gh:s:1"])
        with self.force_score(85):
            counts, send, state, _ = self.run_agent([job("gh:s:2", posted_min=20 * 24 * 60)],
                                                    freshness__max_age_days_to_notify=15)
        send.assert_not_called()
        self.assertEqual(state["gh:s:2"]["stale_limit_days"], 15)

    def test_urgent_sent_first_individually_and_once(self):
        with self.force_score(88):
            counts, send, state, _ = self.run_agent([job("gh:a:old", posted_min=600), job("gh:a:new", posted_min=20)])
        self.assertEqual(state["gh:a:new"]["notification_kind"], "URGENT")
        self.assertTrue(state["gh:a:new"]["urgent"])
        self.assertFalse(state["gh:a:old"]["urgent"])
        first_text = send.call_args_list[0].args[0]
        self.assertIn("URGENT", first_text)
        self.assertEqual(counts["urgent_sent"], 1)
        with self.force_score(88):
            counts, send, state, _ = self.run_agent([job("gh:a:new", posted_min=20)])
        send.assert_not_called()

    def test_urgent_has_its_own_budget(self):
        jobs = [job(f"gh:a:{i}", title=f"DevOps Engineer {i}", posted_min=5 + i) for i in range(3)]
        with self.force_score(90):
            counts, send, state, _ = self.run_agent(jobs, notifications__max_notifications_per_run=1)
        self.assertEqual(counts["urgent_sent"], 3)

    def test_unknown_posting_time_never_urgent(self):
        with self.force_score(95):
            counts, send, state, _ = self.run_agent([job("li:1", posted_min=None)])
        self.assertFalse(state["li:1"]["urgent"])
        self.assertEqual(state["li:1"]["notification_kind"], "STANDARD")

    def test_review_jobs_batched_into_one_digest(self):
        jobs = [job(f"gh:r:{i}", title=f"Platform Engineer {i}", posted_min=30) for i in range(4)]
        with self.force_score(55):
            counts, send, state, _ = self.run_agent(jobs)
        self.assertEqual(send.call_count, 1)
        text = send.call_args.args[0]
        self.assertIn("REVIEW DIGEST – 4", text)
        markup = send.call_args.kwargs["reply_markup"]["inline_keyboard"]
        self.assertEqual(len(markup), 4)
        self.assertEqual(markup[0][0]["text"], "🚀 Apply 1")
        self.assertTrue(all(r["notification_kind"] == "DIGEST" and r["notified"] for r in state.values()))
        self.assertEqual(counts["digest_jobs_sent"], 4)

    def test_digest_failure_is_retried_once(self):
        jobs = [job(f"gh:r:{i}", title=f"Cloud Engineer {i}", posted_min=30) for i in range(2)]
        with self.force_score(55):
            counts, send, state, _ = self.run_agent(jobs, delivered=False)
        self.assertTrue(all(r["ai_status"] == "NOTIFICATION_PENDING" for r in state.values()))
        self.assertEqual(counts["telegram_failures"], 2)
        counts, send, state, _ = self.run_agent([], delivered=True)
        self.assertEqual(send.call_count, 1)
        self.assertTrue(all(r["notified"] for r in state.values()))
        counts, send, state, _ = self.run_agent([], delivered=True)
        send.assert_not_called()

    def test_review_delivery_modes(self):
        with self.force_score(55):
            counts, send, state, _ = self.run_agent([job("gh:r:1", posted_min=30)], notifications__review_delivery="off")
        send.assert_not_called()
        self.assertEqual(state["gh:r:1"]["ai_status"], "AI_REVIEWED")

    def test_low_match_never_alerted(self):
        with self.force_score(40):
            counts, send, state, _ = self.run_agent([job("gh:l:1", posted_min=5)])
        send.assert_not_called()

    def test_sends_are_paced(self):
        jobs = [job(f"gh:p:{i}", title=f"SRE {i}", posted_min=300 + i) for i in range(3)]
        with self.force_score(70):
            counts, send, state, sleeps = self.run_agent(jobs, notifications__send_interval_seconds=1)
        self.assertEqual(send.call_count, 3)
        self.assertEqual(sleeps, [1, 1])

    def test_not_interested_suppresses_pending_retry(self):
        self.state_file.write_text(json.dumps({"gh:x:1": {
            "title": "SRE", "ai_status": "NOTIFICATION_PENDING", "notified": False,
            "notification_message": "msg", "status": "NEW"}}), encoding="utf-8")
        counts, send, state, _ = self.run_agent([], apps={"gh:x:1": {"status": "NOT_SUITABLE"}})
        send.assert_not_called()


# ======================================================== application lifecycle
class LifecycleTransitionTests(unittest.TestCase):
    def test_every_user_transition(self):
        for start in ("NEW", "PENDING_REVIEW", "INTERESTED", "SAVED", "APPLY_CLICKED"):
            for target in tracker.USER_SETTABLE:
                rec = {"status": start}
                changed, _ = tracker.set_status(rec, target)
                expected = {
                    "SAVED": "SAVED" if start in ("NEW", "PENDING_REVIEW", "INTERESTED") else
                             ("SAVED" if start == "SAVED" else start),
                    "APPLY_CLICKED": "APPLY_CLICKED" if start in ("NEW", "PENDING_REVIEW", "INTERESTED", "SAVED")
                                     else start,
                }.get(target, target)
                self.assertEqual(rec["status"] if rec["status"] not in tracker.LEGACY_NEW else "NEW",
                                 expected, f"{start} -> {target}")

    def test_applied_family_transitions(self):
        rec = {"status": "APPLIED", "applied_at": "2026-12-01T00:00:00+00:00"}
        for target, ok in (("INTERVIEW", True), ("OFFER", True), ("REJECTED", True), ("APPLIED", False)):
            changed, _ = tracker.set_status(rec, target)
            self.assertEqual(changed, ok, target)
        self.assertEqual(rec["applied_at"], "2026-12-01T00:00:00+00:00", "original application time preserved")
        changed, _ = tracker.set_status(rec, "NOT_SUITABLE")
        self.assertFalse(changed)

    def test_duplicate_application_prevented(self):
        rec = {"status": "INTERVIEW"}
        changed, note = tracker.set_status(rec, "APPLIED")
        self.assertFalse(changed)
        self.assertIn("duplicate", note.lower())

    def test_pipeline_only_statuses(self):
        rec = {"status": "SAVED"}
        self.assertFalse(tracker.set_status(rec, "NEW")[0])
        self.assertFalse(tracker.set_status(rec, "REMOVED")[0])
        self.assertTrue(tracker.set_status(rec, "REMOVED", via="pipeline")[0])

    def test_apply_click_never_marks_applied(self):
        for start in ("NEW", "SAVED", "APPLY_CLICKED"):
            rec = {"status": start}
            tracker.set_status(rec, "APPLY_CLICKED", via="apply_link")
            self.assertNotEqual(rec["status"], "APPLIED")
            self.assertNotIn("applied_at", rec)

    def test_removed_listing_keeps_history(self):
        rec = {"status": "SAVED", "saved": True, "history": [{"status": "SAVED"}], "listing_status": "REMOVED"}
        self.assertEqual(tracker.effective_status(rec), "REMOVED")
        self.assertEqual(rec["history"], [{"status": "SAVED"}])
        applied = {"status": "APPLIED", "listing_status": "REMOVED"}
        self.assertEqual(tracker.effective_status(applied), "APPLIED", "applied jobs stay APPLIED")

    def test_overlay_seeded_from_legacy_record(self):
        apps = {}
        app = tracker.overlay_for(apps, "j", {"status": "APPLIED", "applied_at": "x", "title": "t"})
        self.assertEqual(app, {"status": "APPLIED", "applied_at": "x"})
        app2 = tracker.overlay_for({}, "j", {"status": "PENDING_REVIEW"})
        self.assertEqual(app2["status"], "NEW")

    def test_overlay_wins_in_pipeline_decisions(self):
        record = {"notified": False, "ai_status": "NOTIFICATION_PENDING"}
        self.assertEqual(tracker.get_job_action(state_store.merged(record, {"status": "NOT_SUITABLE"})),
                         tracker.SKIP_USER_DECIDED)


# ============================================================== Telegram bot run
class BotRunTests(TempFiles):
    def setUp(self):
        super().setUp()
        self.key = job_key("gh:a:1")
        self.state_file.write_text(json.dumps({"gh:a:1": {"title": "DevOps", "company": "Acme",
                                                          "callback_key": self.key, "notified": True,
                                                          "status": "PENDING_REVIEW"}}), encoding="utf-8")
        self.config = make_config()

    def cb(self, uid, data, user="555"):
        return {"update_id": uid, "callback_query": {"id": f"q{uid}", "from": {"id": int(user)}, "data": data,
                                                     "message": {"chat": {"id": 1001}}}}

    def test_button_updates_applications_only(self):
        client = FakeTelegram()
        client.updates = [self.cb(5, f"a:{self.key}")]
        state_before = self.state_file.read_text(encoding="utf-8")
        self.assertEqual(telegram_bot.run_once(self.config, client, "555"), 1)
        apps = json.loads(self.apps_file.read_text(encoding="utf-8"))
        self.assertEqual(apps["gh:a:1"]["status"], "APPLIED")
        self.assertEqual(self.state_file.read_text(encoding="utf-8"), state_before, "state_v2 untouched")
        self.assertEqual(json.loads(self.bot_file.read_text())["telegram_offset"], 6)
        self.assertTrue(client.answers, "immediate confirmation")
        self.assertTrue(any("Marked as APPLIED" in m["text"] for m in client.sent))

    def test_offsets_persist_and_duplicates_skipped(self):
        client = FakeTelegram()
        client.updates = [self.cb(5, f"s:{self.key}")]
        telegram_bot.run_once(self.config, client, "555")
        client.sent.clear()
        telegram_bot.run_once(self.config, client, "555")
        self.assertEqual(client.last_offset, 6)
        self.assertEqual(client.sent, [], "update 5 not handled twice")

    def test_unauthorized_gets_no_job_data(self):
        client = FakeTelegram()
        client.updates = [self.cb(5, f"d:{self.key}", user="999"),
                          {"update_id": 6, "message": {"from": {"id": 999}, "chat": {"id": 999}, "text": "/latest"}}]
        telegram_bot.run_once(self.config, client, "555")
        self.assertEqual(client.sent, [])
        self.assertFalse(self.apps_file.exists())

    def test_telegram_outage_is_retried_next_run(self):
        class Down(FakeTelegram):
            def get_updates(self, offset=None, timeout=0):
                raise TelegramError("URLError: network down")
        self.assertEqual(telegram_bot.run_once(self.config, Down(), "555"), 0)
        self.assertFalse(self.bot_file.exists(), "offset not advanced, so nothing is lost")
        client = FakeTelegram()
        client.updates = [self.cb(7, f"s:{self.key}")]
        self.assertEqual(telegram_bot.run_once(self.config, client, "555"), 1)

    def test_main_needs_authorized_user(self):
        client = FakeTelegram()
        client.updates = [self.cb(5, f"s:{self.key}")]
        with patch.object(telegram_bot, "load_config", return_value=self.config), \
                patch.dict(os.environ, {"TELEGRAM_AUTHORIZED_USER_ID": ""}):
            self.assertEqual(telegram_bot.main(client=client), 0)
        self.assertFalse(self.apps_file.exists(), "fail closed without TELEGRAM_AUTHORIZED_USER_ID")
        with patch.object(telegram_bot, "load_config", return_value=self.config), \
                patch.dict(os.environ, {"TELEGRAM_AUTHORIZED_USER_ID": "555"}):
            self.assertEqual(telegram_bot.main(client=client), 0)
        self.assertEqual(json.loads(self.apps_file.read_text())["gh:a:1"]["status"], "SAVED")

    def test_status_health_command(self):
        ctx = telegram_bot.BotContext(make_config(), json.loads(self.state_file.read_text()),
                                      {"source_health": {"lever": {"status": "FAILED", "last_error": "HTTP 503"}},
                                       "last_agent_run": {"model": "loaded"}}, FakeTelegram(), "555", "1001")
        telegram_bot.handle_command(ctx, {"from": {"id": 555}, "chat": {"id": 1001}, "text": "/status"})
        text = ctx.client.sent[-1]["text"]
        for expected in ("Pipeline health", "Last successful run", "AI model: loaded", "lever: FAILED",
                         "HTTP 503", "Pending notifications"):
            self.assertIn(expected, text)

    def test_apply_button_only_for_https_links(self):
        kb = build_keyboard("gh:a:1", "https://jobs.example.com/1/apply")
        self.assertEqual(kb["inline_keyboard"][0][0]["url"], "https://jobs.example.com/1/apply")
        for bad in ("http://insecure.example.com", "javascript:alert(1)", ""):
            first_row = build_keyboard("gh:a:1", bad)["inline_keyboard"][0]
            self.assertNotIn("url", first_row[0], bad)


# ================================================================ email security
class EmailSecurityTests(unittest.TestCase):
    def test_tls_is_verified(self):
        context = ea.tls_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertGreaterEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)

    def test_connect_uses_verified_context(self):
        with patch("imaplib.IMAP4_SSL") as imap:
            ea.connect("imap.gmail.com", 20)
        kwargs = imap.call_args.kwargs
        self.assertEqual(imap.call_args.args, ("imap.gmail.com", 993))
        self.assertEqual(kwargs["ssl_context"].verify_mode, ssl.CERT_REQUIRED)
        with self.assertRaises(ea.EmailAlertError):
            ea.connect("evil host/..", 20)

    def test_credentials_never_in_errors(self):
        class Broken:
            def login(self, user, password):
                raise OSError(f"LOGIN failed for {user} with {password}")

            def logout(self):
                pass
        env = {"IMAP_USER": "me@example.com", "IMAP_PASSWORD": "abcd efgh ijkl mnop"}
        with self.assertRaises(ea.EmailAlertError) as ctx:
            ea.discover(make_config(), {}, imap_factory=lambda h: Broken(), env=env)
        self.assertNotIn("abcd efgh", str(ctx.exception))
        self.assertNotIn("me@example.com", str(ctx.exception))

    def test_email_snippet_cannot_score_high(self):
        snippet = ("Acme | Hyderabad, India | AWS, EKS, Kubernetes, Terraform, Jenkins, Docker, Helm, "
                   "Argo CD, GitOps, Ansible, Linux, Grafana")
        alert_job = {"id": "linkedin:1", "title": "Senior DevOps Engineer", "company": "Acme",
                     "location": "Hyderabad, India", "description": snippet, "url": "https://www.linkedin.com/jobs/view/1/",
                     "source": "LinkedIn email alert", "posted": None}
        config = make_config()
        result = JobMatcher(profile=profile(), config=config, encoder=FakeEncoder()).match(alert_job)
        self.assertEqual(result["data_quality"], "LIMITED")
        priority = job_agent.get_priority(result["score"], None, result["requirements_count"],
                                          result["location"]["status"], result["data_quality"], config)
        self.assertIn(priority, ("REVIEW", "LOW_MATCH"))
        self.assertFalse(job_agent.is_urgent(result["score"], priority, "PREFERRED_CITY", None, config))

    def test_email_time_is_not_posting_time(self):
        msg = build_job_message({"title": "SRE", "company": "A", "source": "LinkedIn email alert", "posted": None,
                                 "alert_received_at": "2026-12-10T06:00:00+00:00"},
                                {"score": 60, "location": {"status": "PREFERRED_CITY"}}, "REVIEW", "UNKNOWN",
                                "2026-12-10T06:05:00+00:00")
        self.assertIn("📅 Posted: Unknown", msg)


# =========================================================== discovery coverage
class EmployerTrackingTests(unittest.TestCase):
    def factory(self, fail=()):
        lists = {"good": [{"id": 1, "title": "DevOps Engineer", "location": {"name": "Hyderabad"},
                           "absolute_url": "https://x/1"}],
                 "quiet": [{"id": 2, "title": "Accountant", "location": {"name": "Paris"},
                            "absolute_url": "https://x/2"}]}

        def make(hosts):
            def fetch(url):
                board = url.split("/boards/")[1].split("/")[0]
                if board in fail:
                    raise FetchError("HTTP 500")
                return {"jobs": lists.get(board, [])}
            return fetch
        return make

    def config(self):
        c = make_config()
        for name in ("lever", "smartrecruiters", "ashby", "email_alerts"):
            c["sources"][name]["enabled"] = False
        c["sources"]["greenhouse"]["boards"] = ["good", "quiet", "broken"]
        return c

    def test_per_employer_health_and_isolation(self):
        bot_state = {}
        jobs, report = source_discovery.discover_all(self.config(), bot_state,
                                                     fetch_factory=self.factory(fail=("broken",)))
        employers = bot_state["employers"]
        self.assertEqual(report["greenhouse"]["status"], "PARTIAL")
        self.assertEqual(employers["greenhouse:good"]["india_relevant"], 1)
        self.assertIn("last_relevant_at", employers["greenhouse:good"])
        self.assertEqual(employers["greenhouse:quiet"]["india_relevant"], 0)
        self.assertEqual(employers["greenhouse:broken"]["consecutive_failures"], 1)
        self.assertIn("last_success_at", employers["greenhouse:good"])
        self.assertEqual([j["id"] for j in jobs], ["gh:good:1", "gh:quiet:2"])

    def test_cold_boards_polled_less_often(self):
        old = (NOW - timedelta(days=10)).isoformat()
        recent_fetch = (NOW - timedelta(minutes=5)).isoformat()
        bot_state = {"employers": {"greenhouse:quiet": {"first_seen_at": old, "last_fetch_at": recent_fetch},
                                   "greenhouse:good": {"first_seen_at": old, "last_relevant_at": old,
                                                       "last_fetch_at": (NOW - timedelta(minutes=40)).isoformat()}}}
        jobs, report = source_discovery.discover_all(self.config(), bot_state, fetch_factory=self.factory())
        self.assertEqual(report["greenhouse"]["cold_skipped"], 1)
        self.assertNotIn("quiet", report["greenhouse"]["ok_companies"], "skipped boards are not judged for removals")
        self.assertIn("good", report["greenhouse"]["ok_companies"], "cold but interval elapsed -> fetched")

    def test_validate_boards_verdicts(self):
        c = self.config()
        verdicts = {r["company"]: r["verdict"] for r in
                    (validate_boards.check_board("greenhouse", b, c, self.factory(fail=("broken",)))
                     for b in ("good", "quiet", "broken"))}
        self.assertEqual(verdicts, {"good": "OK", "quiet": "NO_INDIA_JOBS", "broken": "FAILED"})


# ==================================================================== health
class HealthReportTests(unittest.TestCase):
    def test_snapshot_written_only_on_change_or_age(self):
        bot = {"source_health": {"lever": {"status": "OK"}}}
        first = pipeline_health.snapshot({}, bot)
        self.assertTrue(pipeline_health.snapshot_needs_write({}, first))
        self.assertFalse(pipeline_health.snapshot_needs_write(first, pipeline_health.snapshot({}, bot)))
        bot["source_health"]["lever"]["status"] = "FAILED"
        self.assertTrue(pipeline_health.snapshot_needs_write(first, pipeline_health.snapshot({}, bot)))
        later = NOW + timedelta(hours=7)
        self.assertTrue(pipeline_health.snapshot_needs_write(first, first, now=later))

    def test_report_from_snapshot_when_cache_lost(self):
        snap = pipeline_health.snapshot({}, {"source_health": {"ashby": {"status": "OK"}},
                                             "last_run_success_at": "2026-12-10T06:00:00+00:00",
                                             "last_agent_run": {"model": "loaded"}})
        text = pipeline_health.build_health_report({}, {}, {}, snap)
        self.assertIn("ashby: OK", text)
        self.assertIn("snapshot from", text)
        self.assertNotIn("Unknown", text.split("\n")[1])

    def test_snapshot_contains_no_job_details(self):
        snap = pipeline_health.snapshot({"j": {"title": "Secret role", "description": "x"}}, {})
        self.assertNotIn("Secret role", json.dumps(snap))


class NaukriReminderTests(unittest.TestCase):
    IST = timezone(timedelta(hours=5, minutes=30))

    def at(self, y, m, d, h):
        return datetime(y, m, d, h, 0, tzinfo=self.IST)

    def test_sent_once_per_day_after_hour(self):
        c, bot = make_config(), {}
        self.assertIsNone(pipeline_health.naukri_reminder(bot, c, self.at(2026, 12, 11, 8)), "before 9 AM")
        client = FakeTelegram()
        pipeline_health.run(c, {}, bot, client, dry_run=False, now=self.at(2026, 12, 11, 9))
        reminders = [m for m in client.sent if "Your Naukri morning routine" in m["text"]]
        self.assertEqual(len(reminders), 1)
        button = reminders[0]["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(button["url"], "https://www.naukri.com/mnjuser/profile")
        self.assertNotIn("re-upload", reminders[0]["text"], "Friday: no resume reminder")
        client.sent.clear()
        pipeline_health.run(c, {}, bot, client, dry_run=False, now=self.at(2026, 12, 11, 15))
        self.assertFalse([m for m in client.sent if "Your Naukri morning routine" in m["text"]], "only once a day")

    def test_monday_adds_resume_upload(self):
        text, _ = pipeline_health.naukri_reminder({}, make_config(), self.at(2026, 12, 14, 10))
        self.assertIn("re-upload your latest resume", text)

    def test_disabled(self):
        c = make_config()
        c["reminders"]["naukri_refresh"]["enabled"] = False
        self.assertIsNone(pipeline_health.naukri_reminder({}, c, self.at(2026, 12, 14, 10)))


class DashboardTests(unittest.TestCase):
    def state(self):
        return {
            "gh:a:1": {"title": "Senior DevOps Engineer", "company": "HighRadius", "location": "Hyderabad",
                       "location_status": "PREFERRED_CITY", "priority": "HIGH", "match_score": 82.6,
                       "posted_at": iso(60 * 24 * 3), "apply_url": "https://jobs.example.com/1", "status": "NEW"},
            "gh:a:2": {"title": "SRE | Platform", "company": "Okta", "location": "Bengaluru",
                       "location_status": "INDIA_CITY", "priority": "GOOD_MATCH", "match_score": 70,
                       "posted_at": iso(60 * 24), "apply_url": "https://jobs.example.com/2"},
            "gh:a:3": {"title": "Old Role", "company": "X", "priority": "HIGH", "match_score": 90,
                       "posted_at": iso(60 * 24 * 20), "apply_url": "https://jobs.example.com/3"},
            "gh:a:4": {"title": "Low", "company": "Y", "priority": "LOW_MATCH", "posted_at": iso(60)},
            "gh:a:5": {"title": "Saved one", "company": "Zeta", "priority": "GOOD_MATCH", "match_score": 72,
                       "posted_at": iso(600), "apply_url": "javascript:alert(1)"},
        }

    def test_sections_and_filters(self):
        from jobbot.tracking import dashboard
        apps = {"gh:a:5": {"status": "SAVED", "saved": True, "history": [{"at": iso(5), "status": "SAVED"}]}}
        text = dashboard.build_dashboard(self.state(), apps, {"source_health": {"lever": {"status": "OK"}}})
        mine = text.split("## My applications")[1].split("## Open matches")[0]
        top = text.split("## Open matches")[1].split("## Job sources")[0]
        self.assertIn("SAVED | Zeta", mine)
        self.assertIn("| 1 | 0 | 0 | 0 | 0 | 0 |", text, "summary counts")
        self.assertNotIn("javascript", text, "unsafe links never shown")
        self.assertLess(top.index("HighRadius"), top.index("Okta"), "HIGH + Hyderabad first")
        self.assertIn("SRE / Platform", top, "pipes escaped")
        self.assertNotIn("Old Role", top, "older than 15 days excluded")
        self.assertNotIn("| Low", top, "LOW_MATCH never listed")
        self.assertNotIn("Zeta", top, "saved jobs not repeated in open matches")
        self.assertIn("| lever | OK |", text)

    def test_rewritten_only_when_content_changes(self):
        from jobbot.tracking import dashboard
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "DASHBOARD.md"
            c = make_config()
            self.assertTrue(dashboard.write_dashboard(self.state(), {}, {}, c, path))
            first = path.read_text(encoding="utf-8")
            self.assertIn("_Last change:", first)
            self.assertFalse(dashboard.write_dashboard(self.state(), {}, {}, c, path, now=NOW + timedelta(hours=3)))
            self.assertEqual(path.read_text(encoding="utf-8"), first, "no new commit in quiet hours")
            self.assertTrue(dashboard.write_dashboard(self.state(), {"gh:a:1": {"status": "APPLIED"}}, {}, c, path))


class StaleLimitTests(unittest.TestCase):
    def rec(self, days, limit=None):
        r = {"ai_status": "AI_REVIEWED", "suppressed_reason": "STALE_POSTING", "posted_at": iso(days * 24 * 60)}
        if limit:
            r["stale_limit_days"] = limit
        return r

    def test_raised_limit_reconsiders_once(self):
        self.assertEqual(tracker.get_job_action(self.rec(10), 15), tracker.PROCESS_NEW, "legacy 7-day record, now 15")
        self.assertEqual(tracker.get_job_action(self.rec(20), 15), tracker.SKIP_REVIEWED, "still too old")
        self.assertEqual(tracker.get_job_action(self.rec(16, limit=15), 15), tracker.SKIP_REVIEWED,
                         "already judged under 15 days: no loop")
        self.assertEqual(tracker.get_job_action(self.rec(10), None), tracker.SKIP_REVIEWED)
        plain = {"ai_status": "AI_REVIEWED", "posted_at": iso(60)}
        self.assertEqual(tracker.get_job_action(plain, 15), tracker.SKIP_REVIEWED, "low-score reviews stay skipped")
        self.assertFalse(tracker.should_skip_record(self.rec(10), 15), "discovery re-queues it")

    def test_repository_limit_is_15_days(self):
        self.assertEqual(config_loader.load_config(REPO / "config" / "config.json")["freshness"]["max_age_days_to_notify"], 15)


class WalkInTests(unittest.TestCase):
    def test_detection(self):
        self.assertIsNotNone(walkin.detect({"title": "Walk-in Drive for DevOps Engineer", "description": "x"}))
        found = walkin.detect({"title": "DevOps Engineer", "description":
                               "Great team. Walkin interview on 13 Dec, 10 AM at Hitech City. Bring resume."})
        self.assertIn("13 Dec", found)
        self.assertNotIn("Great team", found, "only walk-in sentences quoted")
        for text in ("Hiring drive this Saturday", "Virtual drive for SRE", "walk in interviews"):
            self.assertIsNotNone(walkin.detect({"title": "SRE", "description": text}), text)
        self.assertIsNone(walkin.detect({"title": "DevOps Engineer", "description": "Drive automation with CI/CD"}))
        self.assertIsNone(walkin.detect({"title": "Platform Engineer", "description": "Walking distance to metro"}))

    def test_qualifies(self):
        c = make_config()
        self.assertTrue(walkin.qualifies({}, "PREFERRED_CITY", 45, c))
        self.assertFalse(walkin.qualifies({}, "INDIA_CITY", 90, c), "Hyderabad only by default")
        self.assertFalse(walkin.qualifies({}, "PREFERRED_CITY", 30, c), "below minimum score")


class WalkInAgentTests(AgentHarness):
    def test_hyderabad_walk_in_sent_individually_with_details(self):
        walk = job("nk:1", title="Walk-in Drive - DevOps Engineer", posted_min=None,
                   description=DEVOPS_DESCRIPTION + " Walk-in on 14 Dec 2026 at Madhapur, Hyderabad.")
        normal = job("gh:r:1", title="Cloud Engineer", posted_min=30)
        with self.force_score(55):
            counts, send, state, _ = self.run_agent([normal, walk])
        texts = [c.args[0] for c in send.call_args_list]
        self.assertIn("WALK-IN DRIVE", texts[0], "walk-in comes first, alone")
        self.assertIn("14 Dec 2026", texts[0])
        self.assertIn("REVIEW DIGEST", texts[1], "REVIEW jobs still batched")
        self.assertEqual(state["nk:1"]["notification_kind"], "WALK_IN")
        self.assertEqual(counts["walk_in_sent"], 1)

    def test_other_city_walk_in_follows_normal_rules(self):
        walk = job("nk:2", title="Walk-in for SRE", location="Pune, India", posted_min=30)
        with self.force_score(45):
            counts, send, state, _ = self.run_agent([walk])
        send.assert_not_called()
        self.assertTrue(state["nk:2"]["walk_in"])
        self.assertFalse(state["nk:2"]["walk_in_alert"])

    def test_walkins_command_and_dashboard(self):
        from jobbot.tracking import dashboard
        state = {"nk:1": {"title": "Walk-in DevOps", "company": "Acme", "walk_in": True,
                          "walk_in_details": "Walk-in on 14 Dec at Madhapur", "location_status": "PREFERRED_CITY",
                          "callback_key": job_key("nk:1"), "apply_url": "https://www.naukri.com/job-listings-x-1"}}
        ctx = telegram_bot.BotContext(make_config(), state, {}, FakeTelegram(), "555", "1001")
        telegram_bot.handle_command(ctx, {"from": {"id": 555}, "chat": {"id": 1001}, "text": "/walkins"})
        self.assertIn("Walk-in DevOps", ctx.client.sent[-1]["text"])
        self.assertIn("Walk-in on 14 Dec at Madhapur", dashboard.build_dashboard(state, {}, {}))


class ProgressReportTests(unittest.TestCase):
    IST = timezone(timedelta(hours=5, minutes=30))

    def test_due_every_14_days_on_sunday_evening(self):
        from jobbot.tracking import progress_report
        c = make_config()
        sunday = datetime(2026, 12, 13, 19, 30, tzinfo=self.IST)
        self.assertTrue(progress_report.report_due({}, c, sunday))
        self.assertFalse(progress_report.report_due({}, c, sunday.replace(hour=18)), "before 7 PM")
        self.assertFalse(progress_report.report_due({}, c, sunday + timedelta(days=1)), "Monday")
        bot = {"last_progress_report_date": "2026-12-13"}
        self.assertFalse(progress_report.report_due(bot, c, sunday + timedelta(days=7)), "only 7 days later")
        self.assertTrue(progress_report.report_due(bot, c, sunday + timedelta(days=14)))

    def test_report_content_from_real_records_only(self):
        from jobbot.tracking import progress_report
        now = NOW
        state = {
            "a": {"title": "SRE", "company": "Okta", "priority": "HIGH", "match_score": 84, "location": "Bengaluru",
                  "discovered_at": iso(60 * 24 * 2), "notified_at": iso(60 * 24 * 2), "notification_kind": "STANDARD",
                  "posted_at": iso(60 * 24 * 3), "missing_skills": ["Go", "Prometheus"], "status": "NEW"},
            "b": {"title": "DevOps", "company": "Zeta", "priority": "GOOD_MATCH", "match_score": 70,
                  "discovered_at": iso(60 * 24 * 5), "posted_at": iso(60 * 24 * 6), "missing_skills": ["Go"],
                  "walk_in": True, "location_status": "PREFERRED_CITY"},
            "old": {"title": "Old", "company": "X", "priority": "HIGH", "discovered_at": iso(60 * 24 * 40)},
        }
        apps = {"b": {"status": "APPLIED", "history": [{"at": iso(60), "status": "APPLIED"}]}}
        text = progress_report.build_report(state, apps, make_config(), now)
        self.assertIn("New matching jobs scored: 2", text, "40-day-old job outside the window")
        self.assertIn("✅ Applied 1", text)
        self.assertIn("Walk-in drives found: 1 (Hyderabad 1)", text)
        self.assertIn("Go (2)", text, "most requested missing skill first")
        self.assertIn("SRE @ Okta", text.split("Still waiting")[1])
        self.assertNotIn("DevOps @ Zeta", text.split("Still waiting")[1], "applied jobs are not 'waiting'")
        self.assertIn("Interview rate: 0/1", text)

    def test_sent_once_through_health_run(self):
        c = make_config()
        c["reminders"]["naukri_refresh"]["enabled"] = False
        c["notifications"]["daily_summary"]["enabled"] = False
        bot, client = {}, FakeTelegram()
        sunday = datetime(2026, 12, 13, 19, 30, tzinfo=self.IST)
        pipeline_health.run(c, {}, bot, client, dry_run=False, now=sunday)
        pipeline_health.run(c, {}, bot, client, dry_run=False, now=sunday + timedelta(hours=1))
        self.assertEqual(sum("Fortnightly job report" in m["text"] for m in client.sent), 1)


class SetupReminderTests(unittest.TestCase):
    def test_pending_setup_until_email_configured(self):
        at = datetime(2026, 12, 11, 9, 5, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        bot = {"source_health": {"email_alerts": {"status": "NOT_CONFIGURED"}}}
        text, _ = pipeline_health.naukri_reminder(bot, make_config(), at)
        self.assertIn("From your own job bot", text)
        self.assertIn("Optional: get Naukri and LinkedIn jobs too", text)
        self.assertIn("walk-in", text)
        self.assertIn("Hyderabad", text, "uses your city from my_settings.yml")
        text, _ = pipeline_health.naukri_reminder(bot, make_config(), at + timedelta(days=1))
        self.assertNotIn("Optional: get Naukri", text, "the email tip is weekly, not daily")
        text, _ = pipeline_health.naukri_reminder(bot, make_config(), at + timedelta(days=7))
        self.assertIn("Optional: get Naukri", text)
        text, _ = pipeline_health.naukri_reminder({"source_health": {"email_alerts": {"status": "OK"}}},
                                                  make_config(), at)
        self.assertNotIn("Optional: get Naukri", text)


# ==================================================================== config
class ConfigHardeningTests(unittest.TestCase):
    def check_bad(self, mutate):
        c = make_config()
        mutate(c)
        with self.assertRaises(config_loader.ConfigError):
            config_loader.validate(c)

    def test_rejections(self):
        self.check_bad(lambda c: c["sources"]["greenhouse"]["boards"].append("okta"))
        self.check_bad(lambda c: c["urgent"].update(minimum_score=70))
        self.check_bad(lambda c: c["notifications"].update(review_delivery="spam"))

    def test_repository_boards_unique(self):
        c = config_loader.load_config(REPO / "config" / "config.json")
        for source, (_, key) in source_discovery.ATS_ADAPTERS.items():
            boards = c["sources"][source][key]
            self.assertEqual(len(boards), len(set(boards)), source)


# ============================================================ state concurrency
class LockTests(unittest.TestCase):
    def test_waiting_lock_serialises_threads(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "applications.json"
            order = []

            def worker(name):
                with state_store.process_lock(path, wait_seconds=5):
                    order.append(f"{name}-in")
                    time.sleep(0.05)
                    order.append(f"{name}-out")
            threads = [threading.Thread(target=worker, args=(n,)) for n in "abc"]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            for i in range(0, 6, 2):
                self.assertEqual(order[i][0], order[i + 1][0], "no interleaving inside the lock")

    def test_non_waiting_lock_fails_fast(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            with state_store.process_lock(path):
                start = time.monotonic()
                with self.assertRaises(RuntimeError):
                    with state_store.process_lock(path):
                        pass
                self.assertLess(time.monotonic() - start, 1)

    def test_dry_run_guards_new_files(self):
        with self.assertRaises(RuntimeError):
            state_store.assert_dry_run_isolated(True, Path("data/applications.json"))
        with self.assertRaises(RuntimeError):
            state_store.assert_dry_run_isolated(True, Path("data/health.json"))


# ================================================================= workflows
class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import yaml   # installed in CI (see check-code-tests.yml); required, never skipped
        cls.workflows = {p.name: yaml.safe_load(p.read_text(encoding="utf-8"))
                         for p in (REPO / ".github" / "workflows").glob("*.yml")}

    def test_all_workflows_parse_and_have_limits(self):
        self.assertIn("job-alerts.yml", self.workflows)
        for name, wf in self.workflows.items():
            self.assertIn("jobs", wf, name)
            self.assertIn("permissions", wf, f"{name}: explicit least-privilege permissions")
            for job_name, job_def in wf["jobs"].items():
                self.assertIn("timeout-minutes", job_def, f"{name}:{job_name}")

    def test_no_browser_automation_against_job_portals(self):
        for path in (REPO / ".github" / "workflows").glob("*.yml"):
            text = path.read_text(encoding="utf-8").lower()
            self.assertNotIn("playwright", text, path.name)
            self.assertNotIn("selenium", text, path.name)

    def test_production_workflow_controls(self):
        wf = self.workflows["job-alerts.yml"]
        triggers = wf.get("on") or wf.get(True)
        self.assertEqual(triggers["schedule"][0]["cron"], "30 1-18 * * *")   # hourly 07:00-00:00 IST
        self.assertIn("workflow_dispatch", triggers)
        self.assertFalse(wf["concurrency"]["cancel-in-progress"])
        self.assertEqual(wf["permissions"], {"contents": "write"})
        alert = wf["jobs"]["failure-alert"]["permissions"]
        self.assertEqual(alert, {"contents": "read", "actions": "read"})
        steps = "\n".join(str(s) for s in wf["jobs"]["find-jobs"]["steps"])
        for secret in ("TELEGRAM_AUTHORIZED_USER_ID", "IMAP_PASSWORD"):
            self.assertIn(secret, steps)
        self.assertNotIn("echo $TELEGRAM", steps)

    def test_secrets_never_committed(self):
        ignored = (REPO / ".gitignore").read_text(encoding="utf-8")
        for pattern in (".env", "bot_state.json", "*.lock"):
            self.assertIn(pattern, ignored)
        files = [p for folder in ("jobbot", "config", "data") for p in (REPO / folder).rglob("*.*")
                 if p.suffix in (".py", ".json")]
        self.assertGreater(len(files), 30)
        for path in files + [p for p in (REPO / "README.md", REPO / "SETUP_GUIDE.md", REPO / "DASHBOARD.md") if p.exists()]:
            text = path.read_text(encoding="utf-8", errors="ignore")
            self.assertNotRegex(text, r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b", f"Telegram token in {path.name}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
