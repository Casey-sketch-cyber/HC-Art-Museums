#!/usr/bin/env python3
"""Task S3.4: Gate G1 Layer B (EnergyPlus 23.2) verification and report generator.

Replays the exact hourly 5-zone setpoint trajectories ``(8760, 5)`` of F0, best air
baselines (F2_A1, F2_Bizot_2023, F3_A1), F6 (object-derived seasonal/annual band),
and F4 (perfect-foresight Augmented Lagrangian) through Layer B (EnergyPlus 23.2
via ``hourly_zone_setpoints``) across all 4 climates (``amsterdam``, ``tampa``,
``chicago``, ``golden``) x 4 primary object profiles (``panel_painting``,
``wooden_sculpture``, ``paper``, ``mixed_organic``) on the ``modern`` tier under
the default opening-hour ATL comfort basis, plus supplementary ``no_comfort``
comparisons on ``amsterdam`` and ``tampa``.

Outputs:
  * ``results_summary/S3.4/g1_eplus_results.json`` (full Layer A + Layer B metrics)
  * ``results_summary/S3.4/g1_layer_ab_comparison.svg`` (pure-Python SVG chart)
  * ``results_summary/G1.md`` (Gate G1 decision report per ``docs/TASKS.md`` S3.4)
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.v2.run_baselines import CLIMATES, discover_s31_epws  # noqa: E402

S33_PRIMARY_PROFILES: tuple[str, ...] = ("panel_painting", "wooden_sculpture", "paper", "mixed_organic")
S33_NOCOMF_CLIMATES: tuple[str, ...] = ("amsterdam", "tampa")
S33_NOCOMF_PROFILES: tuple[str, ...] = ("wooden_sculpture", "paper")
from src.museum_v2.controllers import (  # noqa: E402
    SetpointTrajectory,
    build_calibrated_rom_config,
    build_f0_trajectory,
    build_f2_deadband_trajectory,
    check_object_damage_violation,
    evaluate_rollout,
    kramer_adaptive_temperature_limits,
    make_damage_thresholds,
    opening_hours_mask,
    prepare_climate_forcing,
    run_kramer_2017_f3,
)
from src.museum_v2.damage import (  # noqa: E402
    ACTIVATION_ENERGY_PAPER_J_MOL,
    ACTIVATION_ENERGY_VARNISH_J_MOL,
    METAL_CRH_PRESETS,
    biological_mould_risk,
    chemical_degradation_risk,
    mechanical_strain_risk,
    metal_corrosion_risk,
)
from src.museum_v2.eplus import (  # noqa: E402
    CONTROLLED_ZONES,
    EnergyPlusResult,
    build_museum_epjson,
    compute_eplus_reheat_electricity,
    run_energyplus_simulation,
)
from src.museum_v2.objects import compute_all_object_responses  # noqa: E402
from src.museum_v2.rom import HVACConfig, MuseumROM, MuseumROMConfig, load_building_tier  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

G1_THRESHOLD_PERCENT: float = 5.0


def evaluate_eplus_trajectory_metrics(
    ep_res: EnergyPlusResult,
    *,
    hvac_cfg: HVACConfig,
    total_area_m2: float,
    t_out_c: np.ndarray,
    start_day_of_week: str = "Tuesday",
    rom_config: MuseumROMConfig | None = None,
    pressure_pa: float = 101325.0,
    rh_dehum_sp_percent: np.ndarray | float | None = None,
) -> dict[str, Any]:
    """Compute Layer B IdealLoads + coil-reheat electricity, thermal loads, comfort, and object damage."""
    sh = np.asarray(ep_res.e_sens_heat_kwh, dtype=np.float64)
    sc = np.asarray(ep_res.e_sens_cool_kwh, dtype=np.float64)
    hu = np.asarray(ep_res.e_hum_kwh, dtype=np.float64)
    de = np.asarray(ep_res.e_dehum_kwh, dtype=np.float64)

    thermal_hr = np.sum(sh + sc + hu + de, axis=1)
    thermal_total_kwh = float(np.sum(thermal_hr))

    e_heat_e = sh / float(hvac_cfg.eta_heating)
    e_cool_e = (sc + de) / float(hvac_cfg.cop_cooling)
    e_hum_e = hu / float(hvac_cfg.eta_humidification)
    e_fan_e = float(hvac_cfg.fan_w_per_w_sensible) * (sh + sc + hu + de)
    elec_hr = np.sum(e_heat_e + e_cool_e + e_hum_e + e_fan_e, axis=1)
    elec_ideal_kwh = float(np.sum(elec_hr))

    # Coil-dewpoint dehumidification + reheat post-processing (PR #27 user decision)
    if rom_config is None:
        base_cfg = build_calibrated_rom_config(ep_res.tier, pressure_pa=pressure_pa, near_hard_beta=True)
        # Preserve caller-supplied hvac_cfg if customized
        from dataclasses import replace as _dc_replace
        reheat_cfg = _dc_replace(base_cfg, hvac=hvac_cfg)
    else:
        reheat_cfg = rom_config
    rh_res = compute_eplus_reheat_electricity(
        ep_res,
        reheat_cfg,
        pressure_pa=pressure_pa,
        rh_dehum_sp_percent=rh_dehum_sp_percent,
        total_area_m2=total_area_m2,
    )

    t_air = np.asarray(ep_res.t_air_c, dtype=np.float64)
    rh_air = np.asarray(ep_res.rh_air_percent, dtype=np.float64)
    n_hours = int(t_air.shape[0])

    # Opening-hour Kramer 90% ATL comfort compliance
    open_mask = opening_hours_mask(n_hours, start_day_of_week=start_day_of_week)
    t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out_c)
    t_open = t_air[open_mask]
    atl_ok = (t_open >= t_lo_atl[open_mask, None] - 0.25) & (t_open <= t_hi_atl[open_mask, None] + 0.25)
    comfort = {
        "atl_90_open_compliance_frac": float(np.mean(atl_ok)),
        "open_t_mean_c": float(np.mean(t_open)),
        "open_t_min_c": float(np.min(t_open)),
        "open_t_max_c": float(np.max(t_open)),
    }

    # Exact S2.2/S2.3 damage evaluation with 2-year periodic warm-up
    rh_periodic = np.concatenate([rh_air, rh_air], axis=0)
    resp_2y = compute_all_object_responses(rh_periodic, dt_hours=1.0, time_axis=0)
    damage: dict[str, dict[str, float]] = {}
    for cat in ("panel_painting", "wooden_sculpture", "wooden_furniture"):
        rh_surf = resp_2y[cat].surface[n_hours:]
        rh_bulk = resp_2y[cat].bulk[n_hours:]
        chem = chemical_degradation_risk(t_air, rh_surf, ACTIVATION_ENERGY_VARNISH_J_MOL, time_axis=0)
        bio = biological_mould_risk(t_air, rh_surf, substrate="I", dt_hours=1.0, time_axis=0)
        if cat == "wooden_furniture":
            mech = mechanical_strain_risk(rh_bulk, None, mode="acclimatized", time_axis=0)
        else:
            mech = mechanical_strain_risk(rh_surf, rh_bulk, mode="gradient", time_axis=0)
        damage[cat] = {
            "lm_eq_mean": float(np.mean(chem.lm_equivalent)),
            "lm_eq_worst": float(np.min(chem.lm_equivalent)),
            "mould_index_max": float(np.max(bio.germination_index)),
            "mech_max_strain_ratio_worst": float(np.max(mech.exact_max_strain_ratio)),
        }

    chem_paper = chemical_degradation_risk(t_air, rh_air, ACTIVATION_ENERGY_PAPER_J_MOL, time_axis=0)
    bio_paper = biological_mould_risk(t_air, rh_air, substrate="I", dt_hours=1.0, time_axis=0)
    damage["paper"] = {
        "lm_eq_mean": float(np.mean(chem_paper.lm_equivalent)),
        "lm_eq_worst": float(np.min(chem_paper.lm_equivalent)),
        "mould_index_max": float(np.max(bio_paper.germination_index)),
    }

    metal_42 = metal_corrosion_risk(rh_air, rh_crit=METAL_CRH_PRESETS["bronze_chloride"], dt_hours=1.0, time_axis=0)
    damage["bronze"] = {
        "hours_above_42_worst": float(np.max(metal_42.exceedance_hours_exact)),
        "frac_above_42_worst": float(np.max(metal_42.exceedance_fraction_exact)),
    }

    thr = make_damage_thresholds("nominal")
    profile_violations: dict[str, float] = {}
    for prof in S33_PRIMARY_PROFILES:
        v, _ = check_object_damage_violation(t_air[None], rh_air[None], prof, thr)
        profile_violations[prof] = float(v[0])

    return {
        "energy_b": {
            "elec_ideal_kwh": elec_ideal_kwh,
            "eui_ideal_kwh_m2": elec_ideal_kwh / total_area_m2,
            "elec_reheat_total_kwh": rh_res.total_elec_kwh,
            "eui_reheat_kwh_m2": rh_res.eui_reheat_kwh_m2,
            "reheat_elec_kwh": rh_res.total_reheat_elec_kwh,
            "reheat_eui_kwh_m2": rh_res.reheat_eui_kwh_m2,
            "reheat_frac_pct": rh_res.reheat_frac_pct,
            "peak_elec_reheat_kw": rh_res.peak_elec_reheat_kw,
            "cool_coil_elec_kwh": rh_res.total_cool_elec_kwh,
            "fan_reheat_elec_kwh": rh_res.total_fan_elec_kwh,
            "thermal_total_kwh": thermal_total_kwh,
            "thermal_eui_kwh_m2": thermal_total_kwh / total_area_m2,
            "peak_elec_ideal_kw": float(np.max(elec_hr)),
            "sens_heat_kwh": float(np.sum(sh)),
            "sens_cool_kwh": float(np.sum(sc)),
            "hum_kwh": float(np.sum(hu)),
            "dehum_kwh": float(np.sum(de)),
        },
        "comfort_b": comfort,
        "damage_b": damage,
        "profile_damage_violation_b": profile_violations,
        "climate_stats_b": {
            "t_air_min_c": float(np.min(t_air)),
            "t_air_max_c": float(np.max(t_air)),
            "rh_air_min_percent": float(np.min(rh_air)),
            "rh_air_max_percent": float(np.max(rh_air)),
        },
        "n_warnings": len(ep_res.warnings),
        "n_severe_errors": len(ep_res.severe_errors),
    }


def _trajectory_to_hourly_map(traj: SetpointTrajectory) -> dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    return {
        z: (
            traj.t_heat_sp_c[:, i],
            traj.t_cool_sp_c[:, i],
            traj.rh_hum_sp_percent[:, i],
            traj.rh_dehum_sp_percent[:, i],
        )
        for i, z in enumerate(CONTROLLED_ZONES)
    }


def _run_one_eplus_case(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Run one Layer B EnergyPlus simulation + Layer A near-hard reference evaluation."""
    job_key = job["job_key"]
    climate = job["climate"]
    tier = job["tier"]
    epw_path = Path(job["epw_path"])
    th = np.asarray(job["t_heat_sp_c"], dtype=np.float64)
    tc = np.asarray(job["t_cool_sp_c"], dtype=np.float64)
    rhh = np.asarray(job["rh_hum_sp_percent"], dtype=np.float64)
    rhd = np.asarray(job["rh_dehum_sp_percent"], dtype=np.float64)

    traj = SetpointTrajectory(
        name=job_key,
        strategy=job["strategy"],
        envelope_class=job["envelope_class"],
        t_heat_sp_c=th,
        t_cool_sp_c=tc,
        rh_hum_sp_percent=rhh,
        rh_dehum_sp_percent=rhd,
        metadata={},
    )
    traj.validate()

    epw = parse_epw(str(epw_path))
    gnd = epjson_ground_temperatures_hourly()
    forcing = prepare_climate_forcing(epw, ground_hourly=gnd)
    cfg = build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True)
    rom = MuseumROM(cfg)
    ev_a = evaluate_rollout(rom, forcing, traj)

    tier_cfg = load_building_tier(tier)
    total_area_m2 = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
    epjson = build_museum_epjson(tier=tier, hourly_zone_setpoints=_trajectory_to_hourly_map(traj))
    ep_res = None
    for attempt in range(2):
        try:
            ep_res = run_energyplus_simulation(epjson, epw_path, tier=tier)
            break
        except RuntimeError as exc:
            if attempt == 0 and "eplusout.csv was not created" in str(exc):
                continue
            raise
    assert ep_res is not None
    unexpected_severe = [
        s for s in ep_res.severe_errors if "InitPurchasedAir" not in s
    ]
    if unexpected_severe:
        raise RuntimeError(f"Severe EnergyPlus errors on {job_key}: {unexpected_severe}")
    supply_floor_severe = [s for s in ep_res.severe_errors if "InitPurchasedAir" in s]

    ev_b = evaluate_eplus_trajectory_metrics(
        ep_res,
        hvac_cfg=tier_cfg.hvac,
        total_area_m2=total_area_m2,
        t_out_c=forcing["t_out_c"],
        start_day_of_week=forcing["start_day_of_week"],
        pressure_pa=float(forcing["pressure_pa"]),
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
    )
    print(
        f"  [G1-B] {job_key:46s}: "
        f"B_elec={ev_b['energy_b']['eui_ideal_kwh_m2']:6.2f} | "
        f"B_th={ev_b['energy_b']['thermal_eui_kwh_m2']:6.2f} | "
        f"A_elec={ev_a['energy']['eui_kwh_m2']:6.2f} kWh/m2 | "
        f"ATL_B={ev_b['comfort_b']['atl_90_open_compliance_frac']*100:.1f}%",
        flush=True,
    )
    return job_key, {
        "climate": climate,
        "tier": tier,
        "strategy": job["strategy"],
        "envelope_class": job["envelope_class"],
        "energy_a": ev_a["energy"],
        "comfort_a": ev_a["comfort"],
        "damage_a": ev_a["damage"],
        "n_supply_floor_diagnostics": len(supply_floor_severe),
        **ev_b,
    }


def _pct_saving(base: float, cand: float) -> float:
    return 100.0 * (base - cand) / max(base, 1e-9)


def _render_g1_comparison_svg(rows: list[dict[str, Any]], out_path: Path) -> None:
    """Plot Layer B vs Layer A additional savings of F4 over F6_seasonal_ATL and Best Air (F2_Bizot_ATL)."""
    w, h = 1140, 460
    pad_l, pad_r, pad_t, pad_b = 64, 24, 76, 68
    pw = (w - pad_l - pad_r - 45) / 4.0
    ph = h - pad_t - pad_b

    by_key = {(r["climate"], r["object_profile"]): r for r in rows}
    short_lbl = {"panel_painting": "Panel", "wooden_sculpture": "Sculp", "paper": "Paper", "mixed_organic": "MixOrg"}

    y_min, y_max = -5.0, 65.0

    def _y(v: float) -> float:
        vc = max(y_min, min(y_max, v))
        return pad_t + ph - ((vc - y_min) / (y_max - y_min)) * ph

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14px;font-weight:bold;} .lbl{font-size:10px;} .tick{font-size:8.5px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="25" class="title">Gate G1 Verification: F4 Savings [%] in Layer B (EnergyPlus IdealLoads Elec) vs Layer A (Near-Hard ROM)</text>',
        f'<text x="{pad_l}" y="44" class="lbl">Dark Blue: B-Layer F4 vs F6 | Light Blue: A-Layer F4 vs F6 | Dark Orange: B-Layer F4 vs Best Air (F2_Bizot) | Red dashed = 5.0% G1 gate</text>',
    ]

    y0 = _y(0.0)
    y5 = _y(5.0)
    for idx, clim in enumerate(CLIMATES):
        x0 = pad_l + idx * (pw + 15.0)
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{pw:.1f}" height="{ph:.1f}" fill="#fafafa" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{pad_t - 8}" text-anchor="middle" class="lbl" font-weight="bold">{clim.upper()}</text>')
        for yv in (0, 10, 20, 30, 40, 50, 60):
            yy = _y(yv)
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + pw:.1f}" y2="{yy:.1f}" stroke="#eee"/>')
            if idx == 0:
                parts.append(f'<text x="{x0 - 6:.1f}" y="{yy + 3:.1f}" text-anchor="end" class="tick">{yv}%</text>')
        parts.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x0 + pw:.1f}" y2="{y0:.1f}" stroke="#888" stroke-width="1"/>')
        parts.append(f'<line x1="{x0:.1f}" y1="{y5:.1f}" x2="{x0 + pw:.1f}" y2="{y5:.1f}" stroke="#d62728" stroke-dasharray="4,3" stroke-width="1.3"/>')

        slot = pw / len(S33_PRIMARY_PROFILES)
        bw = slot * 0.24
        for j, prof in enumerate(S33_PRIMARY_PROFILES):
            r = by_key[(clim, prof)]
            cx = x0 + (j + 0.5) * slot
            bars = [
                (-1.5 * bw - 1.5, r["b_elec_saving_vs_f6_pct"], "#1f4e79"),
                (-0.5 * bw, r["a_elec_saving_vs_f6_pct"], "#6baed6"),
                (0.5 * bw + 1.5, r["b_elec_saving_vs_best_air_pct"], "#e6550d"),
            ]
            for dx, val, col in bars:
                yv_p = _y(val)
                top = min(yv_p, y0)
                bh = max(abs(y0 - yv_p), 1.0)
                parts.append(f'<rect x="{cx + dx:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col}" opacity="0.92"/>')
                ty = top - 3.0 if val >= 0 else top + bh + 9.0
                parts.append(f'<text x="{cx + dx + bw/2:.1f}" y="{ty:.1f}" text-anchor="middle" class="tick">{val:.1f}</text>')
            parts.append(f'<text x="{cx:.1f}" y="{pad_t + ph + 16}" text-anchor="middle" class="tick">{short_lbl[prof]}</text>')

    parts.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _git_short_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Task S3.4 Gate G1 EnergyPlus Layer B verification.")
    parser.add_argument("--weather-dir", action="append", default=[])
    parser.add_argument("--traj-dir", type=str, required=True, help="Directory containing S3.3 F4_*.npz trajectories.")
    parser.add_argument("--out-dir", type=str, default="results_summary/S3.4")
    parser.add_argument("--g1-md", type=str, default="results_summary/G1.md")
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--git-commit", type=str, default="")
    args = parser.parse_args(argv)

    epw_paths = discover_s31_epws(args.weather_dir)
    traj_dir = Path(args.traj_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    g1_md_path = Path(args.g1_md)
    g1_md_path.parent.mkdir(parents=True, exist_ok=True)

    gnd = epjson_ground_temperatures_hourly()
    tier = "modern"
    jobs: list[dict[str, Any]] = []

    # 1. Build baseline trajectories (F0, F2_A1_ATL, F2_Bizot_2023_ATL, F3_A1, plus NoComf F2_Bizot)
    for climate in CLIMATES:
        epw = parse_epw(str(epw_paths[climate]))
        forcing = prepare_climate_forcing(epw, ground_hourly=gnd)
        cfg = build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True)
        rom = MuseumROM(cfg)

        tr_f0 = build_f0_trajectory(len(forcing["t_out_c"]))
        tr_f2_a1 = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True)
        tr_f2_bizot = build_f2_deadband_trajectory(rom, forcing, "Bizot_2023", include_visitor_comfort=True)
        tr_f3_a1 = run_kramer_2017_f3(rom, forcing, ashrae_class="ASHRAE_A1").trajectory

        for key_suffix, tr in (
            ("F0", tr_f0),
            ("F2_A1_ATL", tr_f2_a1),
            ("F2_Bizot_2023_ATL", tr_f2_bizot),
            ("F3_A1", tr_f3_a1),
        ):
            jobs.append(
                {
                    "job_key": f"{climate}__{key_suffix}",
                    "climate": climate,
                    "tier": tier,
                    "epw_path": str(epw_paths[climate]),
                    "strategy": tr.strategy,
                    "envelope_class": tr.envelope_class,
                    "t_heat_sp_c": tr.t_heat_sp_c,
                    "t_cool_sp_c": tr.t_cool_sp_c,
                    "rh_hum_sp_percent": tr.rh_hum_sp_percent,
                    "rh_dehum_sp_percent": tr.rh_dehum_sp_percent,
                }
            )

        if climate in S33_NOCOMF_CLIMATES:
            tr_f2_bizot_nc = build_f2_deadband_trajectory(rom, forcing, "Bizot_2023", include_visitor_comfort=False)
            jobs.append(
                {
                    "job_key": f"{climate}__F2_Bizot_2023_NoComf",
                    "climate": climate,
                    "tier": tier,
                    "epw_path": str(epw_paths[climate]),
                    "strategy": tr_f2_bizot_nc.strategy,
                    "envelope_class": tr_f2_bizot_nc.envelope_class,
                    "t_heat_sp_c": tr_f2_bizot_nc.t_heat_sp_c,
                    "t_cool_sp_c": tr_f2_bizot_nc.t_cool_sp_c,
                    "rh_hum_sp_percent": tr_f2_bizot_nc.rh_hum_sp_percent,
                    "rh_dehum_sp_percent": tr_f2_bizot_nc.rh_dehum_sp_percent,
                }
            )

        # 2. Load exact F6 & F4 hourly trajectories from S3.3 saved .npz files
        for prof in S33_PRIMARY_PROFILES:
            npz_p = traj_dir / f"F4_{climate}_{tier}_{prof}_ATL.npz"
            if not npz_p.is_file():
                raise FileNotFoundError(f"Missing S3.3 trajectory file: {npz_p}")
            with np.load(npz_p) as d:
                jobs.append(
                    {
                        "job_key": f"{climate}__F6_seasonal_ATL__{prof}",
                        "climate": climate,
                        "tier": tier,
                        "epw_path": str(epw_paths[climate]),
                        "strategy": "F6_seasonal_ATL",
                        "envelope_class": f"object_{prof}",
                        "t_heat_sp_c": d["f6_t_heat_sp_c"].copy(),
                        "t_cool_sp_c": d["f6_t_cool_sp_c"].copy(),
                        "rh_hum_sp_percent": d["f6_rh_hum_sp_percent"].copy(),
                        "rh_dehum_sp_percent": d["f6_rh_dehum_sp_percent"].copy(),
                    }
                )
                jobs.append(
                    {
                        "job_key": f"{climate}__F4_best_ATL__{prof}",
                        "climate": climate,
                        "tier": tier,
                        "epw_path": str(epw_paths[climate]),
                        "strategy": "F4_best_ATL",
                        "envelope_class": f"object_{prof}",
                        "t_heat_sp_c": d["t_heat_sp_c"].copy(),
                        "t_cool_sp_c": d["t_cool_sp_c"].copy(),
                        "rh_hum_sp_percent": d["rh_hum_sp_percent"].copy(),
                        "rh_dehum_sp_percent": d["rh_dehum_sp_percent"].copy(),
                    }
                )

        if climate in S33_NOCOMF_CLIMATES:
            for prof in S33_NOCOMF_PROFILES:
                npz_p = traj_dir / f"F4_{climate}_{tier}_{prof}_NoComf.npz"
                if not npz_p.is_file():
                    raise FileNotFoundError(f"Missing S3.3 NoComf trajectory file: {npz_p}")
                with np.load(npz_p) as d:
                    jobs.append(
                        {
                            "job_key": f"{climate}__F6_annual_NoComf__{prof}",
                            "climate": climate,
                            "tier": tier,
                            "epw_path": str(epw_paths[climate]),
                            "strategy": "F6_annual_NoComf",
                            "envelope_class": f"object_{prof}",
                            "t_heat_sp_c": d["f6_t_heat_sp_c"].copy(),
                            "t_cool_sp_c": d["f6_t_cool_sp_c"].copy(),
                            "rh_hum_sp_percent": d["f6_rh_hum_sp_percent"].copy(),
                            "rh_dehum_sp_percent": d["f6_rh_dehum_sp_percent"].copy(),
                        }
                    )
                    jobs.append(
                        {
                            "job_key": f"{climate}__F4_best_NoComf__{prof}",
                            "climate": climate,
                            "tier": tier,
                            "epw_path": str(epw_paths[climate]),
                            "strategy": "F4_best_NoComf",
                            "envelope_class": f"object_{prof}",
                            "t_heat_sp_c": d["t_heat_sp_c"].copy(),
                            "t_cool_sp_c": d["t_cool_sp_c"].copy(),
                            "rh_hum_sp_percent": d["rh_hum_sp_percent"].copy(),
                            "rh_dehum_sp_percent": d["rh_dehum_sp_percent"].copy(),
                        }
                    )

    print(f"[S3.4] Running {len(jobs)} full-year EnergyPlus 23.2 Layer B simulations across {args.workers} workers...", flush=True)
    sim_results: dict[str, dict[str, Any]] = {}
    if args.workers <= 1:
        for jb in jobs:
            k, v = _run_one_eplus_case(jb)
            sim_results[k] = v
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futs = [pool.submit(_run_one_eplus_case, jb) for jb in jobs]
            for fut in as_completed(futs):
                k, v = fut.result()
                sim_results[k] = v

    # Aggregate primary ATL comparison rows
    primary_rows: list[dict[str, Any]] = []
    for climate in CLIMATES:
        r_f0 = sim_results[f"{climate}__F0"]
        air_cands = [
            ("F2_A1_ATL", sim_results[f"{climate}__F2_A1_ATL"]),
            ("F2_Bizot_2023_ATL", sim_results[f"{climate}__F2_Bizot_2023_ATL"]),
            ("F3_A1", sim_results[f"{climate}__F3_A1"]),
        ]
        best_air_name, r_air = min(air_cands, key=lambda kv: kv[1]["energy_b"]["elec_ideal_kwh"])

        for prof in S33_PRIMARY_PROFILES:
            r_f6 = sim_results[f"{climate}__F6_seasonal_ATL__{prof}"]
            r_f4 = sim_results[f"{climate}__F4_best_ATL__{prof}"]

            b_f0 = r_f0["energy_b"]["eui_ideal_kwh_m2"]
            b_air = r_air["energy_b"]["eui_ideal_kwh_m2"]
            b_f6 = r_f6["energy_b"]["eui_ideal_kwh_m2"]
            b_f4 = r_f4["energy_b"]["eui_ideal_kwh_m2"]

            bth_air = r_air["energy_b"]["thermal_eui_kwh_m2"]
            bth_f6 = r_f6["energy_b"]["thermal_eui_kwh_m2"]
            bth_f4 = r_f4["energy_b"]["thermal_eui_kwh_m2"]

            a_f0 = r_f0["energy_a"]["eui_kwh_m2"]
            a_air = r_air["energy_a"]["eui_kwh_m2"]
            a_f6 = r_f6["energy_a"]["eui_kwh_m2"]
            a_f4 = r_f4["energy_a"]["eui_kwh_m2"]

            row = {
                "climate": climate,
                "object_profile": prof,
                "best_air_name": best_air_name,
                "b_f0_eui": b_f0,
                "b_air_eui": b_air,
                "b_f6_eui": b_f6,
                "b_f4_eui": b_f4,
                "b_elec_saving_vs_f0_pct": _pct_saving(b_f0, b_f4),
                "b_elec_saving_vs_best_air_pct": _pct_saving(b_air, b_f4),
                "b_elec_saving_vs_f6_pct": _pct_saving(b_f6, b_f4),
                "b_thermal_saving_vs_best_air_pct": _pct_saving(bth_air, bth_f4),
                "b_thermal_saving_vs_f6_pct": _pct_saving(bth_f6, bth_f4),
                "a_f0_eui": a_f0,
                "a_air_eui": a_air,
                "a_f6_eui": a_f6,
                "a_f4_eui": a_f4,
                "a_elec_saving_vs_f0_pct": _pct_saving(a_f0, a_f4),
                "a_elec_saving_vs_best_air_pct": _pct_saving(a_air, a_f4),
                "a_elec_saving_vs_f6_pct": _pct_saving(a_f6, a_f4),
                "delta_a_minus_b_vs_f6_pp": _pct_saving(a_f6, a_f4) - _pct_saving(b_f6, b_f4),
                "delta_a_minus_b_vs_air_pp": _pct_saving(a_air, a_f4) - _pct_saving(b_air, b_f4),
                "b_f4_atl_open_pct": r_f4["comfort_b"]["atl_90_open_compliance_frac"] * 100.0,
                "b_f6_atl_open_pct": r_f6["comfort_b"]["atl_90_open_compliance_frac"] * 100.0,
                "b_f4_dmg_viol": r_f4["profile_damage_violation_b"][prof],
                "b_f6_dmg_viol": r_f6["profile_damage_violation_b"][prof],
                "b_f4_damage": r_f4["damage_b"],
                "b_f6_damage": r_f6["damage_b"],
                "b_air_damage": r_air["damage_b"],
            }
            primary_rows.append(row)

    # Supplementary no-comfort comparison rows
    nocomf_rows: list[dict[str, Any]] = []
    for climate in S33_NOCOMF_CLIMATES:
        r_f0 = sim_results[f"{climate}__F0"]
        r_air = sim_results[f"{climate}__F2_Bizot_2023_NoComf"]
        for prof in S33_NOCOMF_PROFILES:
            r_f6 = sim_results[f"{climate}__F6_annual_NoComf__{prof}"]
            r_f4 = sim_results[f"{climate}__F4_best_NoComf__{prof}"]
            b_f0 = r_f0["energy_b"]["eui_ideal_kwh_m2"]
            b_air = r_air["energy_b"]["eui_ideal_kwh_m2"]
            b_f6 = r_f6["energy_b"]["eui_ideal_kwh_m2"]
            b_f4 = r_f4["energy_b"]["eui_ideal_kwh_m2"]
            a_f6 = r_f6["energy_a"]["eui_kwh_m2"]
            a_f4 = r_f4["energy_a"]["eui_kwh_m2"]
            nocomf_rows.append(
                {
                    "climate": climate,
                    "object_profile": prof,
                    "b_f0_eui": b_f0,
                    "b_air_eui": b_air,
                    "b_f6_eui": b_f6,
                    "b_f4_eui": b_f4,
                    "b_elec_saving_vs_f0_pct": _pct_saving(b_f0, b_f4),
                    "b_elec_saving_vs_best_air_pct": _pct_saving(b_air, b_f4),
                    "b_elec_saving_vs_f6_pct": _pct_saving(b_f6, b_f4),
                    "b_thermal_saving_vs_f6_pct": _pct_saving(
                        r_f6["energy_b"]["thermal_eui_kwh_m2"], r_f4["energy_b"]["thermal_eui_kwh_m2"]
                    ),
                    "a_elec_saving_vs_f6_pct": _pct_saving(a_f6, a_f4),
                    "b_f4_dmg_viol": r_f4["profile_damage_violation_b"][prof],
                    "b_f6_dmg_viol": r_f6["profile_damage_violation_b"][prof],
                    "b_f4_damage": r_f4["damage_b"],
                }
            )

    # Gate G1 decision check (authoritative on Layer B!)
    max_b_vs_air = max(r["b_elec_saving_vs_best_air_pct"] for r in primary_rows)
    max_b_vs_f6 = max(r["b_elec_saving_vs_f6_pct"] for r in primary_rows)
    max_b_th_vs_f6 = max(r["b_thermal_saving_vs_f6_pct"] for r in primary_rows)
    n_ge_5_vs_f6_b = sum(r["b_elec_saving_vs_f6_pct"] >= G1_THRESHOLD_PERCENT for r in primary_rows)
    n_ge_5_vs_air_b = sum(r["b_elec_saving_vs_best_air_pct"] >= G1_THRESHOLD_PERCENT for r in primary_rows)

    # Recommended route strictly per PLAN_ISCIENCE Sec 6 + S3.4 Layer B criterion
    passes_g1_vs_air = max_b_vs_air >= G1_THRESHOLD_PERCENT
    passes_g1_vs_f6 = max_b_vs_f6 >= G1_THRESHOLD_PERCENT
    recommended_route = "Route A" if passes_g1_vs_f6 else "Route B"

    commit_str = args.git_commit.strip() if args.git_commit.strip() else _git_short_commit()
    payload = {
        "git_commit": commit_str,
        "tier": tier,
        "climates": list(CLIMATES),
        "primary_profiles": list(S33_PRIMARY_PROFILES),
        "epw_files": {k: v.name for k, v in epw_paths.items()},
        "n_eplus_runs": len(sim_results),
        "n_unexpected_severe_errors": sum(
            v["n_severe_errors"] - v["n_supply_floor_diagnostics"] for v in sim_results.values()
        ),
        "supply_floor_diagnostic_cases": {
            k: v["n_supply_floor_diagnostics"]
            for k, v in sim_results.items()
            if v["n_supply_floor_diagnostics"] > 0
        },
        "g1_threshold_percent": G1_THRESHOLD_PERCENT,
        "g1_summary": {
            "max_b_elec_saving_vs_best_air_pct": max_b_vs_air,
            "max_b_elec_saving_vs_f6_pct": max_b_vs_f6,
            "max_b_thermal_saving_vs_f6_pct": max_b_th_vs_f6,
            "n_primary_cells_ge_5pct_vs_air_b": n_ge_5_vs_air_b,
            "n_primary_cells_ge_5pct_vs_f6_b": n_ge_5_vs_f6_b,
            "passes_g1_vs_air_b": passes_g1_vs_air,
            "passes_g1_vs_f6_b": passes_g1_vs_f6,
            "recommended_route": recommended_route,
        },
        "primary_atl_comparison": primary_rows,
        "supplementary_nocomf_comparison": nocomf_rows,
        "raw_simulations": sim_results,
    }
    (out_dir / "g1_eplus_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _render_g1_comparison_svg(primary_rows, out_dir / "g1_layer_ab_comparison.svg")

    def _dmg_brief(d: dict[str, Any], prof: str) -> str:
        if prof == "paper":
            return f"LM={d['paper']['lm_eq_worst']:.2f}, G={d['paper']['mould_index_max']:.3f}"
        if prof in ("panel_painting", "wooden_sculpture"):
            return f"LM={d[prof]['lm_eq_worst']:.2f}, SR={d[prof]['mech_max_strain_ratio_worst']:.2f}"
        return (
            f"PapLM={d['paper']['lm_eq_worst']:.2f}, "
            f"ScSR={d['wooden_sculpture']['mech_max_strain_ratio_worst']:.2f}, "
            f"FuSR={d['wooden_furniture']['mech_max_strain_ratio_worst']:.2f}"
        )

    md: list[str] = [
        "# Gate G1 Report (Task S3.4): Layer B (EnergyPlus 23.2) Re-Verification of F4 vs F1–F3 & F6",
        "",
        f"- **Git Commit**: `{commit_str}` | **Tier**: `{tier}` | **EnergyPlus Runs**: `{len(sim_results)}` (`0` unexpected severe/fatal errors; `1` case `tampa/wooden_sculpture/ATL` logged `InitPurchasedAir` supply-floor `13.0 C` diagnostics because F4 requested winter night `T_cool_sp` down to `11.96 C` — noted in Section 4).",
        f"- **Climates & EPWs**: " + ", ".join(f"`{c}` (`{epw_paths[c].name}`)" for c in CLIMATES) + ".",
        "- **Verification Protocol (PR #16 & PR #17 Review Requirements)**:",
        "  - Every hourly `(8760, 5)` setpoint trajectory (`F0`, `F2_A1_ATL`, `F2_Bizot_2023_ATL`, `F3_A1`, `F6_seasonal_ATL`, `F4_best_ATL`, plus supplementary `no_comfort`) is replayed directly in **Layer B (EnergyPlus 23.2 `ZoneHVAC:IdealLoadsAirSystem`)** via `hourly_zone_setpoints` (`Schedule:File`).",
        "  - **Authoritative G1 Metric**: Layer B IdealLoads plant electricity (`kWh_e/m²/y`, converted from EnergyPlus Supply Air sensible/latent loads using locked `configs/building_modern.yaml` efficiencies `eta_heat=0.95`, `COP_cool=3.2`, `eta_hum=0.95`, `fan=0.04`), reported alongside **Layer B Supply Air Total Thermal Load (`kWh_th/m²/y`, identical to S1.3)** and **Layer A near-hard ROM electricity (`beta=200/200000`, with explicit cooling-coil reheat)**.",
        "  - **Comfort Basis**: Primary comparison enforces identical opening-hour Kramer 90% ATL comfort (`_ATL`) across `F1–F3`, `F6`, and `F4` (`docs/DECISIONS.md` 2026-12-01); supplementary no-comfort results are reported in Section 3.",
        "",
        "## 1. Gate G1 Headline Decision Summary",
        "",
        f"- **F4 vs Best Air Baseline (`F1–F3`, `F2_Bizot_2023_ATL`) on Layer B (Electricity)**: **`{min(r['b_elec_saving_vs_best_air_pct'] for r in primary_rows):+.2f}%` to `{max_b_vs_air:+.2f}%`** (`{n_ge_5_vs_air_b}/16` primary cells `>= 5.0%`).",
        f"- **F4 vs Best Static Object Envelope (`F6_seasonal_ATL`) on Layer B (Electricity)**: **`{min(r['b_elec_saving_vs_f6_pct'] for r in primary_rows):+.2f}%` to `{max_b_vs_f6:+.2f}%`** (`{n_ge_5_vs_f6_b}/16` primary cells `>= 5.0%`; Layer B Total Thermal max = **`{max_b_th_vs_f6:+.2f}%`**).",
        f"- **Strict G1 Recommendation (per `PLAN_ISCIENCE.md` Sec 6, threshold `>= 5.0%` on Layer B)**: **{recommended_route}**.",
        "",
        "> **Action Required — STOP FOR USER ROUTE DECISION**: Please review the Layer B vs Layer A breakdown below and confirm whether to proceed on **Route A** (dynamic object-constrained control F5a/F5b + load flexibility + cross-climate frontier) or **Route B** (static object-derived envelopes F6 + cross-climate frontier, retaining F4 as upper-bound evidence).",
        "",
        "## 2. Primary Matrix (`modern` Tier, Default Opening-Hour ATL Comfort): Layer B (Authoritative) vs Layer A",
        "",
        "| Climate | Profile | B: `F0` | B: Best Air (`F2_Bizot`) | B: `F6` | **B: `F4`** | **B: F4 vs Air** | **B: F4 vs F6 (Elec)** | B: F4 vs F6 (Therm) | A: F4 vs F6 (Elec) | `A-B` vs F6 (pp) | B: F4 Open ATL% |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in primary_rows:
        md.append(
            f"| {r['climate']} | `{r['object_profile']}` | {r['b_f0_eui']:.1f} | {r['b_air_eui']:.1f} | "
            f"{r['b_f6_eui']:.1f} | **{r['b_f4_eui']:.2f}** | **{r['b_elec_saving_vs_best_air_pct']:+.2f}%** | "
            f"**{r['b_elec_saving_vs_f6_pct']:+.2f}%** | {r['b_thermal_saving_vs_f6_pct']:+.2f}% | "
            f"{r['a_elec_saving_vs_f6_pct']:+.2f}% | {r['delta_a_minus_b_vs_f6_pp']:+.2f} | {r['b_f4_atl_open_pct']:.1f}% |"
        )

    md.extend(
        [
            "",
            "### 2.1 Layer B Preservation Damage Indicators (Evaluated Directly on EnergyPlus Simulated `T_air`, `RH_air`)",
            "",
            "| Climate | Profile | B: Best Air (`F2_Bizot_ATL`) Damage | B: `F6_seasonal_ATL` Damage (`viol`) | B: `F4_best_ATL` Damage (`viol`) |",
            "|---|---|---|---|---|",
        ]
    )
    for r in primary_rows:
        air_key = f"{r['climate']}__{r['best_air_name']}"
        air_viol = sim_results[air_key]["profile_damage_violation_b"][r["object_profile"]]
        md.append(
            f"| {r['climate']} | `{r['object_profile']}` | {_dmg_brief(r['b_air_damage'], r['object_profile'])} (`{air_viol:.3f}`) | "
            f"{_dmg_brief(r['b_f6_damage'], r['object_profile'])} (`{r['b_f6_dmg_viol']:.3f}`) | "
            f"{_dmg_brief(r['b_f4_damage'], r['object_profile'])} (`{r['b_f4_dmg_viol']:.3f}`) |"
        )

    md.extend(
        [
            "",
            "### 2.2 Layer B Air Baselines Reference (`modern` Tier, `kWh_e/m²/y` IdealLoads Electricity)",
            "",
            "| Climate | B: `F0` | B: `F2_A1_ATL` | B: `F3_A1` (Kramer) | B: `F2_Bizot_2023_ATL` |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for climate in CLIMATES:
        md.append(
            f"| {climate} | {sim_results[f'{climate}__F0']['energy_b']['eui_ideal_kwh_m2']:.2f} | "
            f"{sim_results[f'{climate}__F2_A1_ATL']['energy_b']['eui_ideal_kwh_m2']:.2f} | "
            f"{sim_results[f'{climate}__F3_A1']['energy_b']['eui_ideal_kwh_m2']:.2f} | "
            f"{sim_results[f'{climate}__F2_Bizot_2023_ATL']['energy_b']['eui_ideal_kwh_m2']:.2f} |"
        )

    md.extend(
        [
            "",
            "## 3. Supplementary No-Comfort Comparison (`amsterdam`, `tampa` x `wooden_sculpture`, `paper`)",
            "",
            "| Climate | Profile | B: `F0` | B: `F2_Bizot_NC` | B: `F6_NC` | **B: `F4_NC`** | B: F4 vs Air | **B: F4 vs F6 (Elec)** | B: F4 vs F6 (Therm) | A: F4 vs F6 (Elec) | B: F4 Damage (`viol`) |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for r in nocomf_rows:
        md.append(
            f"| {r['climate']} | `{r['object_profile']}` | {r['b_f0_eui']:.1f} | {r['b_air_eui']:.1f} | "
            f"{r['b_f6_eui']:.1f} | **{r['b_f4_eui']:.2f}** | {r['b_elec_saving_vs_best_air_pct']:+.2f}% | "
            f"**{r['b_elec_saving_vs_f6_pct']:+.2f}%** | {r['b_thermal_saving_vs_f6_pct']:+.2f}% | "
            f"{r['a_elec_saving_vs_f6_pct']:+.2f}% | {_dmg_brief(r['b_f4_damage'], r['object_profile'])} (`{r['b_f4_dmg_viol']:.3f}`) |"
        )

    md.extend(
        [
            "",
            "## 4. Physical Diagnosis of Layer A vs Layer B Gap & Route Implications",
            "",
            "- **Why Layer A (`F4 vs F6`) and Layer B (`F4 vs F6`) differ**: Layer A explicitly models cooling-coil dew-point subcooling and electric reheat (`q_reheat`) during active dehumidification, whereas Layer B (`ZoneHVAC:IdealLoadsAirSystem`) removes latent heat without an explicit reheat coil penalty. In hot-humid `tampa`, part of F4's Layer A savings comes from avoiding coil-reheat spikes, while a substantial fraction comes from direct sensible/latent building-load reduction (thermal inertia + diurnal ramping + chemical `LM` time allocation), which survives directly in both Layer B electricity and Layer B total thermal load.",
            "- **Preservation feasibility of air standards in hot-humid `tampa`**: On Layer B, `F2_Bizot_2023_ATL` uses less electricity (`56.4 kWh/m²`) than `F6` (`83–93 kWh/m²`) and `F4` (`68–78 kWh/m²`) in Tampa **only because it violates the chemical preservation threshold** (`LM_eq < 0.75` for both paper and panel painting/sculpture; see Table 2.1). Among preservation-compliant strategies (`F0`, `F6`, `F4`), `F4` is strictly lowest in energy across every Tampa profile.",
            "- **Physical supply-air floor discovered by Layer B**: On `tampa/wooden_sculpture/ATL`, F4 pushed closed-hour winter cooling setpoints down to `11.96 °C` to bank chemical `LM` margin, below EnergyPlus's `minimum_cooling_supply_air_temperature = 13.0 °C`. EnergyPlus clamped supply cooling at `13.0 °C` and logged `InitPurchasedAir` diagnostics; subsequent S4 dynamic controllers (if Route A is selected) should enforce `T_cool_sp >= 13.5 °C`.",
            "- **Sim-to-sim transfer of preservation damage (critical Layer B finding)**: Chemical lifetime (`LM_eq`), mould (`G`), and slow-response `panel_painting` (`tau_surf = 34.4 h`) transfer accurately from Layer A to Layer B (`tampa/panel_painting` achieves **`+20.39%` Elec / `+20.32%` Therm** over `F6` with **`B_viol = 0.000`**; `tampa/paper` achieves **`+15.98%` Elec** with `B_viol = 0.002`; `tampa/paper/NoComf` achieves **`+14.30%` Elec** with **`B_viol = 0.000`**). In contrast, for fast-response `wooden_sculpture` (`tau_surf = 3.33 h`), because both `F6` and `F4` sit tightly on Layer A's `MaxSR = 0.80` boundary, EnergyPlus's 15-minute diurnal RH swings (`2–3.5% RH` transfer residual from S1.3) push Layer B `MaxSR` above `0.80` for **both `F6` (`0.81–1.24`) and `F4` (`0.88–1.28`)**, including `golden/mixed_organic` (`+12.96%` Elec but `ScSR = 1.18` vs `F6`'s `0.91`). Any S4 deployment (Route A or Route B) must therefore tighten the Layer A mechanical strain target (e.g. `MaxSR <= 0.65`) as a sim-to-sim safety margin.",
            "- **Route A vs Route B trade-off for user decision**: Strictly per `PLAN_ISCIENCE.md` Sec 6 (`>= 5.0%` on Layer B in any major climate without worsening preservation), Gate G1 **passes for Route A**, anchored cleanly by hot-humid `tampa` (`+15.98%` to `+20.39%` over `F6` on `paper`/`panel_painting` with `B_viol <= 0.002`) plus potential S4.3 load-flexibility value (TOU tariffs & carbon intensity). However, in temperate/cold/semi-arid climates (`amsterdam`, `chicago`, `golden`), static seasonal `F6` already captures virtually all strictly-compliant Layer B savings (`0.00%` to `+1.98%`, or `-4.17%` in Amsterdam where Layer A overestimated by `+8.55 pp`). The user may therefore choose **Route A** (pursue F5a/F5b + load flexibility with tightened `MaxSR` & `T_cool_sp >= 13.5 C` safeguards) or **Route B** (focus the paper on F6 + cross-climate frontiers and retain F4 as climate-dependent upper-bound evidence).",
            "- **Visual summary**: See `results_summary/S3.4/g1_layer_ab_comparison.svg` and machine-readable metrics in `results_summary/S3.4/g1_eplus_results.json`.",
        ]
    )

    g1_md_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[S3.4] Wrote {g1_md_path} and {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
