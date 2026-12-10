import unittest

from unittest.mock import patch

from jobbot import job_agent
from jobbot.tracking.application_tracker import should_skip_record


class TestJobLifecycle(unittest.TestCase):

    # ========================================================
    # EXISTING NOTIFICATION HISTORY
    # ========================================================

    def test_notified_job_is_excluded(self):
        record = {
            "notified": True,
            "ai_status": "NOTIFIED"
        }

        self.assertTrue(
            should_skip_record(record)
        )

    def test_applied_job_is_excluded(self):
        record = {
            "status": "APPLIED",
            "notified": False
        }

        self.assertTrue(
            should_skip_record(record)
        )

    def test_reviewed_job_is_excluded(self):
        record = {
            "ai_status": "AI_REVIEWED",
            "notified": False
        }

        self.assertTrue(
            should_skip_record(record)
        )

    def test_pending_notification_is_eligible(self):
        record = {
            "ai_status": "NOTIFICATION_PENDING",
            "notified": False
        }

        self.assertFalse(
            should_skip_record(record)
        )

    def test_new_job_is_eligible(self):
        self.assertFalse(
            should_skip_record({})
        )

    # ========================================================
    # HISTORICAL STATE COMPATIBILITY
    # ========================================================

    def test_legacy_reviewed_job_is_excluded(self):
        record = {
            "notified": False,
            "ai_review_status": "REVIEWED_V2",
            "responsibility_score": 0,
            "status": "PENDING_REVIEW"
        }

        self.assertTrue(
            should_skip_record(record)
        )

    def test_legacy_notified_job_is_excluded(self):
        record = {
            "notified": True,
            "ai_review_status": "REVIEWED_V2",
            "status": "PENDING_REVIEW"
        }

        self.assertTrue(
            should_skip_record(record)
        )

    def test_pending_overrides_legacy_review(self):
        record = {
            "notified": False,
            "ai_status": "NOTIFICATION_PENDING",
            "ai_review_status": "REVIEWED_V2"
        }

        self.assertFalse(
            should_skip_record(record)
        )

    def test_applied_overrides_pending(self):
        record = {
            "status": "APPLIED",
            "ai_status": "NOTIFICATION_PENDING",
            "notified": False
        }

        self.assertTrue(
            should_skip_record(record)
        )

    def test_notified_overrides_pending(self):
        record = {
            "notified": True,
            "ai_status": "NOTIFICATION_PENDING"
        }

        self.assertTrue(
            should_skip_record(record)
        )

    def test_legacy_review_preserves_state(self):
        record = {
            "notified": False,
            "ai_review_status": "REVIEWED_V2",
            "responsibility_score": 55.65,
            "matched_requirements": [
                "CI/CD pipelines",
                "Docker and Kubernetes"
            ]
        }

        original = record.copy()

        self.assertTrue(
            should_skip_record(record)
        )

        self.assertEqual(
            record,
            original
        )

    def test_invalid_state_record_rejected(self):
        with self.assertRaises(ValueError):
            should_skip_record("invalid-state")

    # ========================================================
    # PRIORITY CLASSIFICATION
    # ========================================================

    def test_high_priority(self):
        self.assertEqual(job_agent.get_priority(score=85, experience_match=True, requirements_count=6), "HIGH")

    def test_good_match_priority(self):
        self.assertEqual(job_agent.get_priority(score=70, experience_match=True, requirements_count=6), "GOOD_MATCH")

    def test_low_match(self):
        self.assertEqual(job_agent.get_priority(score=30, experience_match=True, requirements_count=6), "LOW_MATCH")

    def test_missing_requirements_never_qualify_low_score(self):
        # Previously returned REVIEW_INSUFFICIENT_DATA and triggered an alert.
        self.assertEqual(job_agent.get_priority(score=0, experience_match=True, requirements_count=0), "LOW_MATCH")

    def test_missing_requirements_cap_high_score(self):
        self.assertEqual(job_agent.get_priority(score=90, experience_match=True, requirements_count=0), "REVIEW")

    def test_unknown_experience(self):
        # Previously REVIEW_EXPERIENCE overrode the score. Now the score decides and
        # unknown experience can only lower HIGH to GOOD_MATCH.
        self.assertEqual(job_agent.get_priority(score=70, experience_match=None, requirements_count=6), "GOOD_MATCH")
        self.assertEqual(job_agent.get_priority(score=30, experience_match=None, requirements_count=6), "LOW_MATCH")

    # ========================================================
    # DRY-RUN SAFETY
    # ========================================================

    def test_dry_run_never_sends_telegram(self):
        with patch.object(
            job_agent,
            "DRY_RUN",
            True
        ):
            result = job_agent.send_telegram(
                "Test notification"
            )

        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
