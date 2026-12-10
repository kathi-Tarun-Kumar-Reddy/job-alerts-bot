"""Re-score tracked jobs with the current matcher and thresholds.

Safe by construction:
* never sends Telegram messages;
* never changes notified / ai_status / status / timestamps of user actions, so
  a delivered alert can never be re-sent because of rescoring;
* jobs that newly qualify are only reported (see /latest), not notified.

Usage: python rescore_jobs.py [--all] [--dry-run]
  default : rescore records that have a stored description
  --all   : also rescore title-only records (scored with LIMITED data)
"""
import argparse
import logging

from jobbot.core import state_store
from jobbot.core.config_loader import load_config
from jobbot.matching.freshness import iso_now
from jobbot.job_agent import get_priority
from jobbot.matching.semantic_matcher import JobMatcher

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("ai-rescore")

PROTECTED = ("notified", "ai_status", "status", "notified_at", "applied_at", "saved", "saved_at",
             "apply_clicked_at", "notification_message", "notification_markup", "history")


def job_from_record(job_id, record):
    return {
        "id": job_id,
        "title": record.get("title", ""),
        "company": record.get("company", ""),
        "location": record.get("location", ""),
        "description": record.get("description", ""),
        "url": record.get("url", ""),
        "source": record.get("source", ""),
        "posted": record.get("posted_at"),
    }


def rescore(state, matcher, include_all=False, config=None):
    rescored, upgraded = 0, []
    for job_id, record in state.items():
        if not record.get("title"):
            continue
        if not record.get("description") and not include_all:
            continue
        before = {k: record.get(k) for k in PROTECTED}
        old_priority = record.get("priority")
        result = matcher.match(job_from_record(job_id, record))
        exp = result.get("experience") or {}
        priority = get_priority(result["score"], None if exp.get("status") == "UNKNOWN" else True,
                                result.get("requirements_count"),
                                (result.get("location") or {}).get("status"),
                                result.get("data_quality"), config)
        record.update({
            "match_score": result["score"],
            "responsibility_score": result.get("responsibility_similarity", result["score"]),
            "score_breakdown": result.get("dimensions", {}),
            "matched_skills": result.get("matched_skills", []),
            "missing_skills": result.get("missing_skills", []),
            "matched_requirements": result.get("matched", []),
            "missing_requirements": result.get("missing", []),
            "requirements_count": result.get("requirements_count", 0),
            "data_quality": result.get("data_quality"),
            "experience_label": exp.get("label"),
            "priority": priority,
            "ai_review_status": "REVIEWED_V3",
            "rescored_at": iso_now(),
        })
        if {k: record.get(k) for k in PROTECTED} != before:
            raise RuntimeError("rescoring must not touch lifecycle fields")
        rescored += 1
        if priority != old_priority and not record.get("notified") and priority in ("HIGH", "GOOD_MATCH"):
            upgraded.append((job_id, record.get("title"), priority))
        log.info("RESCORED | %s | %.2f | %s", record.get("title"), result["score"], priority)
    return rescored, upgraded


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    config = load_config()
    dry_run = args.dry_run or bool(config.get("dry_run"))
    path = state_store.state_path()
    with state_store.process_lock(path):
        state = state_store.load_state(path)
        rescored, upgraded = rescore(state, JobMatcher(config=config), args.all, config)
        if not dry_run:
            state_store.save_state(state, path)
    log.info("Jobs rescored: %d (saved: %s)", rescored, not dry_run)
    for job_id, title, priority in upgraded:
        log.info("Now %s but never notified (see /latest): %s [%s]", priority, title, job_id)
    log.info("Notifications sent: 0 | Applications submitted: 0")


if __name__ == "__main__":
    main()
