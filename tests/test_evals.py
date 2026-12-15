"""Testy ewaluatora notatek pętli badawczej."""
from __future__ import annotations

from activity_lab import evals

METRICS = """- **H1 (Przełączanie aplikacji):** Średnio 28.9 unikalnych aplikacji dziennie.
- **H3 (Wyszukiwanie):** Zarejestrowano 787 zapytań w wyszukiwarkach."""

GOOD = """### 1. Stan hipotez H1-H5
Średnio 28.9 aplikacji, 787 zapytań. """ + "x" * 300 + """
### 2. 🔬 Anatomia problemu
### 3. 💡 Proaktywne propozycje usprawnień
- [Repo](https://github.com/example/tool)
### 4. Pytanie do dyskusji
Czy?"""


def _entry(ts: str, metrics: str, synthesis: str, fresh: str | None = None) -> str:
    fresh_line = f"**Świeżość danych:** {fresh}\n" if fresh else ""
    return (f"\n## [{ts}] Przebieg pętli badawczej (Dni kwalifikujące się: 15/7)\n"
            f"**Status bramki 7 dni:** SPEŁNIONA\n{fresh_line}\n### Obserwacje metryk:\n{metrics}\n\n"
            f"### Synteza analityczna:\n{synthesis}\n\n---\n")


def test_good_entry_passes():
    log = _entry("2026-12-08 21:30:00 UTC", METRICS, GOOD, fresh="OK — ostatnie zdarzenie 2026-12-08 20:00 UTC (1.5 h temu)")
    [r] = evals.evaluate_log(log)
    assert r["passed"] and r["score"] == 1.0


def test_fallback_and_repeated_metrics_fail():
    log = _entry("2026-12-06 21:30:00 UTC", METRICS, GOOD) + _entry(
        "2026-12-07 21:30:00 UTC", METRICS, "Ewaluacja automatyczna na podstawie 15 kwalifikujących się dni danych.")
    r = evals.evaluate_log(log, latest_only=True)[0]
    failed = {c["name"] for c in r["checks"] if c["passed"] is False}
    assert not r["passed"]
    assert {"fresh_data", "synthesis", "task_adherence", "links_cited"} <= failed


def test_ungrounded_numbers_detected():
    synth = GOOD.replace("787 zapytań", "4242 zapytań i 9999 błędów")
    log = _entry("2026-12-08 21:30:00 UTC", METRICS, synth, fresh="OK — x")
    [r] = evals.evaluate_log(log)
    check = next(c for c in r["checks"] if c["name"] == "grounded_numbers")
    assert check["passed"] is False and "4242" in check["reason"]


def test_stale_freshness_line_fails():
    log = _entry("2026-12-08 21:30:00 UTC", METRICS, GOOD, fresh="⚠️ NIEŚWIEŻE — ostatnie zdarzenie 2026-12-04")
    [r] = evals.evaluate_log(log)
    assert next(c for c in r["checks"] if c["name"] == "fresh_data")["passed"] is False


def test_memory_text_lists_failures():
    log = _entry("2026-12-07 21:30:00 UTC", METRICS, "Synteza LLM nieudana (TimeoutError).")
    [r] = evals.evaluate_log(log)
    txt = evals.to_memory_text(r)
    assert "NIEZALICZONA" in txt and "synthesis" in txt
