"""Sharing a signal: the citation line pasted into a proposal or a slide, and the signal's permanent address."""

from datetime import datetime
from typing import Any, Dict, Optional


def _local_date(value: Any) -> Optional[datetime]:
    """A stored ISO timestamp (usually UTC) as a local datetime, like the dates shown in the app."""
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value)) if value else None
        except ValueError:
            return None
    if dt and dt.tzinfo:
        dt = dt.astimezone()
    return dt


def citation_date(item: Dict[str, Any]) -> str:
    """"18 Nov 2026", or "date unknown" when the article gives none."""
    dt = None if item.get("date_source") == "unknown" else _local_date(item.get("published_at"))
    return f"{dt.day} {dt:%b %Y}" if dt else "date unknown"


def citation(item: Dict[str, Any]) -> str:
    """'Title. Publisher, 18 Nov 2026. https://…' for a stored signal or a brief's / overview's source entry."""
    title = " ".join(str(item.get("title") or "").split()).rstrip(".")
    source = item.get("source_name") or item.get("source") or "Unknown source"
    url = item.get("canonical_url") or item.get("url") or ""
    return f"{title}. {source}, {citation_date(item)}." + (f" {url}" if url else "")


def article_path(item_id: int) -> str:
    """The app's link to a signal's original article: it counts the click, then redirects (feedback.py)."""
    return f"/go/{int(item_id)}"


def signal_path(item_id: int) -> str:
    """The permanent address of one signal, relative to the app's root."""
    return f"/signal/{int(item_id)}"
