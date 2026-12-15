"""Testy wykrywania nieświeżych danych w pętli badawczej."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from activity_lab import research, store


def _db(ts_list: list[str]) -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(store.SCHEMA)
    for i, ts in enumerate(ts_list):
        store.upsert_event(con, {"id": f"ev_{i}", "source": "app", "ts_start": ts,
                                 "app": "ThinkTerm", "title": "x", "category": "terminal"})
    con.commit()
    return con


NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def test_empty_db_is_stale():
    f = research.data_freshness(_db([]), now=NOW)
    assert f["stale"] and f["last_event"] is None


def test_recent_data_is_fresh():
    f = research.data_freshness(_db(["2026-12-08T09:00:00Z"]), now=NOW)
    assert not f["stale"] and f["hours_since"] == 3.0


def test_old_data_is_stale():
    f = research.data_freshness(_db(["2026-12-04T18:00:00Z"]), now=NOW)
    assert f["stale"] and f["last_event"] == "2026-12-04 18:00 UTC"


def test_stale_run_skips_llm_and_web(monkeypatch):
    called = []
    monkeypatch.setattr(research, "search_web_innovations", lambda *a, **k: called.append("web") or [])
    monkeypatch.setattr(research.llm, "chat_completion", lambda *a, **k: called.append("llm") or "x")
    result = research.evaluate_research(_db(["2020-01-01T08:00:00Z"]))
    assert called == []
    assert "BRAK NOWYCH DANYCH" in result["analysis"]
    assert result["freshness"]["stale"]
