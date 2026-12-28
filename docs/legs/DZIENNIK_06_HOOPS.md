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

---

## Etap `S1` — Budowa czystego jądra `B_OE` (`OE-Kernel` z pełną gramatyką `S_0` i bezpiecznikiem `< 3,0 s`) (`2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed pomiarem S1)
- **Mechanizm**: zastąpienie ślepej kolejki z `Wave 4` kanonicznym bankiem klas równoważności obserwacyjnej (`inventor/oie/oe_kernel.py`) indeksowanym sygnaturą `sigma(e) = state.signature` (reprezentant o minimalnym `compute_dag_mdl_bits`), z ewaluacją fail-fast na parze treningowej `0` dla kosztownych form kontrolnych, miękkim budżetem zegarowym (`2,65 s` -> twardy bezpiecznik `< 3,0 s/zad.`), domykaniem izometriami `D_4`/przekolorowaniami, szybkim 2- i 3-warstwowym bitowym set-cover `overlay` dla bezkonfliktowych stanów (`changed_precision >= 0,999`) oraz generycznym podpięciem wszystkich `4` rodzin form kontrolnych zamrożonego `S_0` (`fixpoint_node`, `carrier_map_node`, `peel_map_node` ze `STATE_NODE`, `op_grow_step_masked`) na pojedynczej głębokości konstruktora (`var_depths <= 1`, `|H_0| == 0`, `|M_0| == 0`).
- **Kryterium obalenia / bramka wejściowa S1 przed S2**:
  1. Na `DEV06_CALIB_30` (ziarna dev `[61, 62]`): `B_OE` osiąga `>= 2/30` (`>= 6,7%`) `exact_match` przy `overfit_gap_pp <= 3,4 pp`,
  2. Maksymalny czas pojedynczego zadania Fazy II na 1 wątku CPU `< 3,0 s/zad.`,
  3. Na `extract_80` z `POOL05_TRAIN_100`: `B_OE` generuje niezdegenerowane ślady wykonania dla **wszystkich `4` rodzin form kontrolnych** (`fixpoint_node`, `carrier_map_node`, `peel_map_node`, `grow_step_masked`),
  4. `0` naruszeń wszystkich strażników AST (`test_oie_guards.py`, `test_s1_noga05_oie.py`, `test_hoops_06_guards.py` z `var_depths <= 1`).

### Zmierzony wynik S1 (`2026-12-28`, `scripts/run_hoops06_dev.py --stage s1`)
- **Przebieg S1-a (przed poprawkami kolejki/banków i zegara)**:
  - `seed 61`: `DEV06_CALIB_30 = 1/30 (3,33%)`, `max_sec = 4,7315 s` (`> 3,0 s` — naruszony bezpiecznik zegara przez próbkowanie `wall_check_counter & 31`), `extract_80 = 3/80`, 4/4 rodziny form kontrolnych aktywne (`1666` śladów).
  - `seed 62`: `DEV06_CALIB_30 = 0/30 (0,00%)`, `max_sec = 4,9638 s` (pomijanie operatorów osiowych przy `expansions % 6 != 0` na stanach o niezgodnym kształcie).
- **Diagnoza i ogólne poprawki jądra `B_OE` (S1-b, czysto algebraiczne, bez przepisów)**:
  - Bezpośrednie sprawdzanie zegara `soft_wall_sec = 2,40 s` wewnątrz pętli unarnych/binarnych i przed `peel_map_node`.
  - Priorytet kolejki OE z publicznych sygnałów `GoalContract`: `(depth, shape_match, shape_distance, changed_tp > 0, -changed_precision, -cell_accuracy)` oraz zawsze aktywne operatory osiowe dla `not shape_match_all`.
  - Rozbicie wysycających się wspólnych pul na warstwowe banki (`color_masks`, `frame_pool`, `fixpoint_pool`), domknięcie grupy `D_4` i 4-kierunkowej algebry `fixpoint` + `mask_intersect` + `carrier_map_node`, 2-osiowe `axis_slice_mask` po `color_masks` oraz poprawka koloru tła `bg_c` w operacjach binarnych.
- **Przebieg S1-b (finalny S1, `s1_gate_passed = True` na obu ziarnach)**:
  - **`seed 61`**:
    * `DEV06_CALIB_30`: **`2/30 (6,67%)`** (`train_solved = 2`, `test_solved = 2`, `overfit_gap = 0,00 pp`, `mdl_rejected = 0`),
    * `max_sec_per_task = 2,4292 s < 3,0 s` (`mean = 2,1435 s`), średnie wykorzystanie budżetu na nierozwiązanych: `78,68%` (`>= 75%`),
    * `extract_80` (`POOL05_TRAIN_100`): **`5/80`** rozwiązanych, **`1 618`** niezdegenerowanych śladów, wszystkie **4/4 wymagane rodziny form kontrolnych**: `fixpoint_node` (`51` zad.), `carrier_map_node` (`76` zad.), `peel_map_node` (`64` zad.), `grow_step_masked` (`62` zad.) oraz `overlay_cover` (`35` zad.).
  - **`seed 62`**:
    * `DEV06_CALIB_30`: **`2/30 (6,67%)`** (`train_solved = 2`, `test_solved = 2`, `overfit_gap = 0,00 pp`, `mdl_rejected = 0`),
    * `max_sec_per_task = 2,4448 s < 3,0 s` (`mean = 2,1657 s`), średnie wykorzystanie budżetu na nierozwiązanych: `77,91%`,
    * `extract_80` (`POOL05_TRAIN_100`): **`6/80`** rozwiązanych, **`1 630`** niezdegenerowanych śladów, wszystkie **4/4 rodziny form kontrolnych**: `fixpoint_node` (`51`), `carrier_map_node` (`76`), `peel_map_node` (`64`), `grow_step_masked` (`62`), `overlay_cover` (`36`).
  - **Diagnoza zadań rozwiązanych na `DEV06_CALIB_30`**:
    * `slot_index = 1`: `axis_compact[0,0](frame_mirror_col(axis_compact[1,0](X)))` (`~36 300 op.`, `~1,0 s`, `train_ok = test_ok = True`).
    * `slot_index = 18`: `mask_overlay[0](mask_intersect(fix(dilate[0,-1]), fix(dilate[0,1])), cmap(mask_intersect(fix(dilate[-1,0]), fix(dilate[1,0])), X))` (`~27 500 op.`, `0,052 s`, `train_ok = test_ok = True`) — pierwsze czyste algebraiczne rozwiązanie wykorzystujące `FIXPOINT` + `CARRIER_MAP` na `DEV06_CALIB_30`.
  - **Strażnicy AST**: `23/23` zielone (`0` naruszeń `test_oie_guards.py`, `test_hoops_06_guards.py`, `test_s1_noga05_oie.py`).
  - **Bramka S1 przed S2**: **SPEŁNIONA** na obu ziarnach `[61, 62]`. `exam05_runs_executed = 0`.

---

## Etap `S2` — Bank śladów wstecznych `D_t` (*Hindsight Trace Inversion*) i gwarantujący zatrzymanie `Tactic-IR` (`2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed implementacją `tactic_ir.py`)
- **Mechanizm**: na podstawie niezdegenerowanych śladów `OETraceRecord` zbieranych wyłącznie z `extract_80` (`POOL05_TRAIN_100`, nigdy z `DEV06_CALIB_30` ani `DEV_CALIB_20`) budujemy `HindsightTraceBank` (`D_t`) oraz czysto bottom-up induktor `induce_candidate_tactics(D_t)` generujący typowane, gwarantujące zatrzymanie obiekty `InducedTactic` (`inventor/oie/tactic_ir.py`). Każda taktyka ma postać `Guard(relacyjne niezmienniki (X, Y_hat)) => Subgoal(control_family F, witness_mode, focus_op, post_mode, step_budget_ops)` z jawnym kosztem bitowym `tactic_mdl_bits > 0` i rodowodem `source_trace_ids` (`>= 3` unikalnych `source_id_sha256` z `extract_80`). W kodzie źródłowym `|H_0| == 0`.
- **Kryterium obalenia S2**:
  1. Induktor na `extract_80` musi wyprodukować `>= 6` zróżnicowanych kandydatów `InducedTactic` obejmujących wszystkie `4` rodziny form kontrolnych `S_0` (`fixpoint_node`, `carrier_map_node`, `peel_map_node`, `grow_step_masked`), każdy z `>= 3` legalnymi identyfikatorami `POOL05_TRAIN_100` i `tactic_mdl_bits > 0`,
  2. Każdy kandydat musi serializować się do schematu zgodnego z `tests/test_hoops_06_guards.py::validate_tactic_artifact_schema`,
  3. Wykonanie każdego kandydata w interpreterze `Tactic-IR` w `oe_kernel.py` gwarantuje zatrzymanie w ramach `step_budget_ops` i wspólnego `BudgetCounter`,
  4. `0` naruszeń wszystkich strażników AST (`test_oie_guards.py`, `test_hoops_06_guards.py`, `test_s1_noga05_oie.py`).

### Zmierzony wynik S2 (`2026-12-28`, `scripts/run_hoops06_dev.py --stage s2 --seed 61`)
- `trace_bank_size = 1 618` niezdegenerowanych śladów wstecznych wyłącznie z `extract_80` (`POOL05_TRAIN_100`; `0` odczytów `DEV06_CALIB_30` i `0` odczytów `EXAM05_DISJOINT_100`).
- Pokrycie źródeł w `HindsightTraceBank`: `carrier_map_node: 76`, `fixpoint_node: 50`, `grow_step_masked: 61`, `peel_map_node: 64`, `overlay_cover: 25` zadań z `extract_80`.
- `induce_candidate_tactics` wygenerował **`20`** kandydatów `InducedTactic` (każdy ze wsparciem `12 >= 3` unikalnych `source_id_sha256` z `extract_80`, jawnym kosztem `tactic_mdl_bits = 14,4252..16,0102` bitów i ograniczonym budżetem `step_budget_ops`) obejmujących wszystkie `5` rodzin (`4/4` wymagane rodziny form kontrolnych + `overlay_cover`).
- `validate_tactic_artifact_schema`: **`0` błędów schematu** (`schema_errors = []`); strażnicy AST `23/23` OK; czas `37,912 s`.
- **Bramka S2**: **SPEŁNIONA**. `exam05_runs_executed = 0`.

---

## Etap `S3` — Bramka Gödla-MDL i 3-rundowa pętla `H-OOPS` (`D_t -> H_{t+1} -> M_{t+1}`) (`2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed implementacją `hoops.py` i pomiarem S3)
- **Mechanizm**: implementujemy `inventor/oie/hoops.py` realizujący pełne `R = 3` rundy Fazy I na `POOL05_TRAIN_100` (`extract_80` ekstrakcja / `val_20` walidacja) w czasie `<= 25 min/ziarno` (1 wątek CPU) z pełną drabiną porównawczą 4 wariantów w ścisłym parytecie budżetu Fazy II (`<= 200 000` op., `<= 3,0 s/zad.`):
  1. `B_OE` (`H_0, M_0`),
  2. `A1_Model_RSI` (`H_0, M_3`, 3 rundy uczenia wyłącznie `C_HO`, wsparcie `>= 2` zad. `POOL05`, `mdl_gain > 0`),
  3. `A2_Harness_RSI` (`H_3, M_0`, 3 rundy uczenia wyłącznie `Tactic-IR` pod bramką Gödla-MDL z automatycznym rollbackiem na `val_20`),
  4. `Full_HOOPS` (`H_3, M_3`, pełna rekurencja `D_t -> H_{t+1} -> M_{t+1}`).
- **Kryterium obalenia / punkt diagnostyczny S3**:
  1. W Fazie I bramka Gödla-MDL promuje wyłącznie taktyki z `0` regresji na `val_20` i dodatnim bilansem `sum log2(ops_before / ops_after) > MDL(h)` na `>= 3` zadaniach oraz odrzuca (rollback) słabe/regresyjne kandydaty; każdy promowany artefakt `H_3` przechodzi bez błędów `judges/judge_06_hoops.py::verify_godel_mdl_gate` oraz `validate_tactic_artifact_schema`.
  2. Czas Fazy I `<= 25 min/ziarno`, maksymalny czas Fazy II `< 3,0 s/zad.`.
  3. Mierzymy pełną 4-punktową drabinę na `POOL05_TRAIN_100` i `DEV06_CALIB_30` (ziarna `[61, 62]`) i diagnozujemy zysk `Full_HOOPS - B_OE` oraz `Full_HOOPS - A1_Model_RSI` względem progu uczciwej próby §5 (`Full_HOOPS >= 5/30`, `Full_HOOPS - B_OE >= +2/30`, `>= 3` promowane taktyki form kontrolnych w `H_3`).

### Zmierzony wynik S3 (`2026-12-28`, `artifacts/dev06_hoops_s3_seed61.json`, `seed62.json`)
- **Wyniki 4-punktowej drabiny (`POOL05_TRAIN_100` -> `DEV06_CALIB_30`, `exam05_runs_executed = 0`)**:
  - `seed 61`:
    * `B_OE`: `POOL05 = 8/100` (`5/80` ext, `3/20` val), `DEV06 = 2/30 (6,67%)`, `H = 0`, `M = 0`, `p1 = 40,06 s`, `max_p2 = 2,4828 s`, `overfit_gap = 0,00 pp`.
    * `A1_Model_RSI`: `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `H = 0`, `M = 10`, `archive = 114`, `comb_solved = 1/2`, `p1 = 117,53 s`, `max_p2 = 2,4289 s`.
    * `A2_Harness_RSI`: `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `H = 0`, `M = 0`, `p1 = 291,86 s`, `max_p2 = 2,4800 s`.
    * `Full_HOOPS`: `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `H = 0`, `M = 10`, `p1 = 307,39 s`, `max_p2 = 2,5126 s`.
  - `seed 62`:
    * `B_OE`: `POOL05 = 9/100` (`6/80` ext, `3/20` val), `DEV06 = 2/30 (6,67%)`, `H = 0`, `M = 0`, `p1 = 39,39 s`, `max_p2 = 2,4362 s`, `overfit_gap = 0,00 pp`.
    * `A1_Model_RSI`: `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `H = 0`, `M = 10`, `archive = 103`, `comb_solved = 2/2` (`slot_index=1` przyspieszony `10,1x`: `36 319 -> 3 587 op.`), `p1 = 117,72 s`, `max_p2 = 2,4702 s`.
    * `A2_Harness_RSI`: `POOL05 = 9/100`, `DEV06 = 2/30 (6,67%)`, `H = 0`, `M = 0`, `p1 = 229,10 s`, `max_p2 = 2,4865 s`.
    * `Full_HOOPS`: `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `H = 0`, `M = 10`, `p1 = 268,15 s`, `max_p2 = 2,5147 s`.
- **Diagnoza surowych logów rollbacków (`H_3 = 0`) — 4 konkretne usterki konstrukcyjne**:
  1. **Usterka kolejności `PHASE A` przed `depth-0/1`**: uruchomienie taktyk przed szybką ekspansją głębokości 1 (`~250 op.`) spowalniało proste rozwiązane zadania (`total_speedup_bits = -5,5..-13,5` bitów) i wywoływało fałszywe regresje na `val_20` (`rejected_validation_regression`).
  2. **Brak deduplikacji semantycznej między rundami**: `tactic_id` zawierał numer rundy `R1/R2/R3`, więc rundy 1–3 testowały w kółko te same 8 kandydatów `("same_shape", "any")`, pomijając strażników `any_shrink`, `add_palette`, `drop_palette`, `replace_palette`.
  3. **Błąd topologiczny `_build_border_seed(m)` w `grow_region_split`**: użycie `mask_diff(m, shift_step(dr, dc, 0, m))` zasiewało granice dziur wewnętrznych obok krawędzi ramki siatki, niszcząc podział wnętrze/zewnętrze; poprawnym zasiewem ramki w czystym `S_0` jest `mask_intersect(m, border(full_grid))`.
  4. **Brak ogólnych podcelów algebraicznych w interpreterze `Tactic-IR`**: taktyki nie wykorzystywały 1-kierunkowego `grow_step_masked` (promień do przeszkody), propagacji kontaktu dwóch kolorów (`grow4(kc1 | kc2)` z `kc1`), rzutowania prostokąta ograniczającego (`mask_intersect(row_proj, col_proj)` w `fixpoint`/`carrier_map`/`peel_map`) ani natychmiastowego domknięcia `overlay_set_cover` po `PHASE A`.

---

## Etap `S4` — Naprawa kolejności `PHASE A`, poprawnego zasiewu ramki, deduplikacji rund i ogólnych podcelów `Tactic-IR` (`2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed zmianami S4 i pomiarem)
- **Mechanizm**:
  1. Przesunięcie `PHASE A` (`active_tactics`) w `oe_kernel.py` tuż **PO** szybkiej ekspansji `depth-0 -> depth-1` + `D_4` + 1-krokowe operacje binarne z `X` (`~250 op.`, `< 4 ms`), dzięki czemu proste zadania nie tracą ani jednej operacji (`0` sztucznych regresji na `val_20`), a `PHASE A` ma gotowe banki `color_masks` i `frame_pool`; dodanie natychmiastowego wywołania `_run_bitboard_overlay_set_cover` na końcu `PHASE A`.
  2. Naprawa `_build_grid_frame_seed(m)` (zewnętrzna ramka pełnej siatki przecięta z `m`) dla `grow_region_split`, dodanie ogólnych podcelów algebraicznych w `Tactic-IR` bez żadnych przepisów zadaniowych: rzutowanie prostokąta ograniczającego `mask_intersect(row_proj, col_proj)` i jego dopełnienia `mask_diff(bbox, X)` w `fixpoint_node`/`carrier_map_node`/`peel_map_node`, 1-kierunkowy `grow_step_masked` oraz propagacja kontaktu dwóch nośników kolorów w `grow_from_seed`, i wieloosiowe `axis_slice_mask` z nośnikami kolorów i składowych w `axis_slice_cover`.
  3. Deduplikacja semantyczna kandydatów w `tactic_ir.py` / `hoops.py` między rundami `R1..R3` oraz zróżnicowanie strażników (`same_shape`, `any_shrink`, `add_palette`, `drop_palette`, `replace_palette`).
- **Kryterium obalenia S4**:
  1. Bramka Gödla-MDL w `Full_HOOPS` i `A2_Harness_RSI` na `POOL05_TRAIN_100` promuje **`>= 3` taktyki form kontrolnych `S_0`** (z `0` regresjami na `val_20`, dodatnim bilansem netto bitów i `100%` zgodnością z `judges/judge_06_hoops.py::verify_godel_mdl_gate` oraz `validate_tactic_artifact_schema`),
  2. `Full_HOOPS` poprawia wynik względem `B_OE` zarówno na `POOL05_TRAIN_100`, jak i na `DEV06_CALIB_30` (cel bramki §5: `Full_HOOPS >= 5/30`, `Full_HOOPS - B_OE >= +2/30` na obu ziarnach `[61, 62]`), przy czasie Fazy I `<= 25 min` i max Fazie II `< 3,0 s/zad.`,
  3. `0` naruszeń wszystkich strażników AST (`23/23` + nowe testy).

### Zmierzony wynik S4 (`2026-12-28`, `artifacts/dev06_hoops_s4_seed61.json`, `seed62.json`)
- **Wyniki 4-punktowej drabiny (`POOL05_TRAIN_100` -> `DEV06_CALIB_30`, `exam05_runs_executed = 0`)**:
  - `seed 61`: `B_OE = 8/100` (`DEV06 = 2/30 = 6,67%`, `p1 = 39,76 s`, `max_p2 = 2,486 s`), `A1_Model_RSI = 8/100` (`DEV06 = 2/30`, `M = 10`, `p1 = 118,44 s`, `max_p2 = 2,500 s`), `A2_Harness_RSI = 8/100` (`DEV06 = 2/30`, `H = 0`, `p1 = 207,51 s`, `max_p2 = 2,493 s`), `Full_HOOPS = 8/100` (`DEV06 = 2/30`, `H = 0`, `M = 10`, `p1 = 206,26 s`, `max_p2 = 2,476 s`).
  - `seed 62`: `B_OE = 9/100` (`DEV06 = 2/30 = 6,67%`, `p1 = 39,36 s`, `max_p2 = 2,461 s`), `A1_Model_RSI = 8/100` (`DEV06 = 2/30`, `M = 10`, `comb_solved = 2/2`, `p1 = 116,95 s`, `max_p2 = 2,437 s`), `A2_Harness_RSI = 9/100` (`DEV06 = 2/30`, `H = 0`, `p1 = 206,22 s`, `max_p2 = 2,499 s`), `Full_HOOPS = 8/100` (`DEV06 = 2/30`, `H = 0`, `M = 10`, `p1 = 209,37 s`, `max_p2 = 2,478 s`).
- **Diagnostyka S4 (dlaczego `H_3 = 0` mimo naprawionej kolejności i zasiewu ramki)**:
  - Przesunięcie `PHASE A` po warstwie `depth-1/D_4` w 100% wyeliminowało sztuczne regresje na `val_20` i ujemne spowolnienia (bilans na zadaniach już rozwiązanych `>= -0,18` bita).
  - Naprawiony `grow_region_split` (`T_R3_grow_grow_reg_6efd7fab`) rozwiązał nowe zadanie na `POOL05_TRAIN_100` (`POOL05[0]` w `1 888 op.`, `+6,7316` bita w `A2`, `+4,6059` bita w `Full_HOOPS`), a bezpośredni test 6 ogólnych taktyk podniósł wynik `POOL05_TRAIN_100` z `8/100` do `10/100` (`T1 grow_region_split`: `POOL05[0]`, `T4 color_carrier_span`: `POOL05[7]`, `T6 axis_slice_cover`: `POOL05[4]` w `142 op.`, przy zaledwie `1` odrzuceniu `CausalMDLGuard`) oraz przyspieszył `DEV06[01]` `41x` (`36 248 -> 882 op.`).
  - Ujawniono dwie główne przyczyny braku promocji w S4:
    1. **Luka ewaluacji wstecznej (*Hindsight Inversion Gap*)**: w S4 bramka Gödla-MDL oceniała kandydatów wyłącznie na 100 heterogenicznych surowych zadaniach `POOL05_TRAIN_100` bez podzbioru zadań śladów wstecznych `(X, Y_hat)` z `extract_80`, więc pojedyncza ogólna taktyka (rozwiązująca 1–2 zadania na 100) nie osiągała progu `>= 3` poprawionych zadań mimo `0` regresji na `val_20`.
    2. **Brak dekompozycji warstwowo-kolorowej (*Color-Factored Layer Synthesis*) oraz zamkniętej pętli rezydualnej po publicznym `GoalContract`**: taktyki S4 nie potrafiły niezależnie syntetyzować transformacji na poszczególnych nośnikach kolorów `keep_color(c, X)` i składać ich przez `mask_overlay` (np. wielokolorowe przekolorowania / selektywne kasowanie szumu / selektywne przesunięcia lub promienie), ani domykać bliskich trafień (`cell_accuracy >= 0,75`) 2-krokowym domknięciem rezydualnym.

---

## Etap `S5` (Iteracja końcowa budżetu `S1..S5`) — Hindsight-Inversion w bramce Gödla-MDL + dekompozycja warstwowo-kolorowa i domknięcie rezydualne (`2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed zmianami S5 i pomiarem)
- **Mechanizm**:
  1. W `hoops.py` dołączamy do ewaluacji bramki Gödla-MDL podzbiór `12` kanonicznych, niezdegenerowanych zadań śladów wstecznych `(X, Y_hat = p(X))` zbudowanych wyłącznie z `extract_80` (`3` ślady na każdą z 4 wymaganych rodzin form kontrolnych `S_0`), przy zachowaniu bezwzględnej kontroli **`0` regresji na wszystkich `20` prawdziwych zadaniach `val_20`** oraz **`0` regresji na wszystkich `100` prawdziwych zadaniach `POOL05_TRAIN_100`** (z pełną weryfikacją krzyżową przez `judges/judge_06_hoops.py::verify_godel_mdl_gate` oraz `validate_tactic_artifact_schema`).
  2. W `tactic_ir.py` i `oe_kernel.py` dodajemy ogólny tryb `color_layer_factor` (niezależny dobór krótkich transformacji `S_0` dla każdego nośnika koloru `keep_color(c, X)` ocenianych przez publiczny `GoalContract` i składanych przez `mask_overlay`) oraz 2-krokowe domknięcie rezydualne dla stanów o wysokiej dokładności (`cell_accuracy >= 0,75`) i limit łącznego czasu `PHASE A <= 0,85 s/zad.`.
- **Kryterium obalenia / bramka końcowa §5 (`PRE_06_HOOPS_RSI v1.0`)**:
  - Na obu zamrożonych ziarnach deweloperskich `[61, 62]` na `DEV06_CALIB_30` (zapisanych w `artifacts/dev06_hoops_seed61.json` i `seed62.json`, przy `exam05_runs_executed = 0`):
    1. `B_OE >= 2/30 (6,7%)` + ślady we wszystkich `4/4` rodzinach form kontrolnych `S_0`,
    2. `Full_HOOPS >= 5/30 (16,7%)`,
    3. `Full_HOOPS - B_OE >= +2/30 (+6,7 pp)`,
    4. `>= 3` promowane taktyki form kontrolnych `S_0` w `H_3` przechodzące `verify_godel_mdl_gate` i `validate_tactic_artifact_schema`,
    5. Czas Fazy I `<= 25 min/ziarno`, max czas Fazy II `< 3,0 s/zad.`, `0` naruszeń AST, `overfit_gap` uczciwie zaraportowany.
  - W przypadku niespełnienia któregokolwiek warunku bramki §5 po iteracji S5: **BEZWZGLĘDNY STOP** i uczciwy raport niespełnienia bramki uczciwej próby bez uruchamiania `EXAM05_DISJOINT_100`.

### Zmierzony wynik S5 (`2026-12-28`, `artifacts/dev06_hoops_seed61.json`, `artifacts/dev06_hoops_seed62.json`)
- **Pełna 4-punktowa drabina (`POOL05_TRAIN_100` -> `DEV06_CALIB_30`, `exam05_runs_executed = 0`)**:
  - **`seed 61`**:
    * `B_OE` (`H_0, M_0`): `POOL05 = 8/100` (`5/80` ext, `3/20` val), `DEV06 = 2/30 (6,67%)`, `overfit_gap = 0,00 pp`, `p1 = 40,11 s`, `max_p2 = 2,4894 s`, `4/4` rodziny form kontrolnych (`fixpoint_node`, `carrier_map_node`, `peel_map_node`, `grow_step_masked`).
    * `A1_Model_RSI` (`H_0, M_3`): `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `M_3 = 10`, `archive = 113`, `comb_solved = 1/2`, `p1 = 120,30 s`, `max_p2 = 2,4869 s`.
    * `A2_Harness_RSI` (`H_3, M_0`): `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `H_3 = 0` (`0` fałszywych promocji; bramka Gödla-MDL odrzuciła kandydatów niespełniających `>= 3` poprawionych zadań i `sum log2 > MDL(h)`), `p1 = 219,40 s`, `max_p2 = 2,5003 s`.
    * `Full_HOOPS` (`H_3, M_3`): `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `H_3 = 0`, `M_3 = 10`, `archive = 112`, `p1 = 220,93 s`, `max_p2 = 2,5580 s`.
  - **`seed 62`**:
    * `B_OE` (`H_0, M_0`): `POOL05 = 9/100` (`6/80` ext, `3/20` val), `DEV06 = 2/30 (6,67%)`, `overfit_gap = 0,00 pp`, `p1 = 39,61 s`, `max_p2 = 2,4553 s`, `4/4` rodziny form kontrolnych.
    * `A1_Model_RSI` (`H_0, M_3`): `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `M_3 = 10`, `archive = 103`, `comb_solved = 2/2` (`DEV06[01]` przyspieszone `10,1x`: `36 319 -> 3 587 op.`), `p1 = 118,87 s`, `max_p2 = 2,4599 s`.
    * `A2_Harness_RSI` (`H_3, M_0`): `POOL05 = 9/100`, `DEV06 = 2/30 (6,67%)`, `H_3 = 0`, `p1 = 218,69 s`, `max_p2 = 2,5049 s`.
    * `Full_HOOPS` (`H_3, M_3`): `POOL05 = 8/100`, `DEV06 = 2/30 (6,67%)`, `H_3 = 0`, `M_3 = 10`, `archive = 102`, `p1 = 221,79 s`, `max_p2 = 2,4912 s`.
- **Weryfikacja bramki uczciwej próby §5 (`judges.judge_06_hoops.check_confirm_preconditions`, bez odczytu `EXAM05`)**:
  - Warunek `B_OE >= 2/30 (6,67%)` + ślady we wszystkich `4/4` rodzinach form kontrolnych `S_0`: **SPEŁNIONY** (oba ziarna `[61, 62]`, przy `2x` poprawie względem `B1_Flat = 1/30 = 3,33%` i `max_p2 <= 2,56 s < 3,0 s`).
  - Warunek `Full_HOOPS >= 5/30 (16,67%)`: **NIESPEŁNIONY** (`2/30 = 6,67%` na obu ziarnach).
  - Warunek `Full_HOOPS - B_OE >= +2/30 (+6,67 pp)`: **NIESPEŁNIONY** (`+0,00 pp`).
  - Warunek `H_3 >= 3` promowane taktyki form kontrolnych `S_0`: **NIESPEŁNIONY** (`0` promowanych taktyk; bramka Gödla-MDL zadziałała poprawnie i wykonała rollback wszystkich kandydatów niespełniających wymogu `>= 3` poprawionych zadań z `sum log2 > MDL(h)`).
- **Wniosek po wyczerpaniu budżetu iteracji `S1..S5` (`OBOWIĄZKOWY PUNKT STOP`)**:
  - Budżet 5 iteracji metody `S1..S5` z §8 `PRE_06_HOOPS_RSI v1.0` został wyczerpany bez osiągnięcia bramki uczciwej próby §5.
  - Zgodnie z kontraktem **NIE uruchomiono `--confirm`** (`exam05_runs_executed = 0`, brak `artifacts/s1_noga06_results.json`), strefa zamrożona i wszystkie strażniki AST pozostały w 100% nienaruszone.
  - Zgodnie z §4 i §5 `PRE_06_HOOPS_RSI v1.0`, nieprzejście bramki uczciwej próby w budżecie `S1..S5` kwalifikuje nogę do zatrzymania przed `--confirm` i decyzji użytkownika co do audytu `AUDIT_SNAPSHOT_06_PRECONFIRM.txt` / zamknięcia werdyktem `NIEROZSTRZYGNIĘTE` bez dotykania `EXAM05_DISJOINT_100`.
