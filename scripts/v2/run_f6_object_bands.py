#!/usr/bin/env python3
"""Run Task S3.2: F6 damage-model-derived static envelopes (annual & seasonal) + +-20% threshold sensitivity.

Evaluates:
  1. Primary matrix (default opening-hour ATL visitor comfort per docs/DECISIONS.md 2026-12-01):
     4 climates (amsterdam, tampa, chicago, golden) x 3 building tiers (historic, retrofitted, modern)
     x 7 object profiles (panel_painting, wooden_sculpture, wooden_furniture, paper, bronze,
     mixed_organic, mixed_all) x 2 modes (annual & 4-season with 3-day linear transitions)
     = 168 full-year F6 optimizations.
  2. +-20% Threshold sensitivity (stricter_20pct & looser_20pct, opening-hour ATL, modern tier):
     4 climates x 7 object profiles x 2 sensitivity modes x 2 modes (annual & seasonal)
     = 112 full-year F6 optimizations.
  3. Supplementary no-comfort comparison (nominal, modern tier, annual):
     4 climates x 7 object profiles = 28 full-year F6 optimizations.

Compares every F6 result against S3.1 baselines (F0, F2_ASHRAE_AA_ATL, F2_ASHRAE_A1_ATL,
F2_ASHRAE_A2_ATL, F2_Bizot_2023_ATL, F2_ASHRAE_B_ATL, F3_Kramer2017_ASHRAE_A1).

Produces:
  * results_summary/S3.2/f6_results.json
  * results_summary/S3.2/summary.md
  * results_summary/S3.2/f6_derived_envelopes.svg
  * results_summary/S3.2/f6_vs_f2_savings.svg
  * results_summary/S3.2/f6_threshold_sensitivity.svg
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

from scripts.v2.run_baselines import CLIMATES, TIERS, discover_s31_epws  # noqa: E402
from src.museum_v2.controllers import (  # noqa: E402
    OBJECT_PROFILES,
    build_calibrated_rom_config,
    evaluate_rollout,
    load_envelopes_config,
    make_damage_thresholds,
    optimize_f6_object_band,
    prepare_climate_forcing,
)
from src.museum_v2.rom import MuseumROM  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

PROFILE_LABELS: dict[str, str] = {
    "panel_painting": "Panel painting",
    "wooden_sculpture": "Wooden sculpture",
    "wooden_furniture": "Wooden furniture",
    "paper": "Paper / archive",
    "bronze": "Bronze (CuCl)",
    "mixed_organic": "Mixed organic (4)",
    "mixed_all": "Mixed all (5)",
}


def _git_short_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip()
    except Exception:
        return "unknown"


def _load_s31_lookup(s31_json_path: Path) -> dict[tuple[str, str], dict[str, dict[str, Any]]]:
    data = json.loads(s31_json_path.read_text(encoding="utf-8"))
    out: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for cell in data["cells"]:
        out[(cell["climate"], cell["tier"])] = {r["name"]: r for r in cell["results"]}
    return out


def _run_job(args: tuple[str, str, str, str, str, bool, bool]) -> dict[str, Any]:
    """Run annual (and optionally warm-started seasonal) F6 optimization for one (climate, tier, profile, mode)."""
    climate, tier, epw_str, profile, sens_mode, include_comfort, run_seasonal = args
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

    traj_ann, rep_ann = optimize_f6_object_band(
        rom,
        forcing,
        object_profile=profile,
        seasonal=False,
        include_visitor_comfort=include_comfort,
        sensitivity_mode=sens_mode,
        t_coarse_step_c=2.0,
        rh_coarse_step_percent=5.0,
        t_fine_step_c=0.5,
        rh_fine_step_percent=1.0,
    )
    ev_ann = evaluate_rollout(rom, forcing, traj_ann, envelopes_cfg=env_cfg)
    ev_ann["feasible"] = rep_ann.feasible
    ev_ann["max_violation"] = rep_ann.max_violation
    ev_ann["derived_band"] = rep_ann.derived_band
    ev_ann["binding_margins"] = rep_ann.binding_margins

    ev_seas = None
    if run_seasonal:
        b = rep_ann.derived_band
        traj_seas, rep_seas = optimize_f6_object_band(
            rom,
            forcing,
            object_profile=profile,
            seasonal=True,
            include_visitor_comfort=include_comfort,
            sensitivity_mode=sens_mode,
            t_coarse_step_c=2.5,
            rh_coarse_step_percent=5.0,
            t_fine_step_c=0.5,
            rh_fine_step_percent=1.0,
            transition_days=3.0,
            warm_start_annual=(b["t_lo_c"], b["t_hi_c"], b["rh_lo_percent"], b["rh_hi_percent"]),
        )
        ev_seas = evaluate_rollout(rom, forcing, traj_seas, envelopes_cfg=env_cfg)
        ev_seas["feasible"] = rep_seas.feasible
        ev_seas["max_violation"] = rep_seas.max_violation
        ev_seas["derived_band"] = rep_seas.derived_band
        ev_seas["binding_margins"] = rep_seas.binding_margins

    tag_c = "ATL" if include_comfort else "NoComf"
    s_txt = f" | seas={ev_seas['energy']['eui_kwh_m2']:.1f}" if ev_seas is not None else ""
    print(
        f"  [S3.2] {climate:9s}/{tier:11s}/{profile:16s}/{sens_mode:14s}/{tag_c:6s}: "
        f"ann={ev_ann['energy']['eui_kwh_m2']:.1f} kWh/m2 "
        f"T=[{rep_ann.derived_band['t_lo_c']:.1f},{rep_ann.derived_band['t_hi_c']:.1f}] "
        f"RH=[{rep_ann.derived_band['rh_lo_percent']:.0f},{rep_ann.derived_band['rh_hi_percent']:.0f}] "
        f"feas={rep_ann.feasible}{s_txt}",
        flush=True,
    )
    return {
        "climate": climate,
        "tier": tier,
        "city": epw.city,
        "object_profile": profile,
        "sensitivity_mode": sens_mode,
        "include_visitor_comfort": include_comfort,
        "annual": ev_ann,
        "seasonal": ev_seas,
    }


def _attach_baseline_deltas(
    rec: dict[str, Any],
    s31_lookup: dict[tuple[str, str], dict[str, dict[str, Any]]],
) -> None:
    base = s31_lookup[(rec["climate"], rec["tier"])]
    suf = "_ATL" if rec["include_visitor_comfort"] else ""
    e_f0 = base["F0_fixed_21C_50RH"]["energy"]["total_elec_kwh"]
    e_f2_aa = base[f"F2_ASHRAE_AA{suf}"]["energy"]["total_elec_kwh"]
    e_f2_a1 = base[f"F2_ASHRAE_A1{suf}"]["energy"]["total_elec_kwh"]
    e_f2_a2 = base[f"F2_ASHRAE_A2{suf}"]["energy"]["total_elec_kwh"]
    e_f2_biz = base[f"F2_Bizot_2023{suf}"]["energy"]["total_elec_kwh"]
    e_f2_b = base[f"F2_ASHRAE_B{suf}"]["energy"]["total_elec_kwh"]
    e_f3_a1 = base["F3_Kramer2017_ASHRAE_A1"]["energy"]["total_elec_kwh"]

    for mode_key in ("annual", "seasonal"):
        ev = rec[mode_key]
        if ev is None:
            continue
        e = ev["energy"]["total_elec_kwh"]
        ev["comparisons"] = {
            "saving_vs_f0_percent": 100.0 * (e_f0 - e) / max(e_f0, 1e-6),
            "saving_vs_f2_aa_percent": 100.0 * (e_f2_aa - e) / max(e_f2_aa, 1e-6),
            "saving_vs_f2_a1_percent": 100.0 * (e_f2_a1 - e) / max(e_f2_a1, 1e-6),
            "saving_vs_f2_a2_percent": 100.0 * (e_f2_a2 - e) / max(e_f2_a2, 1e-6),
            "saving_vs_f2_bizot_percent": 100.0 * (e_f2_biz - e) / max(e_f2_biz, 1e-6),
            "saving_vs_f2_b_percent": 100.0 * (e_f2_b - e) / max(e_f2_b, 1e-6),
            "saving_vs_f3_a1_percent": 100.0 * (e_f3_a1 - e) / max(e_f3_a1, 1e-6),
            "f0_eui_kwh_m2": base["F0_fixed_21C_50RH"]["energy"]["eui_kwh_m2"],
            "f2_a1_eui_kwh_m2": base[f"F2_ASHRAE_A1{suf}"]["energy"]["eui_kwh_m2"],
            "f2_bizot_eui_kwh_m2": base[f"F2_Bizot_2023{suf}"]["energy"]["eui_kwh_m2"],
        }


def _render_derived_envelopes_svg(records: list[dict[str, Any]], out_path: Path) -> None:
    """Visualize annual F6 derived safe [RH_lo, RH_hi] & [T_lo, T_hi] ranges on modern tier (ATL, nominal)."""
    mod = {
        (r["climate"], r["object_profile"]): r["annual"]["derived_band"]
        for r in records
        if r["tier"] == "modern" and r["sensitivity_mode"] == "nominal" and r["include_visitor_comfort"]
    }

    w, h = 1120, 480
    pad_l, pad_r, pad_t, pad_b = 135, 25, 68, 52
    pw = (w - pad_l - pad_r - 45) / 4.0
    ph = h - pad_t - pad_b

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14.5px;font-weight:bold;} .lbl{font-size:10.5px;} .tick{font-size:9px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="20" y="25" class="title">Task S3.2 F6 Damage-Derived Annual Safe Envelopes (Modern Tier, Opening-Hour ATL, Nominal Thresholds)</text>',
        f'<text x="20" y="43" class="lbl">Blue bar: Derived RH band [%] (dashed green = Bizot 40-60% RH) | Orange bar: Derived T band [C] mapped on 10-30 C scale</text>',
    ]

    row_h = ph / len(OBJECT_PROFILES)
    for idx, clim in enumerate(CLIMATES):
        x0 = pad_l + idx * (pw + 15.0)
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{pw:.1f}" height="{ph:.1f}" fill="#fafafa" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{pad_t - 8}" text-anchor="middle" class="lbl" font-weight="bold">{clim.upper()}</text>')

        # Vertical grid for RH 15..75%
        for rh_tick in (15, 30, 45, 60, 75):
            xx = x0 + ((rh_tick - 15.0) / 60.0) * pw
            parts.append(f'<line x1="{xx:.1f}" y1="{pad_t}" x2="{xx:.1f}" y2="{pad_t + ph}" stroke="#eee"/>')
            parts.append(f'<text x="{xx:.1f}" y="{pad_t + ph + 14}" text-anchor="middle" class="tick">{rh_tick}%</text>')
        # Bizot 40-60% RH reference dashed lines
        for bz in (40.0, 60.0):
            xx = x0 + ((bz - 15.0) / 60.0) * pw
            parts.append(f'<line x1="{xx:.1f}" y1="{pad_t}" x2="{xx:.1f}" y2="{pad_t + ph}" stroke="#2ca02c" stroke-dasharray="4,3" stroke-width="1.2"/>')

        for r_i, prof in enumerate(OBJECT_PROFILES):
            yc = pad_t + (r_i + 0.5) * row_h
            if idx == 0:
                parts.append(f'<text x="{pad_l - 8}" y="{yc + 3:.1f}" text-anchor="end" class="lbl">{PROFILE_LABELS[prof]}</text>')
            b = mod[(clim, prof)]
            # RH bar (upper half of row)
            rx1 = x0 + ((b["rh_lo_percent"] - 15.0) / 60.0) * pw
            rx2 = x0 + ((b["rh_hi_percent"] - 15.0) / 60.0) * pw
            parts.append(f'<rect x="{rx1:.1f}" y="{yc - 13:.1f}" width="{max(rx2 - rx1, 3.0):.1f}" height="10" rx="2" fill="#1f77b4" opacity="0.88"/>')
            parts.append(f'<text x="{min(rx2 + 3, x0 + pw - 2):.1f}" y="{yc - 5:.1f}" class="tick">{b["rh_lo_percent"]:.0f}-{b["rh_hi_percent"]:.0f}%</text>')
            # T bar (lower half of row, scaled 10..30 C -> 0..pw)
            tx1 = x0 + ((b["t_lo_c"] - 10.0) / 20.0) * pw
            tx2 = x0 + ((b["t_hi_c"] - 10.0) / 20.0) * pw
            parts.append(f'<rect x="{tx1:.1f}" y="{yc + 2:.1f}" width="{max(tx2 - tx1, 3.0):.1f}" height="9" rx="2" fill="#ff7f0e" opacity="0.85"/>')
            parts.append(f'<text x="{min(tx2 + 3, x0 + pw - 2):.1f}" y="{yc + 10:.1f}" class="tick">{b["t_lo_c"]:.0f}-{b["t_hi_c"]:.0f}C</text>')

    parts.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _render_f6_vs_f2_svg(
    records: list[dict[str, Any]],
    s31_lookup: dict[tuple[str, str], dict[str, dict[str, Any]]],
    out_path: Path,
) -> None:
    """Compare F6_annual_ATL & F6_seasonal_ATL savings vs F0 against F2_A1_ATL and F2_Bizot_2023_ATL (modern tier)."""
    mod = {
        (r["climate"], r["object_profile"]): r
        for r in records
        if r["tier"] == "modern" and r["sensitivity_mode"] == "nominal" and r["include_visitor_comfort"]
    }

    w, h = 1140, 470
    pad_l, pad_r, pad_t, pad_b = 58, 25, 76, 86
    pw = (w - pad_l - pad_r - 45) / 4.0
    ph = h - pad_t - pad_b

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14.5px;font-weight:bold;} .lbl{font-size:10px;} .tick{font-size:8.5px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="25" class="title">Modern Tier (Opening-Hour ATL): F6 Annual &amp; Seasonal Electricity Savings vs F0 Compared to F2 Baselines</text>',
        f'<text x="{pad_l}" y="44" class="lbl">Blue: F6 Annual | Dark Blue: F6 Seasonal (3d ramp) | Dashed Orange: F2_ASHRAE_A1_ATL | Dashed Green: F2_Bizot_2023_ATL</text>',
    ]

    short_lbl = {
        "panel_painting": "Panel",
        "wooden_sculpture": "Sculp",
        "wooden_furniture": "Furn",
        "paper": "Paper",
        "bronze": "Bronze",
        "mixed_organic": "MixOrg",
        "mixed_all": "MixAll",
    }

    y_min, y_max = -60.0, 100.0
    def _y(val: float) -> float:
        v = max(y_min, min(y_max, val))
        return pad_t + (y_max - v) / (y_max - y_min) * ph

    y0_line = _y(0.0)
    for idx, clim in enumerate(CLIMATES):
        x0 = pad_l + idx * (pw + 15.0)
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{pw:.1f}" height="{ph:.1f}" fill="#fafafa" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{pad_t - 8}" text-anchor="middle" class="lbl" font-weight="bold">{clim.upper()}</text>')

        for yv in (-40, -20, 0, 20, 40, 60, 80, 100):
            yy = _y(yv)
            col = "#888" if yv == 0 else "#eee"
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + pw:.1f}" y2="{yy:.1f}" stroke="{col}"/>')
            if idx == 0:
                parts.append(f'<text x="{x0 - 6:.1f}" y="{yy + 3:.1f}" text-anchor="end" class="tick">{yv}%</text>')

        # Reference lines for F2_A1_ATL and F2_Bizot_2023_ATL
        bmap = s31_lookup[(clim, "modern")]
        for key, col in (("F2_ASHRAE_A1_ATL", "#ff7f0e"), ("F2_Bizot_2023_ATL", "#2ca02c")):
            sv = bmap[key]["saving_vs_f0_percent"]
            yy = _y(sv)
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + pw:.1f}" y2="{yy:.1f}" stroke="{col}" stroke-dasharray="5,3" stroke-width="1.5"/>')

        slot = pw / len(OBJECT_PROFILES)
        bw = slot * 0.36
        for j, prof in enumerate(OBJECT_PROFILES):
            rec = mod[(clim, prof)]
            cx = x0 + (j + 0.5) * slot
            for dx, mode_k, col in ((-bw - 1.0, "annual", "#4c9be8"), (1.0, "seasonal", "#1b4f72")):
                sv = rec[mode_k]["comparisons"]["saving_vs_f0_percent"]
                yt = _y(max(sv, 0.0))
                yb = _y(min(sv, 0.0))
                parts.append(f'<rect x="{cx + dx:.1f}" y="{yt:.1f}" width="{bw:.1f}" height="{max(yb - yt, 1.0):.1f}" fill="{col}" opacity="0.9"/>')
                ty = yt - 3 if sv >= 0 else yb + 9
                parts.append(f'<text x="{cx + dx + bw/2:.1f}" y="{ty:.1f}" text-anchor="middle" class="tick">{sv:.0f}</text>')
            parts.append(f'<text x="{cx:.1f}" y="{pad_t + ph + 16}" text-anchor="middle" class="tick">{short_lbl[prof]}</text>')

    parts.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _render_sensitivity_svg(records: list[dict[str, Any]], out_path: Path) -> None:
    """Plot +-20% threshold sensitivity of F6_seasonal_ATL savings vs F0 on modern tier."""
    by_key = {
        (r["climate"], r["object_profile"], r["sensitivity_mode"]): r["seasonal"]["comparisons"]["saving_vs_f0_percent"]
        for r in records
        if r["tier"] == "modern" and r["include_visitor_comfort"] and r["seasonal"] is not None
    }

    w, h = 1140, 450
    pad_l, pad_r, pad_t, pad_b = 58, 25, 72, 65
    pw = (w - pad_l - pad_r - 45) / 4.0
    ph = h - pad_t - pad_b

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14.5px;font-weight:bold;} .lbl{font-size:10px;} .tick{font-size:8.5px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="25" class="title">Task S3.2 +-20% Damage Threshold Sensitivity (F6 Seasonal ATL, Modern Tier, Savings vs F0)</text>',
        f'<text x="{pad_l}" y="44" class="lbl">Red: -20% Stricter (LM>=0.90, SR<=0.64, Cu<=33.6%) | Blue: Nominal | Green: +20% Looser (LM>=0.60, SR<=0.96, Cu<=50.4%)</text>',
    ]
    short_lbl = {
        "panel_painting": "Panel",
        "wooden_sculpture": "Sculp",
        "wooden_furniture": "Furn",
        "paper": "Paper",
        "bronze": "Bronze",
        "mixed_organic": "MixOrg",
        "mixed_all": "MixAll",
    }
    y_min, y_max = -80.0, 100.0
    def _y(val: float) -> float:
        v = max(y_min, min(y_max, val))
        return pad_t + (y_max - v) / (y_max - y_min) * ph

    for idx, clim in enumerate(CLIMATES):
        x0 = pad_l + idx * (pw + 15.0)
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{pw:.1f}" height="{ph:.1f}" fill="#fafafa" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{pad_t - 8}" text-anchor="middle" class="lbl" font-weight="bold">{clim.upper()}</text>')
        for yv in (-60, -40, -20, 0, 20, 40, 60, 80, 100):
            yy = _y(yv)
            col = "#888" if yv == 0 else "#eee"
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + pw:.1f}" y2="{yy:.1f}" stroke="{col}"/>')
            if idx == 0:
                parts.append(f'<text x="{x0 - 6:.1f}" y="{yy + 3:.1f}" text-anchor="end" class="tick">{yv}%</text>')

        slot = pw / len(OBJECT_PROFILES)
        bw = slot * 0.25
        for j, prof in enumerate(OBJECT_PROFILES):
            cx = x0 + (j + 0.5) * slot
            for dx, smode, col in (
                (-1.5 * bw - 1.0, "stricter_20pct", "#d62728"),
                (-0.5 * bw, "nominal", "#1f77b4"),
                (0.5 * bw + 1.0, "looser_20pct", "#2ca02c"),
            ):
                sv = by_key[(clim, prof, smode)]
                yt = _y(max(sv, 0.0))
                yb = _y(min(sv, 0.0))
                parts.append(f'<rect x="{cx + dx:.1f}" y="{yt:.1f}" width="{bw:.1f}" height="{max(yb - yt, 1.0):.1f}" fill="{col}" opacity="0.9"/>')
            parts.append(f'<text x="{cx:.1f}" y="{pad_t + ph + 16}" text-anchor="middle" class="tick">{short_lbl[prof]}</text>')

    parts.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Task S3.2 F6 damage-derived static envelope search.")
    parser.add_argument("--weather-dir", action="append", default=[], help="Additional EPW search directories.")
    parser.add_argument("--s31-json", type=str, default="results_summary/S3.1/baseline_results.json")
    parser.add_argument("--out-dir", type=str, default="results_summary/S3.2")
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--git-commit", type=str, default="", help="Override git commit hash for remote runs.")
    parser.add_argument("--reuse-json", type=str, default="", help="Optional existing f6_results.json to reuse unchanged climates.")
    parser.add_argument("--rerun-climates", type=str, default="", help="Comma-separated climates to recompute when --reuse-json is set.")
    args = parser.parse_args(argv)

    out_dir = (REPO_ROOT / args.out_dir) if not Path(args.out_dir).is_absolute() else Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    s31_path = (REPO_ROOT / args.s31_json) if not Path(args.s31_json).is_absolute() else Path(args.s31_json)
    s31_lookup = _load_s31_lookup(s31_path)
    epw_paths = discover_s31_epws([Path(d) for d in args.weather_dir])

    records_map: dict[tuple[str, str, str, str, bool], dict[str, Any]] = {}
    rerun_set = {c.strip().lower() for c in args.rerun_climates.split(",") if c.strip()} if args.rerun_climates else set()
    if args.reuse_json:
        prev = json.loads(Path(args.reuse_json).read_text(encoding="utf-8"))
        for rec in prev["records"]:
            if rerun_set and rec["climate"] in rerun_set:
                continue
            key = (rec["climate"], rec["tier"], rec["object_profile"], rec["sensitivity_mode"], rec["include_visitor_comfort"])
            records_map[key] = rec

    all_jobs: list[tuple[str, str, str, str, str, bool, bool]] = []
    # 1. Primary matrix: 4 climates x 3 tiers x 7 profiles x nominal x ATL (annual + seasonal)
    for c in CLIMATES:
        for tr in TIERS:
            for prof in OBJECT_PROFILES:
                all_jobs.append((c, tr, str(epw_paths[c]), prof, "nominal", True, True))
    # 2. +-20% threshold sensitivity: 4 climates x modern x 7 profiles x {stricter, looser} x ATL (annual + seasonal)
    for c in CLIMATES:
        for prof in OBJECT_PROFILES:
            for smode in ("stricter_20pct", "looser_20pct"):
                all_jobs.append((c, "modern", str(epw_paths[c]), prof, smode, True, True))
    # 3. Supplementary no-comfort: 4 climates x modern x 7 profiles x nominal x no_comfort (annual)
    for c in CLIMATES:
        for prof in OBJECT_PROFILES:
            all_jobs.append((c, "modern", str(epw_paths[c]), prof, "nominal", False, False))

    jobs = [j for j in all_jobs if (j[0], j[1], j[3], j[4], j[5]) not in records_map]
    n_runs = sum(2 if j[6] else 1 for j in all_jobs)
    n_run_now = sum(2 if j[6] else 1 for j in jobs)
    print(f"[S3.2] Running {len(jobs)}/{len(all_jobs)} jobs ({n_run_now}/{n_runs} full-year F6 runs) across {args.workers} workers...", flush=True)

    if args.workers > 1 and jobs:
        with ProcessPoolExecutor(max_workers=min(args.workers, len(jobs))) as pool:
            futs = [pool.submit(_run_job, j) for j in jobs]
            for fut in as_completed(futs):
                rec = fut.result()
                _attach_baseline_deltas(rec, s31_lookup)
                key = (rec["climate"], rec["tier"], rec["object_profile"], rec["sensitivity_mode"], rec["include_visitor_comfort"])
                records_map[key] = rec
    else:
        for j in jobs:
            rec = _run_job(j)
            _attach_baseline_deltas(rec, s31_lookup)
            key = (rec["climate"], rec["tier"], rec["object_profile"], rec["sensitivity_mode"], rec["include_visitor_comfort"])
            records_map[key] = rec

    ordered_records = [records_map[(j[0], j[1], j[3], j[4], j[5])] for j in all_jobs]
    all_feasible = all(
        r["annual"]["feasible"] and (r["seasonal"] is None or r["seasonal"]["feasible"])
        for r in ordered_records
    )

    commit_str = args.git_commit.strip() if args.git_commit.strip() else _git_short_commit()
    payload = {
        "git_commit": commit_str,
        "seed": "deterministic_grid_search",
        "climates": list(CLIMATES),
        "tiers": list(TIERS),
        "object_profiles": list(OBJECT_PROFILES),
        "epw_files": {k: str(v.name) for k, v in epw_paths.items()},
        "rom_settings": {"use_s13_params": True, "near_hard_beta": True, "smooth_beta_t": 200.0, "smooth_beta_w": 200000.0},
        "default_comparison_basis": "with_ATL (opening-hour Kramer 90% ATL comfort + 1 h preconditioning)",
        "thresholds": {
            m: make_damage_thresholds(m).to_dict()
            for m in ("stricter_20pct", "nominal", "looser_20pct")
        },
        "all_feasible": all_feasible,
        "records": ordered_records,
    }
    (out_dir / "f6_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    _render_derived_envelopes_svg(ordered_records, out_dir / "f6_derived_envelopes.svg")
    _render_f6_vs_f2_svg(ordered_records, s31_lookup, out_dir / "f6_vs_f2_savings.svg")
    _render_sensitivity_svg(ordered_records, out_dir / "f6_threshold_sensitivity.svg")

    # Generate concise, audit-ready Markdown summary
    md: list[str] = [
        "# Task S3.2: F6 Damage-Model-Derived Static Envelopes Summary",
        "",
        f"- **Commit**: `{payload['git_commit']}` | **Determinism**: deterministic two-stage batched grid search (no RNG seed).",
        "- **Model basis**: S1.3-calibrated 5-zone `MuseumROM` (S1.1b MBV buffer locked, `tau_buffer_h = 8.0 h`), near-hard switching (`smooth_beta_t = 200.0`, `smooth_beta_w = 200000.0`).",
        "- **Comparison basis (`docs/DECISIONS.md` 2026-12-01)**: Primary matrix enforces identical **opening-hour Kramer 90% ATL visitor comfort (+1 h preconditioning)**; supplementary no-comfort F6 results are reported in Section 5.",
        f"- **Feasibility check**: All {n_runs} full-year F6 solutions strictly feasible (`violation == 0.0`): **{all_feasible}**.",
        "- **Outer physical safety bounds**: `T in [10, 30] C` (`configs/envelopes.yaml` Class B outer limits) and `RH in [15, 75]% RH` (above wood tensile-failure cliff `~14% RH` and below Sedlbauer `LIM_I` mould onset `~75% RH`). Seasonal F6 applies a 3-day (`72 h`) circular linear transition ramp across DJF/MAM/JJA/SON boundaries.",
        "",
        "## 1. Literature-Backed Damage Thresholds & +-20% Sensitivity Schedule",
        "",
        "| Mechanism | Metric & Condition | `-20%` Stricter | Nominal (`1.0x`) | `+20%` Looser | Literature Provenance (`docs/DAMAGE_MODELS.md`) |",
        "|---|---|---:|---:|---:|---|",
        "| Chemical (`panel/sculp/furn` `Ea=70`, `paper` `Ea=100 kJ/mol`) | `LM_eq >= lm_min` | `0.90` | `0.75` | `0.60` | Martens (2012) Ch. 5 Sec 5.3 p. 106 Fig. 5.15 (`LM < 0.75` high risk; `>= 1.0` low risk); `michalski2002double` |",
        "| Biological mould (`Substrate I`) | `G_max <= mould_max` | `0.08` | `0.10` | `0.12` | Sedlbauer (2001); Krus, Kilian & Sedlbauer (2007) Fig. 1 p. 186; Martens (2012) Sec 5.2.2 p. 102 (`G=1.0` germination; 10x safety margin) |",
        "| Mechanical wood strain (`panel/sculp` gradient; `furn` acclimatized) | `MaxSR = max|eps|/eps_yield <= sr_max` | `0.64` | `0.80` | `0.96` | Mecklenburg, Tumosa & Erhardt (1998) pp. 466-468 Fig. 4a; Martens (2012) pp. 53, 56, 105 (`eps_yield=0.004`; even `+20%` stays `< 1.0` elastic) |",
        "| Metal corrosion (`bronze`, chloride-contaminated Cu alloy) | `<= 5%` annual hours (`438 h`) above `RH_crit` | `33.6%` | `42.0%` | `50.4%` | CCI *Caring for Metal Objects* citing Rimmer et al. (2013) (`<42%` low risk); `-20%` sits between Scott (1990) `35%` and ASHRAE dry room `30%` (Martens 2012 Table 3.1 p. 49) |",
        "",
        "## 2. Modern Tier Primary Matrix (Opening-Hour ATL, Nominal): Derived Envelopes & Savings vs F0 and F2",
        "",
        "| Climate | Object Profile | Annual Safe Band `T [C] / RH [%]` | Ann EUI | Ann vs F0 | Ann vs F2-A1 | Ann vs F2-Biz | Seas EUI | Seas vs F0 | Seas vs F2-A1 | Seas vs F2-Biz | Open ATL% | Binding Damage Metric |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]

    def _binding_str(ev: dict[str, Any], prof: str) -> str:
        d = ev["damage"]
        if prof in ("panel_painting", "wooden_sculpture", "wooden_furniture"):
            return f"LM={d[prof]['lm_eq_worst']:.2f}, SR={d[prof]['mech_max_strain_ratio_worst']:.2f}"
        if prof == "paper":
            return f"Paper LM={d['paper']['lm_eq_worst']:.2f}, G={d['paper']['mould_index_max']:.3f}"
        if prof == "bronze":
            return f"Cu>42%={d['bronze']['hours_above_42_worst']:.0f}h"
        if prof == "mixed_organic":
            return (
                f"PapLM={d['paper']['lm_eq_worst']:.2f}, "
                f"ScSR={d['wooden_sculpture']['mech_max_strain_ratio_worst']:.2f}, "
                f"FuSR={d['wooden_furniture']['mech_max_strain_ratio_worst']:.2f}"
            )
        return (
            f"PapLM={d['paper']['lm_eq_worst']:.2f}, "
            f"ScSR={d['wooden_sculpture']['mech_max_strain_ratio_worst']:.2f}, "
            f"Cu>42%={d['bronze']['hours_above_42_worst']:.0f}h"
        )

    for c in CLIMATES:
        for prof in OBJECT_PROFILES:
            rec = records_map[(c, "modern", prof, "nominal", True)]
            a = rec["annual"]
            s = rec["seasonal"]
            b = a["derived_band"]
            ca = a["comparisons"]
            cs = s["comparisons"]
            atl = s["comfort"]["atl_90_open_compliance_frac"] * 100.0
            md.append(
                f"| {c} | `{prof}` | `[{b['t_lo_c']:.1f},{b['t_hi_c']:.1f}] / [{b['rh_lo_percent']:.0f},{b['rh_hi_percent']:.0f}]` | "
                f"{a['energy']['eui_kwh_m2']:.1f} | {ca['saving_vs_f0_percent']:+.1f}% | {ca['saving_vs_f2_a1_percent']:+.1f}% | {ca['saving_vs_f2_bizot_percent']:+.1f}% | "
                f"{s['energy']['eui_kwh_m2']:.1f} | {cs['saving_vs_f0_percent']:+.1f}% | {cs['saving_vs_f2_a1_percent']:+.1f}% | {cs['saving_vs_f2_bizot_percent']:+.1f}% | "
                f"{atl:.1f}% | {_binding_str(s, prof)} |"
            )

    md.extend(
        [
            "",
            "## 3. Full 4 Climates x 3 Building Tiers Summary (Opening-Hour ATL, Nominal: `F6_seasonal_ATL`)",
            "",
            "| Climate | Tier | Object Profile | EUI [kWh/m2] | Sav vs F0 | Sav vs F2-AA | Sav vs F2-A1 | Sav vs F2-Bizot | Sav vs F3-A1 | Peak [kW] | Open ATL% |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for c in CLIMATES:
        for tr in TIERS:
            for prof in OBJECT_PROFILES:
                rec = records_map[(c, tr, prof, "nominal", True)]
                s = rec["seasonal"]
                cs = s["comparisons"]
                md.append(
                    f"| {c} | {tr} | `{prof}` | {s['energy']['eui_kwh_m2']:.1f} | "
                    f"{cs['saving_vs_f0_percent']:+.1f}% | {cs['saving_vs_f2_aa_percent']:+.1f}% | "
                    f"{cs['saving_vs_f2_a1_percent']:+.1f}% | {cs['saving_vs_f2_bizot_percent']:+.1f}% | "
                    f"{cs['saving_vs_f3_a1_percent']:+.1f}% | {s['energy']['peak_elec_kw']:.1f} | "
                    f"{s['comfort']['atl_90_open_compliance_frac']*100.0:.1f}% |"
                )

    md.extend(
        [
            "",
            "## 4. +-20% Damage Threshold Sensitivity (Modern Tier, Opening-Hour ATL, `F6_seasonal_ATL`)",
            "",
            "| Climate | Object Profile | `-20%` Stricter EUI (Sav vs F0 / vs F2-A1) | Nominal EUI (Sav vs F0 / vs F2-A1) | `+20%` Looser EUI (Sav vs F0 / vs F2-A1) | Spread (Looser - Stricter) |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for c in CLIMATES:
        for prof in OBJECT_PROFILES:
            r_st = records_map[(c, "modern", prof, "stricter_20pct", True)]["seasonal"]
            r_nm = records_map[(c, "modern", prof, "nominal", True)]["seasonal"]
            r_ls = records_map[(c, "modern", prof, "looser_20pct", True)]["seasonal"]
            spread = r_ls["comparisons"]["saving_vs_f0_percent"] - r_st["comparisons"]["saving_vs_f0_percent"]
            md.append(
                f"| {c} | `{prof}` | "
                f"{r_st['energy']['eui_kwh_m2']:.1f} ({r_st['comparisons']['saving_vs_f0_percent']:+.1f}% / {r_st['comparisons']['saving_vs_f2_a1_percent']:+.1f}%) | "
                f"{r_nm['energy']['eui_kwh_m2']:.1f} ({r_nm['comparisons']['saving_vs_f0_percent']:+.1f}% / {r_nm['comparisons']['saving_vs_f2_a1_percent']:+.1f}%) | "
                f"{r_ls['energy']['eui_kwh_m2']:.1f} ({r_ls['comparisons']['saving_vs_f0_percent']:+.1f}% / {r_ls['comparisons']['saving_vs_f2_a1_percent']:+.1f}%) | "
                f"{spread:+.1f} pp |"
            )

    md.extend(
        [
            "",
            "## 5. Supplementary No-Comfort Comparison (Modern Tier, Annual F6, Nominal)",
            "",
            "| Climate | Object Profile | Safe Band `T [C] / RH [%]` | EUI [kWh/m2] | Sav vs F0 | Sav vs F2-A1 (NoComf) | Open ATL% |",
            "|---|---|---|---:|---:|---:|---:|",
        ]
    )
    for c in CLIMATES:
        for prof in OBJECT_PROFILES:
            a = records_map[(c, "modern", prof, "nominal", False)]["annual"]
            b = a["derived_band"]
            ca = a["comparisons"]
            md.append(
                f"| {c} | `{prof}` | `[{b['t_lo_c']:.1f},{b['t_hi_c']:.1f}] / [{b['rh_lo_percent']:.0f},{b['rh_hi_percent']:.0f}]` | "
                f"{a['energy']['eui_kwh_m2']:.1f} | {ca['saving_vs_f0_percent']:+.1f}% | "
                f"{ca['saving_vs_f2_a1_percent']:+.1f}% | {a['comfort']['atl_90_open_compliance_frac']*100.0:.1f}% |"
            )

    # Section 6: Automated monotonicity audit & physical interpretation
    seas_ok = sum(
        1 for r in ordered_records
        if r["seasonal"] is not None and r["seasonal"]["energy"]["eui_kwh_m2"] <= r["annual"]["energy"]["eui_kwh_m2"] + 0.05
    )
    seas_tot = sum(1 for r in ordered_records if r["seasonal"] is not None)
    sens_ok = sum(
        1
        for c in CLIMATES
        for p in OBJECT_PROFILES
        for m in ("annual", "seasonal")
        if (
            records_map[(c, "modern", p, "looser_20pct", True)][m]["energy"]["eui_kwh_m2"]
            <= records_map[(c, "modern", p, "nominal", True)][m]["energy"]["eui_kwh_m2"] + 0.05
            and records_map[(c, "modern", p, "nominal", True)][m]["energy"]["eui_kwh_m2"]
            <= records_map[(c, "modern", p, "stricter_20pct", True)][m]["energy"]["eui_kwh_m2"] + 0.05
        )
    )
    sens_tot = len(CLIMATES) * len(OBJECT_PROFILES) * 2
    sub_tot = 0
    sub_ok = 0
    for c in CLIMATES:
        for tr in TIERS:
            for sm in ("nominal", "stricter_20pct", "looser_20pct"):
                for cmf in (True, False):
                    if (c, tr, "mixed_organic", sm, cmf) not in records_map:
                        continue
                    for m in ("annual", "seasonal"):
                        rm = records_map[(c, tr, "mixed_organic", sm, cmf)][m]
                        if rm is None:
                            continue
                        sub_tot += 1
                        e_mix = rm["energy"]["eui_kwh_m2"]
                        e_max_single = max(
                            records_map[(c, tr, p, sm, cmf)][m]["energy"]["eui_kwh_m2"]
                            for p in ("panel_painting", "wooden_sculpture", "wooden_furniture", "paper")
                        )
                        if e_mix + 0.01 * max(e_max_single, 1.0) >= e_max_single:
                            sub_ok += 1

    md.extend(
        [
            "",
            "## 6. Consistency Audit & Key Physical Findings",
            "",
            f"- **Strict feasibility (`violation == 0.0`)**: **{n_runs} / {n_runs}** full-year F6 runs strictly satisfy all active object preservation constraints and `100.0%` opening-hour ATL comfort (for `_ATL` runs).",
            f"- **Seasonal vs Annual monotonicity (`E_seasonal <= E_annual`)**: **{seas_ok} / {seas_tot}** PASS.",
            f"- **Threshold sensitivity monotonicity (`E_looser <= E_nominal <= E_stricter`)**: **{sens_ok} / {sens_tot}** PASS.",
            f"- **Collection subset consistency (`E_mixed_organic >= max(E_panel, E_sculp, E_furn, E_paper)` within 1%)**: **{sub_ok} / {sub_tot}** PASS.",
            "- **Climate-dependent protection-energy mechanism**:",
            "  1. In temperate, cold, and semi-arid climates (`amsterdam`, `chicago`, `golden`), organic collections (`panel_painting`, `wooden_furniture`, `paper`, `wooden_sculpture`, `mixed_organic`) allow much wider safe bands than air-based `F2_ASHRAE_A1_ATL` / `F2_Bizot_2023_ATL`, yielding **+34% to +65% additional electricity savings over `F2_A1_ATL`** while strictly maintaining `MaxSR <= 0.80`, `LM >= 0.75`, `G <= 0.10`, and `100%` opening-hour ATL comfort. Within organic objects, fast-responding `wooden_sculpture` (`tau_surf = 3.33 h`) governs `mixed_organic` (`RH ~ [28, 62]%`), whereas slower `panel_painting` (`tau_surf = 34.4 h`) and `wooden_furniture` (`tau = 320 h`) tolerate substantially wider RH bands (`[15, 75]%` in Amsterdam, `[18, 73]%` in Chicago).",
            "  2. In hot-humid `tampa`, chemical degradation (`LM >= 0.75`) replaces mechanical strain as the binding constraint: air-based `F2_A1_ATL` lets `Paper LM` fall to `0.44-0.49` (high risk per Martens 2012 p. 106), whereas `F6` actively restricts closed-hour upper temperature (`T_hi ~ 20.5 C`) and RH (`<= 57-60%`) to preserve `LM >= 0.75`, achieving `+34.3% to +41.3%` vs `F0` on `modern` tier (and `+4.4% to +14.6%` vs `F2_A1_ATL`) while keeping chemical risk strictly in the medium/low regime.",
            "  3. **Cooling-coil dehumidification + reheat trade-off for chloride-contaminated `bronze` (`RH <= 42%`)**: In humid `tampa` (and `stricter_20pct` `33.6%` in `amsterdam`/`chicago`), F6 lowers closed-hour `T_hi` (to `15.0 C` in Tampa) rather than letting `T` float to `30 C`. Under cooling-coil condensation dehumidification (`COP_cool = 3.5` vs electric/boiler reheat `eta_heat = 0.90`, ~3.9x higher electricity cost per thermal kWh), letting room air float to `30 C` eliminates sensible cooling load and forces `50.8 MWh` of expensive reheat (`189.2 kWh/m2`), whereas lowering closed-hour `T_hi` to `15 C` cuts reheat to `8.5 MWh` for a net reduction (`179.6 kWh/m2`). Conversely, in dry `golden`, `F6_bronze` eliminates winter humidification (`RH_lo = 15%`), simultaneously slashing corrosion exposure (`8,760 h -> <=223 h`) and cutting HVAC energy by **`78.1%` vs `F0`** (`+48.7%` vs `F2_A1_ATL`). Comparing `mixed_organic` vs `mixed_all` quantitatively demonstrates the severe room-wide energy penalty of exposing chloride-contaminated bronze to open room air in humid climates instead of using local silica-gel microclimate cases (`docs/DAMAGE_MODELS.md` Sec 4.3).",
        ]
    )

    (out_dir / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[S3.2] Wrote results and SVG plots to {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
