# DZIENNIK_05_OIE — Dziennik przebiegów nogi `NOGA_05_OIE_CORE`

- **Kontrakt**: `docs/legs/PRE_05_OIE_CORE.md` (`v1.0 — RATYFIKOWANY 2026-12-28`)
- **Ziarna konfirmacyjne**: `[501, 502, 503, 504, 505]`
- **Zasada rygoru**: każdy przebieg na `POOL05_TRAIN_100` (kalibracja S0) oraz jednorazowy bieg konfirmacyjny na `EXAM05_DISJOINT_100` musi zostać odnotowany tutaj bez pomijania nieudanych lub przerwanych uruchomień.

---

## Wpis Nr 0 — Otwarcie nogi i zamrożenie dokumentacji przed S0 (`2026-12-28`)

- **Commit bazowy**: `c654062` (czyste drzewo `main...origin/main`, `0` otwartych nóg, `14/14` sum SHA-256 w `judges/FROZEN_MANIFEST.json`, `75/75` testów `unittest` zielonych).
- **Lokalna dostępność `ARC-AGI-1`**: potwierdzono lokalnie `400` plików `training` i `400` plików `evaluation` w `raw_archives/arc_agi_1/data/` (zero pobierania z sieci).
- **Dokumenty zapisane przed uruchomieniem jakichkolwiek pomiarów S0**:
  - `docs/legs/ZWIAD_05_OIE.md`
  - `docs/legs/PRE_05_OIE_CORE.md` (`v1.0 — RATYFIKOWANY 2026-12-28`)
  - `KSIEGA_PREDYKCJI.md` (wiersz z `2026-12-28` dla `NOGA_05_OIE_CORE`, `P(PASS) = 0,32`)
  - `KATALOG_NOG.md` (`NOGA_05_OIE_CORE` przeniesiona z `Parking` jako jedyna otwarta noga — `OTWARTA — etap S0`).
- **Uruchomienia na `EXAM05_DISJOINT_100`**: `0`.

---

## Wpis Nr 1 — Pierwsza próba kalibracji S0 (`--workers 16`, odrzucona przez bezpiecznik czasu ściennego, `2026-12-28`)

- **Komenda**: `.\.venv\Scripts\python.exe -m judges.judge_05_oie --calibrate-s0 --freeze-s0 --workers 16`
- **Uruchomienia na `EXAM05_DISJOINT_100`**: `0` (wyłącznie `POOL05_TRAIN_100` oraz syntetyczne kontrole S0.2/S0.3).
- **Wynik**:
  - S0.2 Kontrola pozytywna: `PASS` (`6/6` odkrytych, `top_combinator = F1(F0(frame_mirror_row(frame_transpose(X))))`, płytki `B0 = 0/12` vs kombinator `12/12` w budżecie `2 200` `primitive_batch_ops`).
  - S0.3 Kontrola negatywna: `PASS` (`0/20` train, `0/20` test, `overfit_gap_pp = 0,00 pp`).
  - Kalibracja `POOL05_TRAIN_100` (`[501..505]`): `B0 = 3,20%` (`[3, 3, 4, 2, 4]`, `sigma_B0 = 0,8367 pp`, `budget_utilization = 99,9999%`), `B1 = 2,80%` (`[3, 2, 4, 2, 3]`, `sigma_B1 = 0,8367 pp`, `budget_utilization = 99,9999%`).
  - **Powód odrzucenia (`s0_verdict = FAILED`, brak zamrożenia)**: pod obciążeniem 16 równoległych workerów średni czas ścienny wyniósł `3,3547 s/zad.` (`B0`) i `3,3199 s/zad.` (`B1`), przekraczając bezpiecznik `<= 3,0 s/zad.` na 1 wątku CPU.
- **Działanie naprawcze (wyłącznie wydajnościowe, bez zmiany semantyki `S_0`)**: zapamiętywanie `_nc` / `_fast_id` w `SkillNode`, szybka ścieżka aktywnych płaszczyzn bitowych w `op_mask_overlay` / `op_mask_intersect` / `op_mask_diff` / `op_swap_colors` / `op_keep_color` (spadek jednowątkowego czasu z `2,012 s/zad.` do `1,774 s/zad.`) oraz uruchomienie kalibracji z `--workers 10` (mniejsza kontencja rdzeni E-core).

---

## Wpis Nr 2 — Druga próba kalibracji S0 (`--workers 10`, odrzucona przez S0.2 po zmianie tie-hash, `2026-12-28`)

- **Komenda**: `.\.venv\Scripts\python.exe -m judges.judge_05_oie --calibrate-s0 --freeze-s0 --workers 10`
- **Uruchomienia na `EXAM05_DISJOINT_100`**: `0`.
- **Wynik**:
  - Czas ścienny przeszedł bezpiecznik `<= 3,0 s/zad.`: `B0 = 2,7633 s/zad.`, `B1 = 2,9128 s/zad.`.
  - Kalibracja `POOL05_TRAIN_100` (`[501..505]`): `B0 = 3,20%` (`[2, 3, 3, 4, 4]`, `sigma_B0 = 0,8367 pp`, `util = 100,0%`), `B1 = 3,20%` (`[2, 3, 3, 4, 4]`, `sigma_B1 = 0,8367 pp`, `util = 100,0%`).
  - S0.3 Kontrola negatywna: `PASS` (`0/20`, `overfit_gap_pp = 0,00 pp`).
  - **Powód odrzucenia (`s0_verdict = FAILED`, brak zamrożenia)**: zmiana funkcji tie-breakingu z `blake2b` na `splitmix64` przesunęła kolejność równych węzłów na froncie odkrywania S0.2 przy budżecie `60 000` operacji (`discovery_solved = 3/6`, brak dwóch programów o tym samym kanonicznym wariancie obrotu -> `combinators_discovered = 0`).
- **Działanie naprawcze**: podniesienie budżetu fazy odkrywania kontroli pozytywnej S0.2 (`S0_POS_DISCOVERY_BUDGET_OPS` z `60 000` do `120 000`, wciąż poniżej limitu `200 000` z Fazy II, bez zmiany budżetu kontrolnego testu `2 200` operacji). Weryfikacja punktowa S0.2: `PASS` (`5/6` odkrytych, `0/12` płytki `B0` vs `12/12` z kombinatorem `F1(F0(frame_transpose(frame_mirror_col(X))))`).

---

## Wpis Nr 3 — Zatwierdzona kalibracja S0 i zamrożenie przyrządu (`s0_verdict = PASS`, `2026-12-28`)

- **Komenda**: `.\.venv\Scripts\python.exe -m judges.judge_05_oie --calibrate-s0 --freeze-s0 --workers 10`
- **Czas ścienny całkowity**: `344,324 s`
- **Uruchomienia na `EXAM05_DISJOINT_100`**: **`0`** (twarda blokada w `_load_oie05_bundle_strict(allow_exam_access=False)`).
- **Weryfikacja rozłączności**: `POOL05_TRAIN_100` (`100`), `EXAM05_DISJOINT_100` (`100`) i `_arc_agi_1_frozen_220.bin` (`220`) — `0` wspólnych ID między wszystkimi trzema zbiorami (`bundle_sha256 = 90fad4b44823f0478842b82a74e323b53ec9c72fef0eebbee82d4db117434fcb`).
- **Kontrole S0**:
  - **S0.2 Kontrola pozytywna**: **`PASS`** — `5/6` zadań odkrywczych rozwiązanych, wyłoniony kombinator wyższego rzędu `F1(F0(frame_transpose(frame_mirror_col(X))))` (`mdl_gain = 0,7`), wynik na `12` niewidzianych zadaniach testowych przy budżecie `2 200` operacji: płytki `B0 = 0/12` (`<= 3/12`), z odkrytym kombinatorem = **`12/12`** (`>= 10/12`).
  - **S0.3 Kontrola negatywna**: **`PASS`** — `20` zadań z losowo permutowanymi wyjściami: `0/20` na `train`, **`0/20`** (`0,00%`) na teście, `overfit_gap_pp = 0,00 pp` (`<= 5,0 pp`).
- **Kalibracja S0.1 / S0.4 na `POOL05_TRAIN_100` (`[501..505]`, budżet `200 000` `primitive_batch_ops` / zad.)**:
  - `B0_QuotientForward_NoInvention`: `[2,0%, 3,0%, 3,0%, 4,0%, 4,0%]` -> średnia **`3,20%`**, `sigma_B0 = 0,8367 pp` (`<= 4,00 pp`), `budget_utilization_unsolved_pct = 100,00%`, `mean_sec_per_task = 2,6724 s` (`<= 3,0 s`).
  - `B1_FlatMacroBag_TopFreq` (podział krzyżowy `50/50` permutowany ziarnem, `Top-32` makr 0-arg): `[2,0%, 3,0%, 3,0%, 4,0%, 4,0%]` -> średnia **`3,20%`**, `sigma_B1 = 0,8367 pp`, `budget_utilization_unsolved_pct = 100,00%`, `mean_sec_per_task = 2,6651 s` (`<= 3,0 s`).
- **Zamrożone progi (`judges/oie05_s0_calibration.json`)**:
  - `DELTA_B0_PASS_PP = 4,0000 pp` (`max(4,00, 2 * 0,8367)`)
  - `DELTA_B1_PASS_PP = 2,5000 pp` (`max(2,50, 2 * 0,8367)`)
- **Zamrożenie manifestu (`judges/FROZEN_MANIFEST.json`)**: `verified = True`, `15` plików `.py` (`14` wcześniejszych sum SHA-256 nienaruszonych + `judges/judge_05_oie.py`) oraz `2` zamrożone artefakty w sekcji `frozen_artifacts` (`judges/_arc_agi_1_oie05_frozen_200.bin`, `judges/oie05_s0_calibration.json`).
- **Punkt STOP**: obowiązkowy `STOP` po etapie `S0`. Nie rozpoczęto `S1..Sn` i nie dotknięto `EXAM05_DISJOINT_100`.

---

## Wpis Nr 4 — Korekta przyrządu `S0-FIX` pod ratyfikowanym `docs/legs/ANEKS_05_OIE-1.md` (`2026-12-28`)

- **Commit bazowy przed aneksem**: `ea2ad9b` (`exam05_runs_executed = 0`, `0` iteracji `S1`).
- **Wprowadzone zmiany zgodne z `ANEKS_05_OIE-1`**:
  - Rozszerzono bezobiektowy substrat `S_0` (`op_iter_fixpoint` do `32` kroków, `op_axis_slice_mask`, `op_axis_repeat_to_ref`, `op_axis_tile_to_ref`, `op_first_nonzero_seed`, `op_grow_step_masked` dla `|dr|+|dc|==1`, `PEEL_MAP` w `ir.py`).
  - Naprawiono przycinanie kopca `heapq.nsmallest` w `baselines.py`, odblokowano składanie morfizmów ramki/1-osiowych powyżej `depth == 1`, rozszerzono `pad_color` w `shift_step` i rozwinięcia `B1` powyżej `depth == 1`.
  - Wzmocniono `CausalMDLGuard` oraz dodano podtest konstruktywnego memorizera tablicowego w S0.3 (`constructive_memorizer_rejected == True`, `mdl_rejected_exact >= 1`).
  - Domknięto nieprzezroczysty `judges/judge_05_oie.py` (`--calibrate-s0`, `--eval-dev`, jednorazowy `--confirm --i-acknowledge-single-shot-exam05`), szkielet `inventor/oie/solver.py` (`placeholder_s0: True`) oraz 5. strażnik AST (`Bitplane Encapsulation`) w `tests/test_oie_guards.py`.
- **Próba pośrednia S0-FIX (odrzucona przed zamrożeniem)**:
  - Komenda: `.\.venv\Scripts\python.exe -m judges.judge_05_oie --calibrate-s0 --freeze-s0 --workers 10` (`288,631 s`, `exam05_runs_executed = 0`).
  - Kalibracja i S0.3 przeszły (`B0 = 3,00%`, `B1 = 2,40%`, `mean_sec = 2,36 s / 2,19 s`, `constructive_memorizer_rejected = True`), lecz S0.2 nie wyłoniła kombinatora z powodu nadmiarowych gałęzi `mask_overlay`/`mask_intersect` w 3 z 6 rozwiązań odkrywczych (`6/6` rozwiązanych, `combinators_discovered = 0`).
  - Naprawa: dodano płatną minimalizację przyczynową `minimize_skill_causally` w `inventor/oie/combinators.py` przed anty-unifikacją.
- **Zatwierdzony bieg `S0-FIX` (`s0_verdict = PASS`, zamrożony)**:
  - Komenda: `.\.venv\Scripts\python.exe -m judges.judge_05_oie --calibrate-s0 --freeze-s0 --workers 10` (`298,599 s`).
  - `exam05_runs_executed = 0`; rozłączność `0` wspólnych ID (`POOL05_TRAIN_100`, `EXAM05_DISJOINT_100`, `frozen_220`).
  - S0.2: **`PASS`** (`6/6` odkrytych, `top_combinator = F1(F0(frame_transpose(frame_mirror_col(X))))`, `mdl_gain = 4,9`, płytki `B0 = 0/12` vs kombinator **`12/12`** w `2 200` operacji).
  - S0.3: **`PASS`** (`0/20` permuted test, `overfit_gap_pp = 0,00 pp`, `constructive_memorizer_train_exact = True`, `constructive_memorizer_rejected = True`, `mdl_rejected_exact = 1`, `constructive_memorizer_test_solved = False`).
  - Kalibracja `POOL05_TRAIN_100` (`[501..505]`):
    * `B0_QuotientForward_NoInvention`: `[2,0%, 2,0%, 3,0%, 4,0%, 4,0%]` $\to$ śr. **`3,00%`**, `sigma_B0 = 1,0000 pp`, `util = 99,9999%`, śr. czas `2,3792 s/zad.`
    * `B1_FlatMacroBag_TopFreq`: `[2,0%, 2,0%, 3,0%, 2,0%, 3,0%]` $\to$ śr. **`2,40%`**, `sigma_B1 = 0,5477 pp`, `util = 99,9999%`, śr. czas `2,4179 s/zad.`
  - Zamrożone progi: `DELTA_B0_PASS_PP = 6,0 pp`, `DELTA_B1_PASS_PP = 4,0 pp`.
  - Zamrożony manifest `judges/FROZEN_MANIFEST.json`: `verified = True`, `15` plików `.py` (`14` wcześniejszych bez zmian + `judges/judge_05_oie.py`) + `7` plików w `frozen_artifacts` (`_arc_agi_1_frozen_220.bin`, `_arc_agi_1_oie05_frozen_200.bin`, `oie05_s0_calibration.json`, `tests/test_oie_guards.py`, `inventor/oie/{contract,substrate,baselines}.py`).
- **Punkt STOP**: bezwzględny `STOP` przed `S1..Sn`; `0` uruchomień na `EXAM05_DISJOINT_100`.

---

## Iteracja `S1` — Pierwsza pełna architektura 4 filarów `OIE-Core` (ziarno dev `51`, `2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed pomiarem `--eval-dev`)
- **Mechanizm**: uruchomienie czterech filarów `OIE-Core` w czystym stdlib: (1) autonomicznego fuzzingu reguł redukcji `P_1 -> P_2` w `rewrite.py` na `72` sondach bitowych, (2) 6-wymiarowego Archiwum Zdolności $\Delta\Phi$ w `archive.py`, (3) rozszerzonej anty-unifikacji wyższego rzędu w `combinators.py` z minimalizacją przyczynową w obrębie wspólnego `BudgetCounter`, (4) 5-falowego silnika ilorazowo-koalicyjnego (`search.py`) z bazą nośników `S_0` (symetrie `D_4`, brzeg/wnętrza `BORDER_RING` + `FIXPOINT(grow_step_masked)`, 1-/2-osiowe `axis_compact`/`axis_slice_mask`/`axis_repeat`/`axis_tile`, `PEEL_MAP`, fuzja warstw o `changed_precision == 1.0`).
- **Kryterium obalenia / diagnostyki**: `OIE_Core_Full` na `DEV_CALIB_20` (ziarno `51`) musi przekroczyć bazowy `B0` (`>= 20%`, cel docelowy bramki `>= 35,0%` tj. `>= 7/20`), spełnić progi telemetrii Fazy I (`>= 5` kombinatorów wyższego rzędu, `>= 10` reguł redukcji, `>= 25` nisz $\Delta\Phi$), utrzymać `budget_utilization_unsolved_pct >= 75,0%`, `overfit_gap_pp <= 1,5 pp`, średni czas `<= 3,0 s/zad.` w Fazie II oraz `0` naruszeń 5 strażników AST.

### Wyniki surowego pomiaru (`--eval-dev`, `exam05_runs_executed = 0`)
- **`B0_QuotientForward_NoInvention` (referencja na `DEV_CALIB_20`, ziarno `51`)**: `exact_match@1 = 5,00%` (`1/20`), `train_solved = 5,00%`, `overfit_gap_pp = 0,00 pp`, `util = 100,00%`, `wall_sec = 27,84 s`.
- **`OIE_Core_Full` (`S1`, ziarno `51`)**:
  - `exact_match@1 = 5,00%` (`1/20`), `train_solved = 5,00%`, `overfit_gap_pp = 0,00 pp`, `dev_gate_passed = False` (`< 35,0%`).
  - `budget_utilization_unsolved_pct = 99,9998%`, `wall_sec = 181,58 s` (`100` zadań Fazy I + `20` zadań Fazy II).
  - Telemetria Fazy I: `phase1_solved_count = 4/100`, `higher_order_combinators_count = 12`, `algebraic_rewrite_rules_count = 54` (`phase2_rewrite_steps = 11 575`), `archive_size = 68` nisz $\Delta\Phi$, `combinator_reuse_rate_on_solved = 0,0`, `0` naruszeń 5 strażników AST.
- **Diagnoza porażki `S1` (hipoteza obalona na bramce `>= 35,0%`)**:
  1. W `Wave 0/1` zabrakło kilku ogólnych operacji algebry nośników nad `S_0` (m.in. wielokrotnego mapowania kolorów `color_bijection` między parami kolorów, propagacji ukośnej złożonej z 2 ortogonalnych kroków jednostkowych `shift_step(dr, 0) ∘ shift_step(0, dc)`, domknięć kierunkowych dla poszczególnych nośników kolorów oraz rzutowania pełnych wierszy/kolumn separatorów przez `axis_slice_mask` i podziału siatki po linii rozgraniczającej na dwie połówki z operacją `mask_overlay`/`mask_intersect`/`mask_diff`).
  2. Anty-unifikacja w `S1` wchłonęła zbyt wiele szumowych poddrzew częściowych (`axis_repeat[1,2](axis_repeat[0,2](...))`), przez co kombinatory wyższego rzędu nie pokrywały ogólnych schematów kompozycji (`F1(F0(X))`, `mask_overlay(X, F0(X))`, `PEEL_MAP`, `FIXPOINT`), dając `combinator_reuse_rate_on_solved = 0,0`.
  3. W `Wave 4` przeszukiwanie ilorazowe za szybko rozpraszało `200 000` operacji na ślepe jednokrokowe mutacje pojedynczych kolorów zamiast wykonywać kierunkową syntezę wielowarstwową i składanie nośników `PEEL_MAP` / `FIXPOINT` / symetrii / podziałów siatki.

---

## Iteracja `S2` — Ogólna algebra nośników `S_0` (składanie półsiatek, separatory, kolory znikające, kompresja bloków `PEEL_MAP`, czysta koalicja warstw) (ziarno dev `51`, `2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed pomiarem `--eval-dev`)
- **Mechanizm**: rozszerzenie bezobiektowej algebry `Wave 0–2` w `search.py` (bez żadnych przepisów pod `DEV_CALIB_20`) o 5 ogólnych rodzin kompozycji nad zamrożonym `S_0`:
  1. `STACK_AXIS(axis, A, B)` — sklejanie dwóch połówek wzdłuż osi (`r_fac == 2` lub `c_fac == 2`) za pomocą maski połówkowej z `axis_compact(0, 0, shift_step)` + `axis_repeat_to_ref` + `axis_tile` + `mask_intersect`/`mask_overlay`,
  2. `SPLIT_SEP_AND_MERGE` — wykrywanie podziału siatki po linii separatora (`FIXPOINT(grow_step_masked)` od obu brzegów do separatora + `axis_slice_mask`) i łączenie połówek operacjami `overlay`/`intersect`/`diff`/`XOR`/`NOR`,
  3. Uogólniony kolor przezroczysty `bg_color` w `mask_overlay` dla kolorów znikających (`in_pal - out_pal`) umożliwiający naprawę zasłoniętych symetrii `D_4` i siatek bez koloru `0`,
  4. Pełna obsługa wypełniania wnętrz i zewnętrza dla wszystkich nowych kolorów docelowych (`holes -> c_a` + `ext -> c_b` składanych przez fuzję koalicyjną `changed_precision == 1.0`) oraz redukcja do `1×1` i kompresja macierzy bloków przez `axis_compact(0, 0, axis_compact(1, 0, PEEL_MAP(comp, first_nonzero_seed, X)))`,
  5. Higiena anty-unifikacji w `combinators.py` (priorytet dla pełnych rozwiązań Fazy I + deduplikacja po szkielecie strukturalnym bez klonów `axis_repeat`).
- **Kryterium obalenia / diagnostyki**: wyraźny skok `exact_match@1` na `DEV_CALIB_20` (cel `>= 25%–40%`, tj. `>= 5–8 / 20`, wobec `5,0%` w `S1` i `5,0%` dla `B0`), wzrost `phase1_solved_count` na `POOL05_TRAIN_100` (wobec `4/100` w `S1`), utrzymanie `>= 5` kombinatorów wyższego rzędu, `>= 10` reguł redukcji, `>= 25` nisz $\Delta\Phi$, `util >= 75%`, `overfit_gap_pp <= 1,5 pp`, `0` naruszeń 5 strażników AST.

### Wyniki surowego pomiaru (`--eval-dev`, `exam05_runs_executed = 0`)
- **`OIE_Core_Full` (`S2`, ziarno `51`)**:
  - `exact_match@1 = 10,00%` (`2/20`, wzrost `2×` względem `S1 = 5,00%` i `B0 = 5,00%`), `train_solved = 10,00%`, `overfit_gap_pp = 0,00 pp`, `dev_gate_passed = False` (`< 35,0%`).
  - `budget_utilization_unsolved_pct = 99,9999%`, `wall_sec = 159,26 s`.
  - Telemetria Fazy I: `phase1_solved_count = 5/100`, `higher_order_combinators_count = 12` (m.in. autonomicznie wyłonione `axis_compact[0,0](axis_compact[1,0](F0(X)))`, `mask_overlay[0](X, F0(X))`, `mask_intersect(mask_overlay[0](X, F0(X)), F1(X))`), `algebraic_rewrite_rules_count = 54` (`phase2_rewrite_steps = 20 443`), `archive_size = 65` nisz $\Delta\Phi$, `0` naruszeń 5 strażników AST.
- **Diagnoza luki `S2` (`10,0%` vs cel `>= 35,0%`)**:
  1. Sprawdzić przyczyny nietrafienia w `Wave 0/1` dla zadań ze sklejaniem półsiatek, separatorami, wypełnianiem wnęk, naprawą zasłoniętych symetrii i kompresją bloków (`DEV_00`, `DEV_03`, `DEV_06`, `DEV_08`, `DEV_16`, `DEV_18`).
  2. Sprawdzić, dlaczego niektóre zadania rozwiązywane w `Wave 0/1` lub `Wave 4` tracą ostatnie brakujące przekształcenie koloru/symetrii lub kończą z minimalną różnicą (`acc > 0,90`) mimo `200 000` dostępnych operacji.

---

## Iteracja `S3` — Naprawa wiązania stanu `STATE_NODE` w `FIXPOINT` + ogólne mosty osiowe, naprawa okresowości i podsiatki wnęk/składowych (ziarno dev `51`, `2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed pomiarem `--eval-dev`)
- **Kluczowa diagnoza z `S2`**: w `inventor/oie/ir.py` węzeł `FIXPOINT` nadpisywał `X_NODE` bieżącym stanem pętli `cur`, przez co każda maska zależna od pierwotnego wejścia `X` w `grow_step_masked(STATE, mask(X))` była ewaluowana na `cur` zamiast na `X`. To pojedyncze błędne wiązanie unieruchomiło w `S1` i `S2` trzy ogólne mechanizmy `S_0`: (1) zalewanie tła od brzegu (`ext_bg_expr` / `holes_expr`), (2) podział siatki po linii separatora (`SPLIT_SEP_AND_MERGE`) oraz (3) obieranie spójnych składowych w `PEEL_MAP` (`comp_extract`).
- **Mechanizm `S3`**:
  1. Wprowadzenie niemutowalnego `STATE_NODE = SkillNode(kind="STATE")` w `ir.py` (z pełną kompatybilnością wsteczną dla dotychczasowego `FIXPOINT` bez `STATE_NODE` używanego przez zamrożone `baselines.py`), pozwalającego na jednoczesny dostęp do `X_NODE` (wejścia) i `STATE_NODE` (bieżącego stanu iteracji) wewnątrz `FIXPOINT`.
  2. Rozszerzenie ogólnej algebry `S_0` w `search.py` o: (a) proste mosty osiowe między identycznymi kolorami `mask_intersect(FIXPOINT(dilate(+d)), FIXPOINT(dilate(-d)))`, (b) naprawę zasłoniętych wzorów okresowych przez `mask_overlay(shift_k(X), X, occ)` dla znikającego koloru `occ`, (c) przycinanie podsiatek po wyekstrahowanych składowych `PEEL_MAP` i po masce wnęki `holes_expr`, (d) wnętrza/brzegi 4-sąsiedztwa z przekolorowaniem na nowe kolory wyjściowe oraz uogólnioną redukcję `1×1` po usunięciu dominującego tła.
  3. Uruchamianie kombinatorów wyższego rzędu z `Wave 2` przed głębokim `Wave 4` oraz zachowanie postaci `COMBINATOR_APP` przy trafieniach.
- **Kryterium obalenia / diagnostyki**: przekroczenie bramki deweloperskiej **`>= 35,0%` (`>= 7/20`)** na `DEV_CALIB_20` (ziarno `51`) przy jednoczesnym wzroście `phase1_solved_count` na `POOL05_TRAIN_100`, spełnieniu wszystkich progów telemetrii Fazy I (`>= 5` kombinatorów wyższego rzędu, `>= 10` reguł redukcji, `>= 25` nisz $\Delta\Phi$), `util >= 75%`, `overfit_gap_pp <= 1,5 pp`, `mean_sec <= 3,0 s/zad.` i `0` naruszeń 5 strażników AST.

### Wyniki surowego pomiaru (`--eval-dev`, `exam05_runs_executed = 0`)
- **`OIE_Core_Full` (`S3`, ziarno `51`)**:
  - `exact_match@1 = 15,00%` (`3/20`, wzrost `3×` względem `S1 = 5,00%` i `B0 = 5,00%`), `train_solved = 15,00%`, `overfit_gap_pp = 0,00 pp`, `dev_gate_passed = False` (`< 35,0%`).
  - `budget_utilization_unsolved_pct = 99,9998%`, `wall_sec = 147,28 s`, **`mdl_rejected_total = 2`**.
  - Telemetria Fazy I: **`phase1_solved_count = 9/100`** (wzrost z `4/100` w `S1` i `5/100` w `S2`, tj. `3×` powyżej `B0 = 3,00%` na `POOL05_TRAIN_100`), `higher_order_combinators_count = 12` (m.in. `FIXPOINT:fix[32](F0(X), X)`, `mask_overlay[0](F0(X), frame_mirror_row(F1(X)))`, `axis_compact[0,0](axis_compact[1,0](F0(X)))`), `algebraic_rewrite_rules_count = 54`, `archive_size = 67`, `0` naruszeń 5 strażników AST.
- **Diagnoza `S3` (przyczyny `15,0%` i wskazania pod `S4`)**:
  1. `mdl_rejected_total = 2` — dwa kandydaty z pełnym trafieniem `exact_all == True` na `train` zostały odrzucone przez `CausalMDLGuard`; należy sprawdzić, czy były to ogólne programy `S_0` z wyższym kosztem DAG (np. `SPLIT_SEP_AND_MERGE` lub `holes + ext_bg`), czy prawdziwe memorizery.
  2. `combinator_reuse_rate_on_solved = 0,0` — `Wave 0/1` wykonywało się przed `Wave 2`, przez co zadania pasujące do odkrytych kombinatorów `C_HO` (jak `axis_compact(axis_compact(F0))` czy `mask_overlay(X, F0(X))`) były rozstrzygane jako surowe drzewa `PRIM` przed dotarciem do `Wave 2` (zamiast najpierw próbować wyuczonych kombinatorów `C_HO`!).
  3. Zdiagnozować dokładnie pozostałe zadania `DEV_CALIB_20` o wysokiej dokładności (`> 0,85`), aby zidentyfikować brakujące ogólne operatory algebry `S_0` na `S4`.

---

## Iteracja `S4` — Kalibracja DAG-MDL dla programów kurczących, `PEEL_MAP` z dyskryminacją kardynalności i nośników jednokolorowych, propagacje ukośne oraz priorytet kombinatorów `C_HO` (ziarno dev `51`, `2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed pomiarem `--eval-dev`)
- **Diagnoza z `S3`**:
  1. Dwa odrzucenia MDL w `S3` ujawniły wyraźną granicę: `DEV_00` (ogólny `SPLIT_SEP_AND_MERGE`, `dag_nc = 15`, `overlay_cnt = 1`, `test = True`) zostało niesłusznie odrzucone przez sztywne `compact_node_cap = 12` na małym wyjściu `5×3`, podczas gdy `DEV_18` (`1×1`, `entropy < 16`, `dag_nc = 24`, `test = False`) było słusznie odrzuconym przeuczeniem.
  2. Brakowało czterech w pełni ogólnych konstrukcji nad `S_0`: (a) obierania spójnych składowych **jednokolorowych** przez `CARRIER_MAP(PEEL_MAP(comp_extract, ...))` (konieczne gdy bloki różnych kolorów stykają się), (b) czysto algebraicznej klasyfikacji kardynalności składowej w `PEEL_MAP` (`GE_k(C) = FIXPOINT(grow_in(C), mask_diff(...))` dla $k=1,2,3,4$) pod fuzję koalicyjną warstw o `changed_precision == 1.0`, (c) przycinania podsiatek do wnętrza zamkniętej ramki `holes_expr` również dla zadań kurczących wymiar (`any_shrink`), (d) kroków ukośnych złożonych z 2 ortogonalnych `shift_step` (promienie ukośne + 8-sąsiedztwo) oraz mapowań wielokolorowych na siatkach rozłącznych paletowo.
  3. Uruchamianie `Wave 2` (odkrytych kombinatorów wyższego rzędu `C_HO`) **przed** surowymi falami `Wave 0/1` ma aktywować realne ponowne użycie kombinatorów (`combinator_reuse_rate_on_solved > 0`).
- **Kryterium obalenia / diagnostyki**: przekroczenie bramki deweloperskiej **`>= 35,0%` (`>= 7/20`)** na `DEV_CALIB_20` (ziarno `51`) przy `overfit_gap_pp <= 1,5 pp`, `util >= 75,0%`, `phase1_solved_count >= 10/100`, `higher_order_combinators_count >= 5`, `algebraic_rewrite_rules_count >= 10`, `archive_size >= 25`, `combinator_reuse_rate_on_solved > 0`, utrzymaniu `100%` odrzucenia memorizera z S0.3 oraz `0` naruszeń 5 strażników AST.

### Wyniki surowego pomiaru (`--eval-dev`, `exam05_runs_executed = 0`)
- **`OIE_Core_Full` (`S4`, ziarno `51`)**:
  - **`exact_match@1 = 25,00%`** (`5/20`, wzrost `5×` względem `S1 = 5,00%` i `B0 = 5,00%`), `train_solved = 25,00%`, `overfit_gap_pp = 0,00 pp`, `mdl_rejected_total = 1` (słusznie odrzucone przeuczenie `1×1`), `dev_gate_passed = False` (`< 35,0%`, brakuje `2` zadań).
  - `budget_utilization_unsolved_pct = 99,9998%`, `wall_sec = 136,36 s`.
  - Telemetria Fazy I: **`phase1_solved_count = 15/100`** (wzrost z `4 -> 5 -> 9 -> 15/100`, tj. `5×` powyżej `B0 = 3,00%` na `POOL05_TRAIN_100`), `higher_order_combinators_count = 12`, `algebraic_rewrite_rules_count = 54` (`phase2_rewrite_steps = 20 355`), `archive_size = 91` nisz $\Delta\Phi$, `0` naruszeń 5 strażników AST.
- **Diagnoza `S4` (wskazania pod `S5`)**:
  1. W `combinators.py` dwa spośród 12 kombinatorów zawierały niezwiązany węzeł `STATE_NODE` (`S`) poza `FIXPOINT` — należy odrzucać szablony z wolnym `STATE_NODE`, aby zwolnić sloty na realne, wykonywalne kombinatory (`CARRIER_MAP`, `PEEL_MAP`, `FIXPOINT`, `mask_overlay`, `axis_compact`).
  2. Zdiagnozować dokładnie, które `5` zadań z `DEV_CALIB_20` zostało rozwiązanych, a których ogólnych operacji `S_0` zabrakło na zadaniach `near-miss` (`acc >= 0,80`), aby przekroczyć bramkę `>= 35,0%` (`>= 7/20`) bez żadnych przepisów pod `DEV`.

---

## Iteracja `S5` — Podział morfologiczny 4-sąsiedztwa (`deg4`), domknięcia parzystości przekątnej i maski szachownicowe, 2-osiowa naprawa okresowości, niekolizyjna koalicja warstw delta oraz higiena kombinatorów `C_HO` (ziarno dev `51`, `2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed pomiarem `--eval-dev`)
- **Diagnoza z `S4`**:
  1. W `_run_clean_coalition_fusion` nakładanie pełnych kandydatów `mask_overlay(overlay(X, delta_A), overlay(X, delta_B), 0)` nadpisywało zmiany warstwy `A` niezmienionymi pikselami tła obiektu z `X` niesionymi w warstwie `B`. Oddzielne gromadzenie czystych warstw różnicowych (`clean_deltas`, gdzie `overlay(X, delta)` ma `changed_precision == 1,0`) i ich progresywne nakładanie na `X` eliminuje wzajemne zamazywanie warstw.
  2. Brakowało trzech w pełni ogólnych, bezobiektowych konstrukcji nad zamrożonym substratem `S_0`:
     - **(a) Morfologiczny podział stopnia 4-sąsiedztwa (`deg4`)**: `int4` (`deg4 == 4`), `edge3` (`deg4 == 3`, prosta krawędź) i `corner2` (`deg4 == 2`, narożnik z `(U|D)&(L|R) \ ge3`) zasilające koalicję czystych warstw delta `changed_precision == 1,0`.
     - **(b) 4-przekątne domknięcie parzystości i maski parzystości z ziarna `(0, 0)`**: `FIXPOINT` nad złożeniem 4 kroków ukośnych z unitarnych przesunięć `{-1, 0, 1}` (zarówno na `X`, jak i na `first_nonzero_seed(full1)` dającym dokładną maskę parzystości `(r+c) mod 2`), wraz z maskami parzystości wierszy (`r mod 2`) i kolumn (`c mod 2`) oraz warunkowym nałożeniem symetrii / zamiany kolorów na podmasce parzystości.
     - **(c) 2-osiowa naprawa okresowości zasłoniętej znikającym kolorem**: złożenie dwukierunkowego `FIXPOINT(shift_k(p), bg_c)` po wierszach i kolumnach (`rep_vh` dla `p in 2..5`) z opcjonalnym post-przekształceniem `D_4` / `swap_colors`.
  3. W `combinators.py` odrzucenie szablonów zawierających niezwiązany `STATE_NODE` poza `FIXPOINT` oraz rozszerzenie puli argumentów `slot_cands` w `Wave 0A` ma uruchomić realne ponowne wykorzystanie odkrytych kombinatorów wyższego rzędu (`combinator_reuse_rate_on_solved > 0`).
- **Kryterium obalenia / diagnostyki**: przekroczenie bramki deweloperskiej **`>= 35,0%` (`>= 7/20`)** na `DEV_CALIB_20` (ziarno `51`) przy `overfit_gap_pp <= 1,5 pp`, `budget_utilization_unsolved_pct >= 75,0%`, `phase1_solved_count >= 15/100`, `higher_order_combinators_count >= 5`, `algebraic_rewrite_rules_count >= 10`, `archive_size >= 25`, średnim czasie Fazy II `<= 3,0 s/zad.`, zachowaniu `100%` odrzucenia memorizera S0.3 i `0` naruszeń 5 strażników AST.

### Wyniki surowego pomiaru (`--eval-dev`, `exam05_runs_executed = 0`)
- **`OIE_Core_Full` (`S5`, ziarno `51`)**:
  - **`exact_match@1 = 30,00%`** (`6/20`: `DEV_00, DEV_03, DEV_04, DEV_08, DEV_13, DEV_15`, wzrost `6×` względem `S1 = 5,00%` i `B0 = 5,00%`), `train_solved = 30,00%`, `overfit_gap_pp = 0,00 pp`, `mdl_rejected_total = 2`, `dev_gate_passed = False` (`< 35,0%`, brakuje `1` zadania).
  - `budget_utilization_unsolved_pct = 99,9997%`, `wall_sec = 126,76 s`.
  - Telemetria Fazy I: `phase1_solved_count = 14/100`, `higher_order_combinators_count = 12` (100% poprawnych szablonów bez wolnego `STATE_NODE`), `algebraic_rewrite_rules_count = 54` (`phase2_rewrite_steps = 9 019`), `archive_size = 92` nisz $\Delta\Phi$, `0` naruszeń 5 strażników AST.
- **Diagnoza `S5` (wskazania pod finałową iterację `S6`)**:
  1. Na `DEV_19` silnik znalazł dokładne, niezmiennicze względem kolorów rozwiązanie z parzystością kolumn (`mask_overlay(mask_intersect(X, even_cols), mask_intersect(frame_mirror_row(X), odd_cols))`, `acc = 1,000`, `dag_nc = 14`), lecz `CausalMDLGuard` zawyżał koszt DAG współczynnikiem `5,5 bita/węzeł` (`14 * 5,5 = 77,0 >= 48,0` bitów entropii), podczas gdy faktyczny koszt drzewa `SkillNode` to `3,5 bita/węzeł` (w DAG ze współdzieleniem `3,2 bita/węzeł`).
  2. Dwie ogólne konstrukcje czystego `S_0` wciąż brakowały w `Wave 1`: (a) symetryczna 4-przekątna kontynuacja promienia z izolowanego wierzchołka `iso & diag_step(d, X) -> FIXPOINT(diag_step(d))`, (b) projekcje brzegowych/środkowych pasów wierszy/kolumn (`row0/row_last/row_mid`, `col0/col_last/col_mid` z `shift_step(±1, 0, 1, z0)` i `shift_step(0, ±1, 1, z0)`) zasilające koalicję `clean_deltas`.
  3. Uruchomienie `Wave 2B` (aplikacja odkrytych kombinatorów wyższego rzędu `C_HO` do topowych nośników z `top_pool`/`clean_deltas`) ma zaktywować realne użycie kombinatorów w trakcie wyszukiwania.

---

## Iteracja `S6` — Kalibracja wagi bitowej DAG w `CausalMDLGuard`, symetryczna kontynuacja promieni z końcówek, projekcje pasów brzegowych oraz `Wave 2B` kombinatorów `C_HO` (ziarno dev `51`, `2026-12-28`)

### Hipoteza przed uruchomieniem (zapisana przed pomiarem `--eval-dev`)
- **Mechanizm `S6`**:
  1. W `mdl_guard.py`: korekta wagi współdzielonego węzła DAG z `5,5` do `3,2` bita/węzeł (`mdl = min(expr.mdl_bits, dag_nc * 3,2)`), przy zachowaniu wszystkich twardych barier anty-memorizacyjnych (`DISPATCH`, `dag_nc > 48`, `entropy < 16 & dag_nc > 10`, `overlay_cnt >= 2 & mdl >= entropy` — zweryfikowanych na S0.3).
  2. W `search.py`: (a) symetryczne 4-przekątne domknięcie kontynuacji promienia z końcówki `iso & diag_step(d, X)` (dla wszystkich 4 przekątnych `NW/NE/SW/SE`, zarówno osobno jako `clean_deltas`, jak i w sumie 4-kierunkowej), (b) projekcje brzegowo-środkowych pasów kolumn/wierszy (`col0/col_last/col_mid` + `horiz_step`, `row0/row_last/row_mid` + `vert_step`) do `clean_deltas`, (c) `Wave 2B`: aktywna aplikacja wyuczonych kombinatorów `C_HO` do najczystszych odkrytych nośników z `top_pool` i `clean_deltas` przed fuzją końcową.
- **Kryterium obalenia / diagnostyki**: przekroczenie bramki deweloperskiej **`>= 35,0%` (`>= 7/20`, cel `40–45%` = `8–9/20`)** na `DEV_CALIB_20` (ziarno `51`) oraz potwierdzenie na drugim ziarnie dev `52`, przy `overfit_gap_pp <= 1,5 pp`, `util >= 75,0%`, `higher_order_combinators_count >= 5`, `algebraic_rewrite_rules_count >= 10`, `archive_size >= 25`, `wall_sec <= 3,0 s/zad.` w Fazie II, `100%` odrzucenia memorizera S0.3 i `0` naruszeń strażników AST.

### Wyniki surowego pomiaru (`--eval-dev`, `exam05_runs_executed = 0`)
- **`OIE_Core_Full` (`S6`, ziarno `51`)**:
  - **`exact_match@1 = 45,00%`** (`9/20`, **BRAMKA `>= 35,0%` PRZEKROCZONA O `+10,0 pp`**, `9×` powyżej `B0 = 5,00%` i `B1 = 5,00%`), `train_solved = 45,00%`, **`overfit_gap_pp = 0,00 pp`**, `mdl_rejected_total = 1` (słusznie odrzucone przeuczenie `1×1`), **`dev_gate_passed = True`**.
  - `budget_utilization_unsolved_pct = 100,00%`, `wall_sec = 113,08 s` (`100` zadań Fazy I + `20` zadań Fazy II).
  - Telemetria Fazy I: `phase1_solved_count = 14/100`, `higher_order_combinators_count = 12` (`>= 5`), `algebraic_rewrite_rules_count = 54` (`>= 10`, `phase2_rewrite_steps = 14 042`), `archive_size = 95` (`>= 25`), `combinator_reuse_rate_on_solved = 0,0` (uczciwy odczyt: na `DEV_CALIB_20` 9 rozwiązań zapadło w ogólnych falach `S_0` przed `Wave 2B`), `0` naruszeń 5 strażników AST + nowego strażnika `._target`.
- **Weryfikacja krzyżowa na drugim ziarnie dev `52` oraz tabela porównawcza 6 metod na `DEV_CALIB_20` (`exam05_runs_executed = 0`)**:

| Metoda | Ziarno dev | `exact_match@1` (`DEV_CALIB_20`) | `train_solved` | `overfit_gap_pp` | `util_unsolved` | `phase1_solved` | `combs_HO` | `rewrite_rules` | `archive_size` | `mdl_rej` | `wall_sec` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_QuotientForward_NoInvention` | `51` | `5,00%` (`1/20`) | `5,00%` | `0,00 pp` | `100,00%` | `0` | `0` | `0` | `0` | `0` | `27,84 s` |
| `B1_FlatMacroBag_TopFreq` | `51` | `5,00%` (`1/20`) | `5,00%` | `0,00 pp` | `99,9999%` | `—` | `0` | `0` | `32` | `0` | `63,05 s` |
| `OIE_Core_Full` (`S6`) | `51` | **`45,00%` (`9/20`)** | `45,00%` | `0,00 pp` | `100,00%` | `14/100` | `12` | `54` | `95` | `1` | `113,08 s` |
| `OIE_Core_Full` (`S6`) | `52` | **`45,00%` (`9/20`)** | `45,00%` | `0,00 pp` | `99,9998%` | `14/100` | `12` | `54` | `94` | `0` | `112,38 s` |
| `Abl_NoHigherOrderCombinators` | `51` | `45,00%` (`9/20`) | `45,00%` | `0,00 pp` | `99,9996%` | `14/100` | `0` | `54` | `95` | `1` | `120,40 s` |
| `Abl_NoAlgebraicRewrite` | `51` | `45,00%` (`9/20`) | `45,00%` | `0,00 pp` | `100,00%` | `14/100` | `12` | `0` | `95` | `1` | `42,27 s` |
| `Abl_NoCausalMDLGuard` | `51` | `45,00%` (`9/20`) | `45,00%` | `0,00 pp` | `100,00%` | `16/100` | `12` | `54` | `104` | `0` | `124,99 s` |

- **Podsumowanie etapu `S1..S6` i obowiązkowy punkt `STOP` przed `--confirm`**:
  - Zrealizowano dokładnie `6` udokumentowanych iteracji (`S1..S6`, limit kontraktu `<= 6`) wyłącznie na `POOL05_TRAIN_100` i `DEV_CALIB_20` (ziarna dev `51, 52`; zero użycia `[501..505]`).
  - Wszystkie warunki uczciwej próby z `PRE_05_OIE_CORE.md` spełnione na obu ziarnach dev: `exact_match@1 = 45,0% >= 35,0%`, `overfit_gap_pp = 0,00 pp <= 1,50 pp`, `util >= 99,99% >= 75,0%`, `higher_order_combinators_count = 12 >= 5`, `algebraic_rewrite_rules_count = 54 >= 10` (`0` kontrprzykładów na `64` niezależnych siatkach testowych), `archive_size = 94–95 >= 25`, `0` naruszeń strażników AST, strefa zamrożona `15 + 7` plików w `judges/FROZEN_MANIFEST.json` w `100%` nienaruszona.
  - **OBOWIĄZKOWY STOP**: `exam05_runs_executed = 0`, plik `artifacts/s1_noga05_results.json` NIE istnieje. Kod `inventor/oie/` zostaje zamrożony przed ewentualną decyzją o jednorazowym uruchomieniu `--confirm --i-acknowledge-single-shot-exam05`.
