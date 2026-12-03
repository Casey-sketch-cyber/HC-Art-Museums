#!/usr/bin/env python3
"""Run Task S3.3: F4 perfect-foresight gradient-based Augmented Lagrangian benchmark.

Runs 5-start batched PyTorch AL optimization (`init_f2`, `init_f6`, `init_rand_0/1/2` with
seeds 101/102/103) across:
  1. Primary comparison basis (opening-hour Kramer 90% ATL comfort, modern tier, nominal thresholds):
     4 climates (amsterdam, tampa, chicago, golden) x 4 object profiles
     (panel_painting, wooden_sculpture, paper, mixed_organic) = 16 cases (80 full-year 8760h runs).
  2. Supplementary no-comfort comparison (modern tier, nominal thresholds):
     2 climates (amsterdam, tampa) x 2 object profiles (wooden_sculpture, paper) = 4 cases (20 runs).

Saves:
  * results_summary/S3.3/f4_results.json
  * results_summary/S3.3/summary.md
  * results_summary/S3.3/f4_multistart_spread.svg
  * results_summary/S3.3/f4_vs_baselines_gap.svg
  * Optional gitignored hourly trajectories in results/S3.3_trajectories/*.npz for S3.4 EnergyPlus B-layer replay.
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
from src.museum_v2.controllers import (  # noqa: E402
    F4_VIOLATION_TOL,
    SetpointTrajectory,
    build_calibrated_rom_config,
    build_f2_deadband_trajectory,
    evaluate_rollout,
    kramer_adaptive_temperature_limits,
    load_envelopes_config,
    make_damage_thresholds,
    make_random_perturbation_trajectory,
    opening_hours_mask,
    optimize_f4_multistart,
    prepare_climate_forcing,
)
from src.museum_v2.controllers.best_static import SEASON_NAMES, _season_indices, _smooth_circular_time_axis  # noqa: E402
from src.museum_v2.controllers.object_band import _apply_atl_comfort_to_band  # noqa: E402
from src.museum_v2.rom import MuseumROM  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

S33_PRIMARY_PROFILES: tuple[str, ...] = (
    "panel_painting",
    "wooden_sculpture",
    "paper",
    "mixed_organic",
)
RAND_SEEDS: tuple[int, int, int] = (101, 102, 103)


def _git_short_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip()
    except Exception:
        return "unknown"


def _reconstruct_f6_trajectory(
    derived_band: dict[str, Any],
    forcing: dict[str, Any],
    *,
    object_profile: str,
    seasonal: bool,
    include_visitor_comfort: bool,
    transition_days: float = 3.0,
    preconditioning_hours: int = 1,
) -> SetpointTrajectory:
    """Reconstruct exact F6 setpoint trajectory from S3.2 ``f6_results.json`` derived band."""
    t_out = np.asarray(forcing["t_out_c"], dtype=np.float64)
    n_hours = int(t_out.shape[0])
    n_zones = 5

    if not seasonal:
        tl = np.full((1, n_hours, n_zones), float(derived_band["t_lo_c"]), dtype=np.float64)
        th = np.full((1, n_hours, n_zones), float(derived_band["t_hi_c"]), dtype=np.float64)
        rl = np.full((1, n_hours, n_zones), float(derived_band["rh_lo_percent"]), dtype=np.float64)
        rh = np.full((1, n_hours, n_zones), float(derived_band["rh_hi_percent"]), dtype=np.float64)
    else:
        s_idx_h = _season_indices(n_hours)
        sb = np.zeros((1, 4, 4), dtype=np.float64)
        for s_i, s_name in enumerate(SEASON_NAMES):
            b = derived_band[s_name]
            sb[0, s_i, 0] = float(b["t_lo_c"])
            sb[0, s_i, 1] = float(b["t_hi_c"])
            sb[0, s_i, 2] = float(b["rh_lo_percent"])
            sb[0, s_i, 3] = float(b["rh_hi_percent"])
        tl = np.broadcast_to(sb[:, s_idx_h, 0:1], (1, n_hours, n_zones)).copy()
        th = np.broadcast_to(sb[:, s_idx_h, 1:2], (1, n_hours, n_zones)).copy()
        rl = np.broadcast_to(sb[:, s_idx_h, 2:3], (1, n_hours, n_zones)).copy()
        rh = np.broadcast_to(sb[:, s_idx_h, 3:4], (1, n_hours, n_zones)).copy()
        trans_hours = max(1, min(int(round(transition_days * 24.0)), n_hours // 12))
        if trans_hours > 1:
            tl = _smooth_circular_time_axis(tl, trans_hours)
            th = _smooth_circular_time_axis(th, trans_hours)
            rl = _smooth_circular_time_axis(rl, trans_hours)
            rh = _smooth_circular_time_axis(rh, trans_hours)

    if include_visitor_comfort:
        t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out)
        open_mask_1d = opening_hours_mask(
            n_hours,
            start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
            preconditioning_hours=preconditioning_hours,
        )
        tl, th = _apply_atl_comfort_to_band(tl, th, t_lo_atl, t_hi_atl, open_mask_1d)

    tag = "seasonal" if seasonal else "annual"
    suf = "_ATL" if include_visitor_comfort else ""
    traj = SetpointTrajectory(
        name=f"F6_{tag}_{object_profile}{suf}",
        strategy="F6",
        envelope_class=f"object_{object_profile}",
        t_heat_sp_c=tl[0],
        t_cool_sp_c=th[0],
        rh_hum_sp_percent=rl[0],
        rh_dehum_sp_percent=rh[0],
        metadata={"derived_band": derived_band, "seasonal": seasonal, "include_visitor_comfort": include_visitor_comfort},
    )
    traj.validate()
    return traj


def _run_f4_case(args: tuple[str, str, str, str, bool, dict[str, Any], bool, str, int, int, int, int]) -> dict[str, Any]:
    (
        climate,
        tier,
        epw_str,
        profile,
        include_comfort,
        f6_band,
        f6_seasonal,
        traj_save_dir_str,
        n_outer_s1,
        n_inner_s1,
        n_outer_s2,
        n_inner_s2,
    ) = args

    epw = parse_epw(epw_str)
    gnd = epjson_ground_temperatures_hourly()
    forcing = prepare_climate_forcing(epw, ground_hourly=gnd)
    env_cfg = load_envelopes_config()
    cfg = build_calibrated_rom_config(
        tier,
        pressure_pa=forcing["pressure_pa"],
        use_s13_params=True,
        near_hard_beta=True,
    )
    rom = MuseumROM(cfg)

    # Build F2 and F6 initial trajectories + 3 smooth random perturbations
    traj_f2 = build_f2_deadband_trajectory(
        rom,
        forcing,
        "ASHRAE_A1",
        include_visitor_comfort=include_comfort,
        preconditioning_hours=1,
        envelopes_cfg=env_cfg,
    )
    traj_f6 = _reconstruct_f6_trajectory(
        f6_band,
        forcing,
        object_profile=profile,
        seasonal=f6_seasonal,
        include_visitor_comfort=include_comfort,
    )
    # Midpoint trajectory between F2 and F6 for diverse random seed #2
    traj_mid = SetpointTrajectory(
        name="mid_f2_f6",
        strategy="F4_init",
        envelope_class=f"object_{profile}",
        t_heat_sp_c=0.5 * (traj_f2.t_heat_sp_c + traj_f6.t_heat_sp_c),
        t_cool_sp_c=0.5 * (traj_f2.t_cool_sp_c + traj_f6.t_cool_sp_c),
        rh_hum_sp_percent=0.5 * (traj_f2.rh_hum_sp_percent + traj_f6.rh_hum_sp_percent),
        rh_dehum_sp_percent=0.5 * (traj_f2.rh_dehum_sp_percent + traj_f6.rh_dehum_sp_percent),
        metadata={},
    )
    traj_r0 = make_random_perturbation_trajectory(
        traj_f6, forcing, seed=RAND_SEEDS[0], name="init_rand_0", t_amp_c=2.0, rh_amp_percent=5.0, include_visitor_comfort=include_comfort
    )
    traj_r1 = make_random_perturbation_trajectory(
        traj_mid, forcing, seed=RAND_SEEDS[1], name="init_rand_1", t_amp_c=2.5, rh_amp_percent=6.0, include_visitor_comfort=include_comfort
    )
    traj_r2 = make_random_perturbation_trajectory(
        traj_f6, forcing, seed=RAND_SEEDS[2], name="init_rand_2", t_amp_c=3.0, rh_amp_percent=8.0, include_visitor_comfort=include_comfort
    )

    starts = [
        ("init_f2", None, traj_f2),
        ("init_f6", None, traj_f6),
        ("init_rand_0", RAND_SEEDS[0], traj_r0),
        ("init_rand_1", RAND_SEEDS[1], traj_r1),
        ("init_rand_2", RAND_SEEDS[2], traj_r2),
    ]

    rep = optimize_f4_multistart(
        rom,
        forcing,
        starts,
        object_profile=profile,
        include_visitor_comfort=include_comfort,
        sensitivity_mode="nominal",
        n_outer_stage1=n_outer_s1,
        n_inner_stage1=n_inner_s1,
        n_outer_stage2=n_outer_s2,
        n_inner_stage2=n_inner_s2,
    )

    ev_best = evaluate_rollout(rom, forcing, rep.best_trajectory, envelopes_cfg=env_cfg)

    # Save winning F4 hourly trajectory to gitignored results/ directory for S3.4 EnergyPlus replay
    if traj_save_dir_str:
        tdir = Path(traj_save_dir_str)
        tdir.mkdir(parents=True, exist_ok=True)
        cmf_tag = "ATL" if include_comfort else "NoComf"
        npz_path = tdir / f"F4_{climate}_{tier}_{profile}_{cmf_tag}.npz"
        np.savez_compressed(
            npz_path,
            t_heat_sp_c=rep.best_trajectory.t_heat_sp_c,
            t_cool_sp_c=rep.best_trajectory.t_cool_sp_c,
            rh_hum_sp_percent=rep.best_trajectory.rh_hum_sp_percent,
            rh_dehum_sp_percent=rep.best_trajectory.rh_dehum_sp_percent,
            f6_t_heat_sp_c=traj_f6.t_heat_sp_c,
            f6_t_cool_sp_c=traj_f6.t_cool_sp_c,
            f6_rh_hum_sp_percent=traj_f6.rh_hum_sp_percent,
            f6_rh_dehum_sp_percent=traj_f6.rh_dehum_sp_percent,
            f2_t_heat_sp_c=traj_f2.t_heat_sp_c,
            f2_t_cool_sp_c=traj_f2.t_cool_sp_c,
            f2_rh_hum_sp_percent=traj_f2.rh_hum_sp_percent,
            f2_rh_dehum_sp_percent=traj_f2.rh_dehum_sp_percent,
        )

    starts_summary = [
        {
            "start_name": s.start_name,
            "seed": s.seed,
            "init_elec_kwh": s.init_elec_kwh,
            "init_eui_kwh_m2": s.init_eui_kwh_m2,
            "init_violation": s.init_violation,
            "init_feasible": s.init_feasible,
            "final_elec_kwh": s.final_elec_kwh,
            "final_eui_kwh_m2": s.final_eui_kwh_m2,
            "final_violation": s.final_violation,
            "final_feasible": s.final_feasible,
            "violation_breakdown": s.violation_breakdown,
            "improvement_vs_init_kwh": s.improvement_vs_init_kwh,
            "improvement_vs_init_percent": s.improvement_vs_init_percent,
            "n_grad_steps": s.n_grad_steps,
        }
        for s in rep.starts
    ]

    f6_init_eui = next(s.init_eui_kwh_m2 for s in rep.starts if s.start_name == "init_f6")
    gap_vs_f6 = 100.0 * (f6_init_eui - rep.best_eui_kwh_m2) / max(f6_init_eui, 1e-6)
    tag_c = "ATL" if include_comfort else "NoComf"
    print(
        f"  [S3.3] {climate:9s}/{tier:7s}/{profile:16s}/{tag_c:6s}: "
        f"best={rep.best_eui_kwh_m2:.2f} kWh/m2 ({rep.best_start_name}, viol={rep.best_violation:.1e}) | "
        f"F6={f6_init_eui:.2f} (F4 vs F6: {gap_vs_f6:+.2f}%) | spread={rep.max_feasible_spread_percent:.2f}%",
        flush=True,
    )

    return {
        "climate": climate,
        "tier": tier,
        "city": epw.city,
        "object_profile": profile,
        "include_visitor_comfort": include_comfort,
        "best_start_name": rep.best_start_name,
        "best_elec_kwh": rep.best_elec_kwh,
        "best_eui_kwh_m2": rep.best_eui_kwh_m2,
        "best_violation": rep.best_violation,
        "best_feasible": rep.best_feasible,
        "violation_tolerance": rep.violation_tolerance,
        "gaps_to_best_kwh": rep.gaps_to_best_kwh,
        "gaps_to_best_percent": rep.gaps_to_best_percent,
        "max_feasible_spread_percent": rep.max_feasible_spread_percent,
        "starts": starts_summary,
        "best_evaluation": ev_best,
    }


def _render_multistart_svg(cases: list[dict[str, Any]], out_path: Path) -> None:
    """Plot all 5 multi-start final EUIs vs init_f6 and init_f2 on primary ATL matrix."""
    atl = {(c["climate"], c["object_profile"]): c for c in cases if c["include_visitor_comfort"]}
    start_cols = {
        "init_f2": "#ff7f0e",
        "init_f6": "#1f77b4",
        "init_rand_0": "#2ca02c",
        "init_rand_1": "#9467bd",
        "init_rand_2": "#d62728",
    }

    w, h = 1120, 440
    pad_l, pad_r, pad_t, pad_b = 62, 25, 72, 62
    pw = (w - pad_l - pad_r - 45) / 4.0
    ph = h - pad_t - pad_b

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14.5px;font-weight:bold;} .lbl{font-size:10px;} .tick{font-size:8.5px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="25" class="title">Task S3.3 F4 Multi-Start Final EUI [kWh/m2/y] Across 5 Initializations (Modern Tier, Opening-Hour ATL)</text>',
        f'<text x="{pad_l}" y="44" class="lbl">Orange: init_f2 | Blue: init_f6 | Green/Purple/Red: 3 random perturbations (seeds 101, 102, 103); black tick = F6 init</text>',
    ]
    short_lbl = {"panel_painting": "Panel", "wooden_sculpture": "Sculp", "paper": "Paper", "mixed_organic": "MixOrg"}

    for idx, clim in enumerate(CLIMATES):
        x0 = pad_l + idx * (pw + 15.0)
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{pw:.1f}" height="{ph:.1f}" fill="#fafafa" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{pad_t - 8}" text-anchor="middle" class="lbl" font-weight="bold">{clim.upper()}</text>')

        vals = [s["final_eui_kwh_m2"] for p in S33_PRIMARY_PROFILES for s in atl[(clim, p)]["starts"]]
        vals += [s["init_eui_kwh_m2"] for p in S33_PRIMARY_PROFILES for s in atl[(clim, p)]["starts"] if s["start_name"] == "init_f6"]
        y_max = max(max(vals) * 1.15, 25.0)

        for k in range(5):
            yv = y_max * k / 4.0
            yy = pad_t + ph - (yv / y_max) * ph
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + pw:.1f}" y2="{yy:.1f}" stroke="#eee"/>')
            parts.append(f'<text x="{x0 - 4:.1f}" y="{yy + 3:.1f}" text-anchor="end" class="tick">{yv:.0f}</text>')

        slot = pw / len(S33_PRIMARY_PROFILES)
        bw = slot * 0.15
        for j, prof in enumerate(S33_PRIMARY_PROFILES):
            c = atl[(clim, prof)]
            cx = x0 + (j + 0.5) * slot
            f6_e = next(s["init_eui_kwh_m2"] for s in c["starts"] if s["start_name"] == "init_f6")
            yf6 = pad_t + ph - (f6_e / y_max) * ph
            parts.append(f'<line x1="{cx - slot*0.42:.1f}" y1="{yf6:.1f}" x2="{cx + slot*0.42:.1f}" y2="{yf6:.1f}" stroke="#111" stroke-dasharray="3,2" stroke-width="1.2"/>')
            for s_i, s in enumerate(c["starts"]):
                bx = cx + (s_i - 2.5) * (bw + 1.2)
                bh = (s["final_eui_kwh_m2"] / y_max) * ph
                by = pad_t + ph - bh
                scol = start_cols[s["start_name"]]
                parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{scol}" opacity="0.88"/>')
            parts.append(f'<text x="{cx:.1f}" y="{pad_t + ph + 15}" text-anchor="middle" class="tick">{short_lbl[prof]}</text>')

    parts.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _render_f4_vs_baselines_svg(cases: list[dict[str, Any]], out_path: Path) -> None:
    """Plot F4 additional savings [%] vs F6_seasonal_ATL and vs best air baseline (F1-F3)."""
    atl = {(c["climate"], c["object_profile"]): c for c in cases if c["include_visitor_comfort"]}

    w, h = 1120, 430
    pad_l, pad_r, pad_t, pad_b = 62, 25, 72, 62
    pw = (w - pad_l - pad_r - 45) / 4.0
    ph = h - pad_t - pad_b

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14.5px;font-weight:bold;} .lbl{font-size:10px;} .tick{font-size:8.5px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="25" class="title">Task S3.3 F4 Additional Electricity Savings [%] vs F6_seasonal_ATL (Blue) and vs Best Air Baseline F2/F3 (Orange)</text>',
        f'<text x="{pad_l}" y="44" class="lbl">Modern Tier, Opening-Hour ATL Comfort; red dashed line = 5.0% G1 dynamic-control threshold</text>',
    ]
    short_lbl = {"panel_painting": "Panel", "wooden_sculpture": "Sculp", "paper": "Paper", "mixed_organic": "MixOrg"}

    y_max = 80.0
    def _y(v: float) -> float:
        return pad_t + ph - (max(0.0, min(y_max, v)) / y_max) * ph

    y5 = _y(5.0)
    for idx, clim in enumerate(CLIMATES):
        x0 = pad_l + idx * (pw + 15.0)
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{pw:.1f}" height="{ph:.1f}" fill="#fafafa" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{pad_t - 8}" text-anchor="middle" class="lbl" font-weight="bold">{clim.upper()}</text>')
        for yv in (0, 20, 40, 60, 80):
            yy = _y(yv)
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + pw:.1f}" y2="{yy:.1f}" stroke="#eee"/>')
            if idx == 0:
                parts.append(f'<text x="{x0 - 6:.1f}" y="{yy + 3:.1f}" text-anchor="end" class="tick">{yv}%</text>')
        parts.append(f'<line x1="{x0:.1f}" y1="{y5:.1f}" x2="{x0 + pw:.1f}" y2="{y5:.1f}" stroke="#d62728" stroke-dasharray="4,3" stroke-width="1.3"/>')

        slot = pw / len(S33_PRIMARY_PROFILES)
        bw = slot * 0.34
        for j, prof in enumerate(S33_PRIMARY_PROFILES):
            comp = atl[(clim, prof)]["comparisons"]
            cx = x0 + (j + 0.5) * slot
            for dx, val, col in (
                (-bw - 1.0, comp["saving_vs_f6_percent"], "#1f77b4"),
                (1.0, comp["saving_vs_best_air_percent"], "#ff7f0e"),
            ):
                by = _y(val)
                bh = max(pad_t + ph - by, 1.0)
                parts.append(f'<rect x="{cx + dx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col}" opacity="0.9"/>')
                parts.append(f'<text x="{cx + dx + bw/2:.1f}" y="{by - 3:.1f}" text-anchor="middle" class="tick">{val:.1f}</text>')
            parts.append(f'<text x="{cx:.1f}" y="{pad_t + ph + 15}" text-anchor="middle" class="tick">{short_lbl[prof]}</text>')

    parts.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Task S3.3 F4 perfect-foresight multi-start AL benchmark.")
    parser.add_argument("--weather-dir", action="append", default=[])
    parser.add_argument("--s31-json", type=str, default="results_summary/S3.1/baseline_results.json")
    parser.add_argument("--s32-json", type=str, default="results_summary/S3.2/f6_results.json")
    parser.add_argument("--out-dir", type=str, default="results_summary/S3.3")
    parser.add_argument("--traj-dir", type=str, default="results/S3.3_trajectories")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--git-commit", type=str, default="")
    parser.add_argument("--n-outer-s1", type=int, default=5)
    parser.add_argument("--n-inner-s1", type=int, default=16)
    parser.add_argument("--n-outer-s2", type=int, default=2)
    parser.add_argument("--n-inner-s2", type=int, default=12)
    parser.add_argument("--reuse-json", type=str, default="", help="Optional existing f4_results.json to reuse unchanged cases.")
    parser.add_argument("--rerun-climates", type=str, default="", help="Comma-separated climates to recompute when --reuse-json is set.")
    args = parser.parse_args(argv)

    out_dir = (REPO_ROOT / args.out_dir) if not Path(args.out_dir).is_absolute() else Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    traj_dir = (REPO_ROOT / args.traj_dir) if not Path(args.traj_dir).is_absolute() else Path(args.traj_dir)

    s31_data = json.loads((REPO_ROOT / args.s31_json).read_text(encoding="utf-8"))
    s31_lookup = {(c["climate"], c["tier"]): {r["name"]: r for r in c["results"]} for c in s31_data["cells"]}

    s32_data = json.loads((REPO_ROOT / args.s32_json).read_text(encoding="utf-8"))
    s32_lookup = {
        (r["climate"], r["tier"], r["object_profile"], r["sensitivity_mode"], r["include_visitor_comfort"]): r
        for r in s32_data["records"]
    }

    epw_paths = discover_s31_epws([Path(d) for d in args.weather_dir])

    jobs: list[tuple[Any, ...]] = []
    # 1. Primary ATL matrix: 4 climates x 4 object profiles (modern tier)
    for c in CLIMATES:
        for prof in S33_PRIMARY_PROFILES:
            f6_rec = s32_lookup[(c, "modern", prof, "nominal", True)]
            f6_band = f6_rec["seasonal"]["derived_band"]
            jobs.append((c, "modern", str(epw_paths[c]), prof, True, f6_band, True, str(traj_dir), args.n_outer_s1, args.n_inner_s1, args.n_outer_s2, args.n_inner_s2))

    # 2. Supplementary no-comfort: 2 climates (amsterdam, tampa) x 2 profiles (wooden_sculpture, paper)
    for c in ("amsterdam", "tampa"):
        for prof in ("wooden_sculpture", "paper"):
            f6_rec = s32_lookup[(c, "modern", prof, "nominal", False)]
            f6_band = f6_rec["annual"]["derived_band"]
            jobs.append((c, "modern", str(epw_paths[c]), prof, False, f6_band, False, str(traj_dir), args.n_outer_s1, args.n_inner_s1, args.n_outer_s2, args.n_inner_s2))

    cases_map: dict[tuple[str, str, bool], dict[str, Any]] = {}
    rerun_set = {c.strip().lower() for c in args.rerun_climates.split(",") if c.strip()} if args.rerun_climates else set()
    if args.reuse_json:
        prev = json.loads(Path(args.reuse_json).read_text(encoding="utf-8"))
        for c_prev in prev["cases"]:
            if rerun_set and c_prev["climate"] in rerun_set:
                continue
            cases_map[(c_prev["climate"], c_prev["object_profile"], c_prev["include_visitor_comfort"])] = c_prev

    all_jobs = list(jobs)
    jobs = [j for j in all_jobs if (j[0], j[3], j[4]) not in cases_map]
    print(f"[S3.3] Running {len(jobs)}/{len(all_jobs)} F4 5-start AL cases ({len(jobs)*5} full-year 8760h PyTorch runs) across {args.workers} workers...", flush=True)

    if args.workers > 1 and jobs:
        with ProcessPoolExecutor(max_workers=min(args.workers, len(jobs))) as pool:
            futs = [pool.submit(_run_f4_case, j) for j in jobs]
            for fut in as_completed(futs):
                res = fut.result()
                cases_map[(res["climate"], res["object_profile"], res["include_visitor_comfort"])] = res
    else:
        for j in jobs:
            res = _run_f4_case(j)
            cases_map[(res["climate"], res["object_profile"], res["include_visitor_comfort"])] = res

    ordered_cases = [cases_map[(j[0], j[3], j[4])] for j in all_jobs]

    # Attach comparisons vs F0, F1-F3 best air baseline (feasible or standard), and F6
    for case in ordered_cases:
        c = case["climate"]
        tr = case["tier"]
        prof = case["object_profile"]
        cmf = case["include_visitor_comfort"]
        bmap = s31_lookup[(c, tr)]
        suf = "_ATL" if cmf else ""
        e_f4 = case["best_elec_kwh"]
        e_f0 = bmap["F0_fixed_21C_50RH"]["energy"]["total_elec_kwh"]
        e_f2_a1 = bmap[f"F2_ASHRAE_A1{suf}"]["energy"]["total_elec_kwh"]
        e_f2_biz = bmap[f"F2_Bizot_2023{suf}"]["energy"]["total_elec_kwh"]
        e_f3_a1 = bmap["F3_Kramer2017_ASHRAE_A1"]["energy"]["total_elec_kwh"]
        # Best among standard air baselines (F1, F2_AA/A1/A2/Bizot, F3_AA/A1/A2) on matching comfort basis
        air_cands = [
            f"F1_seasonal_Bizot_2023{suf}",
            f"F1_seasonal_ASHRAE_A1{suf}",
            f"F2_ASHRAE_AA{suf}",
            f"F2_ASHRAE_A1{suf}",
            f"F2_ASHRAE_A2{suf}",
            f"F2_Bizot_2023{suf}",
        ]
        if cmf:
            air_cands.extend(["F3_Kramer2017_ASHRAE_AA", "F3_Kramer2017_ASHRAE_A1", "F3_Kramer2017_ASHRAE_A2"])
        best_air_name = min(air_cands, key=lambda n: bmap[n]["energy"]["total_elec_kwh"])
        e_best_air = bmap[best_air_name]["energy"]["total_elec_kwh"]

        f6_rec = s32_lookup[(c, tr, prof, "nominal", cmf)]
        f6_ev = f6_rec["seasonal"] if cmf else f6_rec["annual"]
        e_f6 = f6_ev["energy"]["total_elec_kwh"]

        e_best_all = min(e_best_air, e_f6)
        best_all_name = f6_ev["name"] if e_f6 <= e_best_air else best_air_name

        case["comparisons"] = {
            "f0_eui_kwh_m2": bmap["F0_fixed_21C_50RH"]["energy"]["eui_kwh_m2"],
            "f2_a1_eui_kwh_m2": bmap[f"F2_ASHRAE_A1{suf}"]["energy"]["eui_kwh_m2"],
            "f2_bizot_eui_kwh_m2": bmap[f"F2_Bizot_2023{suf}"]["energy"]["eui_kwh_m2"],
            "f3_a1_eui_kwh_m2": bmap["F3_Kramer2017_ASHRAE_A1"]["energy"]["eui_kwh_m2"],
            "best_air_name": best_air_name,
            "best_air_eui_kwh_m2": bmap[best_air_name]["energy"]["eui_kwh_m2"],
            "f6_name": f6_ev["name"],
            "f6_eui_kwh_m2": f6_ev["energy"]["eui_kwh_m2"],
            "best_overall_baseline_name": best_all_name,
            "best_overall_baseline_eui_kwh_m2": e_best_all / 463.6,
            "saving_vs_f0_percent": 100.0 * (e_f0 - e_f4) / max(e_f0, 1e-6),
            "saving_vs_f2_a1_percent": 100.0 * (e_f2_a1 - e_f4) / max(e_f2_a1, 1e-6),
            "saving_vs_f2_bizot_percent": 100.0 * (e_f2_biz - e_f4) / max(e_f2_biz, 1e-6),
            "saving_vs_f3_a1_percent": 100.0 * (e_f3_a1 - e_f4) / max(e_f3_a1, 1e-6),
            "saving_vs_best_air_percent": 100.0 * (e_best_air - e_f4) / max(e_best_air, 1e-6),
            "saving_vs_f6_percent": 100.0 * (e_f6 - e_f4) / max(e_f6, 1e-6),
            "saving_vs_best_overall_percent": 100.0 * (e_best_all - e_f4) / max(e_best_all, 1e-6),
        }

    all_feasible = all(c["best_feasible"] and c["best_violation"] <= F4_VIOLATION_TOL for c in ordered_cases)
    never_worse_init = all(
        s["final_elec_kwh"] <= s["init_elec_kwh"] + 1e-6
        for c in ordered_cases
        for s in c["starts"]
        if s["init_feasible"]
    )

    commit_str = args.git_commit.strip() if args.git_commit.strip() else _git_short_commit()
    payload = {
        "git_commit": commit_str,
        "random_seeds": list(RAND_SEEDS),
        "climates": list(CLIMATES),
        "primary_profiles": list(S33_PRIMARY_PROFILES),
        "epw_files": {k: str(v.name) for k, v in epw_paths.items()},
        "rom_settings": {
            "use_s13_params": True,
            "opt_stage1_beta": [4.0, 2500.0],
            "opt_stage2_beta": [25.0, 25000.0],
            "eval_near_hard_beta": [200.0, 200000.0],
            "n_grad_steps": args.n_outer_s1 * args.n_inner_s1 + args.n_outer_s2 * args.n_inner_s2,
        },
        "thresholds": make_damage_thresholds("nominal").to_dict(),
        "violation_tolerance": F4_VIOLATION_TOL,
        "all_best_feasible": all_feasible,
        "all_feasible_starts_never_worse": never_worse_init,
        "cases": ordered_cases,
    }
    (out_dir / "f4_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    _render_multistart_svg(ordered_cases, out_dir / "f4_multistart_spread.svg")
    _render_f4_vs_baselines_svg(ordered_cases, out_dir / "f4_vs_baselines_gap.svg")

    md: list[str] = [
        "# Task S3.3: F4 Perfect-Foresight Augmented Lagrangian Benchmark Summary",
        "",
        f"- **Commit**: `{commit_str}` | **Random perturbation seeds**: `{list(RAND_SEEDS)}`.",
        "- **Optimizer**: Batched PyTorch exact discrete adjoint (`_MuseumRolloutFn`) + Rockafellar-Wets Augmented Lagrangian + projected Adam (`104` full-year gradient steps across 2 smoothness-continuation stages: `beta=4/2500 -> 25/25000`), with every checkpoint and final metric audited on the **near-hard** ROM (`beta_t=200.0, beta_w=200000.0`).",
        f"- **Constraint audit (`tol = {F4_VIOLATION_TOL:.0e}`)**: Object damage (`LM >= 0.75`, `G <= 0.10`, `MaxSR <= 0.80`), strict setpoint outer box (`T_sp in [10, 30] C`, `RH_sp in [15, 75]%`) + realized air bounds (`T_air` within `+-0.50 C` on 100% of hours, `RH_air <= 75.5%` on 100% of hours, `< 14.5%` transient fraction `<= 0.5%`), opening-hour Kramer 90% ATL comfort (`>= 99.5%` within `+-0.25 C` & peak `<= 0.50 C`), and explicit per-zone HVAC capacity limits (`<= 100.01%`).",
        f"- **Acceptance checks**: All best F4 solutions strictly zero-violation: **{all_feasible}** (`{sum(c['best_feasible'] for c in ordered_cases)}/{len(ordered_cases)}`); all feasible initializations never worsened: **{never_worse_init}**.",
        "",
        "## 1. Primary Matrix (Modern Tier, Opening-Hour ATL): F4 vs F0, F2, F3, and F6",
        "",
        "| Climate | Object Profile | F0 EUI | Best Air (`F1-F3`) EUI | F6 Seas EUI | **F4 Best EUI** | F4 vs F0 | F4 vs Best Air | **F4 vs F6** | Best Start | Max Viol | Open ATL% | Binding Damage |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|",
    ]

    def _dmg_str(ev: dict[str, Any], prof: str) -> str:
        d = ev["damage"]
        if prof == "paper":
            return f"PaperLM={d['paper']['lm_eq_worst']:.2f}, G={d['paper']['mould_index_max']:.3f}"
        if prof in ("panel_painting", "wooden_sculpture"):
            return f"LM={d[prof]['lm_eq_worst']:.2f}, SR={d[prof]['mech_max_strain_ratio_worst']:.2f}"
        return f"PapLM={d['paper']['lm_eq_worst']:.2f}, ScSR={d['wooden_sculpture']['mech_max_strain_ratio_worst']:.2f}, FuSR={d['wooden_furniture']['mech_max_strain_ratio_worst']:.2f}"

    for c in ordered_cases:
        if not c["include_visitor_comfort"]:
            continue
        cp = c["comparisons"]
        ev = c["best_evaluation"]
        md.append(
            f"| {c['climate']} | `{c['object_profile']}` | {cp['f0_eui_kwh_m2']:.1f} | "
            f"{cp['best_air_eui_kwh_m2']:.1f} (`{cp['best_air_name']}`) | {cp['f6_eui_kwh_m2']:.1f} | "
            f"**{c['best_eui_kwh_m2']:.2f}** | {cp['saving_vs_f0_percent']:+.1f}% | "
            f"{cp['saving_vs_best_air_percent']:+.1f}% | **{cp['saving_vs_f6_percent']:+.2f}%** | "
            f"`{c['best_start_name']}` | {c['best_violation']:.1e} | "
            f"{ev['comfort']['atl_90_open_compliance_frac']*100.0:.1f}% | {_dmg_str(ev, c['object_profile'])} |"
        )

    md.extend(
        [
            "",
            "## 2. Multi-Start Comparison (5 Initializations per Case: F2, F6, 3 Random Perturbations)",
            "",
            "Reports each start's final EUI `[kWh/m2]` (and gap relative to the best start `[%]`), plus whether the start began feasible (`init_viol <= 1e-6`).",
            "",
            "| Climate | Profile | Basis | `init_f2` Final (Gap) | `init_f6` Final (Gap) | `rand_0` Final (Gap) | `rand_1` Final (Gap) | `rand_2` Final (Gap) | Feasible Spread |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for c in ordered_cases:
        by_s = {s["start_name"]: s for s in c["starts"]}
        basis = "ATL" if c["include_visitor_comfort"] else "NoComf"
        cols = []
        for sn in ("init_f2", "init_f6", "init_rand_0", "init_rand_1", "init_rand_2"):
            sr = by_s[sn]
            g = c["gaps_to_best_percent"][sn]
            flag = "" if sr["final_feasible"] else " [infeas]"
            cols.append(f"{sr['final_eui_kwh_m2']:.2f} ({g:+.2f}%){flag}")
        md.append(
            f"| {c['climate']} | `{c['object_profile']}` | `{basis}` | "
            + " | ".join(cols)
            + f" | {c['max_feasible_spread_percent']:.2f}% |"
        )

    md.extend(
        [
            "",
            "## 3. Supplementary No-Comfort Matrix (`amsterdam`, `tampa` x `wooden_sculpture`, `paper`)",
            "",
            "| Climate | Object Profile | F0 EUI | F6 Ann (NoComf) EUI | **F4 Best EUI** | F4 vs F0 | **F4 vs F6** | Best Start | Max Viol | Open ATL% |",
            "|---|---|---:|---:|---:|---:|---:|---|---:|---:|",
        ]
    )
    for c in ordered_cases:
        if c["include_visitor_comfort"]:
            continue
        cp = c["comparisons"]
        ev = c["best_evaluation"]
        md.append(
            f"| {c['climate']} | `{c['object_profile']}` | {cp['f0_eui_kwh_m2']:.1f} | "
            f"{cp['f6_eui_kwh_m2']:.1f} | **{c['best_eui_kwh_m2']:.2f}** | "
            f"{cp['saving_vs_f0_percent']:+.1f}% | **{cp['saving_vs_f6_percent']:+.2f}%** | "
            f"`{c['best_start_name']}` | {c['best_violation']:.1e} | "
            f"{ev['comfort']['atl_90_open_compliance_frac']*100.0:.1f}% |"
        )

    (out_dir / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[S3.3] Wrote results and SVG plots to {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
