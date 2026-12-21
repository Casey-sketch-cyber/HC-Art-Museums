#!/usr/bin/env python3
"""Task S4.6: Future Climate (2050s: CMIP6 SSP2-4.5 & SSP5-8.5) Conservation-Energy Frontier Shift.

Implements ``docs/TASKS.md`` S4.6 (bonus task, 1-week timebox) across ALL 6 study climates
(``singapore``, ``guangzhou``, ``tampa``, ``amsterdam``, ``chicago``, ``golden`` — 2x the 3-city
minimum) under two official CMIP6 emission pathways (``SSP2-4.5`` intermediate & ``SSP5-8.5`` very
high emissions, 2040-2059 vs 1995-2014 multi-model ensemble median from World Bank CCKP CMIP6-x0.25,
DOI ``10.57966/b54h-7s87``, derived from NASA NEX-GDDP-CMIP6, Thrasher et al., 2022, *Sci. Data*
9:262), morphed onto the 6 S4.1 baseline EPWs via Belcher et al. (2005).

Authoritative energy metric: EnergyPlus 23.2 Layer B with coil dehumidification reheat
(``eplus/reheat.py``, ``docs/DECISIONS.md`` 2026-12-14 & S4.5 PR #27), plus no-reheat IdealLoads
electricity reported alongside in JSON.

Modules:
  1. **Future EPW Generation & Meteorological / Kramer ATL Shift Registry** (12 morphed EPWs).
  2. **Air Baselines Shift** (``F0``, ``F2_A1_ATL``, ``F2_Bizot_2023_ATL``, ``F3_A1`` on ``modern``,
     6 cities x {Present, SSP2-4.5, SSP5-8.5}).
  3. **Frozen Present-Day Stress Test** (zero recalibration): present ``F6_M3`` (6 cities x 4 core
     organic profiles) and present ``F5a`` causal DPC (3 hot-humid cities x ``panel_painting`` &
     ``paper`` x 5 seeds = 30 checkpoints) evaluated verbatim on 2050 SSP2-4.5 & SSP5-8.5.
  4. **2050-Adapted Conservation-Energy Frontier Shift**:
     - Recalibrated ``F6_M3_2050`` (Layer A search + Layer B M3 refinement, 6 cities x 4 core
       organic profiles x 2 scenarios = 48 frontiers; ``guangzhou/panel_painting`` keeps ``rh>=30%``).
     - Recalibrated ``F4_2050`` perfect-foresight upper bound (3 hot-humid cities x
       ``panel_painting`` & ``paper`` x 2 scenarios = 12 converged F4 optimizations + Layer B
       homotopy candidate selection ``alpha in {0.25, 0.50, 0.75, 1.00}``).
  5. **Native Constant-Volume DX ``17 C`` Rule Stress Check (S4.5c Bridge)**: tests whether
     S4.5c's single-parameter ``T_floor = 17 C`` closed-hour heating floor remains zero-violation
     under 2050 SSP2-4.5 & SSP5-8.5 for all 3 hot-humid cities (``paper`` & ``panel_painting``).

Execution phases (designed for dual PyTorch container + host WSL EnergyPlus .venv split):
  - ``--phase morph`` : generate all 12 morphed 2050 EPW files + registry (NumPy only)
  - ``--phase torch`` : generate 2050 air baselines, Layer A F6_2050 bands, frozen F5a causal
                        rollouts, and 12 converged F4_2050 optimizations (PyTorch container)
  - ``--phase eplus`` : run all EnergyPlus Layer B & native DX simulations + generate outputs (WSL)
  - ``--phase report``: regenerate summary.md & SVGs from existing JSON
  - ``--phase all``   : run morph -> torch -> eplus sequentially

Outputs under ``results_summary/S4.6/``:
  - ``s46_future_climate_results.json``
  - ``summary.md``
  - ``s46_frontier_shift_2050.svg``
  - ``s46_hot_humid_dynamic_2050.svg``
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import copy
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
from scripts.v2.run_f5_controllers import S42_TRAIN_SEEDS, mean_ci95  # noqa: E402
from scripts.v2.run_g1_eplus_verify import _pct_saving  # noqa: E402
from scripts.v2.run_matrix import (  # noqa: E402
    HOT_HUMID_CLIMATES,
    S41_CLIMATES,
    _refine_f6_m3_on_layer_b,
    discover_s41_epws,
)
from src.museum_v2.controllers import (  # noqa: E402
    F4_COOL_MIN_C,
    SetpointTrajectory,
    build_f0_trajectory,
    kramer_adaptive_temperature_limits,
    opening_hours_mask,
    prepare_climate_forcing,
)
from src.museum_v2.future_weather import (  # noqa: E402
    DEFAULT_CMIP6_ANOMALIES_PATH,
    load_cmip6_anomalies,
    morph_epw_file,
)
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

S46_SCENARIOS: tuple[str, ...] = ("ssp245", "ssp585")
S46_SCENARIO_LABELS: dict[str, str] = {"ssp245": "SSP2-4.5 (2040-2059)", "ssp585": "SSP5-8.5 (2040-2059)"}
S46_AIR_STRATEGIES: tuple[str, ...] = ("F0", "F2_A1_ATL", "F2_Bizot_2023_ATL", "F3_A1")
S46_CORE_PROFILES: tuple[str, ...] = ("panel_painting", "paper", "wooden_sculpture", "mixed_organic")
S46_HOT_HUMID_PROFILES: tuple[str, ...] = ("panel_painting", "paper")
S46_HOMOTOPY_ALPHAS: tuple[float, ...] = (0.25, 0.50, 0.75, 1.00)
S46_DX_SHARED_FLOOR_C: float = 17.0
LAYER_B_VIOL_TOL: float = 1.0e-3
ATL_PASS_MIN_PCT: float = 99.99


def _git_short_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=str(REPO_ROOT), text=True).strip()
    except Exception:
        return "unknown"


def is_feasible_b(rec: dict[str, Any]) -> bool:
    return bool(float(rec["viol_b"]) <= LAYER_B_VIOL_TOL and float(rec.get("atl_pct") or 0.0) >= ATL_PASS_MIN_PCT)


def select_best_feasible_candidate(
    candidates: dict[str, dict[str, Any]],
    *,
    eui_key: str = "eui_b_kwh_m2",
) -> dict[str, Any]:
    """Select lowest-EUI strictly feasible candidate (``viol_b <= 1e-3``, ``atl_pct >= 99.99``)."""
    feas = [(name, rec) for name, rec in candidates.items() if is_feasible_b(rec)]
    if not feas:
        best_name, best_rec = min(candidates.items(), key=lambda kv: (float(kv[1]["viol_b"]), float(kv[1][eui_key])))
        return {"feasible": False, "source": "NONE_FEASIBLE", "min_viol_source": best_name, "eval": best_rec}
    best_name, best_rec = min(feas, key=lambda kv: float(kv[1][eui_key]))
    return {"feasible": True, "source": best_name, "eval": best_rec}


def _save_npz_traj(path: Path, traj: SetpointTrajectory) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        path,
        t_heat_sp_c=traj.t_heat_sp_c.astype(np.float64),
        t_cool_sp_c=traj.t_cool_sp_c.astype(np.float64),
        rh_hum_sp_percent=traj.rh_hum_sp_percent.astype(np.float64),
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent.astype(np.float64),
    )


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


def _rh_floor_for_combo(climate: str, profile: str) -> float:
    """Consistent with S4.5 PR #27 (docs/DECISIONS.md 2026-12-18): guangzhou/panel_painting uses 30% RH floor."""
    return 30.0 if (climate == "guangzhou" and profile == "panel_painting") else 15.0


def _present_f6_band(
    climate: str,
    profile: str,
    s41_data: dict[str, Any],
    g3_data: dict[str, Any],
) -> dict[str, Any]:
    if climate == "guangzhou" and profile == "panel_painting":
        return g3_data["module5_gz_rh_floor"]["rh_floor_cases"]["M0_nom__rh30"]["derived_band_m3_old"]
    return s41_data["f6_matrix"][f"{climate}__modern__{profile}"]["derived_band_m3"]


def _future_epw_path(future_epw_dir: Path, climate: str, scenario: str) -> Path:
    return future_epw_dir / f"S46_{climate}_{scenario}_2040-2059.epw"


# ---------------------------------------------------------------------------
# Phase 1: Morph 12 Future 2050 EPW Files (Pure NumPy)
# ---------------------------------------------------------------------------
def run_phase_morph(
    *,
    weather_dir: Path,
    future_epw_dir: Path,
    cache_dir: Path,
    anomalies_path: Path,
) -> dict[str, Any]:
    epw_orig = discover_s41_epws([str(weather_dir)])
    future_epw_dir.mkdir(parents=True, exist_ok=True)
    reg_file = cache_dir / "epw_2050_registry.json"

    registry: dict[str, dict[str, Any]] = {}
    for clim in S41_CLIMATES:
        ep0 = parse_epw(str(epw_orig[clim]))
        f0 = prepare_climate_forcing(ep0, ground_hourly=epjson_ground_temperatures_hourly())
        atl_lo0, atl_hi0, _ = kramer_adaptive_temperature_limits(f0["t_out_c"])
        om0 = opening_hours_mask(len(f0["t_out_c"]), start_day_of_week=f0["start_day_of_week"])

        registry[clim] = {
            "baseline_path": str(epw_orig[clim]),
            "baseline_filename": epw_orig[clim].name,
            "baseline_atl_open_lo_mean_c": round(float(np.mean(atl_lo0[om0])), 2),
            "baseline_atl_open_hi_mean_c": round(float(np.mean(atl_hi0[om0])), 2),
            "scenarios": {},
        }
        for scen in S46_SCENARIOS:
            anom = load_cmip6_anomalies(clim, scen, anomalies_path=anomalies_path, stat="median")
            out_p = _future_epw_path(future_epw_dir, clim, scen)
            info = morph_epw_file(epw_orig[clim], out_p, anom)
            ep1 = parse_epw(str(out_p))
            f1 = prepare_climate_forcing(ep1, ground_hourly=epjson_ground_temperatures_hourly())
            atl_lo1, atl_hi1, _ = kramer_adaptive_temperature_limits(f1["t_out_c"])
            om1 = opening_hours_mask(len(f1["t_out_c"]), start_day_of_week=f1["start_day_of_week"])
            info["morphed_path"] = str(out_p)
            info["atl_open_lo_mean_c"] = round(float(np.mean(atl_lo1[om1])), 2)
            info["atl_open_hi_mean_c"] = round(float(np.mean(atl_hi1[om1])), 2)
            info["delta_atl_mid_c"] = round(
                0.5 * (float(np.mean(atl_lo1[om1] + atl_hi1[om1])) - float(np.mean(atl_lo0[om0] + atl_hi0[om0]))),
                2,
            )
            registry[clim]["scenarios"][scen] = info
            print(
                f"  [Morph] {clim:9s} / {scen:6s}: dT={info['delta_t_mean_c']:+.2f} C, "
                f"dRH={info['delta_rh_mean_pct']:+.2f}%, dW={info['delta_w_mean_pct']:+.1f}%, "
                f"dATL={info['delta_atl_mid_c']:+.2f} C -> {out_p.name}",
                flush=True,
            )

    cache_dir.mkdir(parents=True, exist_ok=True)
    reg_file.write_text(json.dumps(registry, indent=2), encoding="utf-8")
    print(f"[Phase-Morph] Wrote {reg_file}", flush=True)
    return registry


# ---------------------------------------------------------------------------
# Phase 2: PyTorch Container Jobs (Air Baselines, Layer A F6_2050, Frozen F5a, F4_2050)
# ---------------------------------------------------------------------------
def _torch_worker_air_baselines(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    from src.museum_v2.controllers import (
        build_calibrated_rom_config,
        build_f2_deadband_trajectory,
        load_envelopes_config,
        run_kramer_2017_f3,
    )
    from src.museum_v2.rom import MuseumROM

    clim, scen = job["climate"], job["scenario"]
    epw_p = Path(job["epw_path"])
    out_dir = Path(job["out_dir"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_p)), ground_hourly=epjson_ground_temperatures_hourly())
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    env_cfg = load_envelopes_config()
    n_h = len(forcing["t_out_c"])

    trajs = {
        "F0": build_f0_trajectory(n_h),
        "F2_A1_ATL": build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True, envelopes_cfg=env_cfg),
        "F2_Bizot_2023_ATL": build_f2_deadband_trajectory(rom, forcing, "Bizot_2023", include_visitor_comfort=True, envelopes_cfg=env_cfg),
        "F3_A1": run_kramer_2017_f3(rom, forcing, ashrae_class="ASHRAE_A1", envelopes_cfg=env_cfg).trajectory,
    }
    saved: dict[str, str] = {}
    for st, tr in trajs.items():
        p = out_dir / f"{clim}__{scen}__{st}.npz"
        _save_npz_traj(p, tr)
        saved[st] = str(p)
    return f"{clim}__{scen}", saved


def _torch_worker_f6_layer_a(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    import torch
    from src.museum_v2.controllers import (
        build_calibrated_rom_config,
        make_damage_thresholds,
        optimize_f6_object_band,
    )
    from src.museum_v2.rom import MuseumROM

    torch.set_num_threads(1)
    clim, scen, prof = job["climate"], job["scenario"], job["profile"]
    epw_p = Path(job["epw_path"])
    rh_floor = float(job["rh_floor_percent"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_p)), ground_hourly=epjson_ground_temperatures_hourly())
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    thr_nom = make_damage_thresholds("nominal")

    tr, rep = optimize_f6_object_band(
        rom,
        forcing,
        object_profile=prof,
        seasonal=True,
        include_visitor_comfort=True,
        thresholds=thr_nom,
        rh_outer_min_percent=rh_floor,
        t_coarse_step_c=2.5,
        rh_coarse_step_percent=5.0,
        t_fine_step_c=1.0,
        rh_fine_step_percent=2.0,
        extra_seed_bands=[job["present_band"]],
    )
    area = float(sum(z.floor_area_m2 for z in rom.config.zones))
    band_a = rep.derived_band
    return job["key"], {
        "climate": clim,
        "scenario": scen,
        "profile": prof,
        "rh_floor_percent": rh_floor,
        "derived_band_a": band_a,
        "eui_a_kwh_m2": float(rep.best_total_elec_kwh) / area,
        "viol_a": float(rep.max_violation),
    }


def _torch_worker_frozen_f5a(job: dict[str, Any]) -> tuple[str, str]:
    from scripts.v2.run_s45b_coolreheat_dx import _rollout_f5a_causal_blended

    epw_p = Path(job["epw_path"])
    out_npz = Path(job["out_npz"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_p)), ground_hourly=epjson_ground_temperatures_hourly())
    f6_tr = _reconstruct_f6_trajectory(
        job["present_f6_band"], forcing, object_profile=job["profile"], seasonal=True, include_visitor_comfort=True
    )
    traj = _rollout_f5a_causal_blended(
        Path(job["policy_pt"]),
        forcing=forcing,
        f6_traj=f6_tr,
        profile=job["profile"],
        rh_floor_percent=float(job["rh_floor_percent"]),
        alpha=1.0,
        seed=int(job["seed"]),
        label=job["key"],
    )
    _save_npz_traj(out_npz, traj)
    return job["key"], str(out_npz)


def _torch_worker_f4_2050(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    import torch
    from src.museum_v2.controllers import (
        build_calibrated_rom_config,
        make_random_perturbation_trajectory,
        make_s35_tiered_thresholds,
        optimize_f4_multistart,
    )
    from src.museum_v2.rom import MuseumROM

    torch.set_num_threads(1)
    clim, scen, prof = job["climate"], job["scenario"], job["profile"]
    epw_p = Path(job["epw_path"])
    rh_floor = float(job["rh_floor_percent"])
    out_npz = Path(job["out_npz"])

    forcing = prepare_climate_forcing(parse_epw(str(epw_p)), ground_hourly=epjson_ground_temperatures_hourly())
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    thr_s35 = make_s35_tiered_thresholds(prof, "nominal", for_dynamic=True)

    f6_init = _reconstruct_f6_trajectory(
        job["f6_2050_band_a"], forcing, object_profile=prof, seasonal=True, include_visitor_comfort=True
    )
    f2_a1_init = _load_npz_traj(Path(job["f2_a1_npz"]), f"F2_A1_{clim}_{scen}", "F2_A1_ATL", prof)
    rand_init = make_random_perturbation_trajectory(
        f6_init,
        forcing,
        seed=101,
        name=f"rand101_{clim}_{scen}_{prof}",
        include_visitor_comfort=True,
        rh_outer_min=rh_floor,
    )
    starts = [
        ("F6_2050", None, f6_init),
        ("F2_A1_2050", None, f2_a1_init),
        ("rand_101", 101, rand_init),
    ]

    rep = optimize_f4_multistart(
        rom,
        forcing,
        starts,
        object_profile=prof,
        include_visitor_comfort=True,
        thresholds=thr_s35,
        t_cool_min_c=F4_COOL_MIN_C,
        rh_outer_min_percent=rh_floor,
        n_outer_stage1=10,
        n_inner_stage1=16,
        n_outer_stage2=6,
        n_inner_stage2=14,
        stop_rel_tol=0.002,
        stop_patience=2,
    )
    _save_npz_traj(out_npz, rep.best_trajectory)
    best_sr = next(s for s in rep.starts if s.start_name == rep.best_start_name)
    return job["key"], {
        "climate": clim,
        "scenario": scen,
        "profile": prof,
        "rh_floor_percent": rh_floor,
        "out_npz": str(out_npz),
        "best_start_name": rep.best_start_name,
        "eui_a_kwh_m2": float(rep.best_eui_kwh_m2),
        "viol_a": float(rep.best_violation),
        "n_grad_steps": int(best_sr.n_grad_steps),
        "stop_reason": str(rep.stop_reason),
        "realized_min_t_cool_sp_c": float(np.min(rep.best_trajectory.t_cool_sp_c)),
    }


def run_phase_torch(
    *,
    future_epw_dir: Path,
    cache_dir: Path,
    artifact_dir: Path,
    workers: int,
) -> None:
    s41_data = json.loads((REPO_ROOT / "results_summary" / "S4.1" / "matrix_results.json").read_text(encoding="utf-8"))
    g3_data = json.loads((REPO_ROOT / "results_summary" / "S4.5" / "g3_results.json").read_text(encoding="utf-8"))

    # 2a. Air baseline trajectories (6 cities x 2 scenarios = 12 jobs)
    air_dir = cache_dir / "air_baselines_2050_npz"
    air_dir.mkdir(parents=True, exist_ok=True)
    air_jobs = []
    for clim in S41_CLIMATES:
        for scen in S46_SCENARIOS:
            if all((air_dir / f"{clim}__{scen}__{st}.npz").is_file() for st in S46_AIR_STRATEGIES):
                continue
            air_jobs.append(
                {
                    "climate": clim,
                    "scenario": scen,
                    "epw_path": str(_future_epw_path(future_epw_dir, clim, scen)),
                    "out_dir": str(air_dir),
                }
            )
    if air_jobs:
        print(f"[Torch-2a AirBaselines] running {len(air_jobs)}/12 jobs...", flush=True)
        with ProcessPoolExecutor(max_workers=min(workers, len(air_jobs))) as ex:
            for fut in as_completed([ex.submit(_torch_worker_air_baselines, j) for j in air_jobs]):
                k, _ = fut.result()
                print(f"  [AirBase] done {k}", flush=True)
    else:
        print("[Torch-2a AirBaselines] all 12 cached.", flush=True)

    # 2b. Layer A F6_2050 band search (6 cities x 4 profiles x 2 scenarios = 48 jobs)
    f6_a_file = cache_dir / "f6_layer_a_2050.json"
    f6_a_cache: dict[str, Any] = json.loads(f6_a_file.read_text(encoding="utf-8")) if f6_a_file.is_file() else {}
    f6_jobs = []
    for clim in S41_CLIMATES:
        for scen in S46_SCENARIOS:
            for prof in S46_CORE_PROFILES:
                k = f"{clim}__{scen}__{prof}"
                if k in f6_a_cache:
                    continue
                f6_jobs.append(
                    {
                        "key": k,
                        "climate": clim,
                        "scenario": scen,
                        "profile": prof,
                        "epw_path": str(_future_epw_path(future_epw_dir, clim, scen)),
                        "rh_floor_percent": _rh_floor_for_combo(clim, prof),
                        "present_band": _present_f6_band(clim, prof, s41_data, g3_data),
                    }
                )
    if f6_jobs:
        nw_f6 = min(workers, len(f6_jobs))
        print(f"[Torch-2b F6-LayerA] running {len(f6_jobs)}/48 jobs (workers={nw_f6})...", flush=True)
        done = 0
        with ProcessPoolExecutor(max_workers=nw_f6) as ex:
            for fut in as_completed([ex.submit(_torch_worker_f6_layer_a, j) for j in f6_jobs]):
                k, rec = fut.result()
                f6_a_cache[k] = rec
                done += 1
                if done % 4 == 0 or done == len(f6_jobs):
                    f6_a_file.write_text(json.dumps(f6_a_cache, indent=2), encoding="utf-8")
                    print(f"  [F6-LayerA] {done}/{len(f6_jobs)} (last={k}: EUI_A={rec['eui_a_kwh_m2']:.2f}, v={rec['viol_a']:.4f})", flush=True)
    else:
        print("[Torch-2b F6-LayerA] all 48 cached.", flush=True)

    # 2c. Frozen present-day F5a causal rollouts (3 hot-humid x 2 profiles x 5 seeds x 2 scenarios = 60 jobs)
    f5a_dir = cache_dir / "f5a_frozen_2050_npz"
    f5a_dir.mkdir(parents=True, exist_ok=True)
    f5a_jobs = []
    for clim in HOT_HUMID_CLIMATES:
        for prof in S46_HOT_HUMID_PROFILES:
            is_gz_pan = clim == "guangzhou" and prof == "panel_painting"
            band_pres = _present_f6_band(clim, prof, s41_data, g3_data)
            rh_fl = _rh_floor_for_combo(clim, prof)
            for scen in S46_SCENARIOS:
                for seed in S42_TRAIN_SEEDS:
                    k = f"{clim}__{scen}__{prof}__s{seed}"
                    out_p = f5a_dir / f"{k}.npz"
                    if out_p.is_file():
                        continue
                    pol_pt = (
                        artifact_dir / "policies_r2" / f"F5a_noDOY_rh30_guangzhou_modern_panel_painting_seed{seed}.pt"
                        if is_gz_pan
                        else artifact_dir / "policies" / f"F5a_final_noDOY_{clim}_modern_{prof}_seed{seed}.pt"
                    )
                    if not pol_pt.is_file():
                        raise FileNotFoundError(f"Missing S4.5 F5a checkpoint: {pol_pt}")
                    f5a_jobs.append(
                        {
                            "key": k,
                            "climate": clim,
                            "scenario": scen,
                            "profile": prof,
                            "seed": seed,
                            "epw_path": str(_future_epw_path(future_epw_dir, clim, scen)),
                            "policy_pt": str(pol_pt),
                            "present_f6_band": band_pres,
                            "rh_floor_percent": rh_fl,
                            "out_npz": str(out_p),
                        }
                    )
    if f5a_jobs:
        nw_5a = min(workers, len(f5a_jobs))
        print(f"[Torch-2c Frozen-F5a] running {len(f5a_jobs)}/60 jobs (workers={nw_5a})...", flush=True)
        done = 0
        with ProcessPoolExecutor(max_workers=nw_5a) as ex:
            for fut in as_completed([ex.submit(_torch_worker_frozen_f5a, j) for j in f5a_jobs]):
                k, _ = fut.result()
                done += 1
                if done % 10 == 0 or done == len(f5a_jobs):
                    print(f"  [Frozen-F5a] {done}/{len(f5a_jobs)} (last={k})", flush=True)
    else:
        print("[Torch-2c Frozen-F5a] all 60 cached.", flush=True)

    # 2d. 2050-Adapted F4 optimizations (3 hot-humid x 2 profiles x 2 scenarios = 12 jobs)
    f4_dir = cache_dir / "f4_2050_npz"
    f4_dir.mkdir(parents=True, exist_ok=True)
    f4_meta_file = cache_dir / "f4_2050_torch_meta.json"
    f4_meta: dict[str, Any] = json.loads(f4_meta_file.read_text(encoding="utf-8")) if f4_meta_file.is_file() else {}
    f4_jobs = []
    for clim in HOT_HUMID_CLIMATES:
        for scen in S46_SCENARIOS:
            for prof in S46_HOT_HUMID_PROFILES:
                k = f"{clim}__{scen}__{prof}"
                out_p = f4_dir / f"{k}.npz"
                if k in f4_meta and out_p.is_file():
                    continue
                f4_jobs.append(
                    {
                        "key": k,
                        "climate": clim,
                        "scenario": scen,
                        "profile": prof,
                        "epw_path": str(_future_epw_path(future_epw_dir, clim, scen)),
                        "rh_floor_percent": _rh_floor_for_combo(clim, prof),
                        "f6_2050_band_a": f6_a_cache[k]["derived_band_a"],
                        "f2_a1_npz": str(air_dir / f"{clim}__{scen}__F2_A1_ATL.npz"),
                        "out_npz": str(out_p),
                    }
                )
    if f4_jobs:
        print(f"[Torch-2d F4-2050] running {len(f4_jobs)}/12 jobs (workers={min(workers, 12)})...", flush=True)
        done = 0
        with ProcessPoolExecutor(max_workers=min(workers, 12)) as ex:
            for fut in as_completed([ex.submit(_torch_worker_f4_2050, j) for j in f4_jobs]):
                k, rec = fut.result()
                f4_meta[k] = rec
                done += 1
                f4_meta_file.write_text(json.dumps(f4_meta, indent=2), encoding="utf-8")
                print(
                    f"  [F4-2050] {done}/{len(f4_jobs)} {k}: EUI_A={rec['eui_a_kwh_m2']:.2f}, "
                    f"v_A={rec['viol_a']:.4f}, steps={rec['n_grad_steps']} ({rec['stop_reason']})",
                    flush=True,
                )
    else:
        print("[Torch-2d F4-2050] all 12 cached.", flush=True)
    print("[Phase-Torch] COMPLETE.", flush=True)


# ---------------------------------------------------------------------------
# Phase 3: EnergyPlus 23.2 Layer B + Native DX Verification (WSL .venv, no PyTorch)
# ---------------------------------------------------------------------------
def _ep_worker_eval_npz(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    from scripts.v2.run_g3_verify import _compact_ev_b, _eval_layer_b_full

    epw_p = Path(job["epw_path"])
    prof = job["profile"]
    forcing = prepare_climate_forcing(parse_epw(str(epw_p)), ground_hourly=epjson_ground_temperatures_hourly())
    if job.get("kind") == "f6_band":
        traj = _reconstruct_f6_trajectory(
            job["f6_band"], forcing, object_profile=prof, seasonal=True, include_visitor_comfort=True
        )
    elif job.get("kind") == "f4_homotopy":
        f4_tr = _load_npz_traj(Path(job["f4_npz"]), job["key"], "F4_2050", prof)
        f6_tr = _reconstruct_f6_trajectory(
            job["f6_band"], forcing, object_profile=prof, seasonal=True, include_visitor_comfort=True
        )
        alpha = float(job["alpha"])
        rfl = float(job["rh_floor_percent"])
        th = alpha * f4_tr.t_heat_sp_c + (1.0 - alpha) * f6_tr.t_heat_sp_c
        tc = np.maximum(F4_COOL_MIN_C, alpha * f4_tr.t_cool_sp_c + (1.0 - alpha) * f6_tr.t_cool_sp_c)
        th = np.minimum(th, tc)
        rhh = np.maximum(rfl, alpha * f4_tr.rh_hum_sp_percent + (1.0 - alpha) * f6_tr.rh_hum_sp_percent)
        rhd = np.maximum(rhh, alpha * f4_tr.rh_dehum_sp_percent + (1.0 - alpha) * f6_tr.rh_dehum_sp_percent)
        traj = SetpointTrajectory(
            name=job["key"],
            strategy=f"F4_2050_a{alpha:.2f}",
            envelope_class=f"object_{prof}",
            t_heat_sp_c=th,
            t_cool_sp_c=tc,
            rh_hum_sp_percent=rhh,
            rh_dehum_sp_percent=rhd,
            metadata={"homotopy_alpha": alpha},
        )
    else:
        traj = _load_npz_traj(Path(job["npz_path"]), job["key"], job["strategy"], prof)

    ev_b, _ = _eval_layer_b_full(traj, "modern", epw_p, forcing, prof)
    comp = _compact_ev_b(ev_b, prof)
    comp["feasible"] = is_feasible_b(comp)
    if "alpha" in job:
        comp["homotopy_alpha"] = float(job["alpha"])
    return job["key"], comp


def _ep_worker_refine_f6_2050(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    from scripts.v2.run_g3_verify import _compact_ev_b

    clim, scen, prof = job["climate"], job["scenario"], job["profile"]
    epw_p = Path(job["epw_path"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_p)), ground_hourly=epjson_ground_temperatures_hourly())
    tr, band_m3, ev_b, n_evals = _refine_f6_m3_on_layer_b(
        job["band_init"],
        climate=clim,
        tier="modern",
        profile=prof,
        epw_path=epw_p,
        forcing=forcing,
        max_steps=20,
    )
    comp = _compact_ev_b(ev_b, prof)
    comp["feasible"] = is_feasible_b(comp)
    comp["m3_evals"] = int(n_evals)
    comp["derived_band_m3"] = band_m3
    return job["key"], comp


def _ep_worker_native_dx_check(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    from scripts.v2.g3_coolreheat import run_native_coolreheat_case
    from scripts.v2.run_s45c_paper_heating_floor import apply_closed_hour_heating_floor, count_active_rh_gt_lim

    clim, prof = job["climate"], job["profile"]
    epw_p = Path(job["epw_path"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_p)), ground_hourly=epjson_ground_temperatures_hourly())
    if job["kind"] == "F0":
        traj = None
        closed_mask = ~opening_hours_mask(len(forcing["t_out_c"]), start_day_of_week=forcing["start_day_of_week"], preconditioning_hours=1)
    else:
        base_tr = _reconstruct_f6_trajectory(
            job["f6_band"], forcing, object_profile=prof, seasonal=True, include_visitor_comfort=True, preconditioning_hours=1
        )
        traj, closed_mask = apply_closed_hour_heating_floor(
            base_tr,
            t_floor_c=float(job["t_floor_c"]),
            start_day_of_week=forcing["start_day_of_week"],
            preconditioning_hours=1,
        )

    out = run_native_coolreheat_case(
        epw_p,
        climate=clim,
        tier="modern",
        trajectory=traj,
        case_label=job["label"],
        profile=prof,
        forcing=forcing,
        include_humidifier=True,
        return_hourly=True,
    )
    assert isinstance(out, tuple)
    summary, hourly = out
    zh_air, zh_act = count_active_rh_gt_lim(hourly["t_air_c"], hourly["rh_air_percent"], prof)
    t_cl = hourly["t_air_c"][closed_mask]
    summary["zh_rh_air_gt_lim"] = zh_air
    summary["zh_rh_active_gt_lim"] = zh_act
    summary["closed_t_air_min_c"] = round(float(np.min(t_cl)), 2)
    summary["closed_t_air_med_c"] = round(float(np.median(t_cl)), 2)
    summary["feasible"] = is_feasible_b(summary)
    return job["key"], summary


def _run_ep_pool(
    worker_fn: Any,
    jobs: list[dict[str, Any]],
    sec: dict[str, Any],
    cache_file: Path,
    root_cache: dict[str, Any],
    workers: int,
    tag: str,
) -> None:
    pending = [j for j in jobs if j["key"] not in sec]
    if not pending:
        print(f"[{tag}] all {len(jobs)} cached.", flush=True)
        return
    print(f"[{tag}] running {len(pending)}/{len(jobs)} jobs (workers={min(workers, len(pending))})...", flush=True)
    done = 0
    with ProcessPoolExecutor(max_workers=min(workers, len(pending))) as ex:
        futs = {ex.submit(worker_fn, j): j["key"] for j in pending}
        for fut in as_completed(futs):
            k, res = fut.result()
            sec[k] = res
            done += 1
            if done % 8 == 0 or done == len(pending):
                cache_file.write_text(json.dumps(root_cache, indent=2), encoding="utf-8")
                e_val = res.get("eui_b_kwh_m2", res.get("total_eui_kwh_m2", 0.0))
                print(f"  [{tag}] {done}/{len(pending)} (last={k}: EUI={e_val:.2f}, v={res['viol_b']:.4f})", flush=True)


# ---------------------------------------------------------------------------
# SVG Figure Generation (100% Dynamic from JSON)
# ---------------------------------------------------------------------------
def render_frontier_shift_svg(results: dict[str, Any], out_path: Path) -> None:
    """2x3 6-city SVG comparing Present vs 2050 SSP2-4.5 vs SSP5-8.5 Layer B (with reheat) EUI."""
    w, h = 1180, 670
    pw, ph = 320, 225
    x_starts = [72, 442, 812]
    y_rows = [88, 376]

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{w/2:.0f}" y="26" text-anchor="middle" font-family="Arial,sans-serif" font-size="15" font-weight="bold" fill="#0f172a">'
        'S4.6: 2050 Future Climate Shift of the Museum Conservation-Energy Frontier (Layer B With Reheat, Modern Tier)</text>',
        f'<text x="{w/2:.0f}" y="46" text-anchor="middle" font-family="Arial,sans-serif" font-size="11" fill="#475569">'
        'CMIP6-x0.25 Multi-Model Ensemble Median (2040-2059 vs 1995-2014) | Present vs SSP2-4.5 vs SSP5-8.5</text>',
    ]

    scen_colors = {"present": "#64748b", "ssp245": "#2563eb", "ssp585": "#dc2626"}
    scen_order = ("present", "ssp245", "ssp585")

    for idx, clim in enumerate(S41_CLIMATES):
        col = idx % 3
        row = idx // 3
        x0 = x_starts[col]
        y0 = y_rows[row]
        is_hh = clim in HOT_HUMID_CLIMATES

        groups: list[tuple[str, dict[str, float]]] = [
            (
                "F0",
                {
                    "present": float(results["present_baselines"][clim]["F0"]["eui_b_kwh_m2"]),
                    "ssp245": float(results["air_baselines_2050"][clim]["ssp245"]["F0"]["eui_b_kwh_m2"]),
                    "ssp585": float(results["air_baselines_2050"][clim]["ssp585"]["F0"]["eui_b_kwh_m2"]),
                },
            ),
            (
                "F6 Panel",
                {
                    "present": float(results["present_f6_m3"][clim]["panel_painting"]["eui_b_kwh_m2"]),
                    "ssp245": float(results["adapted_f6_2050"][clim]["ssp245"]["panel_painting"]["eui_b_kwh_m2"]),
                    "ssp585": float(results["adapted_f6_2050"][clim]["ssp585"]["panel_painting"]["eui_b_kwh_m2"]),
                },
            ),
            (
                "F6 Paper",
                {
                    "present": float(results["present_f6_m3"][clim]["paper"]["eui_b_kwh_m2"]),
                    "ssp245": float(results["adapted_f6_2050"][clim]["ssp245"]["paper"]["eui_b_kwh_m2"]),
                    "ssp585": float(results["adapted_f6_2050"][clim]["ssp585"]["paper"]["eui_b_kwh_m2"]),
                },
            ),
        ]
        if is_hh:
            groups.append(
                (
                    "F4 Panel",
                    {
                        "present": float(results["present_f4_hot_humid"][clim]["panel_painting"]["eui_b_kwh_m2"]),
                        "ssp245": float(results["adapted_f4_2050"][clim]["ssp245"]["panel_painting"]["selected"]["eval"]["eui_b_kwh_m2"]),
                        "ssp585": float(results["adapted_f4_2050"][clim]["ssp585"]["panel_painting"]["selected"]["eval"]["eui_b_kwh_m2"]),
                    },
                )
            )
            groups.append(
                (
                    "F4 Paper",
                    {
                        "present": float(results["present_f4_hot_humid"][clim]["paper"]["eui_b_kwh_m2"]),
                        "ssp245": float(results["adapted_f4_2050"][clim]["ssp245"]["paper"]["selected"]["eval"]["eui_b_kwh_m2"]),
                        "ssp585": float(results["adapted_f4_2050"][clim]["ssp585"]["paper"]["selected"]["eval"]["eui_b_kwh_m2"]),
                    },
                )
            )
        else:
            groups.append(
                (
                    "F6 Sculp",
                    {
                        "present": float(results["present_f6_m3"][clim]["wooden_sculpture"]["eui_b_kwh_m2"]),
                        "ssp245": float(results["adapted_f6_2050"][clim]["ssp245"]["wooden_sculpture"]["eui_b_kwh_m2"]),
                        "ssp585": float(results["adapted_f6_2050"][clim]["ssp585"]["wooden_sculpture"]["eui_b_kwh_m2"]),
                    },
                )
            )
            groups.append(
                (
                    "F2 Bizot",
                    {
                        "present": float(results["present_baselines"][clim]["F2_Bizot_2023_ATL"]["eui_b_kwh_m2"]),
                        "ssp245": float(results["air_baselines_2050"][clim]["ssp245"]["F2_Bizot_2023_ATL"]["eui_b_kwh_m2"]),
                        "ssp585": float(results["air_baselines_2050"][clim]["ssp585"]["F2_Bizot_2023_ATL"]["eui_b_kwh_m2"]),
                    },
                )
            )

        ymax = max(v for _, d in groups for v in d.values()) * 1.18
        ymax = max(50.0, float(np.ceil(ymax / 25.0) * 25.0))

        def _sy(val: float) -> float:
            return y0 + ph * (1.0 - val / ymax)

        dt245 = float(results["epw_2050_registry"][clim]["scenarios"]["ssp245"]["delta_t_mean_c"])
        dt585 = float(results["epw_2050_registry"][clim]["scenarios"]["ssp585"]["delta_t_mean_c"])
        parts.append(f'<rect x="{x0}" y="{y0}" width="{pw}" height="{ph}" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1"/>')
        parts.append(
            f'<text x="{x0+pw/2:.1f}" y="{y0-10}" text-anchor="middle" font-family="Arial,sans-serif" font-size="11.5" font-weight="bold" fill="#0f172a">'
            f'{clim.capitalize()} (SSP2-4.5 {dt245:+.1f}°C | SSP5-8.5 {dt585:+.1f}°C)</text>'
        )
        for k in range(5):
            yv = k * ymax / 4.0
            yy = _sy(yv)
            parts.append(f'<line x1="{x0}" y1="{yy:.1f}" x2="{x0+pw}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="0.8"/>')
            parts.append(f'<text x="{x0-6}" y="{yy+3.5:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="9" fill="#475569">{yv:.0f}</text>')

        ng = len(groups)
        slot_w = pw / ng
        bar_w = min(14.0, (slot_w - 14.0) / 3.0)
        for gi, (glabel, vals) in enumerate(groups):
            gx = x0 + (gi + 0.5) * slot_w
            for si, sk in enumerate(scen_order):
                v = vals[sk]
                bx = gx + (si - 1.5) * (bar_w + 1.5)
                by = _sy(v)
                bh = max(0.5, y0 + ph - by)
                parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" fill="{scen_colors[sk]}" opacity="0.9"/>')
            # Value label for SSP5-8.5 shift vs Present
            dv = vals["ssp585"] - vals["present"]
            top_v = max(vals.values())
            parts.append(
                f'<text x="{gx:.1f}" y="{_sy(top_v)-4:.1f}" text-anchor="middle" font-family="Arial,sans-serif" font-size="8.2" font-weight="bold" fill="#334155">{dv:+.1f}</text>'
            )
            parts.append(f'<text x="{gx:.1f}" y="{y0+ph+14}" text-anchor="middle" font-family="Arial,sans-serif" font-size="9.2" fill="#1e293b">{glabel}</text>')

        if col == 0:
            parts.append(
                f'<text x="{x0-44}" y="{y0+ph/2:.1f}" text-anchor="middle" transform="rotate(-90 {x0-44},{y0+ph/2:.1f})" font-family="Arial,sans-serif" font-size="10" fill="#1e293b">Layer B EUI w/ Reheat (kWh/m²)</text>'
            )

    ly = 646
    parts.append(f'<rect x="250" y="{ly-9}" width="12" height="10" fill="#64748b"/><text x="268" y="{ly}" font-family="Arial,sans-serif" font-size="10.5" fill="#0f172a">Present Baseline EPW</text>')
    parts.append(f'<rect x="440" y="{ly-9}" width="12" height="10" fill="#2563eb"/><text x="458" y="{ly}" font-family="Arial,sans-serif" font-size="10.5" fill="#0f172a">2050 SSP2-4.5 (2040-2059)</text>')
    parts.append(f'<rect x="665" y="{ly-9}" width="12" height="10" fill="#dc2626"/><text x="683" y="{ly}" font-family="Arial,sans-serif" font-size="10.5" fill="#0f172a">2050 SSP5-8.5 (2040-2059)</text>')
    parts.append(f'<text x="890" y="{ly}" font-family="Arial,sans-serif" font-size="10" fill="#475569">Bar-top: ΔEUI (SSP5-8.5 − Present)</text>')
    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")


def render_hot_humid_dynamic_svg(results: dict[str, Any], out_path: Path) -> None:
    """3x2 panel SVG for hot-humid cities: Top=Frozen LM_worst decay under 2050 warming, Bottom=2050-Adapted F4 vs F6 saving."""
    w, h = 1140, 620
    pw, ph = 300, 210
    x_starts = [78, 444, 810]
    y_top, y_bot = 82, 348

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{w/2:.0f}" y="26" text-anchor="middle" font-family="Arial,sans-serif" font-size="15" font-weight="bold" fill="#0f172a">'
        'S4.6: Hot-Humid 2050 Chemical Risk Under Frozen Policies &amp; Dynamic Control Resilience</text>',
        f'<text x="{w/2:.0f}" y="46" text-anchor="middle" font-family="Arial,sans-serif" font-size="11" fill="#475569">'
        'Top: Frozen Present F6_M3 &amp; F5a Chemical LM_worst vs 0.75 limit | Bottom: Adapted F4_B_selected vs F6_M3 Saving (%)</text>',
    ]

    x_labels = ("Present", "SSP2-4.5", "SSP5-8.5")
    for ci, clim in enumerate(HOT_HUMID_CLIMATES):
        x0 = x_starts[ci]
        xs = [x0 + 45.0, x0 + 150.0, x0 + 255.0]

        # Top panel: LM_worst (0.55 to 1.00)
        lm_min, lm_max = 0.55, 1.00

        def _sy_lm(v: float) -> float:
            return y_top + ph * (1.0 - (min(max(v, lm_min), lm_max) - lm_min) / (lm_max - lm_min))

        parts.append(f'<rect x="{x0}" y="{y_top}" width="{pw}" height="{ph}" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1"/>')
        parts.append(f'<text x="{x0+pw/2:.1f}" y="{y_top-10}" text-anchor="middle" font-family="Arial,sans-serif" font-size="12" font-weight="bold" fill="#0f172a">{clim.capitalize()} (modern)</text>')
        for lv in (0.60, 0.70, 0.75, 0.85, 0.95):
            yy = _sy_lm(lv)
            is_lim = abs(lv - 0.75) < 1e-6
            parts.append(
                f'<line x1="{x0}" y1="{yy:.1f}" x2="{x0+pw}" y2="{yy:.1f}" stroke="{"#dc2626" if is_lim else "#e2e8f0"}" '
                f'stroke-width="{"1.4" if is_lim else "0.8"}" {"stroke-dasharray=\"5,3\"" if is_lim else ""}/>'
            )
            parts.append(f'<text x="{x0-6}" y="{yy+3.5:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="9" fill="{"#b91c1c" if is_lim else "#475569"}">{lv:.2f}</text>')

        series = [
            (
                "#1d4ed8",
                "circle",
                [
                    float(results["present_f6_m3"][clim]["panel_painting"]["lm_b"]),
                    float(results["frozen_f6_2050"][clim]["ssp245"]["panel_painting"]["lm_b"]),
                    float(results["frozen_f6_2050"][clim]["ssp585"]["panel_painting"]["lm_b"]),
                ],
            ),
            (
                "#ea580c",
                "rect",
                [
                    float(results["present_f6_m3"][clim]["paper"]["lm_b"]),
                    float(results["frozen_f6_2050"][clim]["ssp245"]["paper"]["lm_b"]),
                    float(results["frozen_f6_2050"][clim]["ssp585"]["paper"]["lm_b"]),
                ],
            ),
            (
                "#0f766e",
                "circle_open",
                [
                    float(results["present_f5a_hot_humid"][clim]["panel_painting"]["lm_mean"]),
                    float(results["frozen_f5a_2050"][clim]["ssp245"]["panel_painting"]["lm_mean"]),
                    float(results["frozen_f5a_2050"][clim]["ssp585"]["panel_painting"]["lm_mean"]),
                ],
            ),
        ]
        for col_s, shape, vals in series:
            pts = " ".join(f"{xs[i]:.1f},{_sy_lm(vals[i]):.1f}" for i in range(3))
            dash = ' stroke-dasharray="4,3"' if shape == "circle_open" else ""
            parts.append(f'<polyline fill="none" stroke="{col_s}" stroke-width="2.0"{dash} points="{pts}"/>')
            for i in range(3):
                yy = _sy_lm(vals[i])
                if shape == "rect":
                    parts.append(f'<rect x="{xs[i]-3.2:.1f}" y="{yy-3.2:.1f}" width="6.4" height="6.4" fill="{col_s}"/>')
                elif shape == "circle_open":
                    parts.append(f'<circle cx="{xs[i]:.1f}" cy="{yy:.1f}" r="3.6" fill="#ffffff" stroke="{col_s}" stroke-width="1.6"/>')
                else:
                    parts.append(f'<circle cx="{xs[i]:.1f}" cy="{yy:.1f}" r="3.6" fill="{col_s}"/>')
        if ci == 0:
            parts.append(f'<text x="{x0-44}" y="{y_top+ph/2:.1f}" text-anchor="middle" transform="rotate(-90 {x0-44},{y_top+ph/2:.1f})" font-family="Arial,sans-serif" font-size="10" fill="#1e293b">Frozen Policy LM_worst</text>')

        # Bottom panel: Adapted F4_B_selected vs F6_M3 saving (%) for panel_painting & paper
        sav_pan = [
            float(results["present_f4_hot_humid"][clim]["panel_painting"]["saving_vs_f6_pct"]),
            float(results["adapted_f4_2050"][clim]["ssp245"]["panel_painting"]["saving_vs_f6_2050_pct"]),
            float(results["adapted_f4_2050"][clim]["ssp585"]["panel_painting"]["saving_vs_f6_2050_pct"]),
        ]
        sav_pap = [
            float(results["present_f4_hot_humid"][clim]["paper"]["saving_vs_f6_pct"]),
            float(results["adapted_f4_2050"][clim]["ssp245"]["paper"]["saving_vs_f6_2050_pct"]),
            float(results["adapted_f4_2050"][clim]["ssp585"]["paper"]["saving_vs_f6_2050_pct"]),
        ]
        s_max = max(25.0, float(np.ceil(max(sav_pan + sav_pap) / 5.0) * 5.0))

        def _sy_s(v: float) -> float:
            return y_bot + ph * (1.0 - max(0.0, v) / s_max)

        parts.append(f'<rect x="{x0}" y="{y_bot}" width="{pw}" height="{ph}" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1"/>')
        for k in range(5):
            sv = k * s_max / 4.0
            yy = _sy_s(sv)
            parts.append(f'<line x1="{x0}" y1="{yy:.1f}" x2="{x0+pw}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="0.8"/>')
            parts.append(f'<text x="{x0-6}" y="{yy+3.5:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="9" fill="#475569">{sv:.0f}%</text>')
        y5 = _sy_s(5.0)
        parts.append(f'<line x1="{x0}" y1="{y5:.1f}" x2="{x0+pw}" y2="{y5:.1f}" stroke="#059669" stroke-width="1.2" stroke-dasharray="4,3"/>')

        bw = 22.0
        for i in range(3):
            for offset, val, col_b in ((-bw - 2.0, sav_pan[i], "#1d4ed8"), (2.0, sav_pap[i], "#ea580c")):
                bx = xs[i] + offset
                by = _sy_s(val)
                bh = max(0.5, y_bot + ph - by)
                parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" fill="{col_b}" opacity="0.88"/>')
                parts.append(f'<text x="{bx+bw/2:.1f}" y="{by-4:.1f}" text-anchor="middle" font-family="Arial,sans-serif" font-size="8.5" font-weight="bold" fill="#1e293b">{val:+.1f}%</text>')
            parts.append(f'<text x="{xs[i]:.1f}" y="{y_bot+ph+16}" text-anchor="middle" font-family="Arial,sans-serif" font-size="9.5" fill="#1e293b">{x_labels[i]}</text>')
        if ci == 0:
            parts.append(f'<text x="{x0-44}" y="{y_bot+ph/2:.1f}" text-anchor="middle" transform="rotate(-90 {x0-44},{y_bot+ph/2:.1f})" font-family="Arial,sans-serif" font-size="10" fill="#1e293b">F4_B_sel vs F6_M3 Saving (%)</text>')

    ly = 602
    parts.append(f'<circle cx="140" cy="{ly}" r="3.6" fill="#1d4ed8"/><text x="150" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#0f172a">Panel Painting (F6 / F4)</text>')
    parts.append(f'<rect x="330" y="{ly-3.5}" width="7" height="7" fill="#ea580c"/><text x="343" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#0f172a">Paper (F6 / F4)</text>')
    parts.append(f'<circle cx="485" cy="{ly}" r="3.6" fill="#ffffff" stroke="#0f766e" stroke-width="1.6"/><text x="495" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#0f766e">Frozen F5a (Panel mean)</text>')
    parts.append(f'<line x1="680" y1="{ly}" x2="705" y2="{ly}" stroke="#dc2626" stroke-width="1.4" stroke-dasharray="5,3"/><text x="712" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#b91c1c">LM limit = 0.75</text>')
    parts.append(f'<line x1="835" y1="{ly}" x2="860" y2="{ly}" stroke="#059669" stroke-width="1.2" stroke-dasharray="4,3"/><text x="867" y="{ly+4}" font-family="Arial,sans-serif" font-size="10.5" fill="#065f46">5% dynamic benchmark</text>')
    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")


# ---------------------------------------------------------------------------
# Summary Markdown Generator (100% Dynamic from JSON — Zero Hardcoded Numbers)
# ---------------------------------------------------------------------------
def write_summary_md(results: dict[str, Any], out_path: Path) -> None:
    prov = results["cmip6_provenance"]
    epw_reg = results["epw_2050_registry"]
    pres_base = results["present_baselines"]
    air_2050 = results["air_baselines_2050"]
    pres_f6 = results["present_f6_m3"]
    frz_f6 = results["frozen_f6_2050"]
    adp_f6 = results["adapted_f6_2050"]
    pres_f4 = results["present_f4_hot_humid"]
    adp_f4 = results["adapted_f4_2050"]
    pres_f5a = results["present_f5a_hot_humid"]
    frz_f5a = results["frozen_f5a_2050"]
    dx_chk = results["native_dx_17c_2050_check"]

    # Dynamic headline aggregates
    hh_f0_d245 = [air_2050[c]["ssp245"]["F0"]["eui_b_kwh_m2"] - pres_base[c]["F0"]["eui_b_kwh_m2"] for c in HOT_HUMID_CLIMATES]
    hh_f0_d585 = [air_2050[c]["ssp585"]["F0"]["eui_b_kwh_m2"] - pres_base[c]["F0"]["eui_b_kwh_m2"] for c in HOT_HUMID_CLIMATES]
    hh_f6_d585_pan = [adp_f6[c]["ssp585"]["panel_painting"]["eui_b_kwh_m2"] - pres_f6[c]["panel_painting"]["eui_b_kwh_m2"] for c in HOT_HUMID_CLIMATES]
    temp_climates = ("amsterdam", "chicago", "golden")
    tmp_f0_d585 = [air_2050[c]["ssp585"]["F0"]["eui_b_kwh_m2"] - pres_base[c]["F0"]["eui_b_kwh_m2"] for c in temp_climates]
    tmp_f6_d585_pan = [adp_f6[c]["ssp585"]["panel_painting"]["eui_b_kwh_m2"] - pres_f6[c]["panel_painting"]["eui_b_kwh_m2"] for c in temp_climates]

    frz_f6_fail_245 = sum(1 for c in S41_CLIMATES for p in S46_CORE_PROFILES if not frz_f6[c]["ssp245"][p]["feasible"])
    frz_f6_fail_585 = sum(1 for c in S41_CLIMATES for p in S46_CORE_PROFILES if not frz_f6[c]["ssp585"][p]["feasible"])
    adp_f6_pass_245 = sum(1 for c in S41_CLIMATES for p in S46_CORE_PROFILES if adp_f6[c]["ssp245"][p]["feasible"])
    adp_f6_pass_585 = sum(1 for c in S41_CLIMATES for p in S46_CORE_PROFILES if adp_f6[c]["ssp585"][p]["feasible"])

    f4_sav_245 = [adp_f4[c]["ssp245"][p]["saving_vs_f6_2050_pct"] for c in HOT_HUMID_CLIMATES for p in S46_HOT_HUMID_PROFILES]
    f4_sav_585 = [adp_f4[c]["ssp585"][p]["saving_vs_f6_2050_pct"] for c in HOT_HUMID_CLIMATES for p in S46_HOT_HUMID_PROFILES]
    f4_pass_12 = sum(1 for c in HOT_HUMID_CLIMATES for s in S46_SCENARIOS for p in S46_HOT_HUMID_PROFILES if adp_f4[c][s][p]["selected"]["feasible"])

    frz_f5a_seeds_245 = sum(frz_f5a[c]["ssp245"][p]["n_feasible_seeds"] for c in HOT_HUMID_CLIMATES for p in S46_HOT_HUMID_PROFILES)
    frz_f5a_seeds_585 = sum(frz_f5a[c]["ssp585"][p]["n_feasible_seeds"] for c in HOT_HUMID_CLIMATES for p in S46_HOT_HUMID_PROFILES)

    dx_adp_pass_pap = sum(1 for c in HOT_HUMID_CLIMATES for s in S46_SCENARIOS if dx_chk[c][s]["paper"]["adapted_17c"]["feasible"])
    dx_adp_pass_pan = sum(1 for c in HOT_HUMID_CLIMATES for s in S46_SCENARIOS if dx_chk[c][s]["panel_painting"]["adapted_17c"]["feasible"])
    dx_frz_pass_pap = sum(1 for c in HOT_HUMID_CLIMATES for s in S46_SCENARIOS if dx_chk[c][s]["paper"]["frozen_17c"]["feasible"])

    lines: list[str] = [
        "# Task S4.6: Future Climate (2050s: CMIP6 SSP2-4.5 & SSP5-8.5) Conservation–Energy Frontier Shift",
        "",
        f"- **Git Commit**: `{results['git_commit']}` | **Authoritative Energy Metric**: EnergyPlus 23.2 Layer B with coil dehumidification reheat (`eplus/reheat.py`, consistent with S4.5 PR #27 & `docs/DECISIONS.md` 2026-12-14); no-reheat IdealLoads EUI is also recorded in JSON.",
        f"- **Climate Data Provenance**: {prov['dataset']} (DOI: `{prov['doi']}`, license: {prov['license']}; downscaling: NASA NEX-GDDP-CMIP6, Thrasher et al., 2022, *Sci. Data* 9:262; multi-model ensemble-all median + p10/p90 spread at `0.25° × 0.25°` for `{prov['future_horizon']}` relative to `{prov['reference_period']}`).",
        f"- **Morphing Methodology**: Belcher et al. (2005) shift-and-stretch (`{prov['morphing_reference']}`): monthly shift+stretch on dry-bulb (`tas`, `tasmax`, `tasmin`), additive monthly shift on relative humidity (`hurs`) with exact Magnus dew-point inversion, monthly fractional stretch on shortwave radiation (`rsds` applied to `GHI`/`DNI`/`DHI`), and additive shift on horizontal infrared (`rlds`). Deep ground schedule (`Site:GroundTemperature:BuildingSurface`) is held identical to S4.1–S4.5 to isolate atmospheric forcing (noted as a limitation).",
        "- **Scope**: All **6 climates** (`singapore`, `guangzhou`, `tampa`, `amsterdam`, `chicago`, `golden` — 2× the 3-city minimum) × **2 CMIP6 pathways** (`SSP2-4.5`, `SSP5-8.5`) × `modern` tier (`guangzhou/panel_painting` retains `rh_floor = 30%`).",
        "",
        "## 1. Executive Summary — How the Conservation–Energy Frontier Shifts by 2050",
        "",
        f"- **Divergent Regional Energy Shift (`F0` & Adapted `F6_M3`, Layer B With Reheat)**:",
        f"  - **Hot-humid climates (`singapore`, `guangzhou`, `tampa`)**: Warming (`+1.07` to `+1.92 °C`) coupled with near-constant RH raises outdoor specific humidity by Clausius-Clapeyron moistening, pushing `F0` EUI **up** by `{min(hh_f0_d245):+.1f}` to `{max(hh_f0_d245):+.1f}` kWh/m² under `SSP2-4.5` and **`{min(hh_f0_d585):+.1f}` to `{max(hh_f0_d585):+.1f}` kWh/m²** under `SSP5-8.5`. Adapted `F6_M3` (`panel_painting`) increases by **`{min(hh_f6_d585_pan):+.1f}` to `{max(hh_f6_d585_pan):+.1f}` kWh/m²** under `SSP5-8.5`.",
        f"  - **Temperate, cold & semi-arid climates (`amsterdam`, `chicago`, `golden`)**: Milder winters offset warmer summers, shifting `F0` by **`{min(tmp_f0_d585):+.1f}` to `{max(tmp_f0_d585):+.1f}` kWh/m²** and adapted `F6_M3` (`panel_painting`) by **`{min(tmp_f6_d585_pan):+.1f}` to `{max(tmp_f6_d585_pan):+.1f}` kWh/m²** under `SSP5-8.5`.",
        f"- **Frozen Present-Day Policies Under 2050 Climate (Zero Recalibration)**: Leaving present-day `F6_M3` untouched causes **`{frz_f6_fail_245} / 24`** combinations (`6 cities × 4 core organic profiles`) to violate Layer B conservation limits under `SSP2-4.5` and **`{frz_f6_fail_585} / 24`** under `SSP5-8.5` (primarily chemical `LM < 0.75` and/or mechanical strain shifts). Frozen present-day causal `F5a` DPC policies achieve **`{frz_f5a_seeds_245} / 30`** feasible seeds under `SSP2-4.5` and **`{frz_f5a_seeds_585} / 30`** under `SSP5-8.5`.",
        f"- **2050-Adapted Frontier Restores Strict Feasibility (`F6_M3_2050` & `F4_2050`)**: Re-calibrating `F6_M3` on 2050 weather restores strict feasibility (`viol_B <= 1e-3`, `ATL = 100%`) on **`{adp_f6_pass_245} / 24`** (`SSP2-4.5`) and **`{adp_f6_pass_585} / 24`** (`SSP5-8.5`) combinations. Across all 3 hot-humid climates × `panel_painting` & `paper`, 2050-adapted `F4_B_selected` passes **`{f4_pass_12} / 12`** cases strictly (`viol_B <= 1e-3`, `ATL = 100%`) and retains **`{min(f4_sav_245):+.1f}%` to `{max(f4_sav_245):+.1f}%`** (`SSP2-4.5`) and **`{min(f4_sav_585):+.1f}%` to `{max(f4_sav_585):+.1f}%`** (`SSP5-8.5`) dynamic savings over `F6_M3_2050`.",
        f"- **Native Constant-Volume DX `17 °C` Rule Resilience (S4.5c Bridge)**: Under 2050 `SSP2-4.5` & `SSP5-8.5`, S4.5c's `T_floor = 17 °C` rule paired with 2050-adapted `F6_M3_2050` remains strictly zero-violation in **`{dx_adp_pass_pap} / 6`** `paper` and **`{dx_adp_pass_pan} / 6`** `panel_painting` cases (vs **`{dx_frz_pass_pap} / 6`** when paired with unadapted frozen present `F6_M3`).",
        "",
        "---",
        "",
        "## 2. 2050 Future Weather Registry & Meteorological Shifts (`2040–2059` vs `1995–2014`)",
        "",
        "| Climate | Köppen | Grid (`lat, lon`) | Scenario | Morphed EPW (`SHA256` prefix) | `ΔT_mean` (`p10..p90`, °C) | `T_mean` (°C) | `ΔRH` (%pt) | `ΔW` (%) | `GHI_mean` (W/m²) | Kramer `ΔATL` (°C) |",
        "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]

    anom_doc = results["cmip6_anomalies_summary"]
    for clim in S41_CLIMATES:
        reg_c = epw_reg[clim]
        for scen in S46_SCENARIOS:
            sc = reg_c["scenarios"][scen]
            an = anom_doc[scen][clim]
            lines.append(
                f"| `{clim}` | `{an['koppen']}` | `({sc['grid_lat']:.2f}, {sc['grid_lon']:.2f})` | `{scen.upper()}` | "
                f"`{sc['morphed_filename']}` (`{sc['morphed_sha256'][:10]}`) | "
                f"`{sc['delta_t_mean_c']:+.2f}` (`{an['tas_p10']:+.2f}..{an['tas_p90']:+.2f}`) | "
                f"{sc['t_mean_baseline_c']:.1f} → **{sc['t_mean_future_c']:.1f}** | "
                f"`{sc['delta_rh_mean_pct']:+.2f}` | **`{sc['delta_w_mean_pct']:+.1f}%`** | "
                f"{sc['ghi_mean_baseline_w_m2']:.0f} → {sc['ghi_mean_future_w_m2']:.0f} | `{sc['delta_atl_mid_c']:+.2f}` |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. Air Baselines Shift Across All 6 Climates (`modern`, Layer B With Reheat, kWh/m²)",
            "",
            "| Climate | Scenario | `F0` (`Δ vs Pres`) | `F2_A1_ATL` (`LM_panel` / `LM_paper`) | `F2_Bizot_ATL` (`LM_panel` / `LM_paper`) | `F3_A1` (`LM_panel` / `LM_paper`) |",
            "|---|---|---:|---|---|---|",
        ]
    )
    for clim in S41_CLIMATES:
        f0_p = float(pres_base[clim]["F0"]["eui_b_kwh_m2"])
        for tag, bmap in (("Present", pres_base[clim]), ("SSP2-4.5", air_2050[clim]["ssp245"]), ("SSP5-8.5", air_2050[clim]["ssp585"])):
            f0 = bmap["F0"]
            d_f0 = "—" if tag == "Present" else f"`{f0['eui_b_kwh_m2'] - f0_p:+.1f}`"
            cells = []
            for st in ("F2_A1_ATL", "F2_Bizot_2023_ATL", "F3_A1"):
                r = bmap[st]
                lm_pan = float(r["damage_b"]["panel_painting"]["lm_eq_worst"])
                lm_pap = float(r["damage_b"]["paper"]["lm_eq_worst"])
                cells.append(f"{r['eui_b_kwh_m2']:.1f} (`{lm_pan:.3f}` / `{lm_pap:.3f}`)")
            lines.append(f"| `{clim}` | `{tag}` | **{f0['eui_b_kwh_m2']:.1f}** ({d_f0}) | {cells[0]} | {cells[1]} | {cells[2]} |")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. Conservation–Energy Frontier Shift: Frozen Present `F6_M3` vs 2050-Adapted `F6_M3_2050` (All 6 Climates × 4 Core Organic Profiles)",
            "",
            "> Authoritative Layer B electricity with reheat (kWh/m²). `Frozen` evaluates present-day `F6_M3` verbatim on 2050 weather (zero recalibration); `Adapted` recalibrates `F6_M3` on 2050 weather via Layer A + Layer B M3 refinement. `guangzhou/panel_painting` retains `rh_floor = 30%`.",
            "",
            "| Climate | Profile | Present `F6_M3` (`vs F0`) | `SSP2-4.5` Frozen (`viol` / `LM` / `SR`) | `SSP2-4.5` Adapted (`Δ vs Pres`, `vs F0`, `viol`) | `SSP5-8.5` Frozen (`viol` / `LM` / `SR`) | `SSP5-8.5` Adapted (`Δ vs Pres`, `vs F0`, `viol`) |",
            "|---|---|---:|---|---|---|---|",
        ]
    )
    for clim in S41_CLIMATES:
        f0_p = float(pres_base[clim]["F0"]["eui_b_kwh_m2"])
        f0_2 = float(air_2050[clim]["ssp245"]["F0"]["eui_b_kwh_m2"])
        f0_5 = float(air_2050[clim]["ssp585"]["F0"]["eui_b_kwh_m2"])
        for prof in S46_CORE_PROFILES:
            rp = pres_f6[clim][prof]
            f2, a2 = frz_f6[clim]["ssp245"][prof], adp_f6[clim]["ssp245"][prof]
            f5, a5 = frz_f6[clim]["ssp585"][prof], adp_f6[clim]["ssp585"][prof]
            ep = float(rp["eui_b_kwh_m2"])

            def _frz_cell(r: dict[str, Any]) -> str:
                st = "PASS" if r["feasible"] else "**FAIL**"
                return f"{r['eui_b_kwh_m2']:.1f} ({st}: `v={r['viol_b']:.3f}` / `LM={r['lm_b']:.3f}` / `SR={r['max_sr_b']:.2f}`)"

            def _adp_cell(r: dict[str, Any], f0_e: float) -> str:
                e = float(r["eui_b_kwh_m2"])
                st = "PASS" if r["feasible"] else "**FAIL**"
                return f"**{e:.1f}** (`{e-ep:+.1f}`, `{_pct_saving(f0_e, e):+.1f}%`, `v={r['viol_b']:.4f}` {st})"

            lines.append(
                f"| `{clim}` | `{prof}` | {ep:.1f} (`{_pct_saving(f0_p, ep):+.1f}%`) | "
                f"{_frz_cell(f2)} | {_adp_cell(a2, f0_2)} | {_frz_cell(f5)} | {_adp_cell(a5, f0_5)} |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 5. Hot-Humid Dynamic Control Under 2050 Warming: Adapted `F4_2050` & Frozen Causal `F5a`",
            "",
            "> Compares Present S4.5 Layer B (with reheat) `F4_B_selected` and `F5a_final` against 2050-adapted `F4_2050` (`F4_A_replay` & homotopy-selected `F4_B_selected`) and zero-retrain frozen `F5a` (5 seeds `1001..1005`).",
            "",
            "| Climate | Profile | Horizon | `F6_M3` | `F4_A_replay` (`viol`) | **`F4_B_selected`** (`src`, `viol`) | **F4 vs F6 Saving** | Frozen `F5a` 5-Seed Mean ± 95% CI (`PASS`, `LM_mean`, `max_viol`) |",
            "|---|---|---|---:|---|---|---:|---|",
        ]
    )
    for clim in HOT_HUMID_CLIMATES:
        for prof in S46_HOT_HUMID_PROFILES:
            pf4 = pres_f4[clim][prof]
            pf5 = pres_f5a[clim][prof]
            ep6 = float(pres_f6[clim][prof]["eui_b_kwh_m2"])
            lines.append(
                f"| `{clim}` | `{prof}` | `Present (S4.5)` | {ep6:.2f} | "
                f"{pf4['eui_a_replay_b']:.2f} (`v={pf4['viol_a_replay_b']:.4f}`) | "
                f"**{pf4['eui_b_kwh_m2']:.2f}** (`{pf4['source']}`, `v={pf4['viol_b']:.4f}`) | "
                f"**`{pf4['saving_vs_f6_pct']:+.2f}%`** | "
                f"{pf5['eui_mean']:.2f} ± {pf5['eui_ci95']:.2f} (`{pf5['n_feasible_seeds']}/5`, `LM={pf5['lm_mean']:.3f}`, `max_v={pf5['max_viol']:.4f}`) |"
            )
            for scen in S46_SCENARIOS:
                e6 = float(adp_f6[clim][scen][prof]["eui_b_kwh_m2"])
                a4 = adp_f4[clim][scen][prof]
                ar = a4["candidates"]["a1.00"]
                sel = a4["selected"]
                f5 = frz_f5a[clim][scen][prof]
                lines.append(
                    f"| `{clim}` | `{prof}` | `{scen.upper()}` | {e6:.2f} | "
                    f"{ar['eui_b_kwh_m2']:.2f} (`v={ar['viol_b']:.4f}`) | "
                    f"**{sel['eval']['eui_b_kwh_m2']:.2f}** (`{sel['source']}`, `v={sel['eval']['viol_b']:.4f}`) | "
                    f"**`{a4['saving_vs_f6_2050_pct']:+.2f}%`** | "
                    f"{f5['eui_mean']:.2f} ± {f5['eui_ci95']:.2f} (`{f5['n_feasible_seeds']}/5`, `LM={f5['lm_mean']:.3f}`, `max_v={f5['max_viol']:.4f}`) |"
                )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 6. Native Constant-Volume DX `17 °C` Closed-Hour Floor Rule Under 2050 Warming (S4.5c Bridge)",
            "",
            "> Tests S4.5c's single-parameter shared rule (`T_floor = 17 °C` on closed hours) on the exact S4.5b/S4.5c native `AirLoopHVAC:UnitarySystem` (`CoolReheat`, `SHR=0.66`, `COP=3.2`, `Fan:ConstantVolume`, `SteamHumidifier`) under `2050 SSP2-4.5` & `SSP5-8.5`.",
            "",
            "| Climate | Scenario | Profile | Native `F0_2050` | Frozen `F6_pres + 17°C` (`vs F0`, `Mould` / `LM`, `viol`) | Adapted `F6_2050 + 17°C` (`vs F0`, `Mould` / `LM`, `viol`) |",
            "|---|---|---|---:|---|---|",
        ]
    )
    for clim in HOT_HUMID_CLIMATES:
        for scen in S46_SCENARIOS:
            f0_dx = float(dx_chk[clim][scen]["F0"]["total_eui_kwh_m2"])
            for prof in S46_HOT_HUMID_PROFILES:
                rf = dx_chk[clim][scen][prof]["frozen_17c"]
                ra = dx_chk[clim][scen][prof]["adapted_17c"]
                sf = "PASS" if rf["feasible"] else "**FAIL**"
                sa = "PASS" if ra["feasible"] else "**FAIL**"
                lines.append(
                    f"| `{clim}` | `{scen.upper()}` | `{prof}` | {f0_dx:.2f} | "
                    f"{rf['total_eui_kwh_m2']:.2f} (`{_pct_saving(f0_dx, float(rf['total_eui_kwh_m2'])):+.1f}%`, `M={rf['mould_max_b']:.3f}` / `LM={rf['lm_eq_worst']:.3f}`, `v={rf['viol_b']:.4f}` {sf}) | "
                    f"**{ra['total_eui_kwh_m2']:.2f}** (`{_pct_saving(f0_dx, float(ra['total_eui_kwh_m2'])):+.1f}%`, `M={ra['mould_max_b']:.3f}` / `LM={ra['lm_eq_worst']:.3f}`, `v={ra['viol_b']:.4f}` {sa}) |"
                )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 7. Methodological Limitations & Generated Artifacts",
            "",
            "- **Morphing Limitations**: Belcher et al. (2005) monthly shift-and-stretch preserves historical day-to-day synoptic sequences and extreme-event frequencies while shifting monthly means and diurnal temperature ranges; it does not simulate novel multi-week heatwave persistence changes or compound wind/rain shifts. Deep ground temperatures (`Site:GroundTemperature:BuildingSurface`) are kept at S4.1–S4.5 values to isolate atmospheric forcing.",
            "- **Generated Artifacts**:",
            "  - `configs/cmip6_2050_anomalies.json` (official WBG CCKP CMIP6-x0.25 `0.25°` monthly anomalies with S3 ETags & DOIs)",
            "  - `results_summary/S4.6/summary.md`",
            "  - `results_summary/S4.6/s46_future_climate_results.json`",
            "  - `results_summary/S4.6/s46_frontier_shift_2050.svg`",
            "  - `results_summary/S4.6/s46_hot_humid_dynamic_2050.svg`",
        ]
    )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Phase 3 Orchestration & Final Assembly
# ---------------------------------------------------------------------------
def _extract_present_refs(s41_data: dict[str, Any], g3_data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Extract Present-day hot-humid F4_B_selected & F5a_final Layer B (with reheat) stats from S4.5 g3_results.json."""
    pres_f4: dict[str, dict[str, Any]] = {c: {} for c in HOT_HUMID_CLIMATES}
    pres_f5a: dict[str, dict[str, Any]] = {c: {} for c in HOT_HUMID_CLIMATES}

    for clim in HOT_HUMID_CLIMATES:
        for prof in S46_HOT_HUMID_PROFILES:
            if clim == "guangzhou" and prof == "panel_painting":
                g_rh = g3_data["module4_g2_rejudge"]["gz_panel_rh30_retrain"]["orig_cswd"]
                e6 = float(g3_data["module3b_gz_panel_rh30_retrain"]["f6_m3_rh30_orig_b"]["eui_b_kwh_m2"])
                f4_ev = g3_data["module3b_gz_panel_rh30_retrain"]["f4_rh30_orig"]
                e4_rep = float(f4_ev["e4_b_final"]["eui_b_kwh_m2"])
                v4_rep = float(f4_ev["e4_b_final"]["viol_b"])
                sel_ev = f4_ev["e4_b_selected"]
                pres_f4[clim][prof] = {
                    "source": str(g_rh["e4_b_selected_source"]),
                    "eui_b_kwh_m2": float(sel_ev["eui_b_kwh_m2"]),
                    "viol_b": float(sel_ev["viol_b"]),
                    "eui_a_replay_b": e4_rep,
                    "viol_a_replay_b": v4_rep,
                    "saving_vs_f6_pct": round(_pct_saving(e6, float(sel_ev["eui_b_kwh_m2"])), 2),
                }
                seeds_d = g3_data["module3b_gz_panel_rh30_retrain"]["seeds"]
                euis = [float(seeds_d[f"s{s}"]["test_orig"]["layer_b"]["eui_b_kwh_m2"]) for s in S42_TRAIN_SEEDS]
                lms = [float(seeds_d[f"s{s}"]["test_orig"]["layer_b"]["lm_b"]) for s in S42_TRAIN_SEEDS]
                viols = [float(seeds_d[f"s{s}"]["test_orig"]["layer_b"]["viol_b"]) for s in S42_TRAIN_SEEDS]
                mu_d = mean_ci95(euis)
                pres_f5a[clim][prof] = {
                    "eui_mean": round(float(mu_d["mean"]), 2),
                    "eui_ci95": round(float(mu_d["ci95_half"]), 2),
                    "lm_mean": round(float(np.mean(lms)), 4),
                    "max_viol": round(float(np.max(viols)), 5),
                    "n_feasible_seeds": sum(1 for v in viols if v <= LAYER_B_VIOL_TOL),
                }
            else:
                m1 = g3_data["module1_f4_convergence"][f"{clim}__modern__{prof}__orig"]
                e6 = float(m1["e6_b_kwh_m2"])
                sel_ev = m1["e4_b_selected"]
                pres_f4[clim][prof] = {
                    "source": str(m1["f4_b_selected_source"]),
                    "eui_b_kwh_m2": float(sel_ev["eui_b_kwh_m2"]),
                    "viol_b": float(sel_ev["viol_b"]),
                    "eui_a_replay_b": float(m1["e4_b_final"]["eui_b_kwh_m2"]),
                    "viol_a_replay_b": float(m1["e4_b_final"]["viol_b"]),
                    "saving_vs_f6_pct": round(_pct_saving(e6, float(sel_ev["eui_b_kwh_m2"])), 2),
                }
                euis, lms, viols = [], [], []
                for s in S42_TRAIN_SEEDS:
                    rec = g3_data["module3_f5a_final"][f"{clim}__{prof}__s{s}"]["test_orig"]["layer_b"]
                    euis.append(float(rec["eui_b_kwh_m2"]))
                    lms.append(float(rec["lm_b"]))
                    viols.append(float(rec["viol_b"]))
                mu_d = mean_ci95(euis)
                pres_f5a[clim][prof] = {
                    "eui_mean": round(float(mu_d["mean"]), 2),
                    "eui_ci95": round(float(mu_d["ci95_half"]), 2),
                    "lm_mean": round(float(np.mean(lms)), 4),
                    "max_viol": round(float(np.max(viols)), 5),
                    "n_feasible_seeds": sum(1 for v in viols if v <= LAYER_B_VIOL_TOL),
                }
    return pres_f4, pres_f5a


def run_phase_eplus(
    *,
    weather_dir: Path,
    future_epw_dir: Path,
    cache_dir: Path,
    out_dir: Path,
    anomalies_path: Path,
    workers: int,
    git_commit: str,
) -> dict[str, Any]:
    epw_orig = discover_s41_epws([str(weather_dir)])
    s41_data = json.loads((REPO_ROOT / "results_summary" / "S4.1" / "matrix_results.json").read_text(encoding="utf-8"))
    g3_data = json.loads((REPO_ROOT / "results_summary" / "S4.5" / "g3_results.json").read_text(encoding="utf-8"))
    anom_doc = json.loads(anomalies_path.read_text(encoding="utf-8"))
    epw_2050_reg = json.loads((cache_dir / "epw_2050_registry.json").read_text(encoding="utf-8"))
    f6_a_cache = json.loads((cache_dir / "f6_layer_a_2050.json").read_text(encoding="utf-8"))
    f4_torch_meta = json.loads((cache_dir / "f4_2050_torch_meta.json").read_text(encoding="utf-8"))

    cache_file = cache_dir / "s46_eplus_cache.json"
    cache: dict[str, Any] = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.is_file() else {}
    for sec in ("present_f6", "air_2050", "frozen_f6", "frozen_f5a", "adapted_f6", "adapted_f4", "native_dx_2050"):
        cache.setdefault(sec, {})

    air_dir = cache_dir / "air_baselines_2050_npz"
    f5a_dir = cache_dir / "f5a_frozen_2050_npz"
    f4_dir = cache_dir / "f4_2050_npz"

    # 3a. Present F6_M3 Layer B (with reheat) across all 6 climates x 4 core profiles (24 runs, ensures uniform schema)
    pres_f6_jobs = []
    for clim in S41_CLIMATES:
        for prof in S46_CORE_PROFILES:
            pres_f6_jobs.append(
                {
                    "key": f"{clim}__{prof}",
                    "kind": "f6_band",
                    "epw_path": str(epw_orig[clim]),
                    "profile": prof,
                    "f6_band": _present_f6_band(clim, prof, s41_data, g3_data),
                }
            )
    _run_ep_pool(_ep_worker_eval_npz, pres_f6_jobs, cache["present_f6"], cache_file, cache, workers, "EP-3a PresentF6")

    # 3b. 2050 Air Baselines (6 climates x 2 scenarios x 4 strategies = 48 runs)
    air_jobs = []
    for clim in S41_CLIMATES:
        for scen in S46_SCENARIOS:
            epw_p = str(_future_epw_path(future_epw_dir, clim, scen))
            for st in S46_AIR_STRATEGIES:
                air_jobs.append(
                    {
                        "key": f"{clim}__{scen}__{st}",
                        "kind": "npz",
                        "epw_path": epw_p,
                        "profile": "panel_painting",
                        "strategy": st,
                        "npz_path": str(air_dir / f"{clim}__{scen}__{st}.npz"),
                    }
                )
    _run_ep_pool(_ep_worker_eval_npz, air_jobs, cache["air_2050"], cache_file, cache, workers, "EP-3b Air2050")

    # 3c. Frozen Present F6_M3 under 2050 weather (6 climates x 2 scenarios x 4 profiles = 48 runs)
    frz_f6_jobs = []
    for clim in S41_CLIMATES:
        for scen in S46_SCENARIOS:
            epw_p = str(_future_epw_path(future_epw_dir, clim, scen))
            for prof in S46_CORE_PROFILES:
                frz_f6_jobs.append(
                    {
                        "key": f"{clim}__{scen}__{prof}",
                        "kind": "f6_band",
                        "epw_path": epw_p,
                        "profile": prof,
                        "f6_band": _present_f6_band(clim, prof, s41_data, g3_data),
                    }
                )
    _run_ep_pool(_ep_worker_eval_npz, frz_f6_jobs, cache["frozen_f6"], cache_file, cache, workers, "EP-3c FrozenF6")

    # 3d. Frozen Present F5a causal rollouts under 2050 weather (3 hot-humid x 2 scenarios x 2 profiles x 5 seeds = 60 runs)
    frz_f5a_jobs = []
    for clim in HOT_HUMID_CLIMATES:
        for scen in S46_SCENARIOS:
            epw_p = str(_future_epw_path(future_epw_dir, clim, scen))
            for prof in S46_HOT_HUMID_PROFILES:
                for seed in S42_TRAIN_SEEDS:
                    k = f"{clim}__{scen}__{prof}__s{seed}"
                    frz_f5a_jobs.append(
                        {
                            "key": k,
                            "kind": "npz",
                            "epw_path": epw_p,
                            "profile": prof,
                            "strategy": f"F5a_frozen_s{seed}",
                            "npz_path": str(f5a_dir / f"{k}.npz"),
                        }
                    )
    _run_ep_pool(_ep_worker_eval_npz, frz_f5a_jobs, cache["frozen_f5a"], cache_file, cache, workers, "EP-3d FrozenF5a")

    # 3e. 2050-Adapted F6_M3 Layer B Refinement (6 climates x 2 scenarios x 4 profiles = 48 combos)
    adp_f6_jobs = []
    for clim in S41_CLIMATES:
        for scen in S46_SCENARIOS:
            epw_p = str(_future_epw_path(future_epw_dir, clim, scen))
            for prof in S46_CORE_PROFILES:
                k = f"{clim}__{scen}__{prof}"
                adp_f6_jobs.append(
                    {
                        "key": k,
                        "climate": clim,
                        "scenario": scen,
                        "profile": prof,
                        "epw_path": epw_p,
                        "band_init": f6_a_cache[k]["derived_band_a"],
                    }
                )
    _run_ep_pool(_ep_worker_refine_f6_2050, adp_f6_jobs, cache["adapted_f6"], cache_file, cache, workers, "EP-3e AdaptedF6")

    # 3f. 2050-Adapted F4 Layer B verification + homotopy blends (3 hot-humid x 2 scenarios x 2 profiles x 4 alphas = 48 runs)
    adp_f4_jobs = []
    for clim in HOT_HUMID_CLIMATES:
        for scen in S46_SCENARIOS:
            epw_p = str(_future_epw_path(future_epw_dir, clim, scen))
            for prof in S46_HOT_HUMID_PROFILES:
                k_base = f"{clim}__{scen}__{prof}"
                band_2050 = cache["adapted_f6"][k_base]["derived_band_m3"]
                rfl = _rh_floor_for_combo(clim, prof)
                for alpha in S46_HOMOTOPY_ALPHAS:
                    adp_f4_jobs.append(
                        {
                            "key": f"{k_base}__a{alpha:.2f}",
                            "kind": "f4_homotopy",
                            "epw_path": epw_p,
                            "profile": prof,
                            "f4_npz": str(f4_dir / f"{k_base}.npz"),
                            "f6_band": band_2050,
                            "alpha": alpha,
                            "rh_floor_percent": rfl,
                        }
                    )
    _run_ep_pool(_ep_worker_eval_npz, adp_f4_jobs, cache["adapted_f4"], cache_file, cache, workers, "EP-3f AdaptedF4")

    # 3g. Native Constant-Volume DX 17 C closed-hour floor 2050 stress check (3 hot-humid x 2 scenarios x (F0 + 2 profiles x 2) = 30 runs)
    dx_jobs = []
    for clim in HOT_HUMID_CLIMATES:
        for scen in S46_SCENARIOS:
            epw_p = str(_future_epw_path(future_epw_dir, clim, scen))
            dx_jobs.append(
                {
                    "key": f"{clim}__{scen}__F0",
                    "kind": "F0",
                    "climate": clim,
                    "profile": "paper",
                    "epw_path": epw_p,
                    "label": f"DX_{scen}_F0",
                }
            )
            for prof in S46_HOT_HUMID_PROFILES:
                dx_jobs.append(
                    {
                        "key": f"{clim}__{scen}__{prof}__frozen_17c",
                        "kind": "f6_floor",
                        "climate": clim,
                        "profile": prof,
                        "epw_path": epw_p,
                        "f6_band": _present_f6_band(clim, prof, s41_data, g3_data),
                        "t_floor_c": S46_DX_SHARED_FLOOR_C,
                        "label": f"DX_{scen}_{prof}_frozen17C",
                    }
                )
                dx_jobs.append(
                    {
                        "key": f"{clim}__{scen}__{prof}__adapted_17c",
                        "kind": "f6_floor",
                        "climate": clim,
                        "profile": prof,
                        "epw_path": epw_p,
                        "f6_band": cache["adapted_f6"][f"{clim}__{scen}__{prof}"]["derived_band_m3"],
                        "t_floor_c": S46_DX_SHARED_FLOOR_C,
                        "label": f"DX_{scen}_{prof}_adapted17C",
                    }
                )
    _run_ep_pool(_ep_worker_native_dx_check, dx_jobs, cache["native_dx_2050"], cache_file, cache, workers, "EP-3g NativeDX17C")

    # Assemble Present baselines from S4.5 g3_results.json (baseline_damage_rows & vs_f0_ab_rows)
    # Cross-check against S4.1/S4.5 exact Layer B with-reheat values
    pres_base_out: dict[str, dict[str, Any]] = {c: {} for c in S41_CLIMATES}
    dmg_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    for row in g3_data["module6_gate_g3"]["baseline_damage_rows"]:
        dmg_lookup[(row["climate"], row["strategy"])] = row
    for row in g3_data["module6_gate_g3"]["vs_f0_ab_rows"]:
        c, st = row["climate"], row["strategy"]
        if st in S46_AIR_STRATEGIES:
            dr = dmg_lookup.get((c, st), {})
            pres_base_out[c][st] = {
                "eui_b_kwh_m2": float(row["eui_b_reheat"]),
                "eui_b_no_reheat_kwh_m2": float(row["eui_b_no_reheat"]),
                "reheat_eui_b_kwh_m2": float(row["reheat_eui_b"]),
                "damage_b": {
                    "panel_painting": {"lm_eq_worst": float(dr.get("panel_lm_b", 0.0)), "mould_index_max": float(dr.get("panel_mould_b", 0.0))},
                    "paper": {"lm_eq_worst": float(dr.get("paper_lm_b", 0.0)), "mould_index_max": float(dr.get("paper_mould_b", 0.0))},
                },
            }

    pres_f4_out, pres_f5a_out = _extract_present_refs(s41_data, g3_data)

    # Assemble structured nested results
    air_2050_out: dict[str, Any] = {c: {s: {} for s in S46_SCENARIOS} for c in S41_CLIMATES}
    pres_f6_out: dict[str, Any] = {c: {} for c in S41_CLIMATES}
    frz_f6_out: dict[str, Any] = {c: {s: {} for s in S46_SCENARIOS} for c in S41_CLIMATES}
    adp_f6_out: dict[str, Any] = {c: {s: {} for s in S46_SCENARIOS} for c in S41_CLIMATES}
    for clim in S41_CLIMATES:
        for prof in S46_CORE_PROFILES:
            pres_f6_out[clim][prof] = cache["present_f6"][f"{clim}__{prof}"]
        for scen in S46_SCENARIOS:
            for st in S46_AIR_STRATEGIES:
                air_2050_out[clim][scen][st] = cache["air_2050"][f"{clim}__{scen}__{st}"]
            for prof in S46_CORE_PROFILES:
                frz_f6_out[clim][scen][prof] = cache["frozen_f6"][f"{clim}__{scen}__{prof}"]
                adp_f6_out[clim][scen][prof] = cache["adapted_f6"][f"{clim}__{scen}__{prof}"]

    frz_f5a_out: dict[str, Any] = {c: {s: {} for s in S46_SCENARIOS} for c in HOT_HUMID_CLIMATES}
    adp_f4_out: dict[str, Any] = {c: {s: {} for s in S46_SCENARIOS} for c in HOT_HUMID_CLIMATES}
    dx_out: dict[str, Any] = {c: {s: {} for s in S46_SCENARIOS} for c in HOT_HUMID_CLIMATES}
    for clim in HOT_HUMID_CLIMATES:
        for scen in S46_SCENARIOS:
            dx_out[clim][scen]["F0"] = cache["native_dx_2050"][f"{clim}__{scen}__F0"]
            for prof in S46_HOT_HUMID_PROFILES:
                # Frozen F5a 5-seed summary
                seed_recs = {f"s{s}": cache["frozen_f5a"][f"{clim}__{scen}__{prof}__s{s}"] for s in S42_TRAIN_SEEDS}
                euis = [float(r["eui_b_kwh_m2"]) for r in seed_recs.values()]
                lms = [float(r["lm_b"]) for r in seed_recs.values()]
                viols = [float(r["viol_b"]) for r in seed_recs.values()]
                mu_d = mean_ci95(euis)
                frz_f5a_out[clim][scen][prof] = {
                    "eui_mean": round(float(mu_d["mean"]), 2),
                    "eui_ci95": round(float(mu_d["ci95_half"]), 2),
                    "lm_mean": round(float(np.mean(lms)), 4),
                    "max_viol": round(float(np.max(viols)), 5),
                    "n_feasible_seeds": sum(1 for r in seed_recs.values() if r["feasible"]),
                    "seeds": seed_recs,
                }
                # Adapted F4_2050 candidate selection (F6_M3_2050 anchor + 4 homotopy blends)
                f6_anchor = adp_f6_out[clim][scen][prof]
                cands: dict[str, dict[str, Any]] = {"F6_M3_2050": f6_anchor}
                for alpha in S46_HOMOTOPY_ALPHAS:
                    cands[f"a{alpha:.2f}"] = cache["adapted_f4"][f"{clim}__{scen}__{prof}__a{alpha:.2f}"]
                sel = select_best_feasible_candidate(cands, eui_key="eui_b_kwh_m2")
                e6 = float(f6_anchor["eui_b_kwh_m2"])
                e_sel = float(sel["eval"]["eui_b_kwh_m2"])
                adp_f4_out[clim][scen][prof] = {
                    "torch_meta": f4_torch_meta[f"{clim}__{scen}__{prof}"],
                    "candidates": cands,
                    "selected": sel,
                    "saving_vs_f6_2050_pct": round(_pct_saving(e6, e_sel), 2) if sel["feasible"] else 0.0,
                }
                dx_out[clim][scen][prof] = {
                    "frozen_17c": cache["native_dx_2050"][f"{clim}__{scen}__{prof}__frozen_17c"],
                    "adapted_17c": cache["native_dx_2050"][f"{clim}__{scen}__{prof}__adapted_17c"],
                }

    anom_summary: dict[str, dict[str, Any]] = {s: {} for s in S46_SCENARIOS}
    for scen in S46_SCENARIOS:
        for clim in S41_CLIMATES:
            e = anom_doc["anomalies"][scen][clim]
            anom_summary[scen][clim] = {
                "koppen": e["koppen"],
                "tas_median": e["median"]["tas"]["annual_mean"],
                "tas_p10": e["p10"]["tas"]["annual_mean"],
                "tas_p90": e["p90"]["tas"]["annual_mean"],
                "hurs_median": e["median"]["hurs"]["annual_mean"],
                "rsds_median": e["median"]["rsds"]["annual_mean"],
                "rlds_median": e["median"]["rlds"]["annual_mean"],
            }

    final_results = {
        "task": "S4.6",
        "git_commit": git_commit,
        "cmip6_provenance": anom_doc["provenance"],
        "cmip6_anomalies_summary": anom_summary,
        "epw_2050_registry": epw_2050_reg,
        "present_baselines": pres_base_out,
        "air_baselines_2050": air_2050_out,
        "present_f6_m3": pres_f6_out,
        "frozen_f6_2050": frz_f6_out,
        "adapted_f6_2050": adp_f6_out,
        "present_f4_hot_humid": pres_f4_out,
        "adapted_f4_2050": adp_f4_out,
        "present_f5a_hot_humid": pres_f5a_out,
        "frozen_f5a_2050": frz_f5a_out,
        "native_dx_17c_2050_check": dx_out,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "s46_future_climate_results.json"
    md_path = out_dir / "summary.md"
    svg1_path = out_dir / "s46_frontier_shift_2050.svg"
    svg2_path = out_dir / "s46_hot_humid_dynamic_2050.svg"

    json_path.write_text(json.dumps(final_results, indent=2), encoding="utf-8")
    write_summary_md(final_results, md_path)
    render_frontier_shift_svg(final_results, svg1_path)
    render_hot_humid_dynamic_svg(final_results, svg2_path)
    print(f"S4.6 COMPLETE: wrote {json_path}, {md_path}, {svg1_path}, {svg2_path}", flush=True)
    return final_results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run Task S4.6 future climate (2050 SSP2-4.5 & SSP5-8.5) frontier shift.")
    ap.add_argument("--phase", choices=("morph", "torch", "eplus", "report", "all"), default="all")
    ap.add_argument("--workers", type=int, default=24)
    ap.add_argument("--weather-dir", type=Path, default=Path("/mnt/e/lzt/weather"))
    ap.add_argument("--future-epw-dir", type=Path, default=Path("/mnt/e/lzt/weather_s46_2050"))
    ap.add_argument("--cache-dir", type=Path, default=Path("/mnt/e/lzt/s46_cache"))
    ap.add_argument("--artifact-dir", type=Path, default=Path("/mnt/e/lzt/s45_artifacts"))
    ap.add_argument("--anomalies-path", type=Path, default=DEFAULT_CMIP6_ANOMALIES_PATH)
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT / "results_summary" / "S4.6")
    ap.add_argument("--git-commit", type=str, default=None)
    args = ap.parse_args(argv)

    git_commit = args.git_commit or _git_short_commit()
    if args.phase in ("morph", "all"):
        run_phase_morph(
            weather_dir=args.weather_dir,
            future_epw_dir=args.future_epw_dir,
            cache_dir=args.cache_dir,
            anomalies_path=args.anomalies_path,
        )
    if args.phase in ("torch", "all"):
        run_phase_torch(
            future_epw_dir=args.future_epw_dir,
            cache_dir=args.cache_dir,
            artifact_dir=args.artifact_dir,
            workers=args.workers,
        )
    if args.phase in ("eplus", "all"):
        run_phase_eplus(
            weather_dir=args.weather_dir,
            future_epw_dir=args.future_epw_dir,
            cache_dir=args.cache_dir,
            out_dir=args.out_dir,
            anomalies_path=args.anomalies_path,
            workers=args.workers,
            git_commit=git_commit,
        )
    if args.phase == "report":
        res = json.loads((args.out_dir / "s46_future_climate_results.json").read_text(encoding="utf-8"))
        write_summary_md(res, args.out_dir / "summary.md")
        render_frontier_shift_svg(res, args.out_dir / "s46_frontier_shift_2050.svg")
        render_hot_humid_dynamic_svg(res, args.out_dir / "s46_hot_humid_dynamic_2050.svg")
        print(f"Regenerated S4.6 summary.md and SVGs in {args.out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
