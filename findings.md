# Findings

## Current Understanding

- **Źródła tarcia agenta (omp friction):** Analiza błędów `toolResult.isError` wykazała, że dominująca część awarii nie wynika z błędów w kodzie użytkownika, lecz z konfiguracji natywnej oraz ograniczeń/kolizji narzędzi w rolach agentów:
  1. `Tool bash not found` (124 przypadki): generowane przez doradców (`turn-guard`, advisor loop), którzy mają narzędzia read-only (`read`, `glob`, `grep`, `advise`), ale model w toku myślenia próbuje wywoływać `bash`.
  2. `Anchor out of displayed window` (48 przypadków): wynik zderzenia `read.summarize.enabled: true` (które zwija ciała funkcji) z `edit.enforceSeenLines: true`.
  3. Paraliż zapytań `find`: brak zdefiniowanego `find.verifyModel` przy niedziałającym modelu w `modelRoles.judge`.
  4. `Operation not permitted (os error 1)` (75 przypadków): restrykcje macOS TCC przy próbie dostępu do iCloud Drive (`com~apple~CloudDocs/StableBar`).

## Patterns

- **Natywna konfiguracja przed nowymi narzędziami:** Przed tworzeniem skomplikowanych wrapperów lub skryptów automatyzacji należy zawsze zbadać, czy tarcie nie wynika z kolizji narzędzi lub nieoptymalnych flag w `omp config`.

## Lessons and Constraints

- Modyfikacje konfiguracji `omp`: klucze w CLI `omp config` są płaskie (np. `read.summarize.enabled`, `edit.enforceSeenLines`, `find.verifyModel`), a nie prefiksowane modułami.
- Role doradcze/advisor nie posiadają narzędzia `bash` – wszelkie skrypty i zadania wymagające powłoki muszą być kierowane do pełnych sesji wykonawczych.

## Open Questions

- Jak zoptymalizować prompty doradców/advisorów, aby modele nie próbowały wywoływać narzędzi spoza swojego rejestru?
