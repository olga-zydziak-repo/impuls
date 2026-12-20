# PRE_01_HRA — Kontrakt badawczy nogi `NOGA_01_HRA`

- **Wersja**: `v1.0 — RATYFIKOWANY 2026-12-20`
- **Noga**: `NOGA_01_HRA`
- **Status przyrządu**: etap `S0` (budowa i zamrożenie Sędziego przed kodem w `inventor/`)
- **Środowisko**: czysta biblioteka standardowa Pythona `>=3.12` (`dependencies = []`), zamrożona fizyka `sim/grid.py` (`PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal")`, `steps = 128`)

---

## 1. Teza i zakres

W mikroświecie `Impuls` (reguła aktywacji `exactly_one` na siatce ortogonalnej) agent `Inventor-HRA`, startujący z pustą biblioteką i bez ręcznych szablonów reguł, wyposażony w boczny zmysł ciekawości (audyt ukrytej pojemności stanowej Hankela oraz ekstrakcję nieliniowych anomalii rezydualnych $r(t)$), podczas 4 prostych zadań liniowych Fazy I odkrywa wielobitową pamięć pętlową oraz nieliniową bramkę `INHIBIT`, a następnie w Fazie II rozwiązuje istotnie więcej spośród 12 zadań konstrukcyjnych za barierą liniową niż baseline'y w tym samym budżecie wywołań symulatora.

**Poza zakresem tego kontraktu (odłożone do `Parking`):**
- rekurencyjne samodoskonalenie operatorów szukania i polityk (`NOGA_02_RSI`),
- grafowe sieci neuronowe i `torch>=2.2` (`GNN_R5`),
- transfer fizyki między różnymi regułami (`transfer_fizyki_R6`),
- otwarta eksploracja oparta na empowerment (`wolna_zabawa_empowerment`).

## 2. Pomiar i Sędzia

- Jedynym źródłem oceny jest zamrożony moduł `judges/noga01_hra_judge.py`, którego integralność chroni manifest sum SHA-256 `judges/FROZEN_MANIFEST.json` weryfikowany przez `judges/integrity.py`.
- Podczas rozwiązywania każdego zadania agent otrzymuje wyłącznie publiczny uchwyt `TaskHandle` zawierający wymiary planszy (`width`, `height`), współrzędne portów (`inputs`, `outputs`), zbiór przypadków jawnych `public_cases` oraz publiczny ewaluator `check_case_set(...)`, a także instancję `BudgetedSimulator` z twardym limitem wywołań symulatora (`BudgetExceededError` po przekroczeniu):
  - **Faza I (4 zadania rozruchowe `W1_clock6`, `W2_clock8`, `W3_clock12`, `W4_dual_echo`)**: `max_sim_calls = 3 000` na zadanie.
  - **Faza II (12 zadań egzaminacyjnych `E1_1..E1_4`, `E2_1..E2_4`, `E3_1..E3_4`)**: `max_sim_calls = 6 000` na zadanie.
- Wszystkie próby ciekawości, testy pojemności Hankela, pomiary anomalii rezydualnych oraz budowa opisów części w `Inventor-HRA` rozliczane są z tego samego licznika `max_sim_calls`.
- Agent nie może używać flagi `disabled` w konstruowanych obwodach (egzekwowane przez `BudgetedSimulator` oraz `submit`).
- Po wywołaniu `submit(task_id, circuit)` Sędzia ocenia obwód binarnie: **`1`**, gdy obwód przechodzi wszystkie próby z ukrytego zbioru `hidden_cases` (oraz `public_cases`) ze wspólnym stałym opóźnieniem $\Delta$ w dozwolonym zakresie, oraz **`0`** w przypadku jakiegokolwiek błędu.

## 3. Baseline'y (parytet budżetu i operatorów w S1)

Wszystkie metody porównywane w S1 korzystają z dokładnie tego samego budżetu `max_sim_calls`, identycznych uchwytów `TaskHandle` oraz wspólnego bazowego operatora mutacji grafu:

1. **`B0_ScratchSearch`**: ten sam silnik przeszukiwania grafu startujący w każdym zadaniu z pustą biblioteką ($\mathcal{L} = \emptyset$).
2. **`B1_RawTraceLib`**: te same podukłady zachowane po Fazie I, lecz zapisane wyłącznie jako surowe podgrafy ze śladami wejścia/wyjścia i predyktorem splotu liniowego nad GF(2) — bez audytu pojemności Hankela (egzaptacji) i bez ekstrakcji nieliniowych bramek z reziduum $r(t)$.

## 4. Progi dwustronne (na 5 zamrożonych ziarnach konfirmacyjnych `[101, 102, 103, 104, 105]`)

Główną metryką jest średni odsetek zaliczonych zadań Fazy II (12 zadań egzaminacyjnych, w punktach procentowych) uśredniony po 5 zamrożonych ziarnach konfirmacyjnych `[101, 102, 103, 104, 105]`:

- **`PASS` (oba warunki łącznie):**
  1. Średni wynik `Inventor-HRA` w Fazie II przewyższa zarówno `B0_ScratchSearch`, jak i `B1_RawTraceLib` o co najmniej:
     $$\text{PASS\_margin\_pp} = \max\left(25.0\text{ pp},\; 2 \cdot \text{SD}_{\text{calibration}}\right)$$
     gdzie $\text{SD}_{\text{calibration}}$ (w punktach procentowych) jest odchyleniem standardowym między ziarnami wyznaczonym podczas kalibracji S0 (oraz kontrolowanym na sparowanych różnicach po ziarnach w S1), **oraz**
  2. W Fazie I agent autonomicznie zapisuje w swojej bibliotece zarówno wielobitowy rejestr pamięci (zweryfikowana pojemność $\ge 6$ bitów odkryta z zadania zegarowego), jak i nieliniowy operator typu `INHIBIT` ($a \land \neg b$) w co najmniej **`4 z 5`** ziaren konfirmacyjnych.
- **`ŚMIERĆ`:** po spełnieniu warunku uczciwej próby przewaga średniego wyniku `Inventor-HRA` nad $\max(\text{B0\_ScratchSearch}, \text{B1\_RawTraceLib})$ wynosi **`< 12.5 pp`**.
- **Strefa szara (`[12.5 pp, max(25.0 pp, 2 * SD_calibration))`):** werdykt **`NIEROZSTRZYGNIĘTE`**; dopuszcza się maksymalnie jeden datowany aneks zwiększający wyłącznie budżet `max_sim_calls` w Fazie II bez modyfikacji zadań, `hidden_cases` ani definicji Sędziego.
- **Pogorszenie:** każdy wynik `Inventor-HRA` niższy od `B0_ScratchSearch` lub `B1_RawTraceLib` musi zostać zaraportowany wprost jako degradacja metody.

## 5. Warunek uczciwej próby

1. **Etap S0 (przyrząd):** przejście kontroli pozytywnej `OracleWitness` (`4/4` w Fazie I, `12/12` w Fazie II), kontroli negatywnych `EmptyCircuit` (`0/4`, `0/12`) i `LinearCeiling` (`0/12` w Fazie II oraz `0` dla fałszywego układu kasującego pętlę w `E3_2_non_destructive_mute_mem8`), pełna spójność `judges/FROZEN_MANIFEST.json` oraz przejście strażnika AST izolacji pakietu `inventor/`.
2. **Etap S1 (diagnostyka przed konfirmacją):** pozytywna diagnostyka działania silników `B0`, `B1` i `Inventor-HRA` wyłącznie na zbiorach deweloperskich/jawnych przed jednorazowym uruchomieniem biegu konfirmacyjnego na ziarnach `[101, 102, 103, 104, 105]`.

## 6. Kontrole i ablacje

- **Kontrole S0 (zamrożone w `judges/`):**
  - pozytywna: `OracleWitness` (`judges/_oracle_witnesses.py`, niedostępna dla `inventor/` — egzekwowane testem AST),
  - negatywne: `EmptyCircuit`, `LinearCeiling` (układy o stopniu wejściowym $\le 2$, w tym czyste pętle 6/8/12) oraz fałszywe kasowanie wewnątrz pętli dla `E3_2`.
- **Ablacje S1 (obowiązkowe w raporcie S1):**
  - `Abl_NoExapt`: wyłączony audyt pojemności stanowej Hankela,
  - `Abl_NoResidual`: wyłączona ekstrakcja nieliniowych bramek z reziduum $r(t)$.

## 7. Zamrożone stopnie swobody

- Ziarna konfirmacyjne: `[101, 102, 103, 104, 105]`.
- Horyzont symulacji: `steps = 128`.
- Fizyka: `PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal")`, brak `disabled`.
- Reguła oceny: binarna `0/1` na pełnym zbiorze `hidden_cases` (przy wspólnym opóźnieniu $\Delta$).
- Budżet: `3 000` wywołań symulatora/zadanie w Fazie I, `6 000` wywołań symulatora/zadanie w Fazie II.

## 8. Budżet i punkty STOP

- **Obowiązkowy `STOP` po S0:** po zbudowaniu, skalibrowaniu i zamrożeniu `judges/` (bez pisania kodu w `inventor/`).
- **Obowiązkowy `STOP` awaryjny:** przy wykryciu naruszenia integralności `judges/FROZEN_MANIFEST.json`, próbie obejścia izolacji lub konieczności wystawienia aneksu.
- **Obowiązkowy `STOP` po S1:** po zakończeniu biegu konfirmacyjnego i zapisaniu raportu wraz z artefaktami.

## 9. Predykcje

Predykcje `P(PASS)` oraz oczekiwane przedziały wyników dla `B0_ScratchSearch`, `B1_RawTraceLib`, `Inventor-HRA` i ablacji zostaną wpisane do `KSIEGA_PREDYKCJI.md` **po** odbiorze raportu `docs/legs/RAPORT_S0_NOGA01.md` i **przed** uruchomieniem jakichkolwiek przebiegów konfirmacyjnych S1.

## 10. Zasada zmian

Wszelkie modyfikacje niniejszego kontraktu po ratyfikacji mogą nastąpić wyłącznie poprzez datowany dokument aneksu `docs/legs/ANEKS_01_HRA-n.md`, ratyfikowany przez użytkownika przed zapoznaniem się z wynikami konfirmacyjnymi, których zmiana dotyczy. Pliki objęte `judges/FROZEN_MANIFEST.json` pozostają nietykalne w trakcie trwania S1.
