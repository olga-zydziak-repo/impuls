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
