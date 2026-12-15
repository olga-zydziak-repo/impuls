# Katalog Nóg Projektu (`KATALOG_NOG.md`)

## Wykaz nóg

| Noga | Zakres | Status | Główne dokumenty / artefakty | Uwagi |
|---|---|---|---|---|
| `SETUP_00` | Inicjalizacja repozytorium Git, `.venv` (Python 3.12), struktury katalogów (`inventor/` vs `judges/`), ksiąg i eksportera audytu. | `ZAMKNIĘTA (SETUP)` | `docs/legs/RECON_00_SETUP.md`, `scripts/env_info.py`, `scripts/export_audit.py` | `STAN_BAZOWY: PUSTY_KATALOG` — brak zastanego prototypu `R0`. |
| `R0` / `R1` (import zewnętrzny) | Weryfikacja zastanego archiwum `Impuls_Model_01.zip` i zewnętrznego `wynik.json`. | `ZASTĄPIONA_PRZEZ_R0_SIM` | `docs/legs/RECON_00_SETUP.md` | Brak plików zewnętrznego prototypu (`STAN_BAZOWY: PUSTY_KATALOG`); bazowy symulator R0 zbudowano od zera w `NOGA_R0_SIM_VIEWER`. |
| `NOGA_R0_SIM_VIEWER` | Implementacja dwusilnikowego symulatora `sim/`, 3 presetów, testów wierności fizyki (`tests/test_sim_r0.py`), benchmarku CPU (`scripts/bench_sim.py`) i wizualizatora (`viewer/` + `scripts/run_viewer.py`). | `PASS` | `docs/legs/RAPORT_R0_SIM_VIEWER.md`, `artifacts/bench_r0_sim.json`, `tests/test_sim_r0.py` | 13/13 testów `unittest` `OK`, `simulate_bitboard` `15 029,84 sym./s` (`25×15`) i `16 530,63 sym./s` (`10×8`), zero zewnętrznych zależności. |
| `NOGA_01_HRA` | Pierwsza noga badawcza w przestrzeni `inventor/` z zamrożonym sędzią w `judges/`. | `RECON` | (oczekuje na `RECON_01_` i `PRE_01_`) | Nie otwarto jeszcze fazy implementacji ani przebiegów konfirmacyjnych. |

## Parking

Pomysły i etapy celowo odłożone poza bieżącą ścieżkę krytyczną wraz z jednoznacznym wyzwalaczem powrotu:

| Pozycja | Cel | Wyzwalacz powrotu |
|---|---|---|
| `wolna_zabawa_empowerment` | Eksploracja autonomiczna oparta na empowerment / wewnętrznej motywacji. | Zamknięcie stabilnej bazy `R0`–`R4` z werdyktami `PASS` oraz zdefiniowanie niezależnego, zamrożonego sędziego w `judges/` odpornego na trywialną maksymalizację metryki. |
| `GNN_R5` | Grafowe sieci neuronowe z użyciem opcjonalnej grupy `gnn = ["torch>=2.2"]`. | Wyczerpanie możliwości metod w czystej bibliotece standardowej (`R0`–`R4`) poparte zamkniętym raportem błędu/limitu oraz ustanowionym benchmarkiem CPU dla `R0`–`R4`. |
| `transfer_fizyki_R6` | Przeniesienie metod między różnymi reżimami lub prawami fizyki symulatora. | Pozytywne, zamknięte werdykty `PASS` w domenie bazowej oraz przygotowanie zamrożonego zestawu testowego konfirmacyjnego dla nowej fizyki bez modyfikacji wstecznej `judges/`. |
