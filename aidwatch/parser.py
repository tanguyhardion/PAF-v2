import calendar
import urllib.parse
from datetime import datetime, timezone, timedelta
from typing import Optional, Any, Tuple
import trafilatura

from aidwatch.net import fetch_text

ARTICLE_USER_AGENT = "Mozilla/5.0 (compatible; AIDWatch/1.0; +https://github.com/tanguyhardion/PAF-v2)"

# Common URL tracking parameters to strip for deterministic deduplication
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "fbclid", "msclkid", "ref", "source", "feature"
}

def canonicalize_url(raw_url: str) -> str:
    """
    Cleans tracking params, fragments, and standardizes scheme/host.
    """
    if not raw_url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw_url.strip())
        # Only web links are kept: a feed could carry a javascript: or data: link
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return ""
        # Filter query params
        query_pairs = urllib.parse.parse_qsl(parsed.query)
        cleaned_pairs = [(k, v) for k, v in query_pairs if k.lower() not in TRACKING_PARAMS]
        clean_query = urllib.parse.urlencode(cleaned_pairs)
        # Normalize without fragment
        clean_url = urllib.parse.urlunsplit((
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path.rstrip("/"),
            clean_query,
            ""  # drop fragment
        ))
        return clean_url
    except Exception:
        return ""

def parse_date_to_utc(date_str_or_struct: Any) -> Optional[datetime]:
    """
    Converts various date formats (time.struct_time, ISO string, RFC822) to timezone-aware UTC datetime.
    """
    if not date_str_or_struct:
        return None
    try:
        if hasattr(date_str_or_struct, "tm_year"):
            # struct_time from feedparser, always in UTC (time.mktime would read it as local time)
            return datetime.fromtimestamp(calendar.timegm(date_str_or_struct), tz=timezone.utc)
        elif isinstance(date_str_or_struct, str):
            from email.utils import parsedate_to_datetime
            try:
                dt = parsedate_to_datetime(date_str_or_struct)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
            # ISO parse attempt
            try:
                dt = datetime.fromisoformat(date_str_or_struct.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
    except Exception:
        pass
    return None

def is_older_than(dt: Optional[datetime], max_age_hours: float, now_utc: Optional[datetime] = None) -> bool:
    """
    Returns True if datetime is older than max_age_hours. If dt is missing, defaults to False (allow it).
    """
    if not dt:
        return False
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(hours=max_age_hours)
    return dt < cutoff

# Where a stored publication date came from, best first
DATE_SOURCES = ("article", "feed", "search", "unknown")
# Dates before this, or more than a day in the future, are treated as extraction mistakes
_EARLIEST_CREDIBLE = datetime(1995, 1, 1, tzinfo=timezone.utc)


def credible_date(dt: Optional[datetime], now_utc: Optional[datetime] = None) -> Optional[datetime]:
    """The date itself, or None when it cannot be a real publication date (e.g. a feed's 1970 or a future date)."""
    now_utc = now_utc or datetime.now(timezone.utc)
    return dt if dt is not None and _EARLIEST_CREDIBLE <= dt <= now_utc + timedelta(days=1) else None


def page_published_date(html: str, url: Optional[str] = None) -> Optional[datetime]:
    """The publication date the page itself declares: structured markup (JSON-LD, meta tags) or the URL.

    The free-text search is off: it can pick up any date printed on the page (an event, a copyright year).
    """
    if not html:
        return None
    try:
        meta = trafilatura.extract_metadata(html, default_url=url, date_config={
            "original_date": True,
            "extensive_search": False,
            # A little past today: a page dated "today" in a time zone ahead of UTC must not be cut to the day
            # (choose_published_date rejects real future dates)
            "max_date": (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%d"),
            # Keep the time and UTC offset when the page gives them; a page that gives only the day reads as midnight
            "outputformat": "%Y-%m-%dT%H:%M:%S%z",
        })
        return parse_date_to_utc(meta.date) if meta and meta.date else None
    except Exception:
        return None


def is_day_only(dt: Optional[datetime]) -> bool:
    """True for a date read from a page that gave only the day (stored as midnight UTC)."""
    return dt is not None and dt.astimezone(timezone.utc).time() == datetime.min.time()


def _within_day(dt: datetime, day: datetime) -> bool:
    return day - timedelta(hours=12) <= dt < day + timedelta(hours=36)


def is_too_old(dt: Optional[datetime], date_source: str, max_age_hours: float, now_utc: datetime) -> bool:
    """Age check on a chosen publication date. A day-only article date counts as the whole day, so an article
    published that afternoon is not dropped because its date reads as midnight."""
    if dt is not None and date_source == "article" and is_day_only(dt):
        dt = dt + timedelta(days=1)
    return is_older_than(dt, max_age_hours, now_utc)


def choose_published_date(
    article: Optional[datetime] = None,
    feed: Optional[datetime] = None,
    search: Optional[datetime] = None,
    now_utc: Optional[datetime] = None,
) -> Tuple[Optional[datetime], str]:
    """Pick the publication date and say where it came from ("article", "feed", "search" or "unknown").

    Feeds and search engines often give the date an article was found, updated or re-indexed, which is later
    than its publication. So the earliest credible date wins; on a tie the better source (article) is named.
    """
    candidates = [
        (dt, source) for dt, source in ((article, "article"), (feed, "feed"), (search, "search"))
        if credible_date(dt, now_utc) is not None
    ]
    if not candidates:
        return None, "unknown"
    # A page often gives only the day (read as midnight UTC). A feed or search date within that day, in any time
    # zone (from 12h before to 36h after the UTC midnight), agrees with the page and carries the real time
    day_only = [c for c in candidates if c[1] == "article" and is_day_only(c[0])]
    if day_only and any(c[1] != "article" and _within_day(c[0], day_only[0][0]) for c in candidates):
        candidates = [c for c in candidates if c[1] != "article"]
    return min(candidates, key=lambda c: (c[0], DATE_SOURCES.index(c[1])))


def extract_article(url: str, fallback_snippet: str = "") -> Tuple[str, Optional[datetime]]:
    """
    Fetches the article once and returns (clean text, publication date).
    The text is boilerplate-free (trafilatura) and falls back to the snippet if extraction fails, is empty,
    or the link (which comes from a feed or a search result) does not point to the public internet.
    The date is the one the page declares (see page_published_date), None when it declares none.
    """
    text, published = "", None
    try:
        downloaded = fetch_text(url, ARTICLE_USER_AGENT, public_only=True, accept="text/html,*/*")
        if downloaded:
            extracted = trafilatura.extract(downloaded, include_comments=False, include_tables=False)
            if extracted and len(extracted.strip()) > 100:
                text = extracted.strip()
            published = page_published_date(downloaded, url)
    except Exception:
        pass
    return text or fallback_snippet.strip(), published


def extract_article_text(url: str, fallback_snippet: str = "") -> str:
    """Clean article text only; see extract_article."""
    return extract_article(url, fallback_snippet)[0]
