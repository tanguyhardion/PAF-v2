"""SQLite backend: the default, a local file (DATABASE_PATH), with FTS5 full-text search."""

import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from aidwatch.db.base import ITEM_SORTS, ITEM_STATS_COLUMNS, _Backend


class SQLiteBackend(_Backend):
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def init_db(self) -> None:
        conn = self._connect()
        c = conn.cursor()

        c.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                canonical_url       TEXT UNIQUE NOT NULL,
                title               TEXT NOT NULL,
                source_name         TEXT NOT NULL,
                published_at        TEXT NOT NULL,
                ingested_date       TEXT NOT NULL,
                summary             TEXT NOT NULL,
                theme               TEXT NOT NULL,
                industry            TEXT NOT NULL,
                tier_score          REAL NOT NULL,
                relevance_score     REAL NOT NULL,
                recency_score       REAL NOT NULL,
                total_score         REAL NOT NULL,
                score_breakdown_json TEXT NOT NULL,
                raw_text            TEXT,
                created_at          TEXT NOT NULL
            );
        """)

        c.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
                title, summary, source_name, theme, industry,
                content='items', content_rowid='id'
            );
        """)

        c.execute("""
            CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
                INSERT INTO items_fts(rowid, title, summary, source_name, theme, industry)
                VALUES (new.id, new.title, new.summary, new.source_name, new.theme, new.industry);
            END;
        """)

        c.execute("""
            CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
                INSERT INTO items_fts(items_fts, rowid, title, summary, source_name, theme, industry)
                VALUES ('delete', old.id, old.title, old.summary, old.source_name, old.theme, old.industry);
            END;
        """)

        c.execute("""
            CREATE TRIGGER IF NOT EXISTS items_au AFTER UPDATE ON items BEGIN
                INSERT INTO items_fts(items_fts, rowid, title, summary, source_name, theme, industry)
                VALUES ('delete', old.id, old.title, old.summary, old.source_name, old.theme, old.industry);
                INSERT INTO items_fts(rowid, title, summary, source_name, theme, industry)
                VALUES (new.id, new.title, new.summary, new.source_name, new.theme, new.industry);
            END;
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS digests (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                date             TEXT UNIQUE NOT NULL,
                markdown_content TEXT NOT NULL,
                item_count       INTEGER NOT NULL,
                created_at       TEXT NOT NULL
            );
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS ingestion_runs (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at      TEXT NOT NULL,
                finished_at     TEXT,
                status          TEXT NOT NULL,
                items_ingested  INTEGER DEFAULT 0,
                errors_logged   TEXT
            );
        """)

        # Columns added after the first release
        existing = {row["name"] for row in c.execute("PRAGMA table_info(ingestion_runs)")}
        for column in ("triggered_by", "llm_usage"):
            if column not in existing:
                c.execute(f"ALTER TABLE ingestion_runs ADD COLUMN {column} TEXT")

        # Review workflow: every signal starts as pending
        existing = {row["name"] for row in c.execute("PRAGMA table_info(items)")}
        if "review_status" not in existing:
            c.execute("ALTER TABLE items ADD COLUMN review_status TEXT NOT NULL DEFAULT 'pending'")
        if "reviewed_at" not in existing:
            c.execute("ALTER TABLE items ADD COLUMN reviewed_at TEXT")
        # The AI's original tags, kept when a reviewer changes them
        for column in ("ai_theme", "ai_industry"):
            if column not in existing:
                c.execute(f"ALTER TABLE items ADD COLUMN {column} TEXT")

        conn.commit()
        conn.close()

    def is_url_ingested(self, canonical_url: str) -> bool:
        conn = self._connect()
        c = conn.cursor()
        c.execute("SELECT 1 FROM items WHERE canonical_url = ? LIMIT 1", (canonical_url,))
        row = c.fetchone()
        conn.close()
        return row is not None

    def insert_item(self, item_data: Dict[str, Any]) -> Optional[int]:
        conn = self._connect()
        c = conn.cursor()
        try:
            c.execute("""
                INSERT INTO items (
                    canonical_url, title, source_name, published_at, ingested_date,
                    summary, theme, industry, tier_score, relevance_score, recency_score,
                    total_score, score_breakdown_json, raw_text, created_at,
                    date_source, found_at, found_via,
                    relevance_rationale, client_implication, eminence_angle, content_type, entities
                ) VALUES (
                    :canonical_url, :title, :source_name, :published_at, :ingested_date,
                    :summary, :theme, :industry, :tier_score, :relevance_score, :recency_score,
                    :total_score, :score_breakdown_json, :raw_text, :created_at,
                    :date_source, :found_at, :found_via,
                    :relevance_rationale, :client_implication, :eminence_angle, :content_type, :entities
                )
            """, item_data)
            item_id = c.lastrowid
            conn.commit()
            return item_id
        except sqlite3.IntegrityError:
            conn.rollback()
            return None
        finally:
            conn.close()

    def _item_where(self, query, theme, industry, date, min_score, date_from, review_status, hide_rejected):
        """The WHERE clause and its parameters for a feed filter, shared by get_items and get_item_stats."""
        conditions: List[str] = []
        params: List[Any] = []

        if query and query.strip():
            clean_q = " ".join([f'"{w}"' for w in query.replace('"', " ").strip().split() if w])
            if clean_q:
                conditions.append("items.id IN (SELECT rowid FROM items_fts WHERE items_fts MATCH ?)")
                params.append(clean_q)
        if theme and theme.strip() and theme != "all":
            conditions.append("items.theme = ?")
            params.append(theme)
        if industry and industry.strip() and industry != "all":
            conditions.append("items.industry = ?")
            params.append(industry)
        if date and date.strip():
            conditions.append("items.ingested_date = ?")
            params.append(date)
        if date_from and date_from.strip():
            conditions.append("items.ingested_date >= ?")
            params.append(date_from)
        if min_score is not None and min_score > 0:
            conditions.append("items.total_score >= ?")
            params.append(min_score)
        if review_status:
            conditions.append("items.review_status = ?")
            params.append(review_status)
        elif hide_rejected:
            conditions.append("items.review_status != 'rejected'")

        return (f"WHERE {' AND '.join(conditions)}" if conditions else ""), params

    def get_items(
        self,
        query: Optional[str] = None,
        theme: Optional[str] = None,
        industry: Optional[str] = None,
        date: Optional[str] = None,
        min_score: Optional[float] = None,
        limit: int = 50,
        offset: int = 0,
        date_from: Optional[str] = None,
        review_status: Optional[str] = None,
        hide_rejected: bool = False,
        sort: str = "score",
    ) -> List[Dict[str, Any]]:
        where, params = self._item_where(query, theme, industry, date, min_score, date_from, review_status, hide_rejected)
        sql = f"""
            SELECT items.* FROM items
            {where}
            ORDER BY {ITEM_SORTS.get(sort, ITEM_SORTS["score"])}
            LIMIT ? OFFSET ?
        """
        return self._query(sql, (*params, limit, offset))

    def get_item_stats(self, query, theme, industry, date, min_score, date_from, review_status, hide_rejected) -> Dict[str, Any]:
        where, params = self._item_where(query, theme, industry, date, min_score, date_from, review_status, hide_rejected)
        return self._query(f"SELECT {ITEM_STATS_COLUMNS} FROM items {where}", tuple(params), "one")

    def get_latest_item_date(self) -> Optional[str]:
        conn = self._connect()
        c = conn.cursor()
        c.execute("SELECT MAX(ingested_date) FROM items")
        row = c.fetchone()
        conn.close()
        return row[0] if row and row[0] else None

    def get_item_by_id(self, item_id: int) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        c = conn.cursor()
        c.execute("SELECT * FROM items WHERE id = ?", (item_id,))
        row = c.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_top_items_by_date(self, target_date: str, limit: int = 10) -> List[Dict[str, Any]]:
        conn = self._connect()
        c = conn.cursor()
        c.execute(
            "SELECT * FROM items WHERE ingested_date = ? AND review_status != 'rejected' ORDER BY total_score DESC LIMIT ?",
            (target_date, limit),
        )
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def save_digest(self, date: str, markdown_content: str, item_count: int) -> None:
        conn = self._connect()
        c = conn.cursor()
        now = datetime.now().isoformat()
        c.execute("""
            INSERT INTO digests (date, markdown_content, item_count, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                markdown_content = excluded.markdown_content,
                item_count       = excluded.item_count,
                created_at       = excluded.created_at
        """, (date, markdown_content, item_count, now))
        conn.commit()
        conn.close()

    def get_digest(self, date: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        c = conn.cursor()
        c.execute("SELECT * FROM digests WHERE date = ?", (date,))
        row = c.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_all_digests(self, limit: int = 30) -> List[Dict[str, Any]]:
        conn = self._connect()
        c = conn.cursor()
        c.execute(
            "SELECT date, item_count, created_at FROM digests ORDER BY date DESC LIMIT ?",
            (limit,),
        )
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def start_ingestion_run(self, started_at: str, trigger: str) -> int:
        conn = self._connect()
        c = conn.cursor()
        c.execute(
            "INSERT INTO ingestion_runs (started_at, status, triggered_by) VALUES (?, ?, ?)",
            (started_at, "RUNNING", trigger),
        )
        run_id = c.lastrowid
        conn.commit()
        conn.close()
        return run_id

    def finish_ingestion_run(
        self,
        run_id: int,
        finished_at: str,
        status: str,
        items_ingested: int,
        errors_logged: str,
        llm_usage: str,
    ) -> None:
        conn = self._connect()
        c = conn.cursor()
        c.execute(
            """UPDATE ingestion_runs
               SET finished_at = ?, status = ?, items_ingested = ?, errors_logged = ?, llm_usage = ?
               WHERE id = ?""",
            (finished_at, status, items_ingested, errors_logged, llm_usage, run_id),
        )
        conn.commit()
        conn.close()

    def get_ingestion_runs(self, limit: int = 50) -> List[Dict[str, Any]]:
        conn = self._connect()
        c = conn.cursor()
        c.execute("SELECT * FROM ingestion_runs ORDER BY id DESC LIMIT ?", (limit,))
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def mark_interrupted_runs(self, finished_at: str) -> int:
        conn = self._connect()
        c = conn.cursor()
        c.execute(
            "UPDATE ingestion_runs SET status = 'INTERRUPTED', finished_at = ? WHERE status = 'RUNNING'",
            (finished_at,),
        )
        count = c.rowcount
        conn.commit()
        conn.close()
        return count


    def _add_column(self, table: str, column: str) -> None:
        if column not in {row["name"] for row in self._query(f"PRAGMA table_info({table})")}:
            self._query(f"ALTER TABLE {table} ADD COLUMN {column} TEXT", mode="none")

    def _query(self, sql: str, params: tuple = (), mode: str = "all") -> Any:
        conn = self._connect()
        try:
            c = conn.execute(sql, params)
            if mode == "all":
                return [dict(r) for r in c.fetchall()]
            if mode == "one":
                row = c.fetchone()
                return dict(row) if row else None
            conn.commit()
            if mode == "id":
                return c.lastrowid
            if mode == "count":
                return c.rowcount
            return None
        finally:
            conn.close()
