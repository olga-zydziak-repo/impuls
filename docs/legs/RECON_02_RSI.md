# RECON_02_RSI — Rozpoznanie punktu wyjścia, parzystości szachownicowej i budżetu CPU dla `NOGA_02_RSI`

- **Data UTC**: `2026-12-21`
- **Noga / Etap**: `NOGA_02_RSI` — rozpoznanie przed ratyfikacją `PRE_02_RSI.md` (`v1.0`) i zamrożeniem przyrządu `S0`
- **Baza odniesienia**: zamknięta noga `NOGA_01_HRA` (`TW-03: PASS`, commit `8b2dd05` / `b656a9b4`), zamrożona fizyka `sim/grid.py` (`exactly_one`, `orthogonal`, `steps = 128`)

---

## 1. Punkt wyjścia z niezależnego audytu `TW-03` (trzy usunięte ułatwienia)

Niezależny audyt migawki `NOGA_01_HRA` potwierdził werdykt `PASS` wobec kontraktu `PRE_01_HRA v1.0`, jednocześnie wyznaczając trzy ścisłe granice zakresu `TW-03` (`docs/legs/RAPORT_01_HRA.md`, sekcja 8). W `NOGA_02_RSI` wszystkie trzy ułatwienia zostają twardo usunięte z architektury przyrządu i przyszłej metody w `inventor/rsi/`:

1. **Usunięcie ręcznie zakodowanej sondy 3-ścieżkowej (`_build_local_three_path_probe` w `inventor/hra_discovery.py`)**:
   - W `NOGA_01_HRA` Silnik B sprawdzał obecność bramki `INHIBIT` na prawdziwym `BudgetedSimulator`, lecz samą geometrię węzła 3-wejściowego dostarczał ręczny konstruktor.
   - W `NOGA_02_RSI` agent startuje wyłącznie z ogólnymi prymitywnymi operatorami mutacji grafu (krawędzie, ścieżki Manhattan, pętle, rozgałęzienia) i musi samodzielnie odnaleźć, zminimalizować przyczynowo i skompilować nieliniowe motywy z zadań `ROUND_IA` / `ROUND_IB` (egzekwowane strażnikiem AST blokującym import `inventor.hra_discovery`).
2. **Usunięcie predefiniowanych gniazd kompozycji i tożsamości `AND` (`inventor/composer.py`, `inventor/router.py`)**:
   - W `NOGA_01_HRA` kompozytor korzystał ze zdefiniowanych z góry szablonów gniazd (`pre_mask`, `loop_gate`, `post_mute`, `post_demux`) oraz wbudowanej tożsamości `AND = a XOR INHIBIT(a, b)`.
   - W `NOGA_02_RSI` import `inventor.composer` oraz `inventor.router` jest zablokowany strażnikiem AST dla `inventor/rsi/`. Złożenia wyższego rzędu (`AND`, `OR`, `MUX`, `HALF_ADDER`, `SR_LATCH`, `SERIAL_LOCK_101`, `DUAL_LOOP_MUTE`) muszą powstawać przez relokowalne makro-operatory `SpliceMotifOp` (w tym makro-operatory 2. rzędu wyodrębnione w `ROUND_IB`) oraz samodoskonaloną heurystykę oceny.
3. **Usunięcie bezkosztowego predykatu `TaskHandle.check_case_set` oraz zniesienie nasycenia sufitu Fazy II**:
   - W `NOGA_01_HRA` synteza symboliczna mogła bezkosztowo odpytywać `TaskHandle.check_case_set`, a wszystkie 5 ziaren osiągnęło sufit `100,00%`.
   - W `NOGA_02_RSI` obiekt `RsiTaskHandle` udostępnia wyłącznie geometrię planszy, anonimowe porty `P0..P2` / `Q0..Q1` oraz same wejścia `public_inputs` (6 przypadków/zadanie) — bez `check_case_set`, bez `description`, bez `family` i bez docelowych wyjść. Każda pojedyncza ocena kandydata (`simulate`, `probe_case`, `evaluate_public`) obciąża ten sam twardy licznik `RsiBudgetedSimulator.max_sim_calls`.

---

## 2. Weryfikacja parzystości szachownicowej i wykonalności 20 zadań

Siatka ortogonalna `Impuls` jest grafem dwudzielnym: każdy krok krawędzi zmienia parzystość szachownicową $p(x, y) = (x + y) \bmod 2$ dokładnie o $1$. Wynikają z tego trzy niezmienniki konstrukcyjne sprawdzone dla każdego z 20 zadań:

- **Niezmiennik 1 (koincydencja synchroniczna portów)**: aby dwa porty wejściowe $P_a, P_b$ mogły spotkać się w wspólnym węźle $J$ z równym opóźnieniem ($d_a = d_b$), muszą mieć **identyczną parzystość szachownicową**: $p(P_a) = p(P_b)$.
- **Niezmiennik 2 (opóźnienia czasowe z jednego portu)**: dwa tory z tego samego portu $P_0$ do węzła $J$ zawsze różnią się długością o liczbę parzystą ($0, 2, 4, \dots$), dlatego detektor zbocza (`IA_3_pulse_edge`: $\Delta, \Delta+2$), filtr koincydencji (`R3_3_pulse_width_2_filter`: $\Delta, \Delta+2$) i zamek szyfrowy `1-0-1` (`R3_2_serial_lock_101`: $\Delta, \Delta+2, \Delta+4$) są w pełni realizowalne bez kompensacji nieparzystej.
- **Niezmiennik 3 (pętle stanowe i okna sterujące)**: każdy cykl na siatce ortogonalnej ma długość parzystą (`6`, `8`); szerokie okna sterujące `RESET` (`6` lub `8` kolejnych taktów) i `MUTE` (`24` kolejne takty `32..55`) oraz stałe przełączanie `SEL` działają niezależnie od parzystości względem wejścia danych, o ile oba równoległe ramiona bramki `INHIBIT` od portu sterującego mają równą długość (co jest automatycznie spełnione dla tego samego portu źródłowego).

| Zadanie | Runda / Rodzina | Plansza | Porty wej. i parzystość $(x+y)\bmod 2$ | Porty wyj. | Zakres $\Delta$ | Weryfikacja parzystości i wykonalności |
|---|---|---:|---|---|---:|---|
| `IA_1_clock6` | `ROUND_IA` | `9×7` | `P0(1,3)` [E] | `Q0(7,3)` [E] | `1..18` | Pętla parzysta 6; `d(P0,Q0)=6` (E). |
| `IA_2_inhibit_basic` | `ROUND_IA` | `9×7` | `P0(1,5)` [E], `P1(2,2)` [E] | `Q0(7,4)` [O] | `1..18` | $p(P_0)=p(P_1)=\text{E}$; synchroniczne `INHIBIT` w `(4,4)` ($d=4$). |
| `IA_3_pulse_edge` | `ROUND_IA` | `9×7` | `P0(1,3)` [E] | `Q0(7,3)` [E] | `1..18` | Jednoportowe przesunięcie parzyste `-2` ($d=4$ vs $6,6$). |
| `IA_4_clock8` | `ROUND_IA` | `10×7` | `P0(1,3)` [E] | `Q0(8,3)` [O] | `1..20` | Pętla parzysta 8; wykonalna z $\Delta=11$. |
| `IB_1_and_gate` | `ROUND_IB` | `11×8` | `P0(1,5)` [E], `P1(2,2)` [E] | `Q0(9,5)` [E] | `1..22` | $p(P_0)=p(P_1)=\text{E}$; `P0 XOR (P0 AND NOT P1)`, $\Delta=10$. |
| `IB_2_or_gate` | `ROUND_IB` | `11×8` | `P0(1,5)` [E], `P1(2,2)` [E] | `Q0(9,4)` [O] | `1..22` | $p(P_0)=p(P_1)=\text{E}$; `P1 XOR (P0 AND NOT P1)`, $\Delta=11$. |
| `IB_3_mem6_reset` | `ROUND_IB` | `12×8` | `P0(1,4)` [O], `P1(6,1)` [O] | `Q0(10,4)` [E] | `1..24` | Pętla 6 + `INHIBIT` w narożniku `(5,3)` z `P1[36..41]=1`. |
| `IB_4_sr_clock6_latch` | `ROUND_IB` | `12×8` | `P0(1,4)` [O], `P1(6,1)` [O] | `Q0(10,4)` [E] | `1..24` | Pętla 6 + `INHIBIT` kasuje bez wzbudzania przy `P0=0`. |
| `R1_1_demux_1to2` | `R1_LOGIC` | `12×8` | `P0(1,5)` [E], `P1(2,2)` [E] | `Q0(10,2)`, `Q1(10,6)` | `1..24` | $p(P_0)=p(P_1)=\text{E}$; wspólna bramka `INHIBIT` + `XOR`. |
| `R1_2_mux_2to1` | `R1_LOGIC` | `14×9` | `P0(1,7)` [E], `P1(1,1)` [E], `P2(4,4)` [E] | `Q0(12,4)` [E] | `1..24` | Wszystkie 3 wejścia [E]; `P1 XOR ((P0 XOR P1) AND NOT P2)`. |
| `R1_3_gated_xor` | `R1_LOGIC` | `13×9` | `P0(1,3)` [E], `P1(1,5)` [E], `P2(5,1)` [E] | `Q0(11,4)` [O] | `1..24` | Wszystkie 3 wejścia [E]; `XOR` w `(2,4)` + `INHIBIT` w `(7,4)`. |
| `R1_4_half_adder` | `R1_LOGIC` | `13×9` | `P0(4,5)` [O], `P1(4,3)` [O] | `Q0(11,2)`, `Q1(11,6)` | `1..24` | Oba wejścia [O]; `XOR` w `(4,4)` + `AND` w `(8,5)/(10,6)`. |
| `R2_1_mem8_reset_shifted` | `R2_STATEFUL` | `13×8` | `P0(1,2)` [O], `P1(7,7)` [E] | `Q0(11,5)` [E] | `1..24` | Pętla 8 + `INHIBIT` w `(6,5)` z 8-taktowym `P1[36..43]=1`. |
| `R2_2_sr_oscillator_latch8` | `R2_STATEFUL` | `13×8` | `P0(1,4)` [O], `P1(7,0)` [O] | `Q0(11,4)` [O] | `1..24` | Pętla 8 + `INHIBIT` w `(6,2)`; `reset_only` blokuje liniowość. |
| `R2_3_non_destructive_mute_mem6` | `R2_STATEFUL` | `13×8` | `P0(1,5)` [E], `P1(7,1)` [E] | `Q0(11,4)` [O] | `1..22` | Pętla 6 przed zewnętrznym `INHIBIT` (`d(P1,Q0)=7`); okno ciszy `40..53`. |
| `R2_4_masked_mem8_with_reset` | `R2_STATEFUL` | `14×9` | `P0(1,5)` [E], `P1(3,1)` [E], `P2(9,1)` [E] | `Q0(12,4)` [E] | `1..24` | $p(P_0)=p(P_1)=\text{E}$ dla pre-maski; `P2` kasuje pętlę 8. |
| `R3_1_dual_loop_6_8_mute` | `R3_MULTI_TEMPORAL` | `14×9` | `P0(1,4)` [O], `P1(9,1)` [E] | `Q0(12,4)` [E] | `1..24` | Dwie równoległe pętle `6` i `8` o wspólnym czole (`d=11`) + zewnętrzny `INHIBIT`; `d(P1,Q0)=6` chroni `t<=35` przed wyciszeniem `P1[32..55]=1`. |
| `R3_2_serial_lock_101` | `R3_MULTI_TEMPORAL` | `13×9` | `P0(1,4)` [O] | `Q0(11,4)` [O] | `1..24` | Przesunięcia parzyste `0, -2, -4`; kaskada 2×`INHIBIT` + `XOR`, $\Delta=16$. |
| `R3_3_pulse_width_2_filter` | `R3_MULTI_TEMPORAL` | `13×9` | `P0(1,4)` [O] | `Q0(11,4)` [O] | `1..24` | Przesunięcie parzyste `-2`; `edge(P0) XOR P0`, $\Delta=16$. |
| `R3_4_switched_mem8_demux` | `R3_MULTI_TEMPORAL` | `14×9` | `P0(1,5)` [E], `P1(7,1)` [E] | `Q0(12,2)`, `Q1(12,6)` | `1..26` | Pętla 8 + zewnętrzny demultiplekser na `INHIBIT` + `XOR`. |

*(Oznaczenia parzystości: `[E]` = parzysta $(x+y)\equiv 0 \pmod 2$, `[O]` = nieparzysta $(x+y)\equiv 1 \pmod 2$.)*

Wszystkie 12 zadań egzaminacyjnych Fazy II leży ściśle za barierą liniową GF(2) (stopień algebraiczny $\ge 2$ lub nieliniowe kasowanie/wyciszanie stanu niezależne od zawartości pętli).

---

## 3. Rachunek budżetu CPU na 5 świeżych ziarnach `[201, 202, 203, 204, 205]`

Bazowa zmierzona przepustowość silnika `simulate_bitboard` (`TW-09`, `artifacts/bench_r0_sim.json`, CPU `Intel(R) Core(TM) Ultra 9 275HX`, `CPython 3.12.10`, zero zależności):
- plansza `10×8` (`128` kroków, `record_frames=False`): mediana **`16 530,63 sym./s`** (`60,49 µs/sym.`),
- plansza `25×15` (`128` kroków, `record_frames=False`): mediana **`15 029,84 sym./s`** (`66,53 µs/sym.`),
- z narzutem mutacji grafu i walidacji w Pythonie (zmierzone w S0 `NOGA_01_HRA`: `~9 700 sym./s` efektywnie na 5 ziarnach, `389 163` symulacji w `40,11 s`).

Rachunek górnego ograniczenia wywołań symulatora dla `NOGA_02_RSI`:
- **Faza I** (`ROUND_IA` 4 zadania + `ROUND_IB` 4 zadania): $8 \times 4\,000 = \mathbf{32\,000}$ wywołań / ziarno (maksimum),
- **Faza II** (`PHASE2_EXAM` 12 zadań): $12 \times 8\,000 = \mathbf{96\,000}$ wywołań / ziarno (maksimum),
- **Etap S0 (`S0_PrimitiveGraphMutator`, 5 ziaren `201..205`)**:
  - górny limit: $5 \times (32\,000 + 96\,000) = \mathbf{640\,000}$ wywołań symulatora,
  - szacowany czas ścienny przy `~9 500–12 000 sym./s` efektywnie: **`~50–70 s`** (w praktyce krócej dzięki wcześniejszemu kończeniu rozwiązanych zadań `ROUND_IA`).
- **Przyszły etap S1 (5 ziaren `201..205`, pełny zestaw metod i ablacji)**:
  - `B0_PrimitiveSearch` (`Gen0`, Faza II): $\le 96\,000$ / ziarno,
  - `B1_StaticBagSubgraphs` (Faza I + II): $\le 128\,000$ / ziarno,
  - `Inventor_RSI` (Faza I + ocena `Gen1` na Fazie II + ocena `Gen2` na Fazie II): $\le 32\,000 + 96\,000 + 96\,000 = 224\,000$ / ziarno,
  - `Abl_NoMacroMinimization` + `Abl_NoHeuristicPruning`: $\le 2 \times 128\,000 = 256\,000$ / ziarno,
  - łącznie górny limit S1 (pesymistyczny, gdyby żadna metoda nie kończyła przed budżetem): $5 \times 704\,000 = \mathbf{3\,520\,000}$ wywołań → **`~5–6 min`** na jednym rdzeniu CPU (a z wcześniejszym zatrzymaniem na zaliczonych zadaniach prawdopodobnie `~2–4 min`).

Budżet CPU jest w pełni wykonalny lokalnie bez zależności zewnętrznych i pozwala utrzymać szybką, deterministyczną weryfikację na wszystkich 5 świeżych ziarnach `[201, 202, 203, 204, 205]`.
