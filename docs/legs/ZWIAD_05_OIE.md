# ZWIAD_05_OIE — Zwiad strategiczny dla nogi `NOGA_05_OIE_CORE` (*Ontogenetic Invention Engine*)

- **Data UTC**: `2026-12-28`
- **Noga docelowa**: `NOGA_05_OIE_CORE`
- **Commit bazowy**: `c654062` (po audytowym domknięciu `NOGA_04_ARC_CSD` z werdyktem `TW-17: ŚMIERĆ`, `0` otwartych nóg)
- **Kontrakt docelowy**: `docs/legs/PRE_05_OIE_CORE.md` (`v1.0 — RATYFIKOWANY 2026-12-28`)

---

## 1. Rama badawcza

Celem `NOGA_05_OIE_CORE` jest odejście od statycznego solvera z ręcznymi nasionami strukturalnymi pod `ARC-AGI-1` i zbudowanie minimalnego, domenowo-czystego rdzenia **`OIE-Core`** (*Ontogenetic Invention Engine*) w czystej bibliotece standardowej Pythona `3.12` (`dependencies = []`).

`OIE-Core` jest projektowany od początku jako wspólny rdzeń ontogenetyczny pod przyszłe etapy:
- **`ARC-AGI-3`** (aktywne odkrywanie praw świata poprzez interwencje diagnostyczne $x^*$ w nieznanym środowisku — zaparkowana noga `PHYSIS_2D_INTERACTIVE_INVENTION`),
- **`ARC-AGI-4`** (otwarta wynalazczość i rozbudowa własnej ontologii pod abstrakcyjnym kontraktem celu `GoalContract` bez ręcznego dopisywania gotowych operatorów 2D za maszynę).

W `NOGA_05_OIE_CORE` weryfikujemy wyłącznie **bierną ontogenezę kombinatorów wyższego rzędu i reguł redukcji** na statycznych parach wejście–wyjście `ARC-AGI-1` (rozłączny podzbiór `200` zadań: `POOL05_TRAIN_100` + `EXAM05_DISJOINT_100`, `0` wspólnych ID z zamrożonym pakietem `NOGA_04`), zachowując ścisłą izolację protokołu `GoalContract`, tak aby ten sam rdzeń przyjmował w przyszłości dowolny kontrakt celu (w tym kontrakty interaktywne i relacyjne).

---

## 2. Baza faktów z jawnym statusem źródłowym

| ID | Fakt | Status źródłowy | Implikacja projektowa dla `OIE-Core` |
|---|---|---|---|
| `F1` | Na egzaminie `PHASE2_EXAM_100` (`ARC-AGI-1 evaluation`, ziarna `[401..405]`) metoda `Inventor_ARC_Gen2` uzyskała `1,20%` (`6/500`) wobec `1,00%` (`5/500`) dla `B0` i `B1` (`+0,20 pp`, werdykt `TW-17: ŚMIERĆ`). Niezależny audyt migawki `9f1be30` wskazał trzy przyczyny: (a) zatrucie `6/16` slotów półki `Gen1` (`M1_03..M1_08`) klonami ręcznego nasiona `spur_se` zbieranego także z zadań nierozwiązanych oraz 5 sztywnych przepisów `_synthesize_gen2` pod `DEV_CALIB_20`; (b) wykorzystanie zaledwie `12,8%` budżetu (`769,5 / 6 000` `vm_calls`) przy limicie `max_beam_iters = 144` i wykluczeniu makr z `fixpoint`/`fiber_map`; (c) lukę reprezentacyjną między `training` (`11,80%`) a `evaluation` (`1,20%`). | **`WYNIK WŁASNY`** (`9f1be30`, `docs/legs/RAPORT_04_ARC.md`, `TW-17`) | Twardy strażnik AST `No-Seed & No-Recipe Guard`, obowiązkowe wykorzystanie budżetu `>= 75%` na zadaniach nierozwiązanych, anty-unifikacja kombinatorów wyższego rzędu $C(f, g)$ zamiast sztywnych przepisów i płaskiej półki częstościowej. |
| `F2` | Zerokosztowy przesiew na obliczonych wcześniej siatkach (`1 054 819` przesiewów w pamięci w `FuseArcSubgoalsOp`), zapora `CausalMDLGuard` (`20/20` odrzuconych warunkowych 1-parowych przeuczeń `Mode G`, redukcja `overfit_gap_pp` z `4,00 pp` do `0,00 pp` bez utraty trafień testowych) oraz fuzja przestrzenna `Mode S` dwóch makr 2. rzędu na `E2_051` (ziarno `402`) zadziałały zgodnie z projektem. | **`WYNIK WŁASNY`** (`9f1be30`, `docs/legs/RAPORT_04_ARC.md`, `TW-18`) | Przenieść `CausalMDLGuard` jako obowiązkowy strażnik wpisów do biblioteki i zgłoszeń oraz oprzeć rdzeń na wsadowej reprezentacji bitboardowej umożliwiającej masowe równoważnościowe ilorazowanie stanów. |
| `F3` | Bitboardowy silnik `R0` w czystym Pythonie `3.12` osiągnął medianę `16 530,63 sym./s` (`10×8`) i `15 029,84 sym./s` (`25×15`), podczas gdy w `NOGA_02_RSI` płaski worek surowych podgrafów `B1_StaticBagSubgraphs` zdegradował wynik do `3,33%` poniżej `B0_PrimitiveSearch` (`6,67%`) przez *utility problem*. | **`WYNIK WŁASNY`** (`NOGA_R0_SIM_VIEWER`, `TW-09`; `NOGA_02_RSI`, `TW-13`) | Reprezentować stany wszystkich par zadania jako wsadowe płaszczyzny bitowe (`int`) z grafem ilorazowym po sygnaturze obserwacyjnej oraz zastąpić płaski worek makr Archiwum Zdolności $\Delta\Phi$ (Quality-Diversity) + redukcją algebry. |
| `F4` | Saturacja równościowa (e-graphy / e-klasy z regułami przepisania $P_1 \equiv P_2$) pozwala zwijać wykładniczo wiele równoważnych wyrażeń w jeden węzeł i utrzymywać reprezentanta o minimalnym koszcie MDL. | **`Z PAMIĘCI — do weryfikacji bibliograficznej`** (Willsey et al. / `egg` — e-graphs & equality saturation) | Inspiracja dla grafu ilorazowego po wsadowej sygnaturze bitowej oraz autonomicznego wydobywania i weryfikacji tożsamości algebraicznych $P_1 \to P_2$ z fuzzingiem na $\ge 64$ sondach bitowych. |
| `F5` | Pętle uczenia bibliotecznego z anty-unifikacją abstrakcji wyższego rzędu i kompresją MDL (np. cykl wake–sleep w DreamCoder / LILO) umożliwiają kondensację powtarzalnych struktur programów w parametryzowane kombinatory funkcyjne. | **`Z PAMIĘCI — do weryfikacji bibliograficznej`** (Ellis et al., DreamCoder; Grand et al., LILO) | Inspiracja dla `SkillIR` z wyższego rzędu slotami funkcyjnymi $C(f, g)$ przyjmowanymi wyłącznie po przejściu `CausalMDLGuard` (bez sieci neuronowej w `OIE-Core`). |
| `F6` | Archiwa Quality-Diversity (MAP-Elites) chronią rzadkie, odmienne behawioralnie zdolności przed wyparciem przez jeden dominujący motyw o wysokiej częstości. | **`Z PAMIĘCI — do weryfikacji bibliograficznej`** (Mouret & Clune, MAP-Elites) | Inspiracja dla Archiwum Zdolności indeksowanego sygnaturą zmiany $\Delta\Phi$ zamiast jednowymiarowej półki `Top-K` po surowej częstości (eliminuje zatrucie półki z `TW-17`). |

---

## 3. Cmentarz zwiadu (4 odrzucone drogi)

1. **Surowy brute-force AST w C++/GPU bez ilorazowania stanów**: zmiana języka nie usuwa wykładniczego rozgałęzienia przestrzeni programów ani duplikatów semantycznych (większość losowych drzew daje ten sam stan obserwacyjny na parach zadania). Dodatkowo narusza niezmiennik czystego Pythona `3.12` (`dependencies = []`) wymagany przed ewentualnym `R5`.
2. **Nieograniczony płaski worek makr 0-argumentowych**: zarówno w `NOGA_02_RSI` (`B1 = 3,33% < B0 = 6,67%`), jak i w `NOGA_04_ARC_CSD` (`6/16` slotów półki `Gen1` zajętych wariantami `spur_se`) płaski worek wywołuje *utility problem* i wypycha rzadkie abstrakcje. Stanowi punkt odniesienia `B1_FlatMacroBag_TopFreq`, a nie architekturę docelową.
3. **Losowe mutacje kodu Pythona silnika**: niszczy determinizm, łamie weryfikowalność kosztu `primitive_batch_ops` i grozi obejściem ograniczeń przyrządu. Samomodyfikacja w `OIE-Core` jest ograniczona wyłącznie do czystej, weryfikowalnej algebry `SkillIR` i reguł redukcji $P_1 \to P_2$ sprawdzanych przez sondy bitowe.
4. **Czysto ciągłe błądzenie po błędzie pikselowym oraz ręczne dopisywanie operatorów `ARC-1` 2D za maszynę**: w zadaniach relacyjnych błąd pikselowy ma głębokie płaskowyże lokalne (często tożsamość $X \mapsto X$ ma $85\%–97\%$ zgodności komórek), a ręczne wpisywanie wysokopoziomowych funkcji 2D (lub generatorów kształtów pod `DEV_CALIB_20`) fałszuje tezę o samoorganizacji ontologii. Tę ścieżkę blokuje twardy strażnik `No-Seed & No-Recipe Guard`.

---

## 4. Karta kierunku `OIE-Core`

- **Rdzeń reprezentacji (`S_0` + wsadowe płaszczyzny bitowe)**: pojedyncza instrukcja operuje wsadowo na wektorze płaszczyzn bitowych (`int` per kolor `0..9`, w poprzek wszystkich par `train` zadania) z jednolitym deterministycznym licznikiem `primitive_batch_ops`.
- **Graf ilorazowy (*Quotient Forward Graph*)**: każdy węzeł jest identyfikowany przez dokładną wsadową sygnaturę bitową wyników na parach zadania; stany równoważne obserwacyjnie sklejają się w jedną klasę z reprezentantem o najmniejszym koszcie MDL, a równolegle wyłaniane są reguły redukcji $P_1 \to P_2$ (weryfikowane na $\ge 64$ sondach bitowych bez kontrprzykładów).
- **Anty-unifikacja kombinatorów wyższego rzędu (`SkillIR`)**: wyodrębnianie kombinatorów ze slotami funkcyjnymi $C(f, g)$ (np. parametryzowane domknięcia iteracyjne, mapowanie transformacji po nośnikach, kompozycje relacyjne), poddane bramce `CausalMDLGuard`.
- **Archiwum Zdolności $\Delta\Phi$**: indeksowanie odkrytych operatorów wektorem sygnatur zmian behawioralnych $\Delta\Phi$ zamiast płaskiej częstości, tak aby zachować różnorodność zdolności i zapobiec wypieraniu rzadkich operatorów.
- **Protokół `GoalContract`**: pełna izolacja interfejsu oceny celu od konkretnej domeny, gotowa do podpięcia kontraktów interaktywnych `ARC-AGI-3` / `ARC-AGI-4` bez przebudowy rdzenia.

---

## 5. Pozycje zaparkowane z wyzwalaczami (poza zakresem `NOGA_05_OIE_CORE`)

- **`R5_NEURO_INTUITION`** (`torch>=2.2`, lokalna hiper-heurystyka po sygnaturach $\Delta\Phi$ uczona od zera na snach filtrowanych przez `CausalMDLGuard`) — **wyzwalacz**: zamknięcie `NOGA_05_OIE_CORE` ze zweryfikowanym rdzeniem symbolicznym `inventor/oie/`.
- **`PHYSIS_2D_INTERACTIVE_INVENTION`** (aktywne eksperymentowanie w Trybie Naukowca $x^*$ i otwarte kontrakty funkcjonalne $G(s)$ pod `ARC-AGI-3` / `ARC-AGI-4`) — **wyzwalacz**: werdykt `NOGA_05_OIE_CORE` potwierdzający bierną ontogenezę kombinatorów wyższego rzędu.
