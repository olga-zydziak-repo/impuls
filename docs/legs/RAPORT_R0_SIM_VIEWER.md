# RAPORT_R0_SIM_VIEWER — Symulator Impuls (R0), weryfikacja fizyki i wizualizator laboratoryjny

- **Data UTC**: `2026-12-15`
- **Noga**: `NOGA_R0_SIM_VIEWER`
- **Werdykt**: `PASS`
- **Zależności zewnętrzne**: brak (`dependencies = []`, czysta biblioteka standardowa Pythona `3.12.10` + HTML5/CSS/Canvas/JS)

## 1. Zakres implementacji

Zbudowano od zera kompletny moduł symulatora bazowego R0 oraz narzędzia weryfikacji i wizualizacji bez naruszania strefy `judges/`:

- `sim/grid.py`: zamrożona konfiguracja `PhysicsConfig(activation_rule="exactly_one", neighborhood="orthogonal")`, klasa `Circuit` z walidacją granic i geometrii ortogonalnej oraz serializacją `to_dict()` / `from_dict()`, silnik referencyjny `simulate_reference(...)` oraz silnik bitboardowy `simulate_bitboard(...)` (domyślny w `Circuit.simulate(...)`).
- `sim/presets.py`: trzy presety na planszy `25×15` z jawnym znacznikiem pochodzenia:
  - `rys1_zegar_pamiec` (`PRESET_WZORCOWY`),
  - `str4_dwie_petle` (`PRESET_WZORCOWY`),
  - `eksploracja_inhibit_clear` (`PRESET_EKSPLORACYJNY`).
- `tests/test_sim_r0.py`: pakiet 13 testów `unittest` weryfikujących zgodność obu silników, wierność fizyki presetów, granicę nieliniowości oraz API wizualizatora.
- `viewer/index.html`, `viewer/style.css`, `viewer/app.js`, `scripts/run_viewer.py`: przeglądarkowy stół laboratoryjny z banerem pochodzenia, edycją `disabled` i strzałek na Canvas 2D, oscyloskopem czasowym `0..127` oraz lokalnym serwerem HTTP.
- `scripts/bench_sim.py`: benchmark przepustowości CPU zapisujący surowe wyniki do `artifacts/bench_r0_sim.json`.
- `scripts/export_audit.py`: rozszerzono listę tekstowych plików eksportowanych do `AUDIT_SNAPSHOT.txt` o `.html`, `.css`, `.js`.

## 2. Wyniki testów jednostkowych (`unittest`)

Komenda odtwarzająca:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Wynik: **13 / 13 testów `OK`** (czas wykonania: `1,807 s` na Python `3.12.10`).

| Grupa testowa | Co zweryfikowano | Wynik |
|---|---|---|
| Walidacja i serializacja | Odrzucenie pętli własnych, krawędzi skośnych, współrzędnych spoza planszy i nieznanych reguł; pełny round-trip `to_dict()`/`from_dict()` | `PASS` |
| Zgodność `simulate_bitboard` vs `simulate_reference` | Identyczność wyjść, `active_bitboards`, `collision_bitboards`, `active_frames` i `collision_frames` na 50 losowych obwodach (`random.Random(2026)`), z pokryciem stopni kolizji `{0, 1, 2, 3, 4}` i pól `disabled` | `PASS` |
| `rys1_zegar_pamiec` — zegar i próba kontrolna | `A(0)=1` → `B(t)=1` dla `{28, 40, 52, 64, 76, 88, 100, 112, 124}`; para `0, 3` → `{28, 31, 40, 43, ..., 124, 127}`; `disabled={(12,8)}` → wyłącznie `B(28)=1` | `PASS` |
| `rys1_zegar_pamiec` — rozstrzygnięcie `OR` vs `XOR` | `A(0)=1, A(12)=1` → `B(28)=1`, same zera dla `t=40..127` oraz kolizja w `(11,8)` w kroku `t=22` | `PASS` |
| `rys1_zegar_pamiec` — pamięć 12-bitowa | `4096/4096` wiernie odtwarzanych słów (`28..39`, `40..51`, ..., `124..127`); `4096/4096` kasowań XOR po ponownym zapisie w `12..23`; liczba różnych słów w `40..51`: `4096` (pętla ciągła) vs `1` (po wyłączeniu `(12,8)`) | `PASS` |
| `str4_dwie_petle` — interferencja i zgodność modeli | Dla `A(0)=1`: wygaszenie kolizyjne w `B=(22,7)` w `t=34` i `t=82`, pierwsze impulsy w `t=46` i `t=50`; zgodność `256/256` z Modelem 1 (`start 34, okresy 12 i 16`), Modelem 2 (`start 46 okres 12 XOR start 50 okres 16`) oraz splotem nad GF(2) dla `random.Random(9348)` | `PASS` |
| Granica nieliniowości i `eksploracja_inhibit_clear` | 3 jednoczesne sygnały w jednym polu dają `0` i `collision=1` (złamanie XOR); `RESET=1` przez 12 kolejnych kroków zeruje `100/100` nieznanych słów 12-bitowych (w tym `111111111111`) dla okna `26..37` i przesuniętego `31..42` | `PASS` |
| Test dymny API wizualizatora | Uruchomienie `create_server("127.0.0.1", 0)` w wątku, weryfikacja `200 OK` dla `GET /`, `/api/presets`, `/api/artifacts`, `POST /api/simulate`, walidacja `400` dla błędnego JSON oraz czyste `shutdown()` + `server_close()` | `PASS` |

## 3. Przepustowość CPU (`artifacts/bench_r0_sim.json`)

Protokół pomiaru: **5 powtórzeń × 2 000 symulacji po 128 kroków** (`record_frames=False`, po 50 przebiegach rozgrzewkowych), obciążenie słowem 12-bitowym `0xB4D` (7 aktywnych bitów krążących w pętli), CPU `Intel(R) Core(TM) Ultra 9 275HX` (24 wątki), `Windows-11-10.0.26300-SP0`, `CPython 3.12.10`.

Komenda odtwarzająca:

```powershell
.\.venv\Scripts\python.exe scripts/bench_sim.py
```

| Plansza / układ | Silnik | Mediana [s / 2000 sym.] | Rozstęp `max - min` [s] | Mediana [sym./s] | Czas [µs / sym.] | Przyspieszenie |
|---|---|---:|---:|---:|---:|---:|
| `25×15` (`rys1_zegar_pamiec`, 31 krawędzi) | `simulate_bitboard` | `0.133069` | `0.040150` | `15 029.84` | `66.53` | `5.10×` |
| `25×15` (`rys1_zegar_pamiec`, 31 krawędzi) | `simulate_reference` | `0.678338` | `0.053610` | `2 948.38` | `339.17` | `1.00×` |
| `10×8` (`10x8_loop12`, 18 krawędzi) | `simulate_bitboard` | `0.120988` | `0.043493` | `16 530.63` | `60.49` | `4.33×` |
| `10×8` (`10x8_loop12`, 18 krawędzi) | `simulate_reference` | `0.523399` | `0.074923` | `3 821.18` | `261.70` | `1.00×` |

## 4. Uruchomienie wizualizatora laboratoryjnego

Windows (PowerShell):

```powershell
.\.venv\Scripts\python.exe scripts/run_viewer.py --host 127.0.0.1 --port 8765
```

Linux / macOS (POSIX):

```bash
.venv/bin/python scripts/run_viewer.py --host 127.0.0.1 --port 8765
```

Po starcie należy otworzyć w przeglądarce adres `http://127.0.0.1:8765/`. Zatrzymanie serwera następuje przez `Ctrl+C`.
