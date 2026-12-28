# PRE_05_OIE_CORE — Kontrakt badawczy nogi `NOGA_05_OIE_CORE`

- **Status**: **`v1.0 — RATYFIKOWANY 2026-12-28`**
- **Noga**: `NOGA_05_OIE_CORE` (*Ontogenetic Invention Engine — Core*)
- **Commit bazowy**: `c654062` (po audytowym domknięciu `NOGA_04_ARC_CSD` z werdyktem `TW-17: ŚMIERĆ`, `0` otwartych nóg)
- **Zwiad poprzedzający**: `docs/legs/ZWIAD_05_OIE.md`
- **Kandydat do Księgi Twierdzeń**: `TW-19` (przyrząd pomiarowy S0) oraz `TW-20` (wynik konfirmacyjny S1; wpis `TW-18` w `KSIEGA_TWIERDZEN.md` pozostaje zarezerwowany dla znaleziska `EKSPLORACJA` dot. `CausalMDLGuard` z commitu `c654062`)

---

## 1. Teza i zakres

**Teza główna:** Architektura `OIE-Core` w czystej bibliotece standardowej Pythona `3.12` (`dependencies = []`) — łącząca wsadowe sygnatury płaszczyzn bitowych z grafem ilorazowym, anty-unifikację kombinatorów wyższego rzędu $C(f, g)$ w `SkillIR` pod kontrolą `CausalMDLGuard`, Archiwum Zdolności $\Delta\Phi$ (Quality-Diversity), samoprzepisywanie algebry regułami redukcji $P_1 \equiv P_2$ oraz izolowany protokół `GoalContract` — osiąga na 100-zadaniowym, w pełni rozłącznym egzaminie `EXAM05_DISJOINT_100` (`ARC-AGI-1 evaluation`) średnio **`>= 8,00%`** (`>= 40/500`) w głównej metryce `exact_match@1` po 5 zamrożonych ziarnach `[501, 502, 503, 504, 505]` i statystycznie pokonuje oba pełnobudżetowe baseline'y (`B0_QuotientForward_NoInvention` oraz `B1_FlatMacroBag_TopFreq`) przy zachowaniu `overfit_gap_pp <= 1,50 pp`.

**Ścisły zakres:** Kontrakt weryfikuje bierną ontogenezę kombinatorów wyższego rzędu i reguł redukcji na statycznych parach wejście–wyjście `ARC-AGI-1` z użyciem izolowanego protokołu `GoalContract`. Zakres **nie obejmuje** jeszcze aktywnych interwencji diagnostycznych $x^*$ w pętli środowiskowej (`ARC-AGI-3` / `ARC-AGI-4`) ani komponentów neuronowych (`torch`).

---

## 2. Pomiar, zbiory rozłączne i Sędzia (`judges/judge_05_oie.py`)

### 2.1. Rozłączne zbiory danych (`judges/_arc_agi_1_oie05_frozen_200.bin`)

Wszystkie zbiory pochodzą z lokalnie zweryfikowanego korpusu `ARC-AGI-1` (`400` zadań `training`, `400` zadań `evaluation`) bez cichego pobierania z sieci. Nowy pakiet `judges/_arc_agi_1_oie05_frozen_200.bin` (wylosowany deterministycznie ziarnem `202605` z posortowanych ID pozostałych po wykluczeniu wszystkich `220` zadań z `judges/_arc_agi_1_frozen_220.bin`) zawiera:
- **`POOL05_TRAIN_100`**: `100` zadań z `ARC-AGI-1 training` (z pozostałych `280` zadań), ściśle rozłącznych z `DEV_CALIB_20` i `PHASE1_POOL_100` (`0` wspólnych ID). Służy w Fazie I do odkrywania ontologii oraz w etapie S0 do kalibracji szumu `sigma_B0`, `sigma_B1`.
- **`EXAM05_DISJOINT_100`**: `100` zadań z `ARC-AGI-1 evaluation` (z pozostałych `300` zadań), ściśle rozłącznych z `PHASE2_EXAM_100` i `DEV_CALIB_20` (`0` wspólnych ID). **Niedostępny w S0 i w trakcie iteracji `S1..Sn`**; uruchamiany wyłącznie jeden raz w końcowym biegu konfirmacyjnym (`--confirm`).
- **`DEV_CALIB_20`**: dotychczasowe `20` zadań z `judges/_arc_agi_1_frozen_220.bin` udostępniane do iteracji diagnostycznych `S1..Sn` pod nadzorem strażnika `No-Seed & No-Recipe Guard`.
- **Odczyt pomocniczy (poza werdyktem):** w raporcie końcowym dopuszcza się opcjonalny odczyt porównawczy na `PHASE2_EXAM_100` wyłącznie jako punkt odniesienia względem `TW-17`, bez żadnego udziału w werdykcie `PASS` / `ŚMIERĆ`.

### 2.2. Metryki i deterministyczna jednostka budżetu (`primitive_batch_ops`)

- **Metryka główna werdyktu:** `exact_match@1` na `EXAM05_DISJOINT_100` (binarne `1` tylko przy dokładnej zgodności kształtu i wszystkich pikseli na każdej parze `test` zadania; średnia po 5 ziarnach `[501, 502, 503, 504, 505]`).
- **Metryki kontrolne:**
  - `overfit_gap_pp = mean(train_solved_pct - exam_solved_pct)` (w punktach procentowych),
  - `budget_utilization_pct` na zadaniach nierozwiązanych (`%` zużytego budżetu `primitive_batch_ops`),
  - liczba odkrytych kombinatorów wyższego rzędu z dodatnim zyskiem `CausalMDL`,
  - liczba zweryfikowanych reguł redukcji algebraicznej $P_1 \to P_2$ (`0` kontrprzykładów na $\ge 64$ sondach bitowych),
  - liczba obsadzonych nisz Archiwum Zdolności $\Delta\Phi$.
- **Jednostka budżetu:** deterministyczny licznik **`primitive_batch_ops`** inkrementowany o `+1` za każdą elementarną operację substratu $S_0$ wykonaną na wektorze płaszczyzn bitowych wszystkich par zadania, każde rzutowanie nośnika, krok iteracji, krok fuzji lub ewaluację `GoalContract`.
- **Limity budżetu:**
  - **Faza I (`POOL05_TRAIN_100`)**: do **`60 000`** `primitive_batch_ops` / zadanie + do **`200 000`** `primitive_batch_ops` na globalną rundę wynalazczą / fuzzing tożsamości;
  - **Faza II (`EXAM05_DISJOINT_100`)**: sztywny limit **`200 000`** `primitive_batch_ops` / zadanie oraz bezpiecznik czasu ściennego średnio **`<= 3,0 s / zadanie`** na 1 wątku CPU.

---

## 3. Baseline'y w pełnym parytecie budżetu i substratu

Wszystkie baseline'y działają na tym samym bitowo-ilorazowym substracie $S_0$, z tym samym licznikiem `primitive_batch_ops`, tym samym protokołem `GoalContract` i identycznym budżetem **`200 000` `primitive_batch_ops` / zadanie** w Fazie II:

1. **`B0_QuotientForward_NoInvention`**: pełne przeszukiwanie ilorazowe z `GoalContract` i `CausalMDLGuard`, bez akumulacji wiedzy z Fazy I (`Archiwum = ∅`, brak kombinatorów wyższego rzędu i wyuczonych reguł redukcji). Ziarno steruje deterministycznym rozstrzyganiem remisów (*tie-breaking*) węzłów o równym koszcie na froncie.
2. **`B1_FlatMacroBag_TopFreq`**: pełna Faza I na `POOL05_TRAIN_100` (ziarno steruje permutacją kolejności zadań w Fazie I oraz rozstrzyganiem remisów na froncie) z klasyczną płaską półką `Top-32` najczęstszych makr `0`-argumentowych (jednoargumentowych przekształceń wejścia bez slotów funkcyjnych), bez anty-unifikacji slotów funkcyjnych $C(f, g)$, bez indeksowania niszami $\Delta\Phi$ i bez kompilacji reguł redukcji generatora.

---

## 4. Progi werdyktu na 5 zamrożonych ziarnach `[501, 502, 503, 504, 505]`

Niech `sigma_B0` i `sigma_B1` oznaczają odchylenia standardowe z próby (`ddof=1`, w punktach procentowych) wyznaczone po 5 ziarnach `[501..505]` i zamrożone w etapie `S0` na `POOL05_TRAIN_100` w pliku `judges/oie05_s0_calibration.json`:
- `DELTA_B0_PASS_PP = max(4.00, round(2.0 * sigma_B0, 4))`
- `DELTA_B1_PASS_PP = max(2.50, round(2.0 * sigma_B1, 4))`

### 4.1. Werdykt `PASS` (wszystkie 4 warunki łącznie)
- **(a)** `mean(OIE_Core_Full) >= 8,00%` (`>= 40 / 500` trafień `exact_match@1`),
- **(b)** `mean(OIE_Core_Full) - mean(B0) >= DELTA_B0_PASS_PP` ORAZ `OIE_Core_Full > B0` na `>= 4 / 5` ziaren,
- **(c)** `mean(OIE_Core_Full) - mean(B1) >= DELTA_B1_PASS_PP`,
- **(d)** `overfit_gap_pp(OIE_Core_Full) <= 1,50 pp`.

### 4.2. Werdykt `ŚMIERĆ` (po spełnieniu warunku uczciwej próby — wystarczy jeden)
- `mean(OIE_Core_Full) < 4,00%`, **LUB**
- `mean(OIE_Core_Full) - mean(B0) < 1,50 pp`, **LUB**
- `mean(OIE_Core_Full) - mean(B1) <= 0,00 pp`, **LUB**
- `overfit_gap_pp(OIE_Core_Full) > 3,00 pp`.

### 4.3. Werdykt `NIEROZSTRZYGNIĘTE`
- wynik w strefie szarej pomiędzy `ŚMIERĆ` a `PASS`, **LUB**
- niespełniony warunek uczciwej próby po wyczerpaniu budżetu (`6` iteracji `S1..Sn`).

---

## 5. Warunek uczciwej próby

Aby werdykt konfirmacyjny (w szczególności `ŚMIERĆ`) był ważny, muszą zostać spełnione wszystkie poniższe warunki:
1. Zaliczone i zamrożone `S0` (kontrola pozytywna, kontrola negatywna, kalibracja `sigma_B0`, `sigma_B1`, `0` naruszeń 4 strażników AST).
2. W Fazie II średnie `budget_utilization_pct >= 75,0%` na zadaniach nierozwiązanych (dla `OIE_Core_Full` i obu baseline'ów `B0`, `B1`).
3. W Fazie I na każdym z `5/5` ziaren:
   - skompilowane `>= 5` kombinatorów wyższego rzędu z dodatnim zyskiem `CausalMDL`,
   - skompilowane `>= 10` reguł redukcji algebraicznej (`0` kontrprzykładów na `>= 64` sondach bitowych),
   - obsadzone `>= 25` nisz w Archiwum Zdolności $\Delta\Phi$.
4. Przed biegiem konfirmacyjnym: minimum `3` udokumentowane iteracje diagnostyczne `S1..Sn` na `DEV_CALIB_20` osiągające `>= 35,0%` (`>= 7 / 20`) przy `0` naruszeń strażników AST.

---

## 6. Kontrole `S0` i 3 ablacje konfirmacyjne

### 6.1. Kontrole etapu `S0` (`judges/judge_05_oie.py --calibrate-s0`, bez dostępu do `EXAM05_DISJOINT_100`)
- **Kontrola pozytywna (S0.2)**: syntetyczna rodzina relacyjna (`6` zadań odkrywczych $\to$ `12` zadań testowych wymagających złożenia dwóch operacji nad wyłonionym nośnikiem w kombinatorze wyższego rzędu $C(f, g)$); wymagane: płytki `B0` w budżecie kontrolnym `<= 3/12`, natomiast po anty-unifikacji kombinatora wyższego rzędu `>= 10/12`.
- **Kontrola negatywna (S0.3)**: `20` zadań z losową permutacją wyjść względem wejść; wymagane: `0/20` (`0,00%`) na teście oraz `overfit_gap_pp <= 5,0 pp` pod ochroną `CausalMDLGuard`.
- **Kalibracja szumu (S0.1 / S0.4)**: 5-ziarnowy pomiar `[501..505]` dla `B0` oraz `B1` (dla `B1` wewnętrzny podział krzyżowy `50/50` zadań `POOL05_TRAIN_100` permutowany ziarnem) z wymogiem `sigma_B0 <= 4,00 pp` oraz zamrożeniem `DELTA_B0_PASS_PP` i `DELTA_B1_PASS_PP`.

### 6.2. Trzy ablacje konfirmacyjne (wykonywane w jednorazowym biegu `--confirm` obok `B0`, `B1` i `OIE_Core_Full`)
1. `Abl_NoHigherOrderCombinators` — wyłączona anty-unifikacja kombinatorów wyższego rzędu $C(f, g)$ (pozostaje graf ilorazowy, redukcja algebry i archiwum $\Delta\Phi$).
2. `Abl_NoAlgebraicRewrite` — wyłączone wydobywanie i stosowanie reguł redukcji $P_1 \to P_2$.
3. `Abl_NoCausalMDLGuard` — wyłączona zapora `CausalMDLGuard` (pozostają pozostałe moduły `OIE-Core`).

---

## 7. Zamrożone stopnie swobody i 4 strażniki AST (`tests/test_oie_guards.py`)

- **Zamrożone ziarna konfirmacyjne**: `[501, 502, 503, 504, 505]`.
- **Cztery strażniki AST / architektury dla `inventor/oie/`**:
  1. **`Stdlib & Air-Gap Guard`**: zakaz importów spoza biblioteki standardowej Pythona, zakaz modułów sieciowych/subprocess/plikowych (`os`, `pathlib`, `glob`, `shutil`, `urllib`, `socket`, `http`, `subprocess`, `zlib`, `zipfile`, `pickle`, `importlib`, `ctypes`, `io`, `builtins`), zakaz wywołań `open`, `eval`, `exec`, `compile`, `__import__`, `getattr`/`setattr`/`delattr`, zakaz importu poprzednich pakietów `inventor.arc`, `inventor.csd`, `inventor.rsi` oraz modułów świadków/kalibracji Sędziego.
  2. **`No-Seed & No-Recipe Guard`**: zakaz ręcznych generatorów kształtów (`_build_spur*`, `_build_stack*`, `structural_seeds`, `_synthesize_gen2*`), zakaz nazw gotowych funkcji `arc-dsl` (`rot90`, `crop_bbox`, `objects`, `flood_fill`, `connected_components`, `gravitate`, `hmirror`, `vmirror`, itp.), weryfikacja, że kroki sąsiedztwa w $S_0$ są ograniczone wyłącznie do $\{-1, 0, 1\}$ oraz elementarnych morfizmów ramki, a wpisy do Archiwum Zdolności przechodzą przez bramkę `CausalMDLGuard` lub otwarcie nowej niszy $\Delta\Phi$.
  3. **`Goal-Contract Isolation Guard`**: w głównym silniku poszukiwania i ontogenezy `inventor/oie/` zakaz bezpośredniego odwoływania się do surowych kluczy JSON `ARC` (`train_pairs`, `test_inputs`, `test_outputs`, `raw_archives`, `slot_id` z prefiksem egzaminu); solver komunikuje się z domeną wyłącznie przez protokół `GoalContract`.
  4. **`Exam Blindness Guard`**: zakaz odwołań (w importach, identyfikatorach i literałach stringowych `inventor/oie/`) do `_arc_agi_1_oie05_frozen_200`, `_arc_agi_1_frozen_220`, `EXAM05_DISJOINT_100`, `PHASE2_EXAM_100`, `test_outputs`, `source_id_sha256`, `_hidden` oraz prywatnych pól Sędziego.

---

## 8. Budżet iteracji i punkty `STOP`

- **Limit iteracji rozwojowych `S1..Sn`**: maksymalnie **`6` iteracji** na `DEV_CALIB_20` i `POOL05_TRAIN_100` przed jednorazowym biegiem konfirmacyjnym.
- **Obowiązkowe punkty `STOP`**:
  1. **STOP po etapie `S0`** — po przejściu kontroli S0, kalibracji `sigma_B0`/`sigma_B1` na `POOL05_TRAIN_100`, zamrożeniu `judges/FROZEN_MANIFEST.json` i commicie S0 (bez dotykania `EXAM05_DISJOINT_100` i bez rozpoczynania `S1`).
  2. **STOP przy potrzebie aneksu** — jakakolwiek zmiana progów, budżetu, zbiorów lub zamrożonego przyrządu wymaga zatrzymania i ratyfikacji `ANEKS_05_OIE-*`.
  3. **STOP po jednorazowym biegu konfirmacyjnym (`--confirm`)** — po zapisaniu raportu `RAPORT_05_OIE.md`, rozliczeniu ksiąg i eksporcie audytu następuje obowiązkowy `STOP` do audytu niezależnego.

---

## 9. Predykcje (zamrożone przed `S0` w `KSIEGA_PREDYKCJI.md`)

- `P(PASS) = 0,32`
- Orientacyjne przedziały na `EXAM05_DISJOINT_100` (`[501..505]`): `B0: 3,5%–6,0%`, `B1: 3,0%–6,5%`, `OIE_Core_Full: 6,0%–11,0%`, `overfit_gap_pp: 0,0–1,0 pp`.

---

## 10. Sekcja przekazania i rozdział stref

| Strefa | Katalogi / pliki | Uprawnienia w trakcie `S1..Sn` |
|---|---|---|
| **STREFA SWOBODNA** | `inventor/oie/` | Pełna swoboda rozwoju rdzenia `OIE-Core`, kombinatorów wyższego rzędu, redukcji algebry i Archiwum $\Delta\Phi$ pod nadzorem 4 strażników z `tests/test_oie_guards.py`. |
| **STREFA ZAMROŻONA (NIETYKALNA PO S0)** | `judges/*` (w tym `judges/judge_05_oie.py`, `judges/_arc_agi_1_oie05_frozen_200.bin`, `judges/oie05_s0_calibration.json`, `judges/FROZEN_MANIFEST.json`), `tests/test_oie_guards.py`, wcześniejsze sędziowie i raporty `01..04`. | Bezwzględny zakaz modyfikacji po zamrożeniu w etapie `S0`. |
