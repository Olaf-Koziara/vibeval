"""Testy modułu usage: agregacja z ledgera omp oraz odporność renderowania."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from activity_lab import usage  # noqa: E402

try:
    import pytest
except ImportError:  # pragma: no cover
    pytest = None

SCHEMA = """
CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    session_file TEXT, folder TEXT, model TEXT, provider TEXT, api TEXT,
    timestamp INTEGER, duration REAL, ttft REAL, stop_reason TEXT,
    error_message TEXT, input_tokens INTEGER, output_tokens INTEGER,
    cache_read_tokens INTEGER, cache_write_tokens INTEGER,
    cost_total REAL, cost_unpriced REAL, agent_type TEXT, purpose TEXT
)
"""


def _now_ms(days_ago: float = 0) -> int:
    return int((datetime.now(timezone.utc) - timedelta(days=days_ago)).timestamp() * 1000)


def _make_db(tmp: Path, rows: list[dict]) -> Path:
    db = tmp / "stats.db"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    for r in rows:
        con.execute(
            """INSERT INTO messages (session_file, folder, model, provider, timestamp,
               duration, ttft, stop_reason, error_message, input_tokens, output_tokens,
               cache_read_tokens, cache_write_tokens, cost_total, cost_unpriced, agent_type)
               VALUES (:session_file, :folder, :model, :provider, :timestamp, :duration,
                       :ttft, :stop_reason, :error_message, :input_tokens, :output_tokens,
                       :cache_read_tokens, :cache_write_tokens, :cost_total, :cost_unpriced,
                       :agent_type)""",
            {
                "session_file": "/s/a.jsonl", "folder": "/proj", "model": "m1",
                "provider": "p1", "timestamp": _now_ms(1), "duration": 1000.0,
                "ttft": 200.0, "stop_reason": "stop", "error_message": None,
                "input_tokens": 100, "output_tokens": 50,
                "cache_read_tokens": 0, "cache_write_tokens": 0,
                "cost_total": 0.01, "cost_unpriced": 0.0, "agent_type": "main",
                **r,
            },
        )
    con.commit()
    con.close()
    return db


def test_agregacja_tokenow_kosztu_i_cache():
    with tempfile.TemporaryDirectory() as d:
        db = _make_db(Path(d), [
            {"input_tokens": 1000, "output_tokens": 0, "cache_read_tokens": 3000,
             "cost_total": 0.30},
            {"input_tokens": 500, "output_tokens": 500, "cache_read_tokens": 0,
             "cost_total": 0.20, "model": "m2"},
        ])
        rep = usage.summarize(days=7, db=db)

    t = rep["totals"]
    assert t["requests"] == 2
    assert t["new_tokens"] == 2000
    assert t["cache_read"] == 3000
    assert abs(t["cache_share"] - 0.6) < 1e-9
    assert abs(t["cost"] - 0.50) < 1e-9
    # 0.50 USD / 2000 tokenów nowych = 250 USD/M
    assert abs(t["usd_per_m"] - 250.0) < 1e-9


def test_puste_okno_bez_dzielenia_przez_zero():
    with tempfile.TemporaryDirectory() as d:
        db = _make_db(Path(d), [])
        rep = usage.summarize(days=7, db=db)
        text = usage.render(rep)

    assert rep["totals"]["cache_share"] == 0.0
    assert rep["totals"]["usd_per_m"] is None
    assert "n/d" in text
    assert "brak" in text


def test_stare_wiersze_poza_oknem_i_wywoalnie_bez_ceny():
    with tempfile.TemporaryDirectory() as d:
        db = _make_db(Path(d), [
            {"cost_unpriced": 0.0},
            {"cost_unpriced": 0.15, "cost_total": 0.0, "model": "unpriced-model"},
            {"timestamp": _now_ms(30)},  # poza oknem 7 dni
        ])
        rep7 = usage.summarize(days=7, db=db)
        rep60 = usage.summarize(days=60, db=db)

    assert rep7["totals"]["requests"] == 2
    assert rep7["totals"]["unpriced"] == 1
    assert rep60["totals"]["requests"] == 3
    text = usage.render(rep7)
    assert "bez ceny" in text and "zaniżony" in text


def test_latencja_mieszane_braki_nie_wywala_renderu():
    # ttft NULL, duration ustawione — realne wiersze ze stats.db
    with tempfile.TemporaryDirectory() as d:
        db = _make_db(Path(d), [
            {"ttft": None, "duration": 4000.0},
            {"ttft": 100.0, "duration": 2000.0},
        ])
        rep = usage.summarize(days=7, db=db)
        text = usage.render(rep)

    lat = rep["latency"]
    assert lat["ttft_p50_ms"] == 100.0
    assert lat["duration_p95_ms"] == 4000.0
    assert "TTFT" in text


def test_json_jest_serializowalny_i_ma_klucze():
    with tempfile.TemporaryDirectory() as d:
        db = _make_db(Path(d), [{}])
        out = usage.report(days=7, db=db, as_json=True)
        data = json.loads(out)

    for key in ("window_days", "totals", "daily", "models", "agents",
                "stop_reasons", "latency", "top_sessions"):
        assert key in data
    assert data["stop_reasons"] == {"stop": 1}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"OK {name}")
