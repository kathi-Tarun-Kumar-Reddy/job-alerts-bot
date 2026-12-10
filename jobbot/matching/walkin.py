"""Walk-in / hiring-drive detection.

A job counts as a walk-in when its title or description says so ("walk-in",
"walkin", "walk in interview", "hiring drive", "recruitment drive", "virtual drive").
Nothing is invented: the details shown are the sentence(s) of the posting that
mention the walk-in, so dates and venues appear only when the posting states them.
"""
import re

PATTERN = re.compile(
    r"\bwalk[\s-]?ins?\b|\bwalkin\b|\b(?:hiring|recruitment|virtual|weekend|mega)\s+drive\b",
    re.IGNORECASE)
_SENTENCES = re.compile(r"(?<=[.!?\n|])\s+")


def detect(job):
    """None when the job is not a walk-in, else a short excerpt (may be empty)."""
    title = job.get("title") or ""
    description = job.get("description") or ""
    if not PATTERN.search(title) and not PATTERN.search(description):
        return None
    excerpts = []
    for sentence in _SENTENCES.split(description):
        sentence = " ".join(sentence.split())
        if PATTERN.search(sentence) and sentence not in excerpts:
            excerpts.append(sentence)
        if sum(len(e) for e in excerpts) > 240:
            break
    return " … ".join(excerpts)[:300]


def qualifies(job, location_status, score, config):
    """True when a walk-in job must be alerted individually (your city by default)."""
    cfg = config["walk_in"]
    return (cfg["enabled"] and location_status in cfg["notify_locations"]
            and float(score or 0) >= cfg["minimum_score"])
