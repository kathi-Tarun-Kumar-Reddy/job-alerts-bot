"""Ashby public Job Posting API (https://developers.ashbyhq.com/docs/public-job-posting-api)."""
SOURCE = "Ashby"
HOSTS = ["api.ashbyhq.com"]


def _location(item):
    places = [item.get("location") or ""]
    for extra in item.get("secondaryLocations") or []:
        if isinstance(extra, dict):
            places.append(extra.get("location") or "")
    country = (((item.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or "")
    text = ", ".join(p for p in places if p)
    if country and country.lower() not in text.lower():
        text = ", ".join(filter(None, [text, country]))
    if item.get("isRemote") and "remote" not in text.lower():
        text = ", ".join(filter(None, [text, "Remote"]))
    return text


def list_jobs(company, fetch_json):
    data = fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{company}")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise ValueError("Unexpected Ashby response shape")
    jobs = []
    for item in data["jobs"]:
        if not isinstance(item, dict) or "id" not in item or item.get("isListed") is False:
            continue
        jobs.append({
            "id": f"ash:{company}:{item['id']}",
            "source": SOURCE,
            "company": company.replace("-", " ").title(),
            "title": (item.get("title") or "").strip(),
            "location": _location(item),
            "description": item.get("descriptionPlain") or "",
            "url": item.get("jobUrl") or "",
            "apply_url": item.get("applyUrl") or item.get("jobUrl") or "",
            "posted": item.get("publishedAt"),
            "posted_source": "ashby.publishedAt" if item.get("publishedAt") else None,
            "details_loaded": True,
            "discovery_quality": "employer_api",
        })
    return jobs


def fetch_details(job, fetch_json):
    return job
