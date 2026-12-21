# RAPORT_01_HRA — Wyniki biegu konfirmacyjnego S1 nogi `NOGA_01_HRA`

- **Data UTC**: `2026-12-20`
- **Noga / Etap**: `NOGA_01_HRA` — etap `S1` (bieg konfirmacyjny)
- **Kontrakt**: `docs/legs/PRE_01_HRA.md` (`v1.0 — RATYFIKOWANY 2026-12-20`)
- **Artefakt główny**: `artifacts/s1_noga01_results.json`
- **Dziennik przebiegów konfirmacyjnych**: `docs/legs/DZIENNIK_01_HRA.md` (1 jednorazowy bieg na ziarnach `[101, 102, 103, 104, 105]`, zero strojenia na ziarnach konfirmacyjnych)
- **Status w Księdze Twierdzeń**: `ZATWIERDZONY PO AUDYCIE NIEZALEŻNYM — TW-03: PASS` (commit bazowy biegu S1: `b656a9b4`)

---

## 1. Werdykt i odczyt mechaniczny z kontraktu `PRE_01_HRA.md` (v1.0)

**Werdykt mechaniczny: `PASS` — na 5 zamrożonych ziarnach konfirmacyjnych `[101, 102, 103, 104, 105]` metoda `Inventor_HRA` osiągnęła `100,00%` w Fazie II (przewaga `+93,33 pp` nad `B0_ScratchSearch` i `+93,33 pp` nad `B1_RawTraceLib`) oraz autonomicznie odkryła w Fazie I oba klocki (`MemoryBrick` o randze $\ge 6$ oraz `InhibitBrick`) w `5 / 5` ziaren.**

Dosłowne zestawienie kryteriów z sekcji 4 kontraktu `PRE_01_HRA.md`:

| Warunek kontraktu `PRE_01_HRA.md` v1.0 | Wymagany próg | Wartość zmierzona | Spełniono |
|---|---|---|:---:|
| (a) Przewaga `Inventor_HRA` nad `B0_ScratchSearch` (Faza II) | $\ge \max(25.0\text{ pp},\; 2 \cdot \text{SD}_{\text{calibration}}) = 25.00\text{ pp}$ | **`+93.33 pp`** (`SD_diff = 6.9730 pp`) | **TAK** |
| (a) Przewaga `Inventor_HRA` nad `B1_RawTraceLib` (Faza II) | $\ge 25.00\text{ pp}$ (nawet dla zaostrzonego sparowanego $2 \cdot 6.973 = 13.95 \to 25.00\text{ pp}$) | **`+93.33 pp`** (`SD_diff = 6.9730 pp`) | **TAK** |
| (b) Autonomiczne odkrycie `MemoryBrick` ($\text{rank} \ge 6$) i `InhibitBrick` ($a \land \neg b$) w Fazie I | $\ge 4 / 5$ ziaren | **`5 / 5` ziaren** (`MemoryBrick` `L=6,8,12` + `InhibitBrick` `00->0, 10->1, 01->0, 11->0`) | **TAK** |
| Brak degradacji względem `B0` lub `B1` | $\ge 0.0\text{ pp}$ | `+93.33 pp` | **TAK** |

## 2. Siła próby i weryfikacja strażników uczciwości

- **Integralność strefy zamrożonej**: `judges/integrity.py::verify_frozen_judges()` zwróciło `(True, [])` przed i po biegu konfirmacyjnym; żaden plik w `judges/`, `sim/grid.py`, `docs/legs/PRE_01_HRA.md` ani wcześniejszych raportach nie był modyfikowany.
- **Zero darmowych symulacji (strażnik AST `tests/test_s1_inventor_hra.py`)**: przeskanowano wszystkie pliki `.py` w `inventor/` — zero importów `simulate_bitboard` / `simulate_reference` i zero wywołań `.simulate(...)` poza jednym kontrolowanym miejscem `self._budgeted_sim.simulate(...)` w `inventor/adapter.py`.
- **Zero przecieku nazw semantycznych**: strażnik AST potwierdził brak odwołań do `task_id`, `family`, `description` i nazw portów (`RESET`, `MASK`, `MUTE`, `SEL`, `CTRL`, `C1`, `C2`, `A1`, `A2`) w całym silniku (`adapter.py`, `base_search.py`, `hra_discovery.py`, `composer.py`, `router.py`). Dodatkowo test anonimizacji (przemianowanie portów na `P0`, `P1`, `Q0`, `Q1` i `task_id="ANON"`) przeszedł z wynikiem `1/1` na `hidden_cases` dla `E1_2_mem8_reset`, `E2_1_inhibit`, `E2_4_demux` oraz `E3_2_non_destructive_mute_mem8`.
- **Pusty start biblioteki**: `assert len(agent.library) == 0` przed Fazą I w każdym ziarnie; oba klocki odkrywane są w budżecie `3 000` symulacji/zadanie Fazy I.
- **Parytet baseline'ów**: wspólny silnik `BaseGraphSearch` rozwiązał `4/4` zadań Fazy I we wszystkich 25 przebiegach (`5 metod × 5 ziaren`), a w Fazie II zarówno `B0_ScratchSearch`, jak i `B1_RawTraceLib` potrafiły losowo rozwiązać pojedyncze zadania (m.in. `E2_1_inhibit`, `E1_1_mem6_reset`, a na ziarnie `102` nawet `E3_2_non_destructive_mute_mem8`), co potwierdza, że baseline'y nie są „słomianymi kukłami”.

## 3. Pełna tabela wyników: 5 metod × 5 ziaren konfirmacyjnych

### 3.1. Odsetek zaliczonych zadań Fazy II (`12` zadań egzaminacyjnych, ocena binarna na `hidden_cases`)

| Metoda | Seed `101` | Seed `102` | Seed `103` | Seed `104` | Seed `105` | Średnia Fazy II | SD [pp] | Śr. wywołań Fazy II | Odkrycie obu klocków (Faza I) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_ScratchSearch` | `1/12` (`8.33%`) | `2/12` (`16.67%`) | `0/12` (`0.00%`) | `1/12` (`8.33%`) | `0/12` (`0.00%`) | **`6.67%`** | `6.973` | `67 338` | `0 / 5` |
| `B1_RawTraceLib` | `0/12` (`0.00%`) | `2/12` (`16.67%`) | `0/12` (`0.00%`) | `1/12` (`8.33%`) | `1/12` (`8.33%`) | **`6.67%`** | `6.973` | `67 331` | `0 / 5` |
| `Abl_NoResidual` | `1/12` (`8.33%`) | `2/12` (`16.67%`) | `0/12` (`0.00%`) | `1/12` (`8.33%`) | `0/12` (`0.00%`) | **`6.67%`** | `6.973` | `67 338` | `0 / 5` (`Mem: 5/5`, `Inh: 0/5`) |
| `Abl_NoExapt` | `4/12` (`33.33%`) | `5/12` (`41.67%`) | `4/12` (`33.33%`) | `5/12` (`41.67%`) | `4/12` (`33.33%`) | **`36.67%`** | `4.568` | `45 640` | `0 / 5` (`Mem: 0/5`, `Inh: 5/5`) |
| **`Inventor_HRA`** | **`12/12` (`100.00%`)** | **`12/12` (`100.00%`)** | **`12/12` (`100.00%`)** | **`12/12` (`100.00%`)** | **`12/12` (`100.00%`)** | **`100.00%`** | **`0.000`** | **`75`** | **`5 / 5`** (`Mem: 5/5`, `Inh: 5/5`) |

### 3.2. Sparowane różnice po ziarnach i Faza I

- **Faza I (`4` zadania rozruchowe)**: wszystkie 5 metod uzyskało **`4/4` (`100,00%`)** na wszystkich 5 ziarnach (`Inventor_HRA` zużywał średnio `125,6` wywołań symulatora łącznie na 4 zadania Fazy I wraz z oboma silnikami ciekawości).
- **Sparowane różnice `Inventor_HRA − B0_ScratchSearch`**: `[+91.67, +83.33, +100.00, +91.67, +100.00] pp` → średnia **`+93.33 pp`**, `SD = 6.9730 pp`.
- **Sparowane różnice `Inventor_HRA − B1_RawTraceLib`**: `[+100.00, +83.33, +100.00, +91.67, +91.67] pp` → średnia **`+93.33 pp`**, `SD = 6.9730 pp`.
- **Kontrola odkrycia klocków w Fazie I (`Inventor_HRA`)**: na każdym z 5 ziaren Silnik A (Berlekamp-Massey + macierz Hankela nad GF(2)) wykrył i zweryfikował superpozycję dla `L=6 (rank=6)`, `L=8 (rank=8)` oraz `L=12 (rank=12)` (uogólniając parametryczne cykle pamięci po 2 niezależnych okresach parzystych), a Silnik B wykrył anomalię rezydualną $r(t)=1$ i potwierdził lokalną tabelę prawdy `00->0, 10->1, 01->0, 11->0` dla `InhibitBrick`.

## 4. Odstępstwa od kontraktu i aneksy

- Brak odstępstw od kontraktu `docs/legs/PRE_01_HRA.md` (`v1.0`). Nie wystawiono żadnego aneksu `ANEKS_01_HRA-*`.
- Całe strojenie geometrii routera (`router.py`) odbyło się wyłącznie przed biegiem konfirmacyjnym, na ziarnach deweloperskich `7` i `13`.

## 5. Znaleziska eksploracyjne i ślady dla wizualizatora

1. **Podwójna dysocjacja w ablacjach**: sama egzaptacja pamięci (`Abl_NoResidual`: `6,67%`) nie poprawia wyniku ponad `B0` (`6,67%`), ponieważ wszystkie 12 zadań Fazy II wymaga co najmniej jednej operacji nieliniowej; samo odkrycie bramki `INHIBIT` (`Abl_NoExapt`: `36,67%`) rozwiązuje niezawodnie rodzinę kombinacyjną `E2` (`4/12`), ale zatrzymuje się na 8 zadaniach stanowo-bramkowych (`E1`, `E3`). Dopiero połączenie obu silników w `Inventor_HRA` daje skok do `100,00%` przy ok. **`900×`** mniejszym zużyciu wywołań symulatora w Fazie II (`75` vs `67 338`).
2. **Uczciwe granice obecnej kompozycji**: obecna gramatyka `inventor/composer.py` obejmuje kompozycje kombinacyjne głębokości $\le 2$ oraz jednopętlowe układy stanowe (`pre_mask`, `loop_gate`, `post_mute`, `post_demux`) z udziałem odkrytych klocków. Nie obejmuje jeszcze sprzężonych automatów wielopętlowych (np. liczników binarnych / 2 sprzężonych pętli) ani syntezy dowolnie głębokich obwodów boolowskich.
3. **Ślady gotowe do obejrzenia na „Stole Odkryć” (`viewer/`)** (ziarno `101`, każdy `< 11 KB`):
   - `artifacts/trace_s1_seed101_E1_3.json` (`7 697` B, `E1_3_mem12_reset`, `passed=1`),
   - `artifacts/trace_s1_seed101_E2_4.json` (`9 160` B, `E2_4_demux`, `passed=1`),
   - `artifacts/trace_s1_seed101_E3_3.json` (`10 101` B, `E3_3_masked_mem8_with_reset`, `passed=1`),
   - `artifacts/trace_s1_seed101_E3_4.json` (`9 818` B, `E3_4_switched_mem8_demux`, `passed=1`).
   - Zgodnie z zasadą uczciwego demo sprawdzono wszystkie 12 zadań Fazy II dla ziarna `101`: żadne zadanie nie zakończyło się porażką (`0` porażek), stąd nie powstał plik `trace_s1_seed101_FAIL_*.json`.

## 6. Rozliczenie predykcji (`KSIEGA_PREDYKCJI.md`)

- **Predykcja `P(PASS) = 0.78`** → wynik **`PASS`** (wynik Briera: $(1 - 0.78)^2 = 0.0484$).
- **Przedziały Fazy II**:
  - `B0_ScratchSearch`: prognoza `0–10%` → wynik **`6,67%`** (w przedziale ✓),
  - `B1_RawTraceLib`: prognoza `0–15%` → wynik **`6,67%`** (w przedziale ✓),
  - `Abl_NoResidual`: prognoza `5–25%` → wynik **`6,67%`** (w przedziale ✓),
  - `Abl_NoExapt`: prognoza `20–38%` → wynik **`36,67%`** (w przedziale ✓),
  - `Inventor_HRA`: prognoza `58–92%` (`>=4/5` obu klocków) → wynik **`100,00%`** (`5/5` obu klocków) — przekroczenie górnej granicy prognozy o `+8,00 pp` (ostrożna prognoza przed biegiem przeszacowała ryzyko niepowodzenia trasowania planarnego w `E2_2`/`E3_3`/`E3_4`).

## 7. Rekomendowany jeden krok dalej

Po niezależnym audycie migawki `AUDIT_SNAPSHOT.txt` i ewentualnym zatwierdzeniu wpisu `TW-03` w `KSIEGA_TWIERDZEN.md` rekomendowanym kolejnym krokiem jest otwarcie fazy `RECON` nowej nogi (trudniejszy zestaw zadań wielopętlowych / wyższych funkcji boolowskich lub `NOGA_02_RSI` z `Parking` w `KATALOG_NOG.md`, wykorzystująca już wbudowane haki `OperatorRegistry` w `inventor/adapter.py`).

## 8. Wnioski z audytu niezależnego (granice zakresu `TW-03`)

Niezależny audyt migawki `AUDIT_SNAPSHOT.txt` dla commita `b656a9b4` zatwierdził mechaniczny werdykt `PASS` wobec kontraktu `docs/legs/PRE_01_HRA.md` (`v1.0`), wskazując jednocześnie trzy ścisłe granice zakresu twierdzenia `TW-03`, które wyznaczają kierunek kolejnych nóg badawczych:

1. **Konstrukcyjna sonda 3-ścieżkowa w `inventor/hra_discovery.py`**: ekstrakcja bramki `INHIBIT` w Silniku B weryfikuje anomalię rezydualną $r(t)=1$ oraz pełną tabelę prawdy na prawdziwym `BudgetedSimulator`, lecz samą geometrię sondy interferencyjnej dostarcza ręcznie zakodowany konstruktor `_build_local_three_path_probe`. Twierdzenie `TW-03` nie dowodzi zatem samorzutnego wynalezienia topologii sondy z czystego przeszukiwania grafów.
2. **Predefiniowane gniazda kompozycji i tożsamość `AND` w `inventor/composer.py` / `inventor/router.py`**: mimo pełnej ślepoty na nazwy zadań i portów, przestrzeń syntezy symbolicznej korzysta z ludzkiego rusztowania gniazd (`pre_mask`, `loop_gate`, `post_mute`, `post_demux`) oraz wbudowanej dekompozycji `AND = a XOR INHIBIT(a, b)`. Nie stanowi to jeszcze w pełni otwartego odkrywania gramatyki kompozycyjnej bez ręcznych szablonów gniazd.
3. **Bezkosztowy przesiew symboliczny przez `TaskHandle.check_case_set` oraz nasycenie sufitu Fazy II**: synteza symboliczna odpytuje publiczny predykat `TaskHandle.check_case_set` bez obciążania budżetu symulacji fizycznych (co było dozwolone kontraktem `PRE_01_HRA v1.0`), a wynik `100,00%` we wszystkich `5/5` ziaren oznacza osiągnięcie sufitu obecnego 12-zadaniowego egzaminu Fazy II. Kolejna noga (`NOGA_02_RSI` / trudniejszy egzamin wielopętlowy) powinna usunąć rusztowanie ręcznych gniazd i podnieść poprzeczkę poza obecny sufit.
