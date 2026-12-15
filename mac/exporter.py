#!/usr/bin/env python3
"""Kolektor aktywności na Macu (stdlib only).

Uruchamianie:
  python3 exporter.py                    # inkrementalnie + rsync na VPS
  python3 exporter.py --backfill-days 30 # pierwsze zasilenie historią
  python3 exporter.py --no-send          # tylko eksport do outbox
  python3 exporter.py --send-only        # tylko transport

Kursory: ~/.local/share/activity-lab/state.json
  {"<source>/<profil>": "<ostatni ts lub mtime:size>"}
Wyjście: ~/.local/share/activity-lab/outbox/<source>/<YYYYMMDDTHHMMSSffffff>.jsonl
Zapis atomowy (.tmp → rename); kursor aktualizowany dopiero po rename.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote as urlquote
import urllib.request

import redact

HOME = Path.home()
BASE = HOME / ".local/share/activity-lab"
STATE_PATH = BASE / "state.json"
OUTBOX = BASE / "outbox"
LOG_PATH = BASE / "logs/exporter.log"
VPS_HOST = os.environ.get("VPS_HOST", "vps")
VPS_INBOX = "/home/ubuntu/activity-lab-data/inbox/"
DISK_GUARD_KB = 3 * 1024 * 1024  # 3 GB

E2001 = 978307200          # epoka Apple (2001-01-01)
CHROME_E = 11644473600     # epoka Chrome (1601-01-01)

KC_DB = HOME / "Library/Application Support/Knowledge/knowledgeC.db"
CHROME_DIR = HOME / "Library/Application Support/Google/Chrome"
BRAVE_DIR = HOME / "Library/Application Support/BraveSoftware/Brave-Browser"
CHROME_PROFILES = ["Default", "Profile 1", "Profile 2", "Profile 3",
                   "Profile 4", "Profile 6"]
BRAVE_PROFILES = ["Default"]
SAFARI_DB = HOME / "Library/Safari/History.db"
ZSH_HISTORY = HOME / ".zsh_history"
OMP_SESSIONS = HOME / ".omp/agent/sessions"

MAX_TEXT = 4000


def log(msg: str) -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a") as f:
        f.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")


def utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def event_id(source: str, ts_start: str, key: str) -> str:
    return hashlib.sha1(
        f"{source}|{ts_start}|{key}".encode()).hexdigest()


# --- stan -----------------------------------------------------------

def load_state() -> dict:
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".json.tmp")
    with open(tmp, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


def cutoff_days(backfill_days: float) -> float:
    return datetime.now(timezone.utc).timestamp() - backfill_days * 86400


# --- zapis ----------------------------------------------------------

def write_events(source: str, events: list[dict]) -> bool:
    if not events:
        return False
    d = OUTBOX / source
    d.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    final = d / f"{name}.jsonl"
    tmp = d / f".{name}.tmp"
    with open(tmp, "w") as f:
        for ev in events:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    os.replace(tmp, final)
    log(f"export {source}: {len(events)} zdarzeń -> {final.name}")
    return True


def make_event(source: str, ts_start: float, key: str, **kw) -> dict:
    return {
        "id": event_id(source, utc_iso(ts_start), key),
        "source": source,
        "ts_start": utc_iso(ts_start),
        "ts_end": utc_iso(kw["ts_end"]) if kw.get("ts_end") else None,
        "app": redact.redact_text(kw.get("app")),
        "title": redact.redact_text(kw.get("title")),
        "url": redact.redact_url(kw.get("url")),
        "text": redact.redact_text(kw.get("text"))[:MAX_TEXT]
        if kw.get("text") else None,
        "meta": kw.get("meta", {}),
    }


# --- źródło: app (knowledgeC) --------------------------------------

def collect_app(state: dict, backfill_days: float | None) -> list[dict]:
    key = "app"
    cur = state.get(key)
    if cur is None:
        cur = cutoff_days(backfill_days or 30) - E2001  # epoka 2001
    con = sqlite3.connect(f"file:{urlquote(str(KC_DB))}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT ZVALUESTRING, ZSTARTDATE, ZENDDATE FROM ZOBJECT "
        "WHERE ZSTREAMNAME='/app/usage' AND ZSTARTDATE > ? "
        "ORDER BY ZSTARTDATE", (cur,)).fetchall()
    con.close()
    events: list[dict] = []
    new_cur = cur
    for bundle, start, end in rows:
        if not bundle:
            continue
        events.append(make_event(
            "app", start + E2001, f"{start:.6f}|{bundle}",
            app=bundle, ts_end=(end + E2001) if end else None))
        new_cur = max(new_cur, start)
    if events:
        state[key] = new_cur
    return events


# --- źródła: web/search (chromium + safari) ------------------------

def _ro_copy(src: Path) -> str:
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    shutil.copy(src, tmp)
    return tmp


def collect_chromium(label: str, base_dir: Path, profiles: list[str],
                     state: dict, backfill_days: float | None) -> list[dict]:
    events: list[dict] = []
    cutoff_us = (cutoff_days(backfill_days or 30) + CHROME_E) * 1_000_000
    for prof in profiles:
        skey = f"web/{label}/{prof}"
        hist = base_dir / prof / "History"
        if not hist.exists():
            continue
        cur = float(state.get(skey, cutoff_us))
        try:
            tmp = _ro_copy(hist)
        except (PermissionError, OSError) as e:
            log(f"collect_chromium({label}/{prof}) skipped: {e}")
            continue
        try:
            con = sqlite3.connect(tmp)
            visits = con.execute(
                "SELECT v.id, v.visit_time, u.url, u.title FROM visits v "
                "JOIN urls u ON v.url=u.id WHERE v.visit_time > ? "
                "ORDER BY v.visit_time", (cur,)).fetchall()
            searches = con.execute(
                "SELECT DISTINCT k.url_id, k.term, u.last_visit_time, u.url "
                "FROM keyword_search_terms k JOIN urls u ON k.url_id=u.id "
                "WHERE u.last_visit_time > ? AND u.last_visit_time > ?",
                (cur, cutoff_us)).fetchall()
            con.close()
        finally:
            os.unlink(tmp)
        new_cur = cur
        for vid, vtime, url, title in visits:
            events.append(make_event(
                "web", vtime / 1_000_000 - CHROME_E,
                f"{vid}|{vtime}", url=url, title=title,
                meta={"profile": prof, "browser": label}))
            new_cur = max(new_cur, vtime)
        for url_id, term, lvt, url in searches:
            events.append(make_event(
                "search", lvt / 1_000_000 - CHROME_E,
                f"kst|{url_id}|{term}", text=term, url=url,
                meta={"profile": prof, "browser": label}))
            new_cur = max(new_cur, lvt)
        if visits or searches:
            state[skey] = new_cur
    return events


def collect_safari(state: dict, backfill_days: float | None) -> list[dict]:
    skey = "web/safari"
    if not SAFARI_DB.exists():
        return []
    cur = float(state.get(skey, cutoff_days(backfill_days or 30) - E2001))
    try:
        tmp = _ro_copy(SAFARI_DB)
    except (PermissionError, OSError) as e:
        log(f"collect_safari skipped: {e}")
        return []
    try:
        con = sqlite3.connect(tmp)
        rows = con.execute(
            "SELECT v.id, v.visit_time, i.url FROM history_visits v "
            "JOIN history_items i ON v.history_item=i.id "
            "WHERE v.visit_time > ? ORDER BY v.visit_time",
            (cur,)).fetchall()
        con.close()
    finally:
        os.unlink(tmp)
    events: list[dict] = []
    new_cur = cur
    for vid, vtime, url in rows:
        events.append(make_event(
            "web", vtime + E2001, f"{vid}|{vtime:.6f}", url=url,
            meta={"profile": "Default", "browser": "safari"}))
        new_cur = max(new_cur, vtime)
    if events:
        state[skey] = new_cur
    return events


# --- źródło: shell ---------------------------------------------------

def collect_shell(state: dict, backfill_days: float | None) -> list[dict]:
    skey = "shell"
    cur = float(state.get(skey, 0.0))
    cut = cutoff_days(backfill_days or 30)
    if not ZSH_HISTORY.exists():
        return []
    entries: list[tuple[float, float, list[str]]] = []
    with open(ZSH_HISTORY, errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            m = re.match(r"^: (\d+):(\d+);(.*)$", line)
            if m:
                entries.append(
                    (int(m.group(1)), int(m.group(2)), [m.group(3)]))
            elif entries:  # kontynuacja polecenia (końcowe \)
                entries[-1][2].append(line)
    events: list[dict] = []
    new_cur = cur
    for epoch, dur, parts in entries:
        if epoch <= cur or epoch < cut:
            continue
        cmd = "\n".join(parts)
        events.append(make_event(
            "shell", epoch,
            f"{epoch}|{hashlib.sha1(cmd.encode()).hexdigest()[:8]}",
            text=cmd, ts_end=epoch + dur if dur else None))
        new_cur = max(new_cur, epoch)
    if events:
        state[skey] = new_cur
    return events


# --- źródło: omp -----------------------------------------------------

def _msg_text(content) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [c.get("text", "") for c in content
                 if isinstance(c, dict) and c.get("type") == "text"]
        return "\n".join(p for p in parts if p) or None
    return None


def _parse_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def collect_omp(state: dict, backfill_days: float | None) -> list[dict]:
    cut_dt = datetime.fromtimestamp(
        cutoff_days(backfill_days or 30), timezone.utc)
    events: list[dict] = []
    if not OMP_SESSIONS.exists():
        return events
    for path in sorted(OMP_SESSIONS.rglob("*.jsonl")):
        if path.name.startswith("__advisor"):
            continue
        rel = str(path.relative_to(OMP_SESSIONS))
        fkey = f"omp/{rel}"
        try:
            st = path.stat()
        except OSError:
            continue
        fingerprint = f"{int(st.st_mtime)}:{st.st_size}"
        if state.get(fkey) == fingerprint:
            continue
        try:
            ev = _parse_omp_session(path, cut_dt)
        except Exception as e:  # uszkodzony plik — pomijamy
            log(f"omp: pomijam {rel}: {e!r}")
            ev = None
        state[fkey] = fingerprint
        if ev:
            events.append(ev)
    return events


def _parse_omp_session(path: Path, cut_dt: datetime) -> dict | None:
    prompts: list[str] = []
    first_prompt: str | None = None
    tool_errors = 0
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    with open(path, errors="replace") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("type") != "message":
                continue
            ts = _parse_ts(rec.get("timestamp"))
            if ts:
                first_ts = first_ts or ts
                last_ts = ts
            msg = rec.get("message", {})
            role = msg.get("role")
            if role == "toolResult" and msg.get("isError"):
                tool_errors += 1
            elif role == "user" and not msg.get("synthetic") \
                    and msg.get("attribution") != "agent":
                text = _msg_text(msg.get("content"))
                if text and text.strip():
                    prompts.append(text.strip()[:500])
                    if first_prompt is None:
                        first_prompt = text.strip()
    if first_prompt is None or first_prompt.startswith("modelRoles:"):
        return None
    if last_ts and last_ts <= cut_dt:
        return None  # sesja starsza niż okno backfillu
    if not prompts:
        return None
    ts_start = (first_ts or datetime.fromtimestamp(
        path.stat().st_mtime, timezone.utc)).timestamp()
    return make_event(
        "omp", ts_start, path.name,
        title=first_prompt[:200], text="\n---\n".join(prompts)[:MAX_TEXT],
        ts_end=last_ts.timestamp() if last_ts else None,
        meta={"tool_errors": tool_errors,
              "project": path.parent.name,
              "session_file": path.name})


def collect_screen(state: dict, backfill_days: float | None = None) -> list[dict]:
    """Pobiera nowe klatki OCR ze Screenpipe REST API (port 3030)."""
    now = datetime.now(timezone.utc)
    if backfill_days is not None:
        start_dt = now - timedelta(days=backfill_days)
    else:
        last_s = state.get("screen/last_ts")
        if last_s:
            try:
                start_dt = datetime.fromisoformat(last_s)
            except ValueError:
                start_dt = now - timedelta(minutes=15)
        else:
            start_dt = now - timedelta(minutes=15)

    token = ""
    try:
        token = subprocess.check_output(
            [str(HOME / ".local/bin/screenpipe"), "auth", "token"],
            text=True, timeout=2).strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        pass

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    start_iso = start_dt.isoformat()
    url = (f"http://127.0.0.1:3030/search?content_type=ocr&limit=100"
           f"&start_time={urlquote(start_iso)}&min_length=15")

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        log(f"screenpipe query skipped: {e}")
        return []

    events = []
    max_ts_dt = start_dt
    for item in data.get("data", []):
        c = item.get("content", {})
        ts_str = c.get("timestamp")
        text = c.get("text", "").strip()
        app_name = c.get("app_name") or "unknown"
        window_name = c.get("window_name") or None
        browser_url = c.get("browser_url") or None
        frame_id = c.get("frame_id")

        if not text or not ts_str:
            continue
        if redact.should_ignore_window(window_name, app_name):
            continue

        try:
            ts_dt = datetime.fromisoformat(ts_str)
        except ValueError:
            continue

        if ts_dt > max_ts_dt:
            max_ts_dt = ts_dt

        clean_text = redact.redact_text(text[:MAX_TEXT])
        clean_title = redact.redact_text(window_name) if window_name else None
        clean_url = redact.redact_url(browser_url) if browser_url else None

        events.append(make_event(
            "screen", ts_dt.timestamp(), f"{frame_id}|{app_name}",
            app=app_name, title=clean_title, url=clean_url, text=clean_text,
            meta={"frame_id": frame_id, "event_source": c.get("event_source")}
        ))

    state["screen/last_ts"] = max_ts_dt.isoformat()
    return events


def collect_thinkterm(state: dict, backfill_days: float | None = None) -> list[dict]:
    """Pobiera zdarzenia z thinkterm (strumień events.log + snapshot agentów)."""
    events = []
    log_file = BASE / "thinkterm-events.log"
    if log_file.exists():
        offset = state.get("thinkterm/offset", 0)
        file_size = log_file.stat().st_size
        if offset > file_size:  # log zrotowany
            offset = 0

        last_title = state.get("thinkterm/last_title")
        new_offset = offset

        try:
            with open(log_file, "r", errors="replace") as f:
                f.seek(offset)
                for line in f:
                    new_offset += len(line.encode("utf-8", errors="replace"))
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        ev = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    ev_type = ev.get("type", "")
                    title = ev.get("title")

                    if title:
                        clean_title = re.sub(r"^[π\s]*[⠋-⠿]\s*", "", title).strip()
                        if clean_title == last_title:
                            continue
                        last_title = clean_title

                        if redact.should_ignore_window(clean_title, "thinkterm"):
                            continue

                        now_ts = datetime.now(timezone.utc).timestamp()
                        pane_id = ev.get("pane_id", "")
                        events.append(make_event(
                            "thinkterm", now_ts, f"title|{pane_id}|{clean_title}",
                            app="com.roversx.thinkterm",
                            title=redact.redact_text(clean_title[:200]),
                            meta={"event_type": ev_type, "pane_id": pane_id}
                        ))
                    elif ev_type in ("pane_created", "pane_closed", "agent_status"):
                        now_ts = datetime.now(timezone.utc).timestamp()
                        events.append(make_event(
                            "thinkterm", now_ts, f"event|{ev_type}|{now_ts}",
                            app="com.roversx.thinkterm",
                            title=ev_type,
                            meta=ev
                        ))
            state["thinkterm/offset"] = new_offset
            state["thinkterm/last_title"] = last_title
        except Exception as e:
            log(f"thinkterm log read error: {e}")

    try:
        out = subprocess.run(["thinkterm", "cli", "agent", "list", "--json"],
                             capture_output=True, text=True, timeout=2)
        if out.returncode == 0 and out.stdout.strip():
            agents = json.loads(out.stdout)
            now_ts = datetime.now(timezone.utc).timestamp()
            for ag in agents:
                if ag.get("state") == "working":
                    events.append(make_event(
                        "thinkterm", now_ts, f"agent|{ag.get('pane_id')}|{ag.get('agent')}",
                        app="com.roversx.thinkterm",
                        title=f"Agent working: {ag.get('agent')} ({ag.get('title', '')[:100]})",
                        meta={"pane_id": ag.get("pane_id"), "agent": ag.get("agent"),
                              "workspace": ag.get("workspace"), "state": ag.get("state")}
                    ))
    except Exception:
        pass

    return events

# --- transport ------------------------------------------------------

def send_local(inbox: Path) -> int:
    """Tryb lokalny: przenosi pliki z outboxu do inboxu ingestu na tej maszynie."""
    moved = 0
    for src in sorted(OUTBOX.glob("*/*.jsonl")):
        dst = inbox / src.parent.name / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.replace(dst)
        moved += 1
    log(f"send: lokalnie przeniesiono {moved} plików do {inbox}")
    return 0


def send() -> int:
    if not OUTBOX.exists() or not any(OUTBOX.iterdir()):
        return 0
    local_inbox = os.environ.get("ACTIVITY_INBOX")
    if local_inbox:
        return send_local(Path(local_inbox))
    try:
        out = subprocess.run(
            ["ssh", VPS_HOST, "df", "--output=avail", "/home/ubuntu"],
            capture_output=True, text=True, timeout=30)
        avail_kb = int(out.stdout.strip().splitlines()[-1])
    except (subprocess.SubprocessError, ValueError, IndexError):
        log("send: nie udało się sprawdzić miejsca na VPS — pomijam")
        return 0
    if avail_kb < DISK_GUARD_KB:
        log(f"DISK_GUARD: {avail_kb} kB wolnych na VPS (<{DISK_GUARD_KB}); "
            "dane czekają w outbox")
        return 0
    r = subprocess.run(
        ["rsync", "-az", "--remove-source-files",
         str(OUTBOX) + "/", f"{VPS_HOST}:{VPS_INBOX}"],
        timeout=600)
    log(f"send: rsync exit={r.returncode}")
    return r.returncode


# --- main -----------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill-days", type=float, default=None)
    ap.add_argument("--no-send", action="store_true")
    ap.add_argument("--send-only", action="store_true")
    args = ap.parse_args()

    OUTBOX.mkdir(parents=True, exist_ok=True)
    if not args.send_only:
        state = load_state()
        def safe(name, fn, *args):
            try:
                return fn(*args)
            except Exception as e:
                log(f"{name} collection failed: {e}")
                return []

        chrome_ev = safe("chrome", collect_chromium, "chrome", CHROME_DIR, CHROME_PROFILES, state, args.backfill_days)
        brave_ev = safe("brave", collect_chromium, "brave", BRAVE_DIR, BRAVE_PROFILES, state, args.backfill_days)
        safari_ev = safe("safari", collect_safari, state, args.backfill_days)
        chromium = chrome_ev + brave_ev + safari_ev

        groups = {
            "app": safe("app", collect_app, state, args.backfill_days),
            "web": [e for e in chromium if e["source"] == "web"],
            "search": [e for e in chromium if e["source"] == "search"],
            "shell": safe("shell", collect_shell, state, args.backfill_days),
            "omp": safe("omp", collect_omp, state, args.backfill_days),
            "screen": safe("screen", collect_screen, state, args.backfill_days),
            "thinkterm": safe("thinkterm", collect_thinkterm, state, args.backfill_days),
        }
        for source, events in groups.items():
            write_events(source, events)
        save_state(state)
    if not args.no_send:
        return send()
    return 0


if __name__ == "__main__":
    sys.exit(main())
