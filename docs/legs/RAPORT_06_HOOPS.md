# RAPORT_06_HOOPS — Raport końcowy nogi `NOGA_06_HOOPS_RSI`

- **Data UTC**: `2026-12-28`
- **Noga / Etap**: `NOGA_06_HOOPS_RSI` (*Hierarchical Observational-Equivalence OOPS with Harness-RSI & Model-RSI*) — formalne zamknięcie po iteracjach `S1..S5` bez uruchomienia biegu konfirmacyjnego `--confirm`
- **Kontrakt bazowy**: `docs/legs/PRE_06_HOOPS_RSI.md` (`v1.0 — RATYFIKOWANY 2026-12-28`, `0` aneksów)
- **Commit przyrządu `S0`**: `a6a2f2a` (`s0_verdict = PASS`, `judges/FROZEN_MANIFEST_06.json`)
- **Commit zamrażający kod i artefakty `S1..S5`**: `f0e2ba8` (nad `e62b248`; migawka audytowa: `artifacts/AUDIT_SNAPSHOT_06_PRECONFIRM.txt`)
- **Dziennik przebiegów**: `docs/legs/DZIENNIK_06_HOOPS.md`
- **Status zbioru konfirmacyjnego**: `exam05_runs_executed = 0`, plik `artifacts/s1_noga06_results.json` nie powstał, ziarna konfirmacyjne `[601..605]` nie zostały uruchomione
- **Status w Księdze Twierdzeń**: **`TW-21: NIEROZSTRZYGNIĘTE`** (`+ znalezisko`, commit `f0e2ba8`)

---

## 1. Werdykt i odczyt mechaniczny z kontraktu `PRE_06_HOOPS_RSI.md` (v1.0)

**Werdykt mechaniczny: `NIEROZSTRZYGNIĘTE + znalezisko`.**

Zgodnie z §4 (`NIEROZSTRZYGNIĘTE`: *nieprzejście bramki uczciwej próby w budżecie iteracji `S1..S5` bez uruchamiania `EXAM05_DISJOINT_100`*) oraz §5 (*Warunek uczciwej próby — twarda blokada `--confirm` w `judges/judge_06_hoops.py`*) kontraktu `docs/legs/PRE_06_HOOPS_RSI.md` v1.0:

- Budżet 5 iteracji rozwojowych (`S1..S5`) został w pełni wyczerpany bez osiągnięcia progu dopuszczenia na zbiorze deweloperskim `DEV06_CALIB_30` dla żadnego z dwóch zamrożonych ziaren deweloperskich `[61, 62]`.
- Na obu ziarnach `[61, 62]` w końcowej iteracji `S5` (commit `f0e2ba8`):
  - `Full_HOOPS` uzyskał **`2 / 30` (`6,67%`)** wobec wymaganego minimum **`>= 16,7%` (`>= 5/30`)**,
  - przewaga `Full_HOOPS - B_OE` wyniosła **`0,00 pp`** wobec wymaganego minimum **`>= +6,7 pp` (`>= +2/30`)**,
  - liczba promowanych taktyk form kontrolnych `S_0` w `H_3` wyniosła **`0`** wobec wymaganego minimum **`>= 3`**.
- Bramka `judges/judge_06_hoops.py::check_confirm_preconditions` prawidłowo zablokowała uruchomienie `--confirm`, zbiór `EXAM05_DISJOINT_100` pozostał całkowicie nienaruszony (`exam05_runs_executed = 0`, brak `artifacts/s1_noga06_results.json`), a noga zamyka się formalnie bez wydawania werdyktu `PASS` ani `ŚMIERĆ` na `EXAM05_DISJOINT_100`.

| Warunek uczciwej próby (`PRE_06_HOOPS_RSI.md` §5) | Wymóg | Ziarno `61` (`f0e2ba8`) | Ziarno `62` (`f0e2ba8`) | Spełniono |
|---|---|---:|---:|:---:|
| Zaliczone i zamrożone `S0` (`a6a2f2a`), `0` naruszeń AST | `PASS`, `0` naruszeń | `PASS`, `0` naruszeń | `PASS`, `0` naruszeń | **TAK** |
| `B_OE >= 6,7%` (`>= 2/30`) na `DEV06_CALIB_30` + ślady w `4/4` rodzinach `S_0` | `>= 6,7%`, `4/4` rodzin | `6,67%` (`2/30`), `4/4` | `6,67%` (`2/30`), `4/4` | **TAK** |
| Max czas Fazy II na 1 wątku CPU | `<= 3,0 s / zad.` | `2,5580 s` | `2,5049 s` | **TAK** |
| `Full_HOOPS >= 16,7%` (`>= 5/30`) na `DEV06_CALIB_30` | `>= 16,7%` | **`6,67%` (`2/30`)** | **`6,67%` (`2/30`)** | **NIE** |
| `Full_HOOPS - B_OE >= +6,7 pp` (`>= +2/30`) | `>= +6,7 pp` | **`0,00 pp`** | **`0,00 pp`** | **NIE** |
| Promowane taktyki form kontrolnych `S_0` w `H_3` | `>= 3` taktyki | **`0`** | **`0`** | **NIE** |

---

## 2. Siła próby i weryfikacja przyrządów

- **Integralność przyrządów `S0` (commit `a6a2f2a`)**: wszystkie kontrole `S0.1..S0.4` pozostały w mocy; `verify_full_oie05_manifest()` oraz `verify_full_hoops06_manifest()` zwracają `(True, [])` (`0` błędów sum SHA-256 w `judges/FROZEN_MANIFEST.json` i `judges/FROZEN_MANIFEST_06.json`), a `verify_hoops06_disjointness()` potwierdza `0` wspólnych ID pomiędzy `EXAM05_DISJOINT_100`, `POOL05_TRAIN_100` (`extract_80` / `val_20`), `DEV_CALIB_20`, `DEV06_CALIB_30` i pakietem `NOGA_04`.
- **Pełna regresja i strażnicy AST**: pełny zestaw testów jednostkowych przechodzi **`108 / 108` OK** (`103` testy z `S0` i nóg wcześniejszych + `5` testów `S1..S5` w `tests/test_s1_noga06_hoops.py`); strażnicy AST `test_oie_guards.py` i `test_hoops_06_guards.py` (`var_depths <= 1`, `|H_0| == 0`, `|M_0| == 0`, brak dostępu do prywatnych pól `GoalContract` i `.planes`, brak przepisów `arc-dsl`) zwracają **`0` naruszeń**. Zamknięte pliki wcześniejszych nóg (w tym `inventor/oie/search.py` z `72eee7c`) pozostały nietknięte.
- **Realizacja architektury i granica siły próby**:
  - Jądro `B_OE` (`inventor/oie/oe_kernel.py`) podpięło pełną gramatykę zamrożonego `S_0` (`fixpoint_node`, `carrier_map_node`, `peel_map_node` z `STATE_NODE`, `op_grow_step_masked`, 2- i 3-warstwowy bitowy `overlay`, grupę `D_4`) i obniżyło maksymalny czas Fazy II do `2,46–2,56 s / zad.` (`< 3,0 s`).
  - Pętla `Model-RSI` wyekstrahowała w obu ziarnach **`M_3 = 10`** wielozadaniowych kombinatorów `C_HO` o dodatnim zysku MDL (`archive_size = 102–113`).
  - Pętla `Harness-RSI` wyindukowała z `HindsightTraceBank` (`~2 070–2 124` śladów wyłącznie z `extract_80`) kandydatów `Tactic-IR` (w Rundzie 3 w próbie rollbacku odnotowano `8` głównych kandydatów z `10` ocenionych w rundzie), jednak żaden kandydat nie przekroczył progu promocji bramki Gödla-MDL (`>= 3` poprawione zadania i `sum log2(ops_przed / ops_po) > MDL(h)` przy `0` regresji na `val_20`), przez co warunek uczciwej próby §5 nie został spełniony.

---

## 3. Wyniki liczbowe (commit `f0e2ba8`, ziarna `[61, 62]`)

### 3.1. Artefakty pomiarowe
- Ziarno `61`: `artifacts/dev06_hoops_seed61.json`, `artifacts/dev06_hoops_h3_tactics_seed61.json`
- Ziarno `62`: `artifacts/dev06_hoops_seed62.json`, `artifacts/dev06_hoops_h3_tactics_seed62.json`
- Migawka audytowa przed `--confirm`: `artifacts/AUDIT_SNAPSHOT_06_PRECONFIRM.txt`
- Artefakty pośrednie iteracji diagnostycznych `S3` i `S4`: `artifacts/dev06_hoops_s3_seed{61,62}.json`, `artifacts/dev06_hoops_s4_seed{61,62}.json`

### 3.2. Pełna tabela 4-punktowej drabiny (`POOL05_TRAIN_100` -> `DEV06_CALIB_30`, `exam05_runs_executed = 0`)

| Ziarno | Wariant | `POOL05_TRAIN_100` (`ext80 + val20`) | `DEV06_CALIB_30` (`exact_match`) | `Gap_pp` (`train - test`) | `H_3` | `M_3` | `archive` | Czas Fazy I [s] | Max czas Fazy II [s/zad.] |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `61` | `B_OE` (`H_0, M_0`) | `8 / 100` (`5 + 3`) | `2 / 30` (`6,67%`) | `0,00` | `0` | `0` | `51` | `40,11` | `2,4894` |
| `61` | `A1_Model_RSI` (`H_0, M_3`) | `8 / 100` (`5 + 3`) | `2 / 30` (`6,67%`) | `0,00` | `0` | `10` | `113` | `120,30` | `2,4869` |
| `61` | `A2_Harness_RSI` (`H_3, M_0`) | `8 / 100` (`5 + 3`) | `2 / 30` (`6,67%`) | `0,00` | `0` | `0` | `51` | `219,40` | `2,5003` |
| `61` | `Full_HOOPS` (`H_3, M_3`) | `8 / 100` (`5 + 3`) | `2 / 30` (`6,67%`) | `0,00` | `0` | `10` | `112` | `220,93` | `2,5580` |
| `62` | `B_OE` (`H_0, M_0`) | `9 / 100` (`6 + 3`) | `2 / 30` (`6,67%`) | `0,00` | `0` | `0` | `48` | `39,61` | `2,4553` |
| `62` | `A1_Model_RSI` (`H_0, M_3`) | `8 / 100` (`5 + 3`) | `2 / 30` (`6,67%`) | `0,00` | `0` | `10` | `103` | `118,87` | `2,4599` |
| `62` | `A2_Harness_RSI` (`H_3, M_0`) | `9 / 100` (`6 + 3`) | `2 / 30` (`6,67%`) | `0,00` | `0` | `0` | `48` | `218,69` | `2,5049` |
| `62` | `Full_HOOPS` (`H_3, M_3`) | `8 / 100` (`5 + 3`) | `2 / 30` (`6,67%`) | `0,00` | `0` | `10` | `102` | `221,79` | `2,4912` |

Rozwiązane zadania `DEV06_CALIB_30` (oba ziarna, `train_ok = test_ok = True`, `mdl_rejected = 0`):
- `slot_index = 1`: `axis_compact[0,0](frame_mirror_col(axis_compact[1,0](X)))` (`36 248–36 319` op. w `B_OE`; przyspieszone `10,1×` do `3 587` op. w `A1_Model_RSI` na ziarnie `62` przez wyuczony kombinator `C_HO_07`).
- `slot_index = 18`: złożenie `mask_overlay` dwóch przecięć `FIXPOINT(dilate_step)` z `CARRIER_MAP` (`27 216–27 832` op., `0,06–0,07 s` w `B_OE`; skompresowane z użyciem `C_HO_05` w `A1_Model_RSI`).

---

## 4. Odstępstwa od kontraktu

**Brak odstępstw (`0` aneksów).** Cały cykl `S0` oraz `S1..S5` przeprowadzono ściśle pod ratyfikowanym kontraktem `docs/legs/PRE_06_HOOPS_RSI.md` v1.0 bez żadnych zmian progów, podziałów danych ani strefy zamrożonej. Bramka `judges/judge_06_hoops.py::check_confirm_preconditions` prawidłowo zablokowała uruchomienie `--confirm` po niespełnieniu §5 na obu ziarnach deweloperskich `[61, 62]`.

---

## 5. Znaleziska eksploracyjne

1. **(a) Realna przewaga jądra równoważności obserwacyjnej `OE-Kernel` (`B_OE`) nad płaskim `B1_Flat`**:
   Zastąpienie ślepej kolejki z `NOGA_05` (`72eee7c`) kanonicznym bankiem klas równoważności obserwacyjnej z priorytetem odległości kształtu i publicznych sygnałów `changed_tp`/`changed_precision`, warstwowymi bankami oraz pełną gramatyką `S_0` podniosło wynik bez żadnych ręcznych przepisów i bez uczenia Fazy I z **`5–6 / 100`** (`5,80%` śr. w S0) do **`8–9 / 100`** na `POOL05_TRAIN_100` oraz dwukrotnie z **`1 / 30` (`3,33%`)** do **`2 / 30` (`6,67%`)** na `DEV06_CALIB_30` (rozwiązując `DEV06[18]` czystym złożeniem `FIXPOINT + CARRIER_MAP`), jednocześnie skracając maksymalny czas Fazy II o ok. `0,4 s / zad.` (`~2,94 s` w `B1_Flat` -> `2,46–2,56 s` w `B_OE`/`Full_HOOPS`).
2. **(b) Dowód z logów rollbacku bramki Gödla-MDL — przesunięcie rozkładu śladów w przód i zerowy zysk samej kompresji `M_3` przy niskiej bazie**:
   - Inwersja śladów losowanych i rozwijanych w przód od wejścia `X` (`HindsightTraceBank`) cierpi na silne przesunięcie rozkładu względem rzeczywistych relacji `(X, Y)` zadań `ARC-AGI-1`: w Rundzie 3 (`artifacts/dev06_hoops_seed61.json` i `seed62.json`) **`7` z `8`** raportowanych w próbie kandydatów taktyk osiągnęło **`0` trafień / popraw** (`improved_count = 0`, `total_speedup_bits = 0,0`), a jedyny działający kandydat (`T_R3_grow_grow_reg_6efd7fab`, rodzina `grow_step_masked / grow_region_split`) rozwiązał / przyspieszył pojedyncze zadanie (`1/20` skali walidacyjnej, `1` zadanie w `POOL05`) z zyskiem **`4,6059` bita** (ziarno `61`) oraz **`4,4212` bita** (ziarno `62`) wobec jawnego kosztu opisu taktyki **`16,2732` bita** (`net_godel_mdl_bits = -11,67 / -11,85` bita -> deterministyczny rollback).
   - Równolegle sama kompresja biblioteczna **`M_3 = 10`** kombinatorów obiektowych `C_HO` w `A1_Model_RSI` przy bazie `8–9 / 100` daje **`0,00 pp`** zysku skuteczności na `DEV06_CALIB_30` (`2/30` wobec `2/30` dla `B_OE`, mimo `10,1×` przyspieszenia już rozwiązywalnego `DEV06[01]` na ziarnie `62`) oraz **`-1` zadanie** na `POOL05_TRAIN_100` dla ziarna `62` (`9/100 -> 8/100`) wskutek wzrostu współczynnika rozgałęzienia w przeszukiwaniu.

---

## 6. Rozliczenie predykcji z `KSIEGA_PREDYKCJI.md`

- **Predykcja zamrożona przed `S0` (`2026-12-28`)**: `P(PASS) = 0,42`; prognozowane przedziały na `EXAM05_DISJOINT_100`: `B_OE: 8%–11%`, `A1_Model_RSI: 10%–13%`, `A2_Harness_RSI: 13%–16%`, `Full_HOOPS: 14%–18%`.
- **Rozliczenie**: bieg konfirmacyjny na `EXAM05_DISJOINT_100` został zatrzymany przed egzaminem na bramce uczciwej próby §5 (`DEV06_CALIB_30: Full_HOOPS = 6,67% < 16,7%`, `H_3 = 0 < 3`), zatem zdarzenie `PASS` nie zaszło (`y = 0`, wynik Briera względem `PASS`: $(0 - 0,42)^2 = 0,1764$). Przedziały dla `EXAM05_DISJOINT_100` pozostają niezmierzone (`exam05_runs_executed = 0`).
- **Korekta kalibracji predykcji**: odnotowano systematyczne przeszacowanie szans zimnego startu dyskretnej syntezy na `ARC-AGI-1` w dwóch kolejnych nogach (`NOGA_05_OIE_CORE`: `P(PASS) = 0,32` -> zatrzymana na bramce; `NOGA_06_HOOPS_RSI`: `P(PASS) = 0,42` -> zatrzymana na bramce). Dla kolejnych predykcji w domenie `ARC-AGI-1` bez gęstego, informacyjnego sygnału odległości do celu `Y` należy istotnie obniżyć bazowy prior prawdopodobieństwa `PASS`.

---

## 7. Co dalej

1. **Formalnie zamknąć nogę `NOGA_06_HOOPS_RSI`** na commicie `f0e2ba8` z werdyktem `TW-21: NIEROZSTRZYGNIĘTE + znalezisko` (`0` otwartych nóg w `KATALOG_NOG.md`), zachowując nienaruszony zbiór `EXAM05_DISJOINT_100` (`exam05_runs_executed = 0`) oraz zamrożone manifesty `judges/FROZEN_MANIFEST.json` i `judges/FROZEN_MANIFEST_06.json`.
2. **Przed otwarciem kolejnego kontraktu `PRE_07` przeprowadzić tanie rozpoznanie `RECON_07`** skoncentrowane bezpośrednio na przełamaniu zidentyfikowanej bariery: konstrukcji gęstego sygnału postępu do celu `Y` (kierującego przeszukiwaniem i dekompozycją relacji `(X, Y)` zamiast ślepego rozwijania w przód od `X` oraz binarnego sygnału `exact_match` z płaskim `cell_accuracy`).
