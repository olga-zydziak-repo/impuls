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
- **PUNKT STOP PO `S0`**: zamrożono `judges/FROZEN_MANIFEST_07.json` (commit S0: **`b20fbc2`**, wypchnięty na `origin/main`, `116/116` testów OK, `verify-s0 ok: true`), nie utworzono `inventor/arc3/`, `exam_arc3_runs_executed = 0`.

---

## Iteracja `S1` — Percepcja obiektowa `64×64`, detekcja skali/HUD, redukcja `ACTION6` i `B1_NoveltyProbe` (`2026-12-29`)

- **Hipoteza `S1`**: Kanoniczna ekstrakcja obiektów 4-spójnych z detekcją skali kafelkowej, oddzieleniem statycznych/monotonicznych pasków HUD oraz redukcją przestrzeni `ACTION6(x, y)` do reprezentantów typów obiektowych z pamięcią `no-op` (`B1_NoveltyProbe`, bez modelu przejść i bez planowania) podniesie liczbę ukończonych poziomów i wynik `RHAE` na `DEV_ARC3` (`[71, 72]`, `1 500` akcji/grę) ponad `B0_Centroid` (`0,35` pkt `RHAE`, śr. `3,0` poziomów na `[71, 72]`), utrzymując max czas ścienny `<< 45,0 s/grę` i `0` naruszeń strażnika AST.
- **Mechanizm**: `inventor/arc3/perception.py` (detekcja kroku siatki przez NWD odcinków, `HudTracker`, 4-spójne obiekty z sygnaturą typu i punktem wewnętrznym `(x, y)`, śledzenie między podklatkami, redukcja `ACTION6` + filtr `no-op`) oraz `inventor/arc3/baseline_b1.py` (`B1_NoveltyProbe` wybierający najmniej zbadane pary `(akcja, typ_celu)` bez powtarzania udowodnionych `no-op` w tej samej klatce).
- **Kryterium obalenia `S1`**: naruszenie strażnika AST, przekroczenie limitu `45,0 s/grę`, lub gorszy wynik `B1_NoveltyProbe` niż `B0_Centroid` na obu ziarnach `[71, 72]` przy jednoczesnym braku redukcji akcji `no-op`.

### Wynik `S1` (`DEV_ARC3`, ziarna `[71, 72]`, `1 500` akcji/grę, `27,178 s` łącznie)
- **Strażnik AST**: `ok = True`, `0` naruszeń (`3` pliki w `inventor/arc3/`).
- **`B1_NoveltyProbe` (ziarno `71`)**: `RHAE = 0,523099` (wobec `B0_Centroid = 0,072769`, `+0,4503` pkt, `7,2×`), `2` ukończone poziomy, `133` `GAME_OVER` (spadek o `-38,1%` z `215`), max czas `2,8027 s << 45,0 s`, `runs_count == 1`.
- **`B1_NoveltyProbe` (ziarno `72`)**: `RHAE = 0,001303` (wobec `B0_Centroid = 0,506433`), `2` ukończone poziomy, `125` `GAME_OVER` (spadek o `-33,2%` z `187`), max czas `2,6502 s << 45,0 s`, `runs_count == 1`.
- **Diagnoza `S1`**: sama percepcja obiektowa z pamięcią `no-op` bez modelu przejść i bez planowania tnie liczbę `GAME_OVER` o `~36%` i mieści się w `< 3 s/grę`, lecz w reżimie równomiernego próbkowania `(akcja, typ_celu)` rozprasza budżet między zbyt wiele akcji zamiast budować wielokrokowe ścieżki (śr. `RHAE = 0,2622` vs `B0 = 0,2896`). Stanowi uczciwy, szybki baseline `B1_NoveltyProbe`.

---

## Iteracja `S2` — Indukcja lokalnego obiektowego automatu Moore'a (`Causal-MDL`) z podklatkami animacji (`2026-12-29`)

- **Hipoteza `S2`**: Rozbicie przejść na lokalne zdarzenia obiektowe (`MOVE`/`SLIDE`/`COLOR_CHANGE`/`SPAWN`/`VANISH`/`BLOCKED`/`GAME_OVER`), nauka lokalnych reguł warunkowych per typ obiektu i kierunek/kliknięcie oraz synteza dyskretnych rejestrów ukrytych pod formalną bramką `Causal-MDL` (zgodną z `judges/judge_07_arc3.py`) osiągnie trafność predykcji 1-krokowej obiektów na dynamicznych przejściach po `50` akcjach **`>= 50,0%`** na `DEV_ARC3` (`[71, 72]`) oraz **`>= 95,0%`** dokładnej trafności klatek na `SynthMoore3LevelGame`.
- **Mechanizm**: `inventor/arc3/mdl_gates.py` (bramki `Causal-MDL` i `Gödel-MDL` bez importu `judges/`) oraz `inventor/arc3/world_model.py` (obiektowy model Moore'a z obsługą podklatek animacji, regułami ruchu/ślizgu/pchania/kliknięcia `ACTION6` z cofaniem do ogólnego typu i indukcją rejestrów ukrytych).
- **Kryterium obalenia `S2`**: trafność predykcji 1-krokowej na przejściach dynamicznych po 50 akcjach `< 50,0%` na `DEV_ARC3`, lub `< 95,0%` na `SynthMoore3LevelGame`, lub naruszenie strażnika AST.

---

## Iteracje `S3` i `S4` — Planista mentalny, `Phi_LOSE`, `A1_OMM_NoRSI` oraz pętla `Within-Game RSI` (`Full_OMM_RSI`, `2026-12-29`)

- **Hipoteza `S3–S4`**:
  1. Indukcja `Phi_LOSE` przy `GAME_OVER` oraz szybki planista mentalny w `M_t` (`>= 10` kroków mentalnych na akcję rzeczywistą, `<= 45,0 s/grę`) ograniczą `GAME_OVER` i zwiększą skuteczność `A1_OMM_NoRSI` wobec `B1_NoveltyProbe`.
  2. Transfer zweryfikowanego pakietu `(M_l, Phi_WIN, Phi_LOSE, H_l)` w `Full_OMM_RSI` przy ścisłym parytecie Poziomu 1 względem `A1_OMM_NoRSI`:
     - zaliczy `SynthMoore3LevelGame` z trafnością klatek **`>= 95,0%`** i redukcją akcji na poziomach `2–3` **`>= 2,0×`** wobec `A1_OMM_NoRSI`;
     - osiągnie na `DEV_ARC3` (`[71, 72]`) trafność 1-krokową obiektów na przejściach dynamicznych po 50 akcjach **`>= 50,0%`**, `>= 10` kroków mentalnych / akcję i przewagę nad `A1_OMM_NoRSI`.
- **Mechanizm**: `inventor/arc3/planner.py` (symboliczny BFS na siatce dla gier kierunkowych + 2-krokowy lookahead mentalny na zredukowanych klasach `ACTION6` z twardym wykluczeniem `Phi_LOSE`) oraz `inventor/arc3/agent.py` (wspólny kod Poziomu 1 dla `A1` i `Full`, kompilator pakietów transferowych pod bramką `Causal-MDL`/`Gödel-MDL` z lokalnym wycofywaniem sprzecznych reguł na nowym poziomie).
- **Kryterium obalenia `S3–S4`**: nieprzejście testu `SynthMoore3LevelGame` (`< 95%` klatek lub `< 2,0×` redukcji akcji), naruszenie parytetu Poziomu 1 `A1 == Full`, trafność dynamiczna po 50 akcjach `< 50,0%`, `< 10` kroków mentalnych/akcję, lub przekroczenie `45,0 s/grę`.

### Wyniki `S2–S4` (przebieg diagnostyczny po naprawie `HazardModel` i wielozdarzeniowych reguł `OMM`, ziarno `71`)
- **Krytyczna obserwacja z pierwszej próby `S3–S4`**: dobrowolne wywołanie `GameAction.RESET` w stanie `NOT_FINISHED` otwierało nowy bieg w `Scorecard` (`runs_count > 1`), co natychmiast wychwycił zamrożony `Arc3OfflineBroker`. Po ograniczeniu `request_reset()` wyłącznie do `GAME_OVER` wszystkie epizody zachowują `runs_count == 1`. Ponadto w pierwszej próbie `HazardModel` po pojedynczym `GAME_OVER` z wyczerpania licznika kroków banował normalne klikalne typy obiektów; zastąpiono to kryterium przyczynowym (`safe == 0` lub `go/(safe+go) >= 0,5`).
- **Wynik `S2–S4` po poprawce (`DEV_ARC3`, ziarno `71`, `1 500` akcji/grę)**:
  - **`dynamic_1step_obj_acc_after_50`**: **`79,71%`** (`Full_OMM_RSI`) / **`85,12%`** (`A1_OMM_NoRSI`) — `9/10` epizodów osiągnęło `58,6%–98,0%` (`>> 50,0%` wg `§5A`);
  - **`mean_mental_steps_per_real_action`**: **`275,10`** (`>> 10,0` wg `§5A`), max czas **`4,43 s << 45,0 s`**;
  - **`level1_parity_a1_vs_full`**: **`True`**; **`nonempty_transfer_pkg_on_all_l1_wins`**: **`True`**;
  - **`SynthMoore3LevelGame`**: trafność klatek **`97,78%`** (`>= 95%`), `level1_trajectory_identical = True`, lecz `levels_2_3_action_ratio = 1,5135×` (`< 2,0×`), ponieważ na Poziomie 2 `NAV_GOAL(5)` szedł najpierw pod zamkniętą bramkę mimo zapisanego `candidate_prereq_colors = [3]`;
  - **`DEV_ARC3` (ziarno `71`)**: `A1_OMM_NoRSI` = `0,025571` pkt `RHAE` (`2` poziomy, `171` `GAME_OVER`), `Full_OMM_RSI` = `0,025571` pkt `RHAE` (`2` poziomy, `171` `GAME_OVER`, `0` gier z poziomem `>= 2`).
- **Diagnoza wąskich gardeł przed `S5`**:
  1. W `world_model.py` akcja `ACTION7` (cofnięcie) była błędnie dopisywana do `action_deltas` obok `ACTION1..4`.
  2. W `planner.py` brakowało grafu odwiedzonych przejść `(frame_hash, action) -> next_frame_hash` (anty-cofanie pętli `A -> B -> A` w grach klikanych `ACTION6`) oraz kolejności `candidate_prereq_colors` przed `goal_color` w `NAV_TO_GOAL`.
  3. W transferze `Full_OMM_RSI` na Poziom `>= 2` nie przenoszono udowodnionych klas `no-op` ani aktywnych typów klikalnych `responsive_click_colors` z Poziomu 1.

---

## Iteracja `S5` — Anty-pętlowy graf przejść, czyste delty `ACTION1..4`, pełny transfer `M_l`/`no-op` i 4-wariantowa drabina na `DEV_ARC3` (`[71, 72]`, `2026-12-29`)

- **Hipoteza `S5`**:
  1. Ograniczenie `action_deltas` wyłącznie do `ACTION1..4`, priorytetyzacja `candidate_prereq_colors` w `NAV_TO_GOAL`, dodanie ogólnego grafu przejść z blokadą natychmiastowego cofania (`anti-undo`) i szukaniem krawędzi frontu, oraz transfer klas aktywnych/`no-op` w `Full_OMM_RSI`:
     - podniesie `levels_2_3_action_ratio` na `SynthMoore3LevelGame` do **`>= 2,0×`** przy zachowaniu trafności klatek **`>= 95,0%`** (pełne zaliczenie wszystkich `5` warunków `§5A`),
     - podniesie wynik `Full_OMM_RSI` i liczbę ukończonych poziomów na `DEV_ARC3` (`[71, 72]`) powyżej `B0_Centroid` (`0,29` pkt) i `B1_NoveltyProbe` (`0,26` pkt), weryfikując jednocześnie formalną bramkę `§5B` (`>= 4,50` pkt `RHAE` i `>= +1,00` nad `A1`) przed punktem `STOP`.
- **Kryterium obalenia `S5`**: brak spełnienia `§5A` (`< 2,0×` na `SynthMoore3LevelGame`, `< 50%` trafności dynamicznej, `< 10` kroków mentalnych, lub `> 45 s/grę`) lub niespełnienie `§5B` na `DEV_ARC3` (`[71, 72]`), co automatycznie zatrzyma bramkę `--confirm` w punkcie `STOP` bez dotykania `EXAM_ARC3`.

### Wyniki końcowe `S5` (4-wariantowa drabina na `DEV_ARC3` `[71, 72]` + `SynthMoore3LevelGame`, `130,236 s`, `exam_arc3_runs_executed = 0`)

Artefakty: `artifacts/dev07_arc3_seed71.json`, `artifacts/dev07_arc3_seed72.json`, `artifacts/AUDIT_SNAPSHOT_07_PRECONFIRM.txt`.

1. **Syntetyczna gra `SynthMoore3LevelGame` (`S0.2` / `§5A` — ZALICZONE)**:
   - `level1_trajectory_identical`: **`True`** (`17` akcji dla `A1_OMM_NoRSI` i `Full_OMM_RSI`), `runs_count == 1`;
   - `full_synth_frame_acc`: **`97,14%`** (`>= 95,0%`);
   - `levels_2_3_action_ratio`: **`2,1538×`** (`>= 2,0×`: `A1_OMM_NoRSI` = `56` akcji na L2–L3 `[26, 30]` vs `Full_OMM_RSI` = `26` akcji optymalnych `[12, 14]`).

2. **Pełna 4-wariantowa drabina na `DEV_ARC3` (`10` gier, `1 500` akcji/grę, `runs_count == 1`)**:

| Wariant | Ziarno | Śr. `RHAE` | Ukończ. poziomy (suma) | Gry z poz. `>= 2` | `GAME_OVER` | Trafność dyn. 1-kr. (`>50`) | Kroki ment./akcję | Max czas [s] | Parytet L1 (`A1==Full`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| `B0_Centroid` | `71` | `0,072769` | `3` | `1` | `215` | — | `0,0` | `1,7066` | — |
| `B1_NoveltyProbe` | `71` | `0,523099` | `2` | `0` | `133` | — | `0,0` | `2,8101` | — |
| `A1_OMM_NoRSI` | `71` | `0,018449` | `3` | `0` | `184` | `78,53%` | `220,58` | `3,1928` | **`True`** |
| `Full_OMM_RSI` | `71` | `0,018449` | `3` | `0` | `183` | **`76,55%`** | **`218,02`** | **`3,1786`** | **`True`** |
| `B0_Centroid` | `72` | `0,506433` | `3` | `0` | `187` | — | `0,0` | `1,9224` | — |
| `B1_NoveltyProbe` | `72` | `0,001303` | `2` | `0` | `125` | — | `0,0` | `2,5493` | — |
| `A1_OMM_NoRSI` | `72` | `0,041496` | `4` | `0` | `177` | `73,74%` | `231,03` | `3,2716` | **`True`** |
| `Full_OMM_RSI` | `72` | `0,041496` | `4` | `0` | `194` | **`76,63%`** | **`265,14`** | **`3,9212`** | **`True`** |

3. **Status bramek kontraktu `§5A` i `§5B` (suche sprawdzenie `check_confirm_preconditions_07`, `exam_arc3_runs_executed = 0`)**:
   - **`§5A` (sprawność modelu świata): ZALICZONE w `5/5` kryteriów na obu ziarnach `[71, 72]`** (`S0 PASS`, `0` naruszeń AST, trafność dynamiczna `76,55%` / `76,63% >= 50,0%`, `218,02` / `265,14 >= 10` kroków mentalnych/akcję przy max czasie `3,18–3,92 s << 45,0 s`, niepuste pakiety transferowe `(M_1, Phi_1, H_1)` na wszystkich `3/3` i `4/4` ukończonych Poziomach 1, oraz `SynthMoore3LevelGame`: `97,14% >= 95%` i `2,1538× >= 2,0×`).
   - **`§5B` (ochrona jednorazowego `EXAM_ARC3`): NIESPEŁNIONE — TWARDY STOP PRZED `--confirm`**: `Full_OMM_RSI = 0,0184` / `0,0415` pkt `RHAE < 4,50` oraz `Full - A1 = +0,0000 < +1,00` (`0` gier z ukończonym Poziomem `>= 2`).
   - **Diagnoza naukowa (bez podglądania skarbca)**: lokalny model obiektowy 1-krokowy (`M_t`) uczy się fizyki przejść realnych gier `ARC-AGI-3` (`~76,6%` trafności dynamicznej po 50 akcjach) i realizuje pełny transfer między poziomami w środowisku z lokalnym warunkiem celu (`SynthMoore3LevelGame`: `2,15×`), natomiast w realnych zagadkach `ARC-AGI-3` wąskim gardłem pozostaje **luka semantyczna globalnego warunku celu `Phi_WIN`** (brak bezmodelowego sygnału odległości do globalnego wzorca/relacji wygranej) oraz kwadratowa kara `RHAE ~ (h/a)^2` za długą eksplorację zimnego startu na Poziomie 1 (`3–4` ukończone poziomy dają tylko `0,02–0,04` pkt `RHAE`).
- **PUNKT STOP PO `S5` PRZED `--confirm`**: zatrzymanie zgodnie z `§8`, wygenerowano `artifacts/AUDIT_SNAPSHOT_07_PRECONFIRM.txt`, `exam_arc3_runs_executed = 0`, `.arc3_exam_vault/` nie istnieje.

---

## Wpis diagnostyczny — `ARC3 X-Ray Simulator` i pakiet wizyjny (`2026-12-29`)

- **Stan bazowy przed instrumentacją**: commit **`f46aba3`** (`121/121` testów OK, `0` błędów manifestów i AST).
- **Instrumentacja nieinwazyjna (`record_xray: bool = False`)**:
  - Dodano w `inventor/arc3/agent.py` oraz `inventor/arc3/world_model.py` wyłącznie w pamięci (zero I/O, `0` naruszeń strażnika AST) opcjonalny zapis migawek umysłu agenta (`hud_mask`, `objects` z rolami, `predicted_next_frame` przed `omega_{t+1}`, `error_mask`, `plan_reason`, `mental_steps`, `M_t`, `Phi_WIN`, `Phi_LOSE`, `hidden_registers`, `H_l`, `noop_actions`) oraz interfejs pojedynczego kroku `begin_episode`/`step_agent`/`step_manual` dla trybu `--live`.
  - Test jednostkowy `test_06_record_xray_non_invasive_bit_for_bit_parity` potwierdził bitową identyczność trajektorii i `RHAE` między `record_xray=False` a `record_xray=True` zarówno na `SynthMoore3LevelGame`, jak i na epizodzie `DEV_ARC3` (`episode_00`, ziarno `71`).
- **Wygenerowane narzędzia diagnostyczne (czysty Python `stdlib` + `numpy 2.2.6`, `0` nowych paczek `pip`, Blind Vault, `exam_arc3_runs_executed = 0`)**:
  - Samowystarczalny odtwarzacz HTML5 `artifacts/arc3_viewer/index.html` (4 zsynchronizowane panele Canvas + oś zdarzeń + tryb plikowy `file://` bez CORS dla `11` śladów RLE + tryb żywy `--live --port 8765` z obsługą agenta i sterowania ręcznego człowieka przez `Arc3OfflineBroker`).
  - Pakiet multimodalny `artifacts/arc3_gemini_vision/`: `11` plansz `*_storyboard.png` (powiększenie `4×`, `3` kolumny `256×256` px, do `8` kluczowych klatek diagnostycznych), plansza zbiorcza `overview_dev07_seed71.png` oraz zwięzły raport tekstowy `GEMINI_VISION_DIGEST_07.txt` (`18 837 B`).







