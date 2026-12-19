# Task S4.5b: Dynamic Control Gains Under Native Constant-Volume DX (`CoolReheat`) HVAC

- **Git Commit**: `a3f5d99` | **Authoritative Physics**: EnergyPlus 23.2.0 native 5-zone `AirLoopHVAC:UnitarySystem` (`Dehumidification Control Type = CoolReheat`, `LatentOrSensibleLoadControl`, single-speed DX `140 W/m²`, `SHR = 0.66`, `COP = 3.2`, `flow = 4.1e-5 m³/s/W`, `eta_heating = eta_reheat = 1.0`, `Fan:ConstantVolume` `eff = 0.65`, `dp = 300 Pa`, `motor_eff = 0.90`).
- **Scope**: 3 hot-humid climates (`singapore`, `guangzhou`, `tampa`) × `modern` tier × `panel_painting` & `paper` (**6 combos**). Per `docs/DECISIONS.md` (2026-12-18), `guangzhou / panel_painting` uses the cross-year-feasible **`rh_floor = 30%`** stack (`F6_M3_rh30`, `F4_rh30`, `F5a_rh30`).
- **Scope Discipline (User Decision 2026-12-18 Option b)**: NO re-optimization of `F4` or `F5a` for constant-volume DX (`SHR`, airflow, COP, and fan parameters are held strictly identical to S4.5 Section 6.5). Only candidate selection / convex homotopy interpolation between already-computed `F4`/`F5a` and `F6_M3` is evaluated. For causal `F5a`, a single shared `alpha*` across 5 seeds is selected **strictly on the original official EPW** and deployed **zero-tuning** onto recent-decade TMYx EPWs for all 3 climates.

## 0. System Extension Check: Downstream Steam Humidifier (`Humidifier:Steam:Electric`, `eta = 1.0`)

> S4.5 Section 6.5 ran `scripts/v2/g3_coolreheat.py` solely on equatorial Singapore (`hum = 0.00 kWh/m²` for deadband strategies). Extending the identical DX system to subtropical Guangzhou and Tampa requires a downstream electric steam humidifier (`eta = 1.0`, controlled by `SetpointManager:SingleZone:Humidity:Minimum`) so winter dry periods can physically maintain `F0` (`50% RH`) and Guangzhou's `rh_floor = 30%` constraint. All DX, reheat, airflow, and fan parameters remain byte-for-byte identical to Section 6.5.

| Verification Case | Without Humidifier (`Total / Hum / RH_min / viol_B`) | With Humidifier (`Total / Hum / RH_min / viol_B`) | Impact |
|---|---|---|---|
| `singapore / orig / F0` | `366.78` / `0.00` / `36.7%` / `0.0000` | `372.08` / `2.28` / `46.1%` / `0.0000` | `+5.30 kWh/m²` (zero-deadband `F0` brief over-dehum recovery; lifts `RH_min` `36.7% -> 46.1%`) |
| `singapore / orig / F6_M3 (panel)` | `214.68` / `0.00` / `29.4%` / `0.0000` | `214.68` / `0.00` / `29.4%` / `0.0000` | **`+0.00 kWh/m²`** (exact match to S4.5 Sec. 6.5; `Hum = 0.00` on all SG deadband strategies) |
| `guangzhou / orig / F0` | `235.10` / `0.00` / `22.1%` / `0.0000` | `255.25` / `14.58` / `45.1%` / `0.0000` | `+20.15 kWh/m²`; restores `50.0%` mean RH (`22.1% -> 45.1%` min) |
| `guangzhou / tmyx / F6_M3 (rh>=30%)` | `131.20` / `0.00` / `17.5%` / **`0.1410` (FAIL)** | `131.78` / `0.52` / `29.7%` / **`0.0000` (PASS)** | Enables `rh_floor=30%` actuation during Jan cold front (`viol_B: 0.141 -> 0.000`) |

---

## 1. Executive Summary & Honest Verdict

- **Core Verdict (`panel_painting`, `3 / 3` Climates Strictly Feasible Under Native Constant-Volume DX)**:
  - Static `F6_M3` achieves large, strictly zero-violation (`viol_B = 0.0000`, `ATL = 100.0%` on both orig and new-year TMYx) savings of **`+42.3%` to `+48.7%`** vs `F0` (`singapore +42.3%`, `guangzhou rh30 +48.7%`, `tampa +45.8%`), slashing native `F0` reheat by `81–89%`.
  - Replaying `F4_A_replay` (`-17.9%` to `-36.4%` vs `F6_M3`) or causal `F5a` (`-30.9%` to `-51.8%`) verbatim onto constant-volume DX (`SHR = 0.66`) **reverses** across **`3 / 3`** climates (`6 / 6` including `paper`).
  - After dense homotopy candidate selection (`alpha in {0.00, 0.10, ..., 1.00}` + `F4_B_selected`): **`F4`** selects `F6_M3` (`+0.00%`) on `singapore` and `guangzhou`, and `F4_homotopy_a0.10` (**`+0.18%`**, `129.52` vs `129.76 kWh/m²`) on `tampa` (**`1 / 3`** > 0%, `0 / 3 >= 5%`). Causal **`F5a`** (5 seeds sharing one old-year-selected `alpha*`) selects **`alpha* = 0.00` (`F6_M3` itself, `+0.00%` on both orig and TMYx, `5/5` zero-violation)** on **`3 / 3`** climates (**`0 / 3`** with `alpha* > 0`). **结论：定风量 DX 系统上动态控制没有额外收益**（`panel_painting` 上 `F4` 最多仅 `+0.18%`、`F5a` 全为 `0.00%`）。
- **Critical Native-HVAC Control Finding on Unbuffered `paper` (`0 / 3` `F6_M3` Feasible Under Native `CoolReheat`)**:
  - Only **`3 / 6`** combos have feasible `F6_M3` on native `CoolReheat`: all **`3 / 3`** `panel_painting` combos pass (`viol_B = 0.0000`), whereas all **`3 / 3`** `paper` combos (`singapore`, `guangzhou`, `tampa`) **fail biological mould (`Mould = 1.23–3.83 > 0.10`, `viol_B = 11.3–37.3`)** even though `IdealLoads` held `viol_B = 0.0000`!
  - **Exact physical mechanism (Section 4.1)**: `F6_M3` uses a wide closed-hour temperature deadband (`t_heat_sp = 10.0 °C`, `t_cool_sp = 18.5 °C`). Under EnergyPlus's `AirLoopHVAC:UnitarySystem` (`CoolReheat`), dehumidification lets the DX coil overcool the zone all the way down to `10.0–12.2 °C` inside the deadband before reheat engages (`100.0%` of `RH > LIM_I` zone-hours occur in the deadband with DX running!), pushing overnight air RH to `88–94%`. On `panel_painting`, the `tau_surf = 16 h` surface buffer damps these overnight spikes (`Mould = 0.000`), whereas unbuffered `paper` (`tau = 0`) accumulates mould above `0.10`.
  - Consequently, under strict feasibility-first selection (`viol_B <= 1e-3`, `ATL = 100%`), **`singapore/paper`** and **`tampa/paper`** have **`NONE_FEASIBLE`** across the entire `F6/F4/F5a` homotopy pool (only `F0` is mould-free); on **`guangzhou/paper`**, `F6_M3` is infeasible (`Mould = 3.83`), while `F4_s41_baseline` (`152.13 kWh/m²`, `Mould = 0.073`, **`viol_B = 0.0000`**, **`+40.4%`** vs feasible `F0` `255.25`) and `F4_A_replay` (`155.86`, `Mould = 0.087`) are feasible only because their aggressive reheat (`35.5–38.1 kWh/m²`) suppresses overnight deadband overcooling; causal `F5a` is **`NONE_FEASIBLE` (`0/5`)** across all `alpha` on all 3 `paper` combos.
- **Hourly Reheat Breakdown (Section 5)**: Across all **12 / 12** verbatim dynamic cases (`6` `F4` + `6` `F5a`), extra reheat accounts for **`77.3%` to `116.6%`** of total extra EUI, and zone-hours where `RH_dehum_sp` is tightened below `F6_M3` (`51.5%–82.4%` of zone-hours) explain **`100.2%` to `116.8%`** of all extra reheat electricity.
- **Manuscript Takeaway (Confirming User Decision Option b)**: Dynamic control savings (`F4` / `F5a` over `F6_M3`) are strictly scoped to **variable-airflow / dedicated-dehumidification** HVAC systems (or HVAC-specific co-optimization). On constant-volume single-speed DX `CoolReheat` systems without re-optimization: (i) on buffered `panel_painting`, `F6_M3` captures `+42.3%` to `+48.7%` vs `F0` while dynamic blending adds `<= +0.18%` (`F4`) and `0.00%` (`F5a`); (ii) on unbuffered `paper`, wide closed-hour temperature deadbands cannot be deployed verbatim on `CoolReheat` without raising nighttime `t_heat_sp` to prevent DX deadband overcooling mould.

---

## 2. Main Summary Table: All 6 Hot-Humid Combos (`modern` Tier, Native Constant-Volume DX)

| Climate | Profile (`RH Floor`) | Native `F0` | Native `F6_M3` (`vs F0`, `viol_B`) | `F4` Verbatim (`vs F6`, `viol_B`) | **`F4` Selected (`vs F6`, Source)** | `F5a` Verbatim Orig (`vs F6`) | **`F5a` Selected Orig (`alpha*`, `vs F6`, `0-viol`)** | **`F5a` Selected TMYx (`vs F6`, `0-viol`)** | Verdict |
|---|---|---:|---|---|---|---|---|---|---|
| `singapore` | `panel_painting` (`>=15%`) | 372.08 | 214.68 (**`+42.3%`**, `v=0.000`) | 285.69 (`-33.1%`, `v=0.00`) | **214.68** (**`+0.00%`**, `F6_M3`) | 325.91 (`-51.8%`) | **214.68 +/- 0.00** (`a*=0.00`, **`+0.00%`**, `5/5`) | **215.66 +/- 0.00** (**`+0.00%`**, `5/5`, `max_v=0.0000`) | 定风量 DX 系统上动态控制没有额外收益（`F6_M3` 最优） |
| `singapore` | `paper` (`>=15%`) | 372.08 | 220.92 (**INFEAS**, `v=12.76`) | 307.01 (`-39.0%`, `v=3.35`) | **NONE FEASIBLE** (min `v=0.83` at `F4_homotopy_a0.40`) | 270.44 (`-22.4%`) | **NONE FEASIBLE** (`0/5` all `a`, min `max_v=12.50`) | **NONE FEASIBLE** (`F6` TMYx `v=16.43`) | `F6_M3` 及全部同伦候选均因夜间过冷致纸本发霉不可行（仅 `F0` 无霉变） |
| `guangzhou` | `panel_painting` (`>=30%`) | 255.25 | 130.99 (**`+48.7%`**, `v=0.000`) | 178.63 (`-36.4%`, `v=0.00`) | **130.99** (**`+0.00%`**, `F6_M3`) | 189.93 (`-45.0%`) | **130.99 +/- 0.00** (`a*=0.00`, **`+0.00%`**, `5/5`) | **131.78 +/- 0.00** (**`+0.00%`**, `5/5`, `max_v=0.0000`) | 定风量 DX 系统上动态控制没有额外收益（`F6_M3` 最优） |
| `guangzhou` | `paper` (`>=15%`) | 255.25 | 117.90 (**INFEAS**, `v=37.28`) | 155.86 (`-32.2%`, `v=0.00`) | **152.13** (`+40.4%` vs `F0`; `F6` infeas., `F4_s41_baseline`) | 169.92 (`-44.1%`) | **NONE FEASIBLE** (`0/5` all `a`, min `max_v=14.19`) | **NONE FEASIBLE** (`F6` TMYx `v=31.02`) | `F6_M3` 夜间过冷致纸本发霉不可行；仅 `F4_s41_baseline` 可行（比 `F0` 省 `+40.4%`）；`F5a` 全不可行 |
| `tampa` | `panel_painting` (`>=15%`) | 239.50 | 129.76 (**`+45.8%`**, `v=0.000`) | 152.98 (`-17.9%`, `v=0.00`) | **129.52** (**`+0.18%`**, `F4_homotopy_a0.10`) | 169.87 (`-30.9%`) | **129.76 +/- 0.00** (`a*=0.00`, **`+0.00%`**, `5/5`) | **130.38 +/- 0.00** (**`+0.00%`**, `5/5`, `max_v=0.0000`) | F4 微弱回补 `+0.18%`；F5a `alpha*=0`（定风量 DX 系统上动态控制没有额外收益） |
| `tampa` | `paper` (`>=15%`) | 239.50 | 119.83 (**INFEAS**, `v=11.32`) | 154.98 (`-29.3%`, `v=1.72`) | **NONE FEASIBLE** (min `v=1.23` at `F4_homotopy_a0.70`) | 162.17 (`-35.3%`) | **NONE FEASIBLE** (`0/5` all `a`, min `max_v=11.32`) | **NONE FEASIBLE** (`F6` TMYx `v=16.63`) | `F6_M3` 及全部同伦候选均因夜间过冷致纸本发霉不可行（仅 `F0` 无霉变） |

---

## 3. Detailed Energy Component Breakdown, Damage, and Full Homotopy Curves

### 3.1 Key Strategies Component Breakdown (Orig Official EPWs & New-Year TMYx)

| Combo | Year | Strategy | DX Cool | PrimHeat | Reheat | Hum | Fan | **Total EUI** (`vs F6`) | `viol_B` (`LM` / `MaxSR` / `Mould`) | `ATL%` | Native `T` / `RH` (min–mean–max) |
|---|---|---|---:|---:|---:|---:|---:|---:|---|---:|---|
| `singapore/panel_painting` | `orig` | `F0` | 176.13 | 0.00 | 170.46 | 2.28 | 23.21 | **372.08** (—) | `0.0000` (`0.906` / `0.008` / `0.000`) | `0.0%` | `21.0C` / `46.1–50.0–50.5%` |
| `singapore/panel_painting` | `orig` | `F6_M3` | 153.45 | 6.12 | 31.90 | 0.00 | 23.21 | **214.68** (`+0.00%`) | `0.0000` (`0.912` / `0.190` / `0.000`) | `100.0%` | `18.6C` / `29.4–56.0–89.5%` |
| `singapore/panel_painting` | `orig` | `F4_A_replay (a=1.0)` | 161.68 | 2.74 | 98.07 | 0.00 | 23.21 | **285.69** (`-33.08%`) | `0.0000` (`0.896` / `0.160` / `0.000`) | `100.0%` | `19.7C` / `20.4–51.1–91.2%` |
| `singapore/panel_painting` | `orig` | `F5a_verbatim (a=1.0, 5s)` | 177.30 | 4.91 | 120.49 | 0.00 | 23.21 | **325.91 +/- 29.77** (`-51.81%`) | max `0.0000` (`5/5`, LM `0.875`, SR `0.172`) | min `100.0%` | `19.1C` / `20.6–50.7–90.4%` |
| `singapore/panel_painting` | `tmyx` | `F0` | 178.91 | 0.00 | 173.97 | 3.21 | 23.21 | **379.30** (—) | `0.0000` (`0.906` / `0.009` / `0.000`) | `0.0%` | `21.0C` / `45.9–50.0–50.6%` |
| `singapore/panel_painting` | `tmyx` | `F6_M3 (verbatim old)` | 154.85 | 5.33 | 32.28 | 0.00 | 23.21 | **215.66** (`+0.00%`) | `0.0000` (`0.906` / `0.159` / `0.000`) | `100.0%` | `18.6C` / `28.9–56.0–89.3%` |
| `singapore/panel_painting` | `tmyx` | `F5a_verbatim (a=1.0, 5s)` | 180.40 | 4.47 | 126.15 | 0.00 | 23.21 | **334.24 +/- 30.43** (`-54.98%`) | max `0.0000` (`5/5`, LM `0.876`, SR `0.185`) | min `100.0%` | `19.1C` / `20.8–50.4–90.6%` |
| `singapore/paper` | `orig` | `F0` | 176.13 | 0.00 | 170.46 | 2.28 | 23.21 | **372.08** (—) | `0.0000` (`0.869` / `0.000` / `0.000`) | `0.0%` | `21.0C` / `46.1–50.0–50.5%` |
| `singapore/paper` | `orig` | `F6_M3` | 156.84 | 6.88 | 33.99 | 0.00 | 23.21 | **220.92** (`+0.00%`) | `12.7609` (`0.971` / `0.000` / `1.376`) | `100.0%` | `18.4C` / `28.7–55.6–88.4%` |
| `singapore/paper` | `orig` | `F4_A_replay (a=1.0)` | 169.96 | 2.58 | 111.26 | 0.00 | 23.21 | **307.01** (`-38.97%`) | `3.3468` (`0.929` / `0.000` / `0.435`) | `100.0%` | `19.3C` / `18.9–50.7–86.7%` |
| `singapore/paper` | `orig` | `F4_B_sel (F4_homotopy_a0.75)` | 164.51 | 3.37 | 85.16 | 0.00 | 23.21 | **276.25** (`-25.05%`) | `2.8242` (`0.946` / `0.000` / `0.382`) | `100.0%` | `19.1C` / `22.9–52.2–86.5%` |
| `singapore/paper` | `orig` | `F5a_verbatim (a=1.0, 5s)` | 167.04 | 5.19 | 75.00 | 0.00 | 23.21 | **270.44 +/- 60.58** (`-22.42%`) | max `34.0801` (`0/5`, LM `0.881`, SR `0.000`) | min `100.0%` | `18.5C` / `23.3–53.6–91.4%` |
| `singapore/paper` | `tmyx` | `F0` | 178.91 | 0.00 | 173.97 | 3.21 | 23.21 | **379.30** (—) | `0.0000` (`0.869` / `0.000` / `0.000`) | `0.0%` | `21.0C` / `45.9–50.0–50.6%` |
| `singapore/paper` | `tmyx` | `F6_M3 (verbatim old)` | 158.06 | 6.10 | 34.50 | 0.00 | 23.21 | **221.86** (`+0.00%`) | `16.4289` (`0.959` / `0.000` / `1.743`) | `100.0%` | `18.4C` / `29.0–55.7–87.5%` |
| `singapore/paper` | `tmyx` | `F5a_verbatim (a=1.0, 5s)` | 169.25 | 5.00 | 77.46 | 0.00 | 23.21 | **274.91 +/- 61.05** (`-23.91%`) | max `37.3256` (`0/5`, LM `0.877`, SR `0.000`) | min `100.0%` | `18.6C` / `23.1–53.4–90.6%` |
| `guangzhou/panel_painting` (`rh30`) | `orig` | `F0` | 113.18 | 5.67 | 98.62 | 14.58 | 23.21 | **255.25** (—) | `0.0000` (`0.906` / `0.011` / `0.000`) | `23.4%` | `21.0C` / `45.1–50.0–51.3%` |
| `guangzhou/panel_painting` (`rh30`) | `orig` | `F6_M3` | 91.46 | 3.71 | 12.44 | 0.19 | 23.21 | **130.99** (`+0.00%`) | `0.0000` (`0.919` / `0.545` / `0.000`) | `100.0%` | `19.8C` / `29.9–52.0–91.0%` |
| `guangzhou/panel_painting` (`rh30`) | `orig` | `F4_A_replay (a=1.0)` | 94.72 | 2.40 | 57.60 | 0.71 | 23.21 | **178.63** (`-36.37%`) | `0.0000` (`0.900` / `0.434` / `0.000`) | `100.0%` | `20.9C` / `29.8–48.3–90.6%` |
| `guangzhou/panel_painting` (`rh30`) | `orig` | `F4_B_sel (F4_homotopy_a0.75)` | 92.21 | 2.60 | 41.99 | 0.43 | 23.21 | **160.43** (`-22.47%`) | `0.0000` (`0.904` / `0.473` / `0.000`) | `100.0%` | `20.7C` / `29.8–49.3–90.0%` |
| `guangzhou/panel_painting` (`rh30`) | `orig` | `F5a_verbatim (a=1.0, 5s)` | 101.52 | 3.56 | 60.54 | 1.10 | 23.21 | **189.93 +/- 10.39** (`-44.99%`) | max `0.0000` (`5/5`, LM `0.894`, SR `0.507`) | min `100.0%` | `20.5C` / `29.5–49.3–96.3%` |
| `guangzhou/panel_painting` (`rh30`) | `tmyx` | `F0` | 116.67 | 4.38 | 97.33 | 16.20 | 23.21 | **257.79** (—) | `0.0000` (`0.906` / `0.014` / `0.000`) | `17.3%` | `21.0C` / `44.5–50.0–50.4%` |
| `guangzhou/panel_painting` (`rh30`) | `tmyx` | `F6_M3 (verbatim old)` | 93.91 | 3.44 | 10.71 | 0.52 | 23.21 | **131.78** (`+0.00%`) | `0.0000` (`0.909` / `0.672` / `0.000`) | `100.0%` | `19.9C` / `29.7–51.7–96.1%` |
| `guangzhou/panel_painting` (`rh30`) | `tmyx` | `F5a_verbatim (a=1.0, 5s)` | 105.63 | 3.53 | 63.28 | 1.82 | 23.21 | **197.46 +/- 10.14** (`-49.84%`) | max `0.0000` (`5/5`, LM `0.893`, SR `0.592`) | min `100.0%` | `20.6C` / `29.7–48.6–96.1%` |
| `guangzhou/paper` | `orig` | `F0` | 113.18 | 5.67 | 98.62 | 14.58 | 23.21 | **255.25** (—) | `0.0000` (`0.868` / `0.000` / `0.000`) | `23.4%` | `21.0C` / `45.1–50.0–51.3%` |
| `guangzhou/paper` | `orig` | `F6_M3` | 88.72 | 3.69 | 2.27 | 0.00 | 23.21 | **117.90** (`+0.00%`) | `37.2835` (`0.914` / `0.000` / `3.828`) | `100.0%` | `19.6C` / `21.3–53.5–94.3%` |
| `guangzhou/paper` | `orig` | `F4_A_replay (a=1.0)` | 92.17 | 2.43 | 38.05 | 0.00 | 23.21 | **155.86** (`-32.20%`) | `0.0000` (`0.876` / `0.000` / `0.087`) | `100.0%` | `20.4C` / `19.1–49.1–88.6%` |
| `guangzhou/paper` | `orig` | `F4_B_sel (F4_s41_baseline)` | 91.02 | 2.38 | 35.51 | 0.00 | 23.21 | **152.13** (`-29.03%`) | `0.0000` (`0.876` / `0.000` / `0.073`) | `100.0%` | `20.5C` / `19.1–49.3–89.0%` |
| `guangzhou/paper` | `orig` | `F5a_verbatim (a=1.0, 5s)` | 100.10 | 3.93 | 42.61 | 0.07 | 23.21 | **169.92 +/- 13.94** (`-44.13%`) | max `14.1930` (`0/5`, LM `0.906`, SR `0.000`) | min `100.0%` | `20.0C` / `20.4–49.7–91.7%` |
| `guangzhou/paper` | `tmyx` | `F0` | 116.67 | 4.38 | 97.33 | 16.20 | 23.21 | **257.79** (—) | `0.0000` (`0.868` / `0.000` / `0.000`) | `17.3%` | `21.0C` / `44.5–50.0–50.4%` |
| `guangzhou/paper` | `tmyx` | `F6_M3 (verbatim old)` | 92.08 | 3.61 | 1.91 | 0.00 | 23.21 | **120.80** (`+0.00%`) | `31.0249` (`0.912` / `0.000` / `3.203`) | `100.0%` | `19.6C` / `17.1–52.9–92.2%` |
| `guangzhou/paper` | `tmyx` | `F5a_verbatim (a=1.0, 5s)` | 103.68 | 3.93 | 42.80 | 0.10 | 23.21 | **173.72 +/- 13.38** (`-43.81%`) | max `18.8385` (`0/5`, LM `0.914`, SR `0.000`) | min `100.0%` | `20.0C` / `15.0–48.8–91.6%` |
| `tampa/panel_painting` | `orig` | `F0` | 112.25 | 5.97 | 79.77 | 18.30 | 23.21 | **239.50** (—) | `0.0000` (`0.906` / `0.013` / `0.000`) | `18.0%` | `21.0C` / `43.7–50.0–50.2%` |
| `tampa/panel_painting` | `orig` | `F6_M3` | 94.62 | 3.29 | 8.64 | 0.00 | 23.21 | **129.76** (`+0.00%`) | `0.0000` (`0.926` / `0.487` / `0.000`) | `100.0%` | `19.8C` / `17.9–51.0–93.5%` |
| `tampa/panel_painting` | `orig` | `F4_A_replay (a=1.0)` | 91.74 | 2.32 | 35.72 | 0.00 | 23.21 | **152.98** (`-17.89%`) | `0.0000` (`0.895` / `0.506` / `0.000`) | `100.0%` | `21.0C` / `15.3–47.8–91.4%` |
| `tampa/panel_painting` | `orig` | `F4_B_sel (F4_s41_baseline)` | 91.41 | 2.27 | 34.08 | 0.00 | 23.21 | **150.96** (`-16.34%`) | `0.0000` (`0.898` / `0.508` / `0.000`) | `100.0%` | `20.9C` / `15.3–47.9–90.6%` |
| `tampa/panel_painting` | `orig` | `F4_DX_sel (F4_homotopy_a0.10)` | 93.54 | 2.97 | 9.80 | 0.00 | 23.21 | **129.52** (`+0.18%`) | `0.0000` (`0.918` / `0.489` / `0.000`) | `100.0%` | `19.9C` / `18.0–50.9–92.7%` |
| `tampa/panel_painting` | `orig` | `F5a_verbatim (a=1.0, 5s)` | 97.51 | 3.24 | 45.91 | 0.00 | 23.21 | **169.87 +/- 19.28** (`-30.91%`) | max `0.0000` (`5/5`, LM `0.882`, SR `0.496`) | min `100.0%` | `20.8C` / `15.4–48.1–95.2%` |
| `tampa/panel_painting` | `tmyx` | `F0` | 114.19 | 4.08 | 80.85 | 16.98 | 23.21 | **239.31** (—) | `0.0000` (`0.906` / `0.017` / `0.000`) | `11.3%` | `21.0C` / `42.2–50.0–50.2%` |
| `tampa/panel_painting` | `tmyx` | `F6_M3 (verbatim old)` | 95.97 | 2.83 | 8.38 | 0.00 | 23.21 | **130.38** (`+0.00%`) | `0.0000` (`0.911` / `0.495` / `0.000`) | `100.0%` | `19.9C` / `22.0–51.4–93.0%` |
| `tampa/panel_painting` | `tmyx` | `F5a_verbatim (a=1.0, 5s)` | 101.12 | 2.85 | 51.77 | 0.00 | 23.21 | **178.95 +/- 20.21** (`-37.25%`) | max `0.0000` (`5/5`, LM `0.879`, SR `0.535`) | min `100.0%` | `20.9C` / `19.1–47.9–94.7%` |
| `tampa/paper` | `orig` | `F0` | 112.25 | 5.97 | 79.77 | 18.30 | 23.21 | **239.50** (—) | `0.0000` (`0.869` / `0.000` / `0.000`) | `18.0%` | `21.0C` / `43.7–50.0–50.2%` |
| `tampa/paper` | `orig` | `F6_M3` | 92.14 | 3.23 | 1.25 | 0.00 | 23.21 | **119.83** (`+0.00%`) | `11.3236` (`0.916` / `0.000` / `1.232`) | `100.0%` | `19.6C` / `17.7–52.1–90.8%` |
| `tampa/paper` | `orig` | `F4_A_replay (a=1.0)` | 95.44 | 2.35 | 33.93 | 0.04 | 23.21 | **154.98** (`-29.33%`) | `1.7235` (`0.900` / `0.000` / `0.272`) | `100.0%` | `20.5C` / `15.1–47.8–91.8%` |
| `tampa/paper` | `orig` | `F4_B_sel (F4_s41_baseline)` | 94.15 | 2.32 | 31.10 | 0.02 | 23.21 | **150.80** (`-25.84%`) | `1.7440` (`0.897` / `0.000` / `0.274`) | `100.0%` | `20.5C` / `15.1–48.1–91.6%` |
| `tampa/paper` | `orig` | `F5a_verbatim (a=1.0, 5s)` | 100.95 | 3.79 | 34.00 | 0.23 | 23.21 | **162.17 +/- 13.85** (`-35.33%`) | max `13.0958` (`0/5`, LM `0.946`, SR `0.000`) | min `100.0%` | `20.0C` / `16.8–48.7–91.3%` |
| `tampa/paper` | `tmyx` | `F0` | 114.19 | 4.08 | 80.85 | 16.98 | 23.21 | **239.31** (—) | `0.0000` (`0.869` / `0.000` / `0.000`) | `11.3%` | `21.0C` / `42.2–50.0–50.2%` |
| `tampa/paper` | `tmyx` | `F6_M3 (verbatim old)` | 94.24 | 2.92 | 1.74 | 0.00 | 23.21 | **122.11** (`+0.00%`) | `16.6306` (`0.911` / `0.000` / `1.763`) | `100.0%` | `19.7C` / `21.9–52.2–91.5%` |
| `tampa/paper` | `tmyx` | `F5a_verbatim (a=1.0, 5s)` | 105.24 | 3.29 | 40.35 | 0.20 | 23.21 | **172.28 +/- 15.41** (`-41.09%`) | max `11.6203` (`0/5`, LM `0.942`, SR `0.000`) | min `100.0%` | `20.1C` / `19.8–48.3–92.1%` |

### 3.2 Full Homotopy Sweep Across `alpha` (Orig Official EPWs, Native Total EUI `kWh/m²`)

| Combo | Series | `0.00` | `0.10` | `0.20` | `0.25` | `0.30` | `0.40` | `0.50` | `0.60` | `0.70` | `0.75` | `0.80` | `0.90` | `1.00` | Selected |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `singapore/panel_painting` | `F4` | 214.7 | 215.0 | 218.0 | 219.6 | 221.4 | 229.9 | 236.9 | 244.6 | 254.9 | 260.1 | 265.0 | 275.2 | 285.7 | `F6_M3` (`+0.00%`) |
| `singapore/panel_painting` | `F5a (5s)` | 214.7 | 216.9 | 220.8 | 223.7 | 227.6 | 236.7 | 248.1 | 262.0 | 277.3 | 285.4 | 294.1 | 310.1 | 325.9 | `a*=0.00` (`+0.00%`) |
| `singapore/paper` | `F4` | 220.9* | 220.6* | 224.6* | 227.2* | 230.8* | 238.2* | 245.7* | 257.0* | 270.6* | 276.2* | 282.3* | 294.8* | 307.0* | `NONE_FEASIBLE` |
| `singapore/paper` | `F5a (5s)` | 220.9* | 220.7* | 221.1* | 221.9* | 223.3* | 227.3* | 232.9* | 239.6* | 246.8* | 250.7* | 254.6* | 262.7* | 270.4* | `NONE_FEASIBLE` |
| `guangzhou/panel_painting` | `F4` | 131.0 | 132.1 | 133.2 | 134.4 | 135.5 | 139.9 | 144.2 | 150.2 | 156.7 | 160.4 | 163.4 | 170.8 | 178.6 | `F6_M3` (`+0.00%`) |
| `guangzhou/panel_painting` | `F5a (5s)` | 131.0 | 131.7 | 133.9 | 135.2 | 136.7 | 140.7 | 146.2 | 153.0 | 161.2 | 165.7 | 170.4 | 180.0 | 189.9 | `a*=0.00` (`+0.00%`) |
| `guangzhou/paper` | `F4` | 117.9* | 117.8* | 118.8* | 119.8* | 120.8* | 122.7* | 126.5* | 130.8* | 136.8* | 139.7* | 142.9* | 149.4* | 155.9 | `F4_s41_baseline` (`F6` infeas.) |
| `guangzhou/paper` | `F5a (5s)` | 117.9* | 117.8* | 118.3* | 119.1* | 120.1* | 122.7* | 126.1* | 130.9* | 137.3* | 141.5* | 146.0* | 157.2* | 169.9* | `NONE_FEASIBLE` |
| `tampa/panel_painting` | `F4` | 129.8 | 129.5 | 129.6 | 129.8 | 130.3 | 132.0 | 133.8 | 136.6 | 140.5 | 142.4 | 145.2 | 149.8 | 153.0 | `F4_homotopy_a0.10` (`+0.18%`) |
| `tampa/panel_painting` | `F5a (5s)` | 129.8 | 129.9 | 130.6 | 131.1 | 131.6 | 133.6 | 136.2 | 140.2 | 145.5 | 148.7 | 152.4 | 160.4 | 169.9 | `a*=0.00` (`+0.00%`) |
| `tampa/paper` | `F4` | 119.8* | 118.9* | 120.0* | 120.9* | 121.5* | 123.5* | 126.5* | 130.2* | 136.2* | 139.3* | 142.5* | 148.7* | 155.0* | `NONE_FEASIBLE` |
| `tampa/paper` | `F5a (5s)` | 119.8* | 119.5* | 119.8* | 120.4* | 121.2* | 123.2* | 125.9* | 129.0* | 133.3* | 136.1* | 139.8* | 149.4* | 162.2* | `NONE_FEASIBLE` |

*Note: `*` marks candidates failing `viol_B <= 1e-3` or `ATL = 100%` on native `CoolReheat`.*

---

## 4. Indoor `T`/`RH` Control Fidelity: Native `CoolReheat` vs `IdealLoads` (PR / S4.5b Item 3)

> Native constant-volume DX (`CoolReheat`) controls indoor `T`/`RH` less tightly than `IdealLoads` (notably experiencing nighttime low-temperature RH drift when `T_air` approaches `10–13 °C` closed-hour bounds and finite-step humidifier lag on zero-deadband `F0`). All preservation violations in Sections 1–3 are recomputed strictly from native `CoolReheat`'s own hourly `T`/`RH`.

| Combo | Year | Strategy | `T` RMSE / MAE / Max `|ΔT|` (°C) | `RH` RMSE / MAE / Max `|ΔRH|` (%RH) | `RH_nat > RH_id + 2%` (zh) | `viol_B` (Native vs Ideal) | `LM_worst` (Nat vs Id) | `MaxSR` (Nat vs Id) |
|---|---|---|---:|---:|---:|---|---|---|
| `singapore/panel_painting` | `orig` | `F0` | 0.04 / 0.00 / 2.46 | 0.08 / 0.02 / 3.9 | 0 | `0.0000` vs `0.0000` | `0.906` vs `0.907` | `0.008` vs `0.000` |
| `singapore/panel_painting` | `orig` | `F6_M3` | 3.61 / 1.80 / 9.50 | 9.99 / 8.02 / 29.5 | 8,501 | `0.0000` vs `0.0000` | `0.912` vs `0.760` | `0.190` vs `0.154` |
| `singapore/panel_painting` | `orig` | `F4_A_replay (a=1.0)` | 4.46 / 2.58 / 17.34 | 9.96 / 7.07 / 49.5 | 16,768 | `0.0000` vs `0.0000` | `0.896` vs `0.799` | `0.160` vs `0.167` |
| `singapore/panel_painting` | `orig` | `F5a_verbatim (s1001)` | 4.65 / 2.63 / 12.57 | 10.31 / 7.94 / 30.7 | 12,289 | `0.0000` vs `0.0000` | `0.953` vs `0.778` | `0.129` vs `0.107` |
| `singapore/panel_painting` | `tmyx` | `F6_M3 (verbatim old)` | 3.63 / 1.82 / 9.50 | 10.32 / 8.26 / 29.7 | 8,766 | `0.0000` vs `0.0000` | `0.906` vs `0.758` | `0.159` vs `0.156` |
| `singapore/paper` | `orig` | `F0` | 0.04 / 0.00 / 2.46 | 0.08 / 0.02 / 3.9 | 0 | `0.0000` vs `0.0000` | `0.869` vs `0.870` | `0.000` vs `0.000` |
| `singapore/paper` | `orig` | `F6_M3` | 3.52 / 1.78 / 9.00 | 9.78 / 7.82 / 30.2 | 8,648 | `12.7609` vs `0.0000` | `0.971` vs `0.768` | `0.000` vs `0.000` |
| `singapore/paper` | `orig` | `F4_A_replay (a=1.0)` | 3.98 / 2.19 / 14.82 | 9.67 / 6.95 / 41.9 | 14,120 | `3.3468` vs `0.0000` | `0.929` vs `0.793` | `0.000` vs `0.000` |
| `singapore/paper` | `orig` | `F5a_verbatim (s1001)` | 4.47 / 2.63 / 13.37 | 10.48 / 7.84 / 32.5 | 12,777 | `10.5916` vs `0.0000` | `1.022` vs `0.800` | `0.000` vs `0.000` |
| `singapore/paper` | `tmyx` | `F6_M3 (verbatim old)` | 3.53 / 1.78 / 9.00 | 10.04 / 8.02 / 30.6 | 8,746 | `16.4289` vs `0.0000` | `0.959` vs `0.765` | `0.000` vs `0.000` |
| `guangzhou/panel_painting` | `orig` | `F0` | 0.05 / 0.01 / 2.72 | 0.12 / 0.01 / 4.9 | 0 | `0.0000` vs `0.0000` | `0.906` vs `0.907` | `0.011` vs `0.000` |
| `guangzhou/panel_painting` | `orig` | `F6_M3` | 2.65 / 0.99 / 10.50 | 10.72 / 8.95 / 29.8 | 3,869 | `0.0000` vs `0.0000` | `0.919` vs `0.755` | `0.545` vs `0.692` |
| `guangzhou/panel_painting` | `orig` | `F4_A_replay (a=1.0)` | 3.27 / 1.65 / 17.29 | 9.28 / 6.42 / 54.3 | 11,466 | `0.0000` vs `0.0000` | `0.900` vs `0.825` | `0.434` vs `0.506` |
| `guangzhou/panel_painting` | `orig` | `F5a_verbatim (s1001)` | 3.54 / 1.69 / 16.49 | 9.26 / 6.81 / 42.5 | 6,324 | `0.0000` vs `0.0000` | `0.914` vs `0.775` | `0.471` vs `0.594` |
| `guangzhou/panel_painting` | `tmyx` | `F6_M3 (verbatim old)` | 2.57 / 0.92 / 10.50 | 10.56 / 8.82 / 30.1 | 3,714 | `0.0000` vs `0.0000` | `0.909` vs `0.753` | `0.672` vs `0.784` |
| `guangzhou/paper` | `orig` | `F0` | 0.05 / 0.01 / 2.72 | 0.12 / 0.01 / 4.9 | 0 | `0.0000` vs `0.0000` | `0.868` vs `0.870` | `0.000` vs `0.000` |
| `guangzhou/paper` | `orig` | `F6_M3` | 0.90 / 0.18 / 8.49 | 11.88 / 10.04 / 37.0 | 1,788 | `37.2835` vs `0.0000` | `0.914` vs `0.760` | `0.000` vs `0.000` |
| `guangzhou/paper` | `orig` | `F4_A_replay (a=1.0)` | 2.64 / 1.22 / 13.99 | 8.68 / 6.51 / 52.5 | 7,957 | `0.0000` vs `0.0000` | `0.876` vs `0.779` | `0.000` vs `0.000` |
| `guangzhou/paper` | `orig` | `F4_DX_sel (F4_s41_baseline)` | 2.49 / 1.12 / 13.05 | 8.36 / 6.43 / 48.9 | 7,542 | `0.0000` vs `0.0000` | `0.876` vs `0.773` | `0.000` vs `0.000` |
| `guangzhou/paper` | `orig` | `F5a_verbatim (s1001)` | 2.42 / 0.99 / 11.92 | 8.70 / 6.79 / 42.2 | 5,204 | `11.8455` vs `0.0000` | `0.906` vs `0.779` | `0.000` vs `0.000` |
| `guangzhou/paper` | `tmyx` | `F6_M3 (verbatim old)` | 0.76 / 0.14 / 8.49 | 11.86 / 10.08 / 34.9 | 1,144 | `31.0249` vs `0.0000` | `0.912` vs `0.758` | `0.000` vs `0.000` |
| `tampa/panel_painting` | `orig` | `F0` | 0.03 / 0.01 / 1.34 | 0.23 / 0.03 / 6.3 | 0 | `0.0000` vs `0.0000` | `0.906` vs `0.907` | `0.013` vs `0.002` |
| `tampa/panel_painting` | `orig` | `F6_M3` | 2.12 / 0.66 / 10.00 | 11.97 / 10.28 / 34.3 | 2,468 | `0.0000` vs `0.0000` | `0.926` vs `0.755` | `0.487` vs `0.558` |
| `tampa/panel_painting` | `orig` | `F4_A_replay (a=1.0)` | 3.07 / 1.39 / 18.04 | 9.39 / 6.75 / 48.9 | 7,860 | `0.0000` vs `0.0000` | `0.895` vs `0.804` | `0.506` vs `0.464` |
| `tampa/panel_painting` | `orig` | `F4_DX_sel (F4_homotopy_a0.10)` | 2.18 / 0.71 / 10.24 | 11.42 / 9.80 / 31.5 | 2,693 | `0.0000` vs `0.0000` | `0.918` vs `0.754` | `0.489` vs `0.539` |
| `tampa/panel_painting` | `orig` | `F5a_verbatim (s1001)` | 2.23 / 0.89 / 12.13 | 7.87 / 6.22 / 41.7 | 4,522 | `0.0000` vs `0.0000` | `0.892` vs `0.782` | `0.496` vs `0.495` |
| `tampa/panel_painting` | `tmyx` | `F6_M3 (verbatim old)` | 2.17 / 0.66 / 10.00 | 12.15 / 10.49 / 35.2 | 2,724 | `0.0000` vs `0.0119` | `0.911` vs `0.741` | `0.495` vs `0.566` |
| `tampa/paper` | `orig` | `F0` | 0.03 / 0.01 / 1.34 | 0.23 / 0.03 / 6.3 | 0 | `0.0000` vs `0.0000` | `0.869` vs `0.870` | `0.000` vs `0.000` |
| `tampa/paper` | `orig` | `F6_M3` | 0.51 / 0.09 / 8.49 | 13.14 / 11.36 / 38.1 | 262 | `11.3236` vs `0.0000` | `0.916` vs `0.756` | `0.000` vs `0.000` |
| `tampa/paper` | `orig` | `F4_A_replay (a=1.0)` | 2.38 / 1.03 / 13.72 | 8.79 / 6.85 / 46.0 | 6,153 | `1.7235` vs `0.0000` | `0.900` vs `0.777` | `0.000` vs `0.000` |
| `tampa/paper` | `orig` | `F5a_verbatim (s1001)` | 2.75 / 1.09 / 15.60 | 9.24 / 7.20 / 37.5 | 4,448 | `10.3077` vs `0.0000` | `0.946` vs `0.779` | `0.000` vs `0.000` |
| `tampa/paper` | `tmyx` | `F6_M3 (verbatim old)` | 0.69 / 0.11 / 8.48 | 13.42 / 11.72 / 38.9 | 557 | `16.6306` vs `0.0115` | `0.911` vs `0.741` | `0.000` vs `0.000` |

### 4.1 Physical Mechanism of Unbuffered `paper` Mould Failure Under Native `CoolReheat`

> Because `F6_M3` allows a wide closed-hour temperature deadband (`t_heat_sp = 10.0 °C`, `t_cool_sp = 18.5 °C`), EnergyPlus's `AirLoopHVAC:UnitarySystem` (`CoolReheat`) lets DX dehumidification overcool the zone down to `10–12 °C` inside the deadband before reheat engages. At `10–12 °C`, even dehumidified air reaches `81–94% RH` (exceeding Sedlbauer `LIM_I`). Buffered `panel_painting` (`tau_surf = 16 h`) filters out overnight spikes (`Mould = 0.000`), whereas unbuffered `paper` (`tau = 0`) accumulates `Mould = 1.23–3.83 > 0.10`. Note also that on Tampa TMYx (`2009–2023`, warmer than TMY3), `IdealLoads` verbatim old `F6_M3` has minor chemical drift (`LM = 0.741 < 0.75`, `viol = 0.012`), whereas native `CoolReheat`'s nighttime overcooling lowers mean `T` enough to raise `LM` to `0.911` (fixing `panel_painting` chemical lifetime while aggravating `paper` mould).

| Combo (`F6_M3`, orig) | `sp_rh_dehum` Range | `Mould_max` (Worst Zone) | Zone-Hours `RH > LIM_I` | `T_air` During `RH > LIM_I` (min / med / max) | `RH` During `RH > LIM_I` (med / max) | In Deadband (`T < T_cool - 0.5 C`) | DX Active (`> 0`) | Reheat Active (`> 0`) |
|---|---|---:|---:|---|---|---:|---:|---:|
| `singapore/paper` | `58.2–61.0%` | **`1.376`** | `1,399` | `10.0` / `11.3` / `16.9 °C` | `81.1%` / `88.4%` | **`100.0%`** | **`100.0%`** | `76.5%` |
| `guangzhou/paper` | `71.0–75.0%` | **`3.828`** | `592` | `10.0` / `12.1` / `17.9 °C` | `85.1%` / `94.3%` | **`100.0%`** | **`100.0%`** | `57.1%` |
| `tampa/paper` | `70.0–71.0%` | **`1.232`** | `168` | `10.1` / `12.2` / `16.4 °C` | `83.8%` / `90.8%` | **`100.0%`** | **`100.0%`** | `63.7%` |

---

## 5. Hourly Breakdown of Extra Reheat & Electricity (Verbatim `F4` & `F5a` vs `F6_M3`)

> Every zone (`5` zones × `8,760 h` = `43,800` zone-hours) has its own independent single-zone `AirLoopHVAC:UnitarySystem`. Partitioning all `43,800` zone-hours into 4 mutually exclusive setpoint-action regimes relative to `F6_M3` (`RH_dehum_sp < F6 - 0.5%`, `T_cool_sp < F6 - 0.25 C` only, `T_cool_sp > F6 + 0.25 C` only, and near-`F6`/carryover) sums strictly to 100.0% of `ΔE_reheat` and `ΔE_total`.

| Combo | Controller | Total `ΔE_tot` (`kWh/m²`) | Total `ΔE_reheat` (`% of ΔE_tot`) | **`RH_dehum` Lowered**: zh (`%`) / `ΔE_reheat` (`%`) / `ΔE_tot` (`%`) | `T_cool` Lowered Only: zh (`%`) / `ΔE_reheat` (`%`) | `T_cool` Raised Only: zh (`%`) / `ΔE_reheat` (`%`) | Near-`F6`/Carryover: zh (`%`) / `ΔE_reheat` (`%`) | Closed-Hour Share of `ΔE_reheat` |
|---|---|---:|---:|---|---|---|---|---:|
| `singapore/panel_painting` | `F4_A_replay` | **`+71.01`** | **`+66.17`** (`93.2%`) | `31,057` (`70.9%`) / **`+69.75`** (`105.4%`) / `+92.86` (`130.8%`) | `124` (`0.3%`) / `-0.15` (`-0.2%`) | `11,347` (`25.9%`) / `-3.24` (`-4.9%`) | `1,272` (`2.9%`) / `-0.20` (`-0.3%`) | `71.4%` (71.4% zh) |
| `singapore/panel_painting` | `F5a_verbatim (5s avg)` | **`+111.23`** | **`+88.58`** (`79.6%`) | `34,536` (`78.8%`) / **`+91.92`** (`103.8%`) / `+122.00` (`109.7%`) | `605` (`1.4%`) / `-1.02` (`-1.1%`) | `5,142` (`11.7%`) / `-1.21` (`-1.4%`) | `3,518` (`8.0%`) / `-1.12` (`-1.3%`) | `19.6%` (71.4% zh) |
| `singapore/paper` | `F4_A_replay` | **`+86.09`** | **`+77.27`** (`89.8%`) | `29,517` (`67.4%`) / **`+82.75`** (`107.1%`) / `+113.59` (`131.9%`) | `40` (`0.1%`) / `-0.01` (`-0.0%`) | `12,532` (`28.6%`) / `-5.34` (`-6.9%`) | `1,711` (`3.9%`) / `-0.12` (`-0.2%`) | `53.3%` (71.4% zh) |
| `singapore/paper` | `F5a_verbatim (5s avg)` | **`+49.52`** | **`+41.01`** (`82.8%`) | `22,577` (`51.5%`) / **`+47.90`** (`116.8%`) / `+66.95` (`135.2%`) | `1,940` (`4.4%`) / `-2.45` (`-6.0%`) | `8,355` (`19.1%`) / `-1.20` (`-2.9%`) | `10,928` (`24.9%`) / `-3.25` (`-7.9%`) | `22.8%` (71.4% zh) |
| `guangzhou/panel_painting` | `F4_A_replay` | **`+47.64`** | **`+45.16`** (`94.8%`) | `23,874` (`54.5%`) / **`+46.65`** (`103.3%`) / `+62.05` (`130.3%`) | `286` (`0.7%`) / `-0.11` (`-0.2%`) | `18,908` (`43.2%`) / `-1.29` (`-2.9%`) | `732` (`1.7%`) / `-0.10` (`-0.2%`) | `67.7%` (71.4% zh) |
| `guangzhou/panel_painting` | `F5a_verbatim (5s avg)` | **`+58.93`** | **`+48.11`** (`81.6%`) | `30,807` (`70.3%`) / **`+48.69`** (`101.2%`) / `+61.84` (`104.9%`) | `1,336` (`3.0%`) / `-0.31` (`-0.6%`) | `8,891` (`20.3%`) / `-0.06` (`-0.1%`) | `2,766` (`6.3%`) / `-0.21` (`-0.4%`) | `17.2%` (71.4% zh) |
| `guangzhou/paper` | `F4_A_replay` | **`+37.96`** | **`+35.77`** (`94.2%`) | `26,310` (`60.1%`) / **`+36.02`** (`100.7%`) / `+48.19` (`127.0%`) | `88` (`0.2%`) / `+0.01` (`0.0%`) | `16,183` (`37.0%`) / `-0.26` (`-0.7%`) | `1,219` (`2.8%`) / `-0.00` (`-0.0%`) | `92.0%` (71.4% zh) |
| `guangzhou/paper` | `F5a_verbatim (5s avg)` | **`+52.03`** | **`+40.34`** (`77.5%`) | `33,250` (`75.9%`) / **`+40.45`** (`100.3%`) / `+55.96` (`107.6%`) | `4` (`0.0%`) / `+0.00` (`0.0%`) | `9,723` (`22.2%`) / `-0.10` (`-0.2%`) | `823` (`1.9%`) / `-0.01` (`-0.0%`) | `41.5%` (71.4% zh) |
| `tampa/panel_painting` | `F4_A_replay` | **`+23.23`** | **`+27.09`** (`116.6%`) | `24,435` (`55.8%`) / **`+28.02`** (`103.4%`) / `+36.73` (`158.1%`) | `229` (`0.5%`) / `-0.00` (`-0.0%`) | `18,384` (`42.0%`) / `-0.69` (`-2.6%`) | `752` (`1.7%`) / `-0.24` (`-0.9%`) | `79.1%` (71.4% zh) |
| `tampa/panel_painting` | `F5a_verbatim (5s avg)` | **`+40.12`** | **`+37.27`** (`92.9%`) | `29,865` (`68.2%`) / **`+37.66`** (`101.0%`) / `+46.47` (`115.8%`) | `780` (`1.8%`) / `-0.32` (`-0.9%`) | `11,597` (`26.5%`) / `-0.08` (`-0.2%`) | `1,557` (`3.5%`) / `+0.01` (`0.0%`) | `35.6%` (71.4% zh) |
| `tampa/paper` | `F4_A_replay` | **`+35.15`** | **`+32.68`** (`93.0%`) | `25,601` (`58.5%`) / **`+32.88`** (`100.6%`) / `+47.01` (`133.8%`) | `205` (`0.5%`) / `+0.03` (`0.1%`) | `16,848` (`38.5%`) / `-0.23` (`-0.7%`) | `1,146` (`2.6%`) / `+0.00` (`0.0%`) | `97.3%` (71.4% zh) |
| `tampa/paper` | `F5a_verbatim (5s avg)` | **`+42.34`** | **`+32.75`** (`77.3%`) | `36,110` (`82.4%`) / **`+32.81`** (`100.2%`) / `+44.72` (`105.6%`) | `75` (`0.2%`) / `+0.00` (`0.0%`) | `6,940` (`15.8%`) / `-0.06` (`-0.2%`) | `675` (`1.5%`) / `-0.01` (`-0.0%`) | `52.3%` (71.4% zh) |

---

## 6. Generated Artifacts

- `results_summary/S4.5b/summary.md`
- `results_summary/S4.5b/s45b_coolreheat_results.json`
- `results_summary/S4.5b/s45b_homotopy_curves.svg`
