"""SmartRecruiters public Posting API (India postings only)."""
from jobbot.matching.job_description_cleaner import normalize as html_to_text

SOURCE = "SmartRecruiters"
HOSTS = ["api.smartrecruiters.com"]
API = "https://api.smartrecruiters.com/v1/companies"
PAGE = 100
MAX_PAGES = 3


def list_jobs(company, fetch_json):
    jobs = []
    for page in range(MAX_PAGES):
        data = fetch_json(f"{API}/{company}/postings?country=in&limit={PAGE}&offset={page * PAGE}")
        if not isinstance(data, dict) or not isinstance(data.get("content"), list):
            raise ValueError("Unexpected SmartRecruiters response shape")
        for item in data["content"]:
            if not isinstance(item, dict) or "id" not in item:
                continue
            loc = item.get("location") or {}
            location = loc.get("fullLocation") or ", ".join(filter(None, [loc.get("city"), loc.get("country")]))
            if (loc.get("country") or "").lower() == "in" and "india" not in location.lower():
                location = ", ".join(filter(None, [location, "India"]))
            if loc.get("remote"):
                location += ", Remote"
            jobs.append({
                "id": f"sr:{company}:{item['id']}",
                "source": SOURCE,
                "company": (item.get("company") or {}).get("name") or company,
                "company_slug": company,
                "title": (item.get("name") or "").strip(),
                "location": location.replace(", ,", ","),
                "description": "",
                "url": f"https://jobs.smartrecruiters.com/{company}/{item['id']}",
                "apply_url": f"https://jobs.smartrecruiters.com/{company}/{item['id']}",
                "posted": item.get("releasedDate"),
                "posted_source": "smartrecruiters.releasedDate" if item.get("releasedDate") else None,
                "details_loaded": False,
                "discovery_quality": "employer_api",
                "_detail_ref": item["id"],
            })
        if (page + 1) * PAGE >= int(data.get("totalFound") or 0):
            break
    return jobs


def fetch_details(job, fetch_json):
    data = fetch_json(f"{API}/{job['company_slug']}/postings/{job['_detail_ref']}")
    if not isinstance(data, dict):
        raise ValueError("Unexpected SmartRecruiters detail response")
    sections = ((data.get("jobAd") or {}).get("sections") or {})
    parts = []
    for key in ("jobDescription", "qualifications", "additionalInformation"):
        section = sections.get(key) or {}
        parts.append(html_to_text(section.get("text") or ""))
    job["description"] = "\n".join(p for p in parts if p)
    if data.get("postingUrl"):
        job["url"] = data["postingUrl"]
    if data.get("applyUrl"):
        job["apply_url"] = data["applyUrl"]
    job["details_loaded"] = True
    return job
