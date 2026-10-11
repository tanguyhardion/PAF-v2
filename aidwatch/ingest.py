import json
import logging
import time
from datetime import datetime, timezone
from collections import Counter
from typing import Callable, List, Dict, Any, Optional
import feedparser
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
    is_older_than_48h,
    extract_article_text,
)
from aidwatch.scorer import compute_item_score
from aidwatch.llm import LLMClient
from aidwatch.digest import generate_daily_digest

logger = logging.getLogger("aidwatch.ingest")


class IngestionPipeline:
    def __init__(self, config: Optional[AppConfig] = None, db_path: Optional[str] = None):
        self.config = config or load_config()
        self.db_path = db_path
        self.llm = LLMClient()
        init_db(self.db_path)

    def fetch_rss_items(self, source_name: str, feed_url: str, tier: str) -> List[Dict[str, Any]]:
        raw_items = []
        try:
            feed = feedparser.parse(feed_url)
            if feed.bozo and not feed.entries:
                logger.warning(f"Failed to parse RSS feed {source_name} ({feed_url}): {feed.bozo_exception}")
                return []

            for entry in feed.entries:
                link = entry.get("link", "")
                title = entry.get("title", "")
                summary = entry.get("summary", "") or entry.get("description", "")
                published_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
                published_dt = parse_date_to_utc(published_parsed)

                raw_items.append({
                    "source_name": source_name,
                    "tier": tier,
                    "url": link,
                    "title": title,
                    "snippet": summary,
                    "published_at": published_dt,
                })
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

            # Check if older than 48 hours
            published_dt = item.get("published_at")
            if is_older_than_48h(published_dt, now_utc):
                continue

            # Deduplication: already ingested?
            if is_url_ingested(canonical_url, self.db_path):
                continue

            raw_title = item.get("title", "").strip()
            if not raw_title:
                continue

            report({"current_item": raw_title})

            # Extract clean body text
            clean_text = extract_article_text(canonical_url, fallback_snippet=item.get("snippet", ""))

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
