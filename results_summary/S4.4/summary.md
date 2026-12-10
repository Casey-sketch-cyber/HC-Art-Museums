# Task S4.4: Comprehensive Sensitivity Analysis & 6-Climate Cross-Year F6 Robustness

- **Git Commit**: `5bdefdb` | **Primary Tier**: `modern` (`EnergyPlus 23.2` Layer B with `align_people_latent=True` + near-hard Layer A ROM).
- **Scope**: Covers ALL `docs/PLAN_ISCIENCE.md` Sec 5.7 parameters (`tau`, damage thresholds `±20%`, infiltration, moisture buffer incl. S1.1 weak lower bound, internal loads, `smooth_beta`) plus PR #22 addenda (fast-response Layer A margin grid, moisture kinetics `tau_b` & Layer B `ZCM` vs `EMPD`, infiltration vs U-value mechanism test) and PR #24 priority addendum (6-climate F6 cross-year robustness & required extra safety margin).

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

### 1.3 Extra Calibration Safety Margin Required for Cross-Year Zero Violation & Energy Cost

| Climate | Profile | S4.1 `viol_B` (New) | Min Safe Calibration Tier `(SR_cal, LM_cal)` | Extra Margin `(ΔSR / ΔLM)` | Old-Year EUI Penalty | New-Year EUI Penalty |
|---|---|---:|---|---|---:|---:|
| `chicago` | `mixed_organic` | `0.052` | `M1_p05` (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+15.0%`** (39.9) | **`+16.6%`** (40.3) |
| `chicago` | `panel_painting` | `0.092` | `M5_p28` (`SR <= 0.52, LM >= 0.88`) | `-0.28 SR / +0.13 LM` | **`+9.4%`** (31.5) | **`+11.6%`** (31.4) |
| `chicago` | `wooden_sculpture` | `0.052` | `M1_p05` (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+15.0%`** (39.9) | **`+16.6%`** (40.3) |
| `golden` | `mixed_organic` | `0.133` | `M1_p05` (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+8.6%`** (37.8) | **`+9.0%`** (41.5) |
| `golden` | `panel_painting` | `0.113` | `M3_p15` (`SR <= 0.65, LM >= 0.83`) | `-0.15 SR / +0.08 LM` | **`+5.9%`** (27.8) | **`+6.8%`** (29.8) |
| `golden` | `wooden_sculpture` | `0.133` | `M1_p05` (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+8.6%`** (37.8) | **`+9.0%`** (41.5) |
| `guangzhou` | `panel_painting` | `0.220` | > `M6_p35` (residual `0.109`) | `>-0.35 SR / +0.15 LM` | `+25.6%` | `+24.8%` |
| `singapore` | `panel_painting` | `0.000` | `M0_nom` (`SR <= 0.80, LM >= 0.75`) | `-0.00 SR / +0.00 LM` | **`+0.0%`** (132.5) | **`+0.0%`** (133.7) |
| `tampa` | `mixed_organic` | `0.057` | `M1_p05` (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+2.3%`** (85.5) | **`+1.9%`** (85.4) |
| `tampa` | `panel_painting` | `0.012` | `M1_p05` (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+5.1%`** (90.4) | **`+5.3%`** (91.2) |
| `tampa` | `paper` | `0.012` | `M1_p05` (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+0.8%`** (93.7) | **`+0.9%`** (94.7) |
| `tampa` | `wooden_sculpture` | `0.154` | `M1_p05` (`SR <= 0.75, LM >= 0.78`) | `-0.05 SR / +0.03 LM` | **`+8.4%`** (91.8) | **`+8.4%`** (91.8) |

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

### 3.1 Layer A Moisture Buffer Capacity & Kinetics (`tau_b`) Sweep

| Climate | Profile | Perturbation | `F0` | `F2_A1` | `F6` | `F4` | **`F4 vs F6` (A)** | `F4 vs F0` |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `amsterdam` | `panel_painting` | `cap:0.5x` | 131.8 | 47.2 | 17.2 | 17.2 | **`+0.1%`** | `+87.0%` |
| `amsterdam` | `panel_painting` | `cap:1.0x_nom` | 132.5 | 47.4 | 17.1 | 17.1 | **`+0.1%`** | `+87.1%` |
| `amsterdam` | `panel_painting` | `cap:2.0x` | 134.0 | 48.5 | 17.1 | 17.1 | **`+0.1%`** | `+87.3%` |
| `amsterdam` | `panel_painting` | `cap:S1.1_weak` | 131.1 | 47.2 | 17.2 | 17.2 | **`+0.0%`** | `+86.9%` |
| `amsterdam` | `panel_painting` | `tau_b:0.5h` | 139.0 | 51.8 | 17.1 | 17.1 | **`+0.0%`** | `+87.7%` |
| `amsterdam` | `panel_painting` | `tau_b:2.0h` | 135.3 | 50.0 | 17.1 | 17.1 | **`+0.1%`** | `+87.3%` |
| `amsterdam` | `panel_painting` | `tau_b:24.0h` | 131.6 | 46.8 | 17.2 | 17.2 | **`+0.1%`** | `+86.9%` |
| `amsterdam` | `panel_painting` | `tau_b:8.0h_nom` | 132.5 | 47.4 | 17.1 | 17.1 | **`+0.1%`** | `+87.1%` |
| `amsterdam` | `wooden_sculpture` | `cap:0.5x` | 131.8 | 47.2 | 19.6 | 18.4 | **`+6.4%`** | `+86.1%` |
| `amsterdam` | `wooden_sculpture` | `cap:1.0x_nom` | 132.5 | 47.4 | 19.0 | 18.1 | **`+4.8%`** | `+86.4%` |
| `amsterdam` | `wooden_sculpture` | `cap:2.0x` | 134.0 | 48.5 | 18.3 | 17.8 | **`+2.5%`** | `+86.7%` |
| `amsterdam` | `wooden_sculpture` | `cap:S1.1_weak` | 131.1 | 47.2 | 22.1 | 18.8 | **`+14.7%`** | `+85.6%` |
| `amsterdam` | `wooden_sculpture` | `tau_b:0.5h` | 139.0 | 51.8 | 20.3 | 18.7 | **`+7.9%`** | `+86.5%` |
| `amsterdam` | `wooden_sculpture` | `tau_b:2.0h` | 135.3 | 50.0 | 19.6 | 18.4 | **`+6.0%`** | `+86.4%` |
| `amsterdam` | `wooden_sculpture` | `tau_b:24.0h` | 131.6 | 46.8 | 18.9 | 18.7 | **`+1.3%`** | `+85.8%` |
| `amsterdam` | `wooden_sculpture` | `tau_b:8.0h_nom` | 132.5 | 47.4 | 19.0 | 18.1 | **`+4.8%`** | `+86.4%` |
| `tampa` | `panel_painting` | `cap:0.5x` | 147.2 | 103.5 | 86.5 | 67.5 | **`+22.0%`** | `+54.2%` |
| `tampa` | `panel_painting` | `cap:1.0x_nom` | 152.0 | 104.4 | 87.2 | 68.3 | **`+21.6%`** | `+55.0%` |
| `tampa` | `panel_painting` | `cap:2.0x` | 160.8 | 105.7 | 87.8 | 69.5 | **`+20.9%`** | `+56.8%` |
| `tampa` | `panel_painting` | `cap:S1.1_weak` | 143.3 | 102.7 | 86.1 | 66.8 | **`+22.4%`** | `+53.4%` |
| `tampa` | `panel_painting` | `tau_b:0.5h` | 194.7 | 114.8 | 89.0 | 66.5 | **`+25.3%`** | `+65.8%` |
| `tampa` | `panel_painting` | `tau_b:2.0h` | 169.3 | 109.3 | 87.7 | 67.7 | **`+22.8%`** | `+60.0%` |
| `tampa` | `panel_painting` | `tau_b:24.0h` | 145.9 | 102.8 | 86.4 | 67.5 | **`+21.9%`** | `+53.7%` |
| `tampa` | `panel_painting` | `tau_b:8.0h_nom` | 152.0 | 104.4 | 87.2 | 68.3 | **`+21.6%`** | `+55.0%` |
| `tampa` | `paper` | `cap:0.5x` | 147.2 | 103.5 | 92.7 | 77.4 | **`+16.5%`** | `+47.4%` |
| `tampa` | `paper` | `cap:1.0x_nom` | 152.0 | 104.4 | 95.1 | 78.4 | **`+17.5%`** | `+48.4%` |
| `tampa` | `paper` | `cap:2.0x` | 160.8 | 105.7 | 91.9 | 78.5 | **`+14.6%`** | `+51.2%` |
| `tampa` | `paper` | `cap:S1.1_weak` | 143.3 | 102.7 | 92.1 | 76.4 | **`+17.0%`** | `+46.7%` |
| `tampa` | `paper` | `tau_b:0.5h` | 194.7 | 114.8 | 91.2 | 77.8 | **`+14.8%`** | `+60.1%` |
| `tampa` | `paper` | `tau_b:2.0h` | 169.3 | 109.3 | 90.5 | 76.5 | **`+15.4%`** | `+54.8%` |
| `tampa` | `paper` | `tau_b:24.0h` | 145.9 | 102.8 | 96.3 | 77.8 | **`+19.2%`** | `+46.7%` |
| `tampa` | `paper` | `tau_b:8.0h_nom` | 152.0 | 104.4 | 95.1 | 78.4 | **`+17.5%`** | `+48.4%` |
| `tampa` | `wooden_sculpture` | `cap:0.5x` | 147.2 | 103.5 | 88.5 | 77.8 | **`+12.0%`** | `+47.1%` |
| `tampa` | `wooden_sculpture` | `cap:1.0x_nom` | 152.0 | 104.4 | 89.2 | 78.1 | **`+12.5%`** | `+48.6%` |
| `tampa` | `wooden_sculpture` | `cap:2.0x` | 160.8 | 105.7 | 89.7 | 77.4 | **`+13.8%`** | `+51.9%` |
| `tampa` | `wooden_sculpture` | `cap:S1.1_weak` | 143.3 | 102.7 | 88.5 | 75.8 | **`+14.3%`** | `+47.1%` |
| `tampa` | `wooden_sculpture` | `tau_b:0.5h` | 194.7 | 114.8 | 92.4 | 75.6 | **`+18.2%`** | `+61.2%` |
| `tampa` | `wooden_sculpture` | `tau_b:2.0h` | 169.3 | 109.3 | 90.9 | 75.7 | **`+16.7%`** | `+55.3%` |
| `tampa` | `wooden_sculpture` | `tau_b:24.0h` | 145.9 | 102.8 | 88.3 | 74.8 | **`+15.3%`** | `+48.7%` |
| `tampa` | `wooden_sculpture` | `tau_b:8.0h_nom` | 152.0 | 104.4 | 89.2 | 78.3 | **`+12.3%`** | `+48.5%` |

### 3.2 EnergyPlus 23.2 Layer B `ZCM` vs `EMPD` Comparison

| Climate | Profile | `ZCM`: `F6_M3` / `F4` (`F4 vs F6`) | `ZCM`: `MaxSR_B` (`F6`/`F4`, `viol_F4`) | `EMPD`: `F6_M3` / `F4` (`F4 vs F6`) | `EMPD`: `MaxSR_B` (`F6`/`F4`, `viol_F4`) |
|---|---|---:|---|---:|---|
| `amsterdam` | `panel_painting` | 16.6 / 17.1 (**`-3.1%`**) | 0.60/0.60 (`0.000`) | 16.9 / 17.4 (**`-3.3%`**) | 0.50/0.50 (`0.000`) |
| `amsterdam` | `paper` | 16.6 / 17.1 (**`-3.1%`**) | — (`0.000`) | 16.9 / 17.4 (**`-3.3%`**) | — (`0.000`) |
| `amsterdam` | `wooden_sculpture` | 18.0 / 25.1 (**`-39.2%`**) | 0.80/0.97 (`0.215`) | 18.0 / 22.6 (**`-25.2%`**) | 0.81/0.93 (`0.157`) |
| `tampa` | `panel_painting` | 86.0 / 69.3 (**`+19.4%`**) | 0.56/0.49 (`0.000`) | 86.2 / 71.7 (**`+16.9%`**) | 0.53/0.43 (`0.000`) |
| `tampa` | `paper` | 92.9 / 78.5 (**`+15.6%`**) | — (`0.000`) | 93.0 / 80.1 (**`+13.9%`**) | — (`0.020`) |
| `tampa` | `wooden_sculpture` | 84.7 / 86.4 (**`-2.0%`**) | 0.78/0.42 (`0.000`) | 84.9 / 86.6 (**`-2.1%`**) | 0.78/0.44 (`0.000`) |

## 4. Mechanism Test (PR #22): Infiltration vs Envelope U-Value (`Modern > Retrofitted > Historic` Dynamic Gain)

| Climate | Profile | Factor / Level | `ACH` | `U_wall` | `F6` EUI_B | `F4` EUI_B (`viol_B`) | **`F4 vs F6` (Layer B)** | `F4 vs F6` (Layer A) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `tampa` | `panel_painting` | `infiltration:ach_0.11` | 0.11 | 0.382 | 80.5 | 63.8 (`0.000`) | **`+20.7%`** | `+23.6%` |
| `tampa` | `panel_painting` | `infiltration:ach_0.22_mod` | 0.22 | 0.382 | 87.7 | 69.8 (`0.000`) | **`+20.4%`** | `+21.5%` |
| `tampa` | `panel_painting` | `infiltration:ach_0.45_ret` | 0.45 | 0.382 | 98.6 | 81.0 (`0.000`) | **`+17.9%`** | `+19.9%` |
| `tampa` | `panel_painting` | `infiltration:ach_1.00_his` | 1.00 | 0.382 | 121.0 | 107.7 (`0.000`) | **`+10.9%`** | `+16.4%` |
| `tampa` | `panel_painting` | `u_value:u_modern` | 0.22 | 0.382 | 87.7 | 69.8 (`0.000`) | **`+20.4%`** | `+21.5%` |
| `tampa` | `panel_painting` | `u_value:u_retrofitted` | 0.22 | 0.850 | 83.2 | 68.2 (`0.000`) | **`+18.1%`** | `+24.7%` |
| `tampa` | `panel_painting` | `u_value:u_historic` | 0.22 | 1.800 | 86.9 | 70.9 (`0.000`) | **`+18.4%`** | `+30.9%` |
| `tampa` | `paper` | `infiltration:ach_0.11` | 0.11 | 0.382 | 84.4 | 71.6 (`0.000`) | **`+15.1%`** | `+16.0%` |
| `tampa` | `paper` | `infiltration:ach_0.22_mod` | 0.22 | 0.382 | 89.5 | 76.9 (`0.000`) | **`+14.1%`** | `+15.6%` |
| `tampa` | `paper` | `infiltration:ach_0.45_ret` | 0.45 | 0.382 | 100.7 | 88.7 (`0.000`) | **`+11.9%`** | `+13.3%` |
| `tampa` | `paper` | `infiltration:ach_1.00_his` | 1.00 | 0.382 | 124.2 | 114.6 (`0.000`) | **`+7.7%`** | `+10.7%` |
| `tampa` | `paper` | `u_value:u_modern` | 0.22 | 0.382 | 89.5 | 76.9 (`0.000`) | **`+14.1%`** | `+15.6%` |
| `tampa` | `paper` | `u_value:u_retrofitted` | 0.22 | 0.850 | 86.0 | 74.4 (`0.000`) | **`+13.6%`** | `+18.6%` |
| `tampa` | `paper` | `u_value:u_historic` | 0.22 | 1.800 | 89.4 | 76.6 (`0.000`) | **`+14.3%`** | `+24.1%` |
| `guangzhou` | `panel_painting` | `infiltration:ach_0.11` | 0.11 | 0.382 | 73.3 | 58.8 (`0.000`) | **`+19.8%`** | `+23.4%` |
| `guangzhou` | `panel_painting` | `infiltration:ach_0.22_mod` | 0.22 | 0.382 | 81.0 | 64.7 (`0.000`) | **`+20.1%`** | `+21.3%` |
| `guangzhou` | `panel_painting` | `infiltration:ach_0.45_ret` | 0.45 | 0.382 | 92.4 | 77.5 (`0.000`) | **`+16.2%`** | `+17.8%` |
| `guangzhou` | `panel_painting` | `infiltration:ach_1.00_his` | 1.00 | 0.382 | 117.9 | 105.0 (`0.000`) | **`+10.9%`** | `+13.8%` |
| `guangzhou` | `panel_painting` | `u_value:u_modern` | 0.22 | 0.382 | 81.0 | 64.7 (`0.000`) | **`+20.1%`** | `+21.3%` |
| `guangzhou` | `panel_painting` | `u_value:u_retrofitted` | 0.22 | 0.850 | 79.0 | 64.2 (`0.000`) | **`+18.8%`** | `+23.6%` |
| `guangzhou` | `panel_painting` | `u_value:u_historic` | 0.22 | 1.800 | 81.5 | 65.5 (`0.000`) | **`+19.6%`** | `+29.6%` |
| `guangzhou` | `paper` | `infiltration:ach_0.11` | 0.11 | 0.382 | 85.5 | 68.6 (`0.000`) | **`+19.7%`** | `+19.4%` |
| `guangzhou` | `paper` | `infiltration:ach_0.22_mod` | 0.22 | 0.382 | 84.2 | 71.9 (`0.000`) | **`+14.6%`** | `+16.0%` |
| `guangzhou` | `paper` | `infiltration:ach_0.45_ret` | 0.45 | 0.382 | 98.4 | 85.8 (`0.000`) | **`+12.8%`** | `+12.7%` |
| `guangzhou` | `paper` | `infiltration:ach_1.00_his` | 1.00 | 0.382 | 122.2 | 112.8 (`0.000`) | **`+7.7%`** | `+9.4%` |
| `guangzhou` | `paper` | `u_value:u_modern` | 0.22 | 0.382 | 84.2 | 71.9 (`0.000`) | **`+14.6%`** | `+16.0%` |
| `guangzhou` | `paper` | `u_value:u_retrofitted` | 0.22 | 0.850 | 82.6 | 70.1 (`0.000`) | **`+15.1%`** | `+18.3%` |
| `guangzhou` | `paper` | `u_value:u_historic` | 0.22 | 1.800 | 91.6 | 77.3 (`0.000`) | **`+15.6%`** | `+21.9%` |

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
| `amsterdam` | `wooden_sculpture` | `tau:0.5x` | 132.5 | 20.8 | 20.1 | **`+3.6%`** | — |
| `amsterdam` | `wooden_sculpture` | `tau:1.0x_nom` | 132.5 | 19.0 | 18.1 | **`+4.8%`** | — |
| `amsterdam` | `wooden_sculpture` | `tau:2.0x` | 132.5 | 17.9 | 17.3 | **`+3.2%`** | — |
| `tampa` | `panel_painting` | `internal_loads:0.5x` | 146.2 | 73.4 | 55.2 | **`+24.8%`** | — |
| `tampa` | `panel_painting` | `internal_loads:1.0x_nom` | 152.0 | 87.2 | 68.3 | **`+21.6%`** | — |
| `tampa` | `panel_painting` | `internal_loads:2.0x` | 174.3 | 117.7 | 98.2 | **`+16.6%`** | — |
| `tampa` | `panel_painting` | `tau:0.5x` | 152.0 | 88.6 | 69.2 | **`+21.9%`** | 87.2 / 69.5 (**`+20.3%`**, `0.000`) |
| `tampa` | `panel_painting` | `tau:1.0x_nom` | 152.0 | 88.5 | 69.5 | **`+21.5%`** | 87.7 / 69.8 (**`+20.4%`**, `0.000`) |
| `tampa` | `panel_painting` | `tau:2.0x` | 152.0 | 88.1 | 69.3 | **`+21.3%`** | 86.8 / 69.8 (**`+19.6%`**, `0.000`) |
| `tampa` | `panel_painting` | `threshold:looser_20pct` | 152.0 | 68.0 | 53.7 | **`+21.1%`** | 66.0 / 53.6 (**`+18.8%`**, `0.000`) |
| `tampa` | `panel_painting` | `threshold:nominal` | 152.0 | 88.5 | 69.5 | **`+21.5%`** | 87.7 / 69.8 (**`+20.4%`**, `0.000`) |
| `tampa` | `panel_painting` | `threshold:stricter_20pct` | 152.0 | 111.9 | 88.5 | **`+21.0%`** | 106.3 / 89.4 (**`+15.9%`**, `0.000`) |
| `tampa` | `paper` | `internal_loads:0.5x` | 146.2 | 76.6 | 62.9 | **`+17.9%`** | — |
| `tampa` | `paper` | `internal_loads:1.0x_nom` | 152.0 | 95.1 | 78.4 | **`+17.5%`** | — |
| `tampa` | `paper` | `internal_loads:2.0x` | 174.3 | 122.0 | 109.7 | **`+10.1%`** | — |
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
  - **Object time constant `τ` (`0.5×–2.0×`)**: Tampa `panel_painting` Layer B gain stays **`+19.6%–+20.4%`** (`viol_B = 0.000`); Amsterdam stays `+0.1%`. On fast `wooden_sculpture`, doubling `τ` (`2×`) unlocks `+3.3%` Layer B gain (vs `+0.5%` nominal).
  - **Damage thresholds (`±20%`)**: Tampa Layer B dynamic gain stays **`+15.9%–+20.4%`** (`panel_painting`) and **`+13.3%–+17.3%`** (`paper`), all `viol_B = 0.000`; Amsterdam stays `+0.1%`.
  - **Moisture buffer capacity (`S1.1 weak_buffer` to `2×`) & kinetics (`tau_b = 0.5–24 h`, Layer B `ZCM` vs `EMPD`)**: Tampa Layer A gains stay **`+20.9%–+25.3%`** (`panel_painting`) and **`+14.6%–+19.2%`** (`paper`), including at the S1.1 weak lower bound (`+22.4%` / `+17.0%`). Switching Layer B from `ZCM` to `EMPD` preserves hot-humid dynamic gains (`+16.9%` vs `+19.4%` on `panel_painting`, `viol_B = 0.000`; `+13.9%` vs `+15.6%` on `paper`, minor `viol_B = 0.020` on ZCM-trained `F4`).
  - **Internal loads (`0.5×–2.0×`)**: Ranking preserved across all cases; doubling internal loads narrows relative Tampa dynamic % gain (`+24.8% -> +16.6%` on `panel_painting`, `+17.9% -> +10.1%` on `paper`) while staying well above `5%`.
  - **Layer A smoothing (`smooth_beta_t`, `smooth_beta_w`)**: Reporting standard `(200, 200000)` matches ultra-hard `(1000, 1000000)` within **`<= 0.12%`** max EUI bias and preserves 100% of rankings; only coarse Stage-1 `(4, 2500)` produces a `0.02 kWh/m²` tie-flip on near-zero-gain Amsterdam (`17.11` vs `17.13`).
- **Key Mechanism & Caveat Findings for Paper**:
  1. **Cross-year `F6_M3` fragility across 6 climates (Module 1, PR #24)**: Verbatim transfer onto recent-decade TMYx files (same 6 WMO stations) passes **`13 / 24`** combinations (`singapore` `4/4`, `amsterdam` `4/4`, `guangzhou` `3/4`, `chicago` `1/4`, `golden` `1/4`, `tampa` `0/4`) and violates **`11 / 24`** (`viol_B = 0.012–0.220`). Adding a modest calibration margin **`M1_p05` (`ΔSR = -0.05, ΔLM = +0.03`)** restores `viol_B = 0.000` on `8 / 11` violating cases (`+0.8%–+8.4%` EUI penalty in Tampa; `+8.6%–+15.0%` in Golden/Chicago), whereas `golden/panel_painting` needs `M3_p15` (`+5.9%`), `chicago/panel_painting` needs `M5_p28` (`+9.4%`), and `guangzhou/panel_painting` retains residual `viol_B = 0.109` even at `M6_p35` (`+25.6%` penalty)—showing that static envelopes require periodic weather recalibration or adaptive feedback.
  2. **Airtightness—not wall insulation—drives `modern > retrofitted > historic` dynamic gain (Module 4, PR #22)**: Holding modern U-values fixed while increasing infiltration (`0.11 -> 1.00 ACH`) slashes Layer B dynamic gain by **`-6.4` to `-12.0` percentage points** (`tampa/panel` `+20.7% -> +10.9%`, `tampa/paper` `+15.1% -> +7.7%`, `gz/panel` `+19.8% -> +10.9%`, `gz/paper` `+19.7% -> +7.7%`). Conversely, degrading wall/roof/window U-values from `modern` to `historic` at fixed `ACH = 0.22` leaves Layer B dynamic gain nearly unchanged (`tampa/panel` `+20.4% -> +18.4%`, `tampa/paper` `+14.1% -> +14.3%`, `gz/panel` `+20.1% -> +19.6%`, `gz/paper` `+14.6% -> +15.6%`). Thus airtightness (latent infiltration control) accounts for **`~80%–100%`** of the envelope-tier dynamic amplification.
  3. **Fast-response wood surrogate bandwidth limit (Module 2, PR #22)**: In equatorial `singapore`, all `6 / 6` `(MaxSR_A, LM_A)` points achieve `viol_B = 0.000` (`+4.8%–+14.4%` Layer B gain). In `tampa`, `MaxSR_A <= 0.60` stays `viol_B = 0.000` (`+0.0%–+1.3%`), whereas `0.75` yields `+7.7%–+13.6%` only by violating Layer B strain (`MaxSR_B = 0.84–0.94`). In `amsterdam`, only `(0.45, 0.76)` is compliant (`viol_B = 0.000`), while `0.60`/`0.75` reach `MaxSR_B = 1.25–1.29` (`viol_B = 0.56–0.61`).

## 8. Generated Artifacts

- `results_summary/S4.4/sensitivity_results.json`
- `results_summary/S4.4/epw_registry_s44.json`
- `results_summary/S4.4/s44_f6_cross_year_robustness.svg`
- `results_summary/S4.4/s44_infiltration_vs_uvalue_mechanism.svg`
- `results_summary/S4.4/s44_parameter_sensitivity_tornado.svg`
