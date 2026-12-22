# Task S4.6: Future Climate (2050s: CMIP6 SSP2-4.5 & SSP5-8.5) Conservation–Energy Frontier Shift

- **Git Commit**: `fac83e5` | **Authoritative Energy Metric**: EnergyPlus 23.2 Layer B with coil dehumidification reheat (`eplus/reheat.py`, consistent with S4.5 PR #27 & `docs/DECISIONS.md` 2026-12-14); no-reheat IdealLoads EUI is also recorded in JSON.
- **Climate Data Provenance**: World Bank Climate Change Knowledge Portal: Projected Climate Data, CMIP6 0.25-Degree (CMIP6-x0.25) (DOI: `https://doi.org/10.57966/b54h-7s87`, license: Creative Commons Zero (CC0) / CMIP6 Terms of Use; downscaling: NASA NEX-GDDP-CMIP6, Thrasher et al., 2022, *Sci. Data* 9:262; multi-model ensemble-all median + p10/p90 spread at `0.25° × 0.25°` for `2040-2059` relative to `1995-2014`).
- **Morphing Methodology**: Belcher et al. (2005) shift-and-stretch (`Belcher, S. E., Hacker, J. N., & Powell, D. S. (2005). Constructing design weather data for future climates. Building Services Engineering Research and Technology, 26(1), 49-61. https://doi.org/10.1191/0143624405bt112oa`): monthly shift+stretch on dry-bulb (`tas`, `tasmax`, `tasmin`), additive monthly shift on relative humidity (`hurs`) with exact Magnus dew-point inversion, monthly fractional stretch on shortwave radiation (`rsds` applied to `GHI`/`DNI`/`DHI`), and additive shift on horizontal infrared (`rlds`). Deep ground schedule (`Site:GroundTemperature:BuildingSurface`) is held identical to S4.1–S4.5 to isolate atmospheric forcing (noted as a limitation).
- **Scope**: All **6 climates** (`singapore`, `guangzhou`, `tampa`, `amsterdam`, `chicago`, `golden` — 2× the 3-city minimum) × **2 CMIP6 pathways** (`SSP2-4.5`, `SSP5-8.5`) × `modern` tier (`guangzhou/panel_painting` retains `rh_floor = 30%`).

## 1. Executive Summary — How the Conservation–Energy Frontier Shifts by 2050

- **Divergent Regional Energy Shift (`F0` & Adapted `F6_M3`, Layer B With Reheat)**:
  - **Hot-humid climates (`singapore`, `guangzhou`, `tampa`)**: Warming (`+1.07` to `+1.92 °C`) coupled with near-constant RH raises outdoor specific humidity by Clausius-Clapeyron moistening, pushing `F0` EUI **up** by `+4.2` to `+7.0` kWh/m² under `SSP2-4.5` and **`+6.0` to `+9.4` kWh/m²** under `SSP5-8.5`. Adapted `F6_M3` (`panel_painting`) increases by **`+12.1` to `+14.6` kWh/m²** under `SSP5-8.5`.
  - **Temperate, cold & semi-arid climates (`amsterdam`, `chicago`, `golden`)**: Milder winters offset warmer summers, shifting `F0` by **`-10.3` to `-4.0` kWh/m²** and adapted `F6_M3` (`panel_painting`) by **`+0.9` to `+2.0` kWh/m²** under `SSP5-8.5`.
- **Frozen Present-Day Policies Under 2050 Climate (Zero Recalibration)**: Leaving present-day `F6_M3` untouched causes **`16 / 24`** combinations (`6 cities × 4 core organic profiles`) to violate Layer B conservation limits under `SSP2-4.5` and **`16 / 24`** under `SSP5-8.5` (primarily chemical `LM < 0.75` and/or mechanical strain shifts). Frozen present-day causal `F5a` DPC policies achieve **`29 / 30`** feasible seeds under `SSP2-4.5` and **`29 / 30`** under `SSP5-8.5`.
- **2050-Adapted Frontier Restores Strict Feasibility (`F6_M3_2050` & `F4_2050`)**: Re-calibrating `F6_M3` on 2050 weather restores strict feasibility (`viol_B <= 1e-3`, `ATL = 100%`) on **`24 / 24`** (`SSP2-4.5`) and **`24 / 24`** (`SSP5-8.5`) combinations. Across all 3 hot-humid climates × `panel_painting` & `paper`, 2050-adapted `F4_B_selected` passes **`12 / 12`** cases strictly (`viol_B <= 1e-3`, `ATL = 100%`) and retains **`+6.8%` to `+17.2%`** (`SSP2-4.5`) and **`+5.3%` to `+16.8%`** (`SSP5-8.5`) dynamic savings over `F6_M3_2050`.
- **Native Constant-Volume DX `17 °C` Rule Resilience (S4.5c Bridge)**: Under 2050 `SSP2-4.5` & `SSP5-8.5`, S4.5c's `T_floor = 17 °C` rule paired with 2050-adapted `F6_M3_2050` remains strictly zero-violation in **`6 / 6`** `paper` and **`6 / 6`** `panel_painting` cases (vs **`4 / 6`** when paired with unadapted frozen present `F6_M3`).

---

## 2. 2050 Future Weather Registry & Meteorological Shifts (`2040–2059` vs `1995–2014`)

| Climate | Köppen | Grid (`lat, lon`) | Scenario | Morphed EPW (`SHA256` prefix) | `ΔT_mean` (`p10..p90`, °C) | `T_mean` (°C) | `ΔRH` (%pt) | `ΔW` (%) | `GHI_mean` (W/m²) | Kramer `ΔATL` (°C) |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|
| `singapore` | `Af` | `(1.25, 104.00)` | `SSP245` | `S46_singapore_ssp245_2040-2059.epw` (`623f9dd71a`) | `+1.07` (`+0.67..+1.56`) | 27.5 → **28.5** | `+0.00` | **`+6.7%`** | 191 → 193 | `+0.19` |
| `singapore` | `Af` | `(1.25, 104.00)` | `SSP585` | `S46_singapore_ssp585_2040-2059.epw` (`8fe89ed67f`) | `+1.44` (`+0.92..+2.05`) | 27.5 → **28.9** | `+0.00` | **`+9.1%`** | 191 → 191 | `+0.25` |
| `guangzhou` | `Cwa` | `(23.25, 113.25)` | `SSP245` | `S46_guangzhou_ssp245_2040-2059.epw` (`571060f178`) | `+1.43` (`+0.75..+2.10`) | 22.2 → **23.7** | `-0.67` | **`+7.8%`** | 130 → 138 | `+0.25` |
| `guangzhou` | `Cwa` | `(23.25, 113.25)` | `SSP585` | `S46_guangzhou_ssp585_2040-2059.epw` (`5ce1d3b6f9`) | `+1.92` (`+1.19..+2.67`) | 22.2 → **24.1** | `-0.84` | **`+10.8%`** | 130 → 139 | `+0.34` |
| `tampa` | `Cfa` | `(28.00, -82.50)` | `SSP245` | `S46_tampa_ssp245_2040-2059.epw` (`eba1ad09da`) | `+1.33` (`+0.69..+1.97`) | 22.3 → **23.6** | `+0.08` | **`+8.7%`** | 207 → 208 | `+0.23` |
| `tampa` | `Cfa` | `(28.00, -82.50)` | `SSP585` | `S46_tampa_ssp585_2040-2059.epw` (`16e3379579`) | `+1.75` (`+0.94..+2.51`) | 22.3 → **24.0** | `-0.17` | **`+11.1%`** | 207 → 208 | `+0.31` |
| `amsterdam` | `Cfb` | `(52.25, 4.75)` | `SSP245` | `S46_amsterdam_ssp245_2040-2059.epw` (`1d2850dfaf`) | `+1.09` (`+0.28..+1.98`) | 10.0 → **11.1** | `+0.00` | **`+7.9%`** | 112 → 115 | `+0.19` |
| `amsterdam` | `Cfb` | `(52.25, 4.75)` | `SSP585` | `S46_amsterdam_ssp585_2040-2059.epw` (`7d1997138f`) | `+1.42` (`+0.56..+2.54`) | 10.0 → **11.4** | `-0.17` | **`+10.0%`** | 112 → 115 | `+0.25` |
| `chicago` | `Dfa` | `(42.00, -88.00)` | `SSP245` | `S46_chicago_ssp245_2040-2059.epw` (`04d580b7da`) | `+2.10` (`+1.01..+3.30`) | 10.0 → **12.1** | `-1.09` | **`+12.1%`** | 161 → 163 | `+0.37` |
| `chicago` | `Dfa` | `(42.00, -88.00)` | `SSP585` | `S46_chicago_ssp585_2040-2059.epw` (`86d056f9ef`) | `+2.59` (`+1.53..+4.26`) | 10.0 → **12.6** | `-1.16` | **`+15.8%`** | 161 → 162 | `+0.45` |
| `golden` | `BSk` | `(39.75, -105.25)` | `SSP245` | `S46_golden_ssp245_2040-2059.epw` (`f114a78f89`) | `+1.85` (`+0.95..+2.88`) | 9.8 → **11.6** | `-0.92` | **`+10.6%`** | 185 → 185 | `+0.32` |
| `golden` | `BSk` | `(39.75, -105.25)` | `SSP585` | `S46_golden_ssp585_2040-2059.epw` (`4acd3c7db8`) | `+2.31` (`+1.39..+3.58`) | 9.8 → **12.1** | `-1.18` | **`+13.4%`** | 185 → 184 | `+0.41` |

---

## 3. Air Baselines Shift Across All 6 Climates (`modern`, Layer B With Reheat, kWh/m²)

| Climate | Scenario | `F0` (`Δ vs Pres`) | `F2_A1_ATL` (`LM_panel` / `LM_paper`) | `F2_Bizot_ATL` (`LM_panel` / `LM_paper`) | `F3_A1` (`LM_panel` / `LM_paper`) |
|---|---|---:|---|---|---|
| `singapore` | `Present` | **172.9** (—) | 135.0 (`0.456` / `0.367`) | 144.1 (`0.520` / `0.429`) | 136.9 (`0.452` / `0.362`) |
| `singapore` | `SSP2-4.5` | **179.9** (`+7.0`) | 144.4 (`0.443` / `0.352`) | 151.8 (`0.512` / `0.420`) | 146.5 (`0.438` / `0.347`) |
| `singapore` | `SSP5-8.5` | **182.3** (`+9.4`) | 147.5 (`0.439` / `0.348`) | 154.1 (`0.510` / `0.418`) | 149.6 (`0.433` / `0.342`) |
| `guangzhou` | `Present` | **136.5** (—) | 93.9 (`0.567` / `0.477`) | 90.6 (`0.621` / `0.532`) | 95.5 (`0.554` / `0.464`) |
| `guangzhou` | `SSP2-4.5` | **140.7** (`+4.2`) | 100.2 (`0.539` / `0.447`) | 98.0 (`0.599` / `0.509`) | 101.5 (`0.525` / `0.434`) |
| `guangzhou` | `SSP5-8.5` | **142.6** (`+6.0`) | 102.1 (`0.530` / `0.437`) | 100.5 (`0.592` / `0.501`) | 103.4 (`0.516` / `0.424`) |
| `tampa` | `Present` | **143.5** (—) | 97.2 (`0.565` / `0.479`) | 92.9 (`0.619` / `0.532`) | 97.7 (`0.551` / `0.466`) |
| `tampa` | `SSP2-4.5` | **149.2** (`+5.7`) | 104.5 (`0.539` / `0.450`) | 102.0 (`0.598` / `0.509`) | 105.2 (`0.524` / `0.436`) |
| `tampa` | `SSP5-8.5` | **150.7** (`+7.2`) | 106.3 (`0.532` / `0.442`) | 104.3 (`0.593` / `0.503`) | 107.1 (`0.516` / `0.427`) |
| `amsterdam` | `Present` | **129.4** (—) | 56.0 (`1.003` / `0.974`) | 38.4 (`0.978` / `0.957`) | 64.3 (`1.001` / `0.961`) |
| `amsterdam` | `SSP2-4.5` | **126.7** (`-2.7`) | 56.5 (`0.933` / `0.894`) | 39.7 (`0.925` / `0.894`) | 63.9 (`0.930` / `0.883`) |
| `amsterdam` | `SSP5-8.5` | **125.4** (`-4.0`) | 56.5 (`0.916` / `0.874`) | 39.7 (`0.911` / `0.878`) | 63.6 (`0.912` / `0.863`) |
| `chicago` | `Present` | **169.6** (—) | 79.3 (`1.008` / `0.935`) | 73.6 (`0.962` / `0.901`) | 89.1 (`0.984` / `0.906`) |
| `chicago` | `SSP2-4.5` | **160.3** (`-9.3`) | 79.0 (`0.927` / `0.841`) | 71.1 (`0.905` / `0.829`) | 88.4 (`0.903` / `0.813`) |
| `chicago` | `SSP5-8.5` | **159.3** (`-10.3`) | 79.6 (`0.907` / `0.817`) | 71.3 (`0.891` / `0.812`) | 89.0 (`0.882` / `0.788`) |
| `golden` | `Present` | **155.3** (—) | 72.8 (`1.315` / `1.246`) | 68.7 (`1.118` / `1.063`) | 83.5 (`1.282` / `1.200`) |
| `golden` | `SSP2-4.5` | **146.7** (`-8.6`) | 71.9 (`1.215` / `1.127`) | 65.0 (`1.059` / `0.991`) | 81.8 (`1.197` / `1.098`) |
| `golden` | `SSP5-8.5` | **144.9** (`-10.3`) | 71.7 (`1.190` / `1.098`) | 64.2 (`1.044` / `0.973`) | 81.4 (`1.175` / `1.073`) |

---

## 4. Conservation–Energy Frontier Shift: Frozen Present `F6_M3` vs 2050-Adapted `F6_M3_2050` (All 6 Climates × 4 Core Organic Profiles)

> Authoritative Layer B electricity with reheat (kWh/m²). `Frozen` evaluates present-day `F6_M3` verbatim on 2050 weather (zero recalibration); `Adapted` recalibrates `F6_M3` on 2050 weather via Layer A + Layer B M3 refinement. `guangzhou/panel_painting` retains `rh_floor = 30%`.

| Climate | Profile | Present `F6_M3` (`vs F0`) | `SSP2-4.5` Frozen (`viol` / `LM` / `SR`) | `SSP2-4.5` Adapted (`Δ vs Pres`, `vs F0`, `viol`) | `SSP5-8.5` Frozen (`viol` / `LM` / `SR`) | `SSP5-8.5` Adapted (`Δ vs Pres`, `vs F0`, `viol`) |
|---|---|---:|---|---|---|---|
| `singapore` | `panel_painting` | 134.8 (`+22.0%`) | 144.2 (PASS: `v=0.000` / `LM=0.755` / `SR=0.16`) | **143.6** (`+8.8`, `+20.2%`, `v=0.0000` PASS) | 147.5 (PASS: `v=0.000` / `LM=0.753` / `SR=0.16`) | **146.9** (`+12.1`, `+19.4%`, `v=0.0000` PASS) |
| `singapore` | `paper` | 138.4 (`+20.0%`) | 147.6 (PASS: `v=0.000` / `LM=0.760` / `SR=0.00`) | **148.8** (`+10.5`, `+17.3%`, `v=0.0000` PASS) | 150.8 (PASS: `v=0.000` / `LM=0.757` / `SR=0.00`) | **152.2** (`+13.8`, `+16.5%`, `v=0.0000` PASS) |
| `singapore` | `wooden_sculpture` | 134.8 (`+22.0%`) | 144.2 (PASS: `v=0.000` / `LM=0.758` / `SR=0.29`) | **143.6** (`+8.8`, `+20.2%`, `v=0.0000` PASS) | 147.5 (PASS: `v=0.000` / `LM=0.756` / `SR=0.29`) | **146.9** (`+12.1`, `+19.4%`, `v=0.0000` PASS) |
| `singapore` | `mixed_organic` | 138.4 (`+20.0%`) | 147.6 (PASS: `v=0.000` / `LM=0.760` / `SR=0.22`) | **148.8** (`+10.5`, `+17.3%`, `v=0.0000` PASS) | 150.8 (PASS: `v=0.000` / `LM=0.757` / `SR=0.22`) | **152.2** (`+13.8`, `+16.5%`, `v=0.0000` PASS) |
| `guangzhou` | `panel_painting` | 81.3 (`+40.5%`) | 90.0 (**FAIL**: `v=0.019` / `LM=0.735` / `SR=0.67`) | **92.4** (`+11.1`, `+34.3%`, `v=0.0000` PASS) | 93.2 (**FAIL**: `v=0.028` / `LM=0.729` / `SR=0.66`) | **95.9** (`+14.6`, `+32.7%`, `v=0.0000` PASS) |
| `guangzhou` | `paper` | 89.3 (`+34.6%`) | 99.0 (**FAIL**: `v=0.016` / `LM=0.738` / `SR=0.00`) | **95.9** (`+6.7`, `+31.8%`, `v=0.0000` PASS) | 102.4 (**FAIL**: `v=0.026` / `LM=0.730` / `SR=0.00`) | **100.1** (`+10.9`, `+29.8%`, `v=0.0000` PASS) |
| `guangzhou` | `wooden_sculpture` | 81.5 (`+40.3%`) | 90.0 (**FAIL**: `v=0.016` / `LM=0.738` / `SR=0.76`) | **94.2** (`+12.7`, `+33.1%`, `v=0.0000` PASS) | 93.2 (**FAIL**: `v=0.025` / `LM=0.731` / `SR=0.75`) | **100.5** (`+19.0`, `+29.5%`, `v=0.0000` PASS) |
| `guangzhou` | `mixed_organic` | 86.4 (`+36.7%`) | 94.7 (**FAIL**: `v=0.017` / `LM=0.738` / `SR=0.74`) | **99.7** (`+13.4`, `+29.1%`, `v=0.0000` PASS) | 97.8 (**FAIL**: `v=0.026` / `LM=0.730` / `SR=0.74`) | **103.8** (`+17.4`, `+27.2%`, `v=0.0000` PASS) |
| `tampa` | `panel_painting` | 87.5 (`+39.0%`) | 96.4 (**FAIL**: `v=0.013` / `LM=0.740` / `SR=0.56`) | **97.5** (`+10.1`, `+34.6%`, `v=0.0000` PASS) | 99.0 (**FAIL**: `v=0.019` / `LM=0.736` / `SR=0.55`) | **100.6** (`+13.2`, `+33.2%`, `v=0.0000` PASS) |
| `tampa` | `paper` | 93.0 (`+35.2%`) | 102.5 (**FAIL**: `v=0.015` / `LM=0.739` / `SR=0.00`) | **100.7** (`+7.7`, `+32.5%`, `v=0.0000` PASS) | 105.2 (**FAIL**: `v=0.021` / `LM=0.734` / `SR=0.00`) | **103.9** (`+10.9`, `+31.1%`, `v=0.0000` PASS) |
| `tampa` | `wooden_sculpture` | 88.6 (`+38.3%`) | 96.9 (**FAIL**: `v=0.008` / `LM=0.744` / `SR=0.77`) | **99.0** (`+10.4`, `+33.7%`, `v=0.0000` PASS) | 99.3 (**FAIL**: `v=0.013` / `LM=0.740` / `SR=0.77`) | **101.3** (`+12.7`, `+32.8%`, `v=0.0000` PASS) |
| `tampa` | `mixed_organic` | 96.1 (`+33.0%`) | 104.3 (**FAIL**: `v=0.007` / `LM=0.745` / `SR=0.80`) | **102.5** (`+6.3`, `+31.3%`, `v=0.0000` PASS) | 106.6 (**FAIL**: `v=0.013` / `LM=0.740` / `SR=0.80`) | **109.7** (`+13.6`, `+27.2%`, `v=0.0000` PASS) |
| `amsterdam` | `panel_painting` | 16.6 (`+87.1%`) | 17.8 (PASS: `v=0.000` / `LM=0.898` / `SR=0.64`) | **17.8** (`+1.1`, `+86.0%`, `v=0.0000` PASS) | 18.0 (PASS: `v=0.000` / `LM=0.880` / `SR=0.64`) | **18.0** (`+1.3`, `+85.7%`, `v=0.0000` PASS) |
| `amsterdam` | `paper` | 16.6 (`+87.1%`) | 17.8 (PASS: `v=0.000` / `LM=0.877` / `SR=0.00`) | **17.8** (`+1.1`, `+86.0%`, `v=0.0000` PASS) | 18.0 (PASS: `v=0.000` / `LM=0.856` / `SR=0.00`) | **18.0** (`+1.3`, `+85.7%`, `v=0.0000` PASS) |
| `amsterdam` | `wooden_sculpture` | 27.7 (`+78.6%`) | 32.1 (**FAIL**: `v=0.029` / `LM=0.959` / `SR=0.82`) | **33.3** (`+5.6`, `+73.7%`, `v=0.0000` PASS) | 33.2 (**FAIL**: `v=0.043` / `LM=0.942` / `SR=0.83`) | **28.7** (`+1.0`, `+77.1%`, `v=0.0000` PASS) |
| `amsterdam` | `mixed_organic` | 27.7 (`+78.6%`) | 32.1 (**FAIL**: `v=0.029` / `LM=0.917` / `SR=0.82`) | **33.3** (`+5.6`, `+73.7%`, `v=0.0000` PASS) | 33.2 (**FAIL**: `v=0.043` / `LM=0.898` / `SR=0.83`) | **28.7** (`+1.0`, `+77.1%`, `v=0.0000` PASS) |
| `chicago` | `panel_painting` | 29.8 (`+82.4%`) | 31.0 (**FAIL**: `v=0.092` / `LM=0.916` / `SR=0.87`) | **31.1** (`+1.4`, `+80.6%`, `v=0.0000` PASS) | 31.8 (**FAIL**: `v=0.097` / `LM=0.891` / `SR=0.88`) | **31.8** (`+2.0`, `+80.0%`, `v=0.0000` PASS) |
| `chicago` | `paper` | 29.3 (`+82.7%`) | 30.5 (PASS: `v=0.000` / `LM=0.813` / `SR=0.00`) | **30.5** (`+1.2`, `+81.0%`, `v=0.0000` PASS) | 31.2 (PASS: `v=0.000` / `LM=0.784` / `SR=0.00`) | **31.2** (`+2.0`, `+80.4%`, `v=0.0000` PASS) |
| `chicago` | `wooden_sculpture` | 51.1 (`+69.9%`) | 54.5 (**FAIL**: `v=0.015` / `LM=0.980` / `SR=0.81`) | **50.6** (`-0.5`, `+68.4%`, `v=0.0000` PASS) | 56.4 (**FAIL**: `v=0.007` / `LM=0.959` / `SR=0.81`) | **53.9** (`+2.8`, `+66.2%`, `v=0.0000` PASS) |
| `chicago` | `mixed_organic` | 51.1 (`+69.9%`) | 54.5 (**FAIL**: `v=0.015` / `LM=0.869` / `SR=0.81`) | **50.6** (`-0.5`, `+68.4%`, `v=0.0000` PASS) | 56.4 (**FAIL**: `v=0.007` / `LM=0.846` / `SR=0.81`) | **53.9** (`+2.8`, `+66.2%`, `v=0.0000` PASS) |
| `golden` | `panel_painting` | 26.2 (`+83.1%`) | 26.7 (**FAIL**: `v=0.044` / `LM=1.367` / `SR=0.84`) | **27.1** (`+0.8`, `+81.6%`, `v=0.0000` PASS) | 26.8 (**FAIL**: `v=0.070` / `LM=1.333` / `SR=0.86`) | **27.1** (`+0.9`, `+81.3%`, `v=0.0000` PASS) |
| `golden` | `paper` | 25.7 (`+83.5%`) | 26.3 (PASS: `v=0.000` / `LM=1.291` / `SR=0.00`) | **26.3** (`+0.6`, `+82.1%`, `v=0.0000` PASS) | 26.4 (PASS: `v=0.000` / `LM=1.249` / `SR=0.00`) | **26.4** (`+0.7`, `+81.8%`, `v=0.0000` PASS) |
| `golden` | `wooden_sculpture` | 36.4 (`+76.5%`) | 37.2 (**FAIL**: `v=0.022` / `LM=1.283` / `SR=0.82`) | **35.6** (`-0.8`, `+75.7%`, `v=0.0000` PASS) | 37.4 (**FAIL**: `v=0.074` / `LM=1.257` / `SR=0.86`) | **36.6** (`+0.2`, `+74.8%`, `v=0.0000` PASS) |
| `golden` | `mixed_organic` | 36.4 (`+76.5%`) | 37.2 (**FAIL**: `v=0.022` / `LM=1.162` / `SR=0.82`) | **35.6** (`-0.8`, `+75.7%`, `v=0.0000` PASS) | 37.4 (**FAIL**: `v=0.074` / `LM=1.132` / `SR=0.86`) | **36.6** (`+0.2`, `+74.8%`, `v=0.0000` PASS) |

---

## 5. Hot-Humid Dynamic Control Under 2050 Warming: Adapted `F4_2050` & Frozen Causal `F5a`

> Compares Present S4.5 Layer B (with reheat) `F4_B_selected` and `F5a_final` against 2050-adapted `F4_2050` (`F4_A_replay` & homotopy-selected `F4_B_selected`) and zero-retrain frozen `F5a` (5 seeds `1001..1005`).

| Climate | Profile | Horizon | `F6_M3` | `F4_A_replay` (`viol`) | **`F4_B_selected`** (`src`, `viol`) | **F4 vs F6 Saving** | Frozen `F5a` 5-Seed Mean ± 95% CI (`PASS`, `LM_mean`, `max_viol`) |
|---|---|---|---:|---|---|---:|---|
| `singapore` | `panel_painting` | `Present (S4.5)` | 134.85 | 118.36 (`v=0.0000`) | **118.36** (`F4_A_replay`, `v=0.0000`) | **`+12.23%`** | 131.28 ± 2.15 (`5/5`, `LM=0.784`, `max_v=0.0000`) |
| `singapore` | `panel_painting` | `SSP245` | 143.65 | 130.06 (`v=0.0000`) | **130.06** (`a1.00`, `v=0.0000`) | **`+9.46%`** | 140.06 ± 2.53 (`5/5`, `LM=0.782`, `max_v=0.0000`) |
| `singapore` | `panel_painting` | `SSP585` | 146.92 | 130.85 (`v=0.0000`) | **130.49** (`a0.75`, `v=0.0000`) | **`+11.18%`** | 143.06 ± 2.64 (`5/5`, `LM=0.781`, `max_v=0.0000`) |
| `singapore` | `paper` | `Present (S4.5)` | 138.36 | 128.33 (`v=0.0000`) | **127.47** (`F4_homotopy_a0.75`, `v=0.0000`) | **`+7.87%`** | 135.38 ± 2.55 (`5/5`, `LM=0.775`, `max_v=0.0000`) |
| `singapore` | `paper` | `SSP245` | 148.85 | 139.68 (`v=0.0000`) | **138.71** (`a0.75`, `v=0.0000`) | **`+6.81%`** | 145.19 ± 2.95 (`5/5`, `LM=0.769`, `max_v=0.0000`) |
| `singapore` | `paper` | `SSP585` | 152.19 | 144.64 (`v=0.0000`) | **144.18** (`a0.75`, `v=0.0000`) | **`+5.26%`** | 148.48 ± 3.04 (`5/5`, `LM=0.766`, `max_v=0.0000`) |
| `guangzhou` | `panel_painting` | `Present (S4.5)` | 81.29 | 69.37 (`v=0.0000`) | **67.99** (`F4_homotopy_a0.75`, `v=0.0000`) | **`+16.36%`** | 71.25 ± 1.33 (`5/5`, `LM=0.773`, `max_v=0.0000`) |
| `guangzhou` | `panel_painting` | `SSP245` | 92.41 | 78.43 (`v=0.0000`) | **78.30** (`a0.75`, `v=0.0000`) | **`+15.27%`** | 80.43 ± 1.37 (`4/5`, `LM=0.759`, `max_v=0.0158`) |
| `guangzhou` | `panel_painting` | `SSP585` | 95.93 | 82.47 (`v=0.0000`) | **81.83** (`a0.75`, `v=0.0000`) | **`+14.70%`** | 83.73 ± 1.32 (`4/5`, `LM=0.754`, `max_v=0.0209`) |
| `guangzhou` | `paper` | `Present (S4.5)` | 89.25 | 75.69 (`v=0.0000`) | **75.32** (`F4_s41_baseline`, `v=0.0000`) | **`+15.61%`** | 79.49 ± 1.90 (`5/5`, `LM=0.789`, `max_v=0.0000`) |
| `guangzhou` | `paper` | `SSP245` | 95.94 | 85.23 (`v=0.0000`) | **84.88** (`a0.75`, `v=0.0000`) | **`+11.52%`** | 89.49 ± 1.87 (`5/5`, `LM=0.774`, `max_v=0.0000`) |
| `guangzhou` | `paper` | `SSP585` | 100.13 | 89.20 (`v=0.0000`) | **88.83** (`a0.75`, `v=0.0000`) | **`+11.29%`** | 93.05 ± 1.89 (`5/5`, `LM=0.768`, `max_v=0.0000`) |
| `tampa` | `panel_painting` | `Present (S4.5)` | 87.45 | 71.54 (`v=0.0000`) | **71.19** (`F4_s41_baseline`, `v=0.0000`) | **`+18.60%`** | 77.26 ± 1.52 (`5/5`, `LM=0.780`, `max_v=0.0000`) |
| `tampa` | `panel_painting` | `SSP245` | 97.52 | 80.79 (`v=0.0000`) | **80.79** (`a1.00`, `v=0.0000`) | **`+17.16%`** | 86.91 ± 2.13 (`5/5`, `LM=0.771`, `max_v=0.0000`) |
| `tampa` | `panel_painting` | `SSP585` | 100.61 | 83.72 (`v=0.0000`) | **83.72** (`a1.00`, `v=0.0000`) | **`+16.79%`** | 89.66 ± 2.34 (`5/5`, `LM=0.768`, `max_v=0.0000`) |
| `tampa` | `paper` | `Present (S4.5)` | 92.99 | 81.11 (`v=0.0000`) | **80.90** (`F4_s41_baseline`, `v=0.0000`) | **`+13.01%`** | 83.20 ± 2.06 (`5/5`, `LM=0.787`, `max_v=0.0000`) |
| `tampa` | `paper` | `SSP245` | 100.68 | 90.12 (`v=0.0000`) | **90.03** (`a0.75`, `v=0.0000`) | **`+10.58%`** | 93.02 ± 2.12 (`5/5`, `LM=0.775`, `max_v=0.0000`) |
| `tampa` | `paper` | `SSP585` | 103.89 | 93.16 (`v=0.0000`) | **93.14** (`a0.75`, `v=0.0000`) | **`+10.35%`** | 95.83 ± 2.16 (`5/5`, `LM=0.772`, `max_v=0.0000`) |

---

## 6. Native Constant-Volume DX `17 °C` Closed-Hour Floor Rule Under 2050 Warming (S4.5c Bridge)

> Tests S4.5c's single-parameter shared rule (`T_floor = 17 °C` on closed hours) on the exact S4.5b/S4.5c native `AirLoopHVAC:UnitarySystem` (`CoolReheat`, `SHR=0.66`, `COP=3.2`, `Fan:ConstantVolume`, `SteamHumidifier`) under `2050 SSP2-4.5` & `SSP5-8.5`.

| Climate | Scenario | Profile | Native `F0_2050` | Frozen `F6_pres + 17°C` (`vs F0`, `Mould` / `LM`, `viol`) | Adapted `F6_2050 + 17°C` (`vs F0`, `Mould` / `LM`, `viol`) |
|---|---|---|---:|---|---|
| `singapore` | `SSP245` | `panel_painting` | 406.64 | 242.37 (`+40.4%`, `M=0.000` / `LM=0.808`, `v=0.0000` PASS) | **257.53** (`+36.7%`, `M=0.000` / `LM=0.817`, `v=0.0000` PASS) |
| `singapore` | `SSP245` | `paper` | 406.64 | 249.27 (`+38.7%`, `M=0.000` / `LM=0.824`, `v=0.0000` PASS) | **254.93** (`+37.3%`, `M=0.000` / `LM=0.830`, `v=0.0000` PASS) |
| `singapore` | `SSP585` | `panel_painting` | 419.45 | 249.96 (`+40.4%`, `M=0.000` / `LM=0.804`, `v=0.0000` PASS) | **283.50** (`+32.4%`, `M=0.000` / `LM=0.835`, `v=0.0000` PASS) |
| `singapore` | `SSP585` | `paper` | 419.45 | 256.86 (`+38.8%`, `M=0.000` / `LM=0.819`, `v=0.0000` PASS) | **259.32** (`+38.2%`, `M=0.000` / `LM=0.826`, `v=0.0000` PASS) |
| `guangzhou` | `SSP245` | `panel_painting` | 278.89 | 145.29 (`+47.9%`, `M=0.000` / `LM=0.845`, `v=0.0000` PASS) | **156.00** (`+44.1%`, `M=0.000` / `LM=0.879`, `v=0.0000` PASS) |
| `guangzhou` | `SSP245` | `paper` | 278.89 | 126.01 (`+54.8%`, `M=0.127` / `LM=0.841`, `v=0.2741` **FAIL**) | **157.21** (`+43.6%`, `M=0.000` / `LM=0.889`, `v=0.0000` PASS) |
| `guangzhou` | `SSP585` | `panel_painting` | 287.74 | 150.04 (`+47.9%`, `M=0.000` / `LM=0.837`, `v=0.0000` PASS) | **166.67** (`+42.1%`, `M=0.000` / `LM=0.877`, `v=0.0000` PASS) |
| `guangzhou` | `SSP585` | `paper` | 287.74 | 129.44 (`+55.0%`, `M=0.170` / `LM=0.830`, `v=0.7004` **FAIL**) | **168.39** (`+41.5%`, `M=0.000` / `LM=0.895`, `v=0.0000` PASS) |
| `tampa` | `SSP245` | `panel_painting` | 265.25 | 138.36 (`+47.8%`, `M=0.000` / `LM=0.849`, `v=0.0000` PASS) | **143.75** (`+45.8%`, `M=0.000` / `LM=0.863`, `v=0.0000` PASS) |
| `tampa` | `SSP245` | `paper` | 265.25 | 127.97 (`+51.8%`, `M=0.003` / `LM=0.853`, `v=0.0000` PASS) | **144.22** (`+45.6%`, `M=0.000` / `LM=0.870`, `v=0.0000` PASS) |
| `tampa` | `SSP585` | `panel_painting` | 272.08 | 141.63 (`+47.9%`, `M=0.000` / `LM=0.841`, `v=0.0000` PASS) | **148.23** (`+45.5%`, `M=0.000` / `LM=0.860`, `v=0.0000` PASS) |
| `tampa` | `SSP585` | `paper` | 272.08 | 130.51 (`+52.0%`, `M=0.004` / `LM=0.843`, `v=0.0000` PASS) | **151.42** (`+44.3%`, `M=0.000` / `LM=0.865`, `v=0.0000` PASS) |

---

## 7. Methodological Limitations & Generated Artifacts

- **Morphing Limitations**: Belcher et al. (2005) monthly shift-and-stretch preserves historical day-to-day synoptic sequences and extreme-event frequencies while shifting monthly means and diurnal temperature ranges; it does not simulate novel multi-week heatwave persistence changes or compound wind/rain shifts. Deep ground temperatures (`Site:GroundTemperature:BuildingSurface`) are kept at S4.1–S4.5 values to isolate atmospheric forcing.
- **Generated Artifacts**:
  - `configs/cmip6_2050_anomalies.json` (official WBG CCKP CMIP6-x0.25 `0.25°` monthly anomalies with S3 ETags & DOIs)
  - `results_summary/S4.6/summary.md`
  - `results_summary/S4.6/s46_future_climate_results.json`
  - `results_summary/S4.6/s46_frontier_shift_2050.svg`
  - `results_summary/S4.6/s46_hot_humid_dynamic_2050.svg`
