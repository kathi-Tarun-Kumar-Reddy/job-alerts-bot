"""Naukri and LinkedIn jobs from the user's own job-alert emails (read-only IMAP).

Neither site permits automated crawling, so job links are taken from the alert
emails they send to the user. The mailbox is opened read-only (EXAMINE and
BODY.PEEK), so nothing is marked as read, moved or deleted. Credentials come
from the IMAP_USER / IMAP_PASSWORD environment variables (GitHub Secrets).
"""
import email
import email.policy
import html
import imaplib
import os
import re
import ssl
from datetime import timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

from jobbot.matching.freshness import now_utc
from jobbot.sources.linkedin_adapter import normalize_linkedin_url
from jobbot.matching.location_utils import extract_cities
from jobbot.sources.naukri_adapter import metadata_from_slug, normalize_naukri_url

SOURCE_LINKEDIN = "LinkedIn email alert"
SOURCE_NAUKRI = "Naukri email alert"

_URL = re.compile(r"https://[^\s\"'<>]+")
_JOB_PATH = re.compile(r"/job-listings-|/jobs/view/")
_NOISE_ANCHORS = {"apply", "apply now", "view job", "view", "see job", "see all jobs", "easy apply",
                  "view details", "unsubscribe", "manage alerts", "more jobs", "save", "share"}
_EXPERIENCE = re.compile(r"(\d{1,2}\s*(?:-|to)\s*\d{1,2}\s*(?:yrs?|years?)|\d{1,2}\s*\+\s*(?:yrs?|years?))", re.I)


class _Tokenizer(HTMLParser):
    """Turns HTML into a flat list of ("link", href, text) and ("text", value) tokens."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tokens = []
        self._href = None
        self._anchor = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head"):
            self._skip += 1
        elif tag == "a":
            self._href = dict(attrs).get("href")
            self._anchor = []
        elif tag in ("br", "p", "div", "tr", "td", "li", "h1", "h2", "h3", "table"):
            self.tokens.append(("break",))

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head"):
            self._skip = max(0, self._skip - 1)
        elif tag == "a" and self._href is not None:
            self.tokens.append(("link", self._href, " ".join(self._anchor).strip()))
            self._href = None

    def handle_data(self, data):
        if self._skip:
            return
        text = re.sub(r"\s+", " ", data).strip()
        if not text:
            return
        if self._href is not None:
            self._anchor.append(text)
        else:
            self.tokens.append(("text", text))


def _unwrap(url):
    """Pull a Naukri/LinkedIn URL out of a click-tracking wrapper without fetching it."""
    url = html.unescape((url or "").strip())
    parsed = urlparse(url)
    if _JOB_PATH.search(parsed.path or ""):
        return url
    for values in parse_qs(parsed.query).values():
        for value in values:
            candidate = unquote(value)
            if candidate.startswith("https://") and _JOB_PATH.search(urlparse(candidate).path or ""):
                return candidate
    return url


def _normalize(url):
    url = _unwrap(url)
    for kind, fn in (("linkedin", normalize_linkedin_url), ("naukri", normalize_naukri_url)):
        try:
            return kind, fn(url)
        except ValueError:
            continue
    return None, None


def _split_context(chunks):
    parts = []
    for chunk in chunks:
        parts.extend(p.strip() for p in re.split(r"\s*[·|•]\s*", chunk) if p.strip())
    return parts


def _build_job(kind, normalized, title, context_parts, received_at):
    context = " | ".join(context_parts)[:500]
    company = ""
    candidates = [p for p in context_parts if p.lower() not in _NOISE_ANCHORS and p != title]
    if candidates:
        first = candidates[0]
        if not extract_cities(first) and not _EXPERIENCE.search(first) and len(first) <= 80:
            company = first
    location_bits = [p for p in context_parts if extract_cities(p) or re.search(r"\b(remote|india)\b", p, re.I)]
    location = ", ".join(location_bits)[:160]
    exp = _EXPERIENCE.search(context)
    job = {
        "id": normalized["job_id"],
        "source": SOURCE_LINKEDIN if kind == "linkedin" else SOURCE_NAUKRI,
        "company": company or "Not stated",
        "title": title.strip()[:160],
        "location": location,
        "description": context or title.strip(),
        "url": normalized["url"],
        "apply_url": normalized["url"],
        "posted": None,
        "posted_source": None,
        "alert_received_at": received_at,
        "experience_text": exp.group(1) if exp else "",
        "details_loaded": False,
        "discovery_quality": "email_alert_snippet",
    }
    if kind == "naukri":
        slug = metadata_from_slug(normalized.get("slug", ""))
        if not job["location"] and slug["location"]:
            job["location"] = slug["location"]
        if not job["experience_text"]:
            job["experience_text"] = slug["experience_text"]
    return job


def jobs_from_html(markup, received_at=None):
    parser = _Tokenizer()
    parser.feed(markup or "")
    tokens = parser.tokens
    found = {}
    order = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token[0] != "link":
            index += 1
            continue
        kind, normalized = _normalize(token[1])
        if not normalized:
            index += 1
            continue
        # Context: text after this link up to the next job link.
        chunks = []
        cursor = index + 1
        while cursor < len(tokens):
            nxt = tokens[cursor]
            if nxt[0] == "link" and _normalize(nxt[1])[1] and _normalize(nxt[1])[1]["job_id"] != normalized["job_id"]:
                break
            if nxt[0] == "text":
                chunks.append(nxt[1])
            elif nxt[0] == "link" and nxt[2]:
                chunks.append(nxt[2])
            cursor += 1
            if len(chunks) >= 8:
                break
        anchor = token[2] or ""
        parts = _split_context(chunks)
        title = anchor if anchor and anchor.lower() not in _NOISE_ANCHORS else (parts.pop(0) if parts else "")
        job_id = normalized["job_id"]
        if job_id not in found:
            if title:
                found[job_id] = _build_job(kind, normalized, title, parts, received_at)
                order.append(job_id)
        index += 1
    return [found[j] for j in order]


def jobs_from_text(text, received_at=None):
    lines = [l.strip() for l in (text or "").splitlines()]
    found, order = {}, []
    for i, line in enumerate(lines):
        for url in _URL.findall(line):
            kind, normalized = _normalize(url)
            if not normalized or normalized["job_id"] in found:
                continue
            before = [l for l in lines[max(0, i - 4):i] if l and not _URL.search(l)]
            label = line.split("http")[0].strip(" :-")
            if label and label.lower() not in _NOISE_ANCHORS and label.lower() not in ("view job", "apply"):
                before.append(label)
            if not before:
                continue
            title, parts = before[0], _split_context(before[1:])
            found[normalized["job_id"]] = _build_job(kind, normalized, title, parts, received_at)
            order.append(normalized["job_id"])
    return [found[j] for j in order]


def parse_alert_email(raw_bytes):
    message = email.message_from_bytes(raw_bytes, policy=email.policy.default)
    received_at = None
    try:
        received_at = parsedate_to_datetime(message["Date"]).isoformat() if message["Date"] else None
    except (TypeError, ValueError):
        received_at = None
    html_part = message.get_body(preferencelist=("html",))
    if html_part is not None:
        jobs = jobs_from_html(html_part.get_content(), received_at)
        if jobs:
            return jobs
    text_part = message.get_body(preferencelist=("plain",))
    return jobs_from_text(text_part.get_content(), received_at) if text_part is not None else []


class EmailAlertError(RuntimeError):
    pass


def tls_context():
    """Verified TLS (certificate chain + hostname). imaplib's own default context
    does NOT verify certificates, so it is never used."""
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def connect(host, timeout):
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host or ""):
        raise EmailAlertError("Invalid IMAP host")
    return imaplib.IMAP4_SSL(host, 993, ssl_context=tls_context(), timeout=timeout)


def _scrub(text, *secrets):
    text = str(text)
    for value in secrets:
        if value:
            text = text.replace(value, "***")
    return text


def discover(config, bot_state, imap_factory=None, env=None):
    """Return (jobs, diagnostics). Raises EmailAlertError (credential-free text) on failure."""
    env = env if env is not None else os.environ
    user, password = env.get("IMAP_USER"), env.get("IMAP_PASSWORD")
    try:
        return _discover(config, bot_state, imap_factory, env)
    except Exception as exc:
        raise EmailAlertError(_scrub(f"{type(exc).__name__}: {exc}", password, user)[:200]) from None


def _discover(config, bot_state, imap_factory, env):
    """Return (jobs, diagnostics). Raises on connection/auth errors."""
    cfg = config["sources"]["email_alerts"]
    user, password = env.get("IMAP_USER"), env.get("IMAP_PASSWORD")
    if not user or not password:
        return [], {"status": "NOT_CONFIGURED", "detail": "IMAP_USER/IMAP_PASSWORD secrets not set"}
    host = env.get("IMAP_HOST") or cfg["imap_host"]
    factory = imap_factory or (lambda h: connect(h, config["discovery"]["request_timeout_seconds"]))
    cursor = bot_state.setdefault("email_cursor", {})
    since = (now_utc() - timedelta(days=cfg["lookback_days"])).strftime("%d-%b-%Y")
    jobs, messages = [], 0
    client = factory(host)
    try:
        client.login(user, password)
        status, data = client.select(cfg["folder"], readonly=True)
        if status != "OK":
            raise RuntimeError(f"Cannot open mailbox folder {cfg['folder']}")
        validity = client.response("UIDVALIDITY")[1]
        validity = (validity[0].decode() if validity and validity[0] else "")
        if cursor.get("uidvalidity") != validity:
            cursor.clear()
            cursor["uidvalidity"] = validity
        last_uid = int(cursor.get("last_uid", 0))
        uids = set()
        for sender in cfg["senders"]:
            if not re.fullmatch(r"[A-Za-z0-9@._-]{3,80}", sender):
                continue
            status, data = client.uid("SEARCH", None, "SINCE", since, "FROM", f'"{sender}"')
            if status == "OK" and data and data[0]:
                uids.update(int(u) for u in data[0].split())
        new_uids = sorted(u for u in uids if u > last_uid)[: cfg["max_messages_per_run"]]
        for uid in new_uids:
            status, data = client.uid("FETCH", str(uid), "(BODY.PEEK[])")
            if status != "OK" or not data or not isinstance(data[0], tuple):
                continue
            raw = data[0][1]
            if len(raw) > config["discovery"]["max_response_bytes"]:
                continue
            jobs.extend(parse_alert_email(raw))
            messages += 1
            cursor["last_uid"] = uid
    finally:
        try:
            client.logout()
        except Exception:
            pass
    return jobs, {"status": "OK", "messages": messages, "jobs": len(jobs)}
