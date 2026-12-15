# Metryki (zablokowane przed zobaczeniem danych)

Definicje zamrożone; raporty i verify liczą wyłącznie według nich.
Zmiana definicji = nowy commit z uzasadnieniem w research-log.md.

Doba raportowa: od 00:00 do 24:00 w `TZ_REPORT` (Europe/Warsaw).
Zdarzenia z innymi źródłami niż wymienione w definicji metryki są ignorowane.

## active_minutes

Suma minut z ≥1 zdarzeniem `source IN ('screen','app','shell','thinkterm')`
w dobie raportowej. Przerwa >5 min między kolejnymi zdarzeniami (wg
`ts_start`) liczy się jako idle — nie dodaje minut. Wynik zaokrąglony
w górę do pełnych minut.

## switches_per_hour

Liczba zmian wartości `app` między kolejnymi (wg `ts_start`) zdarzeniami
`source IN ('screen','app')` w dobie, podzielona przez liczbę aktywnych
godzin (godzin z ≥1 takim zdarzeniem). Jeśli aktywnych godzin = 0 → 0.

## deep_blocks

Maksymalna liczba ciągłych bloków ≥25 min, w których wszystkie zdarzenia
`source IN ('screen','app')` mają jedną kategorię (`category`), a liczba
unikalnych wartości `app` ≤2. Bloki liczone po scaleniu przerw idle
(>5 min przerywa blok). Raportowana też suma minut w takich blokach.

## category_share

Udział procentowy minut kategorii w `active_minutes`. Minuta przypada do
kategorii ostatniego zdarzenia `source IN ('screen','app','shell','thinkterm')`
w tej minucie; `shell`→`terminal`, `thinkterm`→`agentic_coding` zawsze.
Mapowanie app/bundle-id → kategoria deterministyczne z `categories.yaml`;
tytuły przeglądarki bez dopasowania regułą → klasyfikacja LLM wsadowo
(≤200 tytułów/dzień, cache po hostname, wynik zapisywany w `events.category`).

Kategorie: `agentic_coding, terminal, research_web, communication, media,
design, other`.

## agent_wait_minutes

Suma minut w statusie „agent czeka na użytkownika" ze zdarzeń `thinkterm`
(`meta.agent_status` wg próbki z docs/samples/thinkterm-events.jsonl;
pole potwierdzone w capability-matrix.md).

## search_loops

Liczba okien 10-minutowych zawierających ≥3 zdarzenia `source='search'`,
z których każda para ma podobieństwo Jaccarda tokenów ≥0.3. Okna liczone
metodą przesuwaną co zdarzenie (nie co minutę); nakładające się okna
scalane w jeden loop (zaczyna się z pierwszym zapytaniem najwcześniejszego
okna, kończy z ostatnim zapytaniem najpóźniejszego).

## repeat_commands

Znormalizowane polecenia shell (argumenty będące ścieżkami → `<P>`; ścieżka
= zawiera `/` lub zaczyna się od `~`): polecenia z ≥5 wystąpieniami w
ostatnich 7 dniach. Raport: polecenie + liczba.

## omp_friction

Na sesję omp (zdarzenie `source='omp'`): liczba promptów użytkownika
dopasowanych regex `\b(nie tak|źle|znowu|przecież|miałeś|nie działa)\b`
(case-insensitive) + `meta.tool_errors`. Raport: suma per dzień + top sesje.

## Budżet

`DAILY_TOKEN_CAP` (domyślnie 300000) — suma `prompt_tokens +
completion_tokens` z `llm_calls` za dobę wg `TZ_REPORT`.
