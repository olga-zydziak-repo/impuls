# RECON_04_ARC — Rozpoznanie techniczne: korpus `ARC-AGI-1`, dowód kompozycyjności substratu `Gen0` i rachunek budżetu CPU z `ProcessPoolExecutor`

- **Data UTC**: `2026-12-27`
- **Noga / Etap**: `NOGA_04_ARC_CSD` — rozpoznanie techniczne przed zamrożeniem Sędziego `S0` pod kontraktem `docs/legs/PRE_04_ARC.md` (`v1.0`)
- **Baza odniesienia**: zamknięta noga `NOGA_03_CSD` (`TW-15: PASS`, commit `e5a3001`), zwiad `docs/legs/ZWIAD_04_ARC.md`, skrypt `scripts/fetch_arc_agi_1.py`

---

## 1. Pobranie, walidacja i statystyki korpusu `ARC-AGI-1`

Skrypt `scripts/fetch_arc_agi_1.py` (czysta biblioteka standardowa Pythona `3.12`) pobrał oficjalne archiwum `fchollet/ARC-AGI` do ignorowanego przez Git katalogu `raw_archives/arc_agi_1/` i zwalidował wszystkie `800` plików JSON (`400` `data/training/*.json` + `400` `data/evaluation/*.json`):

- **Zbiorcza suma kanoniczna LF SHA-256 wszystkich 800 plików**: `efa1a648518fe0f23d13509bdc0d7c2b39a57bb9ffa409968d4512b17e0bf520`
- **Zakres wymiarów siatek**: `1×1` do `30×30` (średnia wysokość `11,08`, średnia szerokość `11,51`), paleta wartości wyłącznie całkowita `0..9`.
- **Pary demonstracyjne `train`**: od `2` do `10` par na zadanie (średnio `3,33` pary); zadania z więcej niż `1` parą `test`: `33 / 800`.

### 1.1. Warstwowy podział na 3 rozłączne podzbiory (`_JUDGE_SEED_BASE_04 = 20261227`)

Aby wyeliminować dryf proporcji między zadaniami zachowującymi kształt (`same_shape`) a zmieniającymi wymiar (`shape_changing`), losowanie ziarnem przyrządu `20261227` przeprowadzono warstwowo:

| Zbiór / Podzbiór | Liczba zadań | `same_shape` | `shape_changing` | Śr. liczba par `train` | Rozkład maks. wymiaru siatek `train` (`1..5` / `6..10` / `11..20` / `21..30`) |
|---|---:|---:|---:|---:|---|
| Pełny `training` (`ARC-AGI-1`) | `400` | `262` (`65.50%`) | `138` (`34.50%`) | `~3.3` | pełne pokrycie `1..30` |
| Pełny `evaluation` (`ARC-AGI-1`) | `400` | `270` (`67.50%`) | `130` (`32.50%`) | `~3.4` | pełne pokrycie `1..30` |
| **`DEV_CALIB_20`** (`DEV_00..DEV_19`, z `training`) | **`20`** | **`13` (`65.00%`)** | **`7` (`35.00%`)** | `3.30` | `49` / `44` / `21` / `18` (łącznie `132` siatki `train`) |
| **`PHASE1_POOL_100`** (`P1_000..P1_099`, z `training`, rozłączny z `DEV_CALIB_20`) | **`100`** | **`66` (`66.00%`)** | **`34` (`34.00%`)** | `3.24` | `152` / `261` / `208` / `27` (łącznie `648` siatek `train`) |
| **`PHASE2_EXAM_100`** (`E2_000..E2_099`, z `evaluation`) | **`100`** | **`68` (`68.00%`)** | **`32` (`32.00%`)** | `3.42` | `92` / `194` / `304` / `94` (łącznie `684` siatki `train`) |

### 1.2. Pakiet offline `judges/_arc_agi_1_frozen_220.bin`

Wszystkie `220` zadań (`721 593` B nieskompresowanego JSON-a, bez nazw źródłowych plików `.json` — z zahaszowanym `source_id_sha256` dla audytu pochodzenia) zapisano w `judges/_arc_agi_1_frozen_220.bin` w formacie `b"ARC1\x00" + zlib.compress(json_bytes, level=9)`:
- **Rozmiar pliku binarnego**: `73 077` B (`~71,4 KB`, kompresja `9,87×`).
- **Zaszyta suma `_FROZEN_BUNDLE_SHA256`**: `e82301454eb408e0eb51df6b318638a69679789d54f9760509704b33ceaef2f3` (weryfikowana przy każdym starcie `Noga04ArcJudge`).
- **Kompatybilność z `scripts/export_audit.py`**: bajt NUL (`\x00`) w 5-bajtowym nagłówku powoduje, że eksporter audytu rejestruje dokładną sumę SHA-256 i rozmiar pliku w `TRACKED FILES` oraz pakuje go do `audit_out/impuls_repo.zip` (gwarantując 100% działanie offline bez `raw_archives/`), nie zalewając tekstowego `AUDIT_SNAPSHOT.txt` surowymi tablicami JSON.

---

## 2. Konstruktywny dowód wyrażeń złożonych nad 12 prymitywami `Gen0` (bez `arc-dsl`)

Substrat `Gen0` w `judges/noga04_arc_judge.py` liczy **dokładnie 12 kombinatorów** (`eq`, `mask_logic`, `where`, `shift1`, `coord_field`, `elem_minmax`, `axis_reorient`, `slice_axis`, `resample_axis`, `reduce_stat`, `fixpoint`, `fiber_map`). Poniższe zestawienie dowodzi, że pojęcia wyższego rzędu nie istnieją jako jednokrokowe skróty, lecz wyłaniają się czysto ze złożeń tych 12 prymitywów:

1. **Grupa symetrii $D_4$ i obroty o $90^\circ$**:
   - Pojedyncze `axis_reorient` udostępnia wyłącznie generatory odbić osiowych (`FLIP_ROW`, `FLIP_COL`, `TRANSPOSE`).
   - Złożenie dwóch generatorów daje pełne obroty: $\text{rot90\_cw}(G) = \text{FLIP\_COL}(\text{TRANSPOSE}(G))$, $\text{rot90\_ccw}(G) = \text{FLIP\_ROW}(\text{TRANSPOSE}(G))$, $\text{rot180}(G) = \text{FLIP\_COL}(\text{FLIP\_ROW}(G))$ (zweryfikowane na `DEV_04` i `DEV_09`).
2. **Porównania porządkowe na polach współrzędnych ($A \le B$, $A < B$)**:
   - Brak dedykowanego komparatora nierównościowego nie ogranicza ekspresywności: $A \le B \iff \text{eq}(\text{elem\_minmax}(\text{"MIN"}, A, B), A)$, co umożliwia podziały półpłaszczyznowe niezależne od rozmiaru siatki (zweryfikowane na `DEV_03` dla dowolnego $H \to 2H$).
3. **2-osiowe kadrowanie i redukcja wymiaru (`crop_2d` / `slice_2d`)**:
   - Pojedyncze `slice_axis` tnie wyłącznie wiersze (`axis=0`) albo wyłącznie kolumny (`axis=1`).
   - Złożenie `slice_axis(slice_axis(G, M_row, 0), M_col, 1)` realizuje pełne 2-osiowe kadrowanie i kompresję siatki bloków (zweryfikowane na `DEV_06`: `23×28 -> 3×3`).
4. **Propagacja promieni i wypełnianie obszarów (`flood_fill` z brzegu)**:
   - Złożenie `fixpoint` (`MAX_FIXPOINT_STEPS = 32`) z 4-kierunkowym `shift1(..., pad_val=1)` oddziela zewnętrze połączone z brzegiem planszy od zamkniętych wnętrz pętli dowolnego kształtu i koloru (zweryfikowane na `DEV_08`: siatki `22×25` i `24×21`).
5. **Etykietowanie 4-spójnych obiektów (`cc_labels_4conn`) i transformacje obiektowe**:
   - Surowy `fiber_map` na wejściu grupuje wyłącznie warstwy tego samego koloru (nie zna pojęcia obiektu spójnego).
   - Złożenie `init = where(fg, coord_field(G, "LINEAR_ID_PLUS_1"), 0)` z iteracyjną propagacją maksimum sąsiedzkiego w `fixpoint` przypisuje każdej 4-spójnej składowej unikalny identyfikator $k \in \{1 \dots H \cdot W\}$, po czym `fiber_map(cc, ...)` z `reduce_stat` przetwarza każdy obiekt niezależnie (zweryfikowane na `DEV_06` przez `MOST_FREQ` oraz na `DEV_13` przez `COUNT_NONZERO_MOD10`).

Łącznie 10 programów-świadków `OracleWitness04` na `DEV_CALIB_20` uzyskuje **`10 / 10` (`100,00%`)** na parach `train` i `test`, wykonując wszystkie 12 kombinatorów `Gen0`.

---

## 3. Przepustowość `ArcBudgetedVM` na CPU i rachunek czasu biegu S1 z `ProcessPoolExecutor`

Pomiary wykonano na maszynie docelowej (`Intel(R) Core(TM) Ultra 9 275HX`, `24` rdzenie logiczne, `CPython 3.12.10`, czysty stdlib, bitboardowa reprezentacja `ArcGrid`):

1. **Zmierzona przepustowość jednowątkowa (`1` proces Pythona)**:
   - **Typowa mieszanka drzew poszukiwania `Gen0` (`S0_RandomAstMutator`, 5 ziaren `401..405` na `PHASE2_EXAM_100`)**: `123 792` wywołań `vm_calls` w `20,933 s` $\implies$ średnio **`5 913,8 evals/s`** (od `3 542,6` do `8 909,1 evals/s` zależnie od udziału głębokich `fixpoint` w danym ziarnie).
   - **Ciężkie programy wielokrotnego `fixpoint` + etykietowania spójnych składowych + `fiber_map` na dużych siatkach `20×20..24×25` (benchmark 10 świadków `OracleWitness04`)**: `5 000` pełnych wykonań w `8,827 s` $\implies$ **`566,5 evals/s`** na pojedynczym rdzeniu.
2. **Górny rachunek wywołań `ArcBudgetedVM` w etapie S1 (`1` ziarno, `7` wariantów metod)**:
   - `B0_ElementarySearch` (tylko Faza II: `100 × 6 000`): $\le 600\,000$ `vm_calls`,
   - `B1_CSD_NoOntology` (tylko Faza II: `100 × 6 000`): $\le 600\,000$ `vm_calls`,
   - `Inventor_ARC_Gen1` (`ROUND_IA`: `100 × 1 500` + Faza II: `100 × 6 000`): $\le 750\,000$ `vm_calls`,
   - `Inventor_ARC_Gen2` + 3 ablacje (`Abl_NoCoalitionFusion`, `Abl_NoCausalMDLGuard`, `Abl_NoMetaPolicy`): $4 \times (150\,000 + 150\,000 + 600\,000) \le 3\,600\,000$ `vm_calls`,
   - **Pesymistyczny górny limit na 1 ziarno**: $\le 5\,550\,000$ `vm_calls` ($\le 27\,750\,000$ `vm_calls` dla wszystkich 5 ziaren `[401..405]` bez uwzględnienia wczesnego kończenia rozwiązanych zadań).
3. **Czas ścienny S1 z `concurrent.futures.ProcessPoolExecutor`**:
   - Ponieważ `Noga04ArcJudge` jest w 100% bezstanowy (każde z `100` zadań w danej rundzie Fazy I oraz każde z `100` zadań egzaminu Fazy II jest oceniane niezależnie z deterministycznym generatorem losowym zależnym wyłącznie od `(seed, round, slot_id)`), ewaluacja `100` zadań wewnątrz rundy zrównolegla się bez blokad przez `ProcessPoolExecutor(max_workers=16)` na 24-wątkowym CPU.
   - Przy efektywnym przyspieszeniu wieloprocesowym `~10–13×` (`~30 000 – 65 000 evals/s` łącznie w zależności od udziału operatorów `fixpoint`/`fiber_map`), pełny 5-ziarnowy bieg konfirmacyjny S1 (`7` metod × `5` ziaren) mieści się w oknie **`~8–16 minut`** czasu ściennego w czystej bibliotece standardowej Pythona.
