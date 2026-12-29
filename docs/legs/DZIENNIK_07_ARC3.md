# Dziennik przebiegów — `NOGA_07_ARC3_OMM` (`DZIENNIK_07_ARC3.md`)

- **Kontrakt**: `docs/legs/PRE_07_ARC3_OMM.md` (`v1.0 — RATYFIKOWANY 2026-12-29`)
- **Zwiad / Rozpoznanie**: `docs/legs/ZWIAD_07_ARC_AGI_3.md`, `docs/legs/RECON_07_ARC3.md` (`commit 92a7fbe`)
- **Zasada append-only**: wpisy dopisywane chronologicznie; dla każdego kroku najpierw hipoteza, mechanizm i kryterium obalenia, a dopiero po wykonaniu zmierzone liczby.
- **Niezmiennik izolacji egzaminu**: `exam_arc3_runs_executed = 0` przez całe `S0..S5` (fizyczny brak `.arc3_exam_vault/`).

---

## Wpis 0 — Otwarcie etapu `S0` (Przyrządy przed metodą, `2026-12-29`)

- **Stan wejściowy**: commit `92a7fbe`, `108/108` testów jednostkowych OK, nienaruszone `FROZEN_MANIFEST.json` i `FROZEN_MANIFEST_06.json`, brak katalogu `inventor/arc3/`, brak `.arc3_exam_vault/`, `.arc3_offline_vault/` zawiera wyłącznie `10` gier `DEV_ARC3`, `exam_arc3_runs_executed = 0`.
- **Cel `S0`**: zbudowanie, weryfikacja i zamrożenie w `judges/FROZEN_MANIFEST_07.json` kompletnego zestawu przyrządów pomiarowych przed napisaniem kodu metody:
  1. `judges/arc3_07_splits.json` — zamrożony ślepy podział `DEV_ARC3 (10)` / `EXAM_ARC3 (15)` z `seed = 202607` + weryfikator fizycznej izolacji `EXAM_ARC3`.
  2. `judges/arc3_broker.py` — szczelny broker `OperationMode.OFFLINE` ukrywający `env`, anonimizujący `game_id -> episode_idx`, blokujący `env.reset()` (`runs_count == 1`), zwracający kopie ramek `int8 (64, 64)` i pilnujący limitów `1 500` akcji / `45,0 s`.
  3. `tests/test_arc3_07_guards.py` — strażnik AST i izolacji `S0.1` + asercja skali `Scorecard` (`0..100` pkt `RHAE`, wzór `(h/a)^2` z pułapem `1,15`, wagi $w_l = l$, `runs_count == 1`).
  4. `judges/arc3_synth_moore.py` + `judges/judge_07_arc3.py` — 3-poziomowa syntetyczna gra Moore'a `64×64`, formalna bramka `Causal-MDL / Gödel-MDL`, kontrola pozytywna `S0.2`, kontrola negatywna `S0.3`, twarda blokada `--confirm` (`§5A + §5B`) i mechaniczny kalkulator werdyktu `§4`.
  5. Kalibracja `S0.4`: odtworzenie `B0_UniformRandom` (`500` akcji, seed `71` -> `0` poziomów, `RHAE = 0,0`) oraz 5-ziarnowy pomiar `B0_Centroid` (`[71..75]`, `1 500` akcji/grę na `DEV_ARC3`) wyznaczający `sigma_seed` i zamrożone progi liczbowe w `artifacts/s0_noga07_calibration.json`.
- **Kryterium obalenia `S0`**: jakikolwiek błąd w `S0.1–S0.4`, naruszenie izolacji `EXAM_ARC3` (`exam_arc3_runs_executed != 0`), naruszenie `runs_count == 1`, lub regresja w dotychczasowych `108` testach i manifestach `NOGA_01..06`.

### Wynik pomiaru i zamrożenia `S0` (`2026-12-29`, `PASS`, `54,689 s`, `exam_arc3_runs_executed = 0`)

Komenda: `.\.venv\Scripts\python.exe -m judges.judge_07_arc3 --calibrate-s0 --freeze-s0`
Artefakty: `artifacts/s0_noga07_calibration.json`, `judges/FROZEN_MANIFEST_07.json`.

- **`S0.1` (`PASS`)**:
  - Rozłączność `10` `DEV_ARC3` / `15` `EXAM_ARC3` (`0` wspólnych ID), `.arc3_offline_vault/` zawiera dokładnie `10` gier `DEV_ARC3`, `.arc3_exam_vault/` nie istnieje, `exam_arc3_runs_executed = 0`.
  - Strażnik AST (`tests/test_arc3_07_guards.py`): `inventor/arc3/` nieobecny (stan S0-clean), pozytywne i negatywne snippety zweryfikowane.
  - Asercja skali `Scorecard` (`OperationMode.OFFLINE`, `runs_count == 1`): `r11l-495a7899` (`seed 72005`: `RHAE = 4,761905`, błąd `0,0`, pułap `115,0` w `level_scores` wyzwolony) i `cd82-fb555c5d` (`seed 72001`: `RHAE = 0,239979`, błąd `0,0`).
- **`S0.2` (`PASS`)**: 3-poziomowa gra syntetyczna `SynthMoore3LevelGame` przez `Arc3OfflineBroker` (`runs_count == 1`):
  - Zgodność trajektorii Poziomu 1: `True` (`31` akcji dla obu polityk);
  - Promocja ukrytego rejestru pod `Causal-MDL`: `True` (`gain = 3,60964 > 3,5` bitów, `0` sprzeczności);
  - Promocja transferu pod `Gödel-MDL`: `True` (`gain = 2,751066 > 2,0` bitów, `0` regresji);
  - Trafność 1-krokowa klatek `RSI`: **`95,92%`** (`47/49 >= 95%`);
  - Akcje na poziomach 2–3: `NoRSI = 68` (`29 + 39`) vs `RSI = 26` (`12 + 14`) -> redukcja **`2,6154×`** (`>= 2,0×`); `RHAE`: `85,0676` vs `13,8849`.
- **`S0.3` (`PASS`)**:
  - Losowa permutacja następników (`5` ziaren): `0` promowanych rejestrów, `0` promowanych makr;
  - Wstrzyknięta sprzeczność przejścia / regresja poziomu: `0` promowanych rejestrów, `0` promowanych makr, `rollback_verified = True`.
- **`S0.4` (`PASS`)**:
  - Reprodukcja `RECON_07` (`B0_UniformRandom`, `500` akcji, seed `71`, przez `Arc3OfflineBroker`): `0` ukończonych poziomów, `RHAE = 0,000000`, `47` `GAME_OVER`, `runs_count == 1`.
  - Kalibracja `B0_Centroid` (`1 500` akcji/grę, `10` gier `DEV_ARC3`, `runs_count == 1`):

| Ziarno | Śr. `RHAE` (`10` gier) | Ukończone poziomy (suma) | Gry z poziomem `>= 2` | `GAME_OVER` (suma) | Śr. / max czas [s] | `runs_count == 1` |
|---:|---:|---:|---:|---:|---:|:---:|
| `71` | `0,072769` | `3` | `1` | `215` | `0,9800` / `2,6574` | Tak |
| `72` | `0,506433` | `3` | `0` | `187` | `1,0507` / `2,8572` | Tak |
| `73` | `0,457308` | `4` | `0` | `198` | `0,9801` / `2,3136` | Tak |
| `74` | `0,469974` | `4` | `0` | `187` | `1,0419` / `3,0877` | Tak |
| `75` | `0,236738` | `4` | `0` | `197` | `1,0082` / `2,6842` | Tak |
| **Podsumowanie (`[71..75]`)** | **śr. `0,348644`, `sigma_seed = 0,187120`** | **śr. `3,6`** | `0–1` | śr. `196,8` | max `3,0877 < 45,0` | **50/50 Tak** |

- **Zamrożone progi liczbowe (`§4`, przed `S1`)**:
  - `sigma_seed = 0,187120` pkt `RHAE` (`ddof = 1`);
  - `pass_delta_vs_b1 = max(3,00, 3 * 0,187120) = 3,000000` pkt `RHAE`;
  - `pass_delta_vs_a1 = max(2,00, 2 * 0,187120) = 2,000000` pkt `RHAE`;
  - `death_regression_vs_a1 = max(0,50, 0,187120) = 0,500000` pkt `RHAE`.
- **PUNKT STOP PO `S0`**: zamrożono `judges/FROZEN_MANIFEST_07.json`, nie utworzono `inventor/arc3/`, `exam_arc3_runs_executed = 0`.

