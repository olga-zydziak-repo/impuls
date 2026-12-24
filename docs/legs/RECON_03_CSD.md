# RECON_03_CSD — Rozpoznanie techniczne: parzystość szachownicowa, okna `MUTE` i budżet CPU dla `NOGA_03_CSD`

- **Data UTC**: `2026-12-24`
- **Noga / Etap**: `NOGA_03_CSD` — rozpoznanie przed ratyfikacją `PRE_03_CSD.md` (`v1.0`) i zamrożeniem 24-zadaniowego Sędziego `S0`
- **Baza odniesienia**: zamknięta noga `NOGA_02_RSI` (`TW-13: PASS`, commit `043c63c5`), zamrożona fizyka `sim/grid.py` (`exactly_one`, `orthogonal`, `steps = 128`), zwiad `docs/legs/ZWIAD_03_CSD.md`

---

## 1. Architektura rozszerzonego zestawu 24 zadań i pełna wsteczna kompatybilność baseline'ów

Przyrząd pomiarowy `judges/noga03_csd_judge.py` dziedziczy bez zmian specyfikację geometryczną i funkcjonalną wszystkich 20 zadań z `judges/noga02_rsi_judge.py` (8 zadań Fazy I w rundach `ROUND_IA` i `ROUND_IB` + 12 zadań Fazy II `R1..R3`) oraz rozszerza egzamin Fazy II o 4 nowe zadania rodziny `R4_COALITION` (łącznie `16` zadań Fazy II).

Kluczowe niezmienniki projektowe zweryfikowane przed zamrożeniem:
1. **Brak modyfikacji strefy zamrożonej**: wszystkie 8 dotychczasowych plików w `judges/` (5 z `NOGA_01_HRA` + 3 z `NOGA_02_RSI`) oraz cały pakiet `inventor/rsi/` pozostają bit po bicie nietknięte.
2. **Parytet interfejsu z `NOGA_02_RSI`**: `CsdTaskHandle` i `CsdBudgetedSimulator` zachowują identyczne sygnatury (`simulate`, `probe_case`, `evaluate_public(case_order=..., early_stop=...)`) oraz ten sam typ wyjątku `BudgetExceededError`, dzięki czemu w etapie S1 zamknięte baseline'y `B1_RSI_Gen2` i `B2_StrongestNoga02_NoHeur` z `inventor/rsi/` mogą zostać uruchomione na 24-zadaniowym Sędzim `NOGA_03_CSD` bez jednej linii zmian w `inventor/rsi/`.
3. **Brak `check_case_set` i zerowy przeciek semantyczny**: `CsdTaskHandle` eksponuje wyłącznie wymiary planszy, anonimowe porty `P0..P2`/`Q0..Q1`, budżet `max_sim_calls`, `steps = 128` i 6 surowych wejść jawnych `public_inputs`.

---

## 2. Weryfikacja parzystości szachownicowej $(x+y) \bmod 2$ dla 24 zadań

Na dwudzielnej siatce ortogonalnej `Impuls` każda krawędź zmienia parzystość $p(x, y) = (x + y) \bmod 2$ o `1`. Z tego wynikają trzy niezmienniki wykonalności:
- **Niezmiennik P1 (synchroniczna kombinacja portów)**: porty spotykające się z równym opóźnieniem w bramce logicznej lub pre-masce muszą mieć jednakową parzystość $p(P_a) = p(P_b)$.
- **Niezmiennik P2 (korelacje czasowe z jednego portu)**: różnice długości ścieżek z jednego portu do wspólnego węzła są zawsze parzyste ($0, 2, 4, \dots$), co gwarantuje realizowalność wzorca `0-1-1` (`R4_3_burst_011_detector`: przesunięcia `0, -2, -4`).
- **Niezmiennik P3 (szerokie okna sterujące i równoramienne `INHIBIT`)**: dla zewnętrznego wyciszenia `MUTE` (`24` kolejne takty `32..55`) oba ramiona bramki `INHIBIT` wywodzą się z tego samego portu sterującego, więc zawsze mają tę samą parzystość docelową, a szerokie okno zapewnia pełne pokrycie ciszy niezależnie od parzystości toru danych.

### 2.1. Weryfikacja 4 nowych zadań rodziny `R4_COALITION` (`PHASE2_EXAM`, `max_sim_calls = 8 000`)

| Zadanie | Plansza | Porty wejściowe i $p(x,y)$ | Porty wyjściowe i $p(x,y)$ | Zakres $\Delta$ | Próby (`pub` / `hid`) | Weryfikacja parzystości i realizowalności |
|---|---:|---|---|---:|---:|---|
| `R4_1_majority3_carry` | `14×9` | `P0(2,2)` `[E]`, `P1(2,6)` `[E]`, `P2(6,2)` `[E]` | `Q0(12,4)` `[E]` | `1..26` | `6 / 24` | Wszystkie 3 wejścia mają identyczną parzystość `[E]`. Realizowalne m.in. jako fuzja koalicyjna $(P_0 \land P_1) \oplus (P_2 \land (P_0 \oplus P_1))$ lub równoważnie $P_1 \oplus \text{INHIBIT}(P_0 \oplus P_1, P_0 \oplus P_2)$ z jednym węzłem 3-wejściowym (świadek planarny: $\Delta = 16$, `56` krawędzi). |
| `R4_2_masked_mute_mem6` | `14×9` | `P0(1,5)` `[E]`, `P1(3,1)` `[E]`, `P2(9,1)` `[E]` | `Q0(12,4)` `[E]` | `1..24` | `6 / 24` | $p(P_0) = p(P_1) = \text{E}$ gwarantuje synchroniczną pre-maskę $w_i = P_0[i] \land \neg P_1[i]$; cykl 6-krokowy parzysty; zewnętrzne `INHIBIT` od `P2` nie zakłóca pętli (świadek planarny: $\Delta = 16$, $d_{\text{mute}} = 6$, `36` krawędzi). |
| `R4_3_burst_011_detector` | `13×9` | `P0(1,4)` `[O]` | `Q0(11,4)` `[O]` | `1..24` | `6 / 24` | Jednoportowe przesunięcia parzyste `0, -2, -4`; realizowalne jako kaskada detektora zbocza $u = P_0(t-d) \land \neg P_0(t-d-2)$ oraz iloczynu z wczesnym sygnałem $u_2 \oplus \text{INHIBIT}(u_2, a)$ (świadek planarny: $\Delta = 18$, `66` krawędzi). |
| `R4_4_dual_muted_mem6_2out` | `14×9` | `P0(1,4)` `[O]`, `P1(8,1)` `[O]`, `P2(8,7)` `[O]` | `Q0(12,2)` `[E]`, `Q1(12,6)` `[E]` | `1..24` (`Q0`, `Q1`) | `6 / 24` | Wspólna pętla 6-krokowa po lewej + symetryczne rozgałęzienie do dwóch niezależnych zewnętrznych bramek `INHIBIT` (`P1 -> Q0`, `P2 -> Q1`) (świadek planarny: $\Delta_0 = 15, \Delta_1 = 15$, $d_{\text{mute}} = 5$, `38` krawędzi). |

*(Oznaczenia: `[E]` = $(x+y) \equiv 0 \pmod 2$, `[O]` = $(x+y) \equiv 1 \pmod 2$.)*

### 2.2. Weryfikacja 20 zadań dziedziczonych z `NOGA_02_RSI`

Wszystkie 8 zadań Fazy I (`IA_1..IA_4`, `IB_1..IB_4`) oraz 12 zadań Fazy II (`R1_1..R1_4`, `R2_1..R2_4`, `R3_1..R3_4`) zachowują w 100% zweryfikowaną tabelę parzystości i geometrii z `docs/legs/RECON_02_RSI.md` (sekcja 2). Wszystkie 16 zadań Fazy II leży ściśle za barierą liniową GF(2) (stopień algebraiczny $\ge 2$ lub nieliniowe kasowanie/wyciszenie stanu).

---

## 3. Weryfikacja okien czasowych ciszy `MUTE` i ochrony przed fałszywym wyciszeniem

Dla zadań z zewnętrznym, nieniszczącym wyciszeniem `MUTE` sprawdzono wszystkie nierówności czasowe między:
1. końcem pierwszego okrążenia odczytu ($\Delta + 5$),
2. najwcześniejszym możliwym dotarciem sygnału `MUTE[32..55]=1` do portu wyjściowego ($32 + d_{\min}$),
3. sprawdzanym oknem ciszy (`42..53`) i marginesem opóźnienia bramki wyciszenia $d_{\text{mute}}$,
4. początkiem okna powrotu pamięci (`72..119`) po wygaśnięciu sygnału `MUTE` ($55 + d_{\text{mute}}$).

| Zadanie `MUTE` | Port sterujący $\to$ Wyjście | Odległość Manhattan $d_{\min}$ | Pierwsze okrążenie ($\max \Delta + 5$) | Okno `MUTE` na wejściu | Zakres poprawnych $d_{\text{mute}}$ pokrywający ciszę `42..53` | Koniec wyciszenia dla $\max d_{\text{mute}}$ vs powrót `72..119` | Przypadek $w = 000000$ |
|---|---|---:|---:|---|---:|---|---|
| `R2_3_non_destructive_mute_mem6` *(dziedz.)* | `P1(7,1) -> Q0(11,4)` | `7` | `22 + 5 = 27 < 39` | `32..55` | `7..8` (cisza `40..53`) | `55 + 8 = 63 < 72` | pełna cisza `0..127` |
| `R3_1_dual_loop_6_8_mute` *(dziedz.)* | `P1(9,1) -> Q0(12,4)` | `6` | tor wczesny `0..35 < 38` | `32..55` | `6..10` (cisza `42..53`) | `55 + 10 = 65 < 72 < 76` | pełna cisza `0..127` |
| `R4_2_masked_mute_mem6` *(nowe)* | `P2(9,1) -> Q0(12,4)` | `6` | `24 + 5 = 29 < 38` | `32..55` | **`6..10`** (`5` wartości, cisza `42..53`) | `55 + 10 = 65 < 72` (margines `7` taktów) | pełna cisza `0..127` |
| `R4_4_dual_muted_mem6_2out` *(nowe)* | `P1(8,1) -> Q0(12,2)` oraz `P2(8,7) -> Q1(12,6)` | `5` (oba) | `24 + 5 = 29 < 37` | `32..55` | **`5..10`** (`6` wartości, cisza `42..53`) | `55 + 10 = 65 < 72` (margines `7` taktów) | pełna cisza `0..127` na `Q0` i `Q1` |

Wnioski czasowe:
- Na `R4_2` i `R4_4` sygnał `MUTE[32..55]=1` fizycznie nie może zakłócić pierwszego okrążenia odczytu (co najmniej `8–9` taktów odstępu nawet przy maksymalnym $\Delta = 24$).
- Bramka wyciszenia ma szeroki, realistyczny korytarz opóźnień ($d_{\text{mute}} \in [6, 10]$ w `R4_2` i $[5, 10]$ w `R4_4`), a po ustaniu `MUTE` pozostaje minimum `7` taktów marginesu przed powrotem pełnych okrążeń w `72..119`.
- W `R4_4` dla prób jednostronnego wyciszenia (`mute_q0_only`, `mute_q1_only`) port nieobjęty wyciszeniem jest sprawdzany przez `14` kolejnych okrążeń (`delta .. delta + 83`, co przy $d(P_0, Q_i) = 13$ sięga co najmniej do $t = 96$), obejmując czas przed, w trakcie i po oknie `MUTE` drugiego wyjścia — natychmiast odrzucając niszczące wyciszenie w pętli oraz przesłuch między `P1` i `P2`.

---

## 4. Rachunek budżetu CPU na 5 świeżych ziarnach `[301, 302, 303, 304, 305]`

Punkt odniesienia przepustowości z wcześniejszych pomiarów na maszynie roboczej (`Intel(R) Core(TM) Ultra 9 275HX`, `CPython 3.12.10`, czysty stdlib):
- surowy `simulate_bitboard` (`TW-09`, `artifacts/bench_r0_sim.json`): `15 029,84 – 16 530,63 sym./s` (`128` kroków, `record_frames=False`),
- efektywna przepustowość S0 z mutacją grafu i walidacją (zmierzona w S0 `NOGA_02_RSI`: `558 295` wywołań w `56,39 s` $\approx$ **`9 900 sym./s`**),
- efektywna przepustowość pełnego silnika poszukiwania z wiązką i kompilacją w S1 `NOGA_02_RSI`: `~2 500–3 500 sym./s` (wliczając narzut kompilacji i mutatorów w Pythonie).

Rachunek górnych ograniczeń wywołań symulatora dla `NOGA_03_CSD` (`24` zadania):
- **Faza I** (`ROUND_IA`: 4 zadania + `ROUND_IB`: 4 zadania): $8 \times 4\,000 = \mathbf{32\,000}$ wywołań / ziarno (maksimum),
- **Faza II** (`PHASE2_EXAM`: 16 zadań `R1..R4`): $16 \times 8\,000 = \mathbf{128\,000}$ wywołań / ziarno (maksimum),
- **Łączny budżet 1 przejścia (`24` zadania)**: $\le \mathbf{160\,000}$ wywołań / ziarno.

Szacowany czas ścienny:
1. **Etap S0 (`S0_PrimitiveGraphMutator`, 5 ziaren `301..305`)**:
   - górny limit wywołań: $5 \times 160\,000 = \mathbf{800\,000}$ wywołań,
   - szacowany czas przy `~7 000–10 000 sym./s` efektywnie (po dodaniu większych plansz `14×9` i 24 przypadków ukrytych): **`~80–115 s`** (`< 2 min`).
2. **Przyszły etap S1 (`5` ziaren `301..305`, 6 metod: `B0_PrimitiveSearch`, `B1_RSI_Gen2`, `B2_StrongestNoga02_NoHeur`, `Inventor_CSD`, `Abl_NoBranchFusion`, `Abl_NoCoalitionArchive`)**:
   - `B0_PrimitiveSearch` (tylko Faza II): $\le 128\,000$ / ziarno,
   - 5 pozostałych metod (Faza I + Faza II): $\le 5 \times 160\,000 = 800\,000$ / ziarno,
   - łączny pesymistyczny górny limit S1: $5 \times 928\,000 = \mathbf{4\,640\,000}$ wywołań (w praktyce znacznie mniej dzięki wcześniejszemu kończeniu zaliczonych zadań), co przy efektywnej przepustowości z `NOGA_02_RSI` daje **`~15–25 min`** na pojedynczym rdzeniu CPU w czystej bibliotece standardowej.

Budżet CPU jest w pełni wykonalny lokalnie bez zależności zewnętrznych i pozwala zachować rygorystyczną powtarzalność na 5 świeżych ziarnach konfirmacyjnych `[301, 302, 303, 304, 305]`.
