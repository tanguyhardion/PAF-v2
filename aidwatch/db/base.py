"""
The storage interface shared by both databases: abstract per-backend operations, plus the operations whose
SQL is the same on SQLite and PostgreSQL (written with "?" placeholders and run through _query).
"""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Dict, List, Optional

REVIEW_STATUSES = ("pending", "approved", "rejected")
# Why a signal was rejected: key -> label. "low_score" is set by the bulk action only, not offered in the menu
REJECT_REASONS = {
    "off_topic": "Off-topic",
    "duplicate": "Duplicate",
    "old_news": "Old news",
    "promotional": "Promotional",
    "weak_source": "Weak source",
    "unreadable": "Unreadable or paywalled",
    "other": "Other",
    "low_score": "Low score",
}
BULK_REJECT_REASON = "low_score"

# Feed orderings: key -> ORDER BY clause (same SQL on SQLite and PostgreSQL)
# Items whose publication date is unknown store the time they were found, so date orderings put them last
_UNDATED_LAST = "(COALESCE(date_source, '') = 'unknown')"
ITEM_SORTS = {
    "score": "total_score DESC, id DESC",
    "newest": f"{_UNDATED_LAST}, published_at DESC, id DESC",
    "oldest": f"{_UNDATED_LAST}, published_at ASC, id ASC",
    # Most liked first: likes minus dislikes (feedback.py), then the score
    "liked": "(SELECT COALESCE(SUM(f.vote), 0) FROM item_feedback f WHERE f.item_id = id) DESC, total_score DESC, id DESC",
}
# Worked out in Python when the feed loads (ranking.py), not by an ORDER BY: the score fading with age, plus votes,
# clicks through to the article and views
RANKED_SORT = "recommended"
# The feedback counts ranking.boost reads, for each row `r` of get_rank_rows (same SQL on SQLite and PostgreSQL)
RANK_COUNT_COLUMNS = (
    "(SELECT COUNT(*) FROM item_feedback f WHERE f.item_id = r.id AND f.vote > 0) AS likes, "
    "(SELECT COUNT(*) FROM item_feedback f WHERE f.item_id = r.id AND f.vote < 0) AS dislikes, "
    "(SELECT COUNT(*) FROM item_views v WHERE v.item_id = r.id) AS views, "
    "(SELECT COUNT(*) FROM item_clicks c WHERE c.item_id = r.id) AS clicks, "
    "(SELECT COUNT(*) FROM item_flags g WHERE g.item_id = r.id) AS flags"
)

# The feed list's header for a filter: how many signals, how many score 80+, and the span of publication dates
# (undated items are left out of the span)
_DATED = "COALESCE(date_source, '') <> 'unknown'"
ITEM_STATS_COLUMNS = (
    "COUNT(*) AS total, SUM(CASE WHEN total_score >= 80 THEN 1 ELSE 0 END) AS top, "
    f"MIN(CASE WHEN {_DATED} THEN published_at END) AS first_published, "
    f"MAX(CASE WHEN {_DATED} THEN published_at END) AS last_published"
)

# One signal per story: among the rows a filter keeps, the story's lead (best tier, then best score, then the
# earliest publication). A signal outside any story is its own story. Same SQL on SQLite and PostgreSQL.
STORY_LEAD_ORDER = "tier_score DESC, total_score DESC, published_at ASC, id ASC"
_STORY_KEY = "COALESCE(story_id, 'i' || CAST(id AS TEXT))"


def items_source(where: str, one_per_story: bool = False) -> str:
    """What follows FROM in a feed query: the items `where` keeps, or only each story's lead among them."""
    if not one_per_story:
        return f"items {where}"
    return (f"(SELECT items.*, ROW_NUMBER() OVER (PARTITION BY {_STORY_KEY} ORDER BY {STORY_LEAD_ORDER}) AS story_rank "
            f"FROM items {where}) leads WHERE story_rank = 1")


# Fields read to match a new signal against recent ones (stories.py) and to list a story's coverage
STORY_FIELDS = ("id, title, summary, entities, source_name, canonical_url, published_at, date_source, found_via, "
                "review_status, story_id, tier_score, total_score")

# Analysis fields added for proposals; older items have NULL
ITEM_ANALYSIS_FIELDS = ("relevance_rationale", "client_implication", "eminence_angle", "content_type", "entities",
                        "geography")

# Columns that may be missing from older databases, added by _Backend.init_added_columns
ADDED_COLUMNS = {
    # Where the publication date came from (parser.DATE_SOURCES), when the item was found, the search that found it;
    # then the analysis for proposals: why it scored as it did, what it means for clients, a point of view to
    # publish, the kind of item (llm.base.CONTENT_TYPES), the organisations it is about (JSON list) and where it
    # happens (geography.py: a country, a region or "Global");
    # then why a reviewer rejected it (REJECT_REASONS key, NULL when not rejected); last, the story it belongs to
    # when other sources covered the same news (stories.py; NULL when it stands alone)
    "items": ("date_source", "found_at", "found_via", *ITEM_ANALYSIS_FIELDS, "reject_reason", "story_id"),
    # Where a signal's date came from; for a public tender, its response deadline (ISO)
    "prospect_signals": ("date_source", "deadline"),
    # Counts of what a run collected and why items were skipped (JSON)
    "ingestion_runs": ("stats",),
    # Overview review state: "draft", "published" or "withdrawn" (NULL: written before reviews, counts as published)
    "briefings": ("status",),
}

BRIEFING_STATUSES = ("draft", "published", "withdrawn")
_PUBLISHED = "(status IS NULL OR status = 'published')"


class _Backend(ABC):
    @abstractmethod
    def init_db(self) -> None: ...

    @abstractmethod
    def is_url_ingested(self, canonical_url: str) -> bool: ...

    @abstractmethod
    def insert_item(self, item_data: Dict[str, Any]) -> Optional[int]: ...

    @abstractmethod
    def get_items(
        self,
        query: Optional[str],
        theme: Optional[str],
        industry: Optional[str],
        date: Optional[str],
        min_score: Optional[float],
        limit: int,
        offset: int,
        date_from: Optional[str] = None,
        review_status: Optional[str] = None,
        hide_rejected: bool = False,
        sort: str = "score",
        one_per_story: bool = False,
        places: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def get_item_stats(self, query, theme, industry, date, min_score, date_from, review_status,
                       hide_rejected, one_per_story=False, places=None) -> Dict[str, Any]: ...

    def get_geographies(self) -> List[str]:
        """Every place signals are tagged with."""
        return [r["geography"] for r in self._query(
            "SELECT DISTINCT geography FROM items WHERE geography IS NOT NULL AND geography <> ''")]

    @abstractmethod
    def get_latest_item_date(self) -> Optional[str]: ...

    @abstractmethod
    def get_item_by_id(self, item_id: int) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def get_top_items_by_date(self, target_date: str, limit: int) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def start_ingestion_run(self, started_at: str, trigger: str) -> int: ...

    @abstractmethod
    def finish_ingestion_run(
        self,
        run_id: int,
        finished_at: str,
        status: str,
        items_ingested: int,
        errors_logged: str,
        llm_usage: str,
    ) -> None: ...

    @abstractmethod
    def get_ingestion_runs(self, limit: int) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def mark_interrupted_runs(self, finished_at: str) -> int: ...

    # ── Shared SQL, written with "?" placeholders ───────────────────────────
    ID_COLUMN = "INTEGER PRIMARY KEY AUTOINCREMENT"

    @abstractmethod
    def _query(self, sql: str, params: tuple = (), mode: str = "all") -> Any:
        """Run one statement. mode: "all" -> list of dicts, "one" -> dict|None, "id" -> new row id, "count" -> rowcount."""

    @abstractmethod
    def _add_column(self, table: str, column: str) -> None:
        """Add a nullable TEXT column if the table does not have it yet."""

    def init_added_columns(self) -> None:
        for table, columns in ADDED_COLUMNS.items():
            for column in columns:
                self._add_column(table, column)

    def set_run_stats(self, run_id: int, stats_json: str) -> None:
        self._query("UPDATE ingestion_runs SET stats = ? WHERE id = ?", (stats_json, run_id), "none")

    # ── Review workflow ─────────────────────────────────────────────────────
    def set_item_review(self, item_id: int, status: str, reviewed_at: Optional[str], reason: Optional[str]) -> None:
        self._query("UPDATE items SET review_status = ?, reviewed_at = ?, reject_reason = ? WHERE id = ?",
                    (status, reviewed_at, reason, item_id), "none")

    def set_item_tags(self, item_id: int, theme: str, industry: str) -> None:
        # The first manual edit keeps the AI's original tags in ai_theme / ai_industry
        self._query(
            "UPDATE items SET ai_theme = COALESCE(ai_theme, theme), ai_industry = COALESCE(ai_industry, industry), "
            "theme = ?, industry = ? WHERE id = ?",
            (theme, industry, item_id), "none",
        )

    def bulk_reject_below(self, reviewed_at: str, below: float) -> List[str]:
        """Reject every signal in the feed scoring below `below`. Returns their ids."""
        where, params = "review_status <> 'rejected' AND total_score < ?", (below,)
        ids = [int(r["id"]) for r in self._query(f"SELECT id FROM items WHERE {where}", params)]
        self._query(f"UPDATE items SET review_status = 'rejected', reviewed_at = ?, reject_reason = ? WHERE {where}",
                    (reviewed_at, BULK_REJECT_REASON, *params), "none")
        return ids

    def get_feed_items(self, date_from: str, date_to: str) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT * FROM items WHERE review_status <> 'rejected' AND ingested_date >= ? AND ingested_date <= ? "
            "ORDER BY total_score DESC, id DESC",
            (date_from, date_to),
        )

    # ── Stories (the same news covered by several sources) ──────────────────
    def get_story_candidates(self, published_from: str, published_to: str, exclude_id: int) -> List[Dict[str, Any]]:
        return self._query(
            f"SELECT {STORY_FIELDS} FROM items WHERE published_at >= ? AND published_at <= ? AND id <> ? ORDER BY id",
            (published_from, published_to, exclude_id))

    def get_story_members(self, story_ids: List[str]) -> List[Dict[str, Any]]:
        if not story_ids:
            return []
        return self._query(
            f"SELECT {STORY_FIELDS} FROM items WHERE story_id IN ({', '.join('?' for _ in story_ids)}) "
            f"ORDER BY {STORY_LEAD_ORDER}", tuple(story_ids))

    def set_story(self, item_ids: List[int], story_id: Optional[str]) -> None:
        if item_ids:
            self._query(f"UPDATE items SET story_id = ? WHERE id IN ({', '.join('?' for _ in item_ids)})",
                        (story_id, *item_ids), "none")

    def get_items_for_grouping(self) -> List[Dict[str, Any]]:
        return self._query(f"SELECT {STORY_FIELDS} FROM items ORDER BY id")

    def get_review_counts(self) -> Dict[str, int]:
        rows = self._query("SELECT review_status, COUNT(*) AS n FROM items GROUP BY review_status")
        counts = {status: 0 for status in REVIEW_STATUSES}
        for row in rows:
            if row["review_status"] in counts:
                counts[row["review_status"]] = row["n"]
        return counts

    # ── Feedback: likes, dislikes, views and clicks through (feedback.py) ───
    def init_feedback_tables(self) -> None:
        # One vote per user and signal: +1 like, -1 dislike (no row: no vote)
        self._query("""
            CREATE TABLE IF NOT EXISTS item_feedback (
                item_id     INTEGER NOT NULL,
                username    TEXT NOT NULL,
                vote        INTEGER NOT NULL,
                updated_at  TEXT NOT NULL,
                PRIMARY KEY (item_id, username)
            )""", mode="none")
        # One view per viewer and signal (a logged-in user, or a visitor's session)
        self._query("""
            CREATE TABLE IF NOT EXISTS item_views (
                item_id    INTEGER NOT NULL,
                viewer     TEXT NOT NULL,
                viewed_at  TEXT NOT NULL,
                PRIMARY KEY (item_id, viewer)
            )""", mode="none")
        # One click through to the original article per viewer and signal
        self._query("""
            CREATE TABLE IF NOT EXISTS item_clicks (
                item_id     INTEGER NOT NULL,
                viewer      TEXT NOT NULL,
                clicked_at  TEXT NOT NULL,
                PRIMARY KEY (item_id, viewer)
            )""", mode="none")
        # "Next step" flags (next_steps.py): each user turns each flag on or off for a signal
        self._query("""
            CREATE TABLE IF NOT EXISTS item_flags (
                item_id     INTEGER NOT NULL,
                username    TEXT NOT NULL,
                flag        TEXT NOT NULL,
                flagged_at  TEXT NOT NULL,
                PRIMARY KEY (item_id, username, flag)
            )""", mode="none")

    def set_vote(self, item_id: int, username: str, vote: int, now: str) -> None:
        if vote == 0:
            self._query("DELETE FROM item_feedback WHERE item_id = ? AND username = ?", (item_id, username), "none")
            return
        self._query(
            "INSERT INTO item_feedback (item_id, username, vote, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (item_id, username) DO UPDATE SET vote = excluded.vote, updated_at = excluded.updated_at",
            (item_id, username, vote, now), "none")

    def get_vote(self, item_id: int, username: str) -> int:
        row = self._query("SELECT vote FROM item_feedback WHERE item_id = ? AND username = ?", (item_id, username), "one")
        return int(row["vote"]) if row else 0

    def record_view(self, item_id: int, viewer: str, now: str) -> None:
        self._query("INSERT INTO item_views (item_id, viewer, viewed_at) VALUES (?, ?, ?) "
                    "ON CONFLICT (item_id, viewer) DO NOTHING", (item_id, viewer, now), "none")

    def record_click(self, item_id: int, viewer: str, now: str) -> None:
        self._query("INSERT INTO item_clicks (item_id, viewer, clicked_at) VALUES (?, ?, ?) "
                    "ON CONFLICT (item_id, viewer) DO NOTHING", (item_id, viewer, now), "none")

    def set_flag(self, item_id: int, username: str, flag: str, on: bool, now: str) -> None:
        if not on:
            self._query("DELETE FROM item_flags WHERE item_id = ? AND username = ? AND flag = ?",
                        (item_id, username, flag), "none")
            return
        self._query("INSERT INTO item_flags (item_id, username, flag, flagged_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT (item_id, username, flag) DO NOTHING", (item_id, username, flag, now), "none")

    def get_flags(self, item_ids: List[int]) -> Dict[int, Dict[str, List[str]]]:
        """{item id: {flag: [user names, earliest first]}} for the signals that have any."""
        if not item_ids:
            return {}
        flags: Dict[int, Dict[str, List[str]]] = {}
        for r in self._query(f"SELECT item_id, flag, username FROM item_flags WHERE item_id IN "
                             f"({', '.join('?' for _ in item_ids)}) ORDER BY flagged_at, username", tuple(item_ids)):
            flags.setdefault(int(r["item_id"]), {}).setdefault(r["flag"], []).append(r["username"])
        return flags

    def get_feedback_counts(self, item_ids: List[int]) -> Dict[int, Dict[str, int]]:
        """{item id: {"likes", "dislikes", "views", "clicks", "flags"}} for the signals that have any."""
        if not item_ids:
            return {}
        marks = ", ".join("?" for _ in item_ids)
        counts: Dict[int, Dict[str, int]] = {}
        for r in self._query(
                "SELECT item_id, SUM(CASE WHEN vote > 0 THEN 1 ELSE 0 END) AS likes, "
                f"SUM(CASE WHEN vote < 0 THEN 1 ELSE 0 END) AS dislikes FROM item_feedback WHERE item_id IN ({marks}) "
                "GROUP BY item_id", tuple(item_ids)):
            counts.setdefault(int(r["item_id"]), {})
            counts[int(r["item_id"])].update(likes=int(r["likes"] or 0), dislikes=int(r["dislikes"] or 0))
        for r in self._query(f"SELECT item_id, COUNT(*) AS views FROM item_views WHERE item_id IN ({marks}) "
                             "GROUP BY item_id", tuple(item_ids)):
            counts.setdefault(int(r["item_id"]), {})["views"] = int(r["views"] or 0)
        for r in self._query(f"SELECT item_id, COUNT(*) AS clicks FROM item_clicks WHERE item_id IN ({marks}) "
                             "GROUP BY item_id", tuple(item_ids)):
            counts.setdefault(int(r["item_id"]), {})["clicks"] = int(r["clicks"] or 0)
        for r in self._query(f"SELECT item_id, COUNT(*) AS flags FROM item_flags WHERE item_id IN ({marks}) "
                             "GROUP BY item_id", tuple(item_ids)):
            counts.setdefault(int(r["item_id"]), {})["flags"] = int(r["flags"] or 0)
        return counts

    # ── The Recommended order (ranking.py) ──────────────────────────────────
    def get_rank_rows(self, query, theme, industry, date, min_score, date_from, review_status, hide_rejected,
                      one_per_story=False, places=None, steps=None) -> List[Dict[str, Any]]:
        """What ranking.order needs for every signal a feed filter keeps: id, score, publication date and its
        feedback counts (likes, dislikes, views, clicks, flags), in one query. The counts are looked up per row
        through each table's primary key, so no list of ids is sent, however many signals the filter keeps."""
        where, params = self._item_where(query, theme, industry, date, min_score, date_from, review_status, hide_rejected,
                                         places, steps)
        return self._query(
            f"SELECT r.id, r.total_score, r.published_at, r.date_source, {RANK_COUNT_COLUMNS} "
            f"FROM (SELECT id, total_score, published_at, date_source FROM {items_source(where, one_per_story)}) r",
            tuple(params))

    def get_items_by_ids(self, item_ids: List[int]) -> List[Dict[str, Any]]:
        """These signals, in the order given."""
        if not item_ids:
            return []
        rows = self._query(f"SELECT * FROM items WHERE id IN ({', '.join('?' for _ in item_ids)})", tuple(item_ids))
        by_id = {int(r["id"]): r for r in rows}
        return [by_id[i] for i in item_ids if i in by_id]

    # ── Overviews (LLM-written summary of a period) ─────────────────────────
    def init_briefing_tables(self) -> None:
        self._query(f"""
            CREATE TABLE IF NOT EXISTS briefings (
                id            {self.ID_COLUMN},
                period        TEXT NOT NULL,
                date_from     TEXT NOT NULL,
                date_to       TEXT NOT NULL,
                title         TEXT NOT NULL,
                overview      TEXT NOT NULL DEFAULT '',
                body          TEXT NOT NULL DEFAULT '',
                sources_json  TEXT NOT NULL DEFAULT '[]',
                llm_model     TEXT NOT NULL DEFAULT '',
                created_at    TEXT NOT NULL
            )
        """, mode="none")

    def save_briefing(self, b: Dict[str, Any]) -> int:
        return self._query(
            "INSERT INTO briefings (period, date_from, date_to, title, overview, body, sources_json, llm_model, created_at, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (b["period"], b["date_from"], b["date_to"], b["title"], b["overview"], b["body"],
             b["sources_json"], b["llm_model"], b["created_at"], b.get("status", "draft")), "id",
        )

    def get_briefing(self, briefing_id: int) -> Optional[Dict[str, Any]]:
        return self._query("SELECT * FROM briefings WHERE id = ?", (briefing_id,), "one")

    def get_latest_briefing(self, period: Optional[str] = None, published_only: bool = True) -> Optional[Dict[str, Any]]:
        conditions, params = [_PUBLISHED] if published_only else [], []
        if period:
            conditions.append("period = ?"); params.append(period)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        return self._query(f"SELECT * FROM briefings {where} ORDER BY id DESC LIMIT 1", tuple(params), "one")

    def get_briefings(self, limit: int, published_only: bool = True) -> List[Dict[str, Any]]:
        where = f"WHERE {_PUBLISHED}" if published_only else ""
        return self._query(
            "SELECT id, period, date_from, date_to, title, llm_model, created_at, status, sources_json "
            f"FROM briefings {where} ORDER BY id DESC LIMIT ?",
            (limit,),
        )

    def set_briefing_status(self, briefing_id: int, status: str) -> None:
        self._query("UPDATE briefings SET status = ? WHERE id = ?", (status, briefing_id), "none")

    # ── Topic briefs (written on demand from a feed search or filter) ──────
    def init_topic_brief_tables(self) -> None:
        self._query(f"""
            CREATE TABLE IF NOT EXISTS topic_briefs (
                id            {self.ID_COLUMN},
                label         TEXT NOT NULL,
                filters_json  TEXT NOT NULL,
                source_ids    TEXT NOT NULL,
                title         TEXT NOT NULL,
                summary       TEXT NOT NULL DEFAULT '',
                facts_json    TEXT NOT NULL DEFAULT '[]',
                points_json   TEXT NOT NULL DEFAULT '[]',
                sources_json  TEXT NOT NULL DEFAULT '[]',
                llm_model     TEXT NOT NULL DEFAULT '',
                created_by    TEXT NOT NULL DEFAULT '',
                created_at    TEXT NOT NULL
            )
        """, mode="none")

    _TOPIC_BRIEF_COLUMNS = ("label", "filters_json", "source_ids", "title", "summary", "facts_json", "points_json",
                            "sources_json", "llm_model", "created_by", "created_at")

    def save_topic_brief(self, b: Dict[str, Any]) -> int:
        cols = self._TOPIC_BRIEF_COLUMNS
        return self._query(
            f"INSERT INTO topic_briefs ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            tuple(b[c] for c in cols), "id",
        )

    def get_topic_brief(self, brief_id: int) -> Optional[Dict[str, Any]]:
        return self._query("SELECT * FROM topic_briefs WHERE id = ?", (brief_id,), "one")

    def find_topic_brief(self, filters_json: str, source_ids: str) -> Optional[Dict[str, Any]]:
        return self._query(
            "SELECT * FROM topic_briefs WHERE filters_json = ? AND source_ids = ? ORDER BY id DESC LIMIT 1",
            (filters_json, source_ids), "one",
        )

    def get_topic_briefs(self, limit: int) -> List[Dict[str, Any]]:
        return self._query("SELECT id, label, title, filters_json, created_at FROM topic_briefs ORDER BY id DESC LIMIT ?",
                           (limit,))

    def count_topic_briefs_since(self, created_by: str, since: str) -> int:
        row = self._query("SELECT COUNT(*) AS n FROM topic_briefs WHERE created_by = ? AND created_at >= ?",
                          (created_by, since), "one")
        return int((row or {}).get("n") or 0)

    # ── Newsletter issues ───────────────────────────────────────────────────
    def init_newsletter_tables(self) -> None:
        self._query(f"""
            CREATE TABLE IF NOT EXISTS newsletters (
                id          {self.ID_COLUMN},
                title       TEXT NOT NULL,
                intro       TEXT NOT NULL DEFAULT '',
                status      TEXT NOT NULL DEFAULT 'draft',
                date_from   TEXT NOT NULL,
                date_to     TEXT NOT NULL,
                items_json  TEXT NOT NULL DEFAULT '[]',
                created_at  TEXT NOT NULL,
                updated_at  TEXT NOT NULL
            )
        """, mode="none")
        # One row per real send (test sends are not recorded)
        self._query(f"""
            CREATE TABLE IF NOT EXISTS newsletter_sends (
                id             {self.ID_COLUMN},
                newsletter_id  INTEGER NOT NULL,
                sent_at        TEXT NOT NULL,
                sent_by        TEXT NOT NULL DEFAULT '',
                recipients     TEXT NOT NULL DEFAULT '',
                failed         TEXT NOT NULL DEFAULT ''
            )
        """, mode="none")

    def record_newsletter_send(self, newsletter_id: int, sent_by: str, recipients: str, failed: str, now: str) -> None:
        self._query(
            "INSERT INTO newsletter_sends (newsletter_id, sent_at, sent_by, recipients, failed) VALUES (?, ?, ?, ?, ?)",
            (newsletter_id, now, sent_by, recipients, failed), "none",
        )
        self._query("UPDATE newsletters SET status = 'sent', updated_at = ? WHERE id = ?", (now, newsletter_id), "none")

    def claim_newsletter_send(self, newsletter_id: int, now: str) -> bool:
        """Final -> sending. The update matches only while the issue is final, so of two sends at once only one wins."""
        return self._query("UPDATE newsletters SET status = 'sending', updated_at = ? WHERE id = ? AND status = 'final'",
                           (now, newsletter_id), "count") == 1

    def release_newsletter_send(self, newsletter_id: int, now: str) -> None:
        """Sending -> final, when nothing went out."""
        self._query("UPDATE newsletters SET status = 'final', updated_at = ? WHERE id = ? AND status = 'sending'",
                    (now, newsletter_id), "none")

    def get_newsletter_sends(self, newsletter_id: int) -> List[Dict[str, Any]]:
        return self._query("SELECT * FROM newsletter_sends WHERE newsletter_id = ? ORDER BY id DESC", (newsletter_id,))

    def create_newsletter(self, title: str, date_from: str, date_to: str, items_json: str, now: str) -> int:
        return self._query(
            "INSERT INTO newsletters (title, intro, status, date_from, date_to, items_json, created_at, updated_at) "
            "VALUES (?, '', 'draft', ?, ?, ?, ?, ?)",
            (title, date_from, date_to, items_json, now, now), "id",
        )

    def get_newsletters(self, limit: int) -> List[Dict[str, Any]]:
        return self._query("SELECT * FROM newsletters ORDER BY id DESC LIMIT ?", (limit,))

    def get_newsletter(self, newsletter_id: int) -> Optional[Dict[str, Any]]:
        return self._query("SELECT * FROM newsletters WHERE id = ?", (newsletter_id,), "one")

    def update_newsletter(self, newsletter_id: int, title: str, intro: str, items_json: str, now: str) -> None:
        self._query("UPDATE newsletters SET title = ?, intro = ?, items_json = ?, updated_at = ? WHERE id = ?",
                    (title, intro, items_json, now, newsletter_id), "none")

    def set_newsletter_status(self, newsletter_id: int, status: str, now: str) -> None:
        self._query("UPDATE newsletters SET status = ?, updated_at = ? WHERE id = ?", (status, now, newsletter_id), "none")

    def delete_newsletter(self, newsletter_id: int) -> None:
        self._query("DELETE FROM newsletter_sends WHERE newsletter_id = ?", (newsletter_id,), "none")
        self._query("DELETE FROM newsletters WHERE id = ?", (newsletter_id,), "none")

    # ── Prospect Watch ──────────────────────────────────────────────────────

    def init_prospect_tables(self) -> None:
        self._query(f"""
            CREATE TABLE IF NOT EXISTS prospect_signals (
                id            {self.ID_COLUMN},
                company_key   TEXT NOT NULL,
                company       TEXT NOT NULL,
                country       TEXT,
                industry      TEXT,
                is_target     INTEGER DEFAULT 0,
                signal_type   TEXT NOT NULL,
                title         TEXT NOT NULL,
                summary       TEXT NOT NULL,
                evidence      TEXT,
                inferred_need TEXT,
                confidence    INTEGER NOT NULL,
                source_url    TEXT UNIQUE NOT NULL,
                source_name   TEXT,
                fetch_mode    TEXT,
                published_at  TEXT,
                llm_model     TEXT,
                created_at    TEXT NOT NULL
            )""", mode="none")
        self._query("CREATE INDEX IF NOT EXISTS prospect_signals_company ON prospect_signals (company_key)", mode="none")
        self._query(f"""
            CREATE TABLE IF NOT EXISTS proposals (
                id             {self.ID_COLUMN},
                company_key    TEXT NOT NULL,
                company        TEXT NOT NULL,
                country        TEXT,
                industry       TEXT,
                title          TEXT NOT NULL,
                need           TEXT NOT NULL,
                project        TEXT NOT NULL,
                why_now        TEXT NOT NULL,
                scope          TEXT,
                contact_angle  TEXT,
                matched_offer  TEXT,
                confidence     INTEGER NOT NULL,
                signal_ids     TEXT,
                status         TEXT NOT NULL DEFAULT 'draft',
                llm_model      TEXT,
                created_at     TEXT NOT NULL,
                updated_at     TEXT NOT NULL
            )""", mode="none")
        self._query("CREATE INDEX IF NOT EXISTS proposals_company ON proposals (company_key)", mode="none")
        # The team's follow-up of a company: who owns it, where it stands, notes, and whether it is not a fit
        self._query("""
            CREATE TABLE IF NOT EXISTS prospect_companies (
                company_key  TEXT PRIMARY KEY,
                owner        TEXT,
                stage        TEXT,
                notes        TEXT,
                not_a_fit    INTEGER DEFAULT 0,
                updated_at   TEXT NOT NULL
            )""", mode="none")

    def is_signal_url_seen(self, source_url: str) -> bool:
        return self._query("SELECT 1 AS hit FROM prospect_signals WHERE source_url = ? LIMIT 1", (source_url,), "one") is not None

    def insert_signal(self, data: Dict[str, Any]) -> Optional[int]:
        cols = list(data.keys())
        sql = f"INSERT INTO prospect_signals ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})"
        try:
            return self._query(sql, tuple(data[c] for c in cols), "id")
        except Exception as e:
            if "unique" in str(e).lower() or "duplicate" in str(e).lower():
                return None
            raise

    def get_prospects(self, country: Optional[str], industry: Optional[str], since: Optional[str]) -> List[Dict[str, Any]]:
        conditions, params = [], []
        if country:
            conditions.append("country = ?"); params.append(country)
        if industry:
            conditions.append("industry = ?"); params.append(industry)
        if since:
            conditions.append("created_at >= ?"); params.append(since)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        return self._query(f"""
            SELECT g.*, c.owner, c.stage, c.notes, COALESCE(c.not_a_fit, 0) AS not_a_fit
            FROM (
                SELECT company_key, MAX(company) AS company, MAX(country) AS country, MAX(industry) AS industry,
                       MAX(is_target) AS is_target, COUNT(*) AS signal_count, MAX(confidence) AS top_confidence,
                       MAX(COALESCE(published_at, created_at)) AS last_signal_at,
                       (SELECT COUNT(*) FROM proposals p WHERE p.company_key = s.company_key AND p.status = 'draft') AS draft_count,
                       (SELECT p.title FROM proposals p WHERE p.company_key = s.company_key
                        ORDER BY p.id DESC LIMIT 1) AS latest_proposal
                FROM prospect_signals s {where}
                GROUP BY company_key
            ) g
            LEFT JOIN prospect_companies c ON c.company_key = g.company_key
            ORDER BY g.last_signal_at DESC""", tuple(params))

    def get_signals(self, company_key: Optional[str], since: Optional[str], limit: int) -> List[Dict[str, Any]]:
        conditions, params = [], []
        if company_key:
            conditions.append("company_key = ?"); params.append(company_key)
        if since:
            conditions.append("created_at >= ?"); params.append(since)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(limit)
        return self._query(
            f"SELECT * FROM prospect_signals {where} ORDER BY COALESCE(published_at, created_at) DESC, id DESC LIMIT ?",
            tuple(params))

    def insert_proposal(self, data: Dict[str, Any]) -> Optional[int]:
        cols = list(data.keys())
        sql = f"INSERT INTO proposals ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})"
        return self._query(sql, tuple(data[c] for c in cols), "id")

    def get_proposals(self, status: Optional[str], company_key: Optional[str], limit: int) -> List[Dict[str, Any]]:
        conditions, params = [], []
        if status:
            conditions.append("status = ?"); params.append(status)
        if company_key:
            conditions.append("company_key = ?"); params.append(company_key)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(limit)
        return self._query(f"SELECT * FROM proposals {where} ORDER BY id DESC LIMIT ?", tuple(params))

    def update_proposal(self, proposal_id: int, data: Dict[str, Any]) -> None:
        cols = list(data.keys())
        self._query(f"UPDATE proposals SET {', '.join(f'{c} = ?' for c in cols)} WHERE id = ?",
                    (*(data[c] for c in cols), proposal_id), "none")

    def get_signals_by_ids(self, ids: List[int]) -> List[Dict[str, Any]]:
        if not ids:
            return []
        return self._query(f"SELECT * FROM prospect_signals WHERE id IN ({', '.join('?' for _ in ids)})", tuple(ids))

    def get_company_followup(self, company_key: str) -> Optional[Dict[str, Any]]:
        return self._query("SELECT * FROM prospect_companies WHERE company_key = ?", (company_key,), "one")

    def set_company_followup(self, company_key: str, owner: str, stage: str, notes: str, not_a_fit: bool, now: str) -> None:
        self._query(
            "INSERT INTO prospect_companies (company_key, owner, stage, notes, not_a_fit, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (company_key) DO UPDATE SET owner = excluded.owner, stage = excluded.stage, "
            "notes = excluded.notes, not_a_fit = excluded.not_a_fit, updated_at = excluded.updated_at",
            (company_key, owner, stage, notes, 1 if not_a_fit else 0, now), "none",
        )

    def not_a_fit_keys(self) -> List[str]:
        return [r["company_key"] for r in self._query("SELECT company_key FROM prospect_companies WHERE not_a_fit = 1")]

    def get_proposal(self, proposal_id: int) -> Optional[Dict[str, Any]]:
        return self._query("SELECT * FROM proposals WHERE id = ?", (proposal_id,), "one")

    def set_proposal_status(self, proposal_id: int, status: str) -> None:
        self._query("UPDATE proposals SET status = ?, updated_at = ? WHERE id = ?",
                    (status, datetime.now().isoformat(), proposal_id), "none")

    def delete_company(self, company_key: str) -> None:
        self._query("DELETE FROM proposals WHERE company_key = ?", (company_key,), "none")
        self._query("DELETE FROM prospect_signals WHERE company_key = ?", (company_key,), "none")
        self._query("DELETE FROM prospect_companies WHERE company_key = ?", (company_key,), "none")

    def purge_prospect_data(self, before: str) -> int:
        removed = self._query("DELETE FROM prospect_signals WHERE created_at < ?", (before,), "count")
        removed += self._query("DELETE FROM proposals WHERE created_at < ?", (before,), "count")
        # Follow-up notes go too once the company has no signal left and nobody touched them since
        removed += self._query(
            "DELETE FROM prospect_companies WHERE updated_at < ? AND company_key NOT IN "
            "(SELECT DISTINCT company_key FROM prospect_signals)", (before,), "count")
        return removed
