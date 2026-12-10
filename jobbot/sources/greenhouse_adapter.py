"""Greenhouse public Job Board API (https://developers.greenhouse.io/job-board.html).

The listing call is small (no content); full descriptions are fetched only for
new jobs that already passed the title and location filters.
"""
from jobbot.matching.job_description_cleaner import normalize as html_to_text

SOURCE = "Greenhouse"
HOSTS = ["boards-api.greenhouse.io"]
API = "https://boards-api.greenhouse.io/v1/boards"


def list_jobs(board, fetch_json):
    data = fetch_json(f"{API}/{board}/jobs")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise ValueError("Unexpected Greenhouse response shape")
    jobs = []
    for item in data["jobs"]:
        if not isinstance(item, dict) or "id" not in item:
            continue
        url = item.get("absolute_url") or ""
        jobs.append({
            "id": f"gh:{board}:{item['id']}",
            "source": SOURCE,
            "board": board,
            "company": item.get("company_name") or board,
            "title": (item.get("title") or "").strip(),
            "location": ((item.get("location") or {}).get("name") or "").strip(),
            "description": "",
            "url": url,
            "apply_url": url,
            "posted": item.get("first_published"),
            "updated_at": item.get("updated_at"),
            "posted_source": "greenhouse.first_published" if item.get("first_published") else None,
            "details_loaded": False,
            "discovery_quality": "employer_api",
            "_detail_ref": item["id"],
        })
    return jobs


def fetch_details(job, fetch_json):
    data = fetch_json(f"{API}/{job['board']}/jobs/{job['_detail_ref']}")
    if not isinstance(data, dict):
        raise ValueError("Unexpected Greenhouse detail response")
    job["description"] = html_to_text(data.get("content") or "")
    offices = ", ".join(o.get("name", "") for o in data.get("offices") or [] if isinstance(o, dict))
    if offices and offices.lower() not in job["location"].lower():
        job["location"] = ", ".join(filter(None, [job["location"], offices]))
    job["details_loaded"] = True
    return job
