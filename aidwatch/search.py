"""
News search through DuckDuckGo (free, no API key), shared by the news pipeline and Prospect Watch.

Search is an enabler for finding articles, not a source in its own right: each result is credited to its real
publisher, and the date it carries is when the engine found or re-indexed the article, which can be much later
than its publication. Callers treat that date as a hint only (see parser.choose_published_date).
"""
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

try:
    from ddgs import DDGS  # the package's current name, pinned in requirements.lock
except ImportError:  # pragma: no cover - an older environment installed before the switch
    from duckduckgo_search import DDGS  # its former name

from aidwatch.parser import parse_date_to_utc


def host_of(url: str) -> str:
    """The site of a link without "www."/"www2.", e.g. "https://www.mckinsey.com/x" -> "mckinsey.com"."""
    host = (urlsplit(url or "").hostname or "").lower()
    for prefix in ("www.", "www2."):
        host = host.removeprefix(prefix)
    return host


def same_site(host: str, site: str) -> bool:
    """True when `host` is `site` or one of its subdomains."""
    return bool(host and site) and (host == site or host.endswith("." + site))


def news_search(query: str, region: str = "wt-wt", timelimit: Optional[str] = "w",
                max_results: int = 5) -> List[Dict[str, Any]]:
    """News results as {url, title, snippet, publisher, search_date}. Raises when the search fails."""
    results = DDGS().news(query, region=region, timelimit=timelimit, max_results=max_results) or []
    return [{
        "url": r.get("url", ""),
        "title": r.get("title", ""),
        "snippet": r.get("body", ""),
        "publisher": (r.get("source") or "").strip() or host_of(r.get("url", "")),
        "search_date": parse_date_to_utc(r.get("date", "")),
    } for r in results]
