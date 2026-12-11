# Task S4.4: Comprehensive Sensitivity Analysis & 6-Climate Cross-Year F6 Robustness

- **Git Commit**: `57598b3` | **Primary Tier**: `modern` (`EnergyPlus 23.2` Layer B with `align_people_latent=True` + near-hard Layer A ROM).
- **Scope**: Covers ALL `docs/PLAN_ISCIENCE.md` Sec 5.7 parameters (`tau`, damage thresholds `±20%`, infiltration, moisture buffer incl. S1.1 weak lower bound, internal loads, `smooth_beta`) plus PR #22 addenda (fast-response Layer A margin grid, moisture kinetics `tau_b` & Layer B `ZCM` vs `EMPD`, infiltration vs U-value mechanism test) and PR #24 priority addendum (6-climate F6 cross-year robustness & required extra safety margin).

## 0. Experimental Protocol & Nominal Baseline Reference Table

Sensitivity sweeps (Modules 2, 3A, 4, 5) use the fast 2-start sensitivity F4 solver (`_run_f4_fast`: starts `[F6, rand_101]`, outer `6+4` × inner `12+10` = max `112` steps, `stop_rel_tol=0.2%`, `T_cool >= 13.5 C`) with unified S3.5 tiered dynamic thresholds (`panel_painting`: `MaxSR_A <= 0.75, LM_A >= 0.76`; `paper`: `LM_A >= 0.76`; `wooden_sculpture`: `MaxSR_A <= 0.45, LM_A >= 0.78`), whereas Modules 1A, 3B, and 6 reuse the locked S4.1 `F6_M3` envelopes and S4.1 converged F4 trajectories (5 starts, up to `244` steps). Every `wooden_sculpture` sweep in Modules 2, 3A, and 5 is audited on EnergyPlus 23.2 Layer B.

| Module | Optimization Thresholds | F4 Solver Config | Layer B (E+ 23.2)? | Nominal Reference (`tampa/panel` ; `tampa/paper`: `F6 -> F4`, `Δ%`) |
|---|---|---|---|---|
| **1A / 1B** (Cross-Year `F6_M3`) | Nominal (`1A`) / Old-year scan `M0..M6` (`1B`), audited against Nominal on TMYx | N/A (`F6_M3` only) | Yes (100%) | `F6_M3` B: `86.0` ; `92.9` kWh/m² |
| **2** (Wood Margin Grid) | Grid `MaxSR_A ∈ {0.45,0.60,0.75} × LM_A ∈ {0.76,0.78}` | Fast (`_run_f4_fast`, max 112 steps) | Yes (100%) | `tampa/wood (0.45,0.78)` B: `86.8 -> 86.3` (`+0.5%`) |
| **3A** (Moisture `M_buf` & `tau_b`) | S3.5 tiered dynamic (`for_dynamic=True`) | Fast (`_run_f4_fast`, max 112 steps) | All `wooden_sculpture` (16/16); `panel`/`paper` Layer A | A: `88.5 -> 69.3` (`+21.7%`) ; `91.2 -> 77.1` (`+15.4%`) |
| **3B** (`ZCM` vs `EMPD`) | Locked S4.1 `F6_M3` & S4.1 F4 trajectories | S4.1 converged F4 (up to 244 steps) | Yes (100%, ZCM & EMPD) | ZCM B: `86.0 -> 69.3` (`+19.4%`) ; `92.9 -> 78.5` (`+15.6%`) |
| **4** (`ACH` vs `U-Value`) | S3.5 tiered dynamic (`for_dynamic=True`) | Fast (`_run_f4_fast`, max 112 steps) | Yes (100%, actual E+ walls/roof/win) | B: `87.7 -> 69.8` (`+20.4%`) ; `89.5 -> 76.9` (`+14.1%`) |
| **5** (Sec 5.7 OAT: `τ`, `±20%`, Loads) | S3.5 tiered dynamic (`for_dynamic=True`, scaled by `±20%` for threshold sweep) | Fast (`_run_f4_fast`, max 112 steps) | Yes for Tampa `τ`/`±20%` & ALL `wooden_sculpture`; A for `internal_loads` & Ams `panel`/`paper` | A: `88.5 -> 69.5` (`+21.5%`, Loads `+21.7%`) ; `91.2 -> 77.0` (`+15.6%`, Loads `+15.4%`) |
| **6** (Smoothing `beta_t`, `beta_w`) | Locked S4.1 `F6_M3`, S4.1 F4, S4.2 `F5a` trajectories | S4.1 converged F4 (up to 244 steps) | Layer A ROM audit (`5` beta pairs) | `(200,200k)` A: `87.1 -> 68.4` (`+21.5%`) ; `95.1 -> 77.9` (`+18.1%`) |

## 1. Priority Audit (PR #24): F6_M3 Cross-Year Robustness Across All 6 Official Climates (Layer B)

### 1.1 Official Recent-Decade TMYx Weather Registry (Exact Same 6 WMO Stations)

| Climate | WMO | Old S4.1 Dataset | New TMYx File (`climate.onebuilding.org`) | Actual Years | Mean T / RH (New) | SHA256 (prefix) |
|---|---|---|---|---|---:|---|
| `singapore` | `486980` | IWEC (1982-1999) | `SGP_SG_Singapore-Changi.Intl.AP.486980_TMYx.2009-2023.epw` | 2009–2023 (9 yrs) | 27.9 C / 82% | `7db0f2985746` |
| `guangzhou` | `592870` | CSWD (1971-2003) | `CHN_GD_Guangzhou.592870_TMYx.2007-2021.epw` | 2007–2021 (8 yrs) | 23.1 C / 73% | `40eb5ce37b7d` |
| `tampa` | `722110` | TMY3 (1973-2005) | `USA_FL_Tampa.Intl.AP.722110_TMYx.2009-2023.epw` | 2011–2021 (7 yrs) | 23.6 C / 71% | `db2a32640d18` |
| `amsterdam` | `062400` | IWEC (1982-1999) | `NLD_NH_Amsterdam-Schipol.AP.062400_TMYx.2009-2023.epw` | 2009–2023 (10 yrs) | 11.3 C / 79% | `18753e17f61c` |
| `chicago` | `725300` | TMY3 (1973-2005) | `USA_IL_Chicago.OHare.Intl.AP.725300_TMYx.2009-2023.epw` | 2011–2022 (9 yrs) | 10.9 C / 67% | `c0eaa7013438` |
| `golden` | `724666` | TMY3 (1973-2005) | `USA_CO_Denver-Centennial.AP.724666_TMYx.2009-2023.epw` | 2013–2021 (8 yrs) | 10.0 C / 50% | `4dcf608db489` |

### 1.2 Verbatim Transfer of S4.1 `F6_M3` Envelopes to New-Decade TMYx (24 Combinations, Layer B)

| Climate | Profile | Old EUI_B | New EUI_B | Old `LM_B` / `MaxSR_B` (`viol`) | **New `LM_B` / `MaxSR_B` (`viol_B`)** | Status |
|---|---|---:|---:|---|---|---|
| `singapore` | `panel_painting` | 132.49 | 133.70 | 0.760 / 0.154 (`0.000`) | **0.758 / 0.156 (`0.000`)** | PASS |
| `singapore` | `wooden_sculpture` | 132.49 | 133.70 | 0.762 / 0.285 (`0.000`) | **0.761 / 0.287 (`0.000`)** | PASS |
| `singapore` | `paper` | 136.07 | 137.37 | 0.768 / — (`0.000`) | **0.765 / — (`0.000`)** | PASS |
| `singapore` | `mixed_organic` | 136.07 | 137.37 | 0.768 / 0.214 (`0.000`) | **0.765 / 0.203 (`0.000`)** | PASS |
| `guangzhou` | `panel_painting` | 80.28 | 84.08 | 0.755 / 0.665 (`0.000`) | **0.754 / 0.976 (`0.220`)** | **VIOLATED** |
| `guangzhou` | `wooden_sculpture` | 76.91 | 80.94 | 0.759 / 0.768 (`0.000`) | **0.753 / 0.746 (`0.000`)** | PASS |
| `guangzhou` | `paper` | 89.23 | 93.28 | 0.760 / — (`0.000`) | **0.758 / — (`0.000`)** | PASS |
| `guangzhou` | `mixed_organic` | 81.57 | 85.71 | 0.760 / 0.762 (`0.000`) | **0.755 / 0.788 (`0.000`)** | PASS |
| `tampa` | `panel_painting` | 86.03 | 86.58 | 0.755 / 0.558 (`0.000`) | **0.741 / 0.566 (`0.012`)** | **VIOLATED** |
| `tampa` | `wooden_sculpture` | 84.74 | 84.69 | 0.757 / 0.781 (`0.000`) | **0.746 / 0.923 (`0.154`)** | **VIOLATED** |
| `tampa` | `paper` | 92.93 | 93.81 | 0.756 / — (`0.000`) | **0.741 / — (`0.012`)** | **VIOLATED** |
| `tampa` | `mixed_organic` | 83.56 | 83.81 | 0.761 / 0.791 (`0.000`) | **0.746 / 0.845 (`0.057`)** | **VIOLATED** |
| `amsterdam` | `panel_painting` | 16.58 | 16.77 | 0.969 / 0.601 (`0.000`) | **0.931 / 0.692 (`0.000`)** | PASS |
| `amsterdam` | `wooden_sculpture` | 18.01 | 17.98 | 1.023 / 0.798 (`0.000`) | **0.981 / 0.799 (`0.000`)** | PASS |
| `amsterdam` | `paper` | 16.58 | 16.77 | 0.963 / — (`0.000`) | **0.915 / — (`0.000`)** | PASS |
| `amsterdam` | `mixed_organic` | 18.01 | 17.98 | 0.993 / 0.798 (`0.000`) | **0.939 / 0.799 (`0.000`)** | PASS |
| `chicago` | `panel_painting` | 28.77 | 28.11 | 1.014 / 0.796 (`0.000`) | **0.997 / 0.874 (`0.092`)** | **VIOLATED** |
| `chicago` | `wooden_sculpture` | 34.73 | 34.55 | 1.067 / 0.791 (`0.000`) | **1.040 / 0.841 (`0.052`)** | **VIOLATED** |
| `chicago` | `paper` | 28.51 | 27.90 | 0.927 / — (`0.000`) | **0.899 / — (`0.000`)** | PASS |
| `chicago` | `mixed_organic` | 34.73 | 34.55 | 0.968 / 0.791 (`0.000`) | **0.938 / 0.841 (`0.052`)** | **VIOLATED** |
| `golden` | `panel_painting` | 26.24 | 27.94 | 1.521 / 0.767 (`0.000`) | **1.599 / 0.891 (`0.113`)** | **VIOLATED** |
| `golden` | `wooden_sculpture` | 34.82 | 38.08 | 1.395 / 0.740 (`0.000`) | **1.441 / 0.906 (`0.133`)** | **VIOLATED** |
| `golden` | `paper` | 25.68 | 27.19 | 1.476 / — (`0.000`) | **1.557 / — (`0.000`)** | PASS |
| `golden` | `mixed_organic` | 34.82 | 38.08 | 1.290 / 0.740 (`0.000`) | **1.333 / 0.906 (`0.133`)** | **VIOLATED** |

- **Verbatim Transfer Tally**: **`13 / 24`** combinations remain compliant (`viol_B <= 0.001`); **`11 / 24`** exhibit cross-year exceedance on the warmer/drier recent-decade TMYx files.

### 1.3 Extra Calibration Safety Margin Required for Cross-Year Zero Violation & Minimum Energy Cost

| Climate | Profile | S4.1 `viol_B` (New) | First Safe Tier (Old / New Penalty) | **Min-Cost Safe Tier (All Safe Tiers)** | Extra Margin `(ΔSR / ΔLM)` | **Min Old-Year Penalty (Upper Bound)** | **Min New-Year Penalty** |
|---|---|---:|---|---|---|---:|---:|
| `chicago` | `mixed_organic` | `0.052` | `M1_p05` (`+15.0%` / `+16.6%`) | **`M2_p10`** (`SR <= 0.70, LM >= 0.80`) | `-0.10 SR / +0.05 LM` | **`+15.0%`** (39.9) | **`+17.0%`** (40.4) |
| `chicago` | `panel_painting` | `0.092` | `M5_p28` (`+9.4%` / `+11.6%`) | **`M5_p28`** (`SR <= 0.52, LM >= 0.88`) | `-0.28 SR / +0.13 LM` | **`+9.4%`** (31.5) | **`+11.6%`** (31.4) |
| `chicago` | `wooden_sculpture` | `0.052` | `M1_p05` (`+15.0%` / `+16.6%`) | **`M2_p10`** (`SR <= 0.70, LM >= 0.80`) | `-0.10 SR / +0.05 LM` | **`+15.0%`** (39.9) | **`+17.0%`** (40.4) |
| `golden` | `mixed_organic` | `0.133` | `M1_p05` (`+8.6%` / `+9.0%`) | **`M1_p05`** (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+8.6%`** (37.8) | **`+9.0%`** (41.5) |
| `golden` | `panel_painting` | `0.113` | `M3_p15` (`+5.9%` / `+6.8%`) | **`M3_p15`** (`SR <= 0.65, LM >= 0.83`) | `-0.15 SR / +0.08 LM` | **`+5.9%`** (27.8) | **`+6.8%`** (29.8) |
| `golden` | `wooden_sculpture` | `0.133` | `M1_p05` (`+8.6%` / `+9.0%`) | **`M1_p05`** (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+8.6%`** (37.8) | **`+9.0%`** (41.5) |
| `guangzhou` | `panel_painting` | `0.220` | > `M6_p35` (residual `0.109`) | > `M6_p35` (residual `0.109`) | `>-0.35 SR / +0.15 LM` | `+25.6%` | `+24.8%` |
| `singapore` | `panel_painting` | `0.000` | `M0_nom` (`+0.0%` / `+0.0%`) | **`M0_nom`** (`SR <= 0.80, LM >= 0.75`) | `-0.00 SR / +0.00 LM` | **`+0.0%`** (132.5) | **`+0.0%`** (133.7) |
| `tampa` | `mixed_organic` | `0.057` | `M1_p05` (`+2.3%` / `+1.9%`) | **`M1_p05`** (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+2.3%`** (85.5) | **`+1.9%`** (85.4) |
| `tampa` | `panel_painting` | `0.012` | `M1_p05` (`+5.1%` / `+5.3%`) | **`M1_p05`** (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+5.1%`** (90.4) | **`+5.3%`** (91.2) |
| `tampa` | `paper` | `0.012` | `M1_p05` (`+0.8%` / `+0.9%`) | **`M1_p05`** (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+0.8%`** (93.7) | **`+0.9%`** (94.7) |
| `tampa` | `wooden_sculpture` | `0.154` | `M1_p05` (`+8.4%` / `+8.4%`) | **`M2_p10`** (`SR <= 0.70, LM >= 0.80`) | `-0.10 SR / +0.05 LM` | **`+1.2%`** (85.8) | **`+0.7%`** (85.3) |

- **Methodological Caveat 1 (Path-Dependent Upper Bound)**: Each tier `M1..M6` re-runs the discrete Layer A band search (with an extra `-0.18` Layer A pre-margin on fast-response wood) followed by one-way Layer B M3 tightening (which never widens after compliance is reached). Consequently, EUI penalties can be non-monotonic across tiers (e.g., `tampa/wooden_sculpture`: `M1_p05` `+8.4%` vs `M2_p10` **`+1.2%`**; `chicago/wooden_sculpture` & `mixed_organic`: `M1_p05` `+15.03%` vs `M2_p10` `+15.00%`). Table 1.3 therefore reports **both** the first safe tier and the **minimum-cost safe tier across all safe tiers**; even the minimum remains a **path-dependent upper bound** on the true minimum energy cost (lack of post-compliance Layer B widening is noted as a limitation).
- **Methodological Caveat 2 (Post-Hoc Margin Selection)**: Every candidate envelope in `M1..M6` is calibrated strictly on the historical old year with zero peeking at the new TMYx year. However, selecting which tier `(SR_cal, LM_cal)` achieves cross-year compliance is **post-hoc** (chosen after observing TMYx Layer B outcomes, not prospectively validated on a third unseen climate period).

### 1.4 Diagnostic of Guangzhou `panel_painting` Residual Cross-Year Exceedance (`M0_nom` & `M6_p35`)

| Tier | Worst Zone | Peak Time (Month-Day Hr) | Peak `MaxSR_B` (Signed) | `RH_surf / RH_bulk` (%) | Air `RH_B` vs Setpoint Band `[lo, hi]` | 72 h Window Air `RH_B` `[min, max]` | Hours Out-of-Band (Annual / 72 h Below / Above) |
|---|---|---|---:|---:|---|---|---|
| `M0_nom` | `SPACE5-1` | `M01-D09 11:00` (h=203) | **`0.976`** (`-0.976`) | `25.9% / 44.5%` | `23.5%` vs `[15.0%, 68.5%]` (T=20.5 C) | `[17.1%, 37.3%]` (T_out min=7.0 C, RH_out min=15%) | `0.00%` / `0.0%` / `0.0%` |
| `M6_p35` | `SPACE5-1` | `M01-D09 14:00` (h=206) | **`0.887`** (`-0.887`) | `26.6% / 43.7%` | `25.3%` vs `[15.0%, 60.5%]` (T=20.5 C) | `[17.1%, 41.4%]` (T_out min=7.0 C, RH_out min=15%) | `0.00%` / `0.0%` / `0.0%` |
- **Physical Cause of Unresponsive Residual**: In both `M0_nom` (`[15.0%, 68.5%]`) and `M6_p35` (`[15.0%, 60.5%]`), the historical Guangzhou CSWD year (`1971–2003`) lacked severe winter dry cold fronts, so tightening `SR_cal` from `0.80` down to `0.45` only lowered `rh_hi` while leaving the lower limit inactive at `rh_lo = 15.0%` across all four seasons. On the newer TMYx (`2007–2021`), an intense dry cold front on Jan 9 (`T_out = 7.0 °C, RH_out = 15.4%`) drives indoor RH down to `17.1%` while EnergyPlus remains `100.0%` inside the setpoint band (`0.00%` out-of-band hours), creating `-0.887` tensile drying strain across all 5 zones (`0.847–0.887`, worst in `SPACE5-1`). Thus tightening upper-bound calibration margins on a humid historical year cannot guard against an unprecedented dry-front lower excursion without an explicit lower RH floor or adaptive feedback.

## 2. Fast-Response Layer A Margin Grid (`wooden_sculpture`, PR #22)

| Climate | `(MaxSR_A, LM_A)` | `F6` EUI_A / EUI_B (`MaxSR_B`, `viol_B`) | `F4` EUI_A / EUI_B (`MaxSR_B`, `viol_B`) | `F4 vs F6` (A / B) |
|---|---|---:|---:|---:|
| `tampa` | `(0.45, 0.76)` | 94.0 / 86.2 (`0.43`, `0.000`) | 93.9 / 86.2 (`0.43`, `0.000`) | `+0.1%` / **`+0.0%`** |
| `tampa` | `(0.45, 0.78)` | 98.2 / 86.8 (`0.42`, `0.000`) | 96.7 / 86.3 (`0.42`, `0.000`) | `+1.5%` / **`+0.5%`** |
| `tampa` | `(0.60, 0.76)` | 94.0 / 83.7 (`0.57`, `0.000`) | 91.2 / 82.7 (`0.57`, `0.000`) | `+3.0%` / **`+1.3%`** |
| `tampa` | `(0.60, 0.78)` | 95.5 / 90.7 (`0.59`, `0.000`) | 95.3 / 90.6 (`0.59`, `0.000`) | `+0.2%` / **`+0.1%`** |
| `tampa` | `(0.75, 0.76)` | 90.9 / 85.3 (`0.76`, `0.000`) | 81.1 / 78.7 (`0.84`, `0.047`) | `+10.7%` / **`+7.7%`** |
| `tampa` | `(0.75, 0.78)` | 95.7 / 85.5 (`0.71`, `0.000`) | 72.8 / 73.9 (`0.94`, `0.176`) | `+23.9%` / **`+13.6%`** |
| `singapore` | `(0.45, 0.76)` | 145.2 / 130.3 (`0.16`, `0.000`) | 136.1 / 124.1 (`0.33`, `0.000`) | `+6.2%` / **`+4.8%`** |
| `singapore` | `(0.45, 0.78)` | 146.8 / 134.5 (`0.16`, `0.000`) | 126.5 / 118.8 (`0.48`, `0.000`) | `+13.9%` / **`+11.7%`** |
| `singapore` | `(0.60, 0.76)` | 143.2 / 133.8 (`0.21`, `0.000`) | 122.0 / 115.1 (`0.51`, `0.000`) | `+14.9%` / **`+13.9%`** |
| `singapore` | `(0.60, 0.78)` | 146.7 / 135.5 (`0.20`, `0.000`) | 125.7 / 118.6 (`0.51`, `0.000`) | `+14.3%` / **`+12.5%`** |
| `singapore` | `(0.75, 0.76)` | 143.4 / 133.8 (`0.24`, `0.000`) | 121.4 / 114.5 (`0.45`, `0.000`) | `+15.3%` / **`+14.4%`** |
| `singapore` | `(0.75, 0.78)` | 146.7 / 135.5 (`0.20`, `0.000`) | 124.7 / 118.1 (`0.53`, `0.000`) | `+15.0%` / **`+12.8%`** |
| `amsterdam` | `(0.45, 0.76)` | 25.9 / 23.4 (`0.50`, `0.000`) | 25.8 / 23.3 (`0.50`, `0.000`) | `+0.4%` / **`+0.2%`** |
| `amsterdam` | `(0.45, 0.78)` | 26.3 / 20.1 (`0.50`, `0.000`) | 25.1 / 26.1 (`0.93`, `0.156`) | `+4.6%` / **`-29.5%`** |
| `amsterdam` | `(0.60, 0.76)` | 21.7 / 18.6 (`0.86`, `0.072`) | 21.4 / 21.0 (`1.29`, `0.608`) | `+1.3%` / **`-12.5%`** |
| `amsterdam` | `(0.60, 0.78)` | 21.7 / 18.6 (`0.86`, `0.072`) | 21.4 / 21.0 (`1.29`, `0.608`) | `+1.3%` / **`-12.5%`** |
| `amsterdam` | `(0.75, 0.76)` | 19.8 / 17.3 (`1.01`, `0.261`) | 18.5 / 17.6 (`1.25`, `0.558`) | `+6.9%` / **`-1.6%`** |
| `amsterdam` | `(0.75, 0.78)` | 19.8 / 17.3 (`1.01`, `0.261`) | 18.5 / 17.6 (`1.25`, `0.558`) | `+6.9%` / **`-1.6%`** |

## 3. Moisture Buffer Capacity (`weak_buffer` to `2x`), Kinetics (`tau_b`), & Layer B `ZCM` vs `EMPD`

### 3.1 Moisture Buffer Capacity & Kinetics (`tau_b`) Sweep (Unified S3.5 Dynamic Margins + Layer B Wood Audit)

All rows below use unified S3.5 tiered dynamic margins (`for_dynamic=True`, matching Modules 4 & 5). All `wooden_sculpture` rows are verified on EnergyPlus 23.2 Layer B (`cap:*` scales EnergyPlus `ZoneCapacitanceMultiplier` to match `M_buf`; `tau_b:*` evaluates transfer compliance on nominal Layer B `ZCM` because `ZCM` has instantaneous buffering).

| Climate | Profile | Perturbation | `F0` (A) | `F2_A1` (A) | `F6` (A) | `F4` (A) | **`F4 vs F6` (A)** | Layer B `F6 / F4` (`F4 vs F6`, `MaxSR_B`, `viol_B`) |
|---|---|---|---:|---:|---:|---:|---:|---|
| `amsterdam` | `panel_painting` | `cap:0.5x` | 131.8 | 47.2 | 17.2 | 17.2 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `cap:1.0x_nom` | 132.5 | 47.4 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `cap:2.0x` | 134.0 | 48.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `cap:S1.1_weak` | 131.1 | 47.2 | 17.2 | 17.2 | **`+0.0%`** | — |
| `amsterdam` | `panel_painting` | `tau_b:0.5h` | 139.0 | 51.8 | 17.1 | 17.1 | **`+0.0%`** | — |
| `amsterdam` | `panel_painting` | `tau_b:2.0h` | 135.3 | 50.0 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `tau_b:24.0h` | 131.6 | 46.8 | 17.2 | 17.2 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `tau_b:8.0h_nom` | 132.5 | 47.4 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `wooden_sculpture` | `cap:0.5x` | 131.8 | 47.2 | 26.7 | 25.8 | **`+3.6%`** | 20.4 / 24.9 (**`-21.9%`**, SR `0.90`, `viol=0.125`, ZCM*) |
| `amsterdam` | `wooden_sculpture` | `cap:1.0x_nom` | 132.5 | 47.4 | 26.3 | 25.2 | **`+4.3%`** | 20.1 / 26.1 (**`-29.8%`**, SR `0.92`, `viol=0.156`, ZCM*) |
| `amsterdam` | `wooden_sculpture` | `cap:2.0x` | 134.0 | 48.5 | 27.6 | 26.9 | **`+2.6%`** | 20.6 / 20.4 (**`+0.7%`**, SR `0.84`, `viol=0.053`, ZCM*) |
| `amsterdam` | `wooden_sculpture` | `cap:S1.1_weak` | 131.1 | 47.2 | 26.7 | 26.4 | **`+1.1%`** | 19.6 / 19.6 (**`+0.3%`**, SR `0.59`, `viol=0.000`, ZCM*) |
| `amsterdam` | `wooden_sculpture` | `tau_b:0.5h` | 139.0 | 51.8 | 31.1 | 30.7 | **`+1.1%`** | 21.0 / 21.0 (**`+0.2%`**, SR `0.45`, `viol=0.000`, ZCM_nom) |
| `amsterdam` | `wooden_sculpture` | `tau_b:2.0h` | 135.3 | 50.0 | 30.2 | 29.9 | **`+1.2%`** | 21.9 / 21.8 (**`+0.3%`**, SR `0.71`, `viol=0.000`, ZCM_nom) |
| `amsterdam` | `wooden_sculpture` | `tau_b:24.0h` | 131.6 | 46.8 | 26.2 | 25.0 | **`+4.4%`** | 21.2 / 27.1 (**`-28.0%`**, SR `1.08`, `viol=0.347`, ZCM_nom) |
| `amsterdam` | `wooden_sculpture` | `tau_b:8.0h_nom` | 132.5 | 47.4 | 26.3 | 25.2 | **`+4.3%`** | 20.1 / 26.1 (**`-29.8%`**, SR `0.92`, `viol=0.156`, ZCM_nom) |
| `tampa` | `panel_painting` | `cap:0.5x` | 147.2 | 103.5 | 88.0 | 68.7 | **`+22.0%`** | — |
| `tampa` | `panel_painting` | `cap:1.0x_nom` | 152.0 | 104.4 | 88.5 | 69.3 | **`+21.7%`** | — |
| `tampa` | `panel_painting` | `cap:2.0x` | 160.8 | 105.7 | 89.4 | 69.5 | **`+22.2%`** | — |
| `tampa` | `panel_painting` | `cap:S1.1_weak` | 143.3 | 102.7 | 87.4 | 67.5 | **`+22.8%`** | — |
| `tampa` | `panel_painting` | `tau_b:0.5h` | 194.7 | 114.8 | 92.2 | 67.8 | **`+26.4%`** | — |
| `tampa` | `panel_painting` | `tau_b:2.0h` | 169.3 | 109.3 | 89.7 | 69.0 | **`+23.1%`** | — |
| `tampa` | `panel_painting` | `tau_b:24.0h` | 145.9 | 102.8 | 87.9 | 68.4 | **`+22.3%`** | — |
| `tampa` | `panel_painting` | `tau_b:8.0h_nom` | 152.0 | 104.4 | 88.5 | 69.3 | **`+21.7%`** | — |
| `tampa` | `paper` | `cap:0.5x` | 147.2 | 103.5 | 91.0 | 76.7 | **`+15.7%`** | — |
| `tampa` | `paper` | `cap:1.0x_nom` | 152.0 | 104.4 | 91.2 | 77.1 | **`+15.4%`** | — |
| `tampa` | `paper` | `cap:2.0x` | 160.8 | 105.7 | 92.3 | 79.5 | **`+13.9%`** | — |
| `tampa` | `paper` | `cap:S1.1_weak` | 143.3 | 102.7 | 90.4 | 76.1 | **`+15.8%`** | — |
| `tampa` | `paper` | `tau_b:0.5h` | 194.7 | 114.8 | 91.8 | 78.7 | **`+14.2%`** | — |
| `tampa` | `paper` | `tau_b:2.0h` | 169.3 | 109.3 | 91.8 | 78.9 | **`+14.1%`** | — |
| `tampa` | `paper` | `tau_b:24.0h` | 145.9 | 102.8 | 90.9 | 76.7 | **`+15.6%`** | — |
| `tampa` | `paper` | `tau_b:8.0h_nom` | 152.0 | 104.4 | 91.2 | 77.3 | **`+15.2%`** | — |
| `tampa` | `wooden_sculpture` | `cap:0.5x` | 147.2 | 103.5 | 96.4 | 96.1 | **`+0.3%`** | 86.8 / 86.7 (**`+0.1%`**, SR `0.43`, `viol=0.000`, ZCM*) |
| `tampa` | `wooden_sculpture` | `cap:1.0x_nom` | 152.0 | 104.4 | 98.2 | 96.7 | **`+1.5%`** | 86.8 / 86.3 (**`+0.5%`**, SR `0.42`, `viol=0.000`, ZCM*) |
| `tampa` | `wooden_sculpture` | `cap:2.0x` | 160.8 | 105.7 | 102.2 | 101.1 | **`+1.1%`** | 86.5 / 86.3 (**`+0.3%`**, SR `0.42`, `viol=0.000`, ZCM*) |
| `tampa` | `wooden_sculpture` | `cap:S1.1_weak` | 143.3 | 102.7 | 95.0 | 94.6 | **`+0.5%`** | 86.0 / 85.9 (**`+0.2%`**, SR `0.53`, `viol=0.000`, ZCM*) |
| `tampa` | `wooden_sculpture` | `tau_b:0.5h` | 194.7 | 114.8 | 107.9 | 105.4 | **`+2.3%`** | 89.5 / 89.0 (**`+0.6%`**, SR `0.42`, `viol=0.000`, ZCM_nom) |
| `tampa` | `wooden_sculpture` | `tau_b:2.0h` | 169.3 | 109.3 | 103.5 | 102.2 | **`+1.3%`** | 87.7 / 87.4 (**`+0.3%`**, SR `0.42`, `viol=0.000`, ZCM_nom) |
| `tampa` | `wooden_sculpture` | `tau_b:24.0h` | 145.9 | 102.8 | 95.8 | 95.5 | **`+0.3%`** | 86.7 / 86.6 (**`+0.1%`**, SR `0.42`, `viol=0.000`, ZCM_nom) |
| `tampa` | `wooden_sculpture` | `tau_b:8.0h_nom` | 152.0 | 104.4 | 98.2 | 96.7 | **`+1.5%`** | 86.8 / 86.3 (**`+0.5%`**, SR `0.42`, `viol=0.000`, ZCM_nom) |

### 3.2 EnergyPlus 23.2 Layer B `ZCM` vs `EMPD` Comparison

| Climate | Profile | `ZCM`: `F6_M3` / `F4` (`F4 vs F6`) | `ZCM`: `MaxSR_B` (`F6`/`F4`, `viol_F4`) | `EMPD`: `F6_M3` / `F4` (`F4 vs F6`) | `EMPD`: `MaxSR_B` (`F6`/`F4`, `viol_F4`) |
|---|---|---:|---|---:|---|
| `amsterdam` | `panel_painting` | 16.6 / 17.1 (**`-3.1%`**) | 0.60/0.60 (`0.000`) | 16.9 / 17.4 (**`-3.3%`**) | 0.50/0.50 (`0.000`) |
| `amsterdam` | `paper` | 16.6 / 17.1 (**`-3.1%`**) | — (`0.000`) | 16.9 / 17.4 (**`-3.3%`**) | — (`0.000`) |
| `amsterdam` | `wooden_sculpture` | 18.0 / 25.1 (**`-39.2%`**) | 0.80/0.97 (`0.215`) | 18.0 / 22.6 (**`-25.2%`**) | 0.81/0.93 (`0.157`) |
| `tampa` | `panel_painting` | 86.0 / 69.3 (**`+19.4%`**) | 0.56/0.49 (`0.000`) | 86.2 / 71.7 (**`+16.9%`**) | 0.53/0.43 (`0.000`) |
| `tampa` | `paper` | 92.9 / 78.5 (**`+15.6%`**) | — (`0.000`) | 93.0 / 80.1 (**`+13.9%`**) | — (`0.020`) |
| `tampa` | `wooden_sculpture` | 84.7 / 86.4 (**`-2.0%`**) | 0.78/0.42 (`0.000`) | 84.9 / 86.6 (**`-2.1%`**) | 0.78/0.44 (`0.000`) |

## 4. Mechanism Test (PR #22): Infiltration vs Envelope U-Value+SHGC (`Modern -> Retrofitted -> Historic`)

### 4.1 Single-Factor Layer B (EnergyPlus 23.2) & Layer A Sweeps

In `u_value:*` runs, `build_museum_epjson` modifies EnergyPlus `WALL-1` and `ROOF-1` insulation resistance to match the exact target `U_wall` and `U_roof` while keeping `modern` structural layers (`WD01/PW03/GP01`, `RG01/BR01/WD01`), `modern` thermal mass (`1.0x`), `modern` moisture buffer (`1.0x`), and `ACH = 0.22` fixed, alongside glazing `U_window` and `SHGC`. Note: `u_ground_w_m2_k` is only used in Layer A ROM; EnergyPlus `FLOOR-SLAB-1` is unchanged across all three tiers (`Site:GroundTemperature:BuildingSurface`).

| Climate | Profile | Factor / Level | `ACH` | Realized E+ `U_wall / U_roof / U_win (SHGC)` | `F6` EUI_B | `F4` EUI_B (`viol_B`) | **`F4 vs F6` (Layer B)** | `F4 vs F6` (Layer A) |
|---|---|---|---:|---|---:|---:|---:|---:|
| `tampa` | `panel_painting` | `infiltration:ach_0.11` | 0.11 | `0.382 / 0.269 / 2.72 (0.68)` | 80.5 | 63.8 (`0.000`) | **`+20.7%`** | `+23.6%` |
| `tampa` | `panel_painting` | `infiltration:ach_0.22_mod` | 0.22 | `0.382 / 0.269 / 2.72 (0.68)` | 87.7 | 69.8 (`0.000`) | **`+20.4%`** | `+21.5%` |
| `tampa` | `panel_painting` | `infiltration:ach_0.45_ret` | 0.45 | `0.382 / 0.269 / 2.72 (0.68)` | 98.6 | 81.0 (`0.000`) | **`+17.9%`** | `+19.9%` |
| `tampa` | `panel_painting` | `infiltration:ach_1.00_his` | 1.00 | `0.382 / 0.269 / 2.72 (0.68)` | 121.0 | 107.7 (`0.000`) | **`+10.9%`** | `+16.4%` |
| `tampa` | `panel_painting` | `u_value:u_modern` | 0.22 | `0.382 / 0.269 / 2.72 (0.68)` | 87.7 | 69.6 (`0.000`) | **`+20.7%`** | `+21.7%` |
| `tampa` | `panel_painting` | `u_value:u_retrofitted` | 0.22 | `0.850 / 0.550 / 2.10 (0.55)` | 91.3 | 75.8 (`0.000`) | **`+16.9%`** | `+24.9%` |
| `tampa` | `panel_painting` | `u_value:u_historic` | 0.22 | `1.800 / 1.350 / 5.20 (0.76)` | 105.8 | 88.3 (`0.000`) | **`+16.5%`** | `+31.0%` |
| `tampa` | `paper` | `infiltration:ach_0.11` | 0.11 | `0.382 / 0.269 / 2.72 (0.68)` | 84.4 | 71.6 (`0.000`) | **`+15.1%`** | `+16.0%` |
| `tampa` | `paper` | `infiltration:ach_0.22_mod` | 0.22 | `0.382 / 0.269 / 2.72 (0.68)` | 89.5 | 76.9 (`0.000`) | **`+14.1%`** | `+15.6%` |
| `tampa` | `paper` | `infiltration:ach_0.45_ret` | 0.45 | `0.382 / 0.269 / 2.72 (0.68)` | 100.7 | 88.7 (`0.000`) | **`+11.9%`** | `+13.3%` |
| `tampa` | `paper` | `infiltration:ach_1.00_his` | 1.00 | `0.382 / 0.269 / 2.72 (0.68)` | 124.2 | 114.6 (`0.000`) | **`+7.7%`** | `+10.7%` |
| `tampa` | `paper` | `u_value:u_modern` | 0.22 | `0.382 / 0.269 / 2.72 (0.68)` | 89.5 | 77.0 (`0.000`) | **`+13.9%`** | `+15.4%` |
| `tampa` | `paper` | `u_value:u_retrofitted` | 0.22 | `0.850 / 0.550 / 2.10 (0.55)` | 94.3 | 82.7 (`0.000`) | **`+12.3%`** | `+18.5%` |
| `tampa` | `paper` | `u_value:u_historic` | 0.22 | `1.800 / 1.350 / 5.20 (0.76)` | 108.6 | 94.6 (`0.000`) | **`+12.9%`** | `+24.3%` |
| `guangzhou` | `panel_painting` | `infiltration:ach_0.11` | 0.11 | `0.382 / 0.269 / 2.72 (0.68)` | 73.3 | 58.8 (`0.000`) | **`+19.8%`** | `+23.4%` |
| `guangzhou` | `panel_painting` | `infiltration:ach_0.22_mod` | 0.22 | `0.382 / 0.269 / 2.72 (0.68)` | 81.0 | 64.7 (`0.000`) | **`+20.1%`** | `+21.3%` |
| `guangzhou` | `panel_painting` | `infiltration:ach_0.45_ret` | 0.45 | `0.382 / 0.269 / 2.72 (0.68)` | 92.4 | 77.5 (`0.000`) | **`+16.2%`** | `+17.8%` |
| `guangzhou` | `panel_painting` | `infiltration:ach_1.00_his` | 1.00 | `0.382 / 0.269 / 2.72 (0.68)` | 117.9 | 105.0 (`0.000`) | **`+10.9%`** | `+13.8%` |
| `guangzhou` | `panel_painting` | `u_value:u_modern` | 0.22 | `0.382 / 0.269 / 2.72 (0.68)` | 81.0 | 64.6 (`0.000`) | **`+20.2%`** | `+21.4%` |
| `guangzhou` | `panel_painting` | `u_value:u_retrofitted` | 0.22 | `0.850 / 0.550 / 2.10 (0.55)` | 85.4 | 70.6 (`0.000`) | **`+17.3%`** | `+23.7%` |
| `guangzhou` | `panel_painting` | `u_value:u_historic` | 0.22 | `1.800 / 1.350 / 5.20 (0.76)` | 97.2 | 80.6 (`0.000`) | **`+17.0%`** | `+29.4%` |
| `guangzhou` | `paper` | `infiltration:ach_0.11` | 0.11 | `0.382 / 0.269 / 2.72 (0.68)` | 85.5 | 68.6 (`0.000`) | **`+19.7%`** | `+19.4%` |
| `guangzhou` | `paper` | `infiltration:ach_0.22_mod` | 0.22 | `0.382 / 0.269 / 2.72 (0.68)` | 84.2 | 71.9 (`0.000`) | **`+14.6%`** | `+16.0%` |
| `guangzhou` | `paper` | `infiltration:ach_0.45_ret` | 0.45 | `0.382 / 0.269 / 2.72 (0.68)` | 98.4 | 85.8 (`0.000`) | **`+12.8%`** | `+12.7%` |
| `guangzhou` | `paper` | `infiltration:ach_1.00_his` | 1.00 | `0.382 / 0.269 / 2.72 (0.68)` | 122.2 | 112.8 (`0.000`) | **`+7.7%`** | `+9.4%` |
| `guangzhou` | `paper` | `u_value:u_modern` | 0.22 | `0.382 / 0.269 / 2.72 (0.68)` | 84.2 | 72.1 (`0.000`) | **`+14.3%`** | `+15.7%` |
| `guangzhou` | `paper` | `u_value:u_retrofitted` | 0.22 | `0.850 / 0.550 / 2.10 (0.55)` | 89.2 | 76.7 (`0.000`) | **`+14.0%`** | `+18.3%` |
| `guangzhou` | `paper` | `u_value:u_historic` | 0.22 | `1.800 / 1.350 / 5.20 (0.76)` | 108.7 | 92.5 (`0.000`) | **`+14.9%`** | `+22.9%` |

### 4.2 Decomposition Against S4.1 Actual Tier-Level Layer B Dynamic-Gain Shifts (`modern -> retrofitted / historic`)

| Climate | Profile | Transition | S4.1 Tier Shift (B) | `Δ Infil Only` (from `0.22 ACH`) | `Δ U+SHGC Only` (from `u_modern`) | Sum (`ΔInfil + ΔU`) | Unseparated Residual (`S4.1 - Sum`) |
|---|---|---|---:|---:|---:|---:|---:|
| `tampa` | `panel_painting` | `modern->retrofitted` | **`+1.04 pp`** (`+19.4% -> +20.4%`) | `-2.56 pp` | `-3.75 pp` | `-6.31 pp` | `+7.35 pp` |
| `tampa` | `panel_painting` | `modern->historic` | **`-5.12 pp`** (`+19.4% -> +14.3%`) | `-9.51 pp` | `-4.19 pp` | `-13.70 pp` | `+8.59 pp` |
| `tampa` | `paper` | `modern->retrofitted` | **`-2.21 pp`** (`+15.6% -> +13.4%`) | `-2.17 pp` | `-1.61 pp` | `-3.78 pp` | `+1.57 pp` |
| `tampa` | `paper` | `modern->historic` | **`-3.38 pp`** (`+15.6% -> +12.2%`) | `-6.35 pp` | `-1.07 pp` | `-7.43 pp` | `+4.05 pp` |
| `guangzhou` | `panel_painting` | `modern->retrofitted` | **`-4.49 pp`** (`+20.1% -> +15.7%`) | `-3.92 pp` | `-2.87 pp` | `-6.79 pp` | `+2.29 pp` |
| `guangzhou` | `panel_painting` | `modern->historic` | **`-11.43 pp`** (`+20.1% -> +8.7%`) | `-9.15 pp` | `-3.17 pp` | `-12.32 pp` | `+0.89 pp` |
| `guangzhou` | `paper` | `modern->retrofitted` | **`-4.50 pp`** (`+18.1% -> +13.6%`) | `-1.81 pp` | `-0.31 pp` | `-2.12 pp` | `-2.38 pp` |
| `guangzhou` | `paper` | `modern->historic` | **`-9.94 pp`** (`+18.1% -> +8.1%`) | `-6.92 pp` | `+0.54 pp` | `-6.38 pp` | `-3.56 pp` |

- **Unseparated Factors in Residual**: The residual (`S4.1 Tier Shift - (ΔInfil + ΔU)`) aggregates differences between `modern`, `retrofitted`, and `historic` that were intentionally held constant in the single-factor runs: opaque thermal mass (`1.0x -> 1.8x -> 3.0x`), moisture buffer capacity (`1.0x -> 1.52x -> 2.32x`), interzone doorway air exchange (`0.35 -> 0.45 -> 0.60 ACH`), HVAC COP/efficiency (`3.2 -> 2.9 -> 2.6`), S4.1 converged F4 vs sensitivity `_run_f4_fast`, and nonlinear factor interactions.
- **Infiltration Baseline Anchor Note**: All shifts in Table 4.2 are anchored to `modern (ACH = 0.22)`. Tightening infiltration further to `0.11 ACH` (`0.5x modern`) is reported separately in Table 4.1 (note that on `guangzhou/paper`, coarse-step F6 band search yielded slightly higher `F6` EUI_B at `0.11 ACH` [`85.5`] than at `0.22 ACH` [`84.2`], inflating the apparent `0.11 -> 1.00` span relative to `0.22 -> 1.00`).

## 5. Sec 5.7 One-at-a-Time Sensitivity: Object Time Constant `τ`, Damage Thresholds `±20%`, & Internal Loads

| Climate | Profile | Parameter / Level | `F0` (A) | `F6` (A) | `F4` (A) | **`F4 vs F6` (A)** | Layer B `F6 / F4` (`F4 vs F6`, `viol_B`) |
|---|---|---|---:|---:|---:|---:|---|
| `amsterdam` | `panel_painting` | `internal_loads:0.5x` | 141.9 | 17.6 | 17.6 | **`+0.0%`** | — |
| `amsterdam` | `panel_painting` | `internal_loads:1.0x_nom` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `internal_loads:2.0x` | 134.5 | 30.6 | 30.5 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `tau:0.5x` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `tau:1.0x_nom` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `tau:2.0x` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `threshold:looser_20pct` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `threshold:nominal` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `panel_painting` | `threshold:stricter_20pct` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `paper` | `internal_loads:0.5x` | 141.9 | 17.6 | 17.6 | **`+0.0%`** | — |
| `amsterdam` | `paper` | `internal_loads:1.0x_nom` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `paper` | `internal_loads:2.0x` | 134.5 | 30.6 | 30.5 | **`+0.1%`** | — |
| `amsterdam` | `paper` | `threshold:looser_20pct` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `paper` | `threshold:nominal` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `paper` | `threshold:stricter_20pct` | 132.5 | 17.1 | 17.1 | **`+0.1%`** | — |
| `amsterdam` | `wooden_sculpture` | `tau:0.5x` | 132.5 | 27.3 | 27.3 | **`+0.0%`** | 20.5 / 20.5 (**`+0.0%`**, `0.000`) |
| `amsterdam` | `wooden_sculpture` | `tau:1.0x_nom` | 132.5 | 26.3 | 25.1 | **`+4.7%`** | 20.1 / 26.0 (**`-29.1%`**, `0.154`) |
| `amsterdam` | `wooden_sculpture` | `tau:2.0x` | 132.5 | 26.1 | 23.2 | **`+11.3%`** | 20.6 / 25.7 (**`-25.1%`**, `0.052`) |
| `tampa` | `panel_painting` | `internal_loads:0.5x` | 146.2 | 75.5 | 56.2 | **`+25.6%`** | — |
| `tampa` | `panel_painting` | `internal_loads:1.0x_nom` | 152.0 | 88.5 | 69.3 | **`+21.7%`** | — |
| `tampa` | `panel_painting` | `internal_loads:2.0x` | 174.3 | 118.9 | 99.3 | **`+16.5%`** | — |
| `tampa` | `panel_painting` | `tau:0.5x` | 152.0 | 88.6 | 69.2 | **`+21.9%`** | 87.2 / 69.5 (**`+20.3%`**, `0.000`) |
| `tampa` | `panel_painting` | `tau:1.0x_nom` | 152.0 | 88.5 | 69.5 | **`+21.5%`** | 87.7 / 69.8 (**`+20.4%`**, `0.000`) |
| `tampa` | `panel_painting` | `tau:2.0x` | 152.0 | 88.1 | 69.3 | **`+21.3%`** | 86.8 / 69.8 (**`+19.6%`**, `0.000`) |
| `tampa` | `panel_painting` | `threshold:looser_20pct` | 152.0 | 68.0 | 53.7 | **`+21.1%`** | 66.0 / 53.6 (**`+18.8%`**, `0.000`) |
| `tampa` | `panel_painting` | `threshold:nominal` | 152.0 | 88.5 | 69.5 | **`+21.5%`** | 87.7 / 69.8 (**`+20.4%`**, `0.000`) |
| `tampa` | `panel_painting` | `threshold:stricter_20pct` | 152.0 | 111.9 | 88.5 | **`+21.0%`** | 106.3 / 89.4 (**`+15.9%`**, `0.000`) |
| `tampa` | `paper` | `internal_loads:0.5x` | 146.2 | 77.3 | 63.5 | **`+17.9%`** | — |
| `tampa` | `paper` | `internal_loads:1.0x_nom` | 152.0 | 91.2 | 77.1 | **`+15.4%`** | — |
| `tampa` | `paper` | `internal_loads:2.0x` | 174.3 | 123.1 | 111.4 | **`+9.6%`** | — |
| `tampa` | `paper` | `threshold:looser_20pct` | 152.0 | 72.5 | 61.2 | **`+15.6%`** | 74.4 / 61.5 (**`+17.3%`**, `0.000`) |
| `tampa` | `paper` | `threshold:nominal` | 152.0 | 91.2 | 77.0 | **`+15.6%`** | 89.5 / 76.9 (**`+14.1%`**, `0.000`) |
| `tampa` | `paper` | `threshold:stricter_20pct` | 152.0 | 110.5 | 93.2 | **`+15.6%`** | 108.5 / 94.1 (**`+13.3%`**, `0.000`) |
| `tampa` | `wooden_sculpture` | `tau:0.5x` | 152.0 | 98.6 | 96.6 | **`+2.0%`** | 87.0 / 86.4 (**`+0.6%`**, `0.000`) |
| `tampa` | `wooden_sculpture` | `tau:1.0x_nom` | 152.0 | 98.2 | 96.7 | **`+1.5%`** | 86.8 / 86.3 (**`+0.5%`**, `0.000`) |
| `tampa` | `wooden_sculpture` | `tau:2.0x` | 152.0 | 97.8 | 91.2 | **`+6.7%`** | 87.6 / 84.7 (**`+3.3%`**, `0.000`) |

## 6. Layer A Smoothing Parameter Audit (`smooth_beta_t`, `smooth_beta_w`, Sec 5.7)

| Case | `(beta_t, beta_w)` | `F0` | `F6_M3` | `F4` | `F5a` | Max Bias vs `(1000,1M)` | `F4 vs F6_M3` | Ranking Preserved? |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `tampa__panel_painting` | `(4, 2500)` | 151.61 | 86.03 | 68.20 | 73.64 | `3.40%` | **`+20.73%`** | Yes |
| `tampa__panel_painting` | `(10, 8000)` | 151.94 | 87.04 | 68.30 | 74.42 | `1.22%` | **`+21.52%`** | Yes |
| `tampa__panel_painting` | `(25, 25000)` | 151.97 | 87.12 | 68.36 | 74.51 | `0.72%` | **`+21.53%`** | Yes |
| `tampa__panel_painting` | `(200, 200000)` | 151.98 | 87.12 | 68.37 | 74.53 | `0.12%` | **`+21.52%`** | Yes |
| `tampa__panel_painting` | `(1000, 1000000)` | 151.98 | 87.12 | 68.37 | 74.54 | `0.00%` | **`+21.52%`** | Yes |
| `tampa__paper` | `(4, 2500)` | 151.61 | 94.04 | 77.81 | 79.36 | `3.40%` | **`+17.26%`** | Yes |
| `tampa__paper` | `(10, 8000)` | 151.94 | 94.80 | 77.83 | 79.95 | `1.22%` | **`+17.90%`** | Yes |
| `tampa__paper` | `(25, 25000)` | 151.97 | 95.00 | 77.87 | 80.05 | `0.72%` | **`+18.04%`** | Yes |
| `tampa__paper` | `(200, 200000)` | 151.98 | 95.07 | 77.88 | 80.09 | `0.12%` | **`+18.08%`** | Yes |
| `tampa__paper` | `(1000, 1000000)` | 151.98 | 95.07 | 77.88 | 80.09 | `0.00%` | **`+18.08%`** | Yes |
| `amsterdam__panel_painting` | `(4, 2500)` | 132.22 | 17.11 | 17.13 | — | `3.01%` | **`-0.07%`** | SHIFT (['F6_M3', 'F4', 'F2_Bizot_ATL', 'F2_A1_ATL', 'F3_A1', 'F0']) |
| `amsterdam__panel_painting` | `(10, 8000)` | 132.50 | 17.12 | 17.11 | — | `1.62%` | **`+0.02%`** | Yes |
| `amsterdam__panel_painting` | `(25, 25000)` | 132.52 | 17.14 | 17.12 | — | `0.62%` | **`+0.08%`** | Yes |
| `amsterdam__panel_painting` | `(200, 200000)` | 132.52 | 17.15 | 17.13 | — | `0.09%` | **`+0.12%`** | Yes |
| `amsterdam__panel_painting` | `(1000, 1000000)` | 132.52 | 17.15 | 17.13 | — | `0.00%` | **`+0.13%`** | Yes |

## 7. Main-Conclusion Invariance & Conclusion-Reversal Audit

- **Invariance of Core Route A Conclusions (`F4 < F6 < F0`, hot-humid `panel_painting`/`paper` dynamic gain `>= 5%`, temperate `~0%`)**:
  - **Object time constant `τ` (`0.5×–2.0×`)**: Tampa `panel_painting` Layer B gain stays **`+19.6%` to `+20.4%`** (`viol_B = 0.000`); Amsterdam stays `~+0.1%`. On fast `wooden_sculpture`, doubling `τ` (`2×`) unlocks `+3.3%` Layer B gain (vs `+0.5%` nominal).
  - **Damage thresholds (`±20%`)**: Tampa Layer B dynamic gain stays **`+15.9%` to `+20.4%`** (`panel_painting`) and **`+13.3%` to `+17.3%`** (`paper`), all `viol_B = 0.000`; Amsterdam stays `~+0.1%`.
  - **Moisture buffer capacity (`S1.1 weak_buffer` to `2×`) & kinetics (`tau_b = 0.5–24 h`, Layer B `ZCM` vs `EMPD`)**: Under unified S3.5 thresholds, Tampa Layer A gains stay **`+21.7%` to `+26.4%`** (`panel_painting`, S1.1 weak `+22.8%`) and **`+13.9%` to `+15.8%`** (`paper`, S1.1 weak `+15.8%`). Switching Layer B from `ZCM` to `EMPD` preserves hot-humid dynamic gains (`+16.9%` vs `+19.4%` on `panel_painting`, `viol_B = 0.000`; `+13.9%` vs `+15.6%` on `paper`, minor `viol_B = 0.020` on ZCM-trained `F4`). On `wooden_sculpture` under S3.5 dynamic margins (`MaxSR_A <= 0.45`), Layer B audits confirm Tampa achieves `8/8` zero-violation compliance with small Layer B dynamic gains (`+0.1%` to `+0.6%`), while Amsterdam achieves `3/8` compliance—notably restoring `viol_B = 0.000` (`MaxSR_B = 0.45`) when Layer A `tau_b` is shortened toward ZCM (`0.5–2.0 h`) versus worsening to `viol_B = 0.347` (`MaxSR_B = 1.08`) at `tau_b = 24 h`, confirming the S3.5 kinetics mechanism.
  - **Internal loads (`0.5×–2.0×`)**: Ranking preserved across all cases; doubling internal loads narrows relative Tampa dynamic % gain (`+25.6% -> +16.5%` on `panel_painting`, `+17.9% -> +9.6%` on `paper`) while staying well above `5%`.
  - **Layer A smoothing (`smooth_beta_t`, `smooth_beta_w`)**: Reporting standard `(200, 200000)` matches ultra-hard `(1000, 1000000)` within **`<= 0.12%`** max EUI bias and preserves 100% of rankings; only coarse Stage-1 `(4, 2500)` produces a `0.02 kWh/m²` tie-flip on near-zero-gain Amsterdam (`17.11` vs `17.13`).
- **Key Mechanism & Caveat Findings for Paper**:
  1. **Cross-year `F6_M3` fragility across 6 climates (Module 1, PR #24)**: Verbatim transfer onto recent-decade TMYx files (same 6 WMO stations) passes **`13 / 24`** combinations and violates **`11 / 24`** (`viol_B = 0.012–0.220`). Among the 10 recoverable violating cases, post-hoc minimum-cost safe calibration margins (path-dependent upper bounds, Table 1.3) span `+0.8%` (`tampa/paper`) and `+1.2%` (`tampa/wooden_sculpture` at `M2_p10` vs `+8.4%` at first safe `M1_p05`) up to `+15.0%` (`chicago/wooden_sculpture` & `mixed_organic`), while `guangzhou/panel_painting` retains residual `viol_B = 0.109` even at `M6_p35`. Diagnostic (Sec 1.4) shows Guangzhou `M6_p35` peaks in `SPACE5-1` on `M01-D09` (`MaxSR_B = 0.887`, `RH_surf/bulk = 26.6%/43.7%`, `RH_B = 25.3%` vs band `[15.0%, 60.5%]`, `0.00%` annual out-of-band hours) because the humid old CSWD year left `rh_lo = 15.0%` uncalibrated against the newer dry cold front.
  2. **Infiltration vs Envelope U-Value+SHGC mechanism (Module 4, PR #22, EnergyPlus Layer B with updated `WALL-1`/`ROOF-1`)**: Increasing infiltration alone from `modern (0.22 ACH)` to `historic (1.00 ACH)` reduces Layer B dynamic gain by **`-9.5` to `-6.3` pp** across the 4 Tampa/Guangzhou combinations, whereas degrading wall/roof/window `U-value + SHGC` alone from `modern` to `historic` at fixed `ACH = 0.22` shifts Layer B dynamic gain by **`-4.2` to `+0.5` pp** (note: Layer A ROM shifts in the opposite positive direction `+7.2` to `+9.3` pp under higher U-values, highlighting why Layer B EnergyPlus verification with updated `WALL-1`/`ROOF-1` is essential). Against actual S4.1 `modern -> historic` tier shifts (**`-11.4` to `-3.4` pp**), the per-case breakdown is: `tampa/panel`: `S4.1 -5.1 pp`, `ΔInfil -9.5 pp`, `ΔU+SHGC -4.2 pp`, `Residual +8.6 pp`; `tampa/paper`: `S4.1 -3.4 pp`, `ΔInfil -6.3 pp`, `ΔU+SHGC -1.1 pp`, `Residual +4.0 pp`; `guangzhou/panel`: `S4.1 -11.4 pp`, `ΔInfil -9.2 pp`, `ΔU+SHGC -3.2 pp`, `Residual +0.9 pp`; `guangzhou/paper`: `S4.1 -9.9 pp`, `ΔInfil -6.9 pp`, `ΔU+SHGC +0.5 pp`, `Residual -3.6 pp`. Thus **airtightness (latent infiltration suppression)** is the largest individual driver reducing dynamic gain in leakier historic shells (`~2×–6×` larger than `U+SHGC` on `panel_painting` and `tampa/paper`), while `U+SHGC` adds a secondary reduction on 3 of 4 cases (`-1.1` to `-4.2 pp`), and unseparated `historic` factors (3× heavyweight thermal mass, 2.32× moisture buffer, interzone exchange, HVAC COP, and nonlinear interactions) generate a substantial positive offsetting residual in Tampa (`+4.0` to `+8.6 pp`).
  3. **Fast-response wood surrogate bandwidth limit (Module 2, PR #22)**: In equatorial `singapore`, all `6 / 6` `(MaxSR_A, LM_A)` points achieve `viol_B = 0.000` (`+4.8%` to `+14.4%` Layer B gain). In `tampa`, `MaxSR_A <= 0.60` stays `viol_B = 0.000` (`+0.0%` to `+1.3%`), whereas `0.75` yields `+7.7%` to `+13.6%` only by violating Layer B strain (`MaxSR_B = 0.84–0.94`). In `amsterdam`, only `(0.45, 0.76)` is compliant (`viol_B = 0.000`), while `0.60`/`0.75` reach `MaxSR_B = 1.25–1.29` (`viol_B = 0.56–0.61`).

## 8. Generated Artifacts

- `results_summary/S4.4/sensitivity_results.json`
- `results_summary/S4.4/epw_registry_s44.json`
- `results_summary/S4.4/s44_f6_cross_year_robustness.svg`
- `results_summary/S4.4/s44_infiltration_vs_uvalue_mechanism.svg`
- `results_summary/S4.4/s44_parameter_sensitivity_tornado.svg`
