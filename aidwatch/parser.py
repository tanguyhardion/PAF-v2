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
            # struct_time from feedparser
            import time
            ts = time.mktime(date_str_or_struct)
            return datetime.fromtimestamp(ts, tz=timezone.utc)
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

def extract_article(url: str, fallback_snippet: str = "") -> Tuple[str, Optional[datetime]]:
    """
    Fetches the article once and returns (clean text, publication date).
    The text is boilerplate-free (trafilatura) and falls back to the snippet if extraction fails, is empty,
    or the link (which comes from a feed or a search result) does not point to the public internet.
    The date comes from the page's metadata (meta tags, JSON-LD, URL...) and is None when the page gives none.
    """
    text, published = "", None
    try:
        downloaded = fetch_text(url, ARTICLE_USER_AGENT, public_only=True, accept="text/html,*/*")
        if downloaded:
            extracted = trafilatura.extract(downloaded, include_comments=False, include_tables=False)
            if extracted and len(extracted.strip()) > 100:
                text = extracted.strip()
            try:
                meta = trafilatura.extract_metadata(downloaded)
                published = parse_date_to_utc(meta.date) if meta and meta.date else None
            except Exception:
                published = None
    except Exception:
        pass
    return text or fallback_snippet.strip(), published


def extract_article_text(url: str, fallback_snippet: str = "") -> str:
    """Clean article text only; see extract_article."""
    return extract_article(url, fallback_snippet)[0]
