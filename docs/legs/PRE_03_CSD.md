# PRE_03_CSD — Kontrakt badawczy nogi `NOGA_03_CSD`

- **Wersja**: `v1.0 — RATYFIKOWANY 2026-12-24`
- **Noga**: `NOGA_03_CSD`
- **Status przyrządu**: etap `S0` (budowa, weryfikacja i zamrożenie 24-zadaniowego Sędziego `NOGA_03_CSD` przed kodem metody w `inventor/csd/`)
- **Środowisko**: czysta biblioteka standardowa Pythona `>=3.12` (`dependencies = []`), zamrożona fizyka `sim/grid.py` (`PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal")`, `steps = 128`)

---

## 1. Teza i zakres

W mikroświecie `Impuls` agent `Inventor_CSD` — bez ręcznej kanonizacji symetrii 3-wejściowej `_contract_symmetric_fork_neck`, wyposażony w płatną lokalną superoptymalizację motywów, archiwum elit indeksowane maską bitową zaliczonych przypadków jawnych $M \in \{0,1\}^6$ (`CaseCoalitionArchive`) oraz operator synchronicznej fuzji dopełniających się pół-obwodów (`FuseSubgoalElitesOp`) — na zamrożonym 16-zadaniowym egzaminie Fazy II pokonuje zarówno `B1_RSI_Gen2`, jak i najmocniejszy wariant z poprzedniej nogi `B2_StrongestNoga02_NoHeur` w identycznym budżecie symulacji, przełamując barierę złożeń wielogałęziowych (`MUX 2->1`, `MAJ3`).

**Poza zakresem tego kontraktu (odłożone do `Parking` w `KATALOG_NOG.md`):**
- otwarta eksploracja oparta na empowerment / motywacji wewnętrznej (`wolna_zabawa_empowerment`),
- wyuczony model wagowy grafów i parzystości filtrujący mutacje (`surrogate_wl_parity`),
- grafowe sieci neuronowe i `torch>=2.2` (`GNN_R5`),
- transfer fizyki między różnymi regułami aktywacji (`transfer_fizyki_R6`),
- jakiekolwiek modyfikacje zamrożonych plików `NOGA_01_HRA` i `NOGA_02_RSI` w `judges/` lub `inventor/`.

---

## 2. Pomiar i Sędzia

- Jedynym źródłem oceny jest zamrożony moduł `judges/noga03_csd_judge.py`, chroniony wraz z `judges/_oracle_witnesses_03.py` i `judges/s0_calibration_03.py` w manifeście sum SHA-256 `judges/FROZEN_MANIFEST.json` (przy 100% zachowaniu nienaruszonych sum SHA-256 wszystkich 8 wcześniejszych plików: 5 z `NOGA_01_HRA` + 3 z `NOGA_02_RSI`).
- Podczas rozwiązywania zadania agent otrzymuje wyłącznie obiekt `CsdTaskHandle` udostępniający: `task_id`, `phase`, `round_name`, wymiary planszy (`width`, `height`), anonimowe porty `P0..P2` / `Q0..Q1`, `max_sim_calls`, `steps = 128` oraz 6 surowych wejść jawnych `public_inputs`.
- **`CsdTaskHandle` NIE UDOSTĘPNIA** metody `check_case_set` ani pól `family`, `description`, `_port_specs` i `hidden`.
- Każda ocena kandydata płaci z jednego twardego licznika `CsdBudgetedSimulator` (`BudgetExceededError` po przekroczeniu):
  - `simulate(circuit, input_signals, record_frames=False) -> SimulationResult` (koszt: `1` `sim_call`),
  - `probe_case(circuit, case_index: int) -> tuple[SimulationResult, bool, float, dict[str, tuple[int, ...]]]` (koszt: `1` `sim_call`),
  - `evaluate_public(circuit, case_order: Sequence[int] | None = None, early_stop: bool = True) -> tuple[bool, float, dict[str, Any]]` (koszt: `1..6` `sim_calls`).
- **Twarde budżety symulacji**:
  - **Faza I (`ROUND_IA`: 4 zadania + `ROUND_IB`: 4 zadania)**: `max_sim_calls = 4 000` na zadanie (w tym wszystkie wywołania lokalnej superoptymalizacji i kompilacji motywów).
  - **Faza II (`PHASE2_EXAM`: 16 zadań w rodzinach `R1..R4`)**: `max_sim_calls = 8 000` na zadanie.
- Zakaz używania komórek `disabled` (egzekwowany w `CsdBudgetedSimulator` i `submit`).
- Końcowa ocena `submit(task_id, circuit, sim_calls_used=...)` jest ściśle binarna (`0/1` na pełnym zbiorze `public + hidden` przy wspólnym stałym opóźnieniu $\Delta$ dla każdego portu wyjściowego i nieprzekroczonym budżecie).

**Zamrożony wykaz 24 zadań (`steps = 128`, porty anonimowe `P0..P2` / `Q0..Q1`):**
- `ROUND_IA` (`4 000` wywołań/zadanie): `IA_1_clock6` (`9×7`), `IA_2_inhibit_basic` (`9×7`), `IA_3_pulse_edge` (`9×7`), `IA_4_clock8` (`10×7`).
- `ROUND_IB` (`4 000` wywołań/zadanie): `IB_1_and_gate` (`11×8`), `IB_2_or_gate` (`11×8`), `IB_3_mem6_reset` (`12×8`), `IB_4_sr_clock6_latch` (`12×8`).
- `PHASE2_EXAM` (`8 000` wywołań/zadanie, 16 zadań):
  - Rodzina `R1` (dziedziczona): `R1_1_demux_1to2` (`12×8`), `R1_2_mux_2to1` (`14×9`), `R1_3_gated_xor` (`13×9`), `R1_4_half_adder` (`13×9`).
  - Rodzina `R2` (dziedziczona): `R2_1_mem8_reset_shifted` (`13×8`), `R2_2_sr_oscillator_latch8` (`13×8`), `R2_3_non_destructive_mute_mem6` (`13×8`), `R2_4_masked_mem8_with_reset` (`14×9`).
  - Rodzina `R3` (dziedziczona): `R3_1_dual_loop_6_8_mute` (`14×9`), `R3_2_serial_lock_101` (`13×9`), `R3_3_pulse_width_2_filter` (`13×9`), `R3_4_switched_mem8_demux` (`14×9`).
  - Rodzina `R4_COALITION` (nowa): `R4_1_majority3_carry` (`14×9`), `R4_2_masked_mute_mem6` (`14×9`), `R4_3_burst_011_detector` (`13×9`), `R4_4_dual_muted_mem6_2out` (`14×9`).

---

## 3. Baseline'y (pełny parytet budżetu i prymitywów startowych w S1)

Wszystkie metody porównywane w etapie S1 startują z identycznych prymitywów grafowych, pustej biblioteki motywów oraz tego samego przyrządu `Noga03CsdJudge` (`4 000` / `8 000` wywołań/zadanie):

1. **`B0_PrimitiveSearch`**: prymitywne szukanie z pustą biblioteką motywów (bez uczenia w Fazie I).
2. **`B1_RSI_Gen2`**: pełna, niemodyfikowana zamknięta metoda `Inventor_RSI_Gen2` z `NOGA_02_RSI` (`inventor/rsi/`), uruchomiona w identycznym budżecie na 24-zadaniowym Sędzim `Noga03CsdJudge`.
3. **`B2_StrongestNoga02_NoHeur`**: najmocniejszy empirycznie wariant z `NOGA_02_RSI` (`Abl_NoHeuristicPruning` — stała kolejność prób bez polityki `CaseOrderPolicy` i przycinania, pełna kompilacja motywów `SpliceMotifOp` z `inventor/rsi/`).

---

## 4. Progi dwustronne (na 5 świeżych ziarnach konfirmacyjnych `[301, 302, 303, 304, 305]`)

Główną metryką jest średni odsetek zaliczonych zadań Fazy II (`16` zadań egzaminacyjnych, ocena binarna `0/1` wyrażona w punktach procentowych; 1 zadanie = `6.25 pp`) uśredniony po 5 świeżych ziarnach `[301, 302, 303, 304, 305]`:

- **`PASS` (wszystkie 3 warunki łącznie):**
  - **(a)** średni wynik `Inventor_CSD` w Fazie II (`16` zadań) przewyższa **zarówno** `B1_RSI_Gen2`, **jak i** `B2_StrongestNoga02_NoHeur` o co najmniej:
    $$\max\left(12.50\text{ pp},\; 2 \cdot \text{SD}_{\text{paired\_diff}}\right)$$
    (liczone osobno dla sparowanych różnic względem `B1_RSI_Gen2` oraz osobno względem `B2_StrongestNoga02_NoHeur`), **oraz** przewyższa `B0_PrimitiveSearch` o co najmniej:
    $$\text{PASS\_margin\_vs\_B0\_pp} = \max\left(35.00\text{ pp},\; 2 \cdot \text{SD}_{\text{calibration\_03}}\right),$$
  - **(b)** w klastrze 4 zadań wielogałęziowych `{R1_2_mux_2to1, R3_1_dual_loop_6_8_mute, R3_4_switched_mem8_demux, R4_1_majority3_carry}` (`20` prób na 5 ziarnach) `Inventor_CSD` zalicza co najmniej **`7 / 20`** prób, w tym co najmniej **`2 / 10`** łącznie na parze czystej fuzji 3-wejściowej `{R1_2_mux_2to1, R4_1_majority3_carry}`,
  - **(c)** całkowity brak `_contract_symmetric_fork_neck` w całym pakiecie `inventor/csd/` potwierdzony strażnikiem AST (`tests/test_s0_noga03_csd_judge.py::scan_csd_source_for_violations`).
- **`ŚMIERĆ`:** po spełnieniu warunku uczciwej próby przewaga średniego wyniku `Inventor_CSD` nad $\max(\text{B1\_RSI\_Gen2},\; \text{B2\_StrongestNoga02\_NoHeur})$ wynosi **`< 6.25 pp`** (poniżej 1 zadania) **lub** wynik na parze `{R1_2_mux_2to1, R4_1_majority3_carry}` wynosi **`0 / 10`**.
- **Strefa szara i degradacja:** wynik pomiędzy progami `ŚMIERĆ` a `PASS` → werdykt **`NIEROZSTRZYGNIĘTE`** (dopuszcza się maksymalnie jeden datowany aneks zwiększający wyłącznie budżet Fazy II do `16 000` bez jakiejkolwiek modyfikacji Sędziego ani zbiorów zadań); wynik `Inventor_CSD < B2_StrongestNoga02_NoHeur` raportowany jest wprost jako degradacja narzutem sondowania.

---

## 5. Warunek uczciwej próby

1. **Etap S0 (przyrząd pomiarowy)**:
   - pozytywna kontrola `OracleWitness03` uzyskuje `8/8` w Fazie I (`4/4` `ROUND_IA`, `4/4` `ROUND_IB`) oraz `16/16` w Fazie II (`4/4` `R4_COALITION`);
   - kontrole negatywne: `EmptyCircuit` `0/8` i `0/16`, `LinearCeiling` `0/16` w Fazie II (dla wszystkich układów o stopniu wejściowym $\le 2$, w tym pojedyncze wejścia, 2- i 3-wejściowe `XOR` na `R1_2` i `R4_1`, pojedyncze pętle `6/8/12`, podwójna pętla `6+8` bez nieliniowego wyciszenia na `R3_1`, liniowe kaskady ech na `R3_2`, `R3_3`, `R4_3`) oraz trzy kontrole fałszywego niszczącego wyciszenia w pętli: `FakeDestructiveMuteR2_3` `0/1`, `FakeDestructiveMuteR4_2` `0/1`, `FakeDestructiveMuteR4_4` `0/1`;
   - pełna weryfikacja `judges/FROZEN_MANIFEST.json` (`verify_frozen_judges() == (True, [])`) przy zachowaniu 100% nienaruszonych sum SHA-256 wszystkich 8 plików z `NOGA_01_HRA` i `NOGA_02_RSI`;
   - strażnik AST dla przyszłego pakietu `inventor/csd/` blokujący `_oracle_witnesses*`, `s0_calibration*`, `simulate_bitboard`, `simulate_reference`, `inventor.composer`, `inventor.router`, `inventor.hra_discovery`, prywatne atrybuty Sędziego (`_hidden`, `_PRIVATE_SPECS`, `_private_eval_fn`, `_port_specs`), bezpośrednie `.simulate(` poza adapterem oraz jakikolwiek import, definicję, atrybut, wywołanie lub literał `_contract_symmetric_fork_neck`.
2. **Etap S1 (dyscyplina przed konfirmacją)**:
   - całe strojenie i diagnostyka silnika `inventor/csd/` odbywają się wyłącznie na ziarnach deweloperskich **`29, 31`** (spoza `[301..305]`), przed jednorazowym uruchomieniem biegu konfirmacyjnego na `[301, 302, 303, 304, 305]`.

---

## 6. Kontrole i ablacje

- **Zamrożone kontrole S0 (`judges/s0_calibration_03.py`):**
  - `OracleWitness03` (`judges/_oracle_witnesses_03.py`, zablokowane dla `inventor/`),
  - `EmptyCircuit`,
  - `LinearCeiling` (układy o stopniu wejściowym każdego pola $\le 2$ na wszystkich 16 zadaniach Fazy II),
  - `FakeDestructiveMuteR2_3`, `FakeDestructiveMuteR4_2`, `FakeDestructiveMuteR4_4`,
  - 5-ziarnowa kalibracja szumu `S0_PrimitiveGraphMutator` na `[301..305]` (`artifacts/s0_noga03_calibration.json`).
- **Obowiązkowe ablacje S1 (raportowane na tych samych 5 ziarnach `[301..305]`):**
  - `Abl_NoBranchFusion`: wyłączony operator synchronicznej fuzji dopełniających się pół-obwodów `FuseSubgoalElitesOp` (przy zachowaniu archiwum koalicyjnego `CaseCoalitionArchive` i płatnej superoptymalizacji motywów),
  - `Abl_NoCoalitionArchive`: wyłączone archiwum elit indeksowane maską bitową przypadków jawnych `CaseCoalitionArchive` (powrót do globalnego rankingu skalarnego, przy zachowaniu płatnej superoptymalizacji motywów).

---

## 7. Zamrożone stopnie swobody

- Ziarna konfirmacyjne: `[301, 302, 303, 304, 305]` (świeże, rozłączne z `[101..105]` i `[201..205]`).
- Ziarna deweloperskie do strojenia S1: wyłącznie `29, 31`.
- Horyzont symulacji: `steps = 128`.
- Fizyka: `PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal")`, zakaz `disabled`.
- Anonimizacja interfejsu: porty wyłącznie `P0..P2` i `Q0..Q1`; brak `check_case_set`, `family`, `description`, `_port_specs` i `hidden` na `CsdTaskHandle`.
- Reguła oceny: binarna `0/1` na pełnym zbiorze `public + hidden` przy wspólnym stałym $\Delta$.
- Budżet: `4 000` wywołań/zadanie w Fazie I (`ROUND_IA`, `ROUND_IB`), `8 000` wywołań/zadanie w Fazie II (`PHASE2_EXAM`).

---

## 8. Budżet i punkty STOP

- **Obowiązkowy `STOP` po S0**: natychmiast po weryfikacji i zamrożeniu 24-zadaniowego Sędziego `NOGA_03_CSD`, kalibracji S0 na `[301..305]`, wypchnięciu commita i eksporcie audytu — bez dopisywania predykcji S1 do `KSIEGA_PREDYKCJI.md` i bez tworzenia pakietu `inventor/csd/`.
- **Obowiązkowy `STOP` awaryjny**: przy jakimkolwiek naruszeniu sum SHA-256 `judges/FROZEN_MANIFEST.json`, złamaniu strażnika AST (w tym pojawieniu się `_contract_symmetric_fork_neck` w `inventor/csd/`) albo potrzebie aneksu.
- **Obowiązkowy `STOP` po S1**: po jednorazowym biegu konfirmacyjnym na `[301..305]` i zapisaniu pełnego raportu oraz artefaktów.

---

## 9. Predykcje

Predykcje `P(PASS)` oraz przedziały oczekiwanych wyników dla `B0_PrimitiveSearch`, `B1_RSI_Gen2`, `B2_StrongestNoga02_NoHeur`, `Inventor_CSD` oraz obu ablacji (`Abl_NoBranchFusion`, `Abl_NoCoalitionArchive`) zostaną wpisane do `KSIEGA_PREDYKCJI.md` **dopiero po** odbiorze raportu `docs/legs/RAPORT_S0_NOGA03.md` i **przed** uruchomieniem jakichkolwiek przebiegów konfirmacyjnych S1.

---

## 10. Zasada zmian (aneksy)

Wszelkie modyfikacje niniejszego kontraktu po ratyfikacji są dopuszczalne wyłącznie poprzez jawny, datowany dokument aneksu `docs/legs/ANEKS_03_CSD-n.md`, ratyfikowany przed zapoznaniem się z wynikami konfirmacyjnymi, których dotyczy. Pliki ujęte w `judges/FROZEN_MANIFEST.json` pozostają nietykalne w trakcie całego etapu S1.
