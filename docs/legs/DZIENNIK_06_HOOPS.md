# DZIENNIK_06_HOOPS — Dziennik przebiegów nogi `NOGA_06_HOOPS_RSI`

- **Kontrakt**: `docs/legs/PRE_06_HOOPS_RSI.md` (`v1.0 — RATYFIKOWANY 2026-12-28`)
- **Zwiad poprzedzający**: `docs/legs/ZWIAD_06_RSI_SYNTHESIS.md`
- **Ziarna kalibracyjne S0**: `[61, 62, 63, 64, 65]`
- **Ziarna deweloperskie S1..S5 (`DEV06_CALIB_30`)**: `[61, 62]`
- **Ziarna konfirmacyjne (`EXAM05_DISJOINT_100`)**: `[601, 602, 603, 604, 605]`
- **Zasada rygoru (append-only)**: każdy przebieg kalibracyjny S0, deweloperski S1..S5 oraz jednorazowy konfirmacyjny jest logowany tutaj wraz z nieudanymi lub przerwanymi próbami.

---

## Wpis Nr 0 — Otwarcie nogi `NOGA_06_HOOPS_RSI` i zamrożenie dokumentacji przed `S0` (`2026-12-28`)

- **Commit bazowy**: `4c4a18f` (czyste drzewo `main...origin/main`, wszystkie poprzednie nogi `01..05` zamknięte, `0` otwartych nóg, `96/96` testów `unittest` zielonych).
- **Dokumentacja zapisana przed uruchomieniem jakichkolwiek pomiarów S0**:
  - `docs/legs/ZWIAD_06_RSI_SYNTHESIS.md` (baza faktów, cmentarz 6 odrzuconych dróg, 3 karty kierunków, wybór `H-OOPS`, parking z wyzwalaczami),
  - `docs/legs/PRE_06_HOOPS_RSI.md` (`v1.0 — RATYFIKOWANY 2026-12-28`),
  - `KATALOG_NOG.md` (`NOGA_06_HOOPS_RSI` otwarta jako jedyna aktywna noga — `OTWARTA — etap S0`),
  - `KSIEGA_TWIERDZEN.md` (`TW-21` dodany ze statusem `NIE SPRAWDZONE`),
  - `KSIEGA_PREDYKCJI.md` (wiersz z `2026-12-28` dla `NOGA_06_HOOPS_RSI`, `P(PASS) = 0,42`).
- **Stan izolacji**: `exam05_runs_executed = 0`; brak jakichkolwiek zmian algorytmicznych w `inventor/oie/` (stan `72eee7c` nietknięty).

---

## Wpis Nr 1 — Zatwierdzona kalibracja `S0.1–S0.4` i zamrożenie przyrządów `NOGA_06_HOOPS_RSI` (`s0_verdict = PASS`, `2026-12-28`)

- **Próba pośrednia (przerwana błędem klucza)**: `.\.venv\Scripts\python.exe -m judges.judge_06_hoops --calibrate-s0 --freeze-s0 --workers 10` (`33 s`, `KeyError: 'permuted_test_solved'` w S0.3 — naprawiono nazwę klucza z `run_s0_negative_control` na `'test_solved'`).
- **Zatwierdzony bieg `S0`**: `.\.venv\Scripts\python.exe -m judges.judge_06_hoops --calibrate-s0 --freeze-s0 --workers 10` (`181,714 s`, `s0_verdict = PASS`, `exam05_runs_executed = 0`).
- **Artefakt kalibracji**: `artifacts/s0_noga06_calibration.json` (`SHA-256 = 664d4b8ef1a80858f8b4a2a6363432798d69bc119812a0dd29fe65536b93c9bd`).
- **Rozłączność podziałów (`seed = 202606`, `judges/hoops06_splits.json`, `judges/_arc_agi_1_hoops06_dev30.bin`)**:
  - `EXAM05_DISJOINT_100 = 100`, `POOL05_TRAIN_100 = 100` (`extract_80 = 80`, `val_20 = 20`), `DEV_CALIB_20 = 20`, `DEV06_CALIB_30 = 30`.
  - **`0` wspólnych ID** pomiędzy wszystkimi parami zbiorów (`exam05_vs_{pool05,dev20,dev30,frozen220} = 0`, `pool05_vs_{dev20,dev30} = 0`, `dev20_vs_dev30 = 0`, `dev30_vs_frozen220 = 0`, `pool_extract80_vs_val20 = 0`).
- **S0.1 — Strażniki AST i punkt odniesienia `B1_Flat` (`passed = True`)**:
  - `oie05_ast_violations = []`, `hoops06_ast_violations = []` (skaner AST głębokości konstruktorów `<= 1` z propagacją `var_depths` po `ast.Name` + strażnik pustego `H_0`).
  - `B1_Flat` na `DEV_CALIB_20` (ziarno `61`): **`1/20 = 5,00%`** (`overfit_gap = 0,00 pp`, `util = 100,0%`, `2,5422 s/zad.` — dokładne odtworzenie `1/20` w tolerancji `0`).
  - `B1_Flat` na `DEV06_CALIB_30`: ziarno `61` **`1/30 = 3,3333%`** (`2,8109 s/zad.`), ziarno `62` **`1/30 = 3,3333%`** (`2,9385 s/zad.`), średnia **`3,3333%`**, `overfit_gap = 0,00 pp`.
- **S0.2 — Kontrola pozytywna bramki Gödla-MDL (`passed = True`)**:
  - Syntetyczna mini-pula `6` zadań (`SYN_G_00..05`): `ops_before = [1175, 1941, 1194, 1196, 1234, 1548]` $\to$ `ops_after = [4, 8, 12, 16, 20, 24]`.
  - `promoted = True`, `rollback_executed = False`, `improved_task_count = 6 >= 3`, `total_speedup_bits = 40,9401 > tactic_mdl_bits = 14,0` (`net_godel_mdl_bits = +26,9401`), `mean_speedup_factor = 139,47×` (`>= 2×`).
- **S0.3 — Kontrola negatywna bramki Gödla-MDL i `CausalMDLGuard` (`passed = True`)**:
  - Permutacja `(X, Y)`: `permuted_promoted_count = 0`, `permuted_rollback = True`.
  - Wstrzyknięta regresja `1` zadania walidacyjnego (`V0`): `injected_regression_promoted_count = 0`, `injected_regression_rollback = True` (`rejected_validation_regression`).
  - `CausalMDLGuard`: `causal_mdl_memorizer_rejected = True`, `causal_mdl_permuted_test_solved = 0`.
- **S0.4 — Kalibracja `sigma_seed` dla `B1_Flat` na `POOL05_TRAIN_100` (`[61, 62, 63, 64, 65]`)**:
  - Wyniki po ziarnach: `[6,0%, 5,0%, 6,0%, 6,0%, 6,0%]` $\to$ średnia **`5,80%`**, **`sigma_seed = 0,4472 pp`** (`ddof = 1`, `overfit_gap = 0,00 pp`).
  - **Zamrożone progi liczbowe (`PRE_06_HOOPS_RSI v1.0`)**:
    * `PASS`: `Full_HOOPS >= 14,0%`, `Full_HOOPS - B_OE >= max(+4,0 pp, 2 * 0,4472) = +4,0000 pp`, `Full_HOOPS - A1_Model_RSI >= max(+3,0 pp, 2 * 0,4472) = +3,0000 pp`.
    * `ŚMIERĆ`: `Full_HOOPS < 10,0%` LUB (`Full_HOOPS - B_OE < +2,0 pp` ORAZ `Full_HOOPS - A1_Model_RSI < +1,5 pp`) LUB `Full_HOOPS < B_OE - max(1,0 pp, 0,4472) = B_OE - 1,0000 pp`.
- **Zamrożony manifest `judges/FROZEN_MANIFEST_06.json`** (+ dopisany `judges/judge_06_hoops.py` do `judges/FROZEN_MANIFEST.json`, przy nienaruszonych `15` wcześniejszych `.py` i `7` `frozen_artifacts`):
  - `judges/judge_06_hoops.py`: `1eeb00c7573b712e11dfa4824a3e5b88017b0e3d7571aee0e4d30a3a34eb46e9`
  - `judges/_arc_agi_1_hoops06_dev30.bin`: `927ead955f4b1623d228daf8343eb0784b77e04841bfad54daeb902c5c3d7de3`
  - `judges/hoops06_splits.json`: `a01b1200c2d6463d5df6ed95b554c93353bcb8ebb5f5b831fe1b194a7c9a71c0`
  - `tests/test_hoops_06_guards.py`: `9b034b3822cc37a69464f64ec725711a42b82fdb1b4e7455d07447618681bee2`
  - `artifacts/s0_noga06_calibration.json`: `664d4b8ef1a80858f8b4a2a6363432798d69bc119812a0dd29fe65536b93c9bd`
- **OBOWIĄZKOWY PUNKT `STOP` PO `S0`**: nie rozpoczęto prac nad `S1..S5`; brak zmian w `inventor/oie/`; `exam05_runs_executed = 0`.
