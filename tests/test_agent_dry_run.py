import json
import os
import subprocess
import sys
import tempfile

from pathlib import Path


def main():
    sample_job = {
        "id": "test:devops-dry-run",
        "company": "Test Company",
        "title": "AWS DevOps Engineer",
        "location": "Hyderabad",
        "source": "TEST",
        "url": "https://example.com/test-job",
        "posted": None,
        "experience_match": True,
        "description": """
        AWS infrastructure management.
        Terraform infrastructure as code.
        Jenkins and GitHub Actions CI/CD pipelines.
        Docker and Kubernetes deployments.
        Linux administration and troubleshooting.
        Monitoring using Prometheus and Grafana.
        """
    }

    with tempfile.TemporaryDirectory() as directory:
        directory = Path(directory)

        queue = directory / "eligible_jobs.json"
        state = directory / "state_v2.json"

        queue.write_text(
            json.dumps([sample_job], indent=2),
            encoding="utf-8"
        )

        state.write_text(
            json.dumps({}, indent=2),
            encoding="utf-8"
        )

        env = os.environ.copy()

        env.update({
            "DRY_RUN": "true",
            "JOB_QUEUE_FILE": str(queue),
            "JOB_STATE_FILE": str(state)
        })

        result = subprocess.run(
            [sys.executable, "-m", "jobbot.job_agent"],
            env=env,
            capture_output=True,
            text=True,
            timeout=180
        )

        print(result.stdout)
        print(result.stderr)

        assert result.returncode == 0, (
            "Agent dry-run execution failed"
        )

        updated_state = json.loads(
            state.read_text(encoding="utf-8")
        )

        assert sample_job["id"] in updated_state

        record = updated_state[sample_job["id"]]

        assert isinstance(
            record["responsibility_score"],
            (int, float)
        )

        assert record["notified"] is False

        print("Queue processing: PASSED")
        print("AI matching: PASSED")
        print("Temporary state update: PASSED")
        print("Telegram notification: SKIPPED")
        print("Application submission: DISABLED")
        print("FULL AGENT DRY RUN: PASSED")


if __name__ == "__main__":
    main()
