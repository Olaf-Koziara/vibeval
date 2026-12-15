"""Klient LLM dla Activity-Lab z kontrolą budżetu tokenów i fallbackiem modeli.

Zasady (wzorzec Reserve-and-Commit):
- Każde wywołanie najpierw atomowo rezerwuje pesymistyczny szacunek tokenów
  w tabeli `llm_calls` (BEGIN IMMEDIATE) — fail-closed: brak rezerwacji =
  brak wywołania modelu. Równoległe procesy nie przegłosują limitu.
- Po odpowiedzi rezerwacja jest rozliczana na faktyczne zużycie; po błędzie
  transportu zwalniana (state='failed', reserved_tokens=0).
- Retry tylko dla błędów przejściowych (HTTP 408/425/429/5xx, sieciowe,
  Retry-After respektowany); błędy twarde (400/401/403/404) przerywają
  pętlę natychmiast — fallback nie ma sensu.
- Pusta treść przy rozliczonych tokenach (odpowiednik `emptyBilled` u
  dostawcy proxy) jest rejestrowana w kolumnie `error`.
- DAILY_TOKEN_LIMIT <= 0 wyłącza bramkę budżetu.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import store

# Automatyczne ładowanie .env jeśli brak w środowisku
if "OMNI_KEY" not in os.environ:
    for env_path in [
        Path("/home/ubuntu/activity-lab/.env"),
        Path(__file__).parent.parent.parent / ".env",
    ]:
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())
            break

OMNI_BASE = os.environ.get("OMNI_BASE", "http://127.0.0.1:20128/v1")
OMNI_KEY = os.environ.get("OMNI_KEY", "")
PRIMARY_MODEL = os.environ.get("CHAT_MODEL", "agy/gemini-3.5-flash-lite")
FALLBACK_MODEL = os.environ.get("CHAT_FALLBACK", "agy/gemini-3.1-flash-lite")
DAILY_TOKEN_LIMIT = int(os.environ.get("DAILY_TOKEN_LIMIT", "200000"))
REQUEST_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "90"))
MAX_RETRY_AFTER = float(os.environ.get("LLM_MAX_RETRY_AFTER", "20"))
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class BudgetExceededError(Exception):
    """Przekroczono dzienny limit tokenów."""


def get_daily_tokens_used(con: sqlite3.Connection, day_str: str | None = None) -> int:
    """Zużycie dnia: rozliczone + aktywne rezerwacje, bez wierszy 'failed'.

    Zgodne wstecznie ze starymi wierszami bez `reserved_tokens`.
    """
    if day_str is None:
        day_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cur = con.execute(
        """SELECT coalesce(sum(CASE WHEN reserved_tokens > 0
                                   THEN reserved_tokens
                                   ELSE prompt_tokens + completion_tokens END), 0) AS total
           FROM llm_calls WHERE ts LIKE ? AND state <> 'failed'""",
        (f"{day_str}%",),
    )
    return int(cur.fetchone()["total"])


def record_llm_call(
    con: sqlite3.Connection,
    purpose: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    estimated: bool = False,
) -> None:
    """Zapisuje rozliczone użycie tokenów (poza ścieżką rezerwacji)."""
    now_iso = datetime.now(timezone.utc).isoformat()
    con.execute(
        """INSERT INTO llm_calls (ts, purpose, model, prompt_tokens, completion_tokens, estimated,
                                  state, reserved_tokens)
           VALUES (?, ?, ?, ?, ?, ?, 'committed', ?)""",
        (now_iso, purpose, model, prompt_tokens, completion_tokens,
         1 if estimated else 0, prompt_tokens + completion_tokens),
    )
    con.commit()


def estimate_tokens(messages: list[dict[str, str]], max_tokens: int) -> int:
    """Pesymistyczny szacunek: ~3.5 znaki/token + pełny budżet odpowiedzi."""
    chars = sum(len(str(m.get("content", ""))) + len(str(m.get("role", ""))) for m in messages)
    return int(chars / 3.5) + max_tokens


def _reserve(con: sqlite3.Connection, purpose: str, model: str, tokens: int) -> int:
    """Atomowo rezerwuje `tokens` dzisiejszego budżetu; zwraca id wiersza."""
    day_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if con.in_transaction:
        con.commit()  # nasza transakcja musi zaczynać się od BEGIN IMMEDIATE
    con.execute("BEGIN IMMEDIATE")
    try:
        used = get_daily_tokens_used(con, day_str)
        if DAILY_TOKEN_LIMIT > 0 and used + tokens > DAILY_TOKEN_LIMIT:
            con.rollback()
            raise BudgetExceededError(
                f"Rezerwacja {tokens} tok. przekroczyłaby dzienny limit "
                f"({used}+{tokens}/{DAILY_TOKEN_LIMIT})"
            )
        now_iso = datetime.now(timezone.utc).isoformat()
        cur = con.execute(
            """INSERT INTO llm_calls (ts, purpose, model, prompt_tokens, completion_tokens,
                                      estimated, state, reserved_tokens)
               VALUES (?, ?, ?, 0, 0, 0, 'reserved', ?)""",
            (now_iso, purpose, model, tokens),
        )
        row_id = int(cur.lastrowid)  # rowid — działa też na starych bazach bez kolumny id
        con.commit()
        return row_id
    except Exception:
        if con.in_transaction:
            con.rollback()
        raise


def _settle(
    con: sqlite3.Connection,
    row_id: int,
    prompt_tokens: int,
    completion_tokens: int,
    estimated: bool,
    latency_ms: int,
    error: str | None = None,
) -> None:
    """Rozlicza rezerwację na faktyczne zużycie."""
    con.execute(
        """UPDATE llm_calls SET prompt_tokens = ?, completion_tokens = ?, estimated = ?,
                                reserved_tokens = ?, latency_ms = ?, error = ?,
                                state = 'committed'
           WHERE rowid = ?""",
        (prompt_tokens, completion_tokens, 1 if estimated else 0,
         prompt_tokens + completion_tokens, latency_ms, error, row_id),
    )
    con.commit()


def _release(con: sqlite3.Connection, row_id: int, error: str) -> None:
    """Zwalnia rezerwację po nieudanym wywołaniu."""
    con.execute(
        "UPDATE llm_calls SET state = 'failed', reserved_tokens = 0, error = ? WHERE rowid = ?",
        (error[:500], row_id),
    )
    con.commit()


def _retry_after(headers: object) -> float:
    try:
        return max(0.0, min(MAX_RETRY_AFTER, float(headers.get("Retry-After"))))
    except (TypeError, ValueError, AttributeError):
        return 0.0


def _call_model(model: str, messages: list[dict[str, str]], temperature: float,
                max_tokens: int) -> tuple[str, dict, str]:
    """Pojedyncze wywołanie HTTP; rzuca na błąd, zwraca (treść, usage, resolved)."""
    url = f"{OMNI_BASE}/chat/completions"
    payload = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Authorization": f"Bearer {OMNI_KEY}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"].get("content"), data.get("usage", {}), data.get("model", model)


def chat_completion(
    messages: list[dict[str, str]],
    purpose: str = "general",
    temperature: float = 0.2,
    max_tokens: int = 2000,
    db_con: sqlite3.Connection | None = None,
) -> str:
    """Wywołanie chat completion z rezerwacją budżetu i fallbackiem modeli."""
    if not OMNI_KEY:
        raise RuntimeError("Brak OMNI_KEY (sprawdź ~/.env)")

    close_con = False
    if db_con is None:
        db_con = store.init()
        close_con = True

    try:
        reserved = estimate_tokens(messages, max_tokens)
        last_error: Exception | None = None

        for model in [PRIMARY_MODEL, FALLBACK_MODEL]:
            row_id = _reserve(db_con, purpose, model, reserved)
            started = time.monotonic()
            try:
                content, usage, resolved = _call_model(model, messages, temperature, max_tokens)
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", "replace")[:200]
                except Exception:
                    pass
                _release(db_con, row_id, f"HTTP {e.code}: {body}")
                last_error = RuntimeError(f"{model}: HTTP {e.code}: {body}")
                if e.code in RETRYABLE_STATUS or (e.code == 403 and "reset after" in body):
                    delay = _retry_after(e.headers)
                    if delay:
                        time.sleep(delay)
                    continue  # błąd przejściowy — spróbuj kolejnego modelu
                raise last_error from e  # błąd twardy — bez fallbacku
            except Exception as e:  # sieciowe/timeout/JSON
                _release(db_con, row_id, f"{type(e).__name__}: {e}")
                last_error = e
                continue

            latency_ms = int((time.monotonic() - started) * 1000)
            pt = int(usage.get("prompt_tokens", 0))
            ct = int(usage.get("completion_tokens", 0))
            if not content:
                # Rozliczone tokeny, pusta treść (np. model reasoningowy przeciął
                # limit na reasoning) — odpowiednik metryki `emptyBilled`.
                _settle(db_con, row_id, pt, ct, pt == 0 and ct == 0, latency_ms,
                        error="empty_content")
                raise RuntimeError(
                    f"{model} (resolved: {resolved}) zwrócił pustą treść "
                    f"przy {ct} rozliczonych tokenach (billed-empty)"
                )
            _settle(db_con, row_id, pt, ct, pt == 0 and ct == 0, latency_ms)
            return content

        raise RuntimeError(f"Błąd wywołania LLM (wszystkie modele zawiodły): {last_error}")
    finally:
        if close_con:
            db_con.close()
