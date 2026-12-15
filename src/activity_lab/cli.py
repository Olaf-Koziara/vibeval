"""Główny CLI dla Activity-Lab (`al`).

Dostępne podkomendy:
  al status          - Wyświetla status bazy, statystyki i rozmiary
  al ingest          - Uruchamia ingest nowych plików z inbox do bazy
  al search <query>  - Wyszukiwanie hybrydowe (FTS5 + wektorowe + rerank)
  al report [okres]  - Generuje raport dzienny lub tygodniowy
  al usage [--days]  - Raport tokenów, kosztów i latencji z ~/.omp/stats.db
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import brief, evals, feedback, ingest, llm, report, research, search, store, usage


def cmd_status(args: argparse.Namespace) -> int:
    """Wyświetla podsumowanie stanu systemu Activity-Lab."""
    db_path = Path(store.DB_PATH)
    inbox_dir = ingest.DEFAULT_INBOX
    archive_dir = ingest.DEFAULT_ARCHIVE

    print("\n=== STATUS ACTIVITY-LAB ===")
    print(f"Ścieżka bazy:    {db_path}")
    if db_path.exists():
        size_mb = db_path.stat().st_size / (1024 * 1024)
        print(f"Rozmiar bazy:    {size_mb:.2f} MB")
        con = store.connect()
        cur = con.execute("SELECT count(*) as total, min(ts_start) as earliest, max(ts_start) as latest FROM events")
        row = cur.fetchone()
        print(f"Liczba zdarzeń:  {row['total']}")
        print(f"Zakres dat:      {row['earliest']} -> {row['latest']}")

        print("\nRozkład wg źródeł:")
        cur = con.execute("SELECT source, count(*) as cnt FROM events GROUP BY source ORDER BY cnt DESC")
        for r in cur.fetchall():
            print(f"  - {r['source']:<12}: {r['cnt']:>6}")

        print("\nRozkład wg kategorii:")
        cur = con.execute("SELECT coalesce(category, 'brak') as cat, count(*) as cnt FROM events GROUP BY category ORDER BY cnt DESC")
        for r in cur.fetchall():
            print(f"  - {r['cat']:<14}: {r['cnt']:>6}")

        cur = con.execute("SELECT count(*) as cnt FROM chunks")
        chunks_cnt = cur.fetchone()["cnt"]
        print(f"\nPodsumowania (chunks): {chunks_cnt}")
    else:
        print("Baza danych jeszcze nie istnieje.")

    inbox_files = list(inbox_dir.glob("*/*.jsonl")) if inbox_dir.exists() else []
    archive_files = list(archive_dir.glob("*/*.jsonl.gz")) if archive_dir.exists() else []
    print(f"\nInbox:           {len(inbox_files)} oczekujących plików")
    print(f"Archive:         {len(archive_files)} zarchiwizowanych plików")
    print()
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    sys.argv = ["ingest"]
    return ingest.main()

def cmd_search(args: argparse.Namespace) -> int:
    con = store.connect()
    results = search.hybrid_search(
        con,
        args.query,
        limit=args.limit,
        rerank=not args.no_rerank,
        source=args.source,
        since=args.since,
        until=args.until,
    )
    if not results:
        print(f"Brak wyników dla zapytania: '{args.query}'")
        return 0

    print(f"\nWyniki dla: '{args.query}' ({len(results)} pozycji)\n" + "-" * 70)
    for i, r in enumerate(results, 1):
        ts = r.get("ts_start", "")[:19].replace("T", " ")
        src = r.get("source", "")
        app = r.get("app") or ""
        title = (r.get("title") or r.get("url") or "")[:80]
        score = ""
        if "rerank_score" in r:
            score = f" [rerank: {r['rerank_score']:.4f}]"
        elif "rrf_score" in r:
            score = f" [rrf: {r['rrf_score']:.4f}]"

        print(f"{i:2d}. [{ts}] [{src}:{app}] {title}{score}")
    print()
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    # Przekazujemy argumenty do report.py
    sys.argv = ["report"]
    if args.weekly:
        sys.argv.append("--weekly")
    if args.days:
        sys.argv.extend(["--days", str(args.days)])
    if args.save:
        sys.argv.append("--save")
    day = datetime.now(timezone.utc).date()
    if args.date == "yesterday":
        day -= timedelta(days=1)
    elif args.date != "today":
        day = datetime.strptime(args.date, "%Y-%m-%d").date()
    sys.argv.extend(["--date", day.isoformat()])
    return report.main()

def cmd_brief(args: argparse.Namespace) -> int:
    sys.argv = ["brief"]
    if getattr(args, "save", False):
        sys.argv.append("--save")
    return brief.main()


def cmd_eval(args: argparse.Namespace) -> int:
    argv = [flag for flag, on in (("--latest", args.latest), ("--check-links", args.check_links),
                                  ("--retain", args.retain), ("--no-save", args.no_save)) if on]
    return evals.main(argv)


def cmd_research(args: argparse.Namespace) -> int:
    sys.argv = ["research"]
    return research.main()

def cmd_feedback(args: argparse.Namespace) -> int:
    sys.argv = ["feedback"]
    if args.list:
        sys.argv.append("--list")
    if args.date:
        sys.argv.extend(["--date", args.date])
    if args.correction:
        sys.argv.extend(["--correction", args.correction])
    if args.app:
        sys.argv.extend(["--app", args.app])
    if args.category:
        sys.argv.extend(["--category", args.category])
    if args.type:
        sys.argv.extend(["--type", args.type])
    return feedback.main()

def cmd_discover(args: argparse.Namespace) -> int:
    """Uruchamia natychmiastowy research najnowszych narzędzi i rozwiązań w sieci."""
    topic = args.topic or "developer terminal workflow automation ai agents"
    print(f"\n🔍 Szukam najnowszych rozwiązań w sieci dla: '{topic}'...")
    tools = research.search_web_innovations(topic, limit=args.limit)
    if not tools:
        print("Brak bezpośrednich wyników wyszukiwania.")
        return 0

    print(f"\n💡 Odkrycia i propozycje z sieci ({len(tools)} pozycji):")
    for i, t in enumerate(tools, 1):
        title = t.get("title", "Brak tytułu")
        url = t.get("url", "")
        snip = t.get("snippet", t.get("description", ""))
        print(f"\n{i}. {title}")
        if url:
            print(f"   URL: {url}")
        if snip:
            print(f"   {snip[:250]}...")
    print()
    return 0

def cmd_budget(args: argparse.Namespace) -> int:
    """Wyświetla podsumowanie zużycia tokenów LLM i status dziennego budżetu."""
    con = store.connect()
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d") if not args.date else args.date
    used = llm.get_daily_tokens_used(con, today_str)
    limit = llm.DAILY_TOKEN_LIMIT
    pct = (used / limit * 100) if limit > 0 else 0

    print(f"\n=== BUDŻET TOKENÓW LLM ({today_str}) ===")
    print(f"Zużycie dzienne:  {used:,} / {limit:,} tokenów ({pct:.1f}%)")
    print(f"Pozostało:        {max(0, limit - used):,} tokenów")

    cur = con.execute(
        """SELECT purpose, count(*) as calls,
                  sum(prompt_tokens) as p_tok,
                  sum(completion_tokens) as c_tok,
                  sum(prompt_tokens + completion_tokens) as total
           FROM llm_calls WHERE ts LIKE ?
           GROUP BY purpose ORDER BY total DESC""",
        (f"{today_str}%",),
    )
    rows = cur.fetchall()
    if rows:
        print("\nRozbicie wg celu wywołania:")
        print(f"  {'Cel':<20} {'Wywołania':>10} {'Prompt':>10} {'Completion':>12} {'Razem':>10}")
        print("  " + "-" * 64)
        for r in rows:
            print(f"  {r['purpose']:<20} {r['calls']:>10} {r['p_tok']:>10,} {r['c_tok']:>12,} {r['total']:>10,}")
    print()
    con.close()
    return 0
def cmd_usage(args: argparse.Namespace) -> int:
    """Raport kosztów i tokenów z ~/.omp/stats.db (cache, modele, latencje)."""
    print(usage.report(days=args.days, db=args.db, as_json=args.json))
    return 0

def main() -> int:
    ap = argparse.ArgumentParser(prog="al", description="Activity-Lab CLI")
    sub = ap.add_subparsers(dest="subcommand", required=True)

    # status
    p_stat = sub.add_parser("status", help="Pokaż status bazy i statystyki")
    p_stat.set_defaults(func=cmd_status)

    # ingest
    p_ing = sub.add_parser("ingest", help="Uruchom przetwarzanie plików z inbox")
    p_ing.set_defaults(func=cmd_ingest)

    # search
    p_search = sub.add_parser("search", help="Wyszukiwanie hybrydowe w zdarzeniach")
    p_search.add_argument("query", help="Fraza zapytania")
    p_search.add_argument("--limit", type=int, default=10, help="Maksymalna liczba wyników")
    p_search.add_argument("--no-rerank", action="store_true", help="Wyłącz rerank OmniRoute")
    p_search.add_argument("--source", help="Filtruj po źródle zdarzenia")
    p_search.add_argument("--since", help="Od daty (ISO)")
    p_search.add_argument("--until", help="Do daty (ISO)")
    p_search.set_defaults(func=cmd_search)

    # report
    p_rep = sub.add_parser("report", help="Generuj raport aktywności")
    p_rep.add_argument("date", nargs="?", default="today", help="today, yesterday lub RRRR-MM-DD")
    p_rep.add_argument("--weekly", action="store_true", help="Raport tygodniowy")
    p_rep.add_argument("--days", type=int, help="Liczba dni wstecz")
    p_rep.add_argument("--save", action="store_true", help="Zapisz raport do reports/")
    p_rep.set_defaults(func=cmd_report)

    # brief
    p_brief = sub.add_parser("brief", help="Generuj poranny brief")
    p_brief.add_argument("--save", action="store_true", help="Zapisz brief do pliku")
    p_brief.set_defaults(func=cmd_brief)

    # research
    p_res = sub.add_parser("research", help="Uruchom pętlę badawczą Karpathy loop")
    p_res.set_defaults(func=cmd_research)
    # eval
    p_eval = sub.add_parser("eval", help="Oceń notatki pętli badawczej (bramka jakości)")
    p_eval.add_argument("--latest", action="store_true", help="Tylko ostatni wpis")
    p_eval.add_argument("--check-links", action="store_true", help="Sprawdź dostępność linków")
    p_eval.add_argument("--retain", action="store_true", help="Zapisz wyniki do Hindsight (bank evals)")
    p_eval.add_argument("--no-save", action="store_true", help="Nie dopisuj do research-evals.jsonl")
    p_eval.set_defaults(func=cmd_eval)
    # feedback
    p_feed = sub.add_parser("feedback", help="Zarządzaj pętlą zwrotną i korektami")
    p_feed.add_argument("--list", action="store_true", help="Pokaż listę wpisów feedbacku")
    p_feed.add_argument("--date", help="Data aktywności (RRRR-MM-DD)")
    p_feed.add_argument("--correction", "-m", help="Treść uwagi")
    p_feed.add_argument("--app", help="Aplikacja do przeklasyfikowania")
    p_feed.add_argument("--category", help="Docelowa kategoria")
    p_feed.add_argument("--type", default="general", choices=["general", "category", "report", "research"], help="Typ")
    p_feed.set_defaults(func=cmd_feedback)
    # budget
    p_bud = sub.add_parser("budget", help="Pokaż zużycie tokenów i stan budżetu LLM")
    p_bud.add_argument("--date", help="Data (RRRR-MM-DD, domyślnie dziś)")
    p_bud.set_defaults(func=cmd_budget)
    # usage
    p_use = sub.add_parser("usage", help="Raport tokenów i kosztów OMP (stats.db)")
    p_use.add_argument("--days", type=int, default=7, help="Okno w dniach (domyślnie 7)")
    p_use.add_argument("--json", action="store_true", help="Wyjście JSON")
    p_use.add_argument("--db", help="Ścieżka do stats.db (domyślnie ~/.omp/stats.db)")
    p_use.set_defaults(func=cmd_usage)

    # discover
    p_disc = sub.add_parser("discover", help="Szukaj najnowszych narzędzi i rozwiązań w sieci")
    p_disc.add_argument("topic", nargs="?", default="", help="Temat lub narzędzie do zbadania")
    p_disc.add_argument("--limit", type=int, default=3, help="Liczba wyników (domyślnie 3)")
    p_disc.set_defaults(func=cmd_discover)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
