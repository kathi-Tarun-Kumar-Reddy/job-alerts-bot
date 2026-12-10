import unittest

from jobbot.sources import source_discovery
from jobbot.core.http_utils import FetchError, validate_https_url
from jobbot.sources.naukri_adapter import metadata_from_slug, normalize_naukri_url
from jobbot.sources.linkedin_adapter import parse_linkedin_title
from jobbot.sources.source_discovery import discover_all
from tests.testing_support import make_config

GH_LIST = {"jobs": [
    {"id": 1, "title": "DevOps Engineer", "location": {"name": "Hyderabad, India"},
     "absolute_url": "https://boards.greenhouse.io/acme/jobs/1", "first_published": "2026-12-10T08:00:00Z",
     "company_name": "Acme"},
    {"id": 2, "title": "Account Executive", "location": {"name": "London"},
     "absolute_url": "https://boards.greenhouse.io/acme/jobs/2"},
]}
GH_DETAIL = {"content": "&lt;p&gt;5+ years. AWS and Kubernetes.&lt;/p&gt;", "offices": [{"name": "Hyderabad"}]}
LEVER = [{"id": "abc", "text": "SRE II", "categories": {"location": "Pune", "allLocations": ["Pune"]},
          "country": "IN", "createdAt": 1796805525000, "descriptionPlain": "Kubernetes",
          "lists": [{"text": "Requirements", "content": "<li>Terraform</li>"}],
          "hostedUrl": "https://jobs.lever.co/zeta/abc", "applyUrl": "https://jobs.lever.co/zeta/abc/apply"}]
SR = {"totalFound": 1, "content": [{"id": "77", "name": "Cloud Engineer", "releasedDate": "2026-12-09T05:00:00Z",
                                     "company": {"name": "Freshworks"},
                                     "location": {"city": "Chennai", "country": "in", "remote": False,
                                                  "fullLocation": "Chennai, , India"}}]}
ASHBY = {"jobs": [{"id": "x1", "title": "Platform Engineer", "location": "Bengaluru", "isListed": True,
                   "publishedAt": "2026-12-01T00:00:00Z", "descriptionPlain": "Helm",
                   "jobUrl": "https://jobs.ashbyhq.com/kong/x1", "applyUrl": "https://jobs.ashbyhq.com/kong/x1/application"},
                  {"id": "x2", "title": "Hidden", "isListed": False}]}


def fake_fetch_factory(fail=()):
    def factory(hosts):
        def fetch(url):
            for marker in fail:
                if marker in url:
                    raise FetchError("HTTP 503", status=503, retryable=True)
            if "boards-api.greenhouse.io" in url:
                return GH_DETAIL if url.rstrip("/").split("/")[-1].isdigit() else GH_LIST
            if "api.lever.co" in url:
                return LEVER
            if "smartrecruiters" in url:
                return SR
            if "ashbyhq" in url:
                return ASHBY
            raise AssertionError("unexpected URL " + url)
        return fetch
    return factory


def config(**kw):
    c = make_config()
    c["sources"]["greenhouse"]["boards"] = ["acme"]
    c["sources"]["lever"]["companies"] = ["zeta"]
    c["sources"]["smartrecruiters"]["companies"] = ["freshworks"]
    c["sources"]["ashby"]["companies"] = ["kong"]
    for k, v in kw.items():
        c["sources"][k]["enabled"] = v
    return c


class UrlTests(unittest.TestCase):
    def test_naukri_normalisation(self):
        r = normalize_naukri_url("https://www.naukri.com/job-listings-sre-acme-pune-5-to-8-years-120925500123?src=a")
        self.assertEqual(r["job_id"], "naukri:120925500123")
        self.assertNotIn("?", r["url"])
        self.assertEqual(metadata_from_slug(r["slug"])["location"], "Pune")
        for bad in ("http://www.naukri.com/job-listings-x-123456", "https://naukri.com.evil.io/job-listings-x-123456",
                    "https://www.naukri.com/jobs-in-hyderabad"):
            with self.assertRaises(ValueError):
                normalize_naukri_url(bad)

    def test_linkedin_title_parser(self):
        self.assertEqual(parse_linkedin_title("Foo hiring SRE in Pune, India | LinkedIn")["location"], "Pune, India")

    def test_validate_https_url(self):
        self.assertIsNone(validate_https_url("http://example.com"))
        self.assertIsNone(validate_https_url("javascript:alert(1)"))
        self.assertIsNone(validate_https_url("https://user:pw@example.com"))
        self.assertIsNone(validate_https_url("https://evil.com", ["api.lever.co"]))
        self.assertEqual(validate_https_url("https://api.lever.co/v0", ["api.lever.co"]), "https://api.lever.co/v0")


class OrchestrationTests(unittest.TestCase):
    def test_all_employer_sources(self):
        jobs, report = discover_all(config(email_alerts=False), {}, fetch_factory=fake_fetch_factory())
        ids = {j["id"] for j in jobs}
        self.assertIn("gh:acme:1", ids)
        self.assertIn("lv:zeta:abc", ids)
        self.assertIn("sr:freshworks:77", ids)
        self.assertIn("ash:kong:x1", ids)
        self.assertNotIn("ash:kong:x2", ids, "unlisted Ashby jobs are skipped")
        lever = next(j for j in jobs if j["id"] == "lv:zeta:abc")
        self.assertEqual(lever["location"], "Pune, India")
        self.assertIn("Terraform", lever["description"])
        self.assertEqual(lever["apply_url"], "https://jobs.lever.co/zeta/abc/apply")
        gh = next(j for j in jobs if j["id"] == "gh:acme:1")
        self.assertEqual(gh["posted"], "2026-12-10T08:00:00Z")
        self.assertFalse(gh["details_loaded"])
        for name in ("greenhouse", "lever", "smartrecruiters", "ashby"):
            self.assertEqual(report[name]["status"], "OK")

    def test_failed_source_does_not_discard_others(self):
        state = {}
        jobs, report = discover_all(config(email_alerts=False), state,
                                    fetch_factory=fake_fetch_factory(fail=("api.lever.co",)))
        self.assertEqual(report["lever"]["status"], "FAILED")
        self.assertTrue(any(j["id"].startswith("gh:") for j in jobs))
        self.assertEqual(state["source_health"]["lever"]["consecutive_failures"], 1)
        self.assertIn("503", state["source_health"]["lever"]["last_error"])
        self.assertIn("last_success_at", state["source_health"]["greenhouse"])

    def test_failure_is_not_zero_jobs(self):
        c = config(email_alerts=False, lever=False, smartrecruiters=False, ashby=False)
        jobs, report = discover_all(c, {}, fetch_factory=fake_fetch_factory(fail=("greenhouse",)))
        self.assertEqual(jobs, [])
        self.assertEqual(report["greenhouse"]["status"], "FAILED")

    def test_email_source_errors_are_contained(self):
        def broken(config, bot_state):
            raise OSError("IMAP down")
        jobs, report = discover_all(config(), {}, fetch_factory=fake_fetch_factory(), email_discover=broken)
        self.assertEqual(report["email_alerts"]["status"], "FAILED")
        self.assertTrue(jobs)

    def test_detail_fetch(self):
        jobs, _ = discover_all(config(email_alerts=False), {}, fetch_factory=fake_fetch_factory())
        gh = next(j for j in jobs if j["id"] == "gh:acme:1")
        source_discovery.fetch_details(gh, config(), fetch_factory=fake_fetch_factory())
        self.assertIn("Kubernetes", gh["description"])
        self.assertTrue(gh["details_loaded"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
