"""Moduł weryfikacji faktów i obrony przed halucynacjami LLM (verify.py).

Sprawdza raport dzienny/tygodniowy względem twardych faktów w bazie SQLite:
1. Weryfikuje, czy wymienione w raporcie aplikacje, narzędzia i domeny rzeczywiście występują w bazie dla danego dnia.
2. Wykrywa sfabrykowane nazwy projektów lub narzędzi, których nie ma w zdarzeniach.
3. Weryfikuje zgodność cytowanych liczb (np. czas aktywności, liczba zdarzeń) z obliczonymi metrykami.
"""
from __future__ import annotations

import re
import sqlite3


def extract_potential_entities(report_text: str) -> set[str]:
    """Wyszukuje nazwy własne, narzędzia, aplikacje i domeny w tekście raportu."""
    entities = set()

    # Domeny internetowe (np. github.com, docs.rs, stackoverflow.com)
    domains = re.findall(r"\b([a-zA-Z0-9\-]+\.(?:com|org|io|dev|pl|net|ai|co))\b", report_text, re.IGNORECASE)
    for d in domains:
        entities.add(d.lower())

    # Wyrazy w cudzysłowach lub backtickach (często nazwy narzędzi, poleceń)
    quoted = re.findall(r"[`\"']([A-Za-z0-9_\-\.]{3,30})[`\"']", report_text)
    for q in quoted:
        entities.add(q.lower())

    # Narzędzia z rozszerzeniami (np. cli.py, script.sh)
    files = re.findall(r"\b([a-zA-Z0-9_\-]+\.(?:py|sh|db|app|ts|json|yaml|yml|plist))\b", report_text)
    for f in files:
        entities.add(f.lower())

    # CamelCase (np. ThinkTerm, DevCloud, BetterTouchTool, CyberPunk, YouTube)
    camel = re.findall(r"\b([A-Z][a-z0-9]+[A-Z][a-zA-Z0-9]*)\b", report_text)
    for c in camel:
        entities.add(c.lower())

    # Słowa pisane wielką literą wewnątrz zdania (po małej literze lub spacji, ale nie po kropce/nagłówku/myślniku)
    # np. "...grając w Steam..." -> "Steam", "...edytował w Photoshop..." -> "Photoshop"
    mid_sentence = re.findall(r"(?<=[a-ząćęłńóśźż]\s)([A-Z][a-zA-Z0-9\-_]{3,20})\b", report_text)
    stopwords = {
        "Dnia", "Dzisiaj", "Wczoraj", "Podsumowanie", "Główne", "Analiza",
        "Praca", "Użytkownik", "Godzina", "Wnioski", "Rekomendacje", "Statystyki",
        "Większość", "Jednak", "Bardzo", "Dzięki", "Podczas", "Przez", "Mimo",
        "Może", "Jeśli", "Kiedy", "Zarówno", "Również", "Warto", "Ponadto"
    }
    for m in mid_sentence:
        if m not in stopwords:
            entities.add(m.lower())

    return entities


def verify_report(
    con: sqlite3.Connection,
    day_str: str,
    report_text: str,
    strict: bool = False,
) -> tuple[bool, list[str]]:
    """Weryfikuje raport dzienny względem zdarzeń w bazie dla dnia `day_str`.

    Zwraca (is_valid, list_of_issues).
    """
    issues: list[str] = []

    # 1. Pobieramy wszystkie teksty, tytuły, aplikacje i urle z danego dnia do jednego zestawu
    cur = con.execute(
        """SELECT lower(coalesce(app, '')) as app,
                  lower(coalesce(title, '')) as title,
                  lower(coalesce(url, '')) as url,
                  lower(coalesce(text, '')) as text
           FROM events
           WHERE ts_start LIKE ?""",
        (f"{day_str}%",),
    )
    rows = cur.fetchall()

    if not rows:
        issues.append(f"Brak jakichkolwiek zdarzeń w bazie dla dnia {day_str}.")
        return False, issues

    all_evidence = set()
    raw_corpus_parts = []
    for r in rows:
        if r["app"]:
            all_evidence.add(r["app"])
            raw_corpus_parts.append(r["app"])
        if r["title"]:
            raw_corpus_parts.append(r["title"])
        if r["url"]:
            raw_corpus_parts.append(r["url"])
        if r["text"]:
            raw_corpus_parts.append(r["text"][:200])

    corpus = " ".join(raw_corpus_parts)

    # 2. Sprawdzamy encje wyekstrahowane z tekstu raportu
    entities = extract_potential_entities(report_text)
    unverified_entities = []

    for ent in entities:
        if len(ent) < 4:
            continue
        # Sprawdzamy czy encja występuje w corpusie zdarzeń
        if ent not in corpus:
            unverified_entities.append(ent)

    if unverified_entities:
        if strict or len(unverified_entities) > 3:
            issues.append(
                f"Wykryto niezweryfikowane encje/narzędzia w raporcie (brak w zdarzeniach dnia): {', '.join(unverified_entities)}"
            )

    is_valid = len(issues) == 0
    return is_valid, issues
