# DZIENNIK_02_RSI — Rejestr przebiegów na ziarnach konfirmacyjnych `[201, 202, 203, 204, 205]`

- **Kontrakt**: `docs/legs/PRE_02_RSI.md` (`v1.0 — RATYFIKOWANY 2026-12-21`)
- **Zasada prowadzenia dziennika**: każdy przebieg dotykający zamrożonych ziaren konfirmacyjnych `[201, 202, 203, 204, 205]` (również przerwany lub nieudany) musi zostać tu odnotowany. Całe strojenie, diagnostykę i testy jednostkowe pakietu `inventor/rsi/` prowadzi się wyłącznie na ziarnach deweloperskich (np. `11`, `17`).

| Nr | Data UTC | Zakres / Metody | Ziarna | Status | Artefakt | Uwagi |
|---:|---|---|---|---|---|---|
| 0 | `2026-12-21` | Wpis predykcji `KSIEGA_PREDYKCJI.md` przed otwarciem S1 | — | `ZAPISANO` | `KSIEGA_PREDYKCJI.md` | Predykcje (`P(PASS) = 0.72` oraz przedziały dla `B0`, `B1`, ablacji, `Gen1`, `Gen2`) zamrożone przed rozpoczęciem implementacji `inventor/rsi/` i przed jakimkolwiek dotknięciem ziaren `201..205`. |
| 1 | `2026-12-21` | Jednorazowy bieg konfirmacyjny S1 (`B0_PrimitiveSearch`, `B1_StaticBagSubgraphs`, `Abl_NoMacroMinimization`, `Abl_NoHeuristicPruning`, `Inventor_RSI_Gen1`, `Inventor_RSI_Gen2`) | `201, 202, 203, 204, 205` | `ZAKOŃCZONO (PASS)` | `artifacts/s1_noga02_results.json`, `artifacts/trace_s1_noga02_seed201_*.json` | Pierwszy i jedyny bieg na ziarnach konfirmacyjnych (`1125,5 s`, kod wyjścia `0`). `verify_frozen_judges() == (True, [])`. Wyniki Fazy II: `B0=6,67%` (`2231,8` wyw./zal.), `B1=3,33%`, `Abl_NoMacroMinimization=13,33%`, `Abl_NoHeuristicPruning=56,67%` (`2055,3` wyw./zal.), `Gen1=46,67%` (`1267,6` wyw./zal.), `Gen2=51,66%` (`1354,1` wyw./zal.). Werdykt mechaniczny `PRE_02_RSI v1.0`: `PASS` (`+45,00 pp` vs `B0`, `+48,33 pp` vs `B1`, `Gen2 > Gen1 > Gen0`, spadek wywołań/zadanie `-39,3%`). |
