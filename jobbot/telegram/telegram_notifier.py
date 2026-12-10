"""Telegram Bot API client, job-alert formatting and inline keyboards.

Credentials come only from the environment (GitHub Secrets):
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_AUTHORIZED_USER_ID
The token is never logged; error text is scrubbed before it is raised.
"""
import hashlib
import html
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from datetime import timedelta, timezone

from jobbot.matching.freshness import parse_timestamp
from jobbot.core.http_utils import validate_https_url

log = logging.getLogger("telegram")

API_BASE = "https://api.telegram.org"
MAX_MESSAGE = 4000
IST = timezone(timedelta(hours=5, minutes=30))

PRIORITY_LABELS = {
    "URGENT": "🚨 URGENT – EXCELLENT MATCH, JUST POSTED",
    "WALK_IN": "🚶 WALK-IN DRIVE",
    "HIGH": "🔥 HIGH PRIORITY",
    "GOOD_MATCH": "✅ GOOD MATCH",
    "REVIEW": "🔎 REVIEW",
    "LOW_MATCH": "LOW MATCH",
}
FRESHNESS_LABELS = {
    "IMMEDIATE": "⚡ IMMEDIATE (under 1 hour)",
    "VERY_HIGH": "🟢 VERY HIGH (1–6 hours)",
    "HIGH": "🟡 HIGH (6–24 hours)",
    "NORMAL": "NORMAL (1–3 days)",
    "LOW": "LOW (over 3 days)",
    "UNKNOWN": "UNKNOWN (source does not publish a posting time)",
}

class TelegramError(RuntimeError):
    def __init__(self, message, retry_after=None, permanent=False):
        super().__init__(message)
        self.retry_after = retry_after
        self.permanent = permanent
        self.code = None


def job_key(job_id):
    """Short stable key for callback_data (Telegram limits it to 64 bytes)."""
    return hashlib.sha1(job_id.encode("utf-8")).hexdigest()[:12]


def esc(value):
    return html.escape(str(value if value is not None else ""), quote=False)


def format_time(value):
    parsed = parse_timestamp(value)
    return parsed.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST") if parsed else "Unknown"


class TelegramClient:
    def __init__(self, token=None, chat_id=None, opener=None, sleep=time.sleep):
        self.token = token if token is not None else os.getenv("TELEGRAM_BOT_TOKEN", "")
        self.chat_id = chat_id if chat_id is not None else os.getenv("TELEGRAM_CHAT_ID", "")
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep

    @property
    def configured(self):
        return bool(self.token and self.chat_id)

    def _scrub(self, text):
        text = str(text)
        return text.replace(self.token, "***") if self.token else text

    def api(self, method, payload, timeout=30, attempts=2):
        if not self.token:
            raise TelegramError("Telegram token missing", permanent=True)
        data = json.dumps(payload).encode("utf-8")
        for attempt in range(attempts):
            request = urllib.request.Request(
                f"{API_BASE}/bot{self.token}/{method}", data=data, method="POST",
                headers={"Content-Type": "application/json"})
            try:
                with self._opener(request, timeout=timeout) as response:
                    body = json.loads(response.read(2_000_000).decode("utf-8"))
            except urllib.error.HTTPError as exc:
                try:
                    body = json.loads(exc.read(100_000).decode("utf-8"))
                except Exception:
                    body = {"ok": False, "error_code": exc.code, "description": f"HTTP {exc.code}"}
            except Exception as exc:
                if attempt + 1 < attempts:
                    self._sleep(2)
                    continue
                raise TelegramError(self._scrub(f"{type(exc).__name__}: {exc}")) from None
            if body.get("ok") is True:
                return body.get("result")
            retry_after = (body.get("parameters") or {}).get("retry_after")
            code = body.get("error_code")
            if code == 429 and retry_after and attempt + 1 < attempts and retry_after <= 30:
                self._sleep(retry_after)
                continue
            error = TelegramError(self._scrub(f"{method} failed: {code} {body.get('description', '')}"),
                                  retry_after=retry_after, permanent=code in (400, 401, 403, 404))
            error.code = code
            raise error
        raise TelegramError(f"{method} failed after retries")

    def send_message(self, text, reply_markup=None, parse_mode="HTML", chat_id=None):
        payload = {"chat_id": chat_id or self.chat_id, "text": text[:MAX_MESSAGE],
                   "disable_web_page_preview": True}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self.api("sendMessage", payload)

    def answer_callback(self, callback_id, text):
        try:
            self.api("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:190]}, attempts=1)
        except TelegramError as exc:  # stale queries (>~15 min) cannot be answered; not an error
            log.info("Callback answer skipped: %s", exc)

    def get_updates(self, offset=None, timeout=0):
        payload = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            payload["offset"] = offset
        return self.api("getUpdates", payload, timeout=timeout + 30) or []


def send_text(message, reply_markup=None, parse_mode=None, client=None):
    """Send one message; returns True only when Telegram accepted it."""
    client = client or TelegramClient()
    if not client.configured:
        log.error("Telegram credentials missing")
        return False
    try:
        client.send_message(message, reply_markup=reply_markup, parse_mode=parse_mode)
        return True
    except TelegramError as exc:
        log.error("Telegram notification failed: %s", exc)
        return False


# ------------------------------------------------------------------ formatting
def build_keyboard(job_id, apply_url):
    """APPLY NOW opens the employer's application page; the other buttons are callbacks."""
    key = job_key(job_id)
    rows = []
    url = validate_https_url(apply_url)
    if url:
        rows.append([{"text": "🚀 APPLY NOW", "url": url}])
    rows.append([{"text": "⭐ SAVE JOB", "callback_data": f"s:{key}"},
                 {"text": "📋 VIEW DETAILS", "callback_data": f"d:{key}"}])
    rows.append([{"text": "✅ MARK AS APPLIED", "callback_data": f"a:{key}"},
                 {"text": "❌ NOT INTERESTED", "callback_data": f"n:{key}"}])
    return {"inline_keyboard": rows}


def _bullets(items, empty):
    items = [i for i in items if i]
    return "\n".join(f"• {esc(i)}" for i in items[:8]) if items else empty


def build_job_message(job, result, priority, freshness, discovered_at, urgent=False, walk_in=None):
    exp = result.get("experience") or {}
    loc = result.get("location") or {}
    location = job.get("location") or "Not stated"
    if loc.get("status") == "UNKNOWN":
        location = f"{location} (unverified – check the posting)"
    posted = job.get("posted")
    posted_line = (f"{format_time(posted)} (verified from {esc(job.get('source'))})"
                   if posted and parse_timestamp(posted) else "Unknown")
    missing = list(result.get("missing_skills", [])) + [f"{s} (optional)" for s in result.get("optional_missing_skills", [])]
    if walk_in is not None:
        header = f"{PRIORITY_LABELS['WALK_IN']} – {esc(job.get('location') or 'location not stated')}"
    else:
        header = PRIORITY_LABELS['URGENT'] if urgent else PRIORITY_LABELS.get(priority, priority)
    lines = [
        f"<b>{header}</b>",
        "",
        f"<b>{esc(job.get('title'))}</b>",
        f"🏢 {esc(job.get('company'))}",
        f"📍 {esc(location)}",
        f"🧭 Experience: {esc(exp.get('label', 'Not stated'))}",
        f"🎯 Profile match: <b>{float(result.get('score', 0)):.0f}%</b>",
        f"⏱ Freshness: {FRESHNESS_LABELS.get(freshness, freshness)}",
        f"📅 Posted: {posted_line}",
        f"🔍 First discovered: {format_time(discovered_at)}",
        f"🌐 Source: {esc(job.get('source'))}",
    ]
    if walk_in is not None:
        lines.append(f"🗓 Walk-in details: {esc(walk_in) if walk_in else 'see the posting for date and venue'}")
    if result.get("data_quality") == "LIMITED":
        lines.append("⚠️ Limited job data – review the full posting before applying.")
    lines += [
        "",
        "<b>Matching skills</b>",
        _bullets(result.get("matched_skills", []), "• None identified"),
        "",
        "<b>Missing or weak skills</b>",
        _bullets(missing, "• None identified"),
    ]
    text = "\n".join(lines)
    return text[:MAX_MESSAGE]


def build_digest(items):
    """One message (with per-job buttons) for a batch of REVIEW jobs.

    items: list of (job_id, record). Returns (text, reply_markup).
    """
    lines = [f"<b>🔎 REVIEW DIGEST – {len(items)} job(s) worth a look</b>",
             "Lower confidence matches (limited data or partial fit). Open, check, decide.", ""]
    rows = []
    for number, (job_id, record) in enumerate(items, 1):
        score = float(record.get("match_score", 0) or 0)
        lines.append(f"<b>{number}. {esc(record.get('title'))}</b> – {esc(record.get('company'))}")
        lines.append(f"   📍 {esc(record.get('location') or 'Not stated')} · 🎯 {score:.0f}% · "
                     f"⏱ {esc(record.get('freshness', 'UNKNOWN'))}")
        key = job_key(job_id)
        url = validate_https_url(record.get("apply_url") or record.get("url") or "")
        row = []
        if url:
            row.append({"text": f"🚀 Apply {number}", "url": url})
        row += [{"text": f"📋 {number}", "callback_data": f"d:{key}"},
                {"text": f"⭐ {number}", "callback_data": f"s:{key}"},
                {"text": f"❌ {number}", "callback_data": f"n:{key}"}]
        rows.append(row)
    return "\n".join(lines)[:MAX_MESSAGE], {"inline_keyboard": rows}


def build_details_message(job_id, record, max_chars):
    dims = record.get("score_breakdown") or {}
    lines = [
        f"<b>📋 {esc(record.get('title'))}</b>",
        f"🏢 {esc(record.get('company'))}",
        f"📍 {esc(record.get('location') or 'Not stated')}",
        f"🧭 Experience: {esc(record.get('experience_label') or 'Not stated')}",
        f"🎯 Match score: {float(record.get('match_score', record.get('responsibility_score', 0)) or 0):.0f}% "
        f"({esc(record.get('priority', ''))})",
        f"📅 Posted: {format_time(record.get('posted_at'))}",
        f"🔍 Discovered: {format_time(record.get('discovered_at'))}",
        f"📌 Status: {esc(record.get('status') or 'NEW')}",
        f"🔗 {esc(record.get('apply_url') or record.get('url'))}",
    ]
    if dims:
        lines += ["", "<b>Score breakdown</b>"]
        lines += [f"• {esc(k)}: {v.get('points', 0):.1f}/{v.get('weight', 0)} – {esc(v.get('detail', ''))}"
                  for k, v in dims.items()]
    lines += ["", "<b>Matching skills</b>", _bullets(record.get("matched_skills", []), "• None identified"),
              "", "<b>Missing skills</b>", _bullets(record.get("missing_skills", []), "• None identified"),
              "", "<b>Key requirements</b>", _bullets(record.get("matched_requirements", [])
                                                      + record.get("missing_requirements", []), "• Not available")]
    description = (record.get("description") or "").strip()
    header = "\n".join(lines)
    if description:
        room = max(0, min(max_chars, MAX_MESSAGE - len(header) - 40))
        body = esc(description)
        if len(body) > room:
            # never cut through an HTML entity, or Telegram rejects the message
            body = re.sub(r"&[^;\s]{0,8}$", "", body[:room]) + "…"
        header += "\n\n<b>Description</b>\n" + body
    else:
        header += "\n\nFull description not available from this source – open the posting."
    return header[:MAX_MESSAGE]
