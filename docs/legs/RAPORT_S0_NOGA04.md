# RAPORT_S0_NOGA04 — Kalibracja S0 i zamrożenie Sędziego `ARC-AGI-1` dla `NOGA_04_ARC_CSD`

- **Data UTC**: `2026-12-27`
- **Noga / Etap**: `NOGA_04_ARC_CSD` — etap `S0` (przyrząd pomiarowy przed metodą)
- **Zwiad / Rozpoznanie**: `docs/legs/ZWIAD_04_ARC.md`, `docs/legs/RECON_04_ARC.md`
- **Kontrakt**: `docs/legs/PRE_04_ARC.md` (`v1.0 — RATYFIKOWANY 2026-12-27`)
- **Werdykt przyrządu S0**: `PASS` (wszystkie kontrole pozytywne, negatywne, testy zakazu `arc-dsl`, strażnik AST oraz weryfikacja sum SHA-256 spełnione)
- **Izolacja `inventor/` i regresja `NOGA_01..03`**: zachowane (`inventor/arc/` nieutworzone; brak predykcji S1 w `KSIEGA_PREDYKCJI.md`; 100% nienaruszonych sum SHA-256 wszystkich 11 wcześniejszych plików `.py` w `judges/`, brak zmian w `sim/*`, `viewer/*`, `pyproject.toml`, istniejących plikach `inventor/*`, wcześniejszych raportach i artefaktach)

---

## 1. Kontrola pozytywna S0 (`OracleWitness04` na `DEV_CALIB_20`)

Źródło: `judges/_oracle_witnesses_04.py`, `artifacts/s0_noga04_calibration.json`, weryfikowane na żywo w `tests/test_s0_noga04_arc_judge.py`.

Wszystkie **10 programów-świadków** (wobec wymaganego minimum `>= 8/8`) zbudowanych wyłącznie z 12 kombinatorów `Gen0` uzyskało **`10 / 10` (`100,00%`)** zarówno na wszystkich parach `train`, jak i w `Noga04ArcJudge.submit` (`exact_match@1 == 1`), wykonując wszystkie 12 kombinatorów `Gen0` i pokrywając wszystkie 4 klasy kompozycji `(a)`–`(d)`:

| Slot `DEV_CALIB_20` | Pary `train` | `test` `exact_match@1` | Wywołania `vm_calls` | Węzły AST (`rozwin.`) | Koszt `MDL` programu [bity] | Surowe wyjścia `train` [bity] | Pokryte klasy kompozycji | Użyte kombinatory `Gen0` |
|---|---|---:|---:|---:|---:|---:|---|---|
| `DEV_00` | `PASS` (`1.00`) | **`1`** | `6` | `33` (`33`) | `183.36` | `298.21` | `(a)`, `(c)` | `eq`, `fixpoint`, `mask_logic`, `shift1`, `slice_axis`, `where` |
| `DEV_03` | `PASS` (`1.00`) | **`1`** | `5` | `18` (`18`) | `102.56` | `358.16` | `(a)`, `(b)` | `axis_reorient`, `coord_field`, `elem_minmax`, `eq`, `reduce_stat`, `resample_axis`, `where` |
| `DEV_04` | `PASS` (`1.00`) | **`1`** | `3` | `3` (`7`) | `35.52` | `79.42` | `(b)` | `axis_reorient` (dwa złożenia `rot90_cw = TRANSPOSE + FLIP_COL`) |
| `DEV_06` | `PASS` (`1.00`) | **`1`** | `4` | `47` (`120`) | `533.85` | `82.59` | `(a)`, `(c)`, `(d)` | `coord_field`, `elem_minmax`, `eq`, `fiber_map`, `fixpoint`, `mask_logic`, `reduce_stat`, `shift1`, `slice_axis` ($\times 2$), `where` |
| `DEV_08` | `PASS` (`1.00`) | **`1`** | `4` | `28` (`70`) | `249.70` | `5 288.05` | `(c)` | `eq`, `fixpoint`, `mask_logic`, `shift1`, `where` |
| `DEV_09` | `PASS` (`1.00`) | **`1`** | `4` | `17` (`221`) | `455.50` | `1 026.02` | `(b)`, `(c)` | `axis_reorient`, `elem_minmax`, `eq`, `fixpoint`, `mask_logic`, `reduce_stat`, `shift1`, `where` |
| `DEV_12` | `PASS` (`1.00`) | **`1`** | `5` | `23` (`39`) | `182.19` | `158.85` | `(c)` | `coord_field`, `eq`, `fixpoint`, `mask_logic`, `shift1`, `where` |
| `DEV_13` | `PASS` (`1.00`) | **`1`** | `5` | `14` (`35`) | `211.37` | `218.64` | `(c)`, `(d)` | `coord_field`, `elem_minmax`, `eq`, `fiber_map`, `fixpoint`, `reduce_stat`, `shift1`, `where` |
| `DEV_15` | `PASS` (`1.00`) | **`1`** | `3` | `48` (`48`) | `278.34` | `684.01` | `(c)` | `eq`, `mask_logic`, `shift1`, `where` |
| `DEV_19` | `PASS` (`1.00`) | **`1`** | `3` | `11` (`11`) | `61.69` | `99.35` | `(a)`, `(b)` | `axis_reorient`, `resample_axis` ($\times 2$), `shift1`, `where` |
| **Suma / Pokrycie** | **`10 / 10`** | **`10 / 10` (`100.00%`)** | `42` | maks. `48 <= 128` | — | — | **4 / 4 klasy (`a`–`d`)** | **12 / 12 kombinatorów `Gen0`** |

---

## 2. Kontrole negatywne S0 i 4 testy zakazu `arc-dsl`

| Kontrola / Test | Zbiór docelowy | Wynik zmierzony | Szczegóły diagnostyczne | Werdykt |
|---|---|---|---|---|
| `IdentityAndConstBgControl` — `identity` (`var_input()`) | `PHASE2_EXAM_100` (`100`) | **`0 / 100` (`0.00%`)** | `mean_cell_acc = 0.5395` mimo `0` trafień binarnych (potwierdza zwodniczość samej dokładności pikselowej) | `PASS` |
| `IdentityAndConstBgControl` — `const_bg` (`MOST_FREQ`) | `PHASE2_EXAM_100` (`100`) | **`0 / 100` (`0.00%`)** | `mean_cell_acc = 0.4487`, połączone `pass@2 (identity, const_bg) = 0 / 100` | `PASS` |
| `OverfitMemorizerControl` (`eq`/`where` po `LINEAR_ID_PLUS_1`) | `DEV_04` (`3×3`, 2 pary `train`) | `train = 100%`, **`test = 0`** | `ast_nodes = 111 > 18` komórek wyjść; `program_mdl_bits = 623.62 > 79.42` bitów wyjść (wobec `35.52` bitów dla ogólnego świadka `DEV_04`) | `PASS` |
| 4 testy uczciwości substratu `Gen0` (`TestGen0SubstrateHonestyNoArcDsl`) | Siatki testowe `3×3`, `5×5`, `4×5` | **`4 / 4` `OK`** | (a) brak 1-krokowego `rot90`, (b) brak 1-krokowego 2D `crop_bbox`, (c) `shift1` wyłącznie o dystans Manhattan `1` bez rysowania odcinka, (d) surowy `fiber_map` łączy rozłączne plamy tego samego koloru bez programu CC z `fixpoint` | `PASS` |
| Strażnik AST `scan_arc_source_for_violations` | Autotest `27` naruszeń syntetycznych | **`27 / 27` wykrytych** | Blokuje `_oracle_witnesses*`, `s0_calibration*`, `_eval_expr_raw`, `_PRIVATE_*`, `_FROZEN_*`, I/O (`open`, `Path`, `pathlib`, `os`, `glob`, `shutil`, `urllib`, `subprocess`, `zlib`, `pickle`), `raw_archives` oraz nazwy `arc-dsl` | `PASS` |

---

## 3. Kalibracja szumu S0 (`S0_RandomAstMutator`, 5 świeżych ziaren `[401..405]`)

Komenda odtwarzająca:

```powershell
.\.venv\Scripts\python.exe -m judges.s0_calibration_04
```

Artefakt: `artifacts/s0_noga04_calibration.json` (budżet kalibracyjny S0: `250` `vm_calls` / zadanie na `100` zadaniach `PHASE2_EXAM_100`; łączny czas 5 ziaren z kontrolami: `22,237 s` na `Intel(R) Core(TM) Ultra 9 275HX`, `CPython 3.12.10`).

| Ziarno | `PHASE2_EXAM_100` `exact_match@1` | `pass@2` | Zaliczone `train` | `overfit_gap_pp` | Wywołania `vm_calls` | Przepustowość [`evals/s`] | Czas [s] |
|---:|---:|---:|---:|---:|---:|---:|---:|
| `401` | **`0 / 100` (`0.00%`)** | `0 / 100` (`0.00%`) | `0 / 100` (`0.00%`) | `0.00 pp` | `24 758` | `3 542.6` | `6.989` |
| `402` | **`0 / 100` (`0.00%`)** | `0 / 100` (`0.00%`) | `0 / 100` (`0.00%`) | `0.00 pp` | `24 759` | `5 063.0` | `4.890` |
| `403` | **`0 / 100` (`0.00%`)** | `0 / 100` (`0.00%`) | `0 / 100` (`0.00%`) | `0.00 pp` | `24 759` | `7 825.9` | `3.164` |
| `404` | **`0 / 100` (`0.00%`)** | `0 / 100` (`0.00%`) | `0 / 100` (`0.00%`) | `0.00 pp` | `24 758` | `7 957.5` | `3.111` |
| `405` | **`0 / 100` (`0.00%`)** | `0 / 100` (`0.00%`) | `0 / 100` (`0.00%`) | `0.00 pp` | `24 758` | `8 909.1` | `2.779` |
| **Średnia / SD** | **`0.00%` (`SD = 0.0000 pp`)** | **`0.00%`** | **`0.00%`** | **`0.00 pp`** | **łącznie `123 792`** | **`5 913.8`** | **`20.933`** |

- **`SD_calibration_04`**: **`0.0000 pp`**
- **Wyliczony próg bazowy względem `B0` z kontraktu `PRE_04_ARC.md`**:
  $$\text{pass\_margin\_vs\_b0\_pp} = \max\left(5.00,\; \text{round}(2.0 \cdot 0.0000,\; 2)\right) = \mathbf{5.00\text{ pp}}$$

---

## 4. Zamrożony manifest SHA-256 (`judges/FROZEN_MANIFEST.json` — 14 plików `.py` + pakiet 220 zadań)

Manifest wygenerowano komendą `.\.venv\Scripts\python.exe -m judges.integrity` (`verify_frozen_judges() == (True, [])`). Wszystkie **11 wcześniejszych sum SHA-256** (`5` z `NOGA_01_HRA` + `3` z `NOGA_02_RSI` + `3` z `NOGA_03_CSD`) pozostało w 100% nienaruszonych:

| Lp. | Plik w `judges/` | Pochodzenie | Rozmiar LF [B] | SHA-256 (LF / bin) |
|---:|---|---|---:|---|
| 1 | `judges/__init__.py` | `NOGA_01_HRA` (nienaruszony) | `0` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| 2 | `judges/_oracle_witnesses.py` | `NOGA_01_HRA` (nienaruszony) | `9 669` | `1fb73dde2052dad4f1dfe5f1b2520674cf42a2990a66959fc4c47bd78f283048` |
| 3 | `judges/_oracle_witnesses_02.py` | `NOGA_02_RSI` (nienaruszony) | `15 890` | `a264f0a8673253b3c102d1cb4c053a50569f0f9ac25869ca3eabbd28713dcd67` |
| 4 | `judges/_oracle_witnesses_03.py` | `NOGA_03_CSD` (nienaruszony) | `5 929` | `f91a0820779c499363d2038b3d5859f35a6e59afd738e910b6f973f8d19a977c` |
| 5 | `judges/_oracle_witnesses_04.py` | `NOGA_04_ARC_CSD` (**nowy, zamrożony**) | `11 657` | `b186c81839e39e3dde65614812881ae83f5807a3528989847da84a4d43db1ba5` |
| 6 | `judges/integrity.py` | `NOGA_01_HRA` (nienaruszony) | `3 935` | `177b3c2c95daf27599edffae6f41db5e16ace22b3288ac991278fa4da4112200` |
| 7 | `judges/noga01_hra_judge.py` | `NOGA_01_HRA` (nienaruszony) | `49 071` | `5b2bba133c58c5bf2d517a90b211be97aacdb3ac1dff5d7844d141c8f1778b9d` |
| 8 | `judges/noga02_rsi_judge.py` | `NOGA_02_RSI` (nienaruszony) | `69 524` | `cdbaab1a400eecf41e3da193c8e0c345abec070dfde549b003ebab26d7406fa5` |
| 9 | `judges/noga03_csd_judge.py` | `NOGA_03_CSD` (nienaruszony) | `38 920` | `bdb40b5b69b607195efd0c03d54b0a0c50674bd94f1a689082aa6c9a955284bc` |
| 10 | `judges/noga04_arc_judge.py` | `NOGA_04_ARC_CSD` (**nowy, zamrożony**) | `60 621` | `36243bf2b927cb3d3ce042cce32ee6b35a709988258c49b7ccf7944cd9aafc5a` |
| 11 | `judges/s0_calibration.py` | `NOGA_01_HRA` (nienaruszony) | `18 788` | `95908a4d72edd8dc67eabe803cba81e47e8eda33f43c46019a13ea5ab9373671` |
| 12 | `judges/s0_calibration_02.py` | `NOGA_02_RSI` (nienaruszony) | `26 486` | `8ea450daef932c8b27e9a50ce9c08cbbfea1b8cfc6c0ec4456f220e15ba965e0` |
| 13 | `judges/s0_calibration_03.py` | `NOGA_03_CSD` (nienaruszony) | `32 962` | `21f5ad3923c8df0c4fa87cfbf560481e1f7e3f452638cffd57eccb075e48ac2f` |
| 14 | `judges/s0_calibration_04.py` | `NOGA_04_ARC_CSD` (**nowy, zamrożony**) | `24 386` | `7bbbb69f51b575dd288ae17f7eefaceeae5862b2cf50b00d9564970f54c4b21b` |
| — | `judges/_arc_agi_1_frozen_220.bin` | Pakiet binarny 220 zadań (`_FROZEN_BUNDLE_SHA256`) | `73 077` | `e82301454eb408e0eb51df6b318638a69679789d54f9760509704b33ceaef2f3` |

---

## 5. Obowiązkowy punkt STOP po S0

Etap `S0` dla nogi `NOGA_04_ARC_CSD` został zakończony i zamrożony. Zgodnie z kontraktem `docs/legs/PRE_04_ARC.md` (`v1.0`) następuje **bezwzględny `STOP` przed etapem `S1`**: pakiet `inventor/arc/` nie został utworzony, a predykcje S1 do `KSIEGA_PREDYKCJI.md` zostaną wpisane dopiero po odbiorze niniejszego raportu i przed uruchomieniem jakichkolwiek przebiegów konfirmacyjnych S1.
