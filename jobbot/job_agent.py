"""AI scoring, classification and Telegram notification of queued jobs.

Reads eligible_jobs.json (written by check_new_jobs.py), scores each new job
with the weighted matcher and notifies in three lanes:

  URGENT    score >= 80 (HIGH), verified posting age <= 60 min, India location:
            sent first, individually, with its own per-run budget.
  STANDARD  HIGH and GOOD_MATCH: individual messages, your city first, then other
            Indian cities, then Remote India; fresher postings first.
  DIGEST    REVIEW jobs batched into one message per run (configurable).
LOW_MATCH is never alerted.

Delivery is crash-safe: a job is stored as NOTIFICATION_PENDING (with its
message) before sending and marked NOTIFIED only after Telegram confirms, so a
failed send is retried next run and never duplicated. Applications are never
submitted.
"""
import logging
import time
from pathlib import Path

from jobbot.tracking import application_tracker as tracker
from jobbot.core import state_store
from jobbot.matching import walkin
from jobbot.core.config_loader import get_config, is_dry_run_env
from jobbot.matching.freshness import RANK as FRESHNESS_RANK
from jobbot.matching.freshness import age_hours, freshness_category, iso_now, parse_timestamp, to_iso, too_old_to_notify
from jobbot.matching.location_utils import ELIGIBLE_STATUSES
from jobbot.matching.semantic_matcher import JobMatcher
from jobbot.telegram.telegram_notifier import build_digest, build_job_message, build_keyboard, job_key, send_text

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("ai-job-agent")

# ============================================================ CONFIGURATION
CONFIG = get_config()
DRY_RUN = is_dry_run_env() or bool(CONFIG.get("dry_run"))
QUEUE_FILE = state_store.queue_path()
STATE_FILE = state_store.state_path()
APPS_FILE = state_store.applications_path()

PRIORITY_RANK = {"HIGH": 0, "GOOD_MATCH": 1, "REVIEW": 2, "LOW_MATCH": 3}
LOCATION_RANK = {"PREFERRED_CITY": 0, "INDIA_CITY": 1, "INDIA": 1, "REMOTE_INDIA": 2, "UNKNOWN": 3}
PENDING_FIELDS = ("notification_message", "notification_markup", "notification_parse_mode")

MODEL_STATUS = "not needed"
_sleep = time.sleep

if DRY_RUN:
    state_store.assert_dry_run_isolated(True, QUEUE_FILE, STATE_FILE)
    log.info("DRY RUN MODE ENABLED | Telegram disabled | production state protected")


# ================================================================ UTILITIES
def now():
    return iso_now()


def load_json(path, default):
    return state_store.load_json(path, default)


def save_state(state):
    state_store.save_state(state, STATE_FILE)


def get_job_action(record):
    return tracker.get_job_action(record, CONFIG["freshness"]["max_age_days_to_notify"])


# ============================================================ TELEGRAM SEND
def send_telegram(message, reply_markup=None, parse_mode=None):
    """True only when Telegram confirmed delivery. Never sends in dry-run."""
    if DRY_RUN:
        return False
    return send_text(message, reply_markup=reply_markup, parse_mode=parse_mode)


def _resend(record):
    message = record.get("notification_message")
    markup = record.get("notification_markup")
    if markup:
        return send_telegram(message, reply_markup=markup,
                             parse_mode=record.get("notification_parse_mode"))
    return send_telegram(message)


# =================================================== PRIORITY CLASSIFICATION
def _cap(priority, cap):
    return cap if PRIORITY_RANK[priority] < PRIORITY_RANK[cap] else priority


def get_priority(score, experience_match=None, requirements_count=None,
                 location_status=None, data_quality=None, config=None):
    """Score decides the band; data gaps can only LOWER it, never raise it.

    80-100 HIGH | 65-79 GOOD_MATCH | 50-64 REVIEW | <50 LOW_MATCH (configurable)
    """
    cfg = (config or CONFIG)["scoring"]
    t = cfg["thresholds"]
    caps = cfg["priority_caps"]
    score = float(score or 0)
    if score >= t["high"]:
        priority = "HIGH"
    elif score >= t["good_match"]:
        priority = "GOOD_MATCH"
    elif score >= t["review"]:
        priority = "REVIEW"
    else:
        return "LOW_MATCH"
    insufficient = data_quality == "LIMITED" or (
        requirements_count is not None and requirements_count < cfg["minimum_requirements_for_full_confidence"])
    if insufficient:
        priority = _cap(priority, caps["insufficient_data"])
    if location_status == "UNKNOWN":
        priority = _cap(priority, caps["unknown_location"])
    if experience_match is None:
        priority = _cap(priority, caps["unknown_experience"])
    return priority


def is_urgent(score, priority, location_status, posted, config=None, reference=None):
    """Excellent match + verified posting time within the urgent window + India.

    Unknown publication time is never urgent (discovery time is not used)."""
    cfg = (config or CONFIG)["urgent"]
    if not cfg["enabled"] or priority != "HIGH" or float(score or 0) < cfg["minimum_score"]:
        return False
    if location_status not in ELIGIBLE_STATUSES:
        return False
    if parse_timestamp(posted) is None:
        return False
    hours = age_hours(posted, reference)
    return hours is not None and hours * 60 <= cfg["maximum_posting_age_minutes"]


def order_key(record):
    """Urgent first, then priority, your city > other India > Remote India, freshness, score."""
    return (0 if record.get("urgent") else 1 if record.get("walk_in_alert") else 2,
            PRIORITY_RANK.get(record.get("priority"), 9),
            LOCATION_RANK.get(record.get("location_status"), 3),
            FRESHNESS_RANK.get(record.get("freshness"), 9),
            -float(record.get("match_score", 0) or 0))


# ============================================================ VALIDATION
def valid_job(job):
    for field in ("id", "title", "company", "description", "url"):
        if not job.get(field):
            log.warning("Job missing required field: %s", field)
            return False
    return True


# ================================================================== RECORD
def build_record(job, existing, result, priority, freshness):
    exp = result.get("experience") or {}
    loc = result.get("location") or {}
    record = dict(existing)
    record.update({
        "company": job["company"],
        "title": job["title"],
        "location": job.get("location", ""),
        "location_status": loc.get("status"),
        "url": job["url"],
        "apply_url": job.get("apply_url") or job["url"],
        "source": job.get("source", ""),
        "source_key": job.get("source_key", ""),
        "posted_at": to_iso(job.get("posted")),
        "posted_source": job.get("posted_source"),
        "alert_received_at": job.get("alert_received_at"),
        "last_verified_at": job.get("verified_at") or now(),
        "responsibility_score": result.get("responsibility_similarity", result.get("score", 0)),
        "match_score": result.get("score", 0),
        "score_breakdown": result.get("dimensions", {}),
        "matched_skills": result.get("matched_skills", []),
        "missing_skills": result.get("missing_skills", []),
        "matched_requirements": result.get("matched", []),
        "missing_requirements": result.get("missing", []),
        "requirements_count": int(result.get("requirements_count", 0)),
        "data_quality": result.get("data_quality"),
        "experience_label": exp.get("label"),
        "experience_status": exp.get("status"),
        "priority": priority,
        "freshness": freshness,
        "status": existing.get("status") or tracker.NEW,
        "discovered_at": existing.get("discovered_at") or job.get("discovered_at") or now(),
        "callback_key": job_key(job["id"]),
        "fingerprint": job.get("fingerprint") or existing.get("fingerprint"),
        "last_ai_review": now(),
    })
    return record


# ==================================================================== MAIN
def main():
    global MODEL_STATUS
    log.info("Starting job alerts | dry run: %s", DRY_RUN)
    config = CONFIG
    notify_cfg = config["notifications"]

    if not Path(QUEUE_FILE).exists():
        raise FileNotFoundError(f"Job queue missing: {QUEUE_FILE}")
    jobs = load_json(QUEUE_FILE, [])
    if not isinstance(jobs, list):
        raise ValueError("Eligible jobs queue must be a JSON list")
    state = state_store.validate_state(load_json(STATE_FILE, {}))
    apps = state_store.load_applications(APPS_FILE) if Path(APPS_FILE).exists() else {}
    log.info("Queued jobs: %d", len(jobs))

    counts = {k: 0 for k in (
        "processed", "high", "good_match", "review", "low_match", "urgent", "walk_in", "walk_in_sent", "stale_suppressed",
        "notifications_sent", "urgent_sent", "digest_jobs_sent", "notifications_pending",
        "notifications_deferred", "notifications_skipped", "telegram_failures", "already_notified",
        "already_reviewed", "already_applied", "user_decided", "invalid_jobs")}
    matcher = None
    seen = set()
    candidates = []                       # (job_id, record) to send individually
    digest_ids = []                       # REVIEW jobs for the digest
    budgets = {"URGENT": config["urgent"]["max_urgent_per_run"],
               "STANDARD": notify_cfg["max_notifications_per_run"]}
    sends = {"count": 0}

    def pace():
        if sends["count"] and notify_cfg["send_interval_seconds"]:
            _sleep(notify_cfg["send_interval_seconds"])   # stay well inside Telegram rate limits
        sends["count"] += 1

    def mark_delivered(record, kind):
        record["notified"] = True
        record["ai_status"] = "NOTIFIED"
        record["notified_at"] = now()
        record["notification_kind"] = kind
        for key in PENDING_FIELDS:
            record.pop(key, None)

    def mark_failed(record):
        record["notified"] = False
        record["ai_status"] = "NOTIFICATION_PENDING"
        record["notification_attempts"] = int(record.get("notification_attempts", 0)) + 1
        counts["notifications_pending"] += 1
        counts["telegram_failures"] += 1

    def deliver(job_id, record, first_attempt):
        kind = "URGENT" if record.get("urgent") else "WALK_IN" if record.get("walk_in_alert") else "STANDARD"
        lane = "STANDARD" if kind == "STANDARD" else "URGENT"     # walk-ins share the urgent budget
        if DRY_RUN:
            log.info("DRY RUN | Would notify (%s): %s | %s", kind, record.get("title"), record.get("priority"))
            log.info("DRY RUN | Message preview:\n%s", record.get("notification_message", ""))
            if first_attempt:
                for key in PENDING_FIELDS:
                    record.pop(key, None)
                record["notified"] = False
                record["ai_status"] = "AI_REVIEWED"
                record["dry_run_tested_at"] = now()
            counts["notifications_skipped"] += 1
            return
        if budgets[lane] <= 0:
            counts["notifications_deferred"] += 1
            return
        budgets[lane] -= 1
        pace()
        delivered = _resend(record)
        record["last_notification_attempt"] = now()
        if delivered:
            mark_delivered(record, kind)
            counts["notifications_sent"] += 1
            if kind == "URGENT":
                counts["urgent_sent"] += 1
            elif kind == "WALK_IN":
                counts["walk_in_sent"] += 1
            log.info("Telegram delivered (%s): %s", kind, record.get("title"))
        else:
            mark_failed(record)
            log.warning("Notification pending retry: %s", record.get("title"))
        state[job_id] = record
        save_state(state)

    def send_digest(ids):
        ids = sorted(ids, key=lambda j: order_key(state[j]))[: notify_cfg["max_digest_jobs"]]
        if not ids:
            return
        items = [(j, state[j]) for j in ids]
        text, markup = build_digest(items)
        if DRY_RUN:
            log.info("DRY RUN | Would send REVIEW digest (%d jobs):\n%s", len(ids), text)
            for j in ids:
                state[j].update(notified=False, ai_status="AI_REVIEWED", dry_run_tested_at=now())
            counts["notifications_skipped"] += len(ids)
            return
        pace()
        delivered = send_telegram(text, reply_markup=markup, parse_mode="HTML")
        for j in ids:
            state[j]["last_notification_attempt"] = now()
            if delivered:
                mark_delivered(state[j], "DIGEST")
                counts["digest_jobs_sent"] += 1
            else:
                mark_failed(state[j])
        if delivered:
            counts["notifications_sent"] += 1
        save_state(state)

    for job in jobs:
        if not isinstance(job, dict):
            counts["invalid_jobs"] += 1
            continue
        job_id = job.get("id")
        if not job_id or job_id in seen:
            continue
        seen.add(job_id)
        if not valid_job(job):
            counts["invalid_jobs"] += 1
            continue

        existing = state.get(job_id, {})
        action = get_job_action(state_store.merged(existing, apps.get(job_id)))

        if action == tracker.SKIP_APPLIED:
            counts["already_applied"] += 1
            continue
        if action == tracker.SKIP_USER_DECIDED:
            counts["user_decided"] += 1
            continue
        if action == tracker.SKIP_NOTIFIED:
            counts["already_notified"] += 1
            continue
        if action == tracker.SKIP_REVIEWED:
            counts["already_reviewed"] += 1
            continue
        if action == tracker.RETRY_NOTIFICATION:
            if existing.get("notification_kind") == "DIGEST":
                digest_ids.append(job_id)
                continue
            if not existing.get("notification_message"):
                log.error("Pending notification has no saved message: %s", job_id)
                counts["notifications_pending"] += 1
                continue
            log.info("Retrying pending notification: %s", job["title"])
            deliver(job_id, existing, first_attempt=False)
            continue

        # ---------------------------------------------------- AI matching
        if matcher is None:
            log.info("Loading AI matching model")
            try:
                matcher = JobMatcher()
                MODEL_STATUS = "loaded"
            except Exception as exc:
                MODEL_STATUS = f"unavailable: {type(exc).__name__}"
                raise
        result = matcher.match(job)
        exp_status = (result.get("experience") or {}).get("status")
        experience_match = job.get("experience_match")
        if exp_status == "UNKNOWN":
            experience_match = None
        elif experience_match is None and exp_status:
            experience_match = exp_status != "INCOMPATIBLE"
        location_status = (result.get("location") or {}).get("status")
        priority = get_priority(result["score"], experience_match, result.get("requirements_count"),
                                location_status, result.get("data_quality"))
        freshness = freshness_category(job.get("posted"), config)
        record = build_record(job, existing, result, priority, freshness)
        record["urgent"] = is_urgent(result["score"], priority, location_status, job.get("posted"), config)
        walk_details = walkin.detect(job)
        record["walk_in"] = walk_details is not None
        record["walk_in_details"] = walk_details
        record["walk_in_alert"] = record["walk_in"] and walkin.qualifies(job, location_status, result["score"], config)
        counts["walk_in"] += int(record["walk_in_alert"])
        state[job_id] = record
        counts["processed"] += 1
        counts[priority.lower()] = counts.get(priority.lower(), 0) + 1
        counts["urgent"] += int(record["urgent"])
        log.info("AI MATCH | %s | %s | %.2f | %s | %s%s", job["company"], job["title"], result["score"],
                 priority, freshness, " | URGENT" if record["urgent"] else "")

        review_mode = notify_cfg["review_delivery"]
        notify = notify_cfg["enabled"] and (record["walk_in_alert"] or (
            priority in notify_cfg["notify_priorities"] and not (priority == "REVIEW" and review_mode == "off")))
        if not notify:
            record["notified"] = False
            record["ai_status"] = "AI_REVIEWED"
            save_state(state)
            continue
        if too_old_to_notify(job.get("posted"), config):
            record["notified"] = False
            record["ai_status"] = "AI_REVIEWED"
            record["suppressed_reason"] = "STALE_POSTING"
            record["stale_limit_days"] = config["freshness"]["max_age_days_to_notify"]
            counts["stale_suppressed"] += 1
            save_state(state)
            continue

        record.pop("suppressed_reason", None)
        record.pop("stale_limit_days", None)
        record["description"] = (job.get("description") or "")[: notify_cfg["stored_description_chars"]]
        record["notified"] = False
        if priority == "REVIEW" and review_mode == "digest" and not record["walk_in_alert"]:
            record["notification_kind"] = "DIGEST"
            if not DRY_RUN:
                record["ai_status"] = "NOTIFICATION_PENDING"   # crash-safe
                save_state(state)
            digest_ids.append(job_id)
            continue

        record["notification_message"] = build_job_message(
            job, result, priority, freshness, record["discovered_at"], urgent=record["urgent"],
            walk_in=record["walk_in_details"] if record["walk_in_alert"] else None)
        record["notification_markup"] = build_keyboard(job_id, record["apply_url"])
        record["notification_parse_mode"] = "HTML"
        record["notification_kind"] = ("URGENT" if record["urgent"] else
                                       "WALK_IN" if record["walk_in_alert"] else "STANDARD")
        if not DRY_RUN:
            record["ai_status"] = "NOTIFICATION_PENDING"       # crash-safe: persisted before sending
            save_state(state)
        candidates.append((job_id, record))

    # Urgent first, then priority / your city / freshness / score.
    candidates.sort(key=lambda item: order_key(item[1]))
    for job_id, record in candidates:
        deliver(job_id, record, first_attempt=True)

    # Pending notifications from earlier runs whose job is no longer in the queue.
    for job_id, record in sorted(state.items(), key=lambda item: order_key(item[1])):
        if job_id in seen:
            continue
        if get_job_action(state_store.merged(record, apps.get(job_id))) != tracker.RETRY_NOTIFICATION:
            continue
        if record.get("notification_kind") == "DIGEST":
            digest_ids.append(job_id)
        elif record.get("notification_message"):
            deliver(job_id, record, first_attempt=False)

    send_digest(digest_ids)
    save_state(state)
    log.info("AI JOB AGENT SUMMARY")
    for key, value in counts.items():
        log.info("%s: %d", key, value)
    log.info("Tracked total: %d | model: %s", len(state), MODEL_STATUS)
    log.info("Applications submitted: 0 (manual application only)")
    log.info("Agent completed successfully")
    return counts


def record_run(counts, error=None):
    """Store this run's summary in bot_state.json for /status and the daily summary."""
    path = state_store.bot_state_path()
    bot_state = state_store.load_bot_state(path)
    bot_state["last_agent_run"] = {"at": now(), "model": MODEL_STATUS, "error": error,
                                   **{k: counts.get(k, 0) for k in (
                                       "processed", "high", "good_match", "review", "urgent",
                                       "notifications_sent", "urgent_sent", "telegram_failures",
                                       "notifications_pending")}}
    totals = bot_state.setdefault("agent_totals", {})
    for key in ("high", "good_match", "urgent_sent", "telegram_failures", "notifications_sent"):
        totals[key] = totals.get(key, 0) + counts.get(key, 0)
    state_store.save_bot_state(bot_state, path)


if __name__ == "__main__":
    with state_store.process_lock(STATE_FILE):
        try:
            result_counts = main()
        except Exception as exc:
            if not DRY_RUN:
                record_run({}, error=f"{type(exc).__name__}: {str(exc)[:160]}")
            raise
        if not DRY_RUN:
            record_run(result_counts)
