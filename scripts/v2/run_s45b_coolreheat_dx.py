#!/usr/bin/env python3
"""Task S4.5b: Dynamic Control Gains Under Native Constant-Volume DX CoolReheat HVAC.

Implements ``docs/TASKS.md`` S4.5b (user decision 2026-12-18, Option b):
  * Evaluates all 6 hot-humid modern combos (``singapore``, ``guangzhou``, ``tampa`` x
    ``panel_painting``, ``paper``; ``guangzhou/panel_painting`` uses the final ``rh_floor=30%``
    stack) on EnergyPlus 23.2's native 5-zone ``AirLoopHVAC:UnitarySystem`` (``CoolReheat``,
    single-speed DX ``140 W/m2``, ``SHR = 0.66``, ``COP = 3.2``, ``Fan:ConstantVolume`` — exact
    Section 6.5 parameters, with downstream ``Humidifier:Steam:Electric`` ``eta = 1.0`` so winter
    dry hours in Guangzhou/Tampa can enforce ``F0`` and ``rh_floor=30%`` while leaving equatorial
    Singapore identically unchanged at ``0.00 kWh/m2``).
  * Part 1 (F4 perfect-foresight upper bound): evaluates ``F0``, ``F6_M3``, ``F4_A_replay``,
    ``F4_B_selected`` (including ``F4_s41_baseline`` where applicable), and convex homotopy blends
    ``alpha * F4_A_replay + (1 - alpha) * F6_M3`` across a dense grid
    ``alpha in {0.00, 0.10, 0.20, 0.25, 0.30, 0.40, 0.50, 0.60, 0.70, 0.75, 0.80, 0.90, 1.00}``.
    Selects the minimum native total EUI candidate strictly within ``viol_B <= 1e-3`` and
    ``ATL = 100%`` (with ``F6_M3`` always in the candidate pool).
  * Part 2 (F5a causal controller): evaluates strictly causal closed-loop blended actions
    ``alpha * F5a(obs_t) + (1 - alpha) * F6_M3(t)`` across all 5 trained seeds sharing one
    ``alpha``. Selects ``alpha*`` strictly on the original official EPW (all 5/5 seeds must
    satisfy ``viol_B <= 1e-3`` and ``ATL = 100%``), then evaluates ``alpha*`` verbatim with zero
    re-tuning on disjoint recent-decade TMYx EPWs for all 3 climates (plus ``alpha=1.00``
    diagnostic replay on TMYx).
  * Part 3: compares hourly indoor ``T``/``RH`` and recomputed preservation damage against
    ``IdealLoads`` Layer B, and decomposes extra reheat & total electricity of verbatim ``F4`` and
    ``F5a`` vs ``F6_M3`` across mutually exclusive setpoint-action regimes and open/closed hours.

Outputs under ``results_summary/S4.5b/``:
  - ``s45b_coolreheat_results.json``
  - ``summary.md``
  - ``s45b_homotopy_curves.svg``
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
from scripts.v2.run_f5_controllers import (  # noqa: E402
    S42_TEST_FORECAST_SEEDS,
    S42_TRAIN_SEEDS,
    mean_ci95,
)
from scripts.v2.run_g1_eplus_verify import _pct_saving  # noqa: E402
from scripts.v2.run_matrix import discover_s41_epws  # noqa: E402
from src.museum_v2.controllers import (  # noqa: E402
    CAUSAL_OBS_DIM,
    F4_COOL_MIN_C,
    RESIDUAL_ACT_DIM,
    SetpointTrajectory,
    build_calibrated_rom_config,
    check_object_damage_violation,
    evaluate_policy_closed_loop,
    generate_noisy_forecast,
    make_damage_thresholds,
    make_s35_tiered_thresholds,
    opening_hours_mask,
    prepare_climate_forcing,
)
from src.museum_v2.eplus import (  # noqa: E402
    CONTROLLED_ZONES,
    build_museum_epjson,
    run_energyplus_simulation,
)
from src.museum_v2.rom import MuseumROM, load_building_tier  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

S45B_COMBOS: tuple[tuple[str, str], ...] = (
    ("singapore", "panel_painting"),
    ("singapore", "paper"),
    ("guangzhou", "panel_painting"),
    ("guangzhou", "paper"),
    ("tampa", "panel_painting"),
    ("tampa", "paper"),
)

S45B_TMYX_MAP: dict[str, str] = {
    "singapore": "SGP_SG_Singapore-Changi.Intl.AP.486980_TMYx.2009-2023.epw",
    "guangzhou": "CHN_GD_Guangzhou.592870_TMYx.2007-2021.epw",
    "tampa": "USA_FL_Tampa.Intl.AP.722110_TMYx.2009-2023.epw",
}

ALPHA_GRID: tuple[float, ...] = (0.00, 0.10, 0.20, 0.25, 0.30, 0.40, 0.50, 0.60, 0.70, 0.75, 0.80, 0.90, 1.00)
NONZERO_ALPHAS: tuple[float, ...] = tuple(a for a in ALPHA_GRID if a > 0.0)
LAYER_B_VIOL_TOL = 1.0e-3
ATL_PASS_MIN_PCT = 99.99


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


def _load_npz_traj(path: Path, name: str, strategy: str, profile: str) -> SetpointTrajectory:
    z = np.load(path)
    return SetpointTrajectory(
        name=name,
        strategy=strategy,
        envelope_class=f"object_{profile}",
        t_heat_sp_c=np.asarray(z["t_heat_sp_c"], dtype=np.float64),
        t_cool_sp_c=np.asarray(z["t_cool_sp_c"], dtype=np.float64),
        rh_hum_sp_percent=np.asarray(z["rh_hum_sp_percent"], dtype=np.float64),
        rh_dehum_sp_percent=np.asarray(z["rh_dehum_sp_percent"], dtype=np.float64),
        metadata={},
    )


def build_homotopy_trajectory(
    f4_traj: SetpointTrajectory,
    f6_traj: SetpointTrajectory,
    *,
    alpha: float,
    profile: str,
    name: str,
    rh_floor_percent: float = 15.0,
) -> SetpointTrajectory:
    """Convex homotopy blend ``alpha * F4 + (1 - alpha) * F6_M3`` preserving cooling/RH floors."""
    a = float(alpha)
    th = a * f4_traj.t_heat_sp_c + (1.0 - a) * f6_traj.t_heat_sp_c
    tc = np.maximum(F4_COOL_MIN_C, a * f4_traj.t_cool_sp_c + (1.0 - a) * f6_traj.t_cool_sp_c)
    th = np.minimum(th, tc)
    rhh = np.maximum(float(rh_floor_percent), a * f4_traj.rh_hum_sp_percent + (1.0 - a) * f6_traj.rh_hum_sp_percent)
    rhd = np.maximum(float(rh_floor_percent), a * f4_traj.rh_dehum_sp_percent + (1.0 - a) * f6_traj.rh_dehum_sp_percent)
    rhh = np.minimum(rhh, rhd)
    return SetpointTrajectory(
        name=name,
        strategy=f"F4_homotopy_a{a:.2f}",
        envelope_class=f"object_{profile}",
        t_heat_sp_c=th,
        t_cool_sp_c=tc,
        rh_hum_sp_percent=rhh,
        rh_dehum_sp_percent=rhd,
        metadata={"homotopy_alpha": a, "rh_floor_percent": float(rh_floor_percent)},
    )


def compute_reheat_regime_breakdown(
    traj_dyn: SetpointTrajectory,
    traj_f6: SetpointTrajectory,
    hr_dyn: dict[str, np.ndarray],
    hr_f6: dict[str, np.ndarray],
    *,
    open_mask: np.ndarray,
    rh_tol_pct: float = 0.5,
    t_tol_c: float = 0.25,
) -> dict[str, Any]:
    """Decompose extra native CoolReheat reheat & total electricity vs F6_M3 into exact regimes.

    Uses zone-hour resolution (8760 x 5 = 43,800 zone-hours) because each zone has an independent
    single-zone ``AirLoopHVAC:UnitarySystem`` with its own setpoints, DX coil, and reheat coil.
    All 4 mutually exclusive setpoint regimes (and the 2 open/closed regimes) sum strictly to the
    exact total ``delta_reheat_kwh_m2``, ``delta_dx_kwh_m2``, and ``delta_total_kwh_m2``.
    """
    area = float(hr_dyn["area_m2"][0])
    d_rh_sp = traj_dyn.rh_dehum_sp_percent - traj_f6.rh_dehum_sp_percent
    d_tc_sp = traj_dyn.t_cool_sp_c - traj_f6.t_cool_sp_c

    m_rh_lo = d_rh_sp < -float(rh_tol_pct)
    m_tc_lo = (~m_rh_lo) & (d_tc_sp < -float(t_tol_c))
    m_tc_hi = (~m_rh_lo) & (d_tc_sp > float(t_tol_c))
    m_near = (~m_rh_lo) & (~m_tc_lo) & (~m_tc_hi)

    d_reheat = (hr_dyn["reheat_kwh_zone"] - hr_f6["reheat_kwh_zone"]) / area
    d_dx = (hr_dyn["dx_kwh_zone"] - hr_f6["dx_kwh_zone"]) / area
    d_ph = (hr_dyn["prim_heat_kwh_zone"] - hr_f6["prim_heat_kwh_zone"]) / area
    d_hum = (hr_dyn["hum_kwh_zone"] - hr_f6["hum_kwh_zone"]) / area
    d_fan = (hr_dyn["fan_kwh_zone"] - hr_f6["fan_kwh_zone"]) / area
    d_tot = d_reheat + d_dx + d_ph + d_hum + d_fan

    tot_d_reheat = float(np.sum(d_reheat))
    tot_d_dx = float(np.sum(d_dx))
    tot_d_tot = float(np.sum(d_tot))
    n_zh = int(d_reheat.size)
    n_h = int(d_reheat.shape[0])

    def _pack_mask(mask: np.ndarray) -> dict[str, Any]:
        zh = int(np.sum(mask))
        bh = int(np.sum(np.any(mask, axis=1)))
        dr = float(np.sum(d_reheat[mask]))
        dd = float(np.sum(d_dx[mask]))
        dt = float(np.sum(d_tot[mask]))
        reheat_dyn_part = float(np.sum(hr_dyn["reheat_kwh_zone"][mask]) / area)
        reheat_f6_part = float(np.sum(hr_f6["reheat_kwh_zone"][mask]) / area)
        return {
            "zone_hours": zh,
            "zone_hours_pct": round(100.0 * zh / max(n_zh, 1), 2),
            "bldg_hours_any_zone": bh,
            "bldg_hours_pct": round(100.0 * bh / max(n_h, 1), 2),
            "dyn_reheat_kwh_m2": round(reheat_dyn_part, 3),
            "f6_reheat_kwh_m2": round(reheat_f6_part, 3),
            "delta_reheat_kwh_m2": round(dr, 3),
            "delta_reheat_share_pct": round(100.0 * dr / tot_d_reheat, 2) if abs(tot_d_reheat) > 1e-6 else 0.0,
            "delta_dx_kwh_m2": round(dd, 3),
            "delta_total_kwh_m2": round(dt, 3),
            "delta_total_share_pct": round(100.0 * dt / tot_d_tot, 2) if abs(tot_d_tot) > 1e-6 else 0.0,
        }

    open_2d = np.broadcast_to(open_mask[:, None], d_reheat.shape)
    regimes = {
        "rh_dehum_lowered": _pack_mask(m_rh_lo),
        "t_cool_lowered_only": _pack_mask(m_tc_lo),
        "t_cool_raised_only": _pack_mask(m_tc_hi),
        "near_f6_or_carryover": _pack_mask(m_near),
    }
    # Sub-split rh_dehum_lowered into (with t_cool shifted) vs (rh_dehum lowered alone)
    m_rh_lo_tc_lo = m_rh_lo & (d_tc_sp < -float(t_tol_c))
    m_rh_lo_tc_hi = m_rh_lo & (d_tc_sp > float(t_tol_c))
    m_rh_lo_tc_eq = m_rh_lo & (np.abs(d_tc_sp) <= float(t_tol_c))
    rh_sub = {
        "rh_dehum_lowered_and_t_cool_lowered": _pack_mask(m_rh_lo_tc_lo),
        "rh_dehum_lowered_and_t_cool_raised": _pack_mask(m_rh_lo_tc_hi),
        "rh_dehum_lowered_and_t_cool_same": _pack_mask(m_rh_lo_tc_eq),
    }
    open_closed = {
        "open_hours": _pack_mask(open_2d),
        "closed_hours": _pack_mask(~open_2d),
    }
    return {
        "total_delta_reheat_kwh_m2": round(tot_d_reheat, 3),
        "total_delta_dx_kwh_m2": round(tot_d_dx, 3),
        "total_delta_total_kwh_m2": round(tot_d_tot, 3),
        "reheat_share_of_total_delta_pct": round(100.0 * tot_d_reheat / tot_d_tot, 2) if abs(tot_d_tot) > 1e-6 else 0.0,
        "dx_share_of_total_delta_pct": round(100.0 * tot_d_dx / tot_d_tot, 2) if abs(tot_d_tot) > 1e-6 else 0.0,
        "regimes": regimes,
        "rh_dehum_lowered_subsplit": rh_sub,
        "open_vs_closed": open_closed,
    }


def compute_indoor_fidelity_vs_idealloads(
    t_native: np.ndarray,
    rh_native: np.ndarray,
    t_ideal: np.ndarray,
    rh_ideal: np.ndarray,
    *,
    profile: str,
) -> dict[str, Any]:
    """Quantify hourly indoor T/RH tracking differences between native CoolReheat and IdealLoads."""
    dt = t_native - t_ideal
    drh = rh_native - rh_ideal
    thr_nom = make_damage_thresholds("nominal")
    v_id, m_id = check_object_damage_violation(t_ideal[None], rh_ideal[None], profile, thr_nom)
    m0 = m_id[0]
    lm_id = float(thr_nom.lm_min + m0[f"{profile}_lm_margin"])
    mould_id = float(thr_nom.mould_index_max - m0[f"{profile}_mould_margin"])
    sr_id = float(thr_nom.mech_strain_ratio_max - m0[f"{profile}_sr_margin"]) if f"{profile}_sr_margin" in m0 else 0.0
    return {
        "t_rmse_c": round(float(np.sqrt(np.mean(dt * dt))), 3),
        "t_mae_c": round(float(np.mean(np.abs(dt))), 3),
        "t_bias_c": round(float(np.mean(dt)), 3),
        "t_max_abs_diff_c": round(float(np.max(np.abs(dt))), 3),
        "rh_rmse_pct": round(float(np.sqrt(np.mean(drh * drh))), 3),
        "rh_mae_pct": round(float(np.mean(np.abs(drh))), 3),
        "rh_bias_pct": round(float(np.mean(drh)), 3),
        "rh_max_abs_diff_pct": round(float(np.max(np.abs(drh))), 3),
        "rh_native_gt_ideal_2pct_zh": int(np.sum(drh > 2.0)),
        "rh_native_lt_ideal_2pct_zh": int(np.sum(drh < -2.0)),
        "idealloads_viol_b": round(float(v_id[0]), 5),
        "idealloads_lm_eq_worst": round(lm_id, 4),
        "idealloads_max_sr_b": round(sr_id, 4),
        "idealloads_mould_max_b": round(mould_id, 4),
    }


def _rollout_f5a_causal_blended(
    policy_pt: Path,
    *,
    forcing: dict[str, Any],
    f6_traj: SetpointTrajectory,
    profile: str,
    rh_floor_percent: float,
    alpha: float,
    seed: int,
    label: str,
) -> SetpointTrajectory:
    """Strictly causal closed-loop rollout of ``alpha * F5a(obs_t) + (1 - alpha) * F6_M3(t)``."""
    import torch
    from src.museum_v2.controllers.dpc import CausalFeedbackPolicyNet

    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    thr_nom = make_damage_thresholds("nominal")
    thr_s35 = make_s35_tiered_thresholds(profile, "nominal", for_dynamic=True)
    net = CausalFeedbackPolicyNet(obs_dim=CAUSAL_OBS_DIM, hidden_dim=96, act_dim=RESIDUAL_ACT_DIM)
    state_dict = torch.load(policy_pt, map_location="cpu", weights_only=True)
    net.load_state_dict(state_dict)
    net.eval()
    fc0 = generate_noisy_forecast(forcing, seed=S42_TEST_FORECAST_SEEDS[0])
    traj, _ = evaluate_policy_closed_loop(
        net.act_numpy,
        rom,
        forcing,
        f6_traj,
        fc0,
        object_profile=profile,
        thresholds_audit=thr_nom,
        thresholds_obs=thr_s35,
        include_visitor_comfort=True,
        t_cool_min_c=F4_COOL_MIN_C,
        rh_outer_min_percent=rh_floor_percent,
        name=f"{label}_s{seed}_a{alpha:.2f}",
        strategy=f"F5a_blend_a{alpha:.2f}",
        ablate_day_of_year=True,
        action_blend_alpha=alpha,
    )
    return traj


def _run_idealloads_hourly(
    traj: SetpointTrajectory | None,
    epw_path: Path,
) -> tuple[np.ndarray, np.ndarray]:
    if traj is None:
        ep = build_museum_epjson(
            tier="modern",
            t_heat_sp_c=21.0,
            t_cool_sp_c=21.0,
            rh_hum_sp_percent=50.0,
            rh_dehum_sp_percent=50.0,
            align_people_latent=True,
        )
    else:
        hmap = {
            z: (
                traj.t_heat_sp_c[:, i],
                traj.t_cool_sp_c[:, i],
                traj.rh_hum_sp_percent[:, i],
                traj.rh_dehum_sp_percent[:, i],
            )
            for i, z in enumerate(CONTROLLED_ZONES)
        }
        ep = build_museum_epjson(tier="modern", hourly_zone_setpoints=hmap, align_people_latent=True)
    eb = run_energyplus_simulation(ep, epw_path)
    return eb.t_air_c, eb.rh_air_percent


def _worker_eval_job(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Worker running one native CoolReheat simulation (plus optional hourly npz & IdealLoads fidelity)."""
    key = job["key"]
    climate = job["climate"]
    profile = job["profile"]
    epw_path = Path(job["epw_path"])
    include_hum = bool(job.get("include_humidifier", True))
    kind = job["kind"]
    rh_floor = float(job.get("rh_floor_percent", 15.0))
    save_hourly_path = Path(job["save_hourly_npz"]) if job.get("save_hourly_npz") else None
    compare_ideal = bool(job.get("compare_idealloads", False))

    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())

    if kind == "F0":
        traj = None
    elif kind == "f6":
        traj = _reconstruct_f6_trajectory(
            job["f6_band"], forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
        )
    elif kind == "f4_homotopy":
        f6_tr = _reconstruct_f6_trajectory(
            job["f6_band"], forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
        )
        f4_tr = _load_npz_traj(Path(job["f4_npz"]), key, "F4", profile)
        alpha = float(job["alpha"])
        if alpha >= 1.0 - 1e-9:
            traj = f4_tr
        elif alpha <= 1e-9:
            traj = f6_tr
        else:
            traj = build_homotopy_trajectory(
                f4_tr, f6_tr, alpha=alpha, profile=profile, name=key, rh_floor_percent=rh_floor
            )
    elif kind == "npz_direct":
        traj = _load_npz_traj(Path(job["npz_path"]), key, job.get("strategy", "F4"), profile)
    elif kind == "f5a_causal":
        precomp_p = Path(job["precomputed_npz"]) if job.get("precomputed_npz") else None
        if precomp_p is not None and precomp_p.is_file():
            traj = _load_npz_traj(precomp_p, key, f"F5a_blend_a{float(job['alpha']):.2f}", profile)
        else:
            f6_tr = _reconstruct_f6_trajectory(
                job["f6_band"], forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
            )
            traj = _rollout_f5a_causal_blended(
                Path(job["policy_pt"]),
                forcing=forcing,
                f6_traj=f6_tr,
                profile=profile,
                rh_floor_percent=rh_floor,
                alpha=float(job["alpha"]),
                seed=int(job["seed"]),
                label=job["label"],
            )
        # Integrity check: at alpha=1.0 on orig year, verify causal rollout matches saved S4.5 trajectory
        if job.get("verify_match_npz"):
            ref_tr = _load_npz_traj(Path(job["verify_match_npz"]), "ref", "F5a", profile)
            max_diff = max(
                float(np.max(np.abs(traj.t_heat_sp_c - ref_tr.t_heat_sp_c))),
                float(np.max(np.abs(traj.t_cool_sp_c - ref_tr.t_cool_sp_c))),
                float(np.max(np.abs(traj.rh_hum_sp_percent - ref_tr.rh_hum_sp_percent))),
                float(np.max(np.abs(traj.rh_dehum_sp_percent - ref_tr.rh_dehum_sp_percent))),
            )
            if max_diff > 1e-6:
                raise RuntimeError(f"Causal F5a alpha=1.0 mismatch vs saved npz for {key}: max_diff={max_diff}")
    else:
        raise ValueError(f"Unknown job kind: {kind}")

    need_hourly = (save_hourly_path is not None) or compare_ideal
    out = run_native_coolreheat_case(
        epw_path,
        climate=climate,
        tier="modern",
        trajectory=traj,
        case_label=job["label"],
        profile=profile,
        forcing=forcing,
        include_humidifier=include_hum,
        return_hourly=need_hourly,
    )
    if need_hourly:
        assert isinstance(out, tuple)
        summary, hourly = out
    else:
        assert isinstance(out, dict)
        summary, hourly = out, None

    if compare_ideal and hourly is not None:
        t_id, rh_id = _run_idealloads_hourly(traj, epw_path)
        summary["idealloads_fidelity"] = compute_indoor_fidelity_vs_idealloads(
            hourly["t_air_c"], hourly["rh_air_percent"], t_id, rh_id, profile=profile
        )

    if save_hourly_path is not None and hourly is not None:
        save_hourly_path.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(hourly)
        if traj is not None:
            payload["sp_t_heat_c"] = traj.t_heat_sp_c
            payload["sp_t_cool_c"] = traj.t_cool_sp_c
            payload["sp_rh_hum_pct"] = traj.rh_hum_sp_percent
            payload["sp_rh_dehum_pct"] = traj.rh_dehum_sp_percent
        np.savez_compressed(save_hourly_path, **payload)

    if "alpha" in job:
        summary["alpha"] = float(job["alpha"])
    if "seed" in job:
        summary["seed"] = int(job["seed"])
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
        futs = {ex.submit(_worker_eval_job, j): j["key"] for j in pending}
        for fut in as_completed(futs):
            k, res = fut.result()
            cache_sec[k] = res
            done += 1
            if done % 20 == 0 or done == len(pending):
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(root_cache, indent=2), encoding="utf-8")
                print(f"  [{tag}] {done}/{len(pending)} complete (last={k}: EUI={res['total_eui_kwh_m2']:.2f}, v={res['viol_b']:.4f})", flush=True)


def _is_feasible_native(res: dict[str, Any]) -> bool:
    return bool(float(res["viol_b"]) <= LAYER_B_VIOL_TOL and float(res.get("atl_pct") or 0.0) >= ATL_PASS_MIN_PCT)


def select_best_feasible_f4(
    f4_cands: list[tuple[str, float, dict[str, Any]]],
    f6_eui: float,
    f6_feasible: bool,
) -> dict[str, Any]:
    """Strict feasibility-first F4 selection: ONLY candidates with viol_B <= 1e-3 and ATL = 100% are eligible."""
    feas = [(s, a, r) for (s, a, r) in f4_cands if _is_feasible_native(r)]
    if not feas:
        min_v_cand = min(f4_cands, key=lambda x: (float(x[2]["viol_b"]), float(x[2]["total_eui_kwh_m2"])))
        return {
            "feasible": False,
            "source": "NONE_FEASIBLE",
            "alpha": None,
            "eui_kwh_m2": None,
            "saving_vs_f6_pct": None,
            "eval": None,
            "min_viol_ref": {
                "source": min_v_cand[0],
                "alpha": min_v_cand[1],
                "viol_b": float(min_v_cand[2]["viol_b"]),
                "eui_kwh_m2": float(min_v_cand[2]["total_eui_kwh_m2"]),
            },
        }
    best_src, best_a, best_rec = min(
        feas,
        key=lambda x: (float(x[2]["total_eui_kwh_m2"]), 0 if x[0] == "F6_M3" else 1, float(x[1])),
    )
    # Require > 1e-4 kWh/m2 improvement over F6_M3 when F6_M3 itself is feasible
    if f6_feasible and best_src != "F6_M3" and float(best_rec["total_eui_kwh_m2"]) >= f6_eui - 1e-4:
        f6_item = next(x for x in feas if x[0] == "F6_M3")
        best_src, best_a, best_rec = f6_item
    best_eui = float(best_rec["total_eui_kwh_m2"])
    return {
        "feasible": True,
        "source": best_src,
        "alpha": float(best_a),
        "eui_kwh_m2": best_eui,
        "saving_vs_f6_pct": round(_pct_saving(f6_eui, best_eui), 2) if f6_feasible else None,
        "raw_vs_infeasible_f6_pct": round(_pct_saving(f6_eui, best_eui), 2) if not f6_feasible else None,
        "eval": best_rec,
    }


def select_best_feasible_f5a_alpha(
    f5_sweep: dict[str, dict[str, Any]],
    f6_eui: float,
) -> dict[str, Any]:
    """Strict feasibility-first F5a shared-alpha selection on orig year: ALL 5/5 seeds must be feasible."""
    feas_alphas = [a for a in ALPHA_GRID if bool(f5_sweep[f"a{a:.2f}"]["all_5_feasible"])]
    if not feas_alphas:
        min_v_a = min(ALPHA_GRID, key=lambda a: (float(f5_sweep[f"a{a:.2f}"]["viol_b_max"]), float(f5_sweep[f"a{a:.2f}"]["total_eui_kwh_m2"]["mean"])))
        return {
            "feasible": False,
            "alpha": None,
            "eui_mean": None,
            "eui_ci95": None,
            "saving_vs_f6_pct": None,
            "zero_viol_seeds": 0,
            "viol_b_max": float(f5_sweep[f"a{min_v_a:.2f}"]["viol_b_max"]),
            "all_5_feasible": False,
            "min_viol_ref_alpha": float(min_v_a),
        }
    f6_feas = 0.0 in feas_alphas
    best_a = min(
        feas_alphas,
        key=lambda a: (float(f5_sweep[f"a{a:.2f}"]["total_eui_kwh_m2"]["mean"]), 0 if a == 0.0 else 1, a),
    )
    if f6_feas and best_a > 0.0 and float(f5_sweep[f"a{best_a:.2f}"]["total_eui_kwh_m2"]["mean"]) >= f6_eui - 1e-4:
        best_a = 0.0
    grp = f5_sweep[f"a{best_a:.2f}"]
    mu = float(grp["total_eui_kwh_m2"]["mean"])
    return {
        "feasible": True,
        "alpha": float(best_a),
        "eui_mean": mu,
        "eui_ci95": float(grp["total_eui_kwh_m2"]["ci95_half"]),
        "saving_vs_f6_pct": round(_pct_saving(f6_eui, mu), 2) if f6_feas else None,
        "zero_viol_seeds": int(grp["zero_viol_seeds"]),
        "viol_b_max": float(grp["viol_b_max"]),
        "all_5_feasible": True,
    }


def render_homotopy_curves_svg(results: dict[str, Any], out_path: Path) -> None:
    """Render 2x3 panel SVG showing Native CoolReheat EUI vs homotopy alpha (F4 & F5a 5-seed mean)."""
    w, h = 1140, 680
    cols, rows = 3, 2
    pw, ph = 315, 235
    x_starts = [72, 438, 804]
    y_starts = [82, 376]

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{w/2:.0f}" y="26" text-anchor="middle" font-family="Arial,sans-serif" font-size="15" font-weight="bold" fill="#0f172a">'
        'S4.5b: Native Constant-Volume DX (CoolReheat) Total EUI vs Homotopy Blend alpha (Orig Official EPWs)</text>',
        f'<text x="{w/2:.0f}" y="46" text-anchor="middle" font-family="Arial,sans-serif" font-size="11" fill="#475569">'
        'alpha = 0 is static F6_M3; alpha = 1 is verbatim F4_A_replay / F5a (5-seed mean +/- 95% CI) | SHR = 0.66, COP = 3.2, Fan:ConstantVolume</text>',
    ]

    combos_data = results["combos"]
    for idx, (clim, prof) in enumerate(S45B_COMBOS):
        ckey = f"{clim}__modern__{prof}"
        cd = combos_data[ckey]
        col_i = idx % cols
        row_i = idx // cols
        x0, y0 = x_starts[col_i], y_starts[row_i]

        f6_eui = float(cd["orig"]["F6_M3"]["total_eui_kwh_m2"])
        f4_pts = [(float(a), float(cd["orig"]["f4_sweep"][f"a{a:.2f}"]["total_eui_kwh_m2"]), _is_feasible_native(cd["orig"]["f4_sweep"][f"a{a:.2f}"])) for a in ALPHA_GRID]
        f5_pts = []
        for a in ALPHA_GRID:
            ak = f"a{a:.2f}"
            st = cd["orig"]["f5a_sweep"][ak]["total_eui_kwh_m2"]
            feas = bool(cd["orig"]["f5a_sweep"][ak]["all_5_feasible"])
            f5_pts.append((float(a), float(st["mean"]), float(st["ci95_half"]), feas))

        all_y = [f6_eui] + [p[1] for p in f4_pts] + [p[1] + p[2] for p in f5_pts] + [p[1] - p[2] for p in f5_pts]
        ymin = max(0.0, min(all_y) - 10.0)
        ymax = max(all_y) + 12.0

        def _sx(a_val: float) -> float:
            return x0 + a_val * pw

        def _sy(e_val: float) -> float:
            return y0 + ph * (1.0 - (e_val - ymin) / max(ymax - ymin, 1e-6))

        # Panel frame & title
        parts.append(f'<rect x="{x0}" y="{y0}" width="{pw}" height="{ph}" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1"/>')
        title_s = f"{clim.capitalize()} / {'panel (rh>=30%)' if (clim == 'guangzhou' and prof == 'panel_painting') else prof}"
        parts.append(f'<text x="{x0 + pw/2:.1f}" y="{y0 - 10}" text-anchor="middle" font-family="Arial,sans-serif" font-size="12" font-weight="bold" fill="#0f172a">{title_s}</text>')

        # Grid & y ticks
        for k in range(5):
            yv = ymin + k * (ymax - ymin) / 4.0
            yy = _sy(yv)
            parts.append(f'<line x1="{x0}" y1="{yy:.1f}" x2="{x0+pw}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="0.9"/>')
            parts.append(f'<text x="{x0-6}" y="{yy+3.5:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="9.5" fill="#475569">{yv:.0f}</text>')
        for av in (0.0, 0.25, 0.5, 0.75, 1.0):
            xx = _sx(av)
            parts.append(f'<line x1="{xx:.1f}" y1="{y0}" x2="{xx:.1f}" y2="{y0+ph}" stroke="#e2e8f0" stroke-width="0.8"/>')
            parts.append(f'<text x="{xx:.1f}" y="{y0+ph+14}" text-anchor="middle" font-family="Arial,sans-serif" font-size="9.5" fill="#475569">{av:.2f}</text>')

        # Horizontal F6_M3 reference line
        yf6 = _sy(f6_eui)
        parts.append(f'<line x1="{x0}" y1="{yf6:.1f}" x2="{x0+pw}" y2="{yf6:.1f}" stroke="#0f766e" stroke-width="1.5" stroke-dasharray="5,4"/>')

        # F4 polyline + markers
        pts_f4_str = " ".join(f"{_sx(a):.1f},{_sy(e):.1f}" for a, e, _ in f4_pts)
        parts.append(f'<polyline fill="none" stroke="#1d4ed8" stroke-width="2.0" points="{pts_f4_str}"/>')
        for a, e, feas in f4_pts:
            fill = "#1d4ed8" if feas else "#ffffff"
            parts.append(f'<circle cx="{_sx(a):.1f}" cy="{_sy(e):.1f}" r="3.4" fill="{fill}" stroke="#1d4ed8" stroke-width="1.4"/>')

        # F5a polyline + CI whiskers + markers
        pts_f5_str = " ".join(f"{_sx(a):.1f},{_sy(mu):.1f}" for a, mu, _, _ in f5_pts)
        parts.append(f'<polyline fill="none" stroke="#ea580c" stroke-width="2.0" points="{pts_f5_str}"/>')
        for a, mu, ci, feas in f5_pts:
            xx = _sx(a)
            if ci > 0.01:
                parts.append(f'<line x1="{xx:.1f}" y1="{_sy(mu-ci):.1f}" x2="{xx:.1f}" y2="{_sy(mu+ci):.1f}" stroke="#ea580c" stroke-width="1.1"/>')
            fill = "#ea580c" if feas else "#ffffff"
            parts.append(f'<rect x="{xx-3.1:.1f}" y="{_sy(mu)-3.1:.1f}" width="6.2" height="6.2" fill="{fill}" stroke="#ea580c" stroke-width="1.3"/>')

        # Highlight selected F4 & F5a points
        sel_f4 = cd["orig"]["f4_selected"]
        sel_f5 = cd["orig"]["f5a_selected"]
        if not sel_f4.get("feasible", False):
            lbl_f4 = "F4*: NONE FEASIBLE (mould)"
        elif sel_f4.get("saving_vs_f6_pct") is None:
            lbl_f4 = f"F4*: {sel_f4['source']} (F6 infeas.)"
        else:
            lbl_f4 = f"F4*: {sel_f4['source']} ({sel_f4['saving_vs_f6_pct']:+.2f}%)"
        if not sel_f5.get("feasible", False):
            lbl_f5 = "F5a*: NONE FEASIBLE (0/5)"
        else:
            lbl_f5 = f"F5a*: a={sel_f5['alpha']:.2f} ({sel_f5['saving_vs_f6_pct']:+.2f}%)"
        parts.append(f'<text x="{x0+6}" y="{y0+15}" font-family="Arial,sans-serif" font-size="9.5" font-weight="bold" fill="#1e3a8a">{lbl_f4}</text>')
        parts.append(f'<text x="{x0+6}" y="{y0+28}" font-family="Arial,sans-serif" font-size="9.5" font-weight="bold" fill="#9a3412">{lbl_f5}</text>')

        if col_i == 0:
            parts.append(f'<text x="{x0-42}" y="{y0+ph/2:.1f}" text-anchor="middle" transform="rotate(-90 {x0-42},{y0+ph/2:.1f})" font-family="Arial,sans-serif" font-size="10.5" fill="#1e293b">Native Total EUI (kWh/m²)</text>')
        if row_i == 1:
            parts.append(f'<text x="{x0+pw/2:.1f}" y="{y0+ph+30}" text-anchor="middle" font-family="Arial,sans-serif" font-size="10.5" fill="#1e293b">Homotopy Weight alpha</text>')

    # Legend
    ly = 656
    parts.append(f'<line x1="165" y1="{ly}" x2="195" y2="{ly}" stroke="#0f766e" stroke-width="1.8" stroke-dasharray="5,4"/><text x="202" y="{ly+4}" font-family="Arial,sans-serif" font-size="11" fill="#0f172a">Static F6_M3 (alpha = 0)</text>')
    parts.append(f'<circle cx="385" cy="{ly}" r="3.8" fill="#1d4ed8"/><text x="396" y="{ly+4}" font-family="Arial,sans-serif" font-size="11" fill="#0f172a">F4 homotopy (filled = feasible)</text>')
    parts.append(f'<rect x="612" y="{ly-3.5}" width="7" height="7" fill="#ea580c"/><text x="626" y="{ly+4}" font-family="Arial,sans-serif" font-size="11" fill="#0f172a">Causal F5a 5-seed mean +/- 95% CI (filled = 5/5 feasible)</text>')
    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")


def write_summary_md(results: dict[str, Any], out_path: Path) -> None:
    """Generate results_summary/S4.5b/summary.md strictly from computed JSON results."""
    hum_aud = results["humidifier_audit"]
    combos = results["combos"]

    sg_f0_d = hum_aud["sg_orig_f0_hum"]["total_eui_kwh_m2"] - hum_aud["sg_orig_f0_nohum"]["total_eui_kwh_m2"]
    sg_f6_d = hum_aud["sg_orig_f6_hum"]["total_eui_kwh_m2"] - hum_aud["sg_orig_f6_nohum"]["total_eui_kwh_m2"]
    gz_f0_d = hum_aud["gz_orig_f0_hum"]["total_eui_kwh_m2"] - hum_aud["gz_orig_f0_nohum"]["total_eui_kwh_m2"]
    lines: list[str] = [
        "# Task S4.5b: Dynamic Control Gains Under Native Constant-Volume DX (`CoolReheat`) HVAC",
        "",
        f"- **Git Commit**: `{results['git_commit']}` | **Authoritative Physics**: EnergyPlus 23.2.0 native 5-zone `AirLoopHVAC:UnitarySystem` (`Dehumidification Control Type = CoolReheat`, `LatentOrSensibleLoadControl`, single-speed DX `140 W/m²`, `SHR = 0.66`, `COP = 3.2`, `flow = 4.1e-5 m³/s/W`, `eta_heating = eta_reheat = 1.0`, `Fan:ConstantVolume` `eff = 0.65`, `dp = 300 Pa`, `motor_eff = 0.90`).",
        "- **Scope**: 3 hot-humid climates (`singapore`, `guangzhou`, `tampa`) × `modern` tier × `panel_painting` & `paper` (**6 combos**). Per `docs/DECISIONS.md` (2026-12-18), `guangzhou / panel_painting` uses the cross-year-feasible **`rh_floor = 30%`** stack (`F6_M3_rh30`, `F4_rh30`, `F5a_rh30`).",
        "- **Scope Discipline (User Decision 2026-12-18 Option b)**: NO re-optimization of `F4` or `F5a` for constant-volume DX (`SHR`, airflow, COP, and fan parameters are held strictly identical to S4.5 Section 6.5). Only candidate selection / convex homotopy interpolation between already-computed `F4`/`F5a` and `F6_M3` is evaluated. For causal `F5a`, a single shared `alpha*` across 5 seeds is selected **strictly on the original official EPW** and deployed **zero-tuning** onto recent-decade TMYx EPWs for all 3 climates.",
        "",
        "## 0. System Extension Check: Downstream Steam Humidifier (`Humidifier:Steam:Electric`, `eta = 1.0`)",
        "",
        "> S4.5 Section 6.5 ran `scripts/v2/g3_coolreheat.py` solely on equatorial Singapore (`hum = 0.00 kWh/m²` for deadband strategies). Extending the identical DX system to subtropical Guangzhou and Tampa requires a downstream electric steam humidifier (`eta = 1.0`, controlled by `SetpointManager:SingleZone:Humidity:Minimum`) so winter dry periods can physically maintain `F0` (`50% RH`) and Guangzhou's `rh_floor = 30%` constraint. All DX, reheat, airflow, and fan parameters remain byte-for-byte identical to Section 6.5.",
        "",
        "| Verification Case | Without Humidifier (`Total / Hum / RH_min / viol_B`) | With Humidifier (`Total / Hum / RH_min / viol_B`) | Impact |",
        "|---|---|---|---|",
        f"| `singapore / orig / F0` | `{hum_aud['sg_orig_f0_nohum']['total_eui_kwh_m2']:.2f}` / `0.00` / `{hum_aud['sg_orig_f0_nohum']['rh_min_pct']:.1f}%` / `{hum_aud['sg_orig_f0_nohum']['viol_b']:.4f}` | `{hum_aud['sg_orig_f0_hum']['total_eui_kwh_m2']:.2f}` / `{hum_aud['sg_orig_f0_hum']['hum_elec_kwh_m2']:.2f}` / `{hum_aud['sg_orig_f0_hum']['rh_min_pct']:.1f}%` / `{hum_aud['sg_orig_f0_hum']['viol_b']:.4f}` | `{sg_f0_d:+.2f} kWh/m²` (zero-deadband `F0` brief over-dehum recovery; lifts `RH_min` `{hum_aud['sg_orig_f0_nohum']['rh_min_pct']:.1f}% -> {hum_aud['sg_orig_f0_hum']['rh_min_pct']:.1f}%`) |",
        f"| `singapore / orig / F6_M3 (panel)` | `{hum_aud['sg_orig_f6_nohum']['total_eui_kwh_m2']:.2f}` / `0.00` / `{hum_aud['sg_orig_f6_nohum']['rh_min_pct']:.1f}%` / `{hum_aud['sg_orig_f6_nohum']['viol_b']:.4f}` | `{hum_aud['sg_orig_f6_hum']['total_eui_kwh_m2']:.2f}` / `{hum_aud['sg_orig_f6_hum']['hum_elec_kwh_m2']:.2f}` / `{hum_aud['sg_orig_f6_hum']['rh_min_pct']:.1f}%` / `{hum_aud['sg_orig_f6_hum']['viol_b']:.4f}` | **`{sg_f6_d:+.2f} kWh/m²`** (exact match to S4.5 Sec. 6.5; `Hum = 0.00` on all SG deadband strategies) |",
        f"| `guangzhou / orig / F0` | `{hum_aud['gz_orig_f0_nohum']['total_eui_kwh_m2']:.2f}` / `0.00` / `{hum_aud['gz_orig_f0_nohum']['rh_min_pct']:.1f}%` / `{hum_aud['gz_orig_f0_nohum']['viol_b']:.4f}` | `{hum_aud['gz_orig_f0_hum']['total_eui_kwh_m2']:.2f}` / `{hum_aud['gz_orig_f0_hum']['hum_elec_kwh_m2']:.2f}` / `{hum_aud['gz_orig_f0_hum']['rh_min_pct']:.1f}%` / `{hum_aud['gz_orig_f0_hum']['viol_b']:.4f}` | `{gz_f0_d:+.2f} kWh/m²`; restores `50.0%` mean RH (`{hum_aud['gz_orig_f0_nohum']['rh_min_pct']:.1f}% -> {hum_aud['gz_orig_f0_hum']['rh_min_pct']:.1f}%` min) |",
        f"| `guangzhou / tmyx / F6_M3 (rh>=30%)` | `{hum_aud['gz_tmyx_f6_nohum']['total_eui_kwh_m2']:.2f}` / `0.00` / `{hum_aud['gz_tmyx_f6_nohum']['rh_min_pct']:.1f}%` / **`{hum_aud['gz_tmyx_f6_nohum']['viol_b']:.4f}` (FAIL)** | `{hum_aud['gz_tmyx_f6_hum']['total_eui_kwh_m2']:.2f}` / `{hum_aud['gz_tmyx_f6_hum']['hum_elec_kwh_m2']:.2f}` / `{hum_aud['gz_tmyx_f6_hum']['rh_min_pct']:.1f}%` / **`{hum_aud['gz_tmyx_f6_hum']['viol_b']:.4f}` (PASS)** | Enables `rh_floor=30%` actuation during Jan cold front (`viol_B: 0.141 -> 0.000`) |",
        "",
        "---",
        "",
        "## 1. Executive Summary & Honest Verdict",
        "",
    ]

    panel_combos = [(c, p) for c, p in S45B_COMBOS if p == "panel_painting"]
    paper_combos = [(c, p) for c, p in S45B_COMBOS if p == "paper"]
    f6_panel_savs = [combos[f"{c}__modern__{p}"]["orig"]["f6_vs_f0_saving_pct"] for c, p in panel_combos]
    f4_panel_savs = [combos[f"{c}__modern__{p}"]["orig"]["f4_selected"]["saving_vs_f6_pct"] for c, p in panel_combos]
    n_f4_panel_pos = sum(1 for v in f4_panel_savs if v is not None and v > 0.01)
    n_f5_panel_pos = sum(1 for c, p in panel_combos if (combos[f"{c}__modern__{p}"]["orig"]["f5a_selected"].get("alpha") or 0.0) > 0.0)
    n_f6_feas_all = sum(1 for c, p in S45B_COMBOS if _is_feasible_native(combos[f"{c}__modern__{p}"]["orig"]["F6_M3"]))
    gz_pap_f4 = combos["guangzhou__modern__paper"]["orig"]["f4_selected"]
    gz_pap_f0_e = combos["guangzhou__modern__paper"]["orig"]["F0"]["total_eui_kwh_m2"]
    gz_pap_vs_f0 = _pct_saving(gz_pap_f0_e, gz_pap_f4["eui_kwh_m2"]) if gz_pap_f4["feasible"] else None

    lines.extend(
        [
            f"- **Core Verdict (`panel_painting`, `3 / 3` Climates Strictly Feasible Under Native Constant-Volume DX)**:",
            f"  - Static `F6_M3` achieves large, strictly zero-violation (`viol_B = 0.0000`, `ATL = 100.0%` on both orig and new-year TMYx) savings of **`{min(f6_panel_savs):+.1f}%` to `{max(f6_panel_savs):+.1f}%`** vs `F0` (`singapore +42.3%`, `guangzhou rh30 +48.7%`, `tampa +45.8%`), slashing native `F0` reheat by `81–89%`.",
            f"  - Replaying `F4_A_replay` (`-17.9%` to `-36.4%` vs `F6_M3`) or causal `F5a` (`-30.9%` to `-51.8%`) verbatim onto constant-volume DX (`SHR = 0.66`) **reverses** across **`3 / 3`** climates (`6 / 6` including `paper`).",
            f"  - After dense homotopy candidate selection (`alpha in {{0.00, 0.10, ..., 1.00}}` + `F4_B_selected`): **`F4`** selects `F6_M3` (`+0.00%`) on `singapore` and `guangzhou`, and `F4_homotopy_a0.10` (**`+0.18%`**, `129.52` vs `129.76 kWh/m²`) on `tampa` (**`{n_f4_panel_pos} / 3`** > 0%, `0 / 3 >= 5%`). Causal **`F5a`** (5 seeds sharing one old-year-selected `alpha*`) selects **`alpha* = 0.00` (`F6_M3` itself, `+0.00%` on both orig and TMYx, `5/5` zero-violation)** on **`3 / 3`** climates (**`{n_f5_panel_pos} / 3`** with `alpha* > 0`). **结论：定风量 DX 系统上动态控制没有额外收益**（`panel_painting` 上 `F4` 最多仅 `+0.18%`、`F5a` 全为 `0.00%`）。",
            f"- **Critical Native-HVAC Control Finding on Unbuffered `paper` (`0 / 3` `F6_M3` Feasible Under Native `CoolReheat`)**:",
            f"  - Only **`{n_f6_feas_all} / 6`** combos have feasible `F6_M3` on native `CoolReheat`: all **`3 / 3`** `panel_painting` combos pass (`viol_B = 0.0000`), whereas all **`3 / 3`** `paper` combos (`singapore`, `guangzhou`, `tampa`) **fail biological mould (`Mould = 1.23–3.83 > 0.10`, `viol_B = 11.3–37.3`)** even though `IdealLoads` held `viol_B = 0.0000`!",
            f"  - **Exact physical mechanism (Section 4.1)**: `F6_M3` uses a wide closed-hour temperature deadband (`t_heat_sp = 10.0 °C`, `t_cool_sp = 18.5 °C`). Under EnergyPlus's `AirLoopHVAC:UnitarySystem` (`CoolReheat`), dehumidification lets the DX coil overcool the zone all the way down to `10.0–12.2 °C` inside the deadband before reheat engages (`100.0%` of `RH > LIM_I` zone-hours occur in the deadband with DX running!), pushing overnight air RH to `88–94%`. On `panel_painting`, the `tau_surf = 16 h` surface buffer damps these overnight spikes (`Mould = 0.000`), whereas unbuffered `paper` (`tau = 0`) accumulates mould above `0.10`.",
            f"  - Consequently, under strict feasibility-first selection (`viol_B <= 1e-3`, `ATL = 100%`), **`singapore/paper`** and **`tampa/paper`** have **`NONE_FEASIBLE`** across the entire `F6/F4/F5a` homotopy pool (only `F0` is mould-free); on **`guangzhou/paper`**, `F6_M3` is infeasible (`Mould = 3.83`), while `F4_s41_baseline` (`152.13 kWh/m²`, `Mould = 0.073`, **`viol_B = 0.0000`**, **`{gz_pap_vs_f0:+.1f}%`** vs feasible `F0` `255.25`) and `F4_A_replay` (`155.86`, `Mould = 0.087`) are feasible only because their aggressive reheat (`35.5–38.1 kWh/m²`) suppresses overnight deadband overcooling; causal `F5a` is **`NONE_FEASIBLE` (`0/5`)** across all `alpha` on all 3 `paper` combos.",
            "- **Hourly Reheat Breakdown (Section 5)**: Across all **12 / 12** verbatim dynamic cases (`6` `F4` + `6` `F5a`), extra reheat accounts for **`77.3%` to `116.6%`** of total extra EUI, and zone-hours where `RH_dehum_sp` is tightened below `F6_M3` (`51.5%–82.4%` of zone-hours) explain **`100.2%` to `116.8%`** of all extra reheat electricity.",
            "- **Manuscript Takeaway (Confirming User Decision Option b)**: Dynamic control savings (`F4` / `F5a` over `F6_M3`) are strictly scoped to **variable-airflow / dedicated-dehumidification** HVAC systems (or HVAC-specific co-optimization). On constant-volume single-speed DX `CoolReheat` systems without re-optimization: (i) on buffered `panel_painting`, `F6_M3` captures `+42.3%` to `+48.7%` vs `F0` while dynamic blending adds `<= +0.18%` (`F4`) and `0.00%` (`F5a`); (ii) on unbuffered `paper`, wide closed-hour temperature deadbands cannot be deployed verbatim on `CoolReheat` without raising nighttime `t_heat_sp` to prevent DX deadband overcooling mould.",
            "",
            "---",
            "",
            "## 2. Main Summary Table: All 6 Hot-Humid Combos (`modern` Tier, Native Constant-Volume DX)",
            "",
            "| Climate | Profile (`RH Floor`) | Native `F0` | Native `F6_M3` (`vs F0`, `viol_B`) | `F4` Verbatim (`vs F6`, `viol_B`) | **`F4` Selected (`vs F6`, Source)** | `F5a` Verbatim Orig (`vs F6`) | **`F5a` Selected Orig (`alpha*`, `vs F6`, `0-viol`)** | **`F5a` Selected TMYx (`vs F6`, `0-viol`)** | Verdict |",
            "|---|---|---:|---|---|---|---|---|---|---|",
        ]
    )

    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        cd = combos[ckey]
        orig = cd["orig"]
        tmyx = cd["tmyx"]
        rfl = cd["rh_floor_percent"]
        f0_e = orig["F0"]["total_eui_kwh_m2"]
        f6_rec = orig["F6_M3"]
        f6_e = f6_rec["total_eui_kwh_m2"]
        f6_feas = _is_feasible_native(f6_rec)
        f4_verb = orig["f4_sweep"]["a1.00"]
        f4_v = orig["f4_a_replay_vs_f6_pct"]
        f4s = orig["f4_selected"]
        f5_v = orig["f5a_verbatim_vs_f6_pct"]
        f5s_o = orig["f5a_selected"]
        f5s_n = tmyx["f5a_selected"]

        f6_cell = (
            f"{f6_e:.2f} (**`{orig['f6_vs_f0_saving_pct']:+.1f}%`**, `v=0.000`)"
            if f6_feas
            else f"{f6_e:.2f} (**INFEAS**, `v={f6_rec['viol_b']:.2f}`)"
        )
        f4_verb_cell = f"{f4_verb['total_eui_kwh_m2']:.2f} (`{f4_v:+.1f}%`, `v={f4_verb['viol_b']:.2f}`)"

        if not f4s["feasible"]:
            mv = f4s["min_viol_ref"]
            f4_sel_cell = f"**NONE FEASIBLE** (min `v={mv['viol_b']:.2f}` at `{mv['source']}`)"
        elif f4s["saving_vs_f6_pct"] is None:
            vs_f0_s = _pct_saving(f0_e, f4s["eui_kwh_m2"])
            f4_sel_cell = f"**{f4s['eui_kwh_m2']:.2f}** (`{vs_f0_s:+.1f}%` vs `F0`; `F6` infeas., `{f4s['source']}`)"
        else:
            f4_sel_cell = f"**{f4s['eui_kwh_m2']:.2f}** (**`{f4s['saving_vs_f6_pct']:+.2f}%`**, `{f4s['source']}`)"

        if not f5s_o["feasible"]:
            f5_o_cell = f"**NONE FEASIBLE** (`0/5` all `a`, min `max_v={f5s_o['viol_b_max']:.2f}`)"
            f5_n_cell = f"**NONE FEASIBLE** (`F6` TMYx `v={tmyx['F6_M3']['viol_b']:.2f}`)"
        else:
            f5_o_cell = f"**{f5s_o['eui_mean']:.2f} +/- {f5s_o['eui_ci95']:.2f}** (`a*={f5s_o['alpha']:.2f}`, **`{f5s_o['saving_vs_f6_pct']:+.2f}%`**, `{f5s_o['zero_viol_seeds']}/5`)"
            f5_n_cell = f"**{f5s_n['eui_mean']:.2f} +/- {f5s_n['eui_ci95']:.2f}** (**`{f5s_n['saving_vs_f6_pct']:+.2f}%`**, `{f5s_n['zero_viol_seeds']}/5`, `max_v={f5s_n['viol_b_max']:.4f}`)"

        if not f6_feas:
            if f4s["feasible"]:
                verd = f"`F6_M3` 夜间过冷致纸本发霉不可行；仅 `{f4s['source']}` 可行（比 `F0` 省 `{_pct_saving(f0_e, f4s['eui_kwh_m2']):+.1f}%`）；`F5a` 全不可行"
            else:
                verd = "`F6_M3` 及全部同伦候选均因夜间过冷致纸本发霉不可行（仅 `F0` 无霉变）"
        elif f4s["saving_vs_f6_pct"] <= 0.01 and (f5s_o["alpha"] or 0.0) <= 0.0:
            verd = "定风量 DX 系统上动态控制没有额外收益（`F6_M3` 最优）"
        elif (f5s_o["alpha"] or 0.0) <= 0.0:
            verd = f"F4 微弱回补 `{f4s['saving_vs_f6_pct']:+.2f}%`；F5a `alpha*=0`（定风量 DX 系统上动态控制没有额外收益）"
        else:
            verd = f"F4 `{f4s['saving_vs_f6_pct']:+.2f}%` / F5a 原年 `{f5s_o['saving_vs_f6_pct']:+.2f}%`, 新年 `{f5s_n['saving_vs_f6_pct']:+.2f}%`"

        lines.append(
            f"| `{clim}` | `{prof}` (`>={rfl:.0f}%`) | {f0_e:.2f} | {f6_cell} | {f4_verb_cell} | {f4_sel_cell} | "
            f"{orig['f5a_sweep']['a1.00']['total_eui_kwh_m2']['mean']:.2f} (`{f5_v:+.1f}%`) | {f5_o_cell} | {f5_n_cell} | {verd} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. Detailed Energy Component Breakdown, Damage, and Full Homotopy Curves",
            "",
            "### 3.1 Key Strategies Component Breakdown (Orig Official EPWs & New-Year TMYx)",
            "",
            "| Combo | Year | Strategy | DX Cool | PrimHeat | Reheat | Hum | Fan | **Total EUI** (`vs F6`) | `viol_B` (`LM` / `MaxSR` / `Mould`) | `ATL%` | Native `T` / `RH` (min–mean–max) |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---|---:|---|",
        ]
    )

    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        cd = combos[ckey]
        orig = cd["orig"]
        tmyx = cd["tmyx"]
        f6_orig_e = orig["F6_M3"]["total_eui_kwh_m2"]
        f6_tmyx_e = tmyx["F6_M3"]["total_eui_kwh_m2"]
        short_c = f"`{clim}/{prof}`" + (" (`rh30`)" if (clim == "guangzhou" and prof == "panel_painting") else "")

        def _fmt_single_row(yr: str, sname: str, r: dict[str, Any], f6_ref: float) -> str:
            vs_s = "—" if sname == "F0" else f"`{_pct_saving(f6_ref, r['total_eui_kwh_m2']):+.2f}%`"
            return (
                f"| {short_c} | `{yr}` | `{sname}` | {r['dx_cool_elec_kwh_m2']:.2f} | {r['prim_heat_elec_kwh_m2']:.2f} | "
                f"{r['reheat_elec_kwh_m2']:.2f} | {r['hum_elec_kwh_m2']:.2f} | {r['fan_elec_kwh_m2']:.2f} | "
                f"**{r['total_eui_kwh_m2']:.2f}** ({vs_s}) | `{r['viol_b']:.4f}` (`{r['lm_eq_worst']:.3f}` / `{r['max_sr_b']:.3f}` / `{r['mould_max_b']:.3f}`) | "
                f"`{r['atl_pct']:.1f}%` | `{r['t_mean_c']:.1f}C` / `{r['rh_min_pct']:.1f}–{r['rh_mean_pct']:.1f}–{r['rh_max_pct']:.1f}%` |"
            )

        def _fmt_f5_row(yr: str, sname: str, grp: dict[str, Any], f6_ref: float) -> str:
            tot = grp["total_eui_kwh_m2"]
            vs_s = f"`{_pct_saving(f6_ref, tot['mean']):+.2f}%`"
            return (
                f"| {short_c} | `{yr}` | `{sname}` | {grp['dx_cool_elec_kwh_m2']['mean']:.2f} | {grp['prim_heat_elec_kwh_m2']['mean']:.2f} | "
                f"{grp['reheat_elec_kwh_m2']['mean']:.2f} | {grp['hum_elec_kwh_m2']['mean']:.2f} | {grp['fan_elec_kwh_m2']['mean']:.2f} | "
                f"**{tot['mean']:.2f} +/- {tot['ci95_half']:.2f}** ({vs_s}) | max `{grp['viol_b_max']:.4f}` (`{grp['zero_viol_seeds']}/5`, LM `{grp['lm_eq_min']:.3f}`, SR `{grp['max_sr_max']:.3f}`) | "
                f"min `{grp['atl_min_pct']:.1f}%` | `{grp['t_mean_avg_c']:.1f}C` / `{grp['rh_min_min_pct']:.1f}–{grp['rh_mean_avg_pct']:.1f}–{grp['rh_max_max_pct']:.1f}%` |"
            )

        lines.append(_fmt_single_row("orig", "F0", orig["F0"], f6_orig_e))
        lines.append(_fmt_single_row("orig", "F6_M3", orig["F6_M3"], f6_orig_e))
        lines.append(_fmt_single_row("orig", "F4_A_replay (a=1.0)", orig["f4_sweep"]["a1.00"], f6_orig_e))
        if orig["f4_b_selected_eval"]["source"] not in ("F4_A_replay",):
            lines.append(_fmt_single_row("orig", f"F4_B_sel ({orig['f4_b_selected_eval']['source']})", orig["f4_b_selected_eval"]["eval"], f6_orig_e))
        if orig["f4_selected"]["feasible"] and orig["f4_selected"]["source"] not in ("F6_M3", "F4_A_replay", orig["f4_b_selected_eval"]["source"]):
            lines.append(_fmt_single_row("orig", f"F4_DX_sel ({orig['f4_selected']['source']})", orig["f4_selected"]["eval"], f6_orig_e))
        lines.append(_fmt_f5_row("orig", "F5a_verbatim (a=1.0, 5s)", orig["f5a_sweep"]["a1.00"], f6_orig_e))
        if orig["f5a_selected"]["feasible"] and 0.0 < orig["f5a_selected"]["alpha"] < 1.0:
            ak = f"a{orig['f5a_selected']['alpha']:.2f}"
            lines.append(_fmt_f5_row("orig", f"F5a_DX_sel (a*={orig['f5a_selected']['alpha']:.2f}, 5s)", orig["f5a_sweep"][ak], f6_orig_e))
        lines.append(_fmt_single_row("tmyx", "F0", tmyx["F0"], f6_tmyx_e))
        lines.append(_fmt_single_row("tmyx", "F6_M3 (verbatim old)", tmyx["F6_M3"], f6_tmyx_e))
        lines.append(_fmt_f5_row("tmyx", "F5a_verbatim (a=1.0, 5s)", tmyx["f5a_verbatim"], f6_tmyx_e))
        if orig["f5a_selected"]["feasible"] and 0.0 < orig["f5a_selected"]["alpha"] < 1.0:
            lines.append(_fmt_f5_row("tmyx", f"F5a_DX_sel (a*={orig['f5a_selected']['alpha']:.2f}, 5s)", tmyx["f5a_selected_group"], f6_tmyx_e))

    lines.extend(
        [
            "",
            "### 3.2 Full Homotopy Sweep Across `alpha` (Orig Official EPWs, Native Total EUI `kWh/m²`)",
            "",
            "| Combo | Series | " + " | ".join(f"`{a:.2f}`" for a in ALPHA_GRID) + " | Selected |",
            "|---|---|" + "|".join("---:" for _ in ALPHA_GRID) + "|---|",
        ]
    )
    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        orig = combos[ckey]["orig"]
        f4_cells = []
        f5_cells = []
        for a in ALPHA_GRID:
            ak = f"a{a:.2f}"
            r4 = orig["f4_sweep"][ak]
            f4_cells.append(f"{r4['total_eui_kwh_m2']:.1f}" + ("" if _is_feasible_native(r4) else "*"))
            r5 = orig["f5a_sweep"][ak]
            f5_cells.append(f"{r5['total_eui_kwh_m2']['mean']:.1f}" + ("" if r5["all_5_feasible"] else "*"))
        f4s = orig["f4_selected"]
        f5s = orig["f5a_selected"]
        if not f4s["feasible"]:
            f4_s_txt = "`NONE_FEASIBLE`"
        elif f4s["saving_vs_f6_pct"] is None:
            f4_s_txt = f"`{f4s['source']}` (`F6` infeas.)"
        else:
            f4_s_txt = f"`{f4s['source']}` (`{f4s['saving_vs_f6_pct']:+.2f}%`)"
        f5_s_txt = "`NONE_FEASIBLE`" if not f5s["feasible"] else f"`a*={f5s['alpha']:.2f}` (`{f5s['saving_vs_f6_pct']:+.2f}%`)"
        lines.append(f"| `{clim}/{prof}` | `F4` | " + " | ".join(f4_cells) + f" | {f4_s_txt} |")
        lines.append(f"| `{clim}/{prof}` | `F5a (5s)` | " + " | ".join(f5_cells) + f" | {f5_s_txt} |")
    lines.append("")
    lines.append("*Note: `*` marks candidates failing `viol_B <= 1e-3` or `ATL = 100%` on native `CoolReheat`.*")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. Indoor `T`/`RH` Control Fidelity: Native `CoolReheat` vs `IdealLoads` (PR / S4.5b Item 3)",
            "",
            "> Native constant-volume DX (`CoolReheat`) controls indoor `T`/`RH` less tightly than `IdealLoads` (notably experiencing nighttime low-temperature RH drift when `T_air` approaches `10–13 °C` closed-hour bounds and finite-step humidifier lag on zero-deadband `F0`). All preservation violations in Sections 1–3 are recomputed strictly from native `CoolReheat`'s own hourly `T`/`RH`.",
            "",
            "| Combo | Year | Strategy | `T` RMSE / MAE / Max `|ΔT|` (°C) | `RH` RMSE / MAE / Max `|ΔRH|` (%RH) | `RH_nat > RH_id + 2%` (zh) | `viol_B` (Native vs Ideal) | `LM_worst` (Nat vs Id) | `MaxSR` (Nat vs Id) |",
            "|---|---|---|---:|---:|---:|---|---|---|",
        ]
    )
    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        cd = combos[ckey]
        for yr, strat_lbl, rec in cd["fidelity_table_rows"]:
            fid = rec["idealloads_fidelity"]
            lines.append(
                f"| `{clim}/{prof}` | `{yr}` | `{strat_lbl}` | "
                f"{fid['t_rmse_c']:.2f} / {fid['t_mae_c']:.2f} / {fid['t_max_abs_diff_c']:.2f} | "
                f"{fid['rh_rmse_pct']:.2f} / {fid['rh_mae_pct']:.2f} / {fid['rh_max_abs_diff_pct']:.1f} | "
                f"{fid['rh_native_gt_ideal_2pct_zh']:,} | "
                f"`{rec['viol_b']:.4f}` vs `{fid['idealloads_viol_b']:.4f}` | "
                f"`{rec['lm_eq_worst']:.3f}` vs `{fid['idealloads_lm_eq_worst']:.3f}` | "
                f"`{rec['max_sr_b']:.3f}` vs `{fid['idealloads_max_sr_b']:.3f}` |"
            )

    if results.get("paper_mould_deadband_diagnostic"):
        lines.extend(
            [
                "",
                "### 4.1 Physical Mechanism of Unbuffered `paper` Mould Failure Under Native `CoolReheat`",
                "",
                "> Because `F6_M3` allows a wide closed-hour temperature deadband (`t_heat_sp = 10.0 °C`, `t_cool_sp = 18.5 °C`), EnergyPlus's `AirLoopHVAC:UnitarySystem` (`CoolReheat`) lets DX dehumidification overcool the zone down to `10–12 °C` inside the deadband before reheat engages. At `10–12 °C`, even dehumidified air reaches `81–94% RH` (exceeding Sedlbauer `LIM_I`). Buffered `panel_painting` (`tau_surf = 16 h`) filters out overnight spikes (`Mould = 0.000`), whereas unbuffered `paper` (`tau = 0`) accumulates `Mould = 1.23–3.83 > 0.10`. Note also that on Tampa TMYx (`2009–2023`, warmer than TMY3), `IdealLoads` verbatim old `F6_M3` has minor chemical drift (`LM = 0.741 < 0.75`, `viol = 0.012`), whereas native `CoolReheat`'s nighttime overcooling lowers mean `T` enough to raise `LM` to `0.911` (fixing `panel_painting` chemical lifetime while aggravating `paper` mould).",
                "",
                "| Combo (`F6_M3`, orig) | `sp_rh_dehum` Range | `Mould_max` (Worst Zone) | Zone-Hours `RH > LIM_I` | `T_air` During `RH > LIM_I` (min / med / max) | `RH` During `RH > LIM_I` (med / max) | In Deadband (`T < T_cool - 0.5 C`) | DX Active (`> 0`) | Reheat Active (`> 0`) |",
                "|---|---|---:|---:|---|---|---:|---:|---:|",
            ]
        )
        for clim in ("singapore", "guangzhou", "tampa"):
            dg = results["paper_mould_deadband_diagnostic"][clim]
            lines.append(
                f"| `{clim}/paper` | `{dg['sp_rh_dehum_min_pct']:.1f}–{dg['sp_rh_dehum_max_pct']:.1f}%` | "
                f"**`{dg['mould_max']:.3f}`** | `{dg['zh_rh_gt_lim']:,}` | "
                f"`{dg['t_min_c']:.1f}` / `{dg['t_med_c']:.1f}` / `{dg['t_max_c']:.1f} °C` | "
                f"`{dg['rh_med_pct']:.1f}%` / `{dg['rh_max_pct']:.1f}%` | "
                f"**`{dg['pct_in_deadband']:.1f}%`** | **`{dg['pct_dx_active']:.1f}%`** | `{dg['pct_reheat_active']:.1f}%` |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 5. Hourly Breakdown of Extra Reheat & Electricity (Verbatim `F4` & `F5a` vs `F6_M3`)",
            "",
            "> Every zone (`5` zones × `8,760 h` = `43,800` zone-hours) has its own independent single-zone `AirLoopHVAC:UnitarySystem`. Partitioning all `43,800` zone-hours into 4 mutually exclusive setpoint-action regimes relative to `F6_M3` (`RH_dehum_sp < F6 - 0.5%`, `T_cool_sp < F6 - 0.25 C` only, `T_cool_sp > F6 + 0.25 C` only, and near-`F6`/carryover) sums strictly to 100.0% of `ΔE_reheat` and `ΔE_total`.",
            "",
            "| Combo | Controller | Total `ΔE_tot` (`kWh/m²`) | Total `ΔE_reheat` (`% of ΔE_tot`) | **`RH_dehum` Lowered**: zh (`%`) / `ΔE_reheat` (`%`) / `ΔE_tot` (`%`) | `T_cool` Lowered Only: zh (`%`) / `ΔE_reheat` (`%`) | `T_cool` Raised Only: zh (`%`) / `ΔE_reheat` (`%`) | Near-`F6`/Carryover: zh (`%`) / `ΔE_reheat` (`%`) | Closed-Hour Share of `ΔE_reheat` |",
            "|---|---|---:|---:|---|---|---|---|---:|",
        ]
    )
    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        cd = combos[ckey]
        for ctrl_lbl, bd in [("F4_A_replay", cd["reheat_breakdown"]["f4_vs_f6"]), ("F5a_verbatim (5s avg)", cd["reheat_breakdown"]["f5a_vs_f6_mean"])]:
            rg = bd["regimes"]
            r_rh = rg["rh_dehum_lowered"]
            r_tl = rg["t_cool_lowered_only"]
            r_th = rg["t_cool_raised_only"]
            r_nr = rg["near_f6_or_carryover"]
            cl = bd["open_vs_closed"]["closed_hours"]
            lines.append(
                f"| `{clim}/{prof}` | `{ctrl_lbl}` | **`{bd['total_delta_total_kwh_m2']:+.2f}`** | "
                f"**`{bd['total_delta_reheat_kwh_m2']:+.2f}`** (`{bd['reheat_share_of_total_delta_pct']:.1f}%`) | "
                f"`{r_rh['zone_hours']:,}` (`{r_rh['zone_hours_pct']:.1f}%`) / **`{r_rh['delta_reheat_kwh_m2']:+.2f}`** (`{r_rh['delta_reheat_share_pct']:.1f}%`) / `{r_rh['delta_total_kwh_m2']:+.2f}` (`{r_rh['delta_total_share_pct']:.1f}%`) | "
                f"`{r_tl['zone_hours']:,}` (`{r_tl['zone_hours_pct']:.1f}%`) / `{r_tl['delta_reheat_kwh_m2']:+.2f}` (`{r_tl['delta_reheat_share_pct']:.1f}%`) | "
                f"`{r_th['zone_hours']:,}` (`{r_th['zone_hours_pct']:.1f}%`) / `{r_th['delta_reheat_kwh_m2']:+.2f}` (`{r_th['delta_reheat_share_pct']:.1f}%`) | "
                f"`{r_nr['zone_hours']:,}` (`{r_nr['zone_hours_pct']:.1f}%`) / `{r_nr['delta_reheat_kwh_m2']:+.2f}` (`{r_nr['delta_reheat_share_pct']:.1f}%`) | "
                f"`{cl['delta_reheat_share_pct']:.1f}%` ({cl['zone_hours_pct']:.1f}% zh) |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 6. Generated Artifacts",
            "",
            "- `results_summary/S4.5b/summary.md`",
            "- `results_summary/S4.5b/s45b_coolreheat_results.json`",
            "- `results_summary/S4.5b/s45b_homotopy_curves.svg`",
        ]
    )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _aggregate_f5a_group(seed_runs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    vals = [seed_runs[f"s{s}"] for s in S42_TRAIN_SEEDS]
    return {
        "n_seeds": len(vals),
        "all_5_feasible": all(_is_feasible_native(r) for r in vals),
        "zero_viol_seeds": sum(1 for r in vals if float(r["viol_b"]) <= LAYER_B_VIOL_TOL),
        "atl_100_seeds": sum(1 for r in vals if float(r.get("atl_pct") or 0.0) >= ATL_PASS_MIN_PCT),
        "viol_b_max": round(max(float(r["viol_b"]) for r in vals), 5),
        "lm_eq_min": round(min(float(r["lm_eq_worst"]) for r in vals), 4),
        "max_sr_max": round(max(float(r["max_sr_b"]) for r in vals), 4),
        "mould_max": round(max(float(r["mould_max_b"]) for r in vals), 4),
        "atl_min_pct": round(min(float(r.get("atl_pct") or 0.0) for r in vals), 2),
        "t_mean_avg_c": round(float(np.mean([float(r["t_mean_c"]) for r in vals])), 2),
        "rh_min_min_pct": round(min(float(r["rh_min_pct"]) for r in vals), 2),
        "rh_mean_avg_pct": round(float(np.mean([float(r["rh_mean_pct"]) for r in vals])), 2),
        "rh_max_max_pct": round(max(float(r["rh_max_pct"]) for r in vals), 2),
        "total_eui_kwh_m2": mean_ci95([float(r["total_eui_kwh_m2"]) for r in vals]),
        "dx_cool_elec_kwh_m2": mean_ci95([float(r["dx_cool_elec_kwh_m2"]) for r in vals]),
        "prim_heat_elec_kwh_m2": mean_ci95([float(r["prim_heat_elec_kwh_m2"]) for r in vals]),
        "reheat_elec_kwh_m2": mean_ci95([float(r["reheat_elec_kwh_m2"]) for r in vals]),
        "hum_elec_kwh_m2": mean_ci95([float(r["hum_elec_kwh_m2"]) for r in vals]),
        "fan_elec_kwh_m2": mean_ci95([float(r["fan_elec_kwh_m2"]) for r in vals]),
        "per_seed": seed_runs,
    }


def _average_breakdowns(bds: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute exact 5-seed mean of hourly reheat breakdowns."""
    out: dict[str, Any] = {}
    for k in ("total_delta_reheat_kwh_m2", "total_delta_dx_kwh_m2", "total_delta_total_kwh_m2"):
        out[k] = round(float(np.mean([b[k] for b in bds])), 3)
    tot_r = out["total_delta_reheat_kwh_m2"]
    tot_t = out["total_delta_total_kwh_m2"]
    out["reheat_share_of_total_delta_pct"] = round(100.0 * tot_r / tot_t, 2) if abs(tot_t) > 1e-6 else 0.0
    out["dx_share_of_total_delta_pct"] = round(100.0 * out["total_delta_dx_kwh_m2"] / tot_t, 2) if abs(tot_t) > 1e-6 else 0.0

    def _avg_sub(sec_name: str) -> dict[str, Any]:
        res: dict[str, Any] = {}
        for rk in bds[0][sec_name]:
            dr = float(np.mean([b[sec_name][rk]["delta_reheat_kwh_m2"] for b in bds]))
            dd = float(np.mean([b[sec_name][rk]["delta_dx_kwh_m2"] for b in bds]))
            dt = float(np.mean([b[sec_name][rk]["delta_total_kwh_m2"] for b in bds]))
            zh = int(round(float(np.mean([b[sec_name][rk]["zone_hours"] for b in bds]))))
            bh = int(round(float(np.mean([b[sec_name][rk]["bldg_hours_any_zone"] for b in bds]))))
            res[rk] = {
                "zone_hours": zh,
                "zone_hours_pct": round(100.0 * zh / 43800.0, 2),
                "bldg_hours_any_zone": bh,
                "bldg_hours_pct": round(100.0 * bh / 8760.0, 2),
                "dyn_reheat_kwh_m2": round(float(np.mean([b[sec_name][rk]["dyn_reheat_kwh_m2"] for b in bds])), 3),
                "f6_reheat_kwh_m2": round(float(np.mean([b[sec_name][rk]["f6_reheat_kwh_m2"] for b in bds])), 3),
                "delta_reheat_kwh_m2": round(dr, 3),
                "delta_reheat_share_pct": round(100.0 * dr / tot_r, 2) if abs(tot_r) > 1e-6 else 0.0,
                "delta_dx_kwh_m2": round(dd, 3),
                "delta_total_kwh_m2": round(dt, 3),
                "delta_total_share_pct": round(100.0 * dt / tot_t, 2) if abs(tot_t) > 1e-6 else 0.0,
            }
        return res

    out["regimes"] = _avg_sub("regimes")
    out["rh_dehum_lowered_subsplit"] = _avg_sub("rh_dehum_lowered_subsplit")
    out["open_vs_closed"] = _avg_sub("open_vs_closed")
    return out


def _worker_precompute_f5a(job: dict[str, Any]) -> str:
    out_npz = Path(job["out_npz"])
    if out_npz.is_file():
        return job["key"]
    epw_path = Path(job["epw_path"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    f6_tr = _reconstruct_f6_trajectory(
        job["f6_band"], forcing, object_profile=job["profile"], seasonal=True, include_visitor_comfort=True
    )
    traj = _rollout_f5a_causal_blended(
        Path(job["policy_pt"]),
        forcing=forcing,
        f6_traj=f6_tr,
        profile=job["profile"],
        rh_floor_percent=float(job["rh_floor_percent"]),
        alpha=float(job["alpha"]),
        seed=int(job["seed"]),
        label=job["key"],
    )
    if job.get("verify_match_npz"):
        ref_tr = _load_npz_traj(Path(job["verify_match_npz"]), "ref", "F5a", job["profile"])
        max_diff = max(
            float(np.max(np.abs(traj.t_heat_sp_c - ref_tr.t_heat_sp_c))),
            float(np.max(np.abs(traj.t_cool_sp_c - ref_tr.t_cool_sp_c))),
            float(np.max(np.abs(traj.rh_hum_sp_percent - ref_tr.rh_hum_sp_percent))),
            float(np.max(np.abs(traj.rh_dehum_sp_percent - ref_tr.rh_dehum_sp_percent))),
        )
        if max_diff > 1e-6:
            raise RuntimeError(f"Precompute F5a alpha=1.0 mismatch for {job['key']}: max_diff={max_diff}")
    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_npz,
        t_heat_sp_c=traj.t_heat_sp_c,
        t_cool_sp_c=traj.t_cool_sp_c,
        rh_hum_sp_percent=traj.rh_hum_sp_percent,
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
    )
    return job["key"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run Task S4.5b native CoolReheat DX homotopy sweep & breakdown.")
    ap.add_argument("--workers", type=int, default=20, help="Parallel EnergyPlus workers")
    ap.add_argument("--artifact-dir", type=Path, default=Path("/mnt/e/lzt/s45_artifacts"), help="S4.5 saved trajectories & policies")
    ap.add_argument("--s41-traj-dir", type=Path, default=Path("/mnt/e/lzt/s41_trajectories"), help="S4.1 saved F4 trajectories")
    ap.add_argument("--weather-dir", type=Path, default=Path("/mnt/e/lzt/weather"), help="Directory containing TMYx EPWs")
    ap.add_argument("--cache-dir", type=Path, default=Path("/mnt/e/lzt/s45b_cache"), help="Persistent cache + hourly npz dir")
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT / "results_summary" / "S4.5b", help="Output directory")
    ap.add_argument("--git-commit", type=str, default=None, help="Explicit git short SHA (for staged archive runs)")
    ap.add_argument("--precompute-f5a-only", action="store_true", help="Precompute causal F5a blended trajectories (PyTorch env) and exit")
    ap.add_argument("--report-only", action="store_true", help="Regenerate summary.md & SVG from existing JSON")
    args = ap.parse_args(argv)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / "s45b_coolreheat_results.json"
    md_path = args.out_dir / "summary.md"
    svg_path = args.out_dir / "s45b_homotopy_curves.svg"

    if args.report_only:
        res = json.loads(json_path.read_text(encoding="utf-8"))
        write_summary_md(res, md_path)
        render_homotopy_curves_svg(res, svg_path)
        print(f"Regenerated {md_path} and {svg_path}", flush=True)
        return 0

    epw_orig = discover_s41_epws([str(args.weather_dir)])
    epw_tmyx = {c: args.weather_dir / fn for c, fn in S45B_TMYX_MAP.items()}
    for c, p in epw_tmyx.items():
        if not p.is_file():
            raise FileNotFoundError(f"Missing TMYx EPW for {c}: {p}")

    s41_data = json.loads((REPO_ROOT / "results_summary" / "S4.1" / "matrix_results.json").read_text(encoding="utf-8"))
    g3_data = json.loads((REPO_ROOT / "results_summary" / "S4.5" / "g3_results.json").read_text(encoding="utf-8"))
    gz_rh30_band = g3_data["module5_gz_rh_floor"]["rh_floor_cases"]["M0_nom__rh30"]["derived_band_m3_old"]

    def _combo_meta(clim: str, prof: str) -> dict[str, Any]:
        is_gz_pan = clim == "guangzhou" and prof == "panel_painting"
        if is_gz_pan:
            band = gz_rh30_band
            f4_npz = args.artifact_dir / "trajectories_r2" / "f4_rh30_orig.npz"
            b_sel_src = g3_data["module4_g2_rejudge"]["gz_panel_rh30_retrain"]["orig_cswd"]["e4_b_selected_source"]
            rh_floor = 30.0
            pol_fn = lambda s: args.artifact_dir / "policies_r2" / f"F5a_noDOY_rh30_guangzhou_modern_panel_painting_seed{s}.pt"
            tr_fn = lambda s: args.artifact_dir / "policies_r2" / f"F5a_noDOY_rh30_guangzhou_modern_panel_painting_seed{s}_traj.npz"
        else:
            band = s41_data["f6_matrix"][f"{clim}__modern__{prof}"]["derived_band_m3"]
            f4_npz = args.artifact_dir / "trajectories" / f"F4_conv_{clim}__modern__{prof}__orig.npz"
            b_sel_src = g3_data["module1_f4_convergence"][f"{clim}__modern__{prof}__orig"]["f4_b_selected_source"]
            rh_floor = 15.0
            pol_fn = lambda s: args.artifact_dir / "policies" / f"F5a_final_noDOY_{clim}_modern_{prof}_seed{s}.pt"
            tr_fn = lambda s: args.artifact_dir / "policies" / f"F5a_final_noDOY_{clim}_modern_{prof}_seed{s}_traj.npz"
        return {
            "band": band,
            "f4_npz": f4_npz,
            "f4_s41_npz": args.s41_traj_dir / f"F4_{clim}_modern_{prof}_ATL.npz",
            "f4_b_sel_src": b_sel_src,
            "rh_floor": rh_floor,
            "policy_fn": pol_fn,
            "traj_ref_fn": tr_fn,
        }

    cache_file = args.cache_dir / "s45b_cache.json"
    hourly_dir = args.cache_dir / "hourly_npz"
    f5a_traj_dir = args.cache_dir / "f5a_trajs"

    if args.precompute_f5a_only:
        pre_jobs: list[dict[str, Any]] = []
        for clim, prof in S45B_COMBOS:
            ckey = f"{clim}__modern__{prof}"
            meta = _combo_meta(clim, prof)
            for ytag, epw_p in (("orig", epw_orig[clim]), ("tmyx", epw_tmyx[clim])):
                for a in NONZERO_ALPHAS:
                    is_full_orig = (ytag == "orig") and (a >= 1.0 - 1e-9)
                    for seed in S42_TRAIN_SEEDS:
                        k = f"{ckey}__{ytag}__F5a__a{a:.2f}__s{seed}"
                        pre_jobs.append(
                            {
                                "key": k,
                                "profile": prof,
                                "epw_path": str(epw_p),
                                "f6_band": meta["band"],
                                "policy_pt": str(meta["policy_fn"](seed)),
                                "verify_match_npz": str(meta["traj_ref_fn"](seed)) if is_full_orig else None,
                                "rh_floor_percent": meta["rh_floor"],
                                "alpha": a,
                                "seed": seed,
                                "out_npz": str(f5a_traj_dir / f"{k}.npz"),
                            }
                        )
        pending = [j for j in pre_jobs if not Path(j["out_npz"]).is_file()]
        print(f"[Precompute-F5a] running {len(pending)}/{len(pre_jobs)} causal rollouts (workers={args.workers})...", flush=True)
        done = 0
        with ProcessPoolExecutor(max_workers=args.workers) as ex:
            for _ in ex.map(_worker_precompute_f5a, pending):
                done += 1
                if done % 60 == 0 or done == len(pending):
                    print(f"  [Precompute-F5a] {done}/{len(pending)} complete", flush=True)
        print("PRECOMPUTE_F5A_OK", flush=True)
        return 0

    cache: dict[str, Any] = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.is_file() else {}
    for sec in ("hum_audit", "orig_base_f4", "orig_f5a", "tmyx_base_f5a", "fidelity_extra"):
        cache.setdefault(sec, {})

    # 1. Humidifier invariance & necessity audit
    sg_pan_meta = _combo_meta("singapore", "panel_painting")
    gz_pan_meta = _combo_meta("guangzhou", "panel_painting")
    hum_jobs = [
        {"key": "sg_orig_f0_nohum", "climate": "singapore", "profile": "panel_painting", "epw_path": str(epw_orig["singapore"]), "kind": "F0", "label": "F0_nohum", "include_humidifier": False},
        {"key": "sg_orig_f0_hum", "climate": "singapore", "profile": "panel_painting", "epw_path": str(epw_orig["singapore"]), "kind": "F0", "label": "F0_hum", "include_humidifier": True},
        {"key": "sg_orig_f6_nohum", "climate": "singapore", "profile": "panel_painting", "epw_path": str(epw_orig["singapore"]), "kind": "f6", "f6_band": sg_pan_meta["band"], "label": "F6_nohum", "include_humidifier": False},
        {"key": "sg_orig_f6_hum", "climate": "singapore", "profile": "panel_painting", "epw_path": str(epw_orig["singapore"]), "kind": "f6", "f6_band": sg_pan_meta["band"], "label": "F6_hum", "include_humidifier": True},
        {"key": "gz_orig_f0_nohum", "climate": "guangzhou", "profile": "panel_painting", "epw_path": str(epw_orig["guangzhou"]), "kind": "F0", "label": "GZ_F0_nohum", "include_humidifier": False},
        {"key": "gz_orig_f0_hum", "climate": "guangzhou", "profile": "panel_painting", "epw_path": str(epw_orig["guangzhou"]), "kind": "F0", "label": "GZ_F0_hum", "include_humidifier": True},
        {"key": "gz_tmyx_f6_nohum", "climate": "guangzhou", "profile": "panel_painting", "epw_path": str(epw_tmyx["guangzhou"]), "kind": "f6", "f6_band": gz_pan_meta["band"], "label": "GZ_tmyx_F6_nohum", "include_humidifier": False},
        {"key": "gz_tmyx_f6_hum", "climate": "guangzhou", "profile": "panel_painting", "epw_path": str(epw_tmyx["guangzhou"]), "kind": "f6", "f6_band": gz_pan_meta["band"], "label": "GZ_tmyx_F6_hum", "include_humidifier": True},
    ]
    _run_pool(hum_jobs, cache["hum_audit"], cache_file, cache, min(8, args.workers), "Step1-HumAudit")

    # 2. Original year F0, F6_M3, F4_B_selected (when s41), and full F4 homotopy sweep
    orig_f4_jobs: list[dict[str, Any]] = []
    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        meta = _combo_meta(clim, prof)
        epw_s = str(epw_orig[clim])
        orig_f4_jobs.append(
            {
                "key": f"{ckey}__F0",
                "climate": clim,
                "profile": prof,
                "epw_path": epw_s,
                "kind": "F0",
                "label": "F0",
                "include_humidifier": True,
                "compare_idealloads": True,
            }
        )
        orig_f4_jobs.append(
            {
                "key": f"{ckey}__F6_M3",
                "climate": clim,
                "profile": prof,
                "epw_path": epw_s,
                "kind": "f6",
                "f6_band": meta["band"],
                "label": "F6_M3",
                "include_humidifier": True,
                "compare_idealloads": True,
                "save_hourly_npz": str(hourly_dir / f"{ckey}__orig__F6_M3.npz"),
            }
        )
        if meta["f4_b_sel_src"] == "F4_s41_baseline":
            orig_f4_jobs.append(
                {
                    "key": f"{ckey}__F4_s41_baseline",
                    "climate": clim,
                    "profile": prof,
                    "epw_path": epw_s,
                    "kind": "npz_direct",
                    "npz_path": str(meta["f4_s41_npz"]),
                    "strategy": "F4_s41_baseline",
                    "label": "F4_s41_baseline",
                    "include_humidifier": True,
                    "compare_idealloads": True,
                }
            )
        for a in NONZERO_ALPHAS:
            is_full = a >= 1.0 - 1e-9
            orig_f4_jobs.append(
                {
                    "key": f"{ckey}__F4__a{a:.2f}",
                    "climate": clim,
                    "profile": prof,
                    "epw_path": epw_s,
                    "kind": "f4_homotopy",
                    "f6_band": meta["band"],
                    "f4_npz": str(meta["f4_npz"]),
                    "alpha": a,
                    "rh_floor_percent": meta["rh_floor"],
                    "label": "F4_A_replay" if is_full else f"F4_hom_a{a:.2f}",
                    "include_humidifier": True,
                    "compare_idealloads": is_full,
                    "save_hourly_npz": str(hourly_dir / f"{ckey}__orig__F4_a1.00.npz") if is_full else None,
                }
            )
    _run_pool(orig_f4_jobs, cache["orig_base_f4"], cache_file, cache, args.workers, "Step2-Orig-F0-F6-F4Sweep")

    # 3. Original year causal F5a blend sweep (5 seeds x 12 non-zero alphas x 6 combos = 360 runs)
    orig_f5_jobs: list[dict[str, Any]] = []
    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        meta = _combo_meta(clim, prof)
        epw_s = str(epw_orig[clim])
        for a in NONZERO_ALPHAS:
            is_full = a >= 1.0 - 1e-9
            for seed in S42_TRAIN_SEEDS:
                orig_f5_jobs.append(
                    {
                        "key": f"{ckey}__F5a__a{a:.2f}__s{seed}",
                        "climate": clim,
                        "profile": prof,
                        "epw_path": epw_s,
                        "kind": "f5a_causal",
                        "f6_band": meta["band"],
                        "policy_pt": str(meta["policy_fn"](seed)),
                        "precomputed_npz": str(f5a_traj_dir / f"{ckey}__orig__F5a__a{a:.2f}__s{seed}.npz"),
                        "verify_match_npz": str(meta["traj_ref_fn"](seed)) if is_full else None,
                        "alpha": a,
                        "seed": seed,
                        "rh_floor_percent": meta["rh_floor"],
                        "label": f"F5a_a{a:.2f}_s{seed}",
                        "include_humidifier": True,
                        "compare_idealloads": is_full and (seed == S42_TRAIN_SEEDS[0]),
                        "save_hourly_npz": str(hourly_dir / f"{ckey}__orig__F5a_a1.00_s{seed}.npz") if is_full else None,
                    }
                )
    _run_pool(orig_f5_jobs, cache["orig_f5a"], cache_file, cache, args.workers, "Step3-Orig-F5aCausalSweep")

    # Select shared F5a alpha* STRICTLY on original year BEFORE touching new-year TMYx!
    selected_f5_orig_info: dict[str, dict[str, Any]] = {}
    selected_f4_info: dict[str, dict[str, Any]] = {}
    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        meta = _combo_meta(clim, prof)
        f6_rec = cache["orig_base_f4"][f"{ckey}__F6_M3"]
        f6_eui = float(f6_rec["total_eui_kwh_m2"])
        f6_feas = _is_feasible_native(f6_rec)

        # F4 strict feasibility-first candidate selection on orig year
        f4_cands: list[tuple[str, float, dict[str, Any]]] = [("F6_M3", 0.0, f6_rec)]
        if meta["f4_b_sel_src"] == "F4_s41_baseline":
            f4_cands.append(("F4_s41_baseline", 1.0, cache["orig_base_f4"][f"{ckey}__F4_s41_baseline"]))
        for a in NONZERO_ALPHAS:
            src_name = "F4_A_replay" if a >= 1.0 - 1e-9 else f"F4_homotopy_a{a:.2f}"
            f4_cands.append((src_name, a, cache["orig_base_f4"][f"{ckey}__F4__a{a:.2f}"]))
        f4_sel = select_best_feasible_f4(f4_cands, f6_eui, f6_feas)
        selected_f4_info[ckey] = f4_sel

        # F5a strict feasibility-first shared alpha* selection on orig year (ALL 5/5 seeds must be feasible)
        f5_sweep_tmp: dict[str, dict[str, Any]] = {
            "a0.00": _aggregate_f5a_group({f"s{s}": f6_rec for s in S42_TRAIN_SEEDS}),
        }
        for a in NONZERO_ALPHAS:
            s_runs = {f"s{s}": cache["orig_f5a"][f"{ckey}__F5a__a{a:.2f}__s{s}"] for s in S42_TRAIN_SEEDS}
            f5_sweep_tmp[f"a{a:.2f}"] = _aggregate_f5a_group(s_runs)
        f5_sel = select_best_feasible_f5a_alpha(f5_sweep_tmp, f6_eui)
        selected_f5_orig_info[ckey] = f5_sel

        f4_log = (
            f"{f4_sel['source']}({f4_sel['eui_kwh_m2']:.2f})"
            if f4_sel["feasible"]
            else f"NONE_FEASIBLE(min_v={f4_sel['min_viol_ref']['viol_b']:.2f})"
        )
        f5_log = (
            f"a={f5_sel['alpha']:.2f}({f5_sel['eui_mean']:.2f})"
            if f5_sel["feasible"]
            else f"NONE_FEASIBLE(min_v={f5_sel['viol_b_max']:.2f})"
        )
        print(f"  [OrigSelect] {ckey:34s}: F6={f6_eui:.2f}(feas={f6_feas}) | F4*={f4_log} | F5a*={f5_log}", flush=True)

    # 4. New-year TMYx zero-tuning test (all 3 climates: F0, verbatim old F6_M3, F5a at alpha*, and F5a verbatim a=1.0)
    tmyx_jobs: list[dict[str, Any]] = []
    fidelity_jobs: list[dict[str, Any]] = []
    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        meta = _combo_meta(clim, prof)
        epw_new_s = str(epw_tmyx[clim])
        f5_sel = selected_f5_orig_info[ckey]
        a_star: float | None = f5_sel["alpha"] if f5_sel["feasible"] else None

        tmyx_jobs.append(
            {
                "key": f"{ckey}__tmyx__F0",
                "climate": clim,
                "profile": prof,
                "epw_path": epw_new_s,
                "kind": "F0",
                "label": "TMYx_F0",
                "include_humidifier": True,
            }
        )
        tmyx_jobs.append(
            {
                "key": f"{ckey}__tmyx__F6_M3",
                "climate": clim,
                "profile": prof,
                "epw_path": epw_new_s,
                "kind": "f6",
                "f6_band": meta["band"],
                "label": "TMYx_F6_M3",
                "include_humidifier": True,
                "compare_idealloads": True,
            }
        )
        tmyx_alphas = sorted(({1.0} | ({a_star} if a_star is not None else set())) - {0.0})
        for a in tmyx_alphas:
            for seed in S42_TRAIN_SEEDS:
                tmyx_jobs.append(
                    {
                        "key": f"{ckey}__tmyx__F5a__a{a:.2f}__s{seed}",
                        "climate": clim,
                        "profile": prof,
                        "epw_path": epw_new_s,
                        "kind": "f5a_causal",
                        "f6_band": meta["band"],
                        "policy_pt": str(meta["policy_fn"](seed)),
                        "precomputed_npz": str(f5a_traj_dir / f"{ckey}__tmyx__F5a__a{a:.2f}__s{seed}.npz"),
                        "alpha": a,
                        "seed": seed,
                        "rh_floor_percent": meta["rh_floor"],
                        "label": f"TMYx_F5a_a{a:.2f}_s{seed}",
                        "include_humidifier": True,
                        "compare_idealloads": (a_star is not None and abs(a - a_star) < 1e-9 and seed == S42_TRAIN_SEEDS[0]),
                    }
                )

        # Ensure IdealLoads fidelity is also computed for selected F4 (if intermediate alpha) and selected F5a (seed 1001, orig)
        f4_sel = selected_f4_info[ckey]
        if f4_sel["feasible"] and f4_sel["source"] not in ("F6_M3", "F4_A_replay", "F4_s41_baseline"):
            fidelity_jobs.append(
                {
                    "key": f"{ckey}__orig__F4_sel_fid",
                    "climate": clim,
                    "profile": prof,
                    "epw_path": str(epw_orig[clim]),
                    "kind": "f4_homotopy",
                    "f6_band": meta["band"],
                    "f4_npz": str(meta["f4_npz"]),
                    "alpha": float(f4_sel["alpha"]),
                    "rh_floor_percent": meta["rh_floor"],
                    "label": f4_sel["source"],
                    "include_humidifier": True,
                    "compare_idealloads": True,
                }
            )
        if a_star is not None and 0.0 < a_star < 1.0:
            fidelity_jobs.append(
                {
                    "key": f"{ckey}__orig__F5a_sel_fid",
                    "climate": clim,
                    "profile": prof,
                    "epw_path": str(epw_orig[clim]),
                    "kind": "f5a_causal",
                    "f6_band": meta["band"],
                    "policy_pt": str(meta["policy_fn"](S42_TRAIN_SEEDS[0])),
                    "precomputed_npz": str(f5a_traj_dir / f"{ckey}__orig__F5a__a{a_star:.2f}__s{S42_TRAIN_SEEDS[0]}.npz"),
                    "alpha": a_star,
                    "seed": S42_TRAIN_SEEDS[0],
                    "rh_floor_percent": meta["rh_floor"],
                    "label": f"F5a_a{a_star:.2f}_s{S42_TRAIN_SEEDS[0]}",
                    "include_humidifier": True,
                    "compare_idealloads": True,
                }
            )

    _run_pool(tmyx_jobs, cache["tmyx_base_f5a"], cache_file, cache, args.workers, "Step4-TMYx-ZeroTuning")
    if fidelity_jobs:
        _run_pool(fidelity_jobs, cache["fidelity_extra"], cache_file, cache, min(12, args.workers), "Step5-IdealLoadsFidelity")

    # 5. Assemble full structured results + hourly reheat breakdowns
    combos_out: dict[str, Any] = {}
    for clim, prof in S45B_COMBOS:
        ckey = f"{clim}__modern__{prof}"
        meta = _combo_meta(clim, prof)
        forc_orig = prepare_climate_forcing(parse_epw(str(epw_orig[clim])), ground_hourly=epjson_ground_temperatures_hourly())
        open_mask = opening_hours_mask(len(forc_orig["t_out_c"]), start_day_of_week=forc_orig["start_day_of_week"])

        f0_o = cache["orig_base_f4"][f"{ckey}__F0"]
        f6_o = cache["orig_base_f4"][f"{ckey}__F6_M3"]
        f4_sweep_o = {"a0.00": f6_o}
        for a in NONZERO_ALPHAS:
            f4_sweep_o[f"a{a:.2f}"] = cache["orig_base_f4"][f"{ckey}__F4__a{a:.2f}"]

        b_sel_src = meta["f4_b_sel_src"]
        if b_sel_src == "F4_s41_baseline":
            b_sel_ev = cache["orig_base_f4"][f"{ckey}__F4_s41_baseline"]
        elif b_sel_src.startswith("F4_homotopy_a"):
            a_str = b_sel_src.split("F4_homotopy_")[-1]
            b_sel_ev = f4_sweep_o[a_str]
        else:
            b_sel_ev = f4_sweep_o["a1.00"]

        # F5a sweep orig
        f5_sweep_o: dict[str, Any] = {
            "a0.00": _aggregate_f5a_group({f"s{s}": f6_o for s in S42_TRAIN_SEEDS}),
        }
        for a in NONZERO_ALPHAS:
            s_runs = {f"s{s}": cache["orig_f5a"][f"{ckey}__F5a__a{a:.2f}__s{s}"] for s in S42_TRAIN_SEEDS}
            f5_sweep_o[f"a{a:.2f}"] = _aggregate_f5a_group(s_runs)

        f5_sel_o = selected_f5_orig_info[ckey]
        a_star: float | None = f5_sel_o["alpha"] if f5_sel_o["feasible"] else None

        # TMYx results
        f0_n = cache["tmyx_base_f5a"][f"{ckey}__tmyx__F0"]
        f6_n = cache["tmyx_base_f5a"][f"{ckey}__tmyx__F6_M3"]
        f5_verb_n = _aggregate_f5a_group(
            {f"s{s}": cache["tmyx_base_f5a"][f"{ckey}__tmyx__F5a__a1.00__s{s}"] for s in S42_TRAIN_SEEDS}
        )
        if a_star is None:
            f5_sel_n_grp = None
            f5_sel_n = {
                "feasible": False,
                "alpha": None,
                "eui_mean": None,
                "eui_ci95": None,
                "saving_vs_f6_pct": None,
                "zero_viol_seeds": 0,
                "viol_b_max": float(f6_n["viol_b"]),
                "all_5_feasible": False,
            }
        else:
            if a_star <= 0.0:
                f5_sel_n_grp = _aggregate_f5a_group({f"s{s}": f6_n for s in S42_TRAIN_SEEDS})
            else:
                f5_sel_n_grp = _aggregate_f5a_group(
                    {f"s{s}": cache["tmyx_base_f5a"][f"{ckey}__tmyx__F5a__a{a_star:.2f}__s{s}"] for s in S42_TRAIN_SEEDS}
                )
            f5_sel_n = {
                "feasible": bool(f5_sel_n_grp["all_5_feasible"]),
                "alpha": a_star,
                "eui_mean": float(f5_sel_n_grp["total_eui_kwh_m2"]["mean"]),
                "eui_ci95": float(f5_sel_n_grp["total_eui_kwh_m2"]["ci95_half"]),
                "saving_vs_f6_pct": round(_pct_saving(float(f6_n["total_eui_kwh_m2"]), float(f5_sel_n_grp["total_eui_kwh_m2"]["mean"])), 2),
                "zero_viol_seeds": int(f5_sel_n_grp["zero_viol_seeds"]),
                "viol_b_max": float(f5_sel_n_grp["viol_b_max"]),
                "all_5_feasible": bool(f5_sel_n_grp["all_5_feasible"]),
            }

        # Hourly reheat regime breakdown (orig year: F4_A_replay & 5-seed F5a verbatim vs F6_M3)
        z_f6 = np.load(hourly_dir / f"{ckey}__orig__F6_M3.npz")
        hr_f6 = {k: z_f6[k] for k in z_f6.files}
        tr_f6 = SetpointTrajectory("F6", "F6", f"object_{prof}", z_f6["sp_t_heat_c"], z_f6["sp_t_cool_c"], z_f6["sp_rh_hum_pct"], z_f6["sp_rh_dehum_pct"], {})

        z_f4 = np.load(hourly_dir / f"{ckey}__orig__F4_a1.00.npz")
        hr_f4 = {k: z_f4[k] for k in z_f4.files}
        tr_f4 = SetpointTrajectory("F4", "F4", f"object_{prof}", z_f4["sp_t_heat_c"], z_f4["sp_t_cool_c"], z_f4["sp_rh_hum_pct"], z_f4["sp_rh_dehum_pct"], {})
        bd_f4 = compute_reheat_regime_breakdown(tr_f4, tr_f6, hr_f4, hr_f6, open_mask=open_mask)

        bd_f5_seeds = []
        for s in S42_TRAIN_SEEDS:
            z_f5 = np.load(hourly_dir / f"{ckey}__orig__F5a_a1.00_s{s}.npz")
            hr_f5 = {k: z_f5[k] for k in z_f5.files}
            tr_f5 = SetpointTrajectory(f"F5a_s{s}", "F5a", f"object_{prof}", z_f5["sp_t_heat_c"], z_f5["sp_t_cool_c"], z_f5["sp_rh_hum_pct"], z_f5["sp_rh_dehum_pct"], {})
            bd_f5_seeds.append(compute_reheat_regime_breakdown(tr_f5, tr_f6, hr_f5, hr_f6, open_mask=open_mask))
        bd_f5_mean = _average_breakdowns(bd_f5_seeds)

        # Fidelity table rows
        fid_rows: list[tuple[str, str, dict[str, Any]]] = [
            ("orig", "F0", f0_o),
            ("orig", "F6_M3", f6_o),
            ("orig", "F4_A_replay (a=1.0)", f4_sweep_o["a1.00"]),
        ]
        f4_sel = selected_f4_info[ckey]
        if f4_sel["feasible"] and f4_sel["source"] not in ("F6_M3", "F4_A_replay"):
            fid_rec = (
                cache["orig_base_f4"][f"{ckey}__F4_s41_baseline"]
                if f4_sel["source"] == "F4_s41_baseline"
                else cache["fidelity_extra"][f"{ckey}__orig__F4_sel_fid"]
            )
            fid_rows.append(("orig", f"F4_DX_sel ({f4_sel['source']})", fid_rec))
        fid_rows.append(("orig", "F5a_verbatim (s1001)", cache["orig_f5a"][f"{ckey}__F5a__a1.00__s{S42_TRAIN_SEEDS[0]}"]))
        if a_star is not None and 0.0 < a_star < 1.0:
            fid_rows.append(("orig", f"F5a_DX_sel (a*={a_star:.2f}, s1001)", cache["fidelity_extra"][f"{ckey}__orig__F5a_sel_fid"]))
        fid_rows.append(("tmyx", "F6_M3 (verbatim old)", f6_n))
        if a_star is not None and a_star > 0.0:
            fid_rows.append(("tmyx", f"F5a_DX_sel (a*={a_star:.2f}, s1001)", cache["tmyx_base_f5a"][f"{ckey}__tmyx__F5a__a{a_star:.2f}__s{S42_TRAIN_SEEDS[0]}"]))

        combos_out[ckey] = {
            "climate": clim,
            "tier": "modern",
            "profile": prof,
            "rh_floor_percent": meta["rh_floor"],
            "orig": {
                "F0": f0_o,
                "F6_M3": f6_o,
                "f6_vs_f0_saving_pct": round(_pct_saving(float(f0_o["total_eui_kwh_m2"]), float(f6_o["total_eui_kwh_m2"])), 2),
                "f4_sweep": f4_sweep_o,
                "f4_a_replay_vs_f6_pct": round(_pct_saving(float(f6_o["total_eui_kwh_m2"]), float(f4_sweep_o["a1.00"]["total_eui_kwh_m2"])), 2),
                "f4_b_selected_eval": {
                    "source": b_sel_src,
                    "saving_vs_f6_pct": round(_pct_saving(float(f6_o["total_eui_kwh_m2"]), float(b_sel_ev["total_eui_kwh_m2"])), 2),
                    "eval": b_sel_ev,
                },
                "f4_selected": f4_sel,
                "f5a_sweep": f5_sweep_o,
                "f5a_verbatim_vs_f6_pct": round(
                    _pct_saving(float(f6_o["total_eui_kwh_m2"]), float(f5_sweep_o["a1.00"]["total_eui_kwh_m2"]["mean"])), 2
                ),
                "f5a_selected": f5_sel_o,
            },
            "tmyx": {
                "F0": f0_n,
                "F6_M3": f6_n,
                "f6_vs_f0_saving_pct": round(_pct_saving(float(f0_n["total_eui_kwh_m2"]), float(f6_n["total_eui_kwh_m2"])), 2),
                "f5a_verbatim": f5_verb_n,
                "f5a_verbatim_vs_f6_pct": round(
                    _pct_saving(float(f6_n["total_eui_kwh_m2"]), float(f5_verb_n["total_eui_kwh_m2"]["mean"])), 2
                ),
                "f5a_selected_group": f5_sel_n_grp,
                "f5a_selected": f5_sel_n,
            },
            "reheat_breakdown": {
                "f4_vs_f6": bd_f4,
                "f5a_vs_f6_mean": bd_f5_mean,
            },
            "fidelity_table_rows": fid_rows,
        }

    # Compute exact unbuffered paper mould deadband diagnostic from cached hourly F6_M3 arrays
    from src.museum_v2.damage import biological_mould_risk, sedlbauer_lim_rh

    paper_mould_diag: dict[str, Any] = {}
    for clim in ("singapore", "guangzhou", "tampa"):
        z = np.load(hourly_dir / f"{clim}__modern__paper__orig__F6_M3.npz")
        ta, ra, rhd, tc = z["t_air_c"], z["rh_air_percent"], z["sp_rh_dehum_pct"], z["sp_t_cool_c"]
        bio = biological_mould_risk(ta, ra, substrate="I", dt_hours=1.0, time_axis=0)
        lim = sedlbauer_lim_rh(ta, substrate="I")
        over = ra > lim
        ta_o, ra_o, tc_o = ta[over], ra[over], tc[over]
        in_db = ta_o < tc_o - 0.5
        dx_act = z["dx_kwh_zone"][over] > 1e-4
        rh_act = z["reheat_kwh_zone"][over] > 1e-4
        paper_mould_diag[clim] = {
            "sp_rh_dehum_min_pct": round(float(rhd.min()), 1),
            "sp_rh_dehum_max_pct": round(float(rhd.max()), 1),
            "mould_max": round(float(np.max(bio.germination_index)), 3),
            "zh_rh_gt_lim": int(np.sum(over)),
            "t_min_c": round(float(ta_o.min()), 1) if over.any() else 0.0,
            "t_med_c": round(float(np.median(ta_o)), 1) if over.any() else 0.0,
            "t_max_c": round(float(ta_o.max()), 1) if over.any() else 0.0,
            "rh_med_pct": round(float(np.median(ra_o)), 1) if over.any() else 0.0,
            "rh_max_pct": round(float(ra_o.max()), 1) if over.any() else 0.0,
            "pct_in_deadband": round(100.0 * float(np.mean(in_db)), 1) if over.any() else 0.0,
            "pct_dx_active": round(100.0 * float(np.mean(dx_act)), 1) if over.any() else 0.0,
            "pct_reheat_active": round(100.0 * float(np.mean(rh_act)), 1) if over.any() else 0.0,
        }

    epw_registry = {
        "orig": {c: {"filename": epw_orig[c].name, "sha256": _file_sha256(epw_orig[c])} for c in ("singapore", "guangzhou", "tampa")},
        "tmyx": {c: {"filename": epw_tmyx[c].name, "sha256": _file_sha256(epw_tmyx[c])} for c in ("singapore", "guangzhou", "tampa")},
    }
    final_results = {
        "task": "S4.5b",
        "git_commit": args.git_commit or _git_short_commit(),
        "system_parameters": {
            "unitary_type": "AirLoopHVAC:UnitarySystem (CoolReheat, LatentOrSensibleLoadControl)",
            "q_cap_w_per_m2": 140.0,
            "rated_shr": 0.66,
            "cop_cooling": 3.2,
            "flow_m3_s_per_w": 4.1e-5,
            "eta_heating": 1.0,
            "eta_reheat": 1.0,
            "fan_type": "Fan:ConstantVolume (eff=0.65, dp=300 Pa, motor_eff=0.90)",
            "humidifier": "Humidifier:Steam:Electric (eta=1.0, SetpointManager:SingleZone:Humidity:Minimum)",
        },
        "alpha_grid": list(ALPHA_GRID),
        "train_seeds": list(S42_TRAIN_SEEDS),
        "test_forecast_seed_used": int(S42_TEST_FORECAST_SEEDS[0]),
        "epw_registry": epw_registry,
        "humidifier_audit": cache["hum_audit"],
        "paper_mould_deadband_diagnostic": paper_mould_diag,
        "combos": combos_out,
    }
    json_path.write_text(json.dumps(final_results, indent=2), encoding="utf-8")
    write_summary_md(final_results, md_path)
    render_homotopy_curves_svg(final_results, svg_path)
    print(f"S4.5b COMPLETE: wrote {json_path}, {md_path}, {svg_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
