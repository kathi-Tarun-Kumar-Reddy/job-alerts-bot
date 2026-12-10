"""Lever public Postings API (https://github.com/lever/postings-api)."""
from jobbot.matching.job_description_cleaner import normalize as html_to_text

SOURCE = "Lever"
HOSTS = ["api.lever.co"]


def _location(item):
    categories = item.get("categories") or {}
    places = categories.get("allLocations") or [categories.get("location") or ""]
    text = ", ".join(p for p in places if p)
    if (item.get("country") or "").upper() == "IN" and "india" not in text.lower():
        text = ", ".join(filter(None, [text, "India"]))
    if (item.get("workplaceType") or "").lower() == "remote" and "remote" not in text.lower():
        text = ", ".join(filter(None, [text, "Remote"]))
    return text


def _description(item):
    parts = [item.get("openingPlain") or "", item.get("descriptionBodyPlain") or item.get("descriptionPlain") or ""]
    for block in item.get("lists") or []:
        if isinstance(block, dict):
            parts.append(block.get("text") or "")
            parts.append(html_to_text(block.get("content") or ""))
    parts.append(item.get("additionalPlain") or "")
    return "\n".join(p.strip() for p in parts if p and p.strip())


def list_jobs(company, fetch_json):
    data = fetch_json(f"https://api.lever.co/v0/postings/{company}?mode=json")
    if not isinstance(data, list):
        raise ValueError("Unexpected Lever response shape")
    jobs = []
    for item in data:
        if not isinstance(item, dict) or "id" not in item:
            continue
        jobs.append({
            "id": f"lv:{company}:{item['id']}",
            "source": SOURCE,
            "company": company,
            "title": (item.get("text") or "").strip(),
            "location": _location(item),
            "description": _description(item),
            "url": item.get("hostedUrl") or "",
            "apply_url": item.get("applyUrl") or item.get("hostedUrl") or "",
            "posted": item.get("createdAt"),
            "posted_source": "lever.createdAt" if item.get("createdAt") else None,
            "details_loaded": True,
            "discovery_quality": "employer_api",
        })
    return jobs


def fetch_details(job, fetch_json):
    return job
