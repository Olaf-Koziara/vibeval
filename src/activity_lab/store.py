"""Magazyn zdarzeń aktywności: SQLite + FTS5 + embeddingi.

Schemat tworzony idempotentnie przy starcie. Jedyne miejsce, które
otwiera activity.db do zapisu.
"""
from __future__ import annotations

import json
import os
import sqlite3

DB_PATH = os.environ.get(
    "ACTIVITY_DB", "/home/ubuntu/activity-lab-data/activity.db"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL CHECK(source IN ('screen','app','web','search','shell','omp','thinkterm')),
  ts_start TEXT NOT NULL,
  ts_end TEXT,
  app TEXT,
  title TEXT,
  url TEXT,
  text TEXT,
  meta TEXT NOT NULL DEFAULT '{}',
  category TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts_start);
CREATE INDEX IF NOT EXISTS idx_events_source_ts ON events(source, ts_start);
CREATE INDEX IF NOT EXISTS idx_events_category ON events(category);

CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
  title, url, text,
  content='events', content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS events_ai AFTER INSERT ON events BEGIN
  INSERT INTO events_fts(rowid, title, url, text)
  VALUES (new.rowid, new.title, new.url, new.text);
END;
CREATE TRIGGER IF NOT EXISTS events_ad AFTER DELETE ON events BEGIN
  INSERT INTO events_fts(events_fts, rowid, title, url, text)
  VALUES ('delete', old.rowid, old.title, old.url, old.text);
END;
CREATE TRIGGER IF NOT EXISTS events_au AFTER UPDATE ON events BEGIN
  INSERT INTO events_fts(events_fts, rowid, title, url, text)
  VALUES ('delete', old.rowid, old.title, old.url, old.text);
  INSERT INTO events_fts(rowid, title, url, text)
  VALUES (new.rowid, new.title, new.url, new.text);
END;

CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('digest','session','research','feedback')),
  ts TEXT NOT NULL,
  ref_ids TEXT NOT NULL DEFAULT '[]',
  text TEXT NOT NULL,
  embedding BLOB
);
CREATE INDEX IF NOT EXISTS idx_chunks_kind_ts ON chunks(kind, ts);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text,
  content='chunks', content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text) VALUES (new.rowid, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
END;

CREATE TABLE IF NOT EXISTS llm_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  purpose TEXT NOT NULL,
  model TEXT NOT NULL,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  estimated INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL DEFAULT 'committed',
  reserved_tokens INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  latency_ms INTEGER
);
CREATE INDEX IF NOT EXISTS idx_llm_ts ON llm_calls(ts);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  target_date TEXT,
  feedback_type TEXT NOT NULL,
  correction TEXT NOT NULL,
  applied INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_feedback_ts ON feedback(ts);
"""


# Kolumny dodane po pierwszym wdrożeniu — CREATE TABLE IF NOT EXISTS nie
# zmienia istniejącej tabeli, więc dokładamy je jawnie (idempotentnie).
LLM_CALL_COLUMNS = {
    "state": "TEXT NOT NULL DEFAULT 'committed'",
    "reserved_tokens": "INTEGER NOT NULL DEFAULT 0",
    "error": "TEXT",
    "latency_ms": "INTEGER",
}


def migrate(con: sqlite3.Connection) -> list[str]:
    """Dokłada brakujące kolumny do istniejących baz. Zwraca nazwy dodanych."""
    have = {row[1] for row in con.execute("PRAGMA table_info(llm_calls)")}
    added: list[str] = []
    for col, decl in LLM_CALL_COLUMNS.items():
        if col not in have:
            try:
                con.execute(f"ALTER TABLE llm_calls ADD COLUMN {col} {decl}")
            except sqlite3.OperationalError:
                continue
            added.append(col)
    con.execute("CREATE INDEX IF NOT EXISTS idx_llm_state ON llm_calls(state)")
    con.commit()
    return added


def connect(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


def init(db_path: str | None = None) -> sqlite3.Connection:
    con = connect(db_path)
    con.executescript(SCHEMA)
    migrate(con)
    con.commit()
    return con


def _content_hash(ev: dict) -> str:
    """Compute hash of event content fields for change detection."""
    import hashlib
    content = f"{ev.get('ts_start')}|{ev.get('ts_end')}|{ev.get('app')}|{ev.get('title')}|{ev.get('url')}|{ev.get('text')}|{json.dumps(ev.get('meta', {}), sort_keys=True, ensure_ascii=False)}|{ev.get('category')}"
    return hashlib.sha256(content.encode()).hexdigest()


def upsert_event(con: sqlite3.Connection, ev: dict) -> str:
    """Tri-state upsert for OMP: returns 'inserted' | 'updated' | 'ignored'.

    For source='omp': compares content hash to decide if update needed.
    For other sources: INSERT OR IGNORE behavior (inserted/ignored).
    """
    # For non-OMP sources, use simple INSERT OR IGNORE
    if ev.get("source") != "omp":
        cur = con.execute(
            """INSERT OR IGNORE INTO events
               (id, source, ts_start, ts_end, app, title, url, text, meta, category)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                ev["id"], ev["source"], ev["ts_start"], ev.get("ts_end"),
                ev.get("app"), ev.get("title"), ev.get("url"), ev.get("text"),
                json.dumps(ev.get("meta", {}), ensure_ascii=False),
                ev.get("category"),
            ),
        )
        return "inserted" if cur.rowcount > 0 else "ignored"

    # For OMP: tri-state logic with content hash comparison
    new_hash = _content_hash(ev)

    # Check if row exists
    existing = con.execute(
        "SELECT text, meta FROM events WHERE id = ?", (ev["id"],)
    ).fetchone()

    if existing is None:
        # New row - insert
        con.execute(
            """INSERT INTO events
               (id, source, ts_start, ts_end, app, title, url, text, meta, category)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                ev["id"], ev["source"], ev["ts_start"], ev.get("ts_end"),
                ev.get("app"), ev.get("title"), ev.get("url"), ev.get("text"),
                json.dumps(ev.get("meta", {}), ensure_ascii=False),
                ev.get("category"),
            ),
        )
        return "inserted"

    # Row exists - compare content hash
    # Reconstruct hash from stored data
    stored_text = existing["text"] or ""
    stored_meta = json.loads(existing["meta"]) if existing["meta"] else {}
    # We need to check if content changed - compare the full content
    # For simplicity, compare the new text against stored text and meta
    stored_ev = {
        "ts_start": ev["ts_start"],
        "ts_end": ev.get("ts_end"),
        "app": ev.get("app"),
        "title": ev.get("title"),
        "url": ev.get("url"),
        "text": stored_text,
        "meta": stored_meta,
        "category": ev.get("category"),
    }
    old_hash = _content_hash(stored_ev)

    if old_hash == new_hash:
        return "ignored"

    # Content changed - update
    con.execute(
        """UPDATE events SET
           ts_start = ?, ts_end = ?, app = ?, title = ?, url = ?, text = ?,
           meta = ?, category = ?
           WHERE id = ?""",
        (
            ev["ts_start"], ev.get("ts_end"), ev.get("app"), ev.get("title"),
            ev.get("url"), ev.get("text"),
            json.dumps(ev.get("meta", {}), ensure_ascii=False),
            ev.get("category"), ev["id"],
        ),
    )
    return "updated"


def insert_chunk(
    con: sqlite3.Connection, kind: str, ts: str, ref_ids: list, text: str,
    embedding: bytes | None = None,
) -> int:
    cur = con.execute(
        """INSERT INTO chunks (kind, ts, ref_ids, text, embedding)
           VALUES (?,?,?,?,?)""",
        (kind, ts, json.dumps(ref_ids), text, embedding),
    )
    return cur.lastrowid
