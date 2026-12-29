# ZWIAD_07_ARC_AGI_3 — Zwiad kierunków dla interaktywnego benchmarku `ARC-AGI-3`

- **Data UTC**: `2026-12-29`
- **Noga docelowa**: `NOGA_07_ARC3_OMM` (etap rozpoznania technicznego `RECON_07_ARC3` przed spisaniem kontraktu `PRE_07_ARC3_OMM.md`)
- **Kontekst projektowy**: po zamknięciu statycznych nóg `NOGA_04_ARC_CSD` (`TW-17: ŚMIERĆ`), `NOGA_05_OIE_CORE` (`TW-20: NIEROZSTRZYGNIĘTE + znalezisko`) i `NOGA_06_HOOPS_RSI` (`TW-21: NIEROZSTRZYGNIĘTE + znalezisko`) projekt przechodzi na środowisko interaktywne `ARC-AGI-3`, w którym agent dysponuje aktywną pętlą oddziaływania na świat i gęstym sygnałem przyczynowych zmian stanu klatka po klatce.

---

## 1. Baza faktów

### 1.1. Oficjalny benchmark i środowisko `ARC-AGI-3`
- **Toolkit i tryb pracy** (`WERYFIKACJA W RECON_07`): oficjalny pakiet `arc-agi` wraz z silnikiem `arcengine` udostępnia lokalny tryb `OperationMode.OFFLINE` z izolowanym katalogiem środowisk `environments_dir`.
- **Przestrzeń obserwacji i akcji**:
  - Obserwacja jest dyskretną siatką **`64×64`** o **`16` kolorach** (`0..15`), zwracaną po pojedynczym kroku `step()` jako sekwencja podklatek animacji (w tym przejścia wieloklatkowe `len(frames) > 1`).
  - Przestrzeń akcji obejmuje dyskretne akcje `ACTION1..ACTION7` (w tym akcję wskaźnikową `ACTION6(x, y)` nad `64×64 = 4 096` pikselami oraz maskę legalnych akcji `available_actions` i reset). Oficjalny test nie-trywialności gier wymaga m.in. odporności na `50 000` losowych kroków.
- **Metryka efektywności `RHAE` (*Relative Human Action Efficiency*)**:
  - Reżim *first-exposure* (agent widzi nieznaną grę po raz pierwszy i musi odkryć jej prawa przez aktywne eksperymentowanie w locie).
  - Kwadratowa metryka efektywności względem referencyjnej liczby akcji człowieka $h_{l,e}$ ważona numerem poziomu $w_l = l$ (późniejsze, bardziej złożone poziomy tej samej gry ważą proporcjonalnie więcej niż Poziom 1).
- **Krajobraz wyników `ARC Prize 2026`** *(Z PAMIĘCI — kontekst porównawczy)*:
  - W otwartej rywalizacji dominują pętle jawnego modelowania świata (np. `OPINE-World`) oraz agenci REPL/CodeAct oparci na dużych modelach językowych (LLM), budujący hipotezy mechaniki na podstawie obserwacji różnic klatek.
  - Nasza ścieżka badawcza celowo **nie** replikuje wrapperów LLM/CodeAct — bada czyste, lokalne, przyczynowo-symboliczne odkrywanie praw świata (i opcjonalnie lekkie lokalne głowice uczone bez zewnętrznych API).
- **Formalizacja domenowa**:
  - Gry `ARC-AGI-3` dają się ująć jako **deterministyczne, renderowane automaty Moore'a z częściową obserwowalnością**: stan ukryty zawiera nie tylko widoczne obiekty na siatce `64×64`, lecz także dyskretne rejestry ukryte lub widoczne w HUD (liczniki kroków/energii, stany przełączników, klucze/kolory, fazy bramek).

### 1.2. Wnioski własne z `NOGA_01..NOGA_06` (`WYNIK WŁASNY`)
1. **`NOGA_01..NOGA_03` (`TW-03`, `TW-13`, `TW-15` — wszystkie `PASS`)**: gdy agent dysponuje tanim, deterministycznym symulatorem i gęstym sygnałem rezydualnym różnic (błędy na pojedynczych przypadkach testowych + koalicje podcelów), symboliczne odkrywanie struktur i ich kompresja osiąga wysoką skuteczność (`100%`, `51,66%`, `73,75%`).
2. **`NOGA_04..NOGA_06` (`TW-17: ŚMIERĆ`, `TW-20`, `TW-21: NIEROZSTRZYGNIĘTE + znalezisko`)**: na statycznym `ARC-AGI-1` (tylko 2–4 pary `(X, Y)`, brak interakcji, rzadki binarny sygnał `exact_match`):
   - `CausalMDLGuard` niezawodnie blokuje przeuczenia (`overfit_gap = 0,00 pp` w `TW-18`, `TW-20`, `TW-21`),
   - jądro równoważności obserwacyjnej `OE-Kernel` (`B_OE`, commit `f0e2ba8`) podniosło wynik `2×` względem płaskiego `B1_Flat` (`2/30 = 6,67%` vs `1/30 = 3,33%` na `DEV06_CALIB_30`, `8–9/100` vs `5–6/100` na `POOL05`),
   - jednak inwersja śladów rozwijanych w przód od `X` cierpi na przesunięcie rozkładu względem prawdziwych par `(X, Y)` (`7/8` kandydatów R3 miało `0` trafień; jedyny działający kandydat `grow_region_split` zyskał `+4,42..+4,61` bita wobec `MDL = 16,27` bita), a sama kompresja `M_3 = 10` kombinatorów bez silnej bazy daje `0,00 pp` zysku.
3. **Wniosek kluczowy dla `NOGA_07`**: w `ARC-AGI-3` każdy krok `step(a)` dostarcza natychmiastowej, gęstej obserwacji przyczynowej `(frame_t, a_t) -> (subframes, frame_{t+1}, state, levels_completed)` na dziesiątkach i setkach par stanów w obrębie jednej gry, a transfer między poziomami `l = 1 -> 2 -> ... -> L` tej samej gry (`w_l = l`) daje czysty, nie-zdegenerowany cel dla samodoskonalenia w locie (*Within-Game Level-to-Level RSI*).

---

## 2. Cmentarz odrzuconych pomysłów (7 ślepych uliczek)

1. **Globalny `exact_match` `OE-Kernel` przeniesiony wprost na siatki `64×64`**: przestrzeń całych obrazów `64×64` w `16` kolorach jest o rząd wielkości większa niż `ARC-1`, a celem gry nie jest pojedyncza funkcja `f(X) = Y`, lecz sekwencja akcji prowadząca do stanu `WIN` w układzie dynamicznym.
2. **Użycie `copy.deepcopy(env)` / klonowania stanu wewnętrznego gry jako wyroczni planowania (MCTS na prawdziwym silniku)**: stanowiłoby to nieuczciwy wyciek wyroczni i złamanie reżimu *first-exposure* — planowanie w przód musi odbywać się wyłącznie na **wyuczonym przez agenta modelu świata**, nigdy na klonowanym obiekcie środowiska.
3. **Surowe losowanie lub przeszukiwanie `4 096` pikseli dla `ACTION6(x, y)`**: w reżimie *first-exposure* marnowanie setek akcji na puste tło niszczy wynik `RHAE`; przestrzeń `ACTION6` musi być rzutowana na dyskretne byty / obiekty / krawędzie / strefy semantyczne widoczne w klatce.
4. **Czysto markowowski model przejść wyłącznie po bieżącej klatce `64×64` (bez rejestrów ukrytych)**: deterministyczne gry z HUD, licznikami kroków, przełącznikami jednorazowymi i fazami bramek łamią własność Markowa na samej klatce — bez jawnych bitów/rejestrów stanu ukrytego model nie odróżni identycznych wizualnie stanów przed i po aktywacji mechanizmu.
5. **Bezmodelowe RL (DQN/PPO/bandyci bez modelu świata) w reżimie *first-exposure***: wymaga tysięcy epizodów i dziesiątek tysięcy kroków na jedną grę, co przy kwadratowej metryce `RHAE` i braku nagród gęstych prowadzi do wyniku bliskiego `0`.
6. **Uczenie wyłącznie między różnymi grami (*Cross-Game*) na małej puli publicznej (`N ≈ 25`)**: zbyt mała liczba rozłącznych gier uniemożliwia statystycznie wiarygodne wyuczenie ogólnych reguł bez przeuczenia do zestawu `DEV`; główna pętla RSI musi najpierw działać **wewnątrz gry między jej poziomami** (`Level 1 -> Level 2 -> ...`).
7. **Replikacja wrappera LLM / CodeAct (zewnętrzne API modeli językowych)**: poza zakresem badawczym projektu `impuls` (lokalne, deterministyczne, weryfikowalne odkrywanie praw świata bez uciekania się do zewnętrznej wiedzy zakodowanej w wagach wielkich LLM).

---

## 3. Karty kierunków (3 opcje)

### Karta 1 (WYBRANA DO ROZPOZNANIA `RECON_07_ARC3`): `OMM-RSI` (*Object Moore Machine — Within-Game Level-to-Level RSI*)
- **Mechanizm**: czysto symboliczne odkrywanie obiektowego automatu Moore'a (`Object Moore Machine`) z klatek `64×64` (segmentacja spójnych obiektów/warstw + detekcja HUD/statycznej ramy + hipotezy dyskretnych praw ruchu, kolizji, przełączników i rejestrów ukrytych pod kryterium `Causal-MDL`), sprzężone z aktywną eksploracją niesprawdzonych interakcji obiektowych (zamiast losowego klikania `4 096` pikseli) i planowaniem w wyuczonym modelu świata (bez `deepcopy(env)`).
- **Oś RSI**: samodoskonalenie **wewnątrz gry między poziomami** (*Within-Game Level-to-Level RSI*): prawa fizyki i interakcje odkryte na Poziomie 1 są przenoszone, weryfikowane i rafinowane na kolejnych poziomach $l = 2, 3, \dots, L$ (gdzie waga `RHAE` rośnie jak $w_l = l$), skracając eksplorację na trudniejszych poziomach.
- **Dlaczego teraz**: bezpośrednie przeniesienie sprawdzonych filarów projektu (`Causal-MDL`, rygor zamrożonego brokera/sędziego, brak wycieków) w środowisko o gęstym sygnale przyczynowym.

### Karta 2 (ZAPARKOWANA): `Meta-Schema Cross-Game RSI`
- **Mechanizm**: biblioteka abstrakcyjnych schematów mechanik (np. sterowany awatar na siatce, popychanie bloków, przełącznik–bramka, kursor `ACTION6`) ekstrahowana między grami `DEV_ARC3` i przyspieszająca stawianie pierwszych hipotez na Poziomie 1 nowych gier.
- **Wyzwalacz powrotu**: działający, zweryfikowany transfer wewnątrzgrowy z Karty 1 (`OMM-RSI`) przy jednoczesnym wykazaniu, że głównym kosztem w `RHAE` jest długi czas rozpoznawania fizyki na Poziomie 1 nowych gier.

### Karta 3 (ZAPARKOWANA): `Neuro-OMM` (lokalna głowica afordancji `PyTorch` na GPU)
- **Mechanizm**: połączenie symbolicznego automatu Moore'a z Karty 1 z lekką lokalną siecią neuronową (`PyTorch`) uczoną od zera przewidywać afordancje kliknięć `ACTION6(x, y)` oraz heurystykę odległości do warunku `WIN`.
- **Wyzwalacz powrotu**: wysoka trafność predykcji klatek modelu Moore'a z Karty 1 przy udokumentowanej blokadzie odkrywania geometrycznych warunków `WIN` lub celów kliknięć `ACTION6` przez czyste planowanie symboliczne.
