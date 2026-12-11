"""Your personal settings: config/my_settings.json (the one file every user edits).

load_settings() validates the file and explains every mistake in plain words.
apply_settings() turns it into the engine configuration (roles, city,
experience bands, alerts) that config/config.json does not hard-code.
"""
import json
import math
import os
from pathlib import Path

SETTINGS_FILE = Path(os.getenv("MY_SETTINGS_FILE", "config/my_settings.json"))
PROFILE_FILE = Path(os.getenv("CANDIDATE_PROFILE_FILE", "config/candidate_profile.json"))

DEFAULT_SETTINGS = {
    "preferred_city": "",
    "other_indian_cities": True,
    "remote_jobs": True,
    "job_types": ["devops_cloud"],
    "experience_years": None,
    "target_roles": [],
    "extra_title_keywords": [],
    "exclude_title_keywords": [],
    "include_senior_roles": False,
    "include_internships": False,
    "walk_in_alerts": True,
    "walk_in_other_cities": False,
    "naukri_reminder": True,
    "daily_summary": True,
    "fortnightly_report": True,
}
_BOOLEANS = [k for k, v in DEFAULT_SETTINGS.items() if isinstance(v, bool)]
_LISTS = ["target_roles", "extra_title_keywords", "exclude_title_keywords"]


class SettingsError(ValueError):
    pass


def _canonical_city(name):
    from jobbot.matching.location_utils import CITY_ALIASES
    wanted = (name or "").strip().lower()
    for canonical, aliases in CITY_ALIASES.items():
        if wanted == canonical.lower() or wanted in aliases:
            return canonical
    return None


def validate_settings(raw):
    from jobbot.matching.role_presets import PRESETS
    from jobbot.matching.location_utils import CITIES
    if not isinstance(raw, dict):
        raise SettingsError("my_settings.json must be a JSON object { ... }")
    unknown = sorted(k for k in raw if k not in DEFAULT_SETTINGS and not k.startswith("_"))
    if unknown:
        raise SettingsError(f"Unknown setting(s) in my_settings.json: {', '.join(unknown)}")
    s = {**DEFAULT_SETTINGS, **{k: v for k, v in raw.items() if not k.startswith("_")}}

    raw_city = s["preferred_city"]
    one_city_tip = ('Put ONE city in preferred_city, for example "preferred_city": "Hyderabad". '
                    'To also get jobs from every other Indian city, set "other_indian_cities": true.')
    if isinstance(raw_city, list) or (isinstance(raw_city, str) and ("," in raw_city or ";" in raw_city)):
        raise SettingsError("preferred_city takes only one city, but more than one was given. " + one_city_tip)
    if not isinstance(raw_city, str) or not raw_city.strip():
        raise SettingsError("preferred_city is empty. " + one_city_tip)
    city = _canonical_city(raw_city)
    if not city:
        raise SettingsError(
            f"preferred_city {raw_city!r} is not a known Indian city. Pick ONE of these: "
            + ", ".join(CITIES) + ". " + one_city_tip)
    s["preferred_city"] = city

    types = s["job_types"]
    if not isinstance(types, list) or not types or any(t not in PRESETS for t in types):
        raise SettingsError("job_types must list one or more of: " + ", ".join(PRESETS))

    years = s["experience_years"]
    if years is not None and (not isinstance(years, (int, float)) or isinstance(years, bool)
                              or not 0 <= years <= 50):
        raise SettingsError("experience_years must be a number from 0 to 50, or null to read it from your resume")

    for key in _BOOLEANS:
        if not isinstance(s[key], bool):
            raise SettingsError(f"{key} must be true or false")
    for key in _LISTS:
        items = s[key]
        if not isinstance(items, list) or not all(isinstance(i, str) and 0 < len(i.strip()) <= 60 for i in items):
            raise SettingsError(f"{key} must be a list of short texts, e.g. [\"Kubernetes Engineer\"]")
        if len(items) > 20:
            raise SettingsError(f"{key} may contain at most 20 entries")
    return s


def load_settings(path=None):
    path = Path(path or os.getenv("MY_SETTINGS_FILE") or SETTINGS_FILE)
    if not path.is_file():
        raise SettingsError(f"{path} is missing. Copy the example from SETUP_GUIDE.md and fill it in.")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SettingsError(f"{path} is not valid JSON (line {exc.lineno}): {exc.msg}") from exc
    return validate_settings(raw)


def profile_experience(path=None):
    """Experience years stored in the profile built from the resume, if any."""
    path = Path(path or PROFILE_FILE)
    try:
        return json.loads(path.read_text(encoding="utf-8"))["candidate"]["experience_years"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def apply_settings(config, settings, profile_years=None, allow_unknown_experience=False):
    """Fill the user-specific parts of the engine configuration."""
    from jobbot.matching.role_presets import role_rules
    years = settings["experience_years"]
    if years is None:
        years = profile_years
    known = years is not None
    if not known and allow_unknown_experience:     # diagnostics that do not filter by experience
        years = 0
    if years is None:
        raise SettingsError("Your experience is unknown: set experience_years in config/my_settings.json "
                            "or put a resume that states it (e.g. '5 years of experience') in the resume/ folder.")
    low, high = math.floor(years), math.ceil(years)
    config["candidate"] = {
        "experience_years": years,
        "preferred_experience": {"minimum": max(0, low - 1), "maximum": high + 2},
        "reject_if_minimum_years_above": high + 2,
        "reject_if_maximum_years_below": max(0, low - 2),
    }
    config["roles"] = role_rules(settings["job_types"], settings["extra_title_keywords"],
                                 settings["exclude_title_keywords"], settings["include_senior_roles"],
                                 settings["include_internships"] or (known and years < 1))
    config["locations"].update(preferred_city=settings["preferred_city"],
                               allow_other_indian_cities=settings["other_indian_cities"],
                               allow_remote_india=settings["remote_jobs"])
    config["walk_in"]["enabled"] = settings["walk_in_alerts"]
    config["walk_in"]["notify_locations"] = ["PREFERRED_CITY"] + (
        ["INDIA_CITY", "INDIA", "REMOTE_INDIA"] if settings["walk_in_other_cities"] else [])
    config["reminders"]["naukri_refresh"]["enabled"] = settings["naukri_reminder"]
    config["notifications"]["daily_summary"]["enabled"] = settings["daily_summary"]
    config["reports"]["fortnightly"]["enabled"] = settings["fortnightly_report"]
    config["settings"] = settings
    return config
