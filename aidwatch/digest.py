import logging
from datetime import datetime
from typing import Optional
from collections import defaultdict

from aidwatch.db import get_top_items_by_date, save_digest, get_digest, delete_digest
from aidwatch.diversity import cap_per_source

logger = logging.getLogger("aidwatch.digest")

DIGEST_SIZE = 10
PER_SOURCE = 2   # so one source, or web search as a whole, cannot fill the digest

def generate_daily_digest(target_date: Optional[str] = None, db_path: Optional[str] = None) -> Optional[str]:
    """
    Generates a daily digest in Markdown:
    - Top 10 items by score for the date (default: today YYYY-MM-DD), at most PER_SOURCE from one source.
    - Grouped by Theme.
    - Includes title, direct source link, score, source name, and executive summary.
    - Stores into SQLite `digests` table.
    """
    if not target_date:
        target_date = datetime.now().strftime("%Y-%m-%d")

    items = cap_per_source(get_top_items_by_date(target_date, limit=200, db_path=db_path), DIGEST_SIZE, PER_SOURCE)
    if not items:
        logger.info(f"No items found for date {target_date} to build digest.")
        return None

    # Group by theme
    by_theme = defaultdict(list)
    for it in items:
        theme = it.get("theme") or "Other"
        by_theme[theme].append(it)

    md_lines = []
    md_lines.append(f"# Daily Intelligence Digest — {target_date}")
    md_lines.append(f"**Top {len(items)} items prioritized by strategic relevance and market signal.**\n")
    md_lines.append("---")

    for theme, theme_items in by_theme.items():
        md_lines.append(f"\n## 📌 {theme}\n")
        for item in theme_items:
            title = item.get("title", "Untitled")
            url = item.get("canonical_url", "#")
            source = item.get("source_name", "Unknown")
            industry = item.get("industry", "Technology")
            score = item.get("total_score", 0.0)
            summary = item.get("summary", "")

            md_lines.append(f"### [{title}]({url})")
            md_lines.append(f"**Source:** {source} | **Industry:** {industry} | **Score:** `{score}/100`")
            md_lines.append(f"\n> {summary}\n")

    md_content = "\n".join(md_lines)

    # Save to digests table
    save_digest(target_date, md_content, item_count=len(items), db_path=db_path)
    logger.info(f"Digest generated and saved for {target_date} ({len(items)} items).")
    return md_content



def refresh_digest(target_date: str) -> None:
    """Rebuild an existing digest after a review change (a rejection, an undo, new tags).

    Dates without a digest are left alone; a digest whose signals were all rejected is removed.
    """
    if not get_digest(target_date):
        return
    if generate_daily_digest(target_date) is None:
        delete_digest(target_date)
        logger.info(f"Digest for {target_date} removed: no signals left.")
