# Impuls / Inventor

Odtwarzalny szkielet badawczy projektu **Impuls / Inventor** zbudowany w rygorze ścisłego rozdziału kodu metod od zamrożonych sędziów i danych konfirmacyjnych. Etapy R0–R4 opierają się wyłącznie na bibliotece standardowej Pythona (`>=3.12`); opcjonalna zależność `torch>=2.2` (`[project.optional-dependencies] gnn`) jest zarezerwowana na etap R5.

## Aktywacja środowiska `.venv`

Windows (PowerShell):

```powershell
.\.venv\Scripts\Activate.ps1
```

Linux / macOS (POSIX):

```bash
source .venv/bin/activate
```

## Mapa katalogów

| Ścieżka | Strefa | Przeznaczenie |
|---|---|---|
| `inventor/` | **STREFA SWOBODNA** | Kod nowych modułów badawczych i metod rozwijanych w bieżącej nodze. |
| `judges/` | **STREFA NIETYKALNA** | Zamrożeni sędziowie, zbiory konfirmacyjne i testy regresji werdyktów (zakaz modyfikacji przez wykonawcę metody w trakcie nogi). |
| `sim/` | Symulator bazowy `R0` | Silnik fizyki `Impuls` (`simulate_reference` i `simulate_bitboard`), presety (`sim/presets.py`) oraz sceny poglądowe (`sim/tours.py`). |
| `tests/` | Testy weryfikacyjne | Testy jednostkowe wierności fizyki R0 (`tests/test_sim_r0.py`) oraz scen poglądowych i API (`tests/test_viewer_tours.py`). |
| `viewer/` | Wizualizator „Stół Odkryć” | Interfejs HTML5/CSS/Canvas/JS (Tryb Przyjazny z 3 Aktami, kafelkami wzoru i werdyktem Sędziego + Tryb Inżynierski z oscyloskopem `0..127`). |
| `artifacts/` | Wyniki | Surowe artefakty JSON z przebiegów eksperymentalnych i benchmarków (`artifacts/bench_r0_sim.json`). |
| `docs/legs/` | Dokumentacja nóg | Dokumenty `RECON_`, `PRE_`, `ANEKS_`, `DZIENNIK_`, `RAPORT_`, `ERRATUM_`. |
| `scripts/` | Narzędzia | Skrypty uruchomieniowe (`run_viewer.py`, `bench_sim.py`), odtwarzalności (`env_info.py`) i eksportu audytu (`export_audit.py`). |
| `audit_out/` | Ignorowane (`.gitignore`) | Wygenerowane migawki audytowe (`AUDIT_SNAPSHOT.txt`, `impuls_repo.zip`). |
| `raw_archives/` | Ignorowane (`.gitignore`) | Archiwa źródłowe przeniesione po rozpakowaniu (np. `.zip`). |

## Jedna komenda uruchomieniowa

Generowanie migawki środowiska i paczki do audytu zewnętrznego (Windows PowerShell):

```powershell
.\.venv\Scripts\python.exe scripts/export_audit.py
```

(W środowisku POSIX: `.venv/bin/python scripts/export_audit.py`.)

## Testy R0, benchmark CPU i wizualizator laboratoryjny

- Testy jednostkowe fizyki i API:
  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v
  ```
- Benchmark przepustowości CPU (`artifacts/bench_r0_sim.json`):
  ```powershell
  .\.venv\Scripts\python.exe scripts/bench_sim.py
  ```
- Przeglądarkowy stół laboratoryjny (serwer lokalny na `http://127.0.0.1:8765/`):
  ```powershell
  .\.venv\Scripts\python.exe scripts/run_viewer.py --host 127.0.0.1 --port 8765
  ```
  (W środowisku POSIX: `.venv/bin/python scripts/run_viewer.py --host 127.0.0.1 --port 8765`.)

## Procedura zakończenia etapu (obowiązkowy `git push`)

Każdy etap pracy inżynierskiej kończy się stałą sekwencją trzech kroków (w podanej kolejności):

1. `git commit` ze zwięzłym opisem zmian.
2. Nieinteraktywne wypchnięcie gałęzi `main` na zdalne `origin`:
   - POSIX: `GIT_TERMINAL_PROMPT=0 git push -u origin main`
   - Windows PowerShell: `$env:GIT_TERMINAL_PROMPT='0'; git push -u origin main`
3. Uruchomienie eksportera audytu **dopiero po udanym `git push`**, aby `audit_out/AUDIT_SNAPSHOT.txt` potwierdzał synchronizację `HEAD` z `origin/main`:
   - POSIX: `.venv/bin/python scripts/export_audit.py`
   - Windows PowerShell: `.\.venv\Scripts\python.exe scripts/export_audit.py`

## Status nóg projektu

Liczba aktualnie otwartych nóg: **`1`** (`NOGA_05_OIE_CORE`; szczegóły zakresów w `KSIEGA_TWIERDZEN.md` i `KATALOG_NOG.md`).

| Noga | Status | Główne twierdzenie / wynik |
|---|---|---|
| `SETUP_00`, `NOGA_R0_SIM_VIEWER`, `NOGA_R0B_FRIENDLY_VIEWER` | `ZAMKNIĘTE — PASS` | `TW-00`, `TW-05..TW-10`: symulator `sim/` (`15 029,84 sym./s`) i wizualizator „Stół Odkryć”. |
| `NOGA_01_HRA` | `ZAMKNIĘTA — PASS` | `TW-11` (S0), `TW-03` (S1): `100,00%` vs `6,67%` baseline (`b656a9b4`, audyt zatwierdzony). |
| `NOGA_02_RSI` | `ZAMKNIĘTA — PASS` | `TW-12` (S0), `TW-13` (S1): `51,66%` vs `6,67%` `B0` / `3,33%` `B1` (`043c63c5`, audyt zatwierdzony). |
| `NOGA_03_CSD` | `ZAMKNIĘTA — PASS` | `TW-14` (S0), `TW-15` (S1): `73,75%` vs `3,75%` `B0` / `36,25%` `B1` / `40,00%` `B2` (`7e10835b`, audyt zatwierdzony). |
| `NOGA_04_ARC_CSD` | `ZAMKNIĘTA — ŚMIERĆ` | `TW-16` (S0: `PASS`), **`TW-17: ŚMIERĆ`** (`1,20%` vs `1,00%` `B0`/`B1` na `ARC-AGI-1 evaluation`, commit `9f1be30`, audyt zatwierdzony). Przyczyny z audytu: zatrucie 16-slotowej półki `Gen1`/`Gen2` ręcznymi `structural_seeds` i 5 przepisami pod `DEV_CALIB_20`, zużycie `12,8%` budżetu VM (`769,5 / 6 000`) oraz luka reprezentacyjna `training -> evaluation`. Znalezisko eksploracyjne: `TW-18` (`CausalMDLGuard`, `overfit_gap_pp = 0,00 pp` vs `4,00 pp`). |
| `NOGA_05_OIE_CORE` | `OTWARTA — S0 PASS (STOP przed S1)` | **`TW-19: PASS`** (przyrząd S0 pod `PRE_05_OIE_CORE v1.0 + ANEKS_05_OIE-1`, `0` uruchomień na `EXAM05_DISJOINT_100`): S0.2 `0/12` vs `12/12`, S0.3 `0/20` + odrzucenie konstruktywnego memorizera tablicowego, kalibracja `POOL05_TRAIN_100` (`[501..505]`): `B0 = 3,00%` (`sigma_B0 = 1,0000 pp`), `B1 = 2,40%` (`sigma_B1 = 0,5477 pp`), zamrożone progi `DELTA_B0_PASS_PP = 6,0 pp` i `DELTA_B1_PASS_PP = 4,0 pp`, `15` plików `.py` + `7` `frozen_artifacts` w `judges/FROZEN_MANIFEST.json`. |

## Księgi projektu

- `KSIEGA_TWIERDZEN.md` — rejestr twierdzeń, artefaktów, zakresów pomiaru i statusów.
- `KATALOG_NOG.md` — wykaz nóg badawczych oraz sekcja `Parking` z wyzwalaczami powrotu.
- `KSIEGA_PREDYKCJI.md` — predykcje zapisywane przed przebiegami konfirmacyjnymi i ich rozliczenie.
- `docs/legs/RECON_00_SETUP.md` — raport ze stanu bazowego środowiska i repozytorium.
- `docs/legs/RAPORT_R0_SIM_VIEWER.md` — raport weryfikacji fizyki R0, benchmarku CPU i wizualizatora.
- `docs/legs/RAPORT_R0B_FRIENDLY_VIEWER.md` — raport przebudowy wizualizatora na „Stół Odkryć” i porządków audytowych ksiąg R0.
- `docs/legs/PRE_01_HRA.md` — ratyfikowany kontrakt badawczy nogi `NOGA_01_HRA` (`v1.0`).
- `docs/legs/RAPORT_S0_NOGA01.md` — raport kalibracji S0 i zamrożenia Sędziego `judges/FROZEN_MANIFEST.json`.
- `docs/legs/DZIENNIK_01_HRA.md` — dziennik przebiegów konfirmacyjnych nogi `NOGA_01_HRA`.
- `docs/legs/RAPORT_01_HRA.md` — raport wyników biegu konfirmacyjnego S1 (zatwierdzony po audycie niezależnym — TW-03: PASS).
- `docs/legs/RECON_02_RSI.md` — rozpoznanie nogi `NOGA_02_RSI` (wnioski z audytu `TW-03`, weryfikacja parzystości szachownicowej i budżetu CPU).
- `docs/legs/PRE_02_RSI.md` — ratyfikowany kontrakt badawczy nogi `NOGA_02_RSI` (`v1.0`).
- `docs/legs/RAPORT_S0_NOGA02.md` — raport kalibracji S0 i zamrożenia 20-zadaniowego Sędziego `judges/noga02_rsi_judge.py`.
- `docs/legs/DZIENNIK_02_RSI.md` — dziennik przebiegów konfirmacyjnych nogi `NOGA_02_RSI`.
- `docs/legs/RAPORT_02_RSI.md` — raport wyników biegu konfirmacyjnego S1 nogi `NOGA_02_RSI` (zatwierdzony po audycie niezależnym — TW-13: PASS).
- `docs/legs/ZWIAD_03_CSD.md` — zwiad strategiczny przed otwarciem nogi `NOGA_03_CSD` (baza faktów `F1`–`F5`, karty kierunków i cmentarz odrzuconych pomysłów).
- `docs/legs/RECON_03_CSD.md` — rozpoznanie techniczne nogi `NOGA_03_CSD` (parzystość szachownicowa 24 zadań, okna czasowe `MUTE` i rachunek budżetu CPU).
- `docs/legs/PRE_03_CSD.md` — ratyfikowany kontrakt badawczy nogi `NOGA_03_CSD` (`v1.0`).
- `docs/legs/RAPORT_S0_NOGA03.md` — raport kalibracji S0 i zamrożenia 24-zadaniowego Sędziego `judges/noga03_csd_judge.py` (`TW-14: PASS`).
- `docs/legs/DZIENNIK_03_CSD.md` — dziennik przebiegów konfirmacyjnych nogi `NOGA_03_CSD`.
- `docs/legs/RAPORT_03_CSD.md` — raport wyników jednorazowego biegu konfirmacyjnego S1 nogi `NOGA_03_CSD` (zatwierdzony po audycie niezależnym — TW-15: PASS).
- `docs/legs/ZWIAD_04_ARC.md` — zwiad strategiczny przed otwarciem nogi `NOGA_04_ARC_CSD` na zewnętrznym benchmarku `ARC-AGI-1` (`F1`–`F7`, Karty 1 i 2, cmentarz ślepych uliczek).
- `docs/legs/RECON_04_ARC.md` — rozpoznanie techniczne `ARC-AGI-1` (rozkład 800 zadań i warstwowego pakietu 220 zadań, dowód kompozycyjności 12 prymitywów `Gen0` i budżet CPU z `ProcessPoolExecutor`).
- `docs/legs/PRE_04_ARC.md` — ratyfikowany kontrakt badawczy nogi `NOGA_04_ARC_CSD` (`v1.0 — RATYFIKOWANY 2026-12-27`).
- `docs/legs/RAPORT_S0_NOGA04.md` — raport kalibracji S0 i zamrożenia 220-zadaniowego Sędziego `judges/noga04_arc_judge.py` (`TW-16: PASS`).
- `docs/legs/DZIENNIK_04_ARC.md` — dziennik przebiegów konfirmacyjnych nogi `NOGA_04_ARC_CSD` na ziarnach `[401..405]`.
- `docs/legs/RAPORT_04_ARC.md` — raport wyników jednorazowego biegu konfirmacyjnego S1 nogi `NOGA_04_ARC_CSD` na `ARC-AGI-1` (zatwierdzony po audycie niezależnym — TW-17: ŚMIERĆ, commit `9f1be30`).
- `docs/legs/ZWIAD_05_OIE.md` — zwiad strategiczny nogi `NOGA_05_OIE_CORE` (*Ontogenetic Invention Engine*).
- `docs/legs/PRE_05_OIE_CORE.md` — ratyfikowany kontrakt badawczy nogi `NOGA_05_OIE_CORE` (`v1.0 — RATYFIKOWANY 2026-12-28`).
- `docs/legs/ANEKS_05_OIE-1.md` — ratyfikowany aneks korygujący przyrząd S0 (`S0-FIX`) i domykający granicę strefy zamrożonej przed `S1..Sn`.
- `docs/legs/RAPORT_S0_NOGA05.md` — raport kalibracji S0 i zamrożenia nieprzezroczystego Sędziego `judges/judge_05_oie.py` (`TW-19: PASS`, STOP przed `S1`).
- `docs/legs/DZIENNIK_05_OIE.md` — dziennik przebiegów nogi `NOGA_05_OIE_CORE`.

## Twarde niezmienniki projektu

- Wykonawca metody nie modyfikuje plików w `judges/`, zamrożonych progów ani wcześniejszych raportów.
- Żadne twierdzenie nie wychodzi do `README.md` ani opisów zewnętrznych bez wpisu i artefaktu w `KSIEGA_TWIERDZEN.md`.
- Zmiana wspólnego kodu symulatora wymaga przeliczenia testów regresji dla zamkniętych werdyktów.
- Każde obejście ograniczeń zadania („bo technicznie test przepuszcza”) traktowane jest jako naruszenie i punkt `STOP`.
