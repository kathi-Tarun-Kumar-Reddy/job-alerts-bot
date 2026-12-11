"""Discovery orchestration across all permitted sources.

Sources
  greenhouse / lever / smartrecruiters / ashby : public employer job-board APIs
  workday : large employers' Workday career sites, read from their published sitemap
      and job pages only (the paths their robots.txt allows); see workday_adapter
  email_alerts : Naukri + LinkedIn jobs from your own alert emails (IMAP, read-only)

No site is scraped, logged in to, or challenged: LinkedIn and Naukri robots.txt
disallow automated access, so their pages are never fetched.
A failure in one source/company never discards jobs from the others.
"""
from datetime import timedelta
from functools import partial

from jobbot.core.http_utils import FetchError, fetch_bytes, fetch_json, fetch_kwargs
from jobbot.matching.freshness import iso_now, now_utc, parse_timestamp
from jobbot.sources import ashby_adapter
from jobbot.sources import email_alerts_adapter
from jobbot.sources import greenhouse_adapter
from jobbot.sources import lever_adapter
from jobbot.sources import smartrecruiters_adapter
from jobbot.sources import workday_adapter

ATS_ADAPTERS = {
    "greenhouse": (greenhouse_adapter, "boards"),
    "lever": (lever_adapter, "companies"),
    "smartrecruiters": (smartrecruiters_adapter, "companies"),
    "ashby": (ashby_adapter, "companies"),
    "workday": (workday_adapter, "companies"),
}
SOURCE_ORDER = ["greenhouse", "lever", "smartrecruiters", "ashby", "workday", "email_alerts"]


# ----------------------------------------------------------------- orchestration
def _health_entry(bot_state, source):
    health = bot_state.setdefault("source_health", {})
    return health.setdefault(source, {"consecutive_failures": 0})


def _record(entry, status, discovered, errors):
    now = iso_now()
    entry["status"] = status
    entry["last_checked_at"] = now
    entry["discovered"] = discovered
    entry["errors"] = errors[:5]
    if status in ("OK", "PARTIAL"):
        entry["last_success_at"] = now
    if status in ("FAILED", "PARTIAL"):
        entry["last_error"] = errors[0] if errors else "unknown error"
        entry["last_error_at"] = now
    entry["consecutive_failures"] = entry.get("consecutive_failures", 0) + 1 if status == "FAILED" else 0


def _relevant_india_count(jobs, config):
    """Listings that would pass the title and India-location filters."""
    from jobbot.matching.job_filters import role_allowed
    from jobbot.matching.location_utils import ELIGIBLE_STATUSES, classify_location
    return sum(1 for j in jobs if role_allowed(j, config)
               and classify_location(j.get("location", ""))["status"] in ELIGIBLE_STATUSES)


def _is_cold(employer, config, now):
    """Boards without a relevant India listing for N days are polled less often."""
    polling = config["employer_polling"]
    interval = polling["cold_board_interval_minutes"]
    if not interval:
        return False
    reference = parse_timestamp(employer.get("last_relevant_at") or employer.get("first_seen_at"))
    if reference is None or now - reference < timedelta(days=polling["cold_after_days_without_relevant_jobs"]):
        return False
    last_fetch = parse_timestamp(employer.get("last_fetch_at"))
    return last_fetch is not None and now - last_fetch < timedelta(minutes=interval)


def make_fetcher(config, hosts):
    if list(hosts) == workday_adapter.HOSTS:          # sitemap XML / HTML pages, not JSON
        kwargs = {**fetch_kwargs(config), "retries": 0}  # never retry: a 429 pauses that server group
        return partial(fetch_bytes, allowed_hosts=hosts, accept="text/html,application/xml", **kwargs)
    return partial(fetch_json, allowed_hosts=hosts, **fetch_kwargs(config))


def discover_all(config, bot_state, fetch_factory=None, email_discover=None):
    """Return (jobs, report). report[source] = {status, discovered, errors, ...}."""
    fetch_factory = fetch_factory or (lambda hosts: make_fetcher(config, hosts))
    workday_adapter.reset_run()
    sources = config["sources"]
    jobs, report = [], {}

    for name in SOURCE_ORDER:
        cfg = sources.get(name, {})
        entry = _health_entry(bot_state, name)
        if not cfg.get("enabled", False):
            entry.update({"status": "DISABLED"})
            report[name] = {"status": "DISABLED", "discovered": 0, "errors": []}
            continue

        found, errors, status = [], [], "OK"
        if name in ATS_ADAPTERS:
            adapter, key = ATS_ADAPTERS[name]
            companies = cfg.get(key, [])
            if name == "workday":
                companies = workday_adapter.rotate(companies, bot_state, cfg.get("sites_per_run", 5))
            fetch = fetch_factory(adapter.HOSTS)
            ok, ok_companies, cold = 0, [], []
            employers = bot_state.setdefault("employers", {})
            now = now_utc()
            for company in companies:
                employer = employers.setdefault(f"{name}:{company}", {"first_seen_at": now.isoformat()})
                if _is_cold(employer, config, now):
                    cold.append(company)
                    continue
                employer["last_fetch_at"] = now.isoformat()
                try:
                    listings = adapter.list_jobs(company, fetch)
                except (FetchError, ValueError, KeyError, TypeError, workday_adapter.Throttled) as exc:
                    errors.append(f"{company}: {str(exc)[:160]}")
                    employer["last_error"] = str(exc)[:160]
                    employer["last_error_at"] = now.isoformat()
                    employer["consecutive_failures"] = employer.get("consecutive_failures", 0) + 1
                    continue
                found.extend(listings)
                ok += 1
                ok_companies.append(company)
                relevant = _relevant_india_count(listings, config)
                employer.update({"last_success_at": now.isoformat(), "listings": len(listings),
                                 "india_relevant": relevant, "consecutive_failures": 0})
                if relevant:
                    employer["last_relevant_at"] = now.isoformat()
            if not companies:
                status = "NOT_CONFIGURED"
            elif ok == 0 and not cold:
                status = "FAILED"
            elif ok == 0:
                status = "OK" if not errors else "FAILED"
            elif errors:
                status = "PARTIAL"
            if name == "workday" and status == "FAILED" and all("429" in e for e in errors):
                status = "RATE_LIMITED"       # the sites asked us to slow down: not a fault, no alert
            report[name] = {"status": status, "discovered": len(found), "errors": errors,
                            "companies_ok": ok, "companies_failed": len(errors),
                            "ok_companies": ok_companies, "cold_skipped": len(cold)}
        elif name == "email_alerts":
            try:
                found, diag = (email_discover or email_alerts_adapter.discover)(config, bot_state)
                status = diag.get("status", "OK")
                report[name] = {"status": status, "discovered": len(found), "errors": [], **diag}
            except Exception as exc:  # IMAP/auth/network errors are source failures, not crashes
                status = "FAILED"
                errors.append(f"{type(exc).__name__}: {str(exc)[:160]}")
                report[name] = {"status": status, "discovered": 0, "errors": errors}
        if status != "NOT_CONFIGURED":
            _record(entry, status, len(found), errors)
        else:
            entry.update({"status": status, "detail": report[name].get("detail", "")})
        for job in found:
            job["source_key"] = name
        jobs.extend(found)

    return jobs, report


def fetch_details(job, config, fetch_factory=None):
    """Load the full description for a job whose listing call omitted it."""
    if job.get("details_loaded"):
        return job
    name = job.get("source_key")
    if name not in ATS_ADAPTERS:
        return job
    adapter = ATS_ADAPTERS[name][0]
    fetch = (fetch_factory or (lambda hosts: make_fetcher(config, hosts)))(adapter.HOSTS)
    return adapter.fetch_details(job, fetch)
