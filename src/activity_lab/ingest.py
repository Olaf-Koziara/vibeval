"""Ingest zdarzeń z inbox do SQLite.

Idempotentny (INSERT OR IGNORE). Przypisuje kategorie deterministycznie
z categories.yaml. Po udanym przetworzeniu kompresuje plik do archive/YYYY-MM-DD/.
Nieparsowalne linie trafiają do archive/rejected/.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from activity_lab import store

DEFAULT_INBOX = Path(os.environ.get(
    "ACTIVITY_INBOX", "/home/ubuntu/activity-lab-data/inbox"))
DEFAULT_ARCHIVE = Path(os.environ.get(
    "ACTIVITY_ARCHIVE", "/home/ubuntu/activity-lab-data/archive"))
DEFAULT_CATEGORIES = Path(__file__).parent / "categories.yaml"

VALID_SOURCES = {
    "screen", "app", "web", "search", "shell", "omp", "thinkterm"
}


# --- prosty parser categories.yaml (dwupoziomowy słownik) -----------

def load_categories(path: Path) -> dict[str, dict[str, str]]:
    cats: dict[str, dict[str, str]] = {
        "apps": {}, "titles": {}, "hosts": {}, "defaults": {}
    }
    if not path.exists():
        return cats
    current_sec: str | None = None
    with open(path) as f:
        for line in f:
            line = line.rstrip("\n")
            if not line or line.lstrip().startswith("#"):
                continue
            if not line.startswith(" ") and line.endswith(":"):
                current_sec = line[:-1].strip()
                continue
            if current_sec and line.startswith("  ") and ":" in line:
                k, v = line.split(":", 1)
                cats.setdefault(current_sec, {})[k.strip()] = v.strip()
    return cats


def classify_event(ev: dict, cats: dict[str, dict[str, str]]) -> str | None:
    source = ev.get("source")
    # 1. Źródła o z góry znanej domenie
    if source == "omp":
        return "agentic_coding"
    if source == "search":
        return "research_web"
    if source == "shell":
        text = (ev.get("text") or "").lower()
        if any(w in text for w in ("omp", "claude", "cursor", "thinkterm", "git", "python", "npm", "bun")):
            return "agentic_coding"
        return "terminal"

    # 2. Bundle id aplikacji
    app = ev.get("app") or ""
    apps_map = cats.get("apps", {})
    if app in apps_map:
        return apps_map[app]
    for pattern, cat in apps_map.items():
        if pattern.lower() in app.lower():
            return cat

    # 3. Hostname dla web/screen
    url = ev.get("url")
    if url:
        try:
            host = urlsplit(url).netloc.split("@")[-1].split(":")[0].lower()
            host = host.removeprefix("www.")
            hosts_map = cats.get("hosts", {})
            for pattern, cat in hosts_map.items():
                if host == pattern or host.endswith("." + pattern):
                    return cat
        except ValueError:
            pass

    # 4. Słowa kluczowe w tytule
    title = (ev.get("title") or "").lower()
    for kw, cat in cats.get("titles", {}).items():
        if kw.lower() in title:
            return cat

    # 5. Domyślne wartości per źródło
    defaults = cats.get("defaults", {})
    if source in ("web", "search"):
        return defaults.get("browser", "research_web")
    return defaults.get("other", "other")


# --- ingest pojedynczego pliku --------------------------------------

def ingest_file(
    path: Path, con: sqlite3.Connection, cats: dict, archive_dir: Path
) -> tuple[int, int, int, int]:
    """Przetwarza plik .jsonl.

    Zwraca: (liczba_odczytanych, liczba_wstawionych, liczba_zaktualizowanych, liczba_odrzuconych).
    """
    total = 0
    inserted = 0
    updated = 0
    rejected = 0
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rej_dir = archive_dir / "rejected"
    rej_dir.mkdir(parents=True, exist_ok=True)
    rej_path = rej_dir / f"{path.stem}.rejected.jsonl"
    rej_file = None

    batch: list[dict] = []
    try:
        with open(path, errors="replace") as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                total += 1
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    rejected += 1
                    rej_file = rej_file or open(rej_path, "a")
                    rej_file.write(f"ERR_JSON {lineno}: {line}\n")
                    continue

                # Minimalny kontrakt
                if not isinstance(ev, dict) or not ev.get("id") \
                        or ev.get("source") not in VALID_SOURCES \
                        or not ev.get("ts_start"):
                    rejected += 1
                    rej_file = rej_file or open(rej_path, "a")
                    rej_file.write(f"ERR_SCHEMA {lineno}: {line}\n")
                    continue

                if not ev.get("category"):
                    ev["category"] = classify_event(ev, cats)
                batch.append(ev)

                if len(batch) >= 1000:
                    with con:
                        for item in batch:
                            result = store.upsert_event(con, item)
                            if result == "inserted":
                                inserted += 1
                            elif result == "updated":
                                updated += 1
                    batch.clear()

            if batch:
                with con:
                    for item in batch:
                        result = store.upsert_event(con, item)
                        if result == "inserted":
                            inserted += 1
                        elif result == "updated":
                            updated += 1
                batch.clear()
    finally:
        if rej_file:
            rej_file.close()

    # Archiwizacja pliku z kompresją gzip
    target_dir = archive_dir / today_str
    target_dir.mkdir(parents=True, exist_ok=True)
    gz_target = target_dir / f"{path.name}.gz"
    with open(path, "rb") as f_in, gzip.open(gz_target, "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)
    path.unlink()

    return total, inserted, updated, rejected


# --- runner ---------------------------------------------------------

def run(inbox: Path = DEFAULT_INBOX, archive: Path = DEFAULT_ARCHIVE,
        db_path: str | None = None) -> dict:
    con = store.init(db_path)
    cats = load_categories(DEFAULT_CATEGORIES)
    summary = {
        "files": 0, "total": 0, "inserted": 0, "updated": 0, "rejected": 0,
        "elapsed_sec": 0.0
    }
    t0 = time.time()
    files = sorted(inbox.rglob("*.jsonl"))
    for f in files:
        if f.name.startswith("."):
            continue
        tot, ins, upd, rej = ingest_file(f, con, cats, archive)
        summary["files"] += 1
        summary["total"] += tot
        summary["inserted"] += ins
        summary["updated"] += upd
        summary["rejected"] += rej
    summary["elapsed_sec"] = round(time.time() - t0, 3)
    con.close()
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inbox", type=Path, default=DEFAULT_INBOX)
    ap.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    ap.add_argument("--db", type=str, default=None)
    args = ap.parse_args()
    summary = run(args.inbox, args.archive, args.db)
    print(f"Ingest ukończony w {summary['elapsed_sec']}s: "
          f"{summary['files']} plików, {summary['total']} odczytanych, "
          f"{summary['inserted']} wstawionych, {summary['updated']} zaktualizowanych, "
          f"{summary['rejected']} odrzuconych")
    return 0


if __name__ == "__main__":
    sys.exit(main())
