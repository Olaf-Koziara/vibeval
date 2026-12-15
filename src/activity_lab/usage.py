"""Raport zużycia modeli z lokalnego ledgera omp (`~/.omp/stats.db`).

Lokalny odpowiednik `GET /v1/usage` dostawcy proxy (Cognitum): pokazuje nie
tylko sumę tokenów, ale też to, czego nie widać w żadnym dashboardzie:

- tokeny nowe vs odczyt z cache (udział cache = realna dźwignia kosztu),
- koszt i **udział wywołań bez ceny** (`cost_unpriced` > 0) — cichy tryb,
  w którym raport pokazuje $0,00, bo model nie ma stawki,
- rozkład modeli i agentów oraz efektywny $/M tokenów nowych,
- przyczyny zatrzymania (`stop_reason`) i błędy transportu — odpowiednik
  metryki `emptyBilled` u dostawcy proxy,
- p50/p95 TTFT i czasu odpowiedzi per model.

Tylko czyta. Nie dotyka sesji JSONL ani konfiguracji omp.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = Path(
    os.environ.get("OMP_STATS_DB", str(Path.home() / ".omp" / "stats.db"))
)


def resolve_db(path: str | Path | None = None) -> Path:
    """Zwraca ścieżkę do stats.db (argument > OMP_STATS_DB > ~/.omp/stats.db)."""
    return Path(path) if path else DEFAULT_DB


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    db = resolve_db(path)
    if not db.exists():
        raise FileNotFoundError(
            f"Brak ledgera omp pod {db} (ustaw OMP_STATS_DB albo --db)"
        )
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _cutoff_ms(days: int) -> int:
    now = datetime.now(timezone.utc).timestamp()
    return int((now - days * 86400) * 1000)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round(pct / 100 * (len(ordered) - 1))))
    return ordered[idx]


def _per_million(cost: float, tokens: int) -> float | None:
    return (cost / tokens * 1_000_000) if tokens else None


def summarize(days: int = 7, db: str | Path | None = None) -> dict:
    """Zbiera podsumowanie zużycia z ostatnich `days` dni."""
    con = connect(db)
    try:
        cut = _cutoff_ms(days)
        where = "timestamp >= ?"

        daily = [
            {
                "day": r["day"],
                "requests": r["requests"],
                "new_tokens": r["new_tokens"],
                "cache_read": r["cache_read"],
                "cache_share": (
                    r["cache_read"] / (r["new_tokens"] + r["cache_read"])
                    if (r["new_tokens"] + r["cache_read"])
                    else 0.0
                ),
                "cost": r["cost"],
                "unpriced": r["unpriced"],
                "errors": r["errors"],
            }
            for r in con.execute(
                f"""SELECT strftime('%Y-%m-%d', timestamp/1000, 'unixepoch') AS day,
                           count(*) AS requests,
                           sum(input_tokens + output_tokens) AS new_tokens,
                           sum(cache_read_tokens) AS cache_read,
                           sum(cost_total) AS cost,
                           sum(CASE WHEN cost_unpriced > 0 THEN 1 ELSE 0 END) AS unpriced,
                           sum(CASE WHEN error_message IS NOT NULL THEN 1 ELSE 0 END) AS errors
                    FROM messages WHERE {where}
                    GROUP BY day ORDER BY day""",
                (cut,),
            )
        ]

        models = [
            {
                "model": r["model"],
                "provider": r["provider"],
                "requests": r["requests"],
                "new_tokens": r["new_tokens"],
                "cache_read": r["cache_read"],
                "cost": r["cost"],
                "usd_per_m": _per_million(r["cost"], r["new_tokens"]),
                "unpriced": r["unpriced"],
            }
            for r in con.execute(
                f"""SELECT model, provider,
                           count(*) AS requests,
                           sum(input_tokens + output_tokens) AS new_tokens,
                           sum(cache_read_tokens) AS cache_read,
                           sum(cost_total) AS cost,
                           sum(CASE WHEN cost_unpriced > 0 THEN 1 ELSE 0 END) AS unpriced
                    FROM messages WHERE {where}
                    GROUP BY model, provider ORDER BY new_tokens DESC""",
                (cut,),
            )
        ]

        agents = [
            {
                "agent_type": r["agent_type"],
                "requests": r["requests"],
                "new_tokens": r["new_tokens"],
                "cost": r["cost"],
            }
            for r in con.execute(
                f"""SELECT agent_type, count(*) AS requests,
                           sum(input_tokens + output_tokens) AS new_tokens,
                           sum(cost_total) AS cost
                    FROM messages WHERE {where}
                    GROUP BY agent_type ORDER BY new_tokens DESC""",
                (cut,),
            )
        ]

        stops = {
            r["stop_reason"]: r["n"]
            for r in con.execute(
                f"""SELECT stop_reason, count(*) AS n FROM messages
                    WHERE {where} GROUP BY stop_reason ORDER BY n DESC""",
                (cut,),
            )
        }

        ttft = [
            r["ttft"] for r in con.execute(
                f"SELECT ttft FROM messages WHERE {where} AND ttft IS NOT NULL", (cut,)
            )
        ]
        duration = [
            r["duration"] for r in con.execute(
                f"SELECT duration FROM messages WHERE {where} AND duration IS NOT NULL", (cut,)
            )
        ]

        sessions = [
            {
                "folder": r["folder"],
                "session": Path(r["session_file"]).stem[-12:],
                "requests": r["requests"],
                "new_tokens": r["new_tokens"],
                "cost": r["cost"],
            }
            for r in con.execute(
                f"""SELECT session_file, folder, count(*) AS requests,
                           sum(input_tokens + output_tokens) AS new_tokens,
                           sum(cost_total) AS cost
                    FROM messages WHERE {where}
                    GROUP BY session_file
                    ORDER BY cost DESC, new_tokens DESC LIMIT 10""",
                (cut,),
            )
        ]

        totals = {
            "requests": sum(d["requests"] for d in daily),
            "new_tokens": sum(d["new_tokens"] for d in daily),
            "cache_read": sum(d["cache_read"] for d in daily),
            "cost": sum(d["cost"] for d in daily),
            "unpriced": sum(d["unpriced"] for d in daily),
        }
        totals["cache_share"] = (
            totals["cache_read"] / (totals["new_tokens"] + totals["cache_read"])
            if (totals["new_tokens"] + totals["cache_read"])
            else 0.0
        )
        totals["usd_per_m"] = _per_million(totals["cost"], totals["new_tokens"])
    finally:
        con.close()

    return {
        "window_days": days,
        "totals": totals,
        "daily": daily,
        "models": models,
        "agents": agents,
        "stop_reasons": stops,
        "latency": {
            "ttft_p50_ms": _percentile(ttft, 50),
            "ttft_p95_ms": _percentile(ttft, 95),
            "duration_p50_ms": _percentile(duration, 50),
            "duration_p95_ms": _percentile(duration, 95),
        },
        "top_sessions": sessions,
    }


def _usd(x: float) -> str:
    return f"${x:,.2f}" if x >= 0.01 else f"${x:,.4f}"


def render(rep: dict) -> str:
    """Formatuje raport jako tekst (tabele w stylu `al budget`)."""
    t = rep["totals"]
    out: list[str] = []
    out.append(f"\n=== ZUŻYCIE MODELI (ostatnie {rep['window_days']} dni) ===")
    out.append(f"Wywołania:        {t['requests']:,}")
    out.append(
        f"Tokeny nowe:      {t['new_tokens']:,}"
        f"   cache-read: {t['cache_read']:,}"
        f"   ({t['cache_share'] * 100:.1f}% z cache)"
    )
    per_m_total = f"{_usd(t['usd_per_m'])}/M" if t["usd_per_m"] is not None else "n/d"
    out.append(f"Koszt:            {_usd(t['cost'])}   efektywnie {per_m_total}")
    if t["unpriced"]:
        share = t["unpriced"] / t["requests"] * 100 if t["requests"] else 0
        out.append(
            f"UWAGA: {t['unpriced']:,} wywołań bez ceny ({share:.1f}%)"
            " — raportowany koszt jest zaniżony"
        )
    else:
        out.append("Wywołania bez ceny: 0")

    if rep["daily"]:
        out.append("\nDzień        Wywołania   Tokeny nowe   cache-read   Koszt")
        out.append("  " + "-" * 58)
        for d in rep["daily"]:
            out.append(
                f"{d['day']:<12} {d['requests']:>9,} {d['new_tokens']:>13,}"
                f" {d['cache_read']:>12,} {_usd(d['cost']):>10}"
            )

    if rep["models"]:
        out.append("\nModel                                   Wyw.  Tokeny nowe  $/M      Koszt")
        out.append("  " + "-" * 78)
        for m in rep["models"][:12]:
            per_m = _usd(m["usd_per_m"]) if m["usd_per_m"] is not None else "n/d"
            out.append(
                f"{m['model'][:38]:<38} {m['requests']:>5} {m['new_tokens']:>12,}"
                f" {per_m:>8} {_usd(m['cost']):>10}"
            )

    if rep["agents"]:
        out.append("\nAgent        Wywołania   Tokeny nowe   Koszt")
        out.append("  " + "-" * 44)
        for a in rep["agents"]:
            out.append(
                f"{a['agent_type'][:12]:<12} {a['requests']:>9,} {a['new_tokens']:>13,}"
                f" {_usd(a['cost']):>10}"
            )

    shows = ", ".join(f"{k}={v:,}" for k, v in rep["stop_reasons"].items())
    lat = rep["latency"]
    out.append(f"\nStop reason:      {shows or 'brak'}")
    parts: list[str] = []
    if lat["ttft_p50_ms"] is not None:
        parts.append(
            f"TTFT p50/p95: {lat['ttft_p50_ms'] / 1000:.2f}s / {lat['ttft_p95_ms'] / 1000:.2f}s"
        )
    if lat["duration_p95_ms"] is not None:
        parts.append(f"czas p95: {lat['duration_p95_ms'] / 1000:.1f}s")
    if parts:
        out.append("Latencje:         " + "   ".join(parts))

    if rep["top_sessions"]:
        out.append("\nNajdroższe sesje:")
        for s in rep["top_sessions"][:5]:
            out.append(
                f"  {s['folder']:<24} {s['session']}  {s['requests']:>4} wyw."
                f"  {s['new_tokens']:>10,} tok.  {_usd(s['cost']):>10}"
            )
    out.append("")
    return "\n".join(out)


def report(days: int = 7, db: str | Path | None = None, as_json: bool = False) -> str:
    rep = summarize(days=days, db=db)
    if as_json:
        return json.dumps(rep, indent=2, ensure_ascii=False)
    return render(rep)
