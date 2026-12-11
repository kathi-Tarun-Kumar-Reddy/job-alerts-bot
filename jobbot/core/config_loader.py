"""Central, validated configuration for every module.

config/config.json holds the engine settings (job boards, scoring, limits).
config/my_settings.yml holds your personal choices (city, job types, experience);
see jobbot/core/settings.py. Environment variables only override the dry-run
switch and the file paths, so that tests and CI can isolate state.
"""
import copy
import json
import os
import re
from pathlib import Path

from jobbot.core import settings as user_settings

CONFIG_FILE = Path(os.getenv("JOB_CONFIG_FILE", "config/config.json"))

PRIORITIES = ["HIGH", "GOOD_MATCH", "REVIEW", "LOW_MATCH"]

DEFAULTS = {
    "schema_version": 2,
    "dry_run": False,
    # candidate and roles are filled from config/my_settings.yml (see settings.py)
    "candidate": {
        "experience_years": 0,
        "preferred_experience": {"minimum": 0, "maximum": 2},
        "reject_if_minimum_years_above": 2,
        "reject_if_maximum_years_below": 0,
    },
    "roles": {"target_patterns": [], "excluded_titles": [], "excluded_seniority": [],
              "score_strong": "", "score_medium": "", "score_negative": ""},
    "locations": {
        "preferred_city": "",
        "preferred_cities": [],
        "allow_other_indian_cities": True,
        "allow_remote_india": True,
        "unknown_location_policy": "review",
    },
    "scoring": {
        "weights": {
            "technical_skills": 35,
            "role_relevance": 25,
            "experience": 15,
            "responsibilities": 15,
            "location": 10,
        },
        "thresholds": {"high": 80, "good_match": 65, "review": 50},
        "minimum_requirements_for_full_confidence": 3,
        "minimum_description_chars": 200,
        "priority_caps": {
            "insufficient_data": "REVIEW",
            "unknown_location": "REVIEW",
            "unknown_experience": "GOOD_MATCH",
        },
    },
    "freshness": {
        "immediate_hours": 1,
        "very_high_hours": 6,
        "high_hours": 24,
        "normal_hours": 72,
        "max_age_days_to_notify": 7,
    },
    "discovery": {
        "interval_minutes": 10,
        "request_timeout_seconds": 20,
        "max_response_bytes": 8_000_000,
        "retries": 2,
        "backoff_seconds": 2,
        "max_detail_fetches_per_run": 40,
    },
    "sources": {
        "greenhouse": {"enabled": False, "boards": []},
        "lever": {"enabled": False, "companies": []},
        "smartrecruiters": {"enabled": False, "companies": []},
        "ashby": {"enabled": False, "companies": []},
        "workday": {"enabled": False, "companies": [], "sites_per_run": 5},
        "email_alerts": {
            "enabled": False,
            "imap_host": "imap.gmail.com",
            "folder": "INBOX",
            "lookback_days": 2,
            "max_messages_per_run": 30,
            "senders": [],
        },
    },
    "notifications": {
        "enabled": True,
        "notify_priorities": ["HIGH", "GOOD_MATCH", "REVIEW"],
        "max_notifications_per_run": 10,
        "details_description_chars": 3000,
        "stored_description_chars": 6000,
        "list_command_limit": 10,
        "daily_summary": {"enabled": True, "hour_ist": 21},
        "incident_alert_cooldown_hours": 12,
        "review_delivery": "digest",
        "max_digest_jobs": 10,
        "send_interval_seconds": 1,
    },
    # Daily Telegram reminder to refresh the Naukri profile yourself (the bot never logs
    # in to Naukri), plus a weekly reminder to re-upload the resume.
    "reminders": {
        "naukri_refresh": {"enabled": True, "hour_ist": 9, "resume_upload_weekday": "Monday",
                           "profile_url": "https://www.naukri.com/mnjuser/profile"},
    },
    # Walk-in / hiring-drive jobs in these locations are always alerted individually
    # (never in the digest), right after urgent alerts. Role filters still apply.
    # Progress report to Telegram every interval_days on the given weekday/hour (IST).
    "reports": {"fortnightly": {"enabled": True, "weekday": "Sunday", "hour_ist": 19, "interval_days": 14}},
    "walk_in": {"enabled": True, "notify_locations": ["PREFERRED_CITY"], "minimum_score": 40},
    "urgent": {
        "enabled": True,
        "minimum_score": 80,
        "maximum_posting_age_minutes": 60,
        "max_urgent_per_run": 10,
    },
    "employer_polling": {
        "cold_board_interval_minutes": 30,
        "cold_after_days_without_relevant_jobs": 7,
    },
}

_SLUG = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


class ConfigError(ValueError):
    pass


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

def _merge(base, override):
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _require(condition, message):
    if not condition:
        raise ConfigError(message)


def validate(config):
    cand = config["candidate"]
    _require(isinstance(cand["experience_years"], (int, float)) and 0 <= cand["experience_years"] <= 50,
             "candidate.experience_years must be a number between 0 and 50")
    pref = cand["preferred_experience"]
    _require(pref["minimum"] <= pref["maximum"], "preferred_experience minimum > maximum")

    roles = config["roles"]
    for pattern in roles["target_patterns"] + [roles["score_strong"], roles["score_medium"], roles["score_negative"]]:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"Invalid role pattern {pattern!r}: {exc}") from exc
    _require(config["roles"]["target_patterns"], "roles.target_patterns must not be empty")

    weights = config["scoring"]["weights"]
    _require(set(weights) == set(DEFAULTS["scoring"]["weights"]),
             "scoring.weights must define exactly: " + ", ".join(DEFAULTS["scoring"]["weights"]))
    _require(all(isinstance(v, (int, float)) and v >= 0 for v in weights.values()),
             "scoring weights must be non-negative numbers")
    _require(abs(sum(weights.values()) - 100) < 0.001, "scoring weights must total 100")

    t = config["scoring"]["thresholds"]
    _require(0 < t["review"] < t["good_match"] < t["high"] <= 100,
             "thresholds must satisfy 0 < review < good_match < high <= 100")
    for name, cap in config["scoring"]["priority_caps"].items():
        _require(cap in PRIORITIES, f"priority_caps.{name} must be one of {PRIORITIES}")

    f = config["freshness"]
    _require(0 < f["immediate_hours"] < f["very_high_hours"] < f["high_hours"] < f["normal_hours"],
             "freshness hour boundaries must be increasing")

    d = config["discovery"]
    _require(1 <= d["request_timeout_seconds"] <= 120, "request_timeout_seconds must be 1..120")
    _require(1000 <= d["max_response_bytes"] <= 50_000_000, "max_response_bytes out of range")
    _require(0 <= d["retries"] <= 5, "retries must be 0..5")

    sources = config["sources"]
    for key, list_key in (("greenhouse", "boards"), ("lever", "companies"),
                          ("smartrecruiters", "companies"), ("ashby", "companies")):
        slugs = sources[key].get(list_key, [])
        for slug in slugs:
            _require(isinstance(slug, str) and _SLUG.match(slug),
                     f"sources.{key}.{list_key} contains invalid identifier {slug!r}")
        duplicates = sorted({s for s in slugs if slugs.count(s) > 1})
        _require(not duplicates, f"sources.{key}.{list_key} has duplicate entries: {duplicates}")
    from jobbot.sources.workday_adapter import parse_company
    sites = sources["workday"].get("companies", [])
    for site in sites:
        try:
            parse_company(site)
        except ValueError as exc:
            _require(False, f"sources.workday.companies: {exc}")
    _require(len(set(sites)) == len(sites), "sources.workday.companies has duplicate entries")
    _require(isinstance(sources["workday"]["sites_per_run"], int) and 1 <= sources["workday"]["sites_per_run"] <= 25,
             "sources.workday.sites_per_run must be 1..25")

    n = config["notifications"]
    for p in n["notify_priorities"]:
        _require(p in PRIORITIES and p != "LOW_MATCH",
                 "notify_priorities may contain HIGH, GOOD_MATCH, REVIEW only")
    _require(1 <= n["max_notifications_per_run"] <= 50, "max_notifications_per_run must be 1..50")
    _require(0 <= n["daily_summary"]["hour_ist"] <= 23, "daily_summary.hour_ist must be 0..23")
    _require(n["review_delivery"] in ("digest", "individual", "off"),
             "notifications.review_delivery must be digest, individual or off")
    _require(1 <= n["max_digest_jobs"] <= 20, "max_digest_jobs must be 1..20")
    _require(0 <= n["send_interval_seconds"] <= 5, "send_interval_seconds must be 0..5")

    r = config["reminders"]["naukri_refresh"]
    _require(0 <= r["hour_ist"] <= 23, "reminders.naukri_refresh.hour_ist must be 0..23")
    _require(r["resume_upload_weekday"] in WEEKDAYS + ("",),
             "reminders.naukri_refresh.resume_upload_weekday must be a weekday name or empty")
    _require(str(r["profile_url"]).startswith("https://"), "reminders.naukri_refresh.profile_url must be https")

    fr = config["reports"]["fortnightly"]
    _require(fr["weekday"] in WEEKDAYS, "reports.fortnightly.weekday must be a weekday name")
    _require(0 <= fr["hour_ist"] <= 23, "reports.fortnightly.hour_ist must be 0..23")
    _require(7 <= fr["interval_days"] <= 31, "reports.fortnightly.interval_days must be 7..31")

    w = config["walk_in"]
    _require(set(w["notify_locations"]) <= {"PREFERRED_CITY", "INDIA_CITY", "INDIA", "REMOTE_INDIA"},
             "walk_in.notify_locations may contain PREFERRED_CITY, INDIA_CITY, INDIA, REMOTE_INDIA")
    _require(0 <= w["minimum_score"] <= 100, "walk_in.minimum_score must be 0..100")

    u = config["urgent"]
    _require(u["minimum_score"] >= t["high"], "urgent.minimum_score must be at least the HIGH threshold")
    _require(1 <= u["maximum_posting_age_minutes"] <= 360, "urgent.maximum_posting_age_minutes must be 1..360")
    _require(1 <= u["max_urgent_per_run"] <= 30, "urgent.max_urgent_per_run must be 1..30")

    e = config["employer_polling"]
    _require(e["cold_board_interval_minutes"] >= 0, "cold_board_interval_minutes must be >= 0")
    return config


def load_config(path=None, settings=None, profile_years=None, allow_unknown_experience=False):
    """Engine config + your settings. settings/profile_years are for tests and tools."""
    path = Path(path or CONFIG_FILE)
    if not path.is_file():
        raise FileNotFoundError(f"{path} missing: stopping to protect configuration")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    config = _merge(DEFAULTS, raw)
    try:
        mine = user_settings.validate_settings(settings) if settings is not None else user_settings.load_settings()
        years = profile_years if profile_years is not None else user_settings.profile_experience()
        user_settings.apply_settings(config, mine, years, allow_unknown_experience)
    except user_settings.SettingsError as exc:
        raise ConfigError(str(exc)) from exc
    if is_dry_run_env():
        config["dry_run"] = True
    return validate(config)


def is_dry_run_env():
    return os.getenv("DRY_RUN", "false").strip().lower() == "true"


_cached = None


def get_config():
    """Process-wide cached configuration."""
    global _cached
    if _cached is None:
        _cached = load_config()
    return _cached
