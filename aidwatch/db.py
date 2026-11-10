"""
Database abstraction layer for AI & Data Watch.

Backend selection (resolved once at init_db()):
  - DATABASE_URL env var is set  ->  PostgreSQL (e.g. Supabase)
  - Otherwise                    ->  SQLite (local file, default)
  - If PostgreSQL is unreachable ->  falls back to SQLite with a warning on a laptop;
                                     with APP_ENV=production it is an error (no silent switch of database)

All public functions keep their original signatures. The optional `db_path`
parameter is honoured by the SQLite backend and ignored by Postgres.
"""

import os
import logging
import sqlite3
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Dict, List, Optional

from aidwatch.security import is_production

logger = logging.getLogger("aidwatch.db")

REVIEW_STATUSES = ("pending", "approved", "rejected")


# ─────────────────────────────────────────────────────────────────────────────
# Abstract backend interface
# ─────────────────────────────────────────────────────────────────────────────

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
    ) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def get_latest_item_date(self) -> Optional[str]: ...

    @abstractmethod
    def get_item_by_id(self, item_id: int) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def get_top_items_by_date(self, target_date: str, limit: int) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def save_digest(self, date: str, markdown_content: str, item_count: int) -> None: ...

    @abstractmethod
    def get_digest(self, date: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def get_all_digests(self, limit: int) -> List[Dict[str, Any]]: ...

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

    # ── Review workflow ─────────────────────────────────────────────────────
    def set_item_review(self, item_id: int, status: str, reviewed_at: Optional[str]) -> None:
        self._query("UPDATE items SET review_status = ?, reviewed_at = ? WHERE id = ?",
                    (status, reviewed_at, item_id), "none")

    def set_item_tags(self, item_id: int, theme: str, industry: str) -> None:
        # The first manual edit keeps the AI's original tags in ai_theme / ai_industry
        self._query(
            "UPDATE items SET ai_theme = COALESCE(ai_theme, theme), ai_industry = COALESCE(ai_industry, industry), "
            "theme = ?, industry = ? WHERE id = ?",
            (theme, industry, item_id), "none",
        )

    def bulk_review_pending(self, status: str, reviewed_at: str, below: Optional[float], at_least: Optional[float]) -> List[str]:
        """Set every pending signal in the score range to `status`. Returns the ingestion dates touched."""
        where, params = "review_status = 'pending'", []
        if below is not None:
            where += " AND total_score < ?"
            params.append(below)
        if at_least is not None:
            where += " AND total_score >= ?"
            params.append(at_least)
        dates = [r["ingested_date"] for r in self._query(f"SELECT DISTINCT ingested_date FROM items WHERE {where}", tuple(params))]
        self._query(f"UPDATE items SET review_status = ?, reviewed_at = ? WHERE {where}",
                    (status, reviewed_at, *params), "none")
        return [str(d) for d in dates]

    def get_approved_items(self, date_from: str, date_to: str) -> List[Dict[str, Any]]:
        return self._query(
            "SELECT * FROM items WHERE review_status = 'approved' AND ingested_date >= ? AND ingested_date <= ? "
            "ORDER BY total_score DESC, id DESC",
            (date_from, date_to),
        )

    def delete_digest(self, date: str) -> None:
        self._query("DELETE FROM digests WHERE date = ?", (date,), "none")

    def get_review_counts(self) -> Dict[str, int]:
        rows = self._query("SELECT review_status, COUNT(*) AS n FROM items GROUP BY review_status")
        counts = {status: 0 for status in REVIEW_STATUSES}
        for row in rows:
            if row["review_status"] in counts:
                counts[row["review_status"]] = row["n"]
        return counts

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
            SELECT company_key, MAX(company) AS company, MAX(country) AS country, MAX(industry) AS industry,
                   MAX(is_target) AS is_target, COUNT(*) AS signal_count, MAX(confidence) AS top_confidence,
                   MAX(COALESCE(published_at, created_at)) AS last_signal_at,
                   (SELECT COUNT(*) FROM proposals p WHERE p.company_key = s.company_key AND p.status = 'draft') AS draft_count
            FROM prospect_signals s {where}
            GROUP BY company_key
            ORDER BY last_signal_at DESC""", tuple(params))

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

    def get_proposal(self, proposal_id: int) -> Optional[Dict[str, Any]]:
        return self._query("SELECT * FROM proposals WHERE id = ?", (proposal_id,), "one")

    def set_proposal_status(self, proposal_id: int, status: str) -> None:
        self._query("UPDATE proposals SET status = ?, updated_at = ? WHERE id = ?",
                    (status, datetime.now().isoformat(), proposal_id), "none")

    def delete_company(self, company_key: str) -> None:
        self._query("DELETE FROM proposals WHERE company_key = ?", (company_key,), "none")
        self._query("DELETE FROM prospect_signals WHERE company_key = ?", (company_key,), "none")

    def purge_prospect_data(self, before: str) -> int:
        removed = self._query("DELETE FROM prospect_signals WHERE created_at < ?", (before,), "count")
        removed += self._query("DELETE FROM proposals WHERE created_at < ?", (before,), "count")
        return removed


# ─────────────────────────────────────────────────────────────────────────────
# SQLite backend
# ─────────────────────────────────────────────────────────────────────────────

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
                    total_score, score_breakdown_json, raw_text, created_at
                ) VALUES (
                    :canonical_url, :title, :source_name, :published_at, :ingested_date,
                    :summary, :theme, :industry, :tier_score, :relevance_score, :recency_score,
                    :total_score, :score_breakdown_json, :raw_text, :created_at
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
    ) -> List[Dict[str, Any]]:
        conn = self._connect()
        c = conn.cursor()
        conditions: List[str] = []
        params: List[Any] = []

        if query and query.strip():
            clean_q = " ".join([f'"{w}"' for w in query.strip().split() if w])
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

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sql = f"""
            SELECT items.* FROM items
            {where}
            ORDER BY items.total_score DESC, items.id DESC
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])
        c.execute(sql, params)
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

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


# ─────────────────────────────────────────────────────────────────────────────
# PostgreSQL backend
# ─────────────────────────────────────────────────────────────────────────────

class PostgresBackend(_Backend):
    ID_COLUMN = "SERIAL PRIMARY KEY"

    def _query(self, sql: str, params: tuple = (), mode: str = "all") -> Any:
        sql = sql.replace("?", "%s")
        if mode == "id":
            sql += " RETURNING id"
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute(sql, params)
            if mode == "all":
                result = self._rows_to_dicts(c)
            elif mode == "one":
                row = c.fetchone()
                result = self._row_to_dict(c, row) if row else None
            elif mode == "id":
                result = c.fetchone()[0]
            elif mode == "count":
                result = c.rowcount
            else:
                result = None
            conn.commit()
            return result
        except Exception:
            conn.rollback()
            raise
        finally:
            self._put_conn(conn)

    def __init__(self, database_url: str) -> None:
        import psycopg2
        from psycopg2 import pool as pg_pool

        self._pool = pg_pool.ThreadedConnectionPool(1, 5, dsn=database_url)

    def _get_conn(self):
        conn = self._pool.getconn()
        conn.autocommit = False
        return conn

    def _put_conn(self, conn) -> None:
        self._pool.putconn(conn)

    @staticmethod
    def _rows_to_dicts(cursor) -> List[Dict[str, Any]]:
        if cursor.description is None:
            return []
        cols = [desc[0] for desc in cursor.description]
        return [dict(zip(cols, row)) for row in cursor.fetchall()]

    @staticmethod
    def _row_to_dict(cursor, row) -> Dict[str, Any]:
        cols = [desc[0] for desc in cursor.description]
        return dict(zip(cols, row))

    def init_db(self) -> None:
        conn = self._get_conn()
        try:
            c = conn.cursor()

            c.execute("""
                CREATE TABLE IF NOT EXISTS items (
                    id                   SERIAL PRIMARY KEY,
                    canonical_url        TEXT UNIQUE NOT NULL,
                    title                TEXT NOT NULL,
                    source_name          TEXT NOT NULL,
                    published_at         TEXT NOT NULL,
                    ingested_date        TEXT NOT NULL,
                    summary              TEXT NOT NULL,
                    theme                TEXT NOT NULL,
                    industry             TEXT NOT NULL,
                    tier_score           REAL NOT NULL,
                    relevance_score      REAL NOT NULL,
                    recency_score        REAL NOT NULL,
                    total_score          REAL NOT NULL,
                    score_breakdown_json TEXT NOT NULL,
                    raw_text             TEXT,
                    created_at           TEXT NOT NULL
                );
            """)

            c.execute("""
                CREATE INDEX IF NOT EXISTS items_fts_idx ON items
                USING GIN (
                    to_tsvector('english',
                        title || ' ' || COALESCE(summary, '') || ' ' ||
                        source_name || ' ' || theme || ' ' || industry
                    )
                );
            """)

            c.execute("""
                CREATE TABLE IF NOT EXISTS digests (
                    id               SERIAL PRIMARY KEY,
                    date             TEXT UNIQUE NOT NULL,
                    markdown_content TEXT NOT NULL,
                    item_count       INTEGER NOT NULL,
                    created_at       TEXT NOT NULL
                );
            """)

            c.execute("""
                CREATE TABLE IF NOT EXISTS ingestion_runs (
                    id             SERIAL PRIMARY KEY,
                    started_at     TEXT NOT NULL,
                    finished_at    TEXT,
                    status         TEXT NOT NULL,
                    items_ingested INTEGER DEFAULT 0,
                    errors_logged  TEXT
                );
            """)

            # Columns added after the first release
            c.execute("ALTER TABLE ingestion_runs ADD COLUMN IF NOT EXISTS triggered_by TEXT;")
            c.execute("ALTER TABLE ingestion_runs ADD COLUMN IF NOT EXISTS llm_usage TEXT;")

            # Review workflow: every signal starts as pending
            c.execute("ALTER TABLE items ADD COLUMN IF NOT EXISTS review_status TEXT NOT NULL DEFAULT 'pending';")
            c.execute("ALTER TABLE items ADD COLUMN IF NOT EXISTS reviewed_at TEXT;")
            # The AI's original tags, kept when a reviewer changes them
            c.execute("ALTER TABLE items ADD COLUMN IF NOT EXISTS ai_theme TEXT;")
            c.execute("ALTER TABLE items ADD COLUMN IF NOT EXISTS ai_industry TEXT;")

            conn.commit()
        finally:
            self._put_conn(conn)

    def is_url_ingested(self, canonical_url: str) -> bool:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT 1 FROM items WHERE canonical_url = %s LIMIT 1", (canonical_url,))
            return c.fetchone() is not None
        finally:
            self._put_conn(conn)

    def insert_item(self, item_data: Dict[str, Any]) -> Optional[int]:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute("""
                INSERT INTO items (
                    canonical_url, title, source_name, published_at, ingested_date,
                    summary, theme, industry, tier_score, relevance_score, recency_score,
                    total_score, score_breakdown_json, raw_text, created_at
                ) VALUES (
                    %(canonical_url)s, %(title)s, %(source_name)s, %(published_at)s, %(ingested_date)s,
                    %(summary)s, %(theme)s, %(industry)s, %(tier_score)s, %(relevance_score)s,
                    %(recency_score)s, %(total_score)s, %(score_breakdown_json)s, %(raw_text)s,
                    %(created_at)s
                )
                RETURNING id
            """, item_data)
            row = c.fetchone()
            conn.commit()
            return row[0] if row else None
        except Exception as e:
            conn.rollback()
            err = str(e).lower()
            if "unique" in err or "duplicate" in err:
                return None
            raise
        finally:
            self._put_conn(conn)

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
    ) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            conditions: List[str] = []
            params: List[Any] = []

            if query and query.strip():
                conditions.append("""
                    to_tsvector('english',
                        title || ' ' || COALESCE(summary, '') || ' ' ||
                        source_name || ' ' || theme || ' ' || industry
                    ) @@ plainto_tsquery('english', %s)
                """)
                params.append(query.strip())
            if theme and theme.strip() and theme != "all":
                conditions.append("theme = %s")
                params.append(theme)
            if industry and industry.strip() and industry != "all":
                conditions.append("industry = %s")
                params.append(industry)
            if date and date.strip():
                conditions.append("ingested_date = %s")
                params.append(date)
            if date_from and date_from.strip():
                conditions.append("ingested_date >= %s")
                params.append(date_from)
            if min_score is not None and min_score > 0:
                conditions.append("total_score >= %s")
                params.append(min_score)
            if review_status:
                conditions.append("review_status = %s")
                params.append(review_status)
            elif hide_rejected:
                conditions.append("review_status != 'rejected'")

            where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
            sql = f"""
                SELECT * FROM items
                {where}
                ORDER BY total_score DESC, id DESC
                LIMIT %s OFFSET %s
            """
            params.extend([limit, offset])
            c.execute(sql, params)
            return self._rows_to_dicts(c)
        finally:
            self._put_conn(conn)

    def get_latest_item_date(self) -> Optional[str]:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT MAX(ingested_date) FROM items")
            row = c.fetchone()
            return str(row[0]) if row and row[0] else None
        finally:
            self._put_conn(conn)

    def get_item_by_id(self, item_id: int) -> Optional[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT * FROM items WHERE id = %s", (item_id,))
            row = c.fetchone()
            return self._row_to_dict(c, row) if row else None
        finally:
            self._put_conn(conn)

    def get_top_items_by_date(self, target_date: str, limit: int = 10) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute(
                "SELECT * FROM items WHERE ingested_date = %s AND review_status != 'rejected' ORDER BY total_score DESC LIMIT %s",
                (target_date, limit),
            )
            return self._rows_to_dicts(c)
        finally:
            self._put_conn(conn)

    def save_digest(self, date: str, markdown_content: str, item_count: int) -> None:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            now = datetime.now().isoformat()
            c.execute("""
                INSERT INTO digests (date, markdown_content, item_count, created_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (date) DO UPDATE SET
                    markdown_content = EXCLUDED.markdown_content,
                    item_count       = EXCLUDED.item_count,
                    created_at       = EXCLUDED.created_at
            """, (date, markdown_content, item_count, now))
            conn.commit()
        finally:
            self._put_conn(conn)

    def get_digest(self, date: str) -> Optional[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT * FROM digests WHERE date = %s", (date,))
            row = c.fetchone()
            return self._row_to_dict(c, row) if row else None
        finally:
            self._put_conn(conn)

    def get_all_digests(self, limit: int = 30) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute(
                "SELECT date, item_count, created_at FROM digests ORDER BY date DESC LIMIT %s",
                (limit,),
            )
            return self._rows_to_dicts(c)
        finally:
            self._put_conn(conn)

    def start_ingestion_run(self, started_at: str, trigger: str) -> int:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute(
                "INSERT INTO ingestion_runs (started_at, status, triggered_by) VALUES (%s, %s, %s) RETURNING id",
                (started_at, "RUNNING", trigger),
            )
            run_id = c.fetchone()[0]
            conn.commit()
            return run_id
        finally:
            self._put_conn(conn)

    def finish_ingestion_run(
        self,
        run_id: int,
        finished_at: str,
        status: str,
        items_ingested: int,
        errors_logged: str,
        llm_usage: str,
    ) -> None:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute(
                """UPDATE ingestion_runs
                   SET finished_at = %s, status = %s, items_ingested = %s, errors_logged = %s, llm_usage = %s
                   WHERE id = %s""",
                (finished_at, status, items_ingested, errors_logged, llm_usage, run_id),
            )
            conn.commit()
        finally:
            self._put_conn(conn)

    def get_ingestion_runs(self, limit: int = 50) -> List[Dict[str, Any]]:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute("SELECT * FROM ingestion_runs ORDER BY id DESC LIMIT %s", (limit,))
            return self._rows_to_dicts(c)
        finally:
            self._put_conn(conn)

    def mark_interrupted_runs(self, finished_at: str) -> int:
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute(
                "UPDATE ingestion_runs SET status = 'INTERRUPTED', finished_at = %s WHERE status = 'RUNNING'",
                (finished_at,),
            )
            count = c.rowcount
            conn.commit()
            return count
        finally:
            self._put_conn(conn)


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


def get_backend(db_path: Optional[str] = None) -> _Backend:
    global _backend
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
        _backend.init_db()
        _backend.init_prospect_tables()
        _backend.init_newsletter_tables()
    except Exception as e:
        if isinstance(_backend, SQLiteBackend) or is_production():
            raise
        logger.warning(f"PostgreSQL init failed ({e}); falling back to SQLite.")
        _backend = _make_sqlite(db_path)
        _backend.init_db()
        _backend.init_prospect_tables()
        _backend.init_newsletter_tables()


def is_url_ingested(canonical_url: str, db_path: Optional[str] = None) -> bool:
    return get_backend(db_path).is_url_ingested(canonical_url)


def insert_item(item_data: Dict[str, Any], db_path: Optional[str] = None) -> Optional[int]:
    return get_backend(db_path).insert_item(item_data)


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
) -> List[Dict[str, Any]]:
    """review_status keeps one status; hide_rejected drops rejected signals (the public feed)."""
    return get_backend(db_path).get_items(
        query, theme, industry, date, min_score, limit, offset, date_from, review_status, hide_rejected
    )


def set_item_review(item_id: int, status: str) -> None:
    """Approve, reject or send a signal back to pending."""
    if status not in REVIEW_STATUSES:
        raise ValueError(f"Unknown review status: {status}")
    reviewed_at = None if status == "pending" else datetime.now().isoformat()
    get_backend().set_item_review(item_id, status, reviewed_at)


def set_item_tags(item_id: int, theme: str, industry: str) -> None:
    """Overwrite the AI-assigned theme and industry with a reviewer's choice."""
    get_backend().set_item_tags(item_id, theme, industry)


def get_review_counts() -> Dict[str, int]:
    """Number of signals per review status."""
    return get_backend().get_review_counts()


def bulk_review_pending(status: str, below: Optional[float] = None, at_least: Optional[float] = None) -> List[str]:
    """Approve or reject every pending signal in a score range. Returns the ingestion dates touched."""
    if status not in ("approved", "rejected"):
        raise ValueError(f"Unknown bulk review status: {status}")
    return get_backend().bulk_review_pending(status, datetime.now().isoformat(), below, at_least)


def get_approved_items(date_from: str, date_to: str) -> List[Dict[str, Any]]:
    """Approved signals ingested in a date range (inclusive), best score first."""
    return get_backend().get_approved_items(date_from, date_to)


def delete_digest(date: str) -> None:
    get_backend().delete_digest(date)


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


def save_digest(
    date: str, markdown_content: str, item_count: int, db_path: Optional[str] = None
) -> None:
    get_backend(db_path).save_digest(date, markdown_content, item_count)


def get_digest(date: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    return get_backend(db_path).get_digest(date)


def get_all_digests(limit: int = 30, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    return get_backend(db_path).get_all_digests(limit)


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
