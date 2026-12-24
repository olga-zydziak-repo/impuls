# RAPORT_03_CSD — Wyniki biegu konfirmacyjnego S1 nogi `NOGA_03_CSD`

- **Data UTC**: `2026-12-24`
- **Noga / Etap**: `NOGA_03_CSD` — etap `S1` (jednorazowy bieg konfirmacyjny)
- **Kontrakt**: `docs/legs/PRE_03_CSD.md` (`v1.0 — RATYFIKOWANY 2026-12-24`, commit S0: `9273f67e`)
- **Artefakt główny**: `artifacts/s1_noga03_results.json`
- **Dziennik przebiegów konfirmacyjnych**: `docs/legs/DZIENNIK_03_CSD.md` (1 jednorazowy bieg na zamrożonych ziarnach `[301, 302, 303, 304, 305]`; całe strojenie, diagnostyka i testy jednostkowe odbyły się przed konfirmacją wyłącznie na ziarnach deweloperskich `29` i `31`)
- **Status w Księdze Twierdzeń**: `ZATWIERDZONY PO AUDYCIE NIEZALEŻNYM — TW-15: PASS (commit biegu S1: 7e10835b)`

---

## 1. Werdykt i odczyt mechaniczny z kontraktu `PRE_03_CSD.md` (v1.0)

**Werdykt mechaniczny: `PASS` — na 5 świeżych, zamrożonych ziarnach konfirmacyjnych `[301, 302, 303, 304, 305]` metoda `Inventor_CSD` (bez ręcznej kanonizacji `_contract_symmetric_fork_neck`) uzyskała średnio `73.75%` (`59/80`) na 16-zadaniowym egzaminie Fazy II, pokonując `B0_PrimitiveSearch` o `+70.00 pp` (próg `35.00 pp`), `B1_RSI_Gen2` o `+37.50 pp` (próg `25.00 pp`) oraz najmocniejszy wariant z poprzedniej nogi `B2_StrongestNoga02_NoHeur` o `+33.75 pp` (próg `22.71 pp`), zaliczając `11/20` prób w klastrze wielogałęziowym `{R1_2, R3_1, R3_4, R4_1}` (próg `>= 7/20`), w tym `7/10` na parze czystej fuzji 3-wejściowej `{R1_2_mux_2to1, R4_1_majority3_carry}` (próg `>= 2/10`, przy `0/10` we wszystkich trzech baseline'ach).**

Jednocześnie raport odnotowuje uczciwie cztery istotne niuanse i granice metody (sekcja 5): (1) na wybranych pojedynczych zadaniach stanowych z pętlami (`R2_1_mem8_reset_shifted`: `2/5` vs `4/5` dla `B2`; `R2_2_sr_oscillator_latch8`: `3/5` vs `5/5` dla `B1`; `R3_1_dual_loop_6_8_mute`: `1/5` vs `2/5` dla `B2` i `3/5` dla `Abl_NoCoalitionArchive`) pełny `Inventor_CSD` wypadł słabiej niż prostsze warianty, m.in. przez `2` przypadki przeuczenia jawnego (`public_passed=True`, `hidden_passed=False` na `R2_1` seed `302` oraz `R2_2` seed `303`); (2) na ziarnie `301` ablacja `Abl_NoBranchFusion` zrównała się z `Inventor_CSD` (`14/16 = 87.50%`), choć w całej próbie 5-ziarnowej miała niższą średnią (`-15.00 pp`), niemal dwukrotnie większe odchylenie standardowe (`20.06 pp` vs `10.27 pp`) i o `+83.4%` wyższy koszt na zaliczone zadanie; (3) zaliczenia `R4_1_majority3_carry` (`2/5`: ziarna `302`, `305`) wystąpiły dokładnie na tych 2 ziarnach, na których w `ROUND_IB` skompilowano oba 8-krawędziowe motywy 2-pinowe Gen2 (`superopt_2pin`); (4) choć usunięto całkowicie ręczną regułę `_contract_symmetric_fork_neck`, przestrzeń przeszukiwania łatek `3×3` w superoptymalizatorze oraz grafowe mechanizmy `SpliceMotifOp` i `FuseSubgoalElitesOp` pozostają stałymi algorytmami inżynierskimi (nie są ewoluowanym kodem).

Dosłowne zestawienie kryteriów z sekcji 4 kontraktu `docs/legs/PRE_03_CSD.md` (`v1.0`, przy kalibracji S0 `SD_calibration_03 = 2.7951 pp`):

| Warunek kontraktu `PRE_03_CSD.md` v1.0 | Wymagany próg | Wartość zmierzona | Spełniono |
|---|---|---|:---:|
| **(a1)** Przewaga `Inventor_CSD` nad `B0_PrimitiveSearch` (Faza II) | $\ge \max(35.00\text{ pp},\; 2 \cdot \text{SD}_{\text{calibration\_03}}) = 35.00\text{ pp}$ | **`+70.00 pp`** (`SD_paired_diff = 11.1803 pp`; per ziarno: `[+81.25, +62.50, +56.25, +81.25, +68.75]`) | **TAK** |
| **(a2)** Przewaga `Inventor_CSD` nad `B1_RSI_Gen2` (Faza II) | $\ge \max(12.50\text{ pp},\; 2 \cdot \text{SD}_{\text{paired\_diff\_B1}}) = 25.00\text{ pp}$ (`SD_diff = 12.5000 pp`) | **`+37.50 pp`** (per ziarno: `[+56.25, +25.00, +31.25, +43.75, +31.25]`) | **TAK** |
| **(a3)** Przewaga `Inventor_CSD` nad `B2_StrongestNoga02_NoHeur` (Faza II) | $\ge \max(12.50\text{ pp},\; 2 \cdot \text{SD}_{\text{paired\_diff\_B2}}) = 22.71\text{ pp}$ (`SD_diff = 11.3537 pp`) | **`+33.75 pp`** (per ziarno: `[+50.00, +31.25, +18.75, +37.50, +31.25]`) | **TAK** |
| **(b1)** Klaster 4 zadań wielogałęziowych `{R1_2, R3_1, R3_4, R4_1}` (`N=20`) | $\ge 7 / 20$ | **`11 / 20`** (`55.00%`: `R1_2=5/5`, `R3_4=3/5`, `R4_1=2/5`, `R3_1=1/5`) | **TAK** |
| **(b2)** Para czystej fuzji 3-wejściowej `{R1_2_mux_2to1, R4_1_majority3_carry}` (`N=10`) | $\ge 2 / 10$ | **`7 / 10`** (`70.00%`: `R1_2=5/5`, `R4_1=2/5`; wobec `0/10` dla `B0`, `B1`, `B2`) | **TAK** |
| **(c)** Brak `_contract_symmetric_fork_neck` w `inventor/csd/` (strażnik AST) | `0` naruszeń w `scan_csd_source_for_violations` | **`0` naruszeń** (również brak równoważnej ręcznej reguły kanonizacji szyjki) | **TAK** |
| Brak degradacji względem `B2_StrongestNoga02_NoHeur` | `degradation_vs_b2_detected == False` | `False` (`Inventor_CSD > B2` na `5/5` ziaren; min. przewaga `+18.75 pp` na ziarnie `303`) | **TAK** |

---

## 2. Siła próby i weryfikacja potrójnego strażnika uczciwości

- **Integralność strefy zamrożonej (`judges/`)**: `judges/integrity.py::verify_frozen_judges()` zwróciło `(True, [])` przed i po biegu konfirmacyjnym (`frozen_judges_verified: true`). Wszystkie 11 zamrożonych plików w `judges/FROZEN_MANIFEST.json` (`5` z `NOGA_01_HRA`, `3` z `NOGA_02_RSI`, `3` z `NOGA_03_CSD`) ma nienaruszone sumy SHA-256. Żaden plik w `judges/`, `sim/`, `viewer/`, `pyproject.toml`, `inventor/*.py`, `inventor/rsi/*.py`, `PRE_*.md` ani wcześniejszych raportach/artefaktach nie został zmodyfikowany.
- **Potrójny strażnik AST (`0` naruszeń we wszystkich trzech testach)**:
  1. `tests/test_s0_noga03_csd_judge.py::scan_csd_source_for_violations` (`0` naruszeń w całym `inventor/csd/`): blokuje importy `_oracle_witnesses*`, `s0_calibration*`, `simulate_bitboard`, `simulate_reference`, `inventor.composer`, `inventor.router`, `inventor.hra_discovery`, prywatne pola Sędziego, bezpośrednie `.simulate(` poza adapterem oraz jakiekolwiek wystąpienie `_contract_symmetric_fork_neck`.
  2. `tests/test_s1_inventor_hra.py::scan_inventor_for_free_simulations` (`0` naruszeń w całym `inventor/`): `inventor/csd/adapter.py` deleguje `run_sim` przez `TaskBoardAdapter` (`inventor/adapter.py`) do obiektu `CsdBudgetedSimulator`, dzięki czemu 100% wywołań (w tym kalibracja bazowa, sondowanie, minimalizacja przyczynowa i lokalna superoptymalizacja 2-pinowa) płaci z twardego licznika budżetu (`4 000` / `8 000`).
  3. `tests/test_s1_noga03_csd.py::scan_csd_algo_for_semantic_leaks` (`0` naruszeń w plikach algorytmicznych `adapter.py`, `primitives.py`, `compiler.py`, `coalition.py`, `fusion.py`, `engine.py`): brak odwołań do `.task_id`, `.round_name`, `.family`, `.description` oraz brak literałów nazw zadań (`IA_1..R4_4`) i ról semantycznych (`mux`, `majority`, `half_adder`, `serial_lock`, `burst`, `inhibit`, `pre_mask`, `loop_gate`, `post_mute`, `post_demux`, `demux`, `latch`).
- **Niezmiennik prymitywów startowych**: `test_no_primitive_builds_two_arms_into_3_input_hub_in_one_move` w `tests/test_s1_noga03_csd.py` potwierdził pełny parytet 6 prymitywów grafowych (`PrimitiveOperatorSet` nie podnosi stopnia wejściowego prostego przewodu z `1` do `>= 3` w jednym ruchu).
- **Pełny parytet startowy baseline'ów**: `B0_PrimitiveSearch`, `B1_RSI_Gen2` (niemodyfikowany `Inventor_RSI_Gen2` z `inventor/rsi/`) oraz `B2_StrongestNoga02_NoHeur` (niemodyfikowany `Abl_NoHeuristicPruning` z `inventor/rsi/`) zostały uruchomione na tym samym zamrożonym przyrządzie `Noga03CsdJudge` z deterministycznym generatorem RNG `(seed, task_index)` i identycznymi budżetami.
- **Środowisko i czas biegu**: Python `3.12.10`, czysty stdlib (`dependencies = []`), `Windows-11`, CPU `Intel(R) Core(TM) Ultra 9 275HX`, całkowity czas jednorazowego biegu 6 metod × 5 ziaren: `1 927.75 s` (`32 min 08 s`).

---

## 3. Pełna tabela wyników: 6 metod × 5 ziaren konfirmacyjnych `[301..305]`

### 3.1. Odsetek zaliczonych zadań Fazy II (`16` zadań egzaminacyjnych, ocena binarna `0/1` na `public + hidden`)

| Metoda | Seed `301` | Seed `302` | Seed `303` | Seed `304` | Seed `305` | Łącznie (`N=80`) | Średnia Fazy II | SD [pp] | Rodzina `R4` (`N=20`) | Klaster `C4` (`N=20`) | Para `3-in` (`N=10`) | Śr. wyw. Fazy II | Wyw. / zal. (ważone) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_PrimitiveSearch` | `1/16` (`6.25%`) | `1/16` (`6.25%`) | `1/16` (`6.25%`) | `0/16` (`0.00%`) | `0/16` (`0.00%`) | `3 / 80` | **`3.75%`** | `3.4233` | `1/20` | `0/20` | `0/10` | `119 354.6` | `4 872.67` |
| `B1_RSI_Gen2` | `5/16` (`31.25%`) | `7/16` (`43.75%`) | `5/16` (`31.25%`) | `6/16` (`37.50%`) | `6/16` (`37.50%`) | `29 / 80` | **`36.25%`** | `5.2291` | `7/20` | `1/20` | `0/10` | `85 252.0` | `1 382.76` |
| `B2_StrongestNoga02_NoHeur` | `6/16` (`37.50%`) | `6/16` (`37.50%`) | `7/16` (`43.75%`) | `7/16` (`43.75%`) | `6/16` (`37.50%`) | `32 / 80` | **`40.00%`** | `3.4233` | `5/20` | `2/20` | `0/10` | `80 156.8` | `1 161.28` |
| `Abl_NoCoalitionArchive` | `8/16` (`50.00%`) | `10/16` (`62.50%`) | `6/16` (`37.50%`) | `9/16` (`56.25%`) | `6/16` (`37.50%`) | `39 / 80` | **`48.75%`** | `11.1803` | `3/20` | `5/20` | `1/10` | `71 510.8` | **`913.62`** |
| `Abl_NoBranchFusion` | `14/16` (`87.50%`) | `9/16` (`56.25%`) | `7/16` (`43.75%`) | `11/16` (`68.75%`) | `6/16` (`37.50%`) | `47 / 80` | **`58.75%`** | `20.0585` | `9/20` | `6/20` | `2/10` | `74 171.6` | `2 274.60` |
| **`Inventor_CSD`** | **`14/16` (`87.50%`)** | **`11/16` (`68.75%`)** | **`10/16` (`62.50%`)** | **`13/16` (`81.25%`)** | **`11/16` (`68.75%`)** | **`59 / 80`** | **`73.75%`** | `10.2698` | **`13/20`** | **`11/20`** | **`7/10`** | **`46 320.6`** | `1 240.51` |

### 3.2. Rozbicie po wszystkich 16 zadaniach Fazy II (`R1..R4`, liczba zaliczeń na 5 ziarnach)

| Zadanie Fazy II | Rodzina | Klaster `C4` / `3-in` | `B0` | `B1_RSI_Gen2` | `B2_NoHeur` | `Abl_NoArch` | `Abl_NoFus` | `Inventor_CSD` |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `R1_1_demux_1to2` | `R1_LOGIC` | — | `0/5` | `0/5` | `2/5` | `4/5` | **`5/5`** | **`5/5`** |
| `R1_2_mux_2to1` | `R1_LOGIC` | `C4`, `3-in` | `0/5` | `0/5` | `0/5` | `1/5` | `1/5` | **`5/5`** |
| `R1_3_gated_xor` | `R1_LOGIC` | — | `0/5` | `4/5` | `4/5` | `2/5` | `4/5` | **`5/5`** |
| `R1_4_half_adder` | `R1_LOGIC` | — | `0/5` | `1/5` | `0/5` | `4/5` | `3/5` | **`5/5`** |
| `R2_1_mem8_reset_shifted` | `R2_STATEFUL` | — | `0/5` | `2/5` | **`4/5`** | **`4/5`** | **`4/5`** | `2/5` |
| `R2_2_sr_oscillator_latch8` | `R2_STATEFUL` | — | `1/5` | **`5/5`** | `4/5` | **`5/5`** | `4/5` | `3/5` |
| `R2_3_non_destructive_mute_mem6` | `R2_STATEFUL` | — | `0/5` | `2/5` | `3/5` | **`5/5`** | `2/5` | **`5/5`** |
| `R2_4_masked_mem8_with_reset` | `R2_STATEFUL` | — | `1/5` | `0/5` | `1/5` | `1/5` | **`3/5`** | `2/5` |
| `R3_1_dual_loop_6_8_mute` | `R3_MULTI_TEMPORAL` | `C4` | `0/5` | `1/5` | `2/5` | **`3/5`** | `2/5` | `1/5` |
| `R3_2_serial_lock_101` | `R3_MULTI_TEMPORAL` | — | `0/5` | `2/5` | `2/5` | `1/5` | `3/5` | **`5/5`** |
| `R3_3_pulse_width_2_filter` | `R3_MULTI_TEMPORAL` | — | `0/5` | **`5/5`** | **`5/5`** | **`5/5`** | **`5/5`** | **`5/5`** |
| `R3_4_switched_mem8_demux` | `R3_MULTI_TEMPORAL` | `C4` | `0/5` | `0/5` | `0/5` | `1/5` | `2/5` | **`3/5`** |
| `R4_1_majority3_carry` | `R4_COALITION` | `C4`, `3-in` | `0/5` | `0/5` | `0/5` | `0/5` | `1/5` | **`2/5`** |
| `R4_2_masked_mute_mem6` | `R4_COALITION` | — | `0/5` | `3/5` | `3/5` | `2/5` | `2/5` | **`5/5`** |
| `R4_3_burst_011_detector` | `R4_COALITION` | — | `0/5` | `1/5` | `1/5` | `1/5` | `3/5` | **`4/5`** |
| `R4_4_dual_muted_mem6_2out` | `R4_COALITION` | — | `1/5` | **`3/5`** | `1/5` | `0/5` | **`3/5`** | `2/5` |
| **Razem (`N=80`)** | `R1+R2+R3+R4` | — | **`3/80`** | **`29/80`** | **`32/80`** | **`39/80`** | **`47/80`** | **`59/80`** |

Podsumowanie po rodzinach (`Inventor_CSD` vs `B2_StrongestNoga02_NoHeur` / `B1_RSI_Gen2`):
- **`R1_LOGIC`**: **`20 / 20` (`100.0%`)** wobec `6/20` (`B2`) i `5/20` (`B1`) — przełamanie bariery `R1_2_mux_2to1` (`5/5` wobec `0/5`).
- **`R2_STATEFUL`**: `12 / 20` (`60.0%`) wobec `12/20` (`B2`) i `9/20` (`B1`) — `5/5` na `R2_3`, lecz słabszy wynik na `R2_1` (`2/5`) i `R2_2` (`3/5`).
- **`R3_MULTI_TEMPORAL`**: **`14 / 20` (`70.0%`)** wobec `9/20` (`B2`) i `8/20` (`B1`) — `5/5` na `R3_2` i `R3_3`, `3/5` na `R3_4`, lecz tylko `1/5` na `R3_1`.
- **`R4_COALITION`**: **`13 / 20` (`65.0%`)** wobec `5/20` (`B2`) i `7/20` (`B1`) — `5/5` na `R4_2`, `4/5` na `R4_3`, `2/5` na `R4_1` i `2/5` na `R4_4`.

### 3.3. Szczegóły klastra wielogałęziowego `{R1_2, R3_1, R3_4, R4_1}` w `Inventor_CSD`

| Ziarno | `R1_2_mux_2to1` | `R3_1_dual_loop_6_8_mute` | `R3_4_switched_mem8_demux` | `R4_1_majority3_carry` | Klaster `C4` | Para `3-in` |
|---:|---|---|---|---|---:|---:|
| `301` | **`1`** (`4 984` wyw., `fuse_mode_a_elites`) | `0` (`7 998` wyw.) | **`1`** (`322` wyw., `fuse_mode_c_tap`) | `0` (`7 998` wyw.) | `2/4` | `1/2` |
| `302` | **`1`** (`658` wyw., `fuse_mode_a_elites`) | `0` (`7 998` wyw.) | `0` (`7 998` wyw.) | **`1`** (`688` wyw., `fuse_mode_a_elites`) | `2/4` | `2/2` |
| `303` | **`1`** (`3 630` wyw., `fuse_mode_a_elites`) | `0` (`7 998` wyw.) | **`1`** (`2 980` wyw., mutacja+archiwum) | `0` (`8 000` wyw.) | `2/4` | `1/2` |
| `304` | **`1`** (`1 480` wyw., mutacja+archiwum) | **`1`** (`2 754` wyw., mutacja+archiwum) | **`1`** (`288` wyw., `fuse_mode_c_union`) | `0` (`7 998` wyw.) | `3/4` | `1/2` |
| `305` | **`1`** (`3 240` wyw., `fuse_mode_a_elites`) | `0` (`7 998` wyw.) | `0` (`7 998` wyw.) | **`1`** (`6 224` wyw., `fuse_mode_a_elites`) | `2/4` | `2/2` |
| **Razem** | **`5 / 5`** | **`1 / 5`** | **`3 / 5`** | **`2 / 5`** | **`11 / 20`** | **`7 / 10`** |

---

## 4. Telemetria płatnej superoptymalizacji oraz operatora `FuseSubgoalElitesOp`

### 4.1. Faza I (`ROUND_IA` + `ROUND_IB`) i płatna lokalna superoptymalizacja bez `_contract_symmetric_fork_neck`

W Fazie I `Inventor_CSD` zaliczył `15/20` w `ROUND_IA` (`3/4` na każdym z 5 ziaren) oraz `17/20` w `ROUND_IB` (wobec `15/20` dla `B1_RSI_Gen2`, `14/20` dla `B2_StrongestNoga02_NoHeur`, `12/20` dla `Abl_NoCoalitionArchive` i `15/20` dla `Abl_NoBranchFusion`).

| Ziarno | `ROUND_IA` / `ROUND_IB` | Próby / podmiany superopt | Płatne wyw. superopt | Skompilowane motywy (`Gen1` / `Gen2`) | Wykryte motywy superoptymalizowane |
|---:|---:|---:|---:|---:|---|
| `301` | `3/4` / `3/4` | `5 / 5` (`100%`) | `15` | `6` (`4` / `2`) | `M1_hub_2_0` (`5` kr., `2×3`, `sync=[0,-1]`), `M2_so2_4` (`8` kr., `3×3`, `sync=[0,1]`) |
| `302` | `3/4` / `4/4` | `7 / 7` (`100%`) | `20` | `7` (`4` / `3`) | `M1_hub_2_0` (`5` kr., `2×3`), `M2_so2_4` (`8` kr., `sync=[0,1]`), `M2_so2_5` (`8` kr., `sync=[0,-1]`) |
| `303` | `3/4` / `3/4` | `5 / 5` (`100%`) | `15` | `6` (`4` / `2`) | `M1_hub_2_0` (`5` kr., `2×3`), `M2_so2_4` (`8` kr., `3×3`, `sync=[0,1]`) |
| `304` | `3/4` / `3/4` | `5 / 5` (`100%`) | `15` | `7` (`4` / `3`) | `M1_hub_2_0` (`5` kr., `2×3`), `M2_so2_4` (`8` kr., `3×3`, `sync=[0,1]`) |
| `305` | `3/4` / `4/4` | `7 / 7` (`100%`) | `20` | `7` (`4` / `3`) | `M1_hub_2_0` (`5` kr., `2×3`), `M2_so2_4` (`8` kr., `sync=[0,1]`), `M2_so2_5` (`8` kr., `sync=[0,-1]`) |
| **Łącznie** | **`15/20` / `17/20`** | **`29 / 29` (`100%`)** | **`85`** | **`33` (`20` / `13`)** | `5/5` ziaren: 5-krawędziowy `superopt_hub`; `5/5` ziaren: >=1 8-krawędziowy `superopt_2pin` |

Każda z 29 kompresji została zweryfikowana przez bitowo równoważną odpowiedź na płatnych wywołaniach `CsdBudgetedSimulator.simulate` (łączny koszt `85` wywołań na wszystkie 5 ziaren, tj. `< 0.06%` budżetu Fazy I). Bez ani jednej linijki `_contract_symmetric_fork_neck` płatna superoptymalizacja lokalna odtworzyła kanoniczny 5-krawędziowy motyw `2×3` w `5/5` ziaren, a na poziomie Gen2 skompresowała rozległe obwody `30–50`-krawędziowe z `ROUND_IB` do kompaktowych 8-krawędziowych podgrafów `3×3` (`superopt_2pin`).

### 4.2. Statystyki użycia `FuseSubgoalElitesOp` (`Inventor_CSD`, Faza II, `80` prób)

- Łączna liczba wyzwoleń operatora fuzji: **`9 890`** (średnio `123.6` na zadanie; przesiew par i trójek w pamięci kosztuje `0` wywołań symulatora).
- Liczba fizycznie spakowanych i ocenionych kandydatów fuzji: **`1 448`** (średnio `18.1` kandydata na zadanie), z czego **`527`** (`36.4%`) poprawiło lub otworzyło nisze w `CaseCoalitionArchive`.
- Liczba zadań Fazy II rozwiązanych bezpośrednio przez `FuseSubgoalElitesOp`: **`38 / 59` (`64.4%` wszystkich zaliczeń `Inventor_CSD`!)** — i **wszystkie `38 / 38`** przeszły zarówno przypadki jawne, jak i ukryte:
  - `fuse_mode_b_gate` (zewnętrzne bramkowanie poza cyklami): **`17`** zaliczeń (`4× R1_3`, `4× R2_3`, `3× R3_2`, `3× R4_2`, `3× R4_3`),
  - `fuse_mode_c_tap` (nieniszczący odczep wychodzący z chronionego stożka na drugie wyjście): **`12`** zaliczeń (`5× R1_4`, `4× R1_1`, `2× R4_4`, `1× R3_4`),
  - `fuse_mode_a_elites` (synchroniczna fuzja XOR dwóch dopełniających się elit z pakowaniem 2D): **`6`** zaliczeń (`4× R1_2_mux_2to1` oraz **`2× R4_1_majority3_carry`**),
  - `fuse_mode_c_union` (bezkolizyjne połączenie niezależnych elit `Q0` i `Q1`): **`2`** zaliczenia (`1× R1_1`, `1× R3_4`),
  - `fuse_mode_a_wire` (synchroniczna fuzja XOR elity nieliniowej z przesuniętym portem wejściowym): **`1`** zaliczenie (`R3_3`).

---

## 5. Analiza ablacji i uczciwe granice metody

1. **Ścisła synergia `CaseCoalitionArchive` + `FuseSubgoalElitesOp` (ostra drabina ablacyjna)**:
   - `B0_PrimitiveSearch` (`3.75%`) < `B1_RSI_Gen2` (`36.25%`) < `B2_StrongestNoga02_NoHeur` (`40.00%`) < `Abl_NoCoalitionArchive` (`48.75%`) < `Abl_NoBranchFusion` (`58.75%`) < **`Inventor_CSD` (`73.75%`)**.
   - **Wyłączenie `CaseCoalitionArchive` (`Abl_NoCoalitionArchive = 48.75%`, `-25.00 pp` vs `Inventor_CSD`)**: sam operator fuzji uruchomiony na 4-elementowej wiązce skalarnej nie dysponuje dopełniającymi się pół-obwodami (ranking skalarny odrzuca rozłączne pod-implikanty), wskutek czego rodzina `R4_COALITION` spada z `13/20` do `3/20`, a para `{R1_2, R4_1}` z `7/10` do `1/10`. Zysk `Abl_NoCoalitionArchive` nad `B2` (`+8.75 pp`) pochodzi głównie z kompaktowych motywów z płatnej superoptymalizacji (`superopt_2pin`) i fuzji bramkującej na prostej wiązce (przy najniższym koszcie na zaliczone zadanie `913.62` wyw./zal.).
   - **Wyłączenie `FuseSubgoalElitesOp` (`Abl_NoBranchFusion = 58.75%`, `-15.00 pp` vs `Inventor_CSD`)**: archiwum nisz chroni pół-obwody (podnosząc wynik o `+18.75 pp` nad `B2`), lecz bez ukierunkowanego pakowania 2D losowe mutacje mają trudność z jednoczesnym połączeniem gałęzi — powoduje to skok zmienności między ziarnami (`SD = 20.06 pp`, rozstęp `37.50%..87.50%`), spadek pary 3-wejściowej `{R1_2, R4_1}` z `7/10` do `2/10` oraz wzrost kosztu na zaliczone zadanie o `+83.4%` (`2 274.60` vs `1 240.51` wyw./zal.). Odnotować należy jednak wynik na ziarnie `301`, gdzie `Abl_NoBranchFusion` zrównała się z `Inventor_CSD` na poziomie `14/16` (`87.50%`).
2. **Słabsze punkty `Inventor_CSD` na wybranych zadaniach cyklicznych (`R2_1`, `R2_2`, `R3_1`)**:
   - Na `R2_1_mem8_reset_shifted` (`2/5` vs `4/5` w `B2`), `R2_2_sr_oscillator_latch8` (`3/5` vs `5/5` w `B1`) oraz `R3_1_dual_loop_6_8_mute` (`1/5` vs `2/5` w `B2` i `3/5` w `Abl_NoCoalitionArchive`) pełny `Inventor_CSD` uzyskał niższe zaliczenia.
   - Bezpośrednio w artefakcie zidentyfikowano dwie przyczyny: (a) **dwa przypadki przeuczenia na zbiorze jawnym** (`R2_1` na ziarnie `302` zakończone po `1 908` wyw. z `public_passed=True`, `hidden_passed=False`, `bit_accuracy_hidden=0.9098`; `R2_2` na ziarnie `303` po `4 538` wyw. z `bit_accuracy_hidden=0.9785`), oraz (b) rozproszenie budżetu mutacji na zadania dwupętlowe (`R3_1`), gdy w `ROUND_IA` pętla `M1_core_0` miała krótszy lub inny okres (np. `cyc=2` na ziarnie `302`) albo gdy dwuetapowe sondowanie i próbkowanie z 36-niszowego archiwum spowalniało czystą dobudowę dwóch równoległych cykli.
3. **Zależność `R4_1_majority3_carry` (`2/5`) od pełnego zestawu motywów Gen2**:
   - Oba zaliczenia `R4_1_majority3_carry` (ziarna `302` i `305`, przez `fuse_mode_a_elites`) wystąpiły dokładnie na dwóch ziarnach, na których `ROUND_IB` (`4/4`) skompilował oba 8-krawędziowe motywy 2-pinowe (`M2_so2_4` i `M2_so2_5`), podczas gdy na ziarnach `301`, `303`, `304` (`3/4` w `ROUND_IB`, pojedynczy `superopt_2pin`) zadanie pozostało niezaliczonym (`0/3`).
4. **Granice otwartości (kontynuacja uwag audytowych z `TW-13`)**:
   - Płatna lokalna superoptymalizacja całkowicie wyeliminowała ręczną kanonizację `_contract_symmetric_fork_neck`, ale sam generator łatek `3×3`, archiwum nisz `CaseCoalitionArchive` oraz mechanizmy trasowania `SpliceMotifOp` i `FuseSubgoalElitesOp` są zaprojektowanymi przez człowieka, choć ślepymi domenowo, algorytmami grafowymi.

---

## 6. Odstępstwa, rozliczenie predykcji i ślady dla wizualizatora (`viewer/`)

- **Odstępstwa od kontraktu**: brak. Nie wystawiono żadnego aneksu `ANEKS_03_CSD-*`. Jednorazowy bieg konfirmacyjny na `[301..305]` nie był powtarzany.
- **Rozliczenie predykcji (`KSIEGA_PREDYKCJI.md`)**:
  - Predykcja zamrożona przed kodem `inventor/csd/`: `P(PASS) = 0.68` → wynik binarny $y = 1$ (`PASS`), **wynik Briera = `0.1024`** ($(1 - 0.68)^2$).
  - Trafność przedziałów oczekiwanych wartości: **`6 / 6` metod dokładnie wewnątrz prognozowanych przedziałów** (`B0: 3.75% ∈ [3, 14]`, `B1: 36.25% ∈ [34, 52]`, `B2: 40.00% ∈ [40, 58]`, `Abl_NoCoalitionArchive: 48.75% ∈ [46, 68]`, `Abl_NoBranchFusion: 58.75% ∈ [52, 76]`, `Inventor_CSD: 73.75% ∈ [62, 88]`, `C4 = 11/20 >= 7/20`, `3-in = 7/10 >= 2/10`).
- **Kompaktowe ślady z ziarna `301` (`Inventor_CSD`, wszystkie `< 14 KB`, z polami `readout_windows`, `zones`, `discovered_bricks` oraz aktywnymi portami sterującymi `MASK`/`MUTE`)**:
  - `artifacts/trace_s1_noga03_seed301_R1_2.json` (`12 574` B, `R1_2_mux_2to1`, `passed=1`, `51` krawędzi, rozwiązane przez `fuse_mode_a_elites`),
  - `artifacts/trace_s1_noga03_seed301_R4_2.json` (`11 759` B, `R4_2_masked_mute_mem6`, `passed=1`, `43` krawędzie, aktywne `P0`/`P1`/`P2` + 3 okna `MUTE`),
  - `artifacts/trace_s1_noga03_seed301_R4_4.json` (`13 388` B, `R4_4_dual_muted_mem6_2out`, `passed=1`, `57` krawędzi, rozwiązane przez `fuse_mode_c_tap`, aktywne `P0`/`P1`/`P2` + 3 okna `MUTE`),
  - `artifacts/trace_s1_noga03_seed301_R4_3.json` (`8 619` B, `R4_3_burst_011_detector`, `passed=1`, `37` krawędzi),
  - **`artifacts/trace_s1_noga03_seed301_FAIL_R3_1.json`** (`10 904` B, **`R3_1_dual_loop_6_8_mute [FAIL]`**, `passed=0`, `45` krawędzi, aktywne `P0`/`P1` + 3 okna `MUTE` — uczciwy ślad porażki z ziarna `301` po wyczerpaniu budżetu `8 000` wywołań).

---

## 7. Wnioski z audytu niezależnego (granice zakresu TW-15)

Niezależny audyt migawki `AUDIT_SNAPSHOT.txt` dla commita `7e10835b` zatwierdził mechaniczny werdykt `PASS` wobec kontraktu `docs/legs/PRE_03_CSD.md` (`v1.0`), wskazując cztery ścisłe granice zakresu twierdzenia `TW-15` (uzupełnione podczas zamykania nogi o 5. ustalenie dotyczące pamięci podręcznej `_D4_CACHE`):

1. **Filtr acykliczności w `Mode A` (`if not e.has_cycle` w `inventor/csd/fusion.py`)**: wyklucza bezpośrednią równoległą fuzję `XOR` dwóch elit cyklicznych (np. `cykl 6 XOR cykl 8` na `R3_1_dual_loop_6_8_mute`, gdzie wynik wyniósł `1/5`, mimo skompilowania w Fazie I obu pętli `6` i `8` oraz motywu `superopt_hub`).
2. **Brak minimalizacji przyczynowej po zaliczeniu Fazy II oraz zewnętrzny charakter `Mode B`**: `minimize_circuit_causally` działa wyłącznie w Fazie I, a `pack_external_gating_fusion` podpina motyw bramkujący wyłącznie poza cyklami (brak fuzji bramkującej narożnik *wewnątrz* pętli), co tłumaczy niższy wynik na `R2_1` (`2/5`) i `R2_2` (`3/5`) oraz `2` przypadki przeuczenia `public -> hidden` (`R2_1` seed `302`, `R2_2` seed `303`).
3. **Strukturalny ansatz `3×3` w płatnej superoptymalizacji 2-pinowej (`inventor/csd/compiler.py`)**: całkowite usunięcie `_contract_symmetric_fork_neck` zastąpiono płatnym przeglądem dwóch rodzin acyklicznych podgrafów `3×3` o 2 wejściach i 1 wyjściu (`enumerate_3x3_2pin_hub_candidates` dla `4..6` krawędzi oraz `_enumerate_3x3_bypass_extensions` dla 8-krawędziowych rozszerzeń z obejściem `bypass` w `ROUND_IB`), co nie obejmuje superoptymalizacji podgrafów cyklicznych, `>=3`-pinowych ani większych od `3×3`, oraz uzależnia zaliczenia `R4_1_majority3_carry` (`2/5`: ziarna `302`, `305`) od skompilowania obu motywów `superopt_2pin` w `ROUND_IB`; jednocześnie na `R4_3_burst_011_detector` (seed `301`) kompozycja `superopt_2pin` + `superopt_hub` dała układ `37`-krawędziowy wobec `66` krawędzi w ręcznym świadku `OracleWitness03`.
4. **Stałe operatory pakowania i archiwum**: `CaseCoalitionArchive` oraz kombinatory `FuseSubgoalElitesOp` (`Mode A/B/C`, w tym 3-składnikowy przesiew zerokosztowy `A3`) pozostają zaprojektowanymi przez człowieka, choć ślepymi domenowo, mechanizmami grafowymi.
5. **Sprzężenie kolejności orientacji w globalnej pamięci podręcznej `_D4_CACHE` (`inventor/csd/compiler.py:get_d4_orientations`)**: `_D4_CACHE` przechowuje 8 orientacji D4 pod niezmienniczym kluczem `motif.canonical_key` bez ich kanonicznego sortowania, wskutek czego pierwsza metoda/ziarno w procesie zasila kolejność listy przekazywanej do `rng.shuffle`. Pełny bieg wielometodowy (`run_experiment_03`) jest w 100% odtwarzalny bit po bicie (bez wycieku danych — orientacje są symetriami D4), natomiast izolowane uruchomienie pojedynczego ziarna z wyczyszczonym `_D4_CACHE` realizuje inną trajektorię losową (na czystych ziarnach `[301..305]` para `{R1_2, R4_1}` nadal zalicza `5/10` — `R1_2: 4/5`, `R4_1: 1/5` na ziarnie `304` — wobec progu `>= 2/10`). W przyszłych nogach listy z pamięci podręcznych D4 powinny być sortowane kanonicznie.
