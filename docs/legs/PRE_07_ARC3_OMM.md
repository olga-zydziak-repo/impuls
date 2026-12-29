# PRE_07_ARC3_OMM — Kontrakt badawczy nogi `NOGA_07_ARC3_OMM`

- **Wersja**: **`v1.0 (RATYFIKOWANY)`**
- **Data**: `2026-12-29`
- **Noga**: `NOGA_07_ARC3_OMM` (*Object Moore Machine with Within-Game Level-to-Level Recursive Self-Improvement*)
- **Commit bazowy**: `92a7fbe` (po zakończeniu rozpoznania technicznego `RECON_07_ARC3` i zwiadu `ZWIAD_07_ARC_AGI_3`, `exam_arc3_runs_executed = 0`)
- **Dokumenty poprzedzające**: `docs/legs/ZWIAD_07_ARC_AGI_3.md`, `docs/legs/RECON_07_ARC3.md`, `artifacts/recon07_arc3_probe.json`
- **Kandydat do Księgi Twierdzeń**: `TW-22`
- **Wymagania środowiskowe**: Python `3.12.10` (`.venv`), `arc-agi == 0.9.10`, `arcengine == 0.9.3`, **`numpy == 2.2.6`** (wymóg stabilnego koła bez blokady WDAC na Windows 11).

---

## §1. Teza i zakres

**Teza główna:** Czysto symboliczny, działający lokalnie w `OperationMode.OFFLINE` bez modeli LLM silnik **`OMM-RSI`** — indukujący z klatek i podklatek `64×64` obiektowy automat Moore'a pod kryterium `Causal-MDL` oraz przenoszący zweryfikowane prawa dynamiki `M_l`, warunki terminalne (`Phi_WIN`, `Phi_LOSE`) i skompresowane pod bramką Gödla-MDL makro-umiejętności `H_l` między poziomami tej samej gry (*Within-Game Level-to-Level RSI*) — osiąga na **`15` rozłącznych grach `EXAM_ARC3`** wynik `RHAE` istotnie wyższy zarówno od eksploracji obiektowej bez modelu świata (`B1_NoveltyProbe`), jak i od tego samego modelu resetowanego przy każdej zmianie poziomu (`A1_OMM_NoRSI`).

**Ścisły zakres wyłączeń:**
- Wyłączone jest uczenie między różnymi grami (*cross-game transfer* — zaparkowane jako `META_SCHEMA_CROSS_GAME_RSI`).
- Wyłączone są zewnętrzne API, modele LLM oraz sieci neuronowe / `PyTorch` (`torch` zablokowany w strażniku AST; `NEURO_OMM_GPU_AFFORDANCE` pozostaje na parkingu).
- Dozwolone zależności w przyszłym pakiecie `inventor/arc3/`: wyłącznie bezpieczny podzbiór biblioteki standardowej Pythona `3.12` oraz **`numpy == 2.2.6`**.
- Bezwzględny zakaz dostępu do kodu źródłowego gier (*Blind Vault*), obiektu `env`, metod `env.reset()` oraz wektora referencji ludzkich $h_{l,e}$ w trakcie gry.

---

## §2. Pomiar, podziały zbiorów i Blind Vault

- **Metryka główna**: oficjalny wynik **`RHAE`** (*Relative Human Action Efficiency*) wyliczany lokalnie przez `Scorecard` w `OperationMode.OFFLINE` przy niezmienniku pojedynczej ciągłej rozgrywki **`runs_count == 1`** (skala `0..100` pkt uśredniona po grach zbioru, potwierdzona asercją w `S0.1`: $w_l = l$ dla poziomu $l \in \{1..L\}$, wynik poziomu `level_scores[l] = 100 * min(1.15, (h_l / a_l)^2)`, wynik gry `0..100` pkt jako średnia ważona `sum(w_l * min(100.0, level_scores[l])) / sum(w_l)`), uśredniony po **`5` zamrożonych ziarnach konfirmacyjnych `[701, 702, 703, 704, 705]`** na zbiorze **`EXAM_ARC3`** (`15` gier).
- **Zamrożony ślepy podział (`judges/arc3_07_splits.json`, `seed = 202607`, `40% / 60%` z `25` gier publicznych)**:
  1. **`DEV_ARC3` (`10` gier)**: jedyny zbiór roboczy dla kalibracji `S0.4` i iteracji metody `S1..S5`, zbuforowany w ignorowanym przez Git skarbcu `.arc3_offline_vault/`.
  2. **`EXAM_ARC3` (`15` gier)**: zbiór konfirmacyjny ściśle rozłączny z `DEV_ARC3` (`0` wspólnych ID).
- **Fizyczna izolacja `EXAM_ARC3`**: pliki `15` gier `EXAM_ARC3` pozostają **niepobrane na dysk** przez całe etapy `S0..S5` (`exam_arc3_runs_executed == 0`, katalog `.arc3_exam_vault/` nie istnieje, w `.arc3_offline_vault/` znajduje się wyłącznie `10` gier `DEV_ARC3`) aż do autoryzowanego, jednorazowego wywołania `--confirm --i-acknowledge-single-shot-exam-arc3` w `judges/judge_07_arc3.py`.
- **Szczelny broker (`judges/arc3_broker.py`)**:
  - ukrywa obiekt `env` w prywatnym rejestrze procesu (brak atrybutu `env` na uchwycie widocznym dla agenta, własny `__repr__`/`__dir__` bez wycieku `game_id`);
  - anonimizuje identyfikator gry do indeksu epizodu `episode_idx` (`0..N-1`);
  - blokuje `env.reset()` i tłumaczy żądanie resetu wyłącznie na `env.step(GameAction.RESET)` w ramach `runs_count == 1`;
  - zwraca wyłącznie kopie ramek `list[np.ndarray]` (`shape=(64, 64)`, `dtype=int8`, `.copy()`), `available_actions`, stan (`NOT_FINISHED` / `WIN` / `GAME_OVER`), `levels_completed`, `win_levels`, licznik akcji i czas zegarowy;
  - wymusza limity `max_actions_per_game = 1 500` oraz `max_wall_sec_per_game = 45,0 s`, a oficjalny `RHAE` zwraca dopiero po zamknięciu epizodu bez ujawniania $h_{l,e}$ agentowi.

---

## §3. Drabina porównawcza (pełny parytet budżetu)

Wszystkie 4 warianty działają przez ten sam szczelny broker `judges/arc3_broker.py` w pełnym parytecie: **`1 500` akcji / grę**, **`runs_count == 1`**, **`<= 45,0 s / grę`** na **1 wątku CPU**:

1. **`B0_Centroid`** (`B0_ObjectCentroidRandom`): losowy wybór dozwolonej akcji; przy `ACTION6` kliknięcie centroidu losowej 4-spójnej składowej nie-tła z perturbacją `±1 px`.
2. **`B1_NoveltyProbe`**: ten sam ekstraktor obiektów/HUD i redukcja klas celów `ACTION6` co w `OMM`, połączony z aktywnym próbkowaniem niesprawdzonych interakcji obiektowych, **bez** modelu przejść `M_t` i **bez** transferu między poziomami (`RSI`).
3. **`A1_OMM_NoRSI`**: pełny obiektowy automat Moore'a uczony z klatek i podklatek animacji z rejestrami ukrytymi pod kryterium `Causal-MDL` + planowanie mentalne i unikanie `GAME_OVER`, lecz **pełny reset** `(M_l, Phi_WIN, Phi_LOSE, H_l)` do stanu pustego przy każdym przejściu na poziom `l + 1`.
4. **`Full_OMM_RSI`**: ten sam silnik co `A1_OMM_NoRSI`, lecz z pełną akumulacją i weryfikacją pod bramką Gödla-MDL pakietu `(M_l, Phi_WIN, Phi_LOSE, H_l)` między poziomami `1..L` tej samej gry. **Niezmiennik parytetu Poziomu 1**: na Poziomie 1 dla tego samego ziarna `Full_OMM_RSI` zachowuje identyczną trajektorię co `A1_OMM_NoRSI`.

---

## §4. Progi werdyktu na `EXAM_ARC3` (`15` gier, średnia po `5` ziarnach `[701..705]`)

Niech `sigma_seed` (w pkt `RHAE`, `ddof = 1`) oznacza odchylenie standardowe między ziarnami wyznaczone w `S0.4` z 5 ziaren kalibracyjnych `[71, 72, 73, 74, 75]` wariantu `B0_Centroid` na `DEV_ARC3` przy budżecie `1 500` akcji/grę i zamrożone liczbowo w `artifacts/s0_noga07_calibration.json` przed rozpoczęciem `S1`.

### §4.1. Werdykt `PASS` (wszystkie 3 warunki łącznie + zaliczone kontrole S0)
1. `mean_rhae(Full_OMM_RSI) >= 6,00` pkt `RHAE` **ORAZ** średnio `>= 8,0` ukończonych poziomów łącznie na `15` grach `EXAM_ARC3` (w tym ukończony poziom `>= 2` w `>= 3` różnych grach);
2. `mean_rhae(Full_OMM_RSI) - mean_rhae(B1_NoveltyProbe) >= max(+3,00 pkt RHAE, 3 * sigma_seed)`;
3. `mean_rhae(Full_OMM_RSI) - mean_rhae(A1_OMM_NoRSI) >= max(+2,00 pkt RHAE, 2 * sigma_seed)` **ORAZ** (`średnio >= +2,0 więcej ukończonych poziomów rzędu >= 2` **LUB** `>= 25% mniej akcji na sparowanych ukończonych poziomach >= 2`).

### §4.2. Werdykt `ŚMIERĆ` (po spełnieniu §5A — wystarczy jeden warunek)
- `mean_rhae(Full_OMM_RSI) < 3,00` pkt `RHAE`, **LUB**
- `mean_rhae(Full_OMM_RSI) - mean_rhae(B1_NoveltyProbe) < +1,50` pkt `RHAE`, **LUB**
- `mean_rhae(Full_OMM_RSI) - mean_rhae(A1_OMM_NoRSI) < +0,75` pkt `RHAE`, **LUB**
- regresja dwustronna: `mean_rhae(Full_OMM_RSI) < mean_rhae(A1_OMM_NoRSI) - max(0,50 pkt RHAE, sigma_seed)`.

### §4.3. Werdykt `NIEROZSTRZYGNIĘTE`
- wynik w strefie szarej pomiędzy `ŚMIERĆ` a `PASS`, **LUB**
- zatrzymanie przed `--confirm` wskutek niespełnienia bramki `§5A` / `§5B` w budżecie `S1..S5` (w takim przypadku `exam_arc3_runs_executed` pozostaje równe `0`).

---

## §5. Warunek uczciwej próby i bramka ochrony `EXAM_ARC3`

Tryb `--confirm` w zamrożonym `judges/judge_07_arc3.py` twardo blokuje jakiekolwiek pobranie, synchronizację lub odczyt `.arc3_exam_vault/` / `EXAM_ARC3`, dopóki nie zostaną zweryfikowane łącznie warunki `§5A`, `§5B`, zgodność `FROZEN_MANIFEST_07.json`, `exam_arc3_runs_executed == 0` oraz jawna flaga `--i-acknowledge-single-shot-exam-arc3`:

### §5A. Sprawność modelu świata (oba ziarna dev `[71, 72]` na `DEV_ARC3` + gra syntetyczna `S0.2`)
1. Zaliczone wszystkie kontrole `S0.1–S0.4` (`s0_verdict == "PASS"`) i `0` naruszeń strażnika AST w `tests/test_arc3_07_guards.py`.
2. Trafność predykcji 1-krokowej obiektów na dynamicznych przejściach ($\omega_{t+1} \ne \omega_t$) po pierwszych `50` akcjach wynosi **`>= 50,0%`**.
3. Średnio **`>= 10`** symulowanych kroków mentalnych na `1` akcję rzeczywistą w limicie **`<= 45,0 s / grę`**.
4. Niepusty pakiet transferowy `(M_1, Phi_1)` z jawnym rodowodem kroków dla każdego ukończonego Poziomu 1.
5. Zaliczony test `Full_OMM_RSI` na zamrożonej 3-poziomowej syntetycznej grze Moore'a z `S0.2` (`judges/arc3_synth_moore.py`): **`>= 95%`** trafności predykcji klatek oraz **`>= 2,0×`** mniej akcji na poziomach `2–3` niż `A1_OMM_NoRSI`.

### §5B. Bramka ochrony jednorazowego `EXAM_ARC3`
- W co najmniej **`2` czystych przebiegach** na `DEV_ARC3` (ziarna **`[71, 72]`**):
  - `Full_OMM_RSI >= 4,50` pkt `RHAE`, **ORAZ**
  - `Full_OMM_RSI - A1_OMM_NoRSI >= +1,00` pkt `RHAE`.

---

## §6. Kontrole `S0` (przyrządy przed metodą)

- **S0.1 (Strażnik AST/izolacji i asercja skali `Scorecard` — `tests/test_arc3_07_guards.py`)**:
  - Skaner AST dla `inventor/arc3/` (w S0 potwierdzający brak katalogu `inventor/arc3/` oraz zweryfikowany testami na pozytywnych i złośliwych snippetach): blokada importów `arc_agi`, `arcengine`, `judges`, `os`, `sys`, `pathlib`, `io`, `shutil`, `glob`, `subprocess`, `socket`, `urllib`, `http`, `ctypes`, `importlib`, `inspect`, `gc`, `pickle`, `marshal`, `builtins`, `torch`; blokada `copy.deepcopy`, `open`, `eval`, `exec`, `compile`, `__import__`, `getattr`, `setattr`, `vars`, `globals`, `locals`, `__dict__`, `__class__`, `__closure__`, `__subclasses__`; blokada wszystkich 25 identyfikatorów gier z `arc3_07_splits.json` w literałach stringowych.
  - Asercja skali `Scorecard` w `OperationMode.OFFLINE`: skala `0..100` pkt `RHAE`, zgodność `level_scores` ze wzorem `100 * min(1.15, (h/a)^2)` i wagami $w_l = l$, oraz potwierdzenie niezmiennika `runs_count == 1` po wywołaniu `RESET` przez broker.
- **S0.2 (Kontrola pozytywna — `judges/arc3_synth_moore.py` + `judges/judge_07_arc3.py`)**:
  - Deterministyczna 3-poziomowa gra Moore'a `64×64` zgodna z protokołem brokera (obiekt sterowany 4-kierunkowo, przełącznik zmieniający ukryty rejestr otwierający bramkę `WIN`, pole zagrożenia `GAME_OVER`, przesunięta geometria poziomów 2–3 przy zachowaniu tych samych praw obiektowych).
  - Polityka referencyjna z transferem `(M_1, Phi_1, H_1)` osiąga `>= 95%` trafności klatek, promuje ukryty rejestr pod bramką Causal-MDL (`promoted == True`) oraz zużywa `>= 2,0×` mniej akcji na poziomach 2–3 niż polityka resetująca pamięć co poziom.
- **S0.3 (Kontrola negatywna i rollback)**:
  - Przy losowej permutacji następników $(\omega_t, a_t \mapsto \omega_{\pi(t+1)})$ oraz przy wstrzykniętej sprzeczności przejścia bramka Causal-MDL / Gödla-MDL promuje dokładnie **`0` rejestrów ukrytych** i **`0` makro-umiejętności** (`rollback == True`).
- **S0.4 (Kalibracja szumu `sigma_seed` i reprodukcja `RECON_07`)**:
  - Reprodukcja przez broker kontroli `B0_UniformRandom` (`500` akcji, seed `71` -> `0` ukończonych poziomów, `RHAE = 0,0`).
  - Pomiar `B0_Centroid` na `10` grach `DEV_ARC3` przy docelowym budżecie **`1 500` akcji/grę** (`runs_count == 1`) na `5` zamrożonych ziarnach `[71, 72, 73, 74, 75]`, wyliczenie `sigma_seed` (`ddof = 1`, w pkt `RHAE`) oraz zamrożenie progów liczbowych `pass_delta_vs_b1`, `pass_delta_vs_a1`, `death_regression_vs_a1` w `artifacts/s0_noga07_calibration.json` i podpisanie `judges/FROZEN_MANIFEST_07.json`.

---

## §7. Zamrożone stopnie swobody

- **Ziarno podziału `DEV_ARC3 (10) / EXAM_ARC3 (15)`**: `seed = 202607` (`judges/arc3_07_splits.json`).
- **Ziarna kalibracyjne `S0.4`**: `[71, 72, 73, 74, 75]`.
- **Ziarna deweloperskie `S1..S5` (`DEV_ARC3`)**: `[71, 72]`.
- **Ziarna konfirmacyjne (`EXAM_ARC3`)**: `[701, 702, 703, 704, 705]`.
- **Budżet pojedynczego epizodu**: `1 500` akcji/grę (w tym `step(GameAction.RESET)`), `runs_count == 1`, `<= 45,0 s/grę` na 1 wątku CPU.

---

## §8. Budżet iteracji i obowiązkowe punkty `STOP`

- **Budżet iteracji**: etap `S0` + maksymalnie **`5` iteracji metody (`S1..S5`)**.
- **Obowiązkowe punkty `STOP`**:
  1. **STOP po `S0`** — po zamrożeniu `judges/FROZEN_MANIFEST_07.json` i `artifacts/s0_noga07_calibration.json`, przed utworzeniem `inventor/arc3/`.
  2. **STOP przy potrzebie aneksu** — każda zmiana progów, podziałów lub strefy zamrożonej wymaga pisemnego aneksu `docs/legs/ANEKS_07_ARC3-*.md` ratyfikowanego przy `exam_arc3_runs_executed == 0`.
  3. **STOP przed `--confirm`** — nawet po spełnieniu `§5A + §5B` wymagana jest osobna pisemna autoryzacja użytkownika po niezależnym audycie kodu `inventor/arc3/` przed pobraniem i uruchomieniem `EXAM_ARC3`.
  4. **STOP po `S5` / po odczycie werdyktu** i wpisie do `KSIEGA_TWIERDZEN.md`.

---

## §9. Predykcja przedeksperymentalna (zapisana w `KSIEGA_PREDYKCJI.md`)

- **`P(PASS) = 0,30`** (skalibrowane w dół po dwóch zatrzymaniach na bramkach w `NOGA_05` i `NOGA_06`).
- **Oczekiwane przedziały na `EXAM_ARC3` (`15` gier, ziarna `[701..705]`, `1 500` akcji/grę)**:
  - `B0_Centroid`: `0,2–0,8` pkt `RHAE`,
  - `B1_NoveltyProbe`: `1,5–3,5` pkt `RHAE`,
  - `A1_OMM_NoRSI`: `3,5–6,0` pkt `RHAE`,
  - `Full_OMM_RSI`: `5,5–9,5` pkt `RHAE`.
- Wynik (w tym wynik negatywny `ŚMIERĆ` lub `NIEROZSTRZYGNIĘTE`) wchodzi bezwzględnie do `KSIEGA_TWIERDZEN.md` jako **`TW-22`**.

---

## §10. Reguła aneksów i sekcja przekazania

Każda korekta przyrządu, podziału, bramki `§5` lub progów `§4` po zamrożeniu `S0` wymaga ratyfikowanego aneksu `docs/legs/ANEKS_07_ARC3-*.md` przy `exam_arc3_runs_executed == 0`.

| Strefa | Pliki / katalogi | Uprawnienia |
|---|---|---|
| **STREFA NIETYKALNA (ZAMROŻONA W S0 I POPRZEDNICH NOGACH)** | `judges/arc3_07_splits.json`, `judges/arc3_broker.py`, `judges/arc3_synth_moore.py`, `judges/judge_07_arc3.py`, `judges/FROZEN_MANIFEST_07.json`, `tests/test_arc3_07_guards.py`, `artifacts/s0_noga07_calibration.json`; ponadto cała wcześniejsza strefa zamrożona `judges/FROZEN_MANIFEST.json`, `judges/FROZEN_MANIFEST_06.json`, `judges/*` z `NOGA_01..06`, `inventor/oie/*`, `sim/*`, `viewer/*`, zamknięte raporty i testy `NOGA_01..06`. | **BEZWZGLĘDNY ZAKAZ MODYFIKACJI** (weryfikowane sumami SHA-256). |
| **STREFA SWOBODNA (WYŁĄCZNIE W `S1..S5`, ZAKAZANA W `S0`)** | Nowy pakiet `inventor/arc3/*` (wyłącznie bezpieczny `stdlib` + `numpy == 2.2.6`, `0` naruszeń strażnika `tests/test_arc3_07_guards.py`), nowe testy `tests/test_s1_noga07_arc3.py`, dziennik `docs/legs/DZIENNIK_07_ARC3.md`. | Swoboda iteracji `S1..S5` wyłącznie na `DEV_ARC3` (`[71, 72]`) i syntetycznej grze `S0.2` przy `exam_arc3_runs_executed == 0`. |
