# ZWIAD_06_RSI_SYNTHESIS — Zwiad kierunków dla rekurencyjnego samodoskonalenia syntezy (po zamknięciu `NOGA_05_OIE_CORE`)

- **Data**: `2026-12-28`
- **Commit bazowy**: `4c4a18f` (wszystkie dotychczasowe nogi `01..05` zamknięte; `0` otwartych nóg; `exam05_runs_executed = 0`)
- **Cel zwiadu**: przełamanie luki zdiagnozowanej w `TW-20` (`RAPORT_05_OIE.md`) między ekspresywnością bezobiektowego substratu `S_0` (`>= 45,0%` na `DEV_CALIB_20`) a ślepym przeszukiwaniem w przód (`5,0%`), poprzez dwupoziomowe rekurencyjne samodoskonalenie (RSI) w czystej bibliotece standardowej Pythona `3.12`.

---

## 1. Baza faktów (z jawnym rozróżnieniem źródeł)

### 1.1. Fakty z wyników własnych projektu (`WYNIK WŁASNY`)
1. **Dysonans ekspresywności `S_0` vs ślepy forward-search (`WYNIK WŁASNY`, `RAPORT_05_OIE.md`, `TW-20`, commity `396a56e` i `72eee7c`)**:
   - Zamrożony, bezobiektowy substrat `S_0` (kroki sąsiedztwa ograniczone do `{-1, 0, 1}`, bez prymitywów `arc-dsl`) wyraża uogólniające rozwiązania (`0,00 pp` luki przeuczenia na ukrytym teście) dla co najmniej **`9/20` (`45,00%`)** zadań `DEV_CALIB_20` (potwierdzone w zdyskwalifikowanym audytowo biegu `S6` na `396a56e`).
   - Po usunięciu wszystkich ręcznych szablonów (`S6-CLEAN`, commit `72eee7c`), jednokierunkowy, niekierowany parą `(X, Y)` forward-search w budżecie `200 000` `primitive_batch_ops` osiąga na `DEV_CALIB_20` jedynie **`1/20` (`5,00%`)** dla wszystkich 6 wariantów (`B0`, `B1`, `OIE_Core_Full` i 3 ablacji) oraz **`5–6/100`** na `POOL05_TRAIN_100` (ziarna dev `51`, `52`).
2. **Odcięte formy kontrolne w generatorze `Wave 4` (`WYNIK WŁASNY`, `72eee7c`, `RAPORT_05_OIE.md` §2.2)**:
   - Pętla `Wave 4` nie podpięła do aktywnej syntezy form kontrolnych `peel_map_node`, `STATE_NODE` (wewnątrz `FIXPOINT` z jednoczesnym dostępem do wejścia `X`) ani `op_grow_step_masked`, przez co cała klasa domknięć z maską i obierania spójnych nośników była dla czystego przeszukiwania niedostępna.
3. **Efekt zimnego startu ontogenezy `C_HO` (`WYNIK WŁASNY`, `72eee7c`)**:
   - Mimo poprawnego działania anty-unifikacji wielozadaniowej (`12` kombinatorów `C_HO` o wsparciu `3..6` odrębnych zadań i zysku `12,9..55,0` bitów; `combinator_reuse_rate_on_solved = 1,0` na ziarnie `51`), baza zaledwie `5–6/100` rozwiązanych zadań Fazy I uniemożliwia wyłonienie głębokich, wieloetapowych schematów dekompozycji.
4. **Sprawdzona infrastruktura przyrządu i zapór (`WYNIK WŁASNY`, `TW-18`, `TW-19`, `72eee7c`)**:
   - `CausalMDLGuard` (`compact_node_cap = 12`) odrzuca `20/20` przeuczeń warunkowych w `NOGA_04` oraz konstruktywny memorizer tablicowy w S0.3 (`NOGA_05`).
   - Zmemoizowany `RewriteEngine` (`54` reguły, `0` kontrprzykładów na `64` niezależnych siatkach) utrzymuje czas nierozwiązanego zadania (`200 000` op.) na poziomie `2,73 s` / `2,99 s < 3,0 s` (1 wątek CPU).
   - Zbiór `EXAM05_DISJOINT_100` pozostał w `100%` nienaruszony (`exam05_runs_executed = 0`).

### 1.2. Przegląd literatury RSI i syntezy pod `ARC` (`2025/2026` — `Z PAMIĘCI — do weryfikacji bibliograficznej`)
1. **MetaRSI — rozdział warstw `D / H / M` poza zamrożonym sędzią `Q*`**: rozróżnienie między danymi/śladami (`D`), uprzężą przeszukiwania / taktykami dekompozycji (`H`, *Harness-RSI*) oraz biblioteką pojęć/modelu (`M`, *Model-RSI*), przy utrzymaniu zewnętrznego, niemodyfikowalnego sędziego `Q*` poza pętlą samomodyfikacji.
2. **Taksonomia autonomii RSI (`L2 / L3`) i ryzyko regresji bez bramki rollbacku**: bez formalnej bramki akceptacji opartej na zbiorze walidacyjnym i automatycznego wycofania (*rollback*) samomodyfikacje uprzęży `H_t -> H_{t+1}` prowadzą do dryfu i katastrofalnej regresji na wcześniej rozwiązywanych zadaniach.
3. **Darwin Gödel Machine (DGM)**: archiwum wariantów uprzęży ocenianych empirycznie na benchmarku z zachowaniem linii bez regresji; w wersji z LLM opiera się na otwartym przepisywaniu kodu Pythona (zbyt ryzykowne i niemożliwe w naszym rygorze czystego stdlib bez LLM).
4. **SOAR (*Self-Improving AI for ARC* — hindsight traces)**: uczenie z „śladów wstecznych” (*hindsight relabeling*) — nawet zadania nierozwiązane wytwarzają poprawne programy dla pośrednich podcelów i osiowych rzutów, które po odwróceniu perspektywy stanowią legalne dane treningowe dla kolejnej rundy syntezy.
5. **ARC Prize 2025 — pętle iteracyjnego udoskonalania (*refinement loops*)**: kluczowy zysk wydajności na `ARC-AGI` pochodzi z wielokrotnej weryfikacji i warunkowej poprawy kandydatów w pętli (zamiast ślepego strzału jednokierunkowego) oraz z test-time adaptation ograniczonej budżetem obliczeniowym.
6. **CompressARC**: minimalizacja długości opisu (MDL) przez optymalizację gradientową sieci dla każdego zadania osobno (wymaga GPU/autograd, poza naszym zakresem stdlib).
7. **TRM (*Tiny Recursive Models*)**: małe rekurencyjne sieci uczone nadzorowanie na dużych zbiorach augmentowanych (poza naszym reżimem bez gradientów i bez zewnętrznych danych).
8. **OOPS (*Optimal Ordered Problem Solver*, Schmidhuber) i *Gödel Machine***: alokacja czasu przeszukiwania z gwarancją niemalejącej użyteczności (bramka Gödla: modyfikacja polityki/taktyki jest promowana wyłącznie przy dowiedzionym lub zweryfikowanym zysku kompresji/czasu na historii bez utraty dotychczasowych rozwiązań).
9. **Stitch (Bowers et al.)**: szybka, deterministyczna abstrakcja korpusu programów (kompresja biblioteczna `λ`-abstrakcji wyższego rzędu z maksymalizacją zysku MDL) — wysoce efektywna dla warstwy `M`, lecz sama w sobie nie rozwiązuje bariery poszukiwania w `H_0`.

---

## 2. Cmentarz odrzuconych kierunków (6 dróg odrzuconych w zwiadzie)

| # | Odrzucony kierunek | Powód odrzucenia |
|---|---|---|
| 1 | **Surowe samoprzepisywanie kodu Pythona z użyciem LLM** | Narusza regułę czystego `stdlib` (`ALLOWED_STDLIB_ROOTS`), wyklucza audytowalną gwarancję zatrzymania i odtwarzalność bit-w-bit oraz wprowadza niekontrolowaną wiedzę zewnętrzną spoza substratu `S_0`. |
| 2 | **Nietypowany, nieograniczony OOPS na surowym kodzie maszynowym** | Brak typowania ról (`Grid` / `Mask` / `Step` / `Closure`) i brak ograniczeń zatrzymania powodują eksplozję przestrzeni przeszukiwania i marnowanie `> 95%` budżetu `200 000` op. na bezsensowne pętle. |
| 3 | **Gradientowy CompressARC uruchamiany per zadanie** | Wymaga `torch`/autograd i optymalizacji ciągłej (poza `dependencies = []` i poza paradygmatem symboliczno-ontogenetycznym projektu). |
| 4 | **Nadzorowany TRM na augmentowanych danych ARC** | Wymaga treningu nadzorowanego i dużych zasobów GPU; bada aproksymację statystyczną zamiast autonomicznej wynalazczości symbolicznej. |
| 5 | **Sam Stitch (`Model-RSI`) bez zmiany jądra `H_0`** | Potwierdzony problem zimnego startu z `TW-20`: na ślepym `Wave 4` rozwiązującym `5–6/100` zadań w Fazie I nawet perfekcyjna kompresja biblioteczna `M` nie przełamie bariery przeszukiwania (przewidziane w `PRE_06` jako baseline `A1_Model_RSI`). |
| 6 | **SOAR z generatorem śladów opartym na LLM** | Zależność od zewnętrznego modelu językowego łamie izolację air-gap projektu; natomiast sam *mechanizm śladów wstecznych (hindsight traces)* jest możliwy do zrealizowania w 100% czysto algebraicznie bez LLM — przeniesiony do Karty 1 (`H-OOPS`). |

---

## 3. Trzy karty kierunków badawczych

### Karta 1 — `H-OOPS` (*Hierarchical Observational-Equivalence OOPS with Harness-RSI & Model-RSI*) — **REKOMENDOWANA I WYBRANA**
- **Rdzeń mechanizmu**:
  1. **Jądro `B_OE` (`H_0, M_0`)**: czyste, bezszablonowe jądro równoważności obserwacyjnej (Observational Equivalence) z pełnym podpięciem całej zamrożonej gramatyki `S_0` (`peel_map_node`, `STATE_NODE`, `op_grow_step_masked`, `fixpoint_node`, `carrier_map_node`) oraz bitowym pokryciem warstw `overlay` (kierowanym obserwowalną różnicą względem celu z `GoalContract`, bez ręcznych przepisów).
  2. **Ślady wsteczne (*algebraic hindsight traces*, `D_t`)**: z każdego rozwiązanego i częściowo pokrytego zadania w 80-zadaniowej części ekstrakcyjnej `POOL05_TRAIN_100` ekstrahowane są zweryfikowane trajektorie dekompozycji.
  3. **Dwupoziomowe RSI w `R = 3` rundach Fazy I**:
     - **Harness-RSI (`H_t -> H_{t+1}`)**: ekstrakcja i promocja gwarantujących zatrzymanie taktyk dekompozycji w deklaratywnym **`Tactic-IR`** wyłącznie przez formalną **bramkę Gödla-MDL** na rozłącznej 20-zadaniowej walidacji `POOL05` (`0` utraconych rozwiązań + suma $\log_2(\text{ops}_{\text{przed}} / \text{ops}_{\text{po}}) > \text{MDL}(h)$ na $\ge 3$ zadaniach; automatyczny rollback przy naruszeniu).
     - **Model-RSI (`M_t -> M_{t+1}`)**: równoległa anty-unifikacja kombinatorów obiektowych `C_HO` (wsparcie $\ge 2$ odrębnych zadań, dodatni zysk MDL) zasilanych rosnącą pulą rozwiązań odblokowanych przez `H_{t+1}`.
- **Dlaczego wybrana**: bezpośrednio adresuje obie przyczyny porażki `NOGA_05` (odcięte formy kontrolne w `H_0` oraz zimny start `C_HO`), utrzymuje `100%` czystego `stdlib`, `|H_0| = 0` w kodzie Pythona, formalną ochronę przed regresją (rollback) oraz pełną rozdzielność ablacyjną (`B1_Flat` vs `B_OE` vs `A1_Model_RSI` vs `A2_Harness_RSI` vs `Full_HOOPS`).

### Karta 2 — `R3-MDL` (Wielokrokowa pętla łatania warunkowego pod kontrolą MDL) — **ZAPARKOWANA**
- **Rdzeń mechanizmu**: iteracyjne budowanie listy warunkowych poprawek (`if pred(X) then patch_k else ...`) z rygorystycznym budżetem entropii MDL i walidacją leave-one-out na parach treningowych.
- **Powód zaparkowania**: wysokie ryzyko kruchości na zadaniach o `2–3` parach treningowych w `ARC-AGI-1` (niskie wsparcie statystyczne gałęzi warunkowych); wtórna względem pełnego jądra `OE + Tactic-IR`.

### Karta 3 — `Levin-EGraph Rewrite-RSI` (Saturacja równościowa e-grafów z przeszukiwaniem Levina) — **ZAPARKOWANA**
- **Rdzeń mechanizmu**: pełny e-graf równoważności algebraicznych z równoległym przepisywaniem wielokierunkowym i alokacją budżetu wg prawdopodobieństwa Levina aktualizowanego w Fazie I.
- **Powód zaparkowania**: wysoki koszt pamięciowy i narzut czasu ściennego utrzymania pełnych e-klas w czystym Pythonie przy limicie `<= 3,0 s/zad.`; do rozważenia dopiero, jeśli `H-OOPS` wyczerpie zysk z taktyk `Tactic-IR`.

---

## 4. Parking kierunków z wyzwalaczami powrotu

| Pozycja w Parkingu | Opis | Wyzwalacz powrotu |
|---|---|---|
| `R3_MDL_REFINEMENT` (Karta 2) | Wielokrokowa pętla warunkowego łatania rezydualnego pod zaporą MDL + LOO. | Zamknięcie `NOGA_06_HOOPS_RSI` z werdyktem `ŚMIERĆ` lub `NIEROZSTRZYGNIĘTE` przy jednoczesnym wysokim odsetku trafień częściowych (`cell_acc >= 0,90`) w `B_OE`. |
| `LEVIN_EGRAPH_RSI` (Karta 3) | E-grafowa saturacja równościowa z priorytetem Levina dla `SkillIR`. | Zamknięcie `NOGA_06_HOOPS_RSI` i wykazanie, że kolizje wielokierunkowych równoważności w `S_0` ograniczają `Tactic-IR`. |
| `S0_PLUS_ROOT_X` | Kontrolowane rozszerzenie substratu `S_0` o jawną referencję `ROOT_X` (dostęp do pierwotnej siatki wejściowej wewnątrz zagnieżdżonych pętli `PEEL_MAP`/`CARRIER_MAP`). | Zamknięcie `NOGA_06_HOOPS_RSI` z dowodem empirycznym, że zamrożone `S_0` (bez `ROOT_X`) stanowi twardy sufit reprezentacyjny dla zadań relacyjnych na `DEV06_CALIB_30` / `EXAM05_DISJOINT_100`. |
