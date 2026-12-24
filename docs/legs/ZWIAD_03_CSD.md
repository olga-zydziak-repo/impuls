# ZWIAD_03_CSD — Zwiad przed otwarciem nogi `NOGA_03_CSD`

- **Data UTC**: `2026-12-24`
- **Etap**: Zwiad strategiczny po zamknięciu `NOGA_02_RSI` (`TW-13: PASS`, commit `043c63c5`) i przed ratyfikacją `docs/legs/PRE_03_CSD.md` (`v1.0`)
- **Cel zwiadu**: oddzielenie zweryfikowanych faktów z przebiegów własnych od hipotez z pamięci, porównanie kandydatów na trzecią nogę badawczą oraz jawne odnotowanie odrzuconych ślepych uliczek.

---

## 1. Baza faktów przed pomysłami

| ID | Status źródłowy | Zweryfikowany fakt / obserwacja | Źródło w repozytorium lub literaturze |
|---|---|---|---|
| `F1` | **`WYNIK WŁASNY`** | W biegu konfirmacyjnym S1 `NOGA_02_RSI` ablacja `Abl_NoHeuristicPruning` (`56,67%`, `34/60`, `2 055,3` wyw./zal.) przewyższyła pełnego `Inventor_RSI_Gen2` (`51,66%`, `31/60`, `1 354,1` wyw./zal.) o `+5,01 pp`. Przyczyną dysocjacji była polityka `CaseOrderPolicy`, która przesuwała gęste próby `mute`/`switch` na krok `0` kolejki `evaluate_public(..., early_stop=True)` i przez wczesne zatrzymanie zabijała pośrednie obwody dwupętlowe zanim zdążyły zostać rozbudowane w `R3_1_dual_loop_6_8_mute` (`Gen2: 0/5` vs `Abl_NoHeur: 3/5`) oraz `R3_4_switched_mem8_demux` (`Gen2: 0/5` vs `Abl_NoHeur: 1/5`). | `docs/legs/RAPORT_02_RSI.md` (sekcje 3.3, 5, 7), `artifacts/s1_noga02_results.json`, `KSIEGA_TWIERDZEN.md` (`TW-13`) |
| `F2` | **`WYNIK WŁASNY`** | Zadanie `R1_2_mux_2to1` uzyskało `0/5` we wszystkich 6 metodach `NOGA_02_RSI` (w tym `Abl_NoHeuristicPruning` i `Inventor_RSI_Gen2`). Globalny ranking skalarny oparty o uśrednioną dokładność bitową odrzuca rozłączne pół-obwody realizujące pojedynczą gałąź $(P_0 \land \neg P_2)$ albo $(P_1 \land P_2)$, ponieważ kandydat rozwiązujący czysto jedną gałąź przegrywa z trywialnym przybliżeniem jednostronnym i wypada z wąskiej wiązki (`beam_size = 4`) zanim powstanie gałąź dopełniająca. | `docs/legs/RAPORT_02_RSI.md` (sekcje 3.3, 5.4), `artifacts/s1_noga02_results.json` |
| `F3` | **`WYNIK WŁASNY`** | Moduł `inventor/rsi/compiler.py` (linie `604–715`) zawiera zakodowaną ręcznie przez programistę lokalną kanonizację symetrii 3-wejściowej `_contract_symmetric_fork_neck`, która skraca wspólny pień symetrycznego rozwidlenia podczas ekstrakcji motywu węzła kolizyjnego. Audyt niezależny `TW-13` wskazał tę regułę jako jawną granicę autonomii kompilatora `NOGA_02_RSI`. | `inventor/rsi/compiler.py`, `docs/legs/RAPORT_02_RSI.md` (sekcja 7.2), `KSIEGA_TWIERDZEN.md` (`TW-13`) |
| `F4` | **`WYNIK WŁASNY`** | W silniku `inventor/rsi/` nie istnieje wyuczony model wagowy na strukturze grafu lub trajektoriach filtrujący mutacje przed wywołaniem symulatora (poza prostym bandytą `OperatorBanditPolicy` na poziomie nazw całych operatorów oraz płytkim `HeuristicAST` ograniczonym do `Clamp(-0.08, 0.16)` nad `H_0`). | `inventor/rsi/heuristics.py`, `inventor/rsi/engine.py`, `docs/legs/RAPORT_02_RSI.md` (sekcja 4.2, 7.3) |
| `F5` | **`Z PAMIĘCI — do weryfikacji`** | W literaturze syntezy programów i algorytmów ewolucyjnych znane są trzy techniki pokonywania zwodniczych skalarnych funkcji celu oraz dekompozycji na podproblemy: *lexicase selection* (Spector, 2012 — selekcja rodziców po podzbiorach przypadków testowych bez agregacji skalarnej), *MAP-Elites* (Mouret & Clune, 2015 — archiwum elit indeksowane dyskretną charakterystyką behawioralną) oraz *STUN* (*Synthesis Through Unification*, Alur et al., 2015 — synteza osobnych rozwiązań częściowych dla rozłącznych podzbiorów specyfikacji i ich unifikacja). Wymagają weryfikacji bibliograficznej przed cytowaniem w publikacjach zewnętrznych. | Literatura zewnętrzna (status: `Z PAMIĘCI — do weryfikacji`) |

---

## 2. Trzy karty kierunków badawczych

### Karta 1 — `NOGA_03_CSD` (*Coalition Subgoal Discovery & Local Superoptimization*) — **WYBRANA**
- **Idea główna**:
  1. Całkowite usunięcie ręcznej kanonizacji `_contract_symmetric_fork_neck` (egzekwowane strażnikiem AST dla `inventor/csd/`) i zastąpienie jej płatną, bezszablonową lokalną superoptymalizacją motywów z budżetu `CsdBudgetedSimulator`.
  2. Archiwum elit `CaseCoalitionArchive` indeksowane maską bitową zaliczonych przypadków jawnych $M \in \{0,1\}^6$ (inspirowane MAP-Elites / lexicase z `F5`), dzięki któremu pół-obwody zaliczające rozłączne podzbiory przypadków jawnych (np. gałąź `P2=0` vs gałąź `P2=1`, albo pętla w trybie `hold` vs tor `mute`) nie wypychają się nawzajem z wąskiej wiązki (adresuje `F1` i `F2`).
  3. Operator synchronicznej fuzji dopełniających się pół-obwodów `FuseSubgoalElitesOp` łączący elity o komplementarnych maskach $M_a, M_b$ z dopasowaniem opóźnień (adresuje `F2` i barierę wielogałęziową `MUX 2->1` / `MAJ3`).
- **Siła testu i wykonalność**: czysty stdlib Python `>=3.12`, pełna porównywalność w jednym przyrządzie zarówno z `B1_RSI_Gen2`, jak i z najmocniejszym wariantem z `NOGA_02_RSI` (`B2_StrongestNoga02_NoHeur`), oraz 4 nowe zadania `R4_COALITION` zaprojektowane specjalnie pod fuzję wielogałęziową i złożone wyciszenia.
- **Decyzja**: **WYBRANA** jako jedyna otwarta noga badawcza (`PRE_03_CSD.md`).

### Karta 2 — `NOGA_03_FREEPLAY` (eksploracja bez zadań / *empowerment*) — **ZAPARKOWANA**
- **Idea główna**: faza autonomicznego „wolnego eksperymentowania” bez narzuconych zadań Fazy I, maksymalizująca osiągalność stanów lub *empowerment* na pustej planszy przed przystąpieniem do egzaminu Fazy II.
- **Powód zaparkowania**: brak rozwiązania kluczowego wąskiego gardła `F1`/`F2` (składania wielogałęziowego i fuzji pół-obwodów pod presją budżetu) oraz wysokie ryzyko trywialnej maksymalizacji metryki wewnętrznej bez przełożenia na wynik binarny egzaminu. Pozostaje na liście `Parking` (`KATALOG_NOG.md`: `wolna_zabawa_empowerment`).

### Karta 3 — `NOGA_03_SURROGATE` (wyuczony model wagowy grafów i parzystości) — **ZAPARKOWANA**
- **Idea główna**: lekki model surogatowy w czystym stdlib (np. cechy Weisfeilera–Lehmana + niezmienniki parzystości ścieżek + regresja logistyczna/liniowa online) filtrujący kandydatów mutacji przed wydaniem wywołania `CsdBudgetedSimulator` (adresuje `F4`).
- **Powód zaparkowania**: w pierwszej kolejności należy rozwiązać strukturalną barierę reprezentacji i kompozycji (`F1`–`F3`), ponieważ samo filtrowanie mutacji nie generuje brakującego operatora fuzji rozłącznych gałęzi. Dodana do sekcji `Parking` w `KATALOG_NOG.md` jako `surrogate_wl_parity` z wyzwalaczem powrotu: zamknięcie `NOGA_03_CSD`.

---

## 3. Cmentarz odrzuconych pomysłów

| Odrzucony pomysł | Powód odrzucenia |
|---|---|
| **Naiwna maksymalizacja entropii bitboardu** | W automacie `exactly_one` chaotyczne kolizje i przypadkowe pętle łatwo generują wysoką entropię bitową bez jakiejkolwiek spójności wejście–wyjście; metryka jest podatna na *reward hacking* i marnuje budżet symulatora. |
| **Przedwczesny skok do `torch` (`GNN_R5`) bez domknięcia sufitu stdlib** | Narusza dyscyplinę faz projektu (`pyproject.toml` pozostaje z `dependencies = []` dla `R0`–`R4`) i zamazuje przyczynę zysku między architekturą poszukiwania a ciężarem sieci neuronowej. |
| **Losowe przepisywanie AST Pythona w `engine.py`** | Wysoki odsetek niepoprawnego lub semantycznie pustego kodu przy koszcie ewaluacji całego przebiegu zadania; nieproporcjonalnie niski stosunek sygnału do szumu w budżecie `4 000–8 000` symulacji/zadanie. |
| **Siłowe mnożenie budżetu symulacji** | Zamiast pokonać jakościową barierę `F1`/`F2` (odrzucanie rozłącznych pół-obwodów i utrata pętli przez wczesny `early_stop`), jedynie maskowałoby ją czasem obliczeń CPU i zrywało parytet budżetowy względem `NOGA_02_RSI`. |
