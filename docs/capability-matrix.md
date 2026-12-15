# Macierz możliwości (etap 0, 2026-11-21)

| źródło | maszyna | test | wynik | uwagi |
|---|---|---|---|---|
| knowledgeC.db `/app/usage` | Mac (ThinkTerm) | odczyt 1 najnowszego wiersza (kopia do mktemp) | PASS | `com.roversx.thinkterm`, zdarzenia od 2026-10-24; epoka 2001 (+978307200) potwierdzona |
| Chrome `Default`, `Profile 1/2/3/4/6` | Mac (ThinkTerm) | najnowszy `visits JOIN urls` + `keyword_search_terms` (kopia) | PASS | zapytanie wymaga kwalifikacji `urls.url` (dwie tabele mają `url`); `visit_time/1e6 − 11644473600` potwierdzone |
| Brave `Default` | Mac (ThinkTerm) | najnowszy visit (kopia) | PASS | ostatnia wizyta 2026-11-19 |
| thinkterm `cli events --json` | Mac | próbka 120 s → docs/samples/ | PASS | 3135 zdarzeń; typy: `window_title_changed` (window_id, title), `title_changed` (pane_id, title), `foreground_program` (pane_id, executable, runs), `agent_status` (pane_id, agent, state). Status `idle` zaobserwowany = agent czeka na użytkownika; spinner `⠧` w tytule wskazuje pracę agenta |
| Firefox | Mac | aktywność | SKIP | nieaktywny od 2026-09 — pomijamy zgodnie z planem |
| `~/.zsh_history` | Mac (ThinkTerm) | format wpisów | PASS | `: <epoch>:<dur>;<cmd>`, kontynuacje `\` obecne; 3058 wpisów |
| `~/.omp/agent/sessions` | Mac (ThinkTerm) | obecność sesji 30 dni | PASS | 794 pliki .jsonl z 30 dni |
| thinkterm `cli events --json` | Mac | próbka 120 s → docs/samples/ | PENDING | patrz niżej po zakończeniu próbki |
| launchd (bez ThinkTerm) | Mac | jednorazowy agent czyta knowledgeC + Safari | **FAIL** | `PermissionError: Operation not permitted` — python3 (`/Users/olaf/.local/share/uv/python/cpython-3.13.11-macos-aarch64-none/bin/python3.13`) nie ma Full Disk Access. Decyzja: ręczny krok Olafa (FDA dla tej binarki) w etapie 3; fallback: Hammerspoon `hs.timer.doEvery` + `hs.task` z FDA dla Hammerspoon |
| OmniRoute chat | VPS | `127.0.0.1:20128/v1/chat/completions`, `agy/gemini-3.5-flash-lite` | PASS | „Pong", ~0.5 s; `usage.estimated=true` → logujemy jako estimated |
| OmniRoute embeddings | VPS | `github/text-embedding-3-small` | PASS | 1536 wymiarów potwierdzone, ~0.9 s |
| OmniRoute rerank | VPS | `/v1/rerank`, `rerank-all` | PASS | sensowne score'y, ~0.8 s |
| OmniRoute search | VPS | `/v1/search` bez pola `provider` | PASS | provider `parallel-search`, ~0.5 s |
| `systemd-analyze calendar "*-*-* 22:30:00 Europe/Warsaw"` | VPS | normalizacja OnCalendar ze strefą | PASS | strefy w OnCalendar obsługiwane — contingency przeliczania na UTC **zbędny** |
| `sudo -n true` | VPS | unity systemowe | PASS | SUDO_OK — unit systemowe możliwe |
| dysk VPS | VPS | `df /home/ubuntu` | WARN | 7.3 GB wolnego (91% zajęte) — guard 3 GB przed rsync aktywny; propozycja `docker builder prune` dla Olafa (nie wykonujemy sami) |
| python + FTS5 | VPS | `CREATE VIRTUAL TABLE USING fts5` | PASS | python3 3.46.1 / sqlite 3.46.1; brak binarki `sqlite3`; uv w `/home/ubuntu/.local/bin/uv` (0.13.7) — w unitach systemd używamy ścieżki bezwzględnej |

## Pola próbki thinkterm (120 s, 3135 zdarzeń)

- `title_changed`: `{type, pane_id, title}` — tytuł panelu; spinner (np. `⠧`) wskazuje pracującego agenta.
- `window_title_changed`: `{type, window_id, title}` — tytuł okna.
- `foreground_program`: `{type, pane_id, executable, runs}` — program na pierwszym planie (tu: `omp`).
- `agent_status`: `{type, pane_id, agent, state}` — `state: "idle"` = agent czeka na użytkownika (źródło `agent_wait_minutes`); inne stany (np. `running`) do potwierdzenia po dłuższym zbiorze.

Mapowanie w eksporcie: `title_changed`/`window_title_changed` → `title`, `agent_status` → `meta.agent_status`, `app`="ThinkTerm".
