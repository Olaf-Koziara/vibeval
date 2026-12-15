"""Testy ingest OMP: tri-state upsert (insert, update, ignore)."""

import tempfile
import os
import json
from pathlib import Path

from activity_lab import store
from activity_lab import ingest


def _setup_db():
    tmpdir = tempfile.mkdtemp()
    db_path = os.path.join(tmpdir, "test.db")
    inbox = os.path.join(tmpdir, "inbox")
    archive = os.path.join(tmpdir, "archive")
    os.makedirs(inbox, exist_ok=True)
    return tmpdir, db_path, inbox, archive


def _cleanup(tmpdir):
    import shutil
    shutil.rmtree(tmpdir)


def _make_omp_event(id_suffix: str, text: str, tool_errors: int = 0) -> dict:
    return {
        "id": f"omp_{id_suffix}",
        "source": "omp",
        "ts_start": "2024-01-01T12:00:00Z",
        "ts_end": "2024-01-01T12:30:00Z",
        "app": "omp",
        "title": f"Prompt {id_suffix}",
        "url": None,
        "text": text,
        "meta": {"project": f"/home/user/project_{id_suffix}", "tool_errors": tool_errors},
        "category": "agentic_coding",
    }


def test_upsert_insert_new_omp_event():
    """Nowe zdarzenie OMP jest wstawiane (inserted)."""
    tmpdir, db_path, inbox, archive = _setup_db()
    try:
        con = store.init(db_path)
        cats = ingest.load_categories(ingest.DEFAULT_CATEGORIES)

        # Create test file
        test_file = os.path.join(inbox, "test.jsonl")
        ev = _make_omp_event("001", "First prompt content")
        with open(test_file, "w") as f:
            f.write(json.dumps(ev) + "\n")

        total, inserted, updated, rejected = ingest.ingest_file(
            Path(test_file), con, cats, Path(archive)
        )

        assert total == 1
        assert inserted == 1
        assert updated == 0
        assert rejected == 0

        # Verify in DB
        row = con.execute("SELECT text FROM events WHERE id = ?", ("omp_001",)).fetchone()
        assert row["text"] == "First prompt content"
    finally:
        con.close()
        _cleanup(tmpdir)


def test_upsert_identical_omp_event_ignored():
    """Identyczne zdarzenie OMP jest ignorowane (ignored)."""
    tmpdir, db_path, inbox, archive = _setup_db()
    try:
        con = store.init(db_path)
        cats = ingest.load_categories(ingest.DEFAULT_CATEGORIES)

        # First insert
        test_file = os.path.join(inbox, "test1.jsonl")
        ev = _make_omp_event("002", "Same content")
        with open(test_file, "w") as f:
            f.write(json.dumps(ev) + "\n")
        ingest.ingest_file(Path(test_file), con, cats, Path(archive))

        # Second ingest - identical content
        test_file2 = os.path.join(inbox, "test2.jsonl")
        with open(test_file2, "w") as f:
            f.write(json.dumps(ev) + "\n")

        total, inserted, updated, rejected = ingest.ingest_file(
            Path(test_file2), con, cats, Path(archive)
        )

        assert total == 1
        assert inserted == 0
        assert updated == 0  # identical = ignored
        assert rejected == 0

        # Still only 1 row in DB
        count = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert count == 1
    finally:
        con.close()
        _cleanup(tmpdir)


def test_upsert_changed_omp_event_updated():
    """Zmienione zdarzenie OMP jest aktualizowane (updated)."""
    tmpdir, db_path, inbox, archive = _setup_db()
    try:
        con = store.init(db_path)
        cats = ingest.load_categories(ingest.DEFAULT_CATEGORIES)

        # First insert
        test_file = os.path.join(inbox, "test1.jsonl")
        ev = _make_omp_event("003", "Original content", tool_errors=0)
        with open(test_file, "w") as f:
            f.write(json.dumps(ev) + "\n")
        ingest.ingest_file(Path(test_file), con, cats, Path(archive))

        # Second ingest - changed content
        test_file2 = os.path.join(inbox, "test2.jsonl")
        ev_changed = _make_omp_event("003", "Modified content", tool_errors=2)
        with open(test_file2, "w") as f:
            f.write(json.dumps(ev_changed) + "\n")

        total, inserted, updated, rejected = ingest.ingest_file(
            Path(test_file2), con, cats, Path(archive)
        )

        assert total == 1
        assert inserted == 0
        assert updated == 1
        assert rejected == 0

        # Verify updated in DB
        row = con.execute("SELECT text, meta FROM events WHERE id = ?", ("omp_003",)).fetchone()
        assert row["text"] == "Modified content"
        meta = json.loads(row["meta"])
        assert meta["tool_errors"] == 2
    finally:
        con.close()
        _cleanup(tmpdir)


def test_upsert_duplicate_in_same_file_ignored():
    """Duplikat w tym samym pliku jest ignorowany (tylko pierwsze przetwarzane)."""
    tmpdir, db_path, inbox, archive = _setup_db()
    try:
        con = store.init(db_path)
        cats = ingest.load_categories(ingest.DEFAULT_CATEGORIES)

        # File with duplicate IDs
        test_file = os.path.join(inbox, "test.jsonl")
        ev = _make_omp_event("004", "Content")
        with open(test_file, "w") as f:
            f.write(json.dumps(ev) + "\n")
            f.write(json.dumps(ev) + "\n")  # duplicate

        total, inserted, updated, rejected = ingest.ingest_file(
            Path(test_file), con, cats, Path(archive)
        )

        assert total == 2  # both lines read
        assert inserted == 1  # only first inserted
        assert updated == 0
        assert rejected == 0

        count = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert count == 1
    finally:
        con.close()
        _cleanup(tmpdir)


def test_upsert_non_omp_uses_insert_or_ignore():
    """Źródła nie-OMP używają INSERT OR IGNORE (brak updated)."""
    tmpdir, db_path, inbox, archive = _setup_db()
    try:
        con = store.init(db_path)
        cats = ingest.load_categories(ingest.DEFAULT_CATEGORIES)

        # Insert shell event
        test_file = os.path.join(inbox, "test1.jsonl")
        ev = {
            "id": "shell_001",
            "source": "shell",
            "ts_start": "2024-01-01T12:00:00Z",
            "ts_end": None,
            "app": "zsh",
            "title": "ls -la",
            "url": None,
            "text": "ls -la",
            "meta": {},
            "category": "terminal",
        }
        with open(test_file, "w") as f:
            f.write(json.dumps(ev) + "\n")
        ingest.ingest_file(Path(test_file), con, cats, Path(archive))

        # Re-ingest same shell event
        test_file2 = os.path.join(inbox, "test2.jsonl")
        with open(test_file2, "w") as f:
            f.write(json.dumps(ev) + "\n")

        total, inserted, updated, rejected = ingest.ingest_file(
            Path(test_file2), con, cats, Path(archive)
        )

        assert total == 1
        assert inserted == 0
        assert updated == 0  # shell uses INSERT OR IGNORE, never updated
        assert rejected == 0

        count = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert count == 1
    finally:
        con.close()
        _cleanup(tmpdir)


def test_upsert_mixed_sources_counters():
    """Mieszane źródła: liczniki inserted/updated działają poprawnie."""
    tmpdir, db_path, inbox, archive = _setup_db()
    try:
        con = store.init(db_path)
        cats = ingest.load_categories(ingest.DEFAULT_CATEGORIES)

        # First file: 2 OMP + 1 shell
        test_file = os.path.join(inbox, "test1.jsonl")
        with open(test_file, "w") as f:
            f.write(json.dumps(_make_omp_event("a", "A")) + "\n")
            f.write(json.dumps(_make_omp_event("b", "B")) + "\n")
            f.write(json.dumps({
                "id": "shell_1", "source": "shell", "ts_start": "2024-01-01T12:00:00Z",
                "ts_end": None, "app": "zsh", "title": "cmd", "url": None,
                "text": "cmd", "meta": {}, "category": "terminal"
            }) + "\n")
        t1, ins1, upd1, rej1 = ingest.ingest_file(Path(test_file), con, cats, Path(archive))
        assert t1 == 3 and ins1 == 3 and upd1 == 0 and rej1 == 0

        # Second file: update one OMP, add one new OMP, duplicate shell
        test_file2 = os.path.join(inbox, "test2.jsonl")
        with open(test_file2, "w") as f:
            f.write(json.dumps(_make_omp_event("a", "A_updated")) + "\n")  # update
            f.write(json.dumps(_make_omp_event("c", "C_new")) + "\n")  # insert
            f.write(json.dumps({
                "id": "shell_1", "source": "shell", "ts_start": "2024-01-01T12:00:00Z",
                "ts_end": None, "app": "zsh", "title": "cmd", "url": None,
                "text": "cmd", "meta": {}, "category": "terminal"
            }) + "\n")  # ignored
        t2, ins2, upd2, rej2 = ingest.ingest_file(Path(test_file2), con, cats, Path(archive))
        assert t2 == 3
        assert ins2 == 1  # only omp_c is new
        assert upd2 == 1  # only omp_a updated
        assert rej2 == 0

        # Total in DB: 4 events (omp_a, omp_b, omp_c, shell_1)
        count = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert count == 4
    finally:
        con.close()
        _cleanup(tmpdir)


def test_run_aggregates_updated_counter():
    """run() agreguje licznik updated w podsumowaniu."""
    tmpdir, db_path, inbox, archive = _setup_db()
    try:
        # Create two files
        test_file1 = os.path.join(inbox, "test1.jsonl")
        with open(test_file1, "w") as f:
            f.write(json.dumps(_make_omp_event("x", "X")) + "\n")

        test_file2 = os.path.join(inbox, "test2.jsonl")
        with open(test_file2, "w") as f:
            f.write(json.dumps(_make_omp_event("x", "X_updated")) + "\n")
            f.write(json.dumps(_make_omp_event("y", "Y")) + "\n")

        summary = ingest.run(Path(inbox), Path(archive), db_path)

        assert summary["files"] == 2
        assert summary["total"] == 3
        assert summary["inserted"] == 2  # x + y
        assert summary["updated"] == 1   # x updated
        assert summary["rejected"] == 0
    finally:
        _cleanup(tmpdir)