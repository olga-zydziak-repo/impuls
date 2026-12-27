# ZWIAD_04_ARC — Zwiad strategiczny przed otwarciem nogi `NOGA_04_ARC_CSD`

- **Data UTC**: `2026-12-27`
- **Etap**: Zwiad strategiczny po zamknięciu `NOGA_03_CSD` (`TW-15: PASS`, commit `e5a3001`) i przed ratyfikacją `docs/legs/PRE_04_ARC.md` (`v1.0`)
- **Cel zwiadu**: oddzielenie zweryfikowanych wyników własnych od faktów o zewnętrznym benchmarku `ARC-AGI-1`, porównanie dwóch kierunków na czwartą nogę projektu oraz spisanie cmentarza odrzuconych ślepych uliczek (w tym ukrytego inżynierowania pojęć typu `arc-dsl`).

---

## 1. Baza faktów przed pomysłami (`F1`–`F7`)

| ID | Status źródłowy | Zweryfikowany fakt / obserwacja | Źródło w repozytorium lub korpusie |
|---|---|---|---|
| `F1` | **`WYNIK WŁASNY`** | W jednorazowym biegu konfirmacyjnym `NOGA_03_CSD` (`301..305`) połączenie płatnej lokalnej superoptymalizacji 2-pinowej, archiwum koalicyjnego `CaseCoalitionArchive` oraz fuzji podcelów `FuseSubgoalElitesOp` osiągnęło `73,75%` (`59/80`) w 16-zadaniowym egzaminie Fazy II wobec `3,75%` dla `B0`, `36,25%` dla `B1_RSI_Gen2` i `40,00%` dla `B2_StrongestNoga02_NoHeur`, przełamując barierę czystej fuzji 3-wejściowej (`7/10` na `{R1_2_mux_2to1, R4_1_majority3_carry}` wobec `0/10` we wszystkich baseline'ach). Dotychczasowe nogi `NOGA_01..03` operowały jednak wyłącznie w wewnętrznym mikroświecie automatu `Impuls`. | `docs/legs/RAPORT_03_CSD.md`, `artifacts/s1_noga03_results.json`, `KSIEGA_TWIERDZEN.md` (`TW-15`) |
| `F2` | **`WYNIK WŁASNY`** | Audyt niezależny `TW-15` zidentyfikował trzy konstrukcyjne granice silnika `inventor/csd/`: (1) brak minimalizacji przyczynowej/MDL po Fazie II doprowadził do udokumentowanych przypadków przeuczenia `public -> hidden` (`R2_1` seed `302`, `R2_2` seed `303`); (2) sztywny strukturalny ansatz `3×3` w lokalnej superoptymalizacji nie uogólnia się na transformacje wieloskalowe ani zmieniające wymiar; (3) archiwum koalicji i fuzja działały na sygnałach czasowych o stałej długości `128`, a nie na programach przekształcających siatki 2D o zmiennym kształcie. | `docs/legs/RAPORT_03_CSD.md`, `KSIEGA_TWIERDZEN.md` (`TW-15`) |
| `F3` | **`WYNIK WŁASNY`** | Środowisko projektu dla etapów `R0`–`R4` wymusza `dependencies = []` w `pyproject.toml` (czysta biblioteka standardowa Pythona `3.12`, wyłącznie lokalne CPU, brak zewnętrznych wywołań LLM/API i brak `torch`). Gwarantuje to czystą atrybucję każdego zysku do algorytmu odkrywania pojęć i fuzji podcelów. | `pyproject.toml`, `scripts/env_info.py`, `KSIEGA_TWIERDZEN.md` (`TW-00`) |
| `F4` | **`Z PAMIĘCI — zweryfikowano na pobranym korpusie w S0`** | Oficjalny korpus `ARC-AGI-1` (`fchollet/ARC-AGI`, Chollet 2019) składa się z dokładnie `800` zadań JSON (`400` w `data/training/` oraz `400` w `data/evaluation/`). Każde zadanie zawiera `2..10` par demonstracyjnych `train` (średnio `3,33` pary) oraz `1..3` ukryte pary `test` (`33/800` zadań wielotestowych); każda siatka jest prostokątną tablicą 2D o wymiarach `1..30 × 1..30` i wartościach całkowitych `0..9`. | `scripts/fetch_arc_agi_1.py`, `raw_archives/arc_agi_1/provenance_metadata.json` (zbiorcza suma LF SHA-256 800 plików: `efa1a648518fe0f23d13509bdc0d7c2b39a57bb9ffa409968d4512b17e0bf520`) |
| `F5` | **`Z PAMIĘCI — zweryfikowano na pobranym korpusie w S0`** | Istotna część zadań `ARC-AGI-1` zmienia wymiar siatki między wejściem a wyjściem (`shape_changing`): w zbiorze `training` jest to `138 / 400` (`34,50%`) wobec `262 / 400` (`65,50%`) zadań `same_shape`, a w zbiorze `evaluation` `130 / 400` (`32,50%`) wobec `270 / 400` (`67,50%`) zadań `same_shape`. Substrat ograniczony do operacji zachowujących rozmiar planszy traci na starcie ok. jedną trzecią benchmarku. | `raw_archives/arc_agi_1/provenance_metadata.json`, `docs/legs/RECON_04_ARC.md` |
| `F6` | **`Z PAMIĘCI — zweryfikowano na pobranym korpusie w S0`** | W literaturze syntezy programów dla ARC (np. ręcznie projektowane biblioteki typu `arc-dsl` Hodela czy przeszukiwanie DAG nad bogatymi prymitywami obiektowymi) wbudowanie do substratu startowego gotowych funkcji obiektowych i geometrycznych (`objects`, `crop_bbox`, `rot90`, `flood_fill`, `gravitate`) przenosi ciężar odkrycia abstrakcji z algorytmu na człowieka. Na pobranym podzbiorze `DEV_CALIB_20` potwierdzono w S0, że pojęcia te nie muszą być dane z góry: dają się złożyć konstruktywnie z 12 bezobiektowych kombinatorów elementarnych `Gen0` (`10/10` zadań świadków `OracleWitness04`). | Literatura zewnętrzna + weryfikacja konstruktywna w `judges/_oracle_witnesses_04.py` i `tests/test_s0_noga04_arc_judge.py` |
| `F7` | **`WYNIK WŁASNY`** | Przy małej liczbie par demonstracyjnych (`2..4` pary `train` w ARC) drzewo warunkowe `eq`/`where` odpytujące współrzędne `coord_field` potrafi zapamiętać `100%` tablic `train` przy wyniku `0%` na `test`, ale jego opis informacyjny (`MDL`) wielokrotnie przekracza surowy opis wyjść (na `DEV_04`: `623,62` bitów i `111` węzłów AST wobec `79,42` bitów i `18` komórek wyjść). Dowodzi to konieczności jawnej zapory przyczynowej / `MDL` w syntezie i kompilacji ontologii. | `judges/s0_calibration_04.py` (`OverfitMemorizerControl`), `artifacts/s0_noga04_calibration.json` |

---

## 2. Dwie karty kierunków badawczych

### Karta 1 — `NOGA_04_ARC_CSD` (*Autonomiczna kompilacja dwupokoleniowej ontologii `Gen0 -> Gen1 -> Gen2` i fuzja koalicyjna na zewnętrznym `ARC-AGI-1`*) — **WYBRANA**
- **Idea główna**:
  1. Wyjście z wewnętrznego mikroświata `Impuls` na oficjalny, zewnętrzny benchmark publiczny **`ARC-AGI-1`** (`100` nieetykietowanych zadań `PHASE1_POOL_100` z `training` w dwóch rundach `ROUND_IA -> Gen1` i `ROUND_IB -> Gen2` oraz `100` zamrożonych zadań `PHASE2_EXAM_100` z `evaluation`).
  2. **Zakaz `arc-dsl` i uczciwy substrat bezobiektowy `Gen0`**: start wyłącznie z zamkniętego zbioru **12 elementarnych kombinatorów** (`eq`, `mask_logic`, `where`, `shift1`, `coord_field`, `elem_minmax`, `axis_reorient`, `slice_axis`, `resample_axis`, `reduce_stat`, `fixpoint`, `fiber_map`) — bez jednokrokowego obrotu o $90^\circ$, bez 2-osiowego `crop_bbox`, bez przesunięć wielokrokowych i bez wbudowanego wydzielania spójnych obiektów. Wszystkie pojęcia wyższego rzędu (`rot90`, `crop_2d`, `flood_fill`, `cc_labels`, operatory obiektowe) muszą powstać autonomicznie jako makra `ArcMacro` (`Gen1` i `Gen2`).
  3. **Przeniesienie i zaostrzenie mechanizmów CSD**: koalicyjna fuzja podcelów na parach `train` + rygorystyczna zapora przyczynowo-kompresyjna `CausalMDLGuard` (adresująca `F2` i `F7`) + meta-polityka doboru operatorów i kolejności sondowania płatnej maszyny `ArcBudgetedVM`.
- **Siła testu**: bezpośrednie rozdzielenie wpływu samej fuzji koalicyjnej na surowym substracie (`B1_CSD_NoOntology` = `CSD@Gen0`) od wpływu autonomicznie odkrywanej dwupokoleniowej ontologii (`B1_CSD_NoOntology < Inventor_ARC_Gen1 < Inventor_ARC_Gen2`), przy twardej kontroli luki przeuczenia `overfit_gap_pp` względem `Abl_NoCausalMDLGuard`.
- **Decyzja**: **WYBRANA** do realizacji pod kontraktem `docs/legs/PRE_04_ARC.md` (`v1.0`).

### Karta 2 — `NOGA_04_IMPULS_SURROGATE_FREEPLAY` (*Dalsze podnoszenie wyniku wewnątrz mikroświata `Impuls` z `73,75%` ku `>90%` przez surogat WL-parzystości i `freeplay`*) — **ZAPARKOWANA**
- **Idea główna**: pozostanie w 24-zadaniowym symulatorze `Impuls`, usunięcie ograniczeń acyklicznego `Mode A` z `TW-15` oraz dodanie modelu surogatowego Weisfeilera–Lehmana filtrującego mutacje przed symulacją.
- **Powód zaparkowania**: po trzech udanych nogach w `Impuls` (`TW-03`, `TW-13`, `TW-15`) największym ryzykiem naukowym projektu nie jest brak kolejnych kilku punktów procentowych na własnym symulatorze, lecz pytanie o **zewnętrzną ważność (external validity)** mechanizmu kompilacji pojęć i fuzji koalicji poza domeną zaprojektowaną przez autorów. Pozycje `surrogate_wl_parity` i `wolna_zabawa_empowerment` pozostają na liście `Parking` w `KATALOG_NOG.md`.

---

## 3. Cmentarz ślepych uliczek i odrzuconych skrótów

| Odrzucony pomysł / skrót | Powód odrzucenia |
|---|---|
| **Wbudowanie gotowych prymitywów `arc-dsl` (`objects`, `crop_bbox`, `rot90`, `flood_fill`, `gravitate`) do `Gen0` lub pomocników Pythona** | Fałszuje tezę o odkrywaniu ontologii — zamienia problem wyłaniania pojęć w strojenie wag nad ręcznie napisaną biblioteką człowieka (`F6`). Zablokowane konstruktywnie 4 testami substratu `Gen0` oraz strażnikiem AST `scan_arc_source_for_violations`. |
| **Ręczne sortowanie zadań Fazy I w drabinę trudności (curriculum ręczne)** | W prawdziwym problemie odkrywania ontologii agent otrzymuje nieetykietowany strumień problemów. W `NOGA_04_ARC_CSD` kolejność `PHASE1_POOL_100` zależy wyłącznie od hasza `(seed, round_name)` z anonimowymi `slot_id` (`P1_000..P1_099`). |
| **Akceptacja każdego programu zaliczającego `train` bez zapory `MDL` / minimalizacji przyczynowej** | Na `2..4` parach `train` prowadzi do trywialnego przeuczenia warunkowego (`OverfitMemorizerControl`: `train = 100%`, `test = 0%`, `F7`). |
| **Strojenie hiperparametrów na zbiorze `evaluation` lub pełnym `PHASE1_POOL_100` pod ziarna konfirmacyjne** | Powoduje niejawny przeciek informacji do metody. Cała diagnostyka i strojenie w etapie S1 są ograniczone wyłącznie do `DEV_CALIB_20` i ziaren deweloperskich `41, 43`. |
| **Dostęp pakietu `inventor/arc/` do systemu plików (`open`, `Path`, `zlib`, `raw_archives/`) lub prywatnego `_eval_expr_raw`** | Otwierałoby kanał ominięcia płatnego licznika `ArcBudgetedVM` lub podglądu surowych JSON-ów; zablokowane bez wyjątków w strażniku AST. |

---

## 4. Rekomendacja

Otworzyć nogę **`NOGA_04_ARC_CSD`** w rygorze dwuetapowym (`S0` przyrząd przed metodą $\to$ `STOP` $\to$ predykcje $\to$ `S1`), zamrozić bezobiektowy 12-kombinatorowy Sędzia `judges/noga04_arc_judge.py` wraz z pakietem offline 220 zadań `ARC-AGI-1` (`judges/_arc_agi_1_frozen_220.bin`) i poddać hipotezę dwupokoleniowej kompilacji ontologii twardemu testowi konfirmacyjnemu na 100 zadaniach `PHASE2_EXAM_100` dla 5 świeżych ziaren `[401, 402, 403, 404, 405]`.
