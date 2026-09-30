import logging
import time
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
import feedparser
from duckduckgo_search import DDGS

from dget.config import AppConfig, load_config
from dget.db import (
    is_url_ingested,
    insert_item,
    get_db_connection,
    init_db
)
from dget.parser import (
    canonicalize_url,
    parse_date_to_utc,
    is_older_than_48h,
    extract_article_text
)
from dget.scorer import compute_item_score
from dget.llm import GeminiClient
from dget.digest import generate_daily_digest

logger = logging.getLogger("dget.ingest")

class IngestionPipeline:
    def __init__(self, config: Optional[AppConfig] = None, db_path: Optional[str] = None):
        self.config = config or load_config()
        self.db_path = db_path
        self.llm = GeminiClient()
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
                    "published_at": published_dt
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
                        "published_at": datetime.now(timezone.utc)
                    })
        except Exception as e:
            logger.error(f"Error fetching DuckDuckGo query '{query}': {e}")
        return raw_items

    def run_pipeline(self) -> Dict[str, Any]:
        """
        Executes full ingestion run:
        1. Collects candidates from RSS and DuckDuckGo.
        2. Pre-parses (canonical URL, 48h check, dedupe against DB).
        3. LLM analysis (with fallback models).
        4. Scoring & DB storage.
        5. Generates daily digest.
        """
        start_time = datetime.now()
        logger.info("Starting ingestion pipeline run...")

        # Record in ingestion_runs
        conn = get_db_connection(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO ingestion_runs (started_at, status) VALUES (?, ?)",
            (start_time.isoformat(), "RUNNING")
        )
        run_id = cursor.lastrowid
        conn.commit()
        conn.close()

        errors_logged = []
        items_ingested = 0
        candidates = []

        # 1. RSS Feeds
        for rss in self.config.sources.rss:
            try:
                feed_items = self.fetch_rss_items(rss.name, rss.url, rss.tier)
                candidates.extend(feed_items)
            except Exception as e:
                msg = f"RSS Source {rss.name} failed: {e}"
                logger.error(msg)
                errors_logged.append(msg)

        # 2. DuckDuckGo Queries
        for q in self.config.sources.search_queries:
            try:
                search_items = self.fetch_duckduckgo_items(q.name, q.query, q.tier, q.max_results)
                candidates.extend(search_items)
            except Exception as e:
                msg = f"Search Source {q.name} failed: {e}"
                logger.error(msg)
                errors_logged.append(msg)

        now_utc = datetime.now(timezone.utc)
        today_str = datetime.now().strftime("%Y-%m-%d")

        # 3. Deterministic Pre-parsing & Processing
        for item in candidates:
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
                    allowed_industries=self.config.industries
                )
            except Exception as e:
                msg = f"LLM parsing exception for {canonical_url}: {e}"
                logger.warning(msg)
                errors_logged.append(msg)

            if not llm_result:
                # LLM failed or malformed twice, skip item as per requirements
                continue

            # 5. Compute Scoring
            scores = compute_item_score(
                tier_name=item.get("tier", "tier_2"),
                tier_weights_config=self.config.tiers,
                relevance_score=llm_result["relevance_score"],
                published_at_utc=published_dt,
                weights_config=self.config.weights,
                now_utc=now_utc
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
                "created_at": datetime.now().isoformat()
            }

            inserted_id = insert_item(db_item, self.db_path)
            if inserted_id:
                items_ingested += 1

        # 6. Generate Daily Digest
        try:
            generate_daily_digest(target_date=today_str, db_path=self.db_path)
        except Exception as e:
            msg = f"Failed to generate daily digest: {e}"
            logger.error(msg)
            errors_logged.append(msg)

        # Update run status
        finish_time = datetime.now()
        conn = get_db_connection(self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            """UPDATE ingestion_runs 
               SET finished_at = ?, status = ?, items_ingested = ?, errors_logged = ? 
               WHERE id = ?""",
            (finish_time.isoformat(), "SUCCESS", items_ingested, "\n".join(errors_logged), run_id)
        )
        conn.commit()
        conn.close()

        logger.info(f"Ingestion run finished. Ingested {items_ingested} items. Errors: {len(errors_logged)}")
        return {
            "run_id": run_id,
            "items_ingested": items_ingested,
            "errors_count": len(errors_logged),
            "duration_seconds": (finish_time - start_time).total_seconds()
        }

