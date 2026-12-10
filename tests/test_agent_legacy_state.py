import copy
import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from jobbot import job_agent


class TestAgentLegacyState(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)

        self.queue_file = (
            self.directory / "eligible_jobs.json"
        )

        self.state_file = (
            self.directory / "state_v2.json"
        )

        self.job = {
            "id": "test:legacy-job",
            "company": "Test Company",
            "title": "DevOps Engineer",
            "location": "Hyderabad",
            "description": (
                "AWS Terraform Docker Kubernetes CI/CD"
            ),
            "url": "https://example.com/test-job",
            "experience_match": True
        }

        self.queue_file.write_text(
            json.dumps([self.job]),
            encoding="utf-8"
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_state(self, record):
        state = {
            self.job["id"]: record
        }

        self.state_file.write_text(
            json.dumps(state),
            encoding="utf-8"
        )

    def read_state(self):
        return json.loads(
            self.state_file.read_text(
                encoding="utf-8"
            )
        )

    def run_agent(self):
        with (
            patch.object(
                job_agent,
                "QUEUE_FILE",
                self.queue_file
            ),
            patch.object(
                job_agent,
                "STATE_FILE",
                self.state_file
            ),
            patch.object(
                job_agent,
                "DRY_RUN",
                False
            ),
            patch.object(
                job_agent,
                "send_telegram"
            ) as mock_send,
            patch.object(
                job_agent,
                "JobMatcher"
            ) as mock_matcher
        ):
            job_agent.main()

        return mock_send, mock_matcher

    def test_legacy_reviewed_job_skipped(self):
        record = {
            "status": "PENDING_REVIEW",
            "notified": False,
            "ai_review_status": "REVIEWED_V2",
            "responsibility_score": 55.65
        }

        self.write_state(record)

        original = copy.deepcopy(
            self.read_state()
        )

        mock_send, mock_matcher = self.run_agent()

        self.assertEqual(
            self.read_state(),
            original
        )

        mock_send.assert_not_called()
        mock_matcher.assert_not_called()

    def test_legacy_notified_job_skipped(self):
        self.write_state({
            "status": "PENDING_REVIEW",
            "notified": True,
            "ai_review_status": "REVIEWED_V2"
        })

        mock_send, mock_matcher = self.run_agent()

        mock_send.assert_not_called()
        mock_matcher.assert_not_called()

    def test_pending_overrides_legacy_review(self):
        self.write_state({
            "status": "PENDING_REVIEW",
            "notified": False,
            "ai_status": "NOTIFICATION_PENDING",
            "ai_review_status": "REVIEWED_V2",
            "notification_message": "Saved test message"
        })

        with (
            patch.object(
                job_agent,
                "QUEUE_FILE",
                self.queue_file
            ),
            patch.object(
                job_agent,
                "STATE_FILE",
                self.state_file
            ),
            patch.object(
                job_agent,
                "DRY_RUN",
                False
            ),
            patch.object(
                job_agent,
                "send_telegram",
                return_value=True
            ) as mock_send,
            patch.object(
                job_agent,
                "JobMatcher"
            ) as mock_matcher
        ):
            job_agent.main()

        record = self.read_state()[self.job["id"]]

        self.assertTrue(record["notified"])

        self.assertEqual(
            record["ai_status"],
            "NOTIFIED"
        )

        mock_send.assert_called_once_with(
            "Saved test message"
        )

        mock_matcher.assert_not_called()

    def test_applied_overrides_pending(self):
        self.write_state({
            "status": "APPLIED",
            "notified": False,
            "ai_status": "NOTIFICATION_PENDING",
            "notification_message": "Saved test message"
        })

        mock_send, mock_matcher = self.run_agent()

        mock_send.assert_not_called()
        mock_matcher.assert_not_called()

    def test_notified_overrides_pending(self):
        self.write_state({
            "status": "PENDING_REVIEW",
            "notified": True,
            "ai_status": "NOTIFICATION_PENDING",
            "notification_message": "Saved test message"
        })

        mock_send, mock_matcher = self.run_agent()

        mock_send.assert_not_called()
        mock_matcher.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
