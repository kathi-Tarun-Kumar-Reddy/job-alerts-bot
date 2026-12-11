"""Diagnostic: validate every configured employer board and the email-alert inbox.

For each board: the public API responds, the response matches the expected
schema, and how many listings are in India and relevant for your job types.
Prints a table; never writes state, never sends messages.

  python -m jobbot.validate_boards                  # employer boards
  python -m jobbot.validate_boards --email          # also check IMAP login + alert count (read-only)
  python -m jobbot.validate_boards --candidates gh:acme,lv:foo   # vet new boards before adding them
  python -m jobbot.validate_boards --strict         # exit 1 if any board failed or has no India jobs
"""
import argparse
import os
import sys

from jobbot.core.config_loader import load_config
from jobbot.matching.job_filters import role_allowed
from jobbot.matching.location_utils import ELIGIBLE_STATUSES, classify_location
from jobbot.sources.source_discovery import ATS_ADAPTERS, make_fetcher

PREFIX = {"gh": "greenhouse", "lv": "lever", "sr": "smartrecruiters", "ash": "ashby", "wd": "workday"}


def check_board(source, company, config, fetch_factory=None):
    adapter, _ = ATS_ADAPTERS[source]
    fetch = (fetch_factory or (lambda hosts: make_fetcher(config, hosts)))(adapter.HOSTS)
    try:
        listings = adapter.list_jobs(company, fetch)
    except Exception as exc:
        return {"source": source, "company": company, "verdict": "FAILED", "error": str(exc)[:120]}
    for job in listings:
        missing = [f for f in ("id", "title", "url") if not job.get(f)]
        if missing:
            return {"source": source, "company": company, "verdict": "SCHEMA",
                    "error": f"listing without {missing}"}
    india = [j for j in listings if classify_location(j.get("location", ""))["status"] in ELIGIBLE_STATUSES]
    relevant = [j for j in india if role_allowed(j, config)]
    verdict = "OK" if relevant else ("NO_RELEVANT_NOW" if india else "NO_INDIA_JOBS")
    return {"source": source, "company": company, "verdict": verdict, "listings": len(listings),
            "india": len(india), "relevant": len(relevant),
            "examples": [j["title"][:50] for j in relevant[:2]]}


def configured_boards(config):
    for source, (_, key) in ATS_ADAPTERS.items():
        for company in config["sources"][source].get(key, []):
            yield source, company


def check_email(config):
    from jobbot.sources import email_alerts_adapter
    if not os.getenv("IMAP_USER") or not os.getenv("IMAP_PASSWORD"):
        return "NOT_CONFIGURED (IMAP_USER / IMAP_PASSWORD not set)"
    probe_state = {}
    cfg = dict(config)
    cfg["sources"] = dict(config["sources"])
    cfg["sources"]["email_alerts"] = dict(config["sources"]["email_alerts"], max_messages_per_run=5)
    try:
        jobs, diag = email_alerts_adapter.discover(cfg, probe_state)
    except Exception as exc:
        return f"FAILED: {exc}"
    return f"OK: {diag.get('messages', 0)} alert email(s) read (read-only), {len(jobs)} job link(s) parsed"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", action="store_true")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--candidates", default="", help="comma list like gh:acme,lv:foo,sr:bar,ash:baz")
    args = parser.parse_args(argv)
    config = load_config(allow_unknown_experience=True)
    boards = list(configured_boards(config))
    if args.candidates:
        boards = []
        for item in args.candidates.split(","):
            prefix, _, company = item.partition(":")
            if prefix in PREFIX and company:
                boards.append((PREFIX[prefix], company.strip()))
            else:
                print(f"Ignored candidate {item!r}: use one of {', '.join(p + ':name' for p in PREFIX)}")
    results = [check_board(s, c, config) for s, c in boards]
    print(f"{'source':16} {'company':16} {'verdict':16} {'listings':>8} {'india':>6} {'relevant':>8}  examples / error")
    for r in results:
        detail = r.get("error") or "; ".join(r.get("examples", []))
        print(f"{r['source']:16} {r['company']:16} {r['verdict']:16} {r.get('listings', '-'):>8} "
              f"{r.get('india', '-'):>6} {r.get('relevant', '-'):>8}  {detail}")
    bad = [r for r in results if r["verdict"] in ("FAILED", "SCHEMA", "NO_INDIA_JOBS")]
    print(f"\nBoards: {len(results)} | relevant now: {sum(1 for r in results if r['verdict'] == 'OK')} | "
          f"problems: {len(bad)}")
    if args.email:
        print("Email alerts:", check_email(config))
    return 1 if args.strict and bad else 0


if __name__ == "__main__":
    sys.exit(main())
