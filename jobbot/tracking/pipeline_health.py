"""Source-failure incidents, the daily Telegram summary and the health report.

Incidents are de-duplicated: one alert when a source starts failing (after two
consecutive failed runs), a reminder at most every incident_alert_cooldown_hours,
and one recovery message. The daily summary is sent once per IST day after the
configured hour. health.json (a compact snapshot for /status when the Actions cache is lost)
is rewritten only when a source status changes or every 6 hours, so it does not
cause a commit every run.
"""
import argparse
import logging
from datetime import datetime, timedelta, timezone

from jobbot.tracking import application_tracker as tracker
from jobbot.core import state_store
from jobbot.core.config_loader import load_config
from jobbot.matching.freshness import iso_now, parse_timestamp
from jobbot.matching.role_presets import alert_keywords
from jobbot.telegram.telegram_notifier import TelegramClient, TelegramError, esc, format_time

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("pipeline-health")

IST = timezone(timedelta(hours=5, minutes=30))
FAILURE_RUNS_BEFORE_ALERT = 2
SNAPSHOT_REFRESH = timedelta(hours=6)


def _ist_day(value):
    parsed = parse_timestamp(value)
    return parsed.astimezone(IST).date().isoformat() if parsed else None


def incident_messages(bot_state, config, now=None):
    """Update incident records; return the alert texts that must be sent."""
    now = now or datetime.now(timezone.utc)
    cooldown = timedelta(hours=config["notifications"]["incident_alert_cooldown_hours"])
    incidents = bot_state.setdefault("incidents", {})
    messages = []
    for source, entry in bot_state.get("source_health", {}).items():
        open_incident = incidents.get(source)
        failing = entry.get("status") == "FAILED" and entry.get("consecutive_failures", 0) >= FAILURE_RUNS_BEFORE_ALERT
        if failing:
            if open_incident is None:
                incidents[source] = {"opened_at": now.isoformat(), "alerted_at": now.isoformat(), "alerts": 1}
                messages.append(f"⚠️ <b>Discovery source failing: {esc(source)}</b>\n"
                                f"Failed {entry.get('consecutive_failures')} runs in a row.\n"
                                f"Last error: {esc(entry.get('last_error', 'unknown'))}\n"
                                f"Other sources keep running. You will get one reminder every "
                                f"{config['notifications']['incident_alert_cooldown_hours']} h until it recovers.")
            else:
                last = parse_timestamp(open_incident.get("alerted_at")) or now
                if now - last >= cooldown:
                    open_incident["alerted_at"] = now.isoformat()
                    open_incident["alerts"] = open_incident.get("alerts", 1) + 1
                    messages.append(f"⏰ <b>Still failing: {esc(source)}</b> since "
                                    f"{esc(open_incident.get('opened_at', '?')[:16])} UTC\n"
                                    f"Last error: {esc(entry.get('last_error', 'unknown'))}")
        elif open_incident is not None and entry.get("status") in ("OK", "PARTIAL", "DISABLED", "NOT_CONFIGURED"):
            incidents.pop(source)
            messages.append(f"✅ <b>Recovered: {esc(source)}</b> (status {esc(entry.get('status'))})")
    return messages


def summary_due(bot_state, config, now=None):
    cfg = config["notifications"]["daily_summary"]
    if not cfg["enabled"]:
        return False
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    return local.hour >= cfg["hour_ist"] and bot_state.get("last_summary_date") != local.date().isoformat()


def _merged_records(state, apps):
    return [state_store.merged(r, (apps or {}).get(j)) for j, r in state.items()]


def build_summary(state, bot_state, now=None, apps=None):
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    day = local.date().isoformat()
    daily = bot_state.get("daily", {}).get(day, {})
    records = _merged_records(state, apps)
    new_today = [r for r in records if _ist_day(r.get("discovered_at")) == day]
    notified_today = [r for r in records if _ist_day(r.get("notified_at")) == day]

    def count(p):
        return sum(1 for r in new_today if r.get("priority") == p)

    saved = sum(1 for r in records if r.get("saved") or r.get("status") == tracker.SAVED)
    applied_today = sum(1 for r in records if _ist_day(r.get("applied_at")) == day)
    applied_total = sum(1 for r in records if tracker.effective_status(r) in tracker.APPLIED_FAMILY)
    urgent_today = sum(1 for r in notified_today if r.get("notification_kind") == "URGENT")
    health = bot_state.get("source_health", {})
    lines = [
        f"<b>📅 Daily job summary – {local.strftime('%d %b %Y')}</b>",
        f"Listings checked today: {daily.get('discovered', 0)} across {daily.get('runs', 0)} runs",
        f"Newly scored jobs: {len(new_today)}",
        f"🚨 Urgent alerts: {urgent_today}",
        f"🔥 High priority: {count('HIGH')}",
        f"✅ Good matches: {count('GOOD_MATCH')}",
        f"🔎 Review: {count('REVIEW')}",
        f"📨 Jobs alerted: {len(notified_today)}",
        f"⭐ Saved jobs: {saved}",
        f"📝 Marked applied today: {applied_today} (total {applied_total})",
        f"❗ Source failures today: {daily.get('source_failures', 0)}",
        "",
        "<b>Pipeline health</b>",
    ]
    for name, entry in sorted(health.items()):
        if entry.get("status") == "DISABLED":
            continue
        lines.append(f"• {esc(name)}: {esc(entry.get('status', '?'))}, last success "
                     f"{esc((entry.get('last_success_at') or 'never')[:16])}")
    pending = sum(1 for r in state.values() if r.get("ai_status") == "NOTIFICATION_PENDING")
    if pending:
        lines.append(f"• Notifications waiting for retry: {pending}")
    return "\n".join(lines)


def snapshot(state, bot_state, now=None):
    """Compact health data (no job details, no secrets) for health.json."""
    now = now or datetime.now(timezone.utc)
    day = now.astimezone(IST).date().isoformat()
    agent = bot_state.get("last_agent_run", {})
    return {
        "last_run_success_at": bot_state.get("last_run_success_at"),
        "last_discovery_at": bot_state.get("last_discovery_at"),
        "last_state_commit_at": bot_state.get("last_state_commit_at"),
        "sources": {name: {k: entry.get(k) for k in ("status", "last_success_at", "last_error",
                                                       "discovered", "valid", "consecutive_failures")}
                    for name, entry in bot_state.get("source_health", {}).items()},
        "today": bot_state.get("daily", {}).get(day, {}),
        "last_agent_run": agent,
        "agent_totals": bot_state.get("agent_totals", {}),
        "pending_notifications": sum(1 for r in state.values() if r.get("ai_status") == "NOTIFICATION_PENDING"),
        "generated_at": now.isoformat(),
    }


def snapshot_needs_write(previous, current, now=None):
    if not previous:
        return True
    statuses = lambda snap: {k: v.get("status") for k, v in (snap.get("sources") or {}).items()}
    if statuses(previous) != statuses(current):
        return True
    if (previous.get("last_agent_run") or {}).get("model") != (current.get("last_agent_run") or {}).get("model"):
        return True
    generated = parse_timestamp(previous.get("generated_at"))
    return generated is None or (now or datetime.now(timezone.utc)) - generated >= SNAPSHOT_REFRESH


def build_health_report(state, apps, bot_state, health_file=None):
    """Operational health for /status. Uses live bot_state when available
    and the committed health.json otherwise (Actions cache lost)."""
    snap = snapshot(state, bot_state) if bot_state.get("source_health") else (health_file or {})
    records = _merged_records(state, apps)
    agent = snap.get("last_agent_run") or {}
    totals = snap.get("agent_totals") or {}
    today = snap.get("today") or {}
    high = sum(1 for r in records if r.get("priority") == "HIGH")
    good = sum(1 for r in records if r.get("priority") == "GOOD_MATCH")
    urgent = sum(1 for r in records if r.get("notification_kind") == "URGENT" and r.get("notified"))
    lines = [
        "<b>🩺 Pipeline health</b>",
        f"Last successful run: {format_time(snap.get('last_run_success_at'))}",
        f"Last discovery: {format_time(snap.get('last_discovery_at'))}",
        f"Last state commit: {format_time(snap.get('last_state_commit_at'))}",
        f"AI model: {esc(agent.get('model', 'unknown (no scoring run recorded)'))}"
        + (f" – last error: {esc(agent['error'])}" if agent.get("error") else ""),
        "",
        f"Listings checked today: {today.get('discovered', 0)} · eligible: {today.get('eligible', 0)}",
        f"Tracked HIGH: {high} · GOOD_MATCH: {good} · urgent alerts sent: {urgent}",
        f"Telegram delivery failures (total): {totals.get('telegram_failures', 0)}",
        f"Pending notifications: {sum(1 for r in state.values() if r.get('ai_status') == 'NOTIFICATION_PENDING')}",
        "",
        "<b>Sources</b>",
    ]
    for name, entry in sorted((snap.get("sources") or {}).items()):
        if entry.get("status") == "DISABLED":
            continue
        line = (f"• {esc(name)}: {esc(entry.get('status', '?'))} · last success "
                f"{format_time(entry.get('last_success_at'))} · found {entry.get('discovered') or 0}, "
                f"eligible {entry.get('valid') or 0}")
        if entry.get("status") in ("FAILED", "PARTIAL") and entry.get("last_error"):
            line += f"\n   ⚠️ {esc(str(entry['last_error'])[:120])}"
        lines.append(line)
    if not snap.get("sources"):
        lines.append("• No source data yet")
    if not bot_state.get("source_health") and snap.get("generated_at"):
        lines.append(f"\n(snapshot from {format_time(snap.get('generated_at'))})")
    return "\n".join(lines)


def _load_profile():
    from jobbot.core import settings as user_settings
    return state_store.load_json(user_settings.PROFILE_FILE, {})


def naukri_reminder(bot_state, config, now=None, state=None, profile=None):
    """(text, keyboard) once a day at/after hour_ist, else None. The bot never logs in to
    Naukri: this only reminds you to refresh the profile yourself, with one tip a day on
    what helps recruiters find you (see naukri_tips)."""
    cfg = config["reminders"]["naukri_refresh"]
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    if not cfg["enabled"] or local.hour < cfg["hour_ist"] \
            or bot_state.get("last_naukri_reminder_date") == local.date().isoformat():
        return None
    resume_day = local.strftime("%A") == cfg["resume_upload_weekday"]
    from jobbot.tracking import naukri_tips
    profile = _load_profile() if profile is None else profile
    title, body, source = naukri_tips.tip_of_the_day(profile, state or {}, config["locations"].get("preferred_city"),
                                                     now)
    lines = ["<b>⏰ Your Naukri morning routine (about 5 minutes)</b>",
             "<i>From your own job bot. Don't use Naukri? Set naukri_reminder: no in config/my_settings.yml.</i>",
             "",
             "1. Open your Naukri profile (button below).",
             "2. Edit any field, for example your resume headline, and <b>Save</b>.",
             "   That updates <i>Profile last updated</i> to today.",
             "3. Reply to any recruiter messages from yesterday.",
             "", f"💡 <b>Naukri tip of the day: {esc(title)}</b>", esc(body),
             f'<a href="{esc(source)}">Source</a>']
    if resume_day:
        lines += ["", f"📄 <b>It's {local.strftime('%A')}: re-upload your latest resume</b> "
                      "(Quick links → Resume → Update)."]
    email = bot_state.get("source_health", {}).get("email_alerts", {}).get("status")
    last_tip = bot_state.get("last_email_tip_date")
    tip_due = not last_tip or (local.date() - datetime.fromisoformat(last_tip).date()).days >= 7
    if email in (None, "NOT_CONFIGURED") and tip_due:
        bot_state["last_email_tip_date"] = local.date().isoformat()
        mine = config.get("settings") or {}
        roles = alert_keywords(mine.get("job_types") or ["devops_cloud"])
        city = config["locations"]["preferred_city"] or "your city"
        lines += ["", "📧 <b>Optional: get Naukri and LinkedIn jobs too</b> (this tip repeats weekly until done):",
                  f"1. Naukri: create job alerts for {esc(roles)} in {esc(city)}, email delivery, "
                  "plus a <b>walk-in</b> job alert.",
                  f"2. LinkedIn: Jobs → search the same roles in {esc(city)} → Set alert → email.",
                  "3. Gmail: Google Account → Security → 2-Step Verification → App passwords → create one.",
                  "4. GitHub → Settings → Secrets → Actions: add <code>IMAP_USER</code> (your Gmail address) "
                  "and <code>IMAP_PASSWORD</code> (the app password)."]
    keyboard = {"inline_keyboard": [[{"text": "🔄 Open Naukri profile", "url": cfg["profile_url"]}]]}
    return "\n".join(lines), keyboard


ACTIVE_SLOTS_IST = set(range(7, 24)) | {0}      # hourly runs at hh:30 IST, 07:30 ... 00:30


def missed_runs(last_success, now):
    """Hourly slots (hh:30 IST, active hours) that passed between the last successful run and now."""
    if not last_success:
        return 0
    slot = last_success.astimezone(IST).replace(minute=30, second=0, microsecond=0) + timedelta(hours=1)
    count = 0
    while slot < now - timedelta(minutes=45):
        if slot.hour in ACTIVE_SLOTS_IST:
            count += 1
        slot += timedelta(hours=1)
    return count


def missed_runs_message(bot_state, now=None):
    """Warn once when GitHub skipped two or more hourly runs (its scheduler can drop runs)."""
    now = now or datetime.now(timezone.utc)
    last = parse_timestamp(bot_state.get("last_run_success_at"))
    count = missed_runs(last, now)
    if count < 2:
        return None
    return ("<b>⚠️ Hourly runs were skipped</b>\n"
            f"No run between {esc(format_time(bot_state.get('last_run_success_at')))} and now: "
            f"{count} hourly checks were missed, so some alerts may arrive late.\n"
            "GitHub's own scheduler sometimes drops runs. The backup timer in SETUP_GUIDE.md "
            "(<i>Never miss a run</i>) prevents this.")


def run(config, state, bot_state, client, dry_run, now=None, apps=None):
    sent = [(m, None) for m in incident_messages(bot_state, config, now)]
    today = (now or datetime.now(timezone.utc)).astimezone(IST).date().isoformat()
    if summary_due(bot_state, config, now):
        sent.append((build_summary(state, bot_state, now, apps), None))
        bot_state["last_summary_date"] = today
    from jobbot.tracking import progress_report
    if progress_report.report_due(bot_state, config, now):
        sent.append((progress_report.build_report(state, apps, config, now), None))
        bot_state["last_progress_report_date"] = today
    missed = missed_runs_message(bot_state, now)
    if missed:
        sent.append((missed, None))
    reminder = naukri_reminder(bot_state, config, now, state=state)
    if reminder:
        sent.append(reminder)
        bot_state["last_naukri_reminder_date"] = today
    for message, keyboard in sent:
        if dry_run or not client.configured:
            log.info("Would send:\n%s", message)
            continue
        try:
            client.send_message(message, reply_markup=keyboard, parse_mode="HTML")
        except TelegramError as exc:
            log.error("Health message failed: %s", exc)
    return [m for m, _ in sent]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", action="store_true", help="print the health report and exit")
    parser.add_argument("--run-succeeded", action="store_true", help="record a successful pipeline run")
    args = parser.parse_args(argv)
    config = load_config()
    dry_run = bool(config.get("dry_run"))
    state_file, bot_file, apps_file, health_file = (state_store.state_path(), state_store.bot_state_path(),
                                                    state_store.applications_path(), state_store.health_path())
    state_store.assert_dry_run_isolated(dry_run, state_file, bot_file, apps_file, health_file)
    state = state_store.load_state(state_file)
    bot_state = state_store.load_bot_state(bot_file)
    apps = state_store.load_applications(apps_file) if apps_file.exists() else {}
    if args.report:
        print(build_health_report(state, apps, bot_state, state_store.load_json(health_file, {})))
        return
    sent = run(config, state, bot_state, TelegramClient(), dry_run, apps=apps)
    bot_state["last_health_check_at"] = iso_now()
    if args.run_succeeded:
        bot_state["last_run_success_at"] = iso_now()
    if not dry_run:
        state_store.save_bot_state(bot_state, bot_file)
        current = snapshot(state, bot_state)
        if snapshot_needs_write(state_store.load_json(health_file, {}), current):
            state_store.atomic_write_json(health_file, current)
        try:
            from jobbot.tracking import dashboard
            if dashboard.write_dashboard(state, apps, bot_state, config):
                log.info("DASHBOARD.md updated")
        except Exception as exc:          # the dashboard must never break the pipeline
            log.error("Dashboard not updated: %s", exc)
    log.info("Health messages: %d", len(sent))


if __name__ == "__main__":
    main()
