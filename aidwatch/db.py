import sqlite3
import os
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime

DEFAULT_DB_PATH = os.getenv("DATABASE_PATH", "dget.db")

def get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    path = db_path or DEFAULT_DB_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    # Enable foreign keys and journal mode WAL for concurrency
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn

def init_db(db_path: Optional[str] = None):
    conn = get_db_connection(db_path)
    cursor = conn.cursor()

    # Core items table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        canonical_url TEXT UNIQUE NOT NULL,
        title TEXT NOT NULL,
        source_name TEXT NOT NULL,
        published_at TEXT NOT NULL,
        ingested_date TEXT NOT NULL,
        summary TEXT NOT NULL,
        theme TEXT NOT NULL,
        industry TEXT NOT NULL,
        tier_score REAL NOT NULL,
        relevance_score REAL NOT NULL,
        recency_score REAL NOT NULL,
        total_score REAL NOT NULL,
        score_breakdown_json TEXT NOT NULL,
        raw_text TEXT,
        created_at TEXT NOT NULL
    );
    """)

    # FTS5 virtual table for full-text search over title, summary, source_name, theme, industry
    cursor.execute("""
    CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
        title,
        summary,
        source_name,
        theme,
        industry,
        content='items',
        content_rowid='id'
    );
    """)

    # Triggers to keep FTS index synced with items table
    cursor.execute("""
    CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
        INSERT INTO items_fts(rowid, title, summary, source_name, theme, industry)
        VALUES (new.id, new.title, new.summary, new.source_name, new.theme, new.industry);
    END;
    """)

    cursor.execute("""
    CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
        INSERT INTO items_fts(items_fts, rowid, title, summary, source_name, theme, industry)
        VALUES ('delete', old.id, old.title, old.summary, old.source_name, old.theme, old.industry);
    END;
    """)

    cursor.execute("""
    CREATE TRIGGER IF NOT EXISTS items_au AFTER UPDATE ON items BEGIN
        INSERT INTO items_fts(items_fts, rowid, title, summary, source_name, theme, industry)
        VALUES ('delete', old.id, old.title, old.summary, old.source_name, old.theme, old.industry);
        INSERT INTO items_fts(rowid, title, summary, source_name, theme, industry)
        VALUES (new.id, new.title, new.summary, new.source_name, new.theme, new.industry);
    END;
    """)

    # Digests table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS digests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT UNIQUE NOT NULL,
        markdown_content TEXT NOT NULL,
        item_count INTEGER NOT NULL,
        created_at TEXT NOT NULL
    );
    """)

    # Ingestion run history table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ingestion_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL,
        items_ingested INTEGER DEFAULT 0,
        errors_logged TEXT
    );
    """)

    conn.commit()
    conn.close()

def is_url_ingested(canonical_url: str, db_path: Optional[str] = None) -> bool:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM items WHERE canonical_url = ? LIMIT 1", (canonical_url,))
    row = cursor.fetchone()
    conn.close()
    return row is not None

def insert_item(item_data: Dict[str, Any], db_path: Optional[str] = None) -> Optional[int]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    try:
        cursor.execute("""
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
        item_id = cursor.lastrowid
        conn.commit()
        return item_id
    except sqlite3.IntegrityError:
        # Duplicate canonical URL
        conn.rollback()
        return None
    finally:
        conn.close()

def get_items(
    query: Optional[str] = None,
    theme: Optional[str] = None,
    industry: Optional[str] = None,
    date: Optional[str] = None,
    min_score: Optional[float] = None,
    limit: int = 50,
    offset: int = 0,
    db_path: Optional[str] = None
) -> List[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()

    conditions = []
    params: List[Any] = []

    if query and query.strip():
        # FTS query match
        # Clean query for FTS5 (surround tokens with quotes or escape)
        clean_q = " ".join([f'"{word}"' for word in query.strip().split() if word])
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

    if min_score is not None and min_score > 0:
        conditions.append("items.total_score >= ?")
        params.append(min_score)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    sql = f"""
    SELECT items.* FROM items
    {where_clause}
    ORDER BY items.total_score DESC, items.id DESC
    LIMIT ? OFFSET ?
    """
    params.extend([limit, offset])

    cursor.execute(sql, params)
    rows = cursor.fetchall()
    items = [dict(row) for row in rows]
    conn.close()
    return items

def get_item_by_id(item_id: int, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM items WHERE id = ?", (item_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def get_top_items_by_date(target_date: str, limit: int = 10, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("""
    SELECT * FROM items
    WHERE ingested_date = ?
    ORDER BY total_score DESC
    LIMIT ?
    """, (target_date, limit))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def save_digest(date: str, markdown_content: str, item_count: int, db_path: Optional[str] = None):
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    now_str = datetime.now().isoformat()
    cursor.execute("""
    INSERT INTO digests (date, markdown_content, item_count, created_at)
    VALUES (?, ?, ?, ?)
    ON CONFLICT(date) DO UPDATE SET
        markdown_content = excluded.markdown_content,
        item_count = excluded.item_count,
        created_at = excluded.created_at
    """, (date, markdown_content, item_count, now_str))
    conn.commit()
    conn.close()

def get_digest(date: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM digests WHERE date = ?", (date,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def get_all_digests(limit: int = 30, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT date, item_count, created_at FROM digests ORDER BY date DESC LIMIT ?", (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

