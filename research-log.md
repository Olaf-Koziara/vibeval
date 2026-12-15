# Dziennik badań

## 2026-11-21 — start projektu

- Etap 0: macierz możliwości uzupełniona (docs/capability-matrix.md).
  FAIL: launchd bez FDA (python3 z uv nie ma Full Disk Access) —
  contingency: ręczny krok Olafa albo fallback Hammerspoon.
- OnCalendar ze strefą Europe/Warsaw działa na VPS (systemd-analyze
  potwierdza) — contingency przeliczania na UTC zbędny.
- OmniRoute (127.0.0.1:20128): chat/embeddings(1536)/rerank/search PASS,
  usage.estimated=true (logujemy jako szacowane).
- Metryki zablokowane w docs/metrics.md przed zobaczeniem danych.

## [2026-12-04 07:02:52 UTC] Przebieg pętli badawczej (Dni kwalifikujące się: 15/7)
**Status bramki 7 dni:** SPEŁNIONA

### Obserwacje metryk:
- **H1 (Przełączanie aplikacji):** Średnio 28.9 unikalnych aplikacji dziennie.
- **H2 (Agenci / omp):** Zarejestrowano 168 zdarzeń z sesji omp (151 aktywnych minut).
- **H3 (Wyszukiwanie):** Zarejestrowano 787 zapytań w wyszukiwarkach.
- **H4 (Powtarzalne polecenia):** Zidentyfikowano 5 powtarzalnych wzorców komend powłoki.
- **H5 (Błędy omp):** Zarejestrowano 107 sesji omp z błędami narzędzi (łącznie 1056 błędów).

### Synteza analityczna:
**Notatka badawcza — Olaf (Activity-Lab)**

### 1. Stan hipotez H1–H5

Bramka: **15 / 7 dni ≥ 60 min, spełniona (True)**. Próbka przekracza próg 7 dni (H1: 14 dni). Status: **potwierdzenie wstępne**, nie eksploracja.

| Hipoteza | Sygnał | Trend |
|---|---|---|
| H1 przełączanie kontekstu | 28,9 unikalnych aplikacji/dzień | Wysoka fragmentacja uwagi |
| H2 czekanie na agentów | 168 zdarzeń `omp`, 151 min aktywnych | Dużo sesji agentowych przy krótkim czasie netto |
| H3 pętle wyszukiwania | 787 zapytań | Weryfikacja ręczna zamiast domknięcia w agencie |
| H4 powtarzalne komendy | `omp` 92, `ls` 90, `cd` 73, `ssh vps` 18, `open .` 14 | Pętla: start agenta → orientacja w FS → skok na VPS |
| H5 tarcie `omp` | 107 sesji z błędami, **1056** błędów narzędzi (~9,9 błędu/sesję) | Tarcie systemowe, nie incydentalne |

Pole `Częste polecenia` puste — ranking z H4. Dominujące powierzchnie: `com.roversx.thinkterm`, Safari, `so.stencil.tern`, Chrome, Finder.

### 2. Anatomia problemu i czego się uczymy

**Najczęstsze tarcie w ostatnich zdarzeniach:** `~/activity-lab zbadaj to repo na vps, co ono robi` (5 błędów), potem odrzucenie samodzielnego wyboru modeli abliterated (4 błędy). Telemetria **nie zawiera stack trace** — poniższy mechanizm to **hipoteza inżynierska**.

- **Jak to działało pod maską?** Agent `omp` składa zadanie z lokalnej ścieżki (`~/activity-lab`) i zdalnego celu (VPS) w serię wywołań narzędzi powłoki. Każde wywołanie typowo dostaje **nowy proces bash** bez gwarancji tego samego `cwd`, sesji SSH ani zmiennych. Model utrzymuje „gdzie jestem” w oknie kontekstu, a nie w stanie procesu. `ls` / `cd` / `ssh vps` w H4 są spójne z ponownym odtwarzaniem orientacji po każdej utracie sesji.
- **Dlaczego działało źle?** Najbardziej zgodne z danymi: **utrata stanu powłoki** (cd/ssh nie przeżywają wywołania) plus **rozjazd ścieżki lokalnej i zdalnej** (repo na hoście vs. na VPS). Przy ~10 błędach na sesję wtórne przyczyny to złe cytowanie argumentów i ponawianie tego samego narzędzia po błędzie bez zmiany kontraktu. Osobny klaster (4): naruszenie twardej reguły „nie wybieraj modeli abliterated sam” — retry polityki, nie błąd FS.
- **Czego to uczy?** Narzędzie agenta ma być **wąskie i deterministyczne** (jawny `cwd`, id sesji, strukturalny błąd), a nie surowy bash — zgodnie z [Writing effective tools for AI agents (Anthropic)](https://www.anthropic.com/engineering/writing-tools-for-agents). Długie zadanie „zbadaj repo i scal z researchem” gubi spójność bez harnessu i checkpointów — [Harness design for long-running application development (Anthropic)](https://www.anthropic.com/engineering/harness-design-long-running-apps). Dla Olafa: 787 wyszukiwań i 28,9 aplikacji/dzień to koszt braku zaufania do wyniku agenta, nie brak danych.

### 3. Propozycje usprawnień

1. **Trwała sesja zamiast `ssh` + `cd` w pętli.** Przenieś pracę zdalną do multipleksera, który przeżywa zamknięcie klienta — repozytorium już obecne w telemetrii: [RoversX/ThinkTerm](https://github.com/RoversX/ThinkTerm) ([releases](https://github.com/RoversX/ThinkTerm/releases)). Agent wznawia nazwaną sesję, nie odtwarza stanu z kontekstu LLM.
2. **Harness długiego researchu zamiast jednego promptu-scalenia.** Zadanie z 1 błędem (zestaw researchu z rozpoczętymi rozwiązaniami, odrzuć słabe, sonduj GitHub/web) rozbić na kroki z artefaktem pośrednim i kryterium stopu, według wzorca z [Harness design… (Anthropic)](https://www.anthropic.com/engineering/harness-design-long-running-apps). Narzędzia projektować tak, by błąd był instrukcją naprawy, nie kolejnym tokenem w tym samym wywołaniu — [Writing effective tools… (Anthropic)](https://www.anthropic.com/engineering/writing-tools-for-agents).

### 4. Pytanie do dyskusji

Czy `omp` powinien w ogóle dostawać surowy bash (`cd`, `ssh vps`, `ls`), skoro H4 pokazuje, że te komendy służą głównie do odtwarzania stanu — a tańsza alternatywa to nazwane, wznawialne sesje w ThinkTerm plus narzędzie „odczyt repo pod jawnym `cwd`”?

---

## [2026-12-04 21:30:05 UTC] Przebieg pętli badawczej (Dni kwalifikujące się: 15/7)
**Status bramki 7 dni:** SPEŁNIONA

### Obserwacje metryk:
- **H1 (Przełączanie aplikacji):** Średnio 28.9 unikalnych aplikacji dziennie.
- **H2 (Agenci / omp):** Zarejestrowano 185 zdarzeń z sesji omp (164 aktywnych minut).
- **H3 (Wyszukiwanie):** Zarejestrowano 787 zapytań w wyszukiwarkach.
- **H4 (Powtarzalne polecenia):** Zidentyfikowano 5 powtarzalnych wzorców komend powłoki.
- **H5 (Błędy omp):** Zarejestrowano 113 sesji omp z błędami narzędzi (łącznie 1138 błędów).

### Synteza analityczna:
### Raport Telemetryczny Activity-Lab: Olaf

#### 1. Stan hipotez H1-H5
* **Status bramki:** Spełniona (15/7 dni z aktywnością $\ge$ 60 min).
* **H1 (Przełączanie kontekstu):** Wysoki wskaźnik fragmentacji (28.9 unikalnych aplikacji dziennie). Dominacja środowiska terminalowego i przeglądarki (`ThinkTerm`, `Safari`, `Chrome`).
* **H2 (Czekanie na agentów):** 185 zdarzeń `omp` (164 minuty aktywne). Umiarkowany narzut oczekiwania na wykonanie zadań asynchronicznych.
* **H3 (Pętle wyszukiwania):** 787 zapytań. Sygnatura eksploracyjna wysokiego poziomu entropii informacyjnej.
* **H4 (Powtarzalne polecenia):** Silna deterministyczna rutyna powłoki (`omp`: 94, `ls`: 90, `cd`: 73, `ssh vps`: 19).
* **H5 (Tarcie `omp`):** Krytyczny punkt tarcia – 113 sesji z błędami (1138 incydentów narzędziowych). Głównym źródłem niestabilności są konflikty wtyczek oraz błędy autoryzacji sesji.

---

#### 2. Anatomia problemu i czego się uczymy (Root Cause & Mechanics)

**Analizowany incydent:** Błąd ładowania wtyczki `omp-markets` (`Export named 'replaceTabs' not found in module 'omp-legacy-pi-bundled...'`) oraz błędy integracji z zewnętrznym CLI (`cmd` / `hindsight`).

* **Jak to działało pod maską?** (Hipoteza inżynierska):
  System rozszerzeń `omp` ładuje dynamiczne moduły TypeScript w czasie inicjalizacji środowiska wykonawczego. Moduł nadrzędny (`omp-legacy-pi-bundled`) eksportuje interfejsy API dla wtyczek społecznościowych. W wyniku przesunięcia wersji (np. aktualizacji pakietów lub niezgodności kontraktu modułu) funkcja `replaceTabs` została usunięta lub przemianowana w API bazowym, podczas gdy zewnętrzna wtyczka `omp-markets` wciąż próbowała ją zaimportować za pomocą destrukturyzacji nazwanej (`import { replaceTabs }`).
* **Dlaczego działało źle?**
  Przyczyną źródłową jest **brak ścisłej kontroli wersji semantycznej (SemVer) oraz brak statycznej walidacji kontraktów typów (TypeScript type-checking)** na styku rdzeń-wtyczka w fazie budowania/uruchamiania. Środowisko próbuje wykonać dynamiczny import w czasie rzeczywistym (runtime), co prowadzi do awarii całego potoku ładowania wtyczki zamiast graceful degradation (kontrolowanej degradacji funkcji).
* **Czego to nas uczy?**
  Zgodnie z dobrymi praktykami inżynieryjnymi (np. wzorcami projektowania narzędzi dla agentów promowanymi przez Anthropic), rozszerzenia i narzędzia zewnętrzne dostarczane do systemów LLM/agentowych muszą opierać się na **stabilnych, niezmiennych kontraktach (strict tool schemas)**. Dynamiczne wstrzykiwanie kodu bez izolacji błędów (sandboxing) powoduje kaskadowe awarie sesji (`omp sessions_with_errors: 113`).

---

#### 3. Proaktywne propozycje usprawnień i odkryte narzędzia z sieci

1. **Migracja na terminal z natywnym multiplekserem GPU (`ThinkTerm`):**
   * *Problem:* Wysokie przełączanie kontekstu (H1) i zarządzanie sesjami terminalowymi.
   * *Rozwiązanie:* Wykorzystanie [RoversX/ThinkTerm](https://github.com/RoversX/ThinkTerm) – nowoczesnego terminala napisanego w języku Rust z wbudowanym multiplekserem renderowanym bezpośrednio na GPU (bez Electrona/Webview). Pozwala on na utrzymanie ciągłości sesji agentowych w tle po zamknięciu okna UI, co zredukuje tarcie związane z ponownym łączeniem się przez `ssh` i nawigacją w `tmux/screen`.
2. **Implementacja rygorystycznych kontraktów narzędziowych (Harness Design):**
   * *Problem:* Błędy wtyczek i integracji CLI (`omp` / `cmd`).
   * *Rozwiązanie:* Wdrożenie architektury harness opisanej w artykule [Harness design for long-running application development (Anthropic)](https://www.anthropic.com/engineering/harness-design-long-running-apps?amp%3B_hsenc=p2ANqtz-8dHZCaRxmiHgrCtkDnqhBYpeP1Bw6--Kqq8DJF0XsEf2cTY40qFNnYveeDL-VmloHJ-iXNzwgsR1930OkmLmd0GCWzCQ&amp%3B_hsmi=100229823498). Zamiast polegać na dynamicznych, niestabilnych wtyczkach TS, należy hermetyzować narzędzia agenta w deterministyczne, izolowane procesy CLI z walidacją wejścia/wyjścia (zgodnie z wytycznymi [Writing effective tools for AI agents (Anthropic)](https://www.anthropic.com/engineering/writing-tools-for-agents)).

---

#### 4. Pytanie do dyskusji
Czy wysoki wskaźnik błędów narzędziowych (`total_tool_errors: 1138`) wynika ze zbyt luźnego parsowania odpowiedzi LLM przez wtyczki `omp`, czy też planujesz przejście na bardziej restrykcyjne schematy wywołań narzędzi (np. w oparciu o Model Context Protocol), aby wyeliminować błędy typu *missing export* u źródła?

---

## [2026-12-05 21:30:05 UTC] Przebieg pętli badawczej (Dni kwalifikujące się: 15/7)
**Status bramki 7 dni:** SPEŁNIONA

### Obserwacje metryk:
- **H1 (Przełączanie aplikacji):** Średnio 28.9 unikalnych aplikacji dziennie.
- **H2 (Agenci / omp):** Zarejestrowano 209 zdarzeń z sesji omp (182 aktywnych minut).
- **H3 (Wyszukiwanie):** Zarejestrowano 787 zapytań w wyszukiwarkach.
- **H4 (Powtarzalne polecenia):** Zidentyfikowano 5 powtarzalnych wzorców komend powłoki.
- **H5 (Błędy omp):** Zarejestrowano 119 sesji omp z błędami narzędzi (łącznie 1218 błędów).

### Synteza analityczna:
Ewaluacja automatyczna na podstawie 15 kwalifikujących się dni danych.
Status bramki: OTWARTA.

---

## [2026-12-06 21:30:05 UTC] Przebieg pętli badawczej (Dni kwalifikujące się: 15/7)
**Status bramki 7 dni:** SPEŁNIONA

### Obserwacje metryk:
- **H1 (Przełączanie aplikacji):** Średnio 26.0 unikalnych aplikacji dziennie.
- **H2 (Agenci / omp):** Zarejestrowano 211 zdarzeń z sesji omp (184 aktywnych minut).
- **H3 (Wyszukiwanie):** Zarejestrowano 787 zapytań w wyszukiwarkach.
- **H4 (Powtarzalne polecenia):** Zidentyfikowano 5 powtarzalnych wzorców komend powłoki.
- **H5 (Błędy omp):** Zarejestrowano 120 sesji omp z błędami narzędzi (łącznie 1219 błędów).

### Synteza analityczna:
### Raport Metodologiczny Activity-Lab: Olaf

#### 1. Stan hipotez H1-H5 (Okres bazowy)
- **Status bramki (aktywność ≥ 60 min):** 15 / 7 dni – **Spełniona**.
- **H1 (Przełączanie kontekstu):** Średnio 26.0 unikalnych aplikacji dziennie (14 dni próby) – wysoki stopień fragmentacji środowiska pracy.
- **H2 (Czekanie na agentów):** 211 zdarzeń sesji `omp` (184 minuty aktywne) – znaczny narzut czasu oczekiwania na wykonanie zadań przez systemy autonomiczne.
- **H3 (Pętle wyszukiwania):** 787 zapytań w wyszukiwarkach – wysoki wskaźnik eksploracji informacji.
- **H4 (Powtarzalne polecenia):** Zidentyfikowano 5 dominujących wzorców; liderami są `omp` (96), `ls` (90) i `cd` (73).
- **H5 (Tarcie `omp`):** 120 sesji z błędami narzędzi, łączna liczba błędów: 1219 – kluczowy obszar niestabilności technicznej.

---

#### 2. 🔬 Anatomia problemu i czego się uczymy (Root Cause & Mechanics)

Analiza błędów agentowych wskazuje na powtarzalny schemat: instrukcje LLM wymuszające sekwencyjne wywołania narzędzi integracyjnych (`mcp__repo_synthesizer__open_feature_matrix`) połączone z zewnętrznymi akcjami przeglądarki (`browser.open`), z żądaniem natychmiastowego zrzutu ekranu i ekstrakcji danych z UI.

*   **Jak to działało pod maską?**
    Model LLM generuje wywołanie narzędzia MCP zwracającego surowe dane strukturalne (np. JSON z polem `web_url`), po czym próbuje przekazać ten parametr do nietrywialnego środowiska przeglądarki (np. `browser.open` z parametrem `app: relay`), oczekując, że stan asynchroniczny (renderowanie DOM) ustabilizuje się w sztywno zadanym oknie czasowym (np. po 2 sekundach), zanim wykona się operacja wizualna.
*   **Dlaczego działało źle? (Przyczyna źródłowa – *Hipoteza inżynierska*):**
    Występuje *race condition* między asynchronicznym ładowaniem zasobu w przeglądarce a deterministycznym skryptem zrzutu ekranu. Ponadto modele LLM gubią spójność kontekstu przy długotrwałych zadaniach wymagających translacji identyfikatorów backendowych (`web_url`) na interakcje warstwy prezentacji (UI/browser), co prowadzi do błędów typu *tool execution failure*.
*   **Czego to nas uczy?**
    Zgodnie z zaleceniami architektonicznymi Anthropic dotyczącymi projektowania harnessów dla agentów (Harness design for long-running application development), operacje na stanach zewnętrznych (przeglądarka, GUI) powinny być hermetyzowane w deterministycznych wrapperach API zamiast polegać na podatnych na błędy timeoutach i manualnej nawigacji agenta po DOM.

---

#### 3. 💡 Proaktywne propozycje usprawnień i odkryte narzędzia z sieci

1.  **Eliminacja tarcia terminalowego (`omp` / `ls` / `cd`):**
    Wdrożenie nowoczesnego terminala **RoversX/ThinkTerm** ([GitHub - RoversX/ThinkTerm](https://github.com/RoversX/ThinkTerm)), który posiada wbudowany multiplekser działający bezpośrednio na GPU (bez Electrona/Webview) i pozwala utrzymać sesje agentów w tle nawet po zamknięciu interfejsu. Rozwiązuje to problem częstego przełączania kontekstu (H1) i powtarzalnych komend nawigacyjnych.
2.  **Optymalizacja narzędzi dla agentów:**
    Przebudowa interfejsów MCP w oparciu o wytyczne [Writing effective tools for AI agents \ Anthropic](https://www.anthropic.com/engineering/writing-tools-for-agents). Zamiast zmuszać model do ręcznego otwierania przeglądarki i parsowania zrzutów ekranu, należy dostarczyć dedykowane narzędzie CLI/API zwracające gotowy, sparsowany tekst lub status błędu w jednym kroku atomowym.

---

#### 4. Pytanie do dyskusji
Czy dalsze utrzymywanie manualnego parowania agentów z interfejsem przeglądarki (`browser.open` + zrzuty ekranu) ma uzasadnienie metrologiczne, czy też należy całkowicie zastąpić tę warstwę testami jednostkowymi/API wykonywanymi bezpośrednio w środowisku CLI?

---

## [2026-12-07 21:30:04 UTC] Przebieg pętli badawczej (Dni kwalifikujące się: 16/7)
**Status bramki 7 dni:** SPEŁNIONA

### Obserwacje metryk:
- **H1 (Przełączanie aplikacji):** Średnio 24.4 unikalnych aplikacji dziennie.
- **H2 (Agenci / omp):** Zarejestrowano 241 zdarzeń z sesji omp (212 aktywnych minut).
- **H3 (Wyszukiwanie):** Zarejestrowano 787 zapytań w wyszukiwarkach.
- **H4 (Powtarzalne polecenia):** Zidentyfikowano 5 powtarzalnych wzorców komend powłoki.
- **H5 (Błędy omp):** Zarejestrowano 132 sesji omp z błędami narzędzi (łącznie 1261 błędów).

### Synteza analityczna:
Ewaluacja automatyczna na podstawie 16 kwalifikujących się dni danych.
Status bramki: OTWARTA.

---

## [2026-12-08 21:30:05 UTC] Przebieg pętli badawczej (Dni kwalifikujące się: 17/7)
**Status bramki 7 dni:** SPEŁNIONA
**Świeżość danych:** OK — ostatnie zdarzenie 2026-12-08 19:17 UTC (2.2 h temu)

### Obserwacje metryk:
- **H1 (Przełączanie aplikacji):** Średnio 21.9 unikalnych aplikacji dziennie.
- **H2 (Agenci / omp):** Zarejestrowano 257 zdarzeń z sesji omp (225 aktywnych minut).
- **H3 (Wyszukiwanie):** Zarejestrowano 787 zapytań w wyszukiwarkach.
- **H4 (Powtarzalne polecenia):** Zidentyfikowano 5 powtarzalnych wzorców komend powłoki.
- **H5 (Błędy omp):** Zarejestrowano 140 sesji omp z błędami narzędzi (łącznie 1495 błędów).

### Synteza analityczna:
⚠️ Synteza LLM nieudana (RuntimeError). Dni kwalifikujące się: 17/7, bramka: SPEŁNIONA.

---

## [2026-12-09 21:30:04 UTC] Przebieg pętli badawczej (Dni kwalifikujące się: 18/7)
**Status bramki 7 dni:** SPEŁNIONA
**Świeżość danych:** OK — ostatnie zdarzenie 2026-12-09 21:23 UTC (0.1 h temu)

### Obserwacje metryk:
- **H1 (Przełączanie aplikacji):** Średnio 18.5 unikalnych aplikacji dziennie.
- **H2 (Agenci / omp):** Zarejestrowano 284 zdarzeń z sesji omp (247 aktywnych minut).
- **H3 (Wyszukiwanie):** Zarejestrowano 787 zapytań w wyszukiwarkach.
- **H4 (Powtarzalne polecenia):** Zidentyfikowano 5 powtarzalnych wzorców komend powłoki.
- **H5 (Błędy omp):** Zarejestrowano 152 sesji omp z błędami narzędzi (łącznie 1627 błędów).

### Synteza analityczna:
⚠️ Synteza LLM nieudana (RuntimeError). Dni kwalifikujące się: 18/7, bramka: SPEŁNIONA.

---
