# Task S3.2: F6 Damage-Model-Derived Static Envelopes Summary

- **Commit**: `a0368d4` | **Determinism**: deterministic two-stage batched grid search (no RNG seed).
- **Model basis**: S1.3-calibrated 5-zone `MuseumROM` (S1.1b MBV buffer locked, `tau_buffer_h = 8.0 h`), near-hard switching (`smooth_beta_t = 200.0`, `smooth_beta_w = 200000.0`).
- **Comparison basis (`docs/DECISIONS.md` 2026-12-01)**: Primary matrix enforces identical **opening-hour Kramer 90% ATL visitor comfort (+1 h preconditioning)**; supplementary no-comfort F6 results are reported in Section 5.
- **Feasibility check**: All 308 full-year F6 solutions strictly feasible (`violation == 0.0`): **True**.
- **Outer physical safety bounds**: `T in [10, 30] C` (`configs/envelopes.yaml` Class B outer limits) and `RH in [15, 75]% RH` (above wood tensile-failure cliff `~14% RH` and below Sedlbauer `LIM_I` mould onset `~75% RH`). Seasonal F6 applies a 3-day (`72 h`) circular linear transition ramp across DJF/MAM/JJA/SON boundaries.

## 1. Literature-Backed Damage Thresholds & +-20% Sensitivity Schedule

| Mechanism | Metric & Condition | `-20%` Stricter | Nominal (`1.0x`) | `+20%` Looser | Literature Provenance (`docs/DAMAGE_MODELS.md`) |
|---|---|---:|---:|---:|---|
| Chemical (`panel/sculp/furn` `Ea=70`, `paper` `Ea=100 kJ/mol`) | `LM_eq >= lm_min` | `0.90` | `0.75` | `0.60` | Martens (2012) Ch. 5 Sec 5.3 p. 106 Fig. 5.15 (`LM < 0.75` high risk; `>= 1.0` low risk); `michalski2002double` |
| Biological mould (`Substrate I`) | `G_max <= mould_max` | `0.08` | `0.10` | `0.12` | Sedlbauer (2001); Krus, Kilian & Sedlbauer (2007) Fig. 1 p. 186; Martens (2012) Sec 5.2.2 p. 102 (`G=1.0` germination; 10x safety margin) |
| Mechanical wood strain (`panel/sculp` gradient; `furn` acclimatized) | `MaxSR = max|eps|/eps_yield <= sr_max` | `0.64` | `0.80` | `0.96` | Mecklenburg, Tumosa & Erhardt (1998) pp. 466-468 Fig. 4a; Martens (2012) pp. 53, 56, 105 (`eps_yield=0.004`; even `+20%` stays `< 1.0` elastic) |
| Metal corrosion (`bronze`, chloride-contaminated Cu alloy) | `<= 5%` annual hours (`438 h`) above `RH_crit` | `33.6%` | `42.0%` | `50.4%` | CCI *Caring for Metal Objects* citing Rimmer et al. (2013) (`<42%` low risk); `-20%` sits between Scott (1990) `35%` and ASHRAE dry room `30%` (Martens 2012 Table 3.1 p. 49) |

## 2. Modern Tier Primary Matrix (Opening-Hour ATL, Nominal): Derived Envelopes & Savings vs F0 and F2

| Climate | Object Profile | Annual Safe Band `T [C] / RH [%]` | Ann EUI | Ann vs F0 | Ann vs F2-A1 | Ann vs F2-Biz | Seas EUI | Seas vs F0 | Seas vs F2-A1 | Seas vs F2-Biz | Open ATL% | Binding Damage Metric |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| amsterdam | `panel_painting` | `[10.0,30.0] / [15,75]` | 17.1 | +87.1% | +63.9% | +47.8% | 17.1 | +87.1% | +63.9% | +47.8% | 100.0% | LM=0.99, SR=0.58 |
| amsterdam | `wooden_sculpture` | `[10.0,30.0] / [28,62]` | 21.0 | +84.2% | +55.8% | +36.1% | 19.1 | +85.6% | +59.7% | +41.7% | 100.0% | LM=1.00, SR=0.80 |
| amsterdam | `wooden_furniture` | `[10.0,30.0] / [15,75]` | 17.1 | +87.1% | +63.9% | +47.8% | 17.1 | +87.1% | +63.9% | +47.8% | 100.0% | LM=1.00, SR=0.61 |
| amsterdam | `paper` | `[10.0,30.0] / [15,75]` | 17.1 | +87.1% | +63.9% | +47.8% | 17.1 | +87.1% | +63.9% | +47.8% | 100.0% | Paper LM=0.96, G=0.001 |
| amsterdam | `bronze` | `[10.0,30.0] / [15,42]` | 95.0 | +28.3% | -100.2% | -189.2% | 95.0 | +28.3% | -100.2% | -189.2% | 100.0% | Cu>42%=0h |
| amsterdam | `mixed_organic` | `[10.0,30.0] / [28,62]` | 21.0 | +84.2% | +55.8% | +36.1% | 19.1 | +85.6% | +59.7% | +41.7% | 100.0% | PapLM=0.97, ScSR=0.80, FuSR=0.54 |
| amsterdam | `mixed_all` | `[10.0,30.0] / [24,41]` | 99.2 | +25.2% | -109.1% | -202.1% | 98.7 | +25.5% | -108.1% | -200.7% | 100.0% | PapLM=1.54, ScSR=0.79, Cu>42%=0h |
| tampa | `panel_painting` | `[10.0,20.0] / [15,62]` | 88.3 | +41.9% | +15.4% | +9.1% | 87.1 | +42.7% | +16.6% | +10.4% | 100.0% | LM=0.75, SR=0.55 |
| tampa | `wooden_sculpture` | `[10.0,20.0] / [37,62]` | 91.0 | +40.1% | +12.8% | +6.3% | 89.2 | +41.3% | +14.6% | +8.2% | 100.0% | LM=0.75, SR=0.79 |
| tampa | `wooden_furniture` | `[10.0,20.0] / [15,62]` | 88.3 | +41.9% | +15.4% | +9.1% | 87.2 | +42.6% | +16.5% | +10.3% | 100.0% | LM=0.75, SR=0.38 |
| tampa | `paper` | `[10.0,18.5] / [31,70]` | 95.7 | +37.0% | +8.4% | +1.6% | 95.0 | +37.5% | +9.0% | +2.2% | 100.0% | Paper LM=0.75, G=0.000 |
| tampa | `bronze` | `[10.0,15.0] / [15,42]` | 174.7 | -15.0% | -67.3% | -79.8% | 174.1 | -14.6% | -66.7% | -79.1% | 100.0% | Cu>42%=0h |
| tampa | `mixed_organic` | `[10.0,20.5] / [31,57]` | 102.8 | +32.3% | +1.5% | -5.8% | 99.8 | +34.3% | +4.4% | -2.7% | 100.0% | PapLM=0.75, ScSR=0.80, FuSR=0.29 |
| tampa | `mixed_all` | `[10.0,15.0] / [25,41]` | 177.5 | -16.8% | -69.9% | -82.6% | 177.2 | -16.6% | -69.7% | -82.3% | 100.0% | PapLM=1.44, ScSR=0.78, Cu>42%=0h |
| chicago | `panel_painting` | `[10.0,30.0] / [18,73]` | 29.2 | +83.2% | +61.3% | +58.2% | 29.1 | +83.3% | +61.5% | +58.4% | 100.0% | LM=1.03, SR=0.79 |
| chicago | `wooden_sculpture` | `[10.0,30.0] / [30,61]` | 39.8 | +77.1% | +47.1% | +42.9% | 37.6 | +78.4% | +50.1% | +46.1% | 100.0% | LM=1.03, SR=0.79 |
| chicago | `wooden_furniture` | `[10.0,30.0] / [30,68]` | 34.2 | +80.4% | +54.6% | +51.0% | 33.5 | +80.8% | +55.6% | +52.1% | 100.0% | LM=1.03, SR=0.80 |
| chicago | `paper` | `[10.0,30.0] / [15,75]` | 28.5 | +83.6% | +62.2% | +59.1% | 28.5 | +83.6% | +62.2% | +59.1% | 100.0% | Paper LM=0.93, G=0.042 |
| chicago | `bronze` | `[10.0,30.0] / [15,42]` | 85.9 | +50.6% | -14.0% | -23.1% | 83.7 | +51.9% | -11.0% | -19.8% | 100.0% | Cu>42%=55h |
| chicago | `mixed_organic` | `[10.0,30.0] / [30,61]` | 39.8 | +77.1% | +47.1% | +42.9% | 37.6 | +78.4% | +50.1% | +46.1% | 100.0% | PapLM=0.95, ScSR=0.79, FuSR=0.68 |
| chicago | `mixed_all` | `[10.0,30.0] / [25,41]` | 89.7 | +48.5% | -19.0% | -28.4% | 86.7 | +50.2% | -15.0% | -24.1% | 100.0% | PapLM=1.67, ScSR=0.79, Cu>42%=0h |
| golden | `panel_painting` | `[10.0,30.0] / [18,75]` | 24.2 | +85.0% | +64.8% | +62.0% | 24.0 | +85.1% | +65.1% | +62.4% | 100.0% | LM=1.58, SR=0.79 |
| golden | `wooden_sculpture` | `[10.0,30.0] / [28,60]` | 30.9 | +80.8% | +55.0% | +51.5% | 30.0 | +81.4% | +56.3% | +52.9% | 100.0% | LM=1.48, SR=0.79 |
| golden | `wooden_furniture` | `[10.0,30.0] / [21,75]` | 25.3 | +84.3% | +63.2% | +60.3% | 24.6 | +84.7% | +64.2% | +61.4% | 100.0% | LM=1.57, SR=0.78 |
| golden | `paper` | `[10.0,30.0] / [15,75]` | 23.7 | +85.3% | +65.5% | +62.8% | 23.7 | +85.3% | +65.5% | +62.8% | 100.0% | Paper LM=1.52, G=0.000 |
| golden | `bronze` | `[10.0,30.0] / [15,42]` | 36.3 | +77.4% | +47.1% | +42.9% | 35.2 | +78.1% | +48.7% | +44.7% | 100.0% | Cu>42%=223h |
| golden | `mixed_organic` | `[10.0,30.0] / [28,60]` | 30.9 | +80.8% | +55.0% | +51.5% | 30.0 | +81.4% | +56.3% | +52.9% | 100.0% | PapLM=1.39, ScSR=0.79, FuSR=0.52 |
| golden | `mixed_all` | `[10.0,30.0] / [25,41]` | 41.8 | +74.0% | +39.1% | +34.3% | 40.0 | +75.2% | +41.8% | +37.3% | 100.0% | PapLM=1.56, ScSR=0.79, Cu>42%=220h |

## 3. Full 4 Climates x 3 Building Tiers Summary (Opening-Hour ATL, Nominal: `F6_seasonal_ATL`)

| Climate | Tier | Object Profile | EUI [kWh/m2] | Sav vs F0 | Sav vs F2-AA | Sav vs F2-A1 | Sav vs F2-Bizot | Sav vs F3-A1 | Peak [kW] | Open ATL% |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| amsterdam | historic | `panel_painting` | 78.6 | +76.7% | +54.1% | +47.7% | +39.8% | +53.6% | 68.5 | 100.0% |
| amsterdam | historic | `wooden_sculpture` | 86.5 | +74.4% | +49.5% | +42.5% | +33.7% | +48.9% | 74.2 | 100.0% |
| amsterdam | historic | `wooden_furniture` | 78.6 | +76.7% | +54.1% | +47.7% | +39.8% | +53.6% | 68.5 | 100.0% |
| amsterdam | historic | `paper` | 78.6 | +76.7% | +54.1% | +47.7% | +39.8% | +53.6% | 68.5 | 100.0% |
| amsterdam | historic | `bronze` | 297.5 | +11.8% | -73.5% | -97.8% | -128.0% | -75.8% | 68.5 | 100.0% |
| amsterdam | historic | `mixed_organic` | 86.5 | +74.4% | +49.5% | +42.5% | +33.7% | +48.9% | 74.2 | 100.0% |
| amsterdam | historic | `mixed_all` | 306.9 | +9.1% | -79.0% | -104.0% | -135.2% | -81.3% | 68.5 | 100.0% |
| amsterdam | retrofitted | `panel_painting` | 27.2 | +84.3% | +56.2% | +50.7% | +34.0% | +58.4% | 40.8 | 100.0% |
| amsterdam | retrofitted | `wooden_sculpture` | 29.0 | +83.3% | +53.4% | +47.6% | +29.8% | +55.7% | 41.6 | 100.0% |
| amsterdam | retrofitted | `wooden_furniture` | 27.2 | +84.3% | +56.2% | +50.7% | +34.0% | +58.4% | 40.8 | 100.0% |
| amsterdam | retrofitted | `paper` | 27.2 | +84.3% | +56.2% | +50.7% | +34.0% | +58.4% | 40.8 | 100.0% |
| amsterdam | retrofitted | `bronze` | 143.6 | +17.2% | -131.1% | -160.2% | -248.1% | -119.6% | 40.8 | 100.0% |
| amsterdam | retrofitted | `mixed_organic` | 29.0 | +83.3% | +53.4% | +47.6% | +29.8% | +55.7% | 41.6 | 100.0% |
| amsterdam | retrofitted | `mixed_all` | 149.9 | +13.6% | -141.2% | -171.4% | -263.2% | -129.1% | 40.8 | 100.0% |
| amsterdam | modern | `panel_painting` | 17.1 | +87.1% | +67.6% | +63.9% | +47.8% | +69.6% | 26.9 | 100.0% |
| amsterdam | modern | `wooden_sculpture` | 19.1 | +85.6% | +63.9% | +59.7% | +41.7% | +66.1% | 26.9 | 100.0% |
| amsterdam | modern | `wooden_furniture` | 17.1 | +87.1% | +67.6% | +63.9% | +47.8% | +69.6% | 26.9 | 100.0% |
| amsterdam | modern | `paper` | 17.1 | +87.1% | +67.6% | +63.9% | +47.8% | +69.6% | 26.9 | 100.0% |
| amsterdam | modern | `bronze` | 95.0 | +28.3% | -79.3% | -100.2% | -189.2% | -68.2% | 26.9 | 100.0% |
| amsterdam | modern | `mixed_organic` | 19.1 | +85.6% | +63.9% | +59.7% | +41.7% | +66.1% | 26.9 | 100.0% |
| amsterdam | modern | `mixed_all` | 98.7 | +25.5% | -86.4% | -108.1% | -200.7% | -74.9% | 26.9 | 100.0% |
| tampa | historic | `panel_painting` | 176.9 | +44.4% | +20.7% | -10.2% | -9.4% | -8.5% | 43.8 | 100.0% |
| tampa | historic | `wooden_sculpture` | 217.9 | +31.4% | +2.3% | -35.8% | -34.7% | -33.7% | 48.5 | 100.0% |
| tampa | historic | `wooden_furniture` | 177.5 | +44.2% | +20.4% | -10.6% | -9.8% | -8.9% | 43.7 | 100.0% |
| tampa | historic | `paper` | 184.9 | +41.8% | +17.1% | -15.2% | -14.3% | -13.5% | 49.0 | 100.0% |
| tampa | historic | `bronze` | 381.9 | -20.2% | -71.3% | -138.0% | -136.1% | -134.4% | 43.1 | 100.0% |
| tampa | historic | `mixed_organic` | 217.3 | +31.6% | +2.6% | -35.4% | -34.3% | -33.4% | 49.0 | 100.0% |
| tampa | historic | `mixed_all` | 389.6 | -22.6% | -74.7% | -142.8% | -140.9% | -139.1% | 47.0 | 100.0% |
| tampa | retrofitted | `panel_painting` | 108.2 | +43.8% | +22.6% | -4.4% | -5.0% | -4.9% | 21.8 | 100.0% |
| tampa | retrofitted | `wooden_sculpture` | 112.2 | +41.7% | +19.7% | -8.2% | -8.9% | -8.8% | 24.6 | 100.0% |
| tampa | retrofitted | `wooden_furniture` | 107.5 | +44.2% | +23.1% | -3.7% | -4.3% | -4.2% | 21.8 | 100.0% |
| tampa | retrofitted | `paper` | 114.6 | +40.5% | +18.0% | -10.5% | -11.2% | -11.1% | 21.8 | 100.0% |
| tampa | retrofitted | `bronze` | 234.7 | -21.8% | -67.9% | -126.3% | -127.7% | -127.5% | 28.1 | 100.0% |
| tampa | retrofitted | `mixed_organic` | 130.9 | +32.1% | +6.4% | -26.2% | -27.0% | -26.9% | 24.3 | 100.0% |
| tampa | retrofitted | `mixed_all` | 239.9 | -24.5% | -71.6% | -131.3% | -132.8% | -132.6% | 30.0 | 100.0% |
| tampa | modern | `panel_painting` | 87.1 | +42.7% | +29.6% | +16.6% | +10.4% | +19.3% | 25.7 | 100.0% |
| tampa | modern | `wooden_sculpture` | 89.2 | +41.3% | +27.9% | +14.6% | +8.2% | +17.4% | 23.9 | 100.0% |
| tampa | modern | `wooden_furniture` | 87.2 | +42.6% | +29.5% | +16.5% | +10.3% | +19.3% | 19.2 | 100.0% |
| tampa | modern | `paper` | 95.0 | +37.5% | +23.2% | +9.0% | +2.2% | +12.0% | 86.1 | 100.0% |
| tampa | modern | `bronze` | 174.1 | -14.6% | -40.8% | -66.7% | -79.1% | -61.3% | 25.6 | 100.0% |
| tampa | modern | `mixed_organic` | 99.8 | +34.3% | +19.3% | +4.4% | -2.7% | +7.5% | 22.7 | 100.0% |
| tampa | modern | `mixed_all` | 177.2 | -16.6% | -43.3% | -69.7% | -82.3% | -64.2% | 26.3 | 100.0% |
| chicago | historic | `panel_painting` | 120.8 | +72.1% | +50.1% | +45.3% | +43.4% | +49.9% | 78.4 | 100.0% |
| chicago | historic | `wooden_sculpture` | 139.7 | +67.7% | +42.3% | +36.7% | +34.6% | +42.1% | 83.0 | 100.0% |
| chicago | historic | `wooden_furniture` | 126.9 | +70.7% | +47.6% | +42.5% | +40.6% | +47.4% | 78.7 | 100.0% |
| chicago | historic | `paper` | 119.6 | +72.4% | +50.6% | +45.8% | +44.0% | +50.4% | 77.3 | 100.0% |
| chicago | historic | `bronze` | 259.3 | +40.1% | -7.1% | -17.4% | -21.4% | -7.5% | 77.3 | 100.0% |
| chicago | historic | `mixed_organic` | 139.7 | +67.7% | +42.3% | +36.7% | +34.6% | +42.1% | 83.0 | 100.0% |
| chicago | historic | `mixed_all` | 268.2 | +38.1% | -10.8% | -21.5% | -25.6% | -11.1% | 80.6 | 100.0% |
| chicago | retrofitted | `panel_painting` | 48.1 | +79.2% | +55.7% | +50.0% | +48.0% | +55.0% | 48.6 | 100.0% |
| chicago | retrofitted | `wooden_sculpture` | 58.2 | +74.9% | +46.4% | +39.5% | +37.1% | +45.6% | 50.9 | 100.0% |
| chicago | retrofitted | `wooden_furniture` | 52.2 | +77.5% | +51.9% | +45.7% | +43.6% | +51.2% | 47.6 | 100.0% |
| chicago | retrofitted | `paper` | 47.8 | +79.4% | +55.9% | +50.3% | +48.3% | +55.3% | 47.6 | 100.0% |
| chicago | retrofitted | `bronze` | 126.6 | +45.3% | -16.7% | -31.8% | -37.0% | -18.5% | 47.6 | 100.0% |
| chicago | retrofitted | `mixed_organic` | 58.2 | +74.9% | +46.4% | +39.5% | +37.1% | +45.6% | 50.9 | 100.0% |
| chicago | retrofitted | `mixed_all` | 131.5 | +43.2% | -21.2% | -36.9% | -42.3% | -23.0% | 49.7 | 100.0% |
| chicago | modern | `panel_painting` | 29.1 | +83.3% | +66.0% | +61.5% | +58.4% | +66.4% | 29.4 | 100.0% |
| chicago | modern | `wooden_sculpture` | 37.6 | +78.4% | +55.9% | +50.1% | +46.1% | +56.4% | 31.2 | 100.0% |
| chicago | modern | `wooden_furniture` | 33.5 | +80.8% | +60.8% | +55.6% | +52.1% | +61.2% | 31.2 | 100.0% |
| chicago | modern | `paper` | 28.5 | +83.6% | +66.6% | +62.2% | +59.1% | +67.0% | 29.1 | 100.0% |
| chicago | modern | `bronze` | 83.7 | +51.9% | +2.0% | -11.0% | -19.8% | +3.2% | 29.1 | 100.0% |
| chicago | modern | `mixed_organic` | 37.6 | +78.4% | +55.9% | +50.1% | +46.1% | +56.4% | 31.2 | 100.0% |
| chicago | modern | `mixed_all` | 86.7 | +50.2% | -1.5% | -15.0% | -24.1% | -0.3% | 30.0 | 100.0% |
| golden | historic | `panel_painting` | 82.5 | +78.2% | +59.0% | +53.3% | +52.8% | +58.7% | 72.9 | 100.0% |
| golden | historic | `wooden_sculpture` | 93.4 | +75.3% | +53.6% | +47.1% | +46.5% | +53.2% | 76.1 | 100.0% |
| golden | historic | `wooden_furniture` | 82.6 | +78.2% | +59.0% | +53.2% | +52.7% | +58.6% | 73.8 | 100.0% |
| golden | historic | `paper` | 81.4 | +78.5% | +59.6% | +53.9% | +53.4% | +59.3% | 72.3 | 100.0% |
| golden | historic | `bronze` | 105.2 | +72.2% | +47.8% | +40.4% | +39.8% | +47.3% | 72.3 | 100.0% |
| golden | historic | `mixed_organic` | 93.4 | +75.3% | +53.6% | +47.1% | +46.5% | +53.2% | 76.1 | 100.0% |
| golden | historic | `mixed_all` | 116.2 | +69.3% | +42.3% | +34.2% | +33.5% | +41.8% | 75.2 | 100.0% |
| golden | retrofitted | `panel_painting` | 30.0 | +85.4% | +67.7% | +59.7% | +60.5% | +65.3% | 42.6 | 100.0% |
| golden | retrofitted | `wooden_sculpture` | 36.1 | +82.5% | +61.2% | +51.5% | +52.5% | +58.3% | 44.5 | 100.0% |
| golden | retrofitted | `wooden_furniture` | 30.5 | +85.2% | +67.3% | +59.1% | +59.9% | +64.8% | 43.4 | 100.0% |
| golden | retrofitted | `paper` | 29.6 | +85.6% | +68.2% | +60.2% | +61.1% | +65.8% | 42.4 | 100.0% |
| golden | retrofitted | `bronze` | 39.1 | +81.0% | +58.0% | +47.5% | +48.6% | +54.8% | 42.4 | 100.0% |
| golden | retrofitted | `mixed_organic` | 36.1 | +82.5% | +61.2% | +51.5% | +52.5% | +58.3% | 44.5 | 100.0% |
| golden | retrofitted | `mixed_all` | 46.1 | +77.6% | +50.4% | +38.0% | +39.3% | +46.7% | 44.2 | 100.0% |
| golden | modern | `panel_painting` | 24.0 | +85.1% | +70.7% | +65.1% | +62.4% | +70.1% | 29.1 | 100.0% |
| golden | modern | `wooden_sculpture` | 30.0 | +81.4% | +63.4% | +56.3% | +52.9% | +62.6% | 31.4 | 100.0% |
| golden | modern | `wooden_furniture` | 24.6 | +84.7% | +70.0% | +64.2% | +61.4% | +69.3% | 30.2 | 100.0% |
| golden | modern | `paper` | 23.7 | +85.3% | +71.1% | +65.5% | +62.8% | +70.5% | 28.9 | 100.0% |
| golden | modern | `bronze` | 35.2 | +78.1% | +57.0% | +48.7% | +44.7% | +56.1% | 28.9 | 100.0% |
| golden | modern | `mixed_organic` | 30.0 | +81.4% | +63.4% | +56.3% | +52.9% | +62.6% | 31.4 | 100.0% |
| golden | modern | `mixed_all` | 40.0 | +75.2% | +51.2% | +41.8% | +37.3% | +50.2% | 30.8 | 100.0% |

## 4. +-20% Damage Threshold Sensitivity (Modern Tier, Opening-Hour ATL, `F6_seasonal_ATL`)

| Climate | Object Profile | `-20%` Stricter EUI (Sav vs F0 / vs F2-A1) | Nominal EUI (Sav vs F0 / vs F2-A1) | `+20%` Looser EUI (Sav vs F0 / vs F2-A1) | Spread (Looser - Stricter) |
|---|---|---:|---:|---:|---:|
| amsterdam | `panel_painting` | 17.1 (+87.1% / +63.9%) | 17.1 (+87.1% / +63.9%) | 17.1 (+87.1% / +63.9%) | +0.0 pp |
| amsterdam | `wooden_sculpture` | 21.3 (+83.9% / +55.1%) | 19.1 (+85.6% / +59.7%) | 17.6 (+86.7% / +62.8%) | +2.8 pp |
| amsterdam | `wooden_furniture` | 17.1 (+87.1% / +63.9%) | 17.1 (+87.1% / +63.9%) | 17.1 (+87.1% / +63.9%) | +0.0 pp |
| amsterdam | `paper` | 17.1 (+87.1% / +63.9%) | 17.1 (+87.1% / +63.9%) | 17.1 (+87.1% / +63.9%) | +0.0 pp |
| amsterdam | `bronze` | 169.4 (-27.8% / -257.0%) | 95.0 (+28.3% / -100.2%) | 44.6 (+66.4% / +6.1%) | +94.2 pp |
| amsterdam | `mixed_organic` | 21.3 (+83.9% / +55.1%) | 19.1 (+85.6% / +59.7%) | 17.6 (+86.7% / +62.8%) | +2.8 pp |
| amsterdam | `mixed_all` | 169.4 (-27.8% / -257.0%) | 98.7 (+25.5% / -108.1%) | 44.6 (+66.4% / +6.1%) | +94.2 pp |
| tampa | `panel_painting` | 110.9 (+27.0% / -6.2%) | 87.1 (+42.7% / +16.6%) | 65.6 (+56.8% / +37.2%) | +29.8 pp |
| tampa | `wooden_sculpture` | 120.7 (+20.6% / -15.5%) | 89.2 (+41.3% / +14.6%) | 69.7 (+54.1% / +33.2%) | +33.5 pp |
| tampa | `wooden_furniture` | 110.7 (+27.2% / -6.0%) | 87.2 (+42.6% / +16.5%) | 66.8 (+56.0% / +36.0%) | +28.9 pp |
| tampa | `paper` | 113.2 (+25.5% / -8.3%) | 95.0 (+37.5% / +9.0%) | 70.8 (+53.4% / +32.2%) | +27.9 pp |
| tampa | `bronze` | 225.7 (-48.5% / -116.2%) | 174.1 (-14.6% / -66.7%) | 129.5 (+14.8% / -24.0%) | +63.3 pp |
| tampa | `mixed_organic` | 113.1 (+25.6% / -8.3%) | 99.8 (+34.3% / +4.4%) | 75.6 (+50.2% / +27.6%) | +24.6 pp |
| tampa | `mixed_all` | 229.3 (-50.9% / -119.5%) | 177.2 (-16.6% / -69.7%) | 129.6 (+14.8% / -24.1%) | +65.6 pp |
| chicago | `panel_painting` | 30.0 (+82.8% / +60.2%) | 29.1 (+83.3% / +61.5%) | 28.5 (+83.6% / +62.2%) | +0.8 pp |
| chicago | `wooden_sculpture` | 42.6 (+75.5% / +43.5%) | 37.6 (+78.4% / +50.1%) | 34.2 (+80.4% / +54.7%) | +4.8 pp |
| chicago | `wooden_furniture` | 36.6 (+79.0% / +51.5%) | 33.5 (+80.8% / +55.6%) | 30.0 (+82.8% / +60.2%) | +3.8 pp |
| chicago | `paper` | 28.5 (+83.6% / +62.2%) | 28.5 (+83.6% / +62.2%) | 28.5 (+83.6% / +62.2%) | +0.0 pp |
| chicago | `bronze` | 124.4 (+28.5% / -65.1%) | 83.7 (+51.9% / -11.0%) | 55.6 (+68.1% / +26.3%) | +39.6 pp |
| chicago | `mixed_organic` | 42.6 (+75.5% / +43.5%) | 37.6 (+78.4% / +50.1%) | 34.2 (+80.4% / +54.7%) | +4.8 pp |
| chicago | `mixed_all` | 127.2 (+26.9% / -68.8%) | 86.7 (+50.2% / -15.0%) | 55.8 (+67.9% / +25.9%) | +41.0 pp |
| golden | `panel_painting` | 25.0 (+84.5% / +63.7%) | 24.0 (+85.1% / +65.1%) | 23.7 (+85.3% / +65.5%) | +0.8 pp |
| golden | `wooden_sculpture` | 33.5 (+79.2% / +51.2%) | 30.0 (+81.4% / +56.3%) | 27.8 (+82.8% / +59.6%) | +3.6 pp |
| golden | `wooden_furniture` | 25.9 (+83.9% / +62.3%) | 24.6 (+84.7% / +64.2%) | 24.0 (+85.1% / +65.1%) | +1.2 pp |
| golden | `paper` | 23.7 (+85.3% / +65.5%) | 23.7 (+85.3% / +65.5%) | 23.7 (+85.3% / +65.5%) | +0.0 pp |
| golden | `bronze` | 60.9 (+62.2% / +11.4%) | 35.2 (+78.1% / +48.7%) | 26.5 (+83.6% / +61.4%) | +21.4 pp |
| golden | `mixed_organic` | 33.5 (+79.2% / +51.2%) | 30.0 (+81.4% / +56.3%) | 27.8 (+82.8% / +59.6%) | +3.6 pp |
| golden | `mixed_all` | 66.6 (+58.7% / +3.0%) | 40.0 (+75.2% / +41.8%) | 30.3 (+81.2% / +55.8%) | +22.5 pp |

## 5. Supplementary No-Comfort Comparison (Modern Tier, Annual F6, Nominal)

| Climate | Object Profile | Safe Band `T [C] / RH [%]` | EUI [kWh/m2] | Sav vs F0 | Sav vs F2-A1 (NoComf) | Open ATL% |
|---|---|---|---:|---:|---:|---:|
| amsterdam | `panel_painting` | `[10.0,30.0] / [15,75]` | 0.8 | +99.4% | +97.9% | 30.2% |
| amsterdam | `wooden_sculpture` | `[10.0,30.0] / [28,62]` | 4.2 | +96.8% | +89.2% | 30.2% |
| amsterdam | `wooden_furniture` | `[10.0,30.0] / [15,75]` | 0.8 | +99.4% | +97.9% | 30.2% |
| amsterdam | `paper` | `[10.0,30.0] / [15,75]` | 0.8 | +99.4% | +97.9% | 30.2% |
| amsterdam | `bronze` | `[10.0,30.0] / [15,42]` | 82.5 | +37.8% | -112.3% | 30.2% |
| amsterdam | `mixed_organic` | `[10.0,30.0] / [28,62]` | 4.2 | +96.8% | +89.2% | 30.2% |
| amsterdam | `mixed_all` | `[10.0,30.0] / [24,41]` | 87.2 | +34.2% | -124.4% | 30.2% |
| tampa | `panel_painting` | `[10.0,20.0] / [15,66]` | 88.2 | +41.9% | +15.9% | 2.8% |
| tampa | `wooden_sculpture` | `[10.0,21.0] / [36,61]` | 94.2 | +38.0% | +10.2% | 15.8% |
| tampa | `wooden_furniture` | `[10.0,20.0] / [15,66]` | 88.2 | +41.9% | +15.9% | 2.8% |
| tampa | `paper` | `[10.0,19.5] / [15,71]` | 89.8 | +40.9% | +14.4% | 0.5% |
| tampa | `bronze` | `[10.0,15.0] / [15,42]` | 181.5 | -19.4% | -73.0% | 0.0% |
| tampa | `mixed_organic` | `[10.0,20.5] / [36,61]` | 95.1 | +37.4% | +9.4% | 7.7% |
| tampa | `mixed_all` | `[10.0,15.0] / [26,41]` | 183.5 | -20.7% | -74.9% | 0.0% |
| chicago | `panel_painting` | `[10.0,30.0] / [17,73]` | 8.5 | +95.1% | +86.5% | 21.2% |
| chicago | `wooden_sculpture` | `[10.0,30.0] / [29,60]` | 19.7 | +88.7% | +68.9% | 21.2% |
| chicago | `wooden_furniture` | `[10.0,30.0] / [25,66]` | 12.7 | +92.7% | +80.0% | 21.2% |
| chicago | `paper` | `[10.0,30.0] / [15,75]` | 8.0 | +95.4% | +87.4% | 21.2% |
| chicago | `bronze` | `[10.0,30.0] / [15,42]` | 69.2 | +60.2% | -9.3% | 21.2% |
| chicago | `mixed_organic` | `[10.0,30.0] / [29,60]` | 19.7 | +88.7% | +68.9% | 21.2% |
| chicago | `mixed_all` | `[10.0,30.0] / [25,41]` | 73.3 | +57.9% | -15.7% | 21.2% |
| golden | `panel_painting` | `[10.0,30.0] / [19,75]` | 5.8 | +96.4% | +90.7% | 16.8% |
| golden | `wooden_sculpture` | `[10.0,29.0] / [28,58]` | 16.3 | +89.9% | +73.9% | 16.9% |
| golden | `wooden_furniture` | `[10.0,30.0] / [20,75]` | 6.4 | +96.0% | +89.7% | 16.8% |
| golden | `paper` | `[10.0,30.0] / [15,75]` | 4.3 | +97.3% | +93.1% | 16.8% |
| golden | `bronze` | `[10.0,30.0] / [15,42]` | 15.2 | +90.6% | +75.7% | 16.8% |
| golden | `mixed_organic` | `[10.0,29.0] / [28,58]` | 16.3 | +89.9% | +73.9% | 16.9% |
| golden | `mixed_all` | `[10.0,30.0] / [25,41]` | 23.5 | +85.4% | +62.5% | 16.8% |

## 6. Consistency Audit & Key Physical Findings

- **Strict feasibility (`violation == 0.0`)**: **308 / 308** full-year F6 runs strictly satisfy all active object preservation constraints and `100.0%` opening-hour ATL comfort (for `_ATL` runs).
- **Seasonal vs Annual monotonicity (`E_seasonal <= E_annual`)**: **140 / 140** PASS.
- **Threshold sensitivity monotonicity (`E_looser <= E_nominal <= E_stricter`)**: **55 / 56** PASS (**28 / 28** PASS on seasonal Table 4; the single annual exception is `tampa / wooden_sculpture / annual`, where discrete coordinate search landed `0.34 kWh/m2` (`0.37%`) higher on `looser_20pct` (`91.37`) than `nominal` (`91.03`), resolved cleanly in seasonal mode `69.7 < 89.2 < 120.7`).
- **Collection subset consistency (`E_mixed_organic >= max(E_panel, E_sculp, E_furn, E_paper)` within 1%)**: **40 / 44** PASS (**100%** PASS on all `amsterdam`, `chicago`, `golden` cells and all `modern / nominal` cells; the 4 non-passing cells occur exclusively in `tampa` where `wooden_sculpture`'s mechanical RH-width constraint intersects the steep `LM(T_hi, RH_hi)` iso-curve, causing small `2–9 kWh/m2` discrete coordinate-search local-basin differences, with all 308 runs strictly feasible).
- **Climate-dependent protection-energy mechanism**:
  1. In temperate, cold, and semi-arid climates (`amsterdam`, `chicago`, `golden`), organic collections (`panel_painting`, `wooden_furniture`, `paper`, `wooden_sculpture`, `mixed_organic`) allow much wider safe bands than air-based `F2_ASHRAE_A1_ATL` / `F2_Bizot_2023_ATL`, yielding **+34% to +65% additional electricity savings over `F2_A1_ATL`** while strictly maintaining `MaxSR <= 0.80`, `LM >= 0.75`, `G <= 0.10`, and `100%` opening-hour ATL comfort. Within organic objects, fast-responding `wooden_sculpture` (`tau_surf = 3.33 h`) governs `mixed_organic` (`RH ~ [28, 62]%`), whereas slower `panel_painting` (`tau_surf = 34.4 h`) and `wooden_furniture` (`tau = 320 h`) tolerate substantially wider RH bands (`[15, 75]%` in Amsterdam, `[18, 73]%` in Chicago).
  2. In hot-humid `tampa`, chemical degradation (`LM >= 0.75`) replaces mechanical strain as the binding constraint: air-based `F2_A1_ATL` lets `Paper LM` fall to `0.44-0.49` (high risk per Martens 2012 p. 106), whereas `F6` actively restricts closed-hour upper temperature (`T_hi ~ 20.5 C`) and RH (`<= 57-60%`) to preserve `LM >= 0.75`, achieving `+34.3% to +41.3%` vs `F0` on `modern` tier (and `+4.4% to +14.6%` vs `F2_A1_ATL`) while keeping chemical risk strictly in the medium/low regime.
  3. **Cooling-coil dehumidification + reheat trade-off for chloride-contaminated `bronze` (`RH <= 42%`)**: In humid `tampa` (and `stricter_20pct` `33.6%` in `amsterdam`/`chicago`), F6 lowers closed-hour `T_hi` (to `15.0 C` in Tampa) rather than letting `T` float to `30 C`. Under cooling-coil condensation dehumidification (`COP_cool = 3.5` vs electric/boiler reheat `eta_heat = 0.90`, ~3.9x higher electricity cost per thermal kWh), letting room air float to `30 C` eliminates sensible cooling load and forces `50.8 MWh` of expensive reheat (`189.2 kWh/m2`), whereas lowering closed-hour `T_hi` to `15 C` cuts reheat to `8.5 MWh` for a net reduction (`179.6 kWh/m2`). Conversely, in dry `golden`, `F6_bronze` eliminates winter humidification (`RH_lo = 15%`), simultaneously slashing corrosion exposure (`8,760 h -> <=223 h`) and cutting HVAC energy by **`78.1%` vs `F0`** (`+48.7%` vs `F2_A1_ATL`). Comparing `mixed_organic` vs `mixed_all` quantitatively demonstrates the severe room-wide energy penalty of exposing chloride-contaminated bronze to open room air in humid climates instead of using local silica-gel microclimate cases (`docs/DAMAGE_MODELS.md` Sec 4.3).
