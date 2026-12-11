"""Workday adapter: sitemap + JobPosting pages only, polite, never retried. No network."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from jobbot.core import config_loader
from jobbot.core.http_utils import FetchError
from jobbot.sources import source_discovery, workday_adapter as wd
from tests.testing_support import make_config

BASE = "https://acme.wd5.myworkdayjobs.com"
SITEMAP = f"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>{BASE}/Careers/job/India---Hyderabad/Senior-DevOps-Engineer_R-1001</loc></url>
<url><loc>{BASE}/Careers/job/United-States---Austin/Site-Reliability-Engineer_R-1002-1</loc></url>
<url><loc>{BASE}/Careers/job/Cloud-Platform-Engineer_R-1003</loc></url>
<url><loc>{BASE}/en-US/Careers/job/India---Hyderabad/Senior-DevOps-Engineer_R-1001</loc></url>
<url><loc>{BASE}/refreshFacet/job/x_R-9</loc></url>
<url><loc>https://evil.example.com/Careers/job/India---Hyderabad/Fake_R-7</loc></url>
</urlset>""".encode()
PAGE = """<html><head><script type="application/ld+json">{"@context": "http://schema.org", "@type": "JobPosting",
 "title": "Senior DevOps Engineer (AWS)", "datePosted": "2026-12-10",
 "description": "<p>Build CI/CD with Jenkins and Terraform on AWS EKS.</p>",
 "jobLocation": {"@type": "Place", "address": {"addressLocality": "India - Hyderabad", "addressCountry": "India"}},
 "hiringOrganization": {"name": "Acme India Private Limited"}}</script></head><body></body></html>""".encode()


class Recorder:
    def __init__(self, responses):
        self.responses, self.urls = responses, []

    def __call__(self, url):
        self.urls.append(url)
        result = self.responses[url] if url in self.responses else self.responses.get("*")
        if isinstance(result, Exception):
            raise result
        return result


class WorkdayTests(unittest.TestCase):
    def setUp(self):
        self.pause = patch.object(wd, "PAUSE_SECONDS", 0)
        self.pause.start()
        wd.reset_run()

    def tearDown(self):
        self.pause.stop()
        wd.reset_run()

    def test_sitemap_listing(self):
        fetch = Recorder({f"{BASE}/Careers/siteMap.xml": SITEMAP})
        jobs = wd.list_jobs("acme.wd5/Careers", fetch)
        self.assertEqual(fetch.urls, [f"{BASE}/Careers/siteMap.xml"], "one request per site")
        self.assertEqual([j["id"] for j in jobs], ["wd:acme:R-1001", "wd:acme:R-1002-1", "wd:acme:R-1003"])
        first = jobs[0]
        self.assertEqual(first["title"], "Senior DevOps Engineer")
        self.assertEqual(first["location"], "India, Hyderabad")
        self.assertIsNone(first["posted"], "no date is invented from the sitemap")
        self.assertEqual(jobs[2]["location"], "")
        for job in jobs:
            self.assertTrue(job["url"].startswith(f"{BASE}/Careers/job/"), "only robots-allowed paths")

    def test_details_from_jobposting(self):
        fetch = Recorder({f"{BASE}/Careers/siteMap.xml": SITEMAP, "*": PAGE})
        job = wd.list_jobs("acme.wd5/Careers", fetch)[2]
        wd.fetch_details(job, fetch)
        self.assertEqual(job["title"], "Senior DevOps Engineer (AWS)")
        self.assertIn("Terraform", job["description"])
        self.assertNotIn("<p>", job["description"])
        self.assertEqual(job["posted"], "2026-12-10")
        self.assertEqual(job["posted_source"], "workday.datePosted")
        self.assertIn("Hyderabad", job["location"])
        self.assertTrue(job["details_loaded"])

    def test_page_without_jobposting_is_an_error(self):
        fetch = Recorder({f"{BASE}/Careers/siteMap.xml": SITEMAP, "*": b"<html>closed</html>"})
        job = wd.list_jobs("acme.wd5/Careers", fetch)[0]
        with self.assertRaises(ValueError):
            wd.fetch_details(job, fetch)

    def test_429_pauses_that_server_group_for_the_run(self):
        other = SITEMAP.replace(b"acme.wd5", b"other.wd1").replace(b"/Careers/", b"/Jobs/")
        fetch = Recorder({"https://other.wd1.myworkdayjobs.com/Jobs/siteMap.xml": other,
                          "*": FetchError("HTTP 429", status=429, retryable=True)})
        with self.assertRaises(FetchError):
            wd.list_jobs("acme.wd5/Careers", fetch)
        with self.assertRaises(wd.Throttled):
            wd.list_jobs("second.wd5/Jobs", fetch)
        self.assertEqual(len(fetch.urls), 1, "no further request to wd5 after its 429")
        self.assertTrue(wd.list_jobs("other.wd1/Jobs", fetch), "other server groups still work")
        wd.reset_run()
        fetch.responses = {"*": SITEMAP}
        self.assertTrue(wd.list_jobs("acme.wd5/Careers", fetch), "the next run tries again")

    def test_rotation_covers_every_site(self):
        sites = [f"s{i}.wd1/Jobs" for i in range(12)]
        bot, seen = {}, []
        for _ in range(3):
            batch = wd.rotate(sites, bot, 5)
            self.assertEqual(len(batch), 5)
            seen += batch
        self.assertEqual(set(seen), set(sites), "all 12 sites checked within 3 runs")
        self.assertEqual(wd.rotate(sites[:3], {}, 5), sites[:3])

    def test_bad_entries_rejected(self):
        for bad in ("acme/Careers", "acme.wd5", "acme.wd5/Careers/../x", "ACME.wd5/Careers", "acme.example.com/x"):
            with self.assertRaises(ValueError, msg=bad):
                wd.parse_company(bad)

    def test_discovery_isolates_a_throttled_site(self):
        config = make_config()
        for name in ("greenhouse", "lever", "smartrecruiters", "ashby", "email_alerts", "naukri", "linkedin"):
            config["sources"].setdefault(name, {})["enabled"] = False
        config["sources"]["workday"] = {"enabled": True, "sites_per_run": 5,
                                        "companies": ["busy.wd5/Jobs", "next.wd5/Jobs", "acme.wd5/Careers"]}
        fetch = Recorder({"https://busy.wd5.myworkdayjobs.com/Jobs/siteMap.xml":
                          FetchError("HTTP 429", status=429, retryable=True), "*": SITEMAP})
        jobs, report = source_discovery.discover_all(config, {}, fetch_factory=lambda hosts: fetch)
        self.assertEqual(report["workday"]["status"], "RATE_LIMITED", "throttling is not a failure alert")
        self.assertEqual(len(fetch.urls), 1, "the other wd5 sites are skipped, not hammered")
        self.assertEqual(jobs, [])

    def test_fetcher_never_retries_workday(self):
        fetch = source_discovery.make_fetcher(make_config(), wd.HOSTS)
        self.assertEqual(fetch.keywords["retries"], 0)
        self.assertEqual(fetch.func.__name__, "fetch_bytes")

    def test_config_validates_workday_entries(self):
        config = json.loads(Path("config/config.json").read_text(encoding="utf-8"))
        for site in config["sources"]["workday"]["companies"]:
            wd.parse_company(site)
        config["sources"]["workday"]["companies"].append("not a site")
        with self.assertRaises(config_loader.ConfigError):
            config_loader.validate(config_loader._merge(config_loader.DEFAULTS, config))


class DeadMansSwitchTests(unittest.TestCase):
    def test_every_run_checks_in(self):
        wf = yaml.safe_load(Path(".github/workflows/job-alerts.yml").read_text(encoding="utf-8"))
        step = next(s for s in wf["jobs"]["find-jobs"]["steps"] if "dead-man" in s["name"])
        self.assertEqual(step["if"], "always()")
        self.assertTrue(step["continue-on-error"])
        self.assertIn("/fail", step["run"])
        self.assertIn("secrets.HEALTHCHECK_URL", step["env"]["HEALTHCHECK_URL"])
        self.assertNotIn("echo \"$HEALTHCHECK_URL", step["run"], "the URL is never printed")


if __name__ == "__main__":
    unittest.main()
