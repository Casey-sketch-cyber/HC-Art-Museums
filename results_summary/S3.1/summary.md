# Task S3.1: F0-F3 Baseline Controllers Evaluation Summary

- **Model basis**: S1.3-calibrated 5-zone `MuseumROM` (S1.1b MBV buffer locked, `tau_buffer_h = 8.0 h`), evaluated with near-hard switching (`smooth_beta_t = 200.0`, `smooth_beta_w = 200000.0`) per `PLAN_ISCIENCE.md` Sec 5.7.
- **Climates**: `amsterdam` (`NLD_Amsterdam.062400_IWEC.epw`, Cfb), `tampa` (`TMY3`, Cfa), `chicago` (`TMY3`, Dfa), `golden` (`TMY3`, BSk).
- **Tiers**: `historic`, `retrofitted`, `modern` (12 climate x tier cells x 23 strategies = **276 annual simulations**).
- **Default comparison basis (see `docs/DECISIONS.md` 2026-12-01)**: G1 (`S3.4`) and `S4` compare all controllers (`F1`, `F2`, `F3`, `F6`, `F4`, `F5`) under **identical opening-hour visitor comfort constraints (`_ATL`, Kramer 90% ATL + 1 h preconditioning)**; no-comfort variants of `F1` and `F2` are reported side-by-side below as supplementary reference.
- **Bronze metric note**: Under `F0` (`50% RH` year-round), `Bronze >42% [h]` equals `8,760 h` by definition (`50% > 42%`). Therefore `Bronze >42% [h]` is reported as a **relative comparison indicator** across control strategies rather than a pass/fail threshold.

## 1. Amsterdam (Cfb) F3 Kramer (2017) 7-Step Replication vs Published Table 4

Primary PDF verified from TU Eindhoven institutional repository (`1_s2.0_S0360132317301269_main.pdf`, see `paper/refcheck/verification_log.md` entry #52): Kramer, van Schijndel & Schellen (2017), *Building and Environment* 118:14-31, Table 4 (p. 26), Row 7 (`Amsterdam Cfb`), columns `AA / As / Ad / B` (relative total annual HVAC energy savings `[%]` vs `REF` constant `21 C / 50% RH`).

| Building Tier (Our Model vs Kramer QoE) | Kramer `REF` [kWh/m2/y] | Class AA (Ours / Lit) | Class A1 / As (Ours / Lit) | Class A2 / Ad (Ours / Lit) | Class B (Ours / Lit) |
|---|---:|---:|---:|---:|---:|
| `historic` vs QoE 1 | 2910 | 44.6% / 42% | 49.8% / 47% | 53.3% / 55% | 69.9% / 75% |
| `retrofitted` vs QoE 3 | 1090 | 59.0% / 55% | 62.3% / 63% | 68.4% / 67% | 81.1% / 76% |
| `modern` vs QoE 4 | 1030 | 53.1% / 53% | 57.4% / 61% | 61.6% / 64% | 81.8% / 74% |

**Attribution of magnitude differences vs Kramer et al. (2017) Table 4**:
1. **HVAC fan & distribution baseline**: Kramer (2017, Sec 4.3, p. 22) models Hermitage Amsterdam's constant-air-volume AHU where fan power reaches up to ~50% of total energy under loose classes (`As/Ad/B`), capping maximum relative savings at ~74-76% in `QoE 3/4`; our Layer A models variable-flow auxiliary fan energy proportional to thermal/coil load (`4%`), so deep load reductions translate more directly into site electricity savings.
2. **Building geometry & envelope ratios**: Our 5-zone Sinergym floorplan (`463.6 m2`, perimeter + core) has higher surface-to-volume ratio, explicit ASHRAE 62.1 museum outdoor air DCV, and S1.1b NORDTEST MBV buffer, whereas Kramer (2017) models the single-zone Hermitage Amsterdam exhibition hall with CO2-triggered ventilation.
3. **ASHRAE 2023 vs 2011 outer temperature cap**: Our `configs/envelopes.yaml` enforces the ASHRAE 2023 `25 C` outer temperature limit for `AA/A1/A2` (vs `26 C` in Kramer 2017 Table 3), while retaining identical `ATL` 90% comfort Eqs. (4)-(6) and 2190 h centered seasonal averaging Eq. (7).

## 2. F2 Indoor-Reference Monotonicity Audit (`E(A1), E(A2), E(B) <= 1.01 * E(AA)`)

All F2 ASHRAE controllers use per-zone **indoor** free-floating 3-month (`2190 h`) seasonal centers (`[t_outer_min, t_outer_max]` shared across `AA/A1/A2`). Pass count across 24 climate x tier x comfort-basis checks: **A1 vs AA: 24/24**, **A2 vs AA: 24/24**, **B vs AA: 24/24**.

| Climate | Tier | Basis | E(F2_AA) [kWh] | E(F2_A1) [kWh] (Ratio) | E(F2_A2) [kWh] (Ratio) | E(F2_B) [kWh] (Ratio) | Status |
|---|---|---|---:|---:|---:|---:|---|
| amsterdam | historic | `no_comfort` | 53868 | 25196 (0.468) | 25966 (0.482) | 4080 (0.076) | PASS |
| amsterdam | historic | `with_ATL` | 79469 | 69736 (0.878) | 65230 (0.821) | 41308 (0.520) | PASS |
| amsterdam | retrofitted | `no_comfort` | 17134 | 13405 (0.782) | 8766 (0.512) | 1985 (0.116) | PASS |
| amsterdam | retrofitted | `with_ATL` | 28806 | 25593 (0.888) | 21331 (0.740) | 14470 (0.502) | PASS |
| amsterdam | modern | `no_comfort` | 20260 | 18009 (0.889) | 15100 (0.745) | 4301 (0.212) | PASS |
| amsterdam | modern | `with_ATL` | 24548 | 21994 (0.896) | 19363 (0.789) | 10210 (0.416) | PASS |
| tampa | historic | `no_comfort` | 96972 | 69545 (0.717) | 73376 (0.757) | 16879 (0.174) | PASS |
| tampa | historic | `with_ATL` | 103390 | 74398 (0.720) | 80295 (0.777) | 48850 (0.472) | PASS |
| tampa | retrofitted | `no_comfort` | 60244 | 44594 (0.740) | 45400 (0.754) | 10830 (0.180) | PASS |
| tampa | retrofitted | `with_ATL` | 64814 | 48078 (0.742) | 50504 (0.779) | 32044 (0.494) | PASS |
| tampa | modern | `no_comfort` | 55983 | 48637 (0.869) | 45767 (0.818) | 24343 (0.435) | PASS |
| tampa | modern | `with_ATL` | 57335 | 48414 (0.844) | 47239 (0.824) | 32728 (0.571) | PASS |
| chicago | historic | `no_comfort` | 88568 | 56473 (0.638) | 49043 (0.554) | 20979 (0.237) | PASS |
| chicago | historic | `with_ATL` | 112240 | 102368 (0.912) | 98773 (0.880) | 65358 (0.582) | PASS |
| chicago | retrofitted | `no_comfort` | 38308 | 26773 (0.699) | 23144 (0.604) | 8112 (0.212) | PASS |
| chicago | retrofitted | `with_ATL` | 50305 | 44553 (0.886) | 42475 (0.844) | 28217 (0.561) | PASS |
| chicago | modern | `no_comfort` | 34950 | 29381 (0.841) | 27521 (0.787) | 11728 (0.336) | PASS |
| chicago | modern | `with_ATL` | 39597 | 34949 (0.883) | 33725 (0.852) | 19376 (0.489) | PASS |
| golden | historic | `no_comfort` | 69334 | 45536 (0.657) | 44855 (0.647) | 16366 (0.236) | PASS |
| golden | historic | `with_ATL` | 93347 | 81845 (0.877) | 83816 (0.898) | 48804 (0.523) | PASS |
| golden | retrofitted | `no_comfort` | 34071 | 24177 (0.710) | 26440 (0.776) | 8333 (0.245) | PASS |
| golden | retrofitted | `with_ATL` | 43159 | 34512 (0.800) | 37051 (0.858) | 20398 (0.473) | PASS |
| golden | modern | `no_comfort` | 35104 | 29001 (0.826) | 30377 (0.865) | 12397 (0.353) | PASS |
| golden | modern | `with_ATL` | 37992 | 31852 (0.838) | 33303 (0.877) | 18577 (0.489) | PASS |

## 3. F1 Two-Stage Grid Search & Local Fine Refinement Audit (`<= 0.5 C`, `<= 2.5% RH`)

All seasonal F1 variants apply a **3-day (`72 h`) circular linear transition ramp** across DJF/MAM/JJA/SON boundaries to eliminate single-hour switching peak-kW spikes.

| F1 Variant | Coarse Grid T / RH | Fine Grid Step | Mean Refinement Gain [kWh] ([%]) | Max Refinement Gain [kWh] ([%]) |
|---|---|---|---:|---:|
| `F1_annual_Bizot_2023_ATL` | `16..25 C` (`1.5`) / `40..60%` (`5.0`) | `0.5 C` / `2.5%` | 447 (0.70%) | 1072 (1.93%) |
| `F1_seasonal_Bizot_2023_ATL` | `16..25 C` (`1.5`) / `40..60%` (`5.0`) | `0.5 C` / `2.5%` | 634 (1.09%) | 1412 (2.66%) |
| `F1_annual_ASHRAE_A1_ATL` | `19..23 C` (`2.0`) / `40..60%` (`5.0`) | `0.5 C` / `2.5%` | 155 (0.21%) | 929 (1.61%) |
| `F1_seasonal_ASHRAE_A1_ATL` | `11..25 C` (`2.0`) / `40..60%` (`5.0`) | `0.5 C` / `2.5%` | 312 (0.48%) | 1108 (2.02%) |
| `F1_annual_Bizot_2023` | `16..25 C` (`1.5`) / `40..60%` (`5.0`) | `0.5 C` / `2.5%` | 189 (0.30%) | 732 (1.66%) |
| `F1_seasonal_Bizot_2023` | `16..25 C` (`1.5`) / `40..60%` (`5.0`) | `0.5 C` / `2.5%` | 323 (0.55%) | 932 (1.74%) |
| `F1_annual_ASHRAE_A1` | `11..25 C` (`2.0`) / `40..60%` (`5.0`) | `0.5 C` / `2.5%` | 456 (0.91%) | 1032 (2.84%) |
| `F1_seasonal_ASHRAE_A1` | `11..25 C` (`2.0`) / `40..60%` (`5.0`) | `0.5 C` / `2.5%` | 575 (1.17%) | 948 (2.97%) |

## 4. Dual Comfort-Basis Side-by-Side Comparison (Default `with_ATL` vs Supplementary `no_comfort`)

Direct comparison of annual electricity savings vs `F0` and opening-hour ATL comfort compliance (`%`) across all 12 climate x tier cells.

| Climate | Tier | F1-Seas-Biz (`ATL` / NoComf) | F1-Seas-A1 (`ATL` / NoComf) | F2-AA (`ATL` / NoComf) | F2-A1 (`ATL` / NoComf) | F2-A2 (`ATL` / NoComf) | F2-Bizot (`ATL` / NoComf) | F2-B (`ATL` / NoComf) | F3-A1 (`ATL`) | F3-B (`ATL`) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| amsterdam | historic | +38.7% / +45.6% | +31.8% / +60.5% | +49.2% / +65.6% | +55.4% / +83.9% | +58.3% / +83.4% | +61.3% / +69.6% | +73.6% / +97.4% | +49.8% | +69.9% |
| amsterdam | retrofitted | +43.1% / +47.5% | +37.6% / +55.0% | +64.2% / +78.7% | +68.2% / +83.3% | +73.5% / +89.1% | +76.2% / +85.1% | +82.0% / +97.5% | +62.3% | +81.1% |
| amsterdam | modern | +45.8% / +46.1% | +35.7% / +49.6% | +60.0% / +67.0% | +64.2% / +70.7% | +68.5% / +75.4% | +75.2% / +82.3% | +83.4% / +93.0% | +57.4% | +81.8% |
| tampa | historic | +31.9% / +30.2% | +30.7% / +30.3% | +29.8% / +34.2% | +49.5% / +52.8% | +45.5% / +50.2% | +49.1% / +50.9% | +66.9% / +88.5% | +48.7% | +67.2% |
| tampa | retrofitted | +32.8% / +29.9% | +32.1% / +30.0% | +27.4% / +32.5% | +46.2% / +50.1% | +43.4% / +49.2% | +46.5% / +48.2% | +64.1% / +87.9% | +46.5% | +64.8% |
| tampa | modern | +26.7% / +27.7% | +23.7% / +27.8% | +18.6% / +20.5% | +31.3% / +31.0% | +33.0% / +35.0% | +36.0% / +38.0% | +53.5% / +65.4% | +29.0% | +54.7% |
| chicago | historic | +33.9% / +36.7% | +27.0% / +52.2% | +44.1% / +55.9% | +49.0% / +71.9% | +50.8% / +75.6% | +50.7% / +55.1% | +67.4% / +89.6% | +44.3% | +61.5% |
| chicago | retrofitted | +38.9% / +40.2% | +32.2% / +52.0% | +53.2% / +64.3% | +58.5% / +75.1% | +60.4% / +78.4% | +60.1% / +64.5% | +73.7% / +92.4% | +53.8% | +70.9% |
| chicago | modern | +40.7% / +39.8% | +31.5% / +48.7% | +50.9% / +56.7% | +56.7% / +63.6% | +58.2% / +65.9% | +59.9% / +63.3% | +76.0% / +85.5% | +50.4% | +72.6% |
| golden | historic | +37.5% / +38.7% | +29.1% / +54.4% | +46.8% / +60.5% | +53.4% / +74.1% | +52.2% / +74.4% | +53.9% / +58.7% | +72.2% / +90.7% | +47.3% | +66.3% |
| golden | retrofitted | +41.7% / +41.0% | +33.8% / +51.4% | +54.7% / +64.3% | +63.8% / +74.6% | +61.1% / +72.3% | +63.0% / +67.0% | +78.6% / +91.3% | +57.9% | +76.4% |
| golden | modern | +41.4% / +40.7% | +32.0% / +47.5% | +49.1% / +53.0% | +57.4% / +61.2% | +55.4% / +59.3% | +60.5% / +64.1% | +75.1% / +83.4% | +50.2% | +72.9% |

## 5. Full Matrix Summary — Primary Comparison Basis (`F0`, `F1_ATL`, `F2_ATL`, `F3`)

| Climate | Tier | Controller | EUI [kWh/m2] | Sav vs F0 | Peak [kW] | Open ATL% | Panel LM | Panel MaxSR | Sculp MaxSR | Furn MaxSR | Paper LM | Mould Max | Bronze >42% [h]* |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| amsterdam | historic | `F0_fixed_21C_50RH` | 337.4 | +0.0% | 52.7 | 87.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| amsterdam | historic | `F1_annual_Bizot_2023_ATL` | 223.2 | +33.9% | 55.3 | 100.0% | 0.95 | 0.01 | 0.09 | 0.00 | 1.03 | 0.000 | 8760 |
| amsterdam | historic | `F1_seasonal_Bizot_2023_ATL` | 206.8 | +38.7% | 48.2 | 100.0% | 1.00 | 0.25 | 0.31 | 0.26 | 1.05 | 0.000 | 8760 |
| amsterdam | historic | `F1_annual_ASHRAE_A1_ATL` | 262.0 | +22.4% | 49.3 | 100.0% | 0.83 | 0.00 | 0.00 | 0.00 | 0.85 | 0.000 | 8760 |
| amsterdam | historic | `F1_seasonal_ASHRAE_A1_ATL` | 230.0 | +31.8% | 42.0 | 100.0% | 0.95 | 0.28 | 0.36 | 0.27 | 0.98 | 0.000 | 8760 |
| amsterdam | historic | `F2_ASHRAE_AA_ATL` | 171.4 | +49.2% | 46.6 | 99.9% | 1.07 | 0.20 | 0.31 | 0.19 | 1.08 | 0.000 | 8760 |
| amsterdam | historic | `F2_ASHRAE_A1_ATL` | 150.4 | +55.4% | 44.6 | 99.9% | 1.05 | 0.27 | 0.38 | 0.55 | 1.06 | 0.000 | 6977 |
| amsterdam | historic | `F2_ASHRAE_A2_ATL` | 140.7 | +58.3% | 45.5 | 99.9% | 1.06 | 0.41 | 0.64 | 0.40 | 1.07 | 0.000 | 6524 |
| amsterdam | historic | `F2_ASHRAE_B_ATL` | 89.1 | +73.6% | 74.4 | 100.0% | 1.04 | 0.46 | 0.81 | 0.64 | 1.05 | 0.000 | 7488 |
| amsterdam | historic | `F2_Bizot_2023_ATL` | 130.5 | +61.3% | 45.9 | 100.0% | 1.05 | 0.40 | 0.64 | 0.40 | 1.05 | 0.000 | 6593 |
| amsterdam | historic | `F3_Kramer2017_ASHRAE_AA` | 187.0 | +44.6% | 41.0 | 100.0% | 1.03 | 0.20 | 0.32 | 0.20 | 1.02 | 0.000 | 8760 |
| amsterdam | historic | `F3_Kramer2017_ASHRAE_A1` | 169.2 | +49.8% | 38.9 | 100.0% | 1.04 | 0.27 | 0.40 | 0.59 | 1.03 | 0.000 | 6333 |
| amsterdam | historic | `F3_Kramer2017_ASHRAE_A2` | 157.7 | +53.3% | 40.0 | 100.0% | 1.03 | 0.42 | 0.65 | 0.42 | 1.02 | 0.000 | 6062 |
| amsterdam | historic | `F3_Kramer2017_ASHRAE_B` | 101.7 | +69.9% | 53.8 | 100.0% | 1.04 | 0.46 | 0.81 | 0.65 | 1.04 | 0.000 | 7005 |
| amsterdam | retrofitted | `F0_fixed_21C_50RH` | 173.4 | +0.0% | 28.5 | 87.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_annual_Bizot_2023_ATL` | 111.3 | +35.8% | 31.6 | 100.0% | 0.92 | 0.00 | 0.00 | 0.00 | 0.98 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_seasonal_Bizot_2023_ATL` | 98.6 | +43.1% | 26.4 | 100.0% | 0.98 | 0.29 | 0.36 | 0.32 | 1.02 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_annual_ASHRAE_A1_ATL` | 128.8 | +25.7% | 25.4 | 100.0% | 0.93 | 0.00 | 0.00 | 0.00 | 0.95 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_seasonal_ASHRAE_A1_ATL` | 108.2 | +37.6% | 21.3 | 100.0% | 0.95 | 0.28 | 0.36 | 0.27 | 0.98 | 0.000 | 8760 |
| amsterdam | retrofitted | `F2_ASHRAE_AA_ATL` | 62.1 | +64.2% | 26.5 | 100.0% | 1.00 | 0.20 | 0.31 | 0.20 | 0.98 | 0.000 | 8760 |
| amsterdam | retrofitted | `F2_ASHRAE_A1_ATL` | 55.2 | +68.2% | 24.5 | 100.0% | 1.01 | 0.22 | 0.34 | 0.45 | 0.98 | 0.000 | 6938 |
| amsterdam | retrofitted | `F2_ASHRAE_A2_ATL` | 46.0 | +73.5% | 25.0 | 100.0% | 1.00 | 0.41 | 0.63 | 0.39 | 0.97 | 0.000 | 6547 |
| amsterdam | retrofitted | `F2_ASHRAE_B_ATL` | 31.2 | +82.0% | 44.2 | 100.0% | 1.01 | 0.34 | 0.61 | 0.54 | 0.98 | 0.000 | 6770 |
| amsterdam | retrofitted | `F2_Bizot_2023_ATL` | 41.3 | +76.2% | 26.2 | 100.0% | 1.00 | 0.37 | 0.63 | 0.39 | 0.97 | 0.000 | 6628 |
| amsterdam | retrofitted | `F3_Kramer2017_ASHRAE_AA` | 71.1 | +59.0% | 21.6 | 100.0% | 0.98 | 0.20 | 0.31 | 0.20 | 0.95 | 0.000 | 8760 |
| amsterdam | retrofitted | `F3_Kramer2017_ASHRAE_A1` | 65.4 | +62.3% | 19.2 | 100.0% | 1.01 | 0.23 | 0.35 | 0.49 | 0.97 | 0.000 | 6400 |
| amsterdam | retrofitted | `F3_Kramer2017_ASHRAE_A2` | 54.7 | +68.4% | 20.6 | 100.0% | 0.99 | 0.40 | 0.65 | 0.40 | 0.95 | 0.000 | 6230 |
| amsterdam | retrofitted | `F3_Kramer2017_ASHRAE_B` | 32.8 | +81.1% | 32.6 | 100.0% | 1.01 | 0.34 | 0.61 | 0.55 | 0.98 | 0.000 | 6687 |
| amsterdam | modern | `F0_fixed_21C_50RH` | 132.5 | +0.0% | 21.1 | 87.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| amsterdam | modern | `F1_annual_Bizot_2023_ATL` | 78.5 | +40.8% | 18.8 | 100.0% | 1.10 | 0.00 | 0.00 | 0.00 | 1.20 | 0.000 | 8760 |
| amsterdam | modern | `F1_seasonal_Bizot_2023_ATL` | 71.8 | +45.8% | 18.8 | 100.0% | 1.04 | 0.25 | 0.31 | 0.29 | 1.11 | 0.000 | 8760 |
| amsterdam | modern | `F1_annual_ASHRAE_A1_ATL` | 101.1 | +23.7% | 18.2 | 100.0% | 0.93 | 0.00 | 0.00 | 0.00 | 0.95 | 0.000 | 8760 |
| amsterdam | modern | `F1_seasonal_ASHRAE_A1_ATL` | 85.3 | +35.7% | 15.5 | 100.0% | 0.95 | 0.29 | 0.36 | 0.29 | 0.98 | 0.000 | 8760 |
| amsterdam | modern | `F2_ASHRAE_AA_ATL` | 53.0 | +60.0% | 16.8 | 100.0% | 0.98 | 0.20 | 0.30 | 0.20 | 0.95 | 0.000 | 8760 |
| amsterdam | modern | `F2_ASHRAE_A1_ATL` | 47.4 | +64.2% | 15.7 | 100.0% | 1.00 | 0.20 | 0.32 | 0.44 | 0.97 | 0.000 | 6923 |
| amsterdam | modern | `F2_ASHRAE_A2_ATL` | 41.8 | +68.5% | 16.1 | 100.0% | 0.99 | 0.41 | 0.62 | 0.37 | 0.95 | 0.000 | 6539 |
| amsterdam | modern | `F2_ASHRAE_B_ATL` | 22.0 | +83.4% | 27.1 | 100.0% | 0.99 | 0.33 | 0.71 | 0.56 | 0.96 | 0.000 | 6771 |
| amsterdam | modern | `F2_Bizot_2023_ATL` | 32.8 | +75.2% | 17.0 | 100.0% | 0.98 | 0.37 | 0.62 | 0.37 | 0.95 | 0.000 | 6632 |
| amsterdam | modern | `F3_Kramer2017_ASHRAE_AA` | 62.2 | +53.1% | 14.7 | 100.0% | 0.96 | 0.20 | 0.31 | 0.21 | 0.92 | 0.000 | 8760 |
| amsterdam | modern | `F3_Kramer2017_ASHRAE_A1` | 56.5 | +57.4% | 13.9 | 100.0% | 1.00 | 0.21 | 0.33 | 0.49 | 0.95 | 0.000 | 6207 |
| amsterdam | modern | `F3_Kramer2017_ASHRAE_A2` | 50.8 | +61.6% | 14.3 | 100.0% | 0.97 | 0.40 | 0.65 | 0.39 | 0.93 | 0.000 | 6057 |
| amsterdam | modern | `F3_Kramer2017_ASHRAE_B` | 24.1 | +81.8% | 20.0 | 100.0% | 0.99 | 0.33 | 0.72 | 0.57 | 0.96 | 0.000 | 6633 |
| tampa | historic | `F0_fixed_21C_50RH` | 317.9 | +0.0% | 43.6 | 16.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| tampa | historic | `F1_annual_Bizot_2023_ATL` | 228.5 | +28.1% | 44.1 | 100.0% | 0.71 | 0.00 | 0.00 | 0.00 | 0.67 | 0.000 | 8760 |
| tampa | historic | `F1_seasonal_Bizot_2023_ATL` | 216.4 | +31.9% | 39.3 | 100.0% | 0.70 | 0.08 | 0.11 | 0.11 | 0.66 | 0.000 | 8760 |
| tampa | historic | `F1_annual_ASHRAE_A1_ATL` | 231.1 | +27.3% | 46.6 | 100.0% | 0.68 | 0.00 | 0.00 | 0.00 | 0.63 | 0.000 | 8760 |
| tampa | historic | `F1_seasonal_ASHRAE_A1_ATL` | 220.3 | +30.7% | 42.1 | 100.0% | 0.68 | 0.08 | 0.11 | 0.11 | 0.64 | 0.000 | 8760 |
| tampa | historic | `F2_ASHRAE_AA_ATL` | 223.0 | +29.8% | 35.8 | 100.0% | 0.61 | 0.19 | 0.31 | 0.17 | 0.50 | 0.000 | 8760 |
| tampa | historic | `F2_ASHRAE_A1_ATL` | 160.5 | +49.5% | 36.8 | 100.0% | 0.53 | 0.27 | 0.49 | 0.42 | 0.44 | 0.000 | 8760 |
| tampa | historic | `F2_ASHRAE_A2_ATL` | 173.2 | +45.5% | 34.7 | 100.0% | 0.57 | 0.35 | 0.59 | 0.33 | 0.47 | 0.000 | 8244 |
| tampa | historic | `F2_ASHRAE_B_ATL` | 105.4 | +66.9% | 42.7 | 100.0% | 0.50 | 0.53 | 0.99 | 0.56 | 0.40 | 0.000 | 8760 |
| tampa | historic | `F2_Bizot_2023_ATL` | 161.7 | +49.1% | 42.9 | 100.0% | 0.59 | 0.34 | 0.60 | 0.31 | 0.50 | 0.000 | 8356 |
| tampa | historic | `F3_Kramer2017_ASHRAE_AA` | 227.1 | +28.6% | 39.6 | 100.0% | 0.60 | 0.19 | 0.31 | 0.18 | 0.49 | 0.000 | 8760 |
| tampa | historic | `F3_Kramer2017_ASHRAE_A1` | 162.9 | +48.7% | 40.9 | 100.0% | 0.52 | 0.27 | 0.48 | 0.44 | 0.43 | 0.000 | 8760 |
| tampa | historic | `F3_Kramer2017_ASHRAE_A2` | 177.3 | +44.2% | 38.4 | 100.0% | 0.56 | 0.36 | 0.59 | 0.36 | 0.47 | 0.000 | 8140 |
| tampa | historic | `F3_Kramer2017_ASHRAE_B` | 104.4 | +67.2% | 40.1 | 100.0% | 0.50 | 0.59 | 1.00 | 0.56 | 0.40 | 0.000 | 8760 |
| tampa | retrofitted | `F0_fixed_21C_50RH` | 192.6 | +0.0% | 23.7 | 16.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| tampa | retrofitted | `F1_annual_Bizot_2023_ATL` | 136.7 | +29.0% | 24.0 | 100.0% | 0.71 | 0.00 | 0.00 | 0.00 | 0.67 | 0.000 | 8760 |
| tampa | retrofitted | `F1_seasonal_Bizot_2023_ATL` | 129.4 | +32.8% | 22.0 | 100.0% | 0.71 | 0.08 | 0.11 | 0.11 | 0.67 | 0.000 | 8760 |
| tampa | retrofitted | `F1_annual_ASHRAE_A1_ATL` | 138.3 | +28.2% | 25.5 | 100.0% | 0.68 | 0.00 | 0.00 | 0.00 | 0.63 | 0.000 | 8760 |
| tampa | retrofitted | `F1_seasonal_ASHRAE_A1_ATL` | 130.8 | +32.1% | 22.6 | 100.0% | 0.69 | 0.08 | 0.11 | 0.11 | 0.65 | 0.000 | 8760 |
| tampa | retrofitted | `F2_ASHRAE_AA_ATL` | 139.8 | +27.4% | 20.6 | 100.0% | 0.61 | 0.19 | 0.31 | 0.18 | 0.51 | 0.000 | 8760 |
| tampa | retrofitted | `F2_ASHRAE_A1_ATL` | 103.7 | +46.2% | 21.0 | 100.0% | 0.53 | 0.25 | 0.47 | 0.42 | 0.44 | 0.000 | 8760 |
| tampa | retrofitted | `F2_ASHRAE_A2_ATL` | 108.9 | +43.4% | 19.8 | 100.0% | 0.57 | 0.35 | 0.57 | 0.35 | 0.47 | 0.000 | 8177 |
| tampa | retrofitted | `F2_ASHRAE_B_ATL` | 69.1 | +64.1% | 23.5 | 100.0% | 0.51 | 0.47 | 0.99 | 0.56 | 0.42 | 0.000 | 8760 |
| tampa | retrofitted | `F2_Bizot_2023_ATL` | 103.0 | +46.5% | 23.3 | 100.0% | 0.59 | 0.34 | 0.57 | 0.33 | 0.50 | 0.000 | 8298 |
| tampa | retrofitted | `F3_Kramer2017_ASHRAE_AA` | 140.5 | +27.1% | 21.0 | 100.0% | 0.61 | 0.19 | 0.31 | 0.19 | 0.50 | 0.000 | 8760 |
| tampa | retrofitted | `F3_Kramer2017_ASHRAE_A1` | 103.1 | +46.5% | 21.7 | 100.0% | 0.53 | 0.25 | 0.48 | 0.43 | 0.44 | 0.000 | 8760 |
| tampa | retrofitted | `F3_Kramer2017_ASHRAE_A2` | 109.5 | +43.2% | 20.3 | 100.0% | 0.57 | 0.35 | 0.57 | 0.35 | 0.47 | 0.000 | 8148 |
| tampa | retrofitted | `F3_Kramer2017_ASHRAE_B` | 67.9 | +64.8% | 23.3 | 100.0% | 0.51 | 0.50 | 1.02 | 0.56 | 0.42 | 0.000 | 8760 |
| tampa | modern | `F0_fixed_21C_50RH` | 152.0 | +0.0% | 17.7 | 16.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| tampa | modern | `F1_annual_Bizot_2023_ATL` | 117.3 | +22.8% | 18.3 | 100.0% | 0.73 | 0.00 | 0.00 | 0.00 | 0.70 | 0.000 | 8760 |
| tampa | modern | `F1_seasonal_Bizot_2023_ATL` | 111.5 | +26.7% | 21.7 | 100.0% | 0.73 | 0.08 | 0.11 | 0.15 | 0.71 | 0.000 | 8760 |
| tampa | modern | `F1_annual_ASHRAE_A1_ATL` | 122.3 | +19.5% | 18.9 | 100.0% | 0.68 | 0.00 | 0.00 | 0.00 | 0.63 | 0.000 | 8760 |
| tampa | modern | `F1_seasonal_ASHRAE_A1_ATL` | 116.0 | +23.7% | 16.5 | 100.0% | 0.69 | 0.08 | 0.11 | 0.15 | 0.65 | 0.000 | 8760 |
| tampa | modern | `F2_ASHRAE_AA_ATL` | 123.7 | +18.6% | 15.0 | 100.0% | 0.65 | 0.18 | 0.30 | 0.17 | 0.55 | 0.000 | 8760 |
| tampa | modern | `F2_ASHRAE_A1_ATL` | 104.4 | +31.3% | 19.9 | 100.0% | 0.57 | 0.23 | 0.44 | 0.39 | 0.49 | 0.000 | 8760 |
| tampa | modern | `F2_ASHRAE_A2_ATL` | 101.9 | +33.0% | 14.5 | 100.0% | 0.61 | 0.33 | 0.54 | 0.33 | 0.52 | 0.000 | 8166 |
| tampa | modern | `F2_ASHRAE_B_ATL` | 70.6 | +53.5% | 17.4 | 100.0% | 0.53 | 0.43 | 0.94 | 0.54 | 0.45 | 0.000 | 8760 |
| tampa | modern | `F2_Bizot_2023_ATL` | 97.2 | +36.0% | 18.3 | 100.0% | 0.62 | 0.30 | 0.55 | 0.31 | 0.54 | 0.000 | 8326 |
| tampa | modern | `F3_Kramer2017_ASHRAE_AA` | 124.6 | +18.0% | 15.7 | 100.0% | 0.65 | 0.18 | 0.30 | 0.18 | 0.55 | 0.000 | 8760 |
| tampa | modern | `F3_Kramer2017_ASHRAE_A1` | 108.0 | +29.0% | 23.1 | 100.0% | 0.56 | 0.24 | 0.46 | 0.41 | 0.48 | 0.000 | 8760 |
| tampa | modern | `F3_Kramer2017_ASHRAE_A2` | 102.8 | +32.4% | 15.2 | 100.0% | 0.61 | 0.33 | 0.55 | 0.33 | 0.52 | 0.000 | 8139 |
| tampa | modern | `F3_Kramer2017_ASHRAE_B` | 68.8 | +54.7% | 16.7 | 100.0% | 0.53 | 0.48 | 0.95 | 0.54 | 0.45 | 0.000 | 8760 |
| chicago | historic | `F0_fixed_21C_50RH` | 433.1 | +0.0% | 77.1 | 42.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| chicago | historic | `F1_annual_Bizot_2023_ATL` | 318.8 | +26.4% | 64.1 | 100.0% | 1.03 | 0.00 | 0.00 | 0.00 | 1.12 | 0.000 | 8760 |
| chicago | historic | `F1_seasonal_Bizot_2023_ATL` | 286.2 | +33.9% | 60.7 | 100.0% | 1.03 | 0.40 | 0.51 | 0.44 | 1.06 | 0.000 | 6650 |
| chicago | historic | `F1_annual_ASHRAE_A1_ATL` | 393.2 | +9.2% | 77.0 | 100.0% | 0.80 | 0.00 | 0.00 | 0.00 | 0.79 | 0.000 | 8760 |
| chicago | historic | `F1_seasonal_ASHRAE_A1_ATL` | 316.2 | +27.0% | 64.7 | 100.0% | 0.95 | 0.40 | 0.51 | 0.44 | 0.95 | 0.000 | 6650 |
| chicago | historic | `F2_ASHRAE_AA_ATL` | 242.1 | +44.1% | 60.2 | 97.4% | 0.98 | 0.18 | 0.31 | 0.22 | 0.93 | 0.000 | 8760 |
| chicago | historic | `F2_ASHRAE_A1_ATL` | 220.8 | +49.0% | 57.9 | 97.4% | 1.02 | 0.23 | 0.38 | 0.65 | 0.95 | 0.000 | 4768 |
| chicago | historic | `F2_ASHRAE_A2_ATL` | 213.1 | +50.8% | 59.0 | 97.4% | 0.99 | 0.41 | 0.66 | 0.46 | 0.93 | 0.000 | 4502 |
| chicago | historic | `F2_ASHRAE_B_ATL` | 141.0 | +67.4% | 85.6 | 98.8% | 1.04 | 0.45 | 0.88 | 0.85 | 0.95 | 0.000 | 4851 |
| chicago | historic | `F2_Bizot_2023_ATL` | 213.5 | +50.7% | 60.7 | 100.0% | 0.98 | 0.40 | 0.66 | 0.46 | 0.92 | 0.000 | 4531 |
| chicago | historic | `F3_Kramer2017_ASHRAE_AA` | 262.9 | +39.3% | 59.9 | 100.0% | 0.95 | 0.19 | 0.31 | 0.22 | 0.88 | 0.000 | 8760 |
| chicago | historic | `F3_Kramer2017_ASHRAE_A1` | 241.3 | +44.3% | 58.2 | 100.0% | 1.00 | 0.27 | 0.42 | 0.73 | 0.92 | 0.000 | 4401 |
| chicago | historic | `F3_Kramer2017_ASHRAE_A2` | 233.9 | +46.0% | 59.0 | 100.0% | 0.97 | 0.41 | 0.65 | 0.47 | 0.89 | 0.000 | 4271 |
| chicago | historic | `F3_Kramer2017_ASHRAE_B` | 166.8 | +61.5% | 66.5 | 100.0% | 1.03 | 0.48 | 0.87 | 0.87 | 0.94 | 0.000 | 4551 |
| chicago | retrofitted | `F0_fixed_21C_50RH` | 231.7 | +0.0% | 41.4 | 42.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| chicago | retrofitted | `F1_annual_Bizot_2023_ATL` | 166.5 | +28.1% | 33.6 | 100.0% | 1.00 | 0.00 | 0.00 | 0.00 | 1.07 | 0.000 | 8760 |
| chicago | retrofitted | `F1_seasonal_Bizot_2023_ATL` | 141.6 | +38.9% | 30.5 | 100.0% | 1.04 | 0.34 | 0.44 | 0.41 | 1.07 | 0.000 | 6649 |
| chicago | retrofitted | `F1_annual_ASHRAE_A1_ATL` | 206.5 | +10.8% | 41.3 | 100.0% | 0.80 | 0.00 | 0.00 | 0.00 | 0.79 | 0.000 | 8760 |
| chicago | retrofitted | `F1_seasonal_ASHRAE_A1_ATL` | 157.1 | +32.2% | 33.6 | 100.0% | 0.98 | 0.29 | 0.37 | 0.42 | 0.98 | 0.000 | 6648 |
| chicago | retrofitted | `F2_ASHRAE_AA_ATL` | 108.5 | +53.2% | 33.5 | 97.5% | 0.95 | 0.19 | 0.31 | 0.23 | 0.89 | 0.000 | 8760 |
| chicago | retrofitted | `F2_ASHRAE_A1_ATL` | 96.1 | +58.5% | 32.0 | 97.5% | 1.00 | 0.22 | 0.34 | 0.61 | 0.92 | 0.000 | 4699 |
| chicago | retrofitted | `F2_ASHRAE_A2_ATL` | 91.6 | +60.4% | 32.7 | 97.5% | 0.97 | 0.41 | 0.65 | 0.45 | 0.89 | 0.000 | 4431 |
| chicago | retrofitted | `F2_ASHRAE_B_ATL` | 60.9 | +73.7% | 52.7 | 99.7% | 1.02 | 0.43 | 0.81 | 0.83 | 0.92 | 0.000 | 4332 |
| chicago | retrofitted | `F2_Bizot_2023_ATL` | 92.4 | +60.1% | 30.5 | 100.0% | 0.96 | 0.39 | 0.66 | 0.46 | 0.88 | 0.000 | 4418 |
| chicago | retrofitted | `F3_Kramer2017_ASHRAE_AA` | 119.9 | +48.2% | 30.3 | 100.0% | 0.93 | 0.19 | 0.31 | 0.23 | 0.86 | 0.000 | 8760 |
| chicago | retrofitted | `F3_Kramer2017_ASHRAE_A1` | 106.9 | +53.8% | 29.2 | 100.0% | 0.99 | 0.24 | 0.41 | 0.69 | 0.90 | 0.000 | 4377 |
| chicago | retrofitted | `F3_Kramer2017_ASHRAE_A2` | 102.6 | +55.7% | 29.8 | 100.0% | 0.95 | 0.41 | 0.66 | 0.46 | 0.87 | 0.000 | 4286 |
| chicago | retrofitted | `F3_Kramer2017_ASHRAE_B` | 67.3 | +70.9% | 38.4 | 100.0% | 1.01 | 0.46 | 0.89 | 0.84 | 0.91 | 0.000 | 4316 |
| chicago | modern | `F0_fixed_21C_50RH` | 174.1 | +0.0% | 30.4 | 42.5% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| chicago | modern | `F1_annual_Bizot_2023_ATL` | 115.9 | +33.4% | 21.9 | 100.0% | 1.20 | 0.00 | 0.00 | 0.00 | 1.31 | 0.000 | 8760 |
| chicago | modern | `F1_seasonal_Bizot_2023_ATL` | 103.3 | +40.7% | 20.9 | 100.0% | 1.08 | 0.29 | 0.37 | 0.42 | 1.12 | 0.000 | 6648 |
| chicago | modern | `F1_annual_ASHRAE_A1_ATL` | 156.5 | +10.1% | 29.6 | 100.0% | 0.80 | 0.00 | 0.00 | 0.00 | 0.79 | 0.000 | 8760 |
| chicago | modern | `F1_seasonal_ASHRAE_A1_ATL` | 119.2 | +31.5% | 23.9 | 100.0% | 1.00 | 0.33 | 0.42 | 0.44 | 1.00 | 0.000 | 6643 |
| chicago | modern | `F2_ASHRAE_AA_ATL` | 85.4 | +50.9% | 20.8 | 98.2% | 0.96 | 0.19 | 0.31 | 0.22 | 0.90 | 0.000 | 8760 |
| chicago | modern | `F2_ASHRAE_A1_ATL` | 75.4 | +56.7% | 19.7 | 98.2% | 1.01 | 0.21 | 0.35 | 0.60 | 0.94 | 0.000 | 4773 |
| chicago | modern | `F2_ASHRAE_A2_ATL` | 72.7 | +58.2% | 20.3 | 98.2% | 0.98 | 0.40 | 0.65 | 0.43 | 0.91 | 0.000 | 4492 |
| chicago | modern | `F2_ASHRAE_B_ATL` | 41.8 | +76.0% | 33.2 | 100.0% | 1.02 | 0.44 | 0.80 | 0.86 | 0.93 | 0.000 | 4400 |
| chicago | modern | `F2_Bizot_2023_ATL` | 69.8 | +59.9% | 20.9 | 100.0% | 0.96 | 0.36 | 0.61 | 0.43 | 0.90 | 0.000 | 4536 |
| chicago | modern | `F3_Kramer2017_ASHRAE_AA` | 96.9 | +44.4% | 21.3 | 100.0% | 0.93 | 0.19 | 0.30 | 0.22 | 0.87 | 0.000 | 8760 |
| chicago | modern | `F3_Kramer2017_ASHRAE_A1` | 86.4 | +50.4% | 20.5 | 100.0% | 0.99 | 0.27 | 0.46 | 0.71 | 0.91 | 0.000 | 4370 |
| chicago | modern | `F3_Kramer2017_ASHRAE_A2` | 83.9 | +51.8% | 20.9 | 100.0% | 0.95 | 0.39 | 0.62 | 0.43 | 0.88 | 0.000 | 4264 |
| chicago | modern | `F3_Kramer2017_ASHRAE_B` | 47.6 | +72.6% | 24.0 | 100.0% | 1.01 | 0.52 | 0.91 | 0.88 | 0.93 | 0.000 | 4384 |
| golden | historic | `F0_fixed_21C_50RH` | 378.6 | +0.0% | 75.1 | 56.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| golden | historic | `F1_annual_Bizot_2023_ATL` | 257.2 | +32.0% | 59.9 | 100.0% | 1.53 | 0.00 | 0.00 | 0.00 | 1.66 | 0.000 | 8760 |
| golden | historic | `F1_seasonal_Bizot_2023_ATL` | 236.7 | +37.5% | 59.1 | 100.0% | 1.39 | 0.24 | 0.31 | 0.32 | 1.45 | 0.000 | 2257 |
| golden | historic | `F1_annual_ASHRAE_A1_ATL` | 324.6 | +14.2% | 70.8 | 100.0% | 1.22 | 0.00 | 0.00 | 0.00 | 1.21 | 0.000 | 8760 |
| golden | historic | `F1_seasonal_ASHRAE_A1_ATL` | 268.5 | +29.1% | 62.7 | 100.0% | 1.30 | 0.19 | 0.24 | 0.25 | 1.32 | 0.000 | 2251 |
| golden | historic | `F2_ASHRAE_AA_ATL` | 201.4 | +46.8% | 58.7 | 98.7% | 1.11 | 0.19 | 0.30 | 0.10 | 1.07 | 0.000 | 8760 |
| golden | historic | `F2_ASHRAE_A1_ATL` | 176.5 | +53.4% | 57.0 | 98.7% | 1.42 | 0.17 | 0.30 | 0.22 | 1.37 | 0.000 | 1615 |
| golden | historic | `F2_ASHRAE_A2_ATL` | 180.8 | +52.2% | 57.9 | 98.7% | 1.25 | 0.36 | 0.62 | 0.17 | 1.20 | 0.000 | 1889 |
| golden | historic | `F2_ASHRAE_B_ATL` | 105.3 | +72.2% | 78.7 | 98.9% | 1.55 | 0.37 | 0.64 | 0.37 | 1.49 | 0.000 | 1752 |
| golden | historic | `F2_Bizot_2023_ATL` | 174.7 | +53.9% | 59.1 | 100.0% | 1.22 | 0.37 | 0.62 | 0.19 | 1.17 | 0.000 | 1953 |
| golden | historic | `F3_Kramer2017_ASHRAE_AA` | 226.9 | +40.1% | 62.7 | 100.0% | 1.04 | 0.19 | 0.30 | 0.10 | 0.99 | 0.000 | 8760 |
| golden | historic | `F3_Kramer2017_ASHRAE_A1` | 199.7 | +47.3% | 60.8 | 100.0% | 1.36 | 0.18 | 0.31 | 0.20 | 1.28 | 0.000 | 1392 |
| golden | historic | `F3_Kramer2017_ASHRAE_A2` | 205.4 | +45.7% | 61.8 | 100.0% | 1.18 | 0.36 | 0.62 | 0.18 | 1.12 | 0.000 | 1645 |
| golden | historic | `F3_Kramer2017_ASHRAE_B` | 127.7 | +66.3% | 59.2 | 100.0% | 1.53 | 0.37 | 0.64 | 0.38 | 1.46 | 0.000 | 1575 |
| golden | retrofitted | `F0_fixed_21C_50RH` | 205.6 | +0.0% | 40.0 | 56.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| golden | retrofitted | `F1_annual_Bizot_2023_ATL` | 134.1 | +34.8% | 30.0 | 100.0% | 1.61 | 0.00 | 0.00 | 0.00 | 1.73 | 0.000 | 0 |
| golden | retrofitted | `F1_seasonal_Bizot_2023_ATL` | 119.8 | +41.7% | 29.3 | 100.0% | 1.38 | 0.19 | 0.24 | 0.25 | 1.43 | 0.000 | 2251 |
| golden | retrofitted | `F1_annual_ASHRAE_A1_ATL` | 170.8 | +16.9% | 37.1 | 100.0% | 1.32 | 0.00 | 0.00 | 0.00 | 1.31 | 0.000 | 0 |
| golden | retrofitted | `F1_seasonal_ASHRAE_A1_ATL` | 136.0 | +33.8% | 31.7 | 100.0% | 1.30 | 0.19 | 0.24 | 0.25 | 1.32 | 0.000 | 2251 |
| golden | retrofitted | `F2_ASHRAE_AA_ATL` | 93.1 | +54.7% | 30.2 | 98.7% | 1.06 | 0.19 | 0.30 | 0.09 | 1.00 | 0.000 | 8760 |
| golden | retrofitted | `F2_ASHRAE_A1_ATL` | 74.4 | +63.8% | 28.5 | 98.7% | 1.36 | 0.17 | 0.31 | 0.23 | 1.28 | 0.000 | 1475 |
| golden | retrofitted | `F2_ASHRAE_A2_ATL` | 79.9 | +61.1% | 29.3 | 98.7% | 1.19 | 0.32 | 0.59 | 0.17 | 1.13 | 0.000 | 1713 |
| golden | retrofitted | `F2_ASHRAE_B_ATL` | 44.0 | +78.6% | 45.7 | 99.9% | 1.48 | 0.37 | 0.58 | 0.40 | 1.38 | 0.000 | 1431 |
| golden | retrofitted | `F2_Bizot_2023_ATL` | 76.0 | +63.0% | 29.3 | 100.0% | 1.18 | 0.33 | 0.58 | 0.18 | 1.11 | 0.000 | 1748 |
| golden | retrofitted | `F3_Kramer2017_ASHRAE_AA` | 105.6 | +48.6% | 32.0 | 100.0% | 1.01 | 0.19 | 0.30 | 0.09 | 0.95 | 0.000 | 8760 |
| golden | retrofitted | `F3_Kramer2017_ASHRAE_A1` | 86.6 | +57.9% | 30.9 | 100.0% | 1.32 | 0.18 | 0.31 | 0.21 | 1.23 | 0.000 | 1388 |
| golden | retrofitted | `F3_Kramer2017_ASHRAE_A2` | 92.0 | +55.3% | 31.5 | 100.0% | 1.15 | 0.32 | 0.59 | 0.17 | 1.07 | 0.000 | 1627 |
| golden | retrofitted | `F3_Kramer2017_ASHRAE_B` | 48.4 | +76.4% | 34.3 | 100.0% | 1.47 | 0.37 | 0.58 | 0.40 | 1.37 | 0.000 | 1424 |
| golden | modern | `F0_fixed_21C_50RH` | 161.1 | +0.0% | 29.5 | 56.9% | 0.91 | 0.00 | 0.00 | 0.00 | 0.87 | 0.000 | 8760 |
| golden | modern | `F1_annual_Bizot_2023_ATL` | 102.4 | +36.5% | 20.5 | 100.0% | 1.66 | 0.00 | 0.00 | 0.00 | 1.80 | 0.000 | 0 |
| golden | modern | `F1_seasonal_Bizot_2023_ATL` | 94.5 | +41.4% | 20.2 | 100.0% | 1.38 | 0.24 | 0.31 | 0.32 | 1.44 | 0.000 | 2257 |
| golden | modern | `F1_annual_ASHRAE_A1_ATL` | 135.1 | +16.2% | 26.7 | 100.0% | 1.32 | 0.00 | 0.00 | 0.00 | 1.31 | 0.000 | 0 |
| golden | modern | `F1_seasonal_ASHRAE_A1_ATL` | 109.5 | +32.0% | 22.2 | 100.0% | 1.30 | 0.19 | 0.24 | 0.25 | 1.32 | 0.000 | 2251 |
| golden | modern | `F2_ASHRAE_AA_ATL` | 82.0 | +49.1% | 20.3 | 99.3% | 1.05 | 0.16 | 0.30 | 0.12 | 1.00 | 0.000 | 8760 |
| golden | modern | `F2_ASHRAE_A1_ATL` | 68.7 | +57.4% | 19.6 | 99.3% | 1.33 | 0.17 | 0.30 | 0.26 | 1.26 | 0.000 | 1757 |
| golden | modern | `F2_ASHRAE_A2_ATL` | 71.8 | +55.4% | 20.0 | 99.3% | 1.17 | 0.31 | 0.58 | 0.21 | 1.12 | 0.000 | 2019 |
| golden | modern | `F2_ASHRAE_B_ATL` | 40.1 | +75.1% | 27.6 | 100.0% | 1.41 | 0.34 | 0.63 | 0.43 | 1.33 | 0.000 | 1750 |
| golden | modern | `F2_Bizot_2023_ATL` | 63.7 | +60.5% | 20.2 | 100.0% | 1.16 | 0.31 | 0.61 | 0.22 | 1.11 | 0.000 | 2228 |
| golden | modern | `F3_Kramer2017_ASHRAE_AA` | 94.0 | +41.7% | 22.8 | 100.0% | 1.01 | 0.16 | 0.30 | 0.12 | 0.95 | 0.000 | 8760 |
| golden | modern | `F3_Kramer2017_ASHRAE_A1` | 80.3 | +50.2% | 22.0 | 100.0% | 1.30 | 0.19 | 0.31 | 0.24 | 1.22 | 0.000 | 1608 |
| golden | modern | `F3_Kramer2017_ASHRAE_A2` | 83.5 | +48.2% | 22.4 | 100.0% | 1.13 | 0.31 | 0.58 | 0.21 | 1.07 | 0.000 | 1867 |
| golden | modern | `F3_Kramer2017_ASHRAE_B` | 43.7 | +72.9% | 21.6 | 100.0% | 1.43 | 0.35 | 0.61 | 0.42 | 1.35 | 0.000 | 1742 |

*`Bronze >42% [h]` is `8,760 h` under `F0` (`50% RH`); interpret strictly as a relative corrosion-exposure comparison across strategies.

## 6. Supplementary Matrix Summary — No-Comfort Variants (`F1`, `F2`)

| Climate | Tier | Controller | EUI [kWh/m2] | Sav vs F0 | Peak [kW] | Open ATL% | Panel LM | Panel MaxSR | Sculp MaxSR | Furn MaxSR | Paper LM | Mould Max | Bronze >42% [h]* |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| amsterdam | historic | `F1_annual_Bizot_2023` | 189.9 | +43.7% | 40.2 | 0.0% | 1.17 | 0.00 | 0.00 | 0.00 | 1.39 | 0.000 | 8760 |
| amsterdam | historic | `F1_seasonal_Bizot_2023` | 183.5 | +45.6% | 39.3 | 0.0% | 1.09 | 0.16 | 0.20 | 0.19 | 1.23 | 0.000 | 8760 |
| amsterdam | historic | `F1_annual_ASHRAE_A1` | 154.4 | +54.3% | 30.7 | 0.0% | 1.59 | 0.00 | 0.00 | 0.00 | 2.15 | 0.000 | 8760 |
| amsterdam | historic | `F1_seasonal_ASHRAE_A1` | 133.3 | +60.5% | 26.9 | 0.0% | 1.32 | 0.08 | 0.11 | 0.11 | 1.58 | 0.000 | 8760 |
| amsterdam | historic | `F2_ASHRAE_AA` | 116.2 | +65.6% | 31.9 | 33.0% | 1.16 | 0.18 | 0.28 | 0.14 | 1.21 | 0.000 | 8760 |
| amsterdam | historic | `F2_ASHRAE_A1` | 54.3 | +83.9% | 22.7 | 33.0% | 1.09 | 0.26 | 0.45 | 0.37 | 1.14 | 0.000 | 8760 |
| amsterdam | historic | `F2_ASHRAE_A2` | 56.0 | +83.4% | 21.8 | 33.0% | 1.13 | 0.36 | 0.57 | 0.27 | 1.18 | 0.000 | 8387 |
| amsterdam | historic | `F2_ASHRAE_B` | 8.8 | +97.4% | 12.8 | 25.7% | 1.05 | 0.53 | 1.01 | 0.45 | 1.09 | 0.000 | 8760 |
| amsterdam | historic | `F2_Bizot_2023` | 102.7 | +69.6% | 36.5 | 26.6% | 1.07 | 0.40 | 0.63 | 0.36 | 1.09 | 0.000 | 7069 |
| amsterdam | retrofitted | `F1_annual_Bizot_2023` | 97.0 | +44.0% | 19.9 | 0.0% | 1.17 | 0.00 | 0.00 | 0.00 | 1.39 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_seasonal_Bizot_2023` | 91.0 | +47.5% | 19.3 | 0.0% | 1.12 | 0.20 | 0.25 | 0.20 | 1.25 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_annual_ASHRAE_A1` | 90.3 | +47.9% | 18.7 | 0.0% | 1.30 | 0.00 | 0.00 | 0.00 | 1.61 | 0.000 | 8760 |
| amsterdam | retrofitted | `F1_seasonal_ASHRAE_A1` | 78.1 | +55.0% | 14.9 | 0.0% | 1.22 | 0.15 | 0.18 | 0.16 | 1.42 | 0.000 | 8760 |
| amsterdam | retrofitted | `F2_ASHRAE_AA` | 37.0 | +78.7% | 13.9 | 35.4% | 1.03 | 0.19 | 0.30 | 0.18 | 1.01 | 0.000 | 8760 |
| amsterdam | retrofitted | `F2_ASHRAE_A1` | 28.9 | +83.3% | 12.4 | 35.3% | 1.02 | 0.22 | 0.33 | 0.38 | 1.00 | 0.000 | 8760 |
| amsterdam | retrofitted | `F2_ASHRAE_A2` | 18.9 | +89.1% | 12.3 | 35.3% | 1.02 | 0.38 | 0.60 | 0.35 | 1.00 | 0.000 | 7684 |
| amsterdam | retrofitted | `F2_ASHRAE_B` | 4.3 | +97.5% | 10.6 | 26.8% | 0.99 | 0.38 | 0.63 | 0.42 | 0.96 | 0.000 | 7815 |
| amsterdam | retrofitted | `F2_Bizot_2023` | 25.8 | +85.1% | 17.4 | 29.9% | 1.00 | 0.36 | 0.61 | 0.36 | 0.97 | 0.000 | 7021 |
| amsterdam | modern | `F1_annual_Bizot_2023` | 77.6 | +41.5% | 15.5 | 0.0% | 1.17 | 0.00 | 0.00 | 0.00 | 1.37 | 0.000 | 8760 |
| amsterdam | modern | `F1_seasonal_Bizot_2023` | 71.5 | +46.1% | 13.2 | 0.0% | 1.12 | 0.29 | 0.36 | 0.29 | 1.24 | 0.000 | 8760 |
| amsterdam | modern | `F1_annual_ASHRAE_A1` | 76.2 | +42.5% | 15.7 | 0.0% | 1.12 | 0.00 | 0.00 | 0.00 | 1.30 | 0.000 | 8760 |
| amsterdam | modern | `F1_seasonal_ASHRAE_A1` | 66.8 | +49.6% | 13.2 | 0.0% | 1.14 | 0.25 | 0.31 | 0.24 | 1.27 | 0.000 | 8760 |
| amsterdam | modern | `F2_ASHRAE_AA` | 43.7 | +67.0% | 10.8 | 52.5% | 0.98 | 0.20 | 0.30 | 0.19 | 0.94 | 0.000 | 8760 |
| amsterdam | modern | `F2_ASHRAE_A1` | 38.8 | +70.7% | 10.2 | 52.5% | 1.00 | 0.19 | 0.32 | 0.41 | 0.96 | 0.000 | 7564 |
| amsterdam | modern | `F2_ASHRAE_A2` | 32.6 | +75.4% | 10.4 | 52.5% | 0.99 | 0.41 | 0.62 | 0.36 | 0.95 | 0.000 | 7048 |
| amsterdam | modern | `F2_ASHRAE_B` | 9.3 | +93.0% | 6.5 | 30.8% | 0.94 | 0.31 | 0.61 | 0.45 | 0.89 | 0.000 | 6794 |
| amsterdam | modern | `F2_Bizot_2023` | 23.5 | +82.3% | 11.5 | 32.7% | 0.96 | 0.33 | 0.62 | 0.36 | 0.92 | 0.000 | 6689 |
| tampa | historic | `F1_annual_Bizot_2023` | 240.6 | +24.3% | 46.0 | 16.9% | 0.72 | 0.00 | 0.00 | 0.00 | 0.69 | 0.000 | 8760 |
| tampa | historic | `F1_seasonal_Bizot_2023` | 222.0 | +30.2% | 34.2 | 11.7% | 0.73 | 0.00 | 0.00 | 0.00 | 0.69 | 0.000 | 8760 |
| tampa | historic | `F1_annual_ASHRAE_A1` | 240.6 | +24.3% | 46.0 | 16.9% | 0.72 | 0.00 | 0.00 | 0.00 | 0.69 | 0.000 | 8760 |
| tampa | historic | `F1_seasonal_ASHRAE_A1` | 221.7 | +30.3% | 34.2 | 28.4% | 0.73 | 0.08 | 0.11 | 0.11 | 0.70 | 0.000 | 8760 |
| tampa | historic | `F2_ASHRAE_AA` | 209.2 | +34.2% | 36.2 | 27.0% | 0.59 | 0.19 | 0.30 | 0.16 | 0.48 | 0.000 | 8760 |
| tampa | historic | `F2_ASHRAE_A1` | 150.0 | +52.8% | 37.2 | 27.0% | 0.51 | 0.27 | 0.49 | 0.40 | 0.41 | 0.000 | 8760 |
| tampa | historic | `F2_ASHRAE_A2` | 158.3 | +50.2% | 35.1 | 27.0% | 0.55 | 0.35 | 0.59 | 0.31 | 0.44 | 0.000 | 8229 |
| tampa | historic | `F2_ASHRAE_B` | 36.4 | +88.5% | 27.0 | 13.8% | 0.39 | 0.57 | 1.00 | 0.62 | 0.27 | 0.000 | 8760 |
| tampa | historic | `F2_Bizot_2023` | 156.0 | +50.9% | 24.0 | 69.4% | 0.59 | 0.33 | 0.60 | 0.29 | 0.50 | 0.000 | 8378 |
| tampa | retrofitted | `F1_annual_Bizot_2023` | 143.2 | +25.7% | 25.2 | 16.9% | 0.72 | 0.00 | 0.00 | 0.00 | 0.69 | 0.000 | 8760 |
| tampa | retrofitted | `F1_seasonal_Bizot_2023` | 135.0 | +29.9% | 17.9 | 1.5% | 0.76 | 0.00 | 0.00 | 0.00 | 0.74 | 0.000 | 8760 |
| tampa | retrofitted | `F1_annual_ASHRAE_A1` | 143.2 | +25.7% | 25.2 | 16.9% | 0.72 | 0.00 | 0.00 | 0.00 | 0.69 | 0.000 | 8760 |
| tampa | retrofitted | `F1_seasonal_ASHRAE_A1` | 134.9 | +30.0% | 17.9 | 2.3% | 0.75 | 0.00 | 0.00 | 0.00 | 0.72 | 0.000 | 8760 |
| tampa | retrofitted | `F2_ASHRAE_AA` | 130.0 | +32.5% | 20.4 | 17.5% | 0.58 | 0.19 | 0.30 | 0.18 | 0.47 | 0.000 | 8760 |
| tampa | retrofitted | `F2_ASHRAE_A1` | 96.2 | +50.1% | 23.4 | 17.5% | 0.51 | 0.25 | 0.45 | 0.42 | 0.41 | 0.000 | 8760 |
| tampa | retrofitted | `F2_ASHRAE_A2` | 97.9 | +49.2% | 19.7 | 17.5% | 0.54 | 0.35 | 0.58 | 0.34 | 0.44 | 0.000 | 8131 |
| tampa | retrofitted | `F2_ASHRAE_B` | 23.4 | +87.9% | 13.1 | 10.7% | 0.39 | 0.61 | 1.02 | 0.71 | 0.27 | 0.000 | 8760 |
| tampa | retrofitted | `F2_Bizot_2023` | 99.9 | +48.2% | 14.7 | 66.4% | 0.58 | 0.35 | 0.58 | 0.33 | 0.49 | 0.000 | 8282 |
| tampa | modern | `F1_annual_Bizot_2023` | 115.4 | +24.1% | 17.5 | 7.5% | 0.75 | 0.00 | 0.00 | 0.00 | 0.74 | 0.000 | 8760 |
| tampa | modern | `F1_seasonal_Bizot_2023` | 109.9 | +27.7% | 15.9 | 0.3% | 0.80 | 0.00 | 0.00 | 0.00 | 0.80 | 0.000 | 8760 |
| tampa | modern | `F1_annual_ASHRAE_A1` | 116.1 | +23.6% | 18.4 | 15.3% | 0.72 | 0.00 | 0.00 | 0.00 | 0.69 | 0.000 | 8760 |
| tampa | modern | `F1_seasonal_ASHRAE_A1` | 109.7 | +27.8% | 15.5 | 1.1% | 0.77 | 0.00 | 0.00 | 0.00 | 0.76 | 0.000 | 8760 |
| tampa | modern | `F2_ASHRAE_AA` | 120.8 | +20.5% | 15.0 | 21.3% | 0.64 | 0.18 | 0.30 | 0.17 | 0.54 | 0.000 | 8760 |
| tampa | modern | `F2_ASHRAE_A1` | 104.9 | +31.0% | 21.9 | 21.3% | 0.56 | 0.23 | 0.43 | 0.39 | 0.47 | 0.000 | 8760 |
| tampa | modern | `F2_ASHRAE_A2` | 98.7 | +35.0% | 14.5 | 21.3% | 0.60 | 0.32 | 0.56 | 0.32 | 0.51 | 0.000 | 8147 |
| tampa | modern | `F2_ASHRAE_B` | 52.5 | +65.4% | 13.6 | 5.8% | 0.43 | 0.45 | 0.95 | 0.60 | 0.33 | 0.000 | 8624 |
| tampa | modern | `F2_Bizot_2023` | 94.2 | +38.0% | 13.8 | 60.2% | 0.62 | 0.31 | 0.57 | 0.31 | 0.53 | 0.000 | 8247 |
| chicago | historic | `F1_annual_Bizot_2023` | 304.9 | +29.6% | 64.4 | 2.2% | 1.17 | 0.00 | 0.00 | 0.00 | 1.39 | 0.000 | 8760 |
| chicago | historic | `F1_seasonal_Bizot_2023` | 274.0 | +36.7% | 61.1 | 6.6% | 1.11 | 0.40 | 0.51 | 0.49 | 1.19 | 0.000 | 6655 |
| chicago | historic | `F1_annual_ASHRAE_A1` | 249.4 | +42.4% | 50.7 | 0.0% | 1.96 | 0.00 | 0.00 | 0.00 | 2.89 | 0.000 | 8760 |
| chicago | historic | `F1_seasonal_ASHRAE_A1` | 206.8 | +52.2% | 48.8 | 3.5% | 1.35 | 0.38 | 0.49 | 0.43 | 1.53 | 0.000 | 8760 |
| chicago | historic | `F2_ASHRAE_AA` | 191.0 | +55.9% | 56.6 | 24.2% | 1.03 | 0.18 | 0.32 | 0.21 | 0.97 | 0.000 | 8760 |
| chicago | historic | `F2_ASHRAE_A1` | 121.8 | +71.9% | 42.5 | 24.2% | 1.07 | 0.22 | 0.37 | 0.56 | 1.00 | 0.000 | 6244 |
| chicago | historic | `F2_ASHRAE_A2` | 105.8 | +75.6% | 43.1 | 24.2% | 1.07 | 0.38 | 0.69 | 0.41 | 1.00 | 0.000 | 5778 |
| chicago | historic | `F2_ASHRAE_B` | 45.3 | +89.6% | 33.5 | 12.9% | 0.97 | 0.43 | 0.81 | 0.63 | 0.82 | 0.000 | 5972 |
| chicago | historic | `F2_Bizot_2023` | 194.2 | +55.1% | 61.1 | 27.8% | 0.99 | 0.39 | 0.64 | 0.46 | 0.92 | 0.000 | 4648 |
| chicago | retrofitted | `F1_annual_Bizot_2023` | 158.9 | +31.4% | 32.5 | 2.2% | 1.24 | 0.00 | 0.00 | 0.00 | 1.47 | 0.000 | 8760 |
| chicago | retrofitted | `F1_seasonal_Bizot_2023` | 138.6 | +40.2% | 30.8 | 2.6% | 1.14 | 0.40 | 0.51 | 0.49 | 1.23 | 0.000 | 6655 |
| chicago | retrofitted | `F1_annual_ASHRAE_A1` | 143.2 | +38.2% | 25.8 | 0.0% | 1.78 | 0.00 | 0.00 | 0.00 | 2.41 | 0.000 | 8760 |
| chicago | retrofitted | `F1_seasonal_ASHRAE_A1` | 111.2 | +52.0% | 24.6 | 0.3% | 1.30 | 0.40 | 0.51 | 0.49 | 1.45 | 0.000 | 8760 |
| chicago | retrofitted | `F2_ASHRAE_AA` | 82.6 | +64.3% | 27.7 | 18.8% | 0.96 | 0.19 | 0.31 | 0.22 | 0.89 | 0.000 | 8760 |
| chicago | retrofitted | `F2_ASHRAE_A1` | 57.8 | +75.1% | 20.7 | 18.3% | 1.02 | 0.20 | 0.34 | 0.57 | 0.92 | 0.000 | 5140 |
| chicago | retrofitted | `F2_ASHRAE_A2` | 49.9 | +78.4% | 21.1 | 18.3% | 0.99 | 0.41 | 0.68 | 0.44 | 0.90 | 0.000 | 4947 |
| chicago | retrofitted | `F2_ASHRAE_B` | 17.5 | +92.4% | 14.8 | 17.2% | 0.93 | 0.42 | 0.77 | 0.69 | 0.76 | 0.000 | 4453 |
| chicago | retrofitted | `F2_Bizot_2023` | 82.3 | +64.5% | 30.8 | 32.6% | 0.96 | 0.40 | 0.66 | 0.46 | 0.88 | 0.000 | 4474 |
| chicago | modern | `F1_annual_Bizot_2023` | 120.3 | +30.9% | 22.1 | 2.2% | 1.31 | 0.00 | 0.00 | 0.00 | 1.56 | 0.000 | 8760 |
| chicago | modern | `F1_seasonal_Bizot_2023` | 104.8 | +39.8% | 20.9 | 2.4% | 1.16 | 0.40 | 0.51 | 0.44 | 1.26 | 0.000 | 6650 |
| chicago | modern | `F1_annual_ASHRAE_A1` | 114.5 | +34.2% | 20.2 | 0.0% | 1.63 | 0.00 | 0.00 | 0.00 | 2.06 | 0.000 | 8760 |
| chicago | modern | `F1_seasonal_ASHRAE_A1` | 89.3 | +48.7% | 16.5 | 0.3% | 1.29 | 0.34 | 0.44 | 0.42 | 1.43 | 0.000 | 6649 |
| chicago | modern | `F2_ASHRAE_AA` | 75.4 | +56.7% | 18.0 | 47.4% | 0.96 | 0.19 | 0.31 | 0.21 | 0.90 | 0.000 | 8760 |
| chicago | modern | `F2_ASHRAE_A1` | 63.4 | +63.6% | 15.6 | 41.9% | 1.02 | 0.21 | 0.35 | 0.58 | 0.94 | 0.000 | 4877 |
| chicago | modern | `F2_ASHRAE_A2` | 59.4 | +65.9% | 15.9 | 41.9% | 0.98 | 0.40 | 0.65 | 0.42 | 0.91 | 0.000 | 4648 |
| chicago | modern | `F2_ASHRAE_B` | 25.3 | +85.5% | 10.6 | 23.4% | 0.92 | 0.40 | 0.73 | 0.80 | 0.78 | 0.000 | 4012 |
| chicago | modern | `F2_Bizot_2023` | 63.9 | +63.3% | 20.9 | 36.5% | 0.95 | 0.34 | 0.61 | 0.44 | 0.87 | 0.000 | 4476 |
| golden | historic | `F1_annual_Bizot_2023` | 251.6 | +33.5% | 60.8 | 0.6% | 1.59 | 0.00 | 0.00 | 0.00 | 1.89 | 0.000 | 8760 |
| golden | historic | `F1_seasonal_Bizot_2023` | 232.2 | +38.7% | 59.7 | 0.6% | 1.48 | 0.21 | 0.27 | 0.33 | 1.66 | 0.000 | 6615 |
| golden | historic | `F1_annual_ASHRAE_A1` | 203.3 | +46.3% | 49.0 | 0.0% | 2.36 | 0.00 | 0.00 | 0.00 | 3.40 | 0.000 | 8760 |
| golden | historic | `F1_seasonal_ASHRAE_A1` | 172.8 | +54.4% | 47.3 | 0.0% | 1.84 | 0.19 | 0.24 | 0.30 | 2.25 | 0.000 | 6643 |
| golden | historic | `F2_ASHRAE_AA` | 149.6 | +60.5% | 55.5 | 28.5% | 1.17 | 0.19 | 0.31 | 0.08 | 1.14 | 0.000 | 8760 |
| golden | historic | `F2_ASHRAE_A1` | 98.2 | +74.1% | 46.3 | 27.9% | 1.55 | 0.18 | 0.31 | 0.18 | 1.51 | 0.000 | 1990 |
| golden | historic | `F2_ASHRAE_A2` | 96.8 | +74.4% | 47.0 | 27.9% | 1.37 | 0.35 | 0.62 | 0.15 | 1.34 | 0.000 | 2457 |
| golden | historic | `F2_ASHRAE_B` | 35.3 | +90.7% | 38.6 | 15.9% | 1.50 | 0.34 | 0.62 | 0.28 | 1.35 | 0.000 | 1824 |
| golden | historic | `F2_Bizot_2023` | 156.4 | +58.7% | 59.7 | 32.8% | 1.21 | 0.36 | 0.62 | 0.18 | 1.15 | 0.000 | 1980 |
| golden | retrofitted | `F1_annual_Bizot_2023` | 133.2 | +35.2% | 30.2 | 0.6% | 1.71 | 0.00 | 0.00 | 0.00 | 2.02 | 0.000 | 8760 |
| golden | retrofitted | `F1_seasonal_Bizot_2023` | 121.4 | +41.0% | 29.7 | 0.6% | 1.52 | 0.30 | 0.39 | 0.39 | 1.69 | 0.000 | 4426 |
| golden | retrofitted | `F1_annual_ASHRAE_A1` | 120.4 | +41.4% | 24.4 | 0.0% | 2.20 | 0.00 | 0.00 | 0.00 | 2.91 | 0.000 | 8760 |
| golden | retrofitted | `F1_seasonal_ASHRAE_A1` | 99.9 | +51.4% | 21.7 | 0.0% | 1.69 | 0.21 | 0.27 | 0.33 | 1.96 | 0.000 | 6633 |
| golden | retrofitted | `F2_ASHRAE_AA` | 73.5 | +64.3% | 26.8 | 28.6% | 1.07 | 0.19 | 0.31 | 0.07 | 1.00 | 0.000 | 8760 |
| golden | retrofitted | `F2_ASHRAE_A1` | 52.2 | +74.6% | 25.0 | 27.3% | 1.39 | 0.17 | 0.31 | 0.20 | 1.30 | 0.000 | 1374 |
| golden | retrofitted | `F2_ASHRAE_A2` | 57.0 | +72.3% | 25.4 | 27.3% | 1.22 | 0.31 | 0.60 | 0.15 | 1.14 | 0.000 | 1730 |
| golden | retrofitted | `F2_ASHRAE_B` | 18.0 | +91.3% | 19.3 | 22.8% | 1.36 | 0.33 | 0.55 | 0.32 | 1.17 | 0.000 | 961 |
| golden | retrofitted | `F2_Bizot_2023` | 67.9 | +67.0% | 29.7 | 39.4% | 1.15 | 0.33 | 0.58 | 0.17 | 1.06 | 0.000 | 1691 |
| golden | modern | `F1_annual_Bizot_2023` | 105.2 | +34.7% | 20.8 | 0.8% | 1.71 | 0.00 | 0.00 | 0.00 | 2.02 | 0.000 | 8760 |
| golden | modern | `F1_seasonal_Bizot_2023` | 95.6 | +40.7% | 20.2 | 0.7% | 1.50 | 0.30 | 0.39 | 0.41 | 1.65 | 0.000 | 4397 |
| golden | modern | `F1_annual_ASHRAE_A1` | 99.9 | +38.0% | 17.3 | 0.0% | 2.03 | 0.00 | 0.00 | 0.00 | 2.52 | 0.000 | 8760 |
| golden | modern | `F1_seasonal_ASHRAE_A1` | 84.6 | +47.5% | 13.5 | 0.0% | 1.64 | 0.30 | 0.39 | 0.41 | 1.86 | 0.000 | 6557 |
| golden | modern | `F2_ASHRAE_AA` | 75.7 | +53.0% | 19.7 | 57.5% | 1.04 | 0.16 | 0.31 | 0.11 | 0.99 | 0.000 | 8760 |
| golden | modern | `F2_ASHRAE_A1` | 62.6 | +61.2% | 18.9 | 57.3% | 1.32 | 0.16 | 0.31 | 0.25 | 1.25 | 0.000 | 1706 |
| golden | modern | `F2_ASHRAE_A2` | 65.5 | +59.3% | 19.3 | 57.3% | 1.17 | 0.30 | 0.58 | 0.20 | 1.11 | 0.000 | 1993 |
| golden | modern | `F2_ASHRAE_B` | 26.7 | +83.4% | 14.2 | 19.2% | 1.25 | 0.32 | 0.63 | 0.36 | 1.09 | 0.000 | 1236 |
| golden | modern | `F2_Bizot_2023` | 57.8 | +64.1% | 20.2 | 26.6% | 1.09 | 0.30 | 0.61 | 0.21 | 1.00 | 0.000 | 2191 |

## 7. Smooth vs Near-Hard Beta Reporting Audit (`amsterdam / modern`, Sec 5.7)

| Controller | Near-Hard Elec [kWh] | Smooth Elec [kWh] | Smooth Bias [%] | Near-Hard Sav [%] | Smooth Sav [%] |
|---|---:|---:|---:|---:|---:|
| `F0_fixed_21C_50RH` | 61436.2 | 61427.0 | -0.01% | +0.00% | +0.00% |
| `F1_annual_Bizot_2023_ATL` | 36390.5 | 36387.4 | -0.01% | +40.77% | +40.76% |
| `F1_seasonal_Bizot_2023_ATL` | 33306.5 | 33305.6 | -0.00% | +45.79% | +45.78% |
| `F1_annual_ASHRAE_A1_ATL` | 46857.6 | 46844.7 | -0.03% | +23.73% | +23.74% |
| `F1_seasonal_ASHRAE_A1_ATL` | 39527.6 | 39525.8 | -0.00% | +35.66% | +35.65% |
| `F1_annual_Bizot_2023` | 35957.4 | 35957.3 | -0.00% | +41.47% | +41.46% |
| `F1_seasonal_Bizot_2023` | 33139.4 | 33128.8 | -0.03% | +46.06% | +46.07% |
| `F1_annual_ASHRAE_A1` | 35337.5 | 35337.5 | -0.00% | +42.48% | +42.47% |
| `F1_seasonal_ASHRAE_A1` | 30970.1 | 30959.5 | -0.03% | +49.59% | +49.60% |
| `F2_ASHRAE_AA_ATL` | 24548.1 | 24191.0 | -1.45% | +60.04% | +60.62% |
| `F2_ASHRAE_A1_ATL` | 21994.1 | 21702.6 | -1.33% | +64.20% | +64.67% |
| `F2_ASHRAE_A2_ATL` | 19363.4 | 19110.3 | -1.31% | +68.48% | +68.89% |
| `F2_ASHRAE_B_ATL` | 10209.6 | 10056.7 | -1.50% | +83.38% | +83.63% |
| `F2_Bizot_2023_ATL` | 15222.1 | 14973.0 | -1.64% | +75.22% | +75.62% |
| `F2_ASHRAE_AA` | 20260.2 | 19841.7 | -2.07% | +67.02% | +67.70% |
| `F2_ASHRAE_A1` | 18009.5 | 17718.2 | -1.62% | +70.69% | +71.16% |
| `F2_ASHRAE_A2` | 15099.7 | 14829.0 | -1.79% | +75.42% | +75.86% |
| `F2_ASHRAE_B` | 4301.1 | 4125.0 | -4.09% | +93.00% | +93.28% |
| `F2_Bizot_2023` | 10886.7 | 10611.4 | -2.53% | +82.28% | +82.73% |
| `F3_Kramer2017_ASHRAE_AA` | 28814.1 | 28483.7 | -1.15% | +53.10% | +53.63% |
| `F3_Kramer2017_ASHRAE_A1` | 26174.0 | 25853.1 | -1.23% | +57.40% | +57.91% |
| `F3_Kramer2017_ASHRAE_A2` | 23567.1 | 23307.6 | -1.10% | +61.64% | +62.06% |
| `F3_Kramer2017_ASHRAE_B` | 11176.9 | 11018.5 | -1.42% | +81.81% | +82.06% |
