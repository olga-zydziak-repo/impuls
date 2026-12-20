# Księga Predykcji (`KSIEGA_PREDYKCJI.md`)

Predykcje zapisuje się **przed** uruchomieniem przebiegu konfirmacyjnego i rozlicza po uzyskaniu wyniku bez edytowania wpisu pierwotnego.

| Data | Noga/Kontrakt | Predykcja P(PASS) | Spodziewane wartości | Wynik rzeczywisty | Rozliczenie |
|---|---|---|---|---|---|
| `2026-12-20` | `NOGA_01_HRA / PRE_01_HRA v1.0` | `0.78` | Faza II: `B0: 0–10%`, `B1: 0–15%`, `Abl_NoResidual: 5–25%`, `Abl_NoExapt: 20–38%`, `Inventor-HRA: 58–92% (odkrycie obu klocków w >=4/5 ziaren)` | Faza II (5 ziaren `101..105`): `B0: 6.67%`, `B1: 6.67%`, `Abl_NoResidual: 6.67%`, `Abl_NoExapt: 36.67%`, `Inventor-HRA: 100.00%` (oba klocki `5/5`); werdykt mechaniczny: `PASS` (`+93.33 pp` vs próg `25.00 pp`) | **Trafiony kierunek i werdykt `PASS`** (Brier `0.0484`); 4 z 5 przedziałów dokładnie w prognozie (`B0`, `B1`, `Abl_NoResidual`, `Abl_NoExapt`), `Inventor-HRA` przekroczył górną granicę o `+8.00 pp` (`100%` vs `58–92%`). Artefakt: `artifacts/s1_noga01_results.json`, `docs/legs/RAPORT_01_HRA.md`. |
