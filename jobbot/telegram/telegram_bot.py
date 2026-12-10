"""Telegram commands and inline-button callbacks.

Runs once at the start of every hourly GitHub Actions run: it handles the button
presses and commands received since the previous run, then exits. User actions
are written only to applications.json (state_v2.json is owned by the pipeline).

Security: an update is executed only if its sender id equals
TELEGRAM_AUTHORIZED_USER_ID and its chat id equals TELEGRAM_CHAT_ID; without
both configured nothing runs (fail closed). Unauthorised senders receive no job
data. Callback data is validated and every action is idempotent.
"""
import html
import logging
import os
import re
import sys

from jobbot.tracking import application_tracker as tracker
from jobbot.tracking import pipeline_health
from jobbot.core import state_store
from jobbot.core.config_loader import load_config
from jobbot.matching.freshness import parse_timestamp
from jobbot.core.http_utils import validate_https_url
from jobbot.telegram.telegram_notifier import (PRIORITY_LABELS, TelegramClient, TelegramError,
                               build_details_message, esc, job_key)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("telegram-bot")

CALLBACK = re.compile(r"^([sdan]):([0-9a-f]{12})$")
COMMAND = re.compile(r"^/([a-z_]{1,20})(?:@\w+)?(?:\s+(.*))?$", re.S)
STATUS_COMMAND_VALUES = set(tracker.USER_SETTABLE)

HELP = (
    "<b>Job Alerts</b>\n"
    "I send new jobs from company career sites that match your resume and settings.\n"
    "Applications are never submitted for you: tap 🚀 APPLY NOW to open the posting and apply yourself.\n\n"
    "<b>Buttons</b>\n"
    "🚀 APPLY NOW – open the application page\n"
    "⭐ SAVE JOB – keep it in /saved\n"
    "📋 VIEW DETAILS – full description and score breakdown\n"
    "✅ MARK AS APPLIED – record that you applied\n"
    "❌ NOT INTERESTED – hide this job\n\n"
    "<b>Commands</b>\n"
    "/latest – latest suitable jobs\n"
    "/high – high-priority jobs\n"
    "/walkins – walk-in drives\n"
    "/saved – saved jobs\n"
    "/applied – applied jobs\n"
    "/stats – job and application statistics\n"
    "/status – pipeline health report\n"
    "/status &lt;job-key&gt; &lt;STATUS&gt; – e.g. /status 1a2b3c4d5e6f INTERVIEW\n"
    "/help – this message"
)


class BotContext:
    def __init__(self, config, state, bot_state, client, authorized_user_id, chat_id, apps=None,
                 health=None):
        self.config = config
        self.state = state                 # pipeline-owned, read-only here
        self.apps = apps if apps is not None else {}   # user-owned overlay, written here
        self.bot_state = bot_state
        self.health = health or {}
        self.client = client
        self.authorized_user_id = str(authorized_user_id or "").strip()
        self.chat_id = str(chat_id or "").strip()
        self.changed = False
        self._index = None

    def find(self, key):
        if self._index is None:
            self._index = {(r.get("callback_key") or job_key(j)): j for j, r in self.state.items()}
        job_id = self._index.get(key)
        return (job_id, self.view(job_id)) if job_id else (None, None)

    def view(self, job_id):
        return state_store.merged(self.state.get(job_id, {}), self.apps.get(job_id))

    def items(self):
        return [(j, self.view(j)) for j in self.state]

    def reply(self, text):
        try:
            self.client.send_message(text, parse_mode="HTML", chat_id=self.chat_id)
        except TelegramError as exc:
            log.error("Reply failed: %s", exc)


def authorized(ctx, user, chat):
    if not ctx.authorized_user_id or not ctx.chat_id:
        return False
    return str((user or {}).get("id", "")) == ctx.authorized_user_id and \
        str((chat or {}).get("id", "")) == ctx.chat_id


def _apply(ctx, job_id, status, via):
    app = tracker.overlay_for(ctx.apps, job_id, ctx.state.get(job_id, {}))
    changed, note = tracker.set_status(app, status, via=via)
    if changed:
        ctx.changed = True
    return changed, note


# ------------------------------------------------------------------ callbacks
def handle_callback(ctx, query):
    query_id = query.get("id", "")
    message = query.get("message") or {}
    if not authorized(ctx, query.get("from"), message.get("chat")):
        log.warning("Rejected callback from unauthorised user")
        ctx.client.answer_callback(query_id, "Not authorised")
        return "unauthorized"
    match = CALLBACK.match(str(query.get("data", "")))
    if not match:
        ctx.client.answer_callback(query_id, "Invalid action")
        return "invalid"
    action, key = match.groups()
    job_id, record = ctx.find(key)
    if record is None:
        ctx.client.answer_callback(query_id, "This job is no longer tracked")
        return "expired"
    title = f"{record.get('title', 'Job')} – {record.get('company', '')}"

    if action == "d":
        ctx.client.answer_callback(query_id, "Details sent")
        ctx.reply(build_details_message(job_id, record, ctx.config["notifications"]["details_description_chars"]))
        return "details"

    target = {"s": tracker.SAVED, "a": tracker.APPLIED, "n": tracker.NOT_SUITABLE}[action]
    changed, note = _apply(ctx, job_id, target, "telegram_button")
    ctx.client.answer_callback(query_id, note)            # immediate toast on the button
    icon = {"s": "⭐", "a": "✅", "n": "❌"}[action]
    ctx.reply(f"{icon} {esc(note)}: <b>{esc(title)}</b>")
    return "changed" if changed else "unchanged"


# ------------------------------------------------------------------- commands
def _job_line(job_id, record):
    score = float(record.get("match_score", record.get("responsibility_score", 0)) or 0)
    url = validate_https_url(record.get("apply_url") or record.get("url") or "")
    label = PRIORITY_LABELS.get(record.get("priority"), record.get("priority") or "")
    link = f"  <a href=\"{html.escape(url, quote=True)}\">Open posting</a>" if url else "  (no link)"
    status = tracker.effective_status(record)
    return (f"• <b>{esc(record.get('title'))}</b> – {esc(record.get('company'))} "
            f"({score:.0f}%, {esc(label)}{', ' + esc(status) if status != 'NEW' else ''})\n"
            f"  📍 {esc(record.get('location') or 'Not stated')} · "
            f"key <code>{record.get('callback_key') or job_key(job_id)}</code>\n{link}")


def _sorted(items, field):
    def stamp(item):
        parsed = parse_timestamp(item[1].get(field))
        return parsed.timestamp() if parsed else 0
    return sorted(items, key=stamp, reverse=True)


def _list(ctx, title, items, field):
    limit = ctx.config["notifications"]["list_command_limit"]
    items = _sorted(items, field)[:limit]
    if not items:
        return f"<b>{title}</b>\nNothing here yet."
    return f"<b>{title}</b>\n\n" + "\n\n".join(_job_line(j, r) for j, r in items)


def stats_text(ctx):
    records = [r for _, r in ctx.items()]
    by_status, by_priority = {}, {}
    for r in records:
        s = tracker.effective_status(r)
        by_status[s] = by_status.get(s, 0) + 1
        if r.get("notified"):
            by_priority[r.get("priority") or "LEGACY"] = by_priority.get(r.get("priority") or "LEGACY", 0) + 1
    return "\n".join([
        "<b>📊 Job assistant statistics</b>",
        f"Tracked jobs: {len(records)}",
        f"Notified: {sum(1 for r in records if r.get('notified'))}",
        "Notified by priority: " + (", ".join(f"{k} {v}" for k, v in sorted(by_priority.items())) or "none"),
        "Statuses: " + ", ".join(f"{k} {v}" for k, v in sorted(by_status.items())),
        "Send /status for pipeline health.",
    ])


def handle_command(ctx, message):
    if not authorized(ctx, message.get("from"), message.get("chat")):
        log.warning("Rejected command from unauthorised user")
        return "unauthorized"
    match = COMMAND.match((message.get("text") or "").strip())
    if not match:
        return "ignored"
    command, args = match.group(1), (match.group(2) or "").strip()
    items = ctx.items()
    notify = set(ctx.config["notifications"]["notify_priorities"])
    hidden = {tracker.NOT_SUITABLE, tracker.REMOVED}
    if command in ("start", "help"):
        ctx.reply(HELP)
    elif command == "latest":
        ctx.reply(_list(ctx, "🆕 Latest suitable jobs",
                        [(j, r) for j, r in items if r.get("priority") in notify
                         and tracker.effective_status(r) not in hidden], "discovered_at"))
    elif command == "high":
        ctx.reply(_list(ctx, "🔥 High-priority jobs",
                        [(j, r) for j, r in items if r.get("priority") == "HIGH"
                         and tracker.effective_status(r) not in hidden], "discovered_at"))
    elif command == "walkins":
        ctx.reply(_list(ctx, "🚶 Walk-in drives",
                        [(j, r) for j, r in items if r.get("walk_in")
                         and tracker.effective_status(r) not in hidden], "discovered_at"))
    elif command == "saved":
        ctx.reply(_list(ctx, "⭐ Saved jobs", [(j, r) for j, r in items if r.get("saved")
                                              or r.get("status") == tracker.SAVED], "saved_at"))
    elif command == "applied":
        ctx.reply(_list(ctx, "✅ Applied jobs", [(j, r) for j, r in items
                                                if tracker.effective_status(r) in tracker.APPLIED_FAMILY],
                        "applied_at"))
    elif command == "stats":
        ctx.reply(stats_text(ctx))
    elif command == "status" and not args:
        ctx.reply(pipeline_health.build_health_report(ctx.state, ctx.apps, ctx.bot_state, ctx.health))
    elif command == "status":
        parts = args.split()
        if len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{12}", parts[0]) \
                or parts[1].upper() not in STATUS_COMMAND_VALUES:
            ctx.reply("Usage: /status (health) or /status &lt;job-key&gt; &lt;"
                      + "|".join(sorted(STATUS_COMMAND_VALUES)) + "&gt;")
            return "invalid"
        job_id, record = ctx.find(parts[0])
        if record is None:
            ctx.reply("Unknown job key.")
            return "expired"
        changed, note = _apply(ctx, job_id, parts[1].upper(), "telegram_command")
        ctx.reply(f"{esc(note)}: <b>{esc(record.get('title'))}</b>")
    else:
        ctx.reply("Unknown command. Send /help")
    return command


def process_updates(ctx):
    """Fetch and handle pending updates; returns how many were handled."""
    offset = ctx.bot_state.get("telegram_offset")
    updates = ctx.client.get_updates(offset=offset, timeout=0)
    handled = 0
    for update in updates:
        update_id = update.get("update_id")
        if isinstance(update_id, int):
            if isinstance(offset, int) and update_id < offset:
                continue                      # already handled (duplicate delivery)
            # Advance first, so one bad update can never block the queue.
            ctx.bot_state["telegram_offset"] = update_id + 1
        try:
            if "callback_query" in update:
                handle_callback(ctx, update["callback_query"])
            elif "message" in update:
                handle_command(ctx, update["message"])
            handled += 1
        except Exception as exc:
            log.error("Update %s failed: %s", update_id, type(exc).__name__)
    return handled


# ------------------------------------------------------------------------ run
def run_once(config, client, user_id):
    """Load the files, handle pending updates, save. Returns how many were handled."""
    apps_path, bot_path = state_store.applications_path(), state_store.bot_state_path()
    with state_store.process_lock(apps_path, wait_seconds=30):
        ctx = BotContext(config, state_store.load_state(state_store.state_path()),
                         state_store.load_bot_state(bot_path), client, user_id, client.chat_id,
                         apps=state_store.load_applications(apps_path),
                         health=state_store.load_json(state_store.health_path(), {}))
        try:
            handled = process_updates(ctx)
        except TelegramError as exc:
            if getattr(exc, "code", None) in (401, 404):
                log.error("Telegram rejected the bot token")
            else:
                log.warning("Telegram unavailable (%s); updates will be handled in the next run", exc)
            return 0
        if ctx.changed:
            state_store.save_applications(ctx.apps, apps_path)
        state_store.save_bot_state(ctx.bot_state, bot_path)
    return handled


def main(client=None):
    config = load_config()
    if config.get("dry_run"):
        log.info("DRY RUN: Telegram bot disabled")
        return 0
    client = client or TelegramClient()
    user_id = os.getenv("TELEGRAM_AUTHORIZED_USER_ID", "")
    if not client.configured:
        log.warning("Telegram credentials not configured; skipping bot updates")
        return 0
    if not user_id:
        log.error("TELEGRAM_AUTHORIZED_USER_ID not set: refusing to execute any bot action")
        return 0
    handled = run_once(config, client, user_id)
    if handled:
        log.info("Telegram updates handled: %d", handled)
    return 0


if __name__ == "__main__":
    sys.exit(main())
