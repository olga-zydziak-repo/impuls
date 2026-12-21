# RAPORT_S0_NOGA02 — Kalibracja S0 i zamrożenie 20-zadaniowego Sędziego `NOGA_02_RSI`

- **Data UTC**: `2026-12-21`
- **Noga / Etap**: `NOGA_02_RSI` — etap `S0` (przyrządy przed metodą)
- **Kontrakt**: `docs/legs/PRE_02_RSI.md` (`v1.0 — RATYFIKOWANY 2026-12-21`)
- **Rozpoznanie**: `docs/legs/RECON_02_RSI.md`
- **Werdykt przyrządu S0**: `PASS` (wszystkie kontrole pozytywne, negatywne, integralności i izolacji spełnione)
- **Izolacja `inventor/` i regresja `NOGA_01_HRA`**: zachowane (`inventor/rsi/` nieutworzone; brak jakichkolwiek modyfikacji w istniejących plikach `inventor/`, `sim/grid.py`, `viewer/`, `pyproject.toml`, `PRE_01_HRA.md`, wcześniejszych raportach ani w 5 oryginalnych plikach `NOGA_01_HRA` w `judges/`)

---

## 1. Zakres zamrożonego przyrządu (`judges/noga02_rsi_judge.py`)

W strefie nietykalnej `judges/` wdrożono i zamrożono nowy 20-zadaniowy przyrząd pomiarowy (`steps = 128`, reguła `exactly_one`, sąsiedztwo ortogonalne, zakaz `disabled`, anonimowe porty `P0..P2` i `Q0..Q1`, brak metody `check_case_set` oraz pól `family`, `description`, `_port_specs` i `hidden` na `RsiTaskHandle`):

- **Faza I (`PHASE1_DEV_LADDER`, `max_sim_calls = 4 000` / zadanie, 2 rundy po 4 zadania)**:
  - `ROUND_IA`: `IA_1_clock6` (`9×7`), `IA_2_inhibit_basic` (`9×7`), `IA_3_pulse_edge` (`9×7`), `IA_4_clock8` (`10×7`).
  - `ROUND_IB`: `IB_1_and_gate` (`11×8`), `IB_2_or_gate` (`11×8`), `IB_3_mem6_reset` (`12×8`), `IB_4_sr_clock6_latch` (`12×8`).
- **Faza II (`PHASE2_EXAM`, `max_sim_calls = 8 000` / zadanie, 12 zadań w 3 rodzinach)**:
  - Rodzina `R1` (logika kombinacyjna): `R1_1_demux_1to2`, `R1_2_mux_2to1`, `R1_3_gated_xor`, `R1_4_half_adder`.
  - Rodzina `R2` (pamięć, zatrzask i bramkowanie stanu): `R2_1_mem8_reset_shifted`, `R2_2_sr_oscillator_latch8`, `R2_3_non_destructive_mute_mem6`, `R2_4_masked_mem8_with_reset`.
  - Rodzina `R3` (interferencja dwupętlowa, sekwencje czasowe i przełączanie): `R3_1_dual_loop_6_8_mute`, `R3_2_serial_lock_101`, `R3_3_pulse_width_2_filter`, `R3_4_switched_mem8_demux`.
- **Płatny interfejs oceny `RsiBudgetedSimulator`**: wszystkie wywołania `simulate`, `probe_case` (koszt `1` wywołanie, zwraca `SimulationResult`, flagę istnienia bezbłędnego $\Delta$, najlepszą dokładność bitową oraz `viable_deltas`) i `evaluate_public(case_order=..., early_stop=...)` (koszt `1..6` wywołań w kolejności wybranej przez agenta) rozliczane są z jednego twardego licznika `max_sim_calls`.

W trakcie wstępnego przeglądu artefaktu kalibracyjnego wykryto i domknięto przed zamrożeniem lukę brzegową okna ciszy w zadaniach stanowych (`RESET`/`MUTE`): nierównoramienne rozgałęzienie `P1` potrafiło generować pojedyncze szpilki przy `P0=0` poza wąskim podoknem ciszy. W ostatecznej zamrożonej wersji Sędziego każdy przypadek z zerowym sygnałem danych wymaga pełnej ciszy na całym horyzoncie `0..127`.

---

## 2. Kontrole pozytywne i negatywne S0

Źródło: `artifacts/s0_noga02_calibration.json`, weryfikowane także testem `tests/test_s0_noga02_rsi_judge.py`.

| Kontrola | `ROUND_IA` (4) | `ROUND_IB` (4) | Faza I łącznie (8) | Faza II (12) | Werdykt |
|---|---:|---:|---:|---:|---|
| `OracleWitness02` (20 planarnych obwodów świadków) | **4 / 4** (`100.00%`) | **4 / 4** (`100.00%`) | **8 / 8** (`100.00%`) | **12 / 12** (`100.00%`) | `PASS` |
| `EmptyCircuit` (puste obwody) | **0 / 4** (`0.00%`) | **0 / 4** (`0.00%`) | **0 / 8** (`0.00%`) | **0 / 12** (`0.00%`) | `PASS` |
| `LinearCeiling` (stopień wej. $\le 2$, w tym pętle `6/8/12` i podwójna pętla `6+8` bez węzła wyciszenia) | — | — | — | **0 / 12** (`0.00%`) | `PASS` |
| `FakeDestructiveMuteR2_3` (kasowanie wewnątrz pętli na `R2_3_non_destructive_mute_mem6`) | — | — | — | **0 / 1** (`bit_accuracy_hidden = 0.818625`) | `PASS` |

---

## 3. Kalibracja szumu S0 (`S0_PrimitiveGraphMutator`, 5 świeżych ziaren `[201..205]`)

Komenda odtwarzająca:

```powershell
.\.venv\Scripts\python.exe -m judges.s0_calibration_02
```

Artefakt: `artifacts/s0_noga02_calibration.json` (czas łączny 5 ziaren wraz z kontrolami: `56,391 s` na `Intel(R) Core(TM) Ultra 9 275HX`, `CPython 3.12.10`). Mutator korzysta wyłącznie z `RsiBudgetedSimulator.evaluate_public(..., early_stop=True)`, bez biblioteki i z karą za układ całkowicie niemy (`SILENT_PENALTY = 0.25`).

| Ziarno | `ROUND_IA` (4) | `ROUND_IB` (4) | `PHASE2_EXAM` (12) | Rozwiązane zadania | Wywołania (`IA + IB + P2`) | Czas [s] |
|---:|---:|---:|---:|---|---:|---:|
| `201` | `3 / 4` (`75.00%`) | `0 / 4` (`0.00%`) | `1 / 12` (`8.33%`) | `IA_1`, `IA_3`, `IA_4`, `R2_2` | `4 421 + 16 000 + 90 053 = 110 474` | `10.895` |
| `202` | `3 / 4` (`75.00%`) | `0 / 4` (`0.00%`) | `0 / 12` (`0.00%`) | `IA_1`, `IA_3`, `IA_4` | `4 357 + 16 000 + 96 000 = 116 357` | `11.426` |
| `203` | `3 / 4` (`75.00%`) | `0 / 4` (`0.00%`) | `1 / 12` (`8.33%`) | `IA_1`, `IA_3`, `IA_4`, `R2_2` | `4 400 + 16 000 + 89 467 = 109 867` | `10.740` |
| `204` | `2 / 4` (`50.00%`) | `0 / 4` (`0.00%`) | `2 / 12` (`16.67%`) | `IA_1`, `IA_4`, `R2_2`, `R2_3` | `8 062 + 16 000 + 84 994 = 109 056` | `11.069` |
| `205` | `3 / 4` (`75.00%`) | `1 / 4` (`25.00%`) | `0 / 12` (`0.00%`) | `IA_1`, `IA_3`, `IA_4`, `IB_4` | `4 333 + 12 209 + 96 000 = 112 542` | `11.071` |
| **Średnia / SD** | **`70.00%`** | **`5.00%`** | **`6.67%`** | — | **śr. `111 659` / ziarno** | **`56.391`** |

- **`SD_calibration_02` (Faza II)**: **`6.9730 pp`** (`2 * SD_calibration_02 = 13.95 pp`)
- **Wyliczony i zamrożony próg z kontraktu `PRE_02_RSI.md`**:
  $$\text{PASS\_margin\_vs\_B0\_pp} = \max\left(25.0,\; \text{round}(2.0 \cdot 6.9730, 2)\right) = \mathbf{25.00\text{ pp}}$$

Wnioski kalibracyjne: prosty mutator prymitywny bez biblioteki jest nie-słomianym punktem odniesienia — osiąga `70,00%` w `ROUND_IA` (rozwiązując nie tylko zegary `IA_1`/`IA_4`, lecz w `4/5` ziaren także nieliniowy detektor zbocza `IA_3_pulse_edge`), `5,00%` w `ROUND_IB` (`IB_4_sr_clock6_latch` na ziarnie `205`) oraz `6,67%` w `PHASE2_EXAM` (`R2_2`, `R2_3`), pozostawiając jednocześnie `93,33 pp` przestrzeni pomiarowej bez nasycenia sufitu.

---

## 4. Zamrożony manifest SHA-256 (`judges/FROZEN_MANIFEST.json`)

Manifest wygenerowano bez modyfikacji `judges/integrity.py` komendą `.\.venv\Scripts\python.exe -m judges.integrity`. Wszystkie pięć oryginalnych sum SHA-256 z `NOGA_01_HRA` pozostało w 100% nienaruszonych, a weryfikacja `verify_frozen_judges()` zwraca `(True, [])`.

| Plik w `judges/` | Pochodzenie | Rozmiar LF [B] | SHA-256 (LF) |
|---|---|---:|---|
| `judges/__init__.py` | `NOGA_01_HRA` (nienaruszony) | `0` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `judges/_oracle_witnesses.py` | `NOGA_01_HRA` (nienaruszony) | `9 669` | `1fb73dde2052dad4f1dfe5f1b2520674cf42a2990a66959fc4c47bd78f283048` |
| `judges/integrity.py` | `NOGA_01_HRA` (nienaruszony) | `3 935` | `177b3c2c95daf27599edffae6f41db5e16ace22b3288ac991278fa4da4112200` |
| `judges/noga01_hra_judge.py` | `NOGA_01_HRA` (nienaruszony) | `49 071` | `5b2bba133c58c5bf2d517a90b211be97aacdb3ac1dff5d7844d141c8f1778b9d` |
| `judges/s0_calibration.py` | `NOGA_01_HRA` (nienaruszony) | `18 788` | `95908a4d72edd8dc67eabe803cba81e47e8eda33f43c46019a13ea5ab9373671` |
| `judges/_oracle_witnesses_02.py` | `NOGA_02_RSI` (nowy, zamrożony) | `15 890` | `a264f0a8673253b3c102d1cb4c053a50569f0f9ac25869ca3eabbd28713dcd67` |
| `judges/noga02_rsi_judge.py` | `NOGA_02_RSI` (nowy, zamrożony) | `69 524` | `cdbaab1a400eecf41e3da193c8e0c345abec070dfde549b003ebab26d7406fa5` |
| `judges/s0_calibration_02.py` | `NOGA_02_RSI` (nowy, zamrożony) | `26 486` | `8ea450daef932c8b27e9a50ce9c08cbbfea1b8cfc6c0ec4456f220e15ba965e0` |

---

## 5. Obowiązkowy punkt STOP po S0

Etap `S0` dla `NOGA_02_RSI` został zamknięty. Przed rozpoczęciem prac nad metodą w `inventor/rsi/` (etap `S1`) należy odebrać raport S0 i wpisać predykcje konfirmacyjne do `KSIEGA_PREDYKCJI.md`.
