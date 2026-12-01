import json
import logging
from datetime import datetime, timezone
from collections import Counter
from html.parser import HTMLParser
from typing import Callable, List, Dict, Any, Optional, Tuple
from urllib.parse import urljoin, urlparse

from aidwatch.config import AppConfig, load_config
from aidwatch.db import (
    is_url_ingested,
    insert_item,
    init_db,
    set_run_stats,
    start_ingestion_run,
    finish_ingestion_run,
)
from aidwatch.parser import (
    canonicalize_url,
    choose_published_date,
    credible_date,
    parse_date_to_utc,
    is_older_than,
    is_too_old,
    extract_article,
)
from aidwatch.search import host_of, news_search, same_site
from aidwatch.scorer import compute_item_score
from aidwatch.llm import LLMClient
from aidwatch.llm.base import CONTENT_TYPES, fit_to_taxonomy
from aidwatch.net import fetch_feed, fetch_page
from aidwatch.health import empty_source_stats, rss_source_id, search_source_id
from aidwatch.stories import group_item

logger = logging.getLogger("aidwatch.ingest")

USER_AGENT = "Mozilla/5.0 (compatible; AIDWatch/1.0; +https://github.com/tanguyhardion/PAF-v2)"
MAX_SCRAPED_LINKS = 15
# Search results from a site that is not one of the configured sources get the lowest tier
DISCOVERED_TIER = "tier_3"


class _LinkCollector(HTMLParser):
    """Collects <link rel=alternate> feed URLs and <a href> links with their text."""

    def __init__(self):
        super().__init__()
        self.feeds: List[str] = []
        self.links: List[Tuple[str, str]] = []
        self._href: Optional[str] = None
        self._text: List[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and "alternate" in (a.get("rel") or "").lower():
            if any(t in (a.get("type") or "") for t in ("rss", "atom")) and a.get("href"):
                self.feeds.append(a["href"])
        elif tag == "a" and a.get("href"):
            self._href, self._text = a["href"], []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


def _http_get(url: str) -> Tuple[str, str]:
    """(page text, address after redirects)."""
    return fetch_page(url, USER_AGENT, accept="text/html,*/*")


def _feed_entries_to_items(entries, source_name: str, tier: str) -> List[Dict[str, Any]]:
    items = []
    for entry in entries:
        items.append({
            "source_name": source_name,
            "tier": tier,
            "url": entry.get("link", ""),
            "title": entry.get("title", ""),
            "snippet": entry.get("summary", "") or entry.get("description", ""),
            # The feed's date; the article's own date is checked later (an "updated" date is only a fallback)
            "listed_at": parse_date_to_utc(entry.get("published_parsed") or entry.get("updated_parsed")),
            "listed_by": "feed",
        })
    return items


def fetch_page_items(source_name: str, page_url: str, tier: str) -> List[Dict[str, Any]]:
    """Fallback for listing pages without a feed: use an advertised feed if the page has one,
    otherwise return article links found under the page's path (same site, titled links).
    Raises when the page cannot be read or lists no article, so the run reports the source as failing."""
    requested = page_url
    html, page_url = _http_get(page_url)   # links are judged against the address the page finally came from
    if urlparse(page_url).path.rstrip("/") == "" and urlparse(requested).path.rstrip("/") != "":
        # Every link of a home page would pass for an article: the listing page is gone
        raise ValueError(f"the page now redirects to the site's home page ({page_url})")

    collector = _LinkCollector()
    collector.feed(html)

    for href in collector.feeds:
        try:
            feed = fetch_feed(urljoin(page_url, href), USER_AGENT)
        except Exception as e:
            logger.warning(f"Could not read the feed advertised by {source_name}: {e}")
            continue
        if feed.entries:
            return _feed_entries_to_items(feed.entries, source_name, tier)

    base = urlparse(page_url)
    host = base.netloc.removeprefix("www.").removeprefix("www2.")
    # Article links usually live under the listing's section, e.g. /insights/<slug>
    section = base.path.rstrip("/").rsplit("/", 1)[0] if base.path.endswith(".html") else base.path.rstrip("/")
    items, seen = [], set()
    for href, text in collector.links:
        url = urljoin(page_url, href).split("#", 1)[0]
        u = urlparse(url)
        path = u.path.rstrip("/")
        if (
            u.scheme not in ("http", "https")
            or u.netloc.removeprefix("www.").removeprefix("www2.") != host
            or url in seen
            or len(text) < 25                      # skip nav / "Read more" links
            or path == base.path.rstrip("/")
            or not path.startswith(section)
            or path.count("/") <= section.count("/")
        ):
            continue
        seen.add(url)
        items.append({
            "source_name": source_name,
            "tier": tier,
            "url": url,
            "title": text,
            "snippet": "",
            "listed_at": None,   # a listing page gives no date; the article's own date is read later
            "listed_by": None,
        })
        if len(items) >= MAX_SCRAPED_LINKS:
            break

    if not items:
        raise ValueError("no feed and no article links found on the page")
    return items


class IngestionPipeline:
    def __init__(self, config: Optional[AppConfig] = None, db_path: Optional[str] = None,
                 llm: Optional[LLMClient] = None):
        self.config = config or load_config()
        self.db_path = db_path
        self.llm = llm or LLMClient(output_language=self.config.output_language)
        init_db(self.db_path)

    def known_source(self, url: str) -> Optional[Tuple[str, str]]:
        """(name, tier) of the configured source whose site the link is on, or None."""
        host = host_of(url)
        for rss in self.config.sources.rss:
            if same_site(host, host_of(rss.url)):
                return rss.name, rss.tier
        return None

    def fetch_rss_items(self, source_name: str, feed_url: str, tier: str) -> List[Dict[str, Any]]:
        """Reads a feed URL. If the URL is a regular web page, falls back to the page's
        advertised RSS/Atom feed, or else to scraping article links from the page.
        Raises when the source cannot be read, so the run reports it."""
        feed = fetch_feed(feed_url, USER_AGENT)
        if not feed.entries:
            # A real feed with nothing in it today is fine; only a web page is scraped for article links
            return [] if feed.get("version") else fetch_page_items(source_name, feed_url, tier)
        return _feed_entries_to_items(feed.entries, source_name, tier)

    def fetch_duckduckgo_items(self, name: str, query: str, tier: str = DISCOVERED_TIER,
                               max_results: int = 5) -> List[Dict[str, Any]]:
        """News search results, each credited to its publisher. A result from a configured source's site
        counts as that source (its name and tier); any other site is "discovered": lowest tier, with the
        query kept as `found_via`. `tier` is no longer used: a query cannot raise its results' tier.
        Raises when the search fails, so the run reports it."""
        items = []
        for r in news_search(query, timelimit="w", max_results=max_results):
            known = self.known_source(r["url"])
            items.append({
                "source_name": known[0] if known else r["publisher"],
                "tier": known[1] if known else DISCOVERED_TIER,
                "found_via": None if known else name,
                "url": r["url"],
                "title": r["title"],
                "snippet": r["snippet"],
                # When the search engine found the article, not when it was published
                "listed_at": r["search_date"],
                "listed_by": "search",
            })
        return items

    def run_pipeline(
        self,
        triggered_by: str = "manual",
        progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        """
        Executes full ingestion run:
        1. Collects candidates from RSS and DuckDuckGo.
        2. Pre-parses (canonical URL, max age of the source, dedupe against DB).
        3. LLM analysis (with provider/model fallback).
        4. Scoring & DB storage.
        New signals go straight to the feed; an admin writes the overview later (briefing.py).

        `progress`, if given, is called with partial state updates as the run advances.
        """
        report = progress or (lambda update: None)
        start_time = datetime.now()
        logger.info("Starting ingestion pipeline run...")

        # Record in ingestion_runs
        run_id = start_ingestion_run(start_time.isoformat(), triggered_by)

        errors_logged: List[str] = []
        llm_usage: Counter = Counter()
        stats: Counter = Counter()
        items_ingested = 0

        def log_error(msg: str) -> None:
            errors_logged.append(msg)
            report({"errors": len(errors_logged)})

        try:
            candidates = self._collect_candidates(report, log_error, stats)
            items_ingested = self._process_candidates(candidates, report, log_error, llm_usage, stats)

            # No overview here: an admin writes one from the feed's signals and publishes it (aidwatch/briefing.py)
            status = "SUCCESS"
        except Exception as e:
            logger.exception("Ingestion run crashed")
            errors_logged.append(f"Run aborted: {e}")
            status = "FAILED"

        # Update run status
        finish_time = datetime.now()
        finish_ingestion_run(
            run_id=run_id,
            finished_at=finish_time.isoformat(),
            status=status,
            items_ingested=items_ingested,
            errors_logged="\n".join(errors_logged),
            llm_usage=json.dumps(dict(llm_usage)),
        )
        set_run_stats(run_id, dict(stats))

        logger.info(f"Ingestion run finished ({status}). Ingested {items_ingested} items. Errors: {len(errors_logged)}")
        return {
            "run_id": run_id,
            "status": status,
            "items_ingested": items_ingested,
            "errors_count": len(errors_logged),
            "duration_seconds": (finish_time - start_time).total_seconds(),
        }

    def _collect_candidates(self, report, log_error, stats: Counter) -> List[Dict[str, Any]]:
        candidates: List[Dict[str, Any]] = []
        # Sources switched off in Settings are kept in the list but not fetched
        rss_sources = [r for r in self.config.sources.rss if r.enabled]
        queries = [q for q in self.config.sources.search_queries if q.enabled]
        sources_total = len(rss_sources) + len(queries)
        sources_done = 0
        # Per-source counts for the Runs page's source health (see aidwatch/health.py)
        by_source: Dict[str, Dict[str, Any]] = {}
        stats["by_source"] = by_source
        report({"stage": "Collecting sources", "sources_done": 0, "sources_total": sources_total})

        # Each source keeps articles up to its own max age (the default otherwise)
        default_days = self.config.max_age_days
        jobs = [(rss_source_id(r.url), r.name, f"Source {r.name}", r.max_age_days or default_days,
                 lambda r=r: self.fetch_rss_items(r.name, r.url, r.tier)) for r in rss_sources]
        jobs += [(search_source_id(q.name), q.name, f"Search {q.name}", q.max_age_days or default_days,
                  lambda q=q: self.fetch_duckduckgo_items(q.name, q.query, q.tier, q.max_results)) for q in queries]
        for key, name, label, max_age_days, fetch in jobs:
            report({"current_item": name})
            entry = by_source.setdefault(key, empty_source_stats())
            try:
                found = fetch()
                for item in found:
                    item["origin"] = key
                    item["max_age_hours"] = max_age_days * 24
                candidates.extend(found)
                entry["found"] += len(found)
            except Exception as e:
                msg = f"{label} failed: {e}"
                logger.error(msg)
                log_error(msg)
                stats["sources_failed"] += 1
                entry["error"] = str(e)[:300]
            sources_done += 1
            report({"sources_done": sources_done, "candidates": len(candidates)})

        stats["sources"] = sources_total
        stats["collected"] = len(candidates)
        return candidates

    def _process_candidates(self, candidates, report, log_error, llm_usage: Counter, stats: Counter) -> int:
        now_utc = datetime.now(timezone.utc)
        today_str = datetime.now().strftime("%Y-%m-%d")
        items_ingested = 0
        report({"stage": "Analyzing items", "processed": 0, "current_item": None})
        by_source = stats.get("by_source") or {}

        def count(item, what):
            entry = by_source.get(item.get("origin"))
            if entry is not None:
                entry[what] += 1

        # 3. Deterministic Pre-parsing & Processing
        for processed, item in enumerate(candidates, start=1):
            report({"processed": processed - 1})
            raw_url = item.get("url", "")
            canonical_url = canonicalize_url(raw_url)
            raw_title = item.get("title", "").strip()
            if not canonical_url or not raw_title:
                stats["invalid"] += 1
                continue

            # The date the feed or search gave. The date finally kept is never later than it, so an item already
            # too old by this date is skipped before its page is downloaded
            listed_at = credible_date(item.get("listed_at"), now_utc)
            max_age_hours = item.get("max_age_hours") or self.config.max_age_days * 24
            if is_older_than(listed_at, max_age_hours, now_utc):
                stats["too_old"] += 1
                count(item, "too_old")
                continue

            # Deduplication: already ingested?
            if is_url_ingested(canonical_url, self.db_path):
                stats["already_known"] += 1
                count(item, "already_known")
                continue

            report({"current_item": raw_title})

            # Clean body text, and the publication date the article itself declares. Feeds and search engines
            # often date an article when they found or updated it, so the earliest credible date is kept
            clean_text, page_date = extract_article(canonical_url, fallback_snippet=item.get("snippet", ""))
            listed_by = item.get("listed_by")
            published_dt, date_source = choose_published_date(
                article=page_date,
                feed=listed_at if listed_by == "feed" else None,
                search=listed_at if listed_by == "search" else None,
                now_utc=now_utc,
            )
            if is_too_old(published_dt, date_source, max_age_hours, now_utc):
                logger.info(
                    f"Skipping {canonical_url}: published {published_dt.date()} ({date_source} date), "
                    f"older than {max_age_hours // 24} days"
                )
                stats["too_old"] += 1
                stats["too_old_by_article_date"] += 1
                count(item, "too_old")
                continue

            # 4. LLM Analysis
            llm_result = None
            try:
                llm_result = self.llm.analyze_item(
                    raw_title=raw_title,
                    content_text=clean_text,
                    source_name=item.get("source_name", "Unknown"),
                    interest_profile=self.config.interest_profile,
                    allowed_themes=self.config.themes,
                    allowed_industries=self.config.industries,
                )
            except Exception as e:
                msg = f"LLM parsing exception for {canonical_url}: {e}"
                logger.warning(msg)
                log_error(msg)

            if not llm_result:
                # LLM failed or malformed twice, skip item as per requirements
                stats["analysis_failed"] += 1
                continue

            # The model may answer with a tag outside the configured lists
            llm_result["theme"] = fit_to_taxonomy(llm_result["theme"], self.config.themes)
            llm_result["industry"] = fit_to_taxonomy(llm_result["industry"], self.config.industries)
            llm_result["content_type"] = fit_to_taxonomy(llm_result.get("content_type", ""), CONTENT_TYPES)
            llm_usage[llm_result["llm_model"]] += 1
            report({"current_model": llm_result["llm_model"], "llm_usage": dict(llm_usage)})

            # 5. Compute Scoring
            scores = compute_item_score(
                tier_name=item.get("tier", "tier_2"),
                tier_weights_config=self.config.tiers,
                relevance_score=llm_result["relevance_score"],
                published_at_utc=published_dt,
                weights_config=self.config.weights,
                max_age_hours=self.config.max_age_hours,
                now_utc=now_utc,
            )

            # Persist item. An undated item stores the time it was found (the column is required) and is marked
            # "unknown", so it is shown as undated and sorted last
            pub_str = published_dt.isoformat() if published_dt else now_utc.isoformat()
            db_item = {
                "canonical_url": canonical_url,
                "title": llm_result["title"] or raw_title,
                "source_name": item.get("source_name", "Unknown"),
                "published_at": pub_str,
                "ingested_date": today_str,
                "summary": llm_result["summary"],
                "theme": llm_result["theme"],
                "industry": llm_result["industry"],
                "tier_score": scores["tier_score"],
                "relevance_score": scores["relevance_score"],
                "recency_score": scores["recency_score"],
                "total_score": scores["total_score"],
                "score_breakdown_json": scores["score_breakdown_json"],
                "raw_text": clean_text[:2000] if clean_text else "",
                "created_at": datetime.now().isoformat(),
                "date_source": date_source,
                "found_at": now_utc.isoformat(),
                "found_via": item.get("found_via"),
                "relevance_rationale": llm_result.get("relevance_rationale") or None,
                "client_implication": llm_result.get("client_implication") or None,
                "eminence_angle": llm_result.get("eminence_angle") or None,
                "content_type": llm_result["content_type"],
                "entities": json.dumps(llm_result.get("entities") or [], ensure_ascii=False),
                "geography": llm_result.get("geography") or None,
            }

            inserted_id = insert_item(db_item, self.db_path)
            if inserted_id:
                items_ingested += 1
                stats["stored"] += 1
                count(item, "added")
                stats[f"dated_by_{date_source}"] += 1
                if self._group_story({**db_item, "id": inserted_id}):
                    stats["grouped"] += 1
                report({"items_ingested": items_ingested})

        report({"processed": len(candidates)})
        return items_ingested

    def _group_story(self, item: Dict[str, Any]) -> bool:
        """Join the stored signal to a story other sources already covered (stories.py). A failure only logs."""
        try:
            return group_item(item, self.llm) is not None
        except Exception as e:
            logger.warning(f"Story grouping failed for {item.get('canonical_url')}: {e}")
            return False
