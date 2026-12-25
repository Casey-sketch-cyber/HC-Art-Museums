#!/usr/bin/env python3
"""Task S4.7: Static Baseline Audit across Hot-Humid Climates, Tiers, and Cross-Year TMYx.

Implements ``docs/TASKS.md`` S4.7 (added by PR #31 review, ``docs/code_reviews/PR31_S5.3.md`` Item 1):
  * Scope:
      - 18 original-year combinations: ``singapore, guangzhou, tampa`` x ``historic, retrofitted, modern``
        x ``panel_painting, paper``.
      - 4 new-year TMYx combinations (G2 cross-year test): ``tampa, guangzhou`` x ``modern``
        x ``panel_painting, paper``.
  * Protocol:
      1. Candidate pool per group:
         - Same climate & tier existing organic F6 bands from S4.1 (``panel_painting``, ``paper``,
           ``wooden_sculpture``, ``wooden_furniture`` [M3 if available else A], ``mixed_organic``).
         - S4.4 Module 4 ``ach_0.22_mod`` F6 bands for ``guangzhou/modern`` and ``tampa/modern``
           (reproduced deterministically and verified against ``results_summary/S4.4/sensitivity_results.json``).
         - For ``guangzhou/modern/panel_painting`` (orig & TMYx): S4.5 ``rh_floor=30%`` (``M0_nom__rh30``)
           and ``rh_floor=35%`` (``M0_nom__rh35``) bands; candidates enforce ``rh_lo_percent >= 30.0%``
           (matching S4.5 Module 3b F4/F5a).
         - For comparisons whose controllers have no 30% floor (``guangzhou/historic/panel_painting``,
           ``guangzhou/retrofitted/panel_painting``, and S4.3 ``guangzhou/modern/panel_painting``),
           candidates use the 15% outer RH floor (PR #32 review Item 1).
         - For the 4 new-year TMYx groups: also S4.2b new-year ``F6_M3`` bands and the original-year
           S4.7 winning band.
      2. Verbatim Layer B (EnergyPlus 23.2, ``align_people_latent=True``) evaluation of every candidate:
         both reheat-inclusive (``eui_b_kwh_m2``) and no-reheat (``eui_b_no_reheat_kwh_m2``) EUI,
         plus feasibility under the TARGET profile's exact damage metrics and opening-hour ATL.
      3. Supplementary search per group starting from the lowest-EUI feasible Layer B candidate:
         (a) direct Layer A seasonal coordinate + shift + coupled ``(T_hi, RH_hi)`` ridge sweep
             strictly starting from the Step-2 winner (fine grid ``0.5 C / 1% RH``) + Layer B M3;
         (b) full global ``optimize_f6_object_band`` (fine grid ``0.5 C / 1% RH``, seeded with all
             feasible Step-2 bands) + Layer B M3.
      4. Pre-specified baseline selection rule:
         among candidates with ``viol_b <= 1e-3`` and ``atl_pct == 100%``, reheat-inclusive
         comparisons select minimum **reheat-inclusive** Layer B EUI (``eui_b_kwh_m2``), while
         no-reheat comparisons (S4.3's 4 cases and G2's no-reheat reference) select minimum
         **no-reheat** Layer B EUI (``eui_b_no_reheat_kwh_m2``) over the identical candidate
         pool, feasibility rule, and RH floor (PR #32 Round-2 review Item 1).
      5. Recompute downstream metrics WITHOUT re-optimizing F4 or retraining F5a:
         - ``F4_A_replay`` and ``F4_B_selected`` savings & ``>= 5%`` counts across all 18 + 4 groups.
         - Gate G2 capture ratios (original-year 6 cases & new-year 4 cases; both ``F4_A_replay`` and
           ``F4_B_selected`` denominators; relaxed & strict selectors; F5b comparison).
         - S4.3 load flexibility metrics for ``guangzhou/modern/paper`` (and all 3 other S4.3 cases)
           under the exact S4.3 no-reheat EnergyPlus protocol.

Outputs:
  * ``results_summary/S4.7/s47_static_baseline_audit.json``
  * ``results_summary/S4.7/summary.md``
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import copy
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

from scripts.v2.run_f4_foresight import _reconstruct_f6_trajectory  # noqa: E402
from scripts.v2.run_f5_controllers import S42_ALL_CASES, S42_TRAIN_SEEDS, capture_ratio, mean_ci95  # noqa: E402
from scripts.v2.run_g1_eplus_verify import _pct_saving, evaluate_eplus_trajectory_metrics  # noqa: E402
from scripts.v2.run_load_flexibility import _build_city_signals, _eplus_hourly_elec  # noqa: E402
from scripts.v2.run_matrix import (  # noqa: E402
    HOT_HUMID_CLIMATES,
    TIERS,
    _refine_f6_m3_on_layer_b,
    _run_eplus_safe,
    _traj_to_hmap,
    discover_s41_epws,
)
from scripts.v2.run_s42b_cross_year import S42B_CASES, discover_s42b_epws  # noqa: E402
from src.museum_v2.controllers import (  # noqa: E402
    build_calibrated_rom_config,
    check_object_damage_violation,
    evaluate_flexibility_metrics,
    kramer_adaptive_temperature_limits,
    make_damage_thresholds,
    make_s35_tiered_thresholds,
    opening_hours_mask,
    optimize_f6_object_band,
    prepare_climate_forcing,
)
from src.museum_v2.controllers.best_static import (  # noqa: E402
    SEASON_NAMES,
    _season_indices,
    _smooth_circular_time_axis,
)
from src.museum_v2.controllers.object_band import (  # noqa: E402
    F6_OUTER_RH_MAX_PERCENT,
    F6_OUTER_RH_MIN_PERCENT,
    F6_OUTER_T_MAX_C,
    F6_OUTER_T_MIN_C,
    _apply_atl_comfort_to_band,
    _coord_and_shift_pairs,
    _eval_band_candidates,
    _score_candidate,
)
from src.museum_v2.eplus import build_museum_epjson  # noqa: E402
from src.museum_v2.rom import MuseumROM, load_building_tier  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

S47_PROFILES: tuple[str, ...] = ("panel_painting", "paper")
ORGANIC_CANDIDATE_PROFILES: tuple[str, ...] = (
    "panel_painting",
    "paper",
    "wooden_sculpture",
    "wooden_furniture",
    "mixed_organic",
)
LAYER_B_VIOL_TOL: float = 1e-3
ATL_REQUIRED_MIN_PCT: float = 100.0 - 1e-6
GZ_PANEL_RH_FLOOR_PCT: float = 30.0
S43_CASES: tuple[tuple[str, str], ...] = (
    ("tampa", "panel_painting"),
    ("tampa", "paper"),
    ("guangzhou", "panel_painting"),
    ("guangzhou", "paper"),
)


def _git_short_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return "unknown"


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def required_rh_floor_percent(climate: str, tier: str, profile: str) -> float:
    """Return mandatory RH lower bound for S4.7 candidates.

    Only ``guangzhou/modern/panel_painting`` (original & TMYx) enforces ``30%`` to match S4.5
    Module 3b's retrained F4/F5a stack; all other combinations (including ``guangzhou``
    ``historic``/``retrofitted`` ``panel_painting`` whose F4 has no 30% floor) use ``15%``.
    """
    if climate == "guangzhou" and tier == "modern" and profile == "panel_painting":
        return GZ_PANEL_RH_FLOOR_PCT
    return F6_OUTER_RH_MIN_PERCENT


def fmt_signed_delta(val: float, decimals: int = 2) -> str:
    """Format signed delta while suppressing negative zero (e.g., ``-0.00`` -> ``0.00``)."""
    threshold = 0.5 * (10.0 ** (-decimals))
    if abs(float(val)) < threshold:
        return f"{0.0:.{decimals}f}"
    return f"{float(val):+.{decimals}f}"


def apply_rh_floor_to_band(band: dict[str, Any], rh_floor_percent: float) -> dict[str, Any]:
    """Return a deep-copied 4-season band enforcing ``rh_lo >= rh_floor_percent`` and ``rh_hi >= rh_lo``."""
    out = copy.deepcopy(band)
    floor_val = float(rh_floor_percent)
    for sname in SEASON_NAMES:
        sd = out[sname]
        new_lo = max(float(sd["rh_lo_percent"]), floor_val)
        new_hi = max(float(sd["rh_hi_percent"]), new_lo)
        sd["rh_lo_percent"] = round(new_lo, 4)
        sd["rh_hi_percent"] = round(new_hi, 4)
    return out


def validate_band_rh_floor(band: dict[str, Any], min_rh_floor_percent: float) -> bool:
    """Return True iff every season in ``band`` satisfies ``rh_lo >= min_rh_floor_percent`` and ``rh_hi >= rh_lo``."""
    for sname in SEASON_NAMES:
        sd = band[sname]
        rlo = float(sd["rh_lo_percent"])
        rhi = float(sd["rh_hi_percent"])
        if rlo < float(min_rh_floor_percent) - 1e-9 or rhi < rlo - 1e-9:
            return False
    return True


def canonical_band_key(band: dict[str, Any]) -> str:
    """Deterministic compact key identifying a 4-season band to 4 decimal places."""
    parts = []
    for sname in SEASON_NAMES:
        sd = band[sname]
        parts.append(
            f"{sname}:{float(sd['t_lo_c']):.4f},{float(sd['t_hi_c']):.4f},"
            f"{float(sd['rh_lo_percent']):.4f},{float(sd['rh_hi_percent']):.4f}"
        )
    return "|".join(parts)


def is_candidate_feasible(
    cand: dict[str, Any],
    *,
    viol_tol: float = LAYER_B_VIOL_TOL,
    atl_min_pct: float = ATL_REQUIRED_MIN_PCT,
) -> bool:
    """Return True iff candidate satisfies ``viol_b <= viol_tol`` and ``atl_pct >= atl_min_pct``."""
    return float(cand["viol_b"]) <= float(viol_tol) and float(cand["atl_pct"]) >= float(atl_min_pct)


def select_best_static_baseline(
    candidates: list[dict[str, Any]],
    *,
    viol_tol: float = LAYER_B_VIOL_TOL,
    atl_min_pct: float = ATL_REQUIRED_MIN_PCT,
    prefer_candidate_id: str | None = None,
    eui_key: str = "eui_b_kwh_m2",
) -> dict[str, Any]:
    """Pre-specified S4.7 baseline selection rule.

    Among strictly feasible candidates (``viol_b <= viol_tol`` and ``atl_pct == 100%``),
    select the candidate with the lowest Layer B EUI under ``eui_key``:
      - ``"eui_b_kwh_m2"`` (default): reheat-inclusive primary comparisons.
      - ``"eui_b_no_reheat_kwh_m2"``: no-reheat comparisons (S4.3 and G2 no-reheat reference).
    Exact ties within ``1e-6 kWh/m^2`` prefer ``prefer_candidate_id`` (if given) so unchanged
    baselines retain their original identifier instead of switching to identical-band aliases;
    remaining ties break deterministically on ``(viol_b, secondary_eui, candidate_id)``.
    """
    if eui_key not in ("eui_b_kwh_m2", "eui_b_no_reheat_kwh_m2"):
        raise ValueError(f"Unsupported eui_key={eui_key!r}; expected 'eui_b_kwh_m2' or 'eui_b_no_reheat_kwh_m2'.")
    secondary_key = "eui_b_no_reheat_kwh_m2" if eui_key == "eui_b_kwh_m2" else "eui_b_kwh_m2"
    feasible = [c for c in candidates if is_candidate_feasible(c, viol_tol=viol_tol, atl_min_pct=atl_min_pct)]
    if not feasible:
        raise ValueError(
            f"No feasible static baseline candidate satisfies viol_b <= {viol_tol} and atl_pct >= {atl_min_pct}."
        )
    return min(
        feasible,
        key=lambda c: (
            round(float(c[eui_key]), 6),
            0 if (prefer_candidate_id is not None and str(c.get("candidate_id", "")) == prefer_candidate_id) else 1,
            round(float(c["viol_b"]), 9),
            round(float(c.get(secondary_key, float("inf"))), 6),
            str(c.get("candidate_id", "")),
        ),
    )


def recompute_group_f4_metrics(
    *,
    e6_old_rh: float,
    e6_old_nr: float,
    e6_new_rh: float,
    e6_new_nr: float,
    e4_a_rh: float,
    e4_a_nr: float,
    e4_sel_rh: float,
    e4_sel_nr: float,
) -> dict[str, float]:
    """Recompute F4_A_replay and F4_B_selected percentage savings vs old and new static baselines."""
    f4_a_old = _pct_saving(e6_old_rh, e4_a_rh)
    f4_a_new = _pct_saving(e6_new_rh, e4_a_rh)
    f4_sel_old = _pct_saving(e6_old_rh, e4_sel_rh)
    f4_sel_new = _pct_saving(e6_new_rh, e4_sel_rh)
    f4_a_nr_old = _pct_saving(e6_old_nr, e4_a_nr)
    f4_a_nr_new = _pct_saving(e6_new_nr, e4_a_nr)
    f4_sel_nr_old = _pct_saving(e6_old_nr, e4_sel_nr)
    f4_sel_nr_new = _pct_saving(e6_new_nr, e4_sel_nr)
    return {
        "f4_a_replay_vs_old_pct": round(f4_a_old, 4),
        "f4_a_replay_vs_new_pct": round(f4_a_new, 4),
        "f4_a_replay_delta_pp": round(f4_a_new - f4_a_old, 4),
        "f4_b_selected_vs_old_pct": round(f4_sel_old, 4),
        "f4_b_selected_vs_new_pct": round(f4_sel_new, 4),
        "f4_b_selected_delta_pp": round(f4_sel_new - f4_sel_old, 4),
        "f4_a_replay_no_reheat_vs_old_pct": round(f4_a_nr_old, 4),
        "f4_a_replay_no_reheat_vs_new_pct": round(f4_a_nr_new, 4),
        "f4_b_selected_no_reheat_vs_old_pct": round(f4_sel_nr_old, 4),
        "f4_b_selected_no_reheat_vs_new_pct": round(f4_sel_nr_new, 4),
    }


def _band_to_array(band: dict[str, Any]) -> np.ndarray:
    arr = np.zeros((4, 4), dtype=np.float64)
    for si, sname in enumerate(SEASON_NAMES):
        sd = band[sname]
        arr[si, 0] = float(sd["t_lo_c"])
        arr[si, 1] = float(sd["t_hi_c"])
        arr[si, 2] = float(sd["rh_lo_percent"])
        arr[si, 3] = float(sd["rh_hi_percent"])
    return arr


def _array_to_band(arr: np.ndarray) -> dict[str, Any]:
    return {
        SEASON_NAMES[si]: {
            "t_lo_c": round(float(arr[si, 0]), 4),
            "t_hi_c": round(float(arr[si, 1]), 4),
            "rh_lo_percent": round(float(arr[si, 2]), 4),
            "rh_hi_percent": round(float(arr[si, 3]), 4),
        }
        for si in range(4)
    }


def run_layer_a_seasonal_coord_from_start(
    rom: MuseumROM,
    forcing: dict[str, Any],
    start_band: dict[str, Any],
    *,
    object_profile: str,
    rh_outer_min_percent: float = F6_OUTER_RH_MIN_PERCENT,
    t_coarse_step_c: float = 2.0,
    rh_coarse_step_percent: float = 5.0,
    t_fine_step_c: float = 0.5,
    rh_fine_step_percent: float = 1.0,
    transition_days: float = 3.0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run seasonal Layer A coordinate + shift + coupled (T_hi, RH_hi) ridge search strictly from ``start_band``."""
    thr = make_damage_thresholds("nominal")
    t_out = np.asarray(forcing["t_out_c"], dtype=np.float64)
    n_hours = int(t_out.shape[0])
    n_zones = rom.n_zones
    t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out)
    open_mask_1d = opening_hours_mask(
        n_hours, start_day_of_week=forcing.get("start_day_of_week", "Tuesday"), preconditioning_hours=1
    )
    s_idx_h = _season_indices(n_hours)
    active_seasons = [s for s in range(4) if np.any(s_idx_h == s)]
    trans_hours = max(1, min(int(round(transition_days * 24.0)), n_hours // 12)) if transition_days > 0.0 else 0
    extra_rh = (round(thr.bronze_rh_crit_percent, 4), round(thr.bronze_rh_crit_percent - 1.0, 4))

    clamped = apply_rh_floor_to_band(start_band, rh_outer_min_percent)
    seas_bands = _band_to_array(clamped)
    n_evals = 0

    def _build_batch(sb_batch: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        b = sb_batch.shape[0]
        tl = np.broadcast_to(sb_batch[:, s_idx_h, 0:1], (b, n_hours, n_zones)).copy()
        th = np.broadcast_to(sb_batch[:, s_idx_h, 1:2], (b, n_hours, n_zones)).copy()
        rl = np.broadcast_to(sb_batch[:, s_idx_h, 2:3], (b, n_hours, n_zones)).copy()
        rh = np.broadcast_to(sb_batch[:, s_idx_h, 3:4], (b, n_hours, n_zones)).copy()
        if trans_hours > 1:
            tl = _smooth_circular_time_axis(tl, trans_hours)
            th = _smooth_circular_time_axis(th, trans_hours)
            rl = _smooth_circular_time_axis(rl, trans_hours)
            rh = _smooth_circular_time_axis(rh, trans_hours)
        tl, th = _apply_atl_comfort_to_band(tl, th, t_lo_atl, t_hi_atl, open_mask_1d)
        return tl, th, rl, rh

    def _width(sb: np.ndarray) -> float:
        return float(np.mean((sb[:, 1] - sb[:, 0]) + 0.5 * (sb[:, 3] - sb[:, 2])))

    def _eval_batch(sb_batch: np.ndarray) -> tuple[int, float, float]:
        nonlocal n_evals
        tl, th, rl, rh = _build_batch(sb_batch)
        elecs, viols, _ = _eval_band_candidates(rom, forcing, tl, th, rl, rh, object_profile, thr)
        n_evals += sb_batch.shape[0]
        best_idx = 0
        bkey = _score_candidate(elecs[0], viols[0], _width(sb_batch[0]))
        for i in range(1, sb_batch.shape[0]):
            k = _score_candidate(elecs[i], viols[i], _width(sb_batch[i]))
            if k < bkey:
                bkey = k
                best_idx = i
        return best_idx, float(elecs[best_idx]), float(viols[best_idx])

    _, best_elec, best_viol = _eval_batch(seas_bands[None, :, :])
    best_key = _score_candidate(best_elec, best_viol, _width(seas_bands))
    init_elec, init_viol = best_elec, best_viol

    # Coarse passes (3 alternating forward/reverse)
    for pass_i in range(3):
        improved = False
        s_order = active_seasons if pass_i % 2 == 0 else list(reversed(active_seasons))
        for s in s_order:
            pt = _coord_and_shift_pairs(
                float(seas_bands[s, 0]),
                float(seas_bands[s, 1]),
                bound_lo=F6_OUTER_T_MIN_C,
                bound_hi=F6_OUTER_T_MAX_C,
                step=t_coarse_step_c,
            )
            sb_b = np.broadcast_to(seas_bands[None, :, :], (len(pt), 4, 4)).copy()
            for i, (a, b) in enumerate(pt):
                sb_b[i, s, 0] = a
                sb_b[i, s, 1] = b
            idx_s, e_s, v_s = _eval_batch(sb_b)
            ks = _score_candidate(e_s, v_s, _width(sb_b[idx_s]))
            if ks < best_key:
                best_key, best_elec, best_viol = ks, e_s, v_s
                seas_bands = sb_b[idx_s].copy()
                improved = True

            pr = _coord_and_shift_pairs(
                float(seas_bands[s, 2]),
                float(seas_bands[s, 3]),
                bound_lo=rh_outer_min_percent,
                bound_hi=F6_OUTER_RH_MAX_PERCENT,
                step=rh_coarse_step_percent,
                extra=extra_rh,
            )
            sb_r = np.broadcast_to(seas_bands[None, :, :], (len(pr), 4, 4)).copy()
            for i, (a, b) in enumerate(pr):
                sb_r[i, s, 2] = a
                sb_r[i, s, 3] = b
            idx_r, e_r, v_r = _eval_batch(sb_r)
            kr = _score_candidate(e_r, v_r, _width(sb_r[idx_r]))
            if kr < best_key:
                best_key, best_elec, best_viol = kr, e_r, v_r
                seas_bands = sb_r[idx_r].copy()
                improved = True

            tr_moves: list[tuple[float, float]] = [(float(seas_bands[s, 1]), float(seas_bands[s, 3]))]
            for dt in (-4.0, -2.0, -1.0, 1.0, 2.0, 4.0):
                for slope in (2.5, 4.0):
                    nth = round(float(np.clip(seas_bands[s, 1] + dt, seas_bands[s, 0], F6_OUTER_T_MAX_C)), 4)
                    nrh = round(float(np.clip(seas_bands[s, 3] - slope * dt, seas_bands[s, 2], F6_OUTER_RH_MAX_PERCENT)), 4)
                    tr_moves.append((nth, nrh))
            tr_moves = list(dict.fromkeys(tr_moves))
            sb_tr = np.broadcast_to(seas_bands[None, :, :], (len(tr_moves), 4, 4)).copy()
            for i, (nth, nrh) in enumerate(tr_moves):
                sb_tr[i, s, 1] = nth
                sb_tr[i, s, 3] = nrh
            idx_tr, e_tr, v_tr = _eval_batch(sb_tr)
            ktr = _score_candidate(e_tr, v_tr, _width(sb_tr[idx_tr]))
            if ktr < best_key:
                best_key, best_elec, best_viol = ktr, e_tr, v_tr
                seas_bands = sb_tr[idx_tr].copy()
                improved = True
        if not improved:
            break

    # Fine passes (2 alternating forward/reverse)
    for fine_pass in range(2):
        fine_improved = False
        s_order_f = active_seasons if fine_pass % 2 == 0 else list(reversed(active_seasons))
        for s in s_order_f:
            pt_f = _coord_and_shift_pairs(
                float(seas_bands[s, 0]),
                float(seas_bands[s, 1]),
                bound_lo=F6_OUTER_T_MIN_C,
                bound_hi=F6_OUTER_T_MAX_C,
                step=t_fine_step_c,
                radius=t_coarse_step_c,
            )
            sb_tf = np.broadcast_to(seas_bands[None, :, :], (len(pt_f), 4, 4)).copy()
            for i, (a, b) in enumerate(pt_f):
                sb_tf[i, s, 0] = a
                sb_tf[i, s, 1] = b
            idx_tf, e_tf, v_tf = _eval_batch(sb_tf)
            ktf = _score_candidate(e_tf, v_tf, _width(sb_tf[idx_tf]))
            if ktf < best_key:
                best_key, best_elec, best_viol = ktf, e_tf, v_tf
                seas_bands = sb_tf[idx_tf].copy()
                fine_improved = True

            pr_f = _coord_and_shift_pairs(
                float(seas_bands[s, 2]),
                float(seas_bands[s, 3]),
                bound_lo=rh_outer_min_percent,
                bound_hi=F6_OUTER_RH_MAX_PERCENT,
                step=rh_fine_step_percent,
                radius=rh_coarse_step_percent,
                extra=extra_rh,
            )
            sb_rf = np.broadcast_to(seas_bands[None, :, :], (len(pr_f), 4, 4)).copy()
            for i, (a, b) in enumerate(pr_f):
                sb_rf[i, s, 2] = a
                sb_rf[i, s, 3] = b
            idx_rf, e_rf, v_rf = _eval_batch(sb_rf)
            krf = _score_candidate(e_rf, v_rf, _width(sb_rf[idx_rf]))
            if krf < best_key:
                best_key, best_elec, best_viol = krf, e_rf, v_rf
                seas_bands = sb_rf[idx_rf].copy()
                fine_improved = True

            tr_f: list[tuple[float, float]] = [(float(seas_bands[s, 1]), float(seas_bands[s, 3]))]
            for dt in (-2.0, -1.0, -0.5, 0.5, 1.0, 2.0):
                for slope in (2.0, 3.5):
                    nth = round(float(np.clip(seas_bands[s, 1] + dt, seas_bands[s, 0], F6_OUTER_T_MAX_C)), 4)
                    nrh = round(float(np.clip(seas_bands[s, 3] - slope * dt, seas_bands[s, 2], F6_OUTER_RH_MAX_PERCENT)), 4)
                    tr_f.append((nth, nrh))
            tr_f = list(dict.fromkeys(tr_f))
            sb_trf = np.broadcast_to(seas_bands[None, :, :], (len(tr_f), 4, 4)).copy()
            for i, (nth, nrh) in enumerate(tr_f):
                sb_trf[i, s, 1] = nth
                sb_trf[i, s, 3] = nrh
            idx_trf, e_trf, v_trf = _eval_batch(sb_trf)
            ktrf = _score_candidate(e_trf, v_trf, _width(sb_trf[idx_trf]))
            if ktrf < best_key:
                best_key, best_elec, best_viol = ktrf, e_trf, v_trf
                seas_bands = sb_trf[idx_trf].copy()
                fine_improved = True
        if not fine_improved:
            break

    area = float(sum(z.floor_area_m2 for z in rom.config.zones))
    out_band = _array_to_band(seas_bands)
    assert validate_band_rh_floor(out_band, rh_outer_min_percent)
    meta = {
        "init_eui_a_kwh_m2": round(init_elec / area, 4),
        "init_viol_a": round(init_viol, 6),
        "best_eui_a_kwh_m2": round(best_elec / area, 4),
        "best_viol_a": round(best_viol, 6),
        "n_rom_evaluations": int(n_evals),
    }
    return out_band, meta


# ---------------------------------------------------------------------------
# Parallel Workers
# ---------------------------------------------------------------------------
def _compact_profile_metrics(ev_b: dict[str, Any], t_air_b: np.ndarray, rh_air_b: np.ndarray, profile: str) -> dict[str, Any]:
    thr_nom = make_damage_thresholds("nominal")
    v_arr, _ = check_object_damage_violation(t_air_b[None], rh_air_b[None], profile, thr_nom)
    dmg = ev_b["damage_b"]
    en = ev_b["energy_b"]
    out = {
        "eui_b_kwh_m2": float(en["eui_reheat_kwh_m2"]),
        "eui_b_no_reheat_kwh_m2": float(en["eui_ideal_kwh_m2"]),
        "reheat_eui_b_kwh_m2": float(en["reheat_eui_kwh_m2"]),
        "reheat_frac_b_pct": float(en["reheat_frac_pct"]),
        "thermal_eui_b_kwh_m2": float(en["thermal_eui_kwh_m2"]),
        "peak_elec_kw": float(en["peak_elec_reheat_kw"]),
        "peak_elec_no_reheat_kw": float(en["peak_elec_ideal_kw"]),
        "viol_b": float(v_arr[0]),
        "atl_pct": float(ev_b["comfort_b"]["atl_90_open_compliance_frac"]) * 100.0,
        "lm_b": float(dmg[profile]["lm_eq_worst"]),
        "mould_b": float(dmg[profile]["mould_index_max"]),
        "max_sr_b": 0.0 if profile == "paper" else float(dmg[profile]["mech_max_strain_ratio_worst"]),
        "n_supply_floor_diagnostics": int(ev_b.get("n_supply_floor_diagnostics", 0)),
    }
    return out


def _worker_reproduce_s44_ach022(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Deterministically reproduce S4.4 Module 4 ach_0.22_mod F6 band and verify EUI match."""
    climate = job["climate"]
    profile = job["profile"]
    epw_path = Path(job["epw_path"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    area = float(sum(z.floor_area_m2 for z in rom.config.zones))
    thr_dyn = make_s35_tiered_thresholds(profile, "nominal", for_dynamic=True)

    tr_f6, rep_f6 = optimize_f6_object_band(
        rom,
        forcing,
        object_profile=profile,
        seasonal=True,
        include_visitor_comfort=True,
        thresholds=thr_dyn,
        t_coarse_step_c=2.0,
        rh_coarse_step_percent=5.0,
        t_fine_step_c=1.0,
        rh_fine_step_percent=2.0,
    )
    epjson = build_museum_epjson(tier="modern", hourly_zone_setpoints=_traj_to_hmap(tr_f6), align_people_latent=True)
    eb = _run_eplus_safe(epjson, epw_path, "modern")
    tier_cfg = load_building_tier("modern")
    ev_b = evaluate_eplus_trajectory_metrics(
        eb,
        hvac_cfg=tier_cfg.hvac,
        total_area_m2=area,
        t_out_c=forcing["t_out_c"],
        start_day_of_week=forcing["start_day_of_week"],
        pressure_pa=float(forcing["pressure_pa"]),
        rh_dehum_sp_percent=tr_f6.rh_dehum_sp_percent,
    )
    ev_b["n_supply_floor_diagnostics"] = sum("InitPurchasedAir" in s for s in eb.severe_errors)
    return job["key"], {
        "climate": climate,
        "profile": profile,
        "f6_eui_a": float(rep_f6.best_total_elec_kwh / area),
        "derived_band": rep_f6.derived_band,
        "panel_painting": _compact_profile_metrics(ev_b, eb.t_air_c, eb.rh_air_percent, "panel_painting"),
        "paper": _compact_profile_metrics(ev_b, eb.t_air_c, eb.rh_air_percent, "paper"),
    }


def _worker_eval_unique_band(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Run EnergyPlus once for a unique (climate, tier, year, band) and evaluate both panel_painting & paper."""
    tier = job["tier"]
    epw_path = Path(job["epw_path"])
    band = job["band"]
    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    # ``object_profile`` only populates trajectory metadata (``envelope_class``) and does not affect
    # the reconstructed hourly setpoint arrays, which are evaluated below for both panel_painting & paper.
    traj = _reconstruct_f6_trajectory(
        band, forcing, object_profile="panel_painting", seasonal=True, include_visitor_comfort=True
    )
    epjson = build_museum_epjson(tier=tier, hourly_zone_setpoints=_traj_to_hmap(traj), align_people_latent=True)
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
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
    )
    ev_b["n_supply_floor_diagnostics"] = sum("InitPurchasedAir" in s for s in eb.severe_errors)
    return job["cache_key"], {
        "band": band,
        "panel_painting": _compact_profile_metrics(ev_b, eb.t_air_c, eb.rh_air_percent, "panel_painting"),
        "paper": _compact_profile_metrics(ev_b, eb.t_air_c, eb.rh_air_percent, "paper"),
    }


def _worker_supplementary_search(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Step 3: Layer A coordinate search from best Step-2 candidate + global fine seeded search, each + Layer B M3."""
    climate = job["climate"]
    tier = job["tier"]
    profile = job["profile"]
    epw_path = Path(job["epw_path"])
    start_band = job["start_band"]
    all_seed_bands = job["all_seed_bands"]
    rh_floor = float(job["rh_floor_percent"])

    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    rom = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    area = float(sum(z.floor_area_m2 for z in rom.config.zones))
    thr_nom = make_damage_thresholds("nominal")

    def _run_m3_and_pack(band_a: dict[str, Any], label: str, a_meta: dict[str, Any]) -> dict[str, Any]:
        band_a_clamped = apply_rh_floor_to_band(band_a, rh_floor)
        tr_b, band_m3, ev_b, n_m3 = _refine_f6_m3_on_layer_b(
            band_a_clamped,
            climate=climate,
            tier=tier,
            profile=profile,
            epw_path=epw_path,
            forcing=forcing,
            max_steps=24,
        )
        assert validate_band_rh_floor(band_m3, rh_floor), (
            f"RH floor {rh_floor} violated after M3 for {climate}/{tier}/{profile}: {band_m3}"
        )
        # Re-extract compact metrics from ev_b (already exact for profile)
        dmg = ev_b["damage_b"]
        en = ev_b["energy_b"]
        return {
            "candidate_id": label,
            "source_desc": a_meta["source_desc"],
            "derived_band": band_m3,
            "derived_band_a": band_a_clamped,
            "m3_eplus_evals": int(n_m3),
            "layer_a_meta": a_meta,
            "eui_b_kwh_m2": float(en["eui_reheat_kwh_m2"]),
            "eui_b_no_reheat_kwh_m2": float(en["eui_ideal_kwh_m2"]),
            "reheat_eui_b_kwh_m2": float(en["reheat_eui_kwh_m2"]),
            "reheat_frac_b_pct": float(en["reheat_frac_pct"]),
            "thermal_eui_b_kwh_m2": float(en["thermal_eui_kwh_m2"]),
            "peak_elec_kw": float(en["peak_elec_reheat_kw"]),
            "peak_elec_no_reheat_kw": float(en["peak_elec_ideal_kw"]),
            "viol_b": float(ev_b["target_profile_violation_b"]),
            "atl_pct": float(ev_b["comfort_b"]["atl_90_open_compliance_frac"]) * 100.0,
            "lm_b": float(dmg[profile]["lm_eq_worst"]),
            "mould_b": float(dmg[profile]["mould_index_max"]),
            "max_sr_b": 0.0 if profile == "paper" else float(dmg[profile]["mech_max_strain_ratio_worst"]),
            "n_supply_floor_diagnostics": int(ev_b.get("n_supply_floor_diagnostics", 0)),
        }

    # 3a. Direct Layer A coordinate + shift + ridge search starting strictly from best Step-2 feasible candidate
    band_coord_a, meta_coord = run_layer_a_seasonal_coord_from_start(
        rom,
        forcing,
        start_band,
        object_profile=profile,
        rh_outer_min_percent=rh_floor,
        t_coarse_step_c=2.0,
        rh_coarse_step_percent=5.0,
        t_fine_step_c=0.5,
        rh_fine_step_percent=1.0,
    )
    meta_coord["source_desc"] = f"Supplementary A-layer coord search from {job['start_candidate_id']} + B-layer M3"
    cand_coord = _run_m3_and_pack(band_coord_a, "supp_coord_from_best_m3", meta_coord)

    # 3b. Global fine seeded optimize_f6_object_band (0.5 C / 1% RH) + Layer B M3
    _, rep_glob = optimize_f6_object_band(
        rom,
        forcing,
        object_profile=profile,
        seasonal=True,
        include_visitor_comfort=True,
        thresholds=thr_nom,
        rh_outer_min_percent=rh_floor,
        t_coarse_step_c=2.0,
        rh_coarse_step_percent=5.0,
        t_fine_step_c=0.5,
        rh_fine_step_percent=1.0,
        extra_seed_bands=[apply_rh_floor_to_band(b, rh_floor) for b in all_seed_bands],
    )
    meta_glob = {
        "best_eui_a_kwh_m2": round(float(rep_glob.best_total_elec_kwh / area), 4),
        "best_viol_a": round(float(rep_glob.max_violation), 6),
        "n_rom_evaluations": int(rep_glob.n_rom_evaluations),
        "source_desc": "Supplementary global fine (0.5 C / 1% RH) seeded F6 search + B-layer M3",
    }
    cand_glob = _run_m3_and_pack(rep_glob.derived_band, "supp_global_fine_seeded_m3", meta_glob)

    print(
        f"  [S4.7-Supp] {job['group_key']:42s} | start={job['start_eui_b']:.2f} "
        f"| coord={cand_coord['eui_b_kwh_m2']:.2f} (v={cand_coord['viol_b']:.4f}) "
        f"| glob={cand_glob['eui_b_kwh_m2']:.2f} (v={cand_glob['viol_b']:.4f})",
        flush=True,
    )
    return job["group_key"], {"supp_coord_from_best_m3": cand_coord, "supp_global_fine_seeded_m3": cand_glob}


def _worker_eval_s43_flex(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Evaluate a static baseline band under exact S4.3 no-reheat EnergyPlus flexibility metrics."""
    climate = job["climate"]
    profile = job["profile"]
    epw_path = Path(job["epw_path"])
    band = job["band"]

    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    tar_p, tar_s, carbon = _build_city_signals(climate, forcing)
    traj = _reconstruct_f6_trajectory(
        band, forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
    )
    epjson = build_museum_epjson(tier="modern", hourly_zone_setpoints=_traj_to_hmap(traj), align_people_latent=True)
    ep_res = _run_eplus_safe(epjson, epw_path, "modern")
    tier_cfg = load_building_tier("modern")
    area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
    met_b = evaluate_eplus_trajectory_metrics(
        ep_res,
        hvac_cfg=tier_cfg.hvac,
        total_area_m2=area,
        t_out_c=forcing["t_out_c"],
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
        pressure_pa=float(forcing["pressure_pa"]),
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
    )
    elec_hr_b = _eplus_hourly_elec(ep_res, tier_cfg.hvac)
    flex_b = evaluate_flexibility_metrics(
        elec_hr_b,
        total_area_m2=area,
        tariff=tar_p,
        carbon=carbon,
        secondary_tariff=tar_s,
    )
    thr_nom = make_damage_thresholds("nominal")
    v_arr, _ = check_object_damage_violation(ep_res.t_air_c[None], ep_res.rh_air_percent[None], profile, thr_nom)
    return job["key"], {
        "climate": climate,
        "profile": profile,
        "winner_id": job["winner_id"],
        "eui_b_reheat_kwh_m2": float(met_b["energy_b"]["eui_reheat_kwh_m2"]),
        "eui_b_no_reheat_kwh_m2": float(met_b["energy_b"]["eui_ideal_kwh_m2"]),
        "viol_b": float(v_arr[0]),
        "atl_pct": float(met_b["comfort_b"]["atl_90_open_compliance_frac"]) * 100.0,
        "flex": flex_b,
    }


# ---------------------------------------------------------------------------
# Downstream Recomputations (Step 5)
# ---------------------------------------------------------------------------
def _extract_f5b_seed_euis(
    s45_data: dict[str, Any],
    s45_r2_cache: dict[str, Any] | None,
    climate: str,
    profile: str,
) -> tuple[list[float], list[float], str]:
    """Return 5-seed Layer B (reheat, no-reheat) EUIs for S4.2 F5b, preferring exact s45_r2_cache."""
    if s45_r2_cache is not None and "r2_s42_legacy" in s45_r2_cache:
        leg = s45_r2_cache["r2_s42_legacy"]
        keys = [f"{climate}__modern__{profile}__F5b_LagrangianPPO__s{sd}" for sd in S42_TRAIN_SEEDS]
        if all(k in leg for k in keys):
            return (
                [float(leg[k]["eui_b_kwh_m2"]) for k in keys],
                [float(leg[k]["eui_b_no_reheat_kwh_m2"]) for k in keys],
                "exact_per_seed_s45_r2_cache",
            )
    # Fallback: linear exact mean/std preservation from S4.5 summary (capture is affine in e5)
    row = next(
        r
        for r in s45_data["module4_g2_rejudge"]["orig_year_rows"]
        if r["climate"] == climate and r["profile"] == profile
    )
    m_rh = float(row["s42_f5b_vs_conv_f4"]["eui_b_kwh_m2"]["mean"])
    m_nr = float(row["s42_f5b_vs_conv_f4"]["eui_b_no_reheat_kwh_m2"]["mean"])
    return [m_rh], [m_nr], "mean_from_g3_results"


def _recompute_g2_tables(
    s45_data: dict[str, Any],
    s45_r2_cache: dict[str, Any] | None,
    group_results: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Recompute Gate G2 capture ratios (original-year 6 cases & new-year 4 cases) against S4.7 new baselines."""
    m3 = s45_data["module3_f5a_final"]
    m3b = s45_data["module3b_gz_panel_rh30_retrain"]
    orig_rows: list[dict[str, Any]] = []

    for clim, prof in S42_ALL_CASES:
        gkey = f"{clim}__modern__{prof}__orig"
        g = group_results[gkey]
        e6_old_rh = float(g["orig_baseline"]["eui_b_kwh_m2"])
        e6_old_nr = float(g["orig_baseline"]["eui_b_no_reheat_kwh_m2"])
        e6_new_rh = float(g["new_baseline"]["eui_b_kwh_m2"])
        # No-reheat reference uses the lowest no-reheat feasible baseline in the same pool (PR #32 R2 Item 1)
        e6_new_nr = float(g["new_baseline_no_reheat"]["eui_b_no_reheat_kwh_m2"])
        e4_a_rh = float(g["f4"]["e4_a_replay_kwh_m2"])
        e4_a_nr = float(g["f4"]["e4_a_replay_no_reheat_kwh_m2"])
        e4_sel_rh = float(g["f4"]["e4_b_selected_kwh_m2"])
        e4_sel_nr = float(g["f4"]["e4_b_selected_no_reheat_kwh_m2"])

        def _seed_block(selector_name: str) -> dict[str, Any]:
            e5_rh_l, e5_nr_l, v_l, atl_l = [], [], [], []
            for sd in S42_TRAIN_SEEDS:
                if clim == "guangzhou" and prof == "panel_painting":
                    srec = m3b["seeds"][f"s{sd}"]["selector_audit"][selector_name]["test_orig"]["layer_b"]
                else:
                    srec = m3[f"{clim}__{prof}__s{sd}"]["selector_audit"][selector_name]["test_orig"]["layer_b"]
                e5_rh_l.append(float(srec["eui_b_kwh_m2"]))
                e5_nr_l.append(float(srec["eui_b_no_reheat_kwh_m2"]))
                v_l.append(float(srec["viol_b"]))
                atl_l.append(float(srec["atl_pct"]))
            return {
                "eui_b_kwh_m2": mean_ci95(e5_rh_l),
                "eui_b_no_reheat_kwh_m2": mean_ci95(e5_nr_l),
                "saving_vs_old_pct": mean_ci95([_pct_saving(e6_old_rh, e) for e in e5_rh_l]),
                "saving_vs_new_pct": mean_ci95([_pct_saving(e6_new_rh, e) for e in e5_rh_l]),
                "capture_vs_f4_a_old_pct": mean_ci95([capture_ratio(e6_old_rh, e4_a_rh, e) for e in e5_rh_l]),
                "capture_vs_f4_a_new_pct": mean_ci95([capture_ratio(e6_new_rh, e4_a_rh, e) for e in e5_rh_l]),
                "capture_vs_f4_sel_old_pct": mean_ci95([capture_ratio(e6_old_rh, e4_sel_rh, e) for e in e5_rh_l]),
                "capture_vs_f4_sel_new_pct": mean_ci95([capture_ratio(e6_new_rh, e4_sel_rh, e) for e in e5_rh_l]),
                "capture_no_reheat_vs_f4_a_old_pct": mean_ci95([capture_ratio(e6_old_nr, e4_a_nr, e) for e in e5_nr_l]),
                "capture_no_reheat_vs_f4_a_new_pct": mean_ci95([capture_ratio(e6_new_nr, e4_a_nr, e) for e in e5_nr_l]),
                "zero_viol_seeds": int(sum(v <= LAYER_B_VIOL_TOL for v in v_l)),
                "viol_b_max": float(max(v_l)),
                "atl_min_pct": float(min(atl_l)),
            }

        f5a_rel = _seed_block("relaxed_1e3_b_consistent")
        f5a_str = _seed_block("strict_1e6_s35")

        f5b_rh_l, f5b_nr_l, f5b_src = _extract_f5b_seed_euis(s45_data, s45_r2_cache, clim, prof)
        f5b_block = {
            "source": f5b_src,
            "eui_b_kwh_m2": mean_ci95(f5b_rh_l) if len(f5b_rh_l) > 1 else {"mean": f5b_rh_l[0], "ci95_half": 0.0},
            "capture_vs_f4_a_old_pct": (
                mean_ci95([capture_ratio(e6_old_rh, e4_a_rh, e) for e in f5b_rh_l])
                if len(f5b_rh_l) > 1
                else {"mean": capture_ratio(e6_old_rh, e4_a_rh, f5b_rh_l[0]), "ci95_half": 0.0}
            ),
            "capture_vs_f4_a_new_pct": (
                mean_ci95([capture_ratio(e6_new_rh, e4_a_rh, e) for e in f5b_rh_l])
                if len(f5b_rh_l) > 1
                else {"mean": capture_ratio(e6_new_rh, e4_a_rh, f5b_rh_l[0]), "ci95_half": 0.0}
            ),
            "capture_vs_f4_sel_old_pct": (
                mean_ci95([capture_ratio(e6_old_rh, e4_sel_rh, e) for e in f5b_rh_l])
                if len(f5b_rh_l) > 1
                else {"mean": capture_ratio(e6_old_rh, e4_sel_rh, f5b_rh_l[0]), "ci95_half": 0.0}
            ),
            "capture_vs_f4_sel_new_pct": (
                mean_ci95([capture_ratio(e6_new_rh, e4_sel_rh, e) for e in f5b_rh_l])
                if len(f5b_rh_l) > 1
                else {"mean": capture_ratio(e6_new_rh, e4_sel_rh, f5b_rh_l[0]), "ci95_half": 0.0}
            ),
        }

        orig_rows.append(
            {
                "climate": clim,
                "profile": prof,
                "rh_floor_percent": g["rh_floor_percent"],
                "e6_old_kwh_m2": e6_old_rh,
                "e6_new_kwh_m2": e6_new_rh,
                "e6_new_winner_id": g["new_baseline"]["candidate_id"],
                "e6_old_no_reheat_kwh_m2": e6_old_nr,
                "e6_new_no_reheat_kwh_m2": e6_new_nr,
                "e6_new_no_reheat_winner_id": g["new_baseline_no_reheat"]["candidate_id"],
                "e4_a_replay_kwh_m2": e4_a_rh,
                "e4_b_selected_kwh_m2": e4_sel_rh,
                "f4_a_vs_old_pct": g["f4_recomputed"]["f4_a_replay_vs_old_pct"],
                "f4_a_vs_new_pct": g["f4_recomputed"]["f4_a_replay_vs_new_pct"],
                "f4_sel_vs_old_pct": g["f4_recomputed"]["f4_b_selected_vs_old_pct"],
                "f4_sel_vs_new_pct": g["f4_recomputed"]["f4_b_selected_vs_new_pct"],
                "f5a_primary": f5a_rel,
                "f5a_strict": f5a_str,
                "f5b": f5b_block,
            }
        )

    # Cross-year 4 cases (new-year TMYx)
    xyear_rows: list[dict[str, Any]] = []
    for clim, prof in S42B_CASES:
        gkey = f"{clim}__modern__{prof}__tmyx"
        g = group_results[gkey]
        e6_old_rh = float(g["orig_baseline"]["eui_b_kwh_m2"])
        e6_old_nr = float(g["orig_baseline"]["eui_b_no_reheat_kwh_m2"])
        e6_new_rh = float(g["new_baseline"]["eui_b_kwh_m2"])
        # No-reheat reference uses the lowest no-reheat feasible baseline in the same pool (PR #32 R2 Item 1)
        e6_new_nr = float(g["new_baseline_no_reheat"]["eui_b_no_reheat_kwh_m2"])
        e4_a_rh = float(g["f4"]["e4_a_replay_kwh_m2"])
        e4_a_nr = float(g["f4"]["e4_a_replay_no_reheat_kwh_m2"])
        e4_sel_rh = float(g["f4"]["e4_b_selected_kwh_m2"])
        e4_sel_nr = float(g["f4"]["e4_b_selected_no_reheat_kwh_m2"])

        e5_rh_l, e5_nr_l, v_l, atl_l = [], [], [], []
        for sd in S42_TRAIN_SEEDS:
            if clim == "guangzhou" and prof == "panel_painting":
                lb = m3b["seeds"][f"s{sd}"]["test_cross_year"]["layer_b"]
            else:
                lb = m3[f"{clim}__{prof}__s{sd}"]["test_cross_year"]["layer_b"]
            e5_rh_l.append(float(lb["eui_b_kwh_m2"]))
            e5_nr_l.append(float(lb["eui_b_no_reheat_kwh_m2"]))
            v_l.append(float(lb["viol_b"]))
            atl_l.append(float(lb["atl_pct"]))

        xyear_rows.append(
            {
                "climate": clim,
                "profile": prof,
                "rh_floor_percent": g["rh_floor_percent"],
                "e6_old_kwh_m2": e6_old_rh,
                "e6_new_kwh_m2": e6_new_rh,
                "e6_new_winner_id": g["new_baseline"]["candidate_id"],
                "e6_old_no_reheat_kwh_m2": e6_old_nr,
                "e6_new_no_reheat_kwh_m2": e6_new_nr,
                "e6_new_no_reheat_winner_id": g["new_baseline_no_reheat"]["candidate_id"],
                "e4_a_replay_kwh_m2": e4_a_rh,
                "e4_b_selected_kwh_m2": e4_sel_rh,
                "f4_a_vs_old_pct": g["f4_recomputed"]["f4_a_replay_vs_old_pct"],
                "f4_a_vs_new_pct": g["f4_recomputed"]["f4_a_replay_vs_new_pct"],
                "f4_sel_vs_old_pct": g["f4_recomputed"]["f4_b_selected_vs_old_pct"],
                "f4_sel_vs_new_pct": g["f4_recomputed"]["f4_b_selected_vs_new_pct"],
                "f5a_xyear": {
                    "eui_b_kwh_m2": mean_ci95(e5_rh_l),
                    "eui_b_no_reheat_kwh_m2": mean_ci95(e5_nr_l),
                    "saving_vs_old_pct": mean_ci95([_pct_saving(e6_old_rh, e) for e in e5_rh_l]),
                    "saving_vs_new_pct": mean_ci95([_pct_saving(e6_new_rh, e) for e in e5_rh_l]),
                    "capture_vs_f4_a_old_pct": mean_ci95([capture_ratio(e6_old_rh, e4_a_rh, e) for e in e5_rh_l]),
                    "capture_vs_f4_a_new_pct": mean_ci95([capture_ratio(e6_new_rh, e4_a_rh, e) for e in e5_rh_l]),
                    "capture_vs_f4_sel_old_pct": mean_ci95([capture_ratio(e6_old_rh, e4_sel_rh, e) for e in e5_rh_l]),
                    "capture_vs_f4_sel_new_pct": mean_ci95([capture_ratio(e6_new_rh, e4_sel_rh, e) for e in e5_rh_l]),
                    "capture_no_reheat_vs_f4_a_old_pct": mean_ci95([capture_ratio(e6_old_nr, e4_a_nr, e) for e in e5_nr_l]),
                    "capture_no_reheat_vs_f4_a_new_pct": mean_ci95([capture_ratio(e6_new_nr, e4_a_nr, e) for e in e5_nr_l]),
                    "zero_viol_seeds": int(sum(v <= LAYER_B_VIOL_TOL for v in v_l)),
                    "viol_b_max": float(max(v_l)),
                    "atl_min_pct": float(min(atl_l)),
                },
            }
        )

    def _avg(rows: list[dict[str, Any]], block: str, field: str, clims: set[str] | None = None) -> float:
        vals = [float(r[block][field]["mean"]) for r in rows if clims is None or r["climate"] in clims]
        return round(float(np.mean(vals)), 2)

    summary = {
        "orig_6_f5a_vs_f4_a_old_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_a_old_pct"),
        "orig_6_f5a_vs_f4_a_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_a_new_pct"),
        "orig_6_f5a_vs_f4_sel_old_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_sel_old_pct"),
        "orig_6_f5a_vs_f4_sel_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_sel_new_pct"),
        "orig_6_f5a_strict_vs_f4_a_old_pct": _avg(orig_rows, "f5a_strict", "capture_vs_f4_a_old_pct"),
        "orig_6_f5a_strict_vs_f4_a_new_pct": _avg(orig_rows, "f5a_strict", "capture_vs_f4_a_new_pct"),
        "orig_6_f5a_strict_vs_f4_sel_old_pct": _avg(orig_rows, "f5a_strict", "capture_vs_f4_sel_old_pct"),
        "orig_6_f5a_strict_vs_f4_sel_new_pct": _avg(orig_rows, "f5a_strict", "capture_vs_f4_sel_new_pct"),
        "orig_6_f5b_vs_f4_a_old_pct": _avg(orig_rows, "f5b", "capture_vs_f4_a_old_pct"),
        "orig_6_f5b_vs_f4_a_new_pct": _avg(orig_rows, "f5b", "capture_vs_f4_a_new_pct"),
        "orig_6_f5b_vs_f4_sel_old_pct": _avg(orig_rows, "f5b", "capture_vs_f4_sel_old_pct"),
        "orig_6_f5b_vs_f4_sel_new_pct": _avg(orig_rows, "f5b", "capture_vs_f4_sel_new_pct"),
        "orig_tampa_f5a_vs_f4_a_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_a_new_pct", {"tampa"}),
        "orig_tampa_f5a_vs_f4_sel_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_sel_new_pct", {"tampa"}),
        "orig_guangzhou_f5a_vs_f4_a_old_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_a_old_pct", {"guangzhou"}),
        "orig_guangzhou_f5a_vs_f4_a_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_a_new_pct", {"guangzhou"}),
        "orig_guangzhou_f5a_vs_f4_sel_old_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_sel_old_pct", {"guangzhou"}),
        "orig_guangzhou_f5a_vs_f4_sel_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_sel_new_pct", {"guangzhou"}),
        "orig_subtropical4_f5a_vs_f4_a_old_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_a_old_pct", {"tampa", "guangzhou"}),
        "orig_subtropical4_f5a_vs_f4_a_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_a_new_pct", {"tampa", "guangzhou"}),
        "orig_subtropical4_f5a_vs_f4_sel_old_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_sel_old_pct", {"tampa", "guangzhou"}),
        "orig_subtropical4_f5a_vs_f4_sel_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_sel_new_pct", {"tampa", "guangzhou"}),
        "orig_singapore_f5a_vs_f4_a_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_a_new_pct", {"singapore"}),
        "orig_singapore_f5a_vs_f4_sel_new_pct": _avg(orig_rows, "f5a_primary", "capture_vs_f4_sel_new_pct", {"singapore"}),
        "xyear_4_f5a_vs_f4_a_old_pct": _avg(xyear_rows, "f5a_xyear", "capture_vs_f4_a_old_pct"),
        "xyear_4_f5a_vs_f4_a_new_pct": _avg(xyear_rows, "f5a_xyear", "capture_vs_f4_a_new_pct"),
        "xyear_4_f5a_vs_f4_sel_old_pct": _avg(xyear_rows, "f5a_xyear", "capture_vs_f4_sel_old_pct"),
        "xyear_4_f5a_vs_f4_sel_new_pct": _avg(xyear_rows, "f5a_xyear", "capture_vs_f4_sel_new_pct"),
        "orig_6_no_reheat_f5a_vs_f4_a_old_pct": _avg(orig_rows, "f5a_primary", "capture_no_reheat_vs_f4_a_old_pct"),
        "orig_6_no_reheat_f5a_vs_f4_a_new_pct": _avg(orig_rows, "f5a_primary", "capture_no_reheat_vs_f4_a_new_pct"),
        "xyear_4_no_reheat_f5a_vs_f4_a_old_pct": _avg(xyear_rows, "f5a_xyear", "capture_no_reheat_vs_f4_a_old_pct"),
        "xyear_4_no_reheat_f5a_vs_f4_a_new_pct": _avg(xyear_rows, "f5a_xyear", "capture_no_reheat_vs_f4_a_new_pct"),
    }
    return {"orig_year_rows": orig_rows, "cross_year_rows": xyear_rows, "summary": summary}


def _recompute_s43_tables(
    s43_data: dict[str, Any],
    s43_new_evals: dict[str, dict[str, Any]],
    s43_reheat_ref_evals: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Recompute S4.3 no-reheat cost, on-peak electricity, monthly on-peak power, and carbon vs S4.7 no-reheat baselines."""
    out: dict[str, Any] = {}
    for clim, prof in S43_CASES:
        ckey = f"{clim}__{prof}"
        orig_case = s43_data["cases"][ckey]
        old_f6 = orig_case["deterministic"]["F6_M3"]["layer_b"]["flex"]
        new_rec = s43_new_evals[ckey]
        new_f6 = new_rec["flex"]
        ref_rec = s43_reheat_ref_evals[ckey] if s43_reheat_ref_evals and ckey in s43_reheat_ref_evals else None
        ref_f6 = ref_rec["flex"] if ref_rec is not None else None

        def _rel(ref: float, val: float) -> float:
            # Negative = reduction vs baseline, positive = increase (matches PR #31 Suggested #1 sign clarity)
            return round(100.0 * (val - ref) / max(abs(ref), 1e-9), 2)

        def _sav(ref: float, val: float) -> float:
            # Positive = reduction vs baseline (matches S4.3 summary convention)
            return round(100.0 * (ref - val) / max(abs(ref), 1e-9), 2)

        strat_rows: list[dict[str, Any]] = []
        # Deterministic dynamic strategies
        det_names = [k for k in orig_case["deterministic"] if k.startswith("F4_")]
        for dname in det_names:
            fl = orig_case["deterministic"][dname]["layer_b"]["flex"]
            row: dict[str, Any] = {
                "strategy": dname,
                "eui_no_reheat_kwh_m2": round(float(fl["eui_kwh_m2"]), 2),
                "var_cost_per_m2": round(float(fl["var_plus_dem_cost_per_m2"]), 3),
                "on_peak_kwh_m2": round(float(fl["on_peak_kwh_m2"]), 3),
                "mean_monthly_on_peak_w_m2": round(float(fl["mean_monthly_on_peak_w_m2"]), 3),
                "annual_peak_w_m2": round(float(fl["annual_peak_w_m2"]), 3),
                "eui_change_vs_old_pct": _rel(float(old_f6["eui_kwh_m2"]), float(fl["eui_kwh_m2"])),
                "eui_change_vs_new_pct": _rel(float(new_f6["eui_kwh_m2"]), float(fl["eui_kwh_m2"])),
                "cost_saving_vs_old_pct": _sav(float(old_f6["var_plus_dem_cost_per_m2"]), float(fl["var_plus_dem_cost_per_m2"])),
                "cost_saving_vs_new_pct": _sav(float(new_f6["var_plus_dem_cost_per_m2"]), float(fl["var_plus_dem_cost_per_m2"])),
                "on_peak_saving_vs_old_pct": _sav(float(old_f6["on_peak_kwh_m2"]), float(fl["on_peak_kwh_m2"])),
                "on_peak_saving_vs_new_pct": _sav(float(new_f6["on_peak_kwh_m2"]), float(fl["on_peak_kwh_m2"])),
                "mo_on_peak_w_saving_vs_old_pct": _sav(
                    float(old_f6["mean_monthly_on_peak_w_m2"]), float(fl["mean_monthly_on_peak_w_m2"])
                ),
                "mo_on_peak_w_saving_vs_new_pct": _sav(
                    float(new_f6["mean_monthly_on_peak_w_m2"]), float(fl["mean_monthly_on_peak_w_m2"])
                ),
            }
            if "secondary_tariff" in fl and "secondary_tariff" in old_f6 and "secondary_tariff" in new_f6:
                sc_old = float(old_f6["secondary_tariff"]["var_plus_dem_cost_per_m2"])
                sc_new = float(new_f6["secondary_tariff"]["var_plus_dem_cost_per_m2"])
                sc_val = float(fl["secondary_tariff"]["var_plus_dem_cost_per_m2"])
                row["gsdt_var_plus_dem_per_m2"] = round(sc_val, 3)
                row["gsdt_saving_vs_old_pct"] = _sav(sc_old, sc_val)
                row["gsdt_saving_vs_new_pct"] = _sav(sc_new, sc_val)
            if "carbon" in fl and "carbon" in old_f6 and "carbon" in new_f6:
                c_old = float(old_f6["carbon"]["co2e_kg_per_m2"])
                c_new = float(new_f6["carbon"]["co2e_kg_per_m2"])
                c_val = float(fl["carbon"]["co2e_kg_per_m2"])
                row["co2e_kg_per_m2"] = round(c_val, 3)
                row["co2e_saving_vs_old_pct"] = _sav(c_old, c_val)
                row["co2e_saving_vs_new_pct"] = _sav(c_new, c_val)
            strat_rows.append(row)

        # Stochastic F5a groups (5-seed means from S4.3)
        for gname, grp in orig_case["f5a_groups"].items():
            eui_m = float(grp["eui_b_kwh_m2"]["mean"])
            cost_m = float(grp["var_cost_b_per_m2"]["mean"])
            onpk_m = float(grp["on_peak_b_kwh_m2"]["mean"])
            mo_onpk_m = float(grp["mean_monthly_on_peak_b_w_m2"]["mean"])
            ann_pk_m = float(grp["annual_peak_b_w_m2"]["mean"])
            row = {
                "strategy": gname,
                "eui_no_reheat_kwh_m2": round(eui_m, 2),
                "var_cost_per_m2": round(cost_m, 3),
                "on_peak_kwh_m2": round(onpk_m, 3),
                "mean_monthly_on_peak_w_m2": round(mo_onpk_m, 3),
                "annual_peak_w_m2": round(ann_pk_m, 3),
                "eui_change_vs_old_pct": _rel(float(old_f6["eui_kwh_m2"]), eui_m),
                "eui_change_vs_new_pct": _rel(float(new_f6["eui_kwh_m2"]), eui_m),
                "cost_saving_vs_old_pct": _sav(float(old_f6["var_plus_dem_cost_per_m2"]), cost_m),
                "cost_saving_vs_new_pct": _sav(float(new_f6["var_plus_dem_cost_per_m2"]), cost_m),
                "on_peak_saving_vs_old_pct": _sav(float(old_f6["on_peak_kwh_m2"]), onpk_m),
                "on_peak_saving_vs_new_pct": _sav(float(new_f6["on_peak_kwh_m2"]), onpk_m),
                "mo_on_peak_w_saving_vs_old_pct": _sav(float(old_f6["mean_monthly_on_peak_w_m2"]), mo_onpk_m),
                "mo_on_peak_w_saving_vs_new_pct": _sav(float(new_f6["mean_monthly_on_peak_w_m2"]), mo_onpk_m),
            }
            if "gsdt_var_dem_b_per_m2" in grp and "secondary_tariff" in old_f6 and "secondary_tariff" in new_f6:
                sc_val = float(grp["gsdt_var_dem_b_per_m2"]["mean"])
                row["gsdt_var_plus_dem_per_m2"] = round(sc_val, 3)
                row["gsdt_saving_vs_old_pct"] = _sav(float(old_f6["secondary_tariff"]["var_plus_dem_cost_per_m2"]), sc_val)
                row["gsdt_saving_vs_new_pct"] = _sav(float(new_f6["secondary_tariff"]["var_plus_dem_cost_per_m2"]), sc_val)
            if "co2e_b_kg_per_m2" in grp and "carbon" in old_f6 and "carbon" in new_f6:
                c_val = float(grp["co2e_b_kg_per_m2"]["mean"])
                row["co2e_kg_per_m2"] = round(c_val, 3)
                row["co2e_saving_vs_old_pct"] = _sav(float(old_f6["carbon"]["co2e_kg_per_m2"]), c_val)
                row["co2e_saving_vs_new_pct"] = _sav(float(new_f6["carbon"]["co2e_kg_per_m2"]), c_val)
            strat_rows.append(row)

        out[ckey] = {
            "climate": clim,
            "profile": prof,
            "currency": old_f6["currency"],
            "tariff_name": old_f6["tariff_name"],
            "new_baseline_winner_id": new_rec["winner_id"],
            "baseline_selection_objective": "min(eui_b_no_reheat_kwh_m2)",
            **(
                {
                    "reheat_opt_f6_flex_ref": {
                        "winner_id": ref_rec["winner_id"],
                        "eui_no_reheat_kwh_m2": round(float(ref_f6["eui_kwh_m2"]), 2),
                        "eui_reheat_kwh_m2": round(float(ref_rec["eui_b_reheat_kwh_m2"]), 2),
                        "var_cost_per_m2": round(float(ref_f6["var_plus_dem_cost_per_m2"]), 3),
                        "on_peak_kwh_m2": round(float(ref_f6["on_peak_kwh_m2"]), 3),
                        "mean_monthly_on_peak_w_m2": round(float(ref_f6["mean_monthly_on_peak_w_m2"]), 3),
                        **(
                            {"gsdt_var_plus_dem_per_m2": round(float(ref_f6["secondary_tariff"]["var_plus_dem_cost_per_m2"]), 3)}
                            if "secondary_tariff" in ref_f6
                            else {}
                        ),
                        **(
                            {"co2e_kg_per_m2": round(float(ref_f6["carbon"]["co2e_kg_per_m2"]), 3)}
                            if "carbon" in ref_f6
                            else {}
                        ),
                    }
                }
                if ref_rec is not None and ref_f6 is not None
                else {}
            ),
            "old_f6_flex": {
                "eui_no_reheat_kwh_m2": round(float(old_f6["eui_kwh_m2"]), 2),
                "var_cost_per_m2": round(float(old_f6["var_plus_dem_cost_per_m2"]), 3),
                "on_peak_kwh_m2": round(float(old_f6["on_peak_kwh_m2"]), 3),
                "mean_monthly_on_peak_w_m2": round(float(old_f6["mean_monthly_on_peak_w_m2"]), 3),
                "annual_peak_w_m2": round(float(old_f6["annual_peak_w_m2"]), 3),
                **(
                    {"gsdt_var_plus_dem_per_m2": round(float(old_f6["secondary_tariff"]["var_plus_dem_cost_per_m2"]), 3)}
                    if "secondary_tariff" in old_f6
                    else {}
                ),
                **(
                    {"co2e_kg_per_m2": round(float(old_f6["carbon"]["co2e_kg_per_m2"]), 3)}
                    if "carbon" in old_f6
                    else {}
                ),
            },
            "new_f6_flex": {
                "eui_no_reheat_kwh_m2": round(float(new_f6["eui_kwh_m2"]), 2),
                "eui_reheat_kwh_m2": round(float(new_rec["eui_b_reheat_kwh_m2"]), 2),
                "viol_b": round(float(new_rec["viol_b"]), 6),
                "atl_pct": round(float(new_rec["atl_pct"]), 3),
                "var_cost_per_m2": round(float(new_f6["var_plus_dem_cost_per_m2"]), 3),
                "on_peak_kwh_m2": round(float(new_f6["on_peak_kwh_m2"]), 3),
                "mean_monthly_on_peak_w_m2": round(float(new_f6["mean_monthly_on_peak_w_m2"]), 3),
                "annual_peak_w_m2": round(float(new_f6["annual_peak_w_m2"]), 3),
                **(
                    {"gsdt_var_plus_dem_per_m2": round(float(new_f6["secondary_tariff"]["var_plus_dem_cost_per_m2"]), 3)}
                    if "secondary_tariff" in new_f6
                    else {}
                ),
                **(
                    {"co2e_kg_per_m2": round(float(new_f6["carbon"]["co2e_kg_per_m2"]), 3)}
                    if "carbon" in new_f6
                    else {}
                ),
            },
            "strategies": strat_rows,
        }
    return out


def build_cross_year_migration_4groups(groups_out: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compare verbatim new-year TMYx transfer of old vs S4.7 original-year baselines across all 4 modern cases."""
    rows: list[dict[str, Any]] = []
    for clim, prof in S42B_CASES:
        orig_g = groups_out[f"{clim}__modern__{prof}__orig"]
        tmyx_g = groups_out[f"{clim}__modern__{prof}__tmyx"]
        orig_id = orig_g["orig_baseline"]["source_id"]
        new_id = orig_g["new_baseline"]["candidate_id"]
        tmyx_cands = tmyx_g["candidates"]

        old_on_tmyx = next((c for c in tmyx_cands if c["candidate_id"] == orig_id), None)
        new_on_tmyx = next((c for c in tmyx_cands if str(c["candidate_id"]).startswith("s47_orig_winner_")), None)
        assert old_on_tmyx is not None and new_on_tmyx is not None, f"Missing migration candidate for {clim}/{prof}"

        rows.append(
            {
                "climate": clim,
                "profile": prof,
                "old_orig_id": orig_id,
                "old_on_tmyx_eui_b_kwh_m2": round(float(old_on_tmyx["eui_b_kwh_m2"]), 2),
                "old_on_tmyx_viol_b": round(float(old_on_tmyx["viol_b"]), 4),
                "old_on_tmyx_lm_b": round(float(old_on_tmyx["lm_b"]), 3),
                "old_on_tmyx_max_sr_b": round(float(old_on_tmyx["max_sr_b"]), 3),
                "old_on_tmyx_feasible": bool(is_candidate_feasible(old_on_tmyx)),
                "new_orig_id": new_id,
                "new_on_tmyx_eui_b_kwh_m2": round(float(new_on_tmyx["eui_b_kwh_m2"]), 2),
                "new_on_tmyx_viol_b": round(float(new_on_tmyx["viol_b"]), 4),
                "new_on_tmyx_lm_b": round(float(new_on_tmyx["lm_b"]), 3),
                "new_on_tmyx_max_sr_b": round(float(new_on_tmyx["max_sr_b"]), 3),
                "new_on_tmyx_feasible": bool(is_candidate_feasible(new_on_tmyx)),
            }
        )
    return {
        "n_total": len(rows),
        "n_old_violating": int(sum(not r["old_on_tmyx_feasible"] for r in rows)),
        "n_new_violating": int(sum(not r["new_on_tmyx_feasible"] for r in rows)),
        "rows": rows,
    }


def _compute_reheat_and_ordering_diagnostics(groups_out: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compute exact data-driven ranges for historic/retrofitted reheat & cross-profile EUI comparisons."""
    rh_lo_vals: list[float] = []
    reheat_eui_vals: list[float] = []
    reheat_gap_vals: list[float] = []
    for gk, g in groups_out.items():
        if g["year_tag"] == "orig" and g["tier"] in ("historic", "retrofitted"):
            for c in g["candidates"]:
                if c["candidate_id"] in ("s41_wooden_sculpture_m3", "s41_mixed_organic_m3"):
                    b = c["derived_band"]
                    for sn in ("winter_DJF", "spring_MAM", "autumn_SON"):
                        rh_lo_vals.append(float(b[sn]["rh_lo_percent"]))
                    reheat_eui_vals.append(float(c["reheat_eui_b_kwh_m2"]))
                    reheat_gap_vals.append(float(c["eui_b_kwh_m2"] - c["eui_b_no_reheat_kwh_m2"]))

    # Exact ordering comparison across 11 (climate, tier, year) cells:
    # panel_painting new baseline vs paper new baseline; and S4.1 mixed_organic (evaluated on paper) vs paper new baseline.
    cells_11 = [(c, t, "orig") for c in HOT_HUMID_CLIMATES for t in TIERS] + [
        (c, "modern", "tmyx") for c in ("tampa", "guangzhou")
    ]
    n_panel_lt_paper = 0
    for c, t, y in cells_11:
        ep = float(groups_out[f"{c}__{t}__panel_painting__{y}"]["new_baseline"]["eui_b_kwh_m2"])
        epa = float(groups_out[f"{c}__{t}__paper__{y}"]["new_baseline"]["eui_b_kwh_m2"])
        if ep < epa - 1e-6:
            n_panel_lt_paper += 1

    n_mixed_gt_paper_orig = 0
    n_mixed_eq_paper_orig = 0
    for c in HOT_HUMID_CLIMATES:
        for t in TIERS:
            gp = groups_out[f"{c}__{t}__paper__orig"]
            epa = float(gp["new_baseline"]["eui_b_kwh_m2"])
            mc = next(x for x in gp["candidates"] if x["candidate_id"] == "s41_mixed_organic_m3")
            em = float(mc["eui_b_kwh_m2"])
            if em > epa + 1e-3:
                n_mixed_gt_paper_orig += 1
            elif abs(em - epa) <= 1e-3:
                n_mixed_eq_paper_orig += 1

    tpa_his_paper = groups_out["tampa__historic__paper__orig"]
    tpa_his_mix = next(x for x in tpa_his_paper["candidates"] if x["candidate_id"] == "s41_mixed_organic_m3")

    return {
        "his_ret_wood_mix_rh_lo_min_pct": round(min(rh_lo_vals), 1),
        "his_ret_wood_mix_rh_lo_max_pct": round(max(rh_lo_vals), 1),
        "his_ret_wood_mix_reheat_eui_min_kwh_m2": round(min(reheat_eui_vals), 1),
        "his_ret_wood_mix_reheat_eui_max_kwh_m2": round(max(reheat_eui_vals), 1),
        "his_ret_wood_mix_total_gap_min_kwh_m2": round(min(reheat_gap_vals), 1),
        "his_ret_wood_mix_total_gap_max_kwh_m2": round(max(reheat_gap_vals), 1),
        "n_cells_panel_lt_paper": n_panel_lt_paper,
        "n_cells_total": len(cells_11),
        "n_orig_cells_s41_mixed_gt_paper_new": n_mixed_gt_paper_orig,
        "n_orig_cells_s41_mixed_eq_paper_new": n_mixed_eq_paper_orig,
        "tampa_historic_mixed_no_reheat_kwh_m2": round(float(tpa_his_mix["eui_b_no_reheat_kwh_m2"]), 2),
        "tampa_historic_mixed_reheat_kwh_m2": round(float(tpa_his_mix["eui_b_kwh_m2"]), 2),
        "tampa_historic_panel_reheat_kwh_m2": round(
            float(groups_out["tampa__historic__panel_painting__orig"]["new_baseline"]["eui_b_kwh_m2"]), 2
        ),
        "tampa_historic_paper_reheat_kwh_m2": round(float(tpa_his_paper["new_baseline"]["eui_b_kwh_m2"]), 2),
    }


# ---------------------------------------------------------------------------
# Dynamic Markdown Report Generator (Zero Hardcoded Results)
# ---------------------------------------------------------------------------
def write_summary_md(data: dict[str, Any], out_path: Path) -> None:
    agg = data["aggregate_18_orig"]
    g2s = data["g2_recomputed"]["summary"]
    gz_p = data["s43_recomputed"]["guangzhou__paper"]
    gz_pan_s43 = data["s43_recomputed"]["guangzhou__panel_painting"]
    tpa_p_s43 = data["s43_recomputed"]["tampa__paper"]
    tpa_pan_s43 = data["s43_recomputed"]["tampa__panel_painting"]
    gz_pan_rh15 = data["s43_gz_panel_rh15_audit"]
    gz_mod_pan_g = data["groups"]["guangzhou__modern__panel_painting__orig"]
    mig = data["cross_year_migration_4groups"]
    diag = data["reheat_and_ordering_diagnostics"]

    gz_mod_pan_old_eui = float(gz_mod_pan_g["orig_baseline"]["eui_b_kwh_m2"])
    gz_mod_pan_old_f4_sel = float(gz_mod_pan_g["f4_recomputed"]["f4_b_selected_vs_old_pct"])
    gz_rh15_old_eui = float(gz_pan_rh15["orig_baseline"]["eui_b_kwh_m2"])
    gz_rh15_old_f4_sel = float(gz_pan_rh15["retired_f4_b_selected_vs_old_pct"])

    gz_paper_xyear_row = next(
        r for r in data["g2_recomputed"]["cross_year_rows"] if r["climate"] == "guangzhou" and r["profile"] == "paper"
    )
    gz_paper_xyear_cap = float(gz_paper_xyear_row["f5a_xyear"]["capture_vs_f4_a_new_pct"]["mean"])
    nr_g2_orig_val = float(g2s["orig_6_no_reheat_f5a_vs_f4_a_new_pct"])
    nr_g2_thresh_note = (
        "**below the 50% threshold**" if nr_g2_orig_val < 50.0 else "at or above the 50% threshold"
    )
    xyear_zero_viol_total = sum(
        int(r["f5a_xyear"]["zero_viol_seeds"]) for r in data["g2_recomputed"]["cross_year_rows"]
    )
    xyear_seeds_total = len(data["g2_recomputed"]["cross_year_rows"]) * len(
        data["random_seeds"]["f5a_train_seeds_reused_from_s45"]
    )
    tpa_p_f5a_gst = next(s for s in tpa_p_s43["strategies"] if s["strategy"] == "F5a_cost_gst")
    tpa_p_f5a_gsdt = next(s for s in tpa_p_s43["strategies"] if s["strategy"] == "F5a_cost_gsdt")

    lines: list[str] = [
        "# Task S4.7: Static Baseline Audit (Hot-Humid 18 Original-Year + 4 Cross-Year TMYx Groups)",
        "",
        f"- **Git commit**: `{data['git_commit']}`",
        f"- **Selection rule (pre-specified)**: Among feasible candidates (`viol_B <= {data['selection_rule']['viol_tol']}` and `ATL = 100%`), reheat-inclusive comparisons use the lowest **reheat-inclusive** Layer B EUI (`eui_b_kwh_m2`), whereas no-reheat comparisons (S4.3's 4 cases and Gate G2's no-reheat reference) use the lowest **no-reheat** Layer B EUI (`eui_b_no_reheat_kwh_m2`) from the identical candidate pool, feasibility rule, and RH floor (PR #32 Round-2 review Item 1).",
        f"- **Guangzhou `panel_painting` RH floor**: `RH_lo >= {data['selection_rule']['guangzhou_modern_panel_rh_floor_percent']:.0f}%` is enforced **only** for `guangzhou/modern/panel_painting` (original year & TMYx, matching S4.5 Module 3b's retrained F4/F5a stack). Comparisons whose dynamic controllers have no 30% floor (`guangzhou/historic/panel_painting`, `guangzhou/retrofitted/panel_painting`, and S4.3 `guangzhou/modern/panel_painting`) use the standard `15%` RH floor (PR #32 review Item 1).",
        "- **Scope**: 18 original-year hot-humid groups (`singapore, guangzhou, tampa` × `historic, retrofitted, modern` × `panel_painting, paper`) + 4 cross-year TMYx `modern` groups (`tampa, guangzhou` × `panel_painting, paper`), plus the dedicated `RH >= 15%` audit for S4.3 `guangzhou/modern/panel_painting`. F4 and F5a trajectories are **NOT** re-optimized or retrained.",
        "",
        "## 1. Executive Summary (Old vs New Static Baselines)",
        "",
        f"- **Groups where a strictly cheaper feasible static baseline was found (reheat-inclusive primary)**: **{agg['n_improved_reheat']} / 18** original-year groups (strictly lower reheat-inclusive Layer B EUI by > `0.01 kWh/m²`; `{agg['n_changed_id']} / 18` changed winning candidate ID) and **{data['aggregate_4_tmyx']['n_improved_reheat']} / 4** cross-year TMYx groups.",
        f"- **`F4_B_selected` vs static baseline (18 original-year groups, reheat-inclusive)**:",
        f"  - `>= 5%` count: **{agg['f4_sel_ge_5pct_old']} / 18** (old) -> **{agg['f4_sel_ge_5pct_new']} / 18** (new); `> 0%` count: **{agg['f4_sel_pos_old']} / 18** -> **{agg['f4_sel_pos_new']} / 18**.",
        f"  - 18-group range: `{agg['f4_sel_min_old_pct']:+.2f}%` to `{agg['f4_sel_max_old_pct']:+.2f}%` (old) -> **`{agg['f4_sel_min_new_pct']:+.2f}%` to `{agg['f4_sel_max_new_pct']:+.2f}%`** (new).",
        f"  - 6 `modern` groups range: `{agg['f4_sel_modern_min_old_pct']:+.2f}%` to `{agg['f4_sel_modern_max_old_pct']:+.2f}%` (old) -> **`{agg['f4_sel_modern_min_new_pct']:+.2f}%` to `{agg['f4_sel_modern_max_new_pct']:+.2f}%`** (new). *(Note: the \"old\" column uses S4.5 Module 3b's `RH >= 30%` stack for `guangzhou/modern/panel_painting` [`{gz_mod_pan_old_eui:.2f} kWh/m²`, `F4_B_selected` `{gz_mod_pan_old_f4_sel:+.2f}%`], not the retired `RH >= 15%` stack [`{gz_rh15_old_eui:.2f} kWh/m²`, `{gz_rh15_old_f4_sel:+.2f}%`] reported in S4.5 Table 1 / PR #31 Table 2.)*",
        f"- **`F4_A_replay` vs static baseline (18 original-year groups, reheat-inclusive)**:",
        f"  - `>= 5%` count: **{agg['f4_a_ge_5pct_old']} / 18** (old) -> **{agg['f4_a_ge_5pct_new']} / 18** (new); `> 0%` count: **{agg['f4_a_pos_old']} / 18** -> **{agg['f4_a_pos_new']} / 18**.",
        f"  - 18-group range: `{agg['f4_a_min_old_pct']:+.2f}%` to `{agg['f4_a_max_old_pct']:+.2f}%` (old) -> **`{agg['f4_a_min_new_pct']:+.2f}%` to `{agg['f4_a_max_new_pct']:+.2f}%`** (new).",
        f"- **Gate G2 causal `F5a` capture ratio (primary cross-year-feasible stack; F5a was trained as a residual policy around the original F6 baseline and was not retrained around the S4.7 baselines — capture after retraining was not tested)**:",
        f"  - Original-year 6-case mean (`F4_A_replay` denominator, reheat-inclusive): `{g2s['orig_6_f5a_vs_f4_a_old_pct']:.1f}%` (old) -> **`{g2s['orig_6_f5a_vs_f4_a_new_pct']:.1f}%`** (new) [strict selector: `{g2s['orig_6_f5a_strict_vs_f4_a_old_pct']:.1f}%` -> `{g2s['orig_6_f5a_strict_vs_f4_a_new_pct']:.1f}%`; `F5b`: `{g2s['orig_6_f5b_vs_f4_a_old_pct']:.1f}%` -> `{g2s['orig_6_f5b_vs_f4_a_new_pct']:.1f}%`].",
        f"  - Original-year 6-case mean (`F4_B_selected` denominator, reheat-inclusive): `{g2s['orig_6_f5a_vs_f4_sel_old_pct']:.1f}%` (old) -> **`{g2s['orig_6_f5a_vs_f4_sel_new_pct']:.1f}%`** (new) [strict selector: `{g2s['orig_6_f5a_strict_vs_f4_sel_old_pct']:.1f}%` -> `{g2s['orig_6_f5a_strict_vs_f4_sel_new_pct']:.1f}%`; `F5b`: `{g2s['orig_6_f5b_vs_f4_sel_old_pct']:.1f}%` -> `{g2s['orig_6_f5b_vs_f4_sel_new_pct']:.1f}%`].",
        f"  - Original-year 6-case mean (**no-reheat** Layer B reference using lowest no-reheat feasible baselines, `F4_A_replay` denominator): `{g2s['orig_6_no_reheat_f5a_vs_f4_a_old_pct']:.1f}%` (old) -> **`{nr_g2_orig_val:.1f}%`** (new — {nr_g2_thresh_note}; combined with `guangzhou/paper` TMYx at `{gz_paper_xyear_cap:.1f}%`, Gate G2 should not be described as passing robustly across all accounting conventions).",
        f"  - Cross-year TMYx 4-case mean (`F4_A_replay` denominator, reheat-inclusive): `{g2s['xyear_4_f5a_vs_f4_a_old_pct']:.1f}%` (old) -> **`{g2s['xyear_4_f5a_vs_f4_a_new_pct']:.1f}%`** (new) [no-reheat ref using lowest no-reheat feasible baselines: `{g2s['xyear_4_no_reheat_f5a_vs_f4_a_old_pct']:.1f}%` -> **`{g2s['xyear_4_no_reheat_f5a_vs_f4_a_new_pct']:.1f}%`**].",
        f"  - Cross-year TMYx 4-case mean (`F4_B_selected` denominator, reheat-inclusive): `{g2s['xyear_4_f5a_vs_f4_sel_old_pct']:.1f}%` (old) -> **`{g2s['xyear_4_f5a_vs_f4_sel_new_pct']:.1f}%`** (new).",
        f"- **S4.3 Load flexibility (no-reheat protocol matching S4.3, using lowest no-reheat feasible static baseline per group)**:",
        f"  - **Guangzhou `modern/paper`**: static baseline shifts from `{gz_p['old_f6_flex']['eui_no_reheat_kwh_m2']:.2f}` to **`{gz_p['new_f6_flex']['eui_no_reheat_kwh_m2']:.2f} kWh/m²`** (`{gz_p['new_baseline_winner_id']}`; reheat-opt ref `{gz_p['reheat_opt_f6_flex_ref']['eui_no_reheat_kwh_m2']:.2f}`), flat-eq TOU cost `{gz_p['old_f6_flex']['var_cost_per_m2']:.2f}` -> **`{gz_p['new_f6_flex']['var_cost_per_m2']:.2f}`**, on-peak electricity `{gz_p['old_f6_flex']['on_peak_kwh_m2']:.2f}` -> **`{gz_p['new_f6_flex']['on_peak_kwh_m2']:.2f} kWh/m²`**, mean monthly on-peak peak power `{gz_p['old_f6_flex']['mean_monthly_on_peak_w_m2']:.2f}` -> **`{gz_p['new_f6_flex']['mean_monthly_on_peak_w_m2']:.2f} W/m²`**.",
        f"  - **Guangzhou `modern/panel_painting` (`RH >= 15%`)**: static baseline shifts from `{gz_pan_s43['old_f6_flex']['eui_no_reheat_kwh_m2']:.2f}` to **`{gz_pan_s43['new_f6_flex']['eui_no_reheat_kwh_m2']:.2f} kWh/m²`** (`{gz_pan_s43['new_baseline_winner_id']}`; reheat-opt ref `{gz_pan_s43['reheat_opt_f6_flex_ref']['eui_no_reheat_kwh_m2']:.2f}`).",
        f"  - **Tampa `modern/paper`**: static baseline shifts from `{tpa_p_s43['old_f6_flex']['eui_no_reheat_kwh_m2']:.2f}` to **`{tpa_p_s43['new_f6_flex']['eui_no_reheat_kwh_m2']:.2f} kWh/m²`** (`{tpa_p_s43['new_baseline_winner_id']}`; reheat-opt ref `{tpa_p_s43['reheat_opt_f6_flex_ref']['eui_no_reheat_kwh_m2']:.2f}`), reducing `F5a_cost_gst` GST cost saving from `{tpa_p_f5a_gst['cost_saving_vs_old_pct']:+.1f}%` to **`{tpa_p_f5a_gst['cost_saving_vs_new_pct']:+.1f}%`** (on-peak kWh saving `{tpa_p_f5a_gst['on_peak_saving_vs_old_pct']:+.1f}%` -> **`{tpa_p_f5a_gst['on_peak_saving_vs_new_pct']:+.1f}%`**) and `F5a_cost_gsdt` GSDT cost / OGE CO2e saving to **`{tpa_p_f5a_gsdt['gsdt_saving_vs_new_pct']:+.1f}%`** / **`{tpa_p_f5a_gsdt['co2e_saving_vs_new_pct']:+.1f}%`**.",
        f"  - **Tampa `modern/panel_painting`**: static baseline shifts from `{tpa_pan_s43['old_f6_flex']['eui_no_reheat_kwh_m2']:.2f}` to **`{tpa_pan_s43['new_f6_flex']['eui_no_reheat_kwh_m2']:.2f} kWh/m²`** (`{tpa_pan_s43['new_baseline_winner_id']}`; reheat-opt ref `{tpa_pan_s43['reheat_opt_f6_flex_ref']['eui_no_reheat_kwh_m2']:.2f}`).",
        "",
        "## 2. All 18 Original-Year + 4 New-Year TMYx Static Baselines (Old vs New)",
        "",
        "| Year | Climate | Tier | Profile | RH Floor | Orig Reheat (No-RH) | New Reheat (No-RH) | Delta Reheat | New Source | viol_B | ATL% | LM_B | MaxSR_B | F4_A Old→New | F4_Sel Old→New |",
        "|---|---|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|",
    ]

    ordered_keys = [
        f"{c}__{t}__{p}__orig" for c in HOT_HUMID_CLIMATES for t in TIERS for p in S47_PROFILES
    ] + [f"{c}__modern__{p}__tmyx" for c, p in S42B_CASES]

    for gkey in ordered_keys:
        g = data["groups"][gkey]
        ob = g["orig_baseline"]
        nb = g["new_baseline"]
        fr = g["f4_recomputed"]
        d_rh = nb["eui_b_kwh_m2"] - ob["eui_b_kwh_m2"]
        sr_s = "—" if g["profile"] == "paper" else f"{nb['max_sr_b']:.3f}"
        src_cid = nb["candidate_id"]
        src_disp = f"`{src_cid}`†" if src_cid.endswith("_a") else f"`{src_cid}`"
        lines.append(
            f"| {g['year_tag']} | {g['climate']} | {g['tier']} | {g['profile']} | ≥{g['rh_floor_percent']:.0f}% "
            f"| {ob['eui_b_kwh_m2']:.2f} ({ob['eui_b_no_reheat_kwh_m2']:.2f}) "
            f"| **{nb['eui_b_kwh_m2']:.2f}** ({nb['eui_b_no_reheat_kwh_m2']:.2f}) "
            f"| {fmt_signed_delta(d_rh)} "
            f"| {src_disp} "
            f"| {nb['viol_b']:.4f} | {nb['atl_pct']:.1f}% | {nb['lm_b']:.3f} | {sr_s} "
            f"| {fr['f4_a_replay_vs_old_pct']:+.2f}%→**{fr['f4_a_replay_vs_new_pct']:+.2f}%** "
            f"| {fr['f4_b_selected_vs_old_pct']:+.2f}%→**{fr['f4_b_selected_vs_new_pct']:+.2f}%** |"
        )

    lines.extend(
        [
            "",
            f"> **Table 2 notes**: (1) `†` marks a candidate taken from S4.1's Layer A band (`derived_band_a`, without S4.1 Layer B M3) that passed verbatim on EnergyPlus Layer B (`viol_B = 0.0000`, `ATL = 100.0%`). (2) For `guangzhou/modern/panel_painting` (orig & TMYx), both static candidates and the compared F4/F5a controllers enforce `RH_lo >= 30%` (S4.5 Module 3b; old orig baseline `{gz_mod_pan_old_eui:.2f} kWh/m²`, `F4_B_selected` `{gz_mod_pan_old_f4_sel:+.2f}%`, rather than the retired `RH >= 15%` S4.5 Table 1 value `{gz_rh15_old_eui:.2f} kWh/m²` / `{gz_rh15_old_f4_sel:+.2f}%`). For `guangzhou/historic/panel_painting` and `guangzhou/retrofitted/panel_painting`, both static candidates and the compared F4 trajectories use `RH_lo >= 15%`.",
            "",
            "## 3. Gate G2 Capture Ratios: Original-Year 6 Cases & New-Year 4 Cases (Old vs New Baselines)",
            "",
            "### 3.1 Original-Year 6 Cases (`modern`, Reheat-Inclusive Primary + No-Reheat Reference; Guangzhou `panel_painting` = `RH >= 30%`)",
            "",
            "| Climate | Profile | E6 Old→New | F4_A (F4_Sel) | F5a EUI | F5a Sav Old→New | Cap vs F4_A Old→New | Cap vs F4_Sel Old→New | No-RH Cap (F4_A) Old→New | Strict Cap (F4_A) Old→New | F5b Cap (F4_A) Old→New |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in data["g2_recomputed"]["orig_year_rows"]:
        fp = r["f5a_primary"]
        fs = r["f5a_strict"]
        fb = r["f5b"]
        lines.append(
            f"| {r['climate']} | {r['profile']} "
            f"| {r['e6_old_kwh_m2']:.2f}→{r['e6_new_kwh_m2']:.2f} "
            f"| {r['e4_a_replay_kwh_m2']:.2f} ({r['e4_b_selected_kwh_m2']:.2f}) "
            f"| {fp['eui_b_kwh_m2']['mean']:.2f}±{fp['eui_b_kwh_m2']['ci95_half']:.2f} "
            f"| {fp['saving_vs_old_pct']['mean']:+.1f}%→{fp['saving_vs_new_pct']['mean']:+.1f}% "
            f"| {fp['capture_vs_f4_a_old_pct']['mean']:.1f}%→**{fp['capture_vs_f4_a_new_pct']['mean']:.1f}%** (±{fp['capture_vs_f4_a_new_pct']['ci95_half']:.1f}) "
            f"| {fp['capture_vs_f4_sel_old_pct']['mean']:.1f}%→**{fp['capture_vs_f4_sel_new_pct']['mean']:.1f}%** (±{fp['capture_vs_f4_sel_new_pct']['ci95_half']:.1f}) "
            f"| {fp['capture_no_reheat_vs_f4_a_old_pct']['mean']:.1f}%→{fp['capture_no_reheat_vs_f4_a_new_pct']['mean']:.1f}% "
            f"| {fs['capture_vs_f4_a_old_pct']['mean']:.1f}%→{fs['capture_vs_f4_a_new_pct']['mean']:.1f}% "
            f"| {fb['capture_vs_f4_a_old_pct']['mean']:.1f}%→{fb['capture_vs_f4_a_new_pct']['mean']:.1f}% |"
        )
    lines.append(
        f"| **6-case mean** | **all** | — | — | — | — "
        f"| **{g2s['orig_6_f5a_vs_f4_a_old_pct']:.1f}%→{g2s['orig_6_f5a_vs_f4_a_new_pct']:.1f}%** "
        f"| **{g2s['orig_6_f5a_vs_f4_sel_old_pct']:.1f}%→{g2s['orig_6_f5a_vs_f4_sel_new_pct']:.1f}%** "
        f"| **{g2s['orig_6_no_reheat_f5a_vs_f4_a_old_pct']:.1f}%→{g2s['orig_6_no_reheat_f5a_vs_f4_a_new_pct']:.1f}%** "
        f"| {g2s['orig_6_f5a_strict_vs_f4_a_old_pct']:.1f}%→{g2s['orig_6_f5a_strict_vs_f4_a_new_pct']:.1f}% "
        f"| {g2s['orig_6_f5b_vs_f4_a_old_pct']:.1f}%→{g2s['orig_6_f5b_vs_f4_a_new_pct']:.1f}% |"
    )

    lines.extend(
        [
            "",
            "### 3.2 Cross-Year TMYx 4 Cases (`modern`, Zero-Retrain F5a, Reheat-Inclusive Primary + No-Reheat Reference)",
            "",
            "| Climate | Profile | E6_new Old→New | F4_A (F4_Sel) | F5a EUI | F5a Sav Old→New | Cap vs F4_A Old→New | Cap vs F4_Sel Old→New | No-RH Cap (F4_A) Old→New | Zero-Viol Seeds |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in data["g2_recomputed"]["cross_year_rows"]:
        fx = r["f5a_xyear"]
        lines.append(
            f"| {r['climate']} | {r['profile']} "
            f"| {r['e6_old_kwh_m2']:.2f}→{r['e6_new_kwh_m2']:.2f} "
            f"| {r['e4_a_replay_kwh_m2']:.2f} ({r['e4_b_selected_kwh_m2']:.2f}) "
            f"| {fx['eui_b_kwh_m2']['mean']:.2f}±{fx['eui_b_kwh_m2']['ci95_half']:.2f} "
            f"| {fx['saving_vs_old_pct']['mean']:+.1f}%→{fx['saving_vs_new_pct']['mean']:+.1f}% "
            f"| {fx['capture_vs_f4_a_old_pct']['mean']:.1f}%→**{fx['capture_vs_f4_a_new_pct']['mean']:.1f}%** (±{fx['capture_vs_f4_a_new_pct']['ci95_half']:.1f}) "
            f"| {fx['capture_vs_f4_sel_old_pct']['mean']:.1f}%→**{fx['capture_vs_f4_sel_new_pct']['mean']:.1f}%** (±{fx['capture_vs_f4_sel_new_pct']['ci95_half']:.1f}) "
            f"| {fx['capture_no_reheat_vs_f4_a_old_pct']['mean']:.1f}%→{fx['capture_no_reheat_vs_f4_a_new_pct']['mean']:.1f}% "
            f"| {fx['zero_viol_seeds']} / 5 |"
        )
    lines.append(
        f"| **4-case mean** | **subtropical TMYx** | — | — | — | — "
        f"| **{g2s['xyear_4_f5a_vs_f4_a_old_pct']:.1f}%→{g2s['xyear_4_f5a_vs_f4_a_new_pct']:.1f}%** "
        f"| **{g2s['xyear_4_f5a_vs_f4_sel_old_pct']:.1f}%→{g2s['xyear_4_f5a_vs_f4_sel_new_pct']:.1f}%** "
        f"| {g2s['xyear_4_no_reheat_f5a_vs_f4_a_old_pct']:.1f}%→**{g2s['xyear_4_no_reheat_f5a_vs_f4_a_new_pct']:.1f}%** | **{xyear_zero_viol_total} / {xyear_seeds_total}** |"
    )

    lines.extend(
        [
            "",
            "> **Section 3 no-reheat note**: The `No-RH Cap (F4_A)` columns use each group's lowest **no-reheat** Layer B feasible static baseline (`eui_b_no_reheat_kwh_m2`, identical pool & RH floor) so both numerator and denominator follow the no-reheat convention.",
            "",
            "## 4. S4.3 Load Flexibility Recomputation (No-Reheat Layer B Protocol; Lowest No-Reheat Feasible Baselines)",
            "",
            "### 4.1 Guangzhou `modern/paper` (Required by S4.7 Task Card)",
            "",
            "| Strategy | EUI (No-RH) | TOU Cost (flat-eq/m²) | Cost Sav Old→New | On-Peak kWh/m² | On-Peak Sav Old→New | Mean Mo On-Peak W/m² | Mo Peak W Sav Old→New |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    of = gz_p["old_f6_flex"]
    nf = gz_p["new_f6_flex"]
    rf = gz_p.get("reheat_opt_f6_flex_ref")
    lines.append(
        f"| `F6_M3` (old S4.1/S4.3) | {of['eui_no_reheat_kwh_m2']:.2f} | {of['var_cost_per_m2']:.2f} | 0.0% | {of['on_peak_kwh_m2']:.2f} | 0.0% | {of['mean_monthly_on_peak_w_m2']:.2f} | 0.0% |"
    )
    if rf is not None:
        lines.append(
            f"| `F6_S4.7` reheat-opt ref (`{rf['winner_id']}`) | {rf['eui_no_reheat_kwh_m2']:.2f} | {rf['var_cost_per_m2']:.2f} | — | {rf['on_peak_kwh_m2']:.2f} | — | {rf['mean_monthly_on_peak_w_m2']:.2f} | — |"
        )
    lines.append(
        f"| **`F6_S4.7` no-reheat-opt (`{gz_p['new_baseline_winner_id']}`)** | **{nf['eui_no_reheat_kwh_m2']:.2f}** | **{nf['var_cost_per_m2']:.2f}** | — | **{nf['on_peak_kwh_m2']:.2f}** | — | **{nf['mean_monthly_on_peak_w_m2']:.2f}** | — |"
    )
    for sr in gz_p["strategies"]:
        lines.append(
            f"| `{sr['strategy']}` | {sr['eui_no_reheat_kwh_m2']:.2f} ({sr['eui_change_vs_new_pct']:+.1f}% vs new) "
            f"| {sr['var_cost_per_m2']:.2f} | {sr['cost_saving_vs_old_pct']:+.1f}%→**{sr['cost_saving_vs_new_pct']:+.1f}%** "
            f"| {sr['on_peak_kwh_m2']:.2f} | {sr['on_peak_saving_vs_old_pct']:+.1f}%→**{sr['on_peak_saving_vs_new_pct']:+.1f}%** "
            f"| {sr['mean_monthly_on_peak_w_m2']:.2f} | {sr['mo_on_peak_w_saving_vs_old_pct']:+.1f}%→**{sr['mo_on_peak_w_saving_vs_new_pct']:+.1f}%** |"
        )

    lines.extend(
        [
            "",
            "### 4.2 Other Three S4.3 Cases (Full Consistency Audit; Lowest No-Reheat Feasible Baselines; Guangzhou `panel_painting` at `RH >= 15%`)",
            "",
            "| Case | RH Floor | No-RH Winner (Reheat-Opt Ref) | EUI Old→New (Ref) | Cost Old→New (Ref) | On-Peak kWh/m² Old→New | Mean Mo On-Peak W/m² Old→New | Key Flex Strategy Cost/Peak Sav (Old→New) |",
            "|---|---:|---|---:|---:|---:|---:|---|",
        ]
    )
    for ckey in ("guangzhou__panel_painting", "tampa__panel_painting", "tampa__paper"):
        cr = data["s43_recomputed"][ckey]
        o2, n2 = cr["old_f6_flex"], cr["new_f6_flex"]
        r2 = cr.get("reheat_opt_f6_flex_ref")
        ref_id = f" (`{r2['winner_id']}`)" if r2 is not None else ""
        ref_eui = f" ({r2['eui_no_reheat_kwh_m2']:.2f})" if r2 is not None else ""
        ref_cost = f" ({r2['var_cost_per_m2']:.2f})" if r2 is not None else ""
        key_strat = next(
            (s for s in cr["strategies"] if s["strategy"] in ("F5a_cost_gd", "F5a_cost_gst")),
            cr["strategies"][0],
        )
        lines.append(
            f"| `{ckey}` | ≥{cr['rh_floor_percent']:.0f}% | `{cr['new_baseline_winner_id']}`{ref_id} "
            f"| {o2['eui_no_reheat_kwh_m2']:.2f}→**{n2['eui_no_reheat_kwh_m2']:.2f}**{ref_eui} "
            f"| {o2['var_cost_per_m2']:.2f}→**{n2['var_cost_per_m2']:.2f}**{ref_cost} "
            f"| {o2['on_peak_kwh_m2']:.2f}→**{n2['on_peak_kwh_m2']:.2f}** "
            f"| {o2['mean_monthly_on_peak_w_m2']:.2f}→**{n2['mean_monthly_on_peak_w_m2']:.2f}** "
            f"| `{key_strat['strategy']}` cost {key_strat['cost_saving_vs_old_pct']:+.1f}%→**{key_strat['cost_saving_vs_new_pct']:+.1f}%**, "
            f"on-peak {key_strat['on_peak_saving_vs_old_pct']:+.1f}%→**{key_strat['on_peak_saving_vs_new_pct']:+.1f}%** |"
        )

    gz_rh15_nr_win = gz_pan_rh15["new_baseline_no_reheat"]
    lines.extend(
        [
            "",
            f"> **S4.3 Guangzhou `panel_painting` (`RH >= 15%` audit detail)**: Because S4.3 dynamic controllers were optimized/trained with `RH >= 15%` (prior to S4.5), a dedicated `RH >= 15%` audit (`{gz_pan_rh15['group_key']}`) was run over the identical candidate pool + supplementary search: original S4.1 baseline `{gz_pan_rh15['orig_baseline']['eui_b_kwh_m2']:.2f}` reheat (`{gz_pan_rh15['orig_baseline']['eui_b_no_reheat_kwh_m2']:.2f}` no-reheat) -> reheat-optimal `{gz_pan_rh15['new_baseline']['candidate_id']}` at `{gz_pan_rh15['new_baseline']['eui_b_kwh_m2']:.2f}` reheat (`{gz_pan_rh15['new_baseline']['eui_b_no_reheat_kwh_m2']:.2f}` no-reheat); no-reheat-optimal `{gz_rh15_nr_win['candidate_id']}` at **`{gz_rh15_nr_win['eui_b_no_reheat_kwh_m2']:.2f}` no-reheat** (`{gz_rh15_nr_win['eui_b_kwh_m2']:.2f}` reheat, `viol_B = {gz_rh15_nr_win['viol_b']:.4f}`, `ATL = {gz_rh15_nr_win['atl_pct']:.1f}%`).",
            "",
            "| Guangzhou `panel_painting` (`RH >= 15%`) Strategy | EUI (No-RH) | TOU Cost (flat-eq/m²) | Cost Sav Old→New | On-Peak kWh/m² | On-Peak Sav Old→New | Mean Mo On-Peak W/m² | Mo Peak W Sav Old→New |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    op = gz_pan_s43["old_f6_flex"]
    np_f = gz_pan_s43["new_f6_flex"]
    rp_f = gz_pan_s43.get("reheat_opt_f6_flex_ref")
    lines.append(
        f"| `F6_M3` (old S4.1/S4.3, `RH>=15%`) | {op['eui_no_reheat_kwh_m2']:.2f} | {op['var_cost_per_m2']:.2f} | 0.0% | {op['on_peak_kwh_m2']:.2f} | 0.0% | {op['mean_monthly_on_peak_w_m2']:.2f} | 0.0% |"
    )
    if rp_f is not None:
        lines.append(
            f"| `F6_S4.7` reheat-opt ref (`{rp_f['winner_id']}`, `RH>=15%`) | {rp_f['eui_no_reheat_kwh_m2']:.2f} | {rp_f['var_cost_per_m2']:.2f} | — | {rp_f['on_peak_kwh_m2']:.2f} | — | {rp_f['mean_monthly_on_peak_w_m2']:.2f} | — |"
        )
    lines.append(
        f"| **`F6_S4.7` no-reheat-opt (`{gz_pan_s43['new_baseline_winner_id']}`, `RH>=15%`)** | **{np_f['eui_no_reheat_kwh_m2']:.2f}** | **{np_f['var_cost_per_m2']:.2f}** | — | **{np_f['on_peak_kwh_m2']:.2f}** | — | **{np_f['mean_monthly_on_peak_w_m2']:.2f}** | — |"
    )
    for sr in gz_pan_s43["strategies"]:
        lines.append(
            f"| `{sr['strategy']}` | {sr['eui_no_reheat_kwh_m2']:.2f} ({sr['eui_change_vs_new_pct']:+.1f}% vs new) "
            f"| {sr['var_cost_per_m2']:.2f} | {sr['cost_saving_vs_old_pct']:+.1f}%→**{sr['cost_saving_vs_new_pct']:+.1f}%** "
            f"| {sr['on_peak_kwh_m2']:.2f} | {sr['on_peak_saving_vs_old_pct']:+.1f}%→**{sr['on_peak_saving_vs_new_pct']:+.1f}%** "
            f"| {sr['mean_monthly_on_peak_w_m2']:.2f} | {sr['mo_on_peak_w_saving_vs_old_pct']:+.1f}%→**{sr['mo_on_peak_w_saving_vs_new_pct']:+.1f}%** |"
        )

    lines.extend(
        [
            "",
            "### 4.3 Tampa `modern` GSDT Demand Cost & OGE Carbon Recomputation (Old vs New No-Reheat Baselines)",
            "",
            "| Case | Baseline | EUI (No-RH) | GST Cost ($/m²) | GSDT Cost ($/m²) | OGE CO2e (kg/m²) | On-Peak kWh/m² | Mean Mo On-Peak W/m² |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for ckey in ("tampa__panel_painting", "tampa__paper"):
        cr = data["s43_recomputed"][ckey]
        ob, nb, rb = cr["old_f6_flex"], cr["new_f6_flex"], cr.get("reheat_opt_f6_flex_ref")
        lines.append(
            f"| `{ckey}` | `F6_M3` (old) | {ob['eui_no_reheat_kwh_m2']:.2f} | {ob['var_cost_per_m2']:.2f} "
            f"| {ob.get('gsdt_var_plus_dem_per_m2', 0.0):.2f} | {ob.get('co2e_kg_per_m2', 0.0):.2f} "
            f"| {ob['on_peak_kwh_m2']:.2f} | {ob['mean_monthly_on_peak_w_m2']:.2f} |"
        )
        if rb is not None:
            lines.append(
                f"| `{ckey}` | reheat-opt ref (`{rb['winner_id']}`) | {rb['eui_no_reheat_kwh_m2']:.2f} | {rb['var_cost_per_m2']:.2f} "
                f"| {rb.get('gsdt_var_plus_dem_per_m2', 0.0):.2f} | {rb.get('co2e_kg_per_m2', 0.0):.2f} "
                f"| {rb['on_peak_kwh_m2']:.2f} | {rb['mean_monthly_on_peak_w_m2']:.2f} |"
            )
        lines.append(
            f"| `{ckey}` | **no-reheat-opt (`{cr['new_baseline_winner_id']}`)** | **{nb['eui_no_reheat_kwh_m2']:.2f}** "
            f"| **{nb['var_cost_per_m2']:.2f}** | **{nb.get('gsdt_var_plus_dem_per_m2', 0.0):.2f}** "
            f"| **{nb.get('co2e_kg_per_m2', 0.0):.2f}** | **{nb['on_peak_kwh_m2']:.2f}** | **{nb['mean_monthly_on_peak_w_m2']:.2f}** |"
        )
    lines.extend(
        [
            "",
            "| Case | Strategy | GST Cost Sav Old→New | GSDT Cost Sav Old→New | OGE CO2e Sav Old→New | On-Peak kWh Sav Old→New |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for ckey in ("tampa__panel_painting", "tampa__paper"):
        cr = data["s43_recomputed"][ckey]
        for sr in cr["strategies"]:
            lines.append(
                f"| `{ckey}` | `{sr['strategy']}` "
                f"| {sr['cost_saving_vs_old_pct']:+.1f}%→**{sr['cost_saving_vs_new_pct']:+.1f}%** "
                f"| {sr.get('gsdt_saving_vs_old_pct', 0.0):+.1f}%→**{sr.get('gsdt_saving_vs_new_pct', 0.0):+.1f}%** "
                f"| {sr.get('co2e_saving_vs_old_pct', 0.0):+.1f}%→**{sr.get('co2e_saving_vs_new_pct', 0.0):+.1f}%** "
                f"| {sr['on_peak_saving_vs_old_pct']:+.1f}%→**{sr['on_peak_saving_vs_new_pct']:+.1f}%** |"
            )

    lines.extend(
        [
            "",
            "## 5. S4.4 `ach_0.22_mod` Deterministic Reproduction Verification",
            "",
            "| Case | S4.4 Recorded A EUI | Reproduced A EUI | S4.4 Recorded B (No-RH) | Reproduced B (No-RH) | Reproduced B (Reheat) | Abs Diff B (No-RH) |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for k, v in data["s44_reproduction_check"].items():
        lines.append(
            f"| `{k}` | {v['s44_recorded_eui_a']:.2f} | {v['reproduced_eui_a']:.2f} "
            f"| {v['s44_recorded_eui_b_no_reheat']:.2f} | {v['reproduced_eui_b_no_reheat']:.2f} "
            f"| {v['reproduced_eui_b_reheat']:.2f} | {v['abs_diff_b_no_reheat']:.4f} |"
        )

    lines.extend(
        [
            "",
            "## 6. Candidate-Level Audit Summary (Feasible Candidate Counts & Top-2 per Group)",
            "",
            "| Group | Total Cands | Feasible | Best Step-2 (Existing) | Best Step-3 (Supp) | Selected Winner | Runner-Up Feasible |",
            "|---|---:|---:|---|---|---|---|",
        ]
    )
    for gkey in ordered_keys:
        g = data["groups"][gkey]
        cands = g["candidates"]
        feas = sorted(
            [c for c in cands if is_candidate_feasible(c)],
            key=lambda c: (float(c["eui_b_kwh_m2"]), float(c["viol_b"])),
        )
        step2_feas = [c for c in feas if not str(c["candidate_id"]).startswith("supp_")]
        step3_feas = [c for c in feas if str(c["candidate_id"]).startswith("supp_")]
        win_c = g["new_baseline"]
        others = [c for c in feas if c["candidate_id"] != win_c["candidate_id"]]
        b2 = f"`{step2_feas[0]['candidate_id']}` ({step2_feas[0]['eui_b_kwh_m2']:.2f})" if step2_feas else "none"
        b3 = f"`{step3_feas[0]['candidate_id']}` ({step3_feas[0]['eui_b_kwh_m2']:.2f})" if step3_feas else "none"
        win_tag = f"`{win_c['candidate_id']}`†" if win_c["candidate_id"].endswith("_a") else f"`{win_c['candidate_id']}`"
        win = f"**{win_tag} ({win_c['eui_b_kwh_m2']:.2f})**"
        rup = f"`{others[0]['candidate_id']}` ({others[0]['eui_b_kwh_m2']:.2f})" if others else "—"
        lines.append(f"| `{gkey}` | {len(cands)} | {len(feas)} | {b2} | {b3} | {win} | {rup} |")

    lines.extend(
        [
            "",
            "### 6.1 Cross-Year Transfer of Original-Year Baselines to Recent-Decade TMYx (All 4 Subtropical Modern Groups)",
            "",
            "| Climate | Profile | Old Orig Baseline on TMYx | Old `viol_B` (Status) | New S4.7 Orig Baseline on TMYx | New `viol_B` (Status) | New TMYx `LM_B` / `MaxSR_B` |",
            "|---|---|---|---:|---|---:|---:|",
        ]
    )
    for mr in mig["rows"]:
        old_st = "feasible" if mr["old_on_tmyx_feasible"] else "**violates**"
        new_st = "feasible" if mr["new_on_tmyx_feasible"] else "**violates**"
        sr_m = "—" if mr["profile"] == "paper" else f"{mr['new_on_tmyx_max_sr_b']:.3f}"
        lines.append(
            f"| {mr['climate']} | {mr['profile']} "
            f"| `{mr['old_orig_id']}` ({mr['old_on_tmyx_eui_b_kwh_m2']:.2f}) | {mr['old_on_tmyx_viol_b']:.4f} ({old_st}) "
            f"| `{mr['new_orig_id']}` ({mr['new_on_tmyx_eui_b_kwh_m2']:.2f}) | {mr['new_on_tmyx_viol_b']:.4f} ({new_st}) "
            f"| {mr['new_on_tmyx_lm_b']:.3f} / {sr_m} |"
        )
    lines.extend(
        [
            "",
            f"- **Transfer finding**: Across all 4 subtropical `modern` cases, old single-year baselines violate on **{mig['n_old_violating']} / {mig['n_total']}** groups when transferred verbatim to recent-decade TMYx, whereas the tighter S4.7 single-year baselines violate on **{mig['n_new_violating']} / {mig['n_total']}** groups (lower single-year static EUI leaves less cross-year margin). Note that S4.4's `11 / 24` cross-year violation count used the original S4.1 envelopes.",
            "",
            "### 6.2 Reheat-Inclusive vs No-Reheat Cross-Profile Diagnostics (Data-Driven)",
            "",
            f"- **Historic/retrofitted reheat effect**: Across `historic` and `retrofitted` original-year cells, the S4.1 `wooden_sculpture` and `mixed_organic` bands have winter/spring/autumn `RH_lo` spanning `{diag['his_ret_wood_mix_rh_lo_min_pct']:.0f}%`–`{diag['his_ret_wood_mix_rh_lo_max_pct']:.0f}%` and incur `{diag['his_ret_wood_mix_reheat_eui_min_kwh_m2']:.1f}`–`{diag['his_ret_wood_mix_reheat_eui_max_kwh_m2']:.1f} kWh/m²` of direct reheat electricity (`{diag['his_ret_wood_mix_total_gap_min_kwh_m2']:.1f}`–`{diag['his_ret_wood_mix_total_gap_max_kwh_m2']:.1f} kWh/m²` total reheat-inclusive minus no-reheat gap, likely associated with higher winter/shoulder `RH_lo` and tighter `RH_hi` ceilings in leaky envelopes). For example, `tampa/historic/mixed_organic` (`{diag['tampa_historic_mixed_no_reheat_kwh_m2']:.2f} kWh/m²` no-reheat) rises to `{diag['tampa_historic_mixed_reheat_kwh_m2']:.2f} kWh/m²` with reheat, well above audited `panel_painting` (`{diag['tampa_historic_panel_reheat_kwh_m2']:.2f}`) and `paper` (`{diag['tampa_historic_paper_reheat_kwh_m2']:.2f}`).",
            f"- **Cross-profile EUI check**: After S4.7, the audited `panel_painting` baseline has strictly lower reheat-inclusive EUI than `paper` in `{diag['n_cells_panel_lt_paper']} / {diag['n_cells_total']}` `(climate, tier, year)` cells, and the S4.1 `mixed_organic` band evaluated on `paper` is strictly higher than the audited `paper` baseline in `{diag['n_orig_cells_s41_mixed_gt_paper_new']} / 9` original-year cells and equal in `{diag['n_orig_cells_s41_mixed_eq_paper_new']} / 9` cells (all three Singapore tiers, where S4.1 `mixed_organic` and `paper` share the identical band).",
            "",
            "## 7. Provenance & Methodology Notes",
            "",
            "- **Weather files (EPW SHA-256)**:",
        ]
    )
    for ek, ev in data["epw_registry"].items():
        lines.append(f"  - `{ek}`: `{ev['filename']}` (SHA-256: `{ev['sha256']}`)")
    lines.extend(
        [
            "- **No re-optimization / no retraining**: Per S4.7 protocol, all F4 and F5a trajectories remain bit-for-bit identical to S4.5 (`results_summary/S4.5/g3_results.json`), and all S4.3 dynamic strategies remain identical to `results_summary/S4.3/flexibility_results.json`. F5a was trained as a residual policy around the original S4.1/S4.5 `F6_M3` anchor and was not retrained around the S4.7 baselines; capture ratios after retraining around the new baselines were not tested.",
            "- **Unchanged tasks**: S4.5b, S4.5c (note original `F6_M3` anchor in manuscript), and S4.6 (2050 envelopes already self-consistent across profiles) are not re-run per S4.7 task card.",
            "",
        ]
    )
    out_path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Main Orchestrator
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="Run Task S4.7 Static Baseline Audit on Layer B.")
    parser.add_argument("--workers", type=int, default=16, help="Parallel worker processes.")
    parser.add_argument("--cache-path", type=str, default="/mnt/e/lzt/s47_cache/s47_cache.json")
    parser.add_argument("--s45-r2-cache", type=str, default="/mnt/e/lzt/s45_cache/s45_r2_cache.json")
    parser.add_argument("--out-dir", type=str, default=str(REPO_ROOT / "results_summary" / "S4.7"))
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = Path(args.cache_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    cache: dict[str, Any] = {}
    if cache_path.is_file():
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    cache.setdefault("s44_ach022", {})
    cache.setdefault("unique_band_evals", {})
    cache.setdefault("supp_searches", {})
    cache.setdefault("s43_flex_evals", {})

    def _save_cache() -> None:
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, indent=2), encoding="utf-8")
        tmp.replace(cache_path)

    # Load authoritative S4.1, S4.2b, S4.3, S4.4, S4.5 JSONs
    s41_data = json.loads((REPO_ROOT / "results_summary" / "S4.1" / "matrix_results.json").read_text(encoding="utf-8"))
    s42b_data = json.loads((REPO_ROOT / "results_summary" / "S4.2b" / "cross_year_results.json").read_text(encoding="utf-8"))
    s43_data = json.loads((REPO_ROOT / "results_summary" / "S4.3" / "flexibility_results.json").read_text(encoding="utf-8"))
    s44_data = json.loads((REPO_ROOT / "results_summary" / "S4.4" / "sensitivity_results.json").read_text(encoding="utf-8"))
    s45_data = json.loads((REPO_ROOT / "results_summary" / "S4.5" / "g3_results.json").read_text(encoding="utf-8"))
    s45_r2_cache_path = Path(args.s45_r2_cache)
    s45_r2_cache = json.loads(s45_r2_cache_path.read_text(encoding="utf-8")) if s45_r2_cache_path.is_file() else None

    epw_orig = discover_s41_epws()
    epw_tmyx = discover_s42b_epws()
    epw_registry = {
        **{f"{c}_orig": {"filename": epw_orig[c].name, "sha256": _file_sha256(epw_orig[c])} for c in HOT_HUMID_CLIMATES},
        **{f"{c}_tmyx": {"filename": epw_tmyx[c].name, "sha256": _file_sha256(epw_tmyx[c])} for c in ("tampa", "guangzhou")},
    }

    # ------------------------------------------------------------------
    # Stage 0: Deterministically reproduce S4.4 Module 4 ach_0.22_mod bands
    # ------------------------------------------------------------------
    s44_jobs = []
    for clim in ("guangzhou", "tampa"):
        for prof in S47_PROFILES:
            sk = f"{clim}__{prof}"
            if sk not in cache["s44_ach022"]:
                s44_jobs.append({"key": sk, "climate": clim, "profile": prof, "epw_path": str(epw_orig[clim])})
    if s44_jobs:
        print(f"[S4.7 Stage 0] Reproducing {len(s44_jobs)} S4.4 ach_0.22_mod F6 bands...", flush=True)
        with ProcessPoolExecutor(max_workers=min(args.workers, len(s44_jobs))) as ex:
            futs = [ex.submit(_worker_reproduce_s44_ach022, j) for j in s44_jobs]
            for fut in as_completed(futs):
                sk, res = fut.result()
                cache["s44_ach022"][sk] = res
        _save_cache()

    s44_repro_check: dict[str, Any] = {}
    for clim in ("guangzhou", "tampa"):
        for prof in S47_PROFILES:
            sk = f"{clim}__{prof}"
            rec_s44 = s44_data["module4_infiltration_vs_uvalue"][f"m4__{clim}__{prof}__infiltration__ach_0.22_mod"]
            rep_s44 = cache["s44_ach022"][sk]
            diff_b = abs(float(rep_s44[prof]["eui_b_no_reheat_kwh_m2"]) - float(rec_s44["f6_b"]["eui_b_kwh_m2"]))
            assert diff_b < 0.05, f"S4.4 ach_0.22_mod mismatch on {sk}: diff_b={diff_b}"
            s44_repro_check[sk] = {
                "s44_recorded_eui_a": float(rec_s44["f6_eui_a"]),
                "reproduced_eui_a": float(rep_s44["f6_eui_a"]),
                "s44_recorded_eui_b_no_reheat": float(rec_s44["f6_b"]["eui_b_kwh_m2"]),
                "reproduced_eui_b_no_reheat": float(rep_s44[prof]["eui_b_no_reheat_kwh_m2"]),
                "reproduced_eui_b_reheat": float(rep_s44[prof]["eui_b_kwh_m2"]),
                "abs_diff_b_no_reheat": round(diff_b, 6),
            }
            print(
                f"  [S4.4-Verify] {sk:26s}: S4.4_B_nr={rec_s44['f6_b']['eui_b_kwh_m2']:.2f} "
                f"vs Repro={rep_s44[prof]['eui_b_no_reheat_kwh_m2']:.2f} (Reheat={rep_s44[prof]['eui_b_kwh_m2']:.2f})",
                flush=True,
            )

    # ------------------------------------------------------------------
    # Stage 1 & 2 (Original Year 18 groups + dedicated S4.3 GZ panel RH>=15% audit):
    # Collect existing candidates & evaluate on Layer B
    # ------------------------------------------------------------------
    def _build_orig_candidates(
        clim: str, tier: str, prof: str, *, rh_floor_override: float | None = None
    ) -> list[dict[str, Any]]:
        rh_floor = float(rh_floor_override) if rh_floor_override is not None else required_rh_floor_percent(clim, tier, prof)
        raw_cands: list[tuple[str, str, dict[str, Any]]] = []
        for cp in ORGANIC_CANDIDATE_PROFILES:
            r_s41 = s41_data["f6_matrix"][f"{clim}__{tier}__{cp}"]
            if r_s41.get("derived_band_m3") is not None:
                raw_cands.append((f"s41_{cp}_m3", f"S4.1 {cp} F6_M3", r_s41["derived_band_m3"]))
            else:
                raw_cands.append((f"s41_{cp}_a", f"S4.1 {cp} F6_A (no M3 in S4.1)", r_s41["derived_band_a"]))

        if tier == "modern" and clim in ("guangzhou", "tampa"):
            for cp in S47_PROFILES:
                raw_cands.append(
                    (
                        f"s44_{cp}_ach022",
                        f"S4.4 Module 4 {cp} ach_0.22_mod",
                        cache["s44_ach022"][f"{clim}__{cp}"]["derived_band"],
                    )
                )

        if clim == "guangzhou" and tier == "modern" and prof == "panel_painting":
            raw_cands.append(
                (
                    "s45_gz_panel_rh30",
                    "S4.5 Module 3b Guangzhou panel_painting RH>=30% (primary orig baseline)",
                    s45_data["module3b_gz_panel_rh30_retrain"]["base_band_m3_old"],
                )
            )
            raw_cands.append(
                (
                    "s45_gz_panel_rh35",
                    "S4.5 Module 5 Guangzhou panel_painting RH>=35% (M0_nom__rh35)",
                    s45_data["module5_gz_rh_floor"]["rh_floor_cases"]["M0_nom__rh35"]["derived_band_m3_old"],
                )
            )

        out: list[dict[str, Any]] = []
        for cid, desc, band in raw_cands:
            b_adj = apply_rh_floor_to_band(band, rh_floor)
            assert validate_band_rh_floor(b_adj, rh_floor)
            out.append(
                {
                    "candidate_id": cid,
                    "source_desc": desc + (f" [clamped RH>={rh_floor:.0f}%]" if rh_floor > 15.0 else ""),
                    "band": b_adj,
                    "band_key": canonical_band_key(b_adj),
                }
            )
        return out

    def _supp_cache_key(clim: str, tier: str, prof: str, year_tag: str, rh_floor: float) -> str:
        base = f"{clim}__{tier}__{prof}__{year_tag}"
        # Isolate RH>=15% supplementary searches for Guangzhou historic/retrofitted panel_painting
        # from Round-1's RH>=30% cache entries without invalidating the 19 unchanged groups.
        if clim == "guangzhou" and prof == "panel_painting" and rh_floor <= 15.0 + 1e-6:
            return f"{base}__rh15"
        return base

    def _run_unique_eval_jobs(jobs: list[dict[str, Any]], label: str) -> None:
        todo = [j for j in jobs if j["cache_key"] not in cache["unique_band_evals"]]
        # Deduplicate todo by cache_key
        dedup = {j["cache_key"]: j for j in todo}
        todo_list = list(dedup.values())
        if not todo_list:
            return
        print(f"[S4.7 {label}] Running {len(todo_list)} unique EnergyPlus Layer B evaluations...", flush=True)
        with ProcessPoolExecutor(max_workers=min(args.workers, len(todo_list))) as ex:
            futs = [ex.submit(_worker_eval_unique_band, j) for j in todo_list]
            for fut in as_completed(futs):
                ck, res = fut.result()
                cache["unique_band_evals"][ck] = res
        _save_cache()

    orig_specs: dict[str, list[dict[str, Any]]] = {}
    eval_jobs_orig: list[dict[str, Any]] = []
    for clim in HOT_HUMID_CLIMATES:
        for tier in TIERS:
            for prof in S47_PROFILES:
                gkey = f"{clim}__{tier}__{prof}__orig"
                cands = _build_orig_candidates(clim, tier, prof)
                orig_specs[gkey] = cands
                for c in cands:
                    ck = f"{clim}__{tier}__orig__{c['band_key']}"
                    eval_jobs_orig.append(
                        {"cache_key": ck, "tier": tier, "epw_path": str(epw_orig[clim]), "band": c["band"]}
                    )
    # Dedicated S4.3 Guangzhou modern panel_painting RH>=15% candidate pool (PR #32 Item 1)
    gz_mod_rh15_specs = _build_orig_candidates("guangzhou", "modern", "panel_painting", rh_floor_override=15.0)
    for c in gz_mod_rh15_specs:
        ck = f"guangzhou__modern__orig__{c['band_key']}"
        eval_jobs_orig.append(
            {"cache_key": ck, "tier": "modern", "epw_path": str(epw_orig["guangzhou"]), "band": c["band"]}
        )
    _run_unique_eval_jobs(eval_jobs_orig, "Stage 2 (Orig 18 + S4.3 GZ Panel RH15)")

    # Helper to materialize Step-2 candidate results for a group
    def _assemble_step2_cands(gkey: str, clim: str, tier: str, prof: str, year_tag: str, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for c in specs:
            ck = f"{clim}__{tier}__{year_tag}__{c['band_key']}"
            ev = cache["unique_band_evals"][ck][prof]
            out.append(
                {
                    "candidate_id": c["candidate_id"],
                    "source_desc": c["source_desc"],
                    "derived_band": c["band"],
                    **ev,
                }
            )
        return out

    # ------------------------------------------------------------------
    # Stage 3 (Original Year 18 groups + S4.3 GZ panel RH15): Supplementary A-layer coord search + B-layer M3
    # ------------------------------------------------------------------
    supp_jobs_orig: list[dict[str, Any]] = []
    orig_step2_map: dict[str, list[dict[str, Any]]] = {}
    for clim in HOT_HUMID_CLIMATES:
        for tier in TIERS:
            for prof in S47_PROFILES:
                gkey = f"{clim}__{tier}__{prof}__orig"
                rh_fl = required_rh_floor_percent(clim, tier, prof)
                sck = _supp_cache_key(clim, tier, prof, "orig", rh_fl)
                step2 = _assemble_step2_cands(gkey, clim, tier, prof, "orig", orig_specs[gkey])
                orig_step2_map[gkey] = step2
                best2 = select_best_static_baseline(step2)
                feas_bands = [c["derived_band"] for c in step2 if is_candidate_feasible(c)]
                if sck not in cache["supp_searches"]:
                    supp_jobs_orig.append(
                        {
                            "group_key": sck,
                            "climate": clim,
                            "tier": tier,
                            "profile": prof,
                            "epw_path": str(epw_orig[clim]),
                            "start_band": best2["derived_band"],
                            "start_candidate_id": best2["candidate_id"],
                            "start_eui_b": best2["eui_b_kwh_m2"],
                            "all_seed_bands": feas_bands,
                            "rh_floor_percent": rh_fl,
                        }
                    )
    # Dedicated S4.3 Guangzhou modern panel_painting RH>=15% supplementary search
    gz_mod_rh15_key = "guangzhou__modern__panel_painting__orig__rh15"
    gz_mod_rh15_step2 = _assemble_step2_cands(
        gz_mod_rh15_key, "guangzhou", "modern", "panel_painting", "orig", gz_mod_rh15_specs
    )
    best2_gz15 = select_best_static_baseline(gz_mod_rh15_step2)
    if gz_mod_rh15_key not in cache["supp_searches"]:
        supp_jobs_orig.append(
            {
                "group_key": gz_mod_rh15_key,
                "climate": "guangzhou",
                "tier": "modern",
                "profile": "panel_painting",
                "epw_path": str(epw_orig["guangzhou"]),
                "start_band": best2_gz15["derived_band"],
                "start_candidate_id": best2_gz15["candidate_id"],
                "start_eui_b": best2_gz15["eui_b_kwh_m2"],
                "all_seed_bands": [c["derived_band"] for c in gz_mod_rh15_step2 if is_candidate_feasible(c)],
                "rh_floor_percent": 15.0,
            }
        )
    if supp_jobs_orig:
        print(f"[S4.7 Stage 3 (Orig 18 + S4.3 RH15)] Running {len(supp_jobs_orig)} supplementary searches...", flush=True)
        with ProcessPoolExecutor(max_workers=min(args.workers, len(supp_jobs_orig))) as ex:
            futs = [ex.submit(_worker_supplementary_search, j) for j in supp_jobs_orig]
            for fut in as_completed(futs):
                gk, res = fut.result()
                cache["supp_searches"][gk] = res
        _save_cache()

    # Determine original-year winners first (so they can also seed the 4 new-year TMYx groups)
    orig_winners: dict[str, dict[str, Any]] = {}
    for clim in HOT_HUMID_CLIMATES:
        for tier in TIERS:
            for prof in S47_PROFILES:
                gkey = f"{clim}__{tier}__{prof}__orig"
                rh_fl = required_rh_floor_percent(clim, tier, prof)
                sck = _supp_cache_key(clim, tier, prof, "orig", rh_fl)
                all_c = list(orig_step2_map[gkey]) + list(cache["supp_searches"][sck].values())
                orig_winners[gkey] = select_best_static_baseline(all_c)

    # ------------------------------------------------------------------
    # Stage 2 & 3 (New-Year TMYx 4 groups): Same protocol
    # ------------------------------------------------------------------
    tmyx_specs: dict[str, list[dict[str, Any]]] = {}
    eval_jobs_tmyx: list[dict[str, Any]] = []
    for clim, prof in S42B_CASES:
        gkey = f"{clim}__modern__{prof}__tmyx"
        rh_floor = required_rh_floor_percent(clim, "modern", prof)
        raw_cands: list[tuple[str, str, dict[str, Any]]] = []
        # New-year S4.2b bands for same climate (both panel_painting and paper)
        for cp in S47_PROFILES:
            raw_cands.append(
                (
                    f"s42b_new_{cp}_m3",
                    f"S4.2b new-year {cp} F6_M3",
                    s42b_data["denominators"][f"{clim}__{cp}"]["derived_band_m3_new"],
                )
            )
        # All 5 same-climate modern organic S4.1 bands
        for cp in ORGANIC_CANDIDATE_PROFILES:
            raw_cands.append(
                (
                    f"s41_{cp}_m3",
                    f"S4.1 {cp} F6_M3 (orig-year band)",
                    s41_data["f6_matrix"][f"{clim}__modern__{cp}"]["derived_band_m3"],
                )
            )
        # S4.4 ach_0.22_mod bands
        for cp in S47_PROFILES:
            raw_cands.append(
                (
                    f"s44_{cp}_ach022",
                    f"S4.4 Module 4 {cp} ach_0.22_mod",
                    cache["s44_ach022"][f"{clim}__{cp}"]["derived_band"],
                )
            )
        if clim == "guangzhou" and prof == "panel_painting":
            raw_cands.append(
                (
                    "s45_gz_panel_rh30",
                    "S4.5 Module 3b Guangzhou panel_painting RH>=30% (primary new-year baseline)",
                    s45_data["module3b_gz_panel_rh30_retrain"]["base_band_m3_old"],
                )
            )
            raw_cands.append(
                (
                    "s45_gz_panel_rh35",
                    "S4.5 Module 5 Guangzhou panel_painting RH>=35% (M0_nom__rh35)",
                    s45_data["module5_gz_rh_floor"]["rh_floor_cases"]["M0_nom__rh35"]["derived_band_m3_old"],
                )
            )
        # Also include the S4.7 original-year winning band for this (clim, modern, prof)
        ow = orig_winners[f"{clim}__modern__{prof}__orig"]
        raw_cands.append(
            (
                f"s47_orig_winner_{ow['candidate_id']}",
                f"S4.7 original-year winning baseline ({ow['candidate_id']})",
                ow["derived_band"],
            )
        )

        cands_out = []
        for cid, desc, band in raw_cands:
            b_adj = apply_rh_floor_to_band(band, rh_floor)
            assert validate_band_rh_floor(b_adj, rh_floor)
            cands_out.append(
                {
                    "candidate_id": cid,
                    "source_desc": desc + (f" [clamped RH>={rh_floor:.0f}%]" if rh_floor > 15.0 else ""),
                    "band": b_adj,
                    "band_key": canonical_band_key(b_adj),
                }
            )
            ck = f"{clim}__modern__tmyx__{canonical_band_key(b_adj)}"
            eval_jobs_tmyx.append({"cache_key": ck, "tier": "modern", "epw_path": str(epw_tmyx[clim]), "band": b_adj})
        tmyx_specs[gkey] = cands_out

    _run_unique_eval_jobs(eval_jobs_tmyx, "Stage 2 (TMYx 4)")

    supp_jobs_tmyx: list[dict[str, Any]] = []
    tmyx_step2_map: dict[str, list[dict[str, Any]]] = {}
    for clim, prof in S42B_CASES:
        gkey = f"{clim}__modern__{prof}__tmyx"
        step2 = _assemble_step2_cands(gkey, clim, "modern", prof, "tmyx", tmyx_specs[gkey])
        tmyx_step2_map[gkey] = step2
        best2 = select_best_static_baseline(step2)
        feas_bands = [c["derived_band"] for c in step2 if is_candidate_feasible(c)]
        if gkey not in cache["supp_searches"]:
            supp_jobs_tmyx.append(
                {
                    "group_key": gkey,
                    "climate": clim,
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_tmyx[clim]),
                    "start_band": best2["derived_band"],
                    "start_candidate_id": best2["candidate_id"],
                    "start_eui_b": best2["eui_b_kwh_m2"],
                    "all_seed_bands": feas_bands,
                    "rh_floor_percent": required_rh_floor_percent(clim, "modern", prof),
                }
            )
    if supp_jobs_tmyx:
        print(f"[S4.7 Stage 3 (TMYx 4)] Running {len(supp_jobs_tmyx)} supplementary searches...", flush=True)
        with ProcessPoolExecutor(max_workers=min(args.workers, len(supp_jobs_tmyx))) as ex:
            futs = [ex.submit(_worker_supplementary_search, j) for j in supp_jobs_tmyx]
            for fut in as_completed(futs):
                gk, res = fut.result()
                cache["supp_searches"][gk] = res
        _save_cache()

    # ------------------------------------------------------------------
    # Stage 4: Assemble all 18 + 4 group results and recompute F4 metrics
    # ------------------------------------------------------------------
    m1 = s45_data["module1_f4_convergence"]
    m3b = s45_data["module3b_gz_panel_rh30_retrain"]
    groups_out: dict[str, dict[str, Any]] = {}

    def _get_orig_and_f4(clim: str, tier: str, prof: str, year_tag: str) -> tuple[dict[str, Any], dict[str, Any]]:
        if clim == "guangzhou" and tier == "modern" and prof == "panel_painting":
            if year_tag == "orig":
                f6b = m3b["f6_m3_rh30_orig_b"]
                f4r = m3b["f4_rh30_orig"]
                src_label = "s45_gz_panel_rh30"
            else:
                f6b = m3b["f6_m3_rh30_new_b"]
                f4r = m3b["f4_rh30_new"]
                src_label = "s45_gz_panel_rh30"
            orig_b = {
                "source_id": src_label,
                "rh_floor_percent": 30.0,
                "eui_b_kwh_m2": float(f6b["eui_b_kwh_m2"]),
                "eui_b_no_reheat_kwh_m2": float(f6b["eui_b_no_reheat_kwh_m2"]),
                "viol_b": float(f6b["viol_b"]),
                "atl_pct": float(f6b["atl_pct"]),
                "lm_b": float(f6b["lm_b"]),
                "mould_b": float(f6b["mould_b"]),
                "max_sr_b": float(f6b["max_sr_b"]),
            }
            f4_info = {
                "e4_a_replay_kwh_m2": float(f4r["e4_b_final"]["eui_b_kwh_m2"]),
                "e4_a_replay_no_reheat_kwh_m2": float(f4r["e4_b_final"]["eui_b_no_reheat_kwh_m2"]),
                "e4_b_selected_kwh_m2": float(f4r["e4_b_selected"]["eui_b_kwh_m2"]),
                "e4_b_selected_no_reheat_kwh_m2": float(f4r["e4_b_selected"]["eui_b_no_reheat_kwh_m2"]),
                "f4_b_selected_source": str(f4r.get("f4_b_selected_source", "F4_A_replay")),
            }
            return orig_b, f4_info

        m1r = m1[f"{clim}__{tier}__{prof}__{year_tag}"]
        orig_b = {
            "source_id": f"s41_{prof}_m3" if year_tag == "orig" else f"s42b_new_{prof}_m3",
            "rh_floor_percent": 15.0,
            "eui_b_kwh_m2": float(m1r["e6_b_kwh_m2"]),
            "eui_b_no_reheat_kwh_m2": float(m1r["e6_b_no_reheat_kwh_m2"]),
            "viol_b": 0.0,
            "atl_pct": 100.0,
        }
        f4_info = {
            "e4_a_replay_kwh_m2": float(m1r["e4_b_final"]["eui_b_kwh_m2"]),
            "e4_a_replay_no_reheat_kwh_m2": float(m1r["e4_b_final"]["eui_b_no_reheat_kwh_m2"]),
            "e4_b_selected_kwh_m2": float(m1r["e4_b_selected"]["eui_b_kwh_m2"]),
            "e4_b_selected_no_reheat_kwh_m2": float(m1r["e4_b_selected"]["eui_b_no_reheat_kwh_m2"]),
            "f4_b_selected_source": str(m1r.get("f4_b_selected_source", "F4_A_replay")),
        }
        return orig_b, f4_info

    for clim in HOT_HUMID_CLIMATES:
        for tier in TIERS:
            for prof in S47_PROFILES:
                gkey = f"{clim}__{tier}__{prof}__orig"
                rh_fl = required_rh_floor_percent(clim, tier, prof)
                sck = _supp_cache_key(clim, tier, prof, "orig", rh_fl)
                all_c = list(orig_step2_map[gkey]) + list(cache["supp_searches"][sck].values())
                orig_b, f4_info = _get_orig_and_f4(clim, tier, prof, "orig")
                win = select_best_static_baseline(all_c, prefer_candidate_id=orig_b["source_id"], eui_key="eui_b_kwh_m2")
                win_nr = select_best_static_baseline(
                    all_c, prefer_candidate_id=orig_b["source_id"], eui_key="eui_b_no_reheat_kwh_m2"
                )
                f4_rec = recompute_group_f4_metrics(
                    e6_old_rh=orig_b["eui_b_kwh_m2"],
                    e6_old_nr=orig_b["eui_b_no_reheat_kwh_m2"],
                    e6_new_rh=win["eui_b_kwh_m2"],
                    e6_new_nr=win["eui_b_no_reheat_kwh_m2"],
                    e4_a_rh=f4_info["e4_a_replay_kwh_m2"],
                    e4_a_nr=f4_info["e4_a_replay_no_reheat_kwh_m2"],
                    e4_sel_rh=f4_info["e4_b_selected_kwh_m2"],
                    e4_sel_nr=f4_info["e4_b_selected_no_reheat_kwh_m2"],
                )
                groups_out[gkey] = {
                    "group_key": gkey,
                    "year_tag": "orig",
                    "climate": clim,
                    "tier": tier,
                    "profile": prof,
                    "rh_floor_percent": rh_fl,
                    "orig_baseline": orig_b,
                    "new_baseline": win,
                    "new_baseline_no_reheat": win_nr,
                    "improved_reheat_kwh_m2": round(orig_b["eui_b_kwh_m2"] - win["eui_b_kwh_m2"], 4),
                    "improved_reheat_pct": round(_pct_saving(orig_b["eui_b_kwh_m2"], win["eui_b_kwh_m2"]), 4),
                    "changed_id": bool(win["candidate_id"] != orig_b["source_id"]),
                    "f4": f4_info,
                    "f4_recomputed": f4_rec,
                    "candidates": all_c,
                }

    # Assemble dedicated S4.3 Guangzhou modern panel_painting RH>=15% audit record
    gz_rh15_all_c = list(gz_mod_rh15_step2) + list(cache["supp_searches"][gz_mod_rh15_key].values())
    m1_gz15 = m1["guangzhou__modern__panel_painting__orig"]
    gz_rh15_orig_cand = next(c for c in gz_rh15_all_c if c["candidate_id"] == "s41_panel_painting_m3")
    gz_rh15_orig_b = {
        "source_id": "s41_panel_painting_m3",
        "rh_floor_percent": 15.0,
        "eui_b_kwh_m2": float(m1_gz15["e6_b_kwh_m2"]),
        "eui_b_no_reheat_kwh_m2": float(m1_gz15["e6_b_no_reheat_kwh_m2"]),
        "viol_b": float(gz_rh15_orig_cand["viol_b"]),
        "atl_pct": float(gz_rh15_orig_cand["atl_pct"]),
        "lm_b": float(gz_rh15_orig_cand["lm_b"]),
        "mould_b": float(gz_rh15_orig_cand["mould_b"]),
        "max_sr_b": float(gz_rh15_orig_cand["max_sr_b"]),
    }
    gz_rh15_win = select_best_static_baseline(
        gz_rh15_all_c, prefer_candidate_id="s41_panel_painting_m3", eui_key="eui_b_kwh_m2"
    )
    gz_rh15_win_nr = select_best_static_baseline(
        gz_rh15_all_c, prefer_candidate_id="s41_panel_painting_m3", eui_key="eui_b_no_reheat_kwh_m2"
    )
    s43_gz_panel_rh15_audit = {
        "group_key": gz_mod_rh15_key,
        "purpose": "Matched RH>=15% static baseline audit for S4.3 guangzhou/modern/panel_painting (whose dynamic controllers have no 30% RH floor)",
        "rh_floor_percent": 15.0,
        "orig_baseline": gz_rh15_orig_b,
        "new_baseline": gz_rh15_win,
        "new_baseline_no_reheat": gz_rh15_win_nr,
        "retired_f4_b_selected_vs_old_pct": round(
            _pct_saving(float(m1_gz15["e6_b_kwh_m2"]), float(m1_gz15["e4_b_selected"]["eui_b_kwh_m2"])), 4
        ),
        "improved_reheat_kwh_m2": round(gz_rh15_orig_b["eui_b_kwh_m2"] - gz_rh15_win["eui_b_kwh_m2"], 4),
        "improved_no_reheat_kwh_m2": round(
            gz_rh15_orig_b["eui_b_no_reheat_kwh_m2"] - gz_rh15_win_nr["eui_b_no_reheat_kwh_m2"], 4
        ),
        "candidates": gz_rh15_all_c,
    }

    for clim, prof in S42B_CASES:
        gkey = f"{clim}__modern__{prof}__tmyx"
        all_c = list(tmyx_step2_map[gkey]) + list(cache["supp_searches"][gkey].values())
        orig_b, f4_info = _get_orig_and_f4(clim, "modern", prof, "tmyx")
        win = select_best_static_baseline(all_c, prefer_candidate_id=orig_b["source_id"], eui_key="eui_b_kwh_m2")
        win_nr = select_best_static_baseline(
            all_c, prefer_candidate_id=orig_b["source_id"], eui_key="eui_b_no_reheat_kwh_m2"
        )
        f4_rec = recompute_group_f4_metrics(
            e6_old_rh=orig_b["eui_b_kwh_m2"],
            e6_old_nr=orig_b["eui_b_no_reheat_kwh_m2"],
            e6_new_rh=win["eui_b_kwh_m2"],
            e6_new_nr=win["eui_b_no_reheat_kwh_m2"],
            e4_a_rh=f4_info["e4_a_replay_kwh_m2"],
            e4_a_nr=f4_info["e4_a_replay_no_reheat_kwh_m2"],
            e4_sel_rh=f4_info["e4_b_selected_kwh_m2"],
            e4_sel_nr=f4_info["e4_b_selected_no_reheat_kwh_m2"],
        )
        groups_out[gkey] = {
            "group_key": gkey,
            "year_tag": "tmyx",
            "climate": clim,
            "tier": "modern",
            "profile": prof,
            "rh_floor_percent": required_rh_floor_percent(clim, "modern", prof),
            "orig_baseline": orig_b,
            "new_baseline": win,
            "new_baseline_no_reheat": win_nr,
            "improved_reheat_kwh_m2": round(orig_b["eui_b_kwh_m2"] - win["eui_b_kwh_m2"], 4),
            "improved_reheat_pct": round(_pct_saving(orig_b["eui_b_kwh_m2"], win["eui_b_kwh_m2"]), 4),
            "changed_id": bool(win["candidate_id"] != orig_b["source_id"]),
            "f4": f4_info,
            "f4_recomputed": f4_rec,
            "candidates": all_c,
        }

    # ------------------------------------------------------------------
    # Stage 5: S4.3 Load Flexibility Recomputation on Lowest No-Reheat Feasible Baselines
    # (PR #32 Round-2 Item 1: match S4.3's no-reheat convention; keep reheat-optimal as reference)
    # ------------------------------------------------------------------
    s43_jobs = []
    s43_winner_map: dict[str, tuple[dict[str, Any], float]] = {}
    s43_reheat_ref_map: dict[str, tuple[dict[str, Any], float]] = {}
    for clim, prof in S43_CASES:
        ckey = f"{clim}__{prof}"
        if clim == "guangzhou" and prof == "panel_painting":
            win_nr, win_rh, s43_rh_fl = gz_rh15_win_nr, gz_rh15_win, 15.0
        else:
            grp = groups_out[f"{clim}__modern__{prof}__orig"]
            win_nr, win_rh, s43_rh_fl = grp["new_baseline_no_reheat"], grp["new_baseline"], 15.0
        s43_winner_map[ckey] = (win_nr, s43_rh_fl)
        s43_reheat_ref_map[ckey] = (win_rh, s43_rh_fl)
        for cand_w in (win_nr, win_rh):
            cache_tag = f"{ckey}__rh{int(s43_rh_fl)}__{cand_w['candidate_id']}__{canonical_band_key(cand_w['derived_band'])}"
            if cache_tag not in cache["s43_flex_evals"] and all(j["key"] != cache_tag for j in s43_jobs):
                s43_jobs.append(
                    {
                        "key": cache_tag,
                        "climate": clim,
                        "profile": prof,
                        "winner_id": cand_w["candidate_id"],
                        "epw_path": str(epw_orig[clim]),
                        "band": cand_w["derived_band"],
                    }
                )
    if s43_jobs:
        print(f"[S4.7 Stage 5] Evaluating {len(s43_jobs)} S4.3 no-reheat static baselines...", flush=True)
        with ProcessPoolExecutor(max_workers=min(args.workers, len(s43_jobs))) as ex:
            futs = [ex.submit(_worker_eval_s43_flex, j) for j in s43_jobs]
            for fut in as_completed(futs):
                tag, res = fut.result()
                cache["s43_flex_evals"][tag] = res
        _save_cache()

    s43_new_evals: dict[str, dict[str, Any]] = {}
    s43_reheat_ref_evals: dict[str, dict[str, Any]] = {}
    for clim, prof in S43_CASES:
        ckey = f"{clim}__{prof}"
        win_nr, s43_rh_fl = s43_winner_map[ckey]
        win_rh, _ = s43_reheat_ref_map[ckey]
        tag_nr = f"{ckey}__rh{int(s43_rh_fl)}__{win_nr['candidate_id']}__{canonical_band_key(win_nr['derived_band'])}"
        tag_rh = f"{ckey}__rh{int(s43_rh_fl)}__{win_rh['candidate_id']}__{canonical_band_key(win_rh['derived_band'])}"
        s43_new_evals[ckey] = cache["s43_flex_evals"][tag_nr]
        s43_reheat_ref_evals[ckey] = cache["s43_flex_evals"][tag_rh]

    # Aggregates
    orig18 = [groups_out[f"{c}__{t}__{p}__orig"] for c in HOT_HUMID_CLIMATES for t in TIERS for p in S47_PROFILES]
    mod6 = [g for g in orig18 if g["tier"] == "modern"]
    tmyx4 = [groups_out[f"{c}__modern__{p}__tmyx"] for c, p in S42B_CASES]

    aggregate_18 = {
        "n_groups": len(orig18),
        "n_improved_reheat": int(sum(g["improved_reheat_kwh_m2"] > 0.01 for g in orig18)),
        "n_changed_id": int(sum(g["changed_id"] for g in orig18)),
        "f4_a_ge_5pct_old": int(sum(g["f4_recomputed"]["f4_a_replay_vs_old_pct"] >= 5.0 for g in orig18)),
        "f4_a_ge_5pct_new": int(sum(g["f4_recomputed"]["f4_a_replay_vs_new_pct"] >= 5.0 for g in orig18)),
        "f4_a_pos_old": int(sum(g["f4_recomputed"]["f4_a_replay_vs_old_pct"] > 0.0 for g in orig18)),
        "f4_a_pos_new": int(sum(g["f4_recomputed"]["f4_a_replay_vs_new_pct"] > 0.0 for g in orig18)),
        "f4_a_min_old_pct": round(min(g["f4_recomputed"]["f4_a_replay_vs_old_pct"] for g in orig18), 2),
        "f4_a_max_old_pct": round(max(g["f4_recomputed"]["f4_a_replay_vs_old_pct"] for g in orig18), 2),
        "f4_a_min_new_pct": round(min(g["f4_recomputed"]["f4_a_replay_vs_new_pct"] for g in orig18), 2),
        "f4_a_max_new_pct": round(max(g["f4_recomputed"]["f4_a_replay_vs_new_pct"] for g in orig18), 2),
        "f4_sel_ge_5pct_old": int(sum(g["f4_recomputed"]["f4_b_selected_vs_old_pct"] >= 5.0 for g in orig18)),
        "f4_sel_ge_5pct_new": int(sum(g["f4_recomputed"]["f4_b_selected_vs_new_pct"] >= 5.0 for g in orig18)),
        "f4_sel_pos_old": int(sum(g["f4_recomputed"]["f4_b_selected_vs_old_pct"] > 0.0 for g in orig18)),
        "f4_sel_pos_new": int(sum(g["f4_recomputed"]["f4_b_selected_vs_new_pct"] > 0.0 for g in orig18)),
        "f4_sel_min_old_pct": round(min(g["f4_recomputed"]["f4_b_selected_vs_old_pct"] for g in orig18), 2),
        "f4_sel_max_old_pct": round(max(g["f4_recomputed"]["f4_b_selected_vs_old_pct"] for g in orig18), 2),
        "f4_sel_min_new_pct": round(min(g["f4_recomputed"]["f4_b_selected_vs_new_pct"] for g in orig18), 2),
        "f4_sel_max_new_pct": round(max(g["f4_recomputed"]["f4_b_selected_vs_new_pct"] for g in orig18), 2),
        "f4_sel_modern_min_old_pct": round(min(g["f4_recomputed"]["f4_b_selected_vs_old_pct"] for g in mod6), 2),
        "f4_sel_modern_max_old_pct": round(max(g["f4_recomputed"]["f4_b_selected_vs_old_pct"] for g in mod6), 2),
        "f4_sel_modern_min_new_pct": round(min(g["f4_recomputed"]["f4_b_selected_vs_new_pct"] for g in mod6), 2),
        "f4_sel_modern_max_new_pct": round(max(g["f4_recomputed"]["f4_b_selected_vs_new_pct"] for g in mod6), 2),
    }
    aggregate_4 = {
        "n_groups": len(tmyx4),
        "n_improved_reheat": int(sum(g["improved_reheat_kwh_m2"] > 0.01 for g in tmyx4)),
        "n_changed_id": int(sum(g["changed_id"] for g in tmyx4)),
        "f4_a_ge_5pct_old": int(sum(g["f4_recomputed"]["f4_a_replay_vs_old_pct"] >= 5.0 for g in tmyx4)),
        "f4_a_ge_5pct_new": int(sum(g["f4_recomputed"]["f4_a_replay_vs_new_pct"] >= 5.0 for g in tmyx4)),
        "f4_sel_ge_5pct_old": int(sum(g["f4_recomputed"]["f4_b_selected_vs_old_pct"] >= 5.0 for g in tmyx4)),
        "f4_sel_ge_5pct_new": int(sum(g["f4_recomputed"]["f4_b_selected_vs_new_pct"] >= 5.0 for g in tmyx4)),
    }

    g2_recomp = _recompute_g2_tables(s45_data, s45_r2_cache, groups_out)
    s43_recomp = _recompute_s43_tables(s43_data, s43_new_evals, s43_reheat_ref_evals)
    for ckey in s43_recomp:
        s43_recomp[ckey]["rh_floor_percent"] = float(s43_winner_map[ckey][1])
    migration_4 = build_cross_year_migration_4groups(groups_out)
    reheat_diag = _compute_reheat_and_ordering_diagnostics(groups_out)

    output = {
        "git_commit": _git_short_commit(),
        "script": "scripts/v2/run_s47_static_baseline_audit.py",
        "configs": [
            "configs/building_historic.yaml",
            "configs/building_retrofitted.yaml",
            "configs/building_modern.yaml",
            "configs/objects.yaml",
        ],
        "random_seeds": {
            "static_search": "deterministic",
            "f5a_train_seeds_reused_from_s45": list(S42_TRAIN_SEEDS),
        },
        "selection_rule": {
            "viol_tol": LAYER_B_VIOL_TOL,
            "atl_min_pct": 100.0,
            "primary_objective": "min(eui_b_kwh_m2) [reheat-inclusive Layer B EUI]",
            "no_reheat_objective": "min(eui_b_no_reheat_kwh_m2) [no-reheat Layer B EUI, used for S4.3 and G2 no-reheat reference]",
            "guangzhou_modern_panel_rh_floor_percent": GZ_PANEL_RH_FLOOR_PCT,
            "other_cases_rh_floor_percent": F6_OUTER_RH_MIN_PERCENT,
        },
        "epw_registry": epw_registry,
        "s44_reproduction_check": s44_repro_check,
        "aggregate_18_orig": aggregate_18,
        "aggregate_4_tmyx": aggregate_4,
        "groups": groups_out,
        "s43_gz_panel_rh15_audit": s43_gz_panel_rh15_audit,
        "cross_year_migration_4groups": migration_4,
        "reheat_and_ordering_diagnostics": reheat_diag,
        "g2_recomputed": g2_recomp,
        "s43_recomputed": s43_recomp,
    }

    json_path = out_dir / "s47_static_baseline_audit.json"
    json_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    md_path = out_dir / "summary.md"
    write_summary_md(output, md_path)
    print(f"[S4.7] Done! Wrote {json_path} and {md_path}", flush=True)


if __name__ == "__main__":
    main()
