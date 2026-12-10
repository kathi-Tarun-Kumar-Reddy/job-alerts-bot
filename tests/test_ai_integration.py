import json
import math
import tempfile
from pathlib import Path

from jobbot.matching.semantic_matcher import JobMatcher


def main():
    sample_job = {
        "id": "test:capgemini-aws-devops",
        "company": "Capgemini",
        "title": "AWS DevOps Engineer",
        "location": "Hyderabad, Bengaluru, Pune",
        "source": "TEST",
        "url": "https://www.naukri.com/job-listings-231126003471",
        "posted": None,
        "experience_match": True,
        "description": """
        Required Skills:
        AWS, EC2, VPC, IAM, EKS, CloudWatch.
        Terraform infrastructure as code.
        Jenkins and GitHub Actions CI/CD pipelines.
        Docker and Kubernetes deployments.
        Linux administration and Bash scripting.
        Python programming.
        Monitoring using Prometheus, Grafana and Splunk.

        Responsibilities:
        Manage AWS infrastructure.
        Build and maintain CI/CD pipelines.
        Deploy containerized applications.
        Troubleshoot production infrastructure.
        """
    }

    with tempfile.TemporaryDirectory() as directory:
        queue = Path(directory) / "eligible_jobs.json"

        queue.write_text(
            json.dumps([sample_job], indent=2),
            encoding="utf-8"
        )

        jobs = json.loads(
            queue.read_text(encoding="utf-8")
        )

        assert len(jobs) == 1
        assert jobs[0]["id"] == sample_job["id"]

        print("Queue validation: PASSED")

        matcher = JobMatcher()
        result = matcher.match(jobs[0])

        score = result["score"]
        count = result["requirements_count"]

        assert isinstance(score, (int, float))
        assert math.isfinite(score)
        assert 0 <= score <= 100
        assert count > 0
        assert isinstance(result["matched"], list)
        assert isinstance(result["missing"], list)

        print("AI model loading: PASSED")
        print("Requirement extraction: PASSED")
        print(f"Requirements extracted: {count}")
        print(f"Responsibility similarity: {score:.2f}")
        print("Matched requirements:", result["matched"])
        print("Requirements to review:", result["missing"])

        print("AI INTEGRATION TEST: PASSED")


if __name__ == "__main__":
    main()
