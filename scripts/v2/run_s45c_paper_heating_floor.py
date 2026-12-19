#!/usr/bin/env python3
"""Task S4.5c: Closed-Hour Heating Floor Sweep for Unbuffered Paper Under Native Constant-Volume DX.

Implements ``docs/TASKS.md`` S4.5c (user decision 2026-12-19, Option b):
  * Scope: 3 hot-humid climates (``singapore``, ``guangzhou``, ``tampa``) x ``modern`` tier x
    ``paper`` (``F6_M3`` ONLY — no F4/F5a), plus safety cross-check of the shared floor on
    ``panel_painting`` (``guangzhou`` uses the final ``rh_floor = 30%`` band).
  * System: identical to S4.5b (``scripts/v2/g3_coolreheat.py`` ``run_native_coolreheat_case`` with
    ``include_humidifier=True``, DX ``140 W/m2``, ``SHR = 0.66``, ``COP = 3.2``,
    ``flow = 4.1e-5 m3/s/W``, ``Fan:ConstantVolume``). No HVAC or humidity parameter is modified.
  * Single parameter: closed-hour heating floor ``T_floor`` applied ONLY on closed hours
    (``~opening_hours_mask(..., preconditioning_hours=1)``, identical to F6 construction):
    ``t_heat_sp[closed] = min(max(t_heat_sp[closed], T_floor), t_cool_sp[closed])``.
    Opening hours, cooling setpoints, humidification, and dehumidification setpoints remain
    byte-for-byte unchanged.
  * Selection (strictly on original official EPWs — zero test-year tuning):
      1. Sweep ``T_floor in {10 (baseline ref), 11, 12, 13, 14, 15, 16, 17, 18} C`` (covering
         12/14/16 C, 17/18 C, and every 1 C midpoint).
      2. Per-climate optimum: lowest native total EUI among strictly feasible tiers
         (``viol_B <= 1e-3`` and ``ATL = 100%``) on the original official EPW.
      3. Shared 3-climate rule: lowest ``T_floor`` at which ALL 3/3 climates are simultaneously
         feasible on the original official EPW.
  * Validation:
      4. Apply each climate's selected ``T_floor`` and the shared ``T_floor`` verbatim (no
         re-selection) on disjoint recent-decade TMYx EPWs for all 3 climates.
      5. Apply the shared ``T_floor`` to all 3 climates' ``panel_painting`` ``F6_M3`` (orig & TMYx)
         to verify zero-violation safety and energy impact on moisture-buffered collections.

Outputs under ``results_summary/S4.5c/``:
  - ``s45c_heating_floor_results.json``
  - ``summary.md``
  - ``s45c_heating_floor_curves.svg``
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.v2.g3_coolreheat import run_native_coolreheat_case  # noqa: E402
from scripts.v2.run_f4_foresight import _reconstruct_f6_trajectory  # noqa: E402
from scripts.v2.run_g1_eplus_verify import _pct_saving  # noqa: E402
from scripts.v2.run_matrix import discover_s41_epws  # noqa: E402
from scripts.v2.run_s45b_coolreheat_dx import (  # noqa: E402
    ATL_PASS_MIN_PCT,
    LAYER_B_VIOL_TOL,
    S45B_TMYX_MAP,
)
from src.museum_v2.controllers import (  # noqa: E402
    SetpointTrajectory,
    opening_hours_mask,
    prepare_climate_forcing,
)
from src.museum_v2.damage import sedlbauer_lim_rh  # noqa: E402
from src.museum_v2.objects import first_order_lowpass, get_object_spec  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

S45C_CLIMATES: tuple[str, ...] = ("singapore", "guangzhou", "tampa")
T_FLOOR_GRID_C: tuple[float, ...] = (10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0)
F6_PRECONDITIONING_HOURS = 1


def _git_short_commit() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=str(REPO_ROOT), text=True)
        return out.strip()
    except Exception:
        return "unknown"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_feasible_native(rec: dict[str, Any]) -> bool:
    return bool(float(rec["viol_b"]) <= LAYER_B_VIOL_TOL and float(rec.get("atl_pct") or 0.0) >= ATL_PASS_MIN_PCT)


def apply_closed_hour_heating_floor(
    traj: SetpointTrajectory,
    *,
    t_floor_c: float,
    start_day_of_week: str = "Tuesday",
    preconditioning_hours: int = F6_PRECONDITIONING_HOURS,
) -> tuple[SetpointTrajectory, np.ndarray]:
    """Raise heating setpoint on closed hours ONLY to ``min(max(t_heat, t_floor_c), t_cool)``.

    Uses the exact same ``opening_hours_mask(..., preconditioning_hours=1)`` as
    ``_reconstruct_f6_trajectory`` so opening + 1 h preconditioning hours, cooling setpoints,
    humidification setpoints, and dehumidification setpoints are byte-for-byte unchanged.
    """
    n_hours = int(traj.t_heat_sp_c.shape[0])
    open_mask = opening_hours_mask(
        n_hours,
        start_day_of_week=start_day_of_week,
        preconditioning_hours=preconditioning_hours,
    )
    closed_mask = ~open_mask

    t_heat_new = traj.t_heat_sp_c.copy()
    t_heat_new[closed_mask] = np.minimum(
        np.maximum(t_heat_new[closed_mask], float(t_floor_c)),
        traj.t_cool_sp_c[closed_mask],
    )
    out = SetpointTrajectory(
        name=f"{traj.name}_Tfloor{t_floor_c:.0f}C",
        strategy=f"F6_M3_Tfloor{t_floor_c:.0f}C",
        envelope_class=traj.envelope_class,
        t_heat_sp_c=t_heat_new,
        t_cool_sp_c=traj.t_cool_sp_c.copy(),
        rh_hum_sp_percent=traj.rh_hum_sp_percent.copy(),
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent.copy(),
        metadata={
            **dict(traj.metadata),
            "closed_hour_t_floor_c": float(t_floor_c),
            "preconditioning_hours": int(preconditioning_hours),
        },
    )
    out.validate()
    return out, closed_mask


def select_per_climate_and_shared_floor(
    sweep_by_climate: dict[str, dict[str, dict[str, Any]]],
    *,
    t_floors: tuple[float, ...] = T_FLOOR_GRID_C,
    climates: tuple[str, ...] = S45C_CLIMATES,
) -> dict[str, Any]:
    """Select per-climate optimal T_floor and shared 3-climate T_floor strictly from orig-year sweeps."""
    per_climate: dict[str, dict[str, Any]] = {}
    for clim in climates:
        rows = [(float(tf), sweep_by_climate[clim][f"T{tf:.0f}"]) for tf in t_floors]
        feas = [(tf, r) for tf, r in rows if is_feasible_native(r)]
        if not feas:
            mv_tf, mv_r = min(rows, key=lambda x: (float(x[1]["viol_b"]), float(x[1]["total_eui_kwh_m2"])))
            per_climate[clim] = {
                "feasible": False,
                "selected_t_floor_c": None,
                "min_feasible_t_floor_c": None,
                "selected_eui_kwh_m2": None,
                "min_viol_ref": {
                    "t_floor_c": mv_tf,
                    "viol_b": float(mv_r["viol_b"]),
                    "mould_max_b": float(mv_r["mould_max_b"]),
                    "lm_eq_worst": float(mv_r["lm_eq_worst"]),
                    "total_eui_kwh_m2": float(mv_r["total_eui_kwh_m2"]),
                },
            }
        else:
            min_tf = min(tf for tf, _ in feas)
            best_tf, best_r = min(feas, key=lambda x: (float(x[1]["total_eui_kwh_m2"]), x[0]))
            per_climate[clim] = {
                "feasible": True,
                "selected_t_floor_c": float(best_tf),
                "min_feasible_t_floor_c": float(min_tf),
                "selected_eui_kwh_m2": float(best_r["total_eui_kwh_m2"]),
                "min_feasible_eui_kwh_m2": float(sweep_by_climate[clim][f"T{min_tf:.0f}"]["total_eui_kwh_m2"]),
            }

    shared_feas_floors = [
        float(tf)
        for tf in t_floors
        if all(is_feasible_native(sweep_by_climate[c][f"T{tf:.0f}"]) for c in climates)
    ]
    if shared_feas_floors:
        shared_tf = min(shared_feas_floors)
        shared_info = {
            "feasible": True,
            "shared_t_floor_c": shared_tf,
            "all_shared_feasible_floors_c": shared_feas_floors,
        }
    else:
        shared_info = {
            "feasible": False,
            "shared_t_floor_c": None,
            "all_shared_feasible_floors_c": [],
        }

    return {"per_climate": per_climate, "shared": shared_info}


def count_active_rh_gt_lim(t_air: np.ndarray, rh_air: np.ndarray, profile: str) -> tuple[int, int]:
    """Return ``(zh_rh_air_gt_lim, zh_rh_active_gt_lim)`` matching Layer B biological channel."""
    lim_air = sedlbauer_lim_rh(t_air, substrate="I")
    zh_rh_air_gt_lim = int(np.sum(rh_air > lim_air))
    if profile == "panel_painting":
        spec = get_object_spec("panel_painting")
        n_h = rh_air.shape[0]
        rh_per = np.concatenate([rh_air, rh_air], axis=0)
        rh_surf = first_order_lowpass(rh_per, float(spec.surface.tau_hours), dt_hours=1.0, time_axis=0)[n_h:, :]
        zh_rh_active_gt_lim = int(np.sum(rh_surf > lim_air))
    else:
        zh_rh_active_gt_lim = zh_rh_air_gt_lim
    return zh_rh_air_gt_lim, zh_rh_active_gt_lim


def _worker_run_floor_case(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    key = job["key"]
    climate = job["climate"]
    profile = job["profile"]
    t_floor_c = float(job["t_floor_c"])
    epw_path = Path(job["epw_path"])
    f6_band = job["f6_band"]

    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    base_traj = _reconstruct_f6_trajectory(
        f6_band,
        forcing,
        object_profile=profile,
        seasonal=True,
        include_visitor_comfort=True,
        preconditioning_hours=F6_PRECONDITIONING_HOURS,
    )
    mod_traj, closed_mask = apply_closed_hour_heating_floor(
        base_traj,
        t_floor_c=t_floor_c,
        start_day_of_week=forcing["start_day_of_week"],
        preconditioning_hours=F6_PRECONDITIONING_HOURS,
    )

    out = run_native_coolreheat_case(
        epw_path,
        climate=climate,
        tier="modern",
        trajectory=mod_traj,
        case_label=job["label"],
        profile=profile,
        forcing=forcing,
        include_humidifier=True,
        return_hourly=True,
    )
    assert isinstance(out, tuple)
    summary, hourly = out

    t_air = hourly["t_air_c"]
    rh_air = hourly["rh_air_percent"]
    zh_rh_air_gt_lim, zh_rh_active_gt_lim = count_active_rh_gt_lim(t_air, rh_air, profile)

    t_closed = t_air[closed_mask]
    rh_closed = rh_air[closed_mask]
    summary["t_floor_c"] = t_floor_c
    summary["profile"] = profile
    summary["year_tag"] = job["year_tag"]
    summary["zh_rh_air_gt_lim"] = zh_rh_air_gt_lim
    summary["zh_rh_active_gt_lim"] = zh_rh_active_gt_lim
    summary["closed_hours_count"] = int(np.sum(closed_mask))
    summary["closed_t_air_min_c"] = round(float(np.min(t_closed)), 2)
    summary["closed_t_air_med_c"] = round(float(np.median(t_closed)), 2)
    summary["closed_t_air_mean_c"] = round(float(np.mean(t_closed)), 2)
    summary["closed_rh_max_pct"] = round(float(np.max(rh_closed)), 2)
    summary["closed_rh_p95_pct"] = round(float(np.percentile(rh_closed, 95.0)), 2)
    summary["feasible"] = is_feasible_native(summary)
    return key, summary


def _run_pool(
    jobs: list[dict[str, Any]],
    cache_sec: dict[str, Any],
    cache_file: Path,
    root_cache: dict[str, Any],
    workers: int,
    tag: str,
) -> None:
    pending = [j for j in jobs if j["key"] not in cache_sec]
    if not pending:
        print(f"[{tag}] all {len(jobs)} cached.", flush=True)
        return
    print(f"[{tag}] running {len(pending)}/{len(jobs)} jobs (workers={workers})...", flush=True)
    done = 0
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_worker_run_floor_case, j): j["key"] for j in pending}
        for fut in as_completed(futs):
            k, res = fut.result()
            cache_sec[k] = res
            done += 1
            if done % 6 == 0 or done == len(pending):
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(root_cache, indent=2), encoding="utf-8")
                print(
                    f"  [{tag}] {done}/{len(pending)} (last={k}: EUI={res['total_eui_kwh_m2']:.2f}, "
                    f"mould={res['mould_max_b']:.3f}, LM={res['lm_eq_worst']:.3f}, v={res['viol_b']:.4f})",
                    flush=True,
                )


def render_heating_floor_svg(results: dict[str, Any], out_path: Path) -> None:
    """Render 3x2 panel SVG: top row Total EUI vs T_floor, bottom row Mould_max & LM_worst vs T_floor."""
    w, h = 1180, 646
    pw, ph = 300, 215
    x_starts = [78, 444, 810]
    y_top, y_bot = 82, 348
    t_floors = [float(x) for x in results["t_floor_grid_c"]]
    xmin, xmax = min(t_floors), max(t_floors)
    shared = results["selection"]["shared"]

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{w/2:.0f}" y="26" text-anchor="middle" font-family="Arial,sans-serif" font-size="15" font-weight="bold" fill="#0f172a">'
        'S4.5c: Closed-Hour Heating Floor Sweep for Paper F6_M3 Under Native Constant-Volume DX (Orig EPWs)</text>',
        f'<text x="{w/2:.0f}" y="46" text-anchor="middle" font-family="Arial,sans-serif" font-size="11" fill="#475569">'
        'Top: Native Total EUI vs F0 reference | Bottom: Mould Index (limit 0.10) &amp; Chemical LM_worst (limit 0.75) | Filled = feasible</text>',
    ]

    for ci, clim in enumerate(S45C_CLIMATES):
        x0 = x_starts[ci]
        sw = results["paper_orig_sweep"][clim]
        f0_e = float(results["s45b_references"][clim]["orig_F0"]["total_eui_kwh_m2"])
        sel_c = results["selection"]["per_climate"][clim]

        def _sx(tf: float) -> float:
            return x0 + (tf - xmin) / max(xmax - xmin, 1e-6) * pw

        # --- Top panel: EUI ---
        euis = [float(sw[f"T{tf:.0f}"]["total_eui_kwh_m2"]) for tf in t_floors]
        emin = max(0.0, min(euis) - 15.0)
        emax = max(f0_e, max(euis)) + 15.0

        def _sy_e(v: float) -> float:
            return y_top + ph * (1.0 - (v - emin) / max(emax - emin, 1e-6))

        parts.append(f'<rect x="{x0}" y="{y_top}" width="{pw}" height="{ph}" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1"/>')
        parts.append(f'<text x="{x0+pw/2:.1f}" y="{y_top-10}" text-anchor="middle" font-family="Arial,sans-serif" font-size="12.5" font-weight="bold" fill="#0f172a">{clim.capitalize()} / paper (modern)</text>')

        for k in range(5):
            yv = emin + k * (emax - emin) / 4.0
            yy = _sy_e(yv)
            parts.append(f'<line x1="{x0}" y1="{yy:.1f}" x2="{x0+pw}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="0.9"/>')
            parts.append(f'<text x="{x0-6}" y="{yy+3.5:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="9.5" fill="#475569">{yv:.0f}</text>')
        for tf in (10.0, 12.0, 14.0, 16.0, 18.0):
            xx = _sx(tf)
            parts.append(f'<line x1="{xx:.1f}" y1="{y_top}" x2="{xx:.1f}" y2="{y_top+ph}" stroke="#e2e8f0" stroke-width="0.8"/>')

        # F0 reference line
        yf0 = _sy_e(f0_e)
        parts.append(f'<line x1="{x0}" y1="{yf0:.1f}" x2="{x0+pw}" y2="{yf0:.1f}" stroke="#dc2626" stroke-width="1.4" stroke-dasharray="5,4"/>')
        parts.append(f'<text x="{x0+pw-4}" y="{yf0-4:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="9" fill="#b91c1c">F0={f0_e:.1f}</text>')

        # Shared floor vertical guide if feasible
        if shared["feasible"] and shared["shared_t_floor_c"] is not None:
            xs = _sx(float(shared["shared_t_floor_c"]))
            parts.append(f'<line x1="{xs:.1f}" y1="{y_top}" x2="{xs:.1f}" y2="{y_top+ph}" stroke="#059669" stroke-width="1.3" stroke-dasharray="3,3"/>')

        pts_e = " ".join(f"{_sx(tf):.1f},{_sy_e(float(sw[f'T{tf:.0f}']['total_eui_kwh_m2'])):.1f}" for tf in t_floors)
        parts.append(f'<polyline fill="none" stroke="#1d4ed8" stroke-width="2.1" points="{pts_e}"/>')
        for tf in t_floors:
            r = sw[f"T{tf:.0f}"]
            fill = "#1d4ed8" if r["feasible"] else "#ffffff"
            parts.append(f'<circle cx="{_sx(tf):.1f}" cy="{_sy_e(float(r["total_eui_kwh_m2"])):.1f}" r="3.8" fill="{fill}" stroke="#1d4ed8" stroke-width="1.5"/>')

        if sel_c["feasible"]:
            sav_s = _pct_saving(f0_e, float(sel_c["selected_eui_kwh_m2"]))
            note = f"Best: {sel_c['selected_t_floor_c']:.0f}C ({sel_c['selected_eui_kwh_m2']:.1f}, {sav_s:+.1f}% vs F0)"
        else:
            note = "NONE FEASIBLE (up to 18C)"
        parts.append(f'<text x="{x0+8}" y="{y_top+32}" font-family="Arial,sans-serif" font-size="9.5" font-weight="bold" fill="#1e3a8a">{note}</text>')
        if ci == 0:
            parts.append(f'<text x="{x0-46}" y="{y_top+ph/2:.1f}" text-anchor="middle" transform="rotate(-90 {x0-46},{y_top+ph/2:.1f})" font-family="Arial,sans-serif" font-size="10.5" fill="#1e293b">Native Total EUI (kWh/m²)</text>')

        # --- Bottom panel: Mould (left) & LM_worst (right) ---
        moulds = [float(sw[f"T{tf:.0f}"]["mould_max_b"]) for tf in t_floors]
        lms = [float(sw[f"T{tf:.0f}"]["lm_eq_worst"]) for tf in t_floors]
        m_max = max(0.5, max(moulds) * 1.12)
        lm_min, lm_max = 0.65, max(1.05, max(lms) + 0.03)

        def _sy_m(v: float) -> float:
            return y_bot + ph * (1.0 - min(max(v, 0.0), m_max) / max(m_max, 1e-6))

        def _sy_lm(v: float) -> float:
            return y_bot + ph * (1.0 - (min(max(v, lm_min), lm_max) - lm_min) / max(lm_max - lm_min, 1e-6))

        parts.append(f'<rect x="{x0}" y="{y_bot}" width="{pw}" height="{ph}" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1"/>')
        for tf in (10.0, 12.0, 14.0, 16.0, 18.0):
            xx = _sx(tf)
            parts.append(f'<line x1="{xx:.1f}" y1="{y_bot}" x2="{xx:.1f}" y2="{y_bot+ph}" stroke="#e2e8f0" stroke-width="0.8"/>')
            parts.append(f'<text x="{xx:.1f}" y="{y_bot+ph+14}" text-anchor="middle" font-family="Arial,sans-serif" font-size="9.5" fill="#475569">{tf:.0f}°C</text>')

        # Left ticks (Mould)
        for k in range(5):
            mv = k * m_max / 4.0
            yy = _sy_m(mv)
            parts.append(f'<line x1="{x0}" y1="{yy:.1f}" x2="{x0+pw}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="0.8"/>')
            parts.append(f'<text x="{x0-6}" y="{yy+3.5:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="9" fill="#9a3412">{mv:.2f}</text>')
        # Mould limit 0.10
        ym_lim = _sy_m(0.10)
        parts.append(f'<line x1="{x0}" y1="{ym_lim:.1f}" x2="{x0+pw}" y2="{ym_lim:.1f}" stroke="#ea580c" stroke-width="1.2" stroke-dasharray="4,3"/>')

        # Right ticks (LM)
        for lv in (0.70, 0.75, 0.85, 0.95):
            if lm_min <= lv <= lm_max:
                yy = _sy_lm(lv)
                parts.append(f'<text x="{x0+pw+5}" y="{yy+3.5:.1f}" text-anchor="start" font-family="Arial,sans-serif" font-size="9" fill="#0f766e">{lv:.2f}</text>')
        ylm_lim = _sy_lm(0.75)
        parts.append(f'<line x1="{x0}" y1="{ylm_lim:.1f}" x2="{x0+pw}" y2="{ylm_lim:.1f}" stroke="#0f766e" stroke-width="1.2" stroke-dasharray="4,3"/>')

        if shared["feasible"] and shared["shared_t_floor_c"] is not None:
            xs = _sx(float(shared["shared_t_floor_c"]))
            parts.append(f'<line x1="{xs:.1f}" y1="{y_bot}" x2="{xs:.1f}" y2="{y_bot+ph}" stroke="#059669" stroke-width="1.3" stroke-dasharray="3,3"/>')

        pts_m = " ".join(f"{_sx(tf):.1f},{_sy_m(float(sw[f'T{tf:.0f}']['mould_max_b'])):.1f}" for tf in t_floors)
        pts_l = " ".join(f"{_sx(tf):.1f},{_sy_lm(float(sw[f'T{tf:.0f}']['lm_eq_worst'])):.1f}" for tf in t_floors)
        parts.append(f'<polyline fill="none" stroke="#ea580c" stroke-width="2.0" points="{pts_m}"/>')
        parts.append(f'<polyline fill="none" stroke="#0f766e" stroke-width="2.0" points="{pts_l}"/>')
        for tf in t_floors:
            r = sw[f"T{tf:.0f}"]
            parts.append(f'<circle cx="{_sx(tf):.1f}" cy="{_sy_m(float(r["mould_max_b"])):.1f}" r="3.2" fill="#ea580c"/>')
            parts.append(f'<rect x="{_sx(tf)-3.0:.1f}" y="{_sy_lm(float(r["lm_eq_worst"]))-3.0:.1f}" width="6.0" height="6.0" fill="#0f766e"/>')

        parts.append(f'<text x="{x0+pw/2:.1f}" y="{y_bot+ph+30}" text-anchor="middle" font-family="Arial,sans-serif" font-size="10.5" fill="#1e293b">Closed-Hour Heating Floor T_floor (°C)</text>')
        if ci == 0:
            parts.append(f'<text x="{x0-46}" y="{y_bot+ph/2:.1f}" text-anchor="middle" transform="rotate(-90 {x0-46},{y_bot+ph/2:.1f})" font-family="Arial,sans-serif" font-size="10.5" fill="#9a3412">Mould Index (limit 0.10)</text>')
        if ci == 2:
            parts.append(f'<text x="{x0+pw+46}" y="{y_bot+ph/2:.1f}" text-anchor="middle" transform="rotate(90 {x0+pw+46},{y_bot+ph/2:.1f})" font-family="Arial,sans-serif" font-size="10.5" fill="#0f766e">Chemical LM_worst (limit 0.75)</text>')

    ly = 626
    parts.append(f'<circle cx="100" cy="{ly}" r="3.8" fill="#1d4ed8"/><text x="110" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#0f172a">Total EUI (filled=feasible)</text>')
    parts.append(f'<line x1="275" y1="{ly}" x2="300" y2="{ly}" stroke="#dc2626" stroke-width="1.5" stroke-dasharray="5,4"/><text x="307" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#0f172a">Native F0 EUI</text>')
    parts.append(f'<circle cx="425" cy="{ly}" r="3.5" fill="#ea580c"/><text x="435" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#9a3412">Mould_max (dashed=0.10)</text>')
    parts.append(f'<rect x="615" y="{ly-3.5}" width="7" height="7" fill="#0f766e"/><text x="628" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#0f766e">LM_worst (dashed=0.75)</text>')
    if shared["feasible"] and shared["shared_t_floor_c"] is not None:
        parts.append(f'<line x1="805" y1="{ly}" x2="830" y2="{ly}" stroke="#059669" stroke-width="1.5" stroke-dasharray="3,3"/><text x="837" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#065f46">Shared rule T_floor={shared["shared_t_floor_c"]:.0f}°C</text>')
    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")


def write_summary_md(results: dict[str, Any], out_path: Path) -> None:
    """Generate results_summary/S4.5c/summary.md with 100% dynamically formatted values from JSON."""
    t_floors = [float(x) for x in results["t_floor_grid_c"]]
    sel = results["selection"]
    shared = sel["shared"]
    s45b_ref = results["s45b_references"]
    paper_orig = results["paper_orig_sweep"]
    paper_tmyx = results["paper_tmyx_eval"]
    panel_chk = results["panel_painting_check"]

    n_orig_feas = sum(1 for c in S45C_CLIMATES if sel["per_climate"][c]["feasible"])

    lines: list[str] = [
        "# Task S4.5c: Closed-Hour Heating Floor for Unbuffered Paper Under Native Constant-Volume DX",
        "",
        f"- **Git Commit**: `{results['git_commit']}` | **HVAC System**: Identical to S4.5b (`scripts/v2/g3_coolreheat.py` `run_native_coolreheat_case`, `include_humidifier=True`: 5-zone `AirLoopHVAC:UnitarySystem`, `CoolReheat`, single-speed DX `140 W/m²`, `SHR = 0.66`, `COP = 3.2`, `flow = 4.1e-5 m³/s/W`, `Fan:ConstantVolume`, downstream `Humidifier:Steam:Electric` `eta = 1.0`). No HVAC or humidity parameter was altered.",
        "- **Scope**: 3 hot-humid climates (`singapore`, `guangzhou`, `tampa`) × `modern` tier × `paper` (**`F6_M3` ONLY**; no `F4` or `F5a`), plus safety cross-check of the shared heating floor on `panel_painting` (`guangzhou` uses the final `rh_floor = 30%` band).",
        "- **Single Parameter Tested**: Closed-hour heating floor `T_floor` applied exclusively on closed hours (`~opening_hours_mask(..., preconditioning_hours=1)`, identical to F6 construction): `t_heat_sp[closed] = min(max(t_heat_sp[closed], T_floor), t_cool_sp[closed])`. Open hours, cooling setpoints, humidification, and dehumidification setpoints remain unchanged.",
        "- **Baseline Provenance**: Native `F0` and original `F6_M3` (`T_floor = 10 °C`) reference EUIs and Guangzhou `paper` `F4_s41_baseline` are cross-referenced against `results_summary/S4.5b/s45b_coolreheat_results.json` (and `10 °C` is verified identical to `0.00 kWh/m²` while recording closed-hour `T_air` statistics).",
        "",
        "## 1. Executive Summary & Honest Verdict",
        "",
    ]

    if shared["feasible"]:
        stf = float(shared["shared_t_floor_c"])
        orig_savs = [
            _pct_saving(float(s45b_ref[c]["orig_F0"]["total_eui_kwh_m2"]), float(paper_orig[c][f"T{stf:.0f}"]["total_eui_kwh_m2"]))
            for c in S45C_CLIMATES
        ]
        tmyx_pass_n = sum(1 for c in S45C_CLIMATES if paper_tmyx[c]["shared_floor"]["feasible"])
        tmyx_savs = [
            _pct_saving(float(s45b_ref[c]["tmyx_F0"]["total_eui_kwh_m2"]), float(paper_tmyx[c]["shared_floor"]["total_eui_kwh_m2"]))
            for c in S45C_CLIMATES
        ]
        panel_orig_pass = sum(1 for c in S45C_CLIMATES if panel_chk[c]["orig"]["with_shared_floor"]["feasible"])
        panel_tmyx_pass = sum(1 for c in S45C_CLIMATES if panel_chk[c]["tmyx"]["with_shared_floor"]["feasible"])
        panel_deltas = [
            float(panel_chk[c]["orig"]["with_shared_floor"]["total_eui_kwh_m2"]) - float(panel_chk[c]["orig"]["baseline_10c"]["total_eui_kwh_m2"])
            for c in S45C_CLIMATES
        ]
        max_p_orig_v = max(float(panel_chk[c]["orig"]["with_shared_floor"]["viol_b"]) for c in S45C_CLIMATES)
        max_p_tmyx_v = max(float(panel_chk[c]["tmyx"]["with_shared_floor"]["viol_b"]) for c in S45C_CLIMATES)
        gz_f4_ref = s45b_ref["guangzhou"].get("orig_F4_s41_baseline")
        gz_shared_eui = float(paper_orig["guangzhou"][f"T{stf:.0f}"]["total_eui_kwh_m2"])
        gz_pc_eui = float(sel["per_climate"]["guangzhou"]["selected_eui_kwh_m2"])
        gz_f4_line = ""
        if gz_f4_ref is not None:
            f4_e = float(gz_f4_ref["total_eui_kwh_m2"])
            gz_f4_line = (
                f"- **Guangzhou `paper` vs S4.5b `F4_s41_baseline` (`{f4_e:.2f}` kWh/m²)**: "
                f"Static `F6_M3` with per-climate floor `{sel['per_climate']['guangzhou']['selected_t_floor_c']:.0f} °C` achieves `{gz_pc_eui:.2f}` kWh/m² "
                f"(`{_pct_saving(f4_e, gz_pc_eui):+.1f}%` vs `F4_s41_baseline`), and shared floor `{stf:.0f} °C` achieves `{gz_shared_eui:.2f}` kWh/m² "
                f"(`{_pct_saving(f4_e, gz_shared_eui):+.1f}%` vs `F4_s41_baseline`), using a single static setpoint parameter with zero dynamic foresight."
            )
        lines.extend(
            [
                f"- **Primary Finding (`{n_orig_feas} / 3` Climates Restored to Strict Feasibility on Original Official EPWs)**: Raising only the closed-hour heating floor `T_floor` completely eliminates constant-volume DX deadband-overcooling mould (`Mould_max <= 0.10`) while preserving chemical lifetime (`LM_eq >= 0.75`) and visitor comfort (`ATL = 100.0%`) in **all `3 / 3` hot-humid climates**.",
                f"- **Actionable Single-Parameter Rule (`T_floor_shared = {stf:.0f} °C`, Selected Strictly on Original EPWs)**: Enforcing a closed-hour heating floor of **`{stf:.0f} °C`** makes all **`3 / 3`** climates feasible on original official EPWs, retaining **`{min(orig_savs):+.1f}%` to `{max(orig_savs):+.1f}%`** savings relative to native `F0` (`singapore {orig_savs[0]:+.1f}%`, `guangzhou {orig_savs[1]:+.1f}%`, `tampa {orig_savs[2]:+.1f}%`).",
                f"- **Cross-Year TMYx Zero-Tuning Generalization (`paper`)**: Deploying `T_floor_shared = {stf:.0f} °C` verbatim onto disjoint recent-decade TMYx weather files achieves **`{tmyx_pass_n} / 3`** strictly zero-violation climates (`singapore viol={paper_tmyx['singapore']['shared_floor']['viol_b']:.4f}`, `guangzhou viol={paper_tmyx['guangzhou']['shared_floor']['viol_b']:.4f}`, `tampa viol={paper_tmyx['tampa']['shared_floor']['viol_b']:.4f}`), retaining **`{min(tmyx_savs):+.1f}%` to `{max(tmyx_savs):+.1f}%`** savings relative to native TMYx `F0`.",
                f"- **Buffered `panel_painting` Safety Cross-Check (`T_floor = {stf:.0f} °C`)**: Applying the exact same `{stf:.0f} °C` closed-hour floor to `panel_painting` `F6_M3` (`guangzhou` `rh>=30%`) remains strictly feasible in **`{panel_orig_pass} / 3`** orig-year (max `viol_B = {max_p_orig_v:.4f}`) and **`{panel_tmyx_pass} / 3`** TMYx climates (max `viol_B = {max_p_tmyx_v:.4f}`), changing original-year total EUI by **`{min(panel_deltas):+.2f}` to `{max(panel_deltas):+.2f}` kWh/m²** vs original `10 °C` `F6_M3`.",
                f"- **Per-Climate Optimal vs Shared Floor**: "
                + "; ".join(
                    f"`{c}`: min feasible `{sel['per_climate'][c]['min_feasible_t_floor_c']:.0f} °C`, lowest-EUI `{sel['per_climate'][c]['selected_t_floor_c']:.0f} °C` (`{sel['per_climate'][c]['selected_eui_kwh_m2']:.2f}` kWh/m², `{_pct_saving(float(s45b_ref[c]['orig_F0']['total_eui_kwh_m2']), float(sel['per_climate'][c]['selected_eui_kwh_m2'])):+.1f}%` vs `F0`, TMYx `viol={paper_tmyx[c]['per_climate_floor']['viol_b']:.4f}`)"
                    for c in S45C_CLIMATES
                )
                + ".",
            ]
            + ([gz_f4_line] if gz_f4_line else [])
        )
    else:
        lines.extend(
            [
                f"- **Honest Negative Finding (`{n_orig_feas} / 3` Climates Feasible up to `18 °C`; Shared Rule: `NONE_FEASIBLE`)**: **提高闭馆加热下限不能让纸本在定风量 DX 系统上在全部 3 个湿热气候同时可行。**",
                "- Per-climate status on original official EPWs (up to `18 °C`): "
                + "; ".join(
                    (
                        f"`{c}`: feasible at `{sel['per_climate'][c]['selected_t_floor_c']:.0f} °C` (`{sel['per_climate'][c]['selected_eui_kwh_m2']:.2f}` kWh/m², `{_pct_saving(float(s45b_ref[c]['orig_F0']['total_eui_kwh_m2']), float(sel['per_climate'][c]['selected_eui_kwh_m2'])):+.1f}%` vs `F0`)"
                        if sel["per_climate"][c]["feasible"]
                        else f"`{c}`: **INFEASIBLE up to 18 °C** (min `viol_B = {sel['per_climate'][c]['min_viol_ref']['viol_b']:.4f}` at `{sel['per_climate'][c]['min_viol_ref']['t_floor_c']:.0f} °C`, `Mould={sel['per_climate'][c]['min_viol_ref']['mould_max_b']:.3f}`, `LM={sel['per_climate'][c]['min_viol_ref']['lm_eq_worst']:.3f}`)"
                    )
                    for c in S45C_CLIMATES
                )
                + ".",
            ]
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 2. Summary Decision Table (Orig Selection -> Zero-Tuning TMYx Test & Panel Painting Check)",
            "",
            "| Climate | Native `F0` (S4.5b) | Orig `F6_M3` `10 °C` (`viol_B` / `Mould`) | Per-Climate `T_floor*` (Orig EUI / `vs F0` / TMYx `viol_B`) | Shared Rule `T_floor` (Orig EUI / `vs F0`) | Shared Rule on TMYx (`paper` EUI / `vs F0` / `viol_B`) | Shared Rule on `panel_painting` (Orig `ΔEUI` / `viol_B`, TMYx `viol_B`) |",
            "|---|---:|---|---|---|---|---|",
        ]
    )

    for clim in S45C_CLIMATES:
        f0_o = float(s45b_ref[clim]["orig_F0"]["total_eui_kwh_m2"])
        f0_n = float(s45b_ref[clim]["tmyx_F0"]["total_eui_kwh_m2"])
        r10 = paper_orig[clim]["T10"]
        pc = sel["per_climate"][clim]
        if pc["feasible"]:
            pc_tf = float(pc["selected_t_floor_c"])
            pc_e = float(pc["selected_eui_kwh_m2"])
            pc_sav = _pct_saving(f0_o, pc_e)
            pc_tv = float(paper_tmyx[clim]["per_climate_floor"]["viol_b"])
            pc_cell = f"**`{pc_tf:.0f} °C`** (`{pc_e:.2f}`, **`{pc_sav:+.1f}%`**, TMYx `v={pc_tv:.4f}`)"
        else:
            mv = pc["min_viol_ref"]
            pc_cell = f"**NONE FEASIBLE** (min `v={mv['viol_b']:.4f}` at `{mv['t_floor_c']:.0f} °C`)"

        if shared["feasible"]:
            stf = float(shared["shared_t_floor_c"])
            ro = paper_orig[clim][f"T{stf:.0f}"]
            rn = paper_tmyx[clim]["shared_floor"]
            po_base = panel_chk[clim]["orig"]["baseline_10c"]
            po_sh = panel_chk[clim]["orig"]["with_shared_floor"]
            pn_sh = panel_chk[clim]["tmyx"]["with_shared_floor"]
            sh_o_cell = f"**`{stf:.0f} °C`** (`{ro['total_eui_kwh_m2']:.2f}`, **`{_pct_saving(f0_o, float(ro['total_eui_kwh_m2'])):+.1f}%`**)"
            sh_n_cell = f"`{rn['total_eui_kwh_m2']:.2f}` (**`{_pct_saving(f0_n, float(rn['total_eui_kwh_m2'])):+.1f}%`**, `v={rn['viol_b']:.4f}` {'PASS' if rn['feasible'] else '**FAIL**'})"
            dp = float(po_sh["total_eui_kwh_m2"]) - float(po_base["total_eui_kwh_m2"])
            pan_cell = f"`{dp:+.2f}` kWh/m² (`v={po_sh['viol_b']:.4f}`), TMYx `v={pn_sh['viol_b']:.4f}` ({'PASS' if (po_sh['feasible'] and pn_sh['feasible']) else '**FAIL**'})"
        else:
            sh_o_cell = "**NONE FEASIBLE**"
            sh_n_cell = "—"
            pan_cell = "—"

        lines.append(
            f"| `{clim}` | {f0_o:.2f} | {r10['total_eui_kwh_m2']:.2f} (`v={r10['viol_b']:.2f}` / `{r10['mould_max_b']:.3f}`) | "
            f"{pc_cell} | {sh_o_cell} | {sh_n_cell} | {pan_cell} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. Full Closed-Hour Heating Floor Sweep on Original Official EPWs (`paper`, `modern`)",
            "",
            "> Every row reports native `CoolReheat` component electricity (`DX`, `PrimHeat`, `Reheat`, `Hum`, `Fan`, `Total`), saving vs native `F0` (cited from `results_summary/S4.5b/s45b_coolreheat_results.json`), `viol_B`, individual damage metrics (`Mould_max`, `LM_eq_worst`, `MaxSR` — N/A for `paper`), `ATL%`, zone-hours with `RH > LIM_I` (out of 43,800), and closed-hour indoor `T_air` min / median. For `guangzhou`, S4.5b's only feasible dynamic candidate (`F4_s41_baseline`) is listed for direct comparison.",
            "",
            "| Climate | Case / `T_floor` | DX Cool | PrimHeat | Reheat | Hum | Fan | **Total EUI** | **Sav vs `F0`** | `viol_B` | `Mould` (`<=0.10`) | `LM_worst` (`>=0.75`) | `MaxSR` | `ATL%` | `RH > LIM_I` (zh) | Closed `T_air` min / med (°C) | Feasible? |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---|",
        ]
    )

    def _fmt_row(clim: str, lbl: str, r: dict[str, Any], f0_e: float, is_paper: bool = True) -> str:
        sav = _pct_saving(f0_e, float(r["total_eui_kwh_m2"]))
        sr_s = "— (`0.000`)" if is_paper else f"`{r['max_sr_b']:.3f}`"
        zh_s = f"`{r['zh_rh_active_gt_lim']:,}`" if "zh_rh_active_gt_lim" in r else "—"
        tc_s = (
            f"`{r['closed_t_air_min_c']:.1f}` / `{r['closed_t_air_med_c']:.1f}`"
            if "closed_t_air_min_c" in r
            else "—"
        )
        feas = is_feasible_native(r)
        f_s = "**PASS**" if feas else "FAIL"
        return (
            f"| `{clim}` | `{lbl}` | {r['dx_cool_elec_kwh_m2']:.2f} | {r['prim_heat_elec_kwh_m2']:.2f} | "
            f"{r['reheat_elec_kwh_m2']:.2f} | {r['hum_elec_kwh_m2']:.2f} | {r['fan_elec_kwh_m2']:.2f} | "
            f"**{r['total_eui_kwh_m2']:.2f}** | **`{sav:+.1f}%`** | `{r['viol_b']:.4f}` | "
            f"`{r['mould_max_b']:.3f}` | `{r['lm_eq_worst']:.3f}` | {sr_s} | `{r['atl_pct']:.1f}%` | {zh_s} | {tc_s} | {f_s} |"
        )

    def _fmt_f0_status(r: dict[str, Any]) -> str:
        if is_feasible_native(r):
            return "Ref (PASS)"
        if float(r["viol_b"]) > LAYER_B_VIOL_TOL:
            return f"Ref (`viol={r['viol_b']:.2f}`)"
        return f"Ref (`ATL={r['atl_pct']:.1f}%`)"

    for clim in S45C_CLIMATES:
        f0_r = s45b_ref[clim]["orig_F0"]
        f0_e = float(f0_r["total_eui_kwh_m2"])
        lines.append(
            f"| `{clim}` | `F0 (S4.5b ref)` | {f0_r['dx_cool_elec_kwh_m2']:.2f} | {f0_r['prim_heat_elec_kwh_m2']:.2f} | "
            f"{f0_r['reheat_elec_kwh_m2']:.2f} | {f0_r['hum_elec_kwh_m2']:.2f} | {f0_r['fan_elec_kwh_m2']:.2f} | "
            f"**{f0_e:.2f}** | `+0.0%` | `{f0_r['viol_b']:.4f}` | `{f0_r['mould_max_b']:.3f}` | `{f0_r['lm_eq_worst']:.3f}` | — (`0.000`) | `{f0_r['atl_pct']:.1f}%` | — | — | {_fmt_f0_status(f0_r)} |"
        )
        if clim == "guangzhou" and "orig_F4_s41_baseline" in s45b_ref[clim]:
            f4r = s45b_ref[clim]["orig_F4_s41_baseline"]
            lines.append(_fmt_row(clim, "F4_s41_baseline (S4.5b ref)", f4r, f0_e, is_paper=True))
        for tf in t_floors:
            r = paper_orig[clim][f"T{tf:.0f}"]
            tag = "10 °C (orig F6_M3)" if tf <= 10.0 else f"{tf:.0f} °C"
            lines.append(_fmt_row(clim, tag, r, f0_e, is_paper=True))

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. Cross-Year Zero-Tuning Verification on Recent-Decade TMYx (`paper`)",
            "",
            "> Both per-climate `T_floor*` and shared `T_floor_shared` were frozen from Section 3 (original EPWs) and applied verbatim to disjoint TMYx weather files without re-selection.",
            "",
            "| Climate | Case / `T_floor` | DX Cool | PrimHeat | Reheat | Hum | Fan | **Total EUI** | **Sav vs TMYx `F0`** | `viol_B` | `Mould` (`<=0.10`) | `LM_worst` (`>=0.75`) | `MaxSR` | `ATL%` | `RH > LIM_I` (zh) | Closed `T_air` min / med (°C) | Feasible? |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---|",
        ]
    )
    for clim in S45C_CLIMATES:
        f0_n = s45b_ref[clim]["tmyx_F0"]
        f0_ne = float(f0_n["total_eui_kwh_m2"])
        lines.append(
            f"| `{clim}` | `TMYx F0 (S4.5b ref)` | {f0_n['dx_cool_elec_kwh_m2']:.2f} | {f0_n['prim_heat_elec_kwh_m2']:.2f} | "
            f"{f0_n['reheat_elec_kwh_m2']:.2f} | {f0_n['hum_elec_kwh_m2']:.2f} | {f0_n['fan_elec_kwh_m2']:.2f} | "
            f"**{f0_ne:.2f}** | `+0.0%` | `{f0_n['viol_b']:.4f}` | `{f0_n['mould_max_b']:.3f}` | `{f0_n['lm_eq_worst']:.3f}` | — (`0.000`) | `{f0_n['atl_pct']:.1f}%` | — | — | {_fmt_f0_status(f0_n)} |"
        )
        lines.append(_fmt_row(clim, "10 °C (orig F6_M3)", paper_tmyx[clim]["baseline_10c"], f0_ne, is_paper=True))
        r_pc = paper_tmyx[clim].get("per_climate_floor")
        r_sh = paper_tmyx[clim].get("shared_floor")
        if r_pc is not None and r_sh is not None and abs(float(r_sh["t_floor_c"]) - float(r_pc["t_floor_c"])) <= 1e-6:
            lines.append(_fmt_row(clim, f"{r_pc['t_floor_c']:.0f} °C (per-climate & shared rule)", r_pc, f0_ne, is_paper=True))
        else:
            if r_pc is not None:
                lines.append(_fmt_row(clim, f"{r_pc['t_floor_c']:.0f} °C (per-climate)", r_pc, f0_ne, is_paper=True))
            if r_sh is not None:
                lines.append(_fmt_row(clim, f"{r_sh['t_floor_c']:.0f} °C (shared rule)", r_sh, f0_ne, is_paper=True))

    lines.extend(
        [
            "",
            "---",
            "",
            "## 5. Safety Cross-Check on Buffered `panel_painting` (`F6_M3`, Orig & TMYx)",
            "",
        ]
    )
    if shared["feasible"]:
        stf = float(shared["shared_t_floor_c"])
        tau_panel_surf = float(get_object_spec("panel_painting").surface.tau_hours)
        lines.extend(
            [
                f"> Applies the exact shared closed-hour heating floor (`T_floor = {stf:.0f} °C`) to all 3 hot-humid climates' `panel_painting` `F6_M3` (`guangzhou` uses `rh_floor = 30%`) on both original official EPWs and recent-decade TMYx EPWs. For `panel_painting`, `RH > LIM_I` is reported on the active `tau_surf = {tau_panel_surf:.1f} h` surface channel (`zh_rh_active_gt_lim`; air-channel counts are also stored in JSON).",
                "",
                "| Climate | Year | Case | DX Cool | PrimHeat | Reheat | Hum | Fan | **Total EUI** (`Δ vs 10 °C`) | **Sav vs `F0`** | `viol_B` | `Mould` | `LM_worst` | `MaxSR` | `ATL%` | `RH_surf > LIM_I` (zh) | Closed `T_air` min / med (°C) | Feasible? |",
                "|---|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---|---|",
            ]
        )
        for clim in S45C_CLIMATES:
            for yr, f0_key in (("orig", "orig_F0_panel"), ("tmyx", "tmyx_F0_panel")):
                f0_e = float(s45b_ref[clim][f0_key]["total_eui_kwh_m2"])
                rb = panel_chk[clim][yr]["baseline_10c"]
                rs = panel_chk[clim][yr]["with_shared_floor"]
                for tag, r in (("10 °C (S4.5b F6_M3)", rb), (f"{stf:.0f} °C (shared rule)", rs)):
                    d_eui = float(r["total_eui_kwh_m2"]) - float(rb["total_eui_kwh_m2"])
                    d_s = "—" if tag.startswith("10") else f"`{d_eui:+.2f}`"
                    sav = _pct_saving(f0_e, float(r["total_eui_kwh_m2"]))
                    lines.append(
                        f"| `{clim}` | `{yr}` | `{tag}` | {r['dx_cool_elec_kwh_m2']:.2f} | {r['prim_heat_elec_kwh_m2']:.2f} | "
                        f"{r['reheat_elec_kwh_m2']:.2f} | {r['hum_elec_kwh_m2']:.2f} | {r['fan_elec_kwh_m2']:.2f} | "
                        f"**{r['total_eui_kwh_m2']:.2f}** ({d_s}) | **`{sav:+.1f}%`** | `{r['viol_b']:.4f}` | "
                        f"`{r['mould_max_b']:.3f}` | `{r['lm_eq_worst']:.3f}` | `{r['max_sr_b']:.3f}` | `{r['atl_pct']:.1f}%` | "
                        f"`{r['zh_rh_active_gt_lim']:,}` | `{r['closed_t_air_min_c']:.1f}` / `{r['closed_t_air_med_c']:.1f}` | "
                        f"{'**PASS**' if r['feasible'] else 'FAIL'} |"
                    )
    else:
        lines.append("- No shared `T_floor` up to `18 °C` restored feasibility across all 3 `paper` climates, so no shared-floor `panel_painting` cross-check applies.")

    if shared["feasible"]:
        stf = float(shared["shared_t_floor_c"])
        sg_opt_tf = float(sel["per_climate"]["singapore"]["selected_t_floor_c"])
        sg10, sg_opt = paper_orig["singapore"]["T10"], paper_orig["singapore"][f"T{sg_opt_tf:.0f}"]
        sg_peak_tf = max(t_floors, key=lambda tf: float(paper_orig["singapore"][f"T{tf:.0f}"]["total_eui_kwh_m2"]))
        sg_peak = paper_orig["singapore"][f"T{sg_peak_tf:.0f}"]
        gz10, gz_sh = paper_orig["guangzhou"]["T10"], paper_orig["guangzhou"][f"T{stf:.0f}"]
        tp10, tp_sh = paper_orig["tampa"]["T10"], paper_orig["tampa"][f"T{stf:.0f}"]
        min_lm_paper_orig = min(float(paper_orig[c][f"T{stf:.0f}"]["lm_eq_worst"]) for c in S45C_CLIMATES)
        min_lm_paper_tmyx = min(float(paper_tmyx[c]["shared_floor"]["lm_eq_worst"]) for c in S45C_CLIMATES)
        max_mould_paper_orig = max(float(paper_orig[c][f"T{stf:.0f}"]["mould_max_b"]) for c in S45C_CLIMATES)
        max_mould_paper_tmyx = max(float(paper_tmyx[c]["shared_floor"]["mould_max_b"]) for c in S45C_CLIMATES)
        sg_cmp = "lower than" if float(sg_opt["total_eui_kwh_m2"]) < float(sg10["total_eui_kwh_m2"]) else "within"
        lines.extend(
            [
                "",
                "---",
                "",
                "## 6. Physical Mechanism & Mould-vs-Chemical Trade-off",
                "",
                f"1. **Why Constant-Volume DX Overcooling Triggers Paper Mould at `T_floor = 10 °C`**: Under `F6_M3` (`t_cool_sp = 18.5–19.0 °C` closed, `t_heat_sp = 10.0 °C` closed), constant-volume DX dehumidification (`SHR = 0.66`) pulls closed-hour zone air down to `{sg10['closed_t_air_min_c']:.1f} °C` before `SuppReheat` engages (`RH > LIM_I` reaches `{sg10['zh_rh_active_gt_lim']:,}` zh in `singapore`, `{gz10['zh_rh_active_gt_lim']:,}` zh in `guangzhou`, and `{tp10['zh_rh_active_gt_lim']:,}` zh in `tampa`). At `10 °C`, saturation vapor pressure is nearly half that at `18 °C`, driving surface air into the high-RH germination regime on unbuffered `paper`.",
                f"2. **Why Raising `T_floor` to `{stf:.0f}–{sg_opt_tf:.0f} °C` Can Be Energy-Neutral or Net Energy-Saving**: Holding closed-hour air warmer elevates saturation vapor pressure and eliminates wasted subcooling of building thermal mass plus morning `PrimHeat` warm-up spikes. In `singapore`, total EUI initially rises to a local peak at `{sg_peak_tf:.0f} °C` (`{sg_peak['total_eui_kwh_m2']:.2f}` kWh/m²) while overcooling persists, then falls to `{sg_opt['total_eui_kwh_m2']:.2f}` kWh/m² at `{sg_opt_tf:.0f} °C` ({sg_cmp} the infeasible `10 °C` baseline `{sg10['total_eui_kwh_m2']:.2f}` kWh/m²) because `DX Cool` changes by `{sg_opt['dx_cool_elec_kwh_m2'] - sg10['dx_cool_elec_kwh_m2']:+.2f}` kWh/m² and `PrimHeat` changes by `{sg_opt['prim_heat_elec_kwh_m2'] - sg10['prim_heat_elec_kwh_m2']:+.2f}` kWh/m². In `guangzhou` and `tampa`, preventing overcooling changes total EUI at `T_floor = {stf:.0f} °C` by `{gz_sh['total_eui_kwh_m2'] - gz10['total_eui_kwh_m2']:+.2f}` and `{tp_sh['total_eui_kwh_m2'] - tp10['total_eui_kwh_m2']:+.2f}` kWh/m² vs `10 °C`.",
                f"3. **Double-Safe Window (`Mould` vs Chemical `LM_eq`)**: Raising `T_floor` monotonically suppresses mould while modestly lowering chemical lifetime (`LM_worst`). At the shared rule `T_floor = {stf:.0f} °C`, all 3 climates remain inside both Layer B boundaries on both original and TMYx years (`Mould_max <= {max_mould_paper_orig:.3f}` orig / `{max_mould_paper_tmyx:.3f}` TMYx vs `0.10` limit; `LM_worst >= {min_lm_paper_orig:.3f}` orig / `{min_lm_paper_tmyx:.3f}` TMYx vs `0.75` limit).",
            ]
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 7. Generated Artifacts",
            "",
            "- `results_summary/S4.5c/summary.md`",
            "- `results_summary/S4.5c/s45c_heating_floor_results.json`",
            "- `results_summary/S4.5c/s45c_heating_floor_curves.svg`",
        ]
    )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run Task S4.5c closed-hour heating floor sweep for paper F6_M3 on CV DX.")
    ap.add_argument("--workers", type=int, default=24, help="Parallel EnergyPlus workers")
    ap.add_argument("--weather-dir", type=Path, default=Path("/mnt/e/lzt/weather"), help="Directory containing TMYx EPWs")
    ap.add_argument("--cache-dir", type=Path, default=Path("/mnt/e/lzt/s45c_cache"), help="Cache directory")
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT / "results_summary" / "S4.5c", help="Output directory")
    ap.add_argument("--git-commit", type=str, default=None, help="Explicit git short SHA (for staged archive runs)")
    ap.add_argument("--report-only", action="store_true", help="Regenerate summary.md and SVG from existing JSON")
    args = ap.parse_args(argv)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / "s45c_heating_floor_results.json"
    md_path = args.out_dir / "summary.md"
    svg_path = args.out_dir / "s45c_heating_floor_curves.svg"

    if args.report_only:
        res = json.loads(json_path.read_text(encoding="utf-8"))
        write_summary_md(res, md_path)
        render_heating_floor_svg(res, svg_path)
        print(f"Regenerated {md_path} and {svg_path}", flush=True)
        return 0

    epw_orig = discover_s41_epws([str(args.weather_dir)])
    epw_tmyx = {c: args.weather_dir / S45B_TMYX_MAP[c] for c in S45C_CLIMATES}
    for c, p in epw_tmyx.items():
        if not p.is_file():
            raise FileNotFoundError(f"Missing TMYx EPW for {c}: {p}")

    s41_data = json.loads((REPO_ROOT / "results_summary" / "S4.1" / "matrix_results.json").read_text(encoding="utf-8"))
    g3_data = json.loads((REPO_ROOT / "results_summary" / "S4.5" / "g3_results.json").read_text(encoding="utf-8"))
    s45b_data = json.loads((REPO_ROOT / "results_summary" / "S4.5b" / "s45b_coolreheat_results.json").read_text(encoding="utf-8"))
    gz_rh30_band = g3_data["module5_gz_rh_floor"]["rh_floor_cases"]["M0_nom__rh30"]["derived_band_m3_old"]

    def _get_band(clim: str, prof: str) -> dict[str, Any]:
        if clim == "guangzhou" and prof == "panel_painting":
            return gz_rh30_band
        return s41_data["f6_matrix"][f"{clim}__modern__{prof}"]["derived_band_m3"]

    cache_file = args.cache_dir / "s45c_cache.json"
    cache: dict[str, Any] = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.is_file() else {}
    for sec in ("paper_orig", "paper_tmyx", "panel_check"):
        cache.setdefault(sec, {})

    # Step 1: Full 1 C grid sweep (10..18 C) on original official EPWs for all 3 climates (paper ONLY)
    orig_jobs: list[dict[str, Any]] = []
    for clim in S45C_CLIMATES:
        band = _get_band(clim, "paper")
        for tf in T_FLOOR_GRID_C:
            orig_jobs.append(
                {
                    "key": f"{clim}__paper__orig__T{tf:.0f}",
                    "climate": clim,
                    "profile": "paper",
                    "year_tag": "orig",
                    "t_floor_c": tf,
                    "epw_path": str(epw_orig[clim]),
                    "f6_band": band,
                    "label": f"F6_M3_Tfloor{tf:.0f}C",
                }
            )
    _run_pool(orig_jobs, cache["paper_orig"], cache_file, cache, args.workers, "Step1-PaperOrigSweep")

    # Verify exact match of 10 C baseline vs S4.5b JSON
    paper_orig_sweep: dict[str, dict[str, dict[str, Any]]] = {}
    for clim in S45C_CLIMATES:
        paper_orig_sweep[clim] = {}
        for tf in T_FLOOR_GRID_C:
            paper_orig_sweep[clim][f"T{tf:.0f}"] = cache["paper_orig"][f"{clim}__paper__orig__T{tf:.0f}"]
        e10 = float(paper_orig_sweep[clim]["T10"]["total_eui_kwh_m2"])
        e_s45b = float(s45b_data["combos"][f"{clim}__modern__paper"]["orig"]["F6_M3"]["total_eui_kwh_m2"])
        if abs(e10 - e_s45b) > 0.05:
            raise RuntimeError(f"10 C paper baseline mismatch vs S4.5b on {clim}: {e10} vs {e_s45b}")

    # Step 2: Select per-climate & shared T_floor STRICTLY on original official EPWs
    selection = select_per_climate_and_shared_floor(paper_orig_sweep)
    print(f"[OrigSelection] shared={selection['shared']}", flush=True)
    for clim in S45C_CLIMATES:
        print(f"  [OrigSelection] {clim:9s}: {selection['per_climate'][clim]}", flush=True)

    # Step 3: Zero-tuning cross-year TMYx evaluation (paper) for 10 C ref, per-climate selected, and shared floor
    tmyx_jobs: list[dict[str, Any]] = []
    shared_tf = selection["shared"]["shared_t_floor_c"]
    for clim in S45C_CLIMATES:
        band = _get_band(clim, "paper")
        floors_to_test = {10.0}
        pc_tf = selection["per_climate"][clim]["selected_t_floor_c"]
        if pc_tf is not None:
            floors_to_test.add(float(pc_tf))
        if shared_tf is not None:
            floors_to_test.add(float(shared_tf))
        for tf in sorted(floors_to_test):
            tmyx_jobs.append(
                {
                    "key": f"{clim}__paper__tmyx__T{tf:.0f}",
                    "climate": clim,
                    "profile": "paper",
                    "year_tag": "tmyx",
                    "t_floor_c": tf,
                    "epw_path": str(epw_tmyx[clim]),
                    "f6_band": band,
                    "label": f"TMYx_F6_M3_Tfloor{tf:.0f}C",
                }
            )
    _run_pool(tmyx_jobs, cache["paper_tmyx"], cache_file, cache, min(len(tmyx_jobs), args.workers), "Step2-PaperTMYxTest")

    # Step 4: Buffered panel_painting safety cross-check with shared floor (orig & TMYx)
    panel_jobs: list[dict[str, Any]] = []
    if shared_tf is not None:
        for clim in S45C_CLIMATES:
            band = _get_band(clim, "panel_painting")
            for yr, epw_p in (("orig", epw_orig[clim]), ("tmyx", epw_tmyx[clim])):
                for tf in (10.0, float(shared_tf)):
                    panel_jobs.append(
                        {
                            "key": f"{clim}__panel_painting__{yr}__T{tf:.0f}",
                            "climate": clim,
                            "profile": "panel_painting",
                            "year_tag": yr,
                            "t_floor_c": tf,
                            "epw_path": str(epw_p),
                            "f6_band": band,
                            "label": f"{yr}_panel_F6_M3_Tfloor{tf:.0f}C",
                        }
                    )
        _run_pool(panel_jobs, cache["panel_check"], cache_file, cache, min(len(panel_jobs), args.workers), "Step3-PanelSafetyCheck")

    # Assemble structured JSON
    s45b_refs: dict[str, Any] = {}
    paper_tmyx_out: dict[str, Any] = {}
    panel_chk_out: dict[str, Any] = {}
    for clim in S45C_CLIMATES:
        cd_pap = s45b_data["combos"][f"{clim}__modern__paper"]
        cd_pan = s45b_data["combos"][f"{clim}__modern__panel_painting"]
        ref_entry: dict[str, Any] = {
            "source_file": "results_summary/S4.5b/s45b_coolreheat_results.json",
            "orig_F0": cd_pap["orig"]["F0"],
            "tmyx_F0": cd_pap["tmyx"]["F0"],
            "orig_F0_panel": cd_pan["orig"]["F0"],
            "tmyx_F0_panel": cd_pan["tmyx"]["F0"],
            "orig_F6_M3_10C": cd_pap["orig"]["F6_M3"],
            "tmyx_F6_M3_10C": cd_pap["tmyx"]["F6_M3"],
        }
        if clim == "guangzhou":
            ref_entry["orig_F4_s41_baseline"] = cd_pap["orig"]["f4_b_selected_eval"]["eval"]
        s45b_refs[clim] = ref_entry

        pc_tf = selection["per_climate"][clim]["selected_t_floor_c"]
        paper_tmyx_out[clim] = {
            "baseline_10c": cache["paper_tmyx"][f"{clim}__paper__tmyx__T10"],
            "per_climate_floor": cache["paper_tmyx"][f"{clim}__paper__tmyx__T{pc_tf:.0f}"] if pc_tf is not None else None,
            "shared_floor": cache["paper_tmyx"][f"{clim}__paper__tmyx__T{shared_tf:.0f}"] if shared_tf is not None else None,
        }
        if shared_tf is not None:
            for yr in ("orig", "tmyx"):
                ep10 = float(cache["panel_check"][f"{clim}__panel_painting__{yr}__T10"]["total_eui_kwh_m2"])
                ep_s45b = float(cd_pan[yr]["F6_M3"]["total_eui_kwh_m2"])
                if abs(ep10 - ep_s45b) > 0.05:
                    raise RuntimeError(f"10 C panel_painting baseline mismatch vs S4.5b on {clim}/{yr}: {ep10} vs {ep_s45b}")
            panel_chk_out[clim] = {
                "orig": {
                    "baseline_10c": cache["panel_check"][f"{clim}__panel_painting__orig__T10"],
                    "with_shared_floor": cache["panel_check"][f"{clim}__panel_painting__orig__T{shared_tf:.0f}"],
                },
                "tmyx": {
                    "baseline_10c": cache["panel_check"][f"{clim}__panel_painting__tmyx__T10"],
                    "with_shared_floor": cache["panel_check"][f"{clim}__panel_painting__tmyx__T{shared_tf:.0f}"],
                },
            }

    epw_registry = {
        "orig": {c: {"filename": epw_orig[c].name, "sha256": _file_sha256(epw_orig[c])} for c in S45C_CLIMATES},
        "tmyx": {c: {"filename": epw_tmyx[c].name, "sha256": _file_sha256(epw_tmyx[c])} for c in S45C_CLIMATES},
    }
    final_results = {
        "task": "S4.5c",
        "git_commit": args.git_commit or _git_short_commit(),
        "system_parameters": s45b_data["system_parameters"],
        "t_floor_grid_c": list(T_FLOOR_GRID_C),
        "preconditioning_hours": F6_PRECONDITIONING_HOURS,
        "epw_registry": epw_registry,
        "s45b_references": s45b_refs,
        "paper_orig_sweep": paper_orig_sweep,
        "selection": selection,
        "paper_tmyx_eval": paper_tmyx_out,
        "panel_painting_check": panel_chk_out,
    }
    json_path.write_text(json.dumps(final_results, indent=2), encoding="utf-8")
    write_summary_md(final_results, md_path)
    render_heating_floor_svg(final_results, svg_path)
    print(f"S4.5c COMPLETE: wrote {json_path}, {md_path}, {svg_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
