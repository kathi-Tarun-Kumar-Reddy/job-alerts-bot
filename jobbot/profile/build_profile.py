"""Build config/candidate_profile.json from your resume and my_settings.yml.

Runs at the start of every scheduled run but rebuilds only when your resume or
settings changed. Nothing is invented: skills are those named in your resume,
experience is the figure your resume states (or experience_years from your
settings), and personal details (name, email, phone, links) are never stored.

If your resume or settings have a problem, the exact fix is sent to Telegram once
(not every hour) and the command exits with SETUP_PROBLEM (3), so the scheduled run
stops quietly instead of failing until you fix it.

Usage
  python -m jobbot.profile.build_profile            rebuild if needed, then tell you on Telegram
  python -m jobbot.profile.build_profile --preview  show the profile and send it to Telegram; write nothing
"""
import argparse
import hashlib
import json
import logging
import re
import sys

from jobbot.core import settings as user_settings
from jobbot.core.settings import SettingsError, load_settings
from jobbot.core.state_store import atomic_write_json, load_bot_state, save_bot_state
from jobbot.matching.freshness import iso_now
from jobbot.matching.role_presets import PRESETS, target_roles
from jobbot.matching.semantic_matcher import _COMPILED
from jobbot.profile.resume_reader import ResumeError, read_resume

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("build-profile")

PROFILE_VERSION = 1
SETUP_PROBLEM = 3
_EXPERIENCE = [
    re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*\+?\s*(?:years?|yrs?)(?:\s*(?:and|&)?\s*(\d{1,2})\s*months?)?"
               r"\s+(?:of\s+)?(?:total\s+|overall\s+|professional\s+|industry\s+|relevant\s+|hands[- ]on\s+|it\s+)?"
               r"(?:work\s+)?experience"),
    re.compile(r"experience\s*(?:of|:|-)?\s*(\d{1,2}(?:\.\d{1,2})?)\s*\+?\s*(?:years?|yrs?)"
               r"(?:\s*(?:and|&)?\s*(\d{1,2})\s*months?)?"),
]
_FRESHER = re.compile(r"\bfresher\b|\bfresh graduate\b|\brecent graduate\b|\bno (?:prior )?work experience\b")
_PERSONAL = re.compile(r"\S+@\S+|\+?\d[\d\s().-]{8,}\d|https?://\S+|www\.\S+|linkedin\.com\S*|github\.com\S*")
_ACTION = re.compile(r"^(?:designed|developed|built|implemented|managed|maintained|automated|deployed|created|"
                     r"led|migrated|optimi[sz]ed|improved|configured|monitored|supported|troubleshot|"
                     r"troubleshooting|worked|working|responsible|handled|analy[sz]ed|tested|wrote|integrated|"
                     r"administered|resolved|delivered|collaborated|reduced|set up|setting up|performed|"
                     r"provided|ensured|coordinated|prepared|executed|trained|mentored|owned)\b")


def experience_from_text(text):
    """Total experience stated in the resume, in years, or None."""
    lower = (text or "").lower()
    values = []
    for pattern in _EXPERIENCE:
        for match in pattern.finditer(lower):
            years = float(match.group(1)) + (int(match.group(2)) / 12 if match.group(2) else 0)
            if 0 < years <= 45:
                values.append(round(years, 1))
    if values:
        return max(values)     # the total is the largest figure; skill-specific ones are smaller
    if _FRESHER.search(lower):
        return 0
    return None


def skills_from_text(text):
    """(primary, secondary): skills named at least twice vs once."""
    lower = (text or "").lower()
    counts = {name: len(pattern.findall(lower)) for name, pattern in _COMPILED.items()}
    primary = sorted(n for n, c in counts.items() if c >= 2)
    secondary = sorted(n for n, c in counts.items() if c == 1)
    return primary, secondary


def responsibilities_from_text(text, limit=25):
    """Achievement / duty lines, with personal details removed."""
    picked, seen = [], set()
    for raw in re.split(r"\n+|[•●▪■◦]", text or ""):
        line = re.sub(r"^[\s\-–*>·o]+", "", raw).strip()
        line = _PERSONAL.sub("", line)
        line = re.sub(r"\s+", " ", line).strip(" ,;")
        words = line.split()
        if not 6 <= len(words) <= 45:
            continue
        lower = line.lower()
        has_skill = any(p.search(lower) for p in _COMPILED.values())
        if not (_ACTION.search(lower) or has_skill):
            continue
        key = lower[:80]
        if key not in seen:
            seen.add(key)
            picked.append(line[:300])
        if len(picked) >= limit:
            break
    return picked


def build(settings, text, source):
    years = settings["experience_years"]
    years_source = "my_settings.yml"
    if years is None:
        years = experience_from_text(text)
        years_source = "resume"
    if years is None:
        raise SettingsError("Your resume does not state your total experience (e.g. '4 years of experience'). "
                            "Set experience_years in config/my_settings.yml.")
    primary, secondary = skills_from_text(text)
    if len(primary) + len(secondary) < 3:
        raise ResumeError("Fewer than 3 technical skills were recognised in your resume. Check that the file "
                          "is your resume and that it is text, not a scanned image.")
    return {
        "_note": "Generated from your resume by jobbot/profile/build_profile.py. Do not edit: change your "
                 "resume or config/my_settings.yml instead.",
        "generated": {"version": PROFILE_VERSION, "from": source, "at": iso_now(),
                      "fingerprint": fingerprint(settings, text), "experience_from": years_source},
        "candidate": {"experience_years": years,
                      "target_roles": settings["target_roles"] or target_roles(settings["job_types"])},
        "technical_skills": {"primary": primary, "secondary": secondary},
        "responsibilities": responsibilities_from_text(text),
    }


def fingerprint(settings, text):
    data = json.dumps({"v": PROFILE_VERSION, "settings": settings, "resume": text}, sort_keys=True)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def summary(profile, settings):
    from jobbot.telegram.telegram_notifier import esc
    c, skills = profile["candidate"], profile["technical_skills"]
    found = skills["primary"] + skills["secondary"]
    places = [settings["preferred_city"]] + (["other Indian cities"] if settings["other_indian_cities"] else []) \
        + (["remote (India)"] if settings["remote_jobs"] else [])
    return "\n".join([
        "<b>✅ Your job-alert profile</b>",
        f"📍 Locations: {esc(', '.join(places))}",
        "💼 Job types: " + esc(", ".join(PRESETS[t]["label"] for t in settings["job_types"])),
        f"🧭 Experience: {c['experience_years']:g} years (from {esc(profile['generated']['experience_from'])})",
        f"🛠 Skills found ({len(found)}): " + esc(", ".join(found[:40])) + (" …" if len(found) > 40 else ""),
        "🎯 Target roles: " + esc(", ".join(c["target_roles"][:8])),
        f"📄 Read from: {esc(profile['generated']['from'])}",
        "",
        "Not right? Edit config/my_settings.yml (or update your resume) and commit. "
        "The profile is rebuilt automatically on the next run.",
    ])


def load_existing(path=None):
    try:
        return json.loads((path or user_settings.PROFILE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main(argv=None, client=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--preview", action="store_true", help="show the profile and send it to Telegram; write nothing")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        text, source = read_resume()
        current = load_existing()
        if not args.preview and current and current.get("generated", {}).get("fingerprint") == fingerprint(settings, text):
            log.info("Profile is up to date")
            return 0
        profile = build(settings, text, source)
    except (SettingsError, ResumeError) as exc:
        log.error("SETUP PROBLEM: %s", exc)
        if args.preview:
            return 1
        _report_problem(str(exc), client)
        return SETUP_PROBLEM
    _report_problem(None, client)
    message = summary(profile, settings)
    log.info("Profile: %d skills, %s years, roles: %s", len(profile["technical_skills"]["primary"])
             + len(profile["technical_skills"]["secondary"]), profile["candidate"]["experience_years"],
             ", ".join(profile["candidate"]["target_roles"][:4]))
    if not args.preview:
        atomic_write_json(user_settings.PROFILE_FILE, profile)
        log.info("Wrote %s", user_settings.PROFILE_FILE)
    from jobbot.telegram.telegram_notifier import send_text
    if (client or _client()).configured:
        send_text(message, parse_mode="HTML", client=client)
    return 0


def _report_problem(problem, client=None):
    """Tell the user about a new setup problem once; remember it so the hourly run stays quiet."""
    bot_state = load_bot_state()
    if bot_state.get("last_setup_problem") == problem:
        return
    if problem:
        from jobbot.telegram.telegram_notifier import esc, send_text
        if (client or _client()).configured:
            send_text("<b>⚠️ Your job bot needs one fix</b>\n\n" + esc(problem)
                      + "\n\nFix it in your GitHub copy and click <b>Commit changes</b>. "
                        "The bot checks again by itself within a few minutes. "
                        "No job alerts are sent until this is fixed.", parse_mode="HTML", client=client)
    bot_state["last_setup_problem"] = problem
    save_bot_state(bot_state)


def _client():
    from jobbot.telegram.telegram_notifier import TelegramClient
    return TelegramClient()


if __name__ == "__main__":
    sys.exit(main())
