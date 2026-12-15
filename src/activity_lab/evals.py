"""Ewaluacja notatek pętli badawczej (research-log.md).

Mała, deterministyczna wersja tego, co Foundry robi evaluatorami:
- fresh_data       – czy notatka powstała na świeżych danych (a nie na powtórzonych metrykach),
- synthesis        – czy jest prawdziwa synteza LLM, a nie tekst awaryjny,
- task_adherence   – czy notatka ma 4 sekcje wymagane w prompcie,
- grounded_numbers – czy liczby w syntezie pochodzą z metryk,
- links_cited      – czy propozycje mają linki (prompt tego wymaga).

Wynik każdego przebiegu trafia do pliku JSONL (historia do porównań),
opcjonalnie do banku Hindsight `evals`. Kod wyjścia != 0, gdy ostatnia
notatka jest poniżej progu, więc nadaje się na bramkę w CI lub systemd.

Oceniający jest celowo prosty i niezależny od pętli badawczej: agent,
który poprawia prompty, nie powinien móc zmieniać tych reguł.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_LOG_PATH = Path(os.environ.get(
    "ACTIVITY_RESEARCH_LOG",
    Path(__file__).parent.parent.parent / "research-log.md",
))
DEFAULT_EVALS_PATH = Path(os.environ.get(
    "ACTIVITY_EVALS_PATH",
    Path(__file__).parent.parent.parent / "research-evals.jsonl",
))
PASS_THRESHOLD = float(os.environ.get("ACTIVITY_EVAL_THRESHOLD", "0.8"))

REQUIRED_SECTIONS = {
    "stan_hipotez": r"stan hipotez",
    "anatomia_problemu": r"anatomia problemu|root cause",
    "propozycje": r"propozycje usprawnie",
    "pytanie": r"pytanie do dyskusji",
}
FALLBACK_MARKERS = ("Ewaluacja automatyczna na podstawie", "Synteza LLM nieudana", "BRAK NOWYCH DANYCH", "BRAK DANYCH")
URL_RE = re.compile(r"https?://[^\s)\]>\"']+")
NUM_RE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?![\w])")
HEADER_RE = re.compile(r"^## \[(?P<ts>[^\]]+)\][^\n]*?Dni kwalifikujące się: (?P<qd>\d+)/7", re.M)


# ---------------------------------------------------------------- parsowanie

def parse_log(text: str) -> list[dict]:
    """Dzieli research-log.md na wpisy: nagłówek, metryki, synteza."""
    matches = list(HEADER_RE.finditer(text))
    entries = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[m.start():end]
        metrics_part, _, synthesis = block.partition("### Synteza analityczna:")
        synthesis = synthesis.rsplit("\n---", 1)[0].strip()
        metric_lines = [ln.strip() for ln in metrics_part.splitlines() if ln.strip().startswith("- **H")]
        fresh = re.search(r"\*\*Świeżość danych:\*\*\s*(.+)", metrics_part)
        entries.append({
            "timestamp": m.group("ts"),
            "qualifying_days": int(m.group("qd")),
            "metric_lines": metric_lines,
            "freshness_line": fresh.group(1).strip() if fresh else None,
            "synthesis": synthesis,
        })
    return entries


def _numbers(text: str) -> set[str]:
    text = URL_RE.sub(" ", text)
    out = set()
    for raw in NUM_RE.findall(text):
        val = raw.replace(",", ".")
        try:
            f = float(val)
        except ValueError:
            continue
        if f <= 10 or (f.is_integer() and 2000 <= f <= 2100):
            continue  # numeracja, drobne liczby i lata nie świadczą o ugruntowaniu
        out.add(str(int(f)) if f.is_integer() else str(f))
    return out


# ---------------------------------------------------------------- evaluatory

def _check(name: str, passed: bool | None, reason: str) -> dict:
    return {"name": name, "passed": passed, "reason": reason}


def eval_fresh_data(entry: dict, previous: dict | None) -> dict:
    line = entry.get("freshness_line")
    if line:
        ok = line.startswith("OK")
        return _check("fresh_data", ok, line)
    if previous and previous["metric_lines"] and previous["metric_lines"] == entry["metric_lines"]:
        return _check("fresh_data", False, "metryki identyczne jak w poprzednim przebiegu (brak nowych danych?)")
    if previous is None:
        return _check("fresh_data", None, "brak linii świeżości i poprzedniego wpisu do porównania")
    return _check("fresh_data", True, "metryki zmieniły się względem poprzedniego przebiegu")


def eval_synthesis(entry: dict) -> dict:
    s = entry["synthesis"]
    for marker in FALLBACK_MARKERS:
        if marker in s:
            return _check("synthesis", False, f"tekst awaryjny zamiast syntezy ({marker})")
    if len(s) < 300:
        return _check("synthesis", False, f"synteza za krótka ({len(s)} znaków)")
    return _check("synthesis", True, f"{len(s)} znaków")


def eval_task_adherence(entry: dict) -> dict:
    low = entry["synthesis"].lower()
    missing = [k for k, pat in REQUIRED_SECTIONS.items() if not re.search(pat, low)]
    return _check("task_adherence", not missing,
                  "wszystkie sekcje" if not missing else "brak: " + ", ".join(missing))


def eval_grounded_numbers(entry: dict, min_ratio: float = 0.6) -> dict:
    claimed = _numbers(entry["synthesis"])
    if not claimed:
        return _check("grounded_numbers", None, "brak liczb do sprawdzenia")
    grounded = _numbers("\n".join(entry["metric_lines"]) + f" {entry['qualifying_days']}")
    hit = claimed & grounded
    ratio = len(hit) / len(claimed)
    miss = sorted(claimed - grounded)[:8]
    return _check("grounded_numbers", ratio >= min_ratio,
                  f"{len(hit)}/{len(claimed)} liczb z metryk" + (f"; spoza metryk: {', '.join(miss)}" if miss else ""))


def eval_links(entry: dict, check_reachable: bool = False) -> dict:
    urls = sorted(set(URL_RE.findall(entry["synthesis"])))
    if not urls:
        return _check("links_cited", False, "brak linków w propozycjach")
    if not check_reachable:
        return _check("links_cited", True, f"{len(urls)} linków (dostępność niesprawdzana)")
    dead = [u for u in urls if not _reachable(u)]
    return _check("links_cited", not dead,
                  f"{len(urls) - len(dead)}/{len(urls)} linków działa" + (f"; martwe: {', '.join(dead[:3])}" if dead else ""))


def _reachable(url: str, timeout: float = 8.0) -> bool:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "activity-lab-evals"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status < 400
    except Exception:
        return False


def evaluate_entry(entry: dict, previous: dict | None = None, check_links: bool = False) -> dict:
    checks = [
        eval_fresh_data(entry, previous),
        eval_synthesis(entry),
        eval_task_adherence(entry),
        eval_grounded_numbers(entry),
        eval_links(entry, check_reachable=check_links),
    ]
    applicable = [c for c in checks if c["passed"] is not None]
    score = sum(c["passed"] for c in applicable) / len(applicable) if applicable else 0.0
    return {
        "entry_timestamp": entry["timestamp"],
        "evaluated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "score": round(score, 2),
        "passed": score >= PASS_THRESHOLD,
        "threshold": PASS_THRESHOLD,
        "checks": checks,
    }


def evaluate_log(text: str, latest_only: bool = False, check_links: bool = False) -> list[dict]:
    entries = parse_log(text)
    results = []
    for i, e in enumerate(entries):
        if latest_only and i != len(entries) - 1:
            continue
        results.append(evaluate_entry(e, entries[i - 1] if i > 0 else None, check_links))
    return results


# ---------------------------------------------------------------- wyjście

def save_results(results: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def to_memory_text(r: dict) -> str:
    failed = [f"{c['name']} ({c['reason']})" for c in r["checks"] if c["passed"] is False]
    status = "ZALICZONA" if r["passed"] else "NIEZALICZONA"
    text = (f"Ewaluacja notatki pętli badawczej Activity-Lab z {r['entry_timestamp']}: "
            f"wynik {r['score']} (próg {r['threshold']}), {status}.")
    return text + (" Nieudane sprawdzenia: " + "; ".join(failed) + "." if failed else " Wszystkie sprawdzenia zaliczone.")


def retain_to_hindsight(results: list[dict], bank: str = "evals") -> None:
    """Zapisuje wyniki do Hindsight (te same zmienne co OMP: HINDSIGHT_API_URL/TOKEN)."""
    url = os.environ.get("HINDSIGHT_API_URL")
    token = os.environ.get("HINDSIGHT_API_TOKEN")
    if not url or not token:
        raise RuntimeError("Ustaw HINDSIGHT_API_URL i HINDSIGHT_API_TOKEN, aby zapisać do Hindsight")
    items = [{
        "content": to_memory_text(r),
        "context": "automatyczna ewaluacja pętli badawczej activity-lab",
        "document_id": f"research-eval-{r['entry_timestamp']}",
        "timestamp": r["evaluated_at"],
        "tags": ["activity-lab", "research-loop", "pass" if r["passed"] else "fail"],
    } for r in results]
    body = json.dumps({"items": items, "async": True}).encode()
    req = urllib.request.Request(
        url.rstrip("/") + f"/v1/default/banks/{bank}/memories", data=body, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        r.read()


def format_table(results: list[dict]) -> str:
    lines = []
    for r in results:
        mark = "✅" if r["passed"] else "❌"
        lines.append(f"{mark} {r['entry_timestamp']}  wynik {r['score']}")
        for c in r["checks"]:
            sym = {True: "  ✓", False: "  ✗", None: "  –"}[c["passed"]]
            lines.append(f"{sym} {c['name']}: {c['reason']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ewaluacja notatek pętli badawczej Activity-Lab")
    ap.add_argument("--log", type=Path, default=DEFAULT_LOG_PATH, help="Ścieżka do research-log.md")
    ap.add_argument("--out", type=Path, default=DEFAULT_EVALS_PATH, help="Plik JSONL z historią wyników")
    ap.add_argument("--latest", action="store_true", help="Oceń tylko ostatni wpis (tryb nocny)")
    ap.add_argument("--check-links", action="store_true", help="Sprawdź, czy linki odpowiadają")
    ap.add_argument("--retain", action="store_true", help="Zapisz wyniki do banku Hindsight `evals`")
    ap.add_argument("--no-save", action="store_true", help="Nie dopisuj do pliku JSONL")
    args = ap.parse_args(argv)

    results = evaluate_log(args.log.read_text(encoding="utf-8"), latest_only=args.latest,
                           check_links=args.check_links)
    if not results:
        print("Brak wpisów do oceny.")
        return 1
    print(format_table(results))
    if not args.no_save:
        save_results(results, args.out)
    if args.retain:
        try:
            retain_to_hindsight(results)
            print(f"Zapisano {len(results)} wyników do Hindsight (bank evals).")
        except Exception as exc:  # brak Hindsight nie może ukryć wyniku ewaluacji
            print(f"UWAGA: zapis do Hindsight nieudany: {exc}", file=sys.stderr)
    return 0 if results[-1]["passed"] else 2


if __name__ == "__main__":
    sys.exit(main())
