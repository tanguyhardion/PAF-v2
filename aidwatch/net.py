"""Outbound page and feed fetching: always with a time limit and a size cap.

Links that come from feeds and search results are not chosen by an admin, so they are only followed
when they point to the public internet (`public_only=True`). Without that check a feed entry could make
the server read a page on the company network and publish its summary. Set ALLOW_INTERNAL_URLS=1 to turn
the check off, for example to watch an intranet source.
"""
import ipaddress
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Optional, Tuple
from urllib.parse import urlsplit

FETCH_TIMEOUT = 20          # seconds without any data before giving up
TOTAL_TIMEOUT = 60          # seconds for the whole download
MAX_BYTES = 5_000_000


class BlockedURL(urllib.error.URLError):
    """The address is not on the public internet."""


def internal_urls_allowed() -> bool:
    return os.getenv("ALLOW_INTERNAL_URLS", "").strip().lower() in ("1", "true", "yes", "on")


def _uses_proxy(scheme: str, host: str) -> bool:
    return scheme in urllib.request.getproxies() and not urllib.request.proxy_bypass(host)


def is_public_url(url: str) -> bool:
    """True for an http(s) address whose host is on the public internet (not loopback, private or link-local)."""
    try:
        parts = urlsplit(url or "")
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass  # a name, not an IP address
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        # Not resolvable from here. Behind a company proxy that is normal for outside names: the proxy resolves them.
        return _uses_proxy(parts.scheme, host)
    try:
        return bool(addresses) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses)
    except ValueError:
        return False


class _PublicRedirectsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_public_url(newurl):
            raise BlockedURL(f"redirect to a non-public address refused: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_bytes(url: str, user_agent: str, **options) -> Tuple[bytes, Optional[str]]:
    """Download a page. Returns (body, charset declared by the server). Raises on errors and time-outs."""
    body, charset, _ = _download(url, user_agent, **options)
    return body, charset


def _download(url: str, user_agent: str, *, public_only: bool = False, timeout: float = FETCH_TIMEOUT,
              max_bytes: int = MAX_BYTES, accept: str = "*/*", data: Optional[bytes] = None,
              content_type: Optional[str] = None) -> Tuple[bytes, Optional[str], str]:
    """(body, declared charset, final address after redirects). With `data`, the request is a POST."""
    check = public_only and not internal_urls_allowed()
    if check and not is_public_url(url):
        raise BlockedURL(f"non-public address refused: {url}")
    opener = urllib.request.build_opener(*([_PublicRedirectsOnly()] if check else []))
    headers = {"User-Agent": user_agent, "Accept": accept}
    if content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=data, headers=headers)
    deadline = time.monotonic() + max(TOTAL_TIMEOUT, timeout)
    chunks, size = [], 0
    with opener.open(request, timeout=timeout) as response:
        while size < max_bytes:
            chunk = response.read1(min(65536, max_bytes - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if time.monotonic() > deadline:
                raise TimeoutError(f"download of {url} took too long")
        return b"".join(chunks), response.headers.get_content_charset(), response.geturl() or url


def _decode(body: bytes, charset: Optional[str]) -> str:
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except LookupError:  # the server declared an unknown charset
        return body.decode("utf-8", errors="replace")


def fetch_text(url: str, user_agent: str, **options) -> str:
    body, charset = fetch_bytes(url, user_agent, **options)
    return _decode(body, charset)


def fetch_page(url: str, user_agent: str, **options) -> Tuple[str, str]:
    """(text, final address): a listing page that redirects keeps its articles under the new address."""
    body, charset, final_url = _download(url, user_agent, **options)
    return _decode(body, charset), final_url


def fetch_feed(url: str, user_agent: str, **options):
    """Download and parse an RSS/Atom feed. feedparser's own download has no time limit, so it is not used."""
    import feedparser

    body, _ = fetch_bytes(url, user_agent, accept="application/rss+xml, application/atom+xml, application/xml, text/xml, */*", **options)
    return feedparser.parse(body, response_headers={"content-location": url})


def fetch_json(url: str, user_agent: str, payload: Optional[dict] = None, **options):
    """GET a JSON API, or POST `payload` as JSON to it. Raises on errors; an HTTP error keeps the API's own message
    (its response body, shortened) so a run log says what the API objected to."""
    import json

    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    try:
        body, charset, _ = _download(url, user_agent, accept="application/json", data=data,
                                     content_type="application/json" if data else None, **options)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read(500).decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code} from {urlsplit(url).hostname}" + (f": {detail}" if detail else "")) from e
    return json.loads(_decode(body, charset))
