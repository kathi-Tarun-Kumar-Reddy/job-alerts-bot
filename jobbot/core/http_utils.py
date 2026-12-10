"""Safe outbound HTTP: HTTPS-only, host allow-lists, timeouts, size limits,
and retries with exponential backoff for transient failures only."""
import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

USER_AGENT = "JobAlertsBot/1.0 (personal job alerts; public job-board APIs only)"

RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class FetchError(RuntimeError):
    """A request failed after all permitted attempts."""

    def __init__(self, message, status=None, retryable=False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


def validate_https_url(url, allowed_hosts=None):
    """Return the URL if it is an https URL on an allowed host, else None."""
    if not isinstance(url, str) or len(url) > 2048:
        return None
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        return None
    if allowed_hosts is not None and not any(
        host == allowed or host.endswith("." + allowed) for allowed in allowed_hosts
    ):
        return None
    return url.strip()


def _sleep(seconds):
    time.sleep(seconds)


def fetch_bytes(url, *, timeout=20, max_bytes=8_000_000, retries=2, backoff=2.0,
                accept="application/json", allowed_hosts=None, opener=None):
    if not validate_https_url(url, allowed_hosts):
        raise FetchError(f"Refusing non-HTTPS or non-allow-listed URL: {url[:120]}")
    opener = opener or urllib.request.urlopen
    last_error = None
    for attempt in range(retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
            with opener(request, timeout=timeout) as response:
                payload = response.read(max_bytes + 1)
            if len(payload) > max_bytes:
                raise FetchError(f"Response larger than {max_bytes} bytes", retryable=False)
            return payload
        except FetchError:
            raise
        except urllib.error.HTTPError as exc:
            retryable = exc.code in RETRYABLE_STATUS
            last_error = FetchError(f"HTTP {exc.code}", status=exc.code, retryable=retryable)
            if not retryable:
                raise last_error from exc
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            delay = backoff * (2 ** attempt)
            if retry_after and retry_after.isdigit():
                delay = min(max(delay, int(retry_after)), 60)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_error = FetchError(f"{type(exc).__name__}: {str(exc)[:160]}", retryable=True)
            delay = backoff * (2 ** attempt)
        if attempt < retries:
            _sleep(delay)
    raise last_error


def fetch_json(url, **kwargs):
    payload = fetch_bytes(url, **kwargs)
    try:
        return json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FetchError(f"Invalid JSON from {urlparse(url).hostname}") from exc


def fetch_kwargs(config):
    """HTTP settings taken from config['discovery']."""
    d = config["discovery"]
    return {
        "timeout": d["request_timeout_seconds"],
        "max_bytes": d["max_response_bytes"],
        "retries": d["retries"],
        "backoff": d["backoff_seconds"],
    }
