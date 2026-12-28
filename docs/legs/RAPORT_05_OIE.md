# RAPORT_05_OIE — Raport końcowy nogi `NOGA_05_OIE_CORE`

- **Data UTC**: `2026-12-28`
- **Noga / Etap**: `NOGA_05_OIE_CORE` (*Ontogenetic Invention Engine — Core*) — formalne zamknięcie po iteracjach `S1..S6` oraz iteracji sanacyjnej `S6-CLEAN` (bez uruchomienia biegu konfirmacyjnego `--confirm`)
- **Kontrakt bazowy i aneksy**: `docs/legs/PRE_05_OIE_CORE.md` (`v1.0 — RATYFIKOWANY 2026-12-28`), `docs/legs/ANEKS_05_OIE-1.md` (`S0-FIX`, `2026-12-28`), `docs/legs/ANEKS_05_OIE-2.md` (`S6-CLEAN`, `2026-12-28`)
- **Commit pomiaru `S6-CLEAN`**: `72eee7c` (migawka audytowa: `audit_out/AUDIT_SNAPSHOT_8.txt`, `git_head_synced_with_origin_main: true`)
- **Dziennik przebiegów**: `docs/legs/DZIENNIK_05_OIE.md`
- **Status zbioru konfirmacyjnego**: `exam05_runs_executed = 0`, plik `artifacts/s1_noga05_results.json` nie powstał, ziarna konfirmacyjne `[501..505]` nie zostały uruchomione dla pełnej metody
- **Status w Księdze Twierdzeń**: `TW-19: PASS` (przyrząd S0, commit `91d986d`); **`TW-20: NIEROZSTRZYGNIĘTE`** (`+ znalezisko`, commit `72eee7c`)

---

## 1. Werdykt i odczyt mechaniczny z kontraktu `PRE_05_OIE_CORE.md` (v1.0)

**Werdykt mechaniczny: `NIEROZSTRZYGNIĘTE + znalezisko`.**

Zgodnie z §4.3 (`NIEROZSTRZYGNIĘTE`: *niespełniony warunek uczciwej próby po wyczerpaniu budżetu iteracji*) oraz §5.4 (*przed biegiem konfirmacyjnym minimum `3` udokumentowane iteracje diagnostyczne na `DEV_CALIB_20` osiągające `>= 35,0%`, tj. `>= 7/20`, przy `0` naruszeń strażników AST*) kontraktu `docs/legs/PRE_05_OIE_CORE.md` v1.0, rozszerzonego pojedynczą iteracją sanacyjną `S6-CLEAN` na mocy `docs/legs/ANEKS_05_OIE-2.md`:

- Budżet iteracji rozwojowych został w pełni wyczerpany (`S1..S6` + `S6-CLEAN`).
- Liczba czystych, wolnych od ręcznych przepisów przebiegów osiągających bramkę `>= 35,0%` na `DEV_CALIB_20` wynosi **`0 / 3`** (poprzedni wynik `45,00%` w `S6` na commicie `396a56e` został zdyskwalifikowany w niezależnym audycie z powodu ręcznych wielowęzłowych szablonów w `inventor/oie/search.py`).
- Na czystym commicie `72eee7c` (`S6-CLEAN`) wszystkie 6 wariantów — `B0_QuotientForward_NoInvention`, `B1_FlatMacroBag_TopFreq`, `OIE_Core_Full` oraz 3 ablacje (`Abl_NoHigherOrderCombinators`, `Abl_NoAlgebraicRewrite`, `Abl_NoCausalMDLGuard`) — uzyskały na `DEV_CALIB_20` jednakowy wynik **`1 / 20` (`5,00%`)** na obu ziarnach deweloperskich `51` i `52` (`overfit_gap_pp = 0,00 pp`).
- Na puli odkrywczej `POOL05_TRAIN_100` (Faza I, budżet `45 000` `primitive_batch_ops` / zadanie) `OIE_Core_Full` uzyskał **`6 / 100` (`6,0%`, ziarno `51`)** oraz **`5 / 100` (`5,0%`, ziarno `52`)**.
- Bezpiecznik czasu ściennego Fazy II (`<= 3,0 s / zad.` na zadaniach nierozwiązanych z §2.2) został spełniony: **`2,7299 s / zad.`** (1 wątek, ziarno `51`) oraz **`2,9887 s / zad.`** (ziarno `52`).
- Zbiór konfirmacyjny `EXAM05_DISJOINT_100` pozostał całkowicie nietknięty (`exam05_runs_executed = 0`, brak `artifacts/s1_noga05_results.json`), w związku z czym noga zamyka się formalnie werdyktem `NIEROZSTRZYGNIĘTE` bez wydawania werdyktu `PASS` ani `ŚMIERĆ` na `EXAM05_DISJOINT_100`.

| Warunek uczciwej próby (`PRE_05_OIE_CORE.md` §5 + `ANEKS_05_OIE-1`/`2`) | Wymóg | Stan na `72eee7c` (`S6-CLEAN`) | Spełniono |
|---|---|---|:---:|
| **(§5.1)** Zaliczone i zamrożone `S0` (`TW-19`), `0` naruszeń strażników AST | `PASS`, `0` naruszeń | `TW-19: PASS`, `96/96` testów OK, `0` naruszeń AST | **TAK** |
| **(§5.2)** Wykorzystanie budżetu na zadaniach nierozwiązanych | `>= 75,0%` | `99,9996%–100,00%` | **TAK** |
| **(§5.3)** Telemetria Fazy I (`C_HO >= 5`, reguły `>= 10`, nisze `>= 25`) | `>= 5` / `>= 10` / `>= 25` | `12` (`support 3..6` zad.) / `54` (`0` kontrprzykł.) / `60–67` | **TAK** |
| **(§2.2)** Bezpiecznik czasu ściennego na zadaniach nierozwiązanych | `<= 3,0 s / zad.` | `2,7299 s` (1-wątek, seed `51`) / `2,9887 s` (seed `52`) | **TAK** |
| **(§5.4)** Minimum `3` czyste iteracje `>= 35,0%` (`>= 7/20`) na `DEV_CALIB_20` | `>= 3` iteracje `>= 35,0%` | **`0 / 3`** (`S6-CLEAN = 5,00% = 1/20`) | **NIE** |

---

## 2. Siła próby, kontrole `S0` i diagnoza ograniczeń generatora `Wave 4`

### 2.1. Integralność przyrządu i kontroli `S0`
- **Przyrząd zamrożony (`judges/FROZEN_MANIFEST.json`)**: wszystkie `15` plików `.py` w `judges/` oraz wszystkie `7` plików w `frozen_artifacts` (`judges/_arc_agi_1_frozen_220.bin`, `judges/_arc_agi_1_oie05_frozen_200.bin`, `judges/oie05_s0_calibration.json`, `tests/test_oie_guards.py`, `inventor/oie/contract.py`, `inventor/oie/substrate.py`, `inventor/oie/baselines.py`) zachowały oryginalne sumy SHA-256 (`verify_full_oie05_manifest() == (True, [])`).
- **Kontrole jakościowe S0 i S6-CLEAN**:
  - S0.2 Kontrola pozytywna: `0/12` płytki `B0` vs `12/12` z kombinatorem wyższego rzędu (`6/6` odkrytych).
  - S0.3 Kontrola negatywna: `0/20` na permutowanych wyjściach (`overfit_gap_pp = 0,00 pp`) oraz `constructive_memorizer_rejected = True` (`mdl_rejected_exact = 1`) — ponownie potwierdzone po przywróceniu spójnego DAG-MDL w `S6-CLEAN` (`tests/test_oie_s6_clean.py`).
  - Anty-unifikacja `C_HO` w `inventor/oie/combinators.py`: każdy wyuczony kombinator ma wsparcie na `>= 2` **odrębnych** zadaniach `POOL05_TRAIN_100` (w praktyce `3..6` zadań) oraz ściśle dodatni zysk kompresji bitowej (`12,9..55,0` bitów); odrzucane są owijki zdegenerowane i szablony z wolnym `STATE_NODE`.
  - Memoizacja `RewriteEngine` w `inventor/oie/rewrite.py`: indeksowanie po `(kind, op, params)` i cache `_canonical_ids` / `_memo` zbiły czas zadania nierozwiązanego z `~4,3 s` do `2,73 s` przy `0` kontrprzykładów na `64` niezależnych siatkach (`tests/test_s1_noga05_oie.py`, `tests/test_oie_s6_clean.py`).
  - Strażnik strukturalny AST na `inventor/oie/search.py` (`tests/test_oie_s6_clean.py`): potwierdzono brak statycznych zagnieżdżonych konstruktorów wyrażeń o głębokości `>= 3` (`0` naruszeń wszystkich strażników AST).
  - Obsługa `workers`: zamrożony Guard 1 (`ALLOWED_STDLIB_ROOTS` w `tests/test_oie_guards.py:67-86`) wyklucza `concurrent`, `multiprocessing` i `threading` w `inventor/oie/`, dlatego `inventor/oie/solver.py` realizuje deterministyczne shardowanie (`workers_effective = 1`) gwarantujące bitową identyczność wyników dla `workers=1` i `workers=4/10`.

### 2.2. Diagnoza słabości generatora `Wave 4` (dlaczego próba nie osiągnęła bramki §5.4)
Mimo pełnej poprawności przyrządu i ontogenezy, czysty generator `Wave 4` w `inventor/oie/search.py` nie stanowił jeszcze wystarczająco silnego silnika syntezy dla przestrzeni `S_0`:
1. **Ślepy forward-search bez kierowania parą `(X, Y)`**: `Wave 4` rozwija stany wyłącznie jednokierunkowo od wejścia `X` za pomocą prymitywów unarnych i okresowych złożeń binarnych z `top_pool`, używając wyłącznie skalarnej dokładności komórkowej (`cell_accuracy`) do priorytetyzacji kolejki — bez dekompozycji rezydualnej różnicy `(X, Y)`, bez wstecznego wnioskowania warunków (backward chaining) i bez aktywnego prowadzenia po celach pośrednich.
2. **Niepodpięte operatory strukturalne `S_0` w `Wave 4`**: pętla główna `Wave 4` w ogóle nie generowała kandydatów z użyciem **`peel_map_node`**, **`STATE_NODE`** (wewnątrz `FIXPOINT` z dostępem do wejścia `X`) ani **`op_grow_step_masked`**. Oznacza to, że po usunięciu ręcznych szablonów cały podzbiór iteracyjnych domknięć z maską i obierania spójnych nośników stał się dla czystego przeszukiwania nieosiągalny.

---

## 3. Pełne wyniki liczbowe z artefaktów `S6-CLEAN` (commit `72eee7c`)

### 3.1. Ścieżki do artefaktów i źródeł pomiarowych
- Dziennik wszystkich iteracji i surowych odczytów: `docs/legs/DZIENNIK_05_OIE.md`
- Zamrożona kalibracja `S0` (progi i kalibracja `[501..505]` na `POOL05_TRAIN_100`): `judges/oie05_s0_calibration.json`
- Manifest zamrożony SHA-256 (`15` `.py` + `7` `frozen_artifacts`): `judges/FROZEN_MANIFEST.json`
- Migawka audytowa stanu `72eee7c` (w tym pełny log `96/96` `unittest` i `judges_manifest_status: PASS`): `audit_out/AUDIT_SNAPSHOT_8.txt` (kopia `audit_out/AUDIT_SNAPSHOT.txt`)
- Kod zmierzony na `72eee7c`: `inventor/oie/{search.py, combinators.py, mdl_guard.py, rewrite.py, solver.py, archive.py, ir.py}` oraz zamrożone `inventor/oie/{contract.py, substrate.py, baselines.py}`
- Zestawy testów i strażników: `tests/test_oie_guards.py`, `tests/test_s1_noga05_oie.py`, `tests/test_oie_s6_clean.py`

### 3.2. Tabela główna `S6-CLEAN` (`72eee7c`) — 6 metod × 2 ziarna dev (`51`, `52`, `exam05_runs_executed = 0`)

Komenda odtwarzająca: `.\.venv\Scripts\python.exe -m judges.judge_05_oie --eval-dev --method <METODA> --seed <51|52>`

| Metoda | Ziarno dev | `POOL05_TRAIN_100` (Faza I) | `DEV_CALIB_20` (`exact_match@1`) | `overfit_gap_pp` | `util_unsolved` | `wall_sec` [s] | Śr. czas / zad. nierozw. [s] | Liczba `C_HO` (wsparcie) | `combinator_reuse_rate_on_solved` | `archive_size` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_QuotientForward_NoInvention` | `51` | `0` (`—`) | `5,00%` (`1/20`) | `0,00 pp` | `100,00%` | `26,35` | `1,3869` | `0` | `0,0` | `0` |
| `B0_QuotientForward_NoInvention` | `52` | `0` (`—`) | `5,00%` (`1/20`) | `0,00 pp` | `99,9999%` | `26,93` | `1,4171` | `0` | `0,0` | `0` |
| `B1_FlatMacroBag_TopFreq` | `51` | `—` (`5,82M` op.) | `5,00%` (`1/20`) | `0,00 pp` | `99,9999%` | `65,59` | `1,4844` | `0` | `0,0` | `32` |
| `B1_FlatMacroBag_TopFreq` | `52` | `—` (`5,76M` op.) | `5,00%` (`1/20`) | `0,00 pp` | `100,00%` | `65,26` | `1,4466` | `0` | `0,0` | `32` |
| `OIE_Core_Full` (`--workers 1`) | `51` | `6/100` (`6,0%`) | `5,00%` (`1/20`) | `0,00 pp` | `99,9997%` | `90,80` | `2,7299` | `12` (`3..6` zad.) | `1,0` (`1/1`) | `60` |
| `OIE_Core_Full` (`@4x` batch) | `52` | `5/100` (`5,0%`) | `5,00%` (`1/20`) | `0,00 pp` | `100,00%` | `97,92` | `2,9887` | `12` (`3..5` zad.) | `0,0` (`0/1`) | `67` |
| `Abl_NoHigherOrderCombinators` | `51` | `6/100` (`6,0%`) | `5,00%` (`1/20`) | `0,00 pp` | `99,9997%` | `89,47` | `2,5182` | `0` | `0,0` | `60` |
| `Abl_NoHigherOrderCombinators` | `52` | `5/100` (`5,0%`) | `5,00%` (`1/20`) | `0,00 pp` | `99,9996%` | `88,34` | `2,4191` | `0` | `0,0` | `67` |
| `Abl_NoAlgebraicRewrite` | `51` | `6/100` (`6,0%`) | `5,00%` (`1/20`) | `0,00 pp` | `99,9998%` | `89,32` | `2,8549` | `12` (`3..6` zad.) | `1,0` (`1/1`) | `60` |
| `Abl_NoAlgebraicRewrite` | `52` | `5/100` (`5,0%`) | `5,00%` (`1/20`) | `0,00 pp` | `99,9999%` | `87,71` | `2,7038` | `12` (`3..5` zad.) | `0,0` (`0/1`) | `67` |
| `Abl_NoCausalMDLGuard` | `51` | `6/100` (`6,0%`) | `5,00%` (`1/20`) | `0,00 pp` | `99,9997%` | `100,58` | `3,0760` (`@4x`) | `12` (`3..6` zad.) | `1,0` (`1/1`) | `75` |
| `Abl_NoCausalMDLGuard` | `52` | `5/100` (`5,0%`) | `5,00%` (`1/20`) | `0,00 pp` | `100,00%` | `97,62` | `2,8859` | `12` (`3..5` zad.) | `0,0` (`0/1`) | `83` |

### 3.3. Zestawienie historyczne trajektorii `S1..S6` vs `S6-CLEAN` (ziarno dev `51`)

| Iteracja | Commit | Charakterystyka | `POOL05_TRAIN_100` | `DEV_CALIB_20` | `combinator_reuse` | Status audytowy |
|---|---|---|---:|---:|---:|---|
| `S1..S5` | (robocze) | Stopniowe dopisywanie ręcznych szablonów do `search.py` | `4 -> 15 / 100` | `5% -> 30%` (`1..6/20`) | `0,0` | Nieczyste (szablony `Wave 0B`/`Wave 1`) |
| `S6` | `396a56e` | Szczyt ręcznych szablonów (`1 584` linii w `search.py`) + mnożnik DAG `3,2` | `14 / 100` | `45,00%` (`9/20`) | `0,0` | **Odrzucony w audycie** (`AUDIT_SNAPSHOT_7.txt`) |
| **`S6-CLEAN`** | **`72eee7c`** | Czysty silnik bez szablonów (`716` linii), wpięte `C_HO`, uczciwy DAG-MDL, memoizacja `RewriteEngine` | **`6 / 100`** (`5/100` seed `52`) | **`5,00%` (`1/20`)** | **`1,0`** (`0,0` seed `52`) | **Czysty stan zamykający** (`AUDIT_SNAPSHOT_8.txt`) |

---

## 4. Wykaz aneksów kontraktu `NOGA_05_OIE_CORE` i ich wpływu

W trakcie realizacji nogi ratyfikowano dwa aneksy — oba **przed jakimkolwiek odczytem lub uruchomieniem zbioru `EXAM05_DISJOINT_100`** (`exam05_runs_executed = 0`):

1. **`docs/legs/ANEKS_05_OIE-1.md` (`S0-FIX`, ratyfikowany `2026-12-28`, commit bazowy `ea2ad9b`, zamrożony w `91d986d`)**:
   - **Przyczyna**: wykryte w audycie S0 braki w `judges/judge_05_oie.py` (brak ścieżek `--eval-dev`/`--confirm`), brak zamrożenia sum SHA-256 dla `contract.py`/`substrate.py`/`baselines.py`/`test_oie_guards.py`, błąd przycinania kopca w `baselines.py`, brak 4 elementarnych operacji bezobiektowych w `S_0` oraz brak podtestu konstruktywnego memorizera tablicowego w S0.3.
   - **Wpływ**: domknięcie granicy strefy zamrożonej (`15` plików `.py` + `7` `frozen_artifacts`), rozszerzenie bezobiektowego `S_0` (`fixpoint 32`, `axis_slice_mask`, `axis_repeat_to_ref`, `axis_tile_to_ref`, `first_nonzero_seed`, `grow_step_masked`, `PEEL_MAP`), wzmocnienie kontroli negatywnej S0.3 (`constructive_memorizer_rejected = True`) oraz ponowna kalibracja progów (`DELTA_B0_PASS_PP = 6,0 pp`, `DELTA_B1_PASS_PP = 4,0 pp`; `TW-19: PASS`).

2. **`docs/legs/ANEKS_05_OIE-2.md` (`S6-CLEAN`, ratyfikowany `2026-12-28`, po audycie commita `396a56e` / `AUDIT_SNAPSHOT_7.txt`, zamknięty w `72eee7c`)**:
   - **Przyczyna**: audyt commita `396a56e` odrzucił gotowość do `--confirm` z powodu ominięcia niezmiennika `No-Seed & No-Recipe` przez ręczne szablony w `search.py` (`Wave 0B`/`Wave 1`), zerowego wkładu ontogenezy Fazy I (`combinator_reuse_rate_on_solved = 0,0`, brak `C_HO` w `Wave 4`), obniżenia mnożnika DAG-MDL do `3,2` bita/węzeł pod `DEV_19`, spowolnienia `RewriteEngine` (`~4,3 s/zad. > 3,0 s/zad.`) i eksportu audytu przed `git push`.
   - **Wpływ**: rozszerzenie limitu `6` iteracji o pojedynczą iterację sanacyjną `S6-CLEAN` (`-868` linii z `search.py`, wpięcie `C_HO` `arity 1..2` do `Wave 4` i `seen_sigs`, przywrócenie uczciwego rachunku DAG-MDL z `compact_node_cap = 12`, memoizacja `RewriteEngine` zbijająca czas do `2,73 s/zad.`, nowy plik testów `tests/test_oie_s6_clean.py` z blokadą AST głębokości `< 3` oraz poprawny eksport `AUDIT_SNAPSHOT_8.txt` z `git_head_synced_with_origin_main: true`). Wynik `S6-CLEAN` ujawnił rzeczywisty poziom czystego forward-search (`5,00%` na `DEV_CALIB_20`), przesądzając o zamknięciu nogi bez uruchamiania `--confirm`.

---

## 5. Znalezisko eksploracyjne

Kontrast między przebiegiem `S6` (`396a56e`) a czystym `S6-CLEAN` (`72eee7c`) dostarcza twardego, konstruktywnego znaleziska rozdzielającego **ekspresyjność substratu** od **mocy algorytmu przeszukiwania**:

- **Ekspresyjność bezobiektowego substratu `S_0`**: wszystkie `9` rozwiązań na `DEV_CALIB_20` uzyskanych w `S6` (`45,00%`, `9/9` przenoszących się na ukryty `test` przy `overfit_gap_pp = 0,00 pp`) było wyrażone **wyłącznie w zamrożonym substracie `S_0`** (bez obiektów, bez funkcji `arc-dsl` i z krokami sąsiedztwa ograniczonymi do `{-1, 0, 1}`). Oznacza to, że sam substrat `S_0` wyraża uogólniające rozwiązania dla co najmniej **`9/20` (`45,00%`)** zadań `DEV_CALIB_20`.
- **Bariera ślepego forward-search i zimnego startu ontogenezy**: po usunięciu ręcznych szablonów jednokierunkowy, niekierowany parą `(X, Y)` forward-search w budżecie `200 000` `primitive_batch_ops` (bez `peel_map_node`, `STATE_NODE` i `op_grow_step_masked` w generatorze) osiąga na tym samym substracie zaledwie **`1/20` (`5,00%`)** na `DEV_CALIB_20` i `5–6/100` na `POOL05_TRAIN_100`. Tak niska liczba rozwiązań Fazy I tworzy efekt zimnego startu: anty-unifikacja `C_HO` działa poprawnie i wyłania `12` wielozadaniowych kombinatorów o dodatnim zysku MDL, lecz nie ma wystarczająco głębokiego materiału bazowego, by samodzielnie zasypać `40 pp` przepaści między ślepym przeszukiwaniem w przód a ekspresyjnością `S_0`.

---

## 6. Rozliczenie predykcji z `KSIEGA_PREDYKCJI.md`

- **Predykcja zamrożona przed `S0` (`2026-12-28`)**: `P(PASS) = 0,32`; oczekiwane przedziały na `EXAM05_DISJOINT_100`: `B0: 3,5%–6,0%`, `B1: 3,0%–6,5%`, `OIE_Core_Full: 6,0%–11,0%`, `overfit_gap_pp: 0,0–1,0 pp`.
- **Rozliczenie**: egzamin `EXAM05_DISJOINT_100` nie został uruchomiony z powodu niespełnienia bramki uczciwej próby §5.4 (`DEV_CALIB_20 = 5,00% < 35,0%` w czystym `S6-CLEAN`), w związku z czym werdykt końcowy wynosi **`NIEROZSTRZYGNIĘTE`** (zdarzenie `PASS` nie zaszło: `y = 0`, wynik Briera względem `PASS`: $(0 - 0,32)^2 = 0,1024$). Ostrożne oszacowanie `P(PASS) = 0,32 < 0,50` trafnie odzwierciedlało wysokie ryzyko nieosiągnięcia celu przy pierwszym podejściu do `OIE-Core`. Przedziały dla `EXAM05_DISJOINT_100` pozostają niezweryfikowane (`exam05_runs_executed = 0`).

---

## 7. Rekomendacja

1. **Formalnie zamknąć nogę `NOGA_05_OIE_CORE`** na czystym commicie `72eee7c` z werdyktem `TW-20: NIEROZSTRZYGNIĘTE` (`+ znalezisko`), zachowując w pełni nienaruszony, zamrożony przyrząd `TW-19` oraz nietknięty zbiór `EXAM05_DISJOINT_100` (`exam05_runs_executed = 0`).
2. **Przejść do nowego etapu zwiadu (`ZWIAD_06`)** przed otwieraniem jakiegokolwiek nowego kodu lub nowej nogi. `ZWIAD_06` powinien skoncentrować się bezpośrednio na przełamaniu bariery zidentyfikowanej w znalezisku z sekcji 5: zastąpieniu ślepego jednokierunkowego forward-search syntezą kierowaną relacją wejście–wyjście `(X, Y)` (lub innym mechanizmem aktywnie eksplorującym domknięcia `STATE_NODE` / `op_grow_step_masked` / `peel_map_node` bez ręcznych przepisów domenowych).
