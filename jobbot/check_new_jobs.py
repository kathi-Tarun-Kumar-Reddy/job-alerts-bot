"""Discovery + hard filters -> eligible_jobs.json for the AI stage (job_agent.py).

* A failed source never discards jobs from other sources; per-source health is
  recorded in bot_state.json. A discovery failure is reported as FAILED, never
  as "zero jobs".
* Jobs with an unknown location are kept for review (never given an invented
  location); only explicitly foreign postings are rejected.
* Listings that disappear from a successfully-read employer board are marked
  REMOVED in state (history is kept).
"""
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

from jobbot.core import state_store
from jobbot.tracking.application_tracker import RETRY_NOTIFICATION, get_job_action, should_skip_record
from jobbot.core.config_loader import load_config
from jobbot.matching.freshness import iso_now
from jobbot.matching.job_filters import experience_check, location_allowed, role_allowed
from jobbot.sources.source_discovery import discover_all, fetch_details

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("discovery")

IST = timezone(timedelta(hours=5, minutes=30))
COMPLETE_LIST_PREFIX = {"greenhouse": "gh", "lever": "lv", "ashby": "ash"}


def fingerprint(job):
    company = re.sub(r"[^a-z0-9]", "", (job.get("company") or "").lower())
    title = re.sub(r"[^a-z0-9]", "", (job.get("title") or "").lower())
    if not company or company in ("unknown", "notstated") or not title:
        return None
    return f"{company}|{title}"


def mark_removed_listings(state, jobs, report, config):
    present = {j["id"] for j in jobs}
    changed = 0
    for source, prefix in COMPLETE_LIST_PREFIX.items():
        info = report.get(source, {})
        ok_companies = set(info.get("ok_companies", []))
        for job_id, record in state.items():
            parts = job_id.split(":")
            if len(parts) < 3 or parts[0] != prefix or parts[1] not in ok_companies:
                continue
            if job_id not in present and record.get("listing_status") != "REMOVED":
                record["listing_status"] = "REMOVED"
                record["removed_detected_at"] = iso_now()
                changed += 1
            elif job_id in present and record.get("listing_status") == "REMOVED":
                record["listing_status"] = "ACTIVE"
                changed += 1
    return changed


def update_daily(bot_state, counters, report):
    day = datetime.now(IST).date().isoformat()
    daily = bot_state.setdefault("daily", {})
    entry = daily.setdefault(day, {"runs": 0, "discovered": 0, "eligible": 0, "source_failures": 0})
    entry["runs"] += 1
    entry["discovered"] += counters["checked"]
    entry["eligible"] += counters["eligible"]
    entry["source_failures"] += sum(1 for r in report.values() if r.get("status") == "FAILED")
    for old in sorted(daily)[:-14]:
        daily.pop(old)


def filter_jobs(jobs, state, config, fetch=None, apps=None):
    counters = {k: 0 for k in (
        "checked", "already_tracked", "duplicate_listing", "role_rejected", "location_rejected",
        "location_unknown_review", "experience_rejected", "detail_fetch_failed",
        "detail_fetch_deferred", "eligible")}
    apps = apps or {}
    view = {j: state_store.merged(r, apps.get(j)) for j, r in state.items()}
    # Fingerprints of jobs already alerted / applied / rejected: the same role
    # reposted on another source is a duplicate, not a new job.
    stale_limit = config["freshness"]["max_age_days_to_notify"]
    tracked_fingerprints = {r.get("fingerprint") for r in view.values()
                            if r.get("fingerprint") and should_skip_record(r, stale_limit)}
    fetch = fetch or fetch_details
    detail_budget = config["discovery"]["max_detail_fetches_per_run"]
    eligible, seen_ids, seen_prints = [], set(), set()
    now = iso_now()

    for job in jobs:
        job_id = job.get("id")
        if not job_id or job_id in seen_ids:
            continue
        seen_ids.add(job_id)
        counters["checked"] += 1
        if should_skip_record(view.get(job_id, {}), stale_limit):
            counters["already_tracked"] += 1
            continue
        print_ = fingerprint(job)
        if print_ and (print_ in tracked_fingerprints or print_ in seen_prints):
            counters["duplicate_listing"] += 1
            continue
        if not role_allowed(job, config):
            counters["role_rejected"] += 1
            continue
        if location_allowed(job, config) is False:
            counters["location_rejected"] += 1
            continue

        if not job.get("details_loaded") and job.get("source_key") in ("greenhouse", "smartrecruiters", "workday"):
            if detail_budget <= 0:
                counters["detail_fetch_deferred"] += 1   # picked up on the next run
                continue
            detail_budget -= 1
            try:
                fetch(job, config)
                job.pop("location_info", None)           # re-classify with office data
            except Exception as exc:
                counters["detail_fetch_failed"] += 1
                log.warning("Detail fetch failed for %s: %s", job_id, str(exc)[:120])
                continue
            if location_allowed(job, config) is False:
                counters["location_rejected"] += 1
                continue

        loc = location_allowed(job, config)
        if loc is None and job.get("discovery_quality") == "employer_api":
            # Employer APIs publish structured locations: no India marker there means
            # the role is not in India. "Unknown -> review" applies to snippet sources.
            counters["location_rejected"] += 1
            continue
        if loc is None:
            counters["location_unknown_review"] += 1     # kept, sent for review
        exp = experience_check(job, config)
        if exp["status"] == "INCOMPATIBLE":
            counters["experience_rejected"] += 1
            continue

        job["experience_match"] = None if exp["status"] == "UNKNOWN" else True
        job["verified_at"] = now
        job["discovered_at"] = now
        if print_:
            job["fingerprint"] = print_
            seen_prints.add(print_)
        job.pop("_detail_ref", None)
        job.pop("location_info", None)
        eligible.append(job)
        counters["eligible"] += 1
    return eligible, counters


def main():
    config = load_config()
    dry_run = bool(config.get("dry_run"))
    state_file, bot_file, queue_file = (state_store.state_path(), state_store.bot_state_path(),
                                        state_store.queue_path())
    state_store.assert_dry_run_isolated(dry_run, state_file, bot_file, queue_file)
    if not state_file.is_file():
        raise FileNotFoundError(f"{state_file} missing: stopping to protect history")
    state = state_store.load_state(state_file)
    apps_file = state_store.applications_path()
    apps = state_store.load_applications(apps_file) if apps_file.exists() else {}
    bot_state = state_store.load_bot_state(bot_file)
    print(f"Historical jobs loaded: {len(state)}")

    jobs, report = discover_all(config, bot_state)
    for source, info in report.items():
        print(f"source {source}: {json.dumps(info)[:400]}")

    eligible, counters = filter_jobs(jobs, state, config, apps=apps)
    removed = mark_removed_listings(state, jobs, report, config)

    per_source = {}
    for job in eligible:
        per_source[job.get("source_key", "?")] = per_source.get(job.get("source_key", "?"), 0) + 1
    for source, entry in bot_state.get("source_health", {}).items():
        if source in report and report[source]["status"] not in ("DISABLED", "NOT_CONFIGURED"):
            entry["valid"] = per_source.get(source, 0)

    enabled = [s for s, r in report.items() if r["status"] not in ("DISABLED", "NOT_CONFIGURED")]
    failed = [s for s in enabled if report[s]["status"] == "FAILED"]
    if not enabled:
        print("WARNING: no discovery source is enabled and configured")
    elif len(failed) == len(enabled):
        print("DISCOVERY FAILED: every enabled source failed (this is NOT 'zero jobs')")

    state_store.atomic_write_json(queue_file, eligible)
    update_daily(bot_state, counters, report)
    bot_state["last_discovery_at"] = iso_now()
    if not dry_run:
        if removed:
            state_store.save_state(state, state_file)
        state_store.save_bot_state(bot_state, bot_file)

    for key, value in counters.items():
        print(f"{key}: {value}")
    print(f"listings_marked_removed: {removed}")
    print(f"Source failures: {len(failed)} ({', '.join(failed) or 'none'})")

    pending = any(get_job_action(r) == RETRY_NOTIFICATION for r in state.values())
    run_ai = bool(eligible) or pending
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"run_ai={str(run_ai).lower()}\n")
    print(f"Run AI: {str(run_ai).lower()}")
    return counters


if __name__ == "__main__":
    with state_store.process_lock(state_store.state_path()):
        main()
