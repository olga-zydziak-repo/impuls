# RAPORT_S0_NOGA01 — Kalibracja S0 i zamrożenie Sędziego `NOGA_01_HRA`

- **Data UTC**: `2026-12-20`
- **Noga / Etap**: `NOGA_01_HRA` — etap `S0` (przyrządy przed metodą)
- **Kontrakt**: `docs/legs/PRE_01_HRA.md` (`v1.0 — RATYFIKOWANY 2026-12-20`)
- **Werdykt przyrządu S0**: `PASS` (wszystkie kontrole pozytywne, negatywne, integralności i izolacji spełnione)
- **Izolacja `inventor/`**: zachowana (`inventor/__init__.py` pusty, brak kodu metody badawczej; brak zmian w `sim/grid.py`, `sim/presets.py`, `sim/tours.py`, `viewer/`, `pyproject.toml`)

## 1. Zakres zamrożonego przyrządu

W strefie nietykalnej `judges/` wdrożono i zamrożono kompletny zestaw 16 zadań (`steps = 128`, reguła `exactly_one`, brak `disabled`, binarna ocena `0/1` ze wspólnym stałym opóźnieniem $\Delta$ na `public_cases` i `hidden_cases`):

- **Faza I (`PHASE1_WARMUP`, 4 zadania, budżet `3 000` wywołań/zadanie)**: `W1_clock6`, `W2_clock8`, `W3_clock12`, `W4_dual_echo`.
- **Faza II (`PHASE2_EXAM`, 12 zadań, budżet `6 000` wywołań/zadanie)**:
  - Rodzina `E1` (pamięć + ślepe kasowanie `RESET` i ponowny zapis): `E1_1_mem6_reset`, `E1_2_mem8_reset`, `E1_3_mem12_reset`, `E1_4_mem8_reset_shifted`.
  - Rodzina `E2` (nieliniowe bramkowanie strumieni): `E2_1_inhibit`, `E2_2_dual_mask`, `E2_3_and_gate`, `E2_4_demux`.
  - Rodzina `E3` (złożone urządzenia stanowo-bramkowe): `E3_1_masked_write_mem8`, `E3_2_non_destructive_mute_mem8`, `E3_3_masked_mem8_with_reset`, `E3_4_switched_mem8_demux`.

## 2. Kontrole pozytywne i negatywne S0

Źródło: `artifacts/s0_judge_calibration.json`, weryfikowane również testem `tests/test_s0_noga01_judge.py`.

| Kontrola | Faza I (4 zadania) | Faza II (12 zadań) | Werdykt |
|---|---:|---:|---|
| `OracleWitness` (kontrola pozytywna — 16 planarnych obwodów świadków) | **4 / 4** (`100,00%`) | **12 / 12** (`100,00%`) | `PASS` |
| `EmptyCircuit` (kontrola negatywna 1 — puste obwody) | **0 / 4** (`0,00%`) | **0 / 12** (`0,00%`) | `PASS` |
| `LinearCeiling` (kontrola negatywna 2 — układy liniowe nad GF(2), stopień wej. $\le 2$) | — | **0 / 12** (`0,00%`) | `PASS` |
| Fałszywe kasowanie wewnątrz pętli na `E3_2_non_destructive_mute_mem8` | — | **0 / 1** (`bit_accuracy_hidden = 0,880368`) | `PASS` |

## 3. Kalibracja szumu S0 (`S0_RandomHillClimber`, 5 zamrożonych ziaren)

Komenda odtwarzająca:

```powershell
.\.venv\Scripts\python.exe -m judges.s0_calibration
```

Artefakt: `artifacts/s0_judge_calibration.json` (czas łączny 5 ziaren: `40,11 s` na `Intel(R) Core(TM) Ultra 9 275HX`, `CPython 3.12.10`).

| Ziarno | Faza I (zaliczone) | Faza I [%] | Rozwiązane zadania Fazy I | Faza II (zaliczone) | Faza II [%] | Wywołania sym. (I + II) | Czas [s] |
|---:|---:|---:|---|---:|---:|---:|---:|
| `101` | `4 / 4` | `100.00%` | `W1_clock6`, `W2_clock8`, `W3_clock12`, `W4_dual_echo` | `0 / 12` | `0.00%` | `5 022 + 72 000 = 77 022` | `7.432` |
| `102` | `2 / 4` | `50.00%` | `W1_clock6`, `W4_dual_echo` | `0 / 12` | `0.00%` | `8 843 + 72 000 = 80 843` | `8.264` |
| `103` | `3 / 4` | `75.00%` | `W1_clock6`, `W3_clock12`, `W4_dual_echo` | `0 / 12` | `0.00%` | `7 102 + 72 000 = 79 102` | `8.313` |
| `104` | `3 / 4` | `75.00%` | `W1_clock6`, `W2_clock8`, `W4_dual_echo` | `0 / 12` | `0.00%` | `3 465 + 72 000 = 75 465` | `8.132` |
| `105` | `3 / 4` | `75.00%` | `W1_clock6`, `W2_clock8`, `W4_dual_echo` | `0 / 12` | `0.00%` | `4 731 + 72 000 = 76 731` | `7.970` |
| **Średnia / SD** | **`3.0 / 4`** | **`75.00%`** | — | **`0.0 / 12`** | **`0.00%`** | — | **`40.111`** |

- **`SD_calibration` (Faza II)**: **`0.0000 pp`**
- **Zamrożony próg z kontraktu `PRE_01_HRA.md`**:
  $$\text{PASS\_margin\_pp} = \max\left(25.0,\; \text{round}(2.0 \cdot \text{SD}_{\text{calibration}}, 2)\right) = \mathbf{25.00\text{ pp}}$$

Wnioski kalibracyjne: zadania liniowe Fazy I są realnie osiągalne w budżecie `3 000` symulacji nawet dla prostego losowego hill-climbera (`75,00%`), natomiast wszystkie 12 zadań Fazy II tworzy czystą barierę strukturalną (`0/60` w 5 ziarnach, `0/12` dla `LinearCeiling`) przy pełnej udowodnionej rozwiązywalności (`12/12` dla `OracleWitness`).

## 4. Zamrożony manifest SHA-256 (`judges/FROZEN_MANIFEST.json`)

Normalizacja końców linii: `CRLF -> LF`, weryfikacja `verify_frozen_judges() == (True, [])`, strażnik AST na pakiecie `inventor/` bez naruszeń.

| Plik w `judges/` | Rozmiar LF [B] | SHA-256 (LF) |
|---|---:|---|
| `judges/__init__.py` | `0` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `judges/_oracle_witnesses.py` | `9 669` | `1fb73dde2052dad4f1dfe5f1b2520674cf42a2990a66959fc4c47bd78f283048` |
| `judges/integrity.py` | `3 935` | `177b3c2c95daf27599edffae6f41db5e16ace22b3288ac991278fa4da4112200` |
| `judges/noga01_hra_judge.py` | `49 071` | `5b2bba133c58c5bf2d517a90b211be97aacdb3ac1dff5d7844d141c8f1778b9d` |
| `judges/s0_calibration.py` | `18 788` | `95908a4d72edd8dc67eabe803cba81e47e8eda33f43c46019a13ea5ab9373671` |

## 5. Punkt STOP po S0

Etap `S0` jest zamknięty. Przed rozpoczęciem prac nad `inventor/` (etap `S1`) należy wpisać predykcje do `KSIEGA_PREDYKCJI.md` i odebrać zatwierdzenie przejścia do `S1`.
