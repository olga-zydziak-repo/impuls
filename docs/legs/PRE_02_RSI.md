# PRE_02_RSI — Kontrakt badawczy nogi `NOGA_02_RSI`

- **Wersja**: `v1.0 — RATYFIKOWANY 2026-12-21`
- **Noga**: `NOGA_02_RSI`
- **Status przyrządu**: etap `S0` (budowa, weryfikacja i zamrożenie Sędziego `NOGA_02_RSI` przed kodem w `inventor/rsi/`)
- **Środowisko**: czysta biblioteka standardowa Pythona `>=3.12` (`dependencies = []`), zamrożona fizyka `sim/grid.py` (`PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal")`, `steps = 128`)

---

## 1. Teza i zakres

W mikroświecie `Impuls` agent `Inventor_RSI` startujący wyłącznie z prymitywnymi operatorami mutacji grafu (bez ręcznej sondy 3-ścieżkowej, bez predefiniowanych gniazd `composer.py`/`router.py` i bez darmowej wyroczni symbolicznej) w trakcie 2 rund Fazy I (`ROUND_IA`: 4 zadania elementarne, `ROUND_IB`: 4 zadania pośrednie) samodoskonali swój warsztat szukania na dwóch poziomach:

- **(a) Poziom operatorów grafowych i biblioteki motywów**: wycina przez minimalizację przyczynową powtarzalne motywy podgrafów z rozwiązanych obwodów, kompiluje je w relokowalne makro-operatory `SpliceMotifOp` (w tym operatory 2. rzędu budowane w `ROUND_IB` na bazie motywów z `ROUND_IA`) i przycina operatory o niskim zysku na wywołanie symulatora;
- **(b) Poziom polityki szukania i diagnostyki**: ewoluuje heurystykę oceny częściowych obwodów (bezpieczne drzewa cech AST / wagi bandyty na `OperatorRegistry`) oraz kolejność diagnostycznych prób `probe_case` / `evaluate_public(case_order=...)`.

Dzięki dwupoziomowej pętli samodoskonalenia `Inventor_RSI` na zamrożonym 12-zadaniowym egzaminie Fazy II pokonuje zarówno prymitywne szukanie `B0_PrimitiveSearch`, jak i pasywny worek podgrafów `B1_StaticBagSubgraphs` w identycznym budżecie wywołań symulatora.

**Poza zakresem tego kontraktu (odłożone do `Parking` w `KATALOG_NOG.md`):**
- otwarta eksploracja oparta na empowerment / motywacji wewnętrznej (`wolna_zabawa_empowerment`),
- grafowe sieci neuronowe i `torch>=2.2` (`GNN_R5`),
- transfer fizyki między różnymi regułami aktywacji (`transfer_fizyki_R6`),
- modyfikacje istniejących plików `NOGA_01_HRA` w `judges/` lub `inventor/`.

---

## 2. Pomiar i Sędzia

- Jedynym źródłem oceny jest zamrożony moduł `judges/noga02_rsi_judge.py`, chroniony wraz z `judges/_oracle_witnesses_02.py` i `judges/s0_calibration_02.py` w manifeście sum SHA-256 `judges/FROZEN_MANIFEST.json` (przy 100% zachowaniu nienaruszonych sum SHA-256 pięciu plików z `NOGA_01_HRA`).
- Podczas rozwiązywania zadania agent otrzymuje wyłącznie obiekt `RsiTaskHandle` zawierający: `task_id`, `phase` (`"PHASE1_DEV_LADDER"` albo `"PHASE2_EXAM"`), `round_name` (`"ROUND_IA"`, `"ROUND_IB"`, `"PHASE2_EXAM"`), wymiary planszy (`width`, `height`), anonimowe współrzędne portów wejściowych `P0..P2` i wyjściowych `Q0..Q1`, limit `max_sim_calls`, `steps = 128` oraz krotkę 6 wejściowych przebiegów jawnych `public_inputs`.
- **`RsiTaskHandle` NIE UDOSTĘPNIA** metody `check_case_set`, pól `_port_specs`, `family`, `description` ani zbioru `hidden`.
- Każda ocena kandydata odbywa się wyłącznie przez płatny `RsiBudgetedSimulator` z twardym limitem `max_sim_calls` (`BudgetExceededError` po przekroczeniu):
  - `simulate(circuit, input_signals, record_frames=False) -> SimulationResult` (koszt: `1` `sim_call`),
  - `probe_case(circuit, case_index: int) -> tuple[SimulationResult, bool, float, dict[str, tuple[int, ...]]]` (koszt: `1` `sim_call`; uruchamia `public_inputs[case_index]` i zwraca wynik symulacji, flagę istnienia $\Delta$ z zerowym błędem na tym przypadku, najlepszą dokładność bitową oraz słownik dopuszczalnych opóźnień `viable_deltas` dla każdego portu wyjściowego),
  - `evaluate_public(circuit, case_order: Sequence[int] | None = None, early_stop: bool = True) -> tuple[bool, float, dict[str, Any]]` (uruchamia wszystkie 6 przypadków jawnych w zadanej przez agenta kolejności `case_order`, przerywając przy `early_stop=True` natychmiast po pierwszym przypadku, po którym zbiór wspólnych `viable_deltas` staje się pusty; każdy uruchomiony przypadek kosztuje `1` `sim_call`).
- **Twarde budżety symulacji**:
  - **Faza I (`ROUND_IA`: 4 zadania + `ROUND_IB`: 4 zadania)**: `max_sim_calls = 4 000` na zadanie. Wszystkie kroki minimalizacji przyczynowej, weryfikacji wyciętych motywów oraz ewolucji heurystyki i kolejności sond w trakcie zadania płacą z tego samego licznika `max_sim_calls`.
  - **Faza II (`PHASE2_EXAM`: 12 zadań w rodzinach `R1`, `R2`, `R3`)**: `max_sim_calls = 8 000` na zadanie.
- Agent nie może używać komórek `disabled` (egzekwowane w `RsiBudgetedSimulator` i `submit`).
- Końcowa ocena `submit(task_id, circuit, sim_calls_used=...)` jest ściśle binarna: **`1`** wyłącznie przy pełnej zgodności na wszystkich przypadkach `public` oraz `hidden` ze wspólnym stałym opóźnieniem $\Delta$ dla każdego portu wyjściowego i nieprzekroczonym budżecie, oraz **`0`** w przypadku jakiegokolwiek błędu.

**Zamrożony wykaz 20 zadań (`steps = 128`, porty anonimowe `P0..P2` / `Q0..Q1`):**

- `ROUND_IA` (`4 000` wywołań/zadanie): `IA_1_clock6` (`9×7`), `IA_2_inhibit_basic` (`9×7`), `IA_3_pulse_edge` (`9×7`), `IA_4_clock8` (`10×7`).
- `ROUND_IB` (`4 000` wywołań/zadanie): `IB_1_and_gate` (`11×8`), `IB_2_or_gate` (`11×8`), `IB_3_mem6_reset` (`12×8`), `IB_4_sr_clock6_latch` (`12×8`).
- `PHASE2_EXAM` (`8 000` wywołań/zadanie):
  - Rodzina `R1` (logika kombinacyjna): `R1_1_demux_1to2` (`12×8`), `R1_2_mux_2to1` (`14×9`), `R1_3_gated_xor` (`13×9`), `R1_4_half_adder` (`13×9`).
  - Rodzina `R2` (pamięć, zatrzask i bramkowanie stanu): `R2_1_mem8_reset_shifted` (`13×8`), `R2_2_sr_oscillator_latch8` (`13×8`), `R2_3_non_destructive_mute_mem6` (`13×8`), `R2_4_masked_mem8_with_reset` (`14×9`).
  - Rodzina `R3` (wielopętlowa interferencja, sekwencje czasowe i przełączanie): `R3_1_dual_loop_6_8_mute` (`14×9`), `R3_2_serial_lock_101` (`13×9`), `R3_3_pulse_width_2_filter` (`13×9`), `R3_4_switched_mem8_demux` (`14×9`).

---

## 3. Baseline'y i krzywa pokoleniowa (pełny parytet budżetu i operatorów startowych w S1)

Wszystkie metody porównywane w etapie S1 startują z dokładnie tego samego zestawu prymitywnych operatorów mutacji grafu, identycznej heurystyki startowej, pustej biblioteki motywów oraz tych samych budżetów `max_sim_calls`:

1. **`B0_PrimitiveSearch` (`Gen0`)**: zamrożone prymitywne operatory grafowe, stała heurystyka startowa, pusta biblioteka motywów (bez uczenia w Fazie I).
2. **`B1_StaticBagSubgraphs` (kontrola przeciwko pozornemu RSI)**: rozwiązuje Fazę I (`ROUND_IA` + `ROUND_IB`) tym samym silnikiem szukania i dokłada całe rozwiązane obwody/podgrafy jako surowe operatory wklejania ze stałymi, jednostajnymi wagami — **BEZ** minimalizacji przyczynowej do relokowalnych makro-operatorów pinowych (`SpliceMotifOp`), **BEZ** przycinania nieużytecznych operatorów i **BEZ** ewolucji heurystyki oceny ani kolejności prób `probe_case`.
3. **Punkty pokoleniowe `Inventor_RSI` oceniane na tym samym 12-zadaniowym egzaminie Fazy II**:
   - **`Gen0`**: stan początkowy przed Fazą I (tożsamy z `B0_PrimitiveSearch`),
   - **`Gen1`**: warsztat zamrożony bezpośrednio po zakończeniu `ROUND_IA` (po 4 zadaniach elementarnych),
   - **`Gen2`**: pełny warsztat po zakończeniu `ROUND_IA + ROUND_IB` (z makro-operatorami 2. rzędu, przyciętym rejestrem operatorów oraz wyewoluowaną heurystyką i kolejnością sond).

---

## 4. Progi dwustronne (na 5 świeżych ziarnach konfirmacyjnych `[201, 202, 203, 204, 205]`)

Główną metryką jest średni odsetek zaliczonych zadań Fazy II (12 zadań egzaminacyjnych, ocena binarna `0/1` w punktach procentowych) uśredniony po 5 zamrożonych ziarnach konfirmacyjnych `[201, 202, 203, 204, 205]`:

- **`PASS` (wszystkie 3 warunki łącznie):**
  - **(a)** średni wynik `Inventor_RSI (Gen2)` w Fazie II przewyższa `B0_PrimitiveSearch` o co najmniej:
    $$\text{PASS\_margin\_vs\_B0\_pp} = \max\left(25.0\text{ pp},\; 2 \cdot \text{SD}_{\text{calibration\_02}}\right),$$
  - **(b)** średni wynik `Inventor_RSI (Gen2)` w Fazie II przewyższa pasywny baseline `B1_StaticBagSubgraphs` o co najmniej:
    $$\max\left(16.67\text{ pp},\; 2 \cdot \text{SD}_{\text{paired\_diff\_B1}}\right)$$
    (minimum `2` pełne zadania przewagi wynikające z samej pętli RSI ponad pasywnym zapamiętywaniem podgrafów),
  - **(c)** dodatnia krzywa samodoskonalenia na egzaminie Fazy II: średni wynik spełnia ostrą nierówność **`Gen2 > Gen1 > Gen0`**, a średnia liczba wywołań symulatora na zaliczone zadanie Fazy II spada względem `B0_PrimitiveSearch`.
- **`ŚMIERĆ`:** po spełnieniu warunku uczciwej próby przewaga średniego wyniku `Inventor_RSI (Gen2)` nad `B1_StaticBagSubgraphs` wynosi **`< 8.33 pp`** (poniżej 1 zadania) **lub** przewaga nad `B0_PrimitiveSearch` wynosi **`< 12.5 pp`**.
- **Strefa szara:** wynik pomiędzy progami `ŚMIERĆ` a `PASS` → werdykt **`NIEROZSTRZYGNIĘTE`**; dopuszcza się maksymalnie jeden datowany aneks zwiększający wyłącznie budżet `max_sim_calls` Fazy II bez jakiejkolwiek modyfikacji Sędziego ani zbiorów zadań.
- **Pogorszenie:** wynik `Gen2 < B1_StaticBagSubgraphs` lub `Gen2 < Gen1` jest raportowany wprost jako degradacja pętli RSI (np. zatrucie biblioteki operatorów / problem użyteczności).

---

## 5. Warunek uczciwej próby

1. **Etap S0 (przyrząd pomiarowy)**:
   - pozytywna kontrola `OracleWitness02` uzyskuje `8/8` w Fazie I (`4/4` `ROUND_IA`, `4/4` `ROUND_IB`) oraz `12/12` w Fazie II;
   - negatywne kontrole: `EmptyCircuit` `0/8` i `0/12`, `LinearCeiling` `0/12` w Fazie II (w tym podwójna pętla `6+8` bez nieliniowego węzła wyciszenia na `R3_1`), oraz `FakeDestructiveMuteR2_3` `0/1` na `R2_3_non_destructive_mute_mem6`;
   - pełna zgodność `judges/FROZEN_MANIFEST.json` (`verify_frozen_judges() == (True, [])`) oraz 100% zachowanie sum SHA-256 pięciu plików z `NOGA_01_HRA`;
   - przejście strażnika AST dla przyszłego pakietu `inventor/rsi/` blokującego importy `_oracle_witnesses`, `s0_calibration`, `simulate_bitboard`, `simulate_reference`, starych modułów z ręcznym rusztowaniem (`inventor.composer`, `inventor.router`, `inventor.hra_discovery`), dostęp do prywatnych pól (`_hidden`, `_PRIVATE_SPECS`, `_private_eval_fn`, `_port_specs`) oraz bezpośrednie wywołania `.simulate(` poza adapterem `RsiBudgetedSimulator`.
2. **Etap S1 (diagnostyka przed konfirmacją)**:
   - wszystkie przebiegi strojenia i diagnostyki silnika `inventor/rsi/` odbywają się wyłącznie na ziarnach deweloperskich (spoza `[201..205]`), przed jednorazowym uruchomieniem biegu konfirmacyjnego na `[201, 202, 203, 204, 205]`.

---

## 6. Kontrole i ablacje

- **Zamrożone kontrole S0 (`judges/s0_calibration_02.py`):**
  - `OracleWitness02` (`judges/_oracle_witnesses_02.py`, zablokowane dla `inventor/`),
  - `EmptyCircuit`,
  - `LinearCeiling` (układy o stopniu wejściowym każdego pola $\le 2$, w tym pojedyncze pętle `6/8/12` i podwójna pętla `6+8` bez nieliniowego węzła wyciszającego),
  - `FakeDestructiveMuteR2_3` (niszczące kasowanie wewnątrz pętli na `R2_3_non_destructive_mute_mem6`),
  - 5-ziarnowa kalibracja szumu `S0_PrimitiveGraphMutator` (`artifacts/s0_noga02_calibration.json`).
- **Obowiązkowe ablacje S1 (raportowane na tych samych 5 ziarnach `[201..205]`):**
  - `Abl_NoMacroMinimization`: wyłączona minimalizacja przyczynowa i kompilacja relokowalnych makro-operatorów `SpliceMotifOp` (z zachowaniem ewolucji heurystyki/kolejności sond i przycinania),
  - `Abl_NoHeuristicPruning`: wyłączona ewolucja heurystyki oceny (AST/bandyta), kolejności sond `probe_case` i przycinanie operatorów (z zachowaniem minimalizacji przyczynowej `SpliceMotifOp`).

---

## 7. Zamrożone stopnie swobody

- Ziarna konfirmacyjne: `[201, 202, 203, 204, 205]` (świeże, rozłączne z `[101..105]` z `NOGA_01_HRA`).
- Horyzont symulacji: `steps = 128`.
- Fizyka: `PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal")`, zakaz `disabled`.
- Anonimizacja interfejsu: porty wyłącznie `P0..P2` i `Q0..Q1`; brak `check_case_set`, `description` i `family` na `RsiTaskHandle`.
- Reguła oceny: binarna `0/1` na pełnym zbiorze `public + hidden` przy wspólnym stałym $\Delta$.
- Budżet: `4 000` wywołań/zadanie w Fazie I (`ROUND_IA`, `ROUND_IB`), `8 000` wywołań/zadanie w Fazie II (`PHASE2_EXAM`).

---

## 8. Budżet i punkty STOP

- **Obowiązkowy `STOP` po S0**: natychmiast po weryfikacji i zamrożeniu Sędziego `NOGA_02_RSI`, kalibracji S0 na `[201..205]`, eksporcie audytu i wypchnięciu commita — bez wpisywania predykcji S1 i bez tworzenia kodu w `inventor/rsi/`.
- **Obowiązkowy `STOP` awaryjny**: przy jakimkolwiek naruszeniu sum SHA-256 `judges/FROZEN_MANIFEST.json`, złamaniu strażnika AST albo potrzebie aneksu.
- **Obowiązkowy `STOP` po S1**: po zakończeniu jednorazowego biegu konfirmacyjnego S1 na ziarnach `[201..205]` oraz zapisaniu pełnego raportu i artefaktów.

---

## 9. Predykcje

Predykcje `P(PASS)` oraz przedziały oczekiwanych wyników dla `B0_PrimitiveSearch (Gen0)`, `B1_StaticBagSubgraphs`, `Inventor_RSI (Gen1, Gen2)` oraz obu ablacji zostaną wpisane do `KSIEGA_PREDYKCJI.md` **po** odbiorze raportu `docs/legs/RAPORT_S0_NOGA02.md` i **przed** uruchomieniem jakichkolwiek przebiegów konfirmacyjnych S1.

---

## 10. Zasada zmian (aneksy)

Wszelkie modyfikacje niniejszego kontraktu po ratyfikacji są dopuszczalne wyłącznie poprzez jawny, datowany dokument aneksu `docs/legs/ANEKS_02_RSI-n.md`, ratyfikowany przed zapoznaniem się z wynikami konfirmacyjnymi, których dotyczy. Pliki ujęte w `judges/FROZEN_MANIFEST.json` pozostają nietykalne w trakcie całego etapu S1.
