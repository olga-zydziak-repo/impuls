# PRE_04_ARC — Kontrakt badawczy nogi `NOGA_04_ARC_CSD`

- **Wersja**: `v1.0 — RATYFIKOWANY 2026-12-27`
- **Noga**: `NOGA_04_ARC_CSD`
- **Status przyrządu**: etap `S0` (pobranie i zamrożenie 220-zadaniowego pakietu `ARC-AGI-1`, budowa, weryfikacja i zamrożenie Sędziego `judges/noga04_arc_judge.py` przed utworzeniem pakietu `inventor/arc/`)
- **Środowisko**: czysta biblioteka standardowa Pythona `>=3.12` (`dependencies = []`), 100% praca offline z kryptograficznie zweryfikowanego pakietu `judges/_arc_agi_1_frozen_220.bin`

---

## 1. Teza i zakres

Na zewnętrznym benchmarku **`ARC-AGI-1`** agent `Inventor_ARC_Gen2` — startujący wyłącznie z zamkniętego, bezobiektowego substratu **12 elementarnych kombinatorów `Gen0`** (bez gotowych funkcji `arc-dsl` takich jak jednokrokowy `rot90`, 2-osiowy `crop_bbox`, `objects` czy `flood_fill`) oraz pustej biblioteki makr — potrafi w dwóch nieetykietowanych rundach Fazy I (`PHASE1_POOL_100`: `ROUND_IA -> Gen1`, `ROUND_IB -> Gen2`) autonomicznie skompilować dwupokoleniową ontologię makr `ArcMacro`, wyewoluować meta-politykę poszukiwania i połączyć je z koalicyjną fuzją podcelów (`CSD`) oraz zaporą przyczynowo-kompresyjną `CausalMDLGuard`, pokonując na zamrożonym 100-zadaniowym egzaminie Fazy II (`PHASE2_EXAM_100`) zarówno elementarne przeszukiwanie `B0_ElementarySearch`, jak i pełną metodę koalicyjną pozbawioną uczenia ontologii `B1_CSD_NoOntology` (`CSD@Gen0`) w identycznym budżecie wywołań `ArcBudgetedVM`.

**Poza zakresem tego kontraktu:**
- jakiekolwiek zewnętrzne modele neuronowe, `torch`, zewnętrzne API lub LLM,
- ręcznie pisane operatory obiektowe i geometryczne typu `arc-dsl` zaszyte w Pythonie poza złożeniami 12 kombinatorów `Gen0`,
- modyfikacje któregokolwiek z 11 zamrożonych plików `.py` z nóg `NOGA_01_HRA`, `NOGA_02_RSI` i `NOGA_03_CSD` w `judges/`, a także `sim/*`, `viewer/*`, `pyproject.toml` i wcześniejszych pakietów `inventor/*`.

---

## 2. Pomiar, korpus `ARC-AGI-1` i Sędzia (`judges/noga04_arc_judge.py`)

- Jedynym źródłem oceny jest zamrożony moduł `judges/noga04_arc_judge.py`, chroniony wraz z `judges/_oracle_witnesses_04.py` i `judges/s0_calibration_04.py` w `judges/FROZEN_MANIFEST.json` (łącznie 14 plików `.py` przy 100% zachowaniu wszystkich 11 wcześniejszych sum SHA-256) oraz weryfikujący przy każdym starcie sumę `_FROZEN_BUNDLE_SHA256 = "e82301454eb408e0eb51df6b318638a69679789d54f9760509704b33ceaef2f3"` pliku `judges/_arc_agi_1_frozen_220.bin`.
- **Trzy rozłączne, warstwowe podzbiory oficjalnego `ARC-AGI-1`** (wyznaczone deterministycznie ziarnem `_JUDGE_SEED_BASE_04 = 20261227` z zachowaniem proporcji `same_shape` vs `shape_changing`):
  1. `DEV_CALIB_20` (`20` zadań z `training`, `DEV_00..DEV_19`): do świadków `OracleWitness04`, testów S0 oraz strojenia S1 na ziarnach deweloperskich `41, 43`,
  2. `PHASE1_POOL_100` (`100` zadań z `training` rozłącznych z `DEV_CALIB_20`, `P1_000..P1_099`): nieetykietowana Pula Odkrywcza Fazy I, przetasowywana w `get_phase1_handles(seed, round_name)` wyłącznie przez `(seed, round_name)`,
  3. `PHASE2_EXAM_100` (`100` zadań z `evaluation`, `E2_000..E2_099`): Zamrożony Egzamin Fazy II.
- **Zamknięty substrat 12 kombinatorów `Gen0`** (`MAX_AST_NODES = 128`, `MAX_FIXPOINT_STEPS = 32`, `MAX_FIBER_COUNT = 64`, wymiar wyniku `1..30 × 1..30`):
  `eq`, `mask_logic`, `where`, `shift1`, `coord_field`, `elem_minmax`, `axis_reorient`, `slice_axis`, `resample_axis`, `reduce_stat`, `fixpoint`, `fiber_map` (oraz niemutowalne makra `ArcMacro(name, arity, body_expr)` zbudowane wyłącznie ze złożeń tych 12 prymitywów).
- **Nieprzezroczysty uchwyt `ArcTaskHandle`**: udostępnia wyłącznie `slot_id`, `phase`, `train_pairs`, `test_inputs` oraz `max_vm_calls` (brak `task_id` pliku JSON, brak `test_outputs`, brak darmowej ewaluacji).
- **Płatna maszyna `ArcBudgetedVM`** (`BudgetExceededError` po przekroczeniu `max_vm_calls`):
  - `eval_grid(program, input_grid) -> ArcGrid` (koszt: `1` `vm_call`, kolory wyjściowe w `0..9`),
  - `probe_pair(program, pair_index) -> tuple[ArcGrid, bool, float]` (koszt: `1` `vm_call`),
  - `evaluate_train(program, pair_order=None, early_stop=True) -> tuple[bool, float, dict[str, Any]]` (koszt: `1..K` `vm_calls`, gdzie `K = len(train_pairs)`).
- **Twarde budżety `ArcBudgetedVM`**:
  - **Faza I (`PHASE1_POOL_100`)**: `1 500` `vm_calls` / zadanie w `ROUND_IA` ($\to$ `Gen1`) oraz `1 500` `vm_calls` / zadanie w `ROUND_IB` ($\to$ `Gen2`).
  - **Faza II (`PHASE2_EXAM_100`)**: `6 000` `vm_calls` / zadanie (wliczając ewaluację wybranego programu na `test_inputs`).
- **Metryka główna werdyktu**: **`exact_match@1`** (binarne `1/0` na wszystkich parach `test` zadania w `attempt_1`, wyrażone w punktach procentowych na 100 zadaniach `PHASE2_EXAM_100`; 1 zadanie = `1.00 pp`). Pomocniczo obok raportowane są: `pass@2`, `train_solved_pp` oraz `overfit_gap_pp = train_solved_pp - exact_match@1_pp`.

---

## 3. Baseline'y, ablacje i warianty metody w S1 (pełny parytet substratu `Gen0` i budżetu)

Wszystkie 7 wariantów startuje z tych samych 12 kombinatorów `Gen0`, pustej biblioteki makr i identycznego budżetu Fazy II (`6 000` `vm_calls` / zadanie na `PHASE2_EXAM_100`):

1. **`B0_ElementarySearch`**: elementarne przeszukiwanie nad 12 prymitywami `Gen0` bez fuzji koalicyjnej i bez uczenia ontologii w Fazie I.
2. **`B1_CSD_NoOntology` (`CSD@Gen0`)**: pełne archiwum koalicyjne par `train`, operator fuzji podcelów oraz zapora `CausalMDLGuard` działające bezpośrednio na surowym substracie `Gen0`, z całkowicie wyłączonym uczeniem ontologii makr w Fazie I.
3. **`Abl_NoCoalitionFusion`**: pełna dwurundowa kompilacja ontologii (`Gen2`) i zapora `CausalMDLGuard`, lecz wyłączone archiwum koalicyjne i fuzja podcelów.
4. **`Abl_NoCausalMDLGuard`**: pełny `Inventor_ARC_Gen2` z fuzją koalicyjną i kompilacją makr, lecz z wyłączoną zaporą przyczynowo-kompresyjną `CausalMDLGuard`.
5. **`Abl_NoMetaPolicy`**: pełna kompilacja ontologii (`Gen2`), fuzja koalicyjna i `CausalMDLGuard`, lecz zamrożona jednostajna/bazowa polityka doboru operatorów i kolejności par `train`.
6. **`Inventor_ARC_Gen1`**: warsztat po jednej rundzie odkrywczej Fazy I (`ROUND_IA -> Gen1`), oceniany na `PHASE2_EXAM_100`.
7. **`Inventor_ARC_Gen2`**: pełna metoda po dwóch rundach Fazy I (`ROUND_IA -> Gen1`, `ROUND_IB -> Gen2`), oceniana na `PHASE2_EXAM_100`.

---

## 4. Progi dwustronne (na 5 świeżych ziarnach konfirmacyjnych `[401, 402, 403, 404, 405]`)

Wszystkie progi odnoszą się do głównej metryki `exact_match@1` (w punktach procentowych na `PHASE2_EXAM_100`, uśrednionej po 5 ziarnach `[401, 402, 403, 404, 405]`):

- **`PASS` (wszystkie 3 warunki łącznie):**
  - **(a)** średni wynik `Inventor_ARC_Gen2` przewyższa `B0_ElementarySearch` o co najmniej:
    $$\text{mean}(\text{Gen2}) - \text{mean}(\text{B0}) \ge \max\left(5.00\text{ pp},\; 2 \cdot \text{SD}_{\text{paired\_diff}},\; 2 \cdot \text{SD}_{\text{calibration\_04}}\right)$$
    **ORAZ** przewyższa `B1_CSD_NoOntology` (`CSD@Gen0`) o co najmniej:
    $$\text{mean}(\text{Gen2}) - \text{mean}(\text{B1\_CSD\_NoOntology}) \ge \max\left(5.00\text{ pp},\; 2 \cdot \text{SD}_{\text{paired\_diff}}\right),$$
  - **(b)** ostra progresja pokoleniowa ontologii na egzaminie Fazy II:
    $$\text{mean}(\text{Inventor\_ARC\_Gen2}) > \text{mean}(\text{Inventor\_ARC\_Gen1}) > \text{mean}(\text{B1\_CSD\_NoOntology}),$$
  - **(c)** w co najmniej **`4 / 5`** ziaren konfirmacyjnych aktywne użycie skompilowanych pojęć bibliotecznych (w tym co najmniej **`1`** pojęcia drugiego rzędu `Gen2`) w rozwiązanych zadaniach egzaminu Fazy II, mniejsza luka przeuczenia niż bez zapory MDL:
    $$\text{overfit\_gap\_pp}(\text{Inventor\_ARC\_Gen2}) < \text{overfit\_gap\_pp}(\text{Abl\_NoCausalMDLGuard}),$$
    oraz **`0`** naruszeń strażnika AST (`scan_arc_source_for_violations`) i 4 testów uczciwości substratu `Gen0`.
- **`ŚMIERĆ`:** po spełnieniu warunku uczciwej próby:
  $$\text{mean}(\text{Inventor\_ARC\_Gen2}) - \text{mean}(\text{B1\_CSD\_NoOntology}) < 2.00\text{ pp} \quad \text{lub} \quad \text{mean}(\text{Inventor\_ARC\_Gen2}) \le \text{mean}(\text{B1\_CSD\_NoOntology}).$$
- **Strefa szara (`NIEROZSTRZYGNIĘTE`):** wynik spełniający warunek uczciwej próby, leżący pomiędzy progiem `ŚMIERĆ` a pełnym warunkiem `PASS`.

---

## 5. Warunek uczciwej próby

1. **Etap S0 (przyrząd pomiarowy)**:
   - kontrola pozytywna `OracleWitness04` uzyskuje `100%` (`>= 8/8`, wdrożone `10/10`) `exact_match@1` na `DEV_CALIB_20`, pokrywając konstruktywnie wszystkie 12 kombinatorów `Gen0` oraz 4 klasy kompozycji: (a) 2-osiowe `slice_axis`/`resample_axis`, (b) obrót $90^\circ$ / symetrię $D_4$ z dwóch `axis_reorient`, (c) propagację `fixpoint` + `shift1`, (d) spójne składowe `coord_field` + `fixpoint` + `shift1` + `elem_minmax` z `fiber_map` i `reduce_stat`;
   - kontrole negatywne: `IdentityAndConstBgControl` uzyskuje `0 / 100` na `PHASE2_EXAM_100` (`identity = 0/100`, `const_bg = 0/100`, `pass@2 = 0/100`), a `OverfitMemorizerControl` zalicza `100%` par `train`, uzyskuje `0` na `test` i ma koszt `MDL` wyższy niż suma rozmiarów wyjść;
   - pełna weryfikacja 14 plików w `judges/FROZEN_MANIFEST.json` (`verify_frozen_judges() == (True, [])`) przy 100% nienaruszonych sumach SHA-256 wszystkich 11 wcześniejszych plików oraz weryfikacji `_FROZEN_BUNDLE_SHA256`;
   - 4 konstruktywne testy zakazu `arc-dsl` w `Gen0` oraz strażnik AST `scan_arc_source_for_violations` blokujący dostęp do I/O, `raw_archives`, prywatnego `_eval_expr_raw` i gotowych nazw `arc-dsl`.
2. **Etap S1 (dyscyplina przed konfirmacją)**:
   - wszelkie strojenie i diagnostyka kodu `inventor/arc/` odbywają się wyłącznie na `DEV_CALIB_20` oraz ziarnach deweloperskich **`41, 43`** przed jednorazowym uruchomieniem biegu konfirmacyjnego na `[401, 402, 403, 404, 405]`.

---

## 6. Kontrole i ablacje

- **Zamrożone kontrole S0 (`judges/s0_calibration_04.py`)**:
  - `OracleWitness04` (`judges/_oracle_witnesses_04.py`, zablokowane dla `inventor/`),
  - `IdentityAndConstBgControl` (`PHASE2_EXAM_100`),
  - `OverfitMemorizerControl`,
  - 5-ziarnowa kalibracja szumu `S0_RandomAstMutator` na `[401..405]` (`artifacts/s0_noga04_calibration.json`).
- **Obowiązkowe ablacje S1 (na tych samych 5 ziarnach `[401..405]`)**:
  - `Abl_NoCoalitionFusion`,
  - `Abl_NoCausalMDLGuard`,
  - `Abl_NoMetaPolicy`.

---

## 7. Zamrożone stopnie swobody

- Ziarna konfirmacyjne: `[401, 402, 403, 404, 405]` (świeże, rozłączne z `[101..105]`, `[201..205]`, `[301..305]`).
- Ziarna deweloperskie S1: wyłącznie `41, 43`.
- Ziarno losowania podzbiorów przyrządu: `_JUDGE_SEED_BASE_04 = 20261227`.
- Substrat `Gen0`: dokładnie 12 kombinatorów, `MAX_AST_NODES = 128`, `MAX_FIXPOINT_STEPS = 32`, `MAX_FIBER_COUNT = 64`, wymiar siatki `1..30 × 1..30`, kolory `0..9`.
- Budżety `ArcBudgetedVM`: `1 500` `vm_calls`/zadanie w `ROUND_IA`, `1 500` `vm_calls`/zadanie w `ROUND_IB`, `6 000` `vm_calls`/zadanie w `PHASE2_EXAM_100`.
- Główna metryka werdyktu: `exact_match@1` (`0/1` na wszystkich parach `test`).

---

## 8. Budżet i punkty STOP

- **Obowiązkowy `STOP` po S0**: natychmiast po zamrożeniu `judges/FROZEN_MANIFEST.json` (14 plików), przejściu pełnej regresji testów, zapisaniu raportu `docs/legs/RAPORT_S0_NOGA04.md`, wypchnięciu commita na `origin/main` i wygenerowaniu `audit_out/AUDIT_SNAPSHOT.txt` — bez tworzenia `inventor/arc/` i bez wpisywania predykcji S1 do `KSIEGA_PREDYKCJI.md`.
- **Obowiązkowy `STOP` awaryjny**: przy jakimkolwiek naruszeniu sum SHA-256 w `judges/FROZEN_MANIFEST.json` lub `_FROZEN_BUNDLE_SHA256`, złamaniu strażnika AST albo potrzebie aneksu.
- **Obowiązkowy `STOP` po S1**: po jednorazowym biegu konfirmacyjnym na `[401..405]` i zapisaniu pełnego raportu oraz artefaktów.

---

## 9. Predykcje

Predykcje `P(PASS)` oraz przedziały oczekiwanych wyników `exact_match@1` dla wszystkich 7 metod i ablacji (`B0_ElementarySearch`, `B1_CSD_NoOntology`, `Abl_NoCoalitionFusion`, `Abl_NoCausalMDLGuard`, `Abl_NoMetaPolicy`, `Inventor_ARC_Gen1`, `Inventor_ARC_Gen2`) zostaną wpisane do `KSIEGA_PREDYKCJI.md` **dopiero po** odbiorze raportu `docs/legs/RAPORT_S0_NOGA04.md` i **przed** uruchomieniem jakichkolwiek przebiegów konfirmacyjnych S1.

---

## 10. Zasada zmian (aneksy)

Wszelkie modyfikacje niniejszego kontraktu po ratyfikacji są dopuszczalne wyłącznie poprzez jawny, datowany dokument aneksu `docs/legs/ANEKS_04_ARC-n.md`, ratyfikowany przed zapoznaniem się z wynikami konfirmacyjnymi, których dotyczy. Pliki ujęte w `judges/FROZEN_MANIFEST.json` oraz pakiet `judges/_arc_agi_1_frozen_220.bin` pozostają nietykalne w trakcie całego etapu S1.
