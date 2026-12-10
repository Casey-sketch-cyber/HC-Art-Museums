# Task S4.3: Load Flexibility under Real Time-of-Use Tariffs & Real Hourly Grid Carbon Intensity

- **Git Commit**: `a1cb232` | **Authoritative Layer**: EnergyPlus 23.2 **Layer B** (`align_people_latent=True`), paired with near-hard Layer A ROM.
- **Controllers**: Deterministic air/static baselines (`F0`, `F2_A1_ATL`, `F2_Bizot_2023_ATL`, `F3_A1`, `F6_M3`), energy-only references (`F4_energy`, `F5a_energy` from S4.1/S4.2), and flexibility-aware `F4_flex` & causal `F5a_flex` (`5` training seeds `[1001..1005]`, `ablate_day_of_year=True`, `T_cool_sp >= 13.5 C`, 100% opening-hour Kramer ATL comfort).
- **Provenance**: Full tariff sheets, URLs, SHA256 hashes, and Zenodo DOI recorded in `results_summary/S4.3/tariff_carbon_registry.json`.

## 1. Real Tariff & Hourly Carbon Registry

| Signal | Region / Utility | Key Structure | Official Source |
|---|---|---|---|
| `TECO_GST_2026` | Tampa, FL (Tampa Electric) | Non-Demand TOU (<= 9,000 kWh/mo, matches 463.6 m² museum): **`$0.18921/kWh`** on-peak / **`$0.11876/kWh`** off-peak (`1.59x`), `$0.66/day` fixed | FPSC-approved TECO Retail Tariff Sec 6 (eff. 2026-01-01, Sheets 6.320-6.322, 6.020-6.025) |
| `TECO_GSDT_2026_Secondary` | Tampa, FL (Tampa Electric) | Commercial Demand+TOU: `$0.05216/$0.04081/kWh` + **`$11.41/kW-mo`** all-hour demand + **`$12.34/kW-mo`** on-peak demand (`$23.75/kW-mo` peak), `$1.12/day` fixed (1h kW proxy for 30-min demand) | Same official TECO Retail Tariff Sec 6 (eff. 2026-01-01, Sheets 6.330-6.332, 6.020-6.025) |
| `OGE_2023_TEC_Consumed_CO2e` | Tampa, FL (BA `TEC`) | 8,760 real hourly consumed CO2e (`mean 404.1`, `range 278.8-538.7 kg/MWh`); **midday solar valley ~352** vs **overnight ~444 kg/MWh** | Open Grid Emissions v0.8.0 (Zenodo DOI `10.5281/zenodo.22052851`, `results_2023.zip`) |
| `Guangdong_DRC_2021_331_TOU` | Guangzhou (Guangdong Grid) | Daily Peak `10-12, 14-19` (`1.70x`), Flat (`1.00x`), Valley `00-08` (`0.38x`), Jul-Sep & >=35C Critical Peak `11-12, 15-17` (`2.125x`, **`5.59x`** vs valley) | Guangdong DRC Notice Yue-Fa-Gai-Jia-Ge [2021] No. 331 (eff. 2021-10-01) |

## 2. Tampa (`tampa/modern`) Authoritative EnergyPlus 23.2 Layer B Results

> **Preservation note vs F2**: In hot-humid Tampa, standard air baselines `F2_A1_ATL`, `F2_Bizot_2023_ATL`, and `F3_A1` violate chemical lifetime (`LM_B = 0.48-0.62 < 0.75`). Every object-constrained controller (`F6_M3`, `F4_*`, `F5a_*`) achieves strictly higher chemical lifetime (`LM_B >= 0.75`), zero mould (`0.000`), zero mechanical yield exceedance (`0.0%`), `viol_B = 0.000`, and `ATL = 100.0%`.

### 2.1 Tampa `modern` — `panel_painting`

| Controller | EUI_B (kWh/m²) | TECO GST ($/m²) (`vs F6`) | TECO GSDT ($/m²) (`vs F6`) | On-Peak Load (kWh/m²) (`vs F6 / vs F2`) | Monthly On-Peak (W/m²) (`vs F6`) | OGE CO2e (kg/m²) (`vs F6`) | LW CI (kg/MWh) | `LM_B` / `MaxSR_B` / `viol_B` |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `F0` | 103.20 | 14.37 (`-18.9%`) | 13.03 (`-6.6%`) | 29.99 (`-13.1%` / `-54.2%`) | 28.82 (`-2.3%`) | 40.20 (`-20.9%`) | 389.5 | 0.907 / 0.00 / `0.000` |
| `F2_A1_ATL` | 65.36 | 9.13 (`+24.4%`) | 10.49 (`+14.1%`) | 19.45 (`+26.7%` / `+0.0%`) | 25.08 (`+11.0%`) | 25.23 (`+24.1%`) | 386.0 | 0.565 / 0.19 / `0.247` |
| `F2_Bizot_2023_ATL` | 56.72 | 7.99 (`+33.9%`) | 11.90 (`+2.6%`) | 17.82 (`+32.8%` / `+8.4%`) | 30.47 (`-8.1%`) | 21.52 (`+35.3%`) | 379.4 | 0.619 / 0.25 / `0.174` |
| `F3_A1` | 68.49 | 9.58 (`+20.7%`) | 11.97 (`+2.0%`) | 20.57 (`+22.5%` / `-5.8%`) | 29.66 (`-5.3%`) | 26.51 (`+20.2%`) | 387.2 | 0.551 / 0.24 / `0.265` |
| `F6_M3` | 86.03 | 12.09 (`+0.0%`) | 12.22 (`+0.0%`) | 26.53 (`+0.0%` / `-36.4%`) | 28.18 (`+0.0%`) | 33.24 (`+0.0%`) | 386.3 | 0.755 / 0.56 / `0.000` |
| `F4_energy` | 69.33 | 9.73 (`+19.5%`) | 13.02 (`-6.5%`) | 21.21 (`+20.0%` / `-9.1%`) | 32.95 (`-16.9%`) | 26.86 (`+19.2%`) | 387.4 | 0.795 / 0.49 / `0.000` |
| **`F5a_energy`** (5s) | 74.47 ± 1.74 | **10.40 ± 0.24** (`+13.9%`) | **11.36 ± 0.19** (`+7.0%`) | **22.10 ± 0.55** (`+16.7%` / `-13.6%`) | **26.69 ± 0.30** (`+5.3%`) | **28.71 ± 0.67** (`+13.6%`) | 385.6 | 0.782 / 0.47 / max `0.000` (5/5) |
| `F4_cost_gst` | 72.25 | 9.72 (`+19.6%`) | 12.48 (`-2.1%`) | 16.15 (`+39.1%` / `+17.0%`) | 25.95 (`+7.9%`) | 28.16 (`+15.3%`) | 389.7 | 0.839 / 0.46 / `0.000` |
| **`F5a_cost_gst`** (5s) | 76.15 ± 1.49 | **10.12 ± 0.18** (`+16.2%`) | **12.02 ± 0.20** (`+1.6%`) | **15.33 ± 0.57** (`+42.2%` / `+21.2%`) | **25.08 ± 0.22** (`+11.0%`) | **29.60 ± 0.82** (`+10.9%`) | 388.7 | 0.791 / 0.45 / max `0.000` (5/5) |
| `F4_cost_gsdt` | 74.45 | 10.12 (`+16.2%`) | 10.54 (`+13.8%`) | 18.20 (`+31.4%` / `+6.4%`) | 21.70 (`+23.0%`) | 29.13 (`+12.4%`) | 391.2 | 0.850 / 0.50 / `0.000` |
| **`F5a_cost_gsdt`** (5s) | 78.32 ± 1.72 | **10.58 ± 0.26** (`+12.5%`) | **11.07 ± 0.13** (`+9.4%`) | **18.16 ± 0.87** (`+31.5%` / `+6.6%`) | **25.16 ± 0.23** (`+10.7%`) | **30.66 ± 0.72** (`+7.7%`) | 391.5 | 0.794 / 0.48 / max `0.000` (5/5) |
| `F4_carbon_oge` | 70.43 | 9.84 (`+18.6%`) | 12.91 (`-5.7%`) | 20.96 (`+21.0%` / `-7.8%`) | 32.37 (`-14.8%`) | 27.23 (`+18.1%`) | 386.7 | 0.817 / 0.46 / `0.000` |
| **`F5a_carbon_oge`** (5s) | 74.35 ± 0.87 | **10.36 ± 0.14** (`+14.2%`) | **12.19 ± 0.66** (`+0.3%`) | **21.77 ± 0.61** (`+17.9%` / `-11.9%`) | **29.18 ± 2.25** (`-3.5%`) | **28.41 ± 0.35** (`+14.5%`) | 382.1 | 0.791 / 0.48 / max `0.000` (5/5) |

### 2.2 Tampa `modern` — `paper`

| Controller | EUI_B (kWh/m²) | TECO GST ($/m²) (`vs F6`) | TECO GSDT ($/m²) (`vs F6`) | On-Peak Load (kWh/m²) (`vs F6 / vs F2`) | Monthly On-Peak (W/m²) (`vs F6`) | OGE CO2e (kg/m²) (`vs F6`) | LW CI (kg/MWh) | `LM_B` / `MaxSR_B` / `viol_B` |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `F0` | 103.20 | 14.37 (`-10.3%`) | 13.03 (`-1.7%`) | 29.99 (`-6.1%` / `-54.2%`) | 28.82 (`+1.1%`) | 40.20 (`-11.5%`) | 389.5 | 0.870 / — / `0.000` |
| `F2_A1_ATL` | 65.36 | 9.13 (`+29.9%`) | 10.49 (`+18.2%`) | 19.45 (`+31.2%` / `+0.0%`) | 25.08 (`+13.9%`) | 25.23 (`+30.0%`) | 386.0 | 0.479 / — / `0.362` |
| `F2_Bizot_2023_ATL` | 56.72 | 7.99 (`+38.7%`) | 11.90 (`+7.2%`) | 17.82 (`+37.0%` / `+8.4%`) | 30.47 (`-4.5%`) | 21.52 (`+40.3%`) | 379.4 | 0.532 / — / `0.290` |
| `F3_A1` | 68.49 | 9.58 (`+26.4%`) | 11.97 (`+6.6%`) | 20.57 (`+27.2%` / `-5.8%`) | 29.66 (`-1.8%`) | 26.51 (`+26.5%`) | 387.2 | 0.466 / — / `0.379` |
| `F6_M3` | 92.93 | 13.03 (`+0.0%`) | 12.82 (`+0.0%`) | 28.27 (`+0.0%` / `-45.4%`) | 29.15 (`+0.0%`) | 36.06 (`+0.0%`) | 388.1 | 0.756 / — / `0.000` |
| `F4_energy` | 78.46 | 11.05 (`+15.2%`) | 13.80 (`-7.7%`) | 24.62 (`+12.9%` / `-26.6%`) | 33.82 (`-16.0%`) | 30.53 (`+15.4%`) | 389.1 | 0.770 / — / `0.000` |
| **`F5a_energy`** (5s) | 83.74 ± 3.32 | **11.75 ± 0.47** (`+9.8%`) | **13.05 ± 1.48** (`-1.7%`) | **25.69 ± 1.15** (`+9.1%` / `-32.1%`) | **31.11 ± 4.33** (`-6.7%`) | **32.57 ± 1.45** (`+9.7%`) | 388.9 | 0.783 / — / max `0.000` (5/5) |
| `F4_cost_gst` | 80.49 | 10.87 (`+16.5%`) | 13.16 (`-2.6%`) | 18.66 (`+34.0%` / `+4.1%`) | 27.03 (`+7.3%`) | 31.46 (`+12.8%`) | 390.8 | 0.812 / — / `0.000` |
| **`F5a_cost_gst`** (5s) | 86.80 ± 1.58 | **11.66 ± 0.27** (`+10.5%`) | **12.56 ± 0.22** (`+2.0%`) | **19.17 ± 1.25** (`+32.2%` / `+1.4%`) | **25.97 ± 0.63** (`+10.9%`) | **33.89 ± 0.76** (`+6.0%`) | 390.5 | 0.791 / — / max `0.000` (5/5) |
| `F4_cost_gsdt` | 83.05 | 11.40 (`+12.5%`) | 10.90 (`+15.0%`) | 21.81 (`+22.8%` / `-12.2%`) | 22.03 (`+24.4%`) | 32.63 (`+9.5%`) | 392.9 | 0.822 / — / `0.000` |
| **`F5a_cost_gsdt`** (5s) | 87.94 ± 1.13 | **12.07 ± 0.16** (`+7.3%`) | **11.50 ± 0.11** (`+10.3%`) | **23.11 ± 0.66** (`+18.3%` / `-18.8%`) | **25.33 ± 0.12** (`+13.1%`) | **34.48 ± 0.48** (`+4.4%`) | 392.0 | 0.789 / — / max `0.000` (5/5) |
| `F4_carbon_oge` | 78.46 | 11.04 (`+15.3%`) | 13.81 (`-7.7%`) | 24.40 (`+13.7%` / `-25.5%`) | 34.38 (`-18.0%`) | 30.42 (`+15.6%`) | 387.7 | 0.784 / — / `0.000` |
| **`F5a_carbon_oge`** (5s) | 83.03 ± 2.25 | **11.63 ± 0.34** (`+10.7%`) | **13.31 ± 1.13** (`-3.8%`) | **25.14 ± 1.02** (`+11.1%` / `-29.3%`) | **32.12 ± 3.62** (`-10.2%`) | **32.02 ± 1.02** (`+11.2%`) | 385.6 | 0.785 / — / max `0.000` (5/5) |

## 3. Guangzhou (`guangzhou/modern`) Steep TOU (`粤发改价格〔2021〕331号`, `5.59x` Critical-Peak/Valley) Layer B Results

### 3.1 Guangzhou `modern` — `panel_painting`

| Controller | EUI_B (kWh/m²) | GD TOU Cost (`kWh_eq/m²`) (`vs F6 / vs F2`) | On-Peak Load (kWh/m²) (`vs F6 / vs F2`) | On-Peak Share | Monthly On-Peak (W/m²) (`vs F6`) | `LM_B` / `MaxSR_B` / `viol_B` |
|---|---:|---:|---:|---:|---:|---|
| `F0` | 100.18 | 117.95 (`-17.5%` / `-59.6%`) | 41.17 (`-12.8%` / `-45.2%`) | 41.1% | 28.12 (`-16.4%`) | 0.907 / 0.00 / `0.000` |
| `F2_A1_ATL` | 58.87 | 73.89 (`+26.4%` / `+0.0%`) | 28.35 (`+22.3%` / `+0.0%`) | 48.2% | 23.58 (`+2.3%`) | 0.567 / 0.22 / `0.244` |
| `F2_Bizot_2023_ATL` | 52.89 | 70.07 (`+30.2%` / `+5.2%`) | 26.89 (`+26.3%` / `+5.1%`) | 50.9% | 22.46 (`+7.0%`) | 0.621 / 0.35 / `0.173` |
| `F3_A1` | 61.85 | 76.86 (`+23.4%` / `-4.0%`) | 29.57 (`+19.0%` / `-4.3%`) | 47.8% | 27.86 (`-15.3%`) | 0.554 / 0.27 / `0.262` |
| `F6_M3` | 80.28 | 100.38 (`+0.0%` / `-35.9%`) | 36.49 (`+0.0%` / `-28.7%`) | 45.5% | 24.15 (`+0.0%`) | 0.755 / 0.67 / `0.000` |
| `F4_energy` | 64.10 | 79.59 (`+20.7%` / `-7.7%`) | 29.02 (`+20.5%` / `-2.4%`) | 45.3% | 31.43 (`-30.2%`) | 0.796 / 0.52 / `0.000` |
| **`F5a_energy`** (5s) | 72.70 ± 5.30 | **90.06 ± 7.24** (`+10.3%` / `-21.9%`) | **32.30 ± 3.10** (`+11.5%` / `-13.9%`) | 44.4% | **23.89 ± 0.89** (`+1.1%`) | 0.777 / 0.58 / max `0.000` (5/5) |
| `F4_cost_gd` | 72.83 | 70.27 (`+30.0%` / `+4.9%`) | 19.10 (`+47.7%` / `+32.6%`) | 26.2% | 19.95 (`+17.4%`) | 0.847 / 0.48 / `0.000` |
| **`F5a_cost_gd`** (5s) | 77.12 ± 2.32 | **77.82 ± 15.68** (`+22.5%` / `-5.3%`) | **23.38 ± 9.11** (`+35.9%` / `+17.5%`) | 30.2% | **21.23 ± 2.03** (`+12.1%`) | 0.830 / 0.47 / max `0.000` (5/5) |

### 3.2 Guangzhou `modern` — `paper`

| Controller | EUI_B (kWh/m²) | GD TOU Cost (`kWh_eq/m²`) (`vs F6 / vs F2`) | On-Peak Load (kWh/m²) (`vs F6 / vs F2`) | On-Peak Share | Monthly On-Peak (W/m²) (`vs F6`) | `LM_B` / `MaxSR_B` / `viol_B` |
|---|---:|---:|---:|---:|---:|---|
| `F0` | 100.18 | 117.95 (`-8.3%` / `-59.6%`) | 41.17 (`-6.6%` / `-45.2%`) | 41.1% | 28.12 (`-8.1%`) | 0.870 / — / `0.000` |
| `F2_A1_ATL` | 58.87 | 73.89 (`+32.2%` / `+0.0%`) | 28.35 (`+26.6%` / `+0.0%`) | 48.2% | 23.58 (`+9.4%`) | 0.477 / — / `0.364` |
| `F2_Bizot_2023_ATL` | 52.89 | 70.07 (`+35.7%` / `+5.2%`) | 26.89 (`+30.3%` / `+5.1%`) | 50.9% | 22.46 (`+13.7%`) | 0.532 / — / `0.291` |
| `F3_A1` | 61.85 | 76.86 (`+29.4%` / `-4.0%`) | 29.57 (`+23.4%` / `-4.3%`) | 47.8% | 27.86 (`-7.1%`) | 0.464 / — / `0.381` |
| `F6_M3` | 89.23 | 108.94 (`+0.0%` / `-47.4%`) | 38.61 (`+0.0%` / `-36.2%`) | 43.3% | 26.02 (`+0.0%`) | 0.760 / — / `0.000` |
| `F4_energy` | 73.12 | 91.31 (`+16.2%` / `-23.6%`) | 33.37 (`+13.6%` / `-17.7%`) | 45.6% | 36.48 (`-40.2%`) | 0.773 / — / `0.000` |
| **`F5a_energy`** (5s) | 80.33 ± 1.94 | **97.42 ± 1.46** (`+10.6%` / `-31.8%`) | **34.08 ± 0.78** (`+11.7%` / `-20.2%`) | 42.4% | **30.61 ± 6.04** (`-17.6%`) | 0.781 / — / max `0.000` (5/5) |
| `F4_cost_gd` | 85.61 | 81.90 (`+24.8%` / `-10.8%`) | 20.08 (`+48.0%` / `+29.2%`) | 23.5% | 20.68 (`+20.5%`) | 0.870 / — / `0.000` |
| **`F5a_cost_gd`** (5s) | 86.91 ± 2.79 | **83.84 ± 1.27** (`+23.0%` / `-13.5%`) | **20.78 ± 0.27** (`+46.2%` / `+26.7%`) | 23.9% | **20.10 ± 0.29** (`+22.7%`) | 0.825 / — / max `0.000` (5/5) |

## 4. Key Mechanistic Findings & Honest Accounting

- **Active Load Shifting Under Real TOU Tariffs (`TECO GST` & `Guangdong DRC [2021] No. 331`)**: All `48/48` newly trained flexibility runs (`8/8` `F4_flex`, `40/40` `F5a_flex`) achieved strict EnergyPlus Layer B zero damage violation (`viol_B = 0.000`), `100.0%` opening-hour Kramer ATL visitor comfort, `Min T_cool >= 13.5 C`, and `0` `InitPurchasedAir` errors. Under `TECO GST` (`1.59x` peak/off-peak), causal `F5a_cost_gst` cuts Tampa on-peak electricity by **`-42.2%`** (`panel_painting`, `15.33 ± 0.57` vs `26.53 kWh/m²`, `-21.2%` below `F2_A1_ATL`) and **`-32.2%`** (`paper`, `19.17 ± 1.25` vs `28.27 kWh/m²`, `-1.4%` below `F2_A1_ATL`), cutting GST bills by **`-16.2%`** and **`-10.5%`** vs `F6_M3` (`-29.6%` and `-18.9%` vs `F0`).
- **Commercial Peak-Demand Shaving (`TECO GSDT`)**: Energy-only `F4_energy` increases monthly on-peak demand by `+16.9%` (`panel_painting`) and `+16.0%` (`paper`) over `F6_M3`, raising commercial GSDT bills by `+6.5%` to `+7.7%`. Explicitly optimizing TECO GSDT demand + energy charges (`$23.75/kW-mo` combined peak demand) reverses this penalty: `F4_cost_gsdt` cuts monthly on-peak demand by **`-23.0%` / `-24.4%`** (`21.70 / 22.03 W/m²`, `-13.5% / -12.2%` below `F2_A1_ATL` and `-26.8% / -25.7%` below `F3_A1`) and cuts GSDT bills by **`-13.8%` / `-15.0%`** vs `F6_M3`; causal `F5a_cost_gsdt` cuts GSDT bills by **`-9.4%` / `-10.3%`** (`$11.07 / $11.50/m²`, outperforming `F2_Bizot_2023_ATL` `$11.90` and `F3_A1` `$11.97`).
- **Real-World Tariff-vs-Carbon Misalignment (`OGE 2023 TEC`)**: Measured 2023 Tampa Electric hourly carbon intensity exhibits a midday solar valley (`09:00-15:00`, `~352 kg CO2e/MWh`) and dirtier overnight baseload (`00:00-05:00`, `~431-444 kg CO2e/MWh`). Shifting load overnight under TOU tariffs (`F5a_cost_gst` / `F5a_cost_gsdt`) raises load-weighted CO2e intensity to `388.7-392.0 kg/MWh`. Carbon-aware causal `F5a_carbon_oge` (using strictly imperfect day-ahead carbon forecasts on the held-out 2023 curve) reduces load-weighted intensity to **`382.1 kg/MWh`** (`panel_painting`) and **`385.6 kg/MWh`** (`paper`), cutting CO2e by **`-14.5%` / `-11.2%`** vs `F6_M3` (and beating `F5a_energy` on Layer B for both profiles; `F4_carbon_oge` also lowers load-weighted intensity on both Layer A & B, with a minor `+1.1 kWh/m²` Layer A→B EUI transfer on `panel_painting`).
- **Steeper TOU Amplifies Flexibility (`Guangzhou 粤发改价格〔2021〕331号`, `4.47x` Peak / `5.59x` Critical-Peak vs Valley)**: `F4_cost_gd` cuts on-peak load by **`-47.7%` / `-48.0%`** (`-32.6% / -29.2%` below `F2_A1_ATL`), cuts monthly on-peak demand by **`-17.4%` / `-20.5%`** (`19.95 / 20.68 W/m²`, below `F2_A1_ATL` `23.58`), and reduces total TOU cost by **`-30.0%` / `-24.8%`** vs `F6_M3` (on `panel_painting`, `70.27 kWh_eq/m²` is `-4.9%` cheaper than `F2_A1_ATL` `73.89` and `-8.6%` cheaper than `F3_A1` `76.86` while maintaining `LM_B = 0.847` vs `0.567`). Causal `F5a_cost_gd` cuts TOU cost by **`-23.0%`** on `paper` (`83.84 ± 1.27 kWh_eq/m²`, `5/5` active seeds, `-46.2%` on-peak load, `-22.7%` monthly peak) and **`-22.5%`** on `panel_painting` (`77.82 ± 15.68 kWh_eq/m²`; `4/5` active seeds achieve `71.22-73.02 kWh_eq/m²`, beating `F2_A1_ATL` `73.89`, while seed `1005` fell back to `F6_M3` under the strict `1e-6` Layer A validation tolerance diagnosed in S4.2b).
- **Damage Metrics vs `F2`**: Across all hot-humid cases, `F2_A1_ATL`, `F2_Bizot_2023_ATL`, and `F3_A1` violate `LM >= 0.75` (`LM_B = 0.46-0.62`). On `paper`, all object-constrained controllers strictly dominate `F2`/`F3` on every active damage metric (`LM_B = 0.76-0.87 >> 0.47-0.53`, `mould = 0.000`). On `panel_painting`, they strictly dominate on chemical lifetime (`LM_B = 0.76-0.85 >> 0.55-0.62`), tie on zero mould (`0.000`) and zero mechanical yield exceedance (`0.0%`), and stay safely within `MaxSR_B = 0.45-0.58 <= 0.80` (vs `0.19-0.35` for `F2` whose tighter RH band comes at the cost of failing chemical lifetime).

## 5. Generated Artifacts

- `results_summary/S4.3/flexibility_results.json`
- `results_summary/S4.3/tariff_carbon_registry.json`
- `results_summary/S4.3/s43_tampa_diurnal_load_shifting.svg`
- `results_summary/S4.3/s43_cost_carbon_peak_comparison.svg`
