# Studium Wykonalności i Plan Natychmiastowej Analizy Przeszłych Czatów (Activity-Lab)

**Data analizy:** 2026-11-21  
**Autor:** Zespół Activity-Lab (Analiza autonomiczna na podstawie danych telemetrycznych Olafa)  
**Status:** Rekomendacja wdrożeniowa gotowa do uruchomienia (READY)

---

## 1. Wprowadzenie i Odpowiedź na Pytanie Użytkownika

> **Pytanie Olafa:** *"Czy nie może po prostu przebadać moich przeszłych czatów, no bo przecież ja mam mnóstwo przeszłych czatów, więc po co jakby czekać tylko na nowe moje działania?"*

### Konkluzja: Olaf ma w 100% rację.
Czekanie 7 dni na nowe interakcje dotyczy wyłącznie **statystycznej walidacji dynamicznych hipotez behawioralnych (H1–H5)** — czyli formalnego rygoru naukowego mierzącego zmiany nawyków w czasie (np. przełączanie kontekstu między oknami a terminalem z dnia na dzień).

Natomiast **odkrywanie wzorców tarcia, identyfikacja powtarzalnych błędów agentów, analiza frustracji i rekomendacje narzędziowe mogą i powinny zostać wyciągnięte NATYCHMIAST z bogatego archiwum przeszłych sesji** ("Day-0 Intelligence"). Olaf posiada na dysku ogromny zbiór kilkuset megabajtów szczegółowych logów z interakcji z agentami, który stanowi kopalnię wiedzy o rzeczywistych wąskich gardłach.

---

## 2. Inwentaryzacja Źródeł Czatów na Macu i VPS

Przeprowadziliśmy inwentaryzację i bezpośrednie profilowanie dostępnych repozytoriów danych czatów:

### A. Archiwum sesji OMP (`~/.omp/agent/sessions/`)
* **Liczba plików sesji JSONL:** **806 plików**
* **Łączna objętość:** **569.6 MB** (122 002 wiersze JSONL)
* **Zakres czasowy:** od `2026-10-31 13:28 UTC` do `2026-11-21 14:46 UTC` (ponad 3 tygodnie ciągłej pracy)
* **Wolumen promptów użytkownika:** **34 538 promptów**
* **Odpowiedzi asystenta:** **20 942 wiadomości**
* **Wywołania narzędzi:** **21 681 wywołań**
* **Najaktywniejsze projekty:**
  1. `-.omp-agent` (111 sesji)
  2. `-tmp` (62 sesje)
  3. Sesje ad-hoc / subagenty ThinkTerm (ponad 150 sesji roboczych)
  4. `-Documents-Macos` (12 sesji)
  5. `-ai` (11 sesji)

### B. Baza wiedzy i FTS OMP (`~/.omp/agent/history.db`)
* **781 unikalnych promptów użytkownika** zaindeksowanych pełnotekstowo (tabela `history` + `history_fts`).
* **123 gotowe semantyczne streszczenia sesji** (`session_recaps`) wygenerowane automatycznie przez mechanizmy OMP po zakończeniu pracy.
* **104 tytuły sesji** (`session_titles`).

### C. Zaimportowane zdarzenia OMP na VPS (`activity.db`)
* W ramach wdrożonego modułu backfillu, w bazie na VPS znajduje się już **1 163 zdarzenia sesji OMP** z ostatnich 30 dni.
* W 80 sesjach odnotowano łącznie **763 błędy narzędzi**, z czego 70 błędów wystąpiło w samej dobie wczorajszej (2026-11-20).

### D. Historia wizyt w webowych asystentach AI (Chrome/Brave/Safari)
W zaimportowanej historii przeglądarek (118 503 zdarzenia webowe) zidentyfikowano regularne wizyty w webowych interfejsach AI:
* **Google Gemini & Google AI Studio:** 41 wizyt (projekty `aiagentsdev`, `adept-elevator`, rozliczenia i zużycie API).
* **Claude (Anthropic):** 17 wizyt (zarządzanie pluginami, katalogiem agentów `customize/plugins`).
* **ChatGPT (OpenAI):** wizyty na stronach subskrypcji Pro tiers i ustawień.

---

## 3. Kluczowe Odkrycia: Analiza 1 897 Błędów Narzędzi

Zbadanie pełnego korpusu 806 sesji ujawniło **1 897 błędów wykonania narzędzi**:

```
+--------------------+----------------+------------+-------------------------------------------------------------+
| Narzędzie          | Liczba błędów  | Udział (%) | Główne przyczyny (Root Causes)                              |
+--------------------+----------------+------------+-------------------------------------------------------------+
| bash               | 895            | 47.2%      | fatal: not a git repo, komendy brakujące w PATH, błędy CLI   |
| edit               | 288            | 15.2%      | hashline drift, niepasujące linie/anchory przy edycji kodu  |
| read               | 191            | 10.1%      | brak pliku, próba odczytu niezamontowanych urządzeń xd://   |
| glob               | 175            | 9.2%       | błędne wzorce ścieżek, przeszukiwanie pustych katalogów     |
| grep               | 109            | 5.7%       | brak dopasowań, niepoprawne wyrażenia regularne             |
| write              | 77             | 4.1%       | brak katalogu nadrzędnego, awarie MCP                       |
| shell / eval / inni| 162            | 8.5%       | przekroczenia limitów czasu (timeout), błędy składni        |
+--------------------+----------------+------------+-------------------------------------------------------------+
```

### Najczęstsze punkty tarcia (Friction Patterns):
1. **Niedopasowanie hashline w `edit`:** Agenci OMP często próbują edytować pliki na podstawie nieaktualnych numerów linii po wcześniejszych wstawieniach, co powoduje odrzucenie łatki i konieczność ponownego czytania.
2. **Środowisko powłoki i narzędzia deweloperskie w `bash`:** Wywołania gita w katalogach niebędących repozytoriami, rozbieżności między środowiskiem Bun a Pythonem systemowym / `uv`.
3. **Konfiguracja MCP / urządzenia `xd://`:** Próby odwoływania się do urządzeń MCP (`xd://...`), które nie były aktywne w danej sesji lub nie miały uprawnień.

---

## 4. Architektura Dwuetapowego Pipeline'u: `al analyze-history`

Aby przetworzyć 569 MB danych bez przekroczenia limitów tokenów i bez marnowania budżetu LLM, proponujemy dwuetapowy, oszczędny pipeline:

```
┌────────────────────────────────────────────────────────────────────────┐
│ ETAP 1: Deterministyczny Skaner Lokalny (Python - 4 sekundy)           │
│                                                                        │
│ ~/.omp/agent/sessions/*.jsonl ──┐                                      │
│ ~/.omp/agent/history.db       ──┼─► [al analyze-history --extract]    │
│ VPS activity.db (events)      ──┘                                      │
│                                                                        │
│ • Agregacja statystyk czasowych i kosztowych                            │
│ • Zliczanie i kategoryzacja 1 897 błędów narzędzi                      │
│ • Detekcja markerów frustracji w promptach ("nie działa", "popraw")    │
│ • Wykrywanie 15 sesji o najwyższym tarciu (Top Friction Sessions)      │
│ • Wynik: Zwarta struktura JSON (~40 KB)                                │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ ETAP 2: Semantyczna Synteza LLM (OmniRoute - 1 zapytanie, ~2500 tokenów│
│                                                                        │
│ • Wejście: Skondensowany JSON z Etapu 1 (statystyki + próbki tarcia)   │
│ • Model: agy/gemini-3.5-flash-lite via OmniRoute (koszt < 0.001 $)     │
│ • Cel:                                                                 │
│   1. Wygenerowanie reguł dla agentów (np. do ~/.omp/agent/skills)      │
│   2. Wskazanie powtarzalnych zadań do natychmiastowej automatyzacji    │
│   3. Wykrycie nawyków powodujących awarie edycji kodu                  │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ WYNIK: Nowy Raport "Wnioski z Archiwum Czatów" w Activity-Lab          │
│ Dostępny przez CLI: `al report historical` oraz w porannym briefie     │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 5. Proponowana Integracja z CLI Activity-Lab (`al`)

Na VPS w ramach `activity_lab.cli` dodajemy bezpośrednią komendę:

```bash
# Szybka analiza statystyczna (bez LLM, wynik natychmiastowy)
al analyze-history --stats

# Pełna analiza z syntezą LLM i wygenerowaniem rekomendacji usprawnień
al analyze-history --synthesize

# Wyświetlenie wygenerowanego raportu
al report historical
```

### Korzyści dla Olafa:
1. **Natychmiastowa wartość:** Zamiast czekać tydzień, Olaf otrzymuje analizę 34 538 promptów i 1 897 błędów od ręki.
2. **Optymalizacja pracy z agentami:** Konkretne zalecenia dotyczące tego, dlaczego agenci mylą się przy edycji plików i jakich poleceń w bashu nadużywają.
3. **Gotowe dane do Hindsight / ECC:** Możliwość zasilenia pamięci długoterminowej OMP wyciągniętymi regułami inżynierskimi.

---

## 6. Rekomendacja Decyzyjna

Zaleca się wdrożenie modułu `activity_lab.history_analyzer` jako rozszerzenia CLI `al`, zachowując 7-dniową bramkę statystyczną dla eksperymentów H1-H5, ale udostępniając historyczną analizę sesji jako natychmiastowy produkt analityczny Activity-Lab.
