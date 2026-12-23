# Task S4.7: Static Baseline Audit (Hot-Humid 18 Original-Year + 4 Cross-Year TMYx Groups)

- **Git commit**: `1cd7e83`
- **Selection rule (pre-specified)**: `viol_B <= 0.001` and `ATL = 100%`, minimizing **reheat-inclusive** Layer B EUI (`eui_b_kwh_m2`).
- **Guangzhou `panel_painting` RH floor**: all candidates enforce `RH_lo >= 30%` across all tiers and weather years.
- **Scope**: 18 original-year hot-humid groups (`singapore, guangzhou, tampa` × `historic, retrofitted, modern` × `panel_painting, paper`) + 4 cross-year TMYx `modern` groups (`tampa, guangzhou` × `panel_painting, paper`). F4 and F5a trajectories are **NOT** re-optimized or retrained.

## 1. Executive Summary (Old vs New Static Baselines)

- **Groups where a strictly cheaper feasible static baseline was found**: **7 / 18** original-year groups (strictly lower reheat-inclusive Layer B EUI by > `0.01 kWh/m²`; `7 / 18` changed winning candidate ID) and **2 / 4** cross-year TMYx groups.
- **`F4_B_selected` vs static baseline (18 original-year groups, reheat-inclusive)**:
  - `>= 5%` count: **15 / 18** (old) -> **15 / 18** (new); `> 0%` count: **18 / 18** -> **18 / 18**.
  - 18-group range: `+2.33%` to `+18.60%` (old) -> **`+2.33%` to `+17.75%`** (new).
  - 6 `modern` groups range: `+7.87%` to `+18.60%` (old) -> **`+7.87%` to `+17.75%`** (new).
- **`F4_A_replay` vs static baseline (18 original-year groups, reheat-inclusive)**:
  - `>= 5%` count: **13 / 18** (old) -> **13 / 18** (new); `> 0%` count: **15 / 18** -> **15 / 18**.
  - 18-group range: `-4.41%` to `+18.19%` (old) -> **`-4.41%` to `+17.33%`** (new).
- **Gate G2 causal `F5a` capture ratio (primary cross-year-feasible stack, reheat-inclusive; F5a NOT retrained, trained as residual policy around original F6)**:
  - Original-year 6-case mean (`F4_A_replay` denominator): `59.0%` (old) -> **`53.6%`** (new) [strict selector: `58.9%` -> `53.6%`; `F5b`: `-5.9%` -> `-29.4%`].
  - Original-year 6-case mean (`F4_B_selected` denominator): `56.4%` (old) -> **`50.6%`** (new) [strict selector: `56.3%` -> `50.5%`; `F5b`: `-5.7%` -> `-27.9%`].
  - Cross-year TMYx 4-case mean (`F4_A_replay` denominator): `72.2%` (old) -> **`68.5%`** (new).
  - Cross-year TMYx 4-case mean (`F4_B_selected` denominator): `64.2%` (old) -> **`60.4%`** (new).
- **S4.3 Guangzhou `modern/paper` load flexibility (no-reheat protocol matching S4.3)**:
  - Static baseline shifts from `89.23` to **`82.81 kWh/m²`** (`supp_coord_from_best_m3`), flat-eq TOU cost `108.94` -> **`102.71`**, on-peak electricity `38.61` -> **`37.09 kWh/m²`**, mean monthly on-peak peak power `26.02` -> **`24.96 W/m²`**.

## 2. All 18 Original-Year + 4 New-Year TMYx Static Baselines (Old vs New)

| Year | Climate | Tier | Profile | Orig Reheat (No-RH) | New Reheat (No-RH) | Delta Reheat | New Source | viol_B | ATL% | LM_B | MaxSR_B | F4_A Old→New | F4_Sel Old→New |
|---|---|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|
| orig | singapore | historic | panel_painting | 286.33 (262.03) | **286.33** (262.03) | +0.00 | `s41_panel_painting_m3` | 0.0000 | 100.0% | 0.756 | 0.076 | -3.05%→**-3.05%** | +2.33%→**+2.33%** |
| orig | singapore | historic | paper | 295.40 (285.97) | **295.40** (285.97) | +0.00 | `s41_paper_m3` | 0.0000 | 100.0% | 0.760 | — | -4.41%→**-4.41%** | +4.01%→**+4.01%** |
| orig | singapore | retrofitted | panel_painting | 170.58 (165.23) | **170.58** (165.23) | +0.00 | `s41_panel_painting_m3` | 0.0000 | 100.0% | 0.759 | 0.085 | +0.18%→**+0.18%** | +5.24%→**+5.24%** |
| orig | singapore | retrofitted | paper | 176.57 (171.60) | **176.57** (171.60) | +0.00 | `s41_paper_m3` | 0.0000 | 100.0% | 0.762 | — | -1.03%→**-1.03%** | +3.77%→**+3.77%** |
| orig | singapore | modern | panel_painting | 134.85 (132.49) | **134.36** (131.60) | -0.49 | `supp_coord_from_best_m3` | 0.0000 | 100.0% | 0.760 | 0.083 | +12.23%→**+11.91%** | +12.23%→**+11.91%** |
| orig | singapore | modern | paper | 138.36 (136.07) | **138.36** (136.07) | +0.00 | `s41_paper_m3` | 0.0000 | 100.0% | 0.768 | — | +7.25%→**+7.25%** | +7.87%→**+7.87%** |
| orig | guangzhou | historic | panel_painting | 158.34 (147.53) | **158.65** (147.84) | +0.31 | `s41_panel_painting_m3` | 0.0000 | 100.0% | 0.757 | 0.675 | +5.36%→**+5.55%** | +8.93%→**+9.11%** |
| orig | guangzhou | historic | paper | 168.24 (163.41) | **168.24** (163.41) | +0.00 | `s41_paper_m3` | 0.0000 | 100.0% | 0.763 | — | +2.66%→**+2.66%** | +7.61%→**+7.61%** |
| orig | guangzhou | retrofitted | panel_painting | 99.02 (92.10) | **99.14** (92.22) | +0.13 | `s41_panel_painting_m3` | 0.0000 | 100.0% | 0.757 | 0.549 | +14.27%→**+14.38%** | +16.84%→**+16.94%** |
| orig | guangzhou | retrofitted | paper | 105.17 (102.97) | **104.16** (99.00) | -1.01 | `supp_coord_from_best_m3` | 0.0000 | 100.0% | 0.760 | — | +8.45%→**+7.57%** | +12.38%→**+11.53%** |
| orig | guangzhou | modern | panel_painting | 81.29 (79.52) | **78.95** (77.12) | -2.34 | `supp_global_fine_seeded_m3` | 0.0000 | 100.0% | 0.754 | 0.711 | +14.67%→**+12.13%** | +16.36%→**+13.87%** |
| orig | guangzhou | modern | paper | 89.25 (89.23) | **84.69** (82.81) | -4.57 | `supp_coord_from_best_m3` | 0.0000 | 100.0% | 0.760 | — | +15.19%→**+10.62%** | +15.61%→**+11.06%** |
| orig | tampa | historic | panel_painting | 164.19 (157.26) | **164.19** (157.26) | -0.00 | `s41_panel_painting_m3` | 0.0000 | 100.0% | 0.759 | 0.595 | +9.38%→**+9.38%** | +11.80%→**+11.80%** |
| orig | tampa | historic | paper | 174.35 (173.26) | **174.35** (173.26) | +0.00 | `s41_paper_m3` | 0.0000 | 100.0% | 0.770 | — | +6.58%→**+6.58%** | +10.42%→**+10.42%** |
| orig | tampa | retrofitted | panel_painting | 102.54 (100.96) | **102.18** (100.21) | -0.35 | `s41_wooden_furniture_a` | 0.0000 | 100.0% | 0.756 | 0.545 | +13.65%→**+13.35%** | +16.49%→**+16.20%** |
| orig | tampa | retrofitted | paper | 107.36 (104.21) | **107.36** (104.21) | +0.00 | `s41_paper_m3` | 0.0000 | 100.0% | 0.762 | — | +10.18%→**+10.18%** | +12.41%→**+12.41%** |
| orig | tampa | modern | panel_painting | 87.45 (86.03) | **86.55** (85.09) | -0.91 | `s41_wooden_furniture_m3` | 0.0000 | 100.0% | 0.752 | 0.599 | +18.19%→**+17.33%** | +18.60%→**+17.75%** |
| orig | tampa | modern | paper | 92.99 (92.93) | **88.86** (87.72) | -4.14 | `s44_panel_painting_ach022` | 0.0000 | 100.0% | 0.754 | — | +12.78%→**+8.72%** | +13.01%→**+8.96%** |
| tmyx | tampa | modern | panel_painting | 87.48 (85.32) | **87.48** (85.32) | +0.00 | `s42b_new_panel_painting_m3` | 0.0000 | 100.0% | 0.757 | 0.515 | +16.69%→**+16.69%** | +17.82%→**+17.82%** |
| tmyx | tampa | modern | paper | 90.68 (89.22) | **90.68** (89.22) | +0.00 | `s42b_new_paper_m3` | 0.0000 | 100.0% | 0.762 | — | +8.77%→**+8.77%** | +10.65%→**+10.65%** |
| tmyx | guangzhou | modern | panel_painting | 84.88 (83.48) | **84.44** (82.70) | -0.45 | `supp_global_fine_seeded_m3` | 0.0000 | 100.0% | 0.755 | 0.732 | +11.93%→**+11.46%** | +14.44%→**+13.99%** |
| tmyx | guangzhou | modern | paper | 91.41 (90.89) | **88.11** (86.60) | -3.30 | `s47_orig_winner_supp_coord_from_best_m3` | 0.0000 | 100.0% | 0.757 | — | +13.74%→**+10.51%** | +13.77%→**+10.55%** |

> **Note on Guangzhou `historic`/`retrofitted` `panel_painting`**: Per S4.7 protocol, all Guangzhou `panel_painting` candidates enforce `RH_lo >= 30%`, whereas the legacy S4.1/S4.5 `historic` and `retrofitted` baselines originally used `RH_lo = 15%`. Both original (`RH >= 15%`) and audited (`RH >= 30%`) baselines are listed above.

## 3. Gate G2 Capture Ratios: Original-Year 6 Cases & New-Year 4 Cases (Old vs New Baselines)

### 3.1 Original-Year 6 Cases (`modern`, Reheat-Inclusive Primary; Guangzhou `panel_painting` = `RH >= 30%`)

| Climate | Profile | E6 Old→New | F4_A (F4_Sel) | F5a EUI | F5a Sav Old→New | Cap vs F4_A Old→New | Cap vs F4_Sel Old→New | Strict Cap (F4_A) Old→New | F5b Cap (F4_A) Old→New |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| tampa | panel_painting | 87.45→86.55 | 71.54 (71.19) | 77.26±1.52 | +11.7%→+10.7% | 64.1%→**61.9%** (±10.1) | 62.7%→**60.5%** (±9.9) | 63.6%→61.4% | -1.1%→-7.2% |
| tampa | paper | 92.99→88.86 | 81.11 (80.90) | 83.20±2.06 | +10.5%→+6.4% | 82.4%→**73.0%** (±26.6) | 81.0%→**71.1%** (±25.9) | 82.4%→73.0% | -0.6%→-54.3% |
| guangzhou | panel_painting | 81.29→78.95 | 69.37 (67.99) | 71.25±1.33 | +12.4%→+9.7% | 84.2%→**80.3%** (±13.9) | 75.5%→**70.3%** (±12.1) | 84.2%→80.3% | -8.4%→-34.9% |
| guangzhou | paper | 89.25→84.69 | 75.69 (75.32) | 79.49±1.90 | +10.9%→+6.1% | 72.0%→**57.7%** (±21.1) | 70.0%→**55.4%** (±20.3) | 72.0%→57.7% | 0.2%→-50.4% |
| singapore | panel_painting | 134.85→134.36 | 118.36 (118.36) | 131.28±2.15 | +2.6%→+2.3% | 21.6%→**19.2%** (±13.4) | 21.6%→**19.2%** (±13.4) | 21.6%→19.2% | -15.3%→-18.8% |
| singapore | paper | 138.36→138.36 | 128.33 (127.47) | 135.38±2.55 | +2.1%→+2.1% | 29.7%→**29.7%** (±25.4) | 27.3%→**27.3%** (±23.4) | 29.7%→29.7% | -10.5%→-10.5% |
| **6-case mean** | **all** | — | — | — | — | **59.0%→53.6%** | **56.4%→50.6%** | 58.9%→53.6% | -5.9%→-29.4% |

### 3.2 Cross-Year TMYx 4 Cases (`modern`, Zero-Retrain F5a, Reheat-Inclusive Primary)

| Climate | Profile | E6_new Old→New | F4_A (F4_Sel) | F5a EUI | F5a Sav Old→New | Cap vs F4_A Old→New | Cap vs F4_Sel Old→New | Zero-Viol Seeds |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| tampa | panel_painting | 87.48→87.48 | 72.88 (71.89) | 77.24±0.96 | +11.7%→+11.7% | 70.1%→**70.1%** (±6.6) | 65.7%→**65.7%** (±6.2) | 5 / 5 |
| tampa | paper | 90.68→90.68 | 82.73 (81.03) | 84.28±2.16 | +7.1%→+7.1% | 80.6%→**80.6%** (±27.1) | 66.4%→**66.4%** (±22.3) | 5 / 5 |
| guangzhou | panel_painting | 84.88→84.44 | 74.76 (72.63) | 77.14±1.23 | +9.1%→+8.6% | 76.5%→**75.4%** (±12.7) | 63.2%→**61.8%** (±10.4) | 5 / 5 |
| guangzhou | paper | 91.41→88.11 | 78.85 (78.82) | 83.67±2.61 | +8.5%→+5.0% | 61.6%→**48.0%** (±28.2) | 61.5%→**47.8%** (±28.1) | 5 / 5 |
| **4-case mean** | **subtropical TMYx** | — | — | — | — | **72.2%→68.5%** | **64.2%→60.4%** | **20 / 20** |

## 4. S4.3 Load Flexibility Recomputation (No-Reheat Layer B Protocol Matching S4.3)

### 4.1 Guangzhou `modern/paper` (Required by S4.7 Task Card)

| Strategy | EUI (No-RH) | TOU Cost (flat-eq/m²) | Cost Sav Old→New | On-Peak kWh/m² | On-Peak Sav Old→New | Mean Mo On-Peak W/m² | Mo Peak W Sav Old→New |
|---|---:|---:|---:|---:|---:|---:|---:|
| `F6_M3` (old S4.1/S4.3) | 89.23 | 108.94 | 0.0% | 38.61 | 0.0% | 26.02 | 0.0% |
| `F6_S4.7` (`supp_coord_from_best_m3`) | **82.81** | **102.71** | — | **37.09** | — | **24.96** | — |
| `F4_energy` | 73.12 (-11.7% vs new) | 91.31 | +16.2%→**+11.1%** | 33.37 | +13.6%→**+10.1%** | 36.48 | -40.2%→**-46.1%** |
| `F4_cost_gd` | 85.61 (+3.4% vs new) | 81.90 | +24.8%→**+20.3%** | 20.08 | +48.0%→**+45.9%** | 20.68 | +20.5%→**+17.1%** |
| `F5a_energy` | 80.33 (-3.0% vs new) | 97.42 | +10.6%→**+5.2%** | 34.08 | +11.7%→**+8.1%** | 30.61 | -17.6%→**-22.6%** |
| `F5a_cost_gd` | 86.91 (+5.0% vs new) | 83.84 | +23.0%→**+18.4%** | 20.78 | +46.2%→**+44.0%** | 20.10 | +22.7%→**+19.5%** |

### 4.2 Other Three S4.3 Cases (Full Consistency Audit)

| Case | New Winner | EUI Old→New | Cost Old→New | On-Peak kWh/m² Old→New | Mean Mo On-Peak W/m² Old→New | Key Flex Strategy Cost/Peak Sav (Old→New) |
|---|---|---:|---:|---:|---:|---|
| `guangzhou__panel_painting` | `supp_global_fine_seeded_m3` | 80.28→77.12 | 100.38→95.67 | 36.49→34.38 | 24.15→23.71 | `F5a_cost_gd` cost +22.5%→+18.7%, on-peak +35.9%→+32.0% |
| `tampa__panel_painting` | `s41_wooden_furniture_m3` | 86.03→85.09 | 12.09→11.96 | 26.53→26.29 | 28.18→27.95 | `F5a_cost_gst` cost +16.2%→+15.3%, on-peak +42.2%→+41.7% |
| `tampa__paper` | `s44_panel_painting_ach022` | 92.93→87.72 | 13.03→12.32 | 28.27→26.98 | 29.15→28.15 | `F5a_cost_gst` cost +10.5%→+5.3%, on-peak +32.2%→+28.9% |

### 4.3 Tampa `modern` GSDT Demand Cost & OGE Carbon Recomputation (Old vs New Baselines)

| Case | Strategy | GST Cost Sav Old→New | GSDT Cost Sav Old→New | OGE CO2e Sav Old→New | On-Peak kWh Sav Old→New |
|---|---|---:|---:|---:|---:|
| `tampa__panel_painting` | `F4_energy` | +19.5%→**+18.6%** | -6.5%→**-7.6%** | +19.2%→**+18.2%** | +20.0%→**+19.3%** |
| `tampa__panel_painting` | `F4_cost_gst` | +19.6%→**+18.7%** | -2.1%→**-3.1%** | +15.3%→**+14.3%** | +39.1%→**+38.6%** |
| `tampa__panel_painting` | `F4_cost_gsdt` | +16.2%→**+15.3%** | +13.8%→**+12.9%** | +12.4%→**+11.3%** | +31.4%→**+30.8%** |
| `tampa__panel_painting` | `F4_carbon_oge` | +18.6%→**+17.7%** | -5.7%→**-6.7%** | +18.1%→**+17.1%** | +21.0%→**+20.3%** |
| `tampa__panel_painting` | `F5a_energy` | +13.9%→**+13.0%** | +7.0%→**+6.1%** | +13.6%→**+12.6%** | +16.7%→**+15.9%** |
| `tampa__panel_painting` | `F5a_cost_gst` | +16.2%→**+15.3%** | +1.6%→**+0.7%** | +10.9%→**+9.9%** | +42.2%→**+41.7%** |
| `tampa__panel_painting` | `F5a_cost_gsdt` | +12.4%→**+11.5%** | +9.4%→**+8.5%** | +7.8%→**+6.6%** | +31.5%→**+30.9%** |
| `tampa__panel_painting` | `F5a_carbon_oge` | +14.2%→**+13.3%** | +0.3%→**-0.7%** | +14.5%→**+13.5%** | +17.9%→**+17.2%** |
| `tampa__paper` | `F4_energy` | +15.2%→**+10.3%** | -7.7%→**-12.3%** | +15.3%→**+10.0%** | +12.9%→**+8.8%** |
| `tampa__paper` | `F4_cost_gst` | +16.5%→**+11.7%** | -2.6%→**-7.0%** | +12.8%→**+7.3%** | +34.0%→**+30.9%** |
| `tampa__paper` | `F4_cost_gsdt` | +12.5%→**+7.5%** | +15.0%→**+11.3%** | +9.5%→**+3.8%** | +22.8%→**+19.2%** |
| `tampa__paper` | `F4_carbon_oge` | +15.3%→**+10.4%** | -7.7%→**-12.3%** | +15.7%→**+10.3%** | +13.7%→**+9.6%** |
| `tampa__paper` | `F5a_energy` | +9.8%→**+4.6%** | -1.7%→**-6.1%** | +9.7%→**+4.0%** | +9.1%→**+4.8%** |
| `tampa__paper` | `F5a_cost_gst` | +10.5%→**+5.3%** | +2.0%→**-2.2%** | +6.0%→**+0.1%** | +32.2%→**+28.9%** |
| `tampa__paper` | `F5a_cost_gsdt` | +7.3%→**+2.0%** | +10.3%→**+6.4%** | +4.4%→**-1.6%** | +18.3%→**+14.3%** |
| `tampa__paper` | `F5a_carbon_oge` | +10.7%→**+5.6%** | -3.8%→**-8.3%** | +11.2%→**+5.6%** | +11.1%→**+6.8%** |

## 5. S4.4 `ach_0.22_mod` Deterministic Reproduction Verification

| Case | S4.4 Recorded A EUI | Reproduced A EUI | S4.4 Recorded B (No-RH) | Reproduced B (No-RH) | Reproduced B (Reheat) | Abs Diff B (No-RH) |
|---|---:|---:|---:|---:|---:|---:|
| `guangzhou__panel_painting` | 85.49 | 85.49 | 80.95 | 80.95 | 82.82 | 0.0000 |
| `guangzhou__paper` | 89.11 | 89.11 | 84.18 | 84.18 | 86.37 | 0.0000 |
| `tampa__panel_painting` | 88.52 | 88.52 | 87.72 | 87.72 | 88.86 | 0.0000 |
| `tampa__paper` | 91.19 | 91.19 | 89.49 | 89.49 | 90.90 | 0.0000 |

## 6. Candidate-Level Audit Summary (Feasible Candidate Counts & Top-2 per Group)

| Group | Total Cands | Feasible | Best Step-2 (Existing) | Best Step-3 (Supp) | Selected Winner | Runner-Up Feasible |
|---|---:|---:|---|---|---|---|
| `singapore__historic__panel_painting__orig` | 7 | 7 | `s41_panel_painting_m3` (286.33) | `supp_coord_from_best_m3` (286.33) | **`s41_panel_painting_m3` (286.33)** | `supp_coord_from_best_m3` (286.33) |
| `singapore__historic__paper__orig` | 7 | 4 | `s41_paper_m3` (295.40) | `supp_coord_from_best_m3` (295.40) | **`s41_paper_m3` (295.40)** | `s41_mixed_organic_m3` (295.40) |
| `singapore__retrofitted__panel_painting__orig` | 7 | 7 | `s41_panel_painting_m3` (170.58) | `supp_coord_from_best_m3` (170.58) | **`s41_panel_painting_m3` (170.58)** | `s41_wooden_sculpture_m3` (170.58) |
| `singapore__retrofitted__paper__orig` | 7 | 4 | `s41_paper_m3` (176.57) | `supp_coord_from_best_m3` (176.57) | **`s41_paper_m3` (176.57)** | `s41_mixed_organic_m3` (176.57) |
| `singapore__modern__panel_painting__orig` | 7 | 7 | `s41_panel_painting_m3` (134.85) | `supp_coord_from_best_m3` (134.36) | **`supp_coord_from_best_m3` (134.36)** | `supp_global_fine_seeded_m3` (134.36) |
| `singapore__modern__paper__orig` | 7 | 4 | `s41_paper_m3` (138.36) | `supp_coord_from_best_m3` (138.36) | **`s41_paper_m3` (138.36)** | `s41_mixed_organic_m3` (138.36) |
| `guangzhou__historic__panel_painting__orig` | 7 | 6 | `s41_panel_painting_m3` (158.65) | `supp_coord_from_best_m3` (158.72) | **`s41_panel_painting_m3` (158.65)** | `supp_coord_from_best_m3` (158.72) |
| `guangzhou__historic__paper__orig` | 7 | 4 | `s41_paper_m3` (168.24) | `supp_coord_from_best_m3` (168.24) | **`s41_paper_m3` (168.24)** | `supp_coord_from_best_m3` (168.24) |
| `guangzhou__retrofitted__panel_painting__orig` | 7 | 7 | `s41_panel_painting_m3` (99.14) | `supp_coord_from_best_m3` (99.28) | **`s41_panel_painting_m3` (99.14)** | `supp_coord_from_best_m3` (99.28) |
| `guangzhou__retrofitted__paper__orig` | 7 | 4 | `s41_mixed_organic_m3` (104.92) | `supp_coord_from_best_m3` (104.16) | **`supp_coord_from_best_m3` (104.16)** | `supp_global_fine_seeded_m3` (104.16) |
| `guangzhou__modern__panel_painting__orig` | 11 | 10 | `s45_gz_panel_rh35` (81.10) | `supp_global_fine_seeded_m3` (78.95) | **`supp_global_fine_seeded_m3` (78.95)** | `supp_coord_from_best_m3` (80.85) |
| `guangzhou__modern__paper__orig` | 9 | 5 | `s41_mixed_organic_m3` (86.36) | `supp_coord_from_best_m3` (84.69) | **`supp_coord_from_best_m3` (84.69)** | `supp_global_fine_seeded_m3` (85.19) |
| `tampa__historic__panel_painting__orig` | 7 | 7 | `s41_panel_painting_m3` (164.19) | `supp_coord_from_best_m3` (164.19) | **`s41_panel_painting_m3` (164.19)** | `supp_coord_from_best_m3` (164.19) |
| `tampa__historic__paper__orig` | 7 | 4 | `s41_paper_m3` (174.35) | `supp_coord_from_best_m3` (174.35) | **`s41_paper_m3` (174.35)** | `supp_coord_from_best_m3` (174.35) |
| `tampa__retrofitted__panel_painting__orig` | 7 | 7 | `s41_wooden_furniture_a` (102.18) | `supp_global_fine_seeded_m3` (102.54) | **`s41_wooden_furniture_a` (102.18)** | `s41_panel_painting_m3` (102.54) |
| `tampa__retrofitted__paper__orig` | 7 | 4 | `s41_paper_m3` (107.36) | `supp_coord_from_best_m3` (107.36) | **`s41_paper_m3` (107.36)** | `supp_coord_from_best_m3` (107.36) |
| `tampa__modern__panel_painting__orig` | 9 | 7 | `s41_wooden_furniture_m3` (86.55) | `supp_coord_from_best_m3` (87.05) | **`s41_wooden_furniture_m3` (86.55)** | `supp_coord_from_best_m3` (87.05) |
| `tampa__modern__paper__orig` | 9 | 6 | `s44_panel_painting_ach022` (88.86) | `supp_global_fine_seeded_m3` (89.41) | **`s44_panel_painting_ach022` (88.86)** | `supp_global_fine_seeded_m3` (89.41) |
| `tampa__modern__panel_painting__tmyx` | 12 | 7 | `s42b_new_panel_painting_m3` (87.48) | `supp_coord_from_best_m3` (87.48) | **`s42b_new_panel_painting_m3` (87.48)** | `supp_coord_from_best_m3` (87.48) |
| `tampa__modern__paper__tmyx` | 12 | 4 | `s42b_new_paper_m3` (90.68) | `supp_coord_from_best_m3` (90.68) | **`s42b_new_paper_m3` (90.68)** | `supp_coord_from_best_m3` (90.68) |
| `guangzhou__modern__panel_painting__tmyx` | 14 | 11 | `s45_gz_panel_rh30` (84.88) | `supp_global_fine_seeded_m3` (84.44) | **`supp_global_fine_seeded_m3` (84.44)** | `s45_gz_panel_rh30` (84.88) |
| `guangzhou__modern__paper__tmyx` | 12 | 7 | `s47_orig_winner_supp_coord_from_best_m3` (88.11) | `supp_global_fine_seeded_m3` (88.30) | **`s47_orig_winner_supp_coord_from_best_m3` (88.11)** | `supp_global_fine_seeded_m3` (88.30) |

### 6.1 Key Audit Findings on Reheat Mechanism & Cross-Year Robustness

- **Why most `historic`/`retrofitted` no-reheat discrepancies disappear under reheat-inclusive EUI**: In leaky `historic` and `retrofitted` envelopes, `wooden_sculpture` and `mixed_organic` bands enforce higher winter/shoulder `RH_lo` (29%–36%) and narrower `RH_hi` ceilings to curb wood strain, triggering heavy low-sensible-load dehumidification reheat (`+8.5` to `+32.8 kWh/m²`). For example, `tampa/historic/mixed_organic` (`152.96 kWh/m²` no-reheat) rises to `201.54 kWh/m²` with reheat (well above `panel_painting` `164.19` and `paper` `174.35`). Across all 11 `(climate, tier, year)` cells after S4.7, reheat-inclusive baselines satisfy strict physical ordering (`panel_painting < paper < mixed_organic`).
- **Guangzhou `historic`/`retrofitted` `panel_painting` (`+0.31` / `+0.13 kWh/m²`)**: Applying the mandatory `RH_lo >= 30%` floor to all Guangzhou `panel_painting` candidates raises `historic` (`158.34 -> 158.65`) and `retrofitted` (`99.02 -> 99.14`) slightly relative to their legacy `RH >= 15%` S4.1 bands, confirming minimal winter humidification cost.
- **Cross-year check of Guangzhou `modern/panel_painting` CSWD winner (`78.95 kWh/m²`)**: When replayed verbatim on 2007–2021 TMYx, this tight single-year CSWD band yields `82.61 kWh/m²` with `viol_B = 0.0989` (`LM_B = 0.747`, `MaxSR_B = 0.879`), whereas the `s45_gz_panel_rh30` band (`81.29` CSWD -> `84.88` TMYx) remains `viol_B = 0.0000`. By contrast, the new `guangzhou/modern/paper` CSWD winner (`84.69 kWh/m²`) transfers to TMYx with `viol_B = 0.0000` (`88.11 kWh/m²`) and wins the TMYx paper audit.

## 7. Provenance & Methodology Notes

- **Weather files (EPW SHA-256)**:
  - `singapore_orig`: `SGP_Singapore.486980_IWEC.epw` (SHA-256: `b96fcb505cb4d64e16d24322b8bb7f98f5dfe32416ffbb77eb7726cb6ec6b506`)
  - `guangzhou_orig`: `CHN_Guangdong.Guangzhou.592870_CSWD.epw` (SHA-256: `8aba1405cf372b1266858ed2455d3b45d43a20315f9e450e72373d5a70b4a026`)
  - `tampa_orig`: `USA_FL_Tampa.Intl.AP.722110_TMY3.epw` (SHA-256: `70bfcdf8a79b9df57f062e0ba94cda9b9316ea53e3c1130a24b6c230eec90c45`)
  - `tampa_tmyx`: `USA_FL_Tampa.Intl.AP.722110_TMYx.2009-2023.epw` (SHA-256: `db2a32640d18fe9f118039af5c9de93baef7f13ec5ad150d6e9c629b065ab845`)
  - `guangzhou_tmyx`: `CHN_GD_Guangzhou.592870_TMYx.2007-2021.epw` (SHA-256: `40eb5ce37b7dc8c42f6653bde104edf8756ccee582e089c0862571a17f728218`)
- **No re-optimization / no retraining**: Per S4.7 protocol, all F4 and F5a trajectories remain bit-for-bit identical to S4.5 (`results_summary/S4.5/g3_results.json`), and all S4.3 dynamic strategies remain identical to `results_summary/S4.3/flexibility_results.json`. Because F5a was trained as a residual policy around the original S4.1/S4.5 `F6_M3` anchor, its recomputed capture ratios represent a conservative lower bound relative to retraining around the tightened S4.7 static baselines.
- **Unchanged tasks**: S4.5b, S4.5c (note original `F6_M3` anchor in manuscript), and S4.6 (2050 envelopes already self-consistent across profiles) are not re-run per S4.7 task card.
