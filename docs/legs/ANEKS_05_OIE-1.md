# ANEKS_05_OIE-1 — Korekta przyrządu pomiarowego S0 i domknięcie granicy strefy zamrożonej

- **Kontrakt bazowy**: `docs/legs/PRE_05_OIE_CORE.md` (`v1.0`, `2026-12-28`)
- **Commit bazowy przed aneksem**: `ea2ad9b`
- **Data sporządzenia i ratyfikacji**: `2026-12-28`
- **Status**: **RATYFIKOWANY przez użytkownika przed rozpoczęciem `S1..Sn`**
- **Potwierdzenie braku wglądu w dane konfirmacyjne**: Sporządzono i ratyfikowano przy `exam05_runs_executed = 0` (`0` odczytów i `0` uruchomień na `EXAM05_DISJOINT_100`) oraz `0` iteracji `S1`.

---

## 1. Powód aneksu (wynik audytu S0 na commicie `ea2ad9b`)

- **Bloker S0-A**: Zamrożony `judges/judge_05_oie.py` rzucał na sztywno `RuntimeError` dla `--confirm` i nie posiadał nieprzezroczystej bramki `--eval-dev` / `--confirm`, co uniemożliwiłoby późniejszy przebieg konfirmacyjny bez naruszenia `FROZEN_MANIFEST.json`.
- **Bloker S0-B**: `judges/judge_05_oie.py` importował licznik budżetu, substrat i baseline'y ze strefy swobodnej `inventor/oie/` bez zamrożenia ich sum SHA-256 w `frozen_artifacts`.
- **Bloker S0-C**: W `baselines.py` występował błąd przycinania kopca `frontier[-1]` oraz odcięcie morfizmów ramki/osi powyżej `depth <= 1`, a bezobiektowemu substratowi `S_0` brakowało elementarnych operacji bitowo-osiowych oraz limitu `32` kroków `fixpoint` dla siatek `30×30`.
- **Usterka S0-D**: Kontrola negatywna S0.3 nie zawierała konstruktywnego kandydata memorizującego wyzwalającego odrzucenie przez `CausalMDLGuard` (`mdl_rejected_exact >= 1`).

---

## 2. Zakres zmian wprowadzonych przed zamrożeniem S0

1. **Nieprzezroczysty Sędzia (`judges/judge_05_oie.py`)**: Dodano pełne ścieżki `--calibrate-s0 [--freeze-s0]`, `--eval-dev` oraz jednorazowy `--confirm --i-acknowledge-single-shot-exam05` (z blokadą ponownego uruchomienia przy istnieniu `artifacts/s1_noga05_results.json`). Sędzia przekazuje do solvera wyłącznie `SupervisedBatchContract` (same pary `train`), a pary `test` ocenia prywatnie pod własnym `BudgetCounter`. Zaostrzono także formułę wyznaczania progów kalibracji S0 do `DELTA_B0_PASS_PP = max(6.0, ceil_01(3 * sigma_B0))` oraz `DELTA_B1_PASS_PP = max(4.0, ceil_01(3 * sigma_B1))`.
2. **Granica strefy zamrożonej (`judges/FROZEN_MANIFEST.json`)**: Do `frozen_artifacts` dodano `judges/_arc_agi_1_frozen_220.bin`, `judges/_arc_agi_1_oie05_frozen_200.bin`, `judges/oie05_s0_calibration.json`, `tests/test_oie_guards.py`, `inventor/oie/contract.py`, `inventor/oie/substrate.py` oraz `inventor/oie/baselines.py` (obok `15` zamrożonych plików `.py` w `files`: `14` nienaruszonych z `NOGA_01..04` + `judges/judge_05_oie.py`). W strefie swobodnej dla `S1..Sn` pozostają `inventor/oie/{ir.py, combinators.py, archive.py, mdl_guard.py, solver.py}` oraz nowe moduły w `inventor/oie/`, pod warunkiem zachowania kompatybilności wstecznej dla `baselines.py` i strażnika AST zakazującego bezpośrednich operacji na bitplanach poza `substrate.py` i `contract.py`.
3. **Elementarny substrat `S_0` i baseline'y (`substrate.py`, `ir.py`, `baselines.py`)**: Podniesiono limit `op_iter_fixpoint` z `16` do `32`, dodano wyłącznie bezobiektowe operacje elementarne (`op_axis_slice_mask` na 1 osi, `op_axis_repeat_to_ref` i `op_axis_tile_to_ref` na 1 osi, `op_first_nonzero_seed` przez `nz & -nz`, `op_grow_step_masked` dla `|dr| + |dc| == 1` oraz kombinator pętli nośników `PEEL_MAP` w `SkillIR`) przy zachowaniu zakazu `arc-dsl`. Usunięto błędy przeszukiwania w `baselines.py`.
4. **Kontrola negatywna S0.3 i księgi**: Dodano podtest konstruktywnego memorizera tablicowego w S0.3 (`constructive_memorizer_rejected == True`, `mdl_rejected_exact >= 1`) oraz zsynchronizowano `README.md`, `KSIEGA_TWIERDZEN.md` (`TW-19`), `KATALOG_NOG.md`, `DZIENNIK_05_OIE.md` i `docs/legs/RAPORT_S0_NOGA05.md`.

---

## 3. Wykaz zamrożonych sum SHA-256 po wykonaniu `S0-FIX`

Wszystkie `14` wcześniejszych plików `.py` w `judges/` (`NOGA_01..04`) zachowało bit po bicie niezmienione sumy SHA-256. Zamrożone pozycje `NOGA_05_OIE_CORE` w `judges/FROZEN_MANIFEST.json`:

| Strefa manifestu | Plik | Tryb sumy | Rozmiar [B] | SHA-256 |
|---|---|---|---:|---|
| `files` (`frozen_judges`) | `judges/judge_05_oie.py` | `lf` | `42 202` | `3b819697817a6c4a841364bbc5320152e54234a7708be15cab1bd21cb3bd9e9a` |
| `frozen_artifacts` | `judges/_arc_agi_1_frozen_220.bin` | `raw` | `73 077` | `e82301454eb408e0eb51df6b318638a69679789d54f9760509704b33ceaef2f3` |
| `frozen_artifacts` | `judges/_arc_agi_1_oie05_frozen_200.bin` | `raw` | `67 238` | `90fad4b44823f0478842b82a74e323b53ec9c72fef0eebbee82d4db117434fcb` |
| `frozen_artifacts` | `judges/oie05_s0_calibration.json` | `lf` | `5 693` | `2434db83b1942d716f2d3917be4cbcb2dc0168975044d41f7f1b6ed228d4bc62` |
| `frozen_artifacts` | `tests/test_oie_guards.py` | `lf` | `25 474` | `dbc609055de268d72a17d79356c96e1e394b728be3bd942efbf71c08babeeaf0` |
| `frozen_artifacts` | `inventor/oie/contract.py` | `lf` | `12 250` | `8820bfeb1d46d65e95c3c7cb19262f4dbc8ff2ec0b7a3c069e84a5346fe2043e` |
| `frozen_artifacts` | `inventor/oie/substrate.py` | `lf` | `24 721` | `f3b6ddd52ec828d72a3f4523c1f0c66df547096454dc8640d6959997fcffed78` |
| `frozen_artifacts` | `inventor/oie/baselines.py` | `lf` | `24 480` | `657e1d7238884d18119ebdceecf103db3376e7db27a51b2452c66e4e48fcb07c` |
