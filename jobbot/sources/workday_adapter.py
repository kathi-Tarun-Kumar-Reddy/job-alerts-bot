"""Workday career sites (<tenant>.wdN.myworkdayjobs.com/<Site>).

Read the polite way, using only what each site publishes for crawlers:
  - the site's sitemap, /<Site>/siteMap.xml (named in its robots.txt), which lists the
    newest postings; the job URL carries the location and the title,
  - the job page, /<Site>/job/..., for new jobs that passed the title and location
    filters; its schema.org JobPosting block gives the description, location and
    datePosted.
Workday's robots.txt allows /<Site>/ for every user agent (it disallows only
/refreshFacet/), so no other path is ever requested: no search API, no login, no forms.
Politeness: each run checks only a few sites in rotation (sources.workday.sites_per_run),
requests are spaced out (PAUSE_SECONDS) and never retried. After an HTTP 429 ("too many
requests") from a Workday server group (wd1, wd3, wd5, ...), no further request goes to
that group in the same run; the next run tries again. The 429 is respected, never evaded
(no browser disguise, no other addresses).

Configure as "tenant.wdN/Site", e.g. "salesforce.wd12/External_Career_Site".
"""
import html
import json
import re
import time

from jobbot.matching.job_description_cleaner import normalize as html_to_text

SOURCE = "Workday"
HOSTS = ["myworkdayjobs.com"]
RAW_RESPONSES = True                 # sitemap XML and HTML pages, not JSON
PAUSE_SECONDS = 3.0

_COMPANY = re.compile(r"^([a-z0-9-]{1,60})\.(wd\d{1,3})/([A-Za-z0-9_-]{1,80})$")
_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
_LD_JSON = re.compile(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', re.S)
_last_request = [0.0]
_throttled = set()                   # server groups ("wd5") that answered 429 in this run


class Throttled(RuntimeError):
    """A Workday server group asked us to slow down; skip it for the rest of this run."""


def parse_company(company):
    match = _COMPANY.match(company or "")
    if not match:
        raise ValueError(f"Workday entry must look like tenant.wd5/Site, got {company!r}")
    tenant, wd, site = match.groups()
    return tenant, f"https://{tenant}.{wd}.myworkdayjobs.com", site


def _group(url):
    match = re.match(r"https://[a-z0-9-]+\.(wd\d+)\.myworkdayjobs\.com/", url)
    return match.group(1) if match else "?"


def _polite(fetch, url):
    group = _group(url)
    if group in _throttled:
        raise Throttled(f"skipped: Workday {group} rate-limited this run (HTTP 429)")
    wait = PAUSE_SECONDS - (time.monotonic() - _last_request[0])
    if wait > 0:
        time.sleep(wait)
    try:
        return fetch(url)
    except Exception as exc:
        if getattr(exc, "status", None) == 429:
            _throttled.add(group)
        raise
    finally:
        _last_request[0] = time.monotonic()


def reset_run():
    """Start of a discovery run: forget the previous run's throttling."""
    _throttled.clear()


def rotate(companies, bot_state, per_run):
    """The next per_run sites, in turn, so every site is checked every few runs."""
    if not companies or per_run <= 0 or per_run >= len(companies):
        return list(companies)
    start = bot_state.get("workday_cursor", 0) % len(companies)
    bot_state["workday_cursor"] = (start + per_run) % len(companies)
    return [companies[(start + i) % len(companies)] for i in range(per_run)]


def _words(slug):
    return re.sub(r"\s+", " ", slug.replace("---", ", ").replace("--", " - ").replace("-", " ")).strip(" ,")


def list_jobs(company, fetch):
    tenant, base, site = parse_company(company)
    payload = _polite(fetch, f"{base}/{site}/siteMap.xml")
    text = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else str(payload)
    if "<urlset" not in text[:2000]:
        raise ValueError("Unexpected Workday sitemap")
    prefix = f"{base}/{site}/job/"
    jobs, seen = [], set()
    for url in _LOC.findall(text):
        url = html.unescape(url)
        if not url.startswith(prefix):
            continue                                   # only the allowed /<Site>/job/ pages
        parts = url[len(prefix):].split("/")
        slug = parts[-1]
        location = _words(parts[0]) if len(parts) == 2 else ""
        title_slug, _, req = slug.rpartition("_")
        title = _words(title_slug)
        if not title or not req or req in seen:
            continue
        seen.add(req)
        jobs.append({
            "id": f"wd:{tenant}:{req}",
            "source": SOURCE,
            "board": company,
            "company": tenant.replace("-", " ").title(),
            "title": title,
            "location": location,
            "description": "",
            "url": url,
            "apply_url": url,
            "posted": None,                            # only the job page states it
            "posted_source": None,
            "details_loaded": False,
            "discovery_quality": "employer_sitemap",
        })
    return jobs


def _posting(page):
    for block in _LD_JSON.findall(page):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return None


def _place(posting):
    places = posting.get("jobLocation") or []
    texts = []
    for place in places if isinstance(places, list) else [places]:
        address = (place or {}).get("address") or {} if isinstance(place, dict) else {}
        if isinstance(address, dict):
            texts.append(", ".join(filter(None, [address.get("addressLocality"), address.get("addressRegion"),
                                                 address.get("addressCountry")])))
    if posting.get("jobLocationType") == "TELECOMMUTE":
        texts.append("Remote")
    return "; ".join(t for t in texts if t)


def fetch_details(job, fetch):
    payload = _polite(fetch, job["url"])
    page = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else str(payload)
    posting = _posting(page)
    if not posting:
        raise ValueError("Workday page has no JobPosting data")
    job["title"] = (posting.get("title") or job["title"]).strip()
    job["description"] = html_to_text(posting.get("description") or "")
    place = _place(posting)
    if place:
        job["location"] = place if not job["location"] else f"{job['location']}; {place}"
    if posting.get("datePosted"):
        job["posted"] = posting["datePosted"]
        job["posted_source"] = "workday.datePosted"
    org = (posting.get("hiringOrganization") or {}).get("name") if isinstance(posting.get("hiringOrganization"), dict) else None
    if org:
        job["employer_entity"] = org[:120]
    job["details_loaded"] = True
    return job
