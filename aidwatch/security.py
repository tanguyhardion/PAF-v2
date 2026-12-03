"""Hardening for a shared deployment: start-up checks, request checks, safe Markdown, login throttling.

Set APP_ENV=production on a server. It makes weak defaults fatal and marks the session cookie HTTPS-only.
"""
import html
import os
import re
import threading
import time
from typing import Dict, List, Optional
from urllib.parse import urlsplit

import markdown as md_parser

WEAK_SECRETS = {"", "change-me", "a-long-random-string"}


def is_production() -> bool:
    return os.getenv("APP_ENV", "development").strip().lower() == "production"


def env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name, "").strip().lower()
    return default if not value else value in ("1", "true", "yes", "on")


def login_required_for_all() -> bool:
    """REQUIRE_LOGIN=1 closes the read-only pages to visitors."""
    return env_flag("REQUIRE_LOGIN")


def cookie_https_only() -> bool:
    return env_flag("SESSION_HTTPS_ONLY", default=is_production())


def production_problems() -> List[str]:
    """Settings that are fine on a laptop but not on a server."""
    problems = []
    secret = os.getenv("SESSION_SECRET", "").strip()
    if secret in WEAK_SECRETS or len(secret) < 32:
        problems.append("SESSION_SECRET must be a random value of at least 32 characters.")
    password = os.getenv("ADMIN_PASSWORD", "admin")
    if password in ("admin", "password", "") or len(password) < 12:
        problems.append("ADMIN_PASSWORD must be changed from the default and be at least 12 characters.")
    # User logins are on unless USER_PASSWORD is set to an empty value
    user_password = os.getenv("USER_PASSWORD", "user")
    if user_password and (user_password in ("user", "password") or len(user_password) < 12):
        problems.append("USER_PASSWORD must be changed from the default and be at least 12 characters "
                        "(or set it empty to turn user logins off).")
    return problems


def check_production_settings() -> None:
    """Refuse to start in production with weak settings."""
    if not is_production():
        return
    problems = production_problems()
    if problems:
        raise RuntimeError("Unsafe settings for APP_ENV=production: " + " ".join(problems))


# ── Markdown from untrusted text ───────────────────────────────────────────

_HREF_RE = re.compile(r'(href|src)="([^"]*)"', re.IGNORECASE)
_SAFE_URL_RE = re.compile(r"^(https?://|mailto:|/|#)", re.IGNORECASE)


def safe_markdown(text: str, extensions: Optional[List[str]] = None) -> str:
    """Markdown to HTML for text that includes article titles and AI summaries.

    Raw HTML in the source is shown as text, and links may only point to web or mail addresses.
    """
    # "&" and "<" are escaped; ">" is kept because Markdown uses it for quotes
    source = (text or "").replace("&", "&amp;").replace("<", "&lt;")
    rendered = md_parser.markdown(source, extensions=extensions or [])

    def check(match: "re.Match") -> str:
        url = html.unescape(match.group(2)).strip()
        return match.group(0) if _SAFE_URL_RE.match(url) else f'{match.group(1)}="#"'

    return _HREF_RE.sub(check, rendered)


def is_web_url(url: str) -> bool:
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.netloc)


# ── Cross-site request check ───────────────────────────────────────────────

def _host_of(url: str) -> str:
    try:
        return urlsplit(url).netloc.lower()
    except ValueError:
        return ""


def is_same_origin(headers, allowed_hosts: Optional[set] = None) -> bool:
    """True when a state-changing request comes from this site's own pages.

    Browsers say where a request comes from (Sec-Fetch-Site, Origin, Referer). A request with none of
    them is refused, so a forged form on another site cannot use an admin's session.
    """
    hosts = {h for h in (headers.get("host", ""), headers.get("x-forwarded-host", "")) if h}
    hosts = {h.strip().lower() for value in hosts for h in value.split(",")} | (allowed_hosts or set())
    origin = headers.get("origin")
    if origin and origin != "null":
        return _host_of(origin) in hosts
    fetch_site = headers.get("sec-fetch-site")
    if fetch_site:
        return fetch_site in ("same-origin", "none")
    referer = headers.get("referer")
    if referer:
        return _host_of(referer) in hosts
    return False


def allowed_origin_hosts() -> set:
    """Extra public host names (ALLOWED_HOSTS, comma-separated) when a proxy rewrites the Host header."""
    return {h.strip().lower() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()}


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    # Scripts only from the app's own files: no inline <script> or on* attributes (behaviour lives in static/js).
    # Inline styles stay allowed (computed widths and colours, htmx's indicator styles, the email export)
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: https:; font-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'self'; object-src 'none'"
    ),
}


def client_address(headers, peer: str) -> str:
    """The address a login attempt is counted against.

    When every proxy is trusted (FORWARDED_ALLOW_IPS=*, the container default), the server takes the first
    X-Forwarded-For entry, which the caller can make up. The last entry is the one written by the proxy
    directly in front of the app, so that one is used instead.
    """
    if os.getenv("FORWARDED_ALLOW_IPS", "").strip() == "*":
        entries = [e.strip() for e in headers.get("x-forwarded-for", "").split(",") if e.strip()]
        if entries:
            return entries[-1]
    return peer or "unknown"


# ── Login throttling ───────────────────────────────────────────────────────

class LoginThrottle:
    """Blocks a client address after too many wrong passwords in a time window (kept in memory)."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 900) -> None:
        self.max_failures = max_failures
        self.window = window_seconds
        self._failures: Dict[str, List[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> List[float]:
        recent = [t for t in self._failures.get(key, []) if now - t < self.window]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def retry_after(self, key: str, now: Optional[float] = None) -> int:
        """Seconds to wait before the next attempt, 0 when allowed."""
        now = time.monotonic() if now is None else now
        with self._lock:
            recent = self._recent(key, now)
            if len(recent) < self.max_failures:
                return 0
            return max(1, int(self.window - (now - recent[0])))

    def record_failure(self, key: str, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            self._failures[key] = self._recent(key, now) + [now]
            # Keep memory bounded if many addresses fail
            if len(self._failures) > 10000:
                for key in list(self._failures):
                    self._recent(key, now)  # drops the address when all its failures are too old

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
