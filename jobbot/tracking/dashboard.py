"""DASHBOARD.md: a private, read-only overview of the job search, committed to the
repository by the scheduled pipeline and readable on github.com or the GitHub app.

It is rewritten only when its content changes, so quiet hours cause no commit.
The bot never applies anywhere: statuses here are the ones you set in Telegram.
"""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobbot.tracking import application_tracker as tracker
from jobbot.core import state_store
from jobbot.matching.freshness import age_hours, parse_timestamp
from jobbot.telegram.telegram_notifier import job_key

IST = timezone(timedelta(hours=5, minutes=30))
STAMP_PREFIX = "_Last change: "
LOCATION_ORDER = {"PREFERRED_CITY": 0, "INDIA_CITY": 1, "INDIA": 1, "REMOTE_INDIA": 2}
PRIORITY_ORDER = {"HIGH": 0, "GOOD_MATCH": 1, "REVIEW": 2}
TRACKED = [tracker.INTERVIEW, tracker.OFFER, tracker.APPLIED, tracker.APPLY_CLICKED, tracker.SAVED,
           tracker.INTERESTED, tracker.REJECTED]
STATUS_ICON = {tracker.INTERVIEW: "🗓️", tracker.OFFER: "🎉", tracker.APPLIED: "✅", tracker.APPLY_CLICKED: "🚀",
               tracker.SAVED: "⭐", tracker.INTERESTED: "👀", tracker.REJECTED: "✖️"}


def dashboard_path():
    return Path(os.getenv("DASHBOARD_FILE", "DASHBOARD.md"))


def _cell(value, limit=60):
    text = " ".join(str(value or "").split()).replace("|", "/")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _day(value):
    parsed = parse_timestamp(value)
    return parsed.astimezone(IST).strftime("%d %b") if parsed else "?"


def _link(record):
    url = record.get("apply_url") or record.get("url") or ""
    return f"[Apply]({url})" if url.startswith("https://") else "–"


def _key(job_id, record):
    return f"`{record.get('callback_key') or job_key(job_id)}`"


def _updated(record):
    history = record.get("history") or []
    return (history[-1].get("at") if history else None) or record.get("applied_at") or record.get("saved_at")


def _score(record):
    try:
        return f"{float(record.get('match_score') or record.get('score') or 0):.0f}"
    except (TypeError, ValueError):
        return "?"


def build_dashboard(state, apps, bot_state, max_age_days=15, limit=40, now=None):
    """Markdown body (without the 'last change' stamp, so it is stable between runs)."""
    now = now or datetime.now(timezone.utc)
    rows = []
    for job_id, record in state.items():
        view = state_store.merged(record, (apps or {}).get(job_id))
        rows.append((job_id, view, tracker.effective_status(view)))

    lines = ["# 📊 Job alerts: dashboard", "",
             "Private overview, updated automatically by the hourly job search. "
             "Change a status from Telegram with the buttons or `/status <key> <STATUS>` "
             "(INTERESTED, SAVED, APPLY_CLICKED, APPLIED, INTERVIEW, REJECTED, OFFER, NOT_SUITABLE).", ""]

    counts = {s: sum(1 for _, _, st in rows if st == s) for s in TRACKED}
    lines += ["## Summary", "",
              "| Saved | Apply clicked | Applied | Interview | Offer | Rejected |",
              "|---|---|---|---|---|---|",
              f"| {counts[tracker.SAVED]} | {counts[tracker.APPLY_CLICKED]} | {counts[tracker.APPLIED]} | "
              f"{counts[tracker.INTERVIEW]} | {counts[tracker.OFFER]} | {counts[tracker.REJECTED]} |", ""]

    mine = [(j, v, s) for j, v, s in rows if s in TRACKED]
    oldest = datetime(2000, 1, 1, tzinfo=timezone.utc)
    mine.sort(key=lambda r: (TRACKED.index(r[2]), -(parse_timestamp(_updated(r[1])) or oldest).timestamp()))
    lines += [f"## My applications ({len(mine)})", ""]
    if mine:
        lines += ["| Status | Company | Role | Location | Match | Updated | Link | Key |", "|---|---|---|---|---|---|---|---|"]
        for job_id, v, status in mine:
            walk = " 🚶" if v.get("walk_in") else ""
            lines.append(f"| {STATUS_ICON.get(status, '')} {status}{walk} | {_cell(v.get('company'), 25)} | "
                         f"{_cell(v.get('title'))} | {_cell(v.get('location'), 30)} | {_score(v)} | "
                         f"{_day(_updated(v))} | {_link(v)} | {_key(job_id, v)} |")
    else:
        lines.append("_Nothing yet: tap ⭐ SAVE JOB or ✅ MARK AS APPLIED on an alert._")
    lines.append("")

    def open_match(v, status):
        hours = age_hours(v.get("posted_at"))
        return (status == tracker.NEW and v.get("priority") in PRIORITY_ORDER
                and v.get("listing_status") != "REMOVED"
                and hours is not None and hours <= max_age_days * 24)

    top = [(j, v) for j, v, s in rows if open_match(v, s)]
    top.sort(key=lambda r: (PRIORITY_ORDER[r[1]["priority"]], LOCATION_ORDER.get(r[1].get("location_status"), 3),
                            -(parse_timestamp(r[1].get("posted_at")).timestamp()), -float(r[1].get("match_score") or 0)))
    lines += [f"## Open matches, posted in the last {max_age_days} days ({len(top)})", "",
              "Not yet saved, applied or dismissed. Best first: priority, then your city, then newest.", ""]
    if top:
        lines += ["| Priority | Company | Role | Location | Match | Posted | Link | Key |", "|---|---|---|---|---|---|---|---|"]
        for job_id, v in top[:limit]:
            lines.append(f"| {v['priority']} | {_cell(v.get('company'), 25)} | {_cell(v.get('title'))} | "
                         f"{_cell(v.get('location'), 30)} | {_score(v)} | {_day(v.get('posted_at'))} | "
                         f"{_link(v)} | {_key(job_id, v)} |")
        if len(top) > limit:
            lines.append(f"\n_…and {len(top) - limit} more._")
    else:
        lines.append("_No open matches right now._")
    lines.append("")

    walks = [(j, v) for j, v, s in rows if v.get("walk_in") and s not in (tracker.NOT_SUITABLE, tracker.REMOVED)]
    walks.sort(key=lambda r: (r[1].get("location_status") != "PREFERRED_CITY", r[1].get("discovered_at") or ""))
    lines += [f"## Walk-in drives ({len(walks)})", "",
              "Your city first. Details are quoted from the posting. Track them with the same buttons "
              "(⭐ Save, ✅ Applied = attended) or /status.", ""]
    if walks:
        lines += ["| Status | Company | Role | Location | Walk-in details | Link | Key |",
                  "|---|---|---|---|---|---|---|"]
        for job_id, v in walks[:limit]:
            status = tracker.effective_status(v)
            lines.append(f"| {STATUS_ICON.get(status, '')} {status} | {_cell(v.get('company'), 25)} | "
                         f"{_cell(v.get('title'))} | {_cell(v.get('location'), 30)} | "
                         f"{_cell(v.get('walk_in_details') or 'see posting', 90)} | {_link(v)} | {_key(job_id, v)} |")
    else:
        lines.append("_No walk-in drives found yet. They mostly come from Naukri walk-in alert emails._")
    lines.append("")

    health = bot_state.get("source_health", {})
    shown = {k: v for k, v in health.items() if v.get("status") not in ("DISABLED",)}
    lines += ["## Job sources", ""]
    if shown:
        lines += ["| Source | Status | Last success |", "|---|---|---|"]
        for name in sorted(shown):
            entry = shown[name]
            lines.append(f"| {name} | {entry.get('status', '?')} | {_day(entry.get('last_success_at'))} |")
    else:
        lines.append("_No source data yet._")
    lines.append("")
    return "\n".join(lines)


def write_dashboard(state, apps, bot_state, config, path=None, now=None):
    """Write DASHBOARD.md if its content changed. Returns True when written."""
    path = Path(path or dashboard_path())
    now = now or datetime.now(timezone.utc)
    body = build_dashboard(state, apps, bot_state, config["freshness"]["max_age_days_to_notify"], now=now)
    if path.exists():
        old_body = path.read_text(encoding="utf-8").split("\n" + STAMP_PREFIX)[0]
        if old_body.strip() == body.strip():
            return False
    stamp = f"{STAMP_PREFIX}{now.astimezone(IST).strftime('%d %b %Y, %I:%M %p IST')}_"
    path.write_text(body.rstrip() + "\n\n" + stamp + "\n", encoding="utf-8", newline="\n")
    return True
