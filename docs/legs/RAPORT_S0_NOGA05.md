# RAPORT_S0_NOGA05 — Raport kalibracji S0 i zamrożenia przyrządu pomiarowego `NOGA_05_OIE_CORE`

- **Data UTC**: `2026-12-28`
- **Noga / Etap**: `NOGA_05_OIE_CORE` — etap `S0` (`S0-FIX` po ratyfikacji `docs/legs/ANEKS_05_OIE-1.md`)
- **Kontrakt i aneks**: `docs/legs/PRE_05_OIE_CORE.md` (`v1.0 — RATYFIKOWANY 2026-12-28`) + `docs/legs/ANEKS_05_OIE-1.md` (ratyfikowany przy `exam05_runs_executed = 0`)
- **Artefakt kalibracji**: `judges/oie05_s0_calibration.json` (`schema = OIE05_S0_CALIBRATION_V2_ANEKS1`)
- **Status w Księdze Twierdzeń**: `TW-19: PASS` (wyłącznie przyrząd pomiarowy S0 — obowiązkowy `STOP` przed `S1..Sn`)

---

## 1. Werdykt etapu S0 i izolacja egzaminu `EXAM05_DISJOINT_100`

- **Werdykt S0**: **`PASS`** (`s0_verdict = "PASS"`).
- **Liczba uruchomień na `EXAM05_DISJOINT_100`**: **`0`** (`exam05_runs_executed = 0`). Tryb `--confirm` wymaga jawnej flagi `--i-acknowledge-single-shot-exam05`, weryfikacji manifestu i strażników AST oraz blokuje ponowne uruchomienie, jeśli istnieje `artifacts/s1_noga05_results.json`.
- **Rozłączność zbiorów (`judges/_arc_agi_1_oie05_frozen_200.bin`)**:
  - `POOL05_TRAIN_100`: `100` zadań z `ARC-AGI-1 training` (`67` `same_shape`, `33` zmieniających wymiar),
  - `EXAM05_DISJOINT_100`: `100` zadań z `ARC-AGI-1 evaluation` (`68` `same_shape`, `32` zmieniających wymiar),
  - część wspólna `POOL05 ∩ EXAM05 = 0`, `POOL05 ∩ frozen_220 = 0`, `EXAM05 ∩ frozen_220 = 0`.

---

## 2. Wyniki kontroli S0.1–S0.5

### 2.1. Kontrola pozytywna (S0.2)
- Rodzina syntetyczna: `6` zadań odkrywczych $\to$ `12` niewidzianych zadań testowych nad elementarnym substratem `S_0` (limit `op_iter_fixpoint <= 32`, kroki jednostkowe wyłącznie `|dr| + |dc| == 1`).
- Odkrywanie (`120 000` `primitive_batch_ops`/zad. + płatna minimalizacja przyczynowa): **`6/6`** rozwiązanych.
- Wyłoniony kombinator wyższego rzędu: `F1(F0(frame_transpose(frame_mirror_col(X))))` (`top_combinator_mdl_gain = 4,9` bitów).
- Wynik na `12` niewidzianych zadaniach testowych w budżecie kontrolnym `2 200` `primitive_batch_ops`:
  - płytki `B0`: **`0 / 12`** (`<= 3/12`),
  - z wyłonionym kombinatorem wyższego rzędu: **`12 / 12`** (`>= 10/12`).
- Status S0.2: **`PASS`**.

### 2.2. Kontrola negatywna (S0.3)
- Podtest A (`20` zadań z `POOL05_TRAIN_100` z losowo permutowanymi wyjściami): `train_solved = 0/20`, `test_solved = 0/20` (`0,00%`), `overfit_gap_pp = 0,00 pp` (`<= 5,0 pp`).
- Podtest B (konstruktywny memorizer tablicowy nad `S_0`, `3/3` par `train` z przetasowanymi wyjściami):
  - bez zapory: `constructive_memorizer_train_exact = True` (`3/3`), `constructive_memorizer_test_solved = False` (`0/1`),
  - pod zaporą `CausalMDLGuard`: `constructive_memorizer_rejected = True` (`reason = "piecewise_memorizer_rejected"`, `mdl_bits = 571,6` vs `target_entropy_bits = 89,69`, `mdl_rejected_exact = 1 >= 1`).
- Status S0.3: **`PASS`**.

### 2.3. Kalibracja szumu baseline'ów `B0` i `B1` na `POOL05_TRAIN_100` (S0.1 / S0.4)

Pomiar wykonano komendą `.\.venv\Scripts\python.exe -m judges.judge_05_oie --calibrate-s0 --freeze-s0 --workers 10` (budżet `200 000` `primitive_batch_ops`/zad., dla `B1` wewnętrzny podział krzyżowy `50/50` permutowany ziarnem z `60 000` operacji/zad. na ekstrakcję półki `Top-32`, łączny czas ścienny `298,599 s`):

| Ziarno | `B0` `exact@1` | `B0` `util` (nierozw.) | `B0` śr. czas | `B1` (50/50 CV) `exact@1` | `B1` `util` (nierozw.) | `B1` śr. czas |
|---:|---:|---:|---:|---:|---:|---:|
| `501` | `2,00%` (`2/100`) | `99,9999%` | `2,0286 s` | `2,00%` (`2/100`) | `100,0000%` | `2,2138 s` |
| `502` | `2,00%` (`2/100`) | `100,0000%` | `2,3558 s` | `2,00%` (`2/100`) | `100,0000%` | `2,6069 s` |
| `503` | `3,00%` (`3/100`) | `100,0000%` | `2,2473 s` | `3,00%` (`3/100`) | `99,9999%` | `2,6077 s` |
| `504` | `4,00%` (`4/100`) | `99,9999%` | `2,7303 s` | `2,00%` (`2/100`) | `99,9999%` | `2,1058 s` |
| `505` | `4,00%` (`4/100`) | `99,9999%` | `2,5340 s` | `3,00%` (`3/100`) | `99,9999%` | `2,5555 s` |
| **Średnia** | **`3,00%`** | **`99,9999%`** | **`2,3792 s`** | **`2,40%`** | **`99,9999%`** | **`2,4179 s`** |

- **Zamrożone parametry szumu i progi `PASS` (`ANEKS_05_OIE-1`)**:
  - `sigma_B0 = 1,0000 pp` (`<= 4,00 pp`), `sigma_B1 = 0,5477 pp`,
  - **`DELTA_B0_PASS_PP = 6,0 pp`** (`max(6.0, ceil_01(3 * 1.0000))`),
  - **`DELTA_B1_PASS_PP = 4,0 pp`** (`max(4.0, ceil_01(3 * 0.5477))`).
- Oba baseline'y spełniają warunek pełnego wykorzystania budżetu (`99,9999% >= 75,0%`) oraz bezpiecznik czasu (`2,3792 s` i `2,4179 s <= 3,0 s/zad.`).

### 2.4. Strażniki AST i granica strefy zamrożonej (S0.5)
- `tests/test_oie_guards.py`: `0` naruszeń w `inventor/oie/` dla wszystkich 5 strażników (`Stdlib & Air-Gap`, `No-Seed & No-Recipe`, `Goal-Contract Isolation`, `Exam Blindness`, `Bitplane Encapsulation`).
- Przetestowano nowe bezobiektowe prymitywy `S_0` (`op_axis_slice_mask` wyłącznie 1-osiowe, `op_axis_repeat_to_ref`, `op_axis_tile_to_ref`, `op_first_nonzero_seed`, `op_grow_step_masked` odrzucające `|dr| + |dc| != 1`, `op_iter_fixpoint` do `32` kroków, `PEEL_MAP`) oraz odmowę uruchomienia `--confirm` bez `--i-acknowledge-single-shot-exam05`.

---

## 3. Wykaz zamrożonych plików w `judges/FROZEN_MANIFEST.json`

### 3.1. `files` (`15` plików `.py` — `14` z `NOGA_01..04` nienaruszonych + `judge_05_oie.py`)
- Wszystkie `14` plików `.py` nóg `01..04`: sumy SHA-256 bit po bicie identyczne ze stanem przed `NOGA_05`.
- `judges/judge_05_oie.py`: `3b819697817a6c4a841364bbc5320152e54234a7708be15cab1bd21cb3bd9e9a` (`42 202` B LF).

### 3.2. `frozen_artifacts` (`7` plików)
| Plik | Tryb | Rozmiar [B] | SHA-256 |
|---|---|---:|---|
| `judges/_arc_agi_1_frozen_220.bin` | `raw` | `73 077` | `e82301454eb408e0eb51df6b318638a69679789d54f9760509704b33ceaef2f3` |
| `judges/_arc_agi_1_oie05_frozen_200.bin` | `raw` | `67 238` | `90fad4b44823f0478842b82a74e323b53ec9c72fef0eebbee82d4db117434fcb` |
| `judges/oie05_s0_calibration.json` | `lf` | `5 693` | `2434db83b1942d716f2d3917be4cbcb2dc0168975044d41f7f1b6ed228d4bc62` |
| `tests/test_oie_guards.py` | `lf` | `25 474` | `dbc609055de268d72a17d79356c96e1e394b728be3bd942efbf71c08babeeaf0` |
| `inventor/oie/contract.py` | `lf` | `12 250` | `8820bfeb1d46d65e95c3c7cb19262f4dbc8ff2ec0b7a3c069e84a5346fe2043e` |
| `inventor/oie/substrate.py` | `lf` | `24 721` | `f3b6ddd52ec828d72a3f4523c1f0c66df547096454dc8640d6959997fcffed78` |
| `inventor/oie/baselines.py` | `lf` | `24 480` | `657e1d7238884d18119ebdceecf103db3376e7db27a51b2452c66e4e48fcb07c` |

---

## 4. Punkt `STOP`

Po zamrożeniu przyrządu i weryfikacji pełnego zestawu testów jednostkowych następuje **bezwzględny `STOP` przed `S1..Sn`**. Strefą swobodną dla iteracji `S1..Sn` pozostają wyłącznie `inventor/oie/{ir.py, combinators.py, archive.py, mdl_guard.py, solver.py}` oraz nowe moduły w `inventor/oie/`.
