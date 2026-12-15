# Auto Eval: kontekst projektu

Ostatnia aktualizacja: 2026-12-09. Źródło: projekt „Auto Eval” w claude.ai (dokument przekazania z 8.12.2026).
Ten plik czyta sesja Claude Code w tym folderze na starcie. Aktualizuj go przy zmianie stanu. Odpowiadaj użytkownikowi po polsku.

## Cel
- Długoterminowo: pomysł na startup AI od agentów. Do końca stycznia 2027 budować i dokumentować rozwiązania agentowe, publikować na LinkedIn i GitHub.
- Profil: 4 lata fullstack, rok pracy z agentami AI. Potrzebna rzadka wiedza, nie kursy podstawowe.
- Fokus: ewaluacja skilli oraz auto-ewolucja z bramką jakości (zamrożony oceniający).
- Narzędzia: OMP (oh-my-pi) + OmniRoute, pamięć Hindsight, VPS. Claude i Claude Code nadzorują OMP.
- Firma WiR komp (IT dla małych firm): przyszły kierunek, na razie nauka.

## Podział ról
- Ta praca odbywa się lokalnie w Claude Code CLI w ~/harness2.
- Projekt „Auto Eval” w chmurze jest doradcą i ewaluatorem.

## Harmonogram publikacji
Publikacje o 17:00–18:00, przypomnienie dzień wcześniej o 17:40.
- 10.12: pętla researchu, ewaluator i baseline
- 17.12: ewaluacja skilli
- 21.12: RS-1, embeddingi (AUC 0,64)
- 29.12: nieaktualna pamięć w Hindsight
- 7.01: red teaming agenta researchu
- 14.01: auto-ewolucja z bramką
- 18.01: RS-2, synteza 15 repo vs najlepsze
- 21.01: obserwowalność i podsumowanie

Zadania w chmurze: poranny brief (dni robocze 7:47), check-in 9:59 codziennie, cykl badań Anthropic (poniedziałek 10:17).

## activity-lab (stan na 9.12)
- Repo: ~/harness2 (gałąź main), kod w activity-lab/. Na VPS to /home/ubuntu/activity-lab, wersje są rozjechane.
- Commit 98b81dd (evals, raport zużycia, rezerwacja tokenów, digest, README) jest lokalny i niewypchnięty. Gałąź main jest o 7 commitów przed origin/main.
- Niezacommitowane: activity-lab/research-state.yaml (karta AEB, +23 linie) oraz .gitignore (+7).
- evals.py: komenda `al eval`, 5 sprawdzeń, próg 0,8. Próg NIE jest skalibrowany. Baseline: 19 notatek, 8 zaliczonych, średnia 0,58.
- Bramka: deploy/activity-lab-research.service ma ExecStartPost `evals --latest --retain`. Zasada: niezaliczony przebieg nie zapisuje do Hindsight.
- Świeżość danych: eksporter na Macu nie ma Full Disk Access od 21.11, a Screenpipe nie działa. VPS ma dane tylko do 4.12. Pętla researchu działa na VPS o 22:30.
- Synteza LLM: przebieg z 7.12 zwrócił tekst awaryjny. Do naprawy.
- Research.py pomija dane starsze niż 24 h.

## Plan scalenia „Auto evaluator brain” z activity-lab
- Karta AEB jest w research-state.yaml (sekcja auto_evaluator_brain) i w README.
- Rytm: dzienny skan (research.py na VPS), tygodniowy `al research --weekly` (jeszcze nie zaimplementowany), miesięczna refleksja. Zmiana karty dopiero po przeglądzie człowieka.
- Jeden bank Hindsight: auto-evaluator-research.
- Kolejność:
  1. Świeżość danych i eksporter (FDA, lokalnie)
  2. Naprawa syntezy LLM
  3. Zamrożenie i kalibracja evals
  4. Bramka zapisu do Hindsight
  5. Tryb --weekly
- „Auto evaluator brain” to plan dla activity-lab. Cykl badań Anthropic zostaje w projekcie w chmurze.

## repo-synthesizer
- Ścieżka: /Users/olaf/orca/projects/githubioe, commit 7d1edfa. MCP w ~/.omp/agent/mcp.json.
- Macierz cech działa: 15 repo TS, 7 Python.
- Brakuje: ręczne oznaczenie ~60 komórek (RS-1, do 21.12) oraz porównania syntezy z najlepszym repo (RS-2, 18.01).

## Pamięć: Hindsight przez MCP
- Narzędzia mcp__hindsight__* (recall, retain, reflect, list_banks) to główna pamięć techniczna.
- Banki (stan z 8.12): auto-evaluator-research 8176 faktów, omp 5158, dev 4912, auto-evaluator-harvest 2232, omniroute 1485, hermes 38, evals 8, flowsight 2, wirkomp 0, taste 0.
- Na starcie sesji: recall. Na końcu etapu: retain.

## Ryzyka
- PILNE: Hindsight jest wystawiony publicznie przez sslip.io. Przenieść za Tailscale. Sprawdzić rotację sekretu Confidence i klucza WireGuard. Na prośbę użytkownika odłożone.
- Bez subskrypcji konsumenckich w automatyzacji (Antigravity zablokowane).
- Obcy kod tylko w izolacji.

## Otwarte pytania
- Sekcja „co agenci zrobili w nocy” w briefie.
- Check-in w weekendy.
- Czy ~/wirkomop ma zasilać bank wirkomp (obecnie 0 faktów).

## Następne kroki
1. Wdrożyć research.py, evals.py i usługę na VPS, włączyć eksporter.
2. Wpis i README publikacji 1 (10.12).
3. Eksperyment ewaluacji skilli do 17.12.
4. Oznaczenie macierzy repo-synthesizer do 21.12.
5. Wybór pierwszego nocnego zadania na VPS.
