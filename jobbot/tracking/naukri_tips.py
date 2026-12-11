"""Daily Naukri tips for the 9 AM reminder: what helps recruiters find your profile and call you.

One tip a day, in rotation. Tips come from Naukri's own blog and resume guides where
possible (each tip names its source); a few are filled in from your profile and from
the job descriptions the bot has scored, so they are specific to you.

Nothing here logs in to Naukri or changes your profile: you make the edits yourself.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone

from jobbot.matching.freshness import parse_timestamp

NAUKRI_BLOG_BEST = "https://www.naukri.com/blog/best-practices-for-your-naukri-profile"
NAUKRI_BLOG_DEMAND = "https://www.naukri.com/blog/the-hidden-demand-for-candidates-on-naukri"
NAUKRI_RESUME_GUIDE = "https://resume.naukri.com/guides/2021/07/29/advanced-techniques-to-optimize-your-cv"
NAUKRI_CALLBACK = "https://www.naukri.com/career-advice/infographic-why-the-recruiters-did-not-call-you-back"
JOBRISE_GUIDE = "https://jobrise.io/blog/naukri-profile-tips-2026"


def skills_in_demand(state, profile, now=None, days=14, limit=6):
    """Skills that recent matching jobs asked for and your profile does not list, most frequent first."""
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    have = {s.lower() for s in _profile_skills(profile)}
    counts = Counter()
    for record in state.values():
        if not isinstance(record, dict) or not record.get("notified"):
            continue
        seen = parse_timestamp(record.get("discovered_at"))
        if not seen or seen < since:
            continue
        for skill in record.get("missing_skills") or []:
            if skill.lower() not in have:
                counts[skill] += 1
    return [skill for skill, _ in counts.most_common(limit)]


def _profile_skills(profile):
    skills = (profile or {}).get("technical_skills", {})
    return list(skills.get("primary", [])) + list(skills.get("secondary", []))


def suggested_headline(profile, city):
    c = (profile or {}).get("candidate", {})
    role = (c.get("target_roles") or ["Software Engineer"])[0]
    years = c.get("experience_years")
    skills = (profile or {}).get("technical_skills", {}).get("primary", [])[:6]
    parts = [role]
    if years is not None:
        parts.append(f"{years:g}+ yrs")
    if skills:
        parts.append(", ".join(skills))
    if city:
        parts.append(city)
    return " | ".join(parts)[:250]


def tips(profile, state, city, now=None):
    """All tips as (title, body, source_url). Body is plain text (escaped by the caller)."""
    skills = _profile_skills(profile)
    demand = skills_in_demand(state, profile, now)
    certs = (profile or {}).get("certifications") or []
    years = (profile or {}).get("candidate", {}).get("experience_years")
    return [
        ("Resume headline = what recruiters search",
         "Keep it under 250 characters, with your role, experience and top skills. Suggested:\n"
         + suggested_headline(profile, city), NAUKRI_RESUME_GUIDE),
        ("Key skills: use the exact words recruiters type",
         "Recruiters search by keyword, and profiles without key skills are often left out of results. "
         "List tools one by one (e.g. " + ", ".join(skills[:8] or ["Python", "SQL", "AWS"]) + ") "
         "rather than one broad word.", NAUKRI_BLOG_BEST),
        ("Skills employers asked for this fortnight",
         ("Matching jobs you were alerted to asked for: " + ", ".join(demand)
          + ". If you have real experience with any of them, add it to Key skills and your resume. "
            "Never add a skill you don't have.") if demand else
         "No clear gaps in recent matching jobs. Keep your Key skills aligned with the jobs you apply for.",
         JOBRISE_GUIDE),
        ("Profile strength above 90%",
         "Fill every section: employment, projects, education, IT skills (with version and years) and "
         "certifications. Most people complete only part of the profile and never return to it.",
         NAUKRI_RESUME_GUIDE),
        ("Be an active candidate",
         "Recruiters search the database without posting jobs and tend to contact active candidates. "
         "Log in, and update a field so 'Profile last updated' shows today.", NAUKRI_BLOG_DEMAND),
        ("Profile summary with numbers",
         "3-4 lines: your years"
         + (f" ({years:g})" if years is not None else "")
         + ", what you work on, and one or two measurable results, e.g. 'cut report run time "
           "from 2 hours to 15 minutes'. Use only real figures.", NAUKRI_BLOG_BEST),
        ("Mirror 5 job descriptions you want",
         "Pick five jobs you'd love, note the skills and phrases they repeat, and make sure each one you "
         "really have appears in your headline, summary, key skills or project lines.", JOBRISE_GUIDE),
        ("Fill the fields recruiters filter on",
         f"Education, current location, preferred locations ({city or 'your city'}), notice period and expected salary "
         "must be filled correctly: recruiters filter on them, and a blank field can hide your profile.",
         NAUKRI_BLOG_BEST),
        ("Show your certifications",
         ("Add " + "; ".join(certs[:3]) + " under Certifications, with the same names as on your resume.")
         if certs else "Add any certification you hold (cloud, data, testing, security) under Certifications.",
         NAUKRI_BLOG_BEST),
        ("Project lines: tool + action + result",
         "For each project write what you built, with which tools, and the outcome, e.g. 'Built a "
         "payments API in Java and Spring Boot serving 1M requests a day'. Use only real work.",
         NAUKRI_CALLBACK),
        ("A resume recruiters' software can read",
         "Upload a text-based PDF (not a scan) with the same keywords as your profile, simple headings and "
         "no tables or images for key facts. Name the file by role, e.g. Java_Developer_3yrs.pdf.",
         NAUKRI_RESUME_GUIDE),
        ("Answer recruiters the same day",
         "Check Naukri messages and 'Recruiter actions' daily and reply quickly, even to say no. "
         "Keep your phone number and email on the profile current.", NAUKRI_CALLBACK),
    ]


def tip_of_the_day(profile, state, city, now=None):
    now = now or datetime.now(timezone.utc)
    all_tips = tips(profile, state, city, now)
    return all_tips[now.toordinal() % len(all_tips)]
