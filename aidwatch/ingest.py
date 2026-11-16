import json
import logging
from datetime import datetime, timezone
from collections import Counter
from html.parser import HTMLParser
from typing import Callable, List, Dict, Any, Optional, Tuple
from urllib.parse import urljoin, urlparse
from duckduckgo_search import DDGS

from aidwatch.config import AppConfig, load_config
from aidwatch.db import (
    is_url_ingested,
    insert_item,
    init_db,
    start_ingestion_run,
    finish_ingestion_run,
)
from aidwatch.parser import (
    canonicalize_url,
    parse_date_to_utc,
    is_older_than,
    extract_article,
)
from aidwatch.scorer import compute_item_score
from aidwatch.llm import LLMClient
from aidwatch.digest import generate_daily_digest
from aidwatch.briefing import generate_briefing
from aidwatch.net import fetch_feed, fetch_text

logger = logging.getLogger("aidwatch.ingest")

USER_AGENT = "Mozilla/5.0 (compatible; AIDWatch/1.0; +https://github.com/tanguyhardion/PAF-v2)"
MAX_SCRAPED_LINKS = 15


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


def _http_get(url: str) -> str:
    return fetch_text(url, USER_AGENT, accept="text/html,*/*")


def _feed_entries_to_items(entries, source_name: str, tier: str) -> List[Dict[str, Any]]:
    items = []
    for entry in entries:
        items.append({
            "source_name": source_name,
            "tier": tier,
            "url": entry.get("link", ""),
            "title": entry.get("title", ""),
            "snippet": entry.get("summary", "") or entry.get("description", ""),
            "published_at": parse_date_to_utc(entry.get("published_parsed") or entry.get("updated_parsed")),
        })
    return items


def fetch_page_items(source_name: str, page_url: str, tier: str) -> List[Dict[str, Any]]:
    """Fallback for listing pages without a feed: use an advertised feed if the page has one,
    otherwise return article links found under the page's path (same site, titled links)."""
    try:
        html = _http_get(page_url)
    except Exception as e:
        logger.warning(f"Could not fetch {source_name} ({page_url}): {e}")
        return []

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
            "published_at": None,   # unknown; already-seen URLs are skipped by deduplication
        })
        if len(items) >= MAX_SCRAPED_LINKS:
            break

    if not items:
        logger.warning(f"No feed or article links found for {source_name} ({page_url})")
    return items


class IngestionPipeline:
    def __init__(self, config: Optional[AppConfig] = None, db_path: Optional[str] = None):
        self.config = config or load_config()
        self.db_path = db_path
        self.llm = LLMClient()
        init_db(self.db_path)

    def fetch_rss_items(self, source_name: str, feed_url: str, tier: str) -> List[Dict[str, Any]]:
        """Reads a feed URL. If the URL is a regular web page, falls back to the page's
        advertised RSS/Atom feed, or else to scraping article links from the page."""
        raw_items = []
        try:
            feed = fetch_feed(feed_url, USER_AGENT)
            if not feed.entries:
                return fetch_page_items(source_name, feed_url, tier)

            raw_items = _feed_entries_to_items(feed.entries, source_name, tier)
        except Exception as e:
            logger.error(f"Error reading RSS source {source_name}: {e}")
        return raw_items

    def fetch_duckduckgo_items(self, name: str, query: str, tier: str, max_results: int = 5) -> List[Dict[str, Any]]:
        raw_items = []
        try:
            with DDGS() as ddgs:
                results = list(ddgs.text(query, max_results=max_results))
                for r in results:
                    url = r.get("href", "")
                    title = r.get("title", "")
                    body = r.get("body", "")

                    raw_items.append({
                        "source_name": name,
                        "tier": tier,
                        "url": url,
                        "title": title,
                        "snippet": body,
                        "published_at": datetime.now(timezone.utc),
                    })
        except Exception as e:
            logger.error(f"Error fetching DuckDuckGo query '{query}': {e}")
        return raw_items

    def run_pipeline(
        self,
        triggered_by: str = "manual",
        progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        """
        Executes full ingestion run:
        1. Collects candidates from RSS and DuckDuckGo.
        2. Pre-parses (canonical URL, 48h check, dedupe against DB).
        3. LLM analysis (with provider/model fallback).
        4. Scoring & DB storage.
        5. Generates daily digest.

        `progress`, if given, is called with partial state updates as the run advances.
        """
        report = progress or (lambda update: None)
        start_time = datetime.now()
        logger.info("Starting ingestion pipeline run...")

        # Record in ingestion_runs
        run_id = start_ingestion_run(start_time.isoformat(), triggered_by)

        errors_logged: List[str] = []
        llm_usage: Counter = Counter()
        items_ingested = 0

        def log_error(msg: str) -> None:
            errors_logged.append(msg)
            report({"errors": len(errors_logged)})

        try:
            candidates = self._collect_candidates(report, log_error)
            items_ingested = self._process_candidates(candidates, report, log_error, llm_usage)

            # 6. Generate Daily Digest
            report({"stage": "Generating digest", "current_item": None})
            try:
                generate_daily_digest(target_date=datetime.now().strftime("%Y-%m-%d"), db_path=self.db_path)
            except Exception as e:
                msg = f"Failed to generate daily digest: {e}"
                logger.error(msg)
                log_error(msg)

            # 7. Overview article of the latest day, when the run brought something new
            if items_ingested:
                report({"stage": "Writing overview", "current_item": None})
                try:
                    if not generate_briefing("latest", config=self.config, llm=self.llm):
                        log_error("Could not write the overview: every AI model failed.")
                except Exception as e:
                    msg = f"Failed to write the overview: {e}"
                    logger.error(msg)
                    log_error(msg)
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

        logger.info(f"Ingestion run finished ({status}). Ingested {items_ingested} items. Errors: {len(errors_logged)}")
        return {
            "run_id": run_id,
            "status": status,
            "items_ingested": items_ingested,
            "errors_count": len(errors_logged),
            "duration_seconds": (finish_time - start_time).total_seconds(),
        }

    def _collect_candidates(self, report, log_error) -> List[Dict[str, Any]]:
        candidates: List[Dict[str, Any]] = []
        sources_total = len(self.config.sources.rss) + len(self.config.sources.search_queries)
        sources_done = 0
        report({"stage": "Collecting sources", "sources_done": 0, "sources_total": sources_total})

        # 1. RSS Feeds
        for rss in self.config.sources.rss:
            report({"current_item": rss.name})
            try:
                candidates.extend(self.fetch_rss_items(rss.name, rss.url, rss.tier))
            except Exception as e:
                msg = f"RSS Source {rss.name} failed: {e}"
                logger.error(msg)
                log_error(msg)
            sources_done += 1
            report({"sources_done": sources_done, "candidates": len(candidates)})

        # 2. DuckDuckGo Queries
        for q in self.config.sources.search_queries:
            report({"current_item": q.name})
            try:
                candidates.extend(self.fetch_duckduckgo_items(q.name, q.query, q.tier, q.max_results))
            except Exception as e:
                msg = f"Search Source {q.name} failed: {e}"
                logger.error(msg)
                log_error(msg)
            sources_done += 1
            report({"sources_done": sources_done, "candidates": len(candidates)})

        return candidates

    def _process_candidates(self, candidates, report, log_error, llm_usage: Counter) -> int:
        now_utc = datetime.now(timezone.utc)
        today_str = datetime.now().strftime("%Y-%m-%d")
        items_ingested = 0
        report({"stage": "Analyzing items", "processed": 0, "current_item": None})

        # 3. Deterministic Pre-parsing & Processing
        for processed, item in enumerate(candidates, start=1):
            report({"processed": processed - 1})
            raw_url = item.get("url", "")
            canonical_url = canonicalize_url(raw_url)
            if not canonical_url:
                continue

            # Check if older than the configured maximum age
            published_dt = item.get("published_at")
            if is_older_than(published_dt, self.config.max_age_hours, now_utc):
                continue

            # Deduplication: already ingested?
            if is_url_ingested(canonical_url, self.db_path):
                continue

            raw_title = item.get("title", "").strip()
            if not raw_title:
                continue

            report({"current_item": raw_title})

            # Extract clean body text, and the publication date from the page when the source gave none
            # (scraped listing pages have no dates, so old articles would otherwise pass as new)
            clean_text, page_date = extract_article(canonical_url, fallback_snippet=item.get("snippet", ""))
            if published_dt is None and page_date is not None:
                published_dt = page_date
                if is_older_than(published_dt, self.config.max_age_hours, now_utc):
                    logger.info(
                        f"Skipping {canonical_url}: published {published_dt.date()}, "
                        f"older than {self.config.max_age_hours}h"
                    )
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
                continue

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

            # Persist item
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
            }

            inserted_id = insert_item(db_item, self.db_path)
            if inserted_id:
                items_ingested += 1
                report({"items_ingested": items_ingested})

        report({"processed": len(candidates)})
        return items_ingested
