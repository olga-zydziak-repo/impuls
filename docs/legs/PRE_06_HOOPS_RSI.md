# PRE_06_HOOPS_RSI — Kontrakt badawczy nogi `NOGA_06_HOOPS_RSI`

- **Wersja**: **`v1.0 (RATYFIKOWANY)`**
- **Data**: `2026-12-28`
- **Noga**: `NOGA_06_HOOPS_RSI` (*Hierarchical Observational-Equivalence OOPS with Harness-RSI & Model-RSI*)
- **Commit bazowy**: `4c4a18f` (po formalnym zamknięciu `NOGA_05_OIE_CORE` jako `TW-20: NIEROZSTRZYGNIĘTE + znalezisko`, `0` otwartych nóg, `exam05_runs_executed = 0`)
- **Zwiad poprzedzający**: `docs/legs/ZWIAD_06_RSI_SYNTHESIS.md`
- **Kandydat do Księgi Twierdzeń**: `TW-21`

---

## §1. Teza i zakres

**Teza główna:** Dwupoziomowa algebraiczna pętla **`H-OOPS`** — ucząca się w **`R = 3` rundach Fazy I** taktyk dekompozycji `H_3` (**Harness-RSI** w gwarantującym zatrzymanie języku `Tactic-IR` ze śladów wstecznych pod formalną **bramką Gödla-MDL**) oraz kombinatorów obiektowych `M_3` (**Model-RSI** / `C_HO`) nad zamrożonym, bezobiektowym substratem `S_0` — przewyższa na w pełni ślepym, jednorazowym egzaminie `EXAM05_DISJOINT_100` (średnia po 5 ziarnach `[601..605]`) zarówno czyste jądro równoważności obserwacyjnej `B_OE`, jak i samo uczenie kombinatorów `A1_Model_RSI` przy zachowaniu pełnego parytetu budżetu i czasu ściennego.

**Ścisły zakres wyłączeń:**
- Zakaz modyfikacji zamrożonego substratu `S_0` (`inventor/oie/substrate.py`), kontraktu `GoalContract` (`inventor/oie/contract.py`) oraz baseline'ów `inventor/oie/baselines.py`.
- Zakaz modeli LLM, solverów i bibliotek spoza `ALLOWED_STDLIB_ROOTS` (`tests/test_oie_guards.py`), oraz treningu gradientowego (`torch`, sieci neuronowe).
- Zakaz ręcznego wpisywania gotowych taktyk w kodzie Pythona (`|H_0| == 0` w kodzie źródłowym; każda taktyka w `H_t` musi pochodzić z ekstrakcji śladów z `POOL05_TRAIN_100` i przejść bramkę Gödla-MDL).

---

## §2. Pomiar, podziały zbiorów i Sędzia (`judges/judge_06_hoops.py`)

- **Metryka główna**: binarne `exact_match` (`0` lub `1` na zadaniu — dokładna zgodność kształtu i wszystkich pikseli na **każdej** parze testowej zadania), uśredniana po 5 zamrożonych ziarnach konfirmacyjnych **`[601, 602, 603, 604, 605]`** na zbiorze **`EXAM05_DISJOINT_100`** (`100` zadań z `ARC-AGI-1 evaluation`, **jednorazowe** uruchomienie konfirmacyjne `--confirm`).
- **Rozłączne zbiory danych i podziały (zamrożone w S0, ziarno generatora podziału `seed = 202606`)**:
  1. **`POOL05_TRAIN_100`** (`100` zadań z `judges/_arc_agi_1_oie05_frozen_200.bin`) ze sztywnym, zamrożonym podziałem wewnętrznym **`POOL05_80_20`** (`judges/hoops06_splits.json`):
     - `extract_80` (`80` zadań): ekstrakcja śladów wstecznych, kandydatów taktyk `Tactic-IR` oraz kandydatów kombinatorów `C_HO`;
     - `val_20` (`20` zadań): rozłączna walidacja bramki Gödla-MDL i kontrola braku regresji (`0` utraconych rozwiązań).
  2. **`DEV_CALIB_20`** (`20` zadań z `judges/_arc_agi_1_frozen_220.bin`): wyłącznie **sonda regresyjna S0** (odtworzenie `B1_Flat = 1/20 = 5,00%`), **bez strojenia metody `S1..S5`**.
  3. **`DEV06_CALIB_30`** (`30` świeżych zadań treningowych z oficjalnego korpusu `ARC-AGI-1 training` w `judges/_arc_agi_1_hoops06_dev30.bin` / `judges/hoops06_splits.json`): **wyłączny zbiór deweloperski** dla iteracji `S1..S5`, ściśle rozłączny z `EXAM05_DISJOINT_100`, `POOL05_TRAIN_100` oraz `DEV_CALIB_20` (`0` wspólnych ID pomiędzy wszystkimi czterema zbiorami).
  4. **`EXAM05_DISJOINT_100`** (`100` zadań z `judges/_arc_agi_1_oie05_frozen_200.bin`): zbiór konfirmacyjny, zablokowany technicznie przez `judges/judge_06_hoops.py` do momentu przejścia wszystkich bramek §5 i autoryzacji flagą `--i-acknowledge-single-shot-exam05`.
- **Sędzia i zapora anty-memoracyjna**: zamrożony `judges/judge_06_hoops.py` + `CausalMDLGuard` (`compact_node_cap = 12`).

---

## §3. Drabina porównawcza (pełny parytet Fazy II)

Wszystkie 5 wariantów podlegają w Fazie II identycznemu limitowi: **`<= 200 000` `primitive_batch_ops` / zadanie**, średni czas ścienny **`<= 3,0 s / zadanie`** na **1 wątku CPU**, na tym samym zamrożonym substracie `S_0`:

1. **`B1_Flat`**: zastany, czysty silnik z commita `72eee7c` (`inventor/oie/search.py` bez ręcznych przepisów).
2. **`B_OE` (`H_0, M_0`)**: czyste jądro równoważności obserwacyjnej (*Observational Equivalence Kernel*) z pełną gramatyką zamrożonego `S_0` (`peel_map_node`, `STATE_NODE`, `op_grow_step_masked`, `fixpoint_node`, `carrier_map_node`, bitowe pokrycie `overlay`), przy pustych bibliotekach **`|H_0| = 0`, `|M_0| = 0`**.
3. **`A1_Model_RSI` (`H_0, M_3`)**: `B_OE` + `3` rundy Fazy I uczące wyłącznie kombinatorów obiektowych `C_HO` (wsparcie $\ge 2$ odrębne zadania i dodatni zysk `MDL > 0`), bez uczenia taktyk (`H_0` puste).
4. **`A2_Harness_RSI` (`H_3, M_0`)**: `B_OE` + `3` rundy Fazy I uczące wyłącznie taktyk `Tactic-IR` pod bramką Gödla-MDL, bez `C_HO` (`M_0` puste) — **wariant eksploracyjno-diagnostyczny** (poza głównym kryterium `PASS`).
5. **`Full_HOOPS` (`H_3, M_3`)**: pełna dwupoziomowa rekurencja `D_t -> H_{t+1} -> M_{t+1}` przez `3` rundy Fazy I z automatycznym rollbackiem na walidacji `val_20`.

---

## §4. Progi werdyktu na `EXAM05_DISJOINT_100` (średnia po ziarnach `[601..605]`)

Niech `sigma_seed` (w punktach procentowych, `ddof = 1`) oznacza odchylenie standardowe wyznaczone w etapie `S0.4` z 5 ziaren kalibracyjnych `[61, 62, 63, 64, 65]` baseline'u `B1_Flat` na `POOL05_TRAIN_100` i zamrożone liczbowo w `artifacts/s0_noga06_calibration.json` przed rozpoczęciem `S1`.

### §4.1. Werdykt `PASS` (wszystkie 3 warunki łącznie + zaliczone kontrole S0)
1. `mean(Full_HOOPS) >= 14,0%`,
2. `mean(Full_HOOPS) - mean(B_OE) >= max(+4,0 pp, 2 * sigma_seed)`,
3. `mean(Full_HOOPS) - mean(A1_Model_RSI) >= max(+3,0 pp, 2 * sigma_seed)`.

### §4.2. Werdykt `ŚMIERĆ` (po spełnieniu warunku uczciwej próby §5 — wystarczy jeden warunek)
- `mean(Full_HOOPS) < 10,0%`, **LUB**
- `(mean(Full_HOOPS) - mean(B_OE) < +2,0 pp)` **ORAZ** `(mean(Full_HOOPS) - mean(A1_Model_RSI) < +1,5 pp)`, **LUB**
- regresja dwustronna: `mean(Full_HOOPS) < mean(B_OE) - max(1,0 pp, sigma_seed)`.

### §4.3. Werdykt `NIEROZSTRZYGNIĘTE`
- wynik w strefie szarej pomiędzy `ŚMIERĆ` a `PASS`, **LUB**
- nieprzejście bramki uczciwej próby §5 w ramach budżetu `S1..S5` (w takim przypadku bieg `--confirm` na `EXAM05_DISJOINT_100` nie jest uruchamiany).

---

## §5. Warunek uczciwej próby (twarda blokada `--confirm` w `judges/judge_06_hoops.py`)

Tryb `--confirm` w `judges/judge_06_hoops.py` odmawia uruchomienia (przed jakimkolwiek odczytem `EXAM05_DISJOINT_100`), jeżeli nie są spełnione łącznie wszystkie warunki:
1. Zaliczone i podpisane `S0` (`artifacts/s0_noga06_calibration.json` + nienaruszony `judges/FROZEN_MANIFEST_06.json` i `judges/FROZEN_MANIFEST.json`, `0` naruszeń strażników AST).
2. Co najmniej **`2` czyste, zapisane artefakty** ewaluacji na **`DEV06_CALIB_30`** na ziarnach deweloperskich **`[61, 62]`**, w których na każdym ziarnie:
   - `B_OE >= 6,7%` (`>= 2/30`) i `B_OE` wytwarza niezdegenerowane ślady dla wszystkich `4` rodzin form kontrolnych `S_0` (`fixpoint_node`, `carrier_map_node`, `peel_map_node`, `grow_step_masked` + `STATE_NODE`),
   - `Full_HOOPS >= 16,7%` (`>= 5/30`),
   - `Full_HOOPS - B_OE >= +6,7 pp` (`>= +2/30` zadań),
   - w wyuczonym `H_3` działają **`>= 3`** promowane taktyki używające form kontrolnych `S_0` (każda z `>= 3` identyfikatorami śladów pochodzenia z `POOL05_TRAIN_100` i dodatnim bilansem Gödla-MDL).
3. Jawna flaga potwierdzenia `--i-acknowledge-single-shot-exam05` oraz brak istniejącego artefaktu `artifacts/s1_noga06_results.json`.

---

## §6. Kontrole `S0` i formalna bramka Gödla-MDL

- **S0.1 (Strażnik AST i czystości `H_0` — `tests/test_hoops_06_guards.py`)**:
  - Skaner AST całego pakietu `inventor/oie/` ze śledzeniem głębokości konstruktorów `SkillIR` przez zmienne lokalne (propagacja `var_depths` po `ast.Name`, dopuszczalna głębokość literalnego konstruktora `<= 1`);
  - Testy jednostkowe skanera wykrywające zarówno bezpośrednie zagnieżdżenie `f(g(x))`, jak i rozbicie przez zmienne `a = g(x); b = f(a)`;
  - Strażnik pustego `|H_0| == 0` w kodzie Pythona oraz walidator schematu artefaktu taktyk `H_t` (`>= 3` identyfikatory śladów z `POOL05_TRAIN_100` i jawny bilans bitowy Gödla-MDL);
  - Odtworzenie wyniku `B1_Flat` na `DEV_CALIB_20` (`1/20 = 5,00%`, tolerancja `0`) oraz punkt odniesienia `B1_Flat` na `DEV06_CALIB_30`.
- **S0.2 (Kontrola pozytywna bramki Gödla-MDL)**:
  - Syntetyczna mini-pula `6` zadań: promocja taktyki wymaga `0` utraconych rozwiązań na walidacji oraz $\sum_{i \in S} \log_2(\text{ops}_{\text{przed},i} / \text{ops}_{\text{po},i}) > \text{MDL}(h)$ na $\ge 3$ zadaniach i daje `>= 2×` redukcję operacji.
- **S0.3 (Kontrola negatywna i rollback)**:
  - Przy losowej permutacji par `(X, Y)` lub wstrzykniętej regresji `1` zadania walidacyjnego bramka promuje dokładnie `0` taktyk i wykonuje automatyczny `rollback`;
  - `CausalMDLGuard` odrzuca konstruktywny memorizer tablicowy.
- **S0.4 (Kalibracja szumu `sigma_seed`)**:
  - 5-ziarnowy pomiar `B1_Flat` na `POOL05_TRAIN_100` dla ziaren `[61, 62, 63, 64, 65]`, wyznaczenie `sigma_seed` (w pp) oraz zamrożenie dokładnych progów liczbowych `max(+4,0 pp, 2 * sigma_seed)`, `max(+3,0 pp, 2 * sigma_seed)` i `max(1,0 pp, sigma_seed)` w `artifacts/s0_noga06_calibration.json`.

---

## §7. Zamrożone stopnie swobody

- **Ziarna kalibracyjne S0**: `[61, 62, 63, 64, 65]`
- **Ziarna deweloperskie S1..S5 (`DEV06_CALIB_30`)**: `[61, 62]`
- **Ziarna konfirmacyjne (`EXAM05_DISJOINT_100`)**: `[601, 602, 603, 604, 605]`
- **Liczba rund Fazy I**: `R = 3` (`D_t -> H_{t+1} -> M_{t+1}`) z automatycznym rollbackiem na walidacji `val_20` (`20` zadań z `POOL05_TRAIN_100`).
- **Ziarno generatora podziałów `DEV06_CALIB_30` i `POOL05_80_20`**: `seed = 202606`.

---

## §8. Budżet obliczeniowy i punkty `STOP`

- **Budżet iteracji**: etap `S0` + maksymalnie **`5` iteracji metody (`S1..S5`)**.
- **Limity czasu i operacji**:
  - Faza I: `<= 25 min / ziarno` na 1 wątku CPU;
  - Faza II: `<= 200 000` `primitive_batch_ops` / zadanie oraz średnio `<= 3,0 s / zadanie` na 1 wątku CPU.
- **Obowiązkowe punkty `STOP`**:
  1. **STOP po `S0`** (zamrożenie przyrządów, progów i kalibracji `B1_Flat`, przed napisaniem kodu `S1`).
  2. **STOP przy potrzebie aneksu** (jakakolwiek zmiana progów, podziałów lub zamrożonych plików wymaga ratyfikacji `ANEKS_06_HOOPS-*`).
  3. **STOP po spełnieniu bramki `DEV06_CALIB_30` przed `--confirm`** (wymagana osobna pisemna autoryzacja użytkownika po niezależnym audycie kodu `S1..S5`).
  4. **STOP po `S5` / po odczycie werdyktu**.

---

## §9. Predykcje (zamrożone przed `S0` w `KSIEGA_PREDYKCJI.md`)

- **`P(PASS) = 0,42`**
- **Oczekiwane przedziały na `EXAM05_DISJOINT_100` (`[601..605]`)**:
  - `B_OE`: `8%–11%`,
  - `A1_Model_RSI`: `10%–13%`,
  - `A2_Harness_RSI`: `13%–16%`,
  - `Full_HOOPS`: `14%–18%`.
- Wynik (w tym wynik negatywny `ŚMIERĆ` lub `NIEROZSTRZYGNIĘTE`) trafia bezwzględnie do `KSIEGA_TWIERDZEN.md` jako wpis **`TW-21`**.

---

## §10. Reguła aneksów i sekcja przekazania (strefy na `S1..S5`)

Każda zmiana po zamrożeniu `S0` dotycząca podziałów, progów, bramki Gödla-MDL lub sędziego wymaga pisemnego aneksu `docs/legs/ANEKS_06_HOOPS-*.md` ratyfikowanego przed uruchomieniem `--confirm` przy `exam05_runs_executed = 0`.

| Strefa | Pliki / katalogi | Uprawnienia w `S1..S5` |
|---|---|---|
| **STREFA NIETYKALNA (ZAMROŻONA W S0)** | `judges/*` (w tym `judge_05_oie.py`, `judge_06_hoops.py`, `FROZEN_MANIFEST.json`, `FROZEN_MANIFEST_06.json`, `_arc_agi_1_frozen_220.bin`, `_arc_agi_1_oie05_frozen_200.bin`, `_arc_agi_1_hoops06_dev30.bin`, `hoops06_splits.json`, `oie05_s0_calibration.json`), `artifacts/s0_noga06_calibration.json`, `tests/test_oie_guards.py`, `tests/test_hoops_06_guards.py`, `inventor/oie/{contract.py, substrate.py, baselines.py}`, zamknięte raporty i artefakty `NOGA_01..NOGA_05`. | **BEZWZGLĘDNY ZAKAZ MODYFIKACJI** (weryfikowane sumami SHA-256). |
| **STREFA SWOBODNA (WYŁĄCZNIE W `S1..S5`, ZAKAZANA W `S0`)** | Nowe moduły metody `H-OOPS` w `inventor/oie/` (np. `oe_kernel.py`, `tactic_ir.py`, `hoops.py`, rozszerzenia `solver.py`/`combinators.py` przy zachowaniu kompatybilności wstecznej `B1_Flat` oraz `0` naruszeń wszystkich strażników AST z `test_oie_guards.py` i `test_hoops_06_guards.py`), nowe testy `tests/test_s1_noga06_hoops.py`, dziennik `docs/legs/DZIENNIK_06_HOOPS.md`. | Pełna swoboda rozwoju w ramach `<= 5` iteracji `S1..S5`, pod rygorem `|H_0| == 0`, głębokości konstruktora `<= 1` i `exam05_runs_executed = 0`. |
