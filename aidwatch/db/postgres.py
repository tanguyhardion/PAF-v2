"""PostgreSQL backend (e.g. Supabase), used when DATABASE_URL is set."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from aidwatch.db.base import ITEM_SORTS, ITEM_STATS_COLUMNS, _Backend


class PostgresBackend(_Backend):
    ID_COLUMN = "SERIAL PRIMARY KEY"

    def _add_column(self, table: str, column: str) -> None:
        self._query(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} TEXT", mode="none")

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
                    total_score, score_breakdown_json, raw_text, created_at,
                    date_source, found_at, found_via,
                    relevance_rationale, client_implication, eminence_angle, content_type, entities
                ) VALUES (
                    %(canonical_url)s, %(title)s, %(source_name)s, %(published_at)s, %(ingested_date)s,
                    %(summary)s, %(theme)s, %(industry)s, %(tier_score)s, %(relevance_score)s,
                    %(recency_score)s, %(total_score)s, %(score_breakdown_json)s, %(raw_text)s,
                    %(created_at)s, %(date_source)s, %(found_at)s, %(found_via)s,
                    %(relevance_rationale)s, %(client_implication)s, %(eminence_angle)s, %(content_type)s,
                    %(entities)s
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

    def _item_where(self, query, theme, industry, date, min_score, date_from, review_status, hide_rejected):
        """The WHERE clause (with %s placeholders) and its parameters for a feed filter."""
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
        conn = self._get_conn()
        try:
            c = conn.cursor()
            sql = f"""
                SELECT * FROM items
                {where}
                ORDER BY {ITEM_SORTS.get(sort, ITEM_SORTS["score"])}
                LIMIT %s OFFSET %s
            """
            c.execute(sql, [*params, limit, offset])
            return self._rows_to_dicts(c)
        finally:
            self._put_conn(conn)

    def get_item_stats(self, query, theme, industry, date, min_score, date_from, review_status, hide_rejected) -> Dict[str, Any]:
        where, params = self._item_where(query, theme, industry, date, min_score, date_from, review_status, hide_rejected)
        conn = self._get_conn()
        try:
            c = conn.cursor()
            c.execute(f"SELECT {ITEM_STATS_COLUMNS} FROM items {where}", params)
            row = c.fetchone()
            return self._row_to_dict(c, row) if row else {}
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
