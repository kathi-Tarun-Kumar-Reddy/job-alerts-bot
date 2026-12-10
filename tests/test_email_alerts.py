import unittest
from email.message import EmailMessage

from jobbot.sources import email_alerts_adapter as ea
from tests.testing_support import make_config

LINKEDIN_HTML = """
<html><head><style>.x{}</style></head><body><table>
<tr><td><a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc&amp;refId=1">
  <img src="logo.png"></a></td></tr>
<tr><td><a href="https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc">DevOps Engineer</a></td></tr>
<tr><td>Acme Corp · Hyderabad, Telangana, India</td></tr>
<tr><td>Actively recruiting</td></tr>
<tr><td><a href="https://www.linkedin.com/comm/jobs/view/4099999999/">Site Reliability Engineer</a></td></tr>
<tr><td>Globex · Remote (India)</td></tr>
<tr><td><a href="https://www.linkedin.com/comm/jobs/search/?keywords=devops">See all jobs</a></td></tr>
</table></body></html>
"""

NAUKRI_HTML = """
<div><a href="https://click.naukri.com/track?url=https%3A%2F%2Fwww.naukri.com%2Fjob-listings-aws-devops-engineer-initech-hyderabad-4-to-8-years-120925500111%3Fsrc%3Dmail">AWS DevOps Engineer</a></div>
<div>Initech</div><div>4-8 Yrs</div><div>Hyderabad, Bengaluru</div>
<div><a href="https://www.naukri.com/job-listings-sre-umbrella-pune-5-to-7-years-120925500222">Apply</a></div>
<div>SRE</div><div>Umbrella</div>
"""


def raw_email(html=None, text=None, sender="jobalerts-noreply@linkedin.com"):
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "me@example.com"
    msg["Subject"] = "Jobs for you"
    msg["Date"] = "Thu, 10 Dec 2026 06:00:00 +0000"
    msg.set_content(text or "plain")
    if html:
        msg.add_alternative(html, subtype="html")
    return msg.as_bytes()


class ParseTests(unittest.TestCase):
    def test_linkedin_alert(self):
        jobs = ea.parse_alert_email(raw_email(LINKEDIN_HTML))
        self.assertEqual([j["id"] for j in jobs], ["linkedin:4012345678", "linkedin:4099999999"])
        first = jobs[0]
        self.assertEqual(first["title"], "DevOps Engineer")
        self.assertEqual(first["company"], "Acme Corp")
        self.assertIn("Hyderabad", first["location"])
        self.assertEqual(first["url"], "https://www.linkedin.com/jobs/view/4012345678/")
        self.assertIsNone(first["posted"], "email receipt time is not a publication time")
        self.assertEqual(first["alert_received_at"], "2026-12-10T06:00:00+00:00")
        self.assertIn("Remote", jobs[1]["location"])

    def test_naukri_alert_with_tracking_wrapper(self):
        jobs = ea.parse_alert_email(raw_email(NAUKRI_HTML, sender="info@naukri.com"))
        ids = [j["id"] for j in jobs]
        self.assertEqual(ids, ["naukri:120925500111", "naukri:120925500222"])
        self.assertEqual(jobs[0]["company"], "Initech")
        self.assertEqual(jobs[0]["experience_text"], "4-8 Yrs")
        self.assertIn("Hyderabad", jobs[0]["location"])
        self.assertEqual(jobs[1]["title"], "SRE", "noise anchor 'Apply' replaced by following text")
        self.assertEqual(jobs[1]["location"], "Pune", "location from URL slug when text has none")

    def test_plain_text_alert(self):
        text = ("Your job alert\n\nPlatform Engineer\nWayne Enterprises\nBengaluru, Karnataka, India\n"
                "View job: https://www.linkedin.com/comm/jobs/view/4011111111/?trk=x\n")
        jobs = ea.parse_alert_email(raw_email(text=text))
        self.assertEqual(jobs[0]["title"], "Platform Engineer")
        self.assertIn("Bengaluru", jobs[0]["location"])

    def test_non_job_links_ignored(self):
        jobs = ea.jobs_from_html('<a href="https://www.naukri.com/jobs-in-hyderabad">Jobs</a>'
                                 '<a href="https://evil.example/jobs/view/123456789">x</a>')
        self.assertEqual(jobs, [])


class FakeImap:
    def __init__(self, messages):
        self.messages = messages
        self.readonly = None
        self.fetch_cmds = []
        self.logged_out = False

    def login(self, user, password):
        self.user = user

    def select(self, folder, readonly=False):
        self.readonly = readonly
        return "OK", [b"3"]

    def response(self, name):
        return name, [b"42"]

    def uid(self, command, *args):
        if command == "SEARCH":
            return "OK", [b" ".join(str(u).encode() for u in self.messages)]
        self.fetch_cmds.append(args)
        uid = int(args[0])
        return "OK", [(b"1 (BODY[] {n}", self.messages[uid])]

    def logout(self):
        self.logged_out = True


class ImapTests(unittest.TestCase):
    def test_not_configured_is_not_failure(self):
        jobs, diag = ea.discover(make_config(), {}, env={})
        self.assertEqual((jobs, diag["status"]), ([], "NOT_CONFIGURED"))

    def test_readonly_fetch_and_cursor(self):
        imap = FakeImap({5: raw_email(LINKEDIN_HTML), 6: raw_email(NAUKRI_HTML)})
        bot_state = {}
        env = {"IMAP_USER": "u", "IMAP_PASSWORD": "p"}
        jobs, diag = ea.discover(make_config(), bot_state, imap_factory=lambda h: imap, env=env)
        self.assertTrue(imap.readonly, "mailbox must be opened read-only")
        self.assertTrue(all("BODY.PEEK[]" in cmd[1] for cmd in imap.fetch_cmds), "must not mark mail as read")
        self.assertTrue(imap.logged_out)
        self.assertEqual(diag["messages"], 2)
        self.assertEqual(len(jobs), 4)
        self.assertEqual(bot_state["email_cursor"]["last_uid"], 6)
        jobs_again, diag_again = ea.discover(make_config(), bot_state, imap_factory=lambda h: FakeImap(imap.messages), env=env)
        self.assertEqual(jobs_again, [], "already-processed messages are not re-read")


if __name__ == "__main__":
    unittest.main(verbosity=2)
