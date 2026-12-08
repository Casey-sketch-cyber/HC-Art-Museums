"""Unit tests for Task S3.3 F4 perfect-foresight Augmented Lagrangian controller."""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.museum_v2.controllers import (
    F4_COOL_MIN_C,
    F4_VIOLATION_TOL,
    audit_f4_constraints_exact,
    build_calibrated_rom_config,
    build_f2_deadband_trajectory,
    evaluate_rollout,
    make_damage_thresholds,
    make_random_perturbation_trajectory,
    make_s35_tiered_thresholds,
    optimize_f4_multistart,
    optimize_f6_object_band,
    project_setpoints_np,
)
from src.museum_v2.controllers.foresight import HAS_TORCH
from src.museum_v2.rom import MuseumROM, museum_operating_schedules


def _synthetic_forcing(n_hours: int = 360, seed: int = 23) -> dict:
    """Fast 15-day multi-regime forcing for F4 gradient & constraint verification."""
    rng = np.random.default_rng(seed)
    h = np.arange(n_hours, dtype=np.float64)
    t_out = (
        18.0
        + 9.0 * np.sin(2.0 * np.pi * h / n_hours)
        + 4.0 * np.sin(2.0 * np.pi * h / 24.0)
        + rng.normal(0.0, 0.3, n_hours)
    )
    rh_out = np.clip(
        60.0 + 22.0 * np.cos(2.0 * np.pi * h / n_hours) - 10.0 * np.sin(2.0 * np.pi * h / 24.0),
        15.0,
        95.0,
    )
    solar = np.zeros((n_hours, 5), dtype=np.float64)
    day = np.maximum(0.0, np.sin(2.0 * np.pi * (h % 24 - 6.0) / 24.0))
    solar[:, 0] = 420.0 * day
    solar[:, 1] = 280.0 * day
    solar[:, 2] = 110.0 * day
    solar[:, 3] = 280.0 * day
    scheds = museum_operating_schedules(n_hours, start_day_of_week="Tuesday")
    return {
        "city": "SyntheticCity",
        "t_out_c": t_out,
        "rh_out_percent": rh_out,
        "solar_rad_w_m2": solar,
        "occupancy_frac": scheds["occupancy_frac"],
        "lighting_frac": scheds["lighting_frac"],
        "equipment_frac": scheds["equipment_frac"],
        "t_ground_c": np.full(n_hours, 20.0, dtype=np.float64),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }


def test_projection_and_random_perturbation_preserve_bounds_and_atl():
    """Projection & multi-scale random perturbation strictly respect outer bounds, ordering, and ATL."""
    forcing = _synthetic_forcing(n_hours=240)
    cfg = build_calibrated_rom_config("modern", near_hard_beta=True)
    rom = MuseumROM(cfg)
    f2 = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", seasonal_window_hours=120, include_visitor_comfort=True)

    p1 = make_random_perturbation_trajectory(f2, forcing, seed=101, name="rand_101", include_visitor_comfort=True)
    p2 = make_random_perturbation_trajectory(f2, forcing, seed=102, name="rand_102", include_visitor_comfort=True)

    assert not np.allclose(p1.t_cool_sp_c, p2.t_cool_sp_c)
    assert np.all(p1.t_heat_sp_c >= 10.0 - 1e-9) and np.all(p1.t_cool_sp_c <= 30.0 + 1e-9)
    assert np.all(p1.t_heat_sp_c <= p1.t_cool_sp_c + 1e-9)
    assert np.all(p1.rh_hum_sp_percent >= 15.0 - 1e-9) and np.all(p1.rh_dehum_sp_percent <= 75.0 + 1e-9)
    assert np.all(p1.rh_hum_sp_percent <= p1.rh_dehum_sp_percent + 1e-9)

    ev = evaluate_rollout(rom, forcing, p1)
    assert ev["comfort"]["atl_90_open_compliance_frac"] >= 0.99

    # Verify projection fixes inverted & out-of-box arrays
    th, tc, rh, rd = project_setpoints_np(
        np.full((24, 5), 35.0),
        np.full((24, 5), 5.0),
        np.full((24, 5), 90.0),
        np.full((24, 5), 5.0),
        include_visitor_comfort=False,
    )
    assert np.all(th <= tc + 1e-9) and np.all(rh <= rd + 1e-9)
    assert np.all((th >= 10.0) & (tc >= F4_COOL_MIN_C - 1e-9) & (tc <= 30.0) & (rh >= 15.0) & (rd <= 75.0))

    # Verify S3.5 tiered Layer A thresholds (PR #21)
    t_fast = make_s35_tiered_thresholds("wooden_sculpture")
    t_mix = make_s35_tiered_thresholds("mixed_organic")
    t_slow = make_s35_tiered_thresholds("panel_painting")
    assert t_fast.mech_strain_ratio_max == pytest.approx(0.60)
    assert t_mix.mech_strain_ratio_max == pytest.approx(0.60)
    assert t_slow.mech_strain_ratio_max == pytest.approx(0.75)
    assert t_fast.lm_min == pytest.approx(0.76)


def test_exact_constraint_audit_detects_violation_and_accepts_f6():
    """Exact F4 constraint auditor accepts feasible F6 and detects violated trajectories."""
    forcing = _synthetic_forcing(n_hours=240)
    cfg = build_calibrated_rom_config("modern", near_hard_beta=True)
    rom = MuseumROM(cfg)
    thr = make_damage_thresholds("nominal")

    traj_f6, rep_f6 = optimize_f6_object_band(
        rom,
        forcing,
        object_profile="wooden_sculpture",
        seasonal=False,
        include_visitor_comfort=True,
        t_coarse_step_c=4.0,
        rh_coarse_step_percent=10.0,
        t_fine_step_c=2.0,
        rh_fine_step_percent=5.0,
    )
    assert rep_f6.feasible

    elecs, viols, bds = audit_f4_constraints_exact(
        rom,
        forcing,
        traj_f6.t_heat_sp_c[None],
        traj_f6.t_cool_sp_c[None],
        traj_f6.rh_hum_sp_percent[None],
        traj_f6.rh_dehum_sp_percent[None],
        object_profile="wooden_sculpture",
        thresholds=thr,
        include_visitor_comfort=True,
    )
    assert float(elecs[0]) > 0.0
    assert float(viols[0]) <= F4_VIOLATION_TOL
    assert bds[0]["total_violation"] <= F4_VIOLATION_TOL

    # Deliberately out-of-bounds temperature (33 C) triggers air_outer & comfort violation
    _, viols_bad, bds_bad = audit_f4_constraints_exact(
        rom,
        forcing,
        np.full((1, 240, 5), 33.0),
        np.full((1, 240, 5), 33.0),
        np.full((1, 240, 5), 50.0),
        np.full((1, 240, 5), 50.0),
        object_profile="wooden_sculpture",
        thresholds=thr,
        include_visitor_comfort=True,
    )
    assert float(viols_bad[0]) > 0.0
    assert bds_bad[0]["air_outer_violation"] > 0.0


@pytest.mark.skipif(not HAS_TORCH, reason="PyTorch required for F4 gradient-based AL optimization")
def test_f4_multistart_improves_over_f2_never_worse_than_f6_and_zero_violation():
    """F4 multi-start AL (F2 + F6 + 3 random) achieves zero violation and never worsens feasible starts."""
    forcing = _synthetic_forcing(n_hours=240)
    cfg = build_calibrated_rom_config("modern", near_hard_beta=True)
    rom = MuseumROM(cfg)

    f2 = build_f2_deadband_trajectory(
        rom, forcing, "ASHRAE_A1", seasonal_window_hours=120, include_visitor_comfort=True
    )
    f6, rep_f6 = optimize_f6_object_band(
        rom,
        forcing,
        object_profile="wooden_sculpture",
        seasonal=False,
        include_visitor_comfort=True,
        t_coarse_step_c=4.0,
        rh_coarse_step_percent=10.0,
        t_fine_step_c=2.0,
        rh_fine_step_percent=5.0,
    )
    assert rep_f6.feasible

    starts = [
        ("init_f2", None, f2),
        ("init_f6", None, f6),
        ("init_rand_0", 101, make_random_perturbation_trajectory(f6, forcing, seed=101, name="r0")),
        ("init_rand_1", 102, make_random_perturbation_trajectory(f2, forcing, seed=102, name="r1")),
        ("init_rand_2", 103, make_random_perturbation_trajectory(f6, forcing, seed=103, name="r2", t_amp_c=3.0)),
    ]

    report = optimize_f4_multistart(
        rom,
        forcing,
        starts,
        object_profile="wooden_sculpture",
        include_visitor_comfort=True,
        n_outer_stage1=3,
        n_inner_stage1=8,
        n_outer_stage2=1,
        n_inner_stage2=6,
    )
    assert report.best_feasible is True
    assert report.best_violation <= F4_VIOLATION_TOL
    assert len(report.starts) == 5

    # Every start that began feasible must finish feasible and <= its initial electricity
    by_name = {s.start_name: s for s in report.starts}
    for s in report.starts:
        if s.init_feasible:
            assert s.final_feasible is True
            assert s.final_violation <= F4_VIOLATION_TOL
            assert s.final_elec_kwh <= s.init_elec_kwh + 1e-6

    # F4 initialized from F2 must strictly reduce electricity vs F2
    assert by_name["init_f2"].final_elec_kwh < by_name["init_f2"].init_elec_kwh
    # Overall best must be <= both F2 and F6 initial electricity, respect T_cool >= 13.5 C, and record convergence
    assert report.best_elec_kwh <= by_name["init_f2"].init_elec_kwh + 1e-6
    assert report.best_elec_kwh <= by_name["init_f6"].init_elec_kwh + 1e-6
    assert np.all(report.best_trajectory.t_cool_sp_c >= F4_COOL_MIN_C - 1e-9)
    assert len(report.convergence_history) >= 2
    assert report.convergence_history[0]["outer_iter"] == 0
    assert set(report.gaps_to_best_kwh.keys()) == {"init_f2", "init_f6", "init_rand_0", "init_rand_1", "init_rand_2"}
