# Paper story and outline: Museum Conservation–Energy Frontier (iScience)

> Built strictly per `https://github.com/Casey-sketch-cyber/paperwrite` (`skills/research-paper-story-writing/SKILL.md` and `templates/PAPER_STORY_TEMPLATE.md`) and `AGENTS.md` Rule 9. All quantitative evidence is traced to versioned `results_summary/` files and commit hashes in §8 and `docs/CLAIMS.md`.

**Evidence rule.** Every claim and number maps directly to `results_summary/` and `configs/` in §8 and `docs/CLAIMS.md`. No fabricated numbers, no unverified citations, no legacy `experiments_archive/` results, and zero forbidden claims (`PLAN_ISCIENCE.md` Sec. 10).

---

## 1. The story in five sentences

1. **Context and stakes:** Museums spend substantial HVAC electricity holding gallery air near fixed setpoints (`21 °C`, `50% RH`) to protect hygroscopic heritage collections, while decarbonization targets and climate warming are pushing institutions toward wider air-based guidelines such as ASHRAE classes and the 2023 Bizot Green Protocol.
2. **Gap, and why current approaches cannot close it:** Prescribing control constraints on room air rather than on artifact-level degradation causes two opposite failures—underusing the natural low-pass moisture inertia of buffered artifacts in temperate, cold, and dry climates while allowing chemical lifetime (`LM`) to fall into the high-risk regime (`< 0.75`) in hot-humid climates—and under fixed air envelopes, sophisticated dynamic setpoint shaping adds little or no energy savings over simple deadband floating.
3. **Our approach and its key idea:** We shift the constraint from room air to the artifact itself by coupling a differentiable five-zone hygrothermal building model (closed-loop verified in EnergyPlus 23.2 with cooling-coil dehumidification reheat) to four continuous object-damage models (chemical lifetime multiplier, Sedlbauer mould germination, hygroscopic wood strain, and chloride-contaminated bronze exposure) across six climates, three building envelope tiers, seven collection profiles, real utility tariffs and hourly grid carbon, two HVAC system topologies, and 2050 CMIP6 projections.
4. **Main finding, comparator, magnitude, and trade-offs that change the answer:** Relative to fixed `21 °C / 50% RH`, damage-derived static seasonal envelopes cut modern-building HVAC electricity by `82%–87%` in temperate, cold, and semi-arid climates (`57%–71%` relative to ASHRAE A1) with full organic preservation compliance, whereas in hot-humid climates where chemical aging (`LM >= 0.75`) binds, local-optimum dynamic control (`F4`) saves a further `7.9%–19.5%` on modern shells (`2.3%–19.5%` across 18 hot-humid envelope–collection pairs) and causal differentiable predictive control (`F5a`) captures `59.0%` of that gain on average (`73%–78%` in subtropical Tampa and Guangzhou, `25.6%` in equatorial Singapore; `30/30` original-year and `20/20` cross-year zero-violation, vs `-5.2%` for model-free safe RL `F5b`); crucially, however, dynamic gains over static envelopes hold only for variable-airflow or dedicated-dehumidification systems—on constant-volume single-speed DX `CoolReheat` hardware, dynamic replay reverses savings (`-18%` to `-52%`), static bands already save `42%–49%` on buffered panel paintings, and unbuffered paper requires a pre-specified `17 °C` closed-hour heating floor to prevent overnight overcooling mould (`39%–55%` savings restored across original and new weather years).
5. **Implication / new understanding:** Museum climate control is not a single universal optimization problem; the conservation–energy frontier splits sharply by climate, collection buffering, and HVAC architecture, telling curators and engineers exactly when a static damage-derived deadband suffices and when predictive object-aware control delivers genuine energy, peak-demand, and carbon-flexibility gains.

**New understanding (core message):** Controlling for artifact damage rather than room air reveals a climate–material–HVAC regime split: static damage-derived envelopes capture nearly all safe savings in cool, temperate, and dry climates and on constant-volume DX units, whereas predictive dynamic control unlocks substantial additional energy and grid-flexibility savings specifically when chemical degradation binds in hot-humid climates served by variable-airflow or dedicated dehumidification.

---

## 2. Key content map

| Key content | This paper |
|---|---|
| Task / question | Quantify the safe conservation–energy frontier of art museums across climates, building envelopes, collection types, and HVAC architectures, and determine which control strategies capture it. |
| Target quantity | Annual site HVAC electricity (`kWh/m²`, EnergyPlus 23.2 Layer B with coil dehumidification reheat), utility electricity bills, peak demand (`W/m²`), hourly grid CO2e emissions, and four quantitative object-damage metrics alongside visitor thermal comfort (`ATL = 100%`). |
| Surface failure of current approaches | Air-based standards (ASHRAE AA/A1/A2/B, Bizot 2023) either waste large energy in cool/dry climates or violate chemical aging thresholds (`LM = 0.36–0.62 < 0.75`) in hot-humid climates; rate-limited dynamic air-setpoint control barely beats deadband floating; existing damage functions are used mainly offline; and constant-volume DX systems can suffer severe reheat reversals or overnight paper mould under wide deadbands. |
| Root cause | Room air is the wrong state variable: hygroscopic artifacts filter sub-diurnal RH fluctuations with material-specific time constants (`3.3 h` to `320 h`), chemical aging integrates temperature and humidity nonlinearly over the year, and dehumidification reheat depends strongly on HVAC air-handling topology. |
| Our solution | A two-layer modeling and control framework: (i) a differentiable five-zone hygrothermal ROM with NORDTEST moisture buffering and smooth continuous damage operators for envelope inversion (`F6`), foresight trajectory optimization (`F4`), and causal differentiable predictive control (`F5a`), paired with (ii) closed-loop EnergyPlus 23.2 verification with coil-reheat post-processing (`IdealLoads + reheat.py`) and native constant-volume DX (`CoolReheat`) evaluation, plus validation of object models on 249 real museum traces. |
| Why it works | Differentiating through coupled heat–moisture–object dynamics exploits thermal/hygroscopic storage and Arrhenius temporal allocation of chemical lifetime when `LM` binds, while closed-loop EnergyPlus verification exposes and bounds surrogate-to-physics gaps (`ZCM` kinetics, reheat kink, and constant-volume DX overcooling). |
| Extra contributions | (1) Empirical fluctuation-attenuation audit across 249 traces from four public museum datasets; (2) real-tariff and real hourly grid-carbon load-flexibility study exposing TOU-vs-carbon misalignment; (3) six-climate cross-year TMYx robustness audit uncovering winter dry-cold-front risk and Guangzhou `30%` RH floor fix; (4) single-parameter `17 °C` closed-hour heating floor rule for paper on constant-volume DX units; (5) 2050 CMIP6 `SSP2-4.5`/`SSP5-8.5` frontier shift across all six cities. |
| Evidence | §8 and `docs/CLAIMS.md`. |

---

## 3. Title, Summary/Abstract, Highlights

- **Title options (all <= 145 characters including spaces, no internal codes):**
  1. *Controlling for the object, not the air: damage-aware climate control and the museum conservation–energy frontier* (113 chars) — **Selected**: concise, memorable, Cell Press declarative cadence, matches `PLAN_ISCIENCE.md`, avoids overclaiming universal dynamic gains.
  2. *Object-aware climate control defines the conservation–energy frontier of museums across climates and HVAC architectures* (119 chars)
  3. *Damage-aware climate control reveals climate- and hardware-dependent energy frontiers for museum conservation* (108 chars)
- **Keywords:** Preventive conservation; Museum HVAC; Hygroscopic buffering; Differentiable predictive control; EnergyPlus; Conservation–energy frontier; Load flexibility; Climate adaptation
- **Summary structure (single paragraph, <= 150 words, plain English, zero citations, zero internal codes):**
  - Context (1 sentence): Museums spend substantial electricity holding gallery air near `21 °C` and `50% RH`, yet air-based guidelines ignore artifact-specific degradation physics.
  - Gap (1 sentence): Relaxed air standards underuse hygroscopic buffering in cool-to-dry climates while allowing excessive chemical aging in hot-humid zones, and dynamic shaping within air bands adds little over deadband floating.
  - Approach (1 sentence): Here we couple a differentiable five-zone building model and EnergyPlus 23.2 verification with four continuous damage models across six climates, three envelopes, real tariffs, two HVAC architectures, and 2050 warming.
  - Main findings + trade-offs (2–3 sentences): Damage-derived static bands cut modern HVAC electricity by `82%–87%` in temperate-to-dry climates, whereas hot-humid dynamic control saves an extra `8%–20%` (`59%` captured causally by differentiable predictive control, vs none by model-free safe RL) on variable-airflow/dedicated-dehumidification systems. On constant-volume DX units, dynamic gains vanish and unbuffered paper needs a `17 °C` night heating floor (`39%–55%` safe savings).
  - Implication (1 sentence): Matching static or predictive object-aware control to climate, collection buffering, and HVAC hardware defines an actionable museum decarbonization frontier.
- **Which result would make the title or Summary too broad?**
  - Claiming dynamic control works across all climates (false: temperate/cold/semi-arid `panel_painting`/`paper` gain `0%` over static bands; fast-wood gains fail `5/6` climates across years).
  - Claiming dynamic control works on all HVAC hardware (false: reverses `-18%` to `-52%` on constant-volume single-speed DX `CoolReheat`).
  - Claiming `LM >= 0.75` means "zero risk" or "guaranteed safety" (false: Martens moderate-risk lower bound).
  - Claiming public datasets calibrated our building (false: they test object-response and damage models on real traces).
- **Highlights (iScience: 3–4 bullets, each <= 85 characters including spaces, zero abbreviations — synced verbatim with `paper/iscience/highlights.txt`):**
  1. `Damage-derived static bands cut cool-to-dry museum climate energy by 82% to 87%` (79 chars)
  2. `Dynamic control adds 8% to 20% savings in hot-humid climates with variable airflow` (82 chars)
  3. `Causal differentiable control captures 59% of dynamic gains across weather years` (80 chars)
  4. `A 17 C closed-hour heating floor stops paper mould on constant-volume cooling units` (83 chars)

---

## 4. Section outline (iScience Final File Checklist Order)

Follows `docs/ISCIENCE_REQUIREMENTS.md` (`ISCIFFC.pdf`, checked 2026-11-12) and Cell Press STAR Methods guide:

1. **Title & Author block** (<= 145 chars; Lead Contact footnote placeholder; no AI listed as author).
2. **Summary** (single paragraph, <= 150 words, plain English, zero citations, zero internal codes).
3. **Introduction** (5 paragraphs):
   - P1: Museum energy burden and why fixed `21 °C / 50% RH` is being questioned under decarbonization and climate change.
   - P2: How current air-based standards (ASHRAE Ch. 24 via CCI, EN 15757 historical-climate 30-day moving average 7th–93rd percentile, Bizot 2023) and air-based dynamic setpoint algorithms (Kramer 2015–2025 / DYSECO) work, their surface failure, and the root cause (constraining air instead of artifact damage).
   - P3: Closest prior work and precise remaining gap: offline damage tools (Michalski, Martens 2012, HERIe, Bratasz), single-site multi-objective schedules (Schito 2018, 2020), museum management/humidity DRL (Bi et al. 2025 DT+AI architecture; Guo et al. 2023 distributed humidifier DRL), outdoor/passive climate risk maps (Coelho 2020, Frasca 2024, Grau-Bové 2025), and mature building DPC/safe-RL methods (Drgoňa 2021–2024, Stooke 2020) explicitly adopted as tools rather than algorithmic claims.
   - P4: Our framework (Figure 1 conceptual overview): coupling a differentiable five-zone hygrothermal building surrogate with four smooth continuous damage models and authoritative closed-loop EnergyPlus 23.2 verification (coil dehumidification reheat + native constant-volume DX check) across 6 climates × 3 envelope tiers × 7 collection profiles, real tariffs/grid carbon, and 2050 projections.
   - P5: Concise preview of the main quantitative findings and regime boundaries (without repeating the Summary verbatim; max one headline number per item).
4. **Results** (7 claim-headed subsections, ordered by narrative logic rather than execution sequence):
   - **R1 (RQ1):** *Deadband floating captures air-envelope savings while air standards fail chemical preservation in hot-humid climates* (S3.1 + S4.5 Table 6.2/6.4; Kramer 2017 Amsterdam validation; audited ASHRAE compliance `78%–99%`; hot-humid `F2`/`F3` `LM = 0.36–0.62 < 0.75`).
   - **R2 (Real Museum Traces, S2.4):** *Artifact moisture inertia filters diurnal fluctuations across four real museums but transmits seasonal drift* (D1–D4, 249 traces, ~1.79M trace-hours; diurnal vs seasonal penetration; dual-initialization screening removing D3 `S12` & D4 `234132342d58` panel transients; D2 integer-RH `std_ratio`; D4 Xiaomi sensor caveat; explicitly not building calibration).
   - **R3 (Damage-Derived Static Envelopes, S3.2/S4.1/S4.4/S4.5):** *Damage-derived static envelopes cut energy by 82%–87% in cool-to-dry climates and expose preservation costs in hot-humid zones* (6 climates × 3 tiers × 7 profiles; `LM >= 0.75` moderate-risk boundary & `LM >= 0.90` sensitivity; fast-response wood vs slow panel/furniture; whole-room bronze penalty vs microclimate cases; 6-climate cross-year TMYx `11/24` exceedance & Guangzhou `30%` RH floor dry-cold-front remedy).
   - **R4 (Dynamic Object Control & Causal DPC vs Safe RL, S3.3/S4.1/S4.2/S4.2b/S4.5):** *Dynamic control adds 8%–20% savings in hot-humid modern buildings, and causal differentiable control captures 59% across years* (18 hot-humid combos `F4_B_selected` `+2.3%–19.5%`, `15/18 >= 5%`; Arrhenius temporal allocation + `13.5 °C` cooling floor; `F5a` `59.0%` [strict `58.9%`, `F4_B_selected` denom `56.4%`] vs `F5b` PPO-Lagrangian `-5.2%`; equatorial Singapore `25.6%` reported honestly; `no-DOY` ablation & `20/20` zero-retrain TMYx compliance; fast-wood `5/6` cross-year TMYx failure & asymmetric M3 selection).
   - **R5 (Load Flexibility, S4.3):** *Object-constrained dynamic control shifts up to 48% of on-peak load while exposing tariff-versus-carbon misalignment* (Tampa TECO GST/GSDT, OGE 2023 TEC hourly CO2e, Guangdong DRC [2021] No. 331; explicit note on S4.3 IdealLoads no-reheat basis & weather-carbon year offset; demand-charge penalty under energy-only F4 reversed by demand-aware objective; overnight TOU shift vs midday solar valley).
   - **R6 (Robustness, Envelope Mechanisms, Surrogate-Physics Gap & 2050 Shift, S4.4/S4.5/S4.6):** *Main conclusions persist under parameter uncertainty and 2050 warming, while airtightness drives envelope amplification and reheat divergence mandates EnergyPlus authority* (S4.4 parameter robustness; infiltration vs U+SHGC decomposition anchored at `0.22 ACH`; Gate G3 strict failure `4/18 <= 5 pp` on `F4_A_replay`, `reheat.py` 6/6 self-consistency `<= 0.28 kWh/m²`, `singapore/historic` reheat-kink diagnostic; concise 2050 CMIP6 `SSP2-4.5`/`SSP5-8.5` frontier shift with full 6-city tables in SI).
   - **R7 (HVAC Architecture Boundary & Actionable DX Rule, S4.5b/S4.5c):** *Dynamic gains reverse on constant-volume DX units, where a 17 °C night heating floor restores safe static savings for unbuffered paper* (Native EnergyPlus `CoolReheat` single-speed DX + downstream steam humidifier; `panel_painting` `F6_M3` `+42.3%–48.7%` vs `F0`, `F4 <= +0.18%`, `F5a` `alpha*=0`; hourly reheat breakdown; unbuffered `paper` overnight overcooling mould `1.23–3.83` vs buffered `panel_painting` `tau_surf = 34.4 h`; pre-specified shared `17 °C` closed-hour heating floor restores `3/3` orig + `3/3` TMYx feasibility at `39.0%–54.6%` / `39.8%–53.8%` savings and `6/6` zero-violation on `panel_painting`, outperforming Guangzhou `F4_s41` by `+23.9%`).
5. **Discussion:**
   - Operational decision matrix by climate × collection × HVAC system.
   - Implications for ASHRAE Chapter 24, EN 15757, and Bizot 2023 guidelines.
   - Practical path for future-climate adaptation (recalibrating envelopes on hardware-matched HVAC models vs deploying adaptive feedback).
   - Positioning against closest prior literature without overclaiming.
6. **Resource Availability** (Lead Contact; Materials Availability; Data and Code Availability with 3 mandatory parts including verbatim iScience third sentence).
7. **Limitations of the Study** (6 structured paragraphs covering all `PLAN_ISCIENCE.md` Sec. 8 items plus all S1–S4.6 caveats from PR #10–#30).
8. **Acknowledgments**, **Author Contributions**, **Declaration of Interests**, **Declaration of generative AI and AI-assisted technologies in the manuscript preparation process**.
9. **Main Figure Titles and Legends** (Figures 1–7 + Graphical Abstract specification note).
10. **Main Tables** (Tables 1–4).
11. **STAR Methods** (Key Resources Table placed first per Cell Press guide; Method Details with unnumbered <= 45-char subheadings and no citations in headings; Quantification and Statistical Analysis; omitting Experimental Model and Additional Resources).
12. **Supplemental Information Titles and Legends** (referencing companion `paper/iscience/supplement.tex`).
13. **References** (`paper/iscience/references.bib`).

### Supporting evidence and reproducibility

| Reader question | Evidence or task | Destination and pointer | What was actually checked? |
|---|---|---|---|
| What supports the main conclusion? | 6-climate × 3-tier Layer B with reheat, 18 hot-humid `F4_B_selected`, 30+20 `F5a` runs, S4.3 flexibility, S4.5b/c native CV DX, S2.4 real traces | Main text (`paper/iscience/main.tex`, Figures 1–7, Tables 1–4) | Every number checked against `results_summary/` JSONs and `docs/CLAIMS.md` |
| Which additional tests resolve reviewer doubts? | `F5b` PPO-Lagrangian full results, full 2050 6-city CMIP6 tables, S1.3 27-case validation, S3.5 fast-wood kinetics, S4.1 6×3×7 matrix, S4.4 full tornado & cross-year margin table, S4.5b/c sweeps | Supplemental Information (`paper/iscience/supplement.tex`, Tables S1–S7, Figures S1–S6) | All supplemental tables mapped to source JSONs in `docs/CLAIMS.md` |
| How can the analysis be rerun? | Open Python package `src/museum_v2/`, experiment runners `scripts/v2/`, `configs/`, `tests/` (`131 passed` `.venv`, `137 passed` PyTorch container) | Code repository + `STAR Methods` | Verified unit tests, exact commit SHAs, weather SHA-256 hashes |
| Which files are needed to recompute tables? | `results_summary/**/*.json`, `configs/*.yaml`, `configs/cmip6_2050_anomalies.json`, public EPWs & D1–D4 fetch scripts | Data archive + `docs/CLAIMS.md` | Automated verification script confirms JSON-to-manuscript match |

---

## 5. Figures and tables

### Main Figures (7 figures; production files supplied as separate vector PDF/TIFF at submission per iScience checklist; repository SVGs verified)

| Figure | Claim or comparison | Source SVG(s) & rationale | Units, uncertainty, precision & design notes |
|---|---|---|---|
| **Figure 1** | Concept & empirical basis: real-museum diurnal vs seasonal RH attenuation and four-mechanism damage profile across D1–D4 (249 traces) | `results_summary/S2.4/rh_fluctuation_attenuation.svg` + `damage_risk_summary.svg` (2-panel composite) | `%RH` swings, penetration ratios, dimensionless `LM`, strain ratio (`1.0 = yield`), dual-init screened |
| **Figure 2** | Cross-climate conservation–energy frontier across 6 climates (`modern`, Layer B with reheat) comparing `F0`, `F2_A1`, `F2_Bizot`, `F3_A1`, `F6_M3`, `F4_B_selected`, `F5a` | `results_summary/S4.1/s41_cross_climate_frontier.svg` (updated in submission graphics to reheat-inclusive Layer B from `results_summary/S4.5/g3_results.json`) | `kWh/m²/y`, infeasible air baselines (`LM < 0.75`) visually flagged, 0-baseline grouped bars |
| **Figure 3** | Hot-humid dynamic savings across 3 climates × 3 building tiers (`F4_B_selected` vs `F6_M3`) and causal `F5a` vs `F5b` F4-capture (Gate G2 + cross-year TMYx) | `results_summary/S4.5/s45_f4_convergence_18combos.svg` + `s45_g2_rejudge_f5a_final.svg` | `%` saving and `%` F4 capture with 5-seed `95%` t-CIs (`ddof=1`), `50%` Gate G2 reference line, GZ `rh>=30%` primary |
| **Figure 4** | Load flexibility under real TOU/demand tariffs (`TECO GST/GSDT`, `Guangdong 331`) and hourly grid carbon (`OGE 2023 TEC`): diurnal shifting and tariff-vs-carbon trade-off | `results_summary/S4.3/s43_tampa_diurnal_load_shifting.svg` + `s43_cost_carbon_peak_comparison.svg` | `W/m²`, `$/m²`, `kWh_eq/m²`, `kg CO2e/m²`, `kg/MWh`, 5-seed `95%` CIs; IdealLoads no-reheat basis stated in caption |
| **Figure 5** | Envelope mechanism (`infiltration` vs `U+SHGC`), 6-climate cross-year `F6_M3` robustness, and parameter sensitivity | `results_summary/S4.4/s44_infiltration_vs_uvalue_mechanism.svg` + `s44_f6_cross_year_robustness.svg` + `s44_parameter_sensitivity_tornado.svg` | `pp` shift anchored at `0.22 ACH`, `viol_B`, `%` saving across `τ`, `±20%` thresholds, buffer, internal loads |
| **Figure 6** | Gate G3 surrogate-vs-EnergyPlus consistency (`A_rh` vs `B_rh`) and 2050 CMIP6 (`SSP2-4.5`/`SSP5-8.5`) frontier shift | `results_summary/S4.5/s45_g3_layer_ab_consistency.svg` + `results_summary/S4.6/s46_frontier_shift_2050.svg` | `pp` gap with `±5 pp` G3 band; `kWh/m²/y` shifts across all 6 cities |
| **Figure 7** | Native constant-volume DX (`CoolReheat`) homotopy reversal (`F4`/`F5a` vs `F6_M3`) and `10–18 °C` closed-hour heating floor sweep restoring unbuffered paper feasibility | `results_summary/S4.5b/s45b_homotopy_curves.svg` + `results_summary/S4.5c/s45c_heating_floor_curves.svg` | `kWh/m²/y`, `Mould` (`0.10` limit), `LM` (`0.75` limit), `α ∈ [0,1]`, `T_floor = 17 °C` shared rule marked |

### Main Tables (4 tables in `main.tex`)

| Table | Content | Authoritative Source |
|---|---|---|
| **Table 1** | Six-climate `modern`-tier strategy stack (`F0`, `F2_A1`, `F2_Bizot`, `F3_A1`, `F6_M3`, `F4_B_selected`, `F5a`) with EnergyPlus Layer B reheat-inclusive EUI, coil-reheat share, savings vs `F0`, and Layer B damage compliance (`LM`, `MaxSR`, `Mould`) | `results_summary/S4.5/g3_results.json` (`390590a`) |
| **Table 2** | Hot-humid dynamic control across 18 climate × tier × collection combos (`F6_M3`, `F4_A_replay`, `F4_B_selected`) and Gate G2 causal controller performance (`F5a` orig & zero-retrain TMYx with `95%` CIs, plus `F5b` summary) | `results_summary/S4.5/g3_results.json` (`390590a`) |
| **Table 3** | Real-tariff and hourly grid-carbon flexibility in Tampa (`TECO GST`, `TECO GSDT`, `OGE 2023 TEC`) and Guangzhou (`Guangdong DRC 331`) | `results_summary/S4.3/flexibility_results.json` (`a1cb232`) |
| **Table 4** | Native constant-volume DX (`CoolReheat`) evaluation: `panel_painting` homotopy selection (`S4.5b`) and `paper` `17 °C` closed-hour heating floor across original and TMYx years (`S4.5c`) | `results_summary/S4.5b/s45b_coolreheat_results.json` (`a3f5d99`), `results_summary/S4.5c/s45c_heating_floor_results.json` (`4fb4e4f`) |

---

## 6. Terminology (use exactly)

| Concept | Use (consistent in prose, figures, tables) | Never |
|---|---|---|
| Primary physics metric | EnergyPlus 23.2 Layer B electricity with coil dehumidification reheat (`Layer B with reheat`) | IdealLoads energy without stating reheat basis |
| Surrogate model | Layer A differentiable reduced-order model (`Layer A ROM`) | Mock environment; calibrated physical museum |
| Fixed setpoint baseline (`F0`) | Fixed reference (`21 °C / 50% RH`, `F0`) | "Golden standard" without scare quotes; equal-comfort comparator in Singapore |
| Static air setpoints (`F1`) | Optimal static setpoints (`F1`) | Unoptimized constant setpoint |
| Air-envelope floating (`F2`) | Air-envelope deadband floating (`F2`: ASHRAE AA/A1/A2/B, Bizot 2023) | "Strictly satisfies ASHRAE" (use "audited ASHRAE compliance rate") |
| Kramer 2017 baseline (`F3`) | Dynamic air-setpoint algorithm (`F3`, Kramer 2017) | "EN 15757 rate limit" |
| Damage-derived static band (`F6`) | Damage-derived static seasonal envelope (`F6`, refined in Layer B as `F6_M3`) | "Optimal global static envelope" |
| Foresight dynamic benchmark (`F4`) | Foresight local-optimum dynamic benchmark (`F4_B_selected` for achievable Layer B savings; `F4_A_replay` for Layer A→B consistency) | "Global optimum"; mixing `F4_A_replay` and `F4_B_selected` |
| Causal differentiable controller (`F5a`) | Causal differentiable predictive control (`F5a`, `DPC`, without calendar day-of-year features) | "Hard-constrained controller" |
| Model-free safe RL (`F5b`) | Model-free Lagrangian PPO (`F5b`, `PPO-Lagrangian`) | Claiming safe RL is our main selling point |
| Panel painting surface response | Surface moisture response time constant `τ_surf = 34.4 h` (`t_95 = 4.3 d`, `t_95 = 3τ`, Martens 2012 Table 5.1) | `16 h` (corrected S4.5b typo); conflating `t_95` with `τ` |
| Chemical threshold | Moderate-risk lower bound `LM >= 0.75` (Martens 2012) | "Zero chemical risk"; "guaranteed safe" |
| Assumed operational tolerances | Study-defined operational tolerances (`G <= 0.10` mould; `<= 5%` annual hours `> 42% RH` bronze) | Attributing `0.10` or `5%` to a published standard |
| EN 15757 | Historical-climate 30-day centered moving average with 7th–93rd percentile target band | "EN 15757 rate limit" |
| Constant-volume DX rule | Pre-specified shared closed-hour heating floor `17 °C` (selected strictly on original EPWs) | Upgrading rule post-hoc to `18 °C` (Tampa `18 °C` not TMYx-tested) |
| Vapor-pressure ratio (`10 °C` vs `18 °C`) | Approximately `0.6x` (`1.23` vs `2.06 kPa`) | "Nearly half" |
| Claim discipline | "We quantify / show / demonstrate"; "compliant within tolerance (`viol_B <= 1e-3`)" | "First", "novel", "unprecedented", "hard constraint", "guarantee safety" |

---

## 7. Claims to avoid or bound (consolidating `PLAN_ISCIENCE.md` Sec. 10 & PR #10–#30)

- **Never use forbidden phrases:** no "first" / "首次", no "hard constraint" / "硬约束", no "guarantee safety" / "保证安全", no "EN 15757 rate limit", no legacy `experiments_archive/` numbers, no unverified references (`ravajiri2026dpc` IEEE DOI omitted).
- **Bound dynamic control scope twice:** (i) climatically to hot-humid climates where chemical lifetime (`LM >= 0.75`) binds (`panel_painting` and `paper`; temperate/cold/semi-arid `panel_painting`/`paper` gain `0.00%` via `F6_M3_anchor`; fast-wood `F4_sym_M3` gains fail `5/6` climates on cross-year TMYx); and (ii) mechanically to variable-airflow or dedicated-dehumidification systems (reverses on constant-volume single-speed DX `CoolReheat` without hardware-specific re-optimization).
- **Do not over-claim `F5a` in equatorial Singapore:** report `25.6%` mean capture (`21.6%` panel, `29.7%` paper) honestly as below the `50%` Gate G2 threshold, alongside `73.2%` Tampa, `78.1%` Guangzhou (`rh>=30%`), and `59.0%` 6-case grand mean (disclosing post-hoc two-tier early stopping vs `58.9%` pre-specified strict selector).
- **Do not call public datasets building calibration:** D1–D4 test object-response and damage functions on real microclimates; exclude D3 `S12` and D4 `234132342d58` panel paintings (initial-condition transients) from exceedance claims; qualify D4 Xiaomi Mijia sensor precision and short-window D3/D4 furniture reference means.
- **Do not claim "80%–100% airtightness" (withdrawn in PR #26):** report exact S4.4 Layer B single-factor shifts (`ΔInfil -6.3 to -9.5 pp`, `ΔU+SHGC -4.2 to +0.5 pp`, Tampa positive residual `+4.0 to +8.6 pp`) anchored at `0.22 ACH`, and cite only sensitivity differences exceeding `~0.5 pp` solver noise.
- **Do not over-interpret 2050 fast-wood SSP2-4.5 vs SSP5-8.5 differences:** discrete band-search noise drives non-monotonicity; report S4.6 `1995–2014` baseline offset, `F4` candidate pool difference, Guangzhou `panel_painting` `F5a` thin margin (`LM_mean = 0.754`, seed `1004` slightly violating), and IdealLoads-calibrated 2050 bands adding `+2.5–33.5 kWh/m²` reheat on native CV DX.
- **Do not claim S4.3/S4.4 used reheat post-processing:** explicitly state S4.3 and S4.4 used EnergyPlus IdealLoads electricity without reheat post-processing (noting `F6/F4/F5a` coil reheat is only `1.2%–2.1%` in Tampa/Guangzhou `modern`, whereas air baselines omit `21–29 kWh/m²` reheat), and note the Tampa TMY3 weather vs 2023 OGE carbon year offset.
- **Describe Singapore S4.5c non-monotonicity honestly:** state exact component changes (`DX -13.19`, `PrimHeat -3.19`, `Reheat +15.40 kWh/m²` from `10 °C` to `18 °C`) and frame thermal-mass pre-subcooling avoidance as a plausible hypothesis, not an audited hourly mechanism.
- **Frame whole-room bronze results accurately:** bronze's `15%–25%` penalty above `F0` in Tampa reflects whole-room dehumidification to `<= 42% RH` rather than practical local silica-gel microclimate display cases.

---

## 8. Evidence map (summary; full per-number audit in `docs/CLAIMS.md`)

| Claim | Prespecified or post hoc | Sample, comparison, and result | Source and location | Qualification needed |
|---|---|---|---|---|
| Air-envelope floating (`F2`) captures air-standard savings; `F3` adds <=2.6% and usually costs more | Prespecified (RQ1, S3.1/S4.5) | 48 S3.1 cells (`F3` uses `+0.5%–21.7%` more in 44/48); 6 Layer B `modern` climates (`F3_A1 > F2_A1` in 6/6) | `results_summary/S3.1/baseline_results.json` (`5a327a9`); `results_summary/S4.5/g3_results.json` (`390590a`) | Audited ASHRAE compliance is `78%–99%`; no-comfort `F2_B` kept supplementary |
| Air standards (`F2`/`F3`) fail chemical preservation in hot-humid climates | Prespecified (S4.5) | `9/9` hot-humid `modern` combos (`LM_B = 0.362–0.622 < 0.75`) | `results_summary/S4.5/g3_results.json` (`390590a`) | `F0` passes `LM` (`0.87–0.91`) but fails comfort (`0%–23%` ATL) |
| Real museum artifacts filter diurnal RH (`3%–37%` slow/panel) but pass seasonal drift (`90%–96%` STD) | Prespecified (S2.4); dual-init check added in PR #11 | 249 traces across D1–D4 (~1.79M trace-hours); D3 `S12` & D4 `234132342d58` panel removed as transients | `results_summary/S2.4/real_traces_summary.json` (`2512957`) | Not building calibration; D4 consumer Xiaomi precision; D3/D4 short furniture ref |
| Damage-derived `F6_M3` saves `82%–87%` vs `F0` in cool-to-dry climates and `20%–41%` in hot-humid climates | Prespecified (S3.2/S4.1/S4.5) | 6 `modern` climates, Layer B with reheat (`panel`/`paper`: `82.4%–87.1%` Ams/Chi/Gol; `20.0%–40.5%` SG/GZ/Tam) | `results_summary/S4.5/g3_results.json` (`390590a`); `results_summary/S4.1/matrix_results.json` (`2687825`) | `LM >= 0.75` is moderate-risk lower bound; bronze whole-room penalty reflects no display case |
| Static `F6_M3` calibrated on old weather fails `11/24` on recent TMYx; `30%` RH floor fixes Guangzhou | Post-hoc robustness check (PR #24/#26) | 6 same-WMO TMYx files (`11/24` exceed); GZ `panel_painting` `rh_floor=30%` drops `viol_B` `0.220 -> 0.000` at `~0%` old-year cost | `results_summary/S4.4/sensitivity_results.json` (`57598b3`); `results_summary/S4.5/g3_results.json` (`390590a`) | Margin tiers `M1..M6` chosen post-hoc and are path-dependent upper bounds |
| Hot-humid dynamic `F4_B_selected` saves `+2.3%–19.5%` over `F6_M3` (`15/18 >= 5%`; modern `+7.9%–19.5%`) | Prespecified (G1/S4.1/S4.5); B-layer candidate selection unified in PR #27 R3 | 18 hot-humid climate × tier × (`panel`/`paper`) combos, `18/18` `viol_B = 0`, `ATL = 100%`; `F4_A_replay` `-4.4%–19.5%` (`13/18 >= 5%`) | `results_summary/S4.5/g3_results.json` (`390590a`) | Scoped to VAV/dedicated dehumidification; local optimum; fast-wood fails `5/6` cross-year |
| Causal `F5a` (no-DOY) captures `59.0%` of `F4` (`30/30` orig, `20/20` cross-year zero-violation) vs `F5b` `-5.2%` | Gate G2 prespecified (`50%`); GZ `rh30` chosen for cross-year safety; two-tier early stop post-hoc | 6 hot-humid `modern` combos × 5 seeds (`73.2%` Tampa, `78.1%` GZ `rh30`, `25.6%` SG); strict selector `58.9%`; `F4_B_sel` denom `56.4%` | `results_summary/S4.5/g3_results.json` (`390590a`); `results_summary/S4.2/f5_results.json` (`c351402`) | Singapore `25.6% < 50%` honestly reported; legacy `rh15` stack gives `55.2%` (`0/5` GZ cross-year) |
| Load flexibility shifts `32%–48%` on-peak load; exposes demand-charge & tariff-vs-carbon trade-offs | Prespecified (S4.3) | Tampa `TECO GST/GSDT` + `OGE 2023 TEC`; Guangzhou `DRC 331` (`48/48` Layer B `viol_B = 0`) | `results_summary/S4.3/flexibility_results.json` (`a1cb232`) | IdealLoads no-reheat basis (`F6/F4/F5a` reheat `1–2%`); TMY3 weather vs 2023 carbon offset |
| Airtightness is the largest single driver of envelope amplification (`-6.3` to `-9.5 pp`) | Prespecified PR #22 mechanism test | Single-factor E+ Layer B `ACH` (`0.22 -> 1.00`) vs `U+SHGC` (`-4.2` to `+0.5 pp`) on Tampa & Guangzhou | `results_summary/S4.4/sensitivity_results.json` (`57598b3`) | Unseparated historic factors leave `+4.0` to `+8.6 pp` positive residual in Tampa |
| Gate G3 fails strictly (`4/18 <= 5 pp` on `F4_A_replay`); Layer B with reheat is authoritative | Prespecified Gate G3 (S4.5) | `reheat.py` matches Layer A within `<= 0.28 kWh/m²` (`6/6`), proving gap is Layer B vs A physics (`20,834` vs `4,300` reheat zh on `SG/historic`) | `results_summary/S4.5/g3_results.json` (`390590a`) | Optimizer exploits Layer A reheat kink on leaky shells |
| Constant-volume DX reverses dynamic gains (`-18%` to `-52%`); `17 °C` closed floor restores `paper` (`+39%–55%` vs `F0`) | Prespecified S4.5b/S4.5c (`α*` and `T_floor` selected strictly on orig EPWs) | 3 hot-humid climates × `panel`/`paper` on native E+ `CoolReheat`; `panel` `F4 <= +0.18%`, `F5a α*=0`; `paper` `17 °C` `3/3` orig + `3/3` TMYx + `6/6` `panel` zero-violation | `results_summary/S4.5b/s45b_coolreheat_results.json` (`a3f5d99`); `results_summary/S4.5c/s45c_heating_floor_results.json` (`4fb4e4f`) | Single-speed `SHR=0.66` DX; Tampa `18 °C` not TMYx-tested; GZ `17 °C` mould margin `0.054` |
| 2050 CMIP6 (`SSP2-4.5`/`SSP5-8.5`) breaks `16/24` frozen `F6_M3`; recalibration restores `24/24`; frozen `F5a` passes `29/30` | Prespecified bonus S4.6 (placed concisely in R6/Discussion + full tables in SI) | 6 cities × 2 pathways (`2040–2059` vs `1995–2014`), WBG CCKP `CMIP6-x0.25` + Belcher morphing; `F4_2050` retains `+5.3%–17.2%` | `results_summary/S4.6/s46_future_climate_results.json` (`fac83e5`) | `1995–2014` baseline offset; fast-wood search noise; IdealLoads 2050 bands add `+2.5–33.5 kWh/m²` reheat on CV DX |

**References.** All cited entries live in `paper/iscience/references.bib` (104 verified entries) and are logged with verification dates and methods in `paper/refcheck/verification_log.md`. No `[CITE: ...]` placeholders remain.

---

## 9. Open evidence tasks

- None for S5.3 (all experimental tasks S0.1–S4.6 are complete and merged).
- Post-S5.3 (for S5.4 and final submission packaging):
  1. Independent adversarial review (`S5.4`, `docs/SELF_REVIEW.md`) by a separate reviewer/session.
  2. Author fill-in of full author names, institutional affiliations, Lead Contact email, funding acknowledgments, and CRediT contributions before journal submission.
  3. Export separate 300-dpi publication PDF/TIFF figures (updating Figure 2 bars to reheat-inclusive Layer B from `g3_results.json`) and prepare the `1200 × 1200 px` 300-dpi Graphical Abstract without general generative-image tools (`docs/ISCIENCE_REQUIREMENTS.md`).

---

## 10. Delivery checks

- Authoritative manuscript source: `paper/iscience/main.tex` (with companion `paper/iscience/highlights.txt`, `paper/iscience/supplement.tex`, `paper/iscience/references.bib`, `paper/refcheck/verification_log.md`, `docs/PAPER_STORY.md`, `docs/CLAIMS.md`).
- Automated verification script checks: (a) Summary <= 150 words, Title <= 145 chars, Highlights 3–4 bullets <= 85 chars; (b) 100% of `\cite{...}` keys exist in `paper/iscience/references.bib` and `paper/refcheck/verification_log.md`; (c) zero forbidden strings from `PLAN_ISCIENCE.md` Sec. 10; (d) balanced LaTeX environments/braces and cross-references (`\ref`, `\label`); (e) prose readability metrics via `paperwrite/tools/readability_report.py` on clean Markdown prose export; (f) `pytest tests/` passes with zero regressions.
