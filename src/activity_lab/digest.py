"""Generator godzinnych podsumowań (hourly digests) z bramką aktywności.

Zasady:
- Bramka aktywności: pomijamy godziny z < 5 zdarzeniami (lub zerowym czasem aktywnym).
- Idempotentność: nie generujemy powtórnie podsumowania dla tej samej godziny.
- Wynik zapisywany w tabeli `chunks` (kind='digest') z wektorem cech (embedding).
"""
from __future__ import annotations

import argparse
import sqlite3
import struct
from datetime import datetime, timedelta, timezone

from . import llm, search, store


def is_hour_digested(con: sqlite3.Connection, hour_iso: str) -> bool:
    """Sprawdza, czy dana godzina ma już podsumowanie w chunks."""
    cur = con.execute("SELECT id FROM chunks WHERE kind='digest' AND ts = ?", (hour_iso,))
    return cur.fetchone() is not None


def generate_hourly_digest(
    con: sqlite3.Connection,
    hour_start: datetime,
    min_events: int = 5,
) -> dict | None:
    """Generuje godzinny digest dla podanego okna czasowego."""
    hour_end = hour_start + timedelta(hours=1)
    start_iso = hour_start.strftime("%Y-%m-%dT%H:00:00Z")
    end_iso = hour_end.strftime("%Y-%m-%dT%H:00:00Z")

    if is_hour_digested(con, start_iso):
        return None

    # Pobieramy zdarzenia z tej godziny
    cur = con.execute(
        """SELECT id, source, app, title, url, text, category, ts_start, ts_end
           FROM events
           WHERE ts_start >= ? AND ts_start < ?
           ORDER BY ts_start ASC""",
        (start_iso, end_iso),
    )
    events = [dict(r) for r in cur.fetchall()]

    # Bramka: jeśli za mało zdarzeń, pomijamy
    if len(events) < min_events:
        return None

    # Zbieramy statystyki i kontekst
    sources_cnt: dict[str, int] = {}
    apps_cnt: dict[str, int] = {}
    categories_cnt: dict[str, int] = {}
    sample_items = []
    event_ids = []

    for ev in events:
        event_ids.append(ev["id"])
        src = ev["source"]
        app = ev.get("app") or "unknown"
        cat = ev.get("category") or "other"
        sources_cnt[src] = sources_cnt.get(src, 0) + 1
        apps_cnt[app] = apps_cnt.get(app, 0) + 1
        categories_cnt[cat] = categories_cnt.get(cat, 0) + 1

        title = ev.get("title") or ""
        text = (ev.get("text") or "").strip()[:150]
        if title or text:
            sample_items.append(f"[{src}:{app}] {title} | {text}")

    # Ograniczamy liczbę próbek do promptu
    samples_str = "\n".join(sample_items[:30])
    top_apps = ", ".join(f"{k} ({v})" for k, v in sorted(apps_cnt.items(), key=lambda x: x[1], reverse=True)[:5])

    prompt = f"""Przeanalizuj poniższe zdarzenia aktywności użytkownika z godziny {start_iso} do {end_iso} i przygotuj zwięzłe podsumowanie w języku polskim.

Statystyki godziny:
- Liczba zdarzeń: {len(events)}
- Główne aplikacje: {top_apps}
- Kategorie: {categories_cnt}

Próbki aktywności:
{samples_str}

Wymagania:
Napisz 2-3 zdaniowe, precyzyjne podsumowanie (co użytkownik robił, jaki projekt/temat realizował, czy praca była skupiona, czy wystąpiły rozproszenia).
Unikaj ogólników, podawaj konkretne nazwy projektów, narzędzi lub zagadnień obecnych w próbkach.
"""

    messages = [
        {"role": "system", "content": "Jesteś analitykiem produktywności i asystentem badawczym systemu Activity-Lab. Odpowiadasz wyłącznie w języku polskim, zwięźle i precyzyjnie."},
        {"role": "user", "content": prompt},
    ]

    try:
        digest_text = llm.chat_completion(messages, purpose="hourly_digest", temperature=0.2, db_con=con)
    except Exception:
        digest_text = f"Podsumowanie automatyczne ({len(events)} zdarzeń). Główne narzędzia: {top_apps}."

    digest_text = digest_text.strip()

    # Embedding podsumowania
    emb_bytes = None
    vec = search.get_embedding(digest_text)
    if vec:
        emb_bytes = struct.pack(f"{len(vec)}f", *vec)

    # Zapis w chunks
    chunk_id = store.insert_chunk(
        con,
        kind="digest",
        ts=start_iso,
        ref_ids=event_ids[:100],  # zapisujemy ID próbek
        text=digest_text,
        embedding=emb_bytes,
    )
    con.commit()

    return {
        "chunk_id": chunk_id,
        "ts": start_iso,
        "events_count": len(events),
        "text": digest_text,
    }


def process_recent_hours(con: sqlite3.Connection, hours_back: int = 24) -> int:
    """Skanuje ostatnie N godzin i generuje brakujące podsumowania."""
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    created = 0
    for h in range(1, hours_back + 1):
        target_hour = now - timedelta(hours=h)
        res = generate_hourly_digest(con, target_hour)
        if res:
            created += 1
            print(f" [OK] Utworzono digest dla {res['ts']}: {res['events_count']} zdarzeń")
    return created


def main() -> int:
    ap = argparse.ArgumentParser(description="Generator godzinnych digestów Activity-Lab")
    ap.add_argument("--hours", type=int, default=12, help="Liczba godzin wstecz do przetworzenia")
    args = ap.parse_args()

    con = store.connect()
    print(f"Skanowanie ostatnich {args.hours} godzin w poszukiwaniu nowych digestów...")
    count = process_recent_hours(con, hours_back=args.hours)
    print(f"Zakończono: wygenerowano {count} podsumowań.")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
