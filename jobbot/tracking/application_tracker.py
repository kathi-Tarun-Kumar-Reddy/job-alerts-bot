"""Application lifecycle: one place that decides what happens to a tracked job.

Statuses change only through the pipeline (NEW, REMOVED) or an explicit,
authorised user action (Telegram button or command). Nothing here submits
applications, and nothing ever deletes a job's history.

User actions are stored in applications.json (see state_store) and override the
lifecycle fields of the pipeline's state_v2.json record.
"""
from jobbot.matching.freshness import age_hours, iso_now

NEW = "NEW"
INTERESTED = "INTERESTED"
SAVED = "SAVED"
APPLY_CLICKED = "APPLY_CLICKED"
APPLIED = "APPLIED"
INTERVIEW = "INTERVIEW"
REJECTED = "REJECTED"
OFFER = "OFFER"
NOT_SUITABLE = "NOT_SUITABLE"
REMOVED = "REMOVED"

STATUSES = [NEW, INTERESTED, SAVED, APPLY_CLICKED, APPLIED, INTERVIEW, REJECTED, OFFER, NOT_SUITABLE, REMOVED]
USER_SETTABLE = [s for s in STATUSES if s not in (NEW, REMOVED)]

# Historical values written by earlier versions; read as NEW, never rewritten.
LEGACY_NEW = {"PENDING_REVIEW", "PENDING_APPROVAL", "SKIPPED", "", None}

APPLIED_FAMILY = {APPLIED, INTERVIEW, REJECTED, OFFER}
USER_DECIDED = APPLIED_FAMILY | {NOT_SUITABLE, SAVED, APPLY_CLICKED, INTERESTED}
FINAL_USER = APPLIED_FAMILY | {NOT_SUITABLE}

# Fields owned by the user's application overlay (applications.json)
LIFECYCLE_FIELDS = ("status", "saved", "saved_at", "apply_clicked_at", "applied_at", "not_suitable_at",
                    "interested_at", "interview_at", "rejected_at", "offer_at", "history")

HISTORY_LIMIT = 50

# Pipeline actions
SKIP_APPLIED = "SKIP_APPLIED"
SKIP_USER_DECIDED = "SKIP_USER_DECIDED"
SKIP_NOTIFIED = "SKIP_NOTIFIED"
RETRY_NOTIFICATION = "RETRY_NOTIFICATION"
SKIP_REVIEWED = "SKIP_REVIEWED"
PROCESS_NEW = "PROCESS_NEW"


def effective_status(record):
    """Status to show. A removed listing shows REMOVED unless you already applied
    or rejected it; the underlying application history is untouched."""
    record = record or {}
    status = record.get("status")
    status = NEW if status in LEGACY_NEW else status
    if record.get("listing_status") == REMOVED and status not in FINAL_USER:
        return REMOVED
    return status


LEGACY_STALE_LIMIT_DAYS = 7      # the alert age limit before it became configurable per record


def reconsider_stale(record, stale_limit_days):
    """True when a job held back only for being too old would now be young enough,
    because the age limit was raised after it was suppressed. Each job is
    reconsidered at most once per limit increase."""
    if not stale_limit_days or record.get("suppressed_reason") != "STALE_POSTING":
        return False
    if stale_limit_days <= record.get("stale_limit_days", LEGACY_STALE_LIMIT_DAYS):
        return False
    hours = age_hours(record.get("posted_at"))
    return hours is not None and hours <= stale_limit_days * 24


def get_job_action(record, stale_limit_days=None):
    """How the pipeline must treat a job that already has a state record."""
    if not isinstance(record, dict):
        raise ValueError("Invalid job state record")
    status = record.get("status")
    if status in APPLIED_FAMILY or record.get("ai_status") == "APPLIED":
        return SKIP_APPLIED
    if status in USER_DECIDED:
        return SKIP_USER_DECIDED
    if record.get("notified") is True or record.get("ai_status") == "NOTIFIED":
        return SKIP_NOTIFIED
    if record.get("ai_status") == "NOTIFICATION_PENDING":
        return RETRY_NOTIFICATION
    if record.get("ai_status") == "AI_REVIEWED" or record.get("ai_review_status") == "REVIEWED_V2":
        return PROCESS_NEW if reconsider_stale(record, stale_limit_days) else SKIP_REVIEWED
    return PROCESS_NEW


def should_skip_record(record, stale_limit_days=None):
    """True when discovery must not queue this job again."""
    return get_job_action(record, stale_limit_days) not in (PROCESS_NEW, RETRY_NOTIFICATION)


def overlay_for(apps, job_id, record):
    """The user's overlay record for job_id, seeded from legacy lifecycle fields
    held in state_v2.json so earlier statuses are never lost."""
    app = apps.get(job_id)
    if app is None:
        app = {k: record[k] for k in LIFECYCLE_FIELDS if k in (record or {})}
        if app.get("status") in LEGACY_NEW:
            app["status"] = NEW
        apps[job_id] = app
    return app


def _history(record, status, via):
    history = record.setdefault("history", [])
    history.append({"at": iso_now(), "status": status, "via": via})
    del history[:-HISTORY_LIMIT]


def set_status(record, new_status, via="telegram"):
    """Apply an explicit status change. Returns (changed, human message).

    Idempotent: repeating an action never duplicates timestamps or history.
    APPLY_CLICKED never implies APPLIED; only MARK AS APPLIED / /status does.
    """
    if new_status not in STATUSES:
        return False, f"Unknown status {new_status}"
    if new_status in (NEW, REMOVED) and not via.startswith("pipeline"):
        return False, f"{new_status} is set by the pipeline only"
    current = effective_status({"status": record.get("status")})
    now = iso_now()

    if new_status == SAVED:
        if record.get("saved") is True and current in {SAVED} | APPLIED_FAMILY | {APPLY_CLICKED}:
            return False, "Already saved"
        record["saved"] = True
        record.setdefault("saved_at", now)
        if current in (NEW, INTERESTED, NOT_SUITABLE):
            record["status"] = SAVED
        _history(record, SAVED, via)
        return True, "Saved"

    if new_status == APPLY_CLICKED:
        first = "apply_clicked_at" not in record
        record.setdefault("apply_clicked_at", now)
        if current in (NEW, INTERESTED, SAVED):
            record["status"] = APPLY_CLICKED
            _history(record, APPLY_CLICKED, via)
            return True, "Apply click recorded"
        if first:
            _history(record, APPLY_CLICKED, via)
        return first, "Apply click recorded" if first else "Apply click already recorded"

    if new_status == APPLIED and current in APPLIED_FAMILY:
        return False, f"Already {current} – duplicate application prevented"

    if new_status == NOT_SUITABLE and current in APPLIED_FAMILY:
        return False, f"Job is already {current}; use /status to change it"

    if current == new_status:
        return False, f"Already {new_status}"

    record["status"] = new_status
    if new_status == APPLIED:
        record.setdefault("applied_at", now)
    elif new_status == NOT_SUITABLE:
        record.setdefault("not_suitable_at", now)
    elif new_status != REMOVED:
        record[f"{new_status.lower()}_at"] = now
    _history(record, new_status, via)
    return True, f"Marked as {new_status}"
