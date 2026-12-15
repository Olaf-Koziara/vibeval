"""Obsługa pętli zwrotnej od użytkownika (Feedback Pipeline).

Zapisuje uwagi użytkownika do tabeli `feedback` w SQLite oraz pozwala
na aktualizację reguł kategoryzacji (categories.yaml) lub flagowanie błędnych analiz.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from . import store

CATEGORIES_FILE = Path(__file__).parent / "categories.yaml"


def record_feedback(
    con: sqlite3.Connection,
    correction: str,
    feedback_type: str = "general",
    target_date: str | None = None,
    applied: bool = False,
) -> int:
    """Zapisuje wpis feedbacku do bazy."""
    ts = datetime.now(timezone.utc).isoformat()
    cur = con.execute(
        """INSERT INTO feedback (ts, target_date, feedback_type, correction, applied)
           VALUES (?, ?, ?, ?, ?)""",
        (ts, target_date, feedback_type, correction, 1 if applied else 0),
    )
    con.commit()
    return int(cur.lastrowid)


def add_category_override(app_name: str, category: str, con: sqlite3.Connection) -> None:
    """Dodaje lub aktualizuje regułę przypisania aplikacji do kategorii w categories.yaml."""
    import yaml

    app_name = app_name.strip()
    category = category.strip()

    if CATEGORIES_FILE.exists():
        data = yaml.safe_load(CATEGORIES_FILE.read_text(encoding="utf-8")) or {}
    else:
        data = {}

    if "rules" not in data:
        data["rules"] = []

    # Sprawdzamy czy już istnieje
    found = False
    for r in data["rules"]:
        if r.get("app") == app_name or r.get("bundle_id") == app_name:
            r["category"] = category
            found = True
            break

    if not found:
        data["rules"].append({"app": app_name, "category": category})

    CATEGORIES_FILE.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    note = f"Zaktualizowano kategorię aplikacji '{app_name}' -> '{category}'"
    record_feedback(con, note, feedback_type="category", applied=True)
    print(f" [OK] {note}")


def list_feedback(con: sqlite3.Connection, limit: int = 15) -> None:
    """Wyświetla ostatnie wpisy feedbacku."""
    cur = con.execute(
        """SELECT id, ts, target_date, feedback_type, correction, applied
           FROM feedback ORDER BY id DESC LIMIT ?""",
        (limit,),
    )
    rows = cur.fetchall()
    print(f"\n=== HISTORIA FEEDBACKU ({len(rows)} wpisów) ===")
    if not rows:
        print("Brak wpisów feedbacku.")
        return
    for r in rows:
        st = "✓ ZASTOSOWANO" if r["applied"] else "• ZAREJESTROWANO"
        dt = r["target_date"] or "ogólne"
        print(f"#{r['id']} [{r['ts'][:19]}] [{st}] [{r['feedback_type']}] (Data: {dt}):")
        print(f"   {r['correction']}")
    print()


def main() -> int:
    ap = argparse.ArgumentParser(description="Activity-Lab Feedback Pipeline")
    ap.add_argument("--date", help="Data raportu / aktywności (RRRR-MM-DD)")
    ap.add_argument("--type", default="general", choices=["general", "category", "report", "research"], help="Typ feedbacku")
    ap.add_argument("--correction", "-m", help="Treść uwagi / korekty")
    ap.add_argument("--app", help="Nazwa aplikacji do przeklasyfikowania")
    ap.add_argument("--category", help="Docelowa kategoria (np. deep_work, dev, comms)")
    ap.add_argument("--list", action="store_true", help="Pokaż ostatnie wpisy feedbacku")
    args = ap.parse_args()

    con = store.init()

    if args.list:
        list_feedback(con)
        return 0

    if args.app and args.category:
        add_category_override(args.app, args.category, con)
        return 0

    if args.correction:
        fid = record_feedback(
            con,
            correction=args.correction,
            feedback_type=args.type,
            target_date=args.date,
            applied=False,
        )
        print(f" [OK] Zarejestrowano feedback #{fid}: '{args.correction}'")
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
