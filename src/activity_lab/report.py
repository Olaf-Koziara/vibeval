"""Generowanie raportów aktywności (baseline SQL oraz LLM).

W trybie --baseline (Etap 2) raport opiera się wyłącznie na faktach
policzonych SQL-em z SQLite, bez żadnych wywołań LLM.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from activity_lab import llm, store, verify

DEFAULT_REPORTS_DIR = Path(os.environ.get(
    "ACTIVITY_REPORTS", "/home/ubuntu/activity-lab-data/reports"))


def extract_domain(url: str | None) -> str | None:
    if not url:
        return None
    try:
        host = urlsplit(url).netloc.split("@")[-1].split(":")[0].lower()
        return host.removeprefix("www.") or None
    except ValueError:
        return None


# --- metryki dzienne (czysty SQL / Python, zero LLM) -----------------

def compute_daily_metrics(con: sqlite3.Connection, date_str: str) -> dict:
    """Zwraca słownik metryk dla wskazanego dnia (YYYY-MM-DD)."""
    prefix = f"{date_str}%"

    # 1. Liczba wszystkich zdarzeń
    row = con.execute(
        "SELECT count(*) FROM events WHERE ts_start LIKE ?", (prefix,)
    ).fetchone()
    total_events = row[0] if row else 0

    # 2. Podział na źródła
    sources = dict(con.execute(
        "SELECT source, count(*) FROM events WHERE ts_start LIKE ? "
        "GROUP BY source ORDER BY count(*) DESC", (prefix,)
    ).fetchall())

    # 3. Podział na kategorie
    categories = dict(con.execute(
        "SELECT coalesce(category, 'nieklasyfikowane'), count(*) "
        "FROM events WHERE ts_start LIKE ? "
        "GROUP BY category ORDER BY count(*) DESC", (prefix,)
    ).fetchall())

    # 4. Top 5 aplikacji
    top_apps = [
        {"app": r[0], "count": r[1]}
        for r in con.execute(
            "SELECT app, count(*) FROM events "
            "WHERE ts_start LIKE ? AND app IS NOT NULL AND app != '' "
            "GROUP BY app ORDER BY count(*) DESC LIMIT 5", (prefix,)
        ).fetchall()
    ]

    # 5. Top 5 domen (z web + ewentualnie search)
    url_rows = con.execute(
        "SELECT url FROM events WHERE ts_start LIKE ? AND url IS NOT NULL",
        (prefix,)
    ).fetchall()
    domain_counter: Counter[str] = Counter()
    for (u,) in url_rows:
        d = extract_domain(u)
        if d:
            domain_counter[d] += 1
    top_domains = [
        {"domain": dom, "count": cnt}
        for dom, cnt in domain_counter.most_common(5)
    ]

    # 6. Top 5 zapytań search
    top_searches = [
        {"query": r[0], "count": r[1]}
        for r in con.execute(
            "SELECT text, count(*) FROM events "
            "WHERE source='search' AND ts_start LIKE ? AND text IS NOT NULL "
            "GROUP BY text ORDER BY count(*) DESC LIMIT 5", (prefix,)
        ).fetchall()
    ]

    # 7. Sesje omp z błędami narzędzi
    omp_rows = con.execute(
        "SELECT title, text, meta FROM events "
        "WHERE source='omp' AND ts_start LIKE ?", (prefix,)
    ).fetchall()
    omp_sessions = []
    omp_errors_total = 0
    for title, text, meta_json in omp_rows:
        try:
            meta = json.loads(meta_json or "{}")
        except json.JSONDecodeError:
            meta = {}
        errs = int(meta.get("tool_errors", 0))
        omp_errors_total += errs
        if errs > 0:
            omp_sessions.append({
                "title": (title or "bez tytułu")[:100],
                "project": meta.get("project", "-"),
                "errors": errs,
                "file": meta.get("session_file", "-"),
            })

    # 8. Unikalne minuty aktywności
    ts_rows = con.execute(
        "SELECT ts_start FROM events WHERE ts_start LIKE ? ORDER BY ts_start",
        (prefix,)
    ).fetchall()
    minute_set = {r[0][:16] for r in ts_rows}  # YYYY-MM-DDTHH:MM
    active_minutes = len(minute_set)

    # 9. Luki w danych > 2h w oknie roboczym 08:00 - 18:00 UTC (09:00 - 19:00 CET)
    timestamps = [
        datetime.fromisoformat(r[0].replace("Z", "+00:00"))
        for r in ts_rows
    ]
    gaps: list[dict] = []
    if timestamps:
        win_start = datetime.fromisoformat(f"{date_str}T08:00:00+00:00")
        win_end = datetime.fromisoformat(f"{date_str}T18:00:00+00:00")
        filtered_ts = [t for t in timestamps if win_start <= t <= win_end]
        if not filtered_ts:
            gaps.append({
                "from": "09:00", "to": "19:00",
                "duration_min": 600, "note": "Brak zdarzeń w całym oknie"
            })
        else:
            # Luka od początku okna do pierwszego zdarzenia
            first_gap = (filtered_ts[0] - win_start).total_seconds() / 60
            if first_gap >= 120:
                gaps.append({
                    "from": "09:00",
                    "to": filtered_ts[0].strftime("%H:%M"),
                    "duration_min": int(first_gap),
                    "note": "Brak aktywności rano"
                })
            # Luki pomiędzy kolejnymi zdarzeniami
            for i in range(len(filtered_ts) - 1):
                gap_min = (filtered_ts[i + 1] - filtered_ts[i]).total_seconds() / 60
                if gap_min >= 120:
                    gaps.append({
                        "from": filtered_ts[i].strftime("%H:%M"),
                        "to": filtered_ts[i + 1].strftime("%H:%M"),
                        "duration_min": int(gap_min),
                        "note": "Przerwa w aktywności"
                    })
            # Luka od ostatniego zdarzenia do końca okna
            last_gap = (win_end - filtered_ts[-1]).total_seconds() / 60
            if last_gap >= 120:
                gaps.append({
                    "from": filtered_ts[-1].strftime("%H:%M"),
                    "to": "19:00",
                    "duration_min": int(last_gap),
                    "note": "Brak aktywności po południu"
                })

    return {
        "date": date_str,
        "total_events": total_events,
        "active_minutes": active_minutes,
        "sources": sources,
        "categories": categories,
        "top_apps": top_apps,
        "top_domains": top_domains,
        "top_searches": top_searches,
        "omp_errors_total": omp_errors_total,
        "omp_sessions_with_errors": omp_sessions,
        "gaps": gaps,
    }


# --- formatowanie raportu baseline (Markdown) -----------------------

def render_baseline_markdown(m: dict) -> str:
    lines: list[str] = [
        f"# Raport Dzienny: {m['date']} (Baseline)",
        "",
        "## Podsumowanie Aktywności",
        f"- **Liczba zdarzeń:** {m['total_events']:,}",
        f"- **Aktywne minuty:** {m['active_minutes']} min (~{round(m['active_minutes']/60, 1)} h)",
        "",
        "### Źródła zdarzeń",
    ]
    for src, cnt in m["sources"].items():
        lines.append(f"- `{src}`: {cnt:,}")
    lines.append("")

    lines.append("### Kategorie")
    for cat, cnt in m["categories"].items():
        lines.append(f"- `{cat}`: {cnt:,}")
    lines.append("")

    lines.append("## Top 5 Aplikacji")
    if m["top_apps"]:
        lines.append("| Aplikacja | Zdarzenia |")
        lines.append("| :--- | :--- |")
        for a in m["top_apps"]:
            lines.append(f"| `{a['app']}` | {a['count']:,} |")
    else:
        lines.append("_Brak zarejestrowanych aplikacji._")
    lines.append("")

    lines.append("## Top 5 Domen")
    if m["top_domains"]:
        lines.append("| Domena | Odwiedziny |")
        lines.append("| :--- | :--- |")
        for d in m["top_domains"]:
            lines.append(f"| {d['domain']} | {d['count']:,} |")
    else:
        lines.append("_Brak zarejestrowanych domen._")
    lines.append("")

    lines.append("## Top 5 Zapytań Search")
    if m["top_searches"]:
        lines.append("| Zapytanie | Wyszukania |")
        lines.append("| :--- | :--- |")
        for s in m["top_searches"]:
            lines.append(f"| {s['query']} | {s['count']:,} |")
    else:
        lines.append("_Brak zapytań wyszukiwania._")
    lines.append("")

    lines.append(f"## Sesje OMP z błędami narzędzi ({m['omp_errors_total']} błędów)")
    if m["omp_sessions_with_errors"]:
        lines.append("| Projekt | Tytuł sesji | Błędy |")
        lines.append("| :--- | :--- | :--- |")
        for s in m["omp_sessions_with_errors"]:
            lines.append(f"| `{s['project']}` | {s['title']} | {s['errors']} |")
    else:
        lines.append("_Brak sesji omp z błędami narzędzi w tym dniu._")
    lines.append("")

    lines.append("## Luki w danych (>2h w oknie 09:00-19:00)")
    if m["gaps"]:
        lines.append("| Od | Do | Czas trwania | Uwagi |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for g in m["gaps"]:
            lines.append(f"| {g['from']} | {g['to']} | {g['duration_min']} min | {g['note']} |")
    else:
        lines.append("_Brak luk > 2h w oknie roboczym._")
    lines.append("")

    lines.append("## Pytania do Olafa")
    # Neutralne pytania faktograficzne bez rekomendacji
    if m["gaps"]:
        lines.append(f"- Wykryto {len(m['gaps'])} przerw(y) w aktywności >2h. "
                     "Czy w tym czasie pracowałeś poza komputerem, czy usługa była zatrzymana?")
    if "nieklasyfikowane" in m["categories"]:
        lines.append(f"- Zarejestrowano {m['categories']['nieklasyfikowane']} nieklasyfikowanych zdarzeń. "
                     "Czy dodać nowe reguły do `categories.yaml`?")
    if m["omp_errors_total"] > 10:
        lines.append(f"- Sesje omp odnotowały {m['omp_errors_total']} błędów narzędzi. "
                     "Czy te błędy wynikały z zewnętrznych API czy problemów ze środowiskiem?")
    if not m["gaps"] and "nieklasyfikowane" not in m["categories"]:
        lines.append("- Wszystkie zdarzenia sklasyfikowane, brak luk >2h.")
    lines.append("")

    return "\n".join(lines)

def check_weekly_gate(con: sqlite3.Connection, min_active_min: int = 60, required_days: int = 7) -> tuple[bool, int, list[dict]]:
    """Sprawdza czy zebrano co najmniej 7 dni z czasem aktywności >= 60 minut."""
    cur = con.execute("SELECT DISTINCT date(ts_start) as d FROM events WHERE ts_start IS NOT NULL ORDER BY d ASC")
    days = [r["d"] for r in cur.fetchall() if r["d"]]
    qual_days = []
    for d in days:
        cur2 = con.execute(
            "SELECT count(DISTINCT substr(ts_start, 1, 16)) as m FROM events WHERE ts_start LIKE ?",
            (f"{d}%",),
        )
        row = cur2.fetchone()
        m = row["m"] if isinstance(row, sqlite3.Row) else row[0]
        if m >= min_active_min:
            qual_days.append({"date": d, "active_minutes": m})
    passed = len(qual_days) >= required_days
    return passed, len(qual_days), qual_days


def compute_weekly_metrics(con: sqlite3.Connection, end_date_str: str, days_back: int = 7) -> dict:
    """Oblicza zagregowane metryki tygodniowe (za okres days_back dni do end_date_str)."""
    end_dt = datetime.strptime(end_date_str, "%Y-%m-%d")
    start_dt = end_dt - timedelta(days=days_back - 1)
    start_date_str = start_dt.strftime("%Y-%m-%d")

    ts_from = f"{start_date_str}T00:00:00"
    ts_to = f"{end_date_str}T23:59:59"

    gate_passed, qual_count, qual_days = check_weekly_gate(con, min_active_min=60, required_days=7)

    # Łączna liczba zdarzeń w oknie
    row = con.execute(
        "SELECT count(*) FROM events WHERE ts_start >= ? AND ts_start <= ?",
        (ts_from, ts_to),
    ).fetchone()
    total_events = row[0] if row else 0

    # Rozbicie dzienne w oknie
    daily_breakdown = []
    for i in range(days_back):
        day_i = (start_dt + timedelta(days=i)).strftime("%Y-%m-%d")
        c_ev = con.execute("SELECT count(*) FROM events WHERE ts_start LIKE ?", (f"{day_i}%",)).fetchone()[0]
        c_min = con.execute("SELECT count(DISTINCT substr(ts_start, 1, 16)) FROM events WHERE ts_start LIKE ?", (f"{day_i}%",)).fetchone()[0]
        daily_breakdown.append({"date": day_i, "events": c_ev, "active_minutes": c_min})

    total_active_minutes = sum(d["active_minutes"] for d in daily_breakdown)

    # Podział na źródła
    sources = dict(con.execute(
        "SELECT source, count(*) FROM events WHERE ts_start >= ? AND ts_start <= ? GROUP BY source ORDER BY count(*) DESC",
        (ts_from, ts_to),
    ).fetchall())

    # Podział na kategorie
    categories = dict(con.execute(
        "SELECT coalesce(category, 'nieklasyfikowane'), count(*) FROM events WHERE ts_start >= ? AND ts_start <= ? GROUP BY category ORDER BY count(*) DESC",
        (ts_from, ts_to),
    ).fetchall())

    # Top aplikacje
    top_apps = [
        {"app": r[0], "count": r[1]}
        for r in con.execute(
            "SELECT app, count(*) FROM events WHERE ts_start >= ? AND ts_start <= ? AND app IS NOT NULL AND app != '' GROUP BY app ORDER BY count(*) DESC LIMIT 8",
            (ts_from, ts_to),
        ).fetchall()
    ]

    # Top domeny
    url_rows = con.execute(
        "SELECT url FROM events WHERE ts_start >= ? AND ts_start <= ? AND url IS NOT NULL",
        (ts_from, ts_to),
    ).fetchall()
    domain_counter: Counter[str] = Counter()
    for (u,) in url_rows:
        d = extract_domain(u)
        if d:
            domain_counter[d] += 1
    top_domains = [{"domain": dom, "count": cnt} for dom, cnt in domain_counter.most_common(8)]

    # Top wyszukiwania
    top_searches = [
        {"query": r[0], "count": r[1]}
        for r in con.execute(
            "SELECT text, count(*) FROM events WHERE source='search' AND ts_start >= ? AND ts_start <= ? AND text IS NOT NULL GROUP BY text ORDER BY count(*) DESC LIMIT 8",
            (ts_from, ts_to),
        ).fetchall()
    ]

    # Błędy omp
    omp_rows = con.execute(
        "SELECT meta FROM events WHERE source='omp' AND ts_start >= ? AND ts_start <= ?",
        (ts_from, ts_to),
    ).fetchall()
    omp_errors_total = 0
    omp_sessions_count = len(omp_rows)
    for (meta_json,) in omp_rows:
        try:
            m = json.loads(meta_json or "{}")
            omp_errors_total += int(m.get("tool_errors", 0))
        except Exception:
            pass

    return {
        "start_date": start_date_str,
        "end_date": end_date_str,
        "days_back": days_back,
        "gate_passed": gate_passed,
        "qualifying_days_count": qual_count,
        "required_days": 7,
        "qualifying_days": qual_days,
        "total_events": total_events,
        "total_active_minutes": total_active_minutes,
        "daily_breakdown": daily_breakdown,
        "sources": sources,
        "categories": categories,
        "top_apps": top_apps,
        "top_domains": top_domains,
        "top_searches": top_searches,
        "omp_sessions_count": omp_sessions_count,
        "omp_errors_total": omp_errors_total,
    }


def render_weekly_markdown(m: dict) -> str:
    """Renderuje raport tygodniowy w formacie Markdown z bramką wniosków."""
    lines: list[str] = [
        f"# 📊 Raport Tygodniowy Activity-Lab ({m['start_date']} — {m['end_date']})",
        "",
    ]

    if not m["gate_passed"]:
        lines.extend([
            "## ⛔ Status bramki badawczej: ZABLOKOWANA",
            f"- **Wymóg metodologiczny:** co najmniej {m['required_days']} dni z czasem aktywności ≥ 60 minut.",
            f"- **Aktualny stan danych:** {m['qualifying_days_count']} / {m['required_days']} kwalifikujących się dni.",
            "- **Decyzja:** Wnioski strategiczne, ekstrapolacje trendów i interpretacje LLM są zablokowane do momentu zebrania wymaganej próby.",
            "- **Zasada:** Brak spekulacji na małej próbie (zero halucynacji).",
            "",
            "## Zagregowane dane faktograficzne (bez wniosków LLM):",
            f"- Łączna liczba zdarzeń: {m['total_events']:,}",
            f"- Łączne aktywne minuty: {m['total_active_minutes']:,} min",
            "",
            "### Aktywność w poszczególnych dniach:",
        ])
        for d in m["daily_breakdown"]:
            qual_mark = "✓ (≥60 min)" if d["active_minutes"] >= 60 else "✗ (<60 min)"
            lines.append(f"- **{d['date']}:** {d['active_minutes']} min aktywności, {d['events']:,} zdarzeń {qual_mark}")
        lines.append("")
        return "\n".join(lines)

    lines.extend([
        "## ✅ Status bramki badawczej: OTWARTA",
        f"- Zebrano {m['qualifying_days_count']} / {m['required_days']} dni z aktywnością ≥ 60 min. Próba statystyczna jest kompletna.",
        "",
        "## 📈 Zagregowane statystyki tygodnia",
        f"- **Łączna liczba zdarzeń:** {m['total_events']:,}",
        f"- **Łączny czas aktywny:** {m['total_active_minutes']:,} minut ({m['total_active_minutes']/60:.1f} godz.)",
        f"- **Sesje agenta OMP:** {m['omp_sessions_count']} (Błędy narzędzi: {m['omp_errors_total']})",
        "",
        "### Rozkład dzienny:",
    ])
    for d in m["daily_breakdown"]:
        lines.append(f"- **{d['date']}:** {d['active_minutes']} min aktywności, {d['events']:,} zdarzeń")
    lines.append("")

    lines.append("### Podział na kategorie:")
    for cat, cnt in m["categories"].items():
        lines.append(f"- `{cat}`: {cnt:,}")
    lines.append("")

    lines.append("### Top Aplikacje Tygodnia:")
    if m["top_apps"]:
        lines.append("| Aplikacja | Zdarzenia |")
        lines.append("| :--- | :--- |")
        for a in m["top_apps"]:
            lines.append(f"| `{a['app']}` | {a['count']:,} |")
    lines.append("")

    lines.append("### Top Domeny Tygodnia:")
    if m["top_domains"]:
        lines.append("| Domena | Wizyty |")
        lines.append("| :--- | :--- |")
        for dom in m["top_domains"]:
            lines.append(f"| {dom['domain']} | {dom['count']:,} |")
    lines.append("")

    return "\n".join(lines)


def generate_weekly_llm_synthesis(con: sqlite3.Connection, metrics: dict) -> tuple[str, list[str]]:
    """Generuje tygodniową syntezę LLM z oceną trendów i weryfikacją faktów."""
    prompt = f"""Przygotuj rygorystyczny raport tygodniowy aktywności użytkownika za okres {metrics['start_date']} do {metrics['end_date']}.

Twarde dane tygodnia:
- Łączna liczba zdarzeń: {metrics['total_events']}
- Łączne aktywne minuty: {metrics['total_active_minutes']}
- Główne kategorie: {metrics['categories']}
- Główne aplikacje: {[a['app'] for a in metrics['top_apps'][:5]]}
- Główne domeny: {[d['domain'] for d in metrics['top_domains'][:5]]}
- Błędy narzędzi omp: {metrics['omp_errors_total']}

Wymagania:
Napisz analizę w formacie Markdown z następującymi sekcjami:
1. ### Podsumowanie tygodnia (kluczowa charakterystyka przepływu pracy).
2. ### Stabilność i tarcie narzędziowe (analiza stabilności sesji omp i terminala).
3. ### Rozkład uwagi i deep work (korelacja kategorii i aplikacji).
4. ### 3 strategiczne rekomendacje na kolejny tydzień.

ŚCISŁA ZASADA: Wymieniaj WYŁĄCZNIE aplikacje i domeny obecne w danych powyżej.
"""
    messages = [
        {"role": "system", "content": "Jesteś rygorystycznym analitykiem telemetrycznym. Raportujesz wyłącznie fakty z zebranych danych."},
        {"role": "user", "content": prompt}
    ]
    try:
        synthesis = llm.chat_completion(messages, purpose="weekly_report", temperature=0.2, db_con=con)
    except Exception as e:
        synthesis = f"*(Tygodniowa synteza automatyczna niedostępna: {e})*\n"

    is_valid, issues = verify.verify_report(con, metrics["end_date"], synthesis)
    return synthesis, issues

def generate_llm_synthesis(con: sqlite3.Connection, date_str: str, metrics: dict) -> tuple[str, list[str]]:
    """Generuje narracyjne podsumowanie LLM z weryfikacją faktów."""
    cur = con.execute(
        "SELECT ts, text FROM chunks WHERE kind='digest' AND ts LIKE ? ORDER BY ts ASC",
        (f"{date_str}%",)
    )
    digests = [f"[{r['ts'][11:16]}] {r['text']}" for r in cur.fetchall()]
    digests_str = "\n".join(digests) if digests else "Brak godzinnych digestów."

    top_apps_str = ", ".join(f"{a['app']} ({a['count']})" for a in metrics.get("top_apps", []))
    top_doms_str = ", ".join(f"{d['domain']} ({d['count']})" for d in metrics.get("top_domains", []))

    prompt = f"""Przygotuj zwięzłą, obiektywną syntezę dzienną aktywności użytkownika dla dnia {date_str}.

Statystyki dnia:
- Łączna liczba zdarzeń: {metrics.get('total_events', 0)}
- Aktywne minuty: {metrics.get('active_minutes', 0)}
- Główne aplikacje: {top_apps_str}
- Główne domeny: {top_doms_str}
- Błędy narzędzi omp: {metrics.get('omp_errors_total', 0)}

Godzinne podsumowania (digesty):
{digests_str}

Wymagania:
Napisz raport w formacie Markdown zawierający:
1. ### Podsumowanie dnia (3-4 zdania o charakterze pracy i kluczowych osiągnięciach).
2. ### Główne wątki i projekty (wymień 2-4 tematy z konkretnymi nazwami narzędzi, plików lub domen).
3. ### Analiza skupienia i przerw (w oparciu o aktywne minuty, rozproszenia i luki w danych).
4. ### Rekomendacje na jutro (2 konkretne wskazówki).

ŚCISŁA ZASADA FAKTOGRAFICZNA: Wymieniaj WYŁĄCZNIE narzędzia, aplikacje, domeny i zagadnienia, które faktycznie pojawiają się w powyższych danych. Nie wymyślaj ani nie dodawaj aplikacji, których nie ma w statystykach.
"""

    messages = [
        {"role": "system", "content": "Jesteś rygorystycznym analitykiem telemetrycznym i badaczem produktywności. Twoje raporty są precyzyjne, zwięzłe, bezstronne i w 100% oparte na twardych danych."},
        {"role": "user", "content": prompt}
    ]

    try:
        synthesis = llm.chat_completion(messages, purpose="daily_report", temperature=0.2, db_con=con)
    except Exception as e:
        synthesis = f"*(Automatyczna synteza niedostępna: {e})*\n"

    is_valid, issues = verify.verify_report(con, date_str, synthesis)
    return synthesis, issues
# --- CLI ------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", type=str, default=None,
                    help="Data w formacie YYYY-MM-DD (domyślnie dzisiaj)")
    ap.add_argument("--weekly", action="store_true",
                    help="Generuj raport tygodniowy (z bramką 7 dni)")
    ap.add_argument("--days", type=int, default=7,
                    help="Liczba dni dla raportu tygodniowego (domyślnie 7)")
    ap.add_argument("--baseline", action="store_true",
                    help="Tryb baseline (czysty SQL, bez wywołań LLM)")
    ap.add_argument("--db", type=str, default=None,
                    help="Ścieżka do activity.db")
    ap.add_argument("--save", action="store_true",
                    help="Zapisz raport do pliku w reports/")
    args = ap.parse_args()

    date_str = args.date
    if not date_str:
        # Domyślnie dzień bieżący w UTC
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    con = store.connect(args.db)
    if args.weekly:
        metrics = compute_weekly_metrics(con, date_str, days_back=args.days)
        base_md = render_weekly_markdown(metrics)
        if not metrics["gate_passed"] or args.baseline:
            md = base_md
        else:
            synthesis, issues = generate_weekly_llm_synthesis(con, metrics)
            verif_note = ""
            if issues:
                verif_note = "\n\n### ⚠️ Uwagi weryfikacji faktów (verify.py)\n" + "\n".join(f"- {i}" for i in issues)
            else:
                verif_note = "\n\n*Weryfikacja faktów (verify.py): Zgodność 100% z bazą zdarzeń.*"
            md = f"{base_md}\n\n## 🧠 Strategiczna Synteza Tygodnia (LLM)\n\n{synthesis}{verif_note}"
            try:
                store.insert_chunk(
                    con,
                    kind="research",
                    ts=f"{date_str}T22:30:00Z",
                    ref_ids=[],
                    text=synthesis,
                )
                con.commit()
            except Exception:
                pass

        con.close()
        print(md)

        if args.save:
            target_dir = DEFAULT_REPORTS_DIR / "weekly"
            target_dir.mkdir(parents=True, exist_ok=True)
            out_path = target_dir / f"{date_str}-weekly.md"
            out_path.write_text(md)
            print(f"\n[Zapisano raport tygodniowy do: {out_path}]", file=sys.stderr)
        return 0

    metrics = compute_daily_metrics(con, date_str)

    if args.baseline:
        md = render_baseline_markdown(metrics)
    else:
        base_md = render_baseline_markdown(metrics)
        synthesis, issues = generate_llm_synthesis(con, date_str, metrics)

        verif_note = ""
        if issues:
            verif_note = "\n\n### ⚠️ Uwagi weryfikacji faktów (verify.py)\n" + "\n".join(f"- {i}" for i in issues)
        else:
            verif_note = "\n\n*Weryfikacja faktów (verify.py): Zgodność 100% z bazą zdarzeń.*"

        md = f"{base_md}\n\n## Synteza analityczna (LLM)\n\n{synthesis}{verif_note}"

        try:
            store.insert_chunk(
                con,
                kind="research",
                ts=f"{date_str}T22:00:00Z",
                ref_ids=[],
                text=synthesis,
            )
            con.commit()
        except Exception:
            pass

    con.close()
    print(md)

    if args.save:
        target_dir = DEFAULT_REPORTS_DIR / "daily"
        target_dir.mkdir(parents=True, exist_ok=True)
        suffix = "-baseline.md" if args.baseline else ".md"
        out_path = target_dir / f"{date_str}{suffix}"
        out_path.write_text(md)
        print(f"\n[Zapisano do: {out_path}]", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
