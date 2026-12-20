# Task S4.5c: Closed-Hour Heating Floor for Unbuffered Paper Under Native Constant-Volume DX

- **Git Commit**: `4fb4e4f` | **HVAC System**: Identical to S4.5b (`scripts/v2/g3_coolreheat.py` `run_native_coolreheat_case`, `include_humidifier=True`: 5-zone `AirLoopHVAC:UnitarySystem`, `CoolReheat`, single-speed DX `140 W/m²`, `SHR = 0.66`, `COP = 3.2`, `flow = 4.1e-5 m³/s/W`, `Fan:ConstantVolume`, downstream `Humidifier:Steam:Electric` `eta = 1.0`). No HVAC or humidity parameter was altered.
- **Scope**: 3 hot-humid climates (`singapore`, `guangzhou`, `tampa`) × `modern` tier × `paper` (**`F6_M3` ONLY**; no `F4` or `F5a`), plus safety cross-check of the shared heating floor on `panel_painting` (`guangzhou` uses the final `rh_floor = 30%` band).
- **Single Parameter Tested**: Closed-hour heating floor `T_floor` applied exclusively on closed hours (`~opening_hours_mask(..., preconditioning_hours=1)`, identical to F6 construction): `t_heat_sp[closed] = min(max(t_heat_sp[closed], T_floor), t_cool_sp[closed])`. Open hours, cooling setpoints, humidification, and dehumidification setpoints remain unchanged.
- **Baseline Provenance**: Native `F0` and original `F6_M3` (`T_floor = 10 °C`) reference EUIs and Guangzhou `paper` `F4_s41_baseline` are cross-referenced against `results_summary/S4.5b/s45b_coolreheat_results.json` (and `10 °C` is verified identical to `0.00 kWh/m²` while recording closed-hour `T_air` statistics).

## 1. Executive Summary & Honest Verdict

- **Primary Finding (`3 / 3` Climates Restored to Strict Feasibility on Original Official EPWs)**: Raising only the closed-hour heating floor `T_floor` completely eliminates constant-volume DX deadband-overcooling mould (`Mould_max <= 0.10`) while preserving chemical lifetime (`LM_eq >= 0.75`) and visitor comfort (`ATL = 100.0%`) in **all `3 / 3` hot-humid climates**.
- **Actionable Single-Parameter Rule (`T_floor_shared = 17 °C`, Selected Strictly on Original EPWs)**: Enforcing a closed-hour heating floor of **`17 °C`** makes all **`3 / 3`** climates feasible on original official EPWs, retaining **`+39.0%` to `+54.6%`** savings relative to native `F0` (`singapore +39.0%`, `guangzhou +54.6%`, `tampa +50.4%`).
- **Cross-Year TMYx Zero-Tuning Generalization (`paper`)**: Deploying `T_floor_shared = 17 °C` verbatim onto disjoint recent-decade TMYx weather files achieves **`3 / 3`** strictly zero-violation climates (`singapore viol=0.0000`, `guangzhou viol=0.0000`, `tampa viol=0.0000`), retaining **`+39.8%` to `+53.8%`** savings relative to native TMYx `F0`.
- **Buffered `panel_painting` Safety Cross-Check (`T_floor = 17 °C`)**: Applying the exact same `17 °C` closed-hour floor to `panel_painting` `F6_M3` (`guangzhou` `rh>=30%`) remains strictly feasible in **`3 / 3`** orig-year (max `viol_B = 0.0000`) and **`3 / 3`** TMYx climates (max `viol_B = 0.0000`), changing original-year total EUI by **`-4.17` to `+5.09` kWh/m²** vs original `10 °C` `F6_M3`.
- **Per-Climate Optimal vs Shared Floor**: `singapore`: min feasible `15 °C`, lowest-EUI `18 °C` (`219.93` kWh/m², `+40.9%` vs `F0`, TMYx `viol=0.0000`); `guangzhou`: min feasible `17 °C`, lowest-EUI `18 °C` (`115.58` kWh/m², `+54.7%` vs `F0`, TMYx `viol=0.0000`); `tampa`: min feasible `14 °C`, lowest-EUI `16 °C` (`118.79` kWh/m², `+50.4%` vs `F0`, TMYx `viol=0.0000`).
- **Guangzhou `paper` vs S4.5b `F4_s41_baseline` (`152.13` kWh/m²)**: Static `F6_M3` with per-climate floor `18 °C` achieves `115.58` kWh/m² (`+24.0%` vs `F4_s41_baseline`), and shared floor `17 °C` achieves `115.80` kWh/m² (`+23.9%` vs `F4_s41_baseline`), using a single static setpoint parameter with zero dynamic foresight.

---

## 2. Summary Decision Table (Orig Selection -> Zero-Tuning TMYx Test & Panel Painting Check)

| Climate | Native `F0` (S4.5b) | Orig `F6_M3` `10 °C` (`viol_B` / `Mould`) | Per-Climate `T_floor*` (Orig EUI / `vs F0` / TMYx `viol_B`) | Shared Rule `T_floor` (Orig EUI / `vs F0`) | Shared Rule on TMYx (`paper` EUI / `vs F0` / `viol_B`) | Shared Rule on `panel_painting` (Orig `ΔEUI` / `viol_B`, TMYx `viol_B`) |
|---|---:|---|---|---|---|---|
| `singapore` | 372.08 | 220.92 (`v=12.76` / `1.376`) | **`18 °C`** (`219.93`, **`+40.9%`**, TMYx `v=0.0000`) | **`17 °C`** (`226.98`, **`+39.0%`**) | `228.37` (**`+39.8%`**, `v=0.0000` PASS) | `+5.09` kWh/m² (`v=0.0000`), TMYx `v=0.0000` (PASS) |
| `guangzhou` | 255.25 | 117.90 (`v=37.28` / `3.828`) | **`18 °C`** (`115.58`, **`+54.7%`**, TMYx `v=0.0000`) | **`17 °C`** (`115.80`, **`+54.6%`**) | `119.09` (**`+53.8%`**, `v=0.0000` PASS) | `+0.47` kWh/m² (`v=0.0000`), TMYx `v=0.0000` (PASS) |
| `tampa` | 239.50 | 119.83 (`v=11.32` / `1.232`) | **`16 °C`** (`118.79`, **`+50.4%`**, TMYx `v=0.0000`) | **`17 °C`** (`118.91`, **`+50.4%`**) | `120.20` (**`+49.8%`**, `v=0.0000` PASS) | `-4.17` kWh/m² (`v=0.0000`), TMYx `v=0.0000` (PASS) |

---

## 3. Full Closed-Hour Heating Floor Sweep on Original Official EPWs (`paper`, `modern`)

> Every row reports native `CoolReheat` component electricity (`DX`, `PrimHeat`, `Reheat`, `Hum`, `Fan`, `Total`), saving vs native `F0` (cited from `results_summary/S4.5b/s45b_coolreheat_results.json`), `viol_B`, individual damage metrics (`Mould_max`, `LM_eq_worst`, `MaxSR` — N/A for `paper`), `ATL%`, zone-hours with `RH > LIM_I` (out of 43,800), and closed-hour indoor `T_air` min / median. For `guangzhou`, S4.5b's only feasible dynamic candidate (`F4_s41_baseline`) is listed for direct comparison.

| Climate | Case / `T_floor` | DX Cool | PrimHeat | Reheat | Hum | Fan | **Total EUI** | **Sav vs `F0`** | `viol_B` | `Mould` (`<=0.10`) | `LM_worst` (`>=0.75`) | `MaxSR` | `ATL%` | `RH > LIM_I` (zh) | Closed `T_air` min / med (°C) | Feasible? |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---|
| `singapore` | `F0 (S4.5b ref)` | 176.13 | 0.00 | 170.46 | 2.28 | 23.21 | **372.08** | `+0.0%` | `0.0000` | `0.000` | `0.869` | — (`0.000`) | `0.0%` | — | — | Ref (`ATL=0.0%`) |
| `singapore` | `10 °C (orig F6_M3)` | 156.84 | 6.88 | 33.99 | 0.00 | 23.21 | **220.92** | **`+40.6%`** | `12.7609` | `1.376` | `0.971` | — (`0.000`) | `100.0%` | `1,399` | `10.0` / `18.4` | FAIL |
| `singapore` | `11 °C` | 156.06 | 7.30 | 37.06 | 0.00 | 23.21 | **223.63** | **`+39.9%`** | `9.7468` | `1.075` | `0.954` | — (`0.000`) | `100.0%` | `555` | `11.0` / `18.5` | FAIL |
| `singapore` | `12 °C` | 156.97 | 7.67 | 42.41 | 0.00 | 23.21 | **230.26** | **`+38.1%`** | `7.8992` | `0.890` | `0.947` | — (`0.000`) | `100.0%` | `370` | `12.0` / `18.5` | FAIL |
| `singapore` | `13 °C` | 157.78 | 7.14 | 47.75 | 0.00 | 23.21 | **235.88** | **`+36.6%`** | `4.5791` | `0.558` | `0.933` | — (`0.000`) | `100.0%` | `284` | `13.0` / `18.3` | FAIL |
| `singapore` | `14 °C` | 154.75 | 6.17 | 48.58 | 0.00 | 23.21 | **232.71** | **`+37.5%`** | `1.0439` | `0.204` | `0.898` | — (`0.000`) | `100.0%` | `196` | `14.0` / `18.4` | FAIL |
| `singapore` | `15 °C` | 152.43 | 5.23 | 52.54 | 0.00 | 23.21 | **233.41** | **`+37.3%`** | `0.0000` | `0.027` | `0.876` | — (`0.000`) | `100.0%` | `45` | `15.0` / `18.5` | **PASS** |
| `singapore` | `16 °C` | 147.90 | 4.51 | 51.93 | 0.00 | 23.21 | **227.55** | **`+38.8%`** | `0.0000` | `0.001` | `0.851` | — (`0.000`) | `100.0%` | `0` | `16.0` / `18.5` | **PASS** |
| `singapore` | `17 °C` | 146.95 | 4.31 | 52.50 | 0.00 | 23.21 | **226.98** | **`+39.0%`** | `0.0000` | `0.000` | `0.835` | — (`0.000`) | `100.0%` | `0` | `17.0` / `18.4` | **PASS** |
| `singapore` | `18 °C` | 143.65 | 3.69 | 49.39 | 0.00 | 23.21 | **219.93** | **`+40.9%`** | `0.0000` | `0.000` | `0.801` | — (`0.000`) | `100.0%` | `0` | `18.0` / `18.0` | **PASS** |
| `guangzhou` | `F0 (S4.5b ref)` | 113.18 | 5.67 | 98.62 | 14.58 | 23.21 | **255.25** | `+0.0%` | `0.0000` | `0.000` | `0.868` | — (`0.000`) | `23.4%` | — | — | Ref (`ATL=23.4%`) |
| `guangzhou` | `F4_s41_baseline (S4.5b ref)` | 91.02 | 2.38 | 35.51 | 0.00 | 23.21 | **152.13** | **`+40.4%`** | `0.0000` | `0.073` | `0.876` | — (`0.000`) | `100.0%` | — | — | **PASS** |
| `guangzhou` | `10 °C (orig F6_M3)` | 88.72 | 3.69 | 2.27 | 0.00 | 23.21 | **117.90** | **`+53.8%`** | `37.2835` | `3.828` | `0.914` | — (`0.000`) | `100.0%` | `592` | `10.0` / `18.5` | FAIL |
| `guangzhou` | `11 °C` | 88.41 | 3.69 | 2.43 | 0.00 | 23.21 | **117.74** | **`+53.9%`** | `22.8474` | `2.385` | `0.906` | — (`0.000`) | `100.0%` | `557` | `11.0` / `18.5` | FAIL |
| `guangzhou` | `12 °C` | 88.28 | 3.69 | 2.65 | 0.00 | 23.21 | **117.83** | **`+53.8%`** | `16.3093` | `1.731` | `0.902` | — (`0.000`) | `100.0%` | `506` | `12.0` / `18.5` | FAIL |
| `guangzhou` | `13 °C` | 88.09 | 3.64 | 2.90 | 0.00 | 23.21 | **117.83** | **`+53.8%`** | `9.4118` | `1.041` | `0.897` | — (`0.000`) | `100.0%` | `423` | `13.0` / `18.5` | FAIL |
| `guangzhou` | `14 °C` | 87.79 | 3.58 | 3.12 | 0.00 | 23.21 | **117.70** | **`+53.9%`** | `5.1399` | `0.614` | `0.889` | — (`0.000`) | `100.0%` | `241` | `14.0` / `18.5` | FAIL |
| `guangzhou` | `15 °C` | 87.57 | 3.57 | 3.14 | 0.00 | 23.21 | **117.49** | **`+54.0%`** | `2.6484` | `0.365` | `0.882` | — (`0.000`) | `100.0%` | `136` | `15.0` / `18.5` | FAIL |
| `guangzhou` | `16 °C` | 86.87 | 3.47 | 2.56 | 0.00 | 23.21 | **116.12** | **`+54.5%`** | `0.4941` | `0.149` | `0.873` | — (`0.000`) | `100.0%` | `100` | `16.0` / `18.5` | FAIL |
| `guangzhou` | `17 °C` | 86.76 | 3.56 | 2.27 | 0.00 | 23.21 | **115.80** | **`+54.6%`** | `0.0000` | `0.054` | `0.871` | — (`0.000`) | `100.0%` | `60` | `17.0` / `18.5` | **PASS** |
| `guangzhou` | `18 °C` | 86.54 | 3.97 | 1.85 | 0.00 | 23.21 | **115.58** | **`+54.7%`** | `0.0000` | `0.010` | `0.866` | — (`0.000`) | `100.0%` | `26` | `18.0` / `18.5` | **PASS** |
| `tampa` | `F0 (S4.5b ref)` | 112.25 | 5.97 | 79.77 | 18.30 | 23.21 | **239.50** | `+0.0%` | `0.0000` | `0.000` | `0.869` | — (`0.000`) | `18.0%` | — | — | Ref (`ATL=18.0%`) |
| `tampa` | `10 °C (orig F6_M3)` | 92.14 | 3.23 | 1.25 | 0.00 | 23.21 | **119.83** | **`+50.0%`** | `11.3236` | `1.232` | `0.916` | — (`0.000`) | `100.0%` | `168` | `10.0` / `18.5` | FAIL |
| `tampa` | `11 °C` | 91.93 | 3.15 | 1.25 | 0.00 | 23.21 | **119.54** | **`+50.1%`** | `5.6066` | `0.661` | `0.912` | — (`0.000`) | `100.0%` | `129` | `11.1` / `18.5` | FAIL |
| `tampa` | `12 °C` | 91.85 | 3.13 | 1.30 | 0.00 | 23.21 | **119.48** | **`+50.1%`** | `2.9223` | `0.392` | `0.909` | — (`0.000`) | `100.0%` | `116` | `12.1` / `18.5` | FAIL |
| `tampa` | `13 °C` | 91.77 | 3.11 | 1.38 | 0.00 | 23.21 | **119.46** | **`+50.1%`** | `0.5000` | `0.150` | `0.907` | — (`0.000`) | `100.0%` | `85` | `13.0` / `18.5` | FAIL |
| `tampa` | `14 °C` | 91.66 | 3.07 | 1.47 | 0.00 | 23.21 | **119.41** | **`+50.1%`** | `0.0000` | `0.053` | `0.902` | — (`0.000`) | `100.0%` | `26` | `14.0` / `18.5` | **PASS** |
| `tampa` | `15 °C` | 91.48 | 3.09 | 1.32 | 0.00 | 23.21 | **119.10** | **`+50.3%`** | `0.0000` | `0.011` | `0.898` | — (`0.000`) | `100.0%` | `12` | `15.0` / `18.5` | **PASS** |
| `tampa` | `16 °C` | 91.28 | 3.18 | 1.12 | 0.00 | 23.21 | **118.79** | **`+50.4%`** | `0.0000` | `0.001` | `0.894` | — (`0.000`) | `100.0%` | `1` | `16.0` / `18.5` | **PASS** |
| `tampa` | `17 °C` | 91.23 | 3.51 | 0.96 | 0.00 | 23.21 | **118.91** | **`+50.4%`** | `0.0000` | `0.000` | `0.893` | — (`0.000`) | `100.0%` | `0` | `17.0` / `18.5` | **PASS** |
| `tampa` | `18 °C` | 91.15 | 4.26 | 0.71 | 0.00 | 23.21 | **119.32** | **`+50.2%`** | `0.0000` | `0.000` | `0.891` | — (`0.000`) | `100.0%` | `0` | `17.9` / `18.5` | **PASS** |

---

## 4. Cross-Year Zero-Tuning Verification on Recent-Decade TMYx (`paper`)

> Both per-climate `T_floor*` and shared `T_floor_shared` were frozen from Section 3 (original EPWs) and applied verbatim to disjoint TMYx weather files without re-selection.

| Climate | Case / `T_floor` | DX Cool | PrimHeat | Reheat | Hum | Fan | **Total EUI** | **Sav vs TMYx `F0`** | `viol_B` | `Mould` (`<=0.10`) | `LM_worst` (`>=0.75`) | `MaxSR` | `ATL%` | `RH > LIM_I` (zh) | Closed `T_air` min / med (°C) | Feasible? |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---|
| `singapore` | `TMYx F0 (S4.5b ref)` | 178.91 | 0.00 | 173.97 | 3.21 | 23.21 | **379.30** | `+0.0%` | `0.0000` | `0.000` | `0.869` | — (`0.000`) | `0.0%` | — | — | Ref (`ATL=0.0%`) |
| `singapore` | `10 °C (orig F6_M3)` | 158.06 | 6.10 | 34.50 | 0.00 | 23.21 | **221.86** | **`+41.5%`** | `16.4289` | `1.743` | `0.959` | — (`0.000`) | `100.0%` | `1,690` | `10.0` / `18.4` | FAIL |
| `singapore` | `18 °C (per-climate)` | 145.40 | 3.42 | 50.88 | 0.00 | 23.21 | **222.91** | **`+41.2%`** | `0.0000` | `0.000` | `0.796` | — (`0.000`) | `100.0%` | `0` | `18.0` / `18.1` | **PASS** |
| `singapore` | `17 °C (shared rule)` | 148.13 | 3.88 | 53.15 | 0.00 | 23.21 | **228.37** | **`+39.8%`** | `0.0000` | `0.000` | `0.826` | — (`0.000`) | `100.0%` | `0` | `17.0` / `18.4` | **PASS** |
| `guangzhou` | `TMYx F0 (S4.5b ref)` | 116.67 | 4.38 | 97.33 | 16.20 | 23.21 | **257.79** | `+0.0%` | `0.0000` | `0.000` | `0.868` | — (`0.000`) | `17.3%` | — | — | Ref (`ATL=17.3%`) |
| `guangzhou` | `10 °C (orig F6_M3)` | 92.08 | 3.61 | 1.91 | 0.00 | 23.21 | **120.80** | **`+53.1%`** | `31.0249` | `3.203` | `0.912` | — (`0.000`) | `100.0%` | `427` | `10.0` / `18.5` | FAIL |
| `guangzhou` | `18 °C (per-climate)` | 90.29 | 3.91 | 1.46 | 0.00 | 23.21 | **118.87** | **`+53.9%`** | `0.0000` | `0.003` | `0.868` | — (`0.000`) | `100.0%` | `7` | `18.0` / `18.5` | **PASS** |
| `guangzhou` | `17 °C (shared rule)` | 90.51 | 3.47 | 1.90 | 0.00 | 23.21 | **119.09** | **`+53.8%`** | `0.0000` | `0.022` | `0.873` | — (`0.000`) | `100.0%` | `20` | `17.0` / `18.5` | **PASS** |
| `tampa` | `TMYx F0 (S4.5b ref)` | 114.19 | 4.08 | 80.85 | 16.98 | 23.21 | **239.31** | `+0.0%` | `0.0000` | `0.000` | `0.869` | — (`0.000`) | `11.3%` | — | — | Ref (`ATL=11.3%`) |
| `tampa` | `10 °C (orig F6_M3)` | 94.24 | 2.92 | 1.74 | 0.00 | 23.21 | **122.11** | **`+49.0%`** | `16.6306` | `1.763` | `0.911` | — (`0.000`) | `100.0%` | `324` | `10.0` / `18.5` | FAIL |
| `tampa` | `16 °C (per-climate)` | 92.83 | 2.78 | 1.53 | 0.00 | 23.21 | **120.34** | **`+49.7%`** | `0.0000` | `0.013` | `0.882` | — (`0.000`) | `100.0%` | `16` | `16.0` / `18.5` | **PASS** |
| `tampa` | `17 °C (shared rule)` | 92.79 | 2.84 | 1.37 | 0.00 | 23.21 | **120.20** | **`+49.8%`** | `0.0000` | `0.002` | `0.879` | — (`0.000`) | `100.0%` | `6` | `17.0` / `18.5` | **PASS** |

---

## 5. Safety Cross-Check on Buffered `panel_painting` (`F6_M3`, Orig & TMYx)

> Applies the exact shared closed-hour heating floor (`T_floor = 17 °C`) to all 3 hot-humid climates' `panel_painting` `F6_M3` (`guangzhou` uses `rh_floor = 30%`) on both original official EPWs and recent-decade TMYx EPWs. For `panel_painting`, `RH > LIM_I` is reported on the active `tau_surf = 34.4 h` surface channel (`zh_rh_active_gt_lim`; air-channel counts are also stored in JSON).

| Climate | Year | Case | DX Cool | PrimHeat | Reheat | Hum | Fan | **Total EUI** (`Δ vs 10 °C`) | **Sav vs `F0`** | `viol_B` | `Mould` | `LM_worst` | `MaxSR` | `ATL%` | `RH_surf > LIM_I` (zh) | Closed `T_air` min / med (°C) | Feasible? |
|---|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `singapore` | `orig` | `10 °C (S4.5b F6_M3)` | 153.45 | 6.12 | 31.90 | 0.00 | 23.21 | **214.68** (—) | **`+42.3%`** | `0.0000` | `0.000` | `0.912` | `0.190` | `100.0%` | `0` | `10.0` / `18.5` | **PASS** |
| `singapore` | `orig` | `17 °C (shared rule)` | 143.10 | 3.73 | 49.74 | 0.00 | 23.21 | **219.77** (`+5.09`) | **`+40.9%`** | `0.0000` | `0.000` | `0.815` | `0.188` | `100.0%` | `0` | `17.0` / `18.5` | **PASS** |
| `singapore` | `tmyx` | `10 °C (S4.5b F6_M3)` | 154.85 | 5.33 | 32.28 | 0.00 | 23.21 | **215.66** (—) | **`+43.1%`** | `0.0000` | `0.000` | `0.906` | `0.159` | `100.0%` | `0` | `10.0` / `18.5` | **PASS** |
| `singapore` | `tmyx` | `17 °C (shared rule)` | 144.48 | 3.39 | 50.58 | 0.00 | 23.21 | **221.65** (`+5.99`) | **`+41.6%`** | `0.0000` | `0.000` | `0.812` | `0.169` | `100.0%` | `0` | `17.0` / `18.5` | **PASS** |
| `guangzhou` | `orig` | `10 °C (S4.5b F6_M3)` | 91.46 | 3.71 | 12.44 | 0.19 | 23.21 | **130.99** (—) | **`+48.7%`** | `0.0000` | `0.000` | `0.919` | `0.545` | `100.0%` | `0` | `10.0` / `19.5` | **PASS** |
| `guangzhou` | `orig` | `17 °C (shared rule)` | 86.23 | 2.98 | 18.89 | 0.16 | 23.21 | **131.46** (`+0.47`) | **`+48.5%`** | `0.0000` | `0.000` | `0.865` | `0.560` | `100.0%` | `0` | `17.0` / `19.8` | **PASS** |
| `guangzhou` | `tmyx` | `10 °C (S4.5b F6_M3)` | 93.91 | 3.44 | 10.71 | 0.52 | 23.21 | **131.78** (—) | **`+48.9%`** | `0.0000` | `0.000` | `0.909` | `0.672` | `100.0%` | `0` | `10.0` / `19.6` | **PASS** |
| `guangzhou` | `tmyx` | `17 °C (shared rule)` | 88.85 | 2.78 | 17.23 | 0.50 | 23.21 | **132.56** (`+0.78`) | **`+48.6%`** | `0.0000` | `0.000` | `0.857` | `0.616` | `100.0%` | `0` | `17.0` / `19.9` | **PASS** |
| `tampa` | `orig` | `10 °C (S4.5b F6_M3)` | 94.62 | 3.29 | 8.64 | 0.00 | 23.21 | **129.76** (—) | **`+45.8%`** | `0.0000` | `0.000` | `0.926` | `0.487` | `100.0%` | `0` | `10.0` / `19.5` | **PASS** |
| `tampa` | `orig` | `17 °C (shared rule)` | 89.05 | 3.10 | 10.24 | 0.00 | 23.21 | **125.59** (`-4.17`) | **`+47.6%`** | `0.0000` | `0.000` | `0.875` | `0.502` | `100.0%` | `0` | `16.9` / `19.5` | **PASS** |
| `tampa` | `tmyx` | `10 °C (S4.5b F6_M3)` | 95.97 | 2.83 | 8.38 | 0.00 | 23.21 | **130.38** (—) | **`+45.5%`** | `0.0000` | `0.000` | `0.911` | `0.495` | `100.0%` | `0` | `10.0` / `19.5` | **PASS** |
| `tampa` | `tmyx` | `17 °C (shared rule)` | 90.38 | 2.44 | 10.62 | 0.00 | 23.21 | **126.65** (`-3.73`) | **`+47.1%`** | `0.0000` | `0.000` | `0.863` | `0.495` | `100.0%` | `0` | `17.0` / `19.5` | **PASS** |

---

## 6. Physical Mechanism & Mould-vs-Chemical Trade-off

1. **Why Constant-Volume DX Overcooling Triggers Paper Mould at `T_floor = 10 °C`**: Under `F6_M3` (`t_cool_sp = 18.5–19.0 °C` closed, `t_heat_sp = 10.0 °C` closed), constant-volume DX dehumidification (`SHR = 0.66`) pulls closed-hour zone air down to `10.0 °C` before `SuppReheat` engages (`RH > LIM_I` reaches `1,399` zh in `singapore`, `592` zh in `guangzhou`, and `168` zh in `tampa`). At `10 °C`, saturation vapor pressure is nearly half that at `18 °C`, driving surface air into the high-RH germination regime on unbuffered `paper`.
2. **Why Raising `T_floor` to `17–18 °C` Can Be Energy-Neutral or Net Energy-Saving**: Holding closed-hour air warmer elevates saturation vapor pressure and eliminates wasted subcooling of building thermal mass plus morning `PrimHeat` warm-up spikes. In `singapore`, total EUI initially rises to a local peak at `13 °C` (`235.88` kWh/m²) while overcooling persists, then falls to `219.93` kWh/m² at `18 °C` (lower than the infeasible `10 °C` baseline `220.92` kWh/m²) because `DX Cool` changes by `-13.19` kWh/m² and `PrimHeat` changes by `-3.19` kWh/m². In `guangzhou` and `tampa`, preventing overcooling changes total EUI at `T_floor = 17 °C` by `-2.10` and `-0.92` kWh/m² vs `10 °C`.
3. **Double-Safe Window (`Mould` vs Chemical `LM_eq`)**: Raising `T_floor` monotonically suppresses mould while modestly lowering chemical lifetime (`LM_worst`). At the shared rule `T_floor = 17 °C`, all 3 climates remain inside both Layer B boundaries on both original and TMYx years (`Mould_max <= 0.054` orig / `0.022` TMYx vs `0.10` limit; `LM_worst >= 0.835` orig / `0.826` TMYx vs `0.75` limit).

---

## 7. Generated Artifacts

- `results_summary/S4.5c/summary.md`
- `results_summary/S4.5c/s45c_heating_floor_results.json`
- `results_summary/S4.5c/s45c_heating_floor_curves.svg`
