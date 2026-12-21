# Katalog Nóg Projektu (`KATALOG_NOG.md`)

## Wykaz nóg

| Noga | Zakres | Status | Główne dokumenty / artefakty | Uwagi |
|---|---|---|---|---|
| `SETUP_00` | Inicjalizacja repozytorium Git, `.venv` (Python 3.12), struktury katalogów (`inventor/` vs `judges/`), ksiąg i eksportera audytu. | `PASS` | `docs/legs/RECON_00_SETUP.md`, `scripts/env_info.py`, `scripts/export_audit.py` | Commit `06e0179a` (`STAN_BAZOWY: PUSTY_KATALOG`); zdalne `origin` podłączone w `a33b2a3f`. |
| `R0` / `R1` (import zewnętrzny) | Weryfikacja zastanego archiwum `Impuls_Model_01.zip` i zewnętrznego `wynik.json`. | `CLOSED-BY-RECON` | `docs/legs/RECON_00_SETUP.md` | Brak plików zewnętrznego prototypu (`STAN_BAZOWY: PUSTY_KATALOG`); bazowy symulator R0 zbudowano od zera w `NOGA_R0_SIM_VIEWER`. |
| `NOGA_R0_SIM_VIEWER` | Implementacja dwusilnikowego symulatora `sim/`, 3 presetów, testów wierności fizyki (`tests/test_sim_r0.py`), benchmarku CPU (`scripts/bench_sim.py`) i wizualizatora (`viewer/` + `scripts/run_viewer.py`). | `PASS` | `docs/legs/RAPORT_R0_SIM_VIEWER.md`, `artifacts/bench_r0_sim.json`, `tests/test_sim_r0.py` | Commit `02729c78`; 13/13 testów `unittest` `OK`, `simulate_bitboard` `15 029,84 sym./s` (`25×15`) i `16 530,63 sym./s` (`10×8`), zero zewnętrznych zależności. |
| `NOGA_R0B_FRIENDLY_VIEWER` | Przebudowa wizualizatora na „Stół Odkryć” (3 akty na planszy `14×8` w `sim/tours.py`, endpoint `/api/tours`, wizualne kafelki wzoru i werdykt Sędziego) oraz porządki audytowe ksiąg R0. | `PASS` | `docs/legs/RAPORT_R0B_FRIENDLY_VIEWER.md`, `sim/tours.py`, `tests/test_viewer_tours.py` | 18/18 testów `unittest` `OK` przy 100% wstecznej zgodności API R0 i bez zmian w `sim/grid.py` ani `judges/`. |
| `NOGA_01_HRA` | Pierwsza noga badawcza w przestrzeni `inventor/` z zamrożonym sędzią w `judges/`. | `PASS` | `docs/legs/PRE_01_HRA.md`, `docs/legs/RAPORT_S0_NOGA01.md`, `docs/legs/DZIENNIK_01_HRA.md`, `docs/legs/RAPORT_01_HRA.md`, `artifacts/s1_noga01_results.json` | Commit `b656a9b4` (`TW-03: PASS` po audycie niezależnym). Bieg konfirmacyjny S1 (`101..105`): `B0=6,67%`, `B1=6,67%`, `Abl_NoResidual=6,67%`, `Abl_NoExapt=36,67%`, `Inventor_HRA=100,00%`, oba klocki `5/5` (`+93,33 pp` vs próg `25,00 pp`). Zidentyfikowane nasycenie Fazy II (`100,00%`) i granice ręcznego rusztowania `composer.py`/`router.py` wyznaczają punkt wyjścia dla `NOGA_02_RSI`. |
| `NOGA_02_RSI` | Rekurencyjne samodoskonalenie operatorów konstruktora (`SpliceMotifOp`), przycinania biblioteki, heurystyki oceny i kolejności diagnostycznych sond `probe_case` bez darmowego `check_case_set` i bez ręcznych gniazd. | `OCZEKUJE NA AUDYT WERDYKTU S1` | `docs/legs/RECON_02_RSI.md`, `docs/legs/PRE_02_RSI.md`, `docs/legs/RAPORT_S0_NOGA02.md`, `docs/legs/DZIENNIK_02_RSI.md`, `docs/legs/RAPORT_02_RSI.md`, `artifacts/s0_noga02_calibration.json`, `artifacts/s1_noga02_results.json` | `TW-12: PASS` (S0, commit `42d2043a`); jednorazowy bieg konfirmacyjny S1 (`201..205`): `B0=6,67%`, `B1=3,33%`, `Abl_NoMacro=13,33%`, `Abl_NoHeur=56,67%` (`2055,3` wyw./zal.), `Gen1=46,67%` (`1267,6`), `Gen2=51,66%` (`1354,1`); werdykt mechaniczny `PRE_02_RSI v1.0`: `PASS` (`+45,00 pp` vs `B0`, `+48,33 pp` vs `B1`, `Gen2 > Gen1 > Gen0`, `-39,3%` wywołań/zal.). Propozycja `TW-13` (z uczciwą analizą przewagi `Abl_NoHeur` o `+5,01 pp` kosztem `+51,8%` wywołań/zadanie) czeka na niezależny audyt. |

## Parking

Pomysły i etapy celowo odłożone poza bieżącą ścieżkę krytyczną wraz z jednoznacznym wyzwalaczem powrotu:

| Pozycja | Cel | Wyzwalacz powrotu |
|---|---|---|
| `wolna_zabawa_empowerment` | Eksploracja autonomiczna oparta na empowerment / wewnętrznej motywacji. | Zamknięcie stabilnej bazy `R0`–`R4` z werdyktami `PASS` oraz zdefiniowanie niezależnego, zamrożonego sędziego w `judges/` odpornego na trywialną maksymalizację metryki. |
| `GNN_R5` | Grafowe sieci neuronowe z użyciem opcjonalnej grupy `gnn = ["torch>=2.2"]`. | Wyczerpanie możliwości metod w czystej bibliotece standardowej (`R0`–`R4`) poparte zamkniętym raportem błędu/limitu oraz ustanowionym benchmarkiem CPU dla `R0`–`R4`. |
| `transfer_fizyki_R6` | Przeniesienie metod między różnymi reżimami lub prawami fizyki symulatora. | Pozytywne, zamknięte werdykty `PASS` w domenie bazowej oraz przygotowanie zamrożonego zestawu testowego konfirmacyjnego dla nowej fizyki bez modyfikacji wstecznej `judges/`. |
