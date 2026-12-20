# RAPORT_R0B_FRIENDLY_VIEWER — „Stół Odkryć”, sceny 3 Aktów i porządki audytowe R0

- **Data UTC**: `2026-12-20`
- **Noga**: `NOGA_R0B_FRIENDLY_VIEWER`
- **Werdykt**: `PASS`
- **Niezmienniki zachowane**: brak zmian w `sim/grid.py`, brak zmian w `judges/`, `pyproject.toml` bez zależności zewnętrznych (`dependencies = []`), brak pozostawionego w tle serwera HTTP.

## 1. Zakres wdrożenia

1. **Kompaktowe sceny odkrywania (`sim/tours.py` + `GET /api/tours`):**
   - `akt1_zegar`: plansza `14×8`, `A=(1,4)`, pętla 12-krokowa `(3,4)->(3,1)->(6,1)->(6,4)->(3,4)`, `B=(12,4)` (opóźnienie `17`, okres `12`), strefa funkcjonalna zegara, wejście `A[0]=1`.
   - `akt2_odkrycie_pamieci`: identyczny obwód `14×8` bez zmiany strzałek, 12-bitowy wzór `110100101000` w `t=0..11`, 4 okna odczytu (`17..28`, `29..40`, `41..52`, `53..64`) i pierwsza karta klocka `brick_mem12` w Bibliotece Odkrytych Klocków.
   - `akt3_hamulec_i_egzamin`: pętla pamięci z Aktu 2 + romb Hamulca `RESET=(7,0)` wchodzący dwiema ścieżkami długości 2 do rogu `(6,1)` (`a AND NOT reset`), 2 strefy kolorystyczne, 2 scenariusze egzaminacyjne (z `RESET=1` w `t=18..29` → `ZALICZONE` oraz bez `RESET` → `NIEZALICZONE`) i jawne `expected_outputs`.
   - Wszystkie 3 akty oznaczono jawnym `provenance="PRZYKLAD_POGLADOWY_R0"` oraz komunikatem o braku uruchomienia agenta Inventor.
   - Rozszerzono `scripts/run_viewer.py` o `GET /api/tours` oraz obsługę opcjonalnych pól metadanych (`zones`, `story`, `discovered_bricks`, `readout_windows`, `expected_outputs`, `attempt_info`) przy ładowaniu przyszłych artefaktów z `artifacts/`.

2. **Przebudowa interfejsu (`viewer/index.html`, `viewer/style.css`, `viewer/app.js`):**
   - Domyślny **Tryb Przyjazny** z przełącznikiem `Widok: Przyjazny / Inżynierski`.
   - Ścieżka 3 Aktów na górze ekranu, karta **„O co tu chodzi?”** z plakietką pochodzenia oraz dostęp do klasycznych presetów `25×15` i artefaktów z `artifacts/`.
   - Plansza 2D z ciągłymi przewodami/rurkami, wyciszonym tłem nieużywanych pól, kolorowymi ramkami klocków (`Pokaż nazwy klocków`), bezpiecznym domyślnym trybem `Podgląd i wyjaśnienie` oraz natychmiastową auto-symulacją po każdej edycji w trybach `Zablokuj pole` i `Rysuj strzałkę`.
   - Pasek komentarza na żywo pod planszą (*„Co dzieje się w kroku t”*), klikalne 12-kafelkowe paski wejścia `A` i okrążeń czujnika `B`, porównanie z wymaganiem Sędziego (`ZALICZONE ✓` / `NIEZALICZONE ✗`), boczna **Biblioteka Odkrytych Klocków** oraz zwijana sekcja inżynierska z pełnym oscyloskopem `0..127` (`#scope-canvas`).

3. **Porządki audytowe w księgach R0:**
   - W `KSIEGA_TWIERDZEN.md` uzupełniono hashe commitów (`06e0179a` dla `TW-00`, `02729c78` dla `TW-05..TW-09`) oraz dopisano wpis `TW-10`.
   - W `KATALOG_NOG.md` ujednolicono statusy (`SETUP_00` → `PASS`, `R0/R1 import zewnętrzny` → `CLOSED-BY-RECON`, `NOGA_R0_SIM_VIEWER` → `PASS`, `NOGA_R0B_FRIENDLY_VIEWER` → `PASS`) oraz dopisano `NOGA_02_RSI` do sekcji `Parking`.

## 2. Weryfikacja

- **Testy jednostkowe**: `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` — **18 / 18 `OK`** (13 testów regresyjnych z `tests/test_sim_r0.py` w 100% wstecznie zgodnych + 5 nowych testów z `tests/test_viewer_tours.py`).
- **Kontrola składni JS**: `node --check viewer/app.js` — kod wyjścia `0`.

## 3. Uruchomienie wizualizatora

```powershell
.\.venv\Scripts\python.exe scripts/run_viewer.py --host 127.0.0.1 --port 8765
```

Adres w przeglądarce: `http://127.0.0.1:8765/` (zatrzymanie: `Ctrl+C`).
