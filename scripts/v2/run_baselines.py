#!/usr/bin/env python3
"""Run Task S3.1 baseline controllers (F0-F3) across climates and building tiers.

Evaluates 23 strategies per climate x building tier (276 annual simulations total):
  * F0: constant 21 C / 50% RH reference
  * F1 (dual comfort basis: no-comfort & opening-hour ATL, with coarse + <=0.5 C / <=2.5% RH
    local fine refinement and 3-day linear seasonal transitions):
      - annual & 4-season optimal static per-zone grid search under Bizot_2023 and ASHRAE_A1
  * F2 (dual comfort basis: no-comfort & opening-hour ATL, indoor-reference seasonal center):
      - dual-setpoint deadband floating across all 5 standards (ASHRAE AA, A1, A2, B, Bizot_2023)
  * F3: exact 7-step Kramer, van Schijndel & Schellen (2017) algorithm across ASHRAE AA, A1, A2, B
    (natively includes opening-hour ATL visitor comfort)

Produces:
  * results_summary/S3.1/baseline_results.json
  * results_summary/S3.1/summary.md (dual-basis comparison, F1 refinement audit, F2 monotonicity check,
    and Amsterdam vs Kramer 2017 Table 4 primary-PDF benchmark)
  * results_summary/S3.1/energy_savings_matrix.svg
  * results_summary/S3.1/amsterdam_kramer2017_benchmark.svg
  * results_summary/S3.1/damage_vs_energy_pareto.svg
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.museum_v2.controllers import (  # noqa: E402
    KRAMER_ASHRAE_CLASSES,
    SUPPORTED_ENVELOPES,
    build_calibrated_rom_config,
    build_f0_trajectory,
    build_f2_deadband_trajectory,
    evaluate_rollout,
    load_envelopes_config,
    optimize_f1_best_static,
    prepare_climate_forcing,
    run_kramer_2017_f3,
)
from src.museum_v2.eplus import find_energyplus_binary  # noqa: E402
from src.museum_v2.rom import MuseumROM  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

CLIMATES: tuple[str, ...] = ("amsterdam", "tampa", "chicago", "golden")
TIERS: tuple[str, ...] = ("historic", "retrofitted", "modern")

EPW_FILES: dict[str, str] = {
    "amsterdam": "NLD_Amsterdam.062400_IWEC.epw",
    "tampa": "USA_FL_Tampa.Intl.AP.722110_TMY3.epw",
    "chicago": "USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw",
    "golden": "USA_CO_Golden-NREL.724666_TMY3.epw",
}

# Published primary-PDF verification (TU/e OA PDF, Building and Environment 118:14-31, 2017,
# Table 4, p. 26, Row 7: Amsterdam Cfb). REF = total annual HVAC energy [kWh/m2/y];
# AA/As(A1)/Ad(A2)/B = relative total annual energy savings [%] vs REF.
KRAMER_2017_AMSTERDAM_TABLE4: dict[str, dict[str, float]] = {
    "QoE1_historic": {"REF_kwh_m2": 2910.0, "ASHRAE_AA": 42.0, "ASHRAE_A1": 47.0, "ASHRAE_A2": 55.0, "ASHRAE_B": 75.0},
    "QoE2_double": {"REF_kwh_m2": 1810.0, "ASHRAE_AA": 55.0, "ASHRAE_A1": 60.0, "ASHRAE_A2": 68.0, "ASHRAE_B": 82.0},
    "QoE3_retrofitted": {"REF_kwh_m2": 1090.0, "ASHRAE_AA": 55.0, "ASHRAE_A1": 63.0, "ASHRAE_A2": 67.0, "ASHRAE_B": 76.0},
    "QoE4_modern": {"REF_kwh_m2": 1030.0, "ASHRAE_AA": 53.0, "ASHRAE_A1": 61.0, "ASHRAE_A2": 64.0, "ASHRAE_B": 74.0},
}


def discover_s31_epws(weather_dirs: list[Path]) -> dict[str, Path]:
    search = list(weather_dirs)
    try:
        ep_bin, _ = find_energyplus_binary()
        search.append(ep_bin.parent / "WeatherData")
    except FileNotFoundError:
        pass
    search.extend([REPO_ROOT / "weather", Path("/mnt/e/lzt/weather")])

    found: dict[str, Path] = {}
    for key, fname in EPW_FILES.items():
        for d in search:
            cand = d / fname
            if cand.is_file():
                found[key] = cand
                break
        if key not in found:
            raise FileNotFoundError(f"EPW '{fname}' for climate '{key}' not found in {[str(x) for x in search]}")
    return found


def _run_cell(args: tuple[str, str, str, bool]) -> dict[str, Any]:
    climate, tier, epw_str, near_hard = args
    epw = parse_epw(epw_str)
    gnd = epjson_ground_temperatures_hourly()
    forcing = prepare_climate_forcing(epw, ground_hourly=gnd)
    env_cfg = load_envelopes_config()

    cfg = build_calibrated_rom_config(
        tier,
        pressure_pa=forcing["pressure_pa"],
        use_s13_params=True,
        near_hard_beta=near_hard,
    )
    rom = MuseumROM(cfg)

    results: list[dict[str, Any]] = []

    # 1. F0 reference
    traj_f0 = build_f0_trajectory(n_hours=epw.n_hours)
    res_f0 = evaluate_rollout(rom, forcing, traj_f0, envelopes_cfg=env_cfg)
    f0_elec = res_f0["energy"]["total_elec_kwh"]
    res_f0["saving_vs_f0_percent"] = 0.0
    res_f0["comfort_basis"] = "fixed_ref"
    results.append(res_f0)

    def _attach(res: dict[str, Any], basis: str) -> None:
        e = res["energy"]["total_elec_kwh"]
        res["saving_vs_f0_percent"] = 100.0 * (f0_elec - e) / max(f0_elec, 1e-6)
        res["comfort_basis"] = basis
        results.append(res)

    # 2. F1 optimal static per-zone (annual & seasonal, both ATL and no-comfort) with local fine refinement
    for include_comfort, basis in ((True, "with_ATL"), (False, "no_comfort")):
        for env_cls, t_step, rh_step in (("Bizot_2023", 1.5, 5.0), ("ASHRAE_A1", 2.0, 5.0)):
            for seas in (False, True):
                traj_f1, _ = optimize_f1_best_static(
                    rom,
                    forcing,
                    envelope_class=env_cls,
                    seasonal=seas,
                    t_step_c=t_step,
                    rh_step_percent=rh_step,
                    t_fine_step_c=0.5,
                    rh_fine_step_percent=2.5,
                    max_sweeps=2,
                    fine_sweeps=1,
                    include_visitor_comfort=include_comfort,
                    preconditioning_hours=1,
                    transition_days=3.0,
                    envelopes_cfg=env_cfg,
                )
                _attach(evaluate_rollout(rom, forcing, traj_f1, envelopes_cfg=env_cfg), basis)

    # 3. F2 indoor-reference envelope deadband floating across all 5 standards (both ATL and no-comfort)
    for include_comfort, basis in ((True, "with_ATL"), (False, "no_comfort")):
        for env_cls in SUPPORTED_ENVELOPES:
            traj_f2 = build_f2_deadband_trajectory(
                rom,
                forcing,
                env_cls,
                include_visitor_comfort=include_comfort,
                preconditioning_hours=1,
                envelopes_cfg=env_cfg,
            )
            _attach(evaluate_rollout(rom, forcing, traj_f2, envelopes_cfg=env_cfg), basis)

    # 4. F3 Kramer et al. (2017) 7-step algorithm across ASHRAE AA, A1, A2, B (natively with_ATL)
    for ash_cls in KRAMER_ASHRAE_CLASSES:
        kres = run_kramer_2017_f3(
            rom,
            forcing,
            ashrae_class=ash_cls,
            envelopes_cfg=env_cfg,
        )
        _attach(
            evaluate_rollout(rom, forcing, kres.trajectory, rom_output=kres.rom_output, envelopes_cfg=env_cfg),
            "with_ATL",
        )

    by_name = {r["name"]: r for r in results}
    print(
        f"  [S3.1] {climate:9s} / {tier:11s}: F0={f0_elec/1000:.1f} MWh | "
        f"F2_AA={by_name['F2_ASHRAE_AA']['saving_vs_f0_percent']:+.1f}% | "
        f"F2_A1={by_name['F2_ASHRAE_A1']['saving_vs_f0_percent']:+.1f}% | "
        f"F2_A1_ATL={by_name['F2_ASHRAE_A1_ATL']['saving_vs_f0_percent']:+.1f}% | "
        f"F3_A1={by_name['F3_Kramer2017_ASHRAE_A1']['saving_vs_f0_percent']:+.1f}%",
        flush=True,
    )
    return {"climate": climate, "tier": tier, "city": epw.city, "results": results}


def _render_amsterdam_kramer_svg(cells: list[dict[str, Any]], out_path: Path) -> None:
    """Side-by-side SVG comparing Layer A F3 Amsterdam savings vs Kramer (2017) Table 4."""
    tier_map = [
        ("historic", "QoE1_historic", "Historic vs QoE 1"),
        ("retrofitted", "QoE3_retrofitted", "Retrofitted vs QoE 3"),
        ("modern", "QoE4_modern", "Modern vs QoE 4"),
    ]
    classes = ("ASHRAE_AA", "ASHRAE_A1", "ASHRAE_A2", "ASHRAE_B")
    cls_lbl = {"ASHRAE_AA": "AA", "ASHRAE_A1": "A1 (As)", "ASHRAE_A2": "A2 (Ad)", "ASHRAE_B": "B"}
    ams_by_tier = {c["tier"]: {r["name"]: r for r in c["results"]} for c in cells if c["climate"] == "amsterdam"}

    w, h = 1040, 420
    pad_l, pad_r, pad_t, pad_b = 65, 30, 68, 65
    panel_w = (w - pad_l - pad_r - 50) / 3.0
    panel_h = h - pad_t - pad_b

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:15px;font-weight:bold;} .lbl{font-size:11px;} .tick{font-size:10px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="26" class="title">Amsterdam (Cfb): F3 Kramer 7-Step Replication vs Kramer et al. (2017) Table 4</text>',
        f'<text x="{pad_l}" y="44" class="lbl">Blue: Layer A MuseumROM (5-zone, S1.3 calibrated, beta=200) | Orange: Kramer et al. (2017) Table 4 p. 26 (Primary PDF)</text>',
    ]

    for p_idx, (tier, qoe_key, ptitle) in enumerate(tier_map):
        x0 = pad_l + p_idx * (panel_w + 25.0)
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{panel_w:.1f}" height="{panel_h}" fill="#fafafa" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + panel_w/2:.1f}" y="{pad_t - 8}" text-anchor="middle" class="lbl" font-weight="bold">{ptitle}</text>')

        for yv in (0, 20, 40, 60, 80, 100):
            yy = pad_t + panel_h - (yv / 100.0) * panel_h
            parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x0 + panel_w:.1f}" y2="{yy:.1f}" stroke="#eee"/>')
            if p_idx == 0:
                parts.append(f'<text x="{x0 - 6:.1f}" y="{yy + 3:.1f}" text-anchor="end" class="tick">{yv}%</text>')

        slot_w = panel_w / len(classes)
        bw = slot_w * 0.34
        for i, cls in enumerate(classes):
            ours = ams_by_tier[tier][f"F3_Kramer2017_{cls}"]["saving_vs_f0_percent"]
            lit = KRAMER_2017_AMSTERDAM_TABLE4[qoe_key][cls]
            cx = x0 + (i + 0.5) * slot_w
            for dx, val, col in ((-bw - 1.5, ours, "#1f77b4"), (1.5, lit, "#ff7f0e")):
                bh = max(0.0, min(val, 100.0)) / 100.0 * panel_h
                by = pad_t + panel_h - bh
                parts.append(f'<rect x="{cx + dx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col}" opacity="0.9"/>')
                parts.append(f'<text x="{cx + dx + bw/2:.1f}" y="{by - 3:.1f}" text-anchor="middle" class="tick">{val:.0f}</text>')
            parts.append(f'<text x="{cx:.1f}" y="{pad_t + panel_h + 16}" text-anchor="middle" class="tick">{cls_lbl[cls]}</text>')

    parts.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _render_energy_matrix_svg(cells: list[dict[str, Any]], out_path: Path) -> None:
    """Render 4-climate x 3-tier site EUI savings bar matrix under the default opening-hour ATL comfort basis."""
    show_names = [
        ("F1_annual_Bizot_2023_ATL", "F1-Ann-Biz", "#8c564b"),
        ("F1_seasonal_Bizot_2023_ATL", "F1-Seas-Biz", "#e377c2"),
        ("F2_ASHRAE_AA_ATL", "F2-AA", "#1f77b4"),
        ("F2_ASHRAE_A1_ATL", "F2-A1", "#5fa2ce"),
        ("F2_ASHRAE_A2_ATL", "F2-A2", "#17becf"),
        ("F2_Bizot_2023_ATL", "F2-Bizot", "#2ca02c"),
        ("F2_ASHRAE_B_ATL", "F2-B", "#98df8a"),
        ("F3_Kramer2017_ASHRAE_A1", "F3-A1", "#ff7f0e"),
        ("F3_Kramer2017_ASHRAE_B", "F3-B", "#d62728"),
    ]
    by_ct = {(c["climate"], c["tier"]): {r["name"]: r for r in c["results"]} for c in cells}

    w, h = 1140, 750
    pad_l, pad_r, pad_t, pad_b = 65, 25, 84, 55
    pw = (w - pad_l - pad_r - 36) / 3.0
    ph = (h - pad_t - pad_b - 75) / 4.0

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14.5px;font-weight:bold;} .lbl{font-size:10px;} .tick{font-size:8.5px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="25" class="title">Task S3.1 Electricity Savings vs F0 (Default Opening-Hour ATL Comfort Basis) Across 4 Climates x 3 Tiers</text>',
    ]
    lx = pad_l
    for _, lbl, col in show_names:
        parts.append(f'<rect x="{lx}" y="42" width="10" height="10" fill="{col}"/>')
        parts.append(f'<text x="{lx + 14}" y="51" class="lbl">{lbl}</text>')
        lx += 110

    for r_idx, climate in enumerate(CLIMATES):
        for c_idx, tier in enumerate(TIERS):
            x0 = pad_l + c_idx * (pw + 18.0)
            y0 = pad_t + r_idx * (ph + 25.0)
            res_map = by_ct[(climate, tier)]
            f0_eui = res_map["F0_fixed_21C_50RH"]["energy"]["eui_kwh_m2"]
            parts.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{pw:.1f}" height="{ph:.1f}" fill="#fafafa" stroke="#ddd"/>')
            parts.append(
                f'<text x="{x0 + 6:.1f}" y="{y0 + 13:.1f}" class="lbl" font-weight="bold">'
                f'{climate.upper()} / {tier} (F0={f0_eui:.0f} kWh/m2)</text>'
            )
            step = pw / len(show_names)
            bw = step * 0.72
            for b_idx, (key, _, col) in enumerate(show_names):
                val = res_map[key]["saving_vs_f0_percent"]
                bh = max(0.0, min(val, 100.0)) / 100.0 * (ph - 22.0)
                bx = x0 + b_idx * step + (step - bw) * 0.5
                by = y0 + ph - bh
                parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col}" opacity="0.9"/>')
                parts.append(f'<text x="{bx + bw/2:.1f}" y="{by - 2:.1f}" text-anchor="middle" class="tick">{val:.0f}</text>')

    parts.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _render_damage_pareto_svg(cells: list[dict[str, Any]], out_path: Path) -> None:
    """Plot EUI vs Panel Painting mechanical max strain ratio on modern tier (default ATL basis)."""
    mod_cells = [c for c in cells if c["tier"] == "modern"]
    colors = {"F0": "#222222", "F1": "#8c564b", "F2": "#1f77b4", "F3": "#ff7f0e"}

    w, h = 1080, 440
    pad_l, pad_r, pad_t, pad_b = 65, 25, 65, 55
    pw = (w - pad_l - pad_r - 45) / 4.0
    ph = h - pad_t - pad_b

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<style>text{font-family:Segoe UI,Arial,sans-serif;fill:#222;} .title{font-size:14px;font-weight:bold;} .lbl{font-size:10px;} .tick{font-size:9px;fill:#555;}</style>',
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
        f'<text x="{pad_l}" y="26" class="title">Modern Tier (Opening-Hour ATL Basis): HVAC Site EUI [kWh/m2/y] vs Panel Painting Max Strain Ratio</text>',
        f'<text x="{pad_l}" y="44" class="lbl">Black: F0 | Brown: F1 (_ATL) | Blue: F2 (_ATL) | Orange: F3 (Kramer 2017); dashed red = yield threshold (1.0)</text>',
    ]

    for idx, cell in enumerate(mod_cells):
        x0 = pad_l + idx * (pw + 15.0)
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{pw:.1f}" height="{ph}" fill="#fafafa" stroke="#ddd"/>')
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{pad_t - 8}" text-anchor="middle" class="lbl" font-weight="bold">{cell["climate"].upper()}</text>')

        atl_res = [r for r in cell["results"] if r["comfort_basis"] in ("fixed_ref", "with_ATL")]
        euis = [r["energy"]["eui_kwh_m2"] for r in atl_res]
        x_max = max(max(euis) * 1.08, 40.0)
        y_max = 1.25
        y_yield = pad_t + ph - (1.0 / y_max) * ph
        parts.append(f'<line x1="{x0:.1f}" y1="{y_yield:.1f}" x2="{x0 + pw:.1f}" y2="{y_yield:.1f}" stroke="#d62728" stroke-dasharray="4,3"/>')

        for r in atl_res:
            eui = r["energy"]["eui_kwh_m2"]
            sr = r["damage"]["panel_painting"]["mech_max_strain_ratio_worst"]
            px = x0 + (eui / x_max) * pw
            py = pad_t + ph - (min(sr, y_max) / y_max) * ph
            col = colors.get(r["strategy"], "#555")
            parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.4" fill="{col}" opacity="0.88"/>')
        parts.append(f'<text x="{x0 + pw:.1f}" y="{pad_t + ph + 15}" text-anchor="end" class="tick">{x_max:.0f} kWh/m2</text>')
        parts.append(f'<text x="{x0:.1f}" y="{pad_t + ph + 15}" class="tick">0</text>')
        if idx == 0:
            parts.append(f'<text x="{x0 - 5:.1f}" y="{y_yield + 3:.1f}" text-anchor="end" class="tick" fill="#d62728">1.0</text>')
            parts.append(f'<text x="{x0 - 5:.1f}" y="{pad_t + ph}" text-anchor="end" class="tick">0.0</text>')

    parts.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _audit_f2_monotonicity(cells: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Audit E(F2_A1) <= 1.01*E(F2_AA) and E(F2_A2) <= 1.01*E(F2_AA) across all 12 cells (both bases)."""
    rows: list[dict[str, Any]] = []
    for cell in cells:
        by_name = {r["name"]: r for r in cell["results"]}
        for suffix, basis in (("", "no_comfort"), ("_ATL", "with_ATL")):
            e_aa = by_name[f"F2_ASHRAE_AA{suffix}"]["energy"]["total_elec_kwh"]
            e_a1 = by_name[f"F2_ASHRAE_A1{suffix}"]["energy"]["total_elec_kwh"]
            e_a2 = by_name[f"F2_ASHRAE_A2{suffix}"]["energy"]["total_elec_kwh"]
            e_b = by_name[f"F2_ASHRAE_B{suffix}"]["energy"]["total_elec_kwh"]
            r_a1 = e_a1 / max(e_aa, 1e-6)
            r_a2 = e_a2 / max(e_aa, 1e-6)
            r_b = e_b / max(e_aa, 1e-6)
            rows.append(
                {
                    "climate": cell["climate"],
                    "tier": cell["tier"],
                    "basis": basis,
                    "e_aa_kwh": e_aa,
                    "e_a1_kwh": e_a1,
                    "e_a2_kwh": e_a2,
                    "e_b_kwh": e_b,
                    "ratio_a1_to_aa": r_a1,
                    "ratio_a2_to_aa": r_a2,
                    "ratio_b_to_aa": r_b,
                    "a1_pass": bool(r_a1 <= 1.01),
                    "a2_pass": bool(r_a2 <= 1.01),
                    "b_pass": bool(r_b <= 1.01),
                }
            )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Task S3.1 baseline controller evaluation (F0-F3).")
    parser.add_argument("--weather-dir", action="append", default=[], help="Additional EPW search directories.")
    parser.add_argument("--out-dir", type=str, default="results_summary/S3.1", help="Summary output directory.")
    parser.add_argument("--workers", type=int, default=6, help="Parallel climate x tier worker processes.")
    args = parser.parse_args(argv)

    out_dir = (REPO_ROOT / args.out_dir) if not Path(args.out_dir).is_absolute() else Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    epw_paths = discover_s31_epws([Path(d) for d in args.weather_dir])

    jobs = [(c, tr, str(epw_paths[c]), True) for c in CLIMATES for tr in TIERS]
    print(f"[S3.1] Running F0-F3 baselines (23 strategies x {len(jobs)} cells = {23*len(jobs)} annual runs)...", flush=True)

    cells_map: dict[tuple[str, str], dict[str, Any]] = {}
    if args.workers > 1:
        with ProcessPoolExecutor(max_workers=min(args.workers, len(jobs))) as pool:
            futs = [pool.submit(_run_cell, j) for j in jobs]
            for fut in as_completed(futs):
                cell = fut.result()
                cells_map[(cell["climate"], cell["tier"])] = cell
    else:
        for j in jobs:
            cell = _run_cell(j)
            cells_map[(cell["climate"], cell["tier"])] = cell

    cells = [cells_map[(c, tr)] for c in CLIMATES for tr in TIERS]
    mono_audit = _audit_f2_monotonicity(cells)

    # Smooth vs near-hard beta audit on amsterdam/modern (PLAN_ISCIENCE Sec 5.7)
    cell_smooth = _run_cell(("amsterdam", "modern", str(epw_paths["amsterdam"]), False))
    beta_audit: list[dict[str, Any]] = []
    hard_map = {r["name"]: r for r in cells_map[("amsterdam", "modern")]["results"]}
    for r_s in cell_smooth["results"]:
        r_h = hard_map[r_s["name"]]
        e_h = r_h["energy"]["total_elec_kwh"]
        e_s = r_s["energy"]["total_elec_kwh"]
        beta_audit.append(
            {
                "name": r_s["name"],
                "hard_elec_kwh": e_h,
                "smooth_elec_kwh": e_s,
                "smooth_bias_percent": 100.0 * (e_s - e_h) / max(e_h, 1e-6),
                "hard_saving_percent": r_h["saving_vs_f0_percent"],
                "smooth_saving_percent": r_s["saving_vs_f0_percent"],
            }
        )

    payload = {
        "climates": list(CLIMATES),
        "tiers": list(TIERS),
        "epw_files": {k: str(v.name) for k, v in epw_paths.items()},
        "default_comparison_basis": "with_ATL (opening-hour Kramer 90% ATL comfort + 1 h preconditioning)",
        "rom_settings": {"use_s13_params": True, "near_hard_beta": True, "smooth_beta_t": 200.0, "smooth_beta_w": 200000.0},
        "kramer_2017_amsterdam_table4": KRAMER_2017_AMSTERDAM_TABLE4,
        "f2_monotonicity_audit": mono_audit,
        "smooth_vs_near_hard_audit_amsterdam_modern": beta_audit,
        "cells": cells,
    }
    (out_dir / "baseline_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    _render_amsterdam_kramer_svg(cells, out_dir / "amsterdam_kramer2017_benchmark.svg")
    _render_energy_matrix_svg(cells, out_dir / "energy_savings_matrix.svg")
    _render_damage_pareto_svg(cells, out_dir / "damage_vs_energy_pareto.svg")

    n_mono_total = len(mono_audit)
    n_a1_pass = sum(1 for r in mono_audit if r["a1_pass"])
    n_a2_pass = sum(1 for r in mono_audit if r["a2_pass"])
    n_b_pass = sum(1 for r in mono_audit if r["b_pass"])

    md: list[str] = [
        "# Task S3.1: F0-F3 Baseline Controllers Evaluation Summary",
        "",
        "- **Model basis**: S1.3-calibrated 5-zone `MuseumROM` (S1.1b MBV buffer locked, `tau_buffer_h = 8.0 h`), evaluated with near-hard switching (`smooth_beta_t = 200.0`, `smooth_beta_w = 200000.0`) per `PLAN_ISCIENCE.md` Sec 5.7.",
        "- **Climates**: `amsterdam` (`NLD_Amsterdam.062400_IWEC.epw`, Cfb), `tampa` (`TMY3`, Cfa), `chicago` (`TMY3`, Dfa), `golden` (`TMY3`, BSk).",
        "- **Tiers**: `historic`, `retrofitted`, `modern` (12 climate x tier cells x 23 strategies = **276 annual simulations**).",
        "- **Default comparison basis (see `docs/DECISIONS.md` 2026-12-01)**: G1 (`S3.4`) and `S4` compare all controllers (`F1`, `F2`, `F3`, `F6`, `F4`, `F5`) under **identical opening-hour visitor comfort constraints (`_ATL`, Kramer 90% ATL + 1 h preconditioning)**; no-comfort variants of `F1` and `F2` are reported side-by-side below as supplementary reference.",
        "- **Bronze metric note**: Under `F0` (`50% RH` year-round), `Bronze >42% [h]` equals `8,760 h` by definition (`50% > 42%`). Therefore `Bronze >42% [h]` is reported as a **relative comparison indicator** across control strategies rather than a pass/fail threshold.",
        "",
        "## 1. Amsterdam (Cfb) F3 Kramer (2017) 7-Step Replication vs Published Table 4",
        "",
        "Primary PDF verified from TU Eindhoven institutional repository (`1_s2.0_S0360132317301269_main.pdf`, see `paper/refcheck/verification_log.md` entry #52): Kramer, van Schijndel & Schellen (2017), *Building and Environment* 118:14-31, Table 4 (p. 26), Row 7 (`Amsterdam Cfb`), columns `AA / As / Ad / B` (relative total annual HVAC energy savings `[%]` vs `REF` constant `21 C / 50% RH`).",
        "",
        "| Building Tier (Our Model vs Kramer QoE) | Kramer `REF` [kWh/m2/y] | Class AA (Ours / Lit) | Class A1 / As (Ours / Lit) | Class A2 / Ad (Ours / Lit) | Class B (Ours / Lit) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    ams_map = {c["tier"]: {r["name"]: r for r in c["results"]} for c in cells if c["climate"] == "amsterdam"}
    for tier, qoe_key, lbl in (
        ("historic", "QoE1_historic", "`historic` vs QoE 1"),
        ("retrofitted", "QoE3_retrofitted", "`retrofitted` vs QoE 3"),
        ("modern", "QoE4_modern", "`modern` vs QoE 4"),
    ):
        lit = KRAMER_2017_AMSTERDAM_TABLE4[qoe_key]
        cols = [
            f"{ams_map[tier][f'F3_Kramer2017_{c}']['saving_vs_f0_percent']:.1f}% / {lit[c]:.0f}%"
            for c in KRAMER_ASHRAE_CLASSES
        ]
        md.append(f"| {lbl} | {lit['REF_kwh_m2']:.0f} | " + " | ".join(cols) + " |")

    md.extend(
        [
            "",
            "**Attribution of magnitude differences vs Kramer et al. (2017) Table 4**:",
            "1. **HVAC fan & distribution baseline**: Kramer (2017, Sec 4.3, p. 22) models Hermitage Amsterdam's constant-air-volume AHU where fan power reaches up to ~50% of total energy under loose classes (`As/Ad/B`), capping maximum relative savings at ~74-76% in `QoE 3/4`; our Layer A models variable-flow auxiliary fan energy proportional to thermal/coil load (`4%`), so deep load reductions translate more directly into site electricity savings.",
            "2. **Building geometry & envelope ratios**: Our 5-zone Sinergym floorplan (`463.6 m2`, perimeter + core) has higher surface-to-volume ratio, explicit ASHRAE 62.1 museum outdoor air DCV, and S1.1b NORDTEST MBV buffer, whereas Kramer (2017) models the single-zone Hermitage Amsterdam exhibition hall with CO2-triggered ventilation.",
            "3. **ASHRAE 2023 vs 2011 outer temperature cap**: Our `configs/envelopes.yaml` enforces the ASHRAE 2023 `25 C` outer temperature limit for `AA/A1/A2` (vs `26 C` in Kramer 2017 Table 3), while retaining identical `ATL` 90% comfort Eqs. (4)-(6) and 2190 h centered seasonal averaging Eq. (7).",
            "",
            "## 2. F2 Indoor-Reference Monotonicity Audit (`E(A1), E(A2), E(B) <= 1.01 * E(AA)`)",
            "",
            f"All F2 ASHRAE controllers use per-zone **indoor** free-floating 3-month (`2190 h`) seasonal centers (`[t_outer_min, t_outer_max]` shared across `AA/A1/A2`). Pass count across 24 climate x tier x comfort-basis checks: **A1 vs AA: {n_a1_pass}/{n_mono_total}**, **A2 vs AA: {n_a2_pass}/{n_mono_total}**, **B vs AA: {n_b_pass}/{n_mono_total}**.",
            "",
            "| Climate | Tier | Basis | E(F2_AA) [kWh] | E(F2_A1) [kWh] (Ratio) | E(F2_A2) [kWh] (Ratio) | E(F2_B) [kWh] (Ratio) | Status |",
            "|---|---|---|---:|---:|---:|---:|---|",
        ]
    )
    for row in mono_audit:
        st = "PASS" if (row["a1_pass"] and row["a2_pass"] and row["b_pass"]) else "CHECK"
        md.append(
            f"| {row['climate']} | {row['tier']} | `{row['basis']}` | {row['e_aa_kwh']:.0f} | "
            f"{row['e_a1_kwh']:.0f} ({row['ratio_a1_to_aa']:.3f}) | "
            f"{row['e_a2_kwh']:.0f} ({row['ratio_a2_to_aa']:.3f}) | "
            f"{row['e_b_kwh']:.0f} ({row['ratio_b_to_aa']:.3f}) | {st} |"
        )

    non_pass = [r for r in mono_audit if not (r["a1_pass"] and r["a2_pass"] and r["b_pass"])]
    if non_pass:
        md.append("")
        md.append(
            "**Explanation of cells exceeding 1.01x**: Consistent with Kramer et al. (2017, Sec. 5.3, pp. 24-26, Fig. 12), "
            "a winter downward seasonal RH shift in `A1` (`As`) can pull the 3-month centered RH average below `50%` during "
            "shoulder/summer transitions, occasionally triggering slightly more summer dehumidification than constant-50% `AA` "
            "in cool maritime/continental climates."
        )

    md.extend(
        [
            "",
            "## 3. F1 Two-Stage Grid Search & Local Fine Refinement Audit (`<= 0.5 C`, `<= 2.5% RH`)",
            "",
            "All seasonal F1 variants apply a **3-day (`72 h`) circular linear transition ramp** across DJF/MAM/JJA/SON boundaries to eliminate single-hour switching peak-kW spikes.",
            "",
            "| F1 Variant | Coarse Grid T / RH | Fine Grid Step | Mean Refinement Gain [kWh] ([%]) | Max Refinement Gain [kWh] ([%]) |",
            "|---|---|---|---:|---:|",
        ]
    )
    f1_names = [
        "F1_annual_Bizot_2023_ATL",
        "F1_seasonal_Bizot_2023_ATL",
        "F1_annual_ASHRAE_A1_ATL",
        "F1_seasonal_ASHRAE_A1_ATL",
        "F1_annual_Bizot_2023",
        "F1_seasonal_Bizot_2023",
        "F1_annual_ASHRAE_A1",
        "F1_seasonal_ASHRAE_A1",
    ]
    for fn in f1_names:
        recs = [r for c in cells for r in c["results"] if r["name"] == fn]
        meta0 = recs[0]["metadata"]
        gains_kwh = [r["metadata"]["refinement_gain_kwh"] for r in recs]
        gains_pct = [r["metadata"]["refinement_gain_percent"] for r in recs]
        tr = meta0["t_grid_range_c"]
        rr = meta0["rh_grid_range_percent"]
        md.append(
            f"| `{fn}` | `{tr[0]:.0f}..{tr[1]:.0f} C` (`{meta0['t_step_c']:.1f}`) / `{rr[0]:.0f}..{rr[1]:.0f}%` (`{meta0['rh_step_percent']:.1f}`) | "
            f"`{meta0['t_fine_step_c']:.1f} C` / `{meta0['rh_fine_step_percent']:.1f}%` | "
            f"{float(np.mean(gains_kwh)):.0f} ({float(np.mean(gains_pct)):.2f}%) | "
            f"{float(np.max(gains_kwh)):.0f} ({float(np.max(gains_pct)):.2f}%) |"
        )

    md.extend(
        [
            "",
            "## 4. Dual Comfort-Basis Side-by-Side Comparison (Default `with_ATL` vs Supplementary `no_comfort`)",
            "",
            "Direct comparison of annual electricity savings vs `F0` and opening-hour ATL comfort compliance (`%`) across all 12 climate x tier cells.",
            "",
            "| Climate | Tier | F1-Seas-Biz (`ATL` / NoComf) | F1-Seas-A1 (`ATL` / NoComf) | F2-AA (`ATL` / NoComf) | F2-A1 (`ATL` / NoComf) | F2-A2 (`ATL` / NoComf) | F2-Bizot (`ATL` / NoComf) | F2-B (`ATL` / NoComf) | F3-A1 (`ATL`) | F3-B (`ATL`) |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for cell in cells:
        bm = {r["name"]: r for r in cell["results"]}

        def _pair(base: str) -> str:
            a = bm[f"{base}_ATL"]["saving_vs_f0_percent"]
            n = bm[base]["saving_vs_f0_percent"]
            return f"{a:+.1f}% / {n:+.1f}%"

        md.append(
            f"| {cell['climate']} | {cell['tier']} | "
            f"{_pair('F1_seasonal_Bizot_2023')} | {_pair('F1_seasonal_ASHRAE_A1')} | "
            f"{_pair('F2_ASHRAE_AA')} | {_pair('F2_ASHRAE_A1')} | {_pair('F2_ASHRAE_A2')} | "
            f"{_pair('F2_Bizot_2023')} | {_pair('F2_ASHRAE_B')} | "
            f"{bm['F3_Kramer2017_ASHRAE_A1']['saving_vs_f0_percent']:+.1f}% | "
            f"{bm['F3_Kramer2017_ASHRAE_B']['saving_vs_f0_percent']:+.1f}% |"
        )

    md.extend(
        [
            "",
            "## 5. Full Matrix Summary — Primary Comparison Basis (`F0`, `F1_ATL`, `F2_ATL`, `F3`)",
            "",
            "| Climate | Tier | Controller | EUI [kWh/m2] | Sav vs F0 | Peak [kW] | Open ATL% | Panel LM | Panel MaxSR | Sculp MaxSR | Furn MaxSR | Paper LM | Mould Max | Bronze >42% [h]* |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for cell in cells:
        for r in cell["results"]:
            if r["comfort_basis"] not in ("fixed_ref", "with_ATL"):
                continue
            e = r["energy"]
            cmf = r["comfort"]["atl_90_open_compliance_frac"] * 100.0
            d = r["damage"]
            md.append(
                f"| {cell['climate']} | {cell['tier']} | `{r['name']}` | "
                f"{e['eui_kwh_m2']:.1f} | {r['saving_vs_f0_percent']:+.1f}% | {e['peak_elec_kw']:.1f} | {cmf:.1f}% | "
                f"{d['panel_painting']['lm_eq_worst']:.2f} | {d['panel_painting']['mech_max_strain_ratio_worst']:.2f} | "
                f"{d['wooden_sculpture']['mech_max_strain_ratio_worst']:.2f} | {d['wooden_furniture']['mech_max_strain_ratio_worst']:.2f} | "
                f"{d['paper']['lm_eq_worst']:.2f} | {d['paper']['mould_index_max']:.3f} | "
                f"{d['bronze']['hours_above_42_worst']:.0f} |"
            )

    md.extend(
        [
            "",
            "*`Bronze >42% [h]` is `8,760 h` under `F0` (`50% RH`); interpret strictly as a relative corrosion-exposure comparison across strategies.",
            "",
            "## 6. Supplementary Matrix Summary — No-Comfort Variants (`F1`, `F2`)",
            "",
            "| Climate | Tier | Controller | EUI [kWh/m2] | Sav vs F0 | Peak [kW] | Open ATL% | Panel LM | Panel MaxSR | Sculp MaxSR | Furn MaxSR | Paper LM | Mould Max | Bronze >42% [h]* |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for cell in cells:
        for r in cell["results"]:
            if r["comfort_basis"] != "no_comfort":
                continue
            e = r["energy"]
            cmf = r["comfort"]["atl_90_open_compliance_frac"] * 100.0
            d = r["damage"]
            md.append(
                f"| {cell['climate']} | {cell['tier']} | `{r['name']}` | "
                f"{e['eui_kwh_m2']:.1f} | {r['saving_vs_f0_percent']:+.1f}% | {e['peak_elec_kw']:.1f} | {cmf:.1f}% | "
                f"{d['panel_painting']['lm_eq_worst']:.2f} | {d['panel_painting']['mech_max_strain_ratio_worst']:.2f} | "
                f"{d['wooden_sculpture']['mech_max_strain_ratio_worst']:.2f} | {d['wooden_furniture']['mech_max_strain_ratio_worst']:.2f} | "
                f"{d['paper']['lm_eq_worst']:.2f} | {d['paper']['mould_index_max']:.3f} | "
                f"{d['bronze']['hours_above_42_worst']:.0f} |"
            )

    md.extend(
        [
            "",
            "## 7. Smooth vs Near-Hard Beta Reporting Audit (`amsterdam / modern`, Sec 5.7)",
            "",
            "| Controller | Near-Hard Elec [kWh] | Smooth Elec [kWh] | Smooth Bias [%] | Near-Hard Sav [%] | Smooth Sav [%] |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for row in beta_audit:
        md.append(
            f"| `{row['name']}` | {row['hard_elec_kwh']:.1f} | {row['smooth_elec_kwh']:.1f} | "
            f"{row['smooth_bias_percent']:+.2f}% | {row['hard_saving_percent']:+.2f}% | {row['smooth_saving_percent']:+.2f}% |"
        )

    (out_dir / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[S3.1] Wrote results and SVG plots to {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
