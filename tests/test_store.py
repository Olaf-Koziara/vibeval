"""Testy modułu store: upsert zdarzeń (tri-state OMP), migracja, init."""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from activity_lab import store


def _mem_db() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(store.SCHEMA)
    return con


def _event(**overrides) -> dict:
    ev = {
        "id": "ev1",
        "source": "app",
        "ts_start": "2026-11-20T10:00:00Z",
        "app": "ThinkTerm",
        "title": "Terminal",
        "text": "hello",
        "meta": {},
    }
    ev.update(overrides)
    return ev


def test_upsert_non_omp_insert_then_ignore():
    con = _mem_db()
    assert store.upsert_event(con, _event()) == "inserted"
    assert store.upsert_event(con, _event()) == "ignored"

    row = con.execute("SELECT id, app, text FROM events WHERE id='ev1'").fetchone()
    assert row["app"] == "ThinkTerm"
    assert row["text"] == "hello"


def test_upsert_omp_tri_state():
    con = _mem_db()
    ev = _event(source="omp", text="wersja 1")
    assert store.upsert_event(con, ev) == "inserted"

    # Identyczna treść -> ignored
    assert store.upsert_event(con, _event(source="omp", text="wersja 1")) == "ignored"

    # Zmieniona treść -> updated
    assert store.upsert_event(con, _event(source="omp", text="wersja 2")) == "updated"

    row = con.execute("SELECT text FROM events WHERE id='ev1'").fetchone()
    assert row["text"] == "wersja 2"


def test_upsert_omp_meta_change_triggers_update():
    con = _mem_db()
    assert store.upsert_event(con, _event(source="omp", meta={"a": 1})) == "inserted"
    assert store.upsert_event(con, _event(source="omp", meta={"a": 2})) == "updated"


def test_upsert_ignore_does_not_change_row():
    con = _mem_db()
    store.upsert_event(con, _event(source="omp", text="x"))
    # Druga taka sama operacja nie powinna zmienić liczby wierszy
    store.upsert_event(con, _event(source="omp", text="x"))
    count = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert count == 1


def test_content_hash_funkcja_deterministyczna():
    h1 = store._content_hash(_event())
    h2 = store._content_hash(_event())
    assert h1 == h2
    assert store._content_hash(_event(text="inny")) != h1


def test_init_tworzy_schemat_i_migruje():
    with tempfile.TemporaryDirectory() as d:
        db = str(Path(d) / "act.db")
        con = store.init(db)
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"events", "chunks", "llm_calls", "feedback"} <= tables
        # migracja jest idempotentna
        assert store.migrate(con) == []
        con.close()


def test_init_jest_idempotentny():
    with tempfile.TemporaryDirectory() as d:
        db = str(Path(d) / "act.db")
        con1 = store.init(db)
        con1.close()
        con2 = store.init(db)  # drugi start nie powinien wybuchnąć
        con2.close()
