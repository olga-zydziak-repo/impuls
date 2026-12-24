# RAPORT_S0_NOGA03 — Kalibracja S0 i zamrożenie 24-zadaniowego Sędziego `NOGA_03_CSD`

- **Data UTC**: `2026-12-24`
- **Noga / Etap**: `NOGA_03_CSD` — etap `S0` (przyrządy przed metodą)
- **Zwiad / Rozpoznanie**: `docs/legs/ZWIAD_03_CSD.md`, `docs/legs/RECON_03_CSD.md`
- **Kontrakt**: `docs/legs/PRE_03_CSD.md` (`v1.0 — RATYFIKOWANY 2026-12-24`)
- **Werdykt przyrządu S0**: `PASS` (wszystkie kontrole pozytywne, negatywne, integralności i izolacji spełnione)
- **Izolacja `inventor/` i regresja `NOGA_01_HRA` / `NOGA_02_RSI`**: zachowane (`inventor/csd/` nieutworzone; brak predykcji S1 w `KSIEGA_PREDYKCJI.md`; brak jakichkolwiek modyfikacji w 8 wcześniejszych plikach `judges/`, `sim/`, `viewer/`, `pyproject.toml`, istniejących plikach w `inventor/` i `inventor/rsi/`, wcześniejszych kontraktach/raportach oraz `artifacts/s1_noga01_results.json` i `artifacts/s1_noga02_results.json`)

---

## 1. Zakres zamrożonego przyrządu (`judges/noga03_csd_judge.py`)

W strefie nietykalnej `judges/` wdrożono i zamrożono 24-zadaniowy przyrząd pomiarowy (`steps = 128`, reguła `exactly_one`, sąsiedztwo ortogonalne, zakaz `disabled`, anonimowe porty `P0..P2` i `Q0..Q1`, brak `check_case_set` oraz pól `family`, `description`, `_port_specs` i `hidden` na `CsdTaskHandle`):

- **Faza I (`PHASE1_DEV_LADDER`, `max_sim_calls = 4 000` / zadanie, 8 zadań w 2 rundach, dziedziczone 1:1 z `noga02_rsi_judge.py`)**:
  - `ROUND_IA`: `IA_1_clock6`, `IA_2_inhibit_basic`, `IA_3_pulse_edge`, `IA_4_clock8`.
  - `ROUND_IB`: `IB_1_and_gate`, `IB_2_or_gate`, `IB_3_mem6_reset`, `IB_4_sr_clock6_latch`.
- **Faza II (`PHASE2_EXAM`, `max_sim_calls = 8 000` / zadanie, 16 zadań w 4 rodzinach)**:
  - Rodziny `R1..R3` (`12` zadań dziedziczonych 1:1 z `noga02_rsi_judge.py`): `R1_1..R1_4`, `R2_1..R2_4`, `R3_1..R3_4`.
  - Nowa rodzina `R4_COALITION` (`4` zadania, po `6` prób jawnych i `24` próby ukryte na zadanie):
    - `R4_1_majority3_carry` (`14×9`, `P0(2,2), P1(2,6), P2(6,2) -> Q0(12,4)`, $\Delta \in [1, 26]$),
    - `R4_2_masked_mute_mem6` (`14×9`, `P0(1,5), P1(3,1), P2(9,1) -> Q0(12,4)`, $\Delta \in [1, 24]$),
    - `R4_3_burst_011_detector` (`13×9`, `P0(1,4) -> Q0(11,4)`, $\Delta \in [1, 24]$),
    - `R4_4_dual_muted_mem6_2out` (`14×9`, `P0(1,4), P1(8,1), P2(8,7) -> Q0(12,2), Q1(12,6)`, $\Delta_0, \Delta_1 \in [1, 24]$).
- **Kompatybilność S1**: `CsdTaskHandle`, `CsdBudgetedSimulator` oraz re-eksportowany wyjątek `BudgetExceededError` zachowują pełną zgodność sygnatur z `RsiTaskHandle` / `RsiBudgetedSimulator` (zweryfikowano testem współpracy z niezmienionym `inventor.rsi.adapter.RsiBoardAdapter`).

---

## 2. Kontrole pozytywne i negatywne S0

Źródło: `artifacts/s0_noga03_calibration.json`, weryfikowane także testem `tests/test_s0_noga03_csd_judge.py`.

| Kontrola | `ROUND_IA` (4) | `ROUND_IB` (4) | Faza I łącznie (8) | Faza II (16) | Rodzina `R4` (4) | Werdykt |
|---|---:|---:|---:|---:|---:|---|
| `OracleWitness03` (24 planarne obwody świadków) | **4 / 4** (`100.00%`) | **4 / 4** (`100.00%`) | **8 / 8** (`100.00%`) | **16 / 16** (`100.00%`) | **4 / 4** (`100.00%`) | `PASS` |
| `EmptyCircuit` (puste obwody) | **0 / 4** (`0.00%`) | **0 / 4** (`0.00%`) | **0 / 8** (`0.00%`) | **0 / 16** (`0.00%`) | **0 / 4** (`0.00%`) | `PASS` |
| `LinearCeiling` (stopień wej. $\le 2$, `127` układów w tym 2-/3-wej. `XOR` na `R1_2` i `R4_1`, pętle `6/8/12`, `6+8` bez wyciszenia na `R3_1`, echa na `R3_2`/`R3_3`/`R4_3`) | — | — | — | **0 / 16** (`0.00%`) | **0 / 4** (`0.00%`) | `PASS` |
| `FakeDestructiveMuteR2_3` (kasowanie w pętli na `R2_3`) | — | — | — | **0 / 1** (`bit_accuracy_hidden = 0.818625`) | — | `PASS` |
| `FakeDestructiveMuteR4_2` (poprawna pre-maska + kasowanie w pętli na `R4_2`) | — | — | — | **0 / 1** (`bit_accuracy_hidden = 0.920213`) | **0 / 1** | `PASS` |
| `FakeDestructiveMuteR4_4` (kasowanie wspólnej pętli przez `P1` na `R4_4`) | — | — | — | **0 / 1** (`bit_accuracy_hidden = 0.855196`) | **0 / 1** | `PASS` |

Zestawienie świadków dla 4 nowych zadań `R4_COALITION`:
- `R4_1_majority3_carry`: `passed = 1`, `matched_delta = {'Q0': 16}`, `56` krawędzi,
- `R4_2_masked_mute_mem6`: `passed = 1`, `matched_delta = {'Q0': 16}`, `36` krawędzi,
- `R4_3_burst_011_detector`: `passed = 1`, `matched_delta = {'Q0': 18}`, `66` krawędzi,
- `R4_4_dual_muted_mem6_2out`: `passed = 1`, `matched_delta = {'Q0': 15, 'Q1': 15}`, `38` krawędzi.

---

## 3. Kalibracja szumu S0 (`S0_PrimitiveGraphMutator`, 5 świeżych ziaren `[301..305]`)

Komenda odtwarzająca:

```powershell
.\.venv\Scripts\python.exe -m judges.s0_calibration_03
```

Artefakt: `artifacts/s0_noga03_calibration.json` (czas łączny 5 ziaren wraz z kontrolami: `99,724 s` na `Intel(R) Core(TM) Ultra 9 275HX`, `CPython 3.12.10`). Mutator korzysta wyłącznie z `CsdBudgetedSimulator.evaluate_public(..., early_stop=True)`, bez biblioteki motywów i z karą za układ niemy (`SILENT_PENALTY = 0.25`).

| Ziarno | `ROUND_IA` (4) | `ROUND_IB` (4) | `PHASE2_EXAM` (16) | `R4_COALITION` (4) | Rozwiązane zadania | Wywołania (`IA + IB + P2`) | Czas [s] |
|---:|---:|---:|---:|---:|---|---:|---:|
| `301` | `3 / 4` (`75.00%`) | `0 / 4` (`0.00%`) | `2 / 16` (`12.50%`) | `0 / 4` (`0.00%`) | `IA_1`, `IA_3`, `IA_4`, `R2_2`, `R2_3` | `4 206 + 16 000 + 112 578 = 132 784` | `20.086` |
| `302` | `3 / 4` (`75.00%`) | `0 / 4` (`0.00%`) | `1 / 16` (`6.25%`) | `0 / 4` (`0.00%`) | `IA_1`, `IA_2`, `IA_4`, `R2_2` | `4 283 + 16 000 + 120 078 = 140 361` | `19.701` |
| `303` | `3 / 4` (`75.00%`) | `1 / 4` (`25.00%`) | `1 / 16` (`6.25%`) | `0 / 4` (`0.00%`) | `IA_1`, `IA_3`, `IA_4`, `IB_4`, `R2_1` | `4 299 + 14 033 + 120 590 = 138 922` | `19.413` |
| `304` | `3 / 4` (`75.00%`) | `1 / 4` (`25.00%`) | `1 / 16` (`6.25%`) | `0 / 4` (`0.00%`) | `IA_1`, `IA_3`, `IA_4`, `IB_3`, `R2_1` | `4 364 + 12 534 + 119 304 = 136 202` | `19.271` |
| `305` | `4 / 4` (`100.00%`) | `0 / 4` (`0.00%`) | `1 / 16` (`6.25%`) | `0 / 4` (`0.00%`) | `IA_1`, `IA_2`, `IA_3`, `IA_4`, `R2_2` | `882 + 16 000 + 120 426 = 137 308` | `19.742` |
| **Średnia / SD** | **`80.00%`** | **`10.00%`** | **`7.50%`** | **`0.00%`** | — | **śr. `137 115` / ziarno** | **`99.724`** |

- **`SD_calibration_03` (Faza II)**: **`2.7951 pp`** (`2 * SD_calibration_03 = 5.59 pp`)
- **Wyliczony i zamrożony próg z kontraktu `PRE_03_CSD.md`**:
  $$\text{PASS\_margin\_vs\_B0\_pp} = \max\left(35.0,\; \text{round}(2.0 \cdot 2.7951, 2)\right) = \mathbf{35.00\text{ pp}}$$

Wnioski kalibracyjne: bezbiblioteczny mutator prymitywny osiąga `80,00%` w `ROUND_IA` (`4/4` na ziarnie `305`), `10,00%` w `ROUND_IB` (`IB_3`, `IB_4`) oraz `7,50%` (`6/80`) w 16-zadaniowej Fazie II, przy `0/20` (`0,00%`) na nowej rodzinie `R4_COALITION` i `0/20` na klastrze wielogałęziowym `{R1_2, R3_1, R3_4, R4_1}`. Na ziarnie `304` zbiór ukryty skutecznie odrzucił kandydata przeuczonego do 6 prób jawnych na `R2_3`.

---

## 4. Zamrożony manifest SHA-256 (`judges/FROZEN_MANIFEST.json`)

Manifest zaktualizowano komendą `.\.venv\Scripts\python.exe -m judges.integrity` bez edytowania `judges/integrity.py`. Wszystkie 8 wcześniejszych sum SHA-256 (`5` z `NOGA_01_HRA` + `3` z `NOGA_02_RSI`) pozostało w 100% nienaruszonych, a `verify_frozen_judges()` zwraca `(True, [])`.

| Plik w `judges/` | Pochodzenie | Rozmiar LF [B] | SHA-256 (LF) |
|---|---|---:|---|
| `judges/__init__.py` | `NOGA_01_HRA` (nienaruszony) | `0` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `judges/_oracle_witnesses.py` | `NOGA_01_HRA` (nienaruszony) | `9 669` | `1fb73dde2052dad4f1dfe5f1b2520674cf42a2990a66959fc4c47bd78f283048` |
| `judges/integrity.py` | `NOGA_01_HRA` (nienaruszony) | `3 935` | `177b3c2c95daf27599edffae6f41db5e16ace22b3288ac991278fa4da4112200` |
| `judges/noga01_hra_judge.py` | `NOGA_01_HRA` (nienaruszony) | `49 071` | `5b2bba133c58c5bf2d517a90b211be97aacdb3ac1dff5d7844d141c8f1778b9d` |
| `judges/s0_calibration.py` | `NOGA_01_HRA` (nienaruszony) | `18 788` | `95908a4d72edd8dc67eabe803cba81e47e8eda33f43c46019a13ea5ab9373671` |
| `judges/_oracle_witnesses_02.py` | `NOGA_02_RSI` (nienaruszony) | `15 890` | `a264f0a8673253b3c102d1cb4c053a50569f0f9ac25869ca3eabbd28713dcd67` |
| `judges/noga02_rsi_judge.py` | `NOGA_02_RSI` (nienaruszony) | `69 524` | `cdbaab1a400eecf41e3da193c8e0c345abec070dfde549b003ebab26d7406fa5` |
| `judges/s0_calibration_02.py` | `NOGA_02_RSI` (nienaruszony) | `26 486` | `8ea450daef932c8b27e9a50ce9c08cbbfea1b8cfc6c0ec4456f220e15ba965e0` |
| `judges/_oracle_witnesses_03.py` | `NOGA_03_CSD` (nowy, zamrożony) | `5 929` | `f91a0820779c499363d2038b3d5859f35a6e59afd738e910b6f973f8d19a977c` |
| `judges/noga03_csd_judge.py` | `NOGA_03_CSD` (nowy, zamrożony) | `38 920` | `bdb40b5b69b607195efd0c03d54b0a0c50674bd94f1a689082aa6c9a955284bc` |
| `judges/s0_calibration_03.py` | `NOGA_03_CSD` (nowy, zamrożony) | `32 962` | `21f5ad3923c8df0c4fa87cfbf560481e1f7e3f452638cffd57eccb075e48ac2f` |

---

## 5. Obowiązkowy punkt STOP po S0

Etap `S0` dla `NOGA_03_CSD` został zamknięty. Przed rozpoczęciem prac nad metodą w `inventor/csd/` (etap `S1`) należy odebrać niniejszy raport S0 i wpisać predykcje konfirmacyjne do `KSIEGA_PREDYKCJI.md`.
