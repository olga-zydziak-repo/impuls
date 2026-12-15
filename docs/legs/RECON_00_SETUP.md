# RECON_00_SETUP — Stan bazowy repozytorium i środowiska

- **Data UTC**: `2026-12-15`
- **Noga**: `SETUP_00`
- **Stan bazowy**: `STAN_BAZOWY: PUSTY_KATALOG`

## 1. Stan zastany repozytorium i systemu kontroli wersji

- Przed rozpoczęciem prac katalog roboczy `c:\Users\User\Desktop\impuls` był pusty (brak plików oraz brak katalogu `.git`).
- Nie wykryto archiwum `Impuls_Model_01.zip`, katalogu `Impuls_Model/`, skryptu `demo.py`, pliku `wynik.json` ani modułów symulatora `R0`. Zgodnie z kontraktem `SETUP_00` nie utworzono katalogu `raw_archives/` ani własnej implementacji symulatora.
- Zainicjalizowano nowe repozytorium Git poleceniem `git init -b main` (Git `2.55.0.windows.2`).
- Brak skonfigurowanego zdalnego repozytorium (`git remote -v` puste).

## 2. Środowisko wykonawcze Python 3.12

- **System operacyjny**: `Windows-11-10.0.26300-SP0` (`AMD64`)
- **CPU**: `Intel(R) Core(TM) Ultra 9 275HX`, `os.cpu_count() = 24`
- **Interpreter w `.venv`**: `Python 3.12.10` (`CPython`, ścieżka w środowisku Windows: `.venv\Scripts\python.exe`)
- **Uwaga operacyjna (Windows)**: komenda `python3.12` (`C:\Users\User\.local\bin\python3.12.exe`) została zablokowana przez zasady kontroli aplikacji systemu Windows; środowisko `.venv` utworzono poleceniem `python -m venv .venv` w oparciu o podpisany interpreter bazowy `C:\Users\User\AppData\Local\Python\pythoncore-3.12-64\python.exe` (`Python 3.12.10`).
- **Izolacja i pakiety**: `include-system-site-packages = false`; `pip list` w `.venv` wykazuje wyłącznie `pip 25.0.1` (zero zewnętrznych zależności zgodnie z wymogiem oparcia etapów R0–R4 na bibliotece standardowej).
- **Konfiguracja projektu**: `pyproject.toml` zweryfikowany parserem `tomllib` (`name = "impuls-inventor"`, `version = "0.1.0"`, `requires-python = ">=3.12"`, `dependencies = []`, `[project.optional-dependencies] gnn = ["torch>=2.2"]`).

## 3. Struktura katalogów i narzędzia audytowe

Utworzono strukturę rozdzielającą strefę metody od strefy sędziego:

- `judges/` — strefa nietykalna (`judges/__init__.py`)
- `inventor/` — strefa swobodna (`inventor/__init__.py`)
- `artifacts/` — wyniki JSON (`artifacts/.gitkeep`)
- `docs/legs/` — dokumentacja nóg projektu (`docs/legs/RECON_00_SETUP.md`)
- `scripts/` — narzędzia odtwarzalności i eksportu (`scripts/env_info.py`, `scripts/export_audit.py`)

Sprawdzono działanie `scripts/env_info.py` wewnątrz `.venv` — skrypt zwraca poprawny obiekt JSON z czasem UTC, wersją OS, modelem CPU, liczbą wątków, wersją Pythona, hashem commita Git i flagą `dirty`.

## 4. Weryfikacja kodu prototypu R0 (Krok 6)

| Sprawdzenie | Status | Uwagi |
|---|---|---|
| Obecność symulatora `R0` / `Impuls_Model_01.zip` | **BRAK** | `STAN_BAZOWY: PUSTY_KATALOG` |
| `.venv\Scripts\python.exe -m unittest -v` | **POMINIĘTO** | Brak kodu i testów prototypu w repozytorium |
| Uruchomienie `demo.py` i porównanie SHA-256 z `wynik.json` | **POMINIĘTO** | Brak `demo.py` oraz `wynik.json` |
| Sygnatury klas i metod symulatora | **POMINIĘTO** | Brak modułów symulatora `R0` |
| Benchmark CPU (1 000 przebiegów × 128 kroków) | **POMINIĘTO** | Brak modułów symulatora `R0` |

## 5. Wnioski przed kolejną nogą

- Szkielet repozytorium, środowisko Python `3.12.10`, księgi projektu oraz eksporter audytowy są gotowe do przyjęcia bazowego kodu symulatora `R0` lub rozpoczęcia fazy `RECON` kolejnej nogi.
- Dopóki kod symulatora `R0` nie zostanie dostarczony do repozytorium, żadne twierdzenia dotyczące symulatora, odtwarzalności `wynik.json` ani wydajności CPU nie mogą uzyskać statusu `PASS`.
