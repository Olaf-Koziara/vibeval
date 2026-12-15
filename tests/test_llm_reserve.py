"""Testy Reserve-and-Commit w llm.py: atomowość limitu, release, settle, emptyBilled."""
from __future__ import annotations

import io
import sqlite3
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from activity_lab import llm  # noqa: E402

try:
    import pytest
except ImportError:  # pragma: no cover
    pytest = None

SCHEMA = """
CREATE TABLE llm_calls (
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
)
"""


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


class _Env:
    """Podmienia globalne ustawienia llm i przywraca je po wyjściu."""

    def __init__(self, model_fn, limit: int = 200000, key: str = "test-key"):
        self.model_fn = model_fn
        self.limit = limit
        self.key = key

    def __enter__(self):
        self._saved = (llm._call_model, llm.DAILY_TOKEN_LIMIT, llm.OMNI_KEY)
        llm._call_model = self.model_fn
        llm.DAILY_TOKEN_LIMIT = self.limit
        llm.OMNI_KEY = self.key
        return self

    def __exit__(self, *exc):
        llm._call_model, llm.DAILY_TOKEN_LIMIT, llm.OMNI_KEY = self._saved
        return False


def _http_error(code: int, body: str = "") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "http://x/v1/chat/completions", code, f"err {code}", {"Retry-After": "0"},
        io.BytesIO(body.encode()) if body else None,
    )


def _expect(exc_type, fn):
    try:
        fn()
    except exc_type:
        return
    raise AssertionError(f"oczekiwano {exc_type.__name__}")


MSG = [{"role": "user", "content": "test"}]


def test_settle_na_faktyczne_tokeny():
    calls = []

    def fake(model, messages, temperature, max_tokens):
        calls.append(model)
        return "hello", {"prompt_tokens": 10, "completion_tokens": 5}, "resolved-x"

    con = _db()
    with _Env(fake):
        out = llm.chat_completion(MSG, purpose="t", max_tokens=100, db_con=con)

    assert out == "hello"
    row = con.execute("SELECT * FROM llm_calls").fetchone()
    assert row["state"] == "committed"
    assert (row["prompt_tokens"], row["completion_tokens"]) == (10, 5)
    assert row["reserved_tokens"] == 15
    assert row["latency_ms"] is not None
    assert calls == [llm.PRIMARY_MODEL]
    assert llm.get_daily_tokens_used(con) == 15


def test_release_po_429_i_fallback():
    attempts = []

    def fake(model, messages, temperature, max_tokens):
        attempts.append(model)
        if len(attempts) == 1:
            raise _http_error(429)
        return "ok", {"prompt_tokens": 7, "completion_tokens": 3}, model

    con = _db()
    with _Env(fake):
        out = llm.chat_completion(MSG, purpose="t", max_tokens=50, db_con=con)

    assert out == "ok"
    assert attempts == [llm.PRIMARY_MODEL, llm.FALLBACK_MODEL]
    rows = con.execute("SELECT * FROM llm_calls ORDER BY id").fetchall()
    assert rows[0]["state"] == "failed"
    assert rows[0]["reserved_tokens"] == 0
    assert "429" in rows[0]["error"]
    assert rows[1]["state"] == "committed"
    # zwolniona rezerwacja nie obciąża budżetu
    assert llm.get_daily_tokens_used(con) == 10


def test_twardy_blad_bez_fallbacku():
    attempts = []

    def fake(model, *a, **kw):
        attempts.append(model)
        raise _http_error(400)

    con = _db()
    with _Env(fake):
        _expect(RuntimeError, lambda: llm.chat_completion(MSG, max_tokens=50, db_con=con))

    assert len(attempts) == 1
    row = con.execute("SELECT * FROM llm_calls").fetchone()
    assert row["state"] == "failed"


def test_limit_dostawcy_403_przechodzi_na_fallback():
    attempts = []
    quota = '{"error":{"message":"Access denied (reset after 14h 1m 33s)"}}'

    def fake(model, *a, **kw):
        attempts.append(model)
        if len(attempts) == 1:
            raise _http_error(403, quota)
        return "ok", {"prompt_tokens": 1, "completion_tokens": 1}, model

    con = _db()
    with _Env(fake):
        assert llm.chat_completion(MSG, max_tokens=50, db_con=con) == "ok"
    assert attempts == [llm.PRIMARY_MODEL, llm.FALLBACK_MODEL]


def test_zwykly_403_bez_fallbacku():
    attempts = []

    def fake(model, *a, **kw):
        attempts.append(model)
        raise _http_error(403, '{"error":{"message":"Forbidden"}}')

    con = _db()
    with _Env(fake):
        _expect(RuntimeError, lambda: llm.chat_completion(MSG, max_tokens=50, db_con=con))
    assert len(attempts) == 1

def test_rezerwacja_blokuje_przy_limicie():
    def fake(*a, **kw):  # nie powinien zostać wywołany
        raise AssertionError("model wywołany mimo braku budżetu")

    con = _db()
    with _Env(fake, limit=10):
        _expect(
            llm.BudgetExceededError,
            lambda: llm.chat_completion(MSG, max_tokens=100, db_con=con),
        )
    assert con.execute("SELECT count(*) c FROM llm_calls").fetchone()["c"] == 0


def test_rownolegle_rezerwacje_nie_przekraczaja_limitu():
    con = _db()
    saved = llm.DAILY_TOKEN_LIMIT
    llm.DAILY_TOKEN_LIMIT = 100
    try:
        llm._reserve(con, "t", "m", 60)
        _expect(llm.BudgetExceededError, lambda: llm._reserve(con, "t", "m", 60))
    finally:
        llm.DAILY_TOKEN_LIMIT = saved
    assert con.execute("SELECT count(*) c FROM llm_calls").fetchone()["c"] == 1


def test_pusta_tresc_rozliczona_jako_empty_content():
    def fake(model, *a, **kw):
        return None, {"prompt_tokens": 7, "completion_tokens": 50}, "nemotron-vl"

    con = _db()
    with _Env(fake):
        _expect(RuntimeError, lambda: llm.chat_completion(MSG, max_tokens=50, db_con=con))

    row = con.execute("SELECT * FROM llm_calls").fetchone()
    assert row["state"] == "committed"
    assert row["error"] == "empty_content"
    assert row["completion_tokens"] == 50  # tokeny zostały policzone przez dostawcę

OLD_SCHEMA = """CREATE TABLE llm_calls (
  ts TEXT NOT NULL, purpose TEXT NOT NULL, model TEXT NOT NULL,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  estimated INTEGER NOT NULL DEFAULT 0
)"""


def test_migracja_starej_bazy_bez_id_i_state():
    """Produkcyjna baza miała llm_calls bez id/state — ALTER nie doda klucza,
    więc rozliczenie musi działać po rowid."""
    from activity_lab import store

    states: list[dict] = []

    def fake_ok(model, *a, **kw):
        return "ok", {"prompt_tokens": 4, "completion_tokens": 2}, model

    def fake_429(model, *a, **kw):
        states.append({"phase": "429"})
        raise _http_error(429)

    for fake in (fake_ok, fake_429):
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.executescript(OLD_SCHEMA)
        added = store.migrate(con)
        assert set(added) >= {"state", "reserved_tokens", "error", "latency_ms"}
        with _Env(fake):
            try:
                llm.chat_completion(MSG, max_tokens=20, db_con=con)
            except RuntimeError:
                pass  # 429 na obu modelach
        row = con.execute("SELECT * FROM llm_calls ORDER BY rowid LIMIT 1").fetchone()
        assert row["state"] in ("committed", "failed")
        assert row["reserved_tokens"] in (6, 0)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"OK {name}")
