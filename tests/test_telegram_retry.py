import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from jobbot import job_agent


class TestTelegramRetry(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)

        self.queue_file = self.directory / "eligible_jobs.json"
        self.state_file = self.directory / "state_v2.json"

        self.job = {
            "id": "test:telegram-retry",
            "company": "Test Company",
            "title": "AWS DevOps Engineer",
            "location": "Hyderabad",
            "source": "TEST",
            "url": "https://example.com/test-job",
            "description": (
                "Experience with AWS, Terraform, "
                "Jenkins, Docker and Kubernetes."
            ),
            "experience_match": True
        }

        self.saved_message = (
            "TEST NOTIFICATION - AWS DevOps Engineer"
        )

        self.queue_file.write_text(
            json.dumps([self.job]),
            encoding="utf-8"
        )

        self.original_state = {
            self.job["id"]: {
                "status": "PENDING_REVIEW",
                "ai_status": "NOTIFICATION_PENDING",
                "notified": False,
                "notification_message": self.saved_message,
                "responsibility_score": 70.33
            }
        }

        self.write_state(self.original_state)

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_state(self, state):
        self.state_file.write_text(
            json.dumps(state, indent=2),
            encoding="utf-8"
        )

    def read_state(self):
        return json.loads(
            self.state_file.read_text(
                encoding="utf-8"
            )
        )

    def run_agent(self, delivery_result):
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
                return_value=delivery_result
            ) as mock_send,
            patch.object(
                job_agent,
                "JobMatcher"
            ) as mock_matcher
        ):
            job_agent.main()

        return mock_send, mock_matcher

    def test_successful_retry(self):
        mock_send, mock_matcher = self.run_agent(True)

        record = self.read_state()[self.job["id"]]

        self.assertTrue(record["notified"])
        self.assertEqual(
            record["ai_status"],
            "NOTIFIED"
        )

        self.assertIn("notified_at", record)
        self.assertNotIn(
            "notification_message",
            record
        )

        mock_send.assert_called_once_with(
            self.saved_message
        )

        mock_matcher.assert_not_called()

        print("Successful retry: PASSED")
        print("AI reload avoided: PASSED")

    def test_failed_retry(self):
        mock_send, mock_matcher = self.run_agent(False)

        record = self.read_state()[self.job["id"]]

        self.assertFalse(record["notified"])

        self.assertEqual(
            record["ai_status"],
            "NOTIFICATION_PENDING"
        )

        self.assertEqual(
            record["notification_message"],
            self.saved_message
        )

        self.assertIn(
            "last_notification_attempt",
            record
        )

        mock_send.assert_called_once_with(
            self.saved_message
        )

        mock_matcher.assert_not_called()

        print("Failed retry preserved: PASSED")

    def test_already_notified_is_skipped(self):
        state = self.original_state.copy()

        state[self.job["id"]] = {
            "status": "PENDING_REVIEW",
            "ai_status": "NOTIFIED",
            "notified": True
        }

        self.write_state(state)

        mock_send, mock_matcher = self.run_agent(True)

        mock_send.assert_not_called()
        mock_matcher.assert_not_called()

        print("Duplicate notification prevented: PASSED")

    def test_applied_job_is_skipped(self):
        state = self.original_state.copy()

        state[self.job["id"]] = {
            "status": "APPLIED",
            "ai_status": "APPLIED",
            "notified": False
        }

        self.write_state(state)

        mock_send, mock_matcher = self.run_agent(True)

        mock_send.assert_not_called()
        mock_matcher.assert_not_called()

        record = self.read_state()[self.job["id"]]

        self.assertEqual(
            record["status"],
            "APPLIED"
        )

        print("Application history preserved: PASSED")

    def test_retry_failure_then_success(self):
        first_send, first_matcher = self.run_agent(False)

        first_record = self.read_state()[self.job["id"]]

        self.assertEqual(
            first_record["ai_status"],
            "NOTIFICATION_PENDING"
        )

        second_send, second_matcher = self.run_agent(True)

        final_record = self.read_state()[self.job["id"]]

        self.assertEqual(
            final_record["ai_status"],
            "NOTIFIED"
        )

        self.assertTrue(final_record["notified"])

        first_send.assert_called_once()
        second_send.assert_called_once()

        first_matcher.assert_not_called()
        second_matcher.assert_not_called()

        print("Failure followed by recovery: PASSED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
