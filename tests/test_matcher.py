import unittest

from jobbot import job_agent
from jobbot.matching.semantic_matcher import JobMatcher, candidate_skills, detect_skills, role_keyword_score, split_required_optional
from tests.testing_support import DEVOPS_DESCRIPTION, JAVA_DESCRIPTION, FakeEncoder, make_config, profile

CONFIG = make_config()


def matcher():
    return JobMatcher(profile=profile(), config=CONFIG, encoder=FakeEncoder())


def job(title="DevOps Engineer", description=DEVOPS_DESCRIPTION, location="Hyderabad, India"):
    return {"id": "t:1", "title": title, "company": "Acme", "location": location,
            "description": description, "url": "https://example.com/j", "source": "Test"}


class WeightedScoringTests(unittest.TestCase):
    def test_dimensions_sum_to_score(self):
        result = matcher().match(job())
        dims = result["dimensions"]
        self.assertEqual({k: v["weight"] for k, v in dims.items()},
                         {"technical_skills": 35, "role_relevance": 25, "experience": 15,
                          "responsibilities": 15, "location": 10})
        self.assertAlmostEqual(sum(v["points"] for v in dims.values()), result["score"], delta=0.1)
        self.assertTrue(0 <= result["score"] <= 100)

    def test_strong_devops_job_scores_high(self):
        result = matcher().match(job())
        self.assertGreaterEqual(result["score"], 65)
        self.assertEqual(result["data_quality"], "FULL")
        self.assertIn("Kubernetes", result["matched_skills"])
        self.assertIn("Terraform", result["matched_skills"])
        self.assertEqual(result["experience"]["status"], "COMPATIBLE")
        self.assertEqual(result["location"]["status"], "PREFERRED_CITY")

    def test_optional_skills_are_separated(self):
        result = matcher().match(job())
        self.assertNotIn("Python", result["missing_skills"])
        self.assertIn("Python", result["optional_missing_skills"])

    def test_irrelevant_software_job_rejected(self):
        result = matcher().match(job(title="Java Developer", description=JAVA_DESCRIPTION))
        self.assertLess(result["score"], 50)
        self.assertEqual(job_agent.get_priority(result["score"], True, result["requirements_count"],
                                                "PREFERRED_CITY", result["data_quality"], CONFIG), "LOW_MATCH")

    def test_missing_description_never_scores_high(self):
        result = matcher().match(job(description=""))
        self.assertEqual(result["data_quality"], "LIMITED")
        self.assertEqual(result["requirements_count"], 0)
        self.assertLess(result["score"], 65)
        priority = job_agent.get_priority(result["score"], None, 0, "PREFERRED_CITY", "LIMITED", CONFIG)
        self.assertIn(priority, ("REVIEW", "LOW_MATCH"))

    def test_hyderabad_preferred_over_other_city(self):
        hyd = matcher().match(job(location="Hyderabad"))["score"]
        pune = matcher().match(job(location="Pune"))["score"]
        self.assertGreater(hyd, pune)

    def test_unknown_experience_is_separate_from_semantics(self):
        text = DEVOPS_DESCRIPTION.replace("- 4-6 years of experience in DevOps or SRE roles.\n", "")
        result = matcher().match(job(description=text))
        self.assertEqual(result["experience"]["status"], "UNKNOWN")
        self.assertEqual(result["dimensions"]["experience"]["score"], 0.5)


class SkillAndRoleTests(unittest.TestCase):
    def test_profile_skills_detected(self):
        credit = candidate_skills(profile())
        for skill in ("AWS", "EKS", "Kubernetes", "Terraform", "Jenkins", "Argo CD", "Vault", "Kafka"):
            self.assertIn(skill, credit)
        self.assertNotIn("Java", credit, "Java truststores must not count as Java development")
        self.assertNotIn("Python", credit, "skills must not be invented")

    def test_required_vs_optional(self):
        required, optional = split_required_optional(DEVOPS_DESCRIPTION)
        self.assertIn("Terraform", required)
        self.assertIn("Kafka", optional)

    def test_detect_skills(self):
        self.assertEqual(detect_skills("k8s, argocd and GitHub Actions"), {"Kubernetes", "Argo CD", "GitHub Actions"})

    def test_role_relevance(self):
        self.assertEqual(role_keyword_score("Senior DevOps Engineer"), 1.0)
        self.assertGreater(role_keyword_score("Infrastructure Engineer"), 0.5)
        self.assertLess(role_keyword_score("Java Developer"), 0.3)


class PriorityBoundaryTests(unittest.TestCase):
    def p(self, score, **kw):
        args = {"experience_match": True, "requirements_count": 6, "location_status": "PREFERRED_CITY",
                "data_quality": "FULL", "config": CONFIG}
        args.update(kw)
        return job_agent.get_priority(score, **args)

    def test_threshold_boundaries(self):
        self.assertEqual(self.p(100), "HIGH")
        self.assertEqual(self.p(80), "HIGH")
        self.assertEqual(self.p(79.99), "GOOD_MATCH")
        self.assertEqual(self.p(65), "GOOD_MATCH")
        self.assertEqual(self.p(64.99), "REVIEW")
        self.assertEqual(self.p(50), "REVIEW")
        self.assertEqual(self.p(49.99), "LOW_MATCH")
        self.assertEqual(self.p(0), "LOW_MATCH")

    def test_unknown_experience_never_raises_low_score(self):
        self.assertEqual(self.p(30, experience_match=None), "LOW_MATCH")
        self.assertEqual(self.p(10, experience_match=None, requirements_count=0), "LOW_MATCH")

    def test_unknown_experience_caps_high(self):
        self.assertEqual(self.p(90, experience_match=None), "GOOD_MATCH")
        self.assertEqual(self.p(70, experience_match=None), "GOOD_MATCH")

    def test_insufficient_data_capped_at_review(self):
        self.assertEqual(self.p(95, requirements_count=0), "REVIEW")
        self.assertEqual(self.p(95, data_quality="LIMITED"), "REVIEW")

    def test_unknown_location_capped_at_review(self):
        self.assertEqual(self.p(90, location_status="UNKNOWN"), "REVIEW")

    def test_thresholds_are_configurable(self):
        config = make_config(scoring__thresholds={"high": 90, "good_match": 70, "review": 40})
        self.assertEqual(self.p(85, config=config), "GOOD_MATCH")
        self.assertEqual(self.p(45, config=config), "REVIEW")


if __name__ == "__main__":
    unittest.main(verbosity=2)
