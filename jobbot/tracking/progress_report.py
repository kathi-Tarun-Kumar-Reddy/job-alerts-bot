"""Fortnightly progress report sent to Telegram.

Covers the last `interval_days` (default 14): what the bot found, what you did with
it, what is still waiting, walk-ins, which companies are hiring for your profile and
which skills your best matches ask for that your profile lacks. Built only from
state_v2.json / applications.json; nothing is estimated or invented.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone

from jobbot.tracking import application_tracker as tracker
from jobbot.core import state_store
from jobbot.matching.freshness import age_hours, parse_timestamp
from jobbot.telegram.telegram_notifier import esc, job_key

IST = timezone(timedelta(hours=5, minutes=30))
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def report_due(bot_state, config, now=None):
    cfg = config["reports"]["fortnightly"]
    if not cfg["enabled"]:
        return False
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    if local.strftime("%A") != cfg["weekday"] or local.hour < cfg["hour_ist"]:
        return False
    last = bot_state.get("last_progress_report_date")
    if not last:
        return True
    try:
        last_day = datetime.fromisoformat(last).date()
    except ValueError:
        return True
    return (local.date() - last_day).days >= cfg["interval_days"]


def _in_window(value, start):
    parsed = parse_timestamp(value)
    return parsed is not None and parsed >= start


def _events(view, start):
    """Statuses you set during the window (from each job's history)."""
    return [h.get("status") for h in view.get("history") or [] if _in_window(h.get("at"), start)]


def build_report(state, apps, config, now=None):
    now = now or datetime.now(timezone.utc)
    days = config["reports"]["fortnightly"]["interval_days"]
    start = now - timedelta(days=days)
    views = {j: state_store.merged(r, (apps or {}).get(j)) for j, r in state.items()}

    found = [v for v in views.values() if _in_window(v.get("discovered_at"), start)]
    alerted = [v for v in views.values() if _in_window(v.get("notified_at"), start)]
    kinds = Counter(v.get("notification_kind") or "STANDARD" for v in alerted)
    bands = Counter(v.get("priority") for v in found)
    events = Counter(s for v in views.values() for s in _events(v, start))
    walk_ins = [v for v in found if v.get("walk_in")]

    def waiting(v):
        hours = age_hours(v.get("posted_at"))
        return (tracker.effective_status(v) == tracker.NEW and v.get("priority") in ("HIGH", "GOOD_MATCH")
                and v.get("listing_status") != "REMOVED"
                and hours is not None and hours <= config["freshness"]["max_age_days_to_notify"] * 24)
    open_jobs = sorted(((j, v) for j, v in views.items() if waiting(v)),
                       key=lambda item: (item[1].get("priority") != "HIGH",
                                         item[1].get("location_status") != "PREFERRED_CITY",
                                         -float(item[1].get("match_score") or 0)))
    companies = Counter(v.get("company") for v in found if v.get("priority") in ("HIGH", "GOOD_MATCH"))
    strong = [v for v in found if v.get("priority") in ("HIGH", "GOOD_MATCH")]
    missing = Counter(s for v in strong for s in v.get("missing_skills") or [])

    applied = events[tracker.APPLIED]
    interviews = events[tracker.INTERVIEW]
    lines = [
        "<b>📈 Fortnightly job report</b>",
        f"{start.astimezone(IST).strftime('%d %b')} – {now.astimezone(IST).strftime('%d %b %Y')}",
        "",
        "<b>What the bot found</b>",
        f"New matching jobs scored: {len(found)} (🔥 HIGH {bands['HIGH']} · ✅ GOOD {bands['GOOD_MATCH']} · "
        f"🔎 REVIEW {bands['REVIEW']})",
        f"Alerts sent: {len(alerted)} (🚨 urgent {kinds['URGENT']} · 🚶 walk-in {kinds['WALK_IN']})",
        f"Walk-in drives found: {len(walk_ins)} "
        f"({config['locations']['preferred_city'] or 'your city'} "
        f"{sum(1 for v in walk_ins if v.get('location_status') == 'PREFERRED_CITY')})",
        "",
        "<b>What you did</b>",
        f"⭐ Saved {events[tracker.SAVED]} · 🚀 Apply clicked {events[tracker.APPLY_CLICKED]} · "
        f"✅ Applied {applied}",
        f"🗓️ Interviews {interviews} · 🎉 Offers {events[tracker.OFFER]} · ✖️ Rejected {events[tracker.REJECTED]}",
    ]
    if applied:
        lines.append(f"Interview rate: {interviews}/{applied} applications")

    lines += ["", f"<b>Still waiting for you</b> ({len(open_jobs)} strong matches not yet acted on)"]
    for job_id, v in open_jobs[:5]:
        lines.append(f"• {esc(v.get('priority'))} {float(v.get('match_score') or 0):.0f}% – "
                     f"{esc(v.get('title'))} @ {esc(v.get('company'))} ({esc(v.get('location') or '?')}) "
                     f"<code>{v.get('callback_key') or job_key(job_id)}</code>")
    if not open_jobs:
        lines.append("• Nothing waiting. Nice.")

    if companies:
        lines += ["", "<b>Companies hiring for your profile</b>",
                  ", ".join(f"{esc(c)} ({n})" for c, n in companies.most_common(6))]
    if missing:
        lines += ["", "<b>Skills your strong matches ask for that your profile lacks</b>",
                  ", ".join(f"{esc(s)} ({n})" for s, n in missing.most_common(6)),
                  "If you have used any of these, add them to your resume; otherwise they are "
                  "the best skills to learn next."]

    tips = []
    if open_jobs and not applied:
        tips.append(f"Apply to the top {min(3, len(open_jobs))} waiting matches this week: early applicants get the calls.")
    if applied >= 5 and not interviews:
        tips.append("Several applications but no interviews yet: refresh your resume headline and re-upload on Naukri.")
    if not found:
        tips.append("No new matches: check /status for failing sources and that your email alerts are set up.")
    if tips:
        lines += ["", "<b>Suggestions</b>"] + [f"• {esc(t)}" for t in tips]
    lines += ["", "Full list: DASHBOARD.md in your repository."]
    return "\n".join(lines)
