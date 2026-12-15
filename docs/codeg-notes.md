# Codeg — środowisko, kontrakty i granice zaufania (notatka badawcza)

**Data:** 2026-12-09
**Zakres:** 12 dokumentów w `docs/` repo Codeg (README.md + cli.md, proxy-auth, srn-web-sign-in,
url-scheme, workspace-search-design, plan naprawczy #1166/#1168, karty agentów MiniMax/ZCode,
Telegram topic mode, macOS signing, CLIENT-PRIVACY) oraz 58 angielskich stron `docs.codeg.app`
(sitemap; duplikaty `/zh/` i obrazki pominięte). Tłumaczenia README (9 języków) to ten sam tekst —
bez osobnych ustaleń. Era dokumentacji: **0.50–0.54**.
**Status:** zweryfikowane względem źródeł; ustalenia zapisane też w Hindsight
(bank `codeg-docs`, dokument `codeg/environment-notes`).

---

## 1. Czym Codeg jest

**Wieloagentowy workspace do kodowania** — nie agent i nie model. Aplikacja desktopowa
(Tauri 2 + Next.js/React, eksport statyczny) i `codeg-server` to **jeden rdzeń Rust (`codeg_lib`)**
i jeden frontend, różniące się transportem: Tauri IPC vs HTTP + WebSocket. Z jednego Cargo
workspace powstaje **pięć binariów**:

| Binarny | Rola |
|---|---|
| `codeg` | desktop |
| `codeg-server` | serwer HTTP + WebSocket |
| `codeg-cli` | automatyzacja istniejącej instancji |
| `codeg-mcp` | kompan do delegacji (`delegate_to_agent`) i narzędzi w rozmowie |
| `codeg-computer-helper` | computer use (**brak w obrazie Docker**) |

Codeg **nie reimplementuje agentów — steruje ich prawdziwymi CLI przez ACP (Agent Client
Protocol)**, jako klient protokołu. Wbudowanych 20 agentów; Codeg zarządza instalacją 17
(npm/npx, pobierany binarny albo własny installer); Kiro CLI, TRAE CLI i MiniMax Code instaluje
użytkownik sam. Dowolny inny agent ACP rejestruje się z publicznego rejestru lub wklejając
distribution JSON — dostaje ten sam picker, preflight, historię, wyszukiwanie i delegację.

## 2. Model działania i główne powierzchnie

| Warstwa | Co robi |
|---|---|
| **Rozmowy** | Jeden bogaty UI dla wszystkich agentów: karty narzędzi, live diffy, pytania, plany, fork & steer, rewind, praca w tle, pierścień kontekstu, zużycie tokenów. Model wybierany **per rozmowa** (od 0.48), nie per folder. |
| **Asystenci** | Osobiste asystenty z katalogami roboczymi pod git (`personal-agent/`), personą, regułami i pamięcią; własny agent roboczy, własne boty kanałów, standing instructions. |
| **Delegacja** | Lead dostaje `delegate_to_agent` przez `codeg-mcp`; sub-agent startuje **na zimno** (widzi tylko tekst zadania), hand-off nie blokuje → możliwy fan-out. Domyślna głębokość 1, maks. 8. Wzorce: fan-out, relay, second opinion, panel, specialist, split surface, sub-teams. |
| **To-do / work tasks** | Każde zadanie w **osobnym git worktree**; review z diffem i listą plików, powrót do agenta, auto-merge lub ręczny merge. Bramka auto-merge robi preflight (merge bazy do worktree'a): konflikt = czerwono i blokada, zielono = zezwolenie; preflight ważny tylko dla konkretnego stanu bazy. |
| **Automatyzacje** | Zapisany composer + cron (5 pól) albo „manual only"; akcja **Launch session** albo **Enqueue task**. Jedno uruchomienie na automatyzację; spóźnione = `Skipped`. Czeka na pracę w tle do godziny. |
| **Kanały czatu** | Telegram, Lark/Feishu, WeChat (przez iLink). Stan folder/agent/sesja **per członek czatu**. Telegram topic mode: `/task` w General tworzy temat, w ręcznym temacie wiąże sesję; zwykły tekst w General ignorowany. |
| **Repository** | GitHub/GitLab/Gitea/Forgejo: issues, PR-y, checki, merge; import do to-do. Tokeny git w keyringu OS. |
| **Harness** | Skille per agent, MCP (rejestr + skan lokalny + przypisania), project boot, **rozszerzenia** (eksperymentalne, 0.54): deklaratywne lub z kodem (proces, panele iframe, MCP, agenci, narzędzia), backendowe, z odciskiem zgody na uprawnienia + bajty paczki; oficjalne centrum SRN wymaga zatwierdzenia dokładnej rewizji. |
| **Deep linki** | `codeg://session/<id>`, `codeg://workspace?...`, `codeg://harness/install?ref=...`, `codeg://open`. Linki harness **otwierają, nigdy nie instalują**. W trybie serwera/przeglądarki schematu nie ma — używa się `/workspace?...`. |

## 3. `codeg-cli` — kontrakt automatyzacyjny

CLI nie jest osobnym runtime'em: uruchamia prompt w **już działającym** Codeg i zostawia
normalną rozmowę z oznaczeniem terminala.

- **Komendy:** `[run] | agents | agents install SLUG | assistants | status | open | result |
  cancel | automations [list|run ID]`.
- **Wybór instancji — pierwsze trafienie, bez fallbacku:** `--url` + token → `--data-dir` →
  `CODEG_CLI_ENDPOINT_FILE` → `CODEG_URL` + `CODEG_TOKEN` → `CODEG_DATA_DIR` → katalogi domyślne.
  Stany: `ready|stale|unreachable|unverified|access_denied|incompatible`.
- **Uruchomienie:** prompt albo `-` ze stdin (limit 10 MiB), `-w`, `-a` (wielokrotne),
  `--max-parallel 4`, model/effort/mode, `-c`, `--output-format text|json|stream-json`,
  `--output-schema`, `--timeout`, `--detach`, `--worktree[=NAME]` (branch `cli/NAME`,
  git ≥ 2.33), `--standalone` (prywatny serwer tymczasowy do CI).
- **Uprawnienia:** `deny` (domyślnie), `reads`, `allow`, `fail`, `wait`; odpowiedzi jednorazowe,
  „always" nie jest zapisywane; zagnieżdżone runy mają maks. jeden poziom i **nie mogą rozszerzyć
  polityki rodzica**.
- **Wynik:** obiekt zgodny z Claude Code (`jq '.result'`); w trybach JSON na stdout tylko JSON.
  `--output-schema` wymaga korzenia `type: object`, ≤ 64 KiB, drafty 2020-12/2019-09/7/6/4,
  używa `submit_result`, maks. 5 odmów.
- **Kody wyjścia (append-only):** `0` sukces, `1` błąd wykonania, `2` błąd użycia, `3` timeout,
  `4` runtime niedostępny / access denied / niekompatybilny, `5` wymagane uprawnienie,
  `6` nadal działa, `7` wyczerpane próby structured output, `130` SIGINT, `143` SIGTERM.
- **Bezpieczeństwo kanału:** bind tylko loopback, akceptowany `Host: 127.0.0.1|localhost`,
  **klucz jednorazowy na launch** w `<data dir>/cli/endpoint-<pid>.json` (katalog 0700, plik 0600),
  dowód klucza przed wysłaniem. `--url` dostaje dokładnie prawa tokena webowego. Utrata serwera
  ~30 s → exit 4.

## 4. Bezpieczeństwo — gdzie naprawdę jest granica

- **Domyślnie jeden token = cała instancja.** `CODEG_TOKEN` (albo wygenerowany i wypisany
  w logach). To nie jest system wieloużytkownikowy: token holders, operator i **agenci** mogą
  sięgnąć po wszystko, co serwer widzi.
- **`CODEG_AUTH=proxy-jwt`** (+ `CODEG_PROXY_AUTH_HEADER`, `_JWKS_URL`, `_ISSUER`, `_AUDIENCE`):
  tylko RS256/ES256, fail-closed, odrzucanie cross-origin przez `Sec-Fetch-Site`/`Origin`
  (SameSite jest site-, nie origin-scoped), WebSocket zawsze po `Origin`. Działa z Cloudflare
  Access; remote workspace może dokładać własne nagłówki.
- **SRN sign-in** (`CODEG_PUBLIC_URL`, `CODEG_SRN_CLIENT_ID`, `CODEG_SRN_CLIENT_SECRET_FILE`)
  to **tożsamość, nie autoryzacja**: wymaga HTTPS, wyłącznego hostname'a, root path i portu 443;
  callback `/auth/srn/callback` (nie logować query); cookies/stany jako SHA-256, tokeny
  AES-256-GCM; klucz `srn-web.key` 0600 **poza backupem**; sesje 30 dni bezczynności.
  **Nie zastępuje `CODEG_TOKEN` i nie separuje użytkowników.**
- **Dane uwierzytelniające agentów:** klucze wpisane w UI (Custom Endpoint, Model Providers)
  leżą w lokalnej bazie **bez szyfrowania at-rest** — maskowanie jest kosmetyczne. Tokeny
  git/czatów w keyringu OS, a na serwerze w `tokens.json`.
- **Computer use** wyłączone, dopóki nie ustawisz `CODEG_COMPUTER_USE=1`; wtedy każdy z tokenem
  może udostępnić okna maszyny agentom. **Tunel przeglądarki** domyślnie sięga wszystkiego, co
  osiąga serwer (`CODEG_BROWSER_TUNNEL=private|off` zawęża).
- **Izolacja agenta:** `CODEG_ACP_HOST_TOOLS=agent` zabiera Codegowi narzędzia plików/terminala
  i delegację — agent działa wtedy w swoim sandboxie.

## 5. Operacyjne „must know"

- **Docker:** `ghcr.io/spacering-net/codeg:latest`, port **3080**, wolumen **`/data`**, w środku
  web UI, git, ssh i supervisor PID 1. Obraz nie zawiera `codeg-computer-helper`.
  Multi-arch amd64+arm64; `:latest` tylko dla stabilnych.
- **Katalogi danych:** desktop `app.codeg`, serwer `codeg` (platformowy katalog danych;
  `CODEG_DATA_DIR`). Skille: `~/.codeg/skills` pod `CODEG_HOME` — **poza** katalogiem danych.
  `codeg.db` to praktycznie cały stan.
- **Upgrade'y jednokierunkowe:** przed aktualizacją z 0.50.0 lub starszej zatrzymaj serwer
  i skopiuj **cały** katalog danych; rollback wymaga przywrócenia danych sprzed migracji.
  Supervisor (`--supervise`) cofa build, który nie wstanie w 30 s. W Dockerze self-upgrade
  znika przy odtworzeniu kontenera.
- **Limity i tuning:** upload 20 MiB/plik; `CODEG_ACP_IDLE_TIMEOUT_SECS=180`, handshake 60 s,
  keepalive pracy w tle 3600 s; logi 30 plików × 512 MB; port bridge 3081–3090 albo wildcard
  `CODEG_BRIDGE_HOST_PATTERN`.
- **Wyszukiwanie:** renderer nigdy nie enumeruje; discovery zawężone do zapytania, ≤ 200 wyników.
  Wspólny `IndexService`, LRU 8 korzeni, permits 2/4/2, budżet 128 MiB, builder 192 MiB na
  2 workery, quota 2 GiB, TTL 5 min + backstop 30 min, snapshoty w unlinked tempfile.
  To celowo „bounded" system, nie pełny indeks.

## 6. Niespójności i ukryte założenia (obserwowane)

1. **`docs/` w repo to nie cała dokumentacja.** Mieszanka: podręczniki użytkownika, release
   engineering, wewnętrzne notatki projektowe (plan #1166/#1168 po chińsku), privacy klienta iOS.
   Brak architecture/getting-started/guide — te tylko na `docs.codeg.app`. Czytanie samego `docs/`
   **nie uczy produktu**.
2. **Dryf wersji:** `docs/agents/zcode.md` mówi o bridge'u `0.109.1`, strona site — `0.105.0`
   od 0.52.0. Pin wersji jest częścią łańcucha dostaw, więc to nie kosmetyka.
3. **„Ten sam interfejs" ≠ „te same możliwości".** Modele, tryby, effort i logowanie pochodzą
   od agenta; OpenClaw odrzuca MCP po ACP, Pi nie ma MCP, Cline nie podłącza wstrzykniętych
   serwerów, ZCode bierze tylko stdio, a OpenCode 2/Codex/DeepSeek/Kiro/TRAE/Command Code
   nie biorą SSE. Część agentów nie ma fork/importu.
4. **Auto-merge opiera się na snapshotcie.** Zielony preflight to dowód dla konkretnego stanu
   bazy; przesunięcie bazy unieważnia go (stale). Ta sama klasa błędów co #1166 (nieświeże
   `files_changed`) — statystyki zadania są migawką, nie inwariantem.
5. **Worktree izoluje zadanie, nie sub-agentów.** Delegacja domyślnie dzieli folder leada;
   dwa workery edytujące ten sam plik „walczą" i nie wiedzą o sobie. Izolacja per worker
   to decyzja użytkownika, nie domyślna.
6. **„Local-first" ≠ prywatne wobec operatora/tokena/agentów.** SRN wprost mówi, że kto może
   uruchomić kod na instancji — w tym agenci — może sięgnąć po zapisane tokeny.
7. **Brak polskiej wersji README** (9 tłumaczeń, `README.pl.md` → 404) i brak strony „docs PL".

## 7. Kierunki badawcze (na bazie naukowej, nie marketingowej)

1. **Capability-aware routing i testy konformansu ACP.** Skoro „identyczna powierzchnia" ukrywa
   asymetrię (MCP, fork, effort, import), zbudować **macierz zdolności + testy konformansu**
   i sprawdzić, czy metadane zdolności przewidują sukces zadania lepiej niż benchmarki modeli.
   Pytanie falsyfikowalne: *czy routing według zweryfikowanych zdolności podnosi odsetek
   ukończonych zadań przy tym samym budżecie tokenów?* (związek z H2/H5 w activity-lab:
   czekanie na agentów i tarcie konfiguracyjne).
2. **Ekonomia zimnego startu delegacji.** Sub-agent widzi tylko brief — to problem **kompresji
   i przepustowości informacyjnej**. Zmierzyć narzut tokenowy briefu vs. zysk z równoległości
   i wyznaczyć próg opłacalności. Pytanie: *przy jakim rozmiarze zadania fan-out przestaje
   wygrywać z sekwencyjnym leadem?*
3. **Zaufanie do unattended merge.** Preflight to dowód migawkowy; sformalizować bramkę merge
   jako **pin base commit + re-ewaluacja przy zmianie bazy** i zmierzyć, jaka część auto-merge'y
   zmieniłaby werdykt po N commitach. Bezpośrednie połączenie bezpieczeństwa, systemów
   rozproszonych i inżynierii oprogramowania.
4. **Sandbox rozszerzeń i agentów jako granica capability.** Porównać model zgody (fingerprint
   uprawnień + bajtów) z klasycznym capability-based sandboxingiem; zaprojektować pomiar
   **containment**: co extension/agent osiągnie bez zgody, także przez iframe i MCP. Pytanie:
   *czy da się utrzymać użyteczność paneli przy zerowym dostępie do nieprzyznanych zdolności?*
5. **Uwaga człowieka przy N agentach (HCI/CSCW).** UI pokazuje `N running`, `awaiting approval`
   i karty delegacji. Badać **time-to-detect** zablokowanego workera i koszt przełączania
   kontekstu przy równoległych approvalach; zaproponować metrykę „supervision load". Pytanie:
   *czy kolejka approvali per sub-agent zwiększa ryzyko przeoczenia blokady w porównaniu
   z jednym zbiorem?* (związek z H1/H2 w activity-lab).
6. **Wyszukiwanie ograniczone zasobami jako case study.** Query-scoped discovery + LRU +
   permits + TTL to alternatywa dla pełnego indeksu. Pytanie: *jaki jest realny trade-off
   świeżości i latency na monorepo w porównaniu z pełnym indeksem przy tych samych 128 MiB?*
7. **Interoperacyjność sesji i provenance.** „Przekaż sesję innemu agentowi" zderza się
   z natywnymi formatami (JSONL, SQLite, JSON). Zdefiniować kanoniczny trace, replay i utratę
   informacji przy konwersji; zmierzyć, co ginie między agentami.

## 8. Hindsight

Skondensowana wersja powyższego (z dokładnymi nazwami zmiennych, ścieżek i wartości) jest
w Hindsight: bank **`codeg-docs`** (utworzony 2026-12-09), dokument `codeg/environment-notes`
(`codeg-environment-notes.md`, tagi: `codeg`, `docs`, `architecture`, `security`, `cli`,
`agents`). Weryfikacja: `search_knowledge_bank` zwrócił właściwe fragmenty (m.in. kontrakt CLI
i kody wyjścia).
