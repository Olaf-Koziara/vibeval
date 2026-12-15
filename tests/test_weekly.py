"""Test weryfikacji bramki 7 dni dla raportu tygodniowego (Etap 8)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from activity_lab import report, store


def create_test_db_with_days(days_count: int, minutes_per_day: int = 70) -> sqlite3.Connection:
    """Tworzy bazę w pamięci z określoną liczbą dni aktywności."""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(store.SCHEMA)

    base_date = datetime(2026, 11, 10, 8, 0, 0)
    ev_idx = 1
    for day in range(days_count):
        cur_date = base_date + timedelta(days=day)
        date_str = cur_date.strftime("%Y-%m-%d")
        # Generujemy unikalne minuty aktywności
        for m in range(minutes_per_day):
            hour = 8 + (m // 60)
            minute = m % 60
            ts = f"{date_str}T{hour:02d}:{minute:02d}:00Z"
            ev = {
                "id": f"ev_{ev_idx}",
                "source": "app",
                "ts_start": ts,
                "app": "ThinkTerm" if m % 2 == 0 else "Google Chrome",
                "title": "Work session",
                "category": "terminal" if m % 2 == 0 else "research_web",
            }
            store.upsert_event(con, ev)
            ev_idx += 1

    con.commit()
    return con


def test_weekly_gate_under_7_days():
    """Gdy baza zawiera mniej niż 7 dni kwalifikujących się (np. 3 dni), bramka musi zablokować syntezę."""
    con = create_test_db_with_days(days_count=3, minutes_per_day=90)
    passed, count, qual_days = report.check_weekly_gate(con, min_active_min=60, required_days=7)

    assert passed is False, f"Oczekiwano nieprzejścia bramki dla 3 dni, ale passed={passed}"
    assert count == 3, f"Oczekiwano 3 dni kwalifikujących się, otrzymano {count}"

    metrics = report.compute_weekly_metrics(con, "2026-11-12", days_back=7)
    assert metrics["gate_passed"] is False
    assert metrics["qualifying_days_count"] == 3
    md = report.render_weekly_markdown(metrics)
    assert "Status bramki badawczej: ZABLOKOWANA" in md
    assert "3 / 7 kwalifikujących się dni" in md
    assert "co najmniej 7 dni z czasem aktywności" in md
    assert "Wnioski strategiczne, ekstrapolacje trendów i interpretacje LLM są zablokowane" in md
    con.close()
    print("[Test test_weekly_gate_under_7_days OK] Bramka poprawnie zablokowała syntezę dla < 7 dni.")


def test_weekly_gate_meets_7_days():
    """Gdy zebrano co najmniej 7 kwalifikujących się dni, bramka zostaje otwarta."""
    con = create_test_db_with_days(days_count=7, minutes_per_day=75)
    passed, count, qual_days = report.check_weekly_gate(con, min_active_min=60, required_days=7)

    assert passed is True, f"Oczekiwano otwarcia bramki dla 7 dni, ale passed={passed}"
    assert count == 7

    metrics = report.compute_weekly_metrics(con, "2026-11-16", days_back=7)
    assert metrics["gate_passed"] is True
    assert metrics["qualifying_days_count"] == 7

    md = report.render_weekly_markdown(metrics)
    assert "Status bramki badawczej: OTWARTA" in md
    assert "Łączna liczba zdarzeń:" in md
    assert "Top Aplikacje Tygodnia" in md
    con.close()
    print("[Test test_weekly_gate_meets_7_days OK] Bramka poprawnie przepuściła raport dla 7 dni.")


def test_weekly_cli_execution():
    """Sprawdza uruchomienie compute i render z bazy z małą ilością danych."""
    con = create_test_db_with_days(days_count=2, minutes_per_day=30)
    # 2 dni, ale po 30 min (< 60 min) -> 0 dni kwalifikujących się
    passed, count, _ = report.check_weekly_gate(con, min_active_min=60, required_days=7)
    assert passed is False
    assert count == 0

    metrics = report.compute_weekly_metrics(con, "2026-11-11", days_back=7)
    md = report.render_weekly_markdown(metrics)
    assert "0 / 7 kwalifikujących się dni" in md
    con.close()
    print("[Test test_weekly_cli_execution OK] Bramka uwzględnia próg 60 minut/dzień.")


if __name__ == "__main__":
    test_weekly_gate_under_7_days()
    test_weekly_gate_meets_7_days()
    test_weekly_cli_execution()
    print("\n Wszystkie testy bramki tygodniowej zakończone sukcesem!")
