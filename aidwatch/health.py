"""
Source health: for each configured source, did the latest runs reach it and did it bring anything?

Each news run stores, in its stats, one entry per source under "by_source" (see IngestionPipeline). This module
turns the latest runs into one row per configured source for the Runs page.
"""
import json
from typing import Any, Dict, List, Optional

from aidwatch.config import AppConfig

# How many past runs are searched for a source's last success
HISTORY_RUNS = 30


def rss_source_id(url: str) -> str:
    """Sources are told apart by address: several feeds may share one name (e.g. "Big Four insights")."""
    return f"rss:{url}"


def search_source_id(name: str) -> str:
    return f"search:{name}"


def empty_source_stats() -> Dict[str, Any]:
    return {"found": 0, "added": 0, "already_known": 0, "too_old": 0, "error": None}


def _news_runs_with_stats(runs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Finished news runs, newest first, with their parsed per-source stats."""
    out = []
    for run in runs:
        if (run.get("triggered_by") or "").startswith("prospects-") or not run.get("stats"):
            continue
        try:
            by_source = json.loads(run["stats"]).get("by_source") or {}
        except (ValueError, AttributeError):
            continue
        if by_source:
            out.append({**run, "by_source": by_source})
    return out


def source_health(config: AppConfig, runs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One row per configured source, in Settings order.

    status: "off" (switched off), "new" (not fetched by any recorded run yet), "failed" (the latest run could not
    read it), "empty" (read, but it listed no article), "ok".
    """
    news_runs = _news_runs_with_stats(runs[:HISTORY_RUNS])
    sources = [(rss_source_id(r.url), r.name, r.url, "feed", r.enabled, r.category) for r in config.sources.rss]
    sources += [(search_source_id(q.name), q.name, q.query, "search", q.enabled, "") for q in config.sources.search_queries]

    rows = []
    for key, name, target, kind, enabled, category in sources:
        latest: Optional[Dict[str, Any]] = None
        latest_run = None
        last_ok_at = None
        for run in news_runs:
            entry = run["by_source"].get(key)
            if entry is None:
                continue
            if latest is None:
                latest, latest_run = entry, run
            if not entry.get("error") and entry.get("found"):
                last_ok_at = run.get("finished_at") or run.get("started_at")
                break
        if not enabled:
            status = "off"
        elif latest is None:
            status = "new"
        elif latest.get("error"):
            status = "failed"
        elif not latest.get("found"):
            status = "empty"
        else:
            status = "ok"
        rows.append({
            "name": name, "target": target, "kind": kind, "category": category, "status": status,
            "latest": latest or {}, "checked_at": latest_run.get("started_at") if latest_run else None,
            "last_ok_at": last_ok_at,
        })
    return rows


def health_summary(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {"ok": 0, "empty": 0, "failed": 0, "new": 0, "off": 0}
    for row in rows:
        counts[row["status"]] += 1
    return counts


def test_source(config: AppConfig, kind: str, name: str, target: str, max_results: int = 5) -> Dict[str, Any]:
    """Fetch one source now, the way a run does, without AI and without storing anything.

    Returns {"ok", "error", "count", "mode" ("feed", "page" or "search"), "newest" (listed date), "samples"}.
    """
    from datetime import datetime, timezone
    from aidwatch.ingest import IngestionPipeline
    from aidwatch.parser import credible_date

    result: Dict[str, Any] = {"ok": False, "error": None, "count": 0, "mode": kind, "newest": None, "samples": []}
    if not target:
        result["error"] = "Enter an address or search words first."
        return result
    try:
        pipeline = IngestionPipeline(config, llm=object())   # no AI call is made
        if kind == "search":
            items = pipeline.fetch_duckduckgo_items(name, target, max_results=max_results)
        else:
            items = pipeline.fetch_rss_items(name, target, "tier_2")
            result["mode"] = "feed" if any(i.get("listed_by") == "feed" for i in items) else "page"
    except Exception as e:
        result["error"] = str(e)[:300]
        return result
    now = datetime.now(timezone.utc)
    dates = [d for d in (credible_date(i.get("listed_at"), now) for i in items) if d]
    result.update(ok=True, count=len(items), newest=max(dates).isoformat() if dates else None,
                  samples=[{"title": i["title"], "source": i["source_name"], "discovered": bool(i.get("found_via"))}
                           for i in items[:3]])
    return result
