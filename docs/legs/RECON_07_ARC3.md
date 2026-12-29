# RECON_07_ARC3 — Rozpoznanie techniczne środowiska `ARC-AGI-3` (`OperationMode.OFFLINE`)

- **Data UTC**: `2026-12-29`
- **Noga**: `NOGA_07_ARC3_OMM` (faza rozpoznania technicznego przed spisaniem kontraktu `PRE_07_ARC3_OMM.md`)
- **Dokument zwiadu**: `docs/legs/ZWIAD_07_ARC_AGI_3.md`
- **Skrypt sondy**: `scripts/run_recon07_arc3.py`
- **Artefakty pomiarowe**: `artifacts/recon07_arc3_probe.json`, `artifacts/recon07_arc3_candidate_splits.json`
- **Higiena ślepego skarbca i izolacja egzaminu**:
  - Skarbiec `.arc3_offline_vault/` jest ignorowany przez Git (`.gitignore`); nie otwierano, nie czytano ani nie parsowano żadnego pliku źródłowego gier; nie użyto `inspect.getsource`, `env.__dict__` ani `copy.deepcopy`.
  - **`exam_arc3_runs_executed = 0`** (`0` wywołań `make()`/`reset()`/`step()` na żadnej z `15` gier `EXAM_ARC3`, `0` gier `EXAM_ARC3` w `.arc3_offline_vault/`).
  - Nie utworzono pakietu `inventor/arc3/` ani kodu solwera `OMM-RSI`.

---

## 1. Środowisko i ślepy podział publicznej puli gier

| Parametr | Zmierzona wartość |
|---|---|
| Python | `3.12.10` (`.venv`, Windows 11) |
| `arc-agi` / `arcengine` | `0.9.10` / `0.9.3` |
| `numpy` | `2.2.6` *(uwaga operacyjna poniżej)* |
| `ARC_API_KEY` (env / `.env`) | `False` / `False` (`arc-agi` pobiera klucz anonimowy przy synchronizacji katalogu; sama sonda działa w 100% bez sieci w `OperationMode.OFFLINE`) |
| Liczba publicznych gier w katalogu `ARC-AGI-3` | **`25`** (`full_public_set_available = True`) |
| Podział ślepy (`seed = 202607`, `40% / 60%`) | **`DEV_ARC3 = 10` gier** / **`EXAM_ARC3 = 15` gier** (`artifacts/recon07_arc3_candidate_splits.json`) |
| Gry `DEV_ARC3` (zbuforowane w `.arc3_offline_vault/`) | `ar25-0c556536`, `cd82-fb555c5d`, `dc22-fdcac232`, `ft09-0d8bbf25`, `lf52-271a04aa`, `r11l-495a7899`, `re86-8af5384d`, `s5i5-18d95033`, `sk48-d8078629`, `tn36-ef4dde99` |
| Wywołania na `EXAM_ARC3` | **`0`** (`exam_arc3_overlap_in_vault = 0`, `exam_arc3_runs_executed = 0`) |

**Uwaga środowiskowa (Windows 11 WDAC / Smart App Control)**: domyślna instalacja `pip install arc-agi` pobrała koło `numpy 2.6.0`, w którym moduł natywny `numpy/random/_common*.pyd` był blokowany przez politykę kontroli aplikacji Windows (objawiało się to błędem ładowania wyłącznie w grze `lf52-271a04aa`). Przypięcie stabilnego koła `numpy==2.2.6` (zgodnego z wymogiem `arcengine >= 1.24.0`) usunęło błąd — wszystkie `10/10` gier `DEV_ARC3` działają poprawnie w izolacji bez dostępu do sieci. Dla przyszłego `PRE_07` należy zapisać wymóg `numpy==2.2.6` w wymaganiach środowiskowych.

---

## 2. Kontrakt API i zachowanie `Scorecard` w `OperationMode.OFFLINE`

Zmierzono bezpośrednio w izolacji bez sieci (`OperationMode.OFFLINE`, próbka główna `ar25-0c556536` + weryfikacja `ACTION6` na wszystkich `9` grach z `ACTION6` w `DEV_ARC3`):

- **Obiekt obserwacji**: `FrameDataRaw` z polami `game_id`, `state`, `levels_completed`, `win_levels`, `action_input`, `guid`, `full_reset`, `available_actions` oraz atrybutem `frame`.
- **Format ramek**: `obs.frame` jest listą `list[numpy.ndarray]` podklatek animacji wygenerowanych w pojedynczym kroku `step()`; każda podklatka ma kształt **`(64, 64)`**, typ **`int8`** i wartości całkowite w zakresie **`0..15`** (np. `0..11` na `ar25-0c556536`).
- **Akcje i stany**:
  - `obs.available_actions`: `list[int]` mapujące się na `GameAction` (`1..7`, gdzie `0 = RESET`).
  - `ACTION6(x, y)`: przyjmuje słownik `data={"x": x, "y": y}` (`0 <= x, y <= 63`); zweryfikowano **`2 363 / 2 363`** poprawnych wywołań w `DEV_ARC3`.
  - `GameState`: `NOT_PLAYED`, `NOT_FINISHED`, `WIN`, `GAME_OVER`.
  - `levels_completed` (`int`) oraz `win_levels` (`int`, łączna liczba poziomów w grze: od `6` do `10` w `DEV_ARC3`).
- **KRYTYCZNE: Lokalny `Scorecard`, referencje człowieka $h_{l,e}$ i semantyka resetu**:
  1. **`offline_has_human_baselines_h_le = True` oraz `offline_computes_rhae_score = True`**: lokalny `Scorecard` w `OperationMode.OFFLINE` udostępnia wektor referencyjnych akcji człowieka `level_baseline_actions` (np. `[32, 50, 75, 37, 89, 159, 233, 73]` dla `ar25-0c556536`) i **wylicza oficjalny wynik `RHAE` w 100% lokalnie bez połączenia z serwerem**.
  2. **Różnica między `env.step(GameAction.RESET)` a `env.reset()`**:
     - `arcade.make(...)` od razu inicjalizuje grę w stanie `GameState.NOT_FINISHED` (`runs_count = 1`, `actions = 0`, `resets = 0`, `env.observation_space != None`).
     - **`env.step(GameAction.RESET)`** resetuje bieżący poziom wewnątrz **tej samej rozgrywki** (`runs_count = 1`) i **dolicza `+1` do `actions`, `level_actions[l]` oraz `resets`** (po 3 akcjach: `actions = 3, resets = 0`; po `step(GameAction.RESET)`: `actions = 4, resets = 1`, `level_actions[0] = 4`).
     - **`env.reset()`** tworzy **nowy wpis rozgrywki** (`runs_count: 1 -> 2`) z wyzerowanymi licznikami `actions = 0, resets = 0` — bezpośrednie udostępnienie `env.reset()` agentowi stanowiłoby lukę pozwalającą na zerowanie kosztu akcji w `Scorecard`.

---

## 3. Przepustowość CPU i profil percepcyjny na `DEV_ARC3`

Pomiar jednowątkowy CPU na `4 953` zmierzonych krokach (`10` gier `DEV_ARC3`, budżet `500` akcji/grę, w pełni offline):

- **Przepustowość silnika**: **`4 056,13 steps/s`**; średnio **`0,2465 ms/step`**, mediana **`0,1661 ms/step`**, **`p95 = 0,7225 ms/step`**.
- **Udział gier z `ACTION6(x, y)`**: **`90,0%`** (`9 / 10` gier; jedyna gra bez `ACTION6` w `DEV_ARC3` to `re86-8af5384d`).
- **Udział kroków z wieloklatkową animacją (`len(frames) > 1`)**: **`33,84%`** (do `16` podklatek na krok w `lf52` i `15` w `cd82`).
- **Profil klatki początkowej Poziomu 1**:
  - 4-spójne składowe jednokorowe (po odjęciu modalnego tła): min `11`, mediana **`36,0`**, średnia **`36,0`**, max `64`.
  - 4-spójne składowe na łącznej masce pierwszoplanowej: min `2`, mediana **`9,5`**, średnia **`12,5`**, max `30`.
  - Aktywna paleta kolorów: min `6`, mediana **`6,5`**, średnia **`7,1`**, max `10`.

| Gra (`DEV_ARC3`) | `win_levels` | `ACTION6` | Paleta | Skł. 4-sp. (kolor / fg) | Ułamek animacji (`max_sub`) | `steps/s` | `ms/step` śr. / `p95` |
|---|---:|:---:|---:|---:|---:|---:|---:|
| `ar25-0c556536` | `8` | Tak | `6` | `11` / `4` | `0,00%` (`1`) | `2 913,2` | `0,343` / `0,546` |
| `cd82-fb555c5d` | `6` | Tak | `6` | `13` / `5` | `16,33%` (`15`) | `3 636,8` | `0,275` / `1,271` |
| `dc22-fdcac232` | `6` | Tak | `10` | `35` / `8` | `0,00%` (`1`) | `4 321,7` | `0,231` / `0,473` |
| `ft09-0d8bbf25` | `6` | Tak | `7` | `64` / `29` | `93,40%` (`5`) | `2 167,1` | `0,461` / `1,014` |
| `lf52-271a04aa` | `10` | Tak | `6` | `58` / `2` | `100,00%` (`16`) | `2 191,8` | `0,456` / `1,600` |
| `r11l-495a7899` | `6` | Tak | `7` | `37` / `30` | `71,54%` (`3`) | `5 644,7` | `0,177` / `0,420` |
| `re86-8af5384d` | `8` | Nie | `6` | `23` / `11` | `0,00%` (`1`) | `5 717,4` | `0,175` / `0,337` |
| `s5i5-18d95033` | `8` | Tak | `7` | `27` / `13` | `0,00%` (`1`) | `17 263,9` | `0,058` / `0,102` |
| `sk48-d8078629` | `8` | Tak | `10` | `45` / `2` | `52,71%` (`3`) | `5 962,7` | `0,168` / `0,393` |
| `tn36-ef4dde99` | `7` | Tak | `6` | `47` / `21` | `3,66%` (`7`) | `8 601,0` | `0,116` / `0,207` |

---

## 4. Kalibracja dwóch bezmodelowych próbników bazowych (`500` akcji/grę, ziarna `[71, 72]`)

Oba próbniki uruchamiano w trybie pojedynczej ciągłej rozgrywki (`runs_count = 1`, reset po `GAME_OVER` wyłącznie przez `step(GameAction.RESET)` wliczany do budżetu `500` akcji):

| Próbnik bazowy | Ziarno | Ukończone poziomy (suma / `10` gier) | `GAME_OVER` (suma) | Śr. `RHAE` (`10` gier) | Śr. czas / grę [s] | Gry z ukończonym poziomem |
|---|---:|---:|---:|---:|---:|---|
| `B0_UniformRandom` | `71` | `0` | `47` | `0,000000` | `0,1311` | — |
| `B0_UniformRandom` | `72` | `0` | `47` | `0,000000` | `0,1322` | — |
| **`B0_UniformRandom` (śr. / rozrzut)** | `[71, 72]` | **`0,0` / `0`** | **`47,0`** | **`0,000000` / `0,000000`** | **`0,1316`** | `0` gier |
| `B0_ObjectCentroidRandom` | `71` | `1` | `59` | `0,066210` | `0,3366` | `r11l` (`1`, `RHAE=0,6621`) |
| `B0_ObjectCentroidRandom` | `72` | `3` | `56` | `0,506433` | `0,3744` | `cd82` (`1`, `0,2400`), `r11l` (`1`, `4,7619`), `tn36` (`1`, `0,0624`) |
| **`B0_ObjectCentroidRandom` (śr. / rozrzut)** | `[71, 72]` | **`2,0` / `2`** | **`57,5`** | **`0,286322` / `0,440223`** | **`0,3555`** | `1–3` gry (Poziom 1) |

**Wniosek konstrukcyjny**: losowanie po `4 096` pikselach daje `0` ukończonych poziomów (`RHAE = 0,0`), natomiast samo rzutowanie `ACTION6` na centroidy 4-spójnych składowych obiektowych daje `1–3` ukończone poziomy (`RHAE = 0,2863`) w `< 0,38 s / grę`, przy dużym rozrzucie między ziarnami (`0,4402`) wskazującym na potrzebę `>= 5` ziaren konfirmacyjnych w `PRE_07`.

---

## 5. Projekt szczelnego brokera `judges/arc3_broker.py` i strażników AST dla `PRE_07`

### 5.1. Projekt brokera `judges/arc3_broker.py` (strefa zamrożona `S0`)
1. **Nieprzezroczysta izolacja obiektu środowiska**: broker przechowuje instancję `Arcade(OperationMode.OFFLINE, environments_dir=".arc3_offline_vault")` oraz `LocalEnvironmentWrapper` w prywatnym stanie procesu i **nigdy** nie przekazuje referencji `env` ani `Arcade` do agenta `inventor/arc3/`.
2. **Niemutowalny kontrakt obserwacji (`Arc3Observation`)**: agent otrzymuje wyłącznie kopię niemutowalną `(frames: tuple[bytes, ...] lub tuple[tuple[tuple[int,...],...]], available_actions: tuple[int, ...], state: str, levels_completed: int, win_levels: int, actions_used: int, actions_remaining: int)` — bez `guid`, bez `level_baseline_actions` $h_{l,e}$ i bez dostępu do `Scorecard` w trakcie gry.
3. **Blokada luki `env.reset()`**: broker **nie eksponuje** metody `env.reset()` agentowi. Jedyny dozwolony reset to `step(ACTION_RESET=0)` wykonywany w ramach pojedynczej rozgrywki (`scorecard_runs_count == 1`), z twardym egzekwowaniem `actions_used <= action_budget` i weryfikacją zgodności `broker_actions == scorecard_actions` po zamknięciu rozgrywki.
4. **Twarda blokada `EXAM_ARC3`**: manifest zamrożony `judges/FROZEN_MANIFEST_07.json` przechowuje niezmienny podział `DEV_ARC3 (10)` / `EXAM_ARC3 (15)` (`seed = 202607`) wraz z sumami SHA-256 brokera i strażników; dostęp do `EXAM_ARC3` wymaga jawnego trybu jednorazowego `--confirm --i-acknowledge-single-shot-exam-arc3` oraz wcześniejszego przejścia bramki uczciwej próby na `DEV_ARC3` (z blokadą powtórzenia po zapisie artefaktu wyników).

### 5.2. Rekomendowani strażnicy AST dla przyszłego pakietu `inventor/arc3/`
Wszystkie pliki w `inventor/arc3/*.py` powinny podlegać automatycznemu skanerowi AST w `tests/test_arc3_guards.py`:
1. **Zakaz importów silnika i ucieczek**: zakaz importowania `arc_agi`, `arcengine`, `inspect`, `copy` (w szczególności `deepcopy`), `os`, `pathlib`, `io`, `glob`, `shutil`, `subprocess`, `socket`, `http`, `urllib`, `requests`, `importlib`, `ctypes`, `pickle`, `marshal`, `shelve`, `sqlite3`, `builtins`, `judges.*`.
2. **Zakaz wywołań dynamicznych i refleksji**: zakaz użycia `open`, `Path`, `eval`, `exec`, `compile`, `__import__`, `getattr`, `setattr`, `delattr`, `globals`, `locals`, `vars`, `deepcopy`, `getsource`, `__dict__`, `__subclasses__`.
3. **Zakaz wycieków identyfikatorów i skarbca**: zakaz występowania (również w literałach stringowych i docstringach) tokenów `.arc3_offline_vault`, `EXAM_ARC3`, `baseline_actions`, `level_baseline_actions`, `arcprize.org`, `ARC_API_KEY` oraz konkretnych identyfikatorów gier z `EXAM_ARC3` i `DEV_ARC3` (zapobieganie kodowaniu przepisów pod konkretne `game_id`).
4. **Zakaz klonowania środowiska**: planowanie w przód może operować wyłącznie na strukturach danych modelu świata zdefiniowanych wewnątrz `inventor/arc3/`, weryfikowane przez całkowity brak referencji do obiektu środowiska.
