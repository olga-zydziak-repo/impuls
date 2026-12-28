# ANEKS_05_OIE-2 — Iteracja sanacyjna `S6-CLEAN` po audycie migawki `396a56e`

- **Data ratyfikacji:** 2026-12-28
- **Kontrakt bazowy:** `PRE_05_OIE_CORE.md` (wraz z `ANEKS_05_OIE-1`)
- **Commit audytowany:** `396a56e` (`AUDIT_SNAPSHOT_7.txt`)
- **Ratyfikacja:** Właścicielka projektu (decyzja po niezależnym audycie przedbiegu konfirmacyjnego)

## 1. Potwierdzenie czystości zbioru konfirmacyjnego przed aneksem

Aneks sporządzony i ratyfikowany przed jakimkolwiek odczytem lub uruchomieniem zbioru konfirmacyjnego:
- `exam05_runs_executed = 0`,
- brak pliku `artifacts/s1_noga05_results.json`,
- ziarna konfirmacyjne `[501, 502, 503, 504, 505]` nie były uruchamiane (w `S1..S6` używano wyłącznie ziaren deweloperskich `51` i `52`),
- wszystkie `15` plików w `judges/` oraz `7` plików w `frozen_artifacts` zachowało oryginalne sumy SHA-256 z etapu `S0`.

## 2. Powód aneksu

Niezależny audyt commita `396a56e` wykazał pięć usterek blokujących ważność naukową ewentualnego biegu `--confirm`:
1. **Obejście niezmiennika `No-Seed & No-Recipe` w `inventor/oie/search.py` (`Wave 0B` i `Wave 1`):** dopisanie ręcznych, wielowęzłowych szablonów pod zadania `DEV_CALIB_20` pod zmienionymi nazwami omijającymi czarną listę AST (`_build_axis_concat_expr`, 4-przekątny promień narożny `mask_intersect(iso_e, prev_e)` w `FIXPOINT`, `_build_enclosed_holes_expr` z iloczynem `holes × ext`, podział po separatorze z bramką `NOR`, kompresor bloków `CARRIER_MAP(PEEL_MAP(...))`, rozkład stopnia 4-sąsiedztwa `int4/edge3/corner2`, parzystość kolumn `even_cols/odd_cols` z odbiciem `D_4`, pasy `col0/col_last/col_mid`, koszyki kardynalności `eq1/eq2/eq3/ge4`).
2. **Brak wkładu ontogenezy Fazy I na `DEV_CALIB_20`:** identyczny wynik `45,00%` (`9/20`) dla `OIE_Core_Full` i wszystkich trzech ablacji (`Abl_NoHigherOrderCombinators`, `Abl_NoAlgebraicRewrite`, `Abl_NoCausalMDLGuard`), `combinator_reuse_rate_on_solved = 0.0` oraz brak przekazania wyuczonych kombinatorów `C_HO` do głównej pętli `Wave 4`.
3. **Strojenie `CausalMDLGuard` pod pojedyncze zadania `DEV_CALIB_20`:** ręczne obniżenie kosztu węzła DAG do `3.2` bita/węzeł w `inventor/oie/mdl_guard.py` (poniżej kosztu pojedynczego prymitywu `4.2 + 2.0 * len(params)`) w celu przepuszczenia `DEV_19`.
4. **Przekroczenie bezpiecznika czasu ściennego i brak równoległości:** brak memoizacji w `RewriteEngine._rewrite_once` powoduje spowolnienie `2,68x` (`~4,3 s / zad.` na zadaniach nierozwiązanych wobec limitu `<= 3,0 s / zad.` w `PRE_05_OIE_CORE.md` §2.2), a `solve_oie_suite` w `inventor/oie/solver.py` ignoruje parametr `workers` (`_ = workers`).
5. **Usterka kolejności eksportu audytu:** `AUDIT_SNAPSHOT_7.txt` wygenerowano przed `git push origin main` (`git_head_synced_with_origin_main: false`).

## 3. Zakres zmiany kontraktu

1. Rozszerza się limit iteracji rozwojowych z sekcji 8 `PRE_05_OIE_CORE.md` (`6` iteracji `S1..S6`) o **jedną iterację sanacyjną `S6-CLEAN`** poświęconą wyłącznie usunięciu ręcznych szablonów, wpięciu ontogenezy Fazy I (`C_HO`) do pętli szukania Fazy II, przywróceniu spójnego rachunku bitowego w `CausalMDLGuard`, memoizacji `RewriteEngine` oraz deterministycznej obsłudze parametru `workers`.
2. Ustanawia się obowiązkowy punkt **`STOP`** po zakończeniu `S6-CLEAN` i eksporcie `AUDIT_SNAPSHOT_8.txt`. Bieg `--confirm` wymaga osobnej autoryzacji po audycie `S6-CLEAN`.

## 4. Elementy nienaruszalne (bez zmian)

Strefa zamrożona (`judges/*`, `frozen_artifacts/*`, `tests/test_oie_guards.py`, `inventor/oie/{contract,substrate,baselines}.py`), zbiór `EXAM05_DISJOINT_100`, ziarna konfirmacyjne `[501..505]`, budżet `200 000` ewaluacji na zadanie, bezpiecznik `<= 3,0 s / zad.` oraz wszystkie progi werdyktu (`PASS` / `ŚMIERĆ` / `NIEROZSTRZYGNIĘTE`) pozostają bez zmian.
