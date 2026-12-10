import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jobbot.tracking import application_tracker as tracker
from jobbot.core import config_loader
from jobbot import rescore_jobs
from jobbot.core import state_store
from jobbot.matching.freshness import (HIGH, IMMEDIATE, LOW, NORMAL, UNKNOWN, VERY_HIGH, freshness_category, parse_timestamp,
                       too_old_to_notify)
from jobbot.matching.semantic_matcher import JobMatcher
from tests.testing_support import DEVOPS_DESCRIPTION, FakeEncoder, make_config, profile

CONFIG = make_config()


class AtomicStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_atomic_write_round_trip(self):
        path = self.dir / "state.json"
        state_store.save_state({"a": {"title": "x"}}, path)
        self.assertEqual(state_store.load_state(path), {"a": {"title": "x"}})
        self.assertFalse((self.dir / "state.json.tmp").exists())

    def test_failed_write_keeps_previous_file(self):
        path = self.dir / "state.json"
        state_store.save_state({"a": {"v": 1}}, path)
        with patch("json.dump", side_effect=RuntimeError("disk full")):
            with self.assertRaises(RuntimeError):
                state_store.save_state({"a": {"v": 2}}, path)
        self.assertEqual(state_store.load_state(path), {"a": {"v": 1}})

    def test_invalid_records_rejected(self):
        with self.assertRaises(ValueError):
            state_store.validate_state({"a": "string"})
        with self.assertRaises(ValueError):
            state_store.validate_state([])

    def test_dry_run_isolation(self):
        with self.assertRaises(RuntimeError):
            state_store.assert_dry_run_isolated(True, Path("data/state_v2.json"), self.dir / "q.json")
        with self.assertRaises(RuntimeError):
            state_store.assert_dry_run_isolated(True, self.dir / "x.json", self.dir / "x.json")
        state_store.assert_dry_run_isolated(True, self.dir / "s.json", self.dir / "q.json")
        state_store.assert_dry_run_isolated(False, Path("data/state_v2.json"))

    def test_process_lock_blocks_concurrent_runs(self):
        path = self.dir / "state.json"
        with state_store.process_lock(path):
            with self.assertRaises(RuntimeError):
                with state_store.process_lock(path):
                    pass
        with state_store.process_lock(path):
            pass

    def test_production_state_is_valid_and_untouched_by_tests(self):
        prod = Path(__file__).resolve().parent.parent / "data" / "state_v2.json"
        state = state_store.load_state(prod)
        self.assertIsInstance(state, dict)          # empty in a fresh copy of the template
        for record in state.values():
            tracker.get_job_action(record)


class TrackerTests(unittest.TestCase):
    def test_all_statuses_supported(self):
        self.assertEqual(set(tracker.STATUSES), {"NEW", "INTERESTED", "SAVED", "APPLY_CLICKED", "APPLIED",
                                                 "INTERVIEW", "REJECTED", "OFFER", "NOT_SUITABLE", "REMOVED"})

    def test_legacy_status_reads_as_new(self):
        for legacy in ("PENDING_REVIEW", "PENDING_APPROVAL", "SKIPPED", None):
            self.assertEqual(tracker.effective_status({"status": legacy}), "NEW")

    def test_apply_click_does_not_mark_applied(self):
        rec = {"status": "NEW"}
        tracker.set_status(rec, tracker.APPLY_CLICKED)
        self.assertEqual(rec["status"], tracker.APPLY_CLICKED)
        self.assertNotIn("applied_at", rec)

    def test_lifecycle_and_history(self):
        rec = {"status": "PENDING_REVIEW"}
        for status in (tracker.SAVED, tracker.APPLIED, tracker.INTERVIEW, tracker.OFFER):
            changed, _ = tracker.set_status(rec, status)
            self.assertTrue(changed, status)
        self.assertEqual(rec["status"], "OFFER")
        self.assertEqual([h["status"] for h in rec["history"]], ["SAVED", "APPLIED", "INTERVIEW", "OFFER"])
        changed, note = tracker.set_status(rec, tracker.NOT_SUITABLE)
        self.assertFalse(changed)

    def test_user_decided_jobs_never_renotified(self):
        for status in ("SAVED", "APPLY_CLICKED", "APPLIED", "NOT_SUITABLE", "INTERVIEW"):
            self.assertTrue(tracker.should_skip_record({"status": status, "ai_status": "NOTIFICATION_PENDING"}))


class FreshnessTests(unittest.TestCase):
    REF = parse_timestamp("2026-12-10T12:00:00Z")

    def cat(self, posted):
        return freshness_category(posted, CONFIG, reference=self.REF)

    def test_boundaries(self):
        self.assertEqual(self.cat("2026-12-10T11:30:00Z"), IMMEDIATE)
        self.assertEqual(self.cat("2026-12-10T11:00:00Z"), IMMEDIATE)
        self.assertEqual(self.cat("2026-12-10T10:59:00Z"), VERY_HIGH)
        self.assertEqual(self.cat("2026-12-10T06:00:00Z"), VERY_HIGH)
        self.assertEqual(self.cat("2026-12-09T13:00:00Z"), HIGH)
        self.assertEqual(self.cat("2026-12-08T12:00:00Z"), NORMAL)
        self.assertEqual(self.cat("2026-12-01T00:00:00Z"), LOW)

    def test_unknown_never_fabricated(self):
        for value in (None, "", "yesterday", "not a date"):
            self.assertEqual(self.cat(value), UNKNOWN)
        self.assertFalse(too_old_to_notify(None, CONFIG))

    def test_epoch_millis(self):
        self.assertEqual(self.cat(int(self.REF.timestamp() * 1000) - 600_000), IMMEDIATE)

    def test_too_old(self):
        self.assertTrue(too_old_to_notify("2026-11-01T00:00:00Z", CONFIG, reference=self.REF))
        self.assertFalse(too_old_to_notify("2026-12-08T00:00:00Z", CONFIG, reference=self.REF))


class ConfigTests(unittest.TestCase):
    def test_repository_config_valid(self):
        config = config_loader.load_config(Path(__file__).resolve().parent.parent / "config" / "config.json")
        self.assertEqual(config["candidate"]["experience_years"], 5)
        self.assertEqual(sum(config["scoring"]["weights"].values()), 100)

    def test_invalid_configs_rejected(self):
        bad = [
            ("scoring__weights", {"technical_skills": 50, "role_relevance": 25, "experience": 15,
                                  "responsibilities": 15, "location": 10}),
            ("scoring__thresholds", {"high": 60, "good_match": 65, "review": 50}),
            ("roles__target_patterns", ["(unclosed"]),
            ("notifications__notify_priorities", ["LOW_MATCH"]),
        ]
        for key, value in bad:
            config = make_config(**{key: value})
            with self.assertRaises(config_loader.ConfigError, msg=key):
                config_loader.validate(config)
        config = make_config()
        config["sources"]["greenhouse"]["boards"] = ["../etc/passwd"]
        with self.assertRaises(config_loader.ConfigError):
            config_loader.validate(config)


class RescoreTests(unittest.TestCase):
    def test_rescore_preserves_lifecycle_and_never_sends(self):
        state = {
            "gh:a:1": {"title": "DevOps Engineer", "company": "A", "location": "Hyderabad",
                       "description": DEVOPS_DESCRIPTION, "url": "https://x/1", "notified": True,
                       "ai_status": "NOTIFIED", "status": "APPLIED", "applied_at": "2026-12-01T00:00:00+00:00",
                       "notified_at": "2026-11-30T00:00:00+00:00", "priority": "REVIEW"},
            "gh:a:2": {"title": "SRE", "company": "A", "notified": False, "ai_status": "AI_REVIEWED"},
        }
        original = copy.deepcopy(state)
        matcher = JobMatcher(profile=profile(), config=CONFIG, encoder=FakeEncoder())
        with patch("jobbot.telegram.telegram_notifier.TelegramClient.send_message") as send:
            count, upgraded = rescore_jobs.rescore(state, matcher, include_all=False, config=CONFIG)
        send.assert_not_called()
        self.assertEqual(count, 1)
        rec = state["gh:a:1"]
        for key in rescore_jobs.PROTECTED:
            self.assertEqual(rec.get(key), original["gh:a:1"].get(key), key)
        self.assertIn("match_score", rec)
        self.assertEqual(rec["ai_review_status"], "REVIEWED_V3")
        self.assertEqual(state["gh:a:2"], original["gh:a:2"], "title-only record skipped without --all")
        self.assertEqual(tracker.get_job_action(rec), tracker.SKIP_APPLIED)


if __name__ == "__main__":
    unittest.main(verbosity=2)
