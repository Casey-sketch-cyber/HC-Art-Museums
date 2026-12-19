#!/usr/bin/env python3
"""Task S4.1: Full 6-Climate x 3-Tier Route A Matrix Scan, F4 Convergence, and Cross-Climate Frontier.

Implements ``docs/TASKS.md`` S4.1 (including all 2026-12-06 Route A & PR #21 requirements):
  * **6 official climates** spanning 3 continents & 6 Koppen zones, including **3 hot-humid / tropical**
    climates (``singapore`` Af, ``guangzhou`` Cwa, ``tampa`` Cfa) + 3 contrasting climates
    (``amsterdam`` Cfb, ``chicago`` Dfa, ``golden`` BSk), with full WMO/source/SHA256 registry.
  * **Stage 0 (PR #21 Pre-Matrix Audits)**:
      1. Layer A/B People latent-heat alignment check on ``amsterdam/modern/F6 wooden_sculpture``.
      2. Strict F6 threshold-tightening monotonicity check on ``tampa/modern/wooden_sculpture``.
  * **Stage 1 (Full 6 x 3 Matrix — Baselines F0-F3 + F6 across 7 Object Profiles + Layer B M3)**:
      - 18 climate x tier cells x 9 air baselines (F0, F1_seasonal A1/Bizot, F2 AA/A1/A2/B/Bizot, F3_A1)
        with Layer B EnergyPlus 23.2 verification of F0, F2_A1_ATL, F2_Bizot_2023_ATL, F3_A1 (72 EP runs).
      - 18 climate x tier cells x 7 object profiles = 126 ``F6_seasonal_ATL`` optimizations on Layer A,
        followed by Layer B EnergyPlus 23.2 M3 direct seasonal refinement on all 42 ``modern`` cells +
        30 ``historic/retrofitted`` cells so reported F6 frontiers are Layer B compliant.
  * **Stage 2 (Route A Converged F4 + Layer B Verification)**:
      - Enforces ``T_cool_sp >= 13.5 C`` (PR #20), S3.5 tiered Layer A margins (``MaxSR_A <= 0.60`` fast,
        ``<= 0.75`` slow, ``LM_A >= 0.76``), and adaptive convergence stopping (up to 244 full-year
        gradient steps, ``rel_tol = 0.2%``, ``patience = 2``).
      - Runs 24 ``modern`` cases (6 climates x 4 core organic profiles) + 12 hot-humid ``historic/retrofitted``
        cases (3 hot-humid climates x 2 tiers x ``panel_painting``/``paper``) = 36 converged F4 cases,
        saving hourly trajectories for S4.2/S4.5 and re-verifying EVERY F4 trajectory in Layer B EnergyPlus.
  * **Stage 3 (Report & 3 Publication-Grade Pure-Python SVG Figures)**:
      - ``results_summary/S4.1/matrix_results.json``
      - ``results_summary/S4.1/epw_registry.json``
      - ``results_summary/S4.1/summary.md``
      - ``results_summary/S4.1/s41_f4_convergence_curves.svg``
      - ``results_summary/S4.1/s41_cross_climate_frontier.svg``
      - ``results_summary/S4.1/s41_hot_humid_dynamic_gain_b.svg``
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import copy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.v2.diagnose_s35_strain_gap import compute_object_strain_series  # noqa: E402
from scripts.v2.run_f4_foresight import RAND_SEEDS, _reconstruct_f6_trajectory  # noqa: E402
from scripts.v2.run_g1_eplus_verify import _pct_saving, evaluate_eplus_trajectory_metrics  # noqa: E402
from src.museum_v2.controllers import (  # noqa: E402
    F4_COOL_MIN_C,
    F4_VIOLATION_TOL,
    OBJECT_PROFILES,
    SetpointTrajectory,
    build_calibrated_rom_config,
    build_f0_trajectory,
    build_f2_deadband_trajectory,
    evaluate_rollout,
    load_envelopes_config,
    make_damage_thresholds,
    make_random_perturbation_trajectory,
    make_s35_tiered_thresholds,
    optimize_f1_best_static,
    optimize_f4_multistart,
    optimize_f6_object_band,
    prepare_climate_forcing,
    run_kramer_2017_f3,
)
from src.museum_v2.controllers.best_static import SEASON_NAMES, _season_indices  # noqa: E402
from src.museum_v2.eplus import (  # noqa: E402
    CONTROLLED_ZONES,
    EnergyPlusResult,
    build_museum_epjson,
    find_energyplus_binary,
    run_energyplus_simulation,
)
from src.museum_v2.rom import MuseumROM, load_building_tier  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

S41_CLIMATES: tuple[str, ...] = ("singapore", "guangzhou", "tampa", "amsterdam", "chicago", "golden")
HOT_HUMID_CLIMATES: tuple[str, ...] = ("singapore", "guangzhou", "tampa")
TIERS: tuple[str, ...] = ("historic", "retrofitted", "modern")
F4_CORE_PROFILES: tuple[str, ...] = ("panel_painting", "wooden_sculpture", "paper", "mixed_organic")
F4_TIER_PROFILES: tuple[str, ...] = ("panel_painting", "paper")

S41_EPW_META: dict[str, dict[str, str]] = {
    "singapore": {
        "filename": "SGP_Singapore.486980_IWEC.epw",
        "koppen": "Af",
        "regime": "Tropical rainforest (equatorial hot-humid)",
        "dataset": "ASHRAE IWEC (EnergyPlus official WeatherData)",
        "wmo": "486980",
        "source_url": "https://energyplus-weather.s3.amazonaws.com/southwest_pacific_wmo_region_5/SGP/SGP_Singapore.486980_IWEC/SGP_Singapore.486980_IWEC.epw",
    },
    "guangzhou": {
        "filename": "CHN_Guangdong.Guangzhou.592870_CSWD.epw",
        "koppen": "Cwa",
        "regime": "Monsoon humid subtropical (hot-humid)",
        "dataset": "CSWD (China Standard Weather Data, EnergyPlus official WeatherData)",
        "wmo": "592870",
        "source_url": "https://energyplus-weather.s3.amazonaws.com/asia_wmo_region_2/CHN/CHN_Guangdong.Guangzhou.592870_CSWD/CHN_Guangdong.Guangzhou.592870_CSWD.epw",
    },
    "tampa": {
        "filename": "USA_FL_Tampa.Intl.AP.722110_TMY3.epw",
        "koppen": "Cfa",
        "regime": "Humid subtropical (hot-humid)",
        "dataset": "NSRDB TMY3 (EnergyPlus 23.2 bundled WeatherData)",
        "wmo": "722110",
        "source_url": "Bundled in EnergyPlus 23.2.0 WeatherData",
    },
    "amsterdam": {
        "filename": "NLD_Amsterdam.062400_IWEC.epw",
        "koppen": "Cfb",
        "regime": "Temperate oceanic",
        "dataset": "ASHRAE IWEC (EnergyPlus official WeatherData)",
        "wmo": "062400",
        "source_url": "https://energyplus-weather.s3.amazonaws.com/europe_wmo_region_6/NLD/NLD_Amsterdam.062400_IWEC/NLD_Amsterdam.062400_IWEC.epw",
    },
    "chicago": {
        "filename": "USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw",
        "koppen": "Dfa",
        "regime": "Cold continental",
        "dataset": "NSRDB TMY3 (EnergyPlus 23.2 bundled WeatherData)",
        "wmo": "725300",
        "source_url": "Bundled in EnergyPlus 23.2.0 WeatherData",
    },
    "golden": {
        "filename": "USA_CO_Golden-NREL.724666_TMY3.epw",
        "koppen": "BSk",
        "regime": "Semi-arid highland",
        "dataset": "NSRDB TMY3 (EnergyPlus 23.2 bundled WeatherData)",
        "wmo": "724666",
        "source_url": "Bundled in EnergyPlus 23.2.0 WeatherData",
    },
}


def discover_s41_epws(extra_dirs: list[str] | None = None) -> dict[str, Path]:
    """Locate all 6 official S4.1 EPW weather files."""
    search_dirs: list[Path] = []
    for d in extra_dirs or []:
        search_dirs.append(Path(d))
    search_dirs.extend(
        [
            Path("/mnt/e/lzt/weather"),
            REPO_ROOT / "weather",
            REPO_ROOT / "Eplus-env-museum-mz-res1" / "Eplus-env-sub_run1",
        ]
    )
    try:
        ep_bin, _ = find_energyplus_binary()
        search_dirs.append(ep_bin.parent / "WeatherData")
    except FileNotFoundError:
        pass

    found: dict[str, Path] = {}
    for clim, meta in S41_EPW_META.items():
        fname = meta["filename"]
        for d in search_dirs:
            cand = d / fname
            if cand.is_file():
                found[clim] = cand
                break
        if clim not in found:
            raise FileNotFoundError(f"S4.1 EPW '{fname}' for '{clim}' not found in {[str(x) for x in search_dirs]}")
    return found


def build_epw_registry(epw_paths: dict[str, Path]) -> dict[str, dict[str, Any]]:
    """Build SHA256, file size, header coordinates, and climate stats registry for all 6 EPWs."""
    reg: dict[str, dict[str, Any]] = {}
    for clim in S41_CLIMATES:
        p = epw_paths[clim]
        raw = p.read_bytes()
        epw = parse_epw(str(p))
        reg[clim] = {
            **S41_EPW_META[clim],
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size_bytes": len(raw),
            "city": epw.city,
            "latitude_deg": float(epw.latitude_deg),
            "longitude_deg": float(epw.longitude_deg),
            "elevation_m": float(epw.elevation_m),
            "t_out_mean_c": round(float(np.mean(epw.t_out_c)), 2),
            "t_out_min_c": round(float(np.min(epw.t_out_c)), 2),
            "t_out_max_c": round(float(np.max(epw.t_out_c)), 2),
            "rh_out_mean_pct": round(float(np.mean(epw.rh_out_percent)), 2),
        }
    return reg


def _traj_to_hmap(traj: SetpointTrajectory) -> dict[str, Any]:
    return {
        z: (
            traj.t_heat_sp_c[:, i],
            traj.t_cool_sp_c[:, i],
            traj.rh_hum_sp_percent[:, i],
            traj.rh_dehum_sp_percent[:, i],
        )
        for i, z in enumerate(CONTROLLED_ZONES)
    }


def _run_eplus_safe(
    epjson: dict[str, Any],
    epw_path: Path,
    tier: str,
) -> EnergyPlusResult:
    for attempt in range(2):
        try:
            res = run_energyplus_simulation(epjson, epw_path, tier=tier)
            unexpected = [s for s in res.severe_errors if "InitPurchasedAir" not in s]
            if unexpected:
                raise RuntimeError(f"Unexpected EnergyPlus severe errors: {unexpected}")
            return res
        except RuntimeError as exc:
            if attempt == 0 and "eplusout.csv was not created" in str(exc):
                continue
            raise
    raise RuntimeError("Unreachable")


def _eval_trajectory_layer_b(
    traj: SetpointTrajectory,
    tier: str,
    epw_path: Path,
    forcing: dict[str, Any],
    *,
    align_people_latent: bool = True,
) -> dict[str, Any]:
    epjson = build_museum_epjson(
        tier=tier,
        hourly_zone_setpoints=_traj_to_hmap(traj),
        align_people_latent=align_people_latent,
    )
    ep_res = _run_eplus_safe(epjson, epw_path, tier)
    tier_cfg = load_building_tier(tier)
    area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
    ev_b = evaluate_eplus_trajectory_metrics(
        ep_res,
        hvac_cfg=tier_cfg.hvac,
        total_area_m2=area,
        t_out_c=forcing["t_out_c"],
        start_day_of_week=forcing["start_day_of_week"],
        pressure_pa=float(forcing["pressure_pa"]),
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
    )
    ev_b["n_supply_floor_diagnostics"] = sum("InitPurchasedAir" in s for s in ep_res.severe_errors)
    return ev_b


# ---------------------------------------------------------------------------
# Stage 0: PR #21 pre-matrix audits (People alignment + F6 monotonicity)
# ---------------------------------------------------------------------------
def run_stage0_audits(epw_paths: dict[str, Path]) -> dict[str, Any]:
    """Run (1) Amsterdam F6 wooden_sculpture People alignment check and (2) Tampa F6 monotonicity check."""
    print("[S4.1 Stage 0] Running PR #21 pre-matrix audits (People alignment & F6 monotonicity)...", flush=True)
    gnd = epjson_ground_temperatures_hourly()

    # 1. People latent alignment on Amsterdam modern F6 wooden_sculpture (using exact S3.2 nominal band)
    epw_ams = parse_epw(str(epw_paths["amsterdam"]))
    f_ams = prepare_climate_forcing(epw_ams, ground_hourly=gnd)
    rom_ams = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=f_ams["pressure_pa"], near_hard_beta=True))

    s32_p = REPO_ROOT / "results_summary" / "S3.2" / "f6_results.json"
    s32_data = json.loads(s32_p.read_text(encoding="utf-8"))
    ams_band = next(
        r["seasonal"]["derived_band"]
        for r in s32_data["records"]
        if r["climate"] == "amsterdam"
        and r["tier"] == "modern"
        and r["object_profile"] == "wooden_sculpture"
        and r["sensitivity_mode"] == "nominal"
        and r["include_visitor_comfort"]
    )
    tr_ams = _reconstruct_f6_trajectory(
        ams_band, f_ams, object_profile="wooden_sculpture", seasonal=True, include_visitor_comfort=True
    )
    ev_ams_a = evaluate_rollout(rom_ams, f_ams, tr_ams)
    ev_ams_old = _eval_trajectory_layer_b(tr_ams, "modern", epw_paths["amsterdam"], f_ams, align_people_latent=False)
    ev_ams_new = _eval_trajectory_layer_b(tr_ams, "modern", epw_paths["amsterdam"], f_ams, align_people_latent=True)

    people_audit = {
        "case": "amsterdam/modern/F6_seasonal_ATL/wooden_sculpture",
        "sr_a": float(ev_ams_a["damage"]["wooden_sculpture"]["mech_max_strain_ratio_worst"]),
        "sr_b_before_align": float(ev_ams_old["damage_b"]["wooden_sculpture"]["mech_max_strain_ratio_worst"]),
        "sr_b_after_align": float(ev_ams_new["damage_b"]["wooden_sculpture"]["mech_max_strain_ratio_worst"]),
        "gap_reduction": float(
            ev_ams_old["damage_b"]["wooden_sculpture"]["mech_max_strain_ratio_worst"]
            - ev_ams_new["damage_b"]["wooden_sculpture"]["mech_max_strain_ratio_worst"]
        ),
        "eui_b_before_align": float(ev_ams_old["energy_b"]["eui_ideal_kwh_m2"]),
        "eui_b_after_align": float(ev_ams_new["energy_b"]["eui_ideal_kwh_m2"]),
    }
    print(
        f"  [People-Align] Amsterdam F6 wood_sculp: SR_A={people_audit['sr_a']:.3f} | "
        f"SR_B before={people_audit['sr_b_before_align']:.3f} -> after={people_audit['sr_b_after_align']:.3f} "
        f"(delta={-people_audit['gap_reduction']:+.3f}) | EUI_B={people_audit['eui_b_before_align']:.2f}->{people_audit['eui_b_after_align']:.2f}",
        flush=True,
    )

    # 2. F6 strict Layer A monotonicity audit on Tampa modern wooden_sculpture (0.50 -> 0.60 -> 0.65 -> 0.70 -> 0.80)
    epw_tpa = parse_epw(str(epw_paths["tampa"]))
    f_tpa = prepare_climate_forcing(epw_tpa, ground_hourly=gnd)
    rom_tpa = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=f_tpa["pressure_pa"], near_hard_beta=True))
    area = float(np.sum(rom_tpa.floor_areas_np))
    thr_base = make_damage_thresholds("nominal")

    mono_rows: list[dict[str, Any]] = []
    seed_bands: list[dict[str, Any]] = []
    for m in (0.50, 0.60, 0.65, 0.70, 0.80):
        thr_m = replace(thr_base, mech_strain_ratio_max=m)
        tr_m, rep_m = optimize_f6_object_band(
            rom_tpa,
            f_tpa,
            object_profile="wooden_sculpture",
            seasonal=True,
            include_visitor_comfort=True,
            thresholds=thr_m,
            t_coarse_step_c=2.0,
            rh_coarse_step_percent=5.0,
            t_fine_step_c=1.0,
            rh_fine_step_percent=2.0,
            extra_seed_bands=list(seed_bands),
        )
        seed_bands.append(rep_m.derived_band)
        ev_b_m = _eval_trajectory_layer_b(tr_m, "modern", epw_paths["tampa"], f_tpa, align_people_latent=True)
        mono_rows.append(
            {
                "sr_target_a": m,
                "eui_a_kwh_m2": float(rep_m.best_total_elec_kwh / area),
                "eui_b_kwh_m2": float(ev_b_m["energy_b"]["eui_ideal_kwh_m2"]),
                "sr_b": float(ev_b_m["damage_b"]["wooden_sculpture"]["mech_max_strain_ratio_worst"]),
            }
        )
    # Tighter threshold (lower m) must have EUI_A >= looser threshold (higher m)
    strictly_monotonic_a = all(
        mono_rows[i]["eui_a_kwh_m2"] >= mono_rows[i + 1]["eui_a_kwh_m2"] - 1e-6 for i in range(len(mono_rows) - 1)
    )
    print(
        "  [F6-Mono] Tampa modern wooden_sculpture EUI_A (0.50..0.80): "
        + ", ".join(f"{r['sr_target_a']:.2f}:{r['eui_a_kwh_m2']:.2f}(B={r['eui_b_kwh_m2']:.2f})" for r in mono_rows)
        + f" | monotonic_A={strictly_monotonic_a}",
        flush=True,
    )
    return {
        "people_alignment": people_audit,
        "f6_monotonicity": {
            "case": "tampa/modern/wooden_sculpture",
            "strictly_monotonic_layer_a": strictly_monotonic_a,
            "rows": mono_rows,
        },
    }


# ---------------------------------------------------------------------------
# Stage 1: 6 climates x 3 tiers baselines + F6 + Layer B M3 refinement
# ---------------------------------------------------------------------------
def _run_stage1_cell_baselines(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    climate, tier = job["climate"], job["tier"]
    epw_path = Path(job["epw_path"])
    epw = parse_epw(str(epw_path))
    forcing = prepare_climate_forcing(epw, ground_hourly=epjson_ground_temperatures_hourly())
    rom = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    env_cfg = load_envelopes_config()
    n_h = len(forcing["t_out_c"])

    trajs: dict[str, SetpointTrajectory] = {
        "F0": build_f0_trajectory(n_h),
        "F2_AA_ATL": build_f2_deadband_trajectory(rom, forcing, "ASHRAE_AA", include_visitor_comfort=True, envelopes_cfg=env_cfg),
        "F2_A1_ATL": build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True, envelopes_cfg=env_cfg),
        "F2_A2_ATL": build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A2", include_visitor_comfort=True, envelopes_cfg=env_cfg),
        "F2_B_ATL": build_f2_deadband_trajectory(rom, forcing, "ASHRAE_B", include_visitor_comfort=True, envelopes_cfg=env_cfg),
        "F2_Bizot_2023_ATL": build_f2_deadband_trajectory(rom, forcing, "Bizot_2023", include_visitor_comfort=True, envelopes_cfg=env_cfg),
        "F3_A1": run_kramer_2017_f3(rom, forcing, ashrae_class="ASHRAE_A1", envelopes_cfg=env_cfg).trajectory,
    }
    # F1 seasonal best static for A1 and Bizot_2023
    for env_name, tag in (("ASHRAE_A1", "F1_seasonal_A1_ATL"), ("Bizot_2023", "F1_seasonal_Bizot_2023_ATL")):
        tr_f1, _ = optimize_f1_best_static(
            rom,
            forcing,
            envelope_class=env_name,
            seasonal=True,
            include_visitor_comfort=True,
            envelopes_cfg=env_cfg,
        )
        trajs[tag] = tr_f1

    out: dict[str, Any] = {}
    b_targets = {"F0", "F2_A1_ATL", "F2_Bizot_2023_ATL", "F3_A1"}
    for name, tr in trajs.items():
        ev_a = evaluate_rollout(rom, forcing, tr, envelopes_cfg=env_cfg)
        rec: dict[str, Any] = {"layer_a": ev_a}
        if name in b_targets:
            rec["layer_b"] = _eval_trajectory_layer_b(tr, tier, epw_path, forcing, align_people_latent=True)
        out[name] = rec

    print(
        f"  [S4.1-Base] {climate:9s}/{tier:11s}: "
        f"B_F0={out['F0']['layer_b']['energy_b']['eui_ideal_kwh_m2']:5.1f} | "
        f"B_F2A1={out['F2_A1_ATL']['layer_b']['energy_b']['eui_ideal_kwh_m2']:5.1f} | "
        f"B_F2Bizot={out['F2_Bizot_2023_ATL']['layer_b']['energy_b']['eui_ideal_kwh_m2']:5.1f} | "
        f"B_F3A1={out['F3_A1']['layer_b']['energy_b']['eui_ideal_kwh_m2']:5.1f}",
        flush=True,
    )
    return f"{climate}__{tier}", out


def _refine_f6_m3_on_layer_b(
    band_init: dict[str, Any],
    *,
    climate: str,
    tier: str,
    profile: str,
    epw_path: Path,
    forcing: dict[str, Any],
    max_steps: int = 24,
) -> tuple[SetpointTrajectory, dict[str, Any], dict[str, Any], int]:
    """Method M3: Verify F6 on Layer B and tighten violating seasonal RH/T tail directly until B-compliant."""
    band = copy.deepcopy(band_init)
    s_idx_h = _season_indices(len(forcing["t_out_c"]))
    thr_nom = make_damage_thresholds("nominal")

    best_tr: SetpointTrajectory | None = None
    best_ev_b: dict[str, Any] | None = None
    best_band = copy.deepcopy(band)
    n_evals = 0

    for step in range(max_steps):
        tr = _reconstruct_f6_trajectory(
            band, forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
        )
        epjson = build_museum_epjson(tier=tier, hourly_zone_setpoints=_traj_to_hmap(tr), align_people_latent=True)
        eb = _run_eplus_safe(epjson, epw_path, tier)
        tier_cfg = load_building_tier(tier)
        area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
        ev_b = evaluate_eplus_trajectory_metrics(
            eb,
            hvac_cfg=tier_cfg.hvac,
            total_area_m2=area,
            t_out_c=forcing["t_out_c"],
            start_day_of_week=forcing["start_day_of_week"],
            pressure_pa=float(forcing["pressure_pa"]),
            rh_dehum_sp_percent=tr.rh_dehum_sp_percent,
        )
        ev_b["n_supply_floor_diagnostics"] = sum("InitPurchasedAir" in s for s in eb.severe_errors)
        n_evals += 1

        # Exact violation for this profile (including wooden_furniture/bronze/mixed_all)
        from src.museum_v2.controllers import check_object_damage_violation

        v_arr, _ = check_object_damage_violation(eb.t_air_c[None], eb.rh_air_percent[None], profile, thr_nom)
        viol = float(v_arr[0])
        ev_b["target_profile_violation_b"] = viol
        best_tr, best_ev_b, best_band = tr, ev_b, copy.deepcopy(band)
        if viol <= 1e-3:
            break

        # Diagnose which mechanism violated on Layer B
        dmg = ev_b["damage_b"]
        mech_viol = False
        worst_cat = None
        worst_sr = 0.0
        for cat in ("wooden_sculpture", "panel_painting", "wooden_furniture"):
            if profile == cat or (profile in ("mixed_organic", "mixed_all")):
                sr_val = float(dmg[cat]["mech_max_strain_ratio_worst"])
                if sr_val > thr_nom.mech_strain_ratio_max + 1e-3 and sr_val > worst_sr:
                    worst_sr = sr_val
                    worst_cat = cat
                    mech_viol = True

        changed = False
        if mech_viol and worst_cat is not None:
            st = compute_object_strain_series(eb.rh_air_percent, worst_cat)
            hb, zb = np.unravel_index(int(np.argmax(st["sr_series"])), st["sr_series"].shape)
            hb, zb = int(hb), int(zb)
            s_idx = int(s_idx_h[hb])
            sign = float(st["signed_sr"][hb, zb])
            delta = 3.0 if worst_sr > 0.95 else 2.0
            targets = {SEASON_NAMES[s_idx]}
            for off in (-240, 240):
                adj = int(s_idx_h[(hb + off) % len(s_idx_h)])
                if adj != s_idx:
                    targets.add(SEASON_NAMES[adj])
            for sname in sorted(targets):
                sd = band[sname]
                if sign < 0:
                    nlo = min(float(sd["rh_hi_percent"]) - 4.0, float(sd["rh_lo_percent"]) + delta)
                    if nlo > float(sd["rh_lo_percent"]) + 1e-6:
                        sd["rh_lo_percent"] = round(nlo, 1)
                        changed = True
                else:
                    nhi = max(float(sd["rh_lo_percent"]) + 4.0, float(sd["rh_hi_percent"]) - delta)
                    if nhi < float(sd["rh_hi_percent"]) - 1e-6:
                        sd["rh_hi_percent"] = round(nhi, 1)
                        changed = True
        else:
            # Chemical LM, mould, or bronze exceedance -> lower T_hi or RH_hi across seasons
            lm_bad = (
                (profile in ("paper", "mixed_organic", "mixed_all") and dmg["paper"]["lm_eq_worst"] < thr_nom.lm_min)
                or (profile in ("panel_painting", "wooden_sculpture", "wooden_furniture") and dmg[profile]["lm_eq_worst"] < thr_nom.lm_min)
            )
            bronze_bad = profile in ("bronze", "mixed_all") and dmg["bronze"]["frac_above_42_worst"] > thr_nom.bronze_exceed_frac_max
            for sname in SEASON_NAMES:
                sd = band[sname]
                if bronze_bad:
                    nhi = max(float(sd["rh_lo_percent"]) + 2.0, min(float(sd["rh_hi_percent"]) - 2.0, 42.0))
                    if nhi < float(sd["rh_hi_percent"]) - 1e-6:
                        sd["rh_hi_percent"] = round(nhi, 1)
                        changed = True
                elif lm_bad:
                    nth = max(float(sd["t_lo_c"]) + 1.0, max(F4_COOL_MIN_C, float(sd["t_hi_c"]) - 1.0))
                    if nth < float(sd["t_hi_c"]) - 1e-6:
                        sd["t_hi_c"] = round(nth, 1)
                        changed = True
                else:
                    nhi = max(float(sd["rh_lo_percent"]) + 4.0, float(sd["rh_hi_percent"]) - 2.0)
                    if nhi < float(sd["rh_hi_percent"]) - 1e-6:
                        sd["rh_hi_percent"] = round(nhi, 1)
                        changed = True
        if not changed:
            break

    assert best_tr is not None and best_ev_b is not None
    return best_tr, best_band, best_ev_b, n_evals


def _run_stage1_f6_cell(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    climate, tier, profile = job["climate"], job["tier"], job["profile"]
    epw_path = Path(job["epw_path"])
    do_layer_b = bool(job["do_layer_b"])

    epw = parse_epw(str(epw_path))
    forcing = prepare_climate_forcing(epw, ground_hourly=epjson_ground_temperatures_hourly())
    rom = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    env_cfg = load_envelopes_config()
    thr = make_damage_thresholds("nominal")

    tr_a, rep = optimize_f6_object_band(
        rom,
        forcing,
        object_profile=profile,
        seasonal=True,
        include_visitor_comfort=True,
        thresholds=thr,
        t_coarse_step_c=2.5,
        rh_coarse_step_percent=5.0,
        t_fine_step_c=1.0,
        rh_fine_step_percent=2.0,
    )
    ev_a = evaluate_rollout(rom, forcing, tr_a, envelopes_cfg=env_cfg)
    rec: dict[str, Any] = {
        "climate": climate,
        "tier": tier,
        "object_profile": profile,
        "derived_band_a": rep.derived_band,
        "feasible_a": rep.feasible,
        "layer_a": ev_a,
    }

    if do_layer_b:
        tr_b, band_b, ev_b, n_m3 = _refine_f6_m3_on_layer_b(
            rep.derived_band,
            climate=climate,
            tier=tier,
            profile=profile,
            epw_path=epw_path,
            forcing=forcing,
        )
        ev_a_after_m3 = evaluate_rollout(rom, forcing, tr_b, envelopes_cfg=env_cfg)
        rec["derived_band_m3"] = band_b
        rec["m3_eplus_evals"] = n_m3
        rec["layer_b_m3"] = ev_b
        rec["layer_a_after_m3"] = ev_a_after_m3
        print(
            f"  [S4.1-F6] {climate:9s}/{tier:11s}/{profile:16s}: "
            f"A={ev_a['energy']['eui_kwh_m2']:5.1f} | B_M3={ev_b['energy_b']['eui_ideal_kwh_m2']:5.1f} "
            f"(viol_B={ev_b['target_profile_violation_b']:.3f}, evals={n_m3})",
            flush=True,
        )
    else:
        print(
            f"  [S4.1-F6] {climate:9s}/{tier:11s}/{profile:16s}: A={ev_a['energy']['eui_kwh_m2']:5.1f} (A-only)",
            flush=True,
        )
    return f"{climate}__{tier}__{profile}", rec


# ---------------------------------------------------------------------------
# Stage 2: Converged Route A F4 + Layer B Verification
# ---------------------------------------------------------------------------
def _run_stage2_f4_case(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    climate, tier, profile = job["climate"], job["tier"], job["profile"]
    epw_path = Path(job["epw_path"])
    f6_band = job["f6_band"]
    traj_dir = Path(job["traj_dir"])

    epw = parse_epw(str(epw_path))
    forcing = prepare_climate_forcing(epw, ground_hourly=epjson_ground_temperatures_hourly())
    rom = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    env_cfg = load_envelopes_config()
    thr_s35 = make_s35_tiered_thresholds(profile, "nominal", for_dynamic=True)
    thr_nom = make_damage_thresholds("nominal")

    tr_f2 = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True, envelopes_cfg=env_cfg)
    tr_f6_m3 = _reconstruct_f6_trajectory(
        f6_band, forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
    )
    # Ensure F4's static F6 seed is Layer-A feasible under thr_s35 (critical when thr_s35 tightens fast-wood MaxSR)
    from src.museum_v2.controllers import audit_f4_constraints_exact

    _, v_f6_arr, _ = audit_f4_constraints_exact(
        rom,
        forcing,
        tr_f6_m3.t_heat_sp_c[None],
        tr_f6_m3.t_cool_sp_c[None],
        tr_f6_m3.rh_hum_sp_percent[None],
        tr_f6_m3.rh_dehum_sp_percent[None],
        object_profile=profile,
        thresholds=thr_s35,
        include_visitor_comfort=True,
        t_cool_min_c=F4_COOL_MIN_C,
    )
    if float(v_f6_arr[0]) > F4_VIOLATION_TOL:
        tr_f6, _ = optimize_f6_object_band(
            rom,
            forcing,
            object_profile=profile,
            seasonal=True,
            include_visitor_comfort=True,
            thresholds=thr_s35,
            t_coarse_step_c=2.5,
            rh_coarse_step_percent=5.0,
            t_fine_step_c=1.0,
            rh_fine_step_percent=2.0,
        )
    else:
        tr_f6 = tr_f6_m3
    tr_mid = SetpointTrajectory(
        name="mid_f2_f6",
        strategy="F4_init",
        envelope_class=f"object_{profile}",
        t_heat_sp_c=0.5 * (tr_f2.t_heat_sp_c + tr_f6.t_heat_sp_c),
        t_cool_sp_c=0.5 * (tr_f2.t_cool_sp_c + tr_f6.t_cool_sp_c),
        rh_hum_sp_percent=0.5 * (tr_f2.rh_hum_sp_percent + tr_f6.rh_hum_sp_percent),
        rh_dehum_sp_percent=0.5 * (tr_f2.rh_dehum_sp_percent + tr_f6.rh_dehum_sp_percent),
        metadata={},
    )
    is_fast = profile in ("wooden_sculpture", "mixed_organic", "mixed_all")
    rh_amps = (2.5, 3.0, 4.0) if is_fast else (5.0, 6.0, 8.0)
    starts = [
        ("init_f2", None, tr_f2),
        ("init_f6", None, tr_f6),
        ("init_rand_0", RAND_SEEDS[0], make_random_perturbation_trajectory(tr_f6, forcing, seed=RAND_SEEDS[0], name="r0", t_amp_c=2.0, rh_amp_percent=rh_amps[0], include_visitor_comfort=True)),
        ("init_rand_1", RAND_SEEDS[1], make_random_perturbation_trajectory(tr_mid, forcing, seed=RAND_SEEDS[1], name="r1", t_amp_c=2.5, rh_amp_percent=rh_amps[1], include_visitor_comfort=True)),
        ("init_rand_2", RAND_SEEDS[2], make_random_perturbation_trajectory(tr_f6, forcing, seed=RAND_SEEDS[2], name="r2", t_amp_c=3.0, rh_amp_percent=rh_amps[2], include_visitor_comfort=True)),
    ]

    rep = optimize_f4_multistart(
        rom,
        forcing,
        starts,
        object_profile=profile,
        include_visitor_comfort=True,
        thresholds=thr_s35,
        t_cool_min_c=F4_COOL_MIN_C,
        n_outer_stage1=int(job["n_outer_s1"]),
        n_inner_stage1=int(job["n_inner_s1"]),
        n_outer_stage2=int(job["n_outer_s2"]),
        n_inner_stage2=int(job["n_inner_s2"]),
        stop_rel_tol=float(job["stop_rel_tol"]),
        stop_patience=int(job["stop_patience"]),
    )
    ev_a = evaluate_rollout(rom, forcing, rep.best_trajectory, envelopes_cfg=env_cfg)

    # Layer B EnergyPlus 23.2 verification (aligned People latent heat)
    epjson = build_museum_epjson(tier=tier, hourly_zone_setpoints=_traj_to_hmap(rep.best_trajectory), align_people_latent=True)
    eb = _run_eplus_safe(epjson, epw_path, tier)
    tier_cfg = load_building_tier(tier)
    area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
    ev_b = evaluate_eplus_trajectory_metrics(
        eb, hvac_cfg=tier_cfg.hvac, total_area_m2=area, t_out_c=forcing["t_out_c"], start_day_of_week=forcing["start_day_of_week"]
    )
    from src.museum_v2.controllers import check_object_damage_violation

    v_b, _ = check_object_damage_violation(eb.t_air_c[None], eb.rh_air_percent[None], profile, thr_nom)
    ev_b["target_profile_violation_b"] = float(v_b[0])
    ev_b["n_supply_floor_diagnostics"] = sum("InitPurchasedAir" in s for s in eb.severe_errors)

    # Save hourly trajectory for S4.2 / S4.5 reuse
    traj_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        traj_dir / f"F4_{climate}_{tier}_{profile}_ATL.npz",
        t_heat_sp_c=rep.best_trajectory.t_heat_sp_c,
        t_cool_sp_c=rep.best_trajectory.t_cool_sp_c,
        rh_hum_sp_percent=rep.best_trajectory.rh_hum_sp_percent,
        rh_dehum_sp_percent=rep.best_trajectory.rh_dehum_sp_percent,
        f6_t_heat_sp_c=tr_f6.t_heat_sp_c,
        f6_t_cool_sp_c=tr_f6.t_cool_sp_c,
        f6_rh_hum_sp_percent=tr_f6.rh_hum_sp_percent,
        f6_rh_dehum_sp_percent=tr_f6.rh_dehum_sp_percent,
    )

    print(
        f"  [S4.1-F4] {climate:9s}/{tier:11s}/{profile:16s}: "
        f"A={rep.best_eui_kwh_m2:5.2f} | B={ev_b['energy_b']['eui_ideal_kwh_m2']:5.2f} kWh/m2 | "
        f"viol_A={rep.best_violation:.1e} viol_B={ev_b['target_profile_violation_b']:.3f} | "
        f"steps={rep.starts[0].n_grad_steps} ({rep.stop_reason}) | min_Tc={float(np.min(rep.best_trajectory.t_cool_sp_c)):.2f}C",
        flush=True,
    )

    return f"{climate}__{tier}__{profile}", {
        "climate": climate,
        "tier": tier,
        "object_profile": profile,
        "s35_train_thresholds": thr_s35.to_dict(),
        "t_cool_min_c": F4_COOL_MIN_C,
        "realized_min_t_cool_sp_c": float(np.min(rep.best_trajectory.t_cool_sp_c)),
        "best_start_name": rep.best_start_name,
        "best_eui_a_kwh_m2": rep.best_eui_kwh_m2,
        "best_violation_a": rep.best_violation,
        "best_feasible_a": rep.best_feasible,
        "max_feasible_spread_pct": rep.max_feasible_spread_percent,
        "converged": rep.converged,
        "stop_reason": rep.stop_reason,
        "n_grad_steps": rep.starts[0].n_grad_steps,
        "convergence_history": list(rep.convergence_history),
        "starts": [
            {
                "start_name": s.start_name,
                "init_eui_a": s.init_eui_kwh_m2,
                "final_eui_a": s.final_eui_kwh_m2,
                "final_feasible_a": s.final_feasible,
                "final_violation_a": s.final_violation,
            }
            for s in rep.starts
        ],
        "layer_a": ev_a,
        "layer_b": ev_b,
    }


# ---------------------------------------------------------------------------
# Stage 3: Pure-Python SVG Figures + Summary Markdown
# ---------------------------------------------------------------------------
def _render_convergence_svg(f4_res: dict[str, Any], out_path: Path) -> None:
    """Plot F4 convergence curves (best feasible EUI & min raw violation vs gradient steps) across 6 climates."""
    w, h = 1140, 480
    pad_l, pad_r, pad_t, pad_b = 62, 24, 72, 58
    pw = (w - pad_l - pad_r - 50) / 3.0
    ph = (h - pad_t - pad_b - 54) / 2.0

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14px;font-weight:bold;} .sub{font-size:10px;font-weight:bold;} .lbl{font-size:9.5px;} .tick{font-size:8.5px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="24" class="title">Task S4.1 F4 Convergence Curves Across All 6 Climates (Modern Tier, T_cool >= 13.5 C, S3.5 Tiered Margins)</text>',
        f'<text x="{pad_l}" y="42" class="lbl">Blue: panel_painting | Orange: paper | Green: wooden_sculpture | Purple: mixed_organic | Stop criterion: rel_tol &lt; 0.2% for 2 outer iters</text>',
    ]
    cols = {"panel_painting": "#1f77b4", "paper": "#ff7f0e", "wooden_sculpture": "#2ca02c", "mixed_organic": "#9467bd"}

    for idx, clim in enumerate(S41_CLIMATES):
        r_i, c_i = divmod(idx, 3)
        x0 = pad_l + c_i * (pw + 25.0)
        y0 = pad_t + r_i * (ph + 54.0)
        parts.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{pw:.1f}" height="{ph:.1f}" fill="#fafafa" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{y0 - 7:.1f}" text-anchor="middle" class="sub">{clim.upper()} ({S41_EPW_META[clim]["koppen"]})</text>')

        all_steps = [pt["grad_steps"] for p in F4_CORE_PROFILES if f"{clim}__modern__{p}" in f4_res for pt in f4_res[f"{clim}__modern__{p}"]["convergence_history"]]
        all_euis = [pt["best_feasible_eui_kwh_m2"] for p in F4_CORE_PROFILES if f"{clim}__modern__{p}" in f4_res for pt in f4_res[f"{clim}__modern__{p}"]["convergence_history"]]
        if not all_steps:
            continue
        x_max = max(max(all_steps), 100)
        y_lo = min(all_euis) * 0.90
        y_hi = max(all_euis) * 1.08
        if y_hi - y_lo < 5.0:
            y_lo = max(0.0, y_lo - 2.5)
            y_hi = y_lo + 5.0

        for k in range(4):
            yv = y_lo + (y_hi - y_lo) * k / 3.0
            yy = y0 + ph - ((yv - y_lo) / (y_hi - y_lo)) * ph
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + pw:.1f}" y2="{yy:.1f}" stroke="#eee"/>')
            parts.append(f'<text x="{x0 - 4:.1f}" y="{yy + 3:.1f}" text-anchor="end" class="tick">{yv:.0f}</text>')

        for prof in F4_CORE_PROFILES:
            key = f"{clim}__modern__{prof}"
            if key not in f4_res:
                continue
            hist = f4_res[key]["convergence_history"]
            pts = " ".join(
                f"{x0 + (pt['grad_steps'] / x_max) * pw:.1f},{y0 + ph - ((pt['best_feasible_eui_kwh_m2'] - y_lo) / (y_hi - y_lo)) * ph:.1f}"
                for pt in hist
            )
            parts.append(f'<polyline fill="none" stroke="{cols[prof]}" stroke-width="1.8" points="{pts}"/>')
        for s_tick in (0, x_max // 2, x_max):
            xx = x0 + (s_tick / x_max) * pw
            parts.append(f'<text x="{xx:.1f}" y="{y0 + ph + 13:.1f}" text-anchor="middle" class="tick">{s_tick}</text>')

    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _render_cross_climate_frontier_svg(
    base_res: dict[str, Any],
    f6_res: dict[str, Any],
    f4_res: dict[str, Any],
    out_path: Path,
) -> None:
    """Core Paper Figure: 6-Climate Layer B EUI Frontier across F0, F2_A1, F2_Bizot, F6_M3 (organic), and F4."""
    w, h = 1160, 470
    pad_l, pad_r, pad_t, pad_b = 64, 24, 78, 66
    pw = (w - pad_l - pad_r - 75) / 6.0
    ph = h - pad_t - pad_b

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14px;font-weight:bold;} .sub{font-size:10px;font-weight:bold;} .lbl{font-size:9.5px;} .tick{font-size:8px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="25" class="title">Cross-Climate Preservation-Energy Frontier (Modern Tier, Layer B EnergyPlus IdealLoads EUI [kWh_e/m2/y])</text>',
        f'<text x="{pad_l}" y="44" class="lbl">Gray: F0 | Orange: F2_Bizot_ATL (*infeasible LM in hot-humid) | Light Blue: F6_M3 (Panel/Paper) | Dark Blue: F4 (Panel/Paper) | Teal: F4 (MixOrg)</text>',
    ]

    y_max = 180.0

    def _y(v: float) -> float:
        return pad_t + ph - (min(y_max, max(0.0, v)) / y_max) * ph

    for idx, clim in enumerate(S41_CLIMATES):
        x0 = pad_l + idx * (pw + 15.0)
        bg = "#fff7f2" if clim in HOT_HUMID_CLIMATES else "#f7faff"
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{pw:.1f}" height="{ph:.1f}" fill="{bg}" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{pad_t - 9}" text-anchor="middle" class="sub">{clim.upper()} ({S41_EPW_META[clim]["koppen"]})</text>')
        for yv in (0, 40, 80, 120, 160):
            yy = _y(yv)
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + pw:.1f}" y2="{yy:.1f}" stroke="#e8e8e8"/>')
            if idx == 0:
                parts.append(f'<text x="{x0 - 5:.1f}" y="{yy + 3:.1f}" text-anchor="end" class="tick">{yv}</text>')

        b_cell = base_res[f"{clim}__modern"]
        vals = [
            ("F0", b_cell["F0"]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"], "#888888"),
            ("Bizot", b_cell["F2_Bizot_2023_ATL"]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"], "#ff7f0e"),
            ("F6-P", f6_res[f"{clim}__modern__panel_painting"]["layer_b_m3"]["energy_b"]["eui_ideal_kwh_m2"], "#6baed6"),
            ("F4-P", f4_res[f"{clim}__modern__panel_painting"]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"], "#08519c"),
            ("F6-Pa", f6_res[f"{clim}__modern__paper"]["layer_b_m3"]["energy_b"]["eui_ideal_kwh_m2"], "#9ecae1"),
            ("F4-Pa", f4_res[f"{clim}__modern__paper"]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"], "#2171b5"),
            ("F4-Mx", f4_res[f"{clim}__modern__mixed_organic"]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"], "#2ca02c"),
        ]
        slot = pw / len(vals)
        bw = slot * 0.78
        for k, (lbl, v, col) in enumerate(vals):
            bx = x0 + k * slot + (slot - bw) * 0.5
            by = _y(v)
            bh = max(pad_t + ph - by, 1.0)
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col}" opacity="0.92"/>')
            parts.append(f'<text x="{bx + bw/2:.1f}" y="{by - 3:.1f}" text-anchor="middle" class="tick">{v:.0f}</text>')
            parts.append(f'<text x="{bx + bw/2:.1f}" y="{pad_t + ph + 13:.1f}" text-anchor="middle" class="tick">{lbl}</text>')

    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _render_hot_humid_gain_svg(f6_res: dict[str, Any], f4_res: dict[str, Any], out_path: Path) -> None:
    """Plot authoritative Layer B F4 vs F6_M3 savings [%] across all 6 climates x 4 profiles."""
    w, h = 1140, 430
    pad_l, pad_r, pad_t, pad_b = 62, 24, 72, 62
    pw = (w - pad_l - pad_r - 75) / 6.0
    ph = h - pad_t - pad_b

    y_min, y_max = -5.0, 35.0

    def _y(v: float) -> float:
        return pad_t + ph - ((min(y_max, max(y_min, v)) - y_min) / (y_max - y_min)) * ph

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14px;font-weight:bold;} .sub{font-size:10px;font-weight:bold;} .lbl{font-size:9.5px;} .tick{font-size:8px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="25" class="title">Authoritative Layer B (EnergyPlus) Dynamic Gain: Converged F4 vs B-Verified F6_M3 [%] (Modern Tier, ATL)</text>',
        f'<text x="{pad_l}" y="44" class="lbl">Blue: Panel | Orange: Paper | Green: WoodSculp | Purple: MixOrg | Red dashed = 5.0% G1 gate | Warm tint = hot-humid/tropical climates</text>',
    ]
    cols = {"panel_painting": "#1f77b4", "paper": "#ff7f0e", "wooden_sculpture": "#2ca02c", "mixed_organic": "#9467bd"}
    short = {"panel_painting": "Pnl", "paper": "Pap", "wooden_sculpture": "Scl", "mixed_organic": "Mix"}
    y0 = _y(0.0)
    y5 = _y(5.0)

    for idx, clim in enumerate(S41_CLIMATES):
        x0 = pad_l + idx * (pw + 15.0)
        bg = "#fff7f2" if clim in HOT_HUMID_CLIMATES else "#f7faff"
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{pw:.1f}" height="{ph:.1f}" fill="{bg}" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{pad_t - 8}" text-anchor="middle" class="sub">{clim.upper()}</text>')
        for yv in (0, 5, 10, 15, 20, 25, 30):
            yy = _y(yv)
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + pw:.1f}" y2="{yy:.1f}" stroke="#eee"/>')
            if idx == 0:
                parts.append(f'<text x="{x0 - 5:.1f}" y="{yy + 3:.1f}" text-anchor="end" class="tick">{yv}%</text>')
        parts.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x0 + pw:.1f}" y2="{y0:.1f}" stroke="#888"/>')
        parts.append(f'<line x1="{x0:.1f}" y1="{y5:.1f}" x2="{x0 + pw:.1f}" y2="{y5:.1f}" stroke="#d62728" stroke-dasharray="4,3" stroke-width="1.3"/>')

        slot = pw / len(F4_CORE_PROFILES)
        bw = slot * 0.72
        for j, prof in enumerate(F4_CORE_PROFILES):
            f6_e = f6_res[f"{clim}__modern__{prof}"]["layer_b_m3"]["energy_b"]["eui_ideal_kwh_m2"]
            f4_e = f4_res[f"{clim}__modern__{prof}"]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"]
            sav = _pct_saving(f6_e, f4_e)
            bx = x0 + j * slot + (slot - bw) * 0.5
            yp = _y(sav)
            top = min(yp, y0)
            bh = max(abs(y0 - yp), 1.0)
            parts.append(f'<rect x="{bx:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{cols[prof]}" opacity="0.9"/>')
            ty = top - 3.0 if sav >= 0 else top + bh + 9.0
            parts.append(f'<text x="{bx + bw/2:.1f}" y="{ty:.1f}" text-anchor="middle" class="tick">{sav:.1f}</text>')
            parts.append(f'<text x="{bx + bw/2:.1f}" y="{pad_t + ph + 14:.1f}" text-anchor="middle" class="tick">{short[prof]}</text>')

    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _git_short_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Task S4.1 full 6-climate x 3-tier Route A matrix scan.")
    parser.add_argument("--weather-dir", action="append", default=[])
    parser.add_argument("--out-dir", type=str, default="results_summary/S4.1")
    parser.add_argument("--cache-dir", type=str, default="results/S4.1_cache")
    parser.add_argument("--traj-dir", type=str, default="results/S4.1_trajectories")
    parser.add_argument("--stages", type=str, default="stage0,stage1,stage2,stage3")
    parser.add_argument("--workers-cpu", type=int, default=20)
    parser.add_argument("--workers-f4", type=int, default=12)
    parser.add_argument("--n-outer-s1", type=int, default=10)
    parser.add_argument("--n-inner-s1", type=int, default=16)
    parser.add_argument("--n-outer-s2", type=int, default=6)
    parser.add_argument("--n-inner-s2", type=int, default=14)
    parser.add_argument("--stop-rel-tol", type=float, default=0.002)
    parser.add_argument("--stop-patience", type=int, default=2)
    parser.add_argument("--git-commit", type=str, default="")
    args = parser.parse_args(argv)

    stages = {s.strip().lower() for s in args.stages.split(",") if s.strip()}
    epw_paths = discover_s41_epws(args.weather_dir)
    out_dir = Path(args.out_dir)
    cache_dir = Path(args.cache_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    epw_reg = build_epw_registry(epw_paths)
    (out_dir / "epw_registry.json").write_text(json.dumps(epw_reg, indent=2), encoding="utf-8")

    s0_path = cache_dir / "stage0.json"
    s1_base_path = cache_dir / "stage1_baselines.json"
    s1_f6_path = cache_dir / "stage1_f6.json"
    s2_f4_path = cache_dir / "stage2_f4.json"

    # Stage 0
    if "stage0" in stages:
        stage0 = run_stage0_audits(epw_paths)
        s0_path.write_text(json.dumps(stage0, indent=2), encoding="utf-8")
    else:
        stage0 = json.loads(s0_path.read_text(encoding="utf-8")) if s0_path.is_file() else {}

    # Stage 1: baselines + F6 + Layer B M3
    if "stage1" in stages:
        base_jobs = [
            {"climate": c, "tier": t, "epw_path": str(epw_paths[c])}
            for c in S41_CLIMATES
            for t in TIERS
        ]
        print(f"[S4.1 Stage 1a] Running {len(base_jobs)} climate x tier baseline cells (incl. 72 EnergyPlus runs)...", flush=True)
        base_res: dict[str, Any] = {}
        with ProcessPoolExecutor(max_workers=min(args.workers_cpu, len(base_jobs))) as pool:
            for k, v in (fut.result() for fut in as_completed([pool.submit(_run_stage1_cell_baselines, jb) for jb in base_jobs])):
                base_res[k] = v
        s1_base_path.write_text(json.dumps(base_res, indent=2), encoding="utf-8")

        f6_jobs: list[dict[str, Any]] = []
        for c in S41_CLIMATES:
            for t in TIERS:
                for p in OBJECT_PROFILES:
                    # Layer B M3 on all 42 modern cells + all 36 historic/retrofitted panel/paper/hot-humid wooden/mix cells
                    do_b = (
                        t == "modern"
                        or p in F4_TIER_PROFILES
                        or (c in HOT_HUMID_CLIMATES and p in ("wooden_sculpture", "mixed_organic"))
                    )
                    f6_jobs.append({"climate": c, "tier": t, "profile": p, "epw_path": str(epw_paths[c]), "do_layer_b": do_b})
        f6_res: dict[str, Any] = json.loads(s1_f6_path.read_text(encoding="utf-8")) if s1_f6_path.is_file() else {}
        pending_f6 = [jb for jb in f6_jobs if f"{jb['climate']}__{jb['tier']}__{jb['profile']}" not in f6_res]
        print(
            f"[S4.1 Stage 1b] Running {len(pending_f6)}/{len(f6_jobs)} F6 seasonal searches + Layer B M3 verifications...",
            flush=True,
        )
        if pending_f6:
            with ProcessPoolExecutor(max_workers=args.workers_cpu) as pool:
                for k, v in (fut.result() for fut in as_completed([pool.submit(_run_stage1_f6_cell, jb) for jb in pending_f6])):
                    f6_res[k] = v
                    s1_f6_path.write_text(json.dumps(f6_res, indent=2), encoding="utf-8")
        else:
            s1_f6_path.write_text(json.dumps(f6_res, indent=2), encoding="utf-8")
    else:
        base_res = json.loads(s1_base_path.read_text(encoding="utf-8")) if s1_base_path.is_file() else {}
        f6_res = json.loads(s1_f6_path.read_text(encoding="utf-8")) if s1_f6_path.is_file() else {}

    # Stage 2: Route A converged F4 + Layer B verification
    if "stage2" in stages:
        # Finish any F6 M3 cells that hit earlier max_steps before reaching viol_B <= 1e-3
        m3_rem = [
            k for k, rec in f6_res.items()
            if "layer_b_m3" in rec and float(rec["layer_b_m3"].get("target_profile_violation_b", 0.0)) > 1e-3
        ]
        if m3_rem:
            print(f"[S4.1 Stage 1b-polish] Finishing Layer B M3 refinement for {len(m3_rem)} cells: {m3_rem}", flush=True)
            env_cfg_p = load_envelopes_config()
            for k in m3_rem:
                rec = f6_res[k]
                c_p, t_p, p_p = rec["climate"], rec["tier"], rec["object_profile"]
                epw_p = parse_epw(str(epw_paths[c_p]))
                forc_p = prepare_climate_forcing(epw_p, ground_hourly=epjson_ground_temperatures_hourly())
                rom_p = MuseumROM(build_calibrated_rom_config(t_p, pressure_pa=forc_p["pressure_pa"], near_hard_beta=True))
                tr_b, band_b, ev_b, n_extra = _refine_f6_m3_on_layer_b(
                    rec["derived_band_m3"],
                    climate=c_p,
                    tier=t_p,
                    profile=p_p,
                    epw_path=epw_paths[c_p],
                    forcing=forc_p,
                    max_steps=20,
                )
                rec["derived_band_m3"] = band_b
                rec["m3_eplus_evals"] = int(rec.get("m3_eplus_evals", 0)) + n_extra
                rec["layer_b_m3"] = ev_b
                rec["layer_a_after_m3"] = evaluate_rollout(rom_p, forc_p, tr_b, envelopes_cfg=env_cfg_p)
                print(
                    f"  [S4.1-F6-polish] {c_p:9s}/{t_p:11s}/{p_p:16s}: "
                    f"B_M3={ev_b['energy_b']['eui_ideal_kwh_m2']:5.1f} (viol_B={ev_b['target_profile_violation_b']:.3f}, +{n_extra} evals)",
                    flush=True,
                )
            s1_f6_path.write_text(json.dumps(f6_res, indent=2), encoding="utf-8")

        f4_targets: list[tuple[str, str, str]] = [
            (c, "modern", p) for c in S41_CLIMATES for p in F4_CORE_PROFILES
        ] + [
            (c, t, p) for c in HOT_HUMID_CLIMATES for t in ("historic", "retrofitted") for p in F4_TIER_PROFILES
        ]
        f4_jobs = []
        for c, t, p in f4_targets:
            f6_rec = f6_res[f"{c}__{t}__{p}"]
            f6_b = f6_rec.get("derived_band_m3", f6_rec["derived_band_a"])
            f4_jobs.append(
                {
                    "climate": c,
                    "tier": t,
                    "profile": p,
                    "epw_path": str(epw_paths[c]),
                    "f6_band": f6_b,
                    "traj_dir": args.traj_dir,
                    "n_outer_s1": args.n_outer_s1,
                    "n_inner_s1": args.n_inner_s1,
                    "n_outer_s2": args.n_outer_s2,
                    "n_inner_s2": args.n_inner_s2,
                    "stop_rel_tol": args.stop_rel_tol,
                    "stop_patience": args.stop_patience,
                }
            )
        f4_res: dict[str, Any] = json.loads(s2_f4_path.read_text(encoding="utf-8")) if s2_f4_path.is_file() else {}
        pending_f4_jobs = [jb for jb in f4_jobs if f"{jb['climate']}__{jb['tier']}__{jb['profile']}" not in f4_res]
        print(
            f"[S4.1 Stage 2] Running {len(pending_f4_jobs)}/{len(f4_jobs)} converged Route A F4 multi-start cases "
            f"+ Layer B verification across {args.workers_f4} workers...",
            flush=True,
        )
        if pending_f4_jobs:
            with ProcessPoolExecutor(max_workers=args.workers_f4) as pool:
                for k, v in (fut.result() for fut in as_completed([pool.submit(_run_stage2_f4_case, jb) for jb in pending_f4_jobs])):
                    f4_res[k] = v
                    s2_f4_path.write_text(json.dumps(f4_res, indent=2), encoding="utf-8")
        else:
            s2_f4_path.write_text(json.dumps(f4_res, indent=2), encoding="utf-8")
    else:
        f4_res = json.loads(s2_f4_path.read_text(encoding="utf-8")) if s2_f4_path.is_file() else {}

    # Stage 3: Assemble summary, JSON, and 3 SVG figures
    if "stage3" in stages:
        commit_str = args.git_commit.strip() if args.git_commit.strip() else _git_short_commit()
        payload = {
            "git_commit": commit_str,
            "climates": list(S41_CLIMATES),
            "hot_humid_climates": list(HOT_HUMID_CLIMATES),
            "tiers": list(TIERS),
            "object_profiles": list(OBJECT_PROFILES),
            "random_seeds": list(RAND_SEEDS),
            "f4_settings": {
                "t_cool_min_c": F4_COOL_MIN_C,
                "n_outer_s1": args.n_outer_s1,
                "n_inner_s1": args.n_inner_s1,
                "n_outer_s2": args.n_outer_s2,
                "n_inner_s2": args.n_inner_s2,
                "stop_rel_tol": args.stop_rel_tol,
                "stop_patience": args.stop_patience,
            },
            "epw_registry": epw_reg,
            "stage0_audits": stage0,
            "baselines": base_res,
            "f6_matrix": f6_res,
            "f4_route_a": f4_res,
        }
        (out_dir / "matrix_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        _render_convergence_svg(f4_res, out_dir / "s41_f4_convergence_curves.svg")
        _render_cross_climate_frontier_svg(base_res, f6_res, f4_res, out_dir / "s41_cross_climate_frontier.svg")
        _render_hot_humid_gain_svg(f6_res, f4_res, out_dir / "s41_hot_humid_dynamic_gain_b.svg")

        # Markdown report
        pa = stage0.get("people_alignment", {})
        fm = stage0.get("f6_monotonicity", {})
        md: list[str] = [
            "# Task S4.1: Full 6-Climate x 3-Tier Route A Matrix & Cross-Climate Frontier",
            "",
            f"- **Git Commit**: `{commit_str}` | **Comfort Basis**: Opening-hour Kramer 90% ATL (`_ATL`) across all controllers.",
            f"- **Authoritative Layer**: EnergyPlus 23.2 **Layer B** (with Layer A/B People sensible/latent aligned at `75 W / 45.4 W = 120.4 W` total), paired with Layer A near-hard ROM (`beta=200/200000`) full `18 x 7 = 126` matrix metrics.",
            f"- **F4 Route A Protocol**: Local optimum initialized from Layer-A-feasible seasonal static baseline (`F6`), `F2_A1_ATL`, and 3 random perturbations (`seeds = {list(RAND_SEEDS)}`); strict cooling floor `T_cool_sp >= {F4_COOL_MIN_C:.1f} C`; S3.5 tiered Layer A dynamic margins (`MaxSR_A <= 0.45, LM_A >= 0.78` fast wood / `MaxSR_A <= 0.75, LM_A >= 0.76` slow wood & paper); adaptive stopping (`rel_tol = {args.stop_rel_tol*100:.1f}%` over `{args.stop_patience}` outer iters, max `{args.n_outer_s1*args.n_inner_s1 + args.n_outer_s2*args.n_inner_s2}` full-year gradient steps); every solution re-verified in Layer B.",
            "",
            "## 1. Weather File Registry (6 Climates: 3 Hot-Humid/Tropical + 3 Contrasting)",
            "",
            "| Climate | Koppen | Regime | EPW File | WMO | Mean T / RH | SHA256 (prefix) | Dataset |",
            "|---|---|---|---|---|---:|---|---|",
        ]
        for c in S41_CLIMATES:
            r = epw_reg[c]
            md.append(
                f"| `{c}` | `{r['koppen']}` | {r['regime']} | `{r['filename']}` | `{r['wmo']}` | "
                f"{r['t_out_mean_c']:.1f} C / {r['rh_out_mean_pct']:.0f}% | `{r['sha256'][:12]}` | {r['dataset']} |"
            )

        md.extend(
            [
                "",
                "## 2. Pre-Matrix Audits (PR #21 Requirements)",
                "",
                f"- **People Latent-Heat Alignment (`amsterdam/modern/F6 wooden_sculpture`)**: Aligning EnergyPlus `People` (`sensible_heat_fraction = 0.6229`, `120.4 W`) with Layer A (`75 W sens + 45.4 W lat`) reduced Layer B `MaxSR` from **`{pa.get('sr_b_before_align', 0.0):.3f}`** to **`{pa.get('sr_b_after_align', 0.0):.3f}`** (gap change `{pa.get('sr_b_after_align', 0.0) - pa.get('sr_b_before_align', 0.0):+.3f}`, vs `SR_A = {pa.get('sr_a', 0.0):.3f}`; `EUI_B`: `{pa.get('eui_b_before_align', 0.0):.2f} -> {pa.get('eui_b_after_align', 0.0):.2f} kWh/m²`).",
                f"- **F6 Search Monotonicity (`tampa/modern/wooden_sculpture`, `m_A = 0.50 -> 0.80`)**: Strict Layer A monotonicity verified = **`{fm.get('strictly_monotonic_layer_a')}`** ("
                + ", ".join(f"`{r['sr_target_a']:.2f}`: A={r['eui_a_kwh_m2']:.2f}/B={r['eui_b_kwh_m2']:.2f}" for r in fm.get("rows", []))
                + ").",
                "",
                "## 3. Route A Authoritative Layer B Comparison: Converged F4 vs F6_M3 & Air Baselines (`modern` Tier)",
                "",
                "| Climate | Profile | B: `F0` | B: `F2_Bizot` | B: `F6_M3` (`viol`) | **B: `F4`** (`viol`) | **B: F4 vs F6_M3 (Elec)** | B: F4 vs F6_M3 (Therm) | A: F4 vs F6_M3 | F4 Steps (`Stop`) | Min `T_cool` | B: ATL% |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|",
            ]
        )
        for c in S41_CLIMATES:
            b_cell = base_res[f"{c}__modern"]
            b_f0 = b_cell["F0"]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"]
            b_biz = b_cell["F2_Bizot_2023_ATL"]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"]
            for p in F4_CORE_PROFILES:
                r6 = f6_res[f"{c}__modern__{p}"]
                r4 = f4_res[f"{c}__modern__{p}"]
                e6_b = r6["layer_b_m3"]["energy_b"]["eui_ideal_kwh_m2"]
                t6_b = r6["layer_b_m3"]["energy_b"]["thermal_eui_kwh_m2"]
                e6_a = r6["layer_a_after_m3"]["energy"]["eui_kwh_m2"]
                v6_b = r6["layer_b_m3"]["target_profile_violation_b"]
                e4_b = r4["layer_b"]["energy_b"]["eui_ideal_kwh_m2"]
                t4_b = r4["layer_b"]["energy_b"]["thermal_eui_kwh_m2"]
                e4_a = r4["best_eui_a_kwh_m2"]
                v4_b = r4["layer_b"]["target_profile_violation_b"]
                sav_b = _pct_saving(e6_b, e4_b)
                sav_th = _pct_saving(t6_b, t4_b)
                sav_a = _pct_saving(e6_a, e4_a)
                atl_b = r4["layer_b"]["comfort_b"]["atl_90_open_compliance_frac"] * 100.0
                md.append(
                    f"| `{c}` | `{p}` | {b_f0:.1f} | {b_biz:.1f} | {e6_b:.1f} (`{v6_b:.3f}`) | "
                    f"**{e4_b:.2f}** (`{v4_b:.3f}`) | **{sav_b:+.2f}%** | {sav_th:+.2f}% | {sav_a:+.2f}% | "
                    f"{r4['n_grad_steps']} (`{'conv' if r4['converged'] else 'max'}`) | {r4['realized_min_t_cool_sp_c']:.1f}C | {atl_b:.1f}% |"
                )

        md.extend(
            [
                "",
                "## 4. Hot-Humid Cross-Tier Layer B Verification (`singapore`, `guangzhou`, `tampa` x 3 Tiers x `panel_painting`, `paper`)",
                "",
                "| Climate | Tier | Profile | B: `F0` | B: `F6_M3` (`viol`) | **B: `F4`** (`viol`) | **B: F4 vs F6_M3** | B: F4 vs F0 |",
                "|---|---|---|---:|---:|---:|---:|---:|",
            ]
        )
        for c in HOT_HUMID_CLIMATES:
            for t in TIERS:
                b_f0 = base_res[f"{c}__{t}"]["F0"]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"]
                for p in F4_TIER_PROFILES:
                    r6 = f6_res[f"{c}__{t}__{p}"]
                    r4 = f4_res[f"{c}__{t}__{p}"]
                    e6_b = r6["layer_b_m3"]["energy_b"]["eui_ideal_kwh_m2"]
                    v6_b = r6["layer_b_m3"]["target_profile_violation_b"]
                    e4_b = r4["layer_b"]["energy_b"]["eui_ideal_kwh_m2"]
                    v4_b = r4["layer_b"]["target_profile_violation_b"]
                    md.append(
                        f"| `{c}` | `{t}` | `{p}` | {b_f0:.1f} | {e6_b:.1f} (`{v6_b:.3f}`) | "
                        f"**{e4_b:.2f}** (`{v4_b:.3f}`) | **{_pct_saving(e6_b, e4_b):+.2f}%** | {_pct_saving(b_f0, e4_b):+.1f}% |"
                    )

        md.extend(
            [
                "",
                "## 5. Full 6-Climate x 3-Tier Matrix Overview (Layer B Air Baselines + Layer A/B F6 Across All 7 Profiles)",
                "",
                "| Climate | Tier | B: `F0` | B: `F2_A1` | B: `F3_A1` | B: `F2_Bizot` | `F6` Panel (B/A) | `F6` Sculp (B/A) | `F6` Furn (A) | `F6` Paper (B/A) | `F6` Bronze (A) | `F6` MixOrg (B/A) | `F6` MixAll (A) |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for c in S41_CLIMATES:
            for t in TIERS:
                bc = base_res[f"{c}__{t}"]
                def _fmt(p: str) -> str:
                    rec = f6_res[f"{c}__{t}__{p}"]
                    ea = rec["layer_a"]["energy"]["eui_kwh_m2"]
                    if "layer_b_m3" in rec:
                        eb = rec["layer_b_m3"]["energy_b"]["eui_ideal_kwh_m2"]
                        return f"{eb:.1f}/{ea:.1f}"
                    return f"{ea:.1f}"

                md.append(
                    f"| `{c}` | `{t}` | {bc['F0']['layer_b']['energy_b']['eui_ideal_kwh_m2']:.1f} | "
                    f"{bc['F2_A1_ATL']['layer_b']['energy_b']['eui_ideal_kwh_m2']:.1f} | "
                    f"{bc['F3_A1']['layer_b']['energy_b']['eui_ideal_kwh_m2']:.1f} | "
                    f"{bc['F2_Bizot_2023_ATL']['layer_b']['energy_b']['eui_ideal_kwh_m2']:.1f} | "
                    f"{_fmt('panel_painting')} | {_fmt('wooden_sculpture')} | {_fmt('wooden_furniture')} | "
                    f"{_fmt('paper')} | {_fmt('bronze')} | {_fmt('mixed_organic')} | {_fmt('mixed_all')} |"
                )

        md.extend(
            [
                "",
                "## 6. Generated Figures & Data Files",
                "",
                "- `results_summary/S4.1/s41_f4_convergence_curves.svg`: F4 convergence curves across all 6 climates.",
                "- `results_summary/S4.1/s41_cross_climate_frontier.svg`: 6-climate Layer B preservation–energy frontier.",
                "- `results_summary/S4.1/s41_hot_humid_dynamic_gain_b.svg`: Authoritative Layer B `F4 vs F6_M3` dynamic savings across all 6 climates.",
                "- `results_summary/S4.1/epw_registry.json` & `results_summary/S4.1/matrix_results.json`: Complete Sec 5.5 metrics and weather provenance.",
            ]
        )
        (out_dir / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        print(f"[S4.1 Stage 3] Wrote summary.md, matrix_results.json, epw_registry.json, and 3 SVGs to {out_dir}", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
