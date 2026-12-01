# Task S3.1: F0-F3 Baseline Controllers Evaluation Summary

- **Model basis**: S1.3-calibrated 5-zone `MuseumROM` (S1.1b MBV buffer locked, `tau_buffer_h = 8.0 h`), evaluated with near-hard switching (`smooth_beta_t = 200.0`, `smooth_beta_w = 200000.0`) per `PLAN_ISCIENCE.md` Sec 5.7.
- **Climates**: `amsterdam` (`NLD_Amsterdam.062400_IWEC.epw`, Cfb), `tampa` (`TMY3`, Cfa), `chicago` (`TMY3`, Dfa), `golden` (`TMY3`, BSk).
- **Tiers**: `historic`, `retrofitted`, `modern` (total 12 climate x tier cells x 14 baseline strategies = 168 annual simulations).

## 1. Amsterdam (Cfb) F3 Kramer (2017) 7-Step Replication vs Published Table 4

Reference: Kramer, van Schijndel & Schellen (2017), *Building and Environment* 118:14-31, Table 4 (p. 26), Location 7 (Amsterdam).

| Building Tier (Our Model vs Kramer QoE) | Class AA (Ours / Lit) | Class A1 / As (Ours / Lit) | Class A2 / Ad (Ours / Lit) | Class B (Ours / Lit) |
|---|---:|---:|---:|---:|
| `historic` vs QoE 1 | 44.6% / 42% | 49.8% / 47% | 53.3% / 55% | 69.9% / 75% |
| `retrofitted` vs QoE 3 | 59.0% / 55% | 62.3% / 63% | 68.4% / 67% | 81.1% / 76% |
| `modern` vs QoE 4 | 53.1% / 53% | 57.4% / 61% | 61.6% / 64% | 81.8% / 74% |

**Attribution of magnitude differences vs Kramer et al. (2017) Table 4**:
1. **HVAC fan & distribution baseline**: Kramer (2017, Sec 4.3, p. 22) models Hermitage Amsterdam's constant-air-volume AHU where fan power reaches up to ~50% of total energy under loose classes (`As/Ad/B`), capping maximum relative savings at ~74-76% in `QoE 3/4`; our Layer A models variable-flow auxiliary fan energy proportional to thermal/coil load (`4%`), so deep load reductions translate more directly into site electricity savings.
2. **Building geometry & envelope ratios**: Our 5-zone Sinergym floorplan (`463.6 m2`, perimeter + core) has higher surface-to-volume ratio, explicit ASHRAE 62.1 museum outdoor air DCV, and S1.1b NORDTEST MBV buffer, whereas Kramer (2017) models the single-zone Hermitage Amsterdam exhibition hall with CO2-triggered ventilation.
3. **ASHRAE 2023 vs 2011 outer temperature cap**: Our `configs/envelopes.yaml` enforces the ASHRAE 2023 `25 C` outer temperature limit for `AA/A1/A2` (vs `26 C` in Kramer 2017 Table 3), while retaining identical `ATL` 90% comfort Eqs. (4)-(6) and 2190 h centered seasonal averaging Eq. (7).

## 2. F1 Grid Search Specification Record

| F1 Variant | Target Envelope | T Grid [C] (Step) | RH Grid [%] (Step) | Algorithm |
|---|---|---|---|---|
| `F1_annual_Bizot_2023` | `Bizot_2023` | `16.0..25.0` (`1.5 C`) | `40.0..60.0` (`5.0%`) | Global uniform sweep + 2-pass per-zone coordinate grid search |
| `F1_seasonal_Bizot_2023` | `Bizot_2023` | `16.0..25.0` (`1.5 C`) | `40.0..60.0` (`5.0%`) | 4-season (DJF/MAM/JJA/SON) global + 2-pass per-zone coordinate search |
| `F1_annual_ASHRAE_A1` | `ASHRAE_A1` | `11.0..25.0` (`2.0 C`) | `40.0..60.0` (`5.0%`) | Global uniform sweep + 2-pass per-zone coordinate grid search |
| `F1_seasonal_ASHRAE_A1` | `ASHRAE_A1` | `11.0..25.0` (`2.0 C`) | `40.0..60.0` (`5.0%`) | 4-season (DJF/MAM/JJA/SON) global + 2-pass per-zone coordinate search |

## 3. Full Matrix Summary (4 Climates x 3 Building Tiers x F0-F3)

| Climate | Tier | Controller | EUI [kWh/m2] | Sav vs F0 | Peak [kW] | Open ATL% | Panel LM | Panel MaxSR | Sculp MaxSR | Furn MaxSR | Paper LM | Mould Max | Bronze >42% [h] |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| amsterdam | historic | `F0_fixed_21C_50RH` | 337.4 | +0.0% | 52.7 | 87.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| amsterdam | historic | `F1_annual_Bizot_2023` | 189.9 | +43.7% | 40.2 | 0.0% | 1.17 | 0.00 | 0.00 | 0.00 | 1.39 | 0.000 | 8760 |
| amsterdam | historic | `F1_seasonal_Bizot_2023` | 183.9 | +45.5% | 39.3 | 0.0% | 1.11 | 0.16 | 0.24 | 0.19 | 1.26 | 0.000 | 8760 |
| amsterdam | historic | `F1_annual_ASHRAE_A1` | 156.1 | +53.7% | 31.7 | 0.0% | 1.59 | 0.00 | 0.00 | 0.00 | 2.15 | 0.000 | 8760 |
| amsterdam | historic | `F1_seasonal_ASHRAE_A1` | 135.3 | +59.9% | 56.0 | 0.0% | 1.43 | 0.00 | 0.00 | 0.00 | 1.77 | 0.000 | 8760 |
| amsterdam | historic | `F2_ASHRAE_AA` | 135.7 | +59.8% | 31.9 | 0.0% | 1.34 | 0.18 | 0.28 | 0.15 | 1.53 | 0.000 | 8760 |
| amsterdam | historic | `F2_ASHRAE_A1` | 74.8 | +77.8% | 24.1 | 0.0% | 1.31 | 0.32 | 0.52 | 0.28 | 1.62 | 0.000 | 8760 |
| amsterdam | historic | `F2_ASHRAE_A2` | 91.9 | +72.8% | 24.6 | 0.0% | 1.45 | 0.38 | 0.54 | 0.28 | 1.79 | 0.000 | 8673 |
| amsterdam | historic | `F2_ASHRAE_B` | 29.2 | +91.4% | 19.5 | 12.6% | 1.12 | 0.80 | 1.15 | 0.63 | 1.25 | 0.000 | 8760 |
| amsterdam | historic | `F2_Bizot_2023` | 102.7 | +69.6% | 36.5 | 26.6% | 1.07 | 0.40 | 0.63 | 0.36 | 1.09 | 0.000 | 7069 |
| amsterdam | historic | `F3_Kramer2017_ASHRAE_AA` | 187.0 | +44.6% | 41.0 | 100.0% | 1.03 | 0.20 | 0.32 | 0.20 | 1.02 | 0.000 | 8760 |
| amsterdam | historic | `F3_Kramer2017_ASHRAE_A1` | 169.2 | +49.8% | 38.9 | 100.0% | 1.04 | 0.27 | 0.40 | 0.59 | 1.03 | 0.000 | 6333 |
| amsterdam | historic | `F3_Kramer2017_ASHRAE_A2` | 157.7 | +53.3% | 40.0 | 100.0% | 1.03 | 0.42 | 0.65 | 0.42 | 1.02 | 0.000 | 6062 |
| amsterdam | historic | `F3_Kramer2017_ASHRAE_B` | 101.7 | +69.9% | 53.8 | 100.0% | 1.04 | 0.46 | 0.81 | 0.65 | 1.04 | 0.000 | 7005 |
| amsterdam | retrofitted | `F0_fixed_21C_50RH` | 173.4 | +0.0% | 28.5 | 87.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_annual_Bizot_2023` | 97.0 | +44.0% | 19.9 | 0.0% | 1.17 | 0.00 | 0.00 | 0.00 | 1.39 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_seasonal_Bizot_2023` | 91.7 | +47.1% | 20.1 | 0.0% | 1.13 | 0.16 | 0.24 | 0.14 | 1.29 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_annual_ASHRAE_A1` | 92.1 | +46.9% | 18.4 | 0.0% | 1.30 | 0.00 | 0.00 | 0.00 | 1.61 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_seasonal_ASHRAE_A1` | 80.7 | +53.4% | 31.5 | 0.0% | 1.26 | 0.16 | 0.24 | 0.19 | 1.48 | 0.000 | 8760 |
| amsterdam | retrofitted | `F2_ASHRAE_AA` | 58.0 | +66.5% | 15.9 | 0.0% | 1.26 | 0.19 | 0.29 | 0.17 | 1.41 | 0.000 | 8760 |
| amsterdam | retrofitted | `F2_ASHRAE_A1` | 60.9 | +64.9% | 16.5 | 0.0% | 1.28 | 0.30 | 0.52 | 0.27 | 1.58 | 0.000 | 8760 |
| amsterdam | retrofitted | `F2_ASHRAE_A2` | 63.8 | +63.2% | 16.8 | 0.0% | 1.43 | 0.38 | 0.59 | 0.29 | 1.75 | 0.000 | 8567 |
| amsterdam | retrofitted | `F2_ASHRAE_B` | 32.9 | +81.0% | 14.0 | 14.5% | 1.08 | 0.80 | 1.15 | 0.65 | 1.18 | 0.000 | 8760 |
| amsterdam | retrofitted | `F2_Bizot_2023` | 25.8 | +85.1% | 17.4 | 29.9% | 1.00 | 0.36 | 0.61 | 0.36 | 0.97 | 0.000 | 7021 |
| amsterdam | retrofitted | `F3_Kramer2017_ASHRAE_AA` | 71.1 | +59.0% | 21.6 | 100.0% | 0.98 | 0.20 | 0.31 | 0.20 | 0.95 | 0.000 | 8760 |
| amsterdam | retrofitted | `F3_Kramer2017_ASHRAE_A1` | 65.4 | +62.3% | 19.2 | 100.0% | 1.01 | 0.23 | 0.35 | 0.49 | 0.97 | 0.000 | 6400 |
| amsterdam | retrofitted | `F3_Kramer2017_ASHRAE_A2` | 54.7 | +68.4% | 20.6 | 100.0% | 0.99 | 0.40 | 0.65 | 0.40 | 0.95 | 0.000 | 6230 |
| amsterdam | retrofitted | `F3_Kramer2017_ASHRAE_B` | 32.8 | +81.1% | 32.6 | 100.0% | 1.01 | 0.34 | 0.61 | 0.55 | 0.98 | 0.000 | 6687 |
| amsterdam | modern | `F0_fixed_21C_50RH` | 132.5 | +0.0% | 21.1 | 87.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| amsterdam | modern | `F1_annual_Bizot_2023` | 78.9 | +40.5% | 15.5 | 0.0% | 1.17 | 0.00 | 0.00 | 0.00 | 1.39 | 0.000 | 8760 |
| amsterdam | modern | `F1_seasonal_Bizot_2023` | 72.9 | +45.0% | 13.9 | 0.0% | 1.12 | 0.26 | 0.40 | 0.26 | 1.25 | 0.000 | 8760 |
| amsterdam | modern | `F1_annual_ASHRAE_A1` | 78.5 | +40.8% | 15.8 | 0.0% | 1.06 | 0.00 | 0.00 | 0.00 | 1.21 | 0.000 | 8760 |
| amsterdam | modern | `F1_seasonal_ASHRAE_A1` | 69.1 | +47.9% | 15.1 | 0.0% | 1.16 | 0.29 | 0.42 | 0.27 | 1.30 | 0.000 | 8760 |
| amsterdam | modern | `F2_ASHRAE_AA` | 51.6 | +61.1% | 14.1 | 0.9% | 1.24 | 0.19 | 0.30 | 0.17 | 1.36 | 0.000 | 8760 |
| amsterdam | modern | `F2_ASHRAE_A1` | 64.6 | +51.2% | 14.6 | 0.0% | 1.28 | 0.30 | 0.53 | 0.26 | 1.57 | 0.000 | 8760 |
| amsterdam | modern | `F2_ASHRAE_A2` | 65.8 | +50.3% | 14.9 | 0.0% | 1.42 | 0.38 | 0.60 | 0.28 | 1.74 | 0.000 | 8473 |
| amsterdam | modern | `F2_ASHRAE_B` | 40.9 | +69.1% | 15.4 | 14.6% | 1.06 | 0.78 | 1.13 | 0.65 | 1.17 | 0.000 | 8760 |
| amsterdam | modern | `F2_Bizot_2023` | 23.5 | +82.3% | 11.5 | 32.7% | 0.96 | 0.33 | 0.62 | 0.36 | 0.92 | 0.000 | 6689 |
| amsterdam | modern | `F3_Kramer2017_ASHRAE_AA` | 62.2 | +53.1% | 14.7 | 100.0% | 0.96 | 0.20 | 0.31 | 0.21 | 0.92 | 0.000 | 8760 |
| amsterdam | modern | `F3_Kramer2017_ASHRAE_A1` | 56.5 | +57.4% | 13.9 | 100.0% | 1.00 | 0.21 | 0.33 | 0.49 | 0.95 | 0.000 | 6207 |
| amsterdam | modern | `F3_Kramer2017_ASHRAE_A2` | 50.8 | +61.6% | 14.3 | 100.0% | 0.97 | 0.40 | 0.65 | 0.39 | 0.93 | 0.000 | 6057 |
| amsterdam | modern | `F3_Kramer2017_ASHRAE_B` | 24.1 | +81.8% | 20.0 | 100.0% | 0.99 | 0.33 | 0.72 | 0.57 | 0.96 | 0.000 | 6633 |
| tampa | historic | `F0_fixed_21C_50RH` | 317.9 | +0.0% | 43.6 | 16.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| tampa | historic | `F1_annual_Bizot_2023` | 242.2 | +23.8% | 44.5 | 8.6% | 0.75 | 0.00 | 0.00 | 0.00 | 0.74 | 0.000 | 8760 |
| tampa | historic | `F1_seasonal_Bizot_2023` | 224.9 | +29.2% | 38.7 | 18.2% | 0.73 | 0.00 | 0.00 | 0.00 | 0.70 | 0.000 | 8760 |
| tampa | historic | `F1_annual_ASHRAE_A1` | 240.6 | +24.3% | 46.0 | 16.9% | 0.72 | 0.00 | 0.00 | 0.00 | 0.69 | 0.000 | 8760 |
| tampa | historic | `F1_seasonal_ASHRAE_A1` | 224.3 | +29.4% | 35.5 | 20.4% | 0.76 | 0.00 | 0.00 | 0.00 | 0.73 | 0.000 | 8760 |
| tampa | historic | `F2_ASHRAE_AA` | 213.0 | +33.0% | 22.1 | 19.1% | 0.63 | 0.18 | 0.30 | 0.10 | 0.53 | 0.000 | 8760 |
| tampa | historic | `F2_ASHRAE_A1` | 145.2 | +54.3% | 37.9 | 19.1% | 0.53 | 0.28 | 0.49 | 0.21 | 0.44 | 0.000 | 8760 |
| tampa | historic | `F2_ASHRAE_A2` | 164.1 | +48.4% | 20.2 | 19.1% | 0.58 | 0.34 | 0.63 | 0.21 | 0.48 | 0.000 | 8455 |
| tampa | historic | `F2_ASHRAE_B` | 51.5 | +83.8% | 22.8 | 21.8% | 0.42 | 0.62 | 1.06 | 0.53 | 0.32 | 0.000 | 8760 |
| tampa | historic | `F2_Bizot_2023` | 156.0 | +50.9% | 24.0 | 69.4% | 0.59 | 0.33 | 0.60 | 0.29 | 0.50 | 0.000 | 8378 |
| tampa | historic | `F3_Kramer2017_ASHRAE_AA` | 227.1 | +28.6% | 39.6 | 100.0% | 0.60 | 0.19 | 0.31 | 0.18 | 0.49 | 0.000 | 8760 |
| tampa | historic | `F3_Kramer2017_ASHRAE_A1` | 162.9 | +48.7% | 40.9 | 100.0% | 0.52 | 0.27 | 0.48 | 0.44 | 0.43 | 0.000 | 8760 |
| tampa | historic | `F3_Kramer2017_ASHRAE_A2` | 177.3 | +44.2% | 38.4 | 100.0% | 0.56 | 0.36 | 0.59 | 0.36 | 0.47 | 0.000 | 8140 |
| tampa | historic | `F3_Kramer2017_ASHRAE_B` | 104.4 | +67.2% | 40.1 | 100.0% | 0.50 | 0.59 | 1.00 | 0.56 | 0.40 | 0.000 | 8760 |
| tampa | retrofitted | `F0_fixed_21C_50RH` | 192.6 | +0.0% | 23.7 | 16.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| tampa | retrofitted | `F1_annual_Bizot_2023` | 143.7 | +25.4% | 24.2 | 8.6% | 0.75 | 0.00 | 0.00 | 0.00 | 0.74 | 0.000 | 8760 |
| tampa | retrofitted | `F1_seasonal_Bizot_2023` | 136.4 | +29.2% | 19.9 | 0.6% | 0.79 | 0.00 | 0.00 | 0.00 | 0.78 | 0.000 | 8760 |
| tampa | retrofitted | `F1_annual_ASHRAE_A1` | 143.2 | +25.7% | 25.2 | 16.9% | 0.72 | 0.00 | 0.00 | 0.00 | 0.69 | 0.000 | 8760 |
| tampa | retrofitted | `F1_seasonal_ASHRAE_A1` | 137.3 | +28.7% | 19.3 | 1.6% | 0.78 | 0.00 | 0.00 | 0.00 | 0.77 | 0.000 | 8760 |
| tampa | retrofitted | `F2_ASHRAE_AA` | 136.5 | +29.1% | 14.6 | 19.2% | 0.64 | 0.18 | 0.30 | 0.10 | 0.53 | 0.000 | 8760 |
| tampa | retrofitted | `F2_ASHRAE_A1` | 97.7 | +49.3% | 25.3 | 19.2% | 0.53 | 0.28 | 0.48 | 0.20 | 0.44 | 0.000 | 8760 |
| tampa | retrofitted | `F2_ASHRAE_A2` | 106.5 | +44.7% | 14.2 | 19.2% | 0.58 | 0.34 | 0.62 | 0.21 | 0.49 | 0.000 | 8438 |
| tampa | retrofitted | `F2_ASHRAE_B` | 35.9 | +81.4% | 12.6 | 24.5% | 0.42 | 0.61 | 1.06 | 0.60 | 0.31 | 0.000 | 8760 |
| tampa | retrofitted | `F2_Bizot_2023` | 99.9 | +48.2% | 14.7 | 66.4% | 0.58 | 0.35 | 0.58 | 0.33 | 0.49 | 0.000 | 8282 |
| tampa | retrofitted | `F3_Kramer2017_ASHRAE_AA` | 140.5 | +27.1% | 21.0 | 100.0% | 0.61 | 0.19 | 0.31 | 0.19 | 0.50 | 0.000 | 8760 |
| tampa | retrofitted | `F3_Kramer2017_ASHRAE_A1` | 103.1 | +46.5% | 21.7 | 100.0% | 0.53 | 0.25 | 0.48 | 0.43 | 0.44 | 0.000 | 8760 |
| tampa | retrofitted | `F3_Kramer2017_ASHRAE_A2` | 109.5 | +43.2% | 20.3 | 100.0% | 0.57 | 0.35 | 0.57 | 0.35 | 0.47 | 0.000 | 8148 |
| tampa | retrofitted | `F3_Kramer2017_ASHRAE_B` | 67.9 | +64.8% | 23.3 | 100.0% | 0.51 | 0.50 | 1.02 | 0.56 | 0.42 | 0.000 | 8760 |
| tampa | modern | `F0_fixed_21C_50RH` | 152.0 | +0.0% | 17.7 | 16.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| tampa | modern | `F1_annual_Bizot_2023` | 115.5 | +24.0% | 17.8 | 8.6% | 0.75 | 0.00 | 0.00 | 0.00 | 0.74 | 0.000 | 8760 |
| tampa | modern | `F1_seasonal_Bizot_2023` | 111.2 | +26.9% | 16.1 | 0.6% | 0.80 | 0.00 | 0.00 | 0.00 | 0.80 | 0.000 | 8760 |
| tampa | modern | `F1_annual_ASHRAE_A1` | 117.8 | +22.5% | 18.7 | 16.9% | 0.72 | 0.00 | 0.00 | 0.00 | 0.69 | 0.000 | 8760 |
| tampa | modern | `F1_seasonal_ASHRAE_A1` | 111.6 | +26.6% | 15.7 | 1.6% | 0.78 | 0.00 | 0.00 | 0.00 | 0.77 | 0.000 | 8760 |
| tampa | modern | `F2_ASHRAE_AA` | 120.2 | +20.9% | 13.0 | 19.3% | 0.68 | 0.18 | 0.30 | 0.09 | 0.58 | 0.000 | 8760 |
| tampa | modern | `F2_ASHRAE_A1` | 104.0 | +31.6% | 31.9 | 19.3% | 0.57 | 0.27 | 0.48 | 0.18 | 0.49 | 0.000 | 8760 |
| tampa | modern | `F2_ASHRAE_A2` | 98.8 | +35.0% | 12.7 | 19.3% | 0.63 | 0.34 | 0.63 | 0.18 | 0.54 | 0.000 | 8463 |
| tampa | modern | `F2_ASHRAE_B` | 59.0 | +61.2% | 21.1 | 25.4% | 0.46 | 0.55 | 1.05 | 0.47 | 0.37 | 0.000 | 8760 |
| tampa | modern | `F2_Bizot_2023` | 94.2 | +38.0% | 13.8 | 60.2% | 0.62 | 0.31 | 0.57 | 0.31 | 0.53 | 0.000 | 8247 |
| tampa | modern | `F3_Kramer2017_ASHRAE_AA` | 124.6 | +18.0% | 15.7 | 100.0% | 0.65 | 0.18 | 0.30 | 0.18 | 0.55 | 0.000 | 8760 |
| tampa | modern | `F3_Kramer2017_ASHRAE_A1` | 108.0 | +29.0% | 23.1 | 100.0% | 0.56 | 0.24 | 0.46 | 0.41 | 0.48 | 0.000 | 8760 |
| tampa | modern | `F3_Kramer2017_ASHRAE_A2` | 102.8 | +32.4% | 15.2 | 100.0% | 0.61 | 0.33 | 0.55 | 0.33 | 0.52 | 0.000 | 8139 |
| tampa | modern | `F3_Kramer2017_ASHRAE_B` | 68.8 | +54.7% | 16.7 | 100.0% | 0.53 | 0.48 | 0.95 | 0.54 | 0.45 | 0.000 | 8760 |
| chicago | historic | `F0_fixed_21C_50RH` | 433.1 | +0.0% | 77.1 | 42.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| chicago | historic | `F1_annual_Bizot_2023` | 305.5 | +29.5% | 64.6 | 2.2% | 1.17 | 0.00 | 0.00 | 0.00 | 1.39 | 0.000 | 8760 |
| chicago | historic | `F1_seasonal_Bizot_2023` | 276.2 | +36.2% | 61.1 | 2.2% | 1.16 | 0.42 | 0.68 | 0.49 | 1.27 | 0.000 | 6600 |
| chicago | historic | `F1_annual_ASHRAE_A1` | 249.4 | +42.4% | 50.7 | 0.0% | 1.96 | 0.00 | 0.00 | 0.00 | 2.89 | 0.000 | 8760 |
| chicago | historic | `F1_seasonal_ASHRAE_A1` | 208.8 | +51.8% | 78.8 | 0.3% | 1.38 | 0.39 | 0.62 | 0.43 | 1.59 | 0.000 | 8759 |
| chicago | historic | `F2_ASHRAE_AA` | 203.3 | +53.1% | 56.6 | 20.6% | 1.17 | 0.18 | 0.32 | 0.21 | 1.20 | 0.000 | 8760 |
| chicago | historic | `F2_ASHRAE_A1` | 122.3 | +71.8% | 44.8 | 20.6% | 1.09 | 0.34 | 0.57 | 0.34 | 1.15 | 0.000 | 8760 |
| chicago | historic | `F2_ASHRAE_A2` | 116.3 | +73.1% | 43.1 | 20.6% | 1.26 | 0.40 | 0.69 | 0.41 | 1.30 | 0.000 | 6647 |
| chicago | historic | `F2_ASHRAE_B` | 60.5 | +86.0% | 33.6 | 16.2% | 0.99 | 0.75 | 1.16 | 0.43 | 0.94 | 0.000 | 8760 |
| chicago | historic | `F2_Bizot_2023` | 194.2 | +55.1% | 61.1 | 27.8% | 0.99 | 0.39 | 0.64 | 0.46 | 0.92 | 0.000 | 4648 |
| chicago | historic | `F3_Kramer2017_ASHRAE_AA` | 262.9 | +39.3% | 59.9 | 100.0% | 0.95 | 0.19 | 0.31 | 0.22 | 0.88 | 0.000 | 8760 |
| chicago | historic | `F3_Kramer2017_ASHRAE_A1` | 241.3 | +44.3% | 58.2 | 100.0% | 1.00 | 0.27 | 0.42 | 0.73 | 0.92 | 0.000 | 4401 |
| chicago | historic | `F3_Kramer2017_ASHRAE_A2` | 233.9 | +46.0% | 59.0 | 100.0% | 0.97 | 0.41 | 0.65 | 0.47 | 0.89 | 0.000 | 4271 |
| chicago | historic | `F3_Kramer2017_ASHRAE_B` | 166.8 | +61.5% | 66.5 | 100.0% | 1.03 | 0.48 | 0.87 | 0.87 | 0.94 | 0.000 | 4551 |
| chicago | retrofitted | `F0_fixed_21C_50RH` | 231.7 | +0.0% | 41.4 | 42.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| chicago | retrofitted | `F1_annual_Bizot_2023` | 159.1 | +31.3% | 32.4 | 2.2% | 1.31 | 0.00 | 0.00 | 0.00 | 1.56 | 0.000 | 8760 |
| chicago | retrofitted | `F1_seasonal_Bizot_2023` | 139.7 | +39.7% | 30.8 | 2.2% | 1.16 | 0.42 | 0.68 | 0.49 | 1.27 | 0.000 | 6600 |
| chicago | retrofitted | `F1_annual_ASHRAE_A1` | 144.4 | +37.7% | 26.8 | 0.0% | 1.78 | 0.00 | 0.00 | 0.00 | 2.41 | 0.000 | 8760 |
| chicago | retrofitted | `F1_seasonal_ASHRAE_A1` | 112.9 | +51.3% | 42.8 | 0.3% | 1.30 | 0.34 | 0.54 | 0.37 | 1.46 | 0.000 | 8760 |
| chicago | retrofitted | `F2_ASHRAE_AA` | 94.3 | +59.3% | 27.7 | 21.1% | 1.13 | 0.19 | 0.31 | 0.21 | 1.14 | 0.000 | 8760 |
| chicago | retrofitted | `F2_ASHRAE_A1` | 72.0 | +68.9% | 19.0 | 20.6% | 1.06 | 0.33 | 0.57 | 0.33 | 1.11 | 0.000 | 8760 |
| chicago | retrofitted | `F2_ASHRAE_A2` | 65.6 | +71.7% | 19.0 | 20.6% | 1.22 | 0.39 | 0.68 | 0.41 | 1.26 | 0.000 | 6167 |
| chicago | retrofitted | `F2_ASHRAE_B` | 42.9 | +81.5% | 16.5 | 16.3% | 0.94 | 0.75 | 1.15 | 0.42 | 0.89 | 0.000 | 8760 |
| chicago | retrofitted | `F2_Bizot_2023` | 82.3 | +64.5% | 30.8 | 32.6% | 0.96 | 0.40 | 0.66 | 0.46 | 0.88 | 0.000 | 4474 |
| chicago | retrofitted | `F3_Kramer2017_ASHRAE_AA` | 119.9 | +48.2% | 30.3 | 100.0% | 0.93 | 0.19 | 0.31 | 0.23 | 0.86 | 0.000 | 8760 |
| chicago | retrofitted | `F3_Kramer2017_ASHRAE_A1` | 106.9 | +53.8% | 29.2 | 100.0% | 0.99 | 0.24 | 0.41 | 0.69 | 0.90 | 0.000 | 4377 |
| chicago | retrofitted | `F3_Kramer2017_ASHRAE_A2` | 102.6 | +55.7% | 29.8 | 100.0% | 0.95 | 0.41 | 0.66 | 0.46 | 0.87 | 0.000 | 4286 |
| chicago | retrofitted | `F3_Kramer2017_ASHRAE_B` | 67.3 | +70.9% | 38.4 | 100.0% | 1.01 | 0.46 | 0.89 | 0.84 | 0.91 | 0.000 | 4316 |
| chicago | modern | `F0_fixed_21C_50RH` | 174.1 | +0.0% | 30.4 | 42.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| chicago | modern | `F1_annual_Bizot_2023` | 120.3 | +30.9% | 22.1 | 2.2% | 1.31 | 0.00 | 0.00 | 0.00 | 1.56 | 0.000 | 8760 |
| chicago | modern | `F1_seasonal_Bizot_2023` | 105.3 | +39.5% | 20.9 | 2.2% | 1.19 | 0.42 | 0.68 | 0.44 | 1.30 | 0.000 | 6600 |
| chicago | modern | `F1_annual_ASHRAE_A1` | 115.8 | +33.5% | 20.2 | 0.0% | 1.45 | 0.00 | 0.00 | 0.00 | 1.80 | 0.000 | 8760 |
| chicago | modern | `F1_seasonal_ASHRAE_A1` | 90.9 | +47.8% | 23.3 | 0.3% | 1.30 | 0.30 | 0.46 | 0.42 | 1.43 | 0.000 | 6600 |
| chicago | modern | `F2_ASHRAE_AA` | 77.3 | +55.6% | 18.0 | 32.4% | 1.11 | 0.19 | 0.31 | 0.21 | 1.13 | 0.000 | 8760 |
| chicago | modern | `F2_ASHRAE_A1` | 71.4 | +59.0% | 16.8 | 20.6% | 1.06 | 0.32 | 0.57 | 0.33 | 1.12 | 0.000 | 8760 |
| chicago | modern | `F2_ASHRAE_A2` | 66.1 | +62.0% | 17.0 | 20.6% | 1.22 | 0.38 | 0.67 | 0.40 | 1.27 | 0.000 | 6176 |
| chicago | modern | `F2_ASHRAE_B` | 50.0 | +71.3% | 15.0 | 16.1% | 0.94 | 0.74 | 1.13 | 0.45 | 0.92 | 0.000 | 8760 |
| chicago | modern | `F2_Bizot_2023` | 63.9 | +63.3% | 20.9 | 36.5% | 0.95 | 0.34 | 0.61 | 0.44 | 0.87 | 0.000 | 4476 |
| chicago | modern | `F3_Kramer2017_ASHRAE_AA` | 96.9 | +44.4% | 21.3 | 100.0% | 0.93 | 0.19 | 0.30 | 0.22 | 0.87 | 0.000 | 8760 |
| chicago | modern | `F3_Kramer2017_ASHRAE_A1` | 86.4 | +50.4% | 20.5 | 100.0% | 0.99 | 0.27 | 0.46 | 0.71 | 0.91 | 0.000 | 4370 |
| chicago | modern | `F3_Kramer2017_ASHRAE_A2` | 83.9 | +51.8% | 20.9 | 100.0% | 0.95 | 0.39 | 0.62 | 0.43 | 0.88 | 0.000 | 4264 |
| chicago | modern | `F3_Kramer2017_ASHRAE_B` | 47.6 | +72.6% | 24.0 | 100.0% | 1.01 | 0.52 | 0.91 | 0.88 | 0.93 | 0.000 | 4384 |
| golden | historic | `F0_fixed_21C_50RH` | 378.6 | +0.0% | 75.1 | 56.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| golden | historic | `F1_annual_Bizot_2023` | 251.7 | +33.5% | 60.6 | 0.6% | 1.71 | 0.00 | 0.00 | 0.00 | 2.02 | 0.000 | 8760 |
| golden | historic | `F1_seasonal_Bizot_2023` | 232.3 | +38.6% | 59.7 | 0.6% | 1.48 | 0.22 | 0.33 | 0.33 | 1.67 | 0.000 | 6600 |
| golden | historic | `F1_annual_ASHRAE_A1` | 203.4 | +46.3% | 48.6 | 0.0% | 2.48 | 0.00 | 0.00 | 0.00 | 3.67 | 0.000 | 8760 |
| golden | historic | `F1_seasonal_ASHRAE_A1` | 173.7 | +54.1% | 47.3 | 0.0% | 1.87 | 0.20 | 0.30 | 0.30 | 2.30 | 0.000 | 6600 |
| golden | historic | `F2_ASHRAE_AA` | 149.1 | +60.6% | 55.5 | 12.2% | 1.38 | 0.19 | 0.30 | 0.15 | 1.49 | 0.000 | 8760 |
| golden | historic | `F2_ASHRAE_A1` | 107.2 | +71.7% | 43.1 | 11.6% | 1.51 | 0.21 | 0.52 | 0.24 | 1.71 | 0.000 | 8760 |
| golden | historic | `F2_ASHRAE_A2` | 86.1 | +77.3% | 42.5 | 11.6% | 1.70 | 0.40 | 0.60 | 0.23 | 1.90 | 0.000 | 4271 |
| golden | historic | `F2_ASHRAE_B` | 64.6 | +82.9% | 31.5 | 16.1% | 1.44 | 0.35 | 1.03 | 0.20 | 1.50 | 0.000 | 6804 |
| golden | historic | `F2_Bizot_2023` | 156.4 | +58.7% | 59.7 | 32.8% | 1.21 | 0.36 | 0.62 | 0.18 | 1.15 | 0.000 | 1980 |
| golden | historic | `F3_Kramer2017_ASHRAE_AA` | 226.9 | +40.1% | 62.7 | 100.0% | 1.04 | 0.19 | 0.30 | 0.10 | 0.99 | 0.000 | 8760 |
| golden | historic | `F3_Kramer2017_ASHRAE_A1` | 199.7 | +47.3% | 60.8 | 100.0% | 1.36 | 0.18 | 0.31 | 0.20 | 1.28 | 0.000 | 1392 |
| golden | historic | `F3_Kramer2017_ASHRAE_A2` | 205.4 | +45.7% | 61.8 | 100.0% | 1.18 | 0.36 | 0.62 | 0.18 | 1.12 | 0.000 | 1645 |
| golden | historic | `F3_Kramer2017_ASHRAE_B` | 127.7 | +66.3% | 59.2 | 100.0% | 1.53 | 0.37 | 0.64 | 0.38 | 1.46 | 0.000 | 1575 |
| golden | retrofitted | `F0_fixed_21C_50RH` | 205.6 | +0.0% | 40.0 | 56.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| golden | retrofitted | `F1_annual_Bizot_2023` | 133.2 | +35.2% | 30.2 | 0.6% | 1.71 | 0.00 | 0.00 | 0.00 | 2.02 | 0.000 | 8760 |
| golden | retrofitted | `F1_seasonal_Bizot_2023` | 121.5 | +40.9% | 29.7 | 0.6% | 1.53 | 0.31 | 0.47 | 0.37 | 1.72 | 0.000 | 4392 |
| golden | retrofitted | `F1_annual_ASHRAE_A1` | 121.5 | +40.9% | 25.0 | 0.0% | 2.32 | 0.00 | 0.00 | 0.00 | 3.13 | 0.000 | 8760 |
| golden | retrofitted | `F1_seasonal_ASHRAE_A1` | 101.5 | +50.6% | 30.5 | 0.0% | 1.69 | 0.22 | 0.33 | 0.33 | 1.99 | 0.000 | 6600 |
| golden | retrofitted | `F2_ASHRAE_AA` | 73.5 | +64.2% | 26.7 | 14.4% | 1.30 | 0.19 | 0.30 | 0.15 | 1.38 | 0.000 | 8760 |
| golden | retrofitted | `F2_ASHRAE_A1` | 72.9 | +64.6% | 17.0 | 11.8% | 1.45 | 0.21 | 0.51 | 0.25 | 1.63 | 0.000 | 8760 |
| golden | retrofitted | `F2_ASHRAE_A2` | 60.0 | +70.8% | 16.6 | 11.8% | 1.63 | 0.39 | 0.59 | 0.24 | 1.81 | 0.000 | 4064 |
| golden | retrofitted | `F2_ASHRAE_B` | 52.0 | +74.7% | 13.0 | 15.7% | 1.35 | 0.30 | 1.02 | 0.21 | 1.38 | 0.000 | 6747 |
| golden | retrofitted | `F2_Bizot_2023` | 67.9 | +67.0% | 29.7 | 39.4% | 1.15 | 0.33 | 0.58 | 0.17 | 1.06 | 0.000 | 1691 |
| golden | retrofitted | `F3_Kramer2017_ASHRAE_AA` | 105.6 | +48.6% | 32.0 | 100.0% | 1.01 | 0.19 | 0.30 | 0.09 | 0.95 | 0.000 | 8760 |
| golden | retrofitted | `F3_Kramer2017_ASHRAE_A1` | 86.6 | +57.9% | 30.9 | 100.0% | 1.32 | 0.18 | 0.31 | 0.21 | 1.23 | 0.000 | 1388 |
| golden | retrofitted | `F3_Kramer2017_ASHRAE_A2` | 92.0 | +55.3% | 31.5 | 100.0% | 1.15 | 0.32 | 0.59 | 0.17 | 1.07 | 0.000 | 1627 |
| golden | retrofitted | `F3_Kramer2017_ASHRAE_B` | 48.4 | +76.4% | 34.3 | 100.0% | 1.47 | 0.37 | 0.58 | 0.40 | 1.37 | 0.000 | 1424 |
| golden | modern | `F0_fixed_21C_50RH` | 161.1 | +0.0% | 29.5 | 56.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| golden | modern | `F1_annual_Bizot_2023` | 105.6 | +34.4% | 20.6 | 0.6% | 1.71 | 0.00 | 0.00 | 0.00 | 2.02 | 0.000 | 8760 |
| golden | modern | `F1_seasonal_Bizot_2023` | 96.3 | +40.2% | 20.2 | 0.8% | 1.53 | 0.31 | 0.47 | 0.41 | 1.69 | 0.000 | 2208 |
| golden | modern | `F1_annual_ASHRAE_A1` | 100.7 | +37.5% | 16.8 | 0.0% | 1.89 | 0.00 | 0.00 | 0.00 | 2.34 | 0.000 | 8760 |
| golden | modern | `F1_seasonal_ASHRAE_A1` | 85.8 | +46.7% | 18.3 | 0.1% | 1.66 | 0.31 | 0.47 | 0.41 | 1.89 | 0.000 | 4416 |
| golden | modern | `F2_ASHRAE_AA` | 67.3 | +58.2% | 17.3 | 21.5% | 1.28 | 0.18 | 0.30 | 0.16 | 1.35 | 0.000 | 8760 |
| golden | modern | `F2_ASHRAE_A1` | 72.7 | +54.9% | 12.8 | 11.8% | 1.44 | 0.20 | 0.51 | 0.26 | 1.62 | 0.000 | 8760 |
| golden | modern | `F2_ASHRAE_A2` | 63.1 | +60.8% | 12.7 | 11.8% | 1.61 | 0.38 | 0.58 | 0.25 | 1.79 | 0.000 | 4334 |
| golden | modern | `F2_ASHRAE_B` | 54.7 | +66.0% | 11.8 | 15.3% | 1.33 | 0.35 | 1.01 | 0.21 | 1.38 | 0.000 | 6963 |
| golden | modern | `F2_Bizot_2023` | 57.8 | +64.1% | 20.2 | 26.6% | 1.09 | 0.30 | 0.61 | 0.21 | 1.00 | 0.000 | 2191 |
| golden | modern | `F3_Kramer2017_ASHRAE_AA` | 94.0 | +41.7% | 22.8 | 100.0% | 1.01 | 0.16 | 0.30 | 0.12 | 0.95 | 0.000 | 8760 |
| golden | modern | `F3_Kramer2017_ASHRAE_A1` | 80.3 | +50.2% | 22.0 | 100.0% | 1.30 | 0.19 | 0.31 | 0.24 | 1.22 | 0.000 | 1608 |
| golden | modern | `F3_Kramer2017_ASHRAE_A2` | 83.5 | +48.2% | 22.4 | 100.0% | 1.13 | 0.31 | 0.58 | 0.21 | 1.07 | 0.000 | 1867 |
| golden | modern | `F3_Kramer2017_ASHRAE_B` | 43.7 | +72.9% | 21.6 | 100.0% | 1.43 | 0.35 | 0.61 | 0.42 | 1.35 | 0.000 | 1742 |

## 4. Smooth vs Near-Hard Beta Reporting Audit (`amsterdam / modern`, Sec 5.7)

| Controller | Near-Hard Elec [kWh] | Smooth Elec [kWh] | Smooth Bias [%] | Near-Hard Sav [%] | Smooth Sav [%] |
|---|---:|---:|---:|---:|---:|
| `F0_fixed_21C_50RH` | 61436.2 | 61427.0 | -0.01% | +0.00% | +0.00% |
| `F1_annual_Bizot_2023` | 36563.3 | 36563.3 | -0.00% | +40.49% | +40.48% |
| `F1_seasonal_Bizot_2023` | 33794.0 | 33778.2 | -0.05% | +44.99% | +45.01% |
| `F1_annual_ASHRAE_A1` | 36369.5 | 36369.4 | -0.00% | +40.80% | +40.79% |
| `F1_seasonal_ASHRAE_A1` | 32034.1 | 32018.4 | -0.05% | +47.86% | +47.88% |
| `F2_ASHRAE_AA` | 23928.2 | 23655.9 | -1.14% | +61.05% | +61.49% |
| `F2_ASHRAE_A1` | 29950.4 | 29840.4 | -0.37% | +51.25% | +51.42% |
| `F2_ASHRAE_A2` | 30504.8 | 30417.5 | -0.29% | +50.35% | +50.48% |
| `F2_ASHRAE_B` | 18961.4 | 18845.0 | -0.61% | +69.14% | +69.32% |
| `F2_Bizot_2023` | 10886.7 | 10611.4 | -2.53% | +82.28% | +82.73% |
| `F3_Kramer2017_ASHRAE_AA` | 28814.1 | 28483.7 | -1.15% | +53.10% | +53.63% |
| `F3_Kramer2017_ASHRAE_A1` | 26174.0 | 25853.1 | -1.23% | +57.40% | +57.91% |
| `F3_Kramer2017_ASHRAE_A2` | 23567.1 | 23307.6 | -1.10% | +61.64% | +62.06% |
| `F3_Kramer2017_ASHRAE_B` | 11176.9 | 11018.5 | -1.42% | +81.81% | +82.06% |
