"""
Database layer for AI & Data Watch.

Backend selection (resolved once at init_db()):
  - DATABASE_URL env var is set  ->  PostgreSQL (e.g. Supabase), see postgres.py
  - Otherwise                    ->  SQLite (local file, default), see sqlite.py
  - If PostgreSQL is unreachable ->  falls back to SQLite with a warning on a laptop;
                                     with APP_ENV=production it is an error (no silent switch of database)
  - Demo database on (Settings)  ->  web requests use a copy of demo/demo.db instead; runs do not (demo_db.py)

The rest of the app only uses the functions below. The optional `db_path` parameter is honoured by the
SQLite backend and ignored by Postgres. Shared SQL lives in base.py.
"""

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from aidwatch import demo_db
from aidwatch.db.base import ITEM_ANALYSIS_FIELDS, ITEM_SORTS, RANKED_SORT, REJECT_REASONS, REVIEW_STATUSES, _Backend
from aidwatch.db.postgres import PostgresBackend
from aidwatch.db.sqlite import SQLiteBackend
from aidwatch.security import is_production

logger = logging.getLogger("aidwatch.db")

# ─────────────────────────────────────────────────────────────────────────────
# Backend singleton & factory
# ─────────────────────────────────────────────────────────────────────────────

_backend: Optional[_Backend] = None


def _make_sqlite(db_path: Optional[str] = None) -> _Backend:
    path = db_path or os.getenv("DATABASE_PATH", "aidwatch.db")
    logger.info(f"Using SQLite backend at: {path}")
    return SQLiteBackend(path)


def _make_backend(db_path: Optional[str] = None) -> _Backend:
    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url:
        try:
            backend = PostgresBackend(database_url)
            logger.info("Using PostgreSQL backend (DATABASE_URL is set).")
            return backend
        except Exception as e:
            if is_production():
                raise
            logger.warning(f"PostgreSQL unavailable ({e}); falling back to SQLite.")
    return _make_sqlite(db_path)


_demo_backend: Optional[_Backend] = None


def _get_demo_backend() -> _Backend:
    """The demo database's working copy (demo_db.py), with every table and added column in place."""
    global _demo_backend
    if _demo_backend is None:
        backend = SQLiteBackend(str(demo_db.working_path()))
        _init_tables(backend)
        _demo_backend = backend
    return _demo_backend


def forget_demo_backend() -> None:
    """Called when the working copy is replaced, so the next request sets it up again."""
    global _demo_backend
    _demo_backend = None


def get_backend(db_path: Optional[str] = None) -> _Backend:
    global _backend
    if demo_db.active():
        return _get_demo_backend()
    if _backend is None:
        _backend = _make_backend(db_path)
    return _backend


# ─────────────────────────────────────────────────────────────────────────────
# Public API  (signatures match existing callers)
# ─────────────────────────────────────────────────────────────────────────────

def init_db(db_path: Optional[str] = None) -> None:
    """Initialize database and tables. Safe to call multiple times."""
    global _backend
    # Built first and only then swapped in: if this fails, the app keeps the database it was using
    backend = _make_backend(db_path)
    _backend = backend
    try:
        _init_tables(_backend)
    except Exception as e:
        if isinstance(_backend, SQLiteBackend) or is_production():
            raise
        logger.warning(f"PostgreSQL init failed ({e}); falling back to SQLite.")
        _backend = _make_sqlite(db_path)
        _init_tables(_backend)


def _init_tables(backend: _Backend) -> None:
    backend.init_db()
    backend.init_prospect_tables()
    backend.init_newsletter_tables()
    backend.init_briefing_tables()
    backend.init_topic_brief_tables()
    backend.init_feedback_tables()
    backend.init_added_columns()


# ── Feedback: likes, dislikes and views ──────────────────────────────────────

def set_vote(item_id: int, username: str, vote: int) -> None:
    """vote: 1 like, -1 dislike, 0 takes the vote back."""
    get_backend().set_vote(item_id, username, vote, datetime.now().isoformat())


def get_vote(item_id: int, username: str) -> int:
    return get_backend().get_vote(item_id, username)


def record_view(item_id: int, viewer: str) -> None:
    """Counted once per viewer and signal."""
    get_backend().record_view(item_id, viewer, datetime.now().isoformat())


def set_flag(item_id: int, username: str, flag: str, on: bool) -> None:
    """Turn one of this user's next-step flags on or off for a signal (next_steps.py)."""
    get_backend().set_flag(item_id, username, flag, on, datetime.now().isoformat())


def get_flags(item_ids: List[int]) -> Dict[int, Dict[str, List[str]]]:
    """{item id: {flag: [user names]}} for the signals that have any."""
    return get_backend().get_flags(item_ids)


def record_click(item_id: int, viewer: str) -> None:
    """A click through to the original article, counted once per viewer and signal."""
    get_backend().record_click(item_id, viewer, datetime.now().isoformat())


def get_feedback_counts(item_ids: List[int]) -> Dict[int, Dict[str, int]]:
    return get_backend().get_feedback_counts(item_ids)


# ── Overviews ────────────────────────────────────────────────────────────────

def save_briefing(briefing: Dict[str, Any]) -> int:
    return get_backend().save_briefing(briefing)


def get_briefing(briefing_id: int) -> Optional[Dict[str, Any]]:
    return get_backend().get_briefing(briefing_id)


def get_latest_briefing(period: Optional[str] = None, published_only: bool = True) -> Optional[Dict[str, Any]]:
    """The newest overview; visitors only ever see published ones."""
    return get_backend().get_latest_briefing(period, published_only)


def get_briefings(limit: int = 20, published_only: bool = True) -> List[Dict[str, Any]]:
    return get_backend().get_briefings(limit, published_only)


def set_briefing_status(briefing_id: int, status: str) -> None:
    get_backend().set_briefing_status(briefing_id, status)


# ── Topic briefs ─────────────────────────────────────────────────────────────

def save_topic_brief(brief: Dict[str, Any]) -> int:
    return get_backend().save_topic_brief(brief)


def get_topic_brief(brief_id: int) -> Optional[Dict[str, Any]]:
    return get_backend().get_topic_brief(brief_id)


def find_topic_brief(filters_json: str, source_ids: str) -> Optional[Dict[str, Any]]:
    """The latest brief written for these filters from exactly these signals, if any."""
    return get_backend().find_topic_brief(filters_json, source_ids)


def get_topic_briefs(limit: int = 20) -> List[Dict[str, Any]]:
    return get_backend().get_topic_briefs(limit)


def count_topic_briefs_since(created_by: str, since: str) -> int:
    return get_backend().count_topic_briefs_since(created_by, since)


def is_url_ingested(canonical_url: str, db_path: Optional[str] = None) -> bool:
    return get_backend(db_path).is_url_ingested(canonical_url)


# Item fields added later; callers that do not set them store NULL
_ITEM_OPTIONAL_FIELDS = {"date_source": None, "found_at": None, "found_via": None,
                         **{field: None for field in ITEM_ANALYSIS_FIELDS}}


def insert_item(item_data: Dict[str, Any], db_path: Optional[str] = None) -> Optional[int]:
    return get_backend(db_path).insert_item({**_ITEM_OPTIONAL_FIELDS, **item_data})


def get_items(
    query: Optional[str] = None,
    theme: Optional[str] = None,
    industry: Optional[str] = None,
    date: Optional[str] = None,
    min_score: Optional[float] = None,
    limit: int = 50,
    offset: int = 0,
    db_path: Optional[str] = None,
    date_from: Optional[str] = None,
    review_status: Optional[str] = None,
    hide_rejected: bool = False,
    sort: str = "score",
    one_per_story: bool = False,
    places: Optional[List[str]] = None,
    steps: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """review_status keeps one status; hide_rejected drops rejected signals (the public feed).
    sort is one of ITEM_SORTS: best score first (default), newest or oldest publication first, most useful;
    or RANKED_SORT, "recommended": the score fading with age plus the team's votes and reading (ranking.py).
    one_per_story keeps only the lead of each story among the signals the filters keep (stories.py).
    places keeps the signals tagged with one of these places (geography.places_for).
    steps keeps the signals someone flagged with one of these next steps (next_steps.steps_for)."""
    backend = get_backend(db_path)
    if sort == RANKED_SORT:
        from aidwatch import ranking
        # Each row carries its own feedback counts (likes, dislikes, views, clicks, flags)
        rows = backend.get_rank_rows(query, theme, industry, date, min_score, date_from, review_status, hide_rejected,
                                     one_per_story, places, steps)
        ids = ranking.order(rows, {int(r["id"]): r for r in rows})
        return backend.get_items_by_ids(ids[offset:offset + limit])
    return backend.get_items(
        query, theme, industry, date, min_score, limit, offset, date_from, review_status, hide_rejected,
        sort if sort in ITEM_SORTS else "score", one_per_story, places, steps,
    )


def get_item_stats(
    query: Optional[str] = None,
    theme: Optional[str] = None,
    industry: Optional[str] = None,
    date: Optional[str] = None,
    min_score: Optional[float] = None,
    date_from: Optional[str] = None,
    review_status: Optional[str] = None,
    hide_rejected: bool = False,
    one_per_story: bool = False,
    places: Optional[List[str]] = None,
    steps: Optional[List[str]] = None,
    **_ignored: Any,
) -> Dict[str, Any]:
    """For the same filters as get_items: {"total", "top" (scoring 80+), "first_published", "last_published"}.
    Paging and sort arguments are accepted and ignored, so callers can pass one set of filters to both."""
    stats = get_backend().get_item_stats(query, theme, industry, date, min_score, date_from, review_status, hide_rejected,
                                         one_per_story, places, steps)
    stats = dict(stats or {})
    return {**stats, "total": int(stats.get("total") or 0), "top": int(stats.get("top") or 0)}


def get_geographies() -> List[str]:
    """Every place signals are tagged with (geography.py), for the Place filter."""
    return get_backend().get_geographies()


def set_item_review(item_id: int, status: str, reason: Optional[str] = None) -> None:
    """Reject a signal, or put it back in the feed ("approved"). A rejection keeps its reason (REJECT_REASONS key,
    "other" when none or an unknown one is given); other statuses clear it."""
    if status not in REVIEW_STATUSES:
        raise ValueError(f"Unknown review status: {status}")
    reviewed_at = None if status == "pending" else datetime.now().isoformat()
    if status == "rejected":
        reason = reason if reason in REJECT_REASONS else "other"
    else:
        reason = None
    get_backend().set_item_review(item_id, status, reviewed_at, reason)


def set_item_tags(item_id: int, theme: str, industry: str) -> None:
    """Overwrite the AI-assigned theme and industry with a reviewer's choice."""
    get_backend().set_item_tags(item_id, theme, industry)


def get_review_counts() -> Dict[str, int]:
    """Number of signals per review status."""
    return get_backend().get_review_counts()


def bulk_reject_below(below: float) -> List[int]:
    """Reject every signal in the feed scoring below `below`. Returns their ids."""
    return get_backend().bulk_reject_below(datetime.now().isoformat(), below)


def get_feed_items(date_from: str, date_to: str) -> List[Dict[str, Any]]:
    """Signals in the feed (every one not rejected) ingested in a date range (inclusive), best score first."""
    return get_backend().get_feed_items(date_from, date_to)


# ── Stories (the same news covered by several sources, see stories.py) ──────

def get_story_candidates(published_from: str, published_to: str, exclude_id: int) -> List[Dict[str, Any]]:
    """Signals published in a window (ISO strings), to match a signal against."""
    return get_backend().get_story_candidates(published_from, published_to, exclude_id)


def get_story_members(story_ids: List[str]) -> List[Dict[str, Any]]:
    """Every signal of these stories, each story's lead first."""
    return get_backend().get_story_members([str(s) for s in story_ids if s])


def set_story(item_ids: List[int], story_id: Optional[str]) -> None:
    """Put signals in a story, or take them out of any (None)."""
    get_backend().set_story([int(i) for i in item_ids], story_id)


def get_items_for_grouping() -> List[Dict[str, Any]]:
    """Every signal, oldest first, with the fields matching needs (for the one-off grouping of older signals)."""
    return get_backend().get_items_for_grouping()


# ── Newsletter issues ───────────────────────────────────────────────────────

def create_newsletter(title: str, date_from: str, date_to: str, items_json: str) -> int:
    return get_backend().create_newsletter(title, date_from, date_to, items_json, datetime.now().isoformat())


def get_newsletters(limit: int = 50) -> List[Dict[str, Any]]:
    return get_backend().get_newsletters(limit)


def get_newsletter(newsletter_id: int) -> Optional[Dict[str, Any]]:
    return get_backend().get_newsletter(newsletter_id)


def update_newsletter(newsletter_id: int, title: str, intro: str, items_json: str) -> None:
    get_backend().update_newsletter(newsletter_id, title, intro, items_json, datetime.now().isoformat())


def set_newsletter_status(newsletter_id: int, status: str) -> None:
    get_backend().set_newsletter_status(newsletter_id, status, datetime.now().isoformat())


def record_newsletter_send(newsletter_id: int, sent_by: str, recipients: List[str], failed: List[str]) -> None:
    """Keep who an issue was sent to and mark the issue as sent."""
    get_backend().record_newsletter_send(
        newsletter_id, sent_by, ", ".join(recipients), ", ".join(failed), datetime.now().isoformat()
    )


def claim_newsletter_send(newsletter_id: int) -> bool:
    """Mark a final issue as being sent. False when it is not final (a draft, already sent, or being sent now)."""
    return get_backend().claim_newsletter_send(newsletter_id, datetime.now().isoformat())


def release_newsletter_send(newsletter_id: int) -> None:
    """Back to final after a send that delivered nothing, so it can be sent again."""
    get_backend().release_newsletter_send(newsletter_id, datetime.now().isoformat())


def get_newsletter_sends(newsletter_id: int) -> List[Dict[str, Any]]:
    return get_backend().get_newsletter_sends(newsletter_id)


def delete_newsletter(newsletter_id: int) -> None:
    get_backend().delete_newsletter(newsletter_id)


def get_latest_item_date(db_path: Optional[str] = None) -> Optional[str]:
    return get_backend(db_path).get_latest_item_date()


def get_item_by_id(item_id: int, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    return get_backend(db_path).get_item_by_id(item_id)


def get_top_items_by_date(
    target_date: str, limit: int = 10, db_path: Optional[str] = None
) -> List[Dict[str, Any]]:
    return get_backend(db_path).get_top_items_by_date(target_date, limit)


def start_ingestion_run(started_at: str, trigger: str = "manual") -> int:
    """Insert a new ingestion_runs row and return its id."""
    return get_backend().start_ingestion_run(started_at, trigger)


def finish_ingestion_run(
    run_id: int,
    finished_at: str,
    status: str,
    items_ingested: int,
    errors_logged: str,
    llm_usage: str = "",
) -> None:
    """Update an ingestion_runs row with the final status."""
    get_backend().finish_ingestion_run(run_id, finished_at, status, items_ingested, errors_logged, llm_usage)


def set_run_stats(run_id: int, stats: Dict[str, Any]) -> None:
    """Store what a run collected and why items were skipped (shown on the Runs page)."""
    get_backend().set_run_stats(run_id, json.dumps(stats))


def get_ingestion_runs(limit: int = 50) -> List[Dict[str, Any]]:
    """Most recent ingestion runs, newest first."""
    return get_backend().get_ingestion_runs(limit)


def mark_interrupted_runs() -> int:
    """Flag runs left as RUNNING by a previous process (crash or restart) as INTERRUPTED."""
    return get_backend().mark_interrupted_runs(datetime.now().isoformat())


# ── Prospect Watch ──────────────────────────────────────────────────────────

def is_signal_url_seen(source_url: str) -> bool:
    return get_backend().is_signal_url_seen(source_url)


def insert_signal(data: Dict[str, Any]) -> Optional[int]:
    return get_backend().insert_signal(data)


def get_prospects(country: Optional[str] = None, industry: Optional[str] = None,
                  since: Optional[str] = None) -> List[Dict[str, Any]]:
    """One row per company seen in signals, most recent first."""
    return get_backend().get_prospects(country, industry, since)


def get_signals(company_key: Optional[str] = None, since: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    return get_backend().get_signals(company_key, since, limit)


def insert_proposal(data: Dict[str, Any]) -> Optional[int]:
    return get_backend().insert_proposal(data)


def get_proposals(status: Optional[str] = None, company_key: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    return get_backend().get_proposals(status, company_key, limit)


def update_proposal(proposal_id: int, data: Dict[str, Any]) -> None:
    """Rewrite an open draft in place (columns given in `data`)."""
    get_backend().update_proposal(proposal_id, data)


def get_signals_by_ids(ids: List[int]) -> List[Dict[str, Any]]:
    return get_backend().get_signals_by_ids([int(i) for i in ids])


def get_company_followup(company_key: str) -> Optional[Dict[str, Any]]:
    """The team's follow-up of one company (owner, stage, notes, not_a_fit), or None."""
    return get_backend().get_company_followup(company_key)


def set_company_followup(company_key: str, owner: str, stage: str, notes: str, not_a_fit: bool) -> None:
    get_backend().set_company_followup(company_key, owner, stage, notes, not_a_fit, datetime.now().isoformat())


def not_a_fit_keys() -> List[str]:
    """Companies the team marked as not a fit: no proposals are drafted for them."""
    return get_backend().not_a_fit_keys()


def get_proposal(proposal_id: int) -> Optional[Dict[str, Any]]:
    return get_backend().get_proposal(proposal_id)


def set_proposal_status(proposal_id: int, status: str) -> None:
    get_backend().set_proposal_status(proposal_id, status)


def delete_company(company_key: str) -> None:
    """Erase every signal and proposal about one company (e.g. on an objection request)."""
    get_backend().delete_company(company_key)


def purge_prospect_data(before: str) -> int:
    """Delete signals and proposals created before `before` (ISO timestamp). Returns rows removed."""
    return get_backend().purge_prospect_data(before)
