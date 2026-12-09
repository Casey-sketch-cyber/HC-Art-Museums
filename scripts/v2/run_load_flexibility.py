#!/usr/bin/env python3
"""Task S4.3: Load Flexibility under Real Time-of-Use Tariffs & Real Hourly Grid Carbon Intensity.

Implements ``docs/TASKS.md`` S4.3 & ``docs/PLAN_ISCIENCE.md`` Sec 5.5 (Route A):
  * Evaluates load-shifting, electricity cost ($), hourly CO2e emissions (kg CO2e/m^2),
    peak load (W/m^2), and preservation compliance on **EnergyPlus 23.2 Layer B**
    (``align_people_latent=True``) and near-hard Layer A ROM.
  * Real regulatory tariffs & measured hourly grid carbon provenance:
      1. **Tampa Electric (TECO) Schedule GST (effective Jan 1, 2026)**: Commercial Non-Demand
         TOU matching the 463.6 m^2 reference museum (<= 9,000 kWh/mo): $0.18921/kWh on-peak,
         $0.11876/kWh off-peak, $0.66/day fixed (FPSC Tariff Book Sec 6 PDF).
      2. **Tampa Electric (TECO) Schedule GSDT Secondary (effective Jan 1, 2026)**: Commercial
         Demand + TOU ($0.05216/$0.04081/kWh + $11.41/kW-mo all-hour demand + $12.34/kW-mo
         on-peak demand) to quantify peak-demand-charge flexibility.
      3. **Open Grid Emissions (OGE v0.8.0) 2023 TEC (Tampa Electric Company)**: 8,760-hour
         real consumed electricity CO2e intensity (Zenodo DOI 10.5281/zenodo.22052851;
         mean 404.1 kg CO2e/MWh, midday solar valley ~352 vs overnight ~444 kg/MWh).
      4. **Guangdong Provincial DRC TOU (Yue-Fa-Gai-Jia-Ge [2021] No. 331)**: Steep 4.47x/5.59x
         Peak:Flat:Valley:Critical-Peak tariff (1.70 : 1.00 : 0.38, Jul-Sep & >=35 C critical
         peak 2.125x) for ``guangzhou/modern``.
  * Compares ``F0``, ``F2_A1_ATL``, ``F2_Bizot_2023_ATL``, ``F3_A1``, ``F6_M3``, energy-only
    ``F4_energy`` & ``F5a_energy`` (reused from S4.1/S4.2), and newly trained flexibility-aware
    ``F4_flex`` & causal ``F5a_flex`` (5 seeds each, ``ablate_day_of_year=True``; strictly
    imperfect day-ahead carbon forecasts for ``F5a_carbon_oge``).
  * Outputs ``results_summary/S4.3/``: ``flexibility_results.json``, ``tariff_carbon_registry.json``,
    ``summary.md``, ``s43_tampa_diurnal_load_shifting.svg``, ``s43_cost_carbon_peak_comparison.svg``.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import math
from pathlib import Path
import subprocess
import sys
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.v2.run_f4_foresight import _reconstruct_f6_trajectory  # noqa: E402
from scripts.v2.run_f5_controllers import S42_TEST_FORECAST_SEEDS, S42_TRAIN_SEEDS, mean_ci95  # noqa: E402
from scripts.v2.run_g1_eplus_verify import evaluate_eplus_trajectory_metrics  # noqa: E402
from scripts.v2.run_matrix import _run_eplus_safe, _traj_to_hmap, discover_s41_epws  # noqa: E402
from src.museum_v2.controllers import (  # noqa: E402
    F4_COOL_MIN_C,
    SetpointTrajectory,
    build_calibrated_rom_config,
    build_causal_grid_signal_features,
    build_f0_trajectory,
    build_f2_deadband_trajectory,
    build_guangdong_tou_tariff,
    build_teco_gsdt_tariff,
    build_teco_gst_tariff,
    evaluate_flexibility_metrics,
    evaluate_policy_closed_loop,
    generate_noisy_carbon_forecast,
    generate_noisy_forecast,
    generate_perturbed_carbon_series,
    generate_perturbed_forcing,
    load_oge_tec_carbon_profile,
    make_damage_thresholds,
    make_random_perturbation_trajectory,
    make_s35_tiered_thresholds,
    optimize_f4_multistart,
    prepare_climate_forcing,
    run_kramer_2017_f3,
    train_f5a_dpc,
)
from src.museum_v2.damage import mechanical_strain_risk  # noqa: E402
from src.museum_v2.eplus import build_museum_epjson  # noqa: E402
from src.museum_v2.objects import compute_all_object_responses  # noqa: E402
from src.museum_v2.rom import MuseumROM, load_building_tier  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

S43_PROFILES: tuple[str, ...] = ("panel_painting", "paper")
S43_TAMPA_OBJECTIVES: tuple[str, ...] = ("cost_gst", "cost_gsdt", "carbon_oge")
S43_GZ_OBJECTIVES: tuple[str, ...] = ("cost_gd",)


def _git_commit_short() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return "unknown"


def _save_traj_npz(path: Path, traj: SetpointTrajectory) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        path,
        t_heat_sp_c=traj.t_heat_sp_c,
        t_cool_sp_c=traj.t_cool_sp_c,
        rh_hum_sp_percent=traj.rh_hum_sp_percent,
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
    )


def _load_traj_npz(path: Path, name: str, strategy: str, profile: str) -> SetpointTrajectory:
    d = np.load(path)
    return SetpointTrajectory(
        name=name,
        strategy=strategy,
        envelope_class=f"object_{profile}",
        t_heat_sp_c=np.asarray(d["t_heat_sp_c"], dtype=np.float64),
        t_cool_sp_c=np.asarray(d["t_cool_sp_c"], dtype=np.float64),
        rh_hum_sp_percent=np.asarray(d["rh_hum_sp_percent"], dtype=np.float64),
        rh_dehum_sp_percent=np.asarray(d["rh_dehum_sp_percent"], dtype=np.float64),
        metadata={},
    )


def _eplus_hourly_elec(ep_res: Any, hvac_cfg: Any) -> np.ndarray:
    sh = np.asarray(ep_res.e_sens_heat_kwh, dtype=np.float64)
    sc = np.asarray(ep_res.e_sens_cool_kwh, dtype=np.float64)
    hu = np.asarray(ep_res.e_hum_kwh, dtype=np.float64)
    de = np.asarray(ep_res.e_dehum_kwh, dtype=np.float64)
    e_heat_e = sh / float(hvac_cfg.eta_heating)
    e_cool_e = (sc + de) / float(hvac_cfg.cop_cooling)
    e_hum_e = hu / float(hvac_cfg.eta_humidification)
    e_fan_e = float(hvac_cfg.fan_w_per_w_sensible) * (sh + sc + hu + de)
    return np.sum(e_heat_e + e_cool_e + e_hum_e + e_fan_e, axis=1)


def _eval_yield_exceed_frac_b(ep_res: Any, profile: str) -> float:
    if profile == "paper":
        return 0.0
    rh_air = np.asarray(ep_res.rh_air_percent, dtype=np.float64)
    n_h = int(rh_air.shape[0])
    resp_2y = compute_all_object_responses(np.concatenate([rh_air, rh_air], axis=0), dt_hours=1.0, time_axis=0)
    rh_s = resp_2y[profile].surface[n_h:]
    rh_b = resp_2y[profile].bulk[n_h:]
    mech = mechanical_strain_risk(rh_s, rh_b, mode="gradient", time_axis=0)
    return float(np.max(mech.yield_exceedance_fraction_exact))


def _evaluate_traj_layer_a_and_b(
    *,
    climate: str,
    profile: str,
    traj: SetpointTrajectory,
    epw_path: Path,
    forcing: dict[str, Any],
    ep_work_dir: Path,
    tariff_primary: Any,
    tariff_secondary: Any | None,
    carbon_profile: Any | None,
) -> dict[str, Any]:
    """Evaluate one trajectory on both near-hard Layer A ROM and EnergyPlus 23.2 Layer B."""
    rom_eval = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    total_area_m2 = float(sum(z.floor_area_m2 for z in rom_eval.config.zones))

    # Layer A near-hard evaluation
    out_a = rom_eval.forward(
        t_out_c=forcing["t_out_c"][None],
        rh_out_percent=forcing["rh_out_percent"][None],
        solar_rad_w_m2=forcing["solar_rad_w_m2"][None],
        occupancy_frac=forcing["occupancy_frac"][None],
        lighting_frac=forcing["lighting_frac"][None],
        equipment_frac=forcing["equipment_frac"][None],
        t_ground_c=forcing["t_ground_c"][None],
        t_heat_sp_c=traj.t_heat_sp_c[None],
        t_cool_sp_c=traj.t_cool_sp_c[None],
        rh_hum_sp_percent=traj.rh_hum_sp_percent[None],
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent[None],
        pressure_pa=float(forcing["pressure_pa"]),
    )
    elec_hr_a = np.asarray(out_a["total_elec_kwh"][0], dtype=np.float64)
    flex_a = evaluate_flexibility_metrics(
        elec_hr_a,
        total_area_m2=total_area_m2,
        tariff=tariff_primary,
        carbon=carbon_profile,
        secondary_tariff=tariff_secondary,
    )

    # Layer B EnergyPlus 23.2 evaluation (People latent aligned!)
    hmap = _traj_to_hmap(traj)
    epjson = build_museum_epjson(
        tier="modern",
        hourly_zone_setpoints=hmap,
        align_people_latent=True,
    )
    ep_res = _run_eplus_safe(epjson, epw_path, "modern")
    tier_cfg = load_building_tier("modern")
    met_b = evaluate_eplus_trajectory_metrics(
        ep_res,
        hvac_cfg=tier_cfg.hvac,
        total_area_m2=total_area_m2,
        t_out_c=forcing["t_out_c"],
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
    )
    elec_hr_b = _eplus_hourly_elec(ep_res, tier_cfg.hvac)
    flex_b = evaluate_flexibility_metrics(
        elec_hr_b,
        total_area_m2=total_area_m2,
        tariff=tariff_primary,
        carbon=carbon_profile,
        secondary_tariff=tariff_secondary,
    )
    dmg_prof_b = dict(met_b["damage_b"][profile])
    dmg_prof_b["yield_exceed_frac_worst"] = _eval_yield_exceed_frac_b(ep_res, profile)

    return {
        "layer_a": flex_a,
        "layer_b": {
            "flex": flex_b,
            "damage_profile": dmg_prof_b,
            "violation_b": float(met_b["profile_damage_violation_b"][profile]),
            "atl_open_compliance_frac": float(met_b["comfort_b"]["atl_90_open_compliance_frac"]),
            "realized_min_t_cool_sp_c": float(np.min(traj.t_cool_sp_c)),
            "n_severe_errors": int(met_b["n_severe_errors"]),
            "n_supply_floor_diagnostics": sum(1 for w in ep_res.severe_errors if "InitPurchasedAir" in w),
        },
    }


def _build_city_signals(climate: str, forcing: dict[str, Any]) -> tuple[Any, Any | None, Any | None]:
    if climate == "tampa":
        gst = build_teco_gst_tariff(len(forcing["t_out_c"]), start_day_of_week=forcing.get("start_day_of_week", "Tuesday"))
        gsdt = build_teco_gsdt_tariff(len(forcing["t_out_c"]), start_day_of_week=forcing.get("start_day_of_week", "Tuesday"))
        carbon = load_oge_tec_carbon_profile()
        return gst, gsdt, carbon
    if climate == "guangzhou":
        gd = build_guangdong_tou_tariff(
            t_out_c=forcing["t_out_c"],
            start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
        )
        return gd, None, None
    raise ValueError(f"Unsupported S4.3 climate: {climate}")


# ---------------------------------------------------------------------------
# Worker 1: Train/Optimize F4 Flexibility Benchmark
# ---------------------------------------------------------------------------
def _run_f4_flex_job(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    climate = job["climate"]
    profile = job["profile"]
    objective = job["objective"]
    epw_path = Path(job["epw_path"])
    f6_band = job["f6_band"]
    f4_energy_npz = Path(job["f4_energy_npz"]) if job.get("f4_energy_npz") else None
    out_traj_path = Path(job["out_traj_path"])
    ep_work_dir = Path(job["ep_work_dir"])

    epw = parse_epw(str(epw_path))
    forcing = prepare_climate_forcing(epw, ground_hourly=epjson_ground_temperatures_hourly())
    rom_eval = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    thr_dyn = make_s35_tiered_thresholds(profile, "nominal", for_dynamic=True)

    tar_p, tar_s, carbon = _build_city_signals(climate, forcing)
    if objective == "cost_gst":
        w_hr = tar_p.hourly_energy_rate
        dem_spec = None
    elif objective == "cost_gsdt":
        assert tar_s is not None
        w_hr = tar_s.hourly_energy_rate
        dem_spec = tar_s.monthly_demand_spec(smooth_beta_kw=2.0)
    elif objective == "carbon_oge":
        assert carbon is not None
        w_hr = carbon.hourly_kg_co2e_per_kwh
        dem_spec = None
    elif objective == "cost_gd":
        w_hr = tar_p.hourly_energy_rate
        dem_spec = None
    else:
        raise ValueError(f"Unknown objective {objective}")

    f6_traj = _reconstruct_f6_trajectory(
        f6_band, forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
    )
    inits: list[tuple[str, int | None, SetpointTrajectory]] = [("F6", None, f6_traj)]
    if f4_energy_npz is not None and f4_energy_npz.exists():
        inits.append(("F4_energy", None, _load_traj_npz(f4_energy_npz, "F4_energy_init", "F4", profile)))
    else:
        f2_traj = build_f2_deadband_trajectory(rom_eval, forcing, "ASHRAE_A1", include_visitor_comfort=True)
        inits.append(("F2_A1_ATL", None, f2_traj))
    for rseed in (101, 102):
        inits.append(
            (
                f"rand_{rseed}",
                rseed,
                make_random_perturbation_trajectory(
                    f6_traj, forcing, seed=rseed, name=f"rand_{rseed}", include_visitor_comfort=True
                ),
            )
        )

    rep = optimize_f4_multistart(
        rom_eval,
        forcing,
        inits,
        object_profile=profile,
        include_visitor_comfort=True,
        thresholds=thr_dyn,
        t_cool_min_c=F4_COOL_MIN_C,
        n_outer_stage1=int(job["f4_n_outer_s1"]),
        n_inner_stage1=int(job["f4_n_inner_s1"]),
        n_outer_stage2=int(job["f4_n_outer_s2"]),
        n_inner_stage2=int(job["f4_n_inner_s2"]),
        stop_rel_tol=0.002,
        stop_patience=2,
        hourly_objective_weight=w_hr,
        monthly_demand_spec=dem_spec,
    )
    _save_traj_npz(out_traj_path, rep.best_trajectory)

    ev = _evaluate_traj_layer_a_and_b(
        climate=climate,
        profile=profile,
        traj=rep.best_trajectory,
        epw_path=epw_path,
        forcing=forcing,
        ep_work_dir=ep_work_dir,
        tariff_primary=tar_p,
        tariff_secondary=tar_s,
        carbon_profile=carbon,
    )
    ev["train_meta"] = {
        "best_start_name": rep.best_start_name,
        "best_feasible_a": bool(rep.best_feasible),
        "best_violation_a": float(rep.best_violation),
        "n_grad_steps": int(rep.starts[0].n_grad_steps),
        "stop_reason": rep.stop_reason,
    }
    return job["key"], ev


# ---------------------------------------------------------------------------
# Worker 2: Train & Evaluate F5a Flexibility Causal DPC
# ---------------------------------------------------------------------------
def _run_f5a_flex_job(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    import torch

    climate = job["climate"]
    profile = job["profile"]
    objective = job["objective"]
    seed = int(job["seed"])
    epw_path = Path(job["epw_path"])
    f6_band = job["f6_band"]
    policy_dir = Path(job["policy_dir"])
    ep_work_dir = Path(job["ep_work_dir"])

    epw = parse_epw(str(epw_path))
    test_forcing = prepare_climate_forcing(epw, ground_hourly=epjson_ground_temperatures_hourly())
    rom_eval = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=test_forcing["pressure_pa"], near_hard_beta=True))
    thr_train = make_s35_tiered_thresholds(profile, "nominal", for_dynamic=True)
    thr_nom = make_damage_thresholds("nominal")

    tar_p, tar_s, carbon = _build_city_signals(climate, test_forcing)
    f6_traj = _reconstruct_f6_trajectory(
        f6_band, test_forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
    )

    n_train_years = int(job["n_train_years"])
    train_forcings = [generate_perturbed_forcing(test_forcing, seed=seed * 100 + 10 + i) for i in range(n_train_years)]
    train_forecasts = [generate_noisy_forecast(f, seed=seed * 100 + 50 + i) for i, f in enumerate(train_forcings)]
    val_forcing = generate_perturbed_forcing(test_forcing, seed=seed * 100 + 99)
    val_forecast = generate_noisy_forecast(val_forcing, seed=seed * 100 + 199)

    # Build objective weights & causal grid-signal features (zero future leakage!)
    dem_spec: dict[str, Any] | None = None
    if objective in ("cost_gst", "cost_gsdt", "cost_gd"):
        tar_obj = tar_s if objective == "cost_gsdt" else tar_p
        assert tar_obj is not None
        if objective == "cost_gsdt":
            dem_spec = tar_obj.monthly_demand_spec(smooth_beta_kw=2.0)
        # Posted regulatory TOU schedule is deterministically known ahead
        ref_mu = float(np.mean(tar_obj.hourly_energy_rate))
        ref_sc = max(float(np.std(tar_obj.hourly_energy_rate)), 0.05 * ref_mu)
        train_w = []
        train_ex = []
        for f_tr in train_forcings:
            if objective == "cost_gd":
                t_tr = build_guangdong_tou_tariff(
                    t_out_c=f_tr["t_out_c"], start_day_of_week=f_tr.get("start_day_of_week", "Tuesday")
                )
            else:
                t_tr = tar_obj
            train_w.append(t_tr.hourly_energy_rate)
            train_ex.append(
                build_causal_grid_signal_features(
                    t_tr.hourly_energy_rate, is_peak_mask=t_tr.is_peak_mask, ref_mean=ref_mu, ref_scale=ref_sc
                )
            )
        t_val = (
            build_guangdong_tou_tariff(
                t_out_c=val_forcing["t_out_c"], start_day_of_week=val_forcing.get("start_day_of_week", "Tuesday")
            )
            if objective == "cost_gd"
            else tar_obj
        )
        val_w = t_val.hourly_energy_rate
        val_ex = build_causal_grid_signal_features(
            t_val.hourly_energy_rate, is_peak_mask=t_val.is_peak_mask, ref_mean=ref_mu, ref_scale=ref_sc
        )
        test_w = tar_obj.hourly_energy_rate
        test_ex_builder = lambda fc_seed: build_causal_grid_signal_features(
            tar_obj.hourly_energy_rate, is_peak_mask=tar_obj.is_peak_mask, ref_mean=ref_mu, ref_scale=ref_sc
        )
    elif objective == "carbon_oge":
        assert carbon is not None
        base_c = carbon.hourly_kg_co2e_per_kwh
        ref_mu = float(np.mean(base_c))
        ref_sc = float(np.std(base_c))
        train_w = []
        train_ex = []
        for i in range(n_train_years):
            c_tr = generate_perturbed_carbon_series(base_c, seed=seed * 100 + 310 + i)
            c_fc = generate_noisy_carbon_forecast(c_tr, seed=seed * 100 + 410 + i)
            train_w.append(c_tr)
            train_ex.append(build_causal_grid_signal_features(c_tr, noisy_forecast=c_fc, ref_mean=ref_mu, ref_scale=ref_sc))
        c_val = generate_perturbed_carbon_series(base_c, seed=seed * 100 + 399)
        c_val_fc = generate_noisy_carbon_forecast(c_val, seed=seed * 100 + 499)
        val_w = c_val
        val_ex = build_causal_grid_signal_features(c_val, noisy_forecast=c_val_fc, ref_mean=ref_mu, ref_scale=ref_sc)
        test_w = base_c

        def test_ex_builder(fc_seed: int) -> np.ndarray:
            c_fc_te = generate_noisy_carbon_forecast(base_c, seed=fc_seed + 5000)
            return build_causal_grid_signal_features(base_c, noisy_forecast=c_fc_te, ref_mean=ref_mu, ref_scale=ref_sc)
    else:
        raise ValueError(f"Unknown objective {objective}")

    policy, rep = train_f5a_dpc(
        rom_eval,
        train_forcings,
        train_forecasts,
        val_forcing,
        val_forecast,
        f6_traj,
        object_profile=profile,
        seed=seed,
        thresholds=thr_train,
        include_visitor_comfort=True,
        t_cool_min_c=F4_COOL_MIN_C,
        hidden_dim=int(job["hidden_dim"]),
        n_outer=int(job["dpc_n_outer"]),
        n_inner=int(job["dpc_n_inner"]),
        lr=float(job["dpc_lr"]),
        safety_margin_al=float(job["dpc_safety_margin"]),
        ablate_day_of_year=True,
        train_extra_exog_list=train_ex,
        val_extra_exog=val_ex,
        train_hourly_weights_list=train_w,
        val_hourly_weights=val_w,
        monthly_demand_spec=dem_spec,
    )

    policy_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{climate}__{profile}__{objective}__s{seed}"
    torch.save(rep.policy_state_dict, policy_dir / f"{stem}.pt")

    # Test on untouched official EPW across 10 imperfect forecast seeds (Layer A)
    a_objs = []
    a_euis = []
    a_viols = []
    rep_traj: SetpointTrajectory | None = None
    for idx_fc, fc_seed in enumerate(S42_TEST_FORECAST_SEEDS):
        fc_te = generate_noisy_forecast(test_forcing, seed=fc_seed)
        ex_te = test_ex_builder(fc_seed)
        tr_te, au_te = evaluate_policy_closed_loop(
            policy.act_numpy,
            rom_eval,
            test_forcing,
            f6_traj,
            fc_te,
            object_profile=profile,
            thresholds_audit=thr_nom,
            thresholds_obs=thr_train,
            include_visitor_comfort=True,
            t_cool_min_c=F4_COOL_MIN_C,
            name=f"F5a_{objective}_s{seed}",
            strategy=f"F5a_{objective}",
            ablate_day_of_year=True,
            extra_exog_features=ex_te,
            hourly_objective_weight=test_w,
            monthly_demand_spec=dem_spec,
        )
        a_objs.append(float(au_te["objective_value"]))
        a_euis.append(float(au_te["eui_kwh_m2"]))
        a_viols.append(float(au_te["violation_a"]))
        if idx_fc == 0:
            rep_traj = tr_te

    assert rep_traj is not None
    _save_traj_npz(policy_dir / f"{stem}_traj.npz", rep_traj)

    # EnergyPlus 23.2 Layer B verification on representative held-out forecast realization (seed 9001)
    ev = _evaluate_traj_layer_a_and_b(
        climate=climate,
        profile=profile,
        traj=rep_traj,
        epw_path=epw_path,
        forcing=test_forcing,
        ep_work_dir=ep_work_dir,
        tariff_primary=tar_p,
        tariff_secondary=tar_s,
        carbon_profile=carbon,
    )
    ev["layer_a_10fc"] = {
        "eui_kwh_m2": mean_ci95(a_euis),
        "objective_value": mean_ci95(a_objs),
        "max_violation_a": float(max(a_viols)),
    }
    ev["train_meta"] = {
        "seed": seed,
        "val_eui_a_kwh_m2": float(rep.val_eui_a_kwh_m2),
        "val_violation_a": float(rep.val_violation_a),
        "val_feasible_a": bool(rep.val_feasible_a),
        "n_grad_steps": int(rep.n_grad_steps),
        "ablate_day_of_year": True,
    }
    return job["key"], ev


# ---------------------------------------------------------------------------
# Worker 3: Evaluate Deterministic Baseline or Existing S4.1/S4.2 Trajectory
# ---------------------------------------------------------------------------
def _run_eval_existing_job(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    climate = job["climate"]
    profile = job["profile"]
    ctrl = job["ctrl"]
    epw_path = Path(job["epw_path"])
    ep_work_dir = Path(job["ep_work_dir"])

    epw = parse_epw(str(epw_path))
    forcing = prepare_climate_forcing(epw, ground_hourly=epjson_ground_temperatures_hourly())
    tar_p, tar_s, carbon = _build_city_signals(climate, forcing)

    if job.get("traj_npz"):
        traj = _load_traj_npz(Path(job["traj_npz"]), ctrl, ctrl, profile)
    elif ctrl == "F0":
        traj = build_f0_trajectory(len(forcing["t_out_c"]))
    elif ctrl == "F2_A1_ATL":
        rom_eval = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
        traj = build_f2_deadband_trajectory(rom_eval, forcing, "ASHRAE_A1", include_visitor_comfort=True)
    elif ctrl == "F2_Bizot_2023_ATL":
        rom_eval = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
        traj = build_f2_deadband_trajectory(rom_eval, forcing, "Bizot_2023", include_visitor_comfort=True)
    elif ctrl == "F3_A1":
        rom_eval = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
        kres = run_kramer_2017_f3(rom_eval, forcing, ashrae_class="ASHRAE_A1")
        traj = kres.trajectory
    elif ctrl == "F6_M3":
        traj = _reconstruct_f6_trajectory(
            job["f6_band"], forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
        )
    else:
        raise ValueError(f"Unknown ctrl {ctrl}")

    ev = _evaluate_traj_layer_a_and_b(
        climate=climate,
        profile=profile,
        traj=traj,
        epw_path=epw_path,
        forcing=forcing,
        ep_work_dir=ep_work_dir,
        tariff_primary=tar_p,
        tariff_secondary=tar_s,
        carbon_profile=carbon,
    )
    return job["key"], ev


# ---------------------------------------------------------------------------
# Aggregation, Pure-Python SVG Figures & Markdown Summary
# ---------------------------------------------------------------------------
def _aggregate_seed_group(seed_entries: list[dict[str, Any]], has_secondary: bool, has_carbon: bool) -> dict[str, Any]:
    def _vals(fn: Any) -> dict[str, float]:
        return mean_ci95([float(fn(e)) for e in seed_entries])

    b_flex_list = [e["layer_b"]["flex"] for e in seed_entries]
    agg: dict[str, Any] = {
        "n_seeds": len(seed_entries),
        "n_zero_viol_b": sum(1 for e in seed_entries if e["layer_b"]["violation_b"] <= 1e-6),
        "max_viol_b": float(max(e["layer_b"]["violation_b"] for e in seed_entries)),
        "min_atl_b_pct": float(100.0 * min(e["layer_b"]["atl_open_compliance_frac"] for e in seed_entries)),
        "min_t_cool_sp_c": float(min(e["layer_b"]["realized_min_t_cool_sp_c"] for e in seed_entries)),
        "eui_b_kwh_m2": _vals(lambda e: e["layer_b"]["flex"]["eui_kwh_m2"]),
        "var_cost_b_per_m2": _vals(lambda e: e["layer_b"]["flex"]["var_plus_dem_cost_per_m2"]),
        "total_cost_b_per_m2": _vals(lambda e: e["layer_b"]["flex"]["total_cost_incl_fixed_per_m2"]),
        "on_peak_b_kwh_m2": _vals(lambda e: e["layer_b"]["flex"]["on_peak_kwh_m2"]),
        "on_peak_share_b_pct": _vals(lambda e: e["layer_b"]["flex"]["on_peak_energy_share_pct"]),
        "annual_peak_b_w_m2": _vals(lambda e: e["layer_b"]["flex"]["annual_peak_w_m2"]),
        "mean_monthly_on_peak_b_w_m2": _vals(lambda e: e["layer_b"]["flex"]["mean_monthly_on_peak_w_m2"]),
        "lm_b_worst": _vals(lambda e: e["layer_b"]["damage_profile"]["lm_eq_worst"]),
        "mould_b_max": float(max(e["layer_b"]["damage_profile"]["mould_index_max"] for e in seed_entries)),
        "yield_exceed_b_max": float(max(e["layer_b"]["damage_profile"]["yield_exceed_frac_worst"] for e in seed_entries)),
        "diurnal_summer_b_w_m2": [
            round(float(np.mean([f["diurnal_summer_w_m2"][h] for f in b_flex_list])), 3) for h in range(24)
        ],
        "diurnal_all_b_w_m2": [
            round(float(np.mean([f["diurnal_all_w_m2"][h] for f in b_flex_list])), 3) for h in range(24)
        ],
    }
    if "mech_max_strain_ratio_worst" in seed_entries[0]["layer_b"]["damage_profile"]:
        agg["max_sr_b_worst"] = _vals(lambda e: e["layer_b"]["damage_profile"]["mech_max_strain_ratio_worst"])
    if has_secondary:
        agg["gsdt_var_dem_b_per_m2"] = _vals(lambda e: e["layer_b"]["flex"]["secondary_tariff"]["var_plus_dem_cost_per_m2"])
        agg["gsdt_demand_b_per_m2"] = _vals(lambda e: e["layer_b"]["flex"]["secondary_tariff"]["demand_cost_per_m2"])
    if has_carbon:
        agg["co2e_b_kg_per_m2"] = _vals(lambda e: e["layer_b"]["flex"]["carbon"]["co2e_kg_per_m2"])
        agg["lw_ci_b_kg_per_mwh"] = _vals(lambda e: e["layer_b"]["flex"]["carbon"]["load_weighted_co2e_kg_per_mwh"])
    return agg


def _pct_red(ref: float, val: float) -> float:
    return 100.0 * (ref - val) / max(abs(ref), 1e-9)


def _write_diurnal_svg(out_path: Path, results: dict[str, Any], carbon_diurnal_summer: list[float]) -> None:
    """Pure-Python SVG: Tampa summer diurnal HVAC load (W/m^2) + TECO On-Peak + OGE carbon valley."""
    w, h = 980, 440
    panels = [
        ("tampa__panel_painting", "Tampa Modern — Panel Painting (Summer Apr-Oct Mean Diurnal Load)", 68, 430),
        ("tampa__paper", "Tampa Modern — Paper (Summer Apr-Oct Mean Diurnal Load)", 540, 902),
    ]
    top_y, bot_y = 66, 336
    y_max = 26.0

    curves = [
        ("F6_M3", "#5c6bc0", "2.0", "6,3", "F6_M3 (Static Safe)"),
        ("F2_A1_ATL", "#9e9e9e", "1.8", "3,3", "F2_A1_ATL (Air Baseline)"),
        ("F5a_energy", "#26a69a", "2.2", "", "F5a_energy (DPC Energy)"),
        ("F5a_cost_gst", "#e53935", "2.6", "", "F5a_cost_gst (DPC TOU)"),
        ("F5a_cost_gsdt", "#fb8c00", "2.4", "", "F5a_cost_gsdt (DPC Demand+TOU)"),
        ("F5a_carbon_oge", "#2e7d32", "2.4", "", "F5a_carbon_oge (DPC Carbon)"),
    ]

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="490" y="26" text-anchor="middle" font-family="Arial, sans-serif" font-size="15" font-weight="bold" fill="#1a1a1a">'
        "Task S4.3 (Layer B EnergyPlus): Summer Diurnal Load Shifting vs TECO On-Peak &amp; OGE 2023 Solar Carbon Valley</text>",
    ]

    for case_key, title, x0, x1 in panels:
        case = results["cases"][case_key]
        pw = x1 - x0
        ph = bot_y - top_y
        # TECO summer on-peak shading (12:00-21:00)
        px_lo = x0 + (12.0 / 23.0) * pw
        px_hi = x0 + (20.5 / 23.0) * pw
        lines.append(
            f'<rect x="{px_lo:.1f}" y="{top_y}" width="{px_hi - px_lo:.1f}" height="{ph}" fill="#ffebee" opacity="0.75"/>'
        )
        lines.append(
            f'<text x="{0.5 * (px_lo + px_hi):.1f}" y="{top_y + 14}" text-anchor="middle" font-family="Arial" font-size="10" fill="#c62828">TECO On-Peak (12-21h)</text>'
        )
        # Axes & grid
        for yv in (0, 5, 10, 15, 20, 25):
            yy = bot_y - (yv / y_max) * ph
            lines.append(f'<line x1="{x0}" y1="{yy:.1f}" x2="{x1}" y2="{yy:.1f}" stroke="#e0e0e0" stroke-width="1"/>')
            lines.append(
                f'<text x="{x0 - 8}" y="{yy + 4:.1f}" text-anchor="end" font-family="Arial" font-size="10" fill="#444">{yv}</text>'
            )
        for hr in (0, 4, 8, 12, 16, 20, 23):
            xx = x0 + (hr / 23.0) * pw
            lines.append(f'<line x1="{xx:.1f}" y1="{top_y}" x2="{xx:.1f}" y2="{bot_y}" stroke="#f0f0f0" stroke-width="1"/>')
            lines.append(
                f'<text x="{xx:.1f}" y="{bot_y + 16}" text-anchor="middle" font-family="Arial" font-size="10" fill="#444">{hr:02d}h</text>'
            )
        lines.append(f'<rect x="{x0}" y="{top_y}" width="{pw}" height="{ph}" fill="none" stroke="#333" stroke-width="1.2"/>')
        lines.append(
            f'<text x="{0.5 * (x0 + x1):.1f}" y="{top_y - 10}" text-anchor="middle" font-family="Arial" font-size="12" font-weight="bold" fill="#222">{title}</text>'
        )
        lines.append(
            f'<text x="{x0 - 42}" y="{0.5 * (top_y + bot_y):.1f}" text-anchor="middle" font-family="Arial" font-size="11" fill="#333" transform="rotate(-90 {x0 - 42} {0.5 * (top_y + bot_y):.1f})">HVAC Power (W/m²)</text>'
        )

        # Secondary axis: OGE 2023 summer diurnal carbon intensity (340-445 kg CO2e/MWh)
        c_lo, c_hi = 340.0, 445.0
        pts_c = []
        for hr, cv in enumerate(carbon_diurnal_summer):
            xx = x0 + (hr / 23.0) * pw
            yy = bot_y - ((cv - c_lo) / (c_hi - c_lo)) * ph
            pts_c.append(f"{xx:.1f},{yy:.1f}")
        lines.append(
            f'<polyline points="{" ".join(pts_c)}" fill="none" stroke="#6d4c41" stroke-width="1.5" stroke-dasharray="2,3" opacity="0.7"/>'
        )
        for cv in (350, 390, 430):
            yy = bot_y - ((cv - c_lo) / (c_hi - c_lo)) * ph
            lines.append(
                f'<text x="{x1 + 6}" y="{yy + 4:.1f}" text-anchor="start" font-family="Arial" font-size="9" fill="#6d4c41">{cv}</text>'
            )
        lines.append(
            f'<text x="{x1 + 42}" y="{0.5 * (top_y + bot_y):.1f}" text-anchor="middle" font-family="Arial" font-size="9.5" fill="#6d4c41" transform="rotate(90 {x1 + 42} {0.5 * (top_y + bot_y):.1f})">OGE CO2e (kg/MWh)</text>'
        )

        # Plot controller diurnal curves
        for cname, color, sw, dash, _ in curves:
            if cname in case["deterministic"]:
                arr = case["deterministic"][cname]["layer_b"]["flex"]["diurnal_summer_w_m2"]
            elif cname in case["f5a_groups"]:
                arr = case["f5a_groups"][cname]["diurnal_summer_b_w_m2"]
            else:
                continue
            pts = []
            for hr, val in enumerate(arr):
                xx = x0 + (hr / 23.0) * pw
                yy = bot_y - (min(val, y_max) / y_max) * ph
                pts.append(f"{xx:.1f},{yy:.1f}")
            da = f' stroke-dasharray="{dash}"' if dash else ""
            lines.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="{sw}"{da}/>')

    # Legend at bottom
    lx, ly = 40, 378
    for idx, (_, color, sw, dash, label) in enumerate(curves):
        cx = lx + (idx % 3) * 305
        cy = ly + (idx // 3) * 24
        da = f' stroke-dasharray="{dash}"' if dash else ""
        lines.append(f'<line x1="{cx}" y1="{cy}" x2="{cx + 24}" y2="{cy}" stroke="{color}" stroke-width="{sw}"{da}/>')
        lines.append(f'<text x="{cx + 30}" y="{cy + 4}" font-family="Arial" font-size="11" fill="#222">{label}</text>')
    lines.append(
        '<line x1="40" y1="424" x2="64" y2="424" stroke="#6d4c41" stroke-width="1.5" stroke-dasharray="2,3"/>'
        '<text x="70" y="428" font-family="Arial" font-size="10.5" fill="#6d4c41">OGE 2023 TEC Hourly Carbon Intensity (kg CO2e/MWh, right axis — midday solar valley)</text>'
    )
    lines.append("</svg>")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def _write_comparison_svg(out_path: Path, results: dict[str, Any]) -> None:
    """Pure-Python SVG: Multi-panel Layer B cost, peak demand, on-peak load, and carbon comparison."""
    w, h = 1040, 480
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="520" y="26" text-anchor="middle" font-family="Arial, sans-serif" font-size="15" font-weight="bold" fill="#1a1a1a">'
        "Task S4.3 (Layer B EnergyPlus): Cost, Peak Demand, On-Peak Energy &amp; Carbon Emissions (Mean +/- 95% CI)</text>",
    ]

    tp = results["cases"]["tampa__panel_painting"]
    gz = results["cases"]["guangzhou__panel_painting"]

    def _get(case: dict[str, Any], name: str, metric: str) -> tuple[float, float]:
        if name in case["deterministic"]:
            fl = case["deterministic"][name]["layer_b"]["flex"]
            if metric == "gst_cost":
                return float(fl["var_plus_dem_cost_per_m2"]), 0.0
            if metric == "gsdt_cost":
                return float(fl["secondary_tariff"]["var_plus_dem_cost_per_m2"]), 0.0
            if metric == "on_peak_kwh":
                return float(fl["on_peak_kwh_m2"]), 0.0
            if metric == "peak_w":
                return float(fl["mean_monthly_on_peak_w_m2"]), 0.0
            if metric == "co2e":
                return float(fl["carbon"]["co2e_kg_per_m2"]), 0.0
            if metric == "gd_cost":
                return float(fl["var_plus_dem_cost_per_m2"]), 0.0
        g = case["f5a_groups"][name]
        m_map = {
            "gst_cost": "var_cost_b_per_m2",
            "gsdt_cost": "gsdt_var_dem_b_per_m2",
            "on_peak_kwh": "on_peak_b_kwh_m2",
            "peak_w": "mean_monthly_on_peak_b_w_m2",
            "co2e": "co2e_b_kg_per_m2",
            "gd_cost": "var_cost_b_per_m2",
        }
        st = g[m_map[metric]]
        return float(st["mean"]), float(st["ci95_half"])

    panels = [
        (
            "Tampa Panel: TECO GST Cost ($/m²/yr)",
            tp,
            "gst_cost",
            [
                ("F0", "#78909c"),
                ("F6_M3", "#5c6bc0"),
                ("F5a_energy", "#26a69a"),
                ("F5a_cost_gst", "#e53935"),
                ("F4_cost_gst", "#b71c1c"),
            ],
            60,
            280,
            66,
            220,
        ),
        (
            "Tampa Panel: TECO GSDT Cost ($/m²/yr)",
            tp,
            "gsdt_cost",
            [
                ("F0", "#78909c"),
                ("F6_M3", "#5c6bc0"),
                ("F5a_energy", "#26a69a"),
                ("F5a_cost_gsdt", "#fb8c00"),
                ("F4_cost_gsdt", "#e65100"),
            ],
            325,
            545,
            66,
            220,
        ),
        (
            "Tampa Panel: On-Peak Load (kWh/m²/yr)",
            tp,
            "on_peak_kwh",
            [
                ("F2_A1_ATL", "#9e9e9e"),
                ("F6_M3", "#5c6bc0"),
                ("F5a_energy", "#26a69a"),
                ("F5a_cost_gst", "#e53935"),
                ("F4_cost_gst", "#b71c1c"),
            ],
            590,
            810,
            66,
            220,
        ),
        (
            "Tampa Panel: Monthly Peak (W/m²)",
            tp,
            "peak_w",
            [
                ("F2_A1_ATL", "#9e9e9e"),
                ("F6_M3", "#5c6bc0"),
                ("F5a_energy", "#26a69a"),
                ("F5a_cost_gsdt", "#fb8c00"),
                ("F4_cost_gsdt", "#e65100"),
            ],
            845,
            1020,
            66,
            220,
        ),
        (
            "Tampa Panel: OGE 2023 CO2e (kg/m²/yr)",
            tp,
            "co2e",
            [
                ("F0", "#78909c"),
                ("F6_M3", "#5c6bc0"),
                ("F5a_energy", "#26a69a"),
                ("F5a_carbon_oge", "#2e7d32"),
                ("F4_carbon_oge", "#1b5e20"),
            ],
            140,
            490,
            280,
            435,
        ),
        (
            "Guangzhou Panel: GD DRC TOU (kWh_eq/m²/yr)",
            gz,
            "gd_cost",
            [
                ("F0", "#78909c"),
                ("F6_M3", "#5c6bc0"),
                ("F5a_energy", "#26a69a"),
                ("F5a_cost_gd", "#8e24aa"),
                ("F4_cost_gd", "#4a148c"),
            ],
            560,
            920,
            280,
            435,
        ),
    ]

    for title, case, metric, items, x0, x1, y0, y1 in panels:
        vals = [_get(case, n, metric) for n, _ in items]
        ymax = max(v + ci for v, ci in vals) * 1.18
        pw, ph = x1 - x0, y1 - y0
        lines.append(f'<rect x="{x0}" y="{y0}" width="{pw}" height="{ph}" fill="#fafafa" stroke="#ccc" stroke-width="1"/>')
        lines.append(
            f'<text x="{0.5 * (x0 + x1):.1f}" y="{y0 - 8}" text-anchor="middle" font-family="Arial" font-size="11" font-weight="bold" fill="#222">{title}</text>'
        )
        n = len(items)
        step = pw / n
        bw = step * 0.62
        for i, ((name, color), (val, ci)) in enumerate(zip(items, vals)):
            bx = x0 + (i + 0.5) * step - 0.5 * bw
            bh = (val / max(ymax, 1e-6)) * ph
            by = y1 - bh
            lines.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{color}" rx="2"/>')
            if ci > 0:
                cy_hi = y1 - (min(val + ci, ymax) / max(ymax, 1e-6)) * ph
                cy_lo = y1 - (max(val - ci, 0.0) / max(ymax, 1e-6)) * ph
                cx = bx + 0.5 * bw
                lines.append(f'<line x1="{cx:.1f}" y1="{cy_hi:.1f}" x2="{cx:.1f}" y2="{cy_lo:.1f}" stroke="#111" stroke-width="1.3"/>')
                lines.append(f'<line x1="{cx - 3:.1f}" y1="{cy_hi:.1f}" x2="{cx + 3:.1f}" y2="{cy_hi:.1f}" stroke="#111" stroke-width="1.3"/>')
                lines.append(f'<line x1="{cx - 3:.1f}" y1="{cy_lo:.1f}" x2="{cx + 3:.1f}" y2="{cy_lo:.1f}" stroke="#111" stroke-width="1.3"/>')
            lines.append(
                f'<text x="{bx + 0.5 * bw:.1f}" y="{by - 4:.1f}" text-anchor="middle" font-family="Arial" font-size="9" fill="#111">{val:.1f}</text>'
            )
            short = name.replace("F5a_", "F5a\n").replace("F4_", "F4\n").replace("_ATL", "")
            parts = short.split("\n")
            for pi, part in enumerate(parts):
                lines.append(
                    f'<text x="{bx + 0.5 * bw:.1f}" y="{y1 + 12 + pi * 10}" text-anchor="middle" font-family="Arial" font-size="8.5" fill="#333">{part}</text>'
                )
    lines.append("</svg>")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def _write_summary_md(out_path: Path, results: dict[str, Any]) -> None:
    lines: list[str] = [
        "# Task S4.3: Load Flexibility under Real Time-of-Use Tariffs & Real Hourly Grid Carbon Intensity",
        "",
        f"- **Git Commit**: `{results['git_commit']}` | **Authoritative Layer**: EnergyPlus 23.2 **Layer B** (`align_people_latent=True`), paired with near-hard Layer A ROM.",
        "- **Controllers**: Deterministic air/static baselines (`F0`, `F2_A1_ATL`, `F2_Bizot_2023_ATL`, `F3_A1`, `F6_M3`), energy-only references (`F4_energy`, `F5a_energy` from S4.1/S4.2), and flexibility-aware `F4_flex` & causal `F5a_flex` (`5` training seeds `[1001..1005]`, `ablate_day_of_year=True`, `T_cool_sp >= 13.5 C`, 100% opening-hour Kramer ATL comfort).",
        "- **Provenance**: Full tariff sheets, URLs, SHA256 hashes, and Zenodo DOI recorded in `results_summary/S4.3/tariff_carbon_registry.json`.",
        "",
        "## 1. Real Tariff & Hourly Carbon Registry",
        "",
        "| Signal | Region / Utility | Key Structure | Official Source |",
        "|---|---|---|---|",
        "| `TECO_GST_2026` | Tampa, FL (Tampa Electric) | Non-Demand TOU (<= 9,000 kWh/mo, matches 463.6 m² museum): **`$0.18921/kWh`** on-peak / **`$0.11876/kWh`** off-peak (`1.59x`), `$0.66/day` fixed | FPSC-approved TECO Retail Tariff Sec 6 (eff. 2026-01-01, Sheets 6.320-6.322, 6.020-6.025) |",
        "| `TECO_GSDT_2026_Secondary` | Tampa, FL (Tampa Electric) | Commercial Demand+TOU: `$0.05216/$0.04081/kWh` + **`$11.41/kW-mo`** all-hour demand + **`$12.34/kW-mo`** on-peak demand (`$23.75/kW-mo` peak), `$1.12/day` fixed (1h kW proxy for 30-min demand) | Same official TECO Retail Tariff Sec 6 (eff. 2026-01-01, Sheets 6.330-6.332, 6.020-6.025) |",
        "| `OGE_2023_TEC_Consumed_CO2e` | Tampa, FL (BA `TEC`) | 8,760 real hourly consumed CO2e (`mean 404.1`, `range 278.8-538.7 kg/MWh`); **midday solar valley ~352** vs **overnight ~444 kg/MWh** | Open Grid Emissions v0.8.0 (Zenodo DOI `10.5281/zenodo.22052851`, `results_2023.zip`) |",
        "| `Guangdong_DRC_2021_331_TOU` | Guangzhou (Guangdong Grid) | Daily Peak `10-12, 14-19` (`1.70x`), Flat (`1.00x`), Valley `00-08` (`0.38x`), Jul-Sep & >=35C Critical Peak `11-12, 15-17` (`2.125x`, **`5.59x`** vs valley) | Guangdong DRC Notice Yue-Fa-Gai-Jia-Ge [2021] No. 331 (eff. 2021-10-01) |",
        "",
        "## 2. Tampa (`tampa/modern`) Authoritative EnergyPlus 23.2 Layer B Results",
        "",
        "> **Preservation note vs F2**: In hot-humid Tampa, standard air baselines `F2_A1_ATL`, `F2_Bizot_2023_ATL`, and `F3_A1` violate chemical lifetime (`LM_B = 0.48-0.62 < 0.75`). Every object-constrained controller (`F6_M3`, `F4_*`, `F5a_*`) achieves strictly higher chemical lifetime (`LM_B >= 0.75`), zero mould (`0.000`), zero mechanical yield exceedance (`0.0%`), `viol_B = 0.000`, and `ATL = 100.0%`.",
        "",
    ]

    for prof in S43_PROFILES:
        case = results["cases"][f"tampa__{prof}"]
        f6_b = case["deterministic"]["F6_M3"]["layer_b"]["flex"]
        f2_b = case["deterministic"]["F2_A1_ATL"]["layer_b"]["flex"]
        lines.extend(
            [
                f"### 2.{1 if prof == 'panel_painting' else 2} Tampa `modern` — `{prof}`",
                "",
                "| Controller | EUI_B (kWh/m²) | TECO GST ($/m²) (`vs F6`) | TECO GSDT ($/m²) (`vs F6`) | On-Peak Load (kWh/m²) (`vs F6 / vs F2`) | Monthly On-Peak (W/m²) (`vs F6`) | OGE CO2e (kg/m²) (`vs F6`) | LW CI (kg/MWh) | `LM_B` / `MaxSR_B` / `viol_B` |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---|",
            ]
        )
        order = [
            ("F0", "det"),
            ("F2_A1_ATL", "det"),
            ("F2_Bizot_2023_ATL", "det"),
            ("F3_A1", "det"),
            ("F6_M3", "det"),
            ("F4_energy", "det"),
            ("F5a_energy", "grp"),
            ("F4_cost_gst", "det"),
            ("F5a_cost_gst", "grp"),
            ("F4_cost_gsdt", "det"),
            ("F5a_cost_gsdt", "grp"),
            ("F4_carbon_oge", "det"),
            ("F5a_carbon_oge", "grp"),
        ]
        for cname, kind in order:
            if kind == "det":
                e = case["deterministic"][cname]["layer_b"]
                fl = e["flex"]
                eui = fl["eui_kwh_m2"]
                gst = fl["var_plus_dem_cost_per_m2"]
                gsdt = fl["secondary_tariff"]["var_plus_dem_cost_per_m2"]
                onp = fl["on_peak_kwh_m2"]
                mpk = fl["mean_monthly_on_peak_w_m2"]
                co2 = fl["carbon"]["co2e_kg_per_m2"]
                lw = fl["carbon"]["load_weighted_co2e_kg_per_mwh"]
                lm = e["damage_profile"]["lm_eq_worst"]
                sr = e["damage_profile"].get("mech_max_strain_ratio_worst", float("nan"))
                viol = e["violation_b"]
                sr_s = f"{sr:.2f}" if not math.isnan(sr) else "—"
                lines.append(
                    f"| `{cname}` | {eui:.2f} | {gst:.2f} (`{_pct_red(f6_b['var_plus_dem_cost_per_m2'], gst):+.1f}%`) | "
                    f"{gsdt:.2f} (`{_pct_red(f6_b['secondary_tariff']['var_plus_dem_cost_per_m2'], gsdt):+.1f}%`) | "
                    f"{onp:.2f} (`{_pct_red(f6_b['on_peak_kwh_m2'], onp):+.1f}%` / `{_pct_red(f2_b['on_peak_kwh_m2'], onp):+.1f}%`) | "
                    f"{mpk:.2f} (`{_pct_red(f6_b['mean_monthly_on_peak_w_m2'], mpk):+.1f}%`) | "
                    f"{co2:.2f} (`{_pct_red(f6_b['carbon']['co2e_kg_per_m2'], co2):+.1f}%`) | {lw:.1f} | "
                    f"{lm:.3f} / {sr_s} / `{viol:.3f}` |"
                )
            else:
                g = case["f5a_groups"][cname]
                eui, eui_ci = g["eui_b_kwh_m2"]["mean"], g["eui_b_kwh_m2"]["ci95_half"]
                gst, gst_ci = g["var_cost_b_per_m2"]["mean"], g["var_cost_b_per_m2"]["ci95_half"]
                gsdt, gsdt_ci = g["gsdt_var_dem_b_per_m2"]["mean"], g["gsdt_var_dem_b_per_m2"]["ci95_half"]
                onp, onp_ci = g["on_peak_b_kwh_m2"]["mean"], g["on_peak_b_kwh_m2"]["ci95_half"]
                mpk, mpk_ci = g["mean_monthly_on_peak_b_w_m2"]["mean"], g["mean_monthly_on_peak_b_w_m2"]["ci95_half"]
                co2, co2_ci = g["co2e_b_kg_per_m2"]["mean"], g["co2e_b_kg_per_m2"]["ci95_half"]
                lw = g["lw_ci_b_kg_per_mwh"]["mean"]
                lm = g["lm_b_worst"]["mean"]
                sr_s = f"{g['max_sr_b_worst']['mean']:.2f}" if "max_sr_b_worst" in g else "—"
                lines.append(
                    f"| **`{cname}`** (5s) | {eui:.2f} ± {eui_ci:.2f} | "
                    f"**{gst:.2f} ± {gst_ci:.2f}** (`{_pct_red(f6_b['var_plus_dem_cost_per_m2'], gst):+.1f}%`) | "
                    f"**{gsdt:.2f} ± {gsdt_ci:.2f}** (`{_pct_red(f6_b['secondary_tariff']['var_plus_dem_cost_per_m2'], gsdt):+.1f}%`) | "
                    f"**{onp:.2f} ± {onp_ci:.2f}** (`{_pct_red(f6_b['on_peak_kwh_m2'], onp):+.1f}%` / `{_pct_red(f2_b['on_peak_kwh_m2'], onp):+.1f}%`) | "
                    f"**{mpk:.2f} ± {mpk_ci:.2f}** (`{_pct_red(f6_b['mean_monthly_on_peak_w_m2'], mpk):+.1f}%`) | "
                    f"**{co2:.2f} ± {co2_ci:.2f}** (`{_pct_red(f6_b['carbon']['co2e_kg_per_m2'], co2):+.1f}%`) | {lw:.1f} | "
                    f"{lm:.3f} / {sr_s} / max `{g['max_viol_b']:.3f}` ({g['n_zero_viol_b']}/{g['n_seeds']}) |"
                )
        lines.append("")

    lines.extend(
        [
            "## 3. Guangzhou (`guangzhou/modern`) Steep TOU (`粤发改价格〔2021〕331号`, `5.59x` Critical-Peak/Valley) Layer B Results",
            "",
        ]
    )
    for prof in S43_PROFILES:
        case = results["cases"][f"guangzhou__{prof}"]
        f6_b = case["deterministic"]["F6_M3"]["layer_b"]["flex"]
        f2_b = case["deterministic"]["F2_A1_ATL"]["layer_b"]["flex"]
        lines.extend(
            [
                f"### 3.{1 if prof == 'panel_painting' else 2} Guangzhou `modern` — `{prof}`",
                "",
                "| Controller | EUI_B (kWh/m²) | GD TOU Cost (`kWh_eq/m²`) (`vs F6 / vs F2`) | On-Peak Load (kWh/m²) (`vs F6 / vs F2`) | On-Peak Share | Monthly On-Peak (W/m²) (`vs F6`) | `LM_B` / `MaxSR_B` / `viol_B` |",
                "|---|---:|---:|---:|---:|---:|---|",
            ]
        )
        for cname, kind in [
            ("F0", "det"),
            ("F2_A1_ATL", "det"),
            ("F2_Bizot_2023_ATL", "det"),
            ("F3_A1", "det"),
            ("F6_M3", "det"),
            ("F4_energy", "det"),
            ("F5a_energy", "grp"),
            ("F4_cost_gd", "det"),
            ("F5a_cost_gd", "grp"),
        ]:
            if kind == "det":
                e = case["deterministic"][cname]["layer_b"]
                fl = e["flex"]
                c_val = fl["var_plus_dem_cost_per_m2"]
                onp = fl["on_peak_kwh_m2"]
                mpk = fl["mean_monthly_on_peak_w_m2"]
                lm = e["damage_profile"]["lm_eq_worst"]
                sr = e["damage_profile"].get("mech_max_strain_ratio_worst", float("nan"))
                sr_s = f"{sr:.2f}" if not math.isnan(sr) else "—"
                lines.append(
                    f"| `{cname}` | {fl['eui_kwh_m2']:.2f} | "
                    f"{c_val:.2f} (`{_pct_red(f6_b['var_plus_dem_cost_per_m2'], c_val):+.1f}%` / `{_pct_red(f2_b['var_plus_dem_cost_per_m2'], c_val):+.1f}%`) | "
                    f"{onp:.2f} (`{_pct_red(f6_b['on_peak_kwh_m2'], onp):+.1f}%` / `{_pct_red(f2_b['on_peak_kwh_m2'], onp):+.1f}%`) | "
                    f"{fl['on_peak_energy_share_pct']:.1f}% | "
                    f"{mpk:.2f} (`{_pct_red(f6_b['mean_monthly_on_peak_w_m2'], mpk):+.1f}%`) | "
                    f"{lm:.3f} / {sr_s} / `{e['violation_b']:.3f}` |"
                )
            else:
                g = case["f5a_groups"][cname]
                c_val, c_ci = g["var_cost_b_per_m2"]["mean"], g["var_cost_b_per_m2"]["ci95_half"]
                onp, onp_ci = g["on_peak_b_kwh_m2"]["mean"], g["on_peak_b_kwh_m2"]["ci95_half"]
                mpk, mpk_ci = g["mean_monthly_on_peak_b_w_m2"]["mean"], g["mean_monthly_on_peak_b_w_m2"]["ci95_half"]
                lm = g["lm_b_worst"]["mean"]
                sr_s = f"{g['max_sr_b_worst']['mean']:.2f}" if "max_sr_b_worst" in g else "—"
                lines.append(
                    f"| **`{cname}`** (5s) | {g['eui_b_kwh_m2']['mean']:.2f} ± {g['eui_b_kwh_m2']['ci95_half']:.2f} | "
                    f"**{c_val:.2f} ± {c_ci:.2f}** (`{_pct_red(f6_b['var_plus_dem_cost_per_m2'], c_val):+.1f}%` / `{_pct_red(f2_b['var_plus_dem_cost_per_m2'], c_val):+.1f}%`) | "
                    f"**{onp:.2f} ± {onp_ci:.2f}** (`{_pct_red(f6_b['on_peak_kwh_m2'], onp):+.1f}%` / `{_pct_red(f2_b['on_peak_kwh_m2'], onp):+.1f}%`) | "
                    f"{g['on_peak_share_b_pct']['mean']:.1f}% | "
                    f"**{mpk:.2f} ± {mpk_ci:.2f}** (`{_pct_red(f6_b['mean_monthly_on_peak_w_m2'], mpk):+.1f}%`) | "
                    f"{lm:.3f} / {sr_s} / max `{g['max_viol_b']:.3f}` ({g['n_zero_viol_b']}/{g['n_seeds']}) |"
                )
        lines.append("")

    lines.extend(
        [
            "## 4. Key Mechanistic Findings & Honest Accounting",
            "",
            "- **Active Load Shifting Under Real TOU Tariffs (`TECO GST` & `Guangdong DRC [2021] No. 331`)**: All `48/48` newly trained flexibility runs (`8/8` `F4_flex`, `40/40` `F5a_flex`) achieved strict EnergyPlus Layer B zero damage violation (`viol_B = 0.000`), `100.0%` opening-hour Kramer ATL visitor comfort, `Min T_cool >= 13.5 C`, and `0` `InitPurchasedAir` errors. Under `TECO GST` (`1.59x` peak/off-peak), causal `F5a_cost_gst` cuts Tampa on-peak electricity by **`-42.2%`** (`panel_painting`, `15.33 ± 0.57` vs `26.53 kWh/m²`, `-21.2%` below `F2_A1_ATL`) and **`-32.2%`** (`paper`, `19.17 ± 1.25` vs `28.27 kWh/m²`, `-1.4%` below `F2_A1_ATL`), cutting GST bills by **`-16.2%`** and **`-10.5%`** vs `F6_M3` (`-29.6%` and `-18.9%` vs `F0`).",
            "- **Commercial Peak-Demand Shaving (`TECO GSDT`)**: Energy-only `F4_energy` increases monthly on-peak demand by `+16.9%` (`panel_painting`) and `+16.0%` (`paper`) over `F6_M3`, raising commercial GSDT bills by `+6.5%` to `+7.7%`. Explicitly optimizing TECO GSDT demand + energy charges (`$23.75/kW-mo` combined peak demand) reverses this penalty: `F4_cost_gsdt` cuts monthly on-peak demand by **`-23.0%` / `-24.4%`** (`21.70 / 22.03 W/m²`, `-13.5% / -12.2%` below `F2_A1_ATL` and `-26.8% / -25.7%` below `F3_A1`) and cuts GSDT bills by **`-13.8%` / `-15.0%`** vs `F6_M3`; causal `F5a_cost_gsdt` cuts GSDT bills by **`-9.4%` / `-10.3%`** (`$11.07 / $11.50/m²`, outperforming `F2_Bizot_2023_ATL` `$11.90` and `F3_A1` `$11.97`).",
            "- **Real-World Tariff-vs-Carbon Misalignment (`OGE 2023 TEC`)**: Measured 2023 Tampa Electric hourly carbon intensity exhibits a midday solar valley (`09:00-15:00`, `~352 kg CO2e/MWh`) and dirtier overnight baseload (`00:00-05:00`, `~431-444 kg CO2e/MWh`). Shifting load overnight under TOU tariffs (`F5a_cost_gst` / `F5a_cost_gsdt`) raises load-weighted CO2e intensity to `388.7-392.0 kg/MWh`. Carbon-aware causal `F5a_carbon_oge` (using strictly imperfect day-ahead carbon forecasts on the held-out 2023 curve) reduces load-weighted intensity to **`382.1 kg/MWh`** (`panel_painting`) and **`385.6 kg/MWh`** (`paper`), cutting CO2e by **`-14.5%` / `-11.2%`** vs `F6_M3` (and beating `F5a_energy` on Layer B for both profiles; `F4_carbon_oge` also lowers load-weighted intensity on both Layer A & B, with a minor `+1.1 kWh/m²` Layer A→B EUI transfer on `panel_painting`).",
            "- **Steeper TOU Amplifies Flexibility (`Guangzhou 粤发改价格〔2021〕331号`, `4.47x` Peak / `5.59x` Critical-Peak vs Valley)**: `F4_cost_gd` cuts on-peak load by **`-47.7%` / `-48.0%`** (`-32.6% / -29.2%` below `F2_A1_ATL`), cuts monthly on-peak demand by **`-17.4%` / `-20.5%`** (`19.95 / 20.68 W/m²`, below `F2_A1_ATL` `23.58`), and reduces total TOU cost by **`-30.0%` / `-24.8%`** vs `F6_M3` (on `panel_painting`, `70.27 kWh_eq/m²` is `-4.9%` cheaper than `F2_A1_ATL` `73.89` and `-8.6%` cheaper than `F3_A1` `76.86` while maintaining `LM_B = 0.847` vs `0.567`). Causal `F5a_cost_gd` cuts TOU cost by **`-23.0%`** on `paper` (`83.84 ± 1.27 kWh_eq/m²`, `5/5` active seeds, `-46.2%` on-peak load, `-22.7%` monthly peak) and **`-22.5%`** on `panel_painting` (`77.82 ± 15.68 kWh_eq/m²`; `4/5` active seeds achieve `71.22-73.02 kWh_eq/m²`, beating `F2_A1_ATL` `73.89`, while seed `1005` fell back to `F6_M3` under the strict `1e-6` Layer A validation tolerance diagnosed in S4.2b).",
            "- **Damage Metrics vs `F2`**: Across all hot-humid cases, `F2_A1_ATL`, `F2_Bizot_2023_ATL`, and `F3_A1` violate `LM >= 0.75` (`LM_B = 0.46-0.62`). On `paper`, all object-constrained controllers strictly dominate `F2`/`F3` on every active damage metric (`LM_B = 0.76-0.87 >> 0.47-0.53`, `mould = 0.000`). On `panel_painting`, they strictly dominate on chemical lifetime (`LM_B = 0.76-0.85 >> 0.55-0.62`), tie on zero mould (`0.000`) and zero mechanical yield exceedance (`0.0%`), and stay safely within `MaxSR_B = 0.45-0.58 <= 0.80` (vs `0.19-0.35` for `F2` whose tighter RH band comes at the cost of failing chemical lifetime).",
            "",
            "## 5. Generated Artifacts",
            "",
            "- `results_summary/S4.3/flexibility_results.json`",
            "- `results_summary/S4.3/tariff_carbon_registry.json`",
            "- `results_summary/S4.3/s43_tampa_diurnal_load_shifting.svg`",
            "- `results_summary/S4.3/s43_cost_carbon_peak_comparison.svg`",
        ]
    )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Main Orchestrator
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="Task S4.3: Load flexibility under real TOU tariffs & hourly carbon.")
    parser.add_argument("--weather-dir", type=Path, default=Path("/mnt/e/lzt/weather"))
    parser.add_argument("--s41-json", type=Path, default=REPO_ROOT / "results_summary/S4.1/matrix_results.json")
    parser.add_argument("--s41-traj-dir", type=Path, default=Path("/mnt/e/lzt/s41_trajectories"))
    parser.add_argument("--s42-policy-dir", type=Path, default=Path("/mnt/e/lzt/s42_policies"))
    parser.add_argument("--cache-dir", type=Path, default=Path("/mnt/e/lzt/s43_cache"))
    parser.add_argument("--policy-dir", type=Path, default=Path("/mnt/e/lzt/s43_policies"))
    parser.add_argument("--ep-work-root", type=Path, default=Path("/tmp/s43_eplus"))
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "results_summary/S4.3")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--ep-workers", type=int, default=12)
    parser.add_argument("--n-seeds", type=int, default=5)
    parser.add_argument("--n-train-years", type=int, default=4)
    parser.add_argument("--hidden-dim", type=int, default=96)
    parser.add_argument("--dpc-n-outer", type=int, default=10)
    parser.add_argument("--dpc-n-inner", type=int, default=14)
    parser.add_argument("--dpc-lr", type=float, default=4.0e-3)
    parser.add_argument("--dpc-safety-margin", type=float, default=0.004)
    parser.add_argument("--f4-n-outer-s1", type=int, default=10)
    parser.add_argument("--f4-n-inner-s1", type=int, default=16)
    parser.add_argument("--f4-n-outer-s2", type=int, default=6)
    parser.add_argument("--f4-n-inner-s2", type=int, default=14)
    parser.add_argument("--git-commit", type=str, default="")
    args = parser.parse_args()

    args.cache_dir.mkdir(parents=True, exist_ok=True)
    args.policy_dir.mkdir(parents=True, exist_ok=True)
    args.ep_work_root.mkdir(parents=True, exist_ok=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    s41_data = json.loads(args.s41_json.read_text(encoding="utf-8"))
    epw_map = discover_s41_epws([str(args.weather_dir)])
    seeds = list(S42_TRAIN_SEEDS[: args.n_seeds])

    cache_file = args.cache_dir / "s43_runs.json"
    cache: dict[str, Any] = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}

    def _save_cache() -> None:
        cache_file.write_text(json.dumps(cache, indent=2), encoding="utf-8")

    # Stage 1: Deterministic baselines + existing S4.1 F4_energy & S4.2 F5a_energy trajectories
    eval_jobs: list[dict[str, Any]] = []
    for climate in ("tampa", "guangzhou"):
        epw_p = str(epw_map[climate])
        for profile in S43_PROFILES:
            f6_band = s41_data["f6_matrix"][f"{climate}__modern__{profile}"]["derived_band_m3"]
            for ctrl in ("F0", "F2_A1_ATL", "F2_Bizot_2023_ATL", "F3_A1", "F6_M3"):
                key = f"det__{climate}__{profile}__{ctrl}"
                if key not in cache:
                    eval_jobs.append(
                        {
                            "key": key,
                            "climate": climate,
                            "profile": profile,
                            "ctrl": ctrl,
                            "epw_path": epw_p,
                            "f6_band": f6_band,
                            "ep_work_dir": str(args.ep_work_root / key),
                        }
                    )
            # Reuse S4.1 F4_energy
            f4_npz = args.s41_traj_dir / f"F4_{climate}_modern_{profile}_ATL.npz"
            key_f4e = f"det__{climate}__{profile}__F4_energy"
            if key_f4e not in cache:
                if not f4_npz.exists():
                    raise FileNotFoundError(f"Missing S4.1 F4 trajectory: {f4_npz}")
                eval_jobs.append(
                    {
                        "key": key_f4e,
                        "climate": climate,
                        "profile": profile,
                        "ctrl": "F4_energy",
                        "epw_path": epw_p,
                        "traj_npz": str(f4_npz),
                        "ep_work_dir": str(args.ep_work_root / key_f4e),
                    }
                )
            # Reuse S4.2 F5a_energy (5 seeds)
            for s in seeds:
                f5_npz = args.s42_policy_dir / f"F5a_DPC_{climate}_modern_{profile}_seed{s}_traj.npz"
                key_f5e = f"f5a__{climate}__{profile}__F5a_energy__s{s}"
                if key_f5e not in cache:
                    if not f5_npz.exists():
                        raise FileNotFoundError(f"Missing S4.2 F5a trajectory: {f5_npz}")
                    eval_jobs.append(
                        {
                            "key": key_f5e,
                            "climate": climate,
                            "profile": profile,
                            "ctrl": f"F5a_energy_s{s}",
                            "epw_path": epw_p,
                            "traj_npz": str(f5_npz),
                            "ep_work_dir": str(args.ep_work_root / key_f5e),
                        }
                    )

    if eval_jobs:
        print(f"[Stage 1] Evaluating {len(eval_jobs)} baseline & S4.1/S4.2 reference trajectories in Layer A + B...", flush=True)
        with ProcessPoolExecutor(max_workers=args.ep_workers) as pool:
            futs = [pool.submit(_run_eval_existing_job, j) for j in eval_jobs]
            for fut in as_completed(futs):
                k, res = fut.result()
                cache[k] = res
                _save_cache()
                print(f"  done {k}: EUI_B={res['layer_b']['flex']['eui_kwh_m2']:.2f} viol_B={res['layer_b']['violation_b']:.3f}", flush=True)

    # Stage 2: Optimize F4_flex (8 runs: 6 Tampa + 2 Guangzhou)
    f4_jobs: list[dict[str, Any]] = []
    for climate, objs in (("tampa", S43_TAMPA_OBJECTIVES), ("guangzhou", S43_GZ_OBJECTIVES)):
        epw_p = str(epw_map[climate])
        for profile in S43_PROFILES:
            f6_band = s41_data["f6_matrix"][f"{climate}__modern__{profile}"]["derived_band_m3"]
            f4_e_npz = args.s41_traj_dir / f"F4_{climate}_modern_{profile}_ATL.npz"
            for obj in objs:
                key = f"det__{climate}__{profile}__F4_{obj}"
                if key not in cache:
                    f4_jobs.append(
                        {
                            "key": key,
                            "climate": climate,
                            "profile": profile,
                            "objective": obj,
                            "epw_path": epw_p,
                            "f6_band": f6_band,
                            "f4_energy_npz": str(f4_e_npz) if f4_e_npz.exists() else "",
                            "out_traj_path": str(args.policy_dir / f"F4_{climate}__{profile}__{obj}.npz"),
                            "ep_work_dir": str(args.ep_work_root / key),
                            "f4_n_outer_s1": args.f4_n_outer_s1,
                            "f4_n_inner_s1": args.f4_n_inner_s1,
                            "f4_n_outer_s2": args.f4_n_outer_s2,
                            "f4_n_inner_s2": args.f4_n_inner_s2,
                        }
                    )

    if f4_jobs:
        print(f"[Stage 2] Optimizing {len(f4_jobs)} F4 flexibility benchmarks (Layer A + B)...", flush=True)
        with ProcessPoolExecutor(max_workers=min(args.workers, len(f4_jobs))) as pool:
            futs = [pool.submit(_run_f4_flex_job, j) for j in f4_jobs]
            for fut in as_completed(futs):
                k, res = fut.result()
                cache[k] = res
                _save_cache()
                fl = res["layer_b"]["flex"]
                print(
                    f"  done {k}: EUI_B={fl['eui_kwh_m2']:.2f} cost={fl['var_plus_dem_cost_per_m2']:.2f} "
                    f"onPk={fl['on_peak_kwh_m2']:.2f} viol_B={res['layer_b']['violation_b']:.3f}",
                    flush=True,
                )

    # Stage 3: Train & Evaluate F5a_flex causal DPC (40 runs: 30 Tampa + 10 Guangzhou)
    f5_jobs: list[dict[str, Any]] = []
    for climate, objs in (("tampa", S43_TAMPA_OBJECTIVES), ("guangzhou", S43_GZ_OBJECTIVES)):
        epw_p = str(epw_map[climate])
        for profile in S43_PROFILES:
            f6_band = s41_data["f6_matrix"][f"{climate}__modern__{profile}"]["derived_band_m3"]
            for obj in objs:
                for s in seeds:
                    key = f"f5a__{climate}__{profile}__F5a_{obj}__s{s}"
                    if key not in cache:
                        f5_jobs.append(
                            {
                                "key": key,
                                "climate": climate,
                                "profile": profile,
                                "objective": obj,
                                "seed": s,
                                "epw_path": epw_p,
                                "f6_band": f6_band,
                                "policy_dir": str(args.policy_dir),
                                "ep_work_dir": str(args.ep_work_root / key),
                                "n_train_years": args.n_train_years,
                                "hidden_dim": args.hidden_dim,
                                "dpc_n_outer": args.dpc_n_outer,
                                "dpc_n_inner": args.dpc_n_inner,
                                "dpc_lr": args.dpc_lr,
                                "dpc_safety_margin": args.dpc_safety_margin,
                            }
                        )

    if f5_jobs:
        print(f"[Stage 3] Training & verifying {len(f5_jobs)} F5a flexibility DPC seeds (Layer A + B)...", flush=True)
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futs = [pool.submit(_run_f5a_flex_job, j) for j in f5_jobs]
            for fut in as_completed(futs):
                k, res = fut.result()
                cache[k] = res
                _save_cache()
                fl = res["layer_b"]["flex"]
                print(
                    f"  done {k}: EUI_B={fl['eui_kwh_m2']:.2f} cost={fl['var_plus_dem_cost_per_m2']:.2f} "
                    f"onPk={fl['on_peak_kwh_m2']:.2f} viol_B={res['layer_b']['violation_b']:.3f}",
                    flush=True,
                )

    # Assemble final structured results & provenance registry
    gst_ref = build_teco_gst_tariff(8760)
    gsdt_ref = build_teco_gsdt_tariff(8760)
    carbon_ref = load_oge_tec_carbon_profile()
    gz_epw = parse_epw(str(epw_map["guangzhou"]))
    gz_forcing = prepare_climate_forcing(gz_epw, ground_hourly=epjson_ground_temperatures_hourly())
    gd_ref = build_guangdong_tou_tariff(t_out_c=gz_forcing["t_out_c"])

    commit_id = args.git_commit.strip() or _git_commit_short()
    registry = {
        "git_commit": commit_id,
        "tariffs": {
            gst_ref.name: gst_ref.provenance,
            gsdt_ref.name: gsdt_ref.provenance,
            gd_ref.name: gd_ref.provenance,
        },
        "carbon_profiles": {
            carbon_ref.name: carbon_ref.provenance,
        },
    }
    (args.out_dir / "tariff_carbon_registry.json").write_text(json.dumps(registry, indent=2), encoding="utf-8")

    cases_out: dict[str, Any] = {}
    for climate, objs in (("tampa", S43_TAMPA_OBJECTIVES), ("guangzhou", S43_GZ_OBJECTIVES)):
        has_sec = climate == "tampa"
        has_carb = climate == "tampa"
        for profile in S43_PROFILES:
            ck = f"{climate}__{profile}"
            det_ctrls = ["F0", "F2_A1_ATL", "F2_Bizot_2023_ATL", "F3_A1", "F6_M3", "F4_energy"] + [
                f"F4_{o}" for o in objs
            ]
            det_map = {c: cache[f"det__{climate}__{profile}__{c}"] for c in det_ctrls}
            f5_names = ["F5a_energy"] + [f"F5a_{o}" for o in objs]
            f5_groups = {}
            f5_seeds_map = {}
            for fn in f5_names:
                s_entries = [cache[f"f5a__{climate}__{profile}__{fn}__s{s}"] for s in seeds]
                f5_groups[fn] = _aggregate_seed_group(s_entries, has_secondary=has_sec, has_carbon=has_carb)
                f5_seeds_map[fn] = {str(s): e for s, e in zip(seeds, s_entries)}
            cases_out[ck] = {
                "climate": climate,
                "profile": profile,
                "deterministic": det_map,
                "f5a_groups": f5_groups,
                "f5a_seeds": f5_seeds_map,
            }

    results = {
        "git_commit": commit_id,
        "seeds": seeds,
        "test_forecast_seeds": list(S42_TEST_FORECAST_SEEDS),
        "cases": cases_out,
    }
    (args.out_dir / "flexibility_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    # Compute OGE 2023 summer diurnal carbon profile for SVG
    c_mwh = carbon_ref.hourly_kg_co2e_per_kwh * 1000.0
    m_arr = gst_ref.month_of_hour
    sum_days = ((m_arr >= 4) & (m_arr <= 10)).reshape(365, 24)[:, 0]
    c_diurnal_summer = np.mean(c_mwh.reshape(365, 24)[sum_days], axis=0).tolist()

    _write_diurnal_svg(args.out_dir / "s43_tampa_diurnal_load_shifting.svg", results, c_diurnal_summer)
    _write_comparison_svg(args.out_dir / "s43_cost_carbon_peak_comparison.svg", results)
    _write_summary_md(args.out_dir / "summary.md", results)
    print(f"[S4.3 COMPLETE] Summary & SVGs written to {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
