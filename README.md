# Impuls / Inventor

Odtwarzalny szkielet badawczy projektu **Impuls / Inventor** zbudowany w rygorze ścisłego rozdziału kodu metod od zamrożonych sędziów i danych konfirmacyjnych. Etapy R0–R4 opierają się wyłącznie na bibliotece standardowej Pythona (`>=3.12`); opcjonalna zależność `torch>=2.2` (`[project.optional-dependencies] gnn`) jest zarezerwowana na etap R5.

## Aktywacja środowiska `.venv`

Windows (PowerShell):

```powershell
.\.venv\Scripts\Activate.ps1
```

Linux / macOS (POSIX):

```bash
source .venv/bin/activate
```

## Mapa katalogów

| Ścieżka | Strefa | Przeznaczenie |
|---|---|---|
| `inventor/` | **STREFA SWOBODNA** | Kod nowych modułów badawczych i metod rozwijanych w bieżącej nodze. |
| `judges/` | **STREFA NIETYKALNA** | Zamrożeni sędziowie, zbiory konfirmacyjne i testy regresji werdyktów (zakaz modyfikacji przez wykonawcę metody w trakcie nogi). |
| `artifacts/` | Wyniki | Surowe artefakty JSON z przebiegów eksperymentalnych. |
| `docs/legs/` | Dokumentacja nóg | Dokumenty `RECON_`, `PRE_`, `ANEKS_`, `DZIENNIK_`, `RAPORT_`, `ERRATUM_`. |
| `scripts/` | Narzędzia | Skrypty uruchomieniowe, odtwarzalności (`env_info.py`) i eksportu do audytu (`export_audit.py`). |
| `audit_out/` | Ignorowane (`.gitignore`) | Wygenerowane migawki audytowe (`AUDIT_SNAPSHOT.txt`, `impuls_repo.zip`). |
| `raw_archives/` | Ignorowane (`.gitignore`) | Archiwa źródłowe przeniesione po rozpakowaniu (np. `.zip`). |

## Jedna komenda uruchomieniowa

Generowanie migawki środowiska i paczki do audytu zewnętrznego (Windows PowerShell):

```powershell
.\.venv\Scripts\python.exe scripts/export_audit.py
```

(W środowisku POSIX: `.venv/bin/python scripts/export_audit.py`.)

## Księgi projektu

- `KSIEGA_TWIERDZEN.md` — rejestr twierdzeń, artefaktów, zakresów pomiaru i statusów.
- `KATALOG_NOG.md` — wykaz nóg badawczych oraz sekcja `Parking` z wyzwalaczami powrotu.
- `KSIEGA_PREDYKCJI.md` — predykcje zapisywane przed przebiegami konfirmacyjnymi i ich rozliczenie.
- `docs/legs/RECON_00_SETUP.md` — raport ze stanu bazowego środowiska i repozytorium.

## Twarde niezmienniki projektu

- Wykonawca metody nie modyfikuje plików w `judges/`, zamrożonych progów ani wcześniejszych raportów.
- Żadne twierdzenie nie wychodzi do `README.md` ani opisów zewnętrznych bez wpisu i artefaktu w `KSIEGA_TWIERDZEN.md`.
- Zmiana wspólnego kodu symulatora wymaga przeliczenia testów regresji dla zamkniętych werdyktów.
- Każde obejście ograniczeń zadania („bo technicznie test przepuszcza”) traktowane jest jako naruszenie i punkt `STOP`.
