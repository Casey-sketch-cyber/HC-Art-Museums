# Task S3.3: F4 Perfect-Foresight Augmented Lagrangian Benchmark Summary

- **Commit**: `4471226` | **Random perturbation seeds**: `[101, 102, 103]`.
- **Optimizer**: Batched PyTorch exact discrete adjoint (`_MuseumRolloutFn`) + Rockafellar-Wets Augmented Lagrangian + projected Adam (`104` full-year gradient steps across 2 smoothness-continuation stages: `beta=4/2500 -> 25/25000`), with every checkpoint and final metric audited on the **near-hard** ROM (`beta_t=200.0, beta_w=200000.0`).
- **Constraint audit (`tol = 1e-06`)**: Object damage (`LM >= 0.75`, `G <= 0.10`, `MaxSR <= 0.80`), strict setpoint outer box (`T_sp in [10, 30] C`, `RH_sp in [15, 75]%`) + realized air bounds (`T_air` within `+-0.50 C` on 100% of hours, `RH_air <= 75.5%` on 100% of hours, `< 14.5%` transient fraction `<= 0.5%`), opening-hour Kramer 90% ATL comfort (`>= 99.5%` within `+-0.25 C` & peak `<= 0.50 C`), and explicit per-zone HVAC capacity limits (`<= 100.01%`).
- **Acceptance checks**: All best F4 solutions strictly zero-violation: **True** (`20/20`); all feasible initializations never worsened: **True**.

## 1. Primary Matrix (Modern Tier, Opening-Hour ATL): F4 vs F0, F2, F3, and F6

| Climate | Object Profile | F0 EUI | Best Air (`F1-F3`) EUI | F6 Seas EUI | **F4 Best EUI** | F4 vs F0 | F4 vs Best Air | **F4 vs F6** | Best Start | Max Viol | Open ATL% | Binding Damage |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|
| amsterdam | `panel_painting` | 132.5 | 32.8 (`F2_Bizot_2023_ATL`) | 17.1 | **17.15** | +87.1% | +47.8% | **+0.00%** | `init_f6` | 0.0e+00 | 100.0% | LM=0.99, SR=0.58 |
| amsterdam | `wooden_sculpture` | 132.5 | 32.8 (`F2_Bizot_2023_ATL`) | 19.1 | **18.30** | +86.2% | +44.3% | **+4.38%** | `init_rand_1` | 0.0e+00 | 100.0% | LM=1.00, SR=0.80 |
| amsterdam | `paper` | 132.5 | 32.8 (`F2_Bizot_2023_ATL`) | 17.1 | **17.15** | +87.1% | +47.8% | **+0.00%** | `init_f6` | 0.0e+00 | 100.0% | PaperLM=0.96, G=0.001 |
| amsterdam | `mixed_organic` | 132.5 | 32.8 (`F2_Bizot_2023_ATL`) | 19.1 | **18.30** | +86.2% | +44.3% | **+4.38%** | `init_rand_1` | 0.0e+00 | 100.0% | PapLM=0.97, ScSR=0.80, FuSR=0.62 |
| tampa | `panel_painting` | 152.0 | 97.2 (`F2_Bizot_2023_ATL`) | 87.1 | **68.39** | +55.0% | +29.6% | **+21.50%** | `init_f6` | 0.0e+00 | 100.0% | LM=0.75, SR=0.51 |
| tampa | `wooden_sculpture` | 152.0 | 97.2 (`F2_Bizot_2023_ATL`) | 89.2 | **78.32** | +48.5% | +19.4% | **+12.18%** | `init_f6` | 0.0e+00 | 100.0% | LM=0.75, SR=0.80 |
| tampa | `paper` | 152.0 | 97.2 (`F2_Bizot_2023_ATL`) | 95.0 | **78.16** | +48.6% | +19.6% | **+17.76%** | `init_f6` | 0.0e+00 | 100.0% | PaperLM=0.75, G=0.000 |
| tampa | `mixed_organic` | 152.0 | 97.2 (`F2_Bizot_2023_ATL`) | 99.8 | **77.31** | +49.1% | +20.5% | **+22.55%** | `init_f6` | 0.0e+00 | 100.0% | PapLM=0.75, ScSR=0.79, FuSR=0.20 |
| chicago | `panel_painting` | 174.1 | 69.8 (`F2_Bizot_2023_ATL`) | 29.1 | **29.05** | +83.3% | +58.4% | **+0.00%** | `init_f6` | 0.0e+00 | 100.0% | LM=1.03, SR=0.79 |
| chicago | `wooden_sculpture` | 174.1 | 69.8 (`F2_Bizot_2023_ATL`) | 37.6 | **37.14** | +78.7% | +46.8% | **+1.32%** | `init_f6` | 0.0e+00 | 100.0% | LM=1.03, SR=0.80 |
| chicago | `paper` | 174.1 | 69.8 (`F2_Bizot_2023_ATL`) | 28.5 | **28.53** | +83.6% | +59.1% | **+0.00%** | `init_f6` | 0.0e+00 | 100.0% | PaperLM=0.93, G=0.042 |
| chicago | `mixed_organic` | 174.1 | 69.8 (`F2_Bizot_2023_ATL`) | 37.6 | **37.25** | +78.6% | +46.7% | **+1.01%** | `init_f6` | 0.0e+00 | 100.0% | PapLM=0.95, ScSR=0.80, FuSR=0.69 |
| golden | `panel_painting` | 161.1 | 63.7 (`F2_Bizot_2023_ATL`) | 24.0 | **23.98** | +85.1% | +62.4% | **+0.00%** | `init_f6` | 0.0e+00 | 100.0% | LM=1.58, SR=0.79 |
| golden | `wooden_sculpture` | 161.1 | 63.7 (`F2_Bizot_2023_ATL`) | 30.0 | **29.43** | +81.7% | +53.8% | **+1.96%** | `init_f6` | 0.0e+00 | 100.0% | LM=1.50, SR=0.80 |
| golden | `paper` | 161.1 | 63.7 (`F2_Bizot_2023_ATL`) | 23.7 | **23.71** | +85.3% | +62.8% | **+0.00%** | `init_f6` | 0.0e+00 | 100.0% | PaperLM=1.52, G=0.000 |
| golden | `mixed_organic` | 161.1 | 63.7 (`F2_Bizot_2023_ATL`) | 30.0 | **27.77** | +82.8% | +56.4% | **+7.51%** | `init_f6` | 0.0e+00 | 100.0% | PapLM=1.48, ScSR=0.80, FuSR=0.79 |

## 2. Multi-Start Comparison (5 Initializations per Case: F2, F6, 3 Random Perturbations)

Reports each start's final EUI `[kWh/m2]` (and gap relative to the best start `[%]`), plus whether the start began feasible (`init_viol <= 1e-6`).

| Climate | Profile | Basis | `init_f2` Final (Gap) | `init_f6` Final (Gap) | `rand_0` Final (Gap) | `rand_1` Final (Gap) | `rand_2` Final (Gap) | Feasible Spread |
|---|---|---|---:|---:|---:|---:|---:|---:|
| amsterdam | `panel_painting` | `ATL` | 17.16 (+0.06%) | 17.15 (+0.00%) | 17.16 (+0.09%) | 17.16 (+0.06%) | 17.17 (+0.13%) | 0.13% |
| amsterdam | `wooden_sculpture` | `ATL` | 18.40 (+0.55%) | 18.40 (+0.57%) | 18.32 (+0.12%) | 18.30 (+0.00%) | 18.32 (+0.10%) | 0.57% |
| amsterdam | `paper` | `ATL` | 17.16 (+0.06%) | 17.15 (+0.00%) | 17.16 (+0.09%) | 17.16 (+0.06%) | 17.17 (+0.13%) | 0.13% |
| amsterdam | `mixed_organic` | `ATL` | 18.40 (+0.55%) | 18.40 (+0.57%) | 18.32 (+0.12%) | 18.30 (+0.00%) | 18.32 (+0.10%) | 0.57% |
| tampa | `panel_painting` | `ATL` | 99.88 (+46.04%) | 68.39 (+0.00%) | 70.18 (+2.61%) | 71.25 (+4.18%) | 70.67 (+3.33%) | 46.04% |
| tampa | `wooden_sculpture` | `ATL` | 103.24 (+31.82%) [infeas] | 78.32 (+0.00%) | 89.87 (+14.74%) [infeas] | 90.18 (+15.15%) [infeas] | 93.08 (+18.84%) [infeas] | 0.00% |
| tampa | `paper` | `ATL` | 143.58 (+83.71%) [infeas] | 78.16 (+0.00%) | 79.64 (+1.90%) | 81.11 (+3.77%) | 80.52 (+3.03%) | 3.77% |
| tampa | `mixed_organic` | `ATL` | 140.07 (+81.18%) [infeas] | 77.31 (+0.00%) | 92.61 (+19.80%) [infeas] | 94.71 (+22.51%) [infeas] | 96.62 (+24.98%) [infeas] | 0.00% |
| chicago | `panel_painting` | `ATL` | 30.87 (+6.27%) | 29.05 (+0.00%) | 30.85 (+6.18%) | 30.96 (+6.57%) | 30.99 (+6.67%) | 6.67% |
| chicago | `wooden_sculpture` | `ATL` | 41.79 (+12.54%) | 37.14 (+0.00%) | 41.47 (+11.66%) [infeas] | 44.82 (+20.69%) [infeas] | 43.74 (+17.79%) [infeas] | 12.54% |
| chicago | `paper` | `ATL` | 30.67 (+7.50%) | 28.53 (+0.00%) | 30.98 (+8.60%) | 30.92 (+8.37%) | 30.84 (+8.08%) | 8.60% |
| chicago | `mixed_organic` | `ATL` | 39.38 (+5.70%) | 37.25 (+0.00%) | 41.01 (+10.09%) [infeas] | 40.76 (+9.40%) [infeas] | 41.34 (+10.98%) [infeas] | 5.70% |
| golden | `panel_painting` | `ATL` | 25.38 (+5.83%) | 23.98 (+0.00%) | 25.55 (+6.54%) | 25.68 (+7.09%) | 25.59 (+6.71%) | 7.09% |
| golden | `wooden_sculpture` | `ATL` | 30.74 (+4.46%) | 29.43 (+0.00%) | 28.32 (-3.77%) [infeas] | 29.56 (+0.45%) [infeas] | 29.79 (+1.23%) | 4.46% |
| golden | `paper` | `ATL` | 25.38 (+7.06%) | 23.71 (+0.00%) | 25.51 (+7.62%) | 25.74 (+8.56%) | 25.67 (+8.30%) | 8.56% |
| golden | `mixed_organic` | `ATL` | 30.84 (+11.09%) | 27.77 (+0.00%) | 28.29 (+1.89%) | 29.77 (+7.22%) [infeas] | 30.00 (+8.06%) | 11.09% |
| amsterdam | `wooden_sculpture` | `NoComf` | 8.21 (+113.97%) | 3.84 (+0.00%) | 2.84 (-26.04%) [infeas] | 4.25 (+10.73%) | 3.24 (-15.51%) [infeas] | 113.97% |
| amsterdam | `paper` | `NoComf` | 1.62 (+98.50%) | 0.82 (+0.00%) | 1.31 (+60.38%) | 1.80 (+120.42%) | 1.65 (+102.02%) | 120.42% |
| tampa | `wooden_sculpture` | `NoComf` | 104.38 (+49.24%) [infeas] | 69.94 (+0.00%) | 88.28 (+26.23%) | 90.76 (+29.77%) [infeas] | 90.26 (+29.06%) [infeas] | 26.23% |
| tampa | `paper` | `NoComf` | 109.87 (+45.22%) | 76.63 (+1.28%) | 77.16 (+1.98%) | 75.66 (+0.00%) | 77.49 (+2.42%) | 45.22% |

## 3. Supplementary No-Comfort Matrix (`amsterdam`, `tampa` x `wooden_sculpture`, `paper`)

| Climate | Object Profile | F0 EUI | F6 Ann (NoComf) EUI | **F4 Best EUI** | F4 vs F0 | **F4 vs F6** | Best Start | Max Viol | Open ATL% |
|---|---|---:|---:|---:|---:|---:|---|---:|---:|
| amsterdam | `wooden_sculpture` | 132.5 | 4.2 | **3.84** | +97.1% | **+8.50%** | `init_f6` | 0.0e+00 | 30.2% |
| amsterdam | `paper` | 132.5 | 0.8 | **0.82** | +99.4% | **+0.00%** | `init_f6` | 0.0e+00 | 30.2% |
| tampa | `wooden_sculpture` | 152.0 | 94.2 | **69.94** | +54.0% | **+25.77%** | `init_f6` | 0.0e+00 | 38.9% |
| tampa | `paper` | 152.0 | 89.8 | **75.66** | +50.2% | **+15.78%** | `init_rand_1` | 0.0e+00 | 35.5% |
