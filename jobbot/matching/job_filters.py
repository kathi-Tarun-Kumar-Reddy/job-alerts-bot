"""Hard filters: role, location and experience. All rules come from config.json."""
import re

from jobbot.core.config_loader import get_config
from jobbot.matching.location_utils import ELIGIBLE_STATUSES, FOREIGN, UNKNOWN, classify_location

COMPATIBLE = "COMPATIBLE"
STRETCH = "STRETCH"
INCOMPATIBLE = "INCOMPATIBLE"
EXPERIENCE_UNKNOWN = "UNKNOWN"

_NUM = r"(\d{1,2}(?:\.\d)?)"
_YEARS = r"\+?\s*(?:years?|yrs?)\b"
_RANGE = re.compile(_NUM + r"\s*(?:-|–|—|to)\s*" + _NUM + r"\s*" + _YEARS)
_MIN_PATTERNS = [
    re.compile(_NUM + r"\s*\+\s*(?:years?|yrs?)\b"),
    re.compile(r"(?:minimum|min\.?|at least|atleast)\s*(?:of\s*)?" + _NUM + r"\s*" + _YEARS),
    re.compile(_NUM + r"\s*(?:or more|and above|plus)\s*(?:years?|yrs?)\b"),
    re.compile(_NUM + r"\s*(?:years?|yrs?)\s*(?:of\s+)?(?:relevant\s+|overall\s+|total\s+|hands-on\s+|professional\s+)?(?:experience|exp)\b"),
]
_SLUG_RANGE = re.compile(r"(\d{1,2})-to-(\d{1,2})-years?")


def _cfg(config):
    return config if config is not None else get_config()


# ----------------------------------------------------------------- role
def role_allowed(job, config=None):
    roles = _cfg(config)["roles"]
    title = (job.get("title") or "").lower()
    if not title:
        return False
    if any(x in title for x in roles["excluded_titles"]):
        return False
    if any(x in title for x in roles["excluded_seniority"]):
        return False
    return any(re.search(p, title) for p in roles["target_patterns"])


# ------------------------------------------------------------- location
def _preferred(locations):
    return locations.get("preferred_cities") or locations.get("preferred_city")


def job_location(job, config=None):
    """Classify the job's location (cached on the job dict)."""
    if "location_info" not in job:
        india_source = job.get("source", "").lower() in ("naukri", "naukri email alert")
        job["location_info"] = classify_location(job.get("location", ""), india_source=india_source,
                                                 preferred_city=_preferred(_cfg(config)["locations"]))
    return job["location_info"]


def location_allowed(job, config=None):
    """True for India locations, False for explicitly foreign, None when unknown."""
    cfg = _cfg(config)["locations"]
    info = job_location(job, config)
    status = info["status"]
    if status == FOREIGN:
        return False
    if status == UNKNOWN:
        return None if cfg.get("unknown_location_policy", "review") == "review" else False
    if status == "REMOTE_INDIA" and not cfg.get("allow_remote_india", True):
        return False
    if status in ("INDIA_CITY", "INDIA") and not cfg.get("allow_other_indian_cities", True):
        return False
    return status in ELIGIBLE_STATUSES


# ----------------------------------------------------------- experience
def parse_experience(text):
    """Return (minimum, maximum) years requested, maximum may be None. None if absent."""
    lower = (text or "").lower()
    if not lower:
        return None
    slug = _SLUG_RANGE.search(lower)
    if slug:
        low, high = int(slug.group(1)), int(slug.group(2))
        if low <= high <= 40:
            return (low, high)
    for match in _RANGE.finditer(lower):
        low, high = float(match.group(1)), float(match.group(2))
        if low <= high <= 40:
            return (low, high)
    minimums = []
    for pattern in _MIN_PATTERNS:
        for match in pattern.finditer(lower):
            value = float(match.group(1))
            if 0 < value <= 15:  # "25 years of experience" is usually company boilerplate
                minimums.append(value)
    if minimums:
        # The overall requirement is normally the largest "N+ years" figure.
        return (max(minimums), None)
    return None


def experience_check(job, config=None):
    cand = _cfg(config)["candidate"]
    years = cand["experience_years"]
    pref = cand["preferred_experience"]
    text = " ".join(filter(None, [job.get("experience_text", ""), job.get("title", ""),
                                  job.get("url", ""), job.get("description", "")]))
    parsed = parse_experience(text)
    if parsed is None:
        return {"status": EXPERIENCE_UNKNOWN, "minimum": None, "maximum": None,
                "score": 0.5, "label": "Not stated"}
    low, high = parsed
    label = f"{low:g}-{high:g} years" if high is not None else f"{low:g}+ years"
    if low > cand["reject_if_minimum_years_above"] or (
            high is not None and high < cand["reject_if_maximum_years_below"]):
        return {"status": INCOMPATIBLE, "minimum": low, "maximum": high, "score": 0.0, "label": label}
    if low <= years and (high is None or high >= years):
        score = 1.0
    elif low <= pref["maximum"] and (high is None or high >= pref["minimum"]):
        score = 0.7
    else:
        score = 0.4
    status = COMPATIBLE if score == 1.0 else STRETCH
    return {"status": status, "minimum": low, "maximum": high, "score": score, "label": label}
