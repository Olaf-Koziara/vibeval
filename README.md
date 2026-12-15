# Activity-Lab

Lokalny system analizy pracy przy komputerze: zbiera zdarzenia z Maca,
liczy metryki produktywności, generuje raporty, poranne briefy i prowadzi
pętlę badawczą nad hipotezami dotyczącymi pracy z agentami (`omp`).

Dane osobiste zostają na Macu. Wyjątek: teksty wysyłane do embeddingów, rerankingu,
LLM i `al discover` idą przez OmniRoute do dostawców modeli. Redakcja działa przed wysyłką (patrz [Prywatność](#prywatność-i-redakcja)).

## Spis treści

- [Architektura](#architektura)
- [Przepływ danych](#przepływ-danych)
- [Kontrakt zdarzenia](#kontrakt-zdarzenia)
- [Model danych (SQLite)](#model-danych-sqlite)
- [Komponenty](#komponenty)
- [Wyszukiwanie hybrydowe](#wyszukiwanie-hybrydowe)
- [LLM i budżet tokenów](#llm-i-budżet-tokenów)
- [Metryki i bramka badawcza](#metryki-i-bramka-badawcza)
- [Prywatność i redakcja](#prywatność-i-redakcja)
- [Instalacja i uruchomienie](#instalacja-i-uruchomienie)
- [CLI `al`](#cli-al)
- [Harmonogram (launchd)](#harmonogram-launchd)
- [Konfiguracja (zmienne środowiskowe)](#konfiguracja-zmienne-środowiskowe)
- [Struktura katalogów](#struktura-katalogów)
- [Testy](#testy)
- [Dokumentacja pomocnicza](#dokumentacja-pomocnicza)

## Architektura

Całość działa na Macu. VPS pełni już tylko rolę bramki do modeli (OmniRoute).

```
┌───────────────────────────── MAC (launchd) ─────────────────────────────┐
│ exporter.py (co 5 min) ── redact.py ──► outbox ──► inbox/*/*.jsonl      │
│   knowledgeC, Chrome/Brave/Safari, zsh, sesje omp, screenpipe, ThinkTerm│
│                                   │ ingest (co 5 min)                   │
│                                   ▼                                     │
│                      activity.db (SQLite + FTS5)                        │
│                events · chunks · llm_calls · feedback                   │
│        ├─► digest (co godz., :10)   ├─► report (22:00)                  │
│        ├─► research (22:30)         └─► brief (08:30)                   │
└──────────────────────────────────┬──────────────────────────────────────┘
                                   │ HTTPS + klucz
                                   ▼
        OmniRoute https://92.5.61.12.sslip.io/v1 (VPS)
        chat · embeddings · rerank · search
```

Konfiguracja: `~/.config/activity-lab/env` (chmod 600, poza repo). Uruchamianie
modułów: `mac/run.sh <moduł>`; eksporter: `mac/run_exporter.sh`.
Dane: `~/.local/share/activity-lab/` (`db/`, `inbox/`, `archive/`, `reports/`, `logs/`).

## Przepływ danych

1. **Eksport.** `exporter.py` czyta źródła inkrementalnie, zapisuje zdarzenia do
   `outbox/<source>/<ts>.jsonl` (zapis atomowy, kursor po rename), a następnie
   przenosi pliki do lokalnego inboxu (`ACTIVITY_INBOX`). Bez tej zmiennej wraca
   do trybu zdalnego: rsync na VPS z guardem miejsca.
2. **Ingest.** `al ingest` (timer co 5 min) parsuje pliki JSONL,
   przypisuje kategorię z `categories.yaml`, wstawia rekordy przez
   `INSERT OR IGNORE` i kompresuje przetworzone pliki do
   `archive/YYYY-MM-DD/*.jsonl.gz`. Linie nieparsowalne trafiają do
   `archive/rejected/`.
3. **Digesty godzinne.** `digest.py` tworzy podsumowania godzin z aktywnością
   (≥5 zdarzeń). Wynik trafia do `chunks` z `kind='digest'` i wektorem cech.
4. **Raport dzienny (22:00).** `al report --save` liczy metryki z `metrics.md`,
   prosi LLM o syntezę, a `verify.py` sprawdza wynik względem bazy.
5. **Research (22:30).** `al research --save` ocenia hipotezy H1–H5 i aktualizuje
   `research-state.yaml`, `research-log.md`, `findings.md`.
6. **Brief (rano).** `al brief` składa agendę dnia z wczorajszej pracy i stanu
   hipotez. Na Macu zapisywany do `~/.activity-lab/brief.md` (`morning_brief.sh`).

## Kontrakt zdarzenia

Zamrożony format JSONL, wspólny dla eksportera i ingestu (`docs/contract.md`):

```json
{
  "id": "sha1(source|ts_start|key)",
  "source": "screen|app|web|search|shell|omp|thinkterm",
  "ts_start": "ISO8601 UTC",
  "ts_end": "ISO8601 UTC|null",
  "app": "str|null",
  "title": "str|null",
  "url": "str|null",
  "text": "str|null (≤4000 znaków)",
  "meta": {}
}
```

- `id` jest deterministyczny, więc ponowny import tego samego pliku nie tworzy duplikatów.
- `key` zależy od źródła: URL + czas wizyty (web), bundle + start (app),
  epoka wpisu (shell), ścieżka sesji (omp), id zdarzenia (thinkterm),
  term + czas wizyty (search).
- Treść transkryptów traktowana jest jako dane, nigdy jako instrukcje.

## Model danych (SQLite)

Baza: `ACTIVITY_DB` (domyślnie `/home/ubuntu/activity-lab-data/activity.db`),
schemat tworzony idempotentnie w `store.py`.

| Tabela | Zawartość | Indeksy / FTS |
|---|---|---|
| `events` | zdarzenia zgodne z kontraktem + `category` | `ts_start`, `(source, ts_start)`, `category`; `events_fts` (FTS5) |
| `chunks` | digesty godzinne, podsumowania dzienne/tygodniowe, wektory `float32` | `(kind, ts)`; `chunks_fts` (FTS5) |
| `llm_calls` | każde wywołanie LLM: cel, model, tokeny | `ts` |
| `feedback` | korekty użytkownika dla raportów i kategorii | `ts` |

Stan przy migracji na Maca: ~37,3 tys. zdarzeń (24.10–04.12.2026).

## Komponenty

| Moduł | Rola |
|---|---|
| `mac/exporter.py` | Kolektor na Macu (stdlib only), kursory, outbox, rsync |
| `mac/redact.py` | Redakcja sekretów, ignorowanie okien, tryb incognito, hosty bankowe |
| `mac/install.sh`, `mac/plists/*` | Instalacja launchd: exporter, screenpipe, ThinkTerm, brief |
| `src/activity_lab/categories.yaml` | Deterministyczna klasyfikacja zdarzeń (`category`) |
| `ingest.py` | Inbox → `events`, archiwizacja, odrzucone linie |
| `store.py` | Połączenie SQLite, schemat, FTS5 |
| `search.py` | Wyszukiwanie hybrydowe: FTS5 + wektory + RRF + rerank |
| `digest.py` | Godzinne podsumowania z bramką aktywności |
| `report.py` | Metryki dzienne/tygodniowe, bramka 7 dni, synteza LLM |
| `verify.py` | Obrona przed halucynacjami: aplikacje, domeny, liczby z raportu muszą istnieć w bazie |
| `brief.py` | Poranny brief |
| `research.py` | Ocena hipotez H1–H5, wyszukiwanie innowacji w sieci (`discover`) |
| `feedback.py` | Pętla zwrotna: zapis korekt, nadpisania kategorii |
| `llm.py` | Klient OmniRoute z logowaniem i budżetem tokenów |
| `cli.py` | Punkt wejścia `al` |

## Wyszukiwanie hybrydowe

Implementacja w `search.py`:

1. Leksykalne FTS5 po `events_fts` i `chunks_fts`.
2. Wektorowe po `chunks` (embeddingi `float32`, model `hcnsec/Qwen3-Embedding-8B`, 2048 wymiarów).
3. Fuzja rankingów: Reciprocal Rank Fusion, k=60.
4. Rerank kandydatów przez `/v1/rerank` (model `rerank-all`).
5. Degradacja: przy braku połączenia z API wynik zwracany jest z samego FTS5/RRF.

Filtry: `--source`, `--since`, `--until`, `--limit`, `--no-rerank`.

## LLM i budżet tokenów

- Gateway: OmniRoute pod `OMNI_BASE` (domyślnie `http://127.0.0.1:20128/v1`).
- Model główny: `agy/gemini-3.5-flash-lite` (`CHAT_MODEL`), fallback: `agy/gemini-3.1-flash-lite` (`CHAT_FALLBACK`).
- Każde wywołanie jest zapisywane w `llm_calls`. Odpowiedzi bez pełnego usage są oznaczane jako `estimated`.
- Dzienny budżet: `DAILY_TOKEN_LIMIT` (domyślnie 200 000 tokenów, liczony po dacie UTC).
  Po przekroczeniu rzucany jest `BudgetExceededError`, a `al budget` pokazuje zużycie.
- `llm.py` ładuje `.env` z katalogu projektu, jeśli `OMNI_KEY` nie jest w środowisku.

## Metryki i bramka badawcza

Definicje są zamrożone w `docs/metrics.md`. Zmiana definicji wymaga nowego
commita z uzasadnieniem w `research-log.md`. Najważniejsze:

- **`active_minutes`**: minuty z ≥1 zdarzeniem ze źródeł `screen`, `app`, `shell`, `thinkterm`. Przerwa >5 min to idle.
- **`switches_per_hour`**: zmiany `app` między zdarzeniami `screen`/`app`, podzielone przez aktywne godziny.

Hipotezy (`research-state.yaml`), wszystkie EXPLORATORY:

| ID | Hipoteza | Metryki |
|---|---|---|
| H1 | Przełączanie kontekstu skraca bloki głębokiej pracy | `switches_per_hour`, `deep_blocks` |
| H2 | Czekanie na agentów to zagospodarowywalny czas | `agent_wait_minutes`, `active_minutes` |
| H3 | Pętle wyszukiwania wskazują braki w wiedzy/narzędziach | `search_loops`, `category_share` |
| H4 | Powtarzalne polecenia to kandydaci do automatyzacji | `repeat_commands` |
| H5 | Tarcie w sesjach `omp` wynika częściej z konfiguracji niż z zadania | `omp_friction`, `category_share` |

Ostateczna konkluzja statystyczna wymaga bramki: ≥7 dni z `active_minutes ≥ 60`.
Dotychczasowe wnioski są wstępne, a `findings.md` opisuje je jako obserwacje.

Dodatkowo `research.py` prowadzi ciągły research innowacji (`al discover`):
OmniRoute `/v1/search`, web search i GitHub, bez opóźnienia bramką 7 dni.

## Wybór modelu embeddingów

Przetestowano wszystkie kandydaty widoczne dla klucza w OmniRoute. Większość
dostawców jest niedostępna (brak kredytów, wygasłe połączenie, plan bez
embeddingów, model wycofany). Działały: Cloudflare (`bge-*`), `mixedbread`,
`inferb`, `ovem`, `hcnsec`. Test PL/EN na 5 zapytaniach i 6 dokumentach
(top-1 i margines względem najlepszego błędnego dokumentu):

| Model | Wymiary | top-1 | Uwagi |
|---|---|---|---|
| `hcnsec/Qwen3-Embedding-8B` | 2048 | 5/5 | wybrany, najlepsze marginesy, ~2 s |
| `cloudflare-ai/@cf/baai/bge-m3` | 1024 | 4/5 | szybki (~0,5 s), słabszy na zapytaniu o spotkaniu |
| `ovem/Qwen3-Embedding-8B` | 4096 | 4/5 | |
| `mixedbread/.../mxbai-embed-large-v1` | 1024 | 4/5 | zwykle EN |

Próba jest mała, więc to wybór orientacyjny. Zmiana modelu wymaga ponownego
policzenia wektorów w `chunks` (inna liczba wymiarów daje podobieństwo 0).
Awaryjny zamiennik: `cloudflare-ai/@cf/baai/bge-m3`.

## Prywatność i redakcja

Redakcja odbywa się na Macu, zanim dane opuszczą maszynę (`mac/redact.py`):

- Wzorce sekretów (`_SECRET_PATTERNS`: klucze `sk-`, `ghp_`, `xox*`, `AKIA`, Bearer, klucze PEM, JWT, parametry `token=`/`key=`/`password=`, hasła w tekście) są zastępowane `[REDACTED]`. Ciągów o wysokiej entropii redakcja NIE sprawdza.
- Okna menedżerów haseł (KeePassXC, 1Password, Bitwarden) i tytuły prywatnych okien (incognito, private browsing, karta/okno prywatne) są ignorowane (`IGNORED_WINDOW_PATTERNS`).
- Adresy URL domen bankowych są redagowane do samego hosta (`BANK_DOMAINS`).

Zasady operacyjne:

- Nie wklejaj surowych zdarzeń ani fragmentów `activity.db` do issue, logów ani czatu.
- `.env` (`OMNI_KEY`) jest w `.gitignore`. Nie commituj go.
- `*.db`, `archive/`, `inbox/`, `reports/` są poza repo.

## Instalacja i uruchomienie

```bash
cd activity-lab
uv venv --python /opt/homebrew/bin/python3.13 .venv && uv pip install --python .venv/bin/python -e .
mkdir -p ~/.config/activity-lab ~/.local/share/activity-lab/{db,inbox,archive,reports,logs}
# ~/.config/activity-lab/env (chmod 600): OMNI_BASE, OMNI_KEY, CHAT_MODEL, CHAT_FALLBACK,
# EMBED_MODEL, RERANK_MODEL, DAILY_TOKEN_LIMIT, LLM_TIMEOUT, TZ_REPORT,
# ACTIVITY_DB, ACTIVITY_INBOX, ACTIVITY_ARCHIVE, ACTIVITY_REPORTS
mac/install.sh      # ładuje agenty launchd z mac/plists/
```

Wymagania: Python 3.13 z **Full Disk Access** (bez niego `knowledgeC.db` i
Safari zwracają `Operation not permitted`). Plisty wskazują `/opt/homebrew/bin/python3.13`;
po jego zmianie trzeba je poprawić, bo launchd zwraca wtedy `EX_CONFIG (78)` bez żadnego alarmu.

## CLI `al`

| Podkomenda | Działanie |
|---|---|
| `al status` | Rozmiar bazy, liczba zdarzeń, rozkład wg źródeł i kategorii, kolejki inbox/archive |
| `al ingest` | Przetwarza inbox do bazy i archiwizuje pliki |
| `al search "zapytanie" [--limit N] [--source S] [--since] [--until] [--no-rerank]` | Wyszukiwanie hybrydowe |
| `al report [today\|yesterday\|RRRR-MM-DD] [--save]` | Raport dzienny |
| `al report --weekly` | Raport tygodniowy (z bramką 7 dni) |
| `al brief` | Poranny brief |
| `al research [--save]` | Pętla badawcza H1–H5 |
| `al discover` | Wyszukiwanie najnowszych narzędzi i rozwiązań w sieci |
| `al feedback ...` | Zapis korekt i nadpisań kategorii |
| `al budget` | Zużycie tokenów i stan budżetu LLM |

Przykład:

```bash
mac/run.sh cli report yesterday --save
```

## Harmonogram (launchd)

| Agent | Kiedy | Polecenie |
|---|---|---|
| `exporter` | co 300 s | `mac/run_exporter.sh` |
| `ingest` | co 300 s | `mac/run.sh ingest` |
| `digest` | co godzinę, :10 | `mac/run.sh digest --hours 3` |
| `report` | 22:00 | `mac/run.sh report --save` |
| `research` | 22:30 | `mac/run.sh research` |
| `brief` | 08:30 | `mac/morning_brief.sh` |
| `screenpipe`, `thinkterm` | ciągle | kolekcja zewnętrznych źródeł |

Jednostki systemd w `deploy/` zostały po poprzednim wdrożeniu na VPS (timery tam
są wyłączone). Launchd uruchamia zaległe terminy po wybudzeniu, ale nie gwarantuje
tego po długim uśpieniu.

## Konfiguracja (zmienne środowiskowe)

| Zmienna | Domyślnie | Opis |
|---|---|---|
| `ACTIVITY_DB` | `/home/ubuntu/activity-lab-data/activity.db` (na Macu: `~/.local/share/activity-lab/db/activity.db`) | Ścieżka bazy |
| `ACTIVITY_INBOX` | `.../activity-lab-data/inbox` | Kolejka wejściowa |
| `ACTIVITY_REPORTS` | `.../activity-lab-data/reports` | Katalog raportów |
| `OMNI_BASE` | `http://127.0.0.1:20128/v1` | Gateway OmniRoute |
| `OMNI_KEY` | — | Klucz OmniRoute (wymagany) |
| `CHAT_MODEL` | `agy/gemini-3.5-flash-lite` | Model główny |
| `CHAT_FALLBACK` | `agy/gemini-3.1-flash-lite` (na Macu: `inception/mercury-3`) | Model zapasowy; 403 z „reset after” (limit dostawcy) przechodzi na fallback |
| `EMBED_MODEL` | `hcnsec/Qwen3-Embedding-8B` | Embeddingi (wybrany po teście 30 modeli, patrz niżej) |
| `RERANK_MODEL` | `rerank-all` | Rerank |
| `DAILY_TOKEN_LIMIT` | `200000` (na Macu: 300000) | Dzienny limit tokenów |

## Struktura katalogów

```
activity-lab/
├── README.md
├── pyproject.toml              # pakiet `activity-lab`, skrypt `al`, numpy>=2
├── uv.lock
├── src/activity_lab/           # logika (ingest, search, report, research, ...)
│   └── categories.yaml         # reguły kategoryzacji
├── mac/                        # eksporter, redakcja, launchd
├── deploy/                     # jednostki systemd (archiwalne, dla wdrożenia na VPS)
├── docs/
│   ├── contract.md             # kontrakt zdarzenia
│   ├── metrics.md              # zamrożone definicje metryk
│   ├── capability-matrix.md    # zweryfikowane źródła i testy
│   ├── historical-chat-analysis-feasibility.md
│   └── samples/                # próbki zdarzeń ThinkTerm
├── tests/                      # test_verify.py, test_weekly.py
├── research-state.yaml         # hipotezy i bramka (wynik pętli)
├── research-log.md             # dziennik pętli badawczej (wynik pętli)
└── findings.md                 # wnioski robocze (wynik pętli)
```

Pliki `research-*.md`, `research-state.yaml` i `findings.md` są aktualizowane
przez pętlę badawczą. Zmiany w nich pojawiają się jako `M` w `git status` i nie
są zmianami kodu.

## Testy

```bash
cd /home/ubuntu/activity-lab
.venv/bin/python -m pytest tests -q
```

- `tests/test_verify.py` (2 testy): wykrywanie zmyślonych nazw i liczb w raporcie.
- `tests/test_weekly.py` (3 testy): bramka tygodniowa i metryki tygodniowe.

## Dokumentacja pomocnicza

- `docs/contract.md`: format zdarzenia.
- `docs/metrics.md`: definicje metryk.
- `docs/capability-matrix.md`: wyniki testów źródeł (knowledgeC, Chrome, Brave, ThinkTerm, zsh, sesje omp) i OmniRoute.
- `docs/historical-chat-analysis-feasibility.md`: analiza wykonalności historycznej analizy czatów.
- `docs/codeg-notes.md`: zweryfikowany research Codeg (architektura, kontrakt `codeg-cli`, granice zaufania, kierunki badawcze).
