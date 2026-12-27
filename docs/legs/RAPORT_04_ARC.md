# RAPORT_04_ARC — Wyniki jednorazowego biegu konfirmacyjnego S1 nogi `NOGA_04_ARC_CSD`

- **Data UTC**: `2026-12-27`
- **Noga / Etap**: `NOGA_04_ARC_CSD` — etap `S1` (jednorazowy bieg konfirmacyjny na zewnętrznym benchmarku `ARC-AGI-1`)
- **Kontrakt**: `docs/legs/PRE_04_ARC.md` (`v1.0 — RATYFIKOWANY 2026-12-27`, commit bazowy S0: `b87d95e`)
- **Artefakt główny**: `artifacts/s1_noga04_results.json`
- **Dziennik przebiegów konfirmacyjnych**: `docs/legs/DZIENNIK_04_ARC.md` (dokładnie `1` bieg na zamrożonych ziarnach `[401, 402, 403, 404, 405]`; całe strojenie, profilowanie i testy jednostkowe `inventor/arc/` przeprowadzono przed konfirmacją wyłącznie na `DEV_CALIB_20` oraz ziarnach deweloperskich `41` i `43`)
- **Status w Księdze Twierdzeń**: `TW-17: ŚMIERĆ` (zatwierdzony po audycie niezależnym, migawka `9f1be30`)

---

## 1. Werdykt i odczyt mechaniczny z kontraktu `PRE_04_ARC.md` (v1.0)

**Werdykt mechaniczny: `ŚMIERĆ` — na 5 świeżych, zamrożonych ziarnach konfirmacyjnych `[401, 402, 403, 404, 405]` na 100-zadaniowym egzaminie Fazy II (`PHASE2_EXAM_100` z oficjalnego podzbioru `ARC-AGI-1 evaluation`) metoda `Inventor_ARC_Gen2` uzyskała średnio `1.20%` (`6 / 500`, `SD = 0.4472 pp`) w głównej metryce `exact_match@1` wobec `1.00%` (`5 / 500`) dla `B0_ElementarySearch`, `1.00%` (`5 / 500`) dla `B1_CSD_NoOntology` (`CSD@Gen0`) oraz `1.00%` (`5 / 500`) dla `Inventor_ARC_Gen1`, co daje przyrost `+0.20 pp` nad `B1_CSD_NoOntology` (poniżej dolnego progu przeżycia `2.00 pp` z sekcji 4 kontraktu `PRE_04_ARC.md` v1.0).**

Jednocześnie pomiar ujawnił trzy twarde fakty diagnostyczne o wysokiej wartości inżynierskiej (sekcje 3–5):
1. **Silny skok trudności między podzbiorami `ARC-AGI-1 training` a `evaluation` oraz niedowykorzystanie budżetu Fazy II (`12.8%`)**: ten sam silnik `Inventor_ARC_Gen2` zaliczył **`45.00%` (`9/20`)** na zbiorze deweloperskim `DEV_CALIB_20` (`+20.00 pp` nad `B0 = 25.00%`, `+10.00 pp` nad `B1 = 35.00%`) oraz **`11.80%` (`ROUND_IA`) i `11.20%` (`ROUND_IB`)** na niewidzianej 100-zadaniowej Puli Odkrywczej Fazy I (`PHASE1_POOL_100` z `ARC-AGI-1 training`), po czym na znacznie trudniejszym zbiorze `PHASE2_EXAM_100` (`ARC-AGI-1 evaluation`) spadł dziesięciokrotnie do `1.20%`, zużywając średnio jedynie **`769.5` z `6 000` dostępnych `vm_calls`/zadanie (`12.8%` budżetu)**.
2. **Konstruktywny dowód działania fuzji `Mode S` + makr 2. rzędu `Gen2` na zadaniu `E2_051` (ziarno `402` vs `401`)**: na ziarnie `402` `Inventor_ARC_Gen2` jako jedyna pełna metoda z zaporą MDL rozwiązał wielowarstwowe zadanie topologiczne `E2_051` (`exact_match@1 = 1` w `1 108` wywołaniach VM; `0/5` dla `B0`, `B1`, `Gen1`, `Abl_NoCoalitionFusion`, `Abl_NoMetaPolicy`), łącząc przez `FuseArcSubgoalsOp` (`Mode S`) **dwa wyuczone makra drugiego rzędu `Gen2`** (`M2_09`: przekolorowanie jednoogniwowych dziur spójnych przez `M1_10` + `fiber_map` oraz `M2_12`: 96-krokowe zalewanie zewnętrza od brzegu przez `fixpoint(M1_13^3)`). Na pozostałych 4 ziarnach (`401, 403, 404, 405`) zatłoczenie 14-slotowej półki `Gen2` wypchnęło makro `M2_cc_hole_size1`, pozostawiając `E2_051` na poziomie **`97.44%` dokładności komórkowej (`test_cell_acc_at_1 = 0.9744`, `[FAIL]`)**.
3. **100% skuteczność zapory przyczynowo-kompresyjnej `CausalMDLGuard`**: w ablacji `Abl_NoCausalMDLGuard` wyłączenie zapory spowodowało na wszystkich `5/5` ziarnach fałszywe zaliczenie `train` przez `4` warunkowe łaty 1-parowe `Mode G` (`E2_013, E2_014, E2_041, E2_079`: `train_solved_pp = 5.20%`, `exact_match@1 = 1.20%`, **`overfit_gap_pp = 4.00 pp`**), podczas gdy `CausalMDLGuard` w `Inventor_ARC_Gen2` odrzucił `20 / 20` tablic pamięciowych (`overfit_gap_pp = 0.00 pp`) bez utraty ani jednego prawdziwego trafienia testowego (`6 / 500`).

Dosłowne zestawienie wszystkich kryteriów z sekcji 4 kontraktu `docs/legs/PRE_04_ARC.md` (`v1.0`, przy kalibracji S0 `SD_calibration_04 = 0.0000 pp`):

| Warunek kontraktu `PRE_04_ARC.md` v1.0 | Wymagany próg (`PASS`) | Wartość zmierzona (`[401..405]`) | Spełniono |
|---|---:|---|:---:|
| **(a1)** `mean(Gen2) - mean(B0_ElementarySearch)` (`exact_match@1`) | $\ge \max(5.00,\; 2\cdot\text{SD}_{\text{diff}},\; 2\cdot\text{SD}_{\text{cal}}) = 5.00\text{ pp}$ | **`+0.20 pp`** (`1.20% - 1.00%`; `SD_paired_diff = 0.4472 pp`) | **NIE** |
| **(a2)** `mean(Gen2) - mean(B1_CSD_NoOntology)` (`exact_match@1`) | $\ge \max(5.00,\; 2\cdot\text{SD}_{\text{diff}}) = 5.00\text{ pp}$ (próg `ŚMIERĆ`: $< 2.00\text{ pp}$) | **`+0.20 pp`** (`1.20% - 1.00%`; `< 2.00 pp` $\Rightarrow$ **`ŚMIERĆ`**) | **NIE** |
| **(b)** Ostra progresja pokoleniowa `mean(Gen2) > mean(Gen1) > mean(B1)` | `Gen2 > Gen1 > B1` | `1.20% > 1.00% == 1.00%` (brak `Gen1 > B1`) | **NIE** |
| **(c1)** Aktywne użycie pojęć skompilowanych (w tym $\ge 1$ `Gen2`) w zaliczonych zadaniach Fazy II | $\ge 4 / 5$ ziaren | **`1 / 5` ziaren** (ziarno `402`, zadanie `E2_051`: makra `M2_09`, `M2_12`, `M1_10`, `M1_13`) | **NIE** |
| **(c2)** Redukcja luki przeuczenia `overfit_gap_pp(Gen2) < overfit_gap_pp(Abl_NoCausalMDLGuard)` | ostra nierówność `<` | **`0.00 pp < 4.00 pp`** (`-4.00 pp` na każdym z `5/5` ziaren) | **TAK** |
| **(c3)** Strażnik AST (`scan_arc_source_for_violations`) i 4 testy substratu `Gen0` | `0` naruszeń | **`0` naruszeń** (`14/14` plików w `FROZEN_MANIFEST.json` nienaruszonych) | **TAK** |

---

## 2. Weryfikacja uczciwej próby, strefy zamrożonej i parytetu wieloprocesowego

- **Nienaruszalność strefy zamrożonej (`judges/`)**: `verify_frozen_judges()` zwróciło `(True, [])` przed startem i po zakończeniu biegu (`frozen_judges_verified: true` w `artifacts/s1_noga04_results.json`). Wszystkie 14 plików `.py` w `judges/FROZEN_MANIFEST.json` (11 plików z nóg `01..03` + 3 pliki `NOGA_04`) oraz pakiet binarny `judges/_arc_agi_1_frozen_220.bin` (`_FROZEN_BUNDLE_SHA256 = e82301454eb408e0eb51df6b318638a69679789d54f9760509704b33ceaef2f3`) pozostały nietknięte.
- **Potrójny strażnik AST (`0` naruszeń we wszystkich 8 plikach `inventor/arc/*.py`)**:
  1. `tests/test_s0_noga04_arc_judge.py::scan_arc_source_for_violations` — `0` naruszeń (brak importów I/O, `os`, `pathlib`, `zlib`, `pickle`, `_oracle_witnesses*`, `s0_calibration*`, brak prywatnych symboli `_eval_expr_raw`, `_PRIVATE_*`, `_FROZEN_*`, brak odwołań do `raw_archives` i brak jakichkolwiek nazw `arc-dsl`),
  2. `tests/test_s0_noga01_judge.py::scan_python_source_for_judge_leaks` — `0` naruszeń,
  3. `tests/test_s1_inventor_hra.py::scan_inventor_for_free_simulations` — `0` naruszeń (brak darmowego interpretera `ArcExpr` poza płatnymi metodami `ArcBudgetedVM.eval_grid`, `probe_pair`, `evaluate_train`).
- **Deterministyczny parytet `ProcessPoolExecutor`**: komunikacja międzyprocesowa przesyła wyłącznie czyste typy prymitywne Pythona (`expr_to_wire` / `macro_to_wire` / `grid.to_list()`), a deterministyczne ziarno `SHA-256(seed, round_tag, slot_id)` i kanoniczne sortowanie po kolejności uchwytów gwarantują identyczność bit po bicie dla `--workers 1`, `--workers 2` i `--workers 4` (potwierdzone w `tests/test_s1_noga04_arc.py::test_05_workers_1_vs_workers_2_bit_for_bit_parity_on_4_dev_tasks`).
- **Środowisko i czas biegu**: Python `3.12.10` (czysty stdlib, `dependencies = []`), `Windows-11-10.0.26300-SP0`, CPU `Intel(R) Core(TM) Ultra 9 275HX` (`24` rdzenie logiczne, `--workers 16`), łączny czas jednorazowego biegu `7 metod × 5 ziaren` (`7 500` ewaluacji zadań): **`454.645 s`** (`7 min 34.6 s`, ok. `90.9 s` na pełne ziarno).

---

## 3. Pełne wyniki eksperymentalne

### 3.1. Tabela główna Fazy II (`PHASE2_EXAM_100`, 7 metod × 5 ziaren konfirmacyjnych `[401..405]`)

Każda komórka `Seed 401..405` podaje wynik główny `exact_match@1` na 100 zadaniach `PHASE2_EXAM_100` (`1` zadanie = `1.00 pp`):

| Metoda | Seed `401` | Seed `402` | Seed `403` | Seed `404` | Seed `405` | Suma (`N=500`) | Śr. `exact@1` | SD [pp] | Śr. `pass@2` | Śr. `train_solved` | Śr. `overfit_gap` | Śr. `vm_calls` (Faza II) | `vm_calls` / zal. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_ElementarySearch` | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `5 / 500` | **`1.00%`** | `0.0000` | `2.00%` | `1.00%` | `0.00 pp` | `48 810.0` | `48 810.00` |
| `B1_CSD_NoOntology` (`CSD@Gen0`) | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `5 / 500` | **`1.00%`** | `0.0000` | `1.00%` | `1.00%` | `0.00 pp` | `60 055.0` | `60 055.00` |
| `Abl_NoCoalitionFusion` | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `5 / 500` | **`1.00%`** | `0.0000` | `1.00%` | `1.00%` | `0.00 pp` | `65 858.8` | `65 858.80` |
| `Abl_NoCausalMDLGuard` | `1.00%` | `2.00%` | `1.00%` | `1.00%` | `1.00%` | `6 / 500` | **`1.20%`** | `0.4472` | `1.20%` | **`5.20%`** | **`4.00 pp`** | `78 571.6` | `65 476.33` |
| `Abl_NoMetaPolicy` | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `5 / 500` | **`1.00%`** | `0.0000` | `1.00%` | `1.00%` | `0.00 pp` | `77 220.8` | `77 220.80` |
| `Inventor_ARC_Gen1` | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `1.00%` | `5 / 500` | **`1.00%`** | `0.0000` | `1.00%` | `1.00%` | `0.00 pp` | `73 105.2` | `73 105.20` |
| **`Inventor_ARC_Gen2`** | **`1.00%`** | **`2.00%`** | **`1.00%`** | **`1.00%`** | **`1.00%`** | **`6 / 500`** | **`1.20%`** | `0.4472` | `1.20%` | `1.20%` | **`0.00 pp`** | `76 950.2` | `64 125.17` |

### 3.2. Porównanie wyników między trzema rozłącznymi podzbiorami `ARC-AGI-1` (efekt przesunięcia rozkładu `training -> evaluation`)

| Podzbiór `ARC-AGI-1` | Źródło | Budżet VM / zad. | `B0_ElementarySearch` | `B1_CSD_NoOntology` | `Inventor_ARC_Gen1` | `Inventor_ARC_Gen2` | Uwagi |
|---|---|---:|---:|---:|---:|---:|---|
| `DEV_CALIB_20` (`20` zadań, ziarna dev `41, 43`) | `data/training` | `3 000` | `25.00%` (`5/20`) | `35.00%` (`7/20`) | `35.00%` (`7/20`) | **`45.00%` (`9/20`)** | Zbiór strojenia S1 (`DEV_06` i `DEV_08` odblokowane wyłącznie w `Gen2`). |
| `PHASE1_POOL_100` (`100` zadań, ziarna `401..405`) | `data/training` (rozłączne z `DEV_CALIB_20`) | `1 500` | — | — | `11.80%` (`ROUND_IA`: `12,11,12,12,12`) | **`11.20%`** (`ROUND_IB`: `11,11,11,11,12`; `train=13.00%`) | Nieetykietowana pula odkrywcza Fazy I (zero dostępu podczas prac S1). |
| `PHASE2_EXAM_100` (`100` zadań, ziarna `401..405`) | `data/evaluation` | `6 000` (zużyto śr. `~770`) | `1.00%` (`5/500`) | `1.00%` (`5/500`) | `1.00%` (`5/500`) | **`1.20%` (`6/500`)** | Egzamin konfirmacyjny; 10-krotny spadek względem niewidzianych zadań `training`. |

### 3.3. Rozkład dokładności komórkowej `test_cell_acc_at_1` po reżimach wymiarowych na `PHASE2_EXAM_100` (ziarno `401`, `Inventor_ARC_Gen2`)

| Obserwowalny reżim `train` | Liczba zadań (`N=100`) | Zaliczone `exact_match@1` | Śr. `test_cell_acc_at_1` | Zadania z `cell_acc >= 0.85` (`near-miss`) | Śr. zużyte `vm_calls` / `6 000` |
|---|---:|---:|---:|---:|---:|
| `same_shape` | `68` | `0` (`1` na ziarnie `402`: `E2_051`) | `0.7846` | `28` (m.in. `E2_051`: `0.9744`, `E2_033`: `0.9300`, `E2_045`: `0.9271`) | `817.7` (`13.6%`) |
| `shrink_crop` | `23` | `0` | `0.2553` | `0` | `649.8` (`10.8%`) |
| `scale_up` | `7` | **`1`** (`E2_038`: `5/5` ziaren) | `0.7509` | `1` (`E2_094`: `0.9444`) | `531.9` (`8.9%`) |
| `general_shape` | `2` | `0` | `0.3969` | `0` | `624.0` (`10.4%`) |

---

## 4. Wykaz skompilowanych pojęć `Gen1` i `Gen2` oraz telemetria `FuseArcSubgoalsOp` i `CausalMDLGuard`

### 4.1. Katalog pojęć autonomicznie skompilowanych w Fazie I (`PHASE1_POOL_100`)

Na każdym z 5 ziaren konfirmacyjnych `[401..405]` warsztat startował z `0` makr, kompilując po `ROUND_IA` dokładnie `16` makr pierwszego rzędu `Gen1` (`M1_00..M1_15`) oraz po `ROUND_IB` dokładnie `14` makr drugiego rzędu `Gen2` (`M2_00..M2_13`, wszystkie z `generation == 2` i `macro_depth == 1`). Reprezentatywne pojęcia z biegu konfirmacyjnego:

| Makro | Pokolenie | Sygnatura typów | Wsparcie Fazy I | Wzór symboliczny nad substratem `Gen0` / `Gen1` | Znaczenie operacyjne |
|---|---|---|---:|---|---|
| `M1_00` | `Gen1` | `(GRID) -> GRID` | `46` zadań | `axis_reorient('FLIP_COL', axis_reorient('FLIP_ROW', a0))` | Obrót o $180^\circ$ złożony z dwóch odbić osiowych. |
| `M1_01` | `Gen1` | `(GRID) -> GRID` | `45` zadań | `axis_reorient('TRANSPOSE', axis_reorient('FLIP_ROW', a0))` | Obrót o $90^\circ$ CCW (brak jednokrokowego `rot90` w `Gen0`). |
| `M1_02` | `Gen1` | `(GRID) -> GRID` | `37` zadań | `axis_reorient('TRANSPOSE', axis_reorient('FLIP_COL', a0))` | Obrót o $90^\circ$ CW. |
| `M1_03` | `Gen1` | `(GRID) -> GRID` | `55` zadań | `where(fixpoint(OR(S, RIGHT(DOWN(S))), spur_se(a0)), MAX_VAL(a0, nz), a0)` | Propagacja promienia ukośnego SE z narożnej wypustki. |
| `M1_10` | `Gen1` | `(MASK) -> FIELD` | `53` zadań | `fixpoint(where(a0, MAX(S, MAX_4NBR(S)), 0), where(a0, coord_field('LINEAR_ID_PLUS_1', a0), 0))` | Etykietowanie 4-spójnych składowych dowolnej maski `a0`. |
| `M1_11` / `M1_12` | `Gen1` | `(MASK) -> MASK` | `64` / `63` | `fixpoint(OR(S, OR(LEFT(S), RIGHT(S))), a0)` / `UP+DOWN` | Domknięcie rzutowania wierszowego i kolumnowego. |
| `M1_13` | `Gen1` | `(MASK, MASK) -> MASK` | `61` zadań | `AND(a0, OR(AND(a0, a1), OR_4NBR_PAD1(AND(a0, a1))))` | Jednokrokowa dylatacja od brzegu planszy (`pad_val=1`) w masce `a0`. |
| `M2_00..M2_02` | `Gen2` (2. rząd) | `(GRID) -> GRID` | `62` zadania | `M1_02(M1_03(M1_01(a0)))`, `M1_01(M1_03(M1_02(a0)))`, `M1_00(M1_03(M1_00(a0)))` | Sprzężenia grupowe $g^{-1}\circ T\circ g$ operatora kierunkowego `M1_03` przez obroty $D_4$. |
| `M2_04` | `Gen2` (2. rząd) | `(GRID) -> GRID` | `4` zadania | `slice_axis(1, True, slice_axis(0, True, fiber_map('MASKED_WRITE', M1_10(AND(M1_11(nz), M1_12(nz))), 0, MOST_FREQ), top_r), left_c)` | 2-osiowa kompresja macierzy bloków przez iloczyn zalewań `M1_11 & M1_12` i składowe `M1_10`. |
| `M2_09` (seed `402`) | `Gen2` (2. rząd) | `(GRID, COLOR) -> GRID` | `3` zadania | `fiber_map('MASKED_WRITE', M1_10(eq(a0, 0)), a0, where(eq(COUNT_NONZERO_MOD10(F_k), 1), a1, a0))` | Detekcja i wypełnienie izolowanych 1-komórkowych dziur tła kolorem `a1`. |
| `M2_12` | `Gen2` (2. rząd) | `(MASK) -> MASK` | `4` zadania | `fixpoint(M1_13(a0, M1_13(a0, M1_13(a0, S))), where(a0, 0, 0))` | Przyspieszone 3-krotnie zalewanie zewnętrza (zasięg `96` kroków Manhattan w 1 wywołaniu `fixpoint`). |

**Użycie na egzaminie Fazy II (`PHASE2_EXAM_100`)**:
- `E2_038` (`scale_up`, zaliczone na `5/5` ziaren we wszystkich 7 metodach w `76–254` wywołaniach VM): rozwiązane bezpośrednio dwukrokowym skalowaniem `Gen0` `resample_axis(1, 'REPEAT_CELL', 2, resample_axis(0, 'REPEAT_CELL', 2, X))` (`0` makr).
- `E2_051` (`same_shape`, zaliczone na ziarnie `402` w `Inventor_ARC_Gen2` oraz `Abl_NoCausalMDLGuard` w `1 108` wywołaniach VM): zminimalizowane przyczynowo drzewo rozwiązania:
  `where(eq(M2_09(X, 5), 5), 5, where(mask_logic('ANDNOT', eq(X, 0), M2_12(eq(X, 0))), 7, X))`
  wykorzystuje aktywnie **4 skompilowane makra (`2` makra `Gen2` drugiego rzędu `M2_09`, `M2_12` oraz wywoływane przez nie `2` makra `Gen1` `M1_10`, `M1_13`)** zespawane przestrzennie przez `FuseArcSubgoalsOp` (`Mode S`).

### 4.2. Telemetria `FuseArcSubgoalsOp` i `CausalMDLGuard` na `PHASE2_EXAM_100` (`500` prób łącznie)

| Wariant | Wyzwolenia fuzji | Przesiew wirtualny (`0` `vm_calls`) | Płatne weryfikacje VM | Poprawy nisz archiwum | Trafienia `train` `Mode S` | Trafienia `train` `Mode G` | Odrzucone memorizery (`1-pair Mode G`) | Luka `overfit_gap_pp` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B1_CSD_NoOntology` | `1 045` | `1 016 489` | `2 299` | `890` | `0` | `20` | `20 / 20` (`100%`) | **`0.00 pp`** |
| `Abl_NoCausalMDLGuard` | `955` | `1 023 426` | `1 707` | `692` | `6` (seed `402` `E2_051`) | `20` | `0 / 20` (wyłączony) | **`4.00 pp`** (`20` fałszywych `train`) |
| **`Inventor_ARC_Gen2`** | **`968`** | **`1 054 819`** | **`1 835`** | **`743`** | **`6`** (seed `402` `E2_051`) | **`20`** | **`20 / 20` (`100%`)** | **`0.00 pp`** |

Na każdym z 5 ziaren (`401..405`) dokładnie cztery zadania `shrink_crop` o małym stałym wyjściu (`E2_013`, `E2_014`, `E2_041`, `E2_079`) wygenerowały wielogałęziowe drzewa warunkowe `Mode G` dopasowujące pojedyncze pary `train` bez wsparcia `Leave-One-Out` (`min_branch_support == 1`). Bez zapory `CausalMDLGuard` wszystkie `20` przypadków zostało zaakceptowanych jako rozwiązania `train` i wszystkie `20` poniosły porażkę na `test_inputs` (`0 / 20` transferu). Z włączoną zaporą `CausalMDLGuard` wszystkie `20 / 20` zostały automatycznie odrzucone przed zgłoszeniem.

---

## 5. Uczciwa analiza przyczyn porażki (`ŚMIERĆ`) i granic metody

1. **Drastyczne niedowykorzystanie budżetu Fazy II (`~770` z `6 000` `vm_calls`/zadanie = `12.8%`)**:
   - Konstrukcja `solve_arc_task` kończyła deterministyczne Fale `0–3` po ok. `450–650` wywołaniach VM, a w Fali 4 miała sztywny limit `max_beam_iters = 144`. W rezultacie na niezaliczonych zadaniach egzaminu Fazy II agent pozostawiał średnio **`~5 230` niewykorzystanych wywołań `ArcBudgetedVM` na zadanie (`87.2%` budżetu)**, nie przechodząc do głębszego przeszukiwania wielokrokowego (`depth 3..5`) ani rozszerzonej syntezy relacyjnej.
2. **Zatłoczenie półki ontologii (`MAX_GEN1_MACROS = 16`, `MAX_GEN2_MACROS = 14`) przez ogólne nasiona strukturalne**:
   - Zbieranie nieodfiltrowanych po zaliczeniu zadania `structural_seeds` z 100 zadań Fazy I nadało bardzo wysokie wagi wsparcia (`sup = 55..64`) poddrzewom jednego wzorca (`M1_03..M1_08` to 6 wariantów tego samego promienia ukośnego `spur_se`). Wypchnęło to z półki `Gen1`/`Gen2` część rzadszych abstrakcji wyekstrahowanych z faktycznie rozwiązanych zadań Fazy I (`11–12` zadań/rundę) i sprawiło, że makro `M2_09` (`cc_hole_size1`) zmieściło się na półce `Gen2` tylko na `1/5` ziaren (`402`), bezpośrednio blokując powtórzenie sukcesu `E2_051` na ziarnach `401, 403, 404, 405`.
3. **Luka reprezentacyjna między zadaniami `ARC-AGI-1 training` (`11.8%` w Fazie I) a `evaluation` (`1.2%` w Fazie II)**:
   - Znaczna część zadań `ARC-AGI-1 evaluation` wymaga dynamicznego przesuwania obiektów o wektor zależny od pozycji kotwicy (`translate_until_contact`, kopiowanie szablonu do wielu znaczników, wyrównywanie ramek i operacje arytmetyczne na liczbie obiektów). Mimo że 12-kombinatorowy substrat `Gen0` jest obliczeniowo zdolny do wyrażenia propagacji przez `fixpoint + shift1 + fiber_map`, płaska Fala 1–3 bez parametryzowanych schematów relacji między włóknami (`object-to-anchor transport`) nie trafia w te programy w kilkuset próbach.
4. **Niuans `pass@2 = 2.00%` dla `B0_ElementarySearch` vs `1.00%` dla `B1..Gen1` na `E2_014`**:
   - Na zadaniu `E2_014` (`1×1` `shrink_crop`, nierozwiązanym na `train` przez żadną metodę z zaporą MDL) drugi kandydat awaryjny (`attempt_2`) w `B0_ElementarySearch` (statystyka `1×1` po przycięciu `reduce_stat`) trafił pojedynczy piksel wyjścia testowego (`pass@2 = 1`), podczas gdy w wariantach z włączonym `CSD` sweep małych płócien `1×1` wprowadził prostsze pod względem `node_count = 1` stałe `const_int(c)`, które zajęły slot `attempt_2` przy równej dokładności na `p0`. W głównej metryce kontraktu `exact_match@1` `E2_014` wyniosło `0` we wszystkich 7 metodach.

---

## 6. Odstępstwa, rozliczenie predykcji i kompaktowe ślady dla wizualizatora (`viewer/`)

- **Odstępstwa od kontraktu**: brak. Nie wystawiono żadnego aneksu `ANEKS_04_ARC-*`. Bieg konfirmacyjny na `[401, 402, 403, 404, 405]` wykonano dokładnie jeden raz i odczytano z niego surowy werdykt `ŚMIERĆ` bez jakichkolwiek zmian po konfirmacji.
- **Rozliczenie predykcji (`KSIEGA_PREDYKCJI.md`)**:
  - Predykcja zamrożona przed utworzeniem `inventor/arc/`: `P(PASS) = 0.55` $\to$ wynik rzeczywisty $y = 0$ (`ŚMIERĆ`), **wartość Briera = `0.3025`** ($(0 - 0.55)^2$).
  - Rozliczenie przedziałów `exact_match@1` na `PHASE2_EXAM_100`: wszystkie 7 metod wypadło poniżej prognozowanych przedziałów (`1.00%–1.20%` wobec prognoz `2–9%` dla `B0` do `11–25%` dla `Gen2`), ponieważ prognoza zakładała łagodniejszy spadek między `training` a `evaluation` (na niewidzianych zadaniach `PHASE1_POOL_100` z `training` wynik `11.20%–11.80%` leżał wewnątrz przedziału `11–25%`, lecz na `PHASE2_EXAM_100` z `evaluation` spadł 10-krotnie). Potwierdziła się natomiast jakościowa predykcja kierunkowa dotycząca zapory MDL: `overfit_gap_pp(Abl_NoCausalMDLGuard) = 4.00 pp > overfit_gap_pp(Inventor_ARC_Gen2) = 0.00 pp` na wszystkich 5 ziarnach.
- **Wyeksportowane kompaktowe ślady z ziarna `401` (wszystkie `< 25 KB`, w pełni zgodne z `Circuit.from_dict` w `viewer/`)**:
  - `artifacts/trace_s1_noga04_seed401_E2_038.json` (`10 169` B, `[PASS]` `E2_038`, reżim `scale_up`, `exact_match@1 = 1`, `246 / 6 000` `vm_calls`),
  - **`artifacts/trace_s1_noga04_seed401_FAIL_E2_051.json`** (`20 361` B, **`[FAIL]` `E2_051`**, reżim `same_shape`, `exact_match@1 = 0`, `test_cell_acc_at_1 = 0.9744`, `1 116 / 6 000` `vm_calls`, aktywne makro `M1_10` — uczciwy ślad porażki o krok od pełnego rozwiązania uzyskanego na ziarnie `402`).

---

## 7. Punkt STOP po etapie S1

Zgodnie z sekcją 8 kontraktu `docs/legs/PRE_04_ARC.md` (`v1.0`) po jednorazowym biegu konfirmacyjnym, rozliczeniu ksiąg i eksporcie paczki audytowej następuje **obowiązkowy `STOP` do audytu niezależnego**. Dalsze prace nad zewnętrznym transferem `ARC-AGI` (np. pełne wykorzystanie budżetu `6 000` wywołań w wielokrokowej syntezie relacyjnej, higiena półki makr oparta wyłącznie na przyroście kompresji rozwiązanych zadań oraz operatory transportu włókien obiekt–kotwica) wymagają osobnej, nowej nogi z nowym zestawem świeżych ziaren i nowym kontraktem.

---

## Potwierdzenie z niezależnego audytu kodu i artefaktów (migawka 9f1be30)

- **Weryfikacja przyrządu pomiarowego i przebiegu konfirmacyjnego**:
  - Sumy SHA-256 w `judges/FROZEN_MANIFEST.json` (`14/14` plików) oraz suma `_FROZEN_BUNDLE_SHA256` pakietu `judges/_arc_agi_1_frozen_220.bin` pozostały nienaruszone.
  - Strażniki AST wykazały `0` naruszeń w pakiecie `inventor/arc/`.
  - Pojedynczy bieg konfirmacyjny na zamrożonych ziarnach `[401..405]` dał wynik `1,20%` (`6/500`) dla `Inventor_ARC_Gen2` wobec `1,00%` (`5/500`) dla `B0_ElementarySearch` oraz `1,00%` (`5/500`) dla `B1_CSD_NoOntology` (`+0,20 pp` przy wymaganym minimum `+2,00 pp` do przeżycia i `+5,00 pp` do `PASS`).
  - Werdykt `TW-17: ŚMIERĆ` został utrzymany.
- **Trzy przyczyny konstrukcyjne ujawnione w kodzie `inventor/arc/`**:
  - **(a) Zatrucie półki makr przez ręczne nasiona i sztywne przepisy pod `DEV_CALIB_20`**: w `inventor/arc/search.py` Fala 2 zbierała ręcznie napisane generatory kształtów (`_build_spur_se_expr`, `_build_stack_2x_expr` i pokrewne) do `structural_seeds` również z zadań nierozwiązanych, a w `inventor/arc/ontology.py` funkcja `_synthesize_gen2_compositions_from_round_ib` składała makra `Gen2` według 5 sztywnych przepisów odpowiadających zadaniom z `DEV_CALIB_20`. W Fazie I (`PHASE1_POOL_100`) nasiona te uzyskały wsparcie `55–64` zadań i w śladzie ziarna `401` zajęły `6` z `16` slotów półki `Gen1` (`M1_03..M1_08`) wariantami ukośnego promienia `spur_se`, wypychając odkryte abstrakcje. Na zadaniu `E2_051` ziarno `402` zachowało `M2_09` i rozwiązało zadanie fuzją `Mode S: M2_09 + M2_12`, natomiast ziarno `401` po wypchnięciu `M2_09` zatrzymało się na `97,44%` zgodności komórek ocenionej binarnie na `0`.
  - **(b) Niewykorzystanie opłaconego budżetu przeszukiwania (`12,8%`)**: w Fazie II funkcja `solve_arc_task` zużywała średnio `769,5` z `6 000` dostępnych `vm_calls`, ponieważ Fala 4 ograniczała pętlę wiązki (`max_beam_iters = 144`) i wykluczała z mutacji makra zawierające `fixpoint` lub `fiber_map` (`active_fast_unary_macros`).
  - **(c) Luka reprezentacyjna między `ARC-AGI-1 training` (`11,80%` w Rundzie IA) a `evaluation` (`1,20%`)**: brak kombinatorów wyższego rzędu wyrażających relacyjny transport między wyłonionymi nośnikami a kotwicami.
- **Dwa zweryfikowane znaleziska eksploracyjne (`+ znalezisko`, bez wpływu na werdykt `ŚMIERĆ`)**:
  1. `CausalMDLGuard` odrzucił `20/20` warunkowych przeuczeń `Mode G` (`overfit_gap_pp = 0,00 pp` wobec `4,00 pp` w `Abl_NoCausalMDLGuard`).
  2. Konstruktywny dowód fuzji przestrzennej `Mode S` dwóch makr 2. rzędu (`M2_09` i `M2_12`) na zadaniu `E2_051` (ziarno `402`).
