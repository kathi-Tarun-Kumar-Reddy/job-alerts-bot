"""Naukri URL normalisation and metadata extraction from the URL slug / alert text.

Naukri job URLs carry title, company, locations and experience in the slug, e.g.
job-listings-aws-devops-engineer-capgemini-hyderabad-pune-bengaluru-4-to-6-years-231126003471
No Naukri pages are fetched: Naukri's robots.txt blocks automated agents.
"""
import re
from urllib.parse import urlparse

from jobbot.matching.location_utils import extract_cities

def normalize_naukri_url(url):
    """Return {"job_id", "url", "slug"} or raise ValueError."""
    parsed = urlparse((url or "").strip())
    hostname = (parsed.hostname or "").lower()
    if hostname not in ("naukri.com", "www.naukri.com"):
        raise ValueError("Invalid Naukri domain")
    if parsed.scheme != "https":
        raise ValueError("HTTPS is required")
    path = parsed.path.rstrip("/")
    match = re.fullmatch(r"/job-listings-(?:(.*)-)?(\d{6,20})", path)
    if not match:
        raise ValueError("Invalid Naukri job URL")
    slug, job_number = match.group(1) or "", match.group(2)
    canonical = f"https://www.naukri.com/job-listings-{slug + '-' if slug else ''}{job_number}"
    return {"job_id": f"naukri:{job_number}", "url": canonical, "slug": slug}


def metadata_from_slug(slug):
    """Best-effort location/experience hints from a Naukri slug (never invented)."""
    words = (slug or "").replace("-", " ")
    experience = None
    match = re.search(r"(\d{1,2}) to (\d{1,2}) years?", words)
    if match:
        experience = f"{match.group(1)}-{match.group(2)} years"
    cities = extract_cities(words)
    return {"location": ", ".join(cities), "experience_text": experience or ""}


if __name__ == "__main__":
    test_url = (
        "https://www.naukri.com/job-listings-aws-devops-engineer-capgemini-"
        "hyderabad-pune-bengaluru-4-to-6-years-231126003471?src=sortby&sid=1&xp=1&px=1"
    )
    result = normalize_naukri_url(test_url)
    print("Job ID:", result["job_id"])
    print("Canonical URL:", result["url"])
    print("Slug metadata:", metadata_from_slug(result["slug"]))
