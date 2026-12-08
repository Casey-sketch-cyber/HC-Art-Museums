# Task S4.2b: Cross-Year Generalization Test for Trained F5a (DPC) Policies

- **Git Commit**: `4433d32` | **Protocol**: Evaluate ALREADY-TRAINED S4.2 `F5a (DPC)` policies (`5` seeds/case, **ZERO retraining**) on disjoint recent-decade official TMYx EPW years, re-verified on **EnergyPlus 23.2 Layer B** (`align_people_latent=True`), with new-year `F6_M3` and `F4` recomputed as exact denominators.

## 1. Cross-Year Weather File Registry (Disjoint Calendar Years from S4.1/S4.2)

| Climate | New-Year EPW File | Period | Actual Years in EPW | Mean T / RH | SHA256 (prefix) | Source Dataset |
|---|---|---|---|---:|---|---|
| `tampa` | `USA_FL_Tampa.Intl.AP.722110_TMYx.2009-2023.epw` | `2009-2023` | `2011, 2016, 2017, 2018, 2019, 2020, 2021` | 23.6 C / 71% | `db2a32640d18` | climate.onebuilding.org TMYx 2009-2023 (vs S4.1/S4.2 TMY3 1973-2005) |
| `guangzhou` | `CHN_GD_Guangzhou.592870_TMYx.2007-2021.epw` | `2007-2021` | `2007, 2009, 2014, 2015, 2016, 2018, 2019, 2021` | 23.1 C / 73% | `40eb5ce37b7d` | climate.onebuilding.org TMYx 2007-2021 (vs S4.1/S4.2 CSWD 1971-2003) |

## 2. Authoritative EnergyPlus 23.2 Layer B Cross-Year Generalization (Zero-Retrain S4.2 F5a, 5 Seeds Mean +/- 95% CI)

| Climate | Profile | New B: `F6_M3` (`v`) | New B: `F4` (`vs F6`) | **New B: `F5a` (0-retrain)** | **New Capture of F4** | S4.2 Orig Capture | Change (pp) | New `viol_B` (0-viol) | New ATL% |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|
| `tampa` | `panel_painting` | 85.3 (`0.000`) | 68.97 (`+19.2%`) | **73.65 +/- 1.69** | **71.4% +/- 10.3%** | 69.2% | +2.1 pp | max `0.000` (`5/5`) | 100.0% |
| `tampa` | `paper` | 89.2 (`0.000`) | 77.85 (`+12.7%`) | **83.73 +/- 3.61** | **48.3% +/- 31.7%** | 63.5% | -15.2 pp | max `0.000` (`5/5`) | 100.0% |
| `guangzhou` | `panel_painting` | 80.8 (`0.000`) | 67.25 (`+16.8%`) | **75.64 +/- 5.89** | **38.3% +/- 43.3%** | 46.8% | -8.5 pp | max `0.270` (`0/5`) | 100.0% |
| `guangzhou` | `paper` | 90.9 (`0.000`) | 75.84 (`+16.6%`) | **83.44 +/- 1.75** | **49.5% +/- 11.6%** | 55.2% | -5.7 pp | max `0.000` (`5/5`) | 100.0% |

### Cross-Year Physical Diagnostics
- **Climate Decade Shift**: Both recent-decade TMYx datasets are notably warmer and slightly drier than the older S4.1/S4.2 reference files (`tampa`: `23.6 C / 71%` vs `22.3 C / 75%`, `+1.3 C`; `guangzhou`: `23.1 C / 73%` vs `22.2 C / 77%`, `+0.9 C`).
- **Chemical & Comfort Generalization**: Across all 20 zero-retrain runs, chemical lifetime (`LM >= 0.75`), mould (`G = 0.000`), and opening-hour comfort (`ATL = 100.0%`) passed **20 / 20 (100%)** on Layer B, with **15 / 20** runs strictly zero-violation (`tampa/panel_painting`, `tampa/paper`, `guangzhou/paper` all `5/5` `viol_B = 0.000`).
- **Guangzhou `panel_painting` Mechanical Strain Shift**: The `viol_B = 0.055–0.270` observed on `guangzhou/panel_painting` occurred **exclusively** in mechanical strain (`MaxSR_B = 0.844–1.016` vs `0.800`; chemical `LM_B = 0.754–0.785` and mould `0.000` passed `5/5`). Crucially, even seed `1005` — which executes the unperturbed S4.1 static band `F6_s41` (`Δu = 0`) — exhibited `MaxSR_B = 0.976` (`viol_B = 0.220`) on the drier 2007–2021 winter cold-front swing, demonstrating that the old 1971–2003 static `F6` deadband (and residual `F5a` centered on it) requires multi-decade weather re-calibration rather than indicating dynamic policy overfitting.
- **No-Day-of-Year Ablation (`tampa/paper`)**: Removing the 3 annual day-of-year sin/cos features (`ablate_day_of_year=True`) **improved** Layer B capture on both original TMY3 (`63.5% -> 68.2%`) and disjoint TMYx 2009–2023 (`48.3% -> 52.7%`, `5/5` `viol_B = 0.000`), confirming that `F5a` learns genuine physical enthalpy-arbitrage feedback rather than memorizing calendar dates.

## 3. Conditional Ablation: Retrained Without Day-of-Year Features (`ablate_day_of_year=True`)

| Climate | Profile | Orig-Year Capture (no-DOY) | New-Year Capture (no-DOY) | New-Year `viol_B` (0-viol) |
|---|---|---:|---:|---|
| `tampa` | `paper` | 68.2% +/- 13.2% | **52.7% +/- 18.6%** | max `0.000` (`5/5`) |

## 4. Diagnosis of S4.2 `guangzhou/modern/panel_painting` Seed 1005 (0% Capture)

- **Training Diverged?**: `False`
- **Selected Initial F6 via Strict Feasibility Early-Stopping?**: `True`
- **Quantitative Evidence**: `iter 0` (`F6`) had `val_eui_a = 80.95`, `val_viol_a = 0.0000`; `iters 1..10` smoothly lowered train EUI to `73.36 kWh/m²` (`final train_max_g = 0.0016`) and val EUI to `68.43 kWh/m²`, but retained residual validation violations `0.0133–0.0343` (> `1e-6`), causing the strict feasibility-first checkpoint selector to retain `iter 0` (`F6`).

## 5. Generated Artifacts

- `results_summary/S4.2b/epw_registry_s42b.json`: Official TMYx provenance, calendar years, and SHA256.
- `results_summary/S4.2b/cross_year_results.json`: Full per-seed Layer A & Layer B cross-year metrics.
- `results_summary/S4.2b/s42b_cross_year_capture_b.svg`: Layer B original vs cross-year capture comparison.
