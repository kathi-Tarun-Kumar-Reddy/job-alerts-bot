"""Persistent state: atomic JSON writes, validation, locking and dry-run isolation.

Single writer per file (so git never sees conflicting edits):
  state_v2.json     {job_id: record}  written only by the pipeline
                    (check_new_jobs / job_agent / rescore_jobs). Old records are read as-is.
  applications.json {job_id: {status, saved, applied_at, history, ...}} written only
                    by your Telegram actions (telegram_bot). It overrides
                    the lifecycle fields of the matching state_v2 record.
  health.json       compact operational snapshot, committed only when a source's
                    status changes or every 6 hours (used by /status if the cache is lost).
  bot_state.json    per-run metadata (source health, Telegram offset, counters);
                    kept in the Actions cache, never committed.
"""
import contextlib
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

PRODUCTION_STATE = Path("data/state_v2.json")
PRODUCTION_BOT_STATE = Path("data/bot_state.json")
PRODUCTION_QUEUE = Path("data/eligible_jobs.json")
PRODUCTION_APPLICATIONS = Path("data/applications.json")
PRODUCTION_HEALTH = Path("data/health.json")

_THREAD_LOCKS = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def state_path():
    return Path(os.getenv("JOB_STATE_FILE", str(PRODUCTION_STATE)))


def bot_state_path():
    return Path(os.getenv("BOT_STATE_FILE", str(PRODUCTION_BOT_STATE)))


def queue_path():
    return Path(os.getenv("JOB_QUEUE_FILE", str(PRODUCTION_QUEUE)))


def applications_path():
    return Path(os.getenv("APPLICATIONS_FILE", str(PRODUCTION_APPLICATIONS)))


def health_path():
    return Path(os.getenv("HEALTH_FILE", str(PRODUCTION_HEALTH)))


def assert_dry_run_isolated(dry_run, *paths):
    """Dry runs must never point at production files."""
    if not dry_run:
        return
    production = {p.resolve() for p in (PRODUCTION_STATE, PRODUCTION_BOT_STATE, PRODUCTION_QUEUE,
                                        PRODUCTION_APPLICATIONS, PRODUCTION_HEALTH)}
    resolved = [Path(p).resolve() for p in paths]
    if any(p in production for p in resolved):
        raise RuntimeError("DRY_RUN requires separate test queue and state files")
    if len(set(resolved)) != len(resolved):
        raise RuntimeError("Queue and state files must be different")


def load_json(path, default):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def validate_state(state):
    if not isinstance(state, dict):
        raise ValueError("Job state must be a JSON object")
    for key, record in state.items():
        if not isinstance(key, str) or not isinstance(record, dict):
            raise ValueError(f"Invalid job state record: {str(key)[:80]}")
    return state


def load_state(path=None):
    return validate_state(load_json(path or state_path(), {}))


def save_state(state, path=None):
    atomic_write_json(path or state_path(), validate_state(state))


def load_applications(path=None):
    return validate_state(load_json(path or applications_path(), {}))


def save_applications(apps, path=None):
    atomic_write_json(path or applications_path(), validate_state(apps))


def merged(record, app):
    """A job record with the user's application overlay applied."""
    if not app:
        return record
    combined = dict(record or {})
    combined.update(app)
    return combined


def load_bot_state(path=None):
    data = load_json(path or bot_state_path(), {})
    if not isinstance(data, dict):
        raise ValueError("bot_state.json must be a JSON object")
    return data


def save_bot_state(data, path=None):
    """bot_state.json changes every run, so GitHub Actions persists it with
    actions/cache rather than git (no commit every ten minutes). Losing it is
    safe: health counters restart and Telegram re-delivers unconfirmed updates,
    whose handling is idempotent."""
    atomic_write_json(path or bot_state_path(), data)
    return True


@contextlib.contextmanager
def process_lock(path=None, stale_seconds=1800, wait_seconds=0.0):
    """Exclusive lock (thread lock + lock file next to the state file).

    wait_seconds=0 fails immediately when held (pipeline runs); the Telegram bot
    waits briefly instead. GitHub Actions also uses a concurrency group, so
    scheduled runs never overlap.
    """
    lock = Path(str(path or state_path()) + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCKS_GUARD:
        thread_lock = _THREAD_LOCKS.setdefault(str(lock.resolve()), threading.Lock())
    if wait_seconds > 0:
        acquired = thread_lock.acquire(timeout=wait_seconds)
    else:
        acquired = thread_lock.acquire(blocking=False)
    if not acquired:
        raise RuntimeError(f"Another task holds {lock}")
    try:
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > stale_seconds:
                        lock.unlink(missing_ok=True)
                        continue
                except FileNotFoundError:
                    continue
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"Another run holds {lock}; refusing to run concurrently")
                time.sleep(0.1)
        try:
            os.write(fd, datetime.now(timezone.utc).isoformat().encode())
            os.close(fd)
            yield
        finally:
            lock.unlink(missing_ok=True)
    finally:
        thread_lock.release()
