"""Your personal settings: config/my_settings.yml (the one file every user edits).

The file is YAML so it can carry # comments that explain every choice. An older
config/my_settings.json is still read when no .yml file exists.

load_settings() validates the file and explains every mistake in plain words.
apply_settings() turns it into the engine configuration (roles, city,
experience bands, alerts) that config/config.json does not hard-code.
"""
import difflib
import json
import math
import os
from pathlib import Path

SETTINGS_FILE = Path("config/my_settings.yml")
LEGACY_SETTINGS_FILE = Path("config/my_settings.json")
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
    "daily_summary": True,
    "fortnightly_report": True,
}
# Settings that older copies may still have; accepted and ignored so they never break a run.
RETIRED_SETTINGS = {"naukri_reminder"}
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


MAX_CITIES = 5
_CITY_TIP = ('Examples: "preferred_city": "Hyderabad" or "preferred_city": ["Hyderabad", "Bengaluru", "Chennai"] '
             f'(up to {MAX_CITIES} cities). To get jobs from every Indian city, keep your own city(s) here '
             'and set "other_indian_cities": true.')


def _preferred_cities(value, known):
    """One city, a list of cities, or "A, B, C" -> canonical city names."""
    if isinstance(value, str):
        names = [n for n in (part.strip() for part in value.replace(";", ",").split(",")) if n]
    elif isinstance(value, list) and all(isinstance(n, str) for n in value):
        names = [n.strip() for n in value if n.strip()]
    else:
        raise SettingsError("preferred_city must be a city name or a list of city names. " + _CITY_TIP)
    if not names:
        raise SettingsError("preferred_city is empty. " + _CITY_TIP)
    cities, unknown = [], []
    for name in names:
        city = _canonical_city(name)
        if not city:
            unknown.append(name)
        elif city not in cities:
            cities.append(city)
    if unknown:
        raise SettingsError(f"preferred_city: {', '.join(repr(u) for u in unknown)} is not a known Indian city. "
                            "Known cities: " + ", ".join(known) + ". " + _CITY_TIP)
    if len(cities) > MAX_CITIES:
        raise SettingsError(f"preferred_city lists {len(cities)} cities; the maximum is {MAX_CITIES}. " + _CITY_TIP)
    return cities


_TRUE, _FALSE = {"true", "yes", "y", "on", "1"}, {"false", "no", "n", "off", "0"}
_JOB_TYPE_ALIASES = {
    "devops": "devops_cloud", "cloud": "devops_cloud", "sre": "devops_cloud", "devops/cloud": "devops_cloud",
    "developer": "software", "software developer": "software", "software engineer": "software",
    "ml": "ml_ai", "ai": "ml_ai", "ml/ai": "ml_ai", "machine learning": "ml_ai",
    "qa": "qa_testing", "testing": "qa_testing", "tester": "qa_testing",
    "support": "it_support", "it": "it_support", "cyber security": "security", "cybersecurity": "security",
}


def _forgive(s):
    """Accept the small slips people make when editing JSON by hand."""
    for key in _BOOLEANS:
        value = s[key]
        if isinstance(value, str) and value.strip().lower() in _TRUE | _FALSE:
            s[key] = value.strip().lower() in _TRUE
    years = s["experience_years"]
    if isinstance(years, str):
        text = years.strip().lower().replace("years", "").replace("year", "").strip()
        if text in ("", "null", "none", "auto"):
            s["experience_years"] = None
        else:
            try:
                s["experience_years"] = float(text)
            except ValueError:
                pass
    types = s["job_types"]
    if isinstance(types, str):
        types = [t for t in types.split(",")]
    if isinstance(types, list):
        s["job_types"] = [_JOB_TYPE_ALIASES.get(t.strip().lower(), t.strip().lower().replace(" ", "_"))
                          if isinstance(t, str) else t for t in types]
    for key in _LISTS:
        if isinstance(s[key], str):
            s[key] = [p.strip() for p in s[key].split(",") if p.strip()]
    return s


def validate_settings(raw):
    from jobbot.matching.role_presets import PRESETS
    from jobbot.matching.location_utils import CITIES
    if not isinstance(raw, dict):
        raise SettingsError("my_settings.yml must contain lines like  preferred_city: Hyderabad")
    raw = {k.strip().lower() if isinstance(k, str) else k: v for k, v in raw.items()}
    raw = {k: v for k, v in raw.items() if k not in RETIRED_SETTINGS}
    unknown = sorted(k for k in raw if k not in DEFAULT_SETTINGS and not str(k).startswith("_"))
    if unknown:
        hints = []
        for k in unknown:
            close = difflib.get_close_matches(str(k), DEFAULT_SETTINGS, n=1)
            hints.append(f"{k!r} (did you mean {close[0]!r}?)" if close else repr(k))
        raise SettingsError("Unknown setting(s) in my_settings.yml: " + ", ".join(hints)
                            + ". Setting names must be spelled exactly as in the file you copied.")
    s = _forgive({**DEFAULT_SETTINGS, **{k: v for k, v in raw.items() if not k.startswith("_")}})

    cities = _preferred_cities(s["preferred_city"], CITIES)
    s["preferred_cities"] = cities
    s["preferred_city"] = ", ".join(cities)

    types = s["job_types"]
    if not isinstance(types, list) or not types or any(t not in PRESETS for t in types):
        bad = [t for t in types if t not in PRESETS] if isinstance(types, list) else [types]
        raise SettingsError("job_types must list one or more of: " + ", ".join(PRESETS)
                            + (f" (not understood: {', '.join(map(repr, bad))})" if bad else "")
                            + '. Example: "job_types": ["software", "data"]')

    years = s["experience_years"]
    if years is not None and (not isinstance(years, (int, float)) or isinstance(years, bool)
                              or not 0 <= years <= 50):
        raise SettingsError("experience_years must be a number from 0 to 50, or null to read it from your resume. "
                            'Examples: "experience_years": 3   "experience_years": 4.5   "experience_years": null')

    for key in _BOOLEANS:
        if not isinstance(s[key], bool):
            raise SettingsError(f"{key} must be true or false, without quotes. Example: \"{key}\": true")
    for key in _LISTS:
        items = s[key]
        if not isinstance(items, list) or not all(isinstance(i, str) and 0 < len(i.strip()) <= 60 for i in items):
            raise SettingsError(f"{key} must be a list of short texts (60 characters at most each), "
                                f"e.g. \"{key}\": [\"Kubernetes Engineer\"] or [] for none")
        if len(items) > 20:
            raise SettingsError(f"{key} may contain at most 20 entries")
    return s


def settings_path(path=None):
    """The settings file in use: an explicit path, $MY_SETTINGS_FILE, my_settings.yml or the older .json."""
    if path or os.getenv("MY_SETTINGS_FILE"):
        return Path(path or os.getenv("MY_SETTINGS_FILE"))
    return SETTINGS_FILE if SETTINGS_FILE.is_file() or not LEGACY_SETTINGS_FILE.is_file() else LEGACY_SETTINGS_FILE


def load_settings(path=None):
    path = settings_path(path)
    if not path.is_file():
        raise SettingsError(f"{path} is missing. Copy it from the original project (config/my_settings.yml).")
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SettingsError(_json_help(path, text, exc)) from exc
    else:
        raw = _read_yaml(path, text)
    return validate_settings(raw)


def _read_yaml(path, text):
    import yaml
    if "\t" in text:
        line = text[:text.index("\t")].count("\n") + 1
        raise SettingsError(f"{path} line {line} contains a Tab. Use spaces only (or no indent at all).")
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        lineno = mark.line + 1 if mark else 0
        lines = text.splitlines()
        line = lines[lineno - 1].strip() if 0 < lineno <= len(lines) else ""
        tip = ("Each setting must look like  name: value  with a space after the colon. "
               "Lists look like  [Hyderabad, Chennai]  with matching [ ] brackets. "
               "Put text containing a colon or # in quotes.")
        if any(q in text for q in "\u201c\u201d\u2018\u2019"):
            tip = "It contains curly quotes (\u201c \u201d). Use plain quotes \" or none at all."
        raise SettingsError(f"{path} has a typing mistake near line {lineno}.\n"
                            f"    Line {lineno}: {line[:120]}\n    How to fix: {tip}") from exc
    if raw is None:
        raise SettingsError(f"{path} is empty. Copy it from the original project (config/my_settings.yml).")
    for key, value in (raw.items() if isinstance(raw, dict) else []):
        if value is None and key != "experience_years":
            raise SettingsError(f"{key} has no value. Write it on the same line, e.g.  {key}: "
                                + {"preferred_city": "Hyderabad"}.get(key, "yes"))
    return raw


def _json_help(path, text, exc):
    """Explain a JSON syntax error in plain words, with the line that is wrong."""
    lines = text.splitlines()
    line = lines[exc.lineno - 1].strip() if 0 < exc.lineno <= len(lines) else ""
    previous = next((lines[i].strip() for i in range(exc.lineno - 2, -1, -1) if lines[i].strip()), "")
    if any(q in text for q in "\u201c\u201d\u2018\u2019"):
        tip = "It contains curly quotes (\u201c \u201d). Use plain straight quotes \" only."
    elif line.startswith(("}", "]")) and previous.endswith(","):
        tip = "Remove the comma at the end of the line before it: the last item must not end with a comma."
    elif exc.msg.startswith("Expecting ',' delimiter"):
        tip = "A comma is missing at the end of the line before it (every line except the last needs one)."
    elif exc.msg.startswith("Expecting property name") or exc.msg.startswith("Expecting value"):
        tip = ('Text must be in straight double quotes ("Hyderabad"), but true, false, null and numbers '
               "must not be. Check for a missing quote or an extra comma.")
    else:
        tip = "Compare this line with the examples in SETUP_GUIDE.md, step 3."
    return (f"{path} has a typing mistake on line {exc.lineno}: {exc.msg}.\n"
            f"    Line {exc.lineno}: {line[:120]}\n    How to fix: {tip}")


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
        raise SettingsError("Your experience is unknown: set experience_years in config/my_settings.yml "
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
                               preferred_cities=settings["preferred_cities"],
                               allow_other_indian_cities=settings["other_indian_cities"],
                               allow_remote_india=settings["remote_jobs"])
    config["walk_in"]["enabled"] = settings["walk_in_alerts"]
    config["walk_in"]["notify_locations"] = ["PREFERRED_CITY"] + (
        ["INDIA_CITY", "INDIA", "REMOTE_INDIA"] if settings["walk_in_other_cities"] else [])
    config["notifications"]["daily_summary"]["enabled"] = settings["daily_summary"]
    config["reports"]["fortnightly"]["enabled"] = settings["fortnightly_report"]
    config["settings"] = settings
    return config
