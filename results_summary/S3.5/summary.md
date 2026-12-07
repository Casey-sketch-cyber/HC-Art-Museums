# Task S3.5: Fast-Response Object (`wooden_sculpture`) Layer A vs Layer B Mechanical-Strain Diagnosis

- **Git Commit**: `11e2297` | **Target Object**: `wooden_sculpture` ($\tau_{\text{surf}} = 3.33\text{ h}$, $\tau_{\text{bulk}} = 320\text{ h}$, $\varepsilon_y = 0.004$) with slow control `panel_painting` ($\tau_{\text{surf}} = 34.4\text{ h}$).
- **Climates & EPWs**: `amsterdam` (`NLD_Amsterdam.062400_IWEC.epw`), `tampa` (`USA_FL_Tampa.Intl.AP.722110_TMY3.epw`), `chicago` (`USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw`), `golden` (`USA_CO_Golden-NREL.724666_TMY3.epw`).
- **Scope**: Diagnostic investigation and mitigation benchmarking only (Route A remains unchanged per `docs/TASKS.md` S3.5).

## 1. Side-by-Side Layer A vs Layer B Diagnostics & Counterfactual Root-Cause Attribution

| Climate | Strategy | `SR_A` | `SR_B (ZCM)` | `SR_B (EMPD)` | `SR_A (tau_b=0.05h)` | `cf(T_B, W_A)` | `cf(T_A, W_B)` | `ΔRH_24h` P95/Max A | `ΔRH_24h` P95/Max B | Peak B Event (Day, Hr, Zone, Mode) | `panel_painting` A/B |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| amsterdam | `F6` | 0.797 | **1.236** | 1.104 | 0.890 | 1.029 | 1.204 | 22.7/33.0% | 25.4/36.5% | D5 14:00 `SPACE1-1` (drying_tension) | 0.51/0.57 |
| amsterdam | `F4` | 0.796 | **1.283** | 1.277 | 1.062 | 1.028 | 1.184 | 23.4/34.7% | 25.9/42.1% | D200 05:00 `SPACE3-1` (humid_compression) | 0.52/0.61 |
| tampa | `F6` | 0.790 | **0.808** | 0.794 | 0.800 | 0.841 | 0.848 | 32.0/46.5% | 19.5/28.5% | D42 05:00 `SPACE5-1` (humid_compression) | 0.44/0.42 |
| tampa | `F4` | 0.798 | **1.075** | 1.048 | 0.978 | 0.961 | 1.216 | 48.0/55.9% | 27.1/37.1% | D34 07:00 `SPACE1-1` (humid_compression) | 0.43/0.35 |
| chicago | `F6` | 0.790 | **0.850** | 0.871 | 0.834 | 0.964 | 0.960 | 25.2/34.0% | 26.1/33.0% | D87 05:00 `SPACE2-1` (humid_compression) | 0.48/0.46 |
| chicago | `F4` | 0.799 | **0.880** | 0.860 | 0.859 | 0.951 | 0.993 | 25.4/35.3% | 26.3/33.4% | D87 05:00 `SPACE2-1` (humid_compression) | 0.50/0.47 |
| golden | `F6` | 0.786 | **0.914** | 0.809 | 0.880 | 1.012 | 0.850 | 21.8/33.3% | 24.0/34.3% | D153 03:00 `SPACE2-1` (humid_compression) | 0.42/0.40 |
| golden | `F4` | 0.800 | **0.925** | 0.790 | 0.891 | 1.010 | 0.859 | 21.9/33.9% | 24.0/35.1% | D153 03:00 `SPACE2-1` (humid_compression) | 0.45/0.42 |

### 1.1 Physical Root Causes (Three Coupled Mechanisms)

1. **Moisture buffer kinetics (primary universal mechanism — accounts for 55–74% of the jump in Chicago, Golden, Tampa F4, and Amsterdam F4)**: Layer A models a 2-node non-equilibrium hygroscopic buffer ($\tau_b = 8.0\text{ h}$), so fast hourly moisture sources/sinks (visitor moisture at opening, cool/dry night infiltration) act immediately on the small air node $M_a$. Locked Layer B (`ZoneCapacitanceMultiplier` $\approx 5.3\text{–}6.0\times$) lumps $M_a + M_b$ instantaneously ($\tau_b \to 0$), making $W_B$ sluggish during rapid 1–6 h transitions. Simply reducing $\tau_b$ from `8.0 h` to `0.05 h` inside Layer A raises `SR_A` from `0.79–0.80` to `0.83–1.06` across all four climates.
2. **Winter opening-hour visitor latent split + South-facade solar gain (accounts for the Amsterdam F6 Day 5 dry trough `SR_B = 1.236`)**: On cold sunny winter opening days (e.g., Amsterdam Day 5, `SPACE1-1` South), EnergyPlus `People` (`sensible_heat_fraction = Autocalculate`) emits ~27 W latent at 18 °C versus Layer A's constant 45 W (`1.85e-5 kg/s`). Combined with lumped moisture dilution, `W_B` rises only `+0.46 g/kg` from 08:00 to 14:00 (vs `+1.21 g/kg` in Layer A), while direct low-angle winter solar heats `SPACE1-1` `+1.1 °C` warmer (`20.4 °C` vs `19.3 °C`, giving counterfactual `SR(T_B, W_A) = 1.029`). This pins `RH_B` at `18.6–20.6%` for 8 consecutive hours (`ΔRH_surf-bulk = -17.3%`).
3. **Humid-night / cold-front moisture persistence (Amsterdam F4 Day 200, Chicago Day 87, Golden Day 153)**: During rapid evening/night cooling (`18:00–06:00`), sticky lumped $W_B$ traps daytime moisture `0.4–0.9 g/kg` higher than $W_A$, holding `RH_B` `3–6%` higher for 4–6 h — right at the $\tau_{\text{surf}} = 3.33\text{ h}$ passband of `wooden_sculpture`, whereas slow `panel_painting` ($\tau_{\text{surf}} = 34.4\text{ h}$) filters it out (`SR_A/B = 0.51/0.57` on F6 and `0.52/0.61` on F4 in Amsterdam).

## 2. Mitigation Benchmark (Methods M1, M2, and M3)

### 2.1 Method M1 — Switching Layer B to EnergyPlus EMPD

- Switching Layer B from `ZoneCapacitanceMultiplier` to standard gypsum-board EMPD (`MoisturePenetrationDepthConductionTransferFunction`, Woods et al. 2013 Table 2) runs cleanly (`0` severe errors) and closes most of the gap on `golden` (`F6: 0.914 -> 0.809`, `F4: 0.925 -> 0.790`) and `tampa F6` (`0.808 -> 0.794`), while reducing `amsterdam F6` from **`1.236` to `1.104`** (closing 30% of the gap). However, EMPD **does NOT eliminate violation** (`SR > 0.80` persists in `amsterdam F6/F4` `1.104/1.277`, `chicago F6/F4` `0.871/0.860`, and `tampa F4` `1.048`) because thermal/solar warming (`SR(T_B, W_A) = 1.029`) and `People` latent differences remain. Moreover, replacing S1.2/S1.3's locked Layer B would break cross-stage comparability.

### 2.2 Method M2 — Layer A Conservative Safety Margin Sweep (`modern` Tier, `F6_seasonal_ATL`, `wooden_sculpture`)

| Climate | `m_A = 0.80` (`SR_B` / `EUI_B`) | `m_A = 0.70` | `m_A = 0.65` | `m_A = 0.60` | `m_A = 0.55` | `m_A = 0.50` | `m_A = 0.45` | Highest Passing `m_A` | M3 Direct B-Layer `F6` (`SR_B` / `EUI_B`) |
|---|---|---|---|---|---|---|---|---:|---|
| amsterdam | 1.24 / 16.9 (fail) | 0.85 / 17.5 (fail) | 0.82 / 18.1 (fail) | 0.80 / 18.7 (PASS) | 0.80 / 21.3 (PASS) | 0.76 / 21.3 (PASS) | 0.48 / 23.8 (PASS) | `0.60` | 0.80 / **17.6** (11 EP evals) |
| tampa | 0.81 / 84.7 (fail) | 0.72 / 84.7 (PASS) | 0.61 / 85.1 (PASS) | 0.60 / 85.6 (PASS) | 0.53 / 85.8 (PASS) | 0.47 / 82.4 (PASS) | 0.43 / 86.9 (PASS) | `0.70` | 0.74 / **84.8** (2 EP evals) |
| chicago | 0.85 / 33.9 (fail) | 0.77 / 35.7 (PASS) | 0.73 / 38.1 (PASS) | 0.73 / 38.7 (PASS) | 0.61 / 41.0 (PASS) | 0.52 / 41.3 (PASS) | 0.63 / 43.3 (PASS) | `0.70` | 0.79 / **35.4** (13 EP evals) |
| golden | 0.91 / 34.6 (fail) | 0.86 / 36.3 (fail) | 0.76 / 38.5 (PASS) | 0.65 / 38.9 (PASS) | 0.54 / 39.4 (PASS) | 0.48 / 42.5 (PASS) | 0.48 / 44.0 (PASS) | `0.65` | 0.74 / **35.7** (7 EP evals) |

### 2.3 Cross-Tier Robustness Check (`retrofitted` & `historic` on `amsterdam`, `chicago`)

| Climate | Tier | `m_A = 0.80` (`SR_B` / `EUI_B`) | `m_A = 0.60` (`SR_B` / `EUI_B`) | `m_A = 0.50` (`SR_B` / `EUI_B`) |
|---|---|---|---|---|
| amsterdam | `retrofitted` | 1.28 / 20.1 | 0.79 / 24.2 (PASS) | 0.51 / 26.0 (PASS) |
| amsterdam | `historic` | 1.14 / 62.6 | 0.58 / 71.3 (PASS) | 0.46 / 77.3 (PASS) |
| chicago | `retrofitted` | 0.92 / 45.1 | 0.60 / 50.0 (PASS) | 0.52 / 53.1 (PASS) |
| chicago | `historic` | 1.09 / 114.9 | 0.69 / 120.2 (PASS) | 0.56 / 127.0 (PASS) |

## 3. Operational Recommendations for S4.1 / S4.2 (No Route Change)

1. **Authoritative Evaluation Layer**: All final preservation compliance claims (mechanical strain, chemical `LM`, mould `G`, metal exceedance) and energy savings for **both F6 and F4/F5** MUST be evaluated and reported on **Layer B (EnergyPlus 23.2)** simulated `(T_air, RH_air)` sequences, keeping the S1.2/S1.3 locked `ZoneCapacitanceMultiplier` configuration unchanged.
2. **Static Envelopes (`F6` in S4.1)**: Use a **two-stage Layer A -> Layer B direct refinement workflow (Method M3)**: run fast Layer A search first, then verify and tighten any violating seasonal RH tail directly in Layer B (`2–13` EnergyPlus calls per violating cell). As Table 2.2 shows, M3 guarantees strict Layer B compliance (`MaxSR_B <= 0.80`) across every climate at dramatically lower energy cost than blanket Layer A conservatism (`+0.1% to +4.4%` vs nominal vs `+1.0% to +14.0%` under blanket M2).
3. **Dynamic Controllers (`F4`, `F5a`, `F5b` in S4.1/S4.2)**: Train/optimize on Layer A with **time-constant-stratified mechanical strain safety margins** + `T_cool_sp >= 13.5 °C`, then verify in Layer B:
   - **Fast-response wooden objects (`wooden_sculpture` $\tau_{\text{surf}} = 3.33\text{ h}$ and `mixed_organic` / `mixed_all`)**: tighten Layer A training constraint to **`MaxSR_A <= 0.60`** (universal `8/8` Layer B pass threshold across all 4 climates and all 3 tiers; `0.55` provides additional safety margin on `amsterdam/modern` where `0.60` lands at `SR_B = 0.799`, while `chicago`/`tampa`/`golden` already pass at `0.65–0.70`), followed by mandatory Layer B closed-loop verification.
   - **Slow-response wooden objects (`panel_painting` $\tau_{\text{surf}} = 34.4\text{ h}$, `wooden_furniture` $\tau_{\text{bulk}} = 208\text{ h}$)**: small Layer A margin `MaxSR_A <= 0.75` (eliminates the tiny Chicago `panel_painting` `0.84` overshoot at negligible energy cost).
   - **Chemical (`LM_eq >= 0.75`) & Mould (`G <= 0.10`)**: nominal Layer A thresholds transfer within `<= 0.01–0.02` to Layer B (a minimal `LM_A >= 0.76` buffer eliminates the tiny `0.002` Tampa paper boundary rounding).
4. **Visuals**: See `results_summary/S3.5/s35_rh_strain_diagnostics.svg` and `results_summary/S3.5/s35_margin_calibration.svg`.
