"""Test modułu verify.py (obrona przed halucynacjami i fałszywymi cytatami)."""
import sqlite3

try:
    import pytest
except ImportError:
    pytest = None
from activity_lab import store, verify


def mock_db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(store.SCHEMA)
    # Wstawiamy testowe zdarzenia
    events = [
        {
            "id": "ev1",
            "source": "app",
            "ts_start": "2026-11-20T10:00:00Z",
            "app": "ThinkTerm",
            "title": "Terminal session",
            "category": "terminal",
        },
        {
            "id": "ev2",
            "source": "web",
            "ts_start": "2026-11-20T11:00:00Z",
            "app": "Google Chrome",
            "url": "https://github.com/oh-my-pi/omp",
            "title": "GitHub repository",
            "category": "research_web",
        },
        {
            "id": "ev3",
            "source": "shell",
            "ts_start": "2026-11-20T12:00:00Z",
            "app": "zsh",
            "text": "python3 -m pytest tests/",
            "category": "terminal",
        },
    ]
    for ev in events:
        store.upsert_event(con, ev)
    con.commit()
    yield con
    con.close()
if pytest is not None:
    mock_db = pytest.fixture(mock_db)


def test_verify_truthful_report(mock_db):
    """Prawdziwy raport zawierający istniejące narzędzia powinien przejść weryfikację."""
    report = """
    Podsumowanie dnia 2026-11-20:
    Użytkownik pracował w aplikacji ThinkTerm oraz przeglądarce Chrome.
    Głównym tematem był projekt na github.com oraz testy w python3.
    """
    is_valid, issues = verify.verify_report(mock_db, "2026-11-20", report)
    assert is_valid is True, f"Oczekiwano sukcesu, ale były błędy: {issues}"
    assert len(issues) == 0


def test_verify_hallucinated_report(mock_db):
    """Raport ze zmyślonymi aplikacjami i narzędziami powinien zostać odrzucony/oflagowany."""
    hallucinated_report = """
    Podsumowanie dnia 2026-11-20:
    Użytkownik spędził 4 godziny grając w 'Cyberpunk' przez platformę 'Steam'.
    Później edytował wideo w 'Photoshop' i przeglądał 'netflix.com' oraz 'tiktok.com'.
    """
    is_valid, issues = verify.verify_report(mock_db, "2026-11-20", hallucinated_report, strict=True)
    assert is_valid is False, "Oczekiwano wykrycia halucynacji!"
    assert len(issues) > 0
    issue_text = " ".join(issues).lower()
    assert "cyberpunk" in issue_text or "steam" in issue_text or "photoshop" in issue_text or "netflix.com" in issue_text
    print(f"\n[Test verify OK] Wykryto fałszywe twierdzenia: {issues}")


if __name__ == "__main__":
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(store.SCHEMA)
    events = [
        {"id": "ev1", "source": "app", "ts_start": "2026-11-20T10:00:00Z", "app": "ThinkTerm", "title": "Terminal session", "category": "terminal"},
        {"id": "ev2", "source": "web", "ts_start": "2026-11-20T11:00:00Z", "app": "Google Chrome", "url": "https://github.com/oh-my-pi/omp", "title": "GitHub repository", "category": "research_web"},
        {"id": "ev3", "source": "shell", "ts_start": "2026-11-20T12:00:00Z", "app": "zsh", "text": "python3 -m pytest tests/", "category": "terminal"},
    ]
    for ev in events:
        store.upsert_event(con, ev)
    con.commit()

    test_verify_truthful_report(con)
    test_verify_hallucinated_report(con)
    print("Wszystkie testy verify zakończone sukcesem!")
