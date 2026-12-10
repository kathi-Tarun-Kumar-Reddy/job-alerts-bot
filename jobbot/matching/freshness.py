"""Posting-age classification. Only source-provided publication timestamps count;
search-index or email-receipt times are never treated as publication times."""
from datetime import datetime, timezone

IMMEDIATE = "IMMEDIATE"
VERY_HIGH = "VERY_HIGH"
HIGH = "HIGH"
NORMAL = "NORMAL"
LOW = "LOW"
UNKNOWN = "UNKNOWN"

RANK = {IMMEDIATE: 0, VERY_HIGH: 1, HIGH: 2, NORMAL: 3, UNKNOWN: 4, LOW: 5}


def now_utc():
    return datetime.now(timezone.utc)


def iso_now():
    return now_utc().isoformat()


def parse_timestamp(value):
    """ISO-8601 string or epoch (s/ms) -> aware UTC datetime, else None."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 10_000_000_000 else value
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        text = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def to_iso(value):
    parsed = parse_timestamp(value)
    return parsed.isoformat() if parsed else None


def age_hours(posted, reference=None):
    parsed = parse_timestamp(posted)
    if parsed is None:
        return None
    reference = reference or now_utc()
    return max(0.0, (reference - parsed).total_seconds() / 3600)


def freshness_category(posted, config, reference=None):
    hours = age_hours(posted, reference)
    if hours is None:
        return UNKNOWN
    f = config["freshness"]
    if hours <= f["immediate_hours"]:
        return IMMEDIATE
    if hours <= f["very_high_hours"]:
        return VERY_HIGH
    if hours <= f["high_hours"]:
        return HIGH
    if hours <= f["normal_hours"]:
        return NORMAL
    return LOW


def too_old_to_notify(posted, config, reference=None):
    hours = age_hours(posted, reference)
    return hours is not None and hours > config["freshness"]["max_age_days_to_notify"] * 24
