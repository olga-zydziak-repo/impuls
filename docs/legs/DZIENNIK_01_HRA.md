# DZIENNIK_01_HRA — Rejestr przebiegów na ziarnach konfirmacyjnych `[101, 102, 103, 104, 105]`

- **Kontrakt**: `docs/legs/PRE_01_HRA.md` (`v1.0 — RATYFIKOWANY 2026-12-20`)
- **Zasada prowadzenia dziennika**: każdy przebieg dotykający zamrożonych ziaren konfirmacyjnych `[101, 102, 103, 104, 105]` (również przerwany lub nieudany) musi zostać tu odnotowany. Całe strojenie i diagnostykę prowadzi się wyłącznie na ziarnach deweloperskich (np. `7`, `13`) oraz syntetycznych testach jednostkowych.

| Nr | Data UTC | Zakres / Metody | Ziarna | Status | Artefakt | Uwagi |
|---:|---|---|---|---|---|---|
| 0 | `2026-12-20` | Wpis predykcji `KSIEGA_PREDYKCJI.md` przed otwarciem S1 | — | `ZAPISANO` | `KSIEGA_PREDYKCJI.md` | Predykcje zamrożone przed jakimkolwiek uruchomieniem ziaren `101..105`. |
| 1 | `2026-12-20` | Jednorazowy bieg konfirmacyjny S1 (`B0_ScratchSearch`, `B1_RawTraceLib`, `Abl_NoExapt`, `Abl_NoResidual`, `Inventor_HRA`) | `101, 102, 103, 104, 105` | `ZAKOŃCZONO (PASS)` | `artifacts/s1_noga01_results.json`, `artifacts/trace_s1_seed101_*.json` | Pierwszy i jedyny bieg na ziarnach konfirmacyjnych (`204 s`, kod wyjścia `0`). `verify_frozen_judges() == (True, [])`. Wyniki Fazy II: `B0=6,67%`, `B1=6,67%`, `Abl_NoResidual=6,67%`, `Abl_NoExapt=36,67%`, `Inventor_HRA=100,00%`, oba klocki `5/5`. |
