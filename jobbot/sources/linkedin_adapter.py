"""LinkedIn job URL normalisation and title parsing.

LinkedIn's robots.txt disallows automated access, so no LinkedIn page is ever
fetched; jobs arrive through the user's own LinkedIn job-alert emails.
"""
import re
from urllib.parse import urlparse

_HOSTS = ("linkedin.com", "www.linkedin.com", "in.linkedin.com")


def normalize_linkedin_url(url):
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    if host not in _HOSTS or parsed.scheme != "https":
        raise ValueError("Invalid LinkedIn job URL")
    match = re.search(r"/jobs/view/(?:[^/?#]*?-)?(\d{6,20})(?:/|$)", parsed.path)
    if not match:
        raise ValueError("LinkedIn job ID not found")
    number = match.group(1)
    return {"job_id": "linkedin:" + number, "url": "https://www.linkedin.com/jobs/view/" + number + "/"}


def parse_linkedin_title(title):
    """'Acme hiring DevOps Engineer in Hyderabad, Telangana, India | LinkedIn'."""
    text = re.sub(r"\s*\|\s*LinkedIn\s*$", "", (title or "").strip())
    match = re.match(r"^(?P<company>.+?) hiring (?P<title>.+?) in (?P<location>.+)$", text)
    if match:
        return {k: v.strip() for k, v in match.groupdict().items()}
    return {"company": "", "title": text, "location": ""}
