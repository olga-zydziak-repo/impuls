# RAPORT_02_RSI — Wyniki biegu konfirmacyjnego S1 nogi `NOGA_02_RSI`

- **Data UTC**: `2026-12-21`
- **Noga / Etap**: `NOGA_02_RSI` — etap `S1` (jednorazowy bieg konfirmacyjny)
- **Kontrakt**: `docs/legs/PRE_02_RSI.md` (`v1.0 — RATYFIKOWANY 2026-12-21`)
- **Artefakt główny**: `artifacts/s1_noga02_results.json`
- **Dziennik przebiegów konfirmacyjnych**: `docs/legs/DZIENNIK_02_RSI.md` (1 jednorazowy bieg na zamrożonych ziarnach `[201, 202, 203, 204, 205]`; całe strojenie i diagnostyka odbyły się przed konfirmacją wyłącznie na ziarnach deweloperskich `11`, `17`, `23`)
- **Status w Księdze Twierdzeń**: `ZATWIERDZONY PO AUDYCIE NIEZALEŻNYM — TW-13: PASS (commit biegu S1: 043c63c5)`

---

## 1. Werdykt i odczyt mechaniczny z kontraktu `PRE_02_RSI.md` (v1.0)

**Werdykt mechaniczny: `PASS` — na 5 świeżych, zamrożonych ziarnach konfirmacyjnych `[201, 202, 203, 204, 205]` metoda `Inventor_RSI (Gen2)` uzyskała średnio `51.66%` (`31/60`) na 12-zadaniowym egzaminie Fazy II, pokonując `B0_PrimitiveSearch` o `+45.00 pp` (próg `25.00 pp`) oraz `B1_StaticBagSubgraphs` o `+48.33 pp` (próg `21.73 pp`), przy zachowaniu ostrej krzywej pokoleniowej `Gen0 (6.67%) < Gen1 (46.67%) < Gen2 (51.66%)` i redukcji kosztu na zaliczone zadanie o `-39.3%` (`1 354.10` vs `2 231.75` wywołań symulatora).**

Jednocześnie raport odnotowuje istotny, uczciwy wynik ablacyjny (sekcja 5): dominującym źródłem przyrostu skuteczności jest **Poziom (a)** (kompilacja pinowych makro-operatorów `SpliceMotifOp`), ponieważ ablacja `Abl_NoHeuristicPruning` uzyskała wyższy średni wynik Fazy II (`56.67%`, `34/60`) kosztem znacznie większej liczby wywołań na zaliczone zadanie (`2 055.32` vs `1 354.10` w `Gen2`, tj. `-34.1%` kosztu po włączeniu Poziomu b).

Dosłowne zestawienie kryteriów z sekcji 4 kontraktu `docs/legs/PRE_02_RSI.md` (`v1.0`, przy kalibracji S0 `SD_calibration_02 = 6.9730 pp`):

| Warunek kontraktu `PRE_02_RSI.md` v1.0 | Wymagany próg | Wartość zmierzona | Spełniono |
|---|---|---|:---:|
| **(a)** Przewaga `Inventor_RSI (Gen2)` nad `B0_PrimitiveSearch` (Faza II) | $\ge \max(25.0\text{ pp},\; 2 \cdot \text{SD}_{\text{calibration\_02}}) = 25.00\text{ pp}$ | **`+45.00 pp`** (`SD_paired_diff = 17.2817 pp`; per ziarno: `[+16.66, +58.33, +50.00, +41.67, +58.33]`) | **TAK** |
| **(b)** Przewaga `Inventor_RSI (Gen2)` nad `B1_StaticBagSubgraphs` (Faza II) | $\ge \max(16.67\text{ pp},\; 2 \cdot \text{SD}_{\text{paired\_diff\_B1}}) = 21.73\text{ pp}$ (`SD_diff = 10.8644 pp`) | **`+48.33 pp`** (per ziarno: `[+33.33, +50.00, +58.33, +41.67, +58.33]`) | **TAK** |
| **(c1)** Ostra krzywa pokoleniowa na egzaminie Fazy II | `mean(Gen2) > mean(Gen1) > mean(Gen0)` | **`51.66% > 46.67% > 6.67%`** (`31/60 > 28/60 > 4/60`) | **TAK** |
| **(c2)** Spadek średniej liczby wywołań symulatora na zaliczone zadanie vs `B0` | `calls_per_passed(Gen2) < calls_per_passed(B0)` | **`1 354.10 < 2 231.75`** (`-39.3%`; średnia po ziarnach: `1 372.99 < 1 801.17`; łączne wywołania Fazy II: `54 165.2 < 88 203.0`) | **TAK** |
| Brak degradacji globalnej (`Gen2 < B1` lub `Gen2 < Gen1`) | `degradation_detected == False` | `False` (`Gen2 > Gen1` o `+4.99 pp`, `Gen2 > B1` o `+48.33 pp`; odnotowano jednak 1 jednostkową regresję na ziarnie `201`: `33.33% < 50.00%`) | **TAK** |

---

## 2. Siła próby i weryfikacja strażników uczciwości

- **Integralność strefy zamrożonej (`judges/`)**: `judges/integrity.py::verify_frozen_judges()` zwróciło `(True, [])` przed i po biegu konfirmacyjnym (`frozen_judges_verified: true`). Wszystkie 5 oryginalnych sum SHA-256 `NOGA_01_HRA` oraz 3 zamrożone pliki `NOGA_02_RSI` w `judges/FROZEN_MANIFEST.json` pozostały nienaruszone. Nie zmodyfikowano żadnego pliku w `judges/`, `sim/`, `viewer/`, `pyproject.toml`, wcześniejszych plikach `NOGA_01_HRA` w `inventor/` ani kontraktach `PRE_*`.
- **Zero darmowych symulacji i zero dostępu do ukrytych pól (podwójny strażnik AST)**:
  - `tests/test_s0_noga02_rsi_judge.py::scan_rsi_source_for_violations` (zero naruszeń w całym `inventor/rsi/`): brak importów `_oracle_witnesses*`, `s0_calibration*`, `simulate_bitboard`, `simulate_reference`, starych modułów z ręcznym rusztowaniem (`inventor.composer`, `inventor.router`, `inventor.hra_discovery`), brak dostępu do `_hidden`, `_PRIVATE_SPECS`, `_private_eval_fn`, `_port_specs`.
  - `tests/test_s1_inventor_hra.py::scan_inventor_for_free_simulations` (zero naruszeń w całym `inventor/`): `inventor/rsi/adapter.py` deleguje wywołania `run_sim` przez `TaskBoardAdapter` (`inventor/adapter.py`) do tego samego obiektu `RsiBudgetedSimulator`, dzięki czemu każda symulacja płaci z limitu `4 000` (Faza I) / `8 000` (Faza II).
- **Zero nazw zadań, ról gniazd i zakodowanego konstruktora bramki `INHIBIT`**:
  - `tests/test_s1_noga02_rsi.py::scan_algo_file_for_semantic_or_slot_leaks` potwierdził brak odwołań do `.task_id`, `.round_name`, `.family`, `.description`, nazw zadań (`IA_1..R3_4`) oraz ról gniazd (`pre_mask`, `loop_gate`, `post_mute`, `post_demux`, `mux`, `half_adder`, `serial_lock`, `inhibit`, `demux`, `latch`) w plikach algorytmicznych (`adapter.py`, `primitives.py`, `compiler.py`, `heuristics.py`, `engine.py`).
  - Test niezmiennika `test_no_primitive_builds_two_arms_into_3_input_hub_in_one_move` potwierdził, że żaden strukturalny prymityw z `PrimitiveOperatorSet` nie podnosi stopnia wejściowego prostego przewodu z `1` do `>= 3` w jednym ruchu.
- **Pełny parytet startowy**: wszystkie 6 metod startują z identycznej wiązki (`beam_size = 4`), identycznych 6 prymitywów `PrimitiveOperatorSet`, pustej biblioteki motywów oraz deterministycznego generatora RNG `(seed, task_index)` gwarantującego bitową tożsamość `Gen0` i `B0_PrimitiveSearch`.
- **Środowisko i czas biegu**: Python `3.12.10`, czysty stdlib (`dependencies = []`), `Windows-11`, CPU `Intel64`, całkowity czas jednorazowego biegu 6 metod × 5 ziaren: `1 125.457 s` (`18 min 45 s`).

---

## 3. Pełna tabela wyników: 6 metod × 5 ziaren konfirmacyjnych `[201..205]`

### 3.1. Odsetek zaliczonych zadań Fazy II (`12` zadań egzaminacyjnych, ocena binarna `0/1` na `public + hidden`)

| Metoda | Seed `201` | Seed `202` | Seed `203` | Seed `204` | Seed `205` | Łącznie (`N=60`) | Średnia Fazy II | SD [pp] | Śr. wywołań Fazy II | Wywołania / zaliczone (ważone) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_PrimitiveSearch` (`Gen0`) | `2/12` (`16.67%`) | `0/12` (`0.00%`) | `1/12` (`8.33%`) | `1/12` (`8.33%`) | `0/12` (`0.00%`) | `4 / 60` | **`6.67%`** | `6.9730` | `88 203.0` | `2 231.75` |
| `B1_StaticBagSubgraphs` | `0/12` (`0.00%`) | `1/12` (`8.33%`) | `0/12` (`0.00%`) | `1/12` (`8.33%`) | `0/12` (`0.00%`) | `2 / 60` | **`3.33%`** | `4.5625` | `92 071.8` | `1 862.00` |
| `Abl_NoMacroMinimization` | `3/12` (`25.00%`) | `3/12` (`25.00%`) | `0/12` (`0.00%`) | `1/12` (`8.33%`) | `1/12` (`8.33%`) | `8 / 60` | **`13.33%`** | `11.1811` | `76 181.6` | `2 305.12` |
| `Abl_NoHeuristicPruning` | `7/12` (`58.33%`) | `6/12` (`50.00%`) | `6/12` (`50.00%`) | `8/12` (`66.67%`) | `7/12` (`58.33%`) | `34 / 60` | **`56.67%`** | `6.9730` | `55 280.8` | `2 055.32` |
| `Inventor_RSI_Gen1` | `6/12` (`50.00%`) | `3/12` (`25.00%`) | `7/12` (`58.33%`) | `6/12` (`50.00%`) | `6/12` (`50.00%`) | `28 / 60` | **`46.67%`** | `12.6374` | `54 815.2` | **`1 267.64`** |
| **`Inventor_RSI_Gen2`** | `4/12` (`33.33%`) | `7/12` (`58.33%`) | `7/12` (`58.33%`) | `6/12` (`50.00%`) | `7/12` (`58.33%`) | **`31 / 60`** | **`51.66%`** | `10.8652` | **`54 165.2`** | **`1 354.10`** |

### 3.2. Krzywa pokoleniowa `Gen0 -> Gen1 -> Gen2` oraz Faza I (`ROUND_IA`, `ROUND_IB`)

- **Krzywa pokoleniowa na egzaminie Fazy II**:
  - `Gen0` (`B0_PrimitiveSearch`): **`6.67%`** (`4/60`, `2 231.75` wyw./zal.),
  - `Gen1` (warsztat zamrożony po `ROUND_IA`): **`46.67%`** (`28/60`, `+40.00 pp` vs `Gen0`, `1 267.64` wyw./zal.),
  - `Gen2` (pełny warsztat po `ROUND_IA + ROUND_IB`): **`51.66%`** (`31/60`, `+4.99 pp` vs `Gen1`, `+45.00 pp` vs `Gen0`, `1 354.10` wyw./zal.).
- **Postęp w Fazie I (`Inventor_RSI`)**:
  - `ROUND_IA` (`4` zadania elementarne): ziarna `201..205` zaliczyły kolejno `3/4, 4/4, 4/4, 3/4, 3/4` (łącznie `17/20 = 85.00%`). Na **każdym z `5/5` ziaren** skompilowano 5-krawędziowy `FactoredHubMotif` (`M1_hub_2_0`, `2×3`, `sync=[0, -1]`) oraz 6-krokowy cykl `M1_core_0` (`6` krawędzi); na `4/5` ziaren dodatkowo 8-krokowy cykl `M1_core_3` (`8`–`17` krawędzi).
  - `ROUND_IB` (`4` zadania pośrednie): w porównaniu z `B1_StaticBagSubgraphs` (`0/4, 0/4, 0/4, 0/4, 1/4` = `1/20 = 5.00%`), `Inventor_RSI` uzbrojony w skompilowane motywy `Gen1` rozwiązał kolejno `3/4, 3/4, 4/4, 2/4, 4/4` (łącznie **`16/20 = 80.00%`**, 16× więcej niż `B1` w tym samym budżecie `4 000` wywołań/zadanie!), kompilując motywy 2. rzędu (`Gen2`) na każdym z `5/5` ziaren.

### 3.3. Rozbicie po 12 zadaniach Fazy II (liczba zaliczeń na 5 ziarnach)

| Zadanie Fazy II | Rodzina | `B0` | `B1` | `Abl_NoMacro` | `Abl_NoHeur` | `Gen1` | `Gen2` |
|---|---|---:|---:|---:|---:|---:|---:|
| `R1_1_demux_1to2` | `R1` | `0/5` | `0/5` | `2/5` | `4/5` | `4/5` | `3/5` |
| `R1_2_mux_2to1` | `R1` | `0/5` | `0/5` | `0/5` | `0/5` | `0/5` | `0/5` |
| `R1_3_gated_xor` | `R1` | `1/5` | `0/5` | `0/5` | `4/5` | `4/5` | **`5/5`** |
| `R1_4_half_adder` | `R1` | `0/5` | `0/5` | `0/5` | `2/5` | `2/5` | **`3/5`** |
| `R2_1_mem8_reset_shifted` | `R2` | `1/5` | `0/5` | `1/5` | **`5/5`** | `3/5` | **`5/5`** |
| `R2_2_sr_oscillator_latch8` | `R2` | `0/5` | `0/5` | `2/5` | **`5/5`** | `4/5` | **`5/5`** |
| `R2_3_non_destructive_mute_mem6` | `R2` | `1/5` | `2/5` | `1/5` | `2/5` | `1/5` | **`3/5`** |
| `R2_4_masked_mem8_with_reset` | `R2` | `0/5` | `0/5` | `1/5` | `2/5` | `3/5` | `1/5` |
| `R3_1_dual_loop_6_8_mute` | `R3` | `1/5` | `0/5` | `0/5` | **`3/5`** | `0/5` | `0/5` |
| `R3_2_serial_lock_101` | `R3` | `0/5` | `0/5` | `1/5` | `1/5` | `2/5` | `1/5` |
| `R3_3_pulse_width_2_filter` | `R3` | `0/5` | `0/5` | `0/5` | **`5/5`** | **`5/5`** | **`5/5`** |
| `R3_4_switched_mem8_demux` | `R3` | `0/5` | `0/5` | `0/5` | `1/5` | `0/5` | `0/5` |
| **Razem (`N=60`)** | `R1+R2+R3` | **`4/60`** | **`2/60`** | **`8/60`** | **`34/60`** | **`28/60`** | **`31/60`** |

---

## 4. Przegląd samodoskonalenia warsztatu (Poziom a i Poziom b)

### 4.1. Skompilowane motywy 1. i 2. rzędu oraz przycięte operatory (`Inventor_RSI_Gen2`)

| Ziarno | Skompilowane (`Gen1` / `Gen2`) | Aktywne po przycięciu | Przycięte operatory (powód) | Motywy 2. rzędu (`Gen2`) |
|---:|---:|---:|---|---|
| `201` | `6` (`4` Gen1 / `2` Gen2) | `6` | *(brak — `M2_core_4` nie osiągnął progu `tasks_tried>=3`)* | `M2_core_4` (`24` kr., `7×4`, `hub=True`), `M2_core_5` (`10` kr., `4×3`, `cyc=6, hub=True`) |
| `202` | `6` (`4` Gen1 / `2` Gen2) | `6` | *(brak)* | `M2_core_4` (`18` kr., `6×4`, `hub=True`), `M2_core_5` (`10` kr., `4×3`, `cyc=6, hub=True`) |
| `203` | `5` (`4` Gen1 / `1` Gen2) | `4` | `M1_core_3` (`12` kr., `below_relative_utility_threshold`) | `M2_core_4` (`12` kr., `5×3`, `cyc=6, hub=True`) |
| `204` | `5` (`4` Gen1 / `1` Gen2) | `5` | *(brak)* | `M2_core_4` (`10` kr., `4×3`, `cyc=6, hub=True`) |
| `205` | `7` (`4` Gen1 / `3` Gen2) | `5` | `M1_core_1` (`16` kr.), `M1_core_3` (`17` kr.) (`below_relative_utility_threshold`) | `M2_core_4` (`18` kr., `6×3`, `hub=True`), `M2_core_5` (`10` kr., `cyc=6`), `M2_core_6` (`10` kr., `cyc=6`) |

Warto zwrócić uwagę na spójność odkryć w Poziomie (a): na **każdym** z 5 ziaren z nieoznaczonych zadań Fazy I wydestylowano identyczną kanoniczną bramkę kolizyjną `M1_hub_2_0` (`5` krawędzi, `2×3`, `sync=[0, -1]`) oraz 6-krokowy cykl `M1_core_0` (`6` krawędzi), a w `ROUND_IB` złożono motywy 2. rzędu łączące cykl 6-krokowy z węzłem nieliniowym (`10`–`12` krawędzi, `M2_core_4`/`M2_core_5`) oraz 2-pinowe rdzenie kombinacyjne 2. rzędu (`18`–`24` krawędzi). Aktywne przycinanie usunęło nadmiarowe, niskoużyteczne otoczki `Gen1` (`12`–`17` krawędzi) w `2/5` ziaren (`203` i `205`).

### 4.2. Wyewoluowane drzewa `HeuristicAST` oraz wagi `CaseOrderPolicy`

Heurystyka startowa w `Gen0` (oraz zamrożona w `B0`, `B1`, `Abl_NoHeuristicPruning`):
`H_0 = Sub(f_eval_acc, Mul(0.250, f_is_silent))`.

| Ziarno | Drzewo `HeuristicAST` po `ROUND_IA` (`Gen1`) | Drzewo `HeuristicAST` po `ROUND_IB` (`Gen2`) | Wagi `CaseOrderPolicy` (`density`, `all_zero`, `coinc`, `max_run`) |
|---:|---|---|---|
| `201` | `Add(H_0, Clamp(Sub(f_ports_viable_frac, f_has_cycle), -0.08, 0.16))` | `Add(H_0, Clamp(f_ports_viable_frac, -0.08, 0.16))` | `(+0.0220, -1.8000, +0.0221, +0.0694)` |
| `202` | `Add(H_0, Clamp(Max(f_ports_viable_frac, f_dead_end_ratio), -0.08, 0.16))` | `Add(H_0, Clamp(Max(f_ports_viable_frac, f_dead_end_ratio), -0.08, 0.16))` | `(+0.0137, -1.8000, +0.0134, +0.0466)` |
| `203` | `Add(H_0, Clamp(Sub(f_ports_viable_frac, f_dead_end_ratio), -0.08, 0.16))` | `Add(H_0, Clamp(Sub(f_ports_viable_frac, f_dead_end_ratio), -0.08, 0.16))` | `(+0.0001, -1.8000, -0.0000, +0.0002)` |
| `204` | `Add(H_0, Clamp(Sub(f_ports_viable_frac, f_has_cycle), -0.08, 0.16))` | `Add(H_0, Clamp(Sub(f_ports_viable_frac, f_dead_end_ratio), -0.08, 0.16))` | `(+0.0098, -1.8000, +0.0130, +0.0342)` |
| `205` | `Add(H_0, Clamp(Sub(f_ports_viable_frac, f_has_cycle), -0.08, 0.16))` | `Add(H_0, Clamp(Sub(f_ports_viable_frac, f_dead_end_ratio), -0.08, 0.16))` | `(+0.0259, -1.8000, +0.0186, +0.0536)` |

W `3/5` ziaren (`203`, `204`, `205`) ewolucja AST w `Gen2` zbiegła autonomicznie do czytelnego, nietrywialnego kształtu `Add(H_0, Clamp(Sub(f_ports_viable_frac, f_dead_end_ratio), -0.08, 0.16))`, usuwając przejściowe obciążenie `-f_has_cycle` z `Gen1` po rozwiązaniu zadań cyklicznych w `ROUND_IB`. Jednocześnie `CaseOrderPolicy` we wszystkich `5/5` ziaren spójnie nauczyła się przesuwać na koniec kolejki trywialne przypadki zerowe (`all_zero = -1.8000`) i preferować próby o wyższej aktywności wejść.

---

## 5. Analiza ablacji i uczciwe granice metody

1. **Prawdziwy *utility problem* pasywnego worka (`B1 = 3.33% < B0 = 6.67%`)**:
   Wklejanie całych, niezminimalizowanych obwodów Fazy I bez ekstrakcji pinów i dopasowania opóźnień nie tylko nie pomaga, ale **degraduje** szukanie poniżej `B0_PrimitiveSearch` (z `4/60` do `2/60`, przy wyższym średnim zużyciu wywołań `92 072` vs `88 203`). Stanowi to bezpośredni dowód, że skok do `51.66%` nie wynika z „zapamiętania kawałków Fazy I”, lecz z kompilacji relokowalnych motywów.
2. **Dysocjacja Poziomu (a) i Poziomu (b) — kluczowy, uczciwy wniosek z ablacji**:
   - **Sam Poziom (b)** (`Abl_NoMacroMinimization`: `13.33%`, `8/60`) przynosi umiarkowany zysk nad `B1` (`+10.00 pp`) i `B0` (`+6.66 pp`), lecz bez pinowej kompilacji makro-operatorów nie przekracza bariery głębszej kompozycji.
   - **Sam Poziom (a)** (`Abl_NoHeuristicPruning`: **`56.67%`**, `34/60`, `SD = 6.9730 pp`) jest **głównym motorem skuteczności** — a na 5 ziarnach konfirmacyjnych osiągnął wynik o **`+5.01 pp` (`+3` zadania) wyższy niż pełny `Inventor_RSI_Gen2` (`51.66%`, `31/60`)**! W szczególności `Abl_NoHeuristicPruning` rozwiązało trudne zadania `R3_1_dual_loop_6_8_mute` (`3/5`) i `R3_4_switched_mem8_demux` (`1/5`), których `Gen2` nie zaliczyło ani razu (`0/5`).
   - **Wkład i koszt uboczny Poziomu (b)** w połączeniu z Poziomem (a): włączenie `HeuristicAST`, `CaseOrderPolicy`, bandyty i przycinania wyraźnie poprawiło **efektywność próbek na zaliczone zadanie** — spadek z `2 055.32` (`Abl_NoHeuristicPruning`) do **`1 354.10`** (`Gen2`, redukcja o **`-34.1%`**) i `1 267.64` (`Gen1`, **`-38.3%`**). Ceną tej szybszej eksploatacji była jednak mniejsza eksploracja na zadaniach wielopętlowych (`R3_1`, `R3_4`), gdzie zmiana kolejności przypadków w `CaseOrderPolicy` oraz priorytetyzacja `f_ports_viable_frac` szybciej odrzucały pośrednie obwody dwupętlowe.
3. **Jednostkowa regresja na ziarnie `201` (`Gen2 = 33.33% < Gen1 = 50.00%`)**:
   Na ziarnie `201` w `ROUND_IB` skompilowany został 24-krawędziowy motyw `M2_core_4` (`522` próby, `0` popraw, `0` rozwiązań), który pozostał nieprzycięty, ponieważ był testowany na `< 3` zadaniach przed końcem rundy. W Fazie II rozwadniał pulę operatorów (w połączeniu z utratą terminu `-f_dead_end_ratio` w drzewie AST), powodując spadek z `6/12` (`Gen1`) do `4/12` (`Gen2`). Na pozostałych `4/5` ziaren (`202..205`) `Gen2 >= Gen1` (`+33.33 pp` na `202`, `0 pp` na `203` i `204`, `+8.33 pp` na `205`).
4. **Nierozwiązany sufit złożoności (`R1_2_mux_2to1`: `0/5` we wszystkich metodach)**:
   Multiplekser 3-wejściowy `Q0 = (P0 AND NOT P2) OR (P1 AND P2)` (`14×9`) nie został rozwiązany przez żadną z 6 metod w budżecie `8 000` wywołań (wymaga jednoczesnego zsynchronizowania dwóch równoległych gałęzi nieliniowych o głębokości 2 i 3). Również `R3_1` (`0/5` dla `Gen2`) i `R3_4` (`0/5` dla `Gen2`) pozostają wyraźną granicą bieżącego silnika bez dalszego doskonalenia Poziomu (b) i wieloetapowej dekompozycji.

---

## 6. Odstępstwa, rozliczenie predykcji i ślady dla wizualizatora (`viewer/`)

- **Odstępstwa od kontraktu**: brak. Nie wystawiono żadnego aneksu `ANEKS_02_RSI-*`.
- **Rozliczenie predykcji (`KSIEGA_PREDYKCJI.md`)**:
  - Predykcja zapisana przed S1: `P(PASS) = 0.72` → wynik binarny $y = 1$ (`PASS`), **wynik Briera = `0.0784`** ($(1 - 0.72)^2$).
  - Trafność przedziałów: **`5 / 6` metod dokładnie w przewidzianym przedziale** (`B0: 6.67% ∈ [4, 15]`, `Abl_NoMacro: 13.33% ∈ [10, 28]`, `Abl_NoHeur: 56.67% ∈ [35, 68]`, `Gen1: 46.67% ∈ [28, 55]`, `Gen2: 51.66% ∈ [50, 85]`); jedyne odchylenie to `B1_StaticBagSubgraphs` (`3.33%` vs prognoza `6–22%`).
- **Kompaktowe ślady z ziarna `201` (`Inventor_RSI_Gen2`, wszystkie `< 11 KB`, z kartami `discovered_bricks` i ramkami `zones`)**:
  - `artifacts/trace_s1_noga02_seed201_R3_3.json` (`9 127` B, `R3_3_pulse_width_2_filter`, `passed=1`, `45` krawędzi),
  - `artifacts/trace_s1_noga02_seed201_R1_3.json` (`10 429` B, `R1_3_gated_xor`, `passed=1`, `35` krawędzi),
  - `artifacts/trace_s1_noga02_seed201_R2_1.json` (`9 459` B, `R2_1_mem8_reset_shifted`, `passed=1`, `37` krawędzi),
  - `artifacts/trace_s1_noga02_seed201_R2_2.json` (`7 947` B, `R2_2_sr_oscillator_latch8`, `passed=1`, `23` krawędzie),
  - **`artifacts/trace_s1_noga02_seed201_FAIL_R1_1.json`** (`9 916` B, **`R1_1_demux_1to2 [FAIL]`**, `passed=0`, `40` krawędzi — uczciwy ślad porażki z ziarna `201` po wyczerpaniu budżetu `8 000` wywołań).

---

## 7. Wnioski z audytu niezależnego (granice zakresu TW-13)

Niezależny audyt migawki `AUDIT_SNAPSHOT.txt` dla commita `043c63c5` zatwierdził mechaniczny werdykt `PASS` wobec kontraktu `docs/legs/PRE_02_RSI.md` (`v1.0`), wskazując cztery ścisłe granice zakresu twierdzenia `TW-13`:

1. **Dysocjacja ablacyjna Poziomu (a) i Poziomu (b) oraz regresja na ziarnie `201`**: wariant ablacyjny `Abl_NoHeuristicPruning` (`56,67%`, `34/60`, `2 055,3` wyw./zal.) osiągnął o `+5,01 pp` wyższą skuteczność niż pełny `Inventor_RSI_Gen2` (`51,66%`, `31/60`, `1 354,1` wyw./zal.), co potwierdza, że Poziom (b) obniżył koszt próbek na zaliczone zadanie, lecz nie zwiększył skuteczności końcowej ponad sam Poziom (a); dodatkowo na ziarnie `201` wystąpiła jednostkowa regresja `Gen2 < Gen1` (`33,33% < 50,00%`).
2. **Stała logika kanonizacji i wpinania w `inventor/rsi/compiler.py`**: lokalna kanonizacja symetrii 3-wejściowej `_contract_symmetric_fork_neck` oraz zaprojektowane reguły dopasowania opóźnień wewnątrz `SpliceMotifOp` są zakodowane przez programistę — samodoskonalenie kompiluje relokowalne motywy grafowe zasilające ten mechanizm, a nie sam kod algorytmu wpinania.
3. **Ograniczony zasięg ewolucji `HeuristicAST`**: ewolucja drzewa heurystyki jest ograniczona do addytywnego członu kształtującego `Clamp(-0.08, 0.16)` nad bazową funkcją oceny `H_0`, co stabilizuje przeszukiwanie kosztem zawężenia przestrzeni możliwych zmian strategii.
4. **Nierozwiązany sufit złożoności wybranych zadań Fazy II**: zadanie `R1_2_mux_2to1` uzyskało wynik `0/5` we wszystkich 6 wariantach metod, a dla pełnego `Inventor_RSI_Gen2` zadania `R3_1_dual_loop_6_8_mute` i `R3_4_switched_mem8_demux` również pozostały na poziomie `0/5`.
