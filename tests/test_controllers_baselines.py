"""Unit tests for Task S3.1 baseline controllers (F0, F1, F2, F3) and Sec 5.5 metrics."""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.museum_v2.controllers import (
    KRAMER_ASHRAE_CLASSES,
    SUPPORTED_ENVELOPES,
    build_calibrated_rom_config,
    build_f0_trajectory,
    build_f2_deadband_trajectory,
    centered_moving_average_circular,
    check_envelope_compliance,
    evaluate_rollout,
    kramer_adaptive_temperature_limits,
    optimize_f1_best_static,
    run_kramer_2017_f3,
)
from src.museum_v2.rom import MuseumROM, museum_operating_schedules


def _synthetic_forcing(n_hours: int = 1440, seed: int = 7) -> dict:
    """Fast 60-day synthetic multi-season forcing covering heating, cooling, hum, and dehum."""
    rng = np.random.default_rng(seed)
    h = np.arange(n_hours, dtype=np.float64)
    t_out = 14.0 + 12.0 * np.sin(2.0 * np.pi * h / n_hours) + 4.0 * np.sin(2.0 * np.pi * h / 24.0) + rng.normal(0, 0.5, n_hours)
    rh_out = np.clip(62.0 + 18.0 * np.cos(2.0 * np.pi * h / n_hours) - 10.0 * np.sin(2.0 * np.pi * h / 24.0), 15.0, 95.0)
    solar = np.zeros((n_hours, 5), dtype=np.float64)
    day = np.maximum(0.0, np.sin(2.0 * np.pi * (h % 24 - 6.0) / 24.0))
    solar[:, 0] = 450.0 * day
    solar[:, 1] = 300.0 * day
    solar[:, 2] = 120.0 * day
    solar[:, 3] = 300.0 * day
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


def test_kramer_atl_equations_and_circular_moving_average():
    """Verify exact numerical match to Kramer et al. (2017) Eqs. (4)-(7)."""
    # Constant 20 C outdoor temperature -> Te,ref = 20 -> T_lo = 18.3 + 3.5 = 21.8, T_hi = 20.7 + 3.5 = 24.2
    t_const = np.full(240, 20.0, dtype=np.float64)
    t_lo, t_hi, t_ref = kramer_adaptive_temperature_limits(t_const)
    assert np.allclose(t_ref, 20.0)
    assert np.allclose(t_lo, 21.8)
    assert np.allclose(t_hi, 24.2)
    assert np.allclose(t_hi - t_lo, 2.4)

    # Verify daily min/max weighting Eq. (6) on a 4-day ramp [10, 14, 18, 22]
    days = [10.0, 14.0, 18.0, 22.0]
    t_ramp = np.concatenate([np.full(24, d) for d in days])
    _, _, t_ref_r = kramer_adaptive_temperature_limits(t_ramp)
    # Day 3 (index 3, hours 72..95): (22 + 0.8*18 + 0.4*14 + 0.2*10) / 2.4 = 44.0 / 2.4 = 18.3333...
    assert float(t_ref_r[72]) == pytest.approx((22.0 + 0.8 * 18.0 + 0.4 * 14.0 + 0.2 * 10.0) / 2.4, rel=1e-10)

    # Centered circular moving average preserves constant and mean of periodic sine
    x = 50.0 + 10.0 * np.sin(2.0 * np.pi * np.arange(720) / 720.0)
    ma = centered_moving_average_circular(x, 180)
    assert ma.shape == x.shape
    assert float(np.mean(ma)) == pytest.approx(50.0, abs=1e-10)


def test_f0_f2_all_five_envelopes_and_compliance():
    """F2 implements all 5 standards (AA, A1, A2, B, Bizot_2023) using indoor reference and meets compliance."""
    forcing = _synthetic_forcing(n_hours=720)
    cfg = build_calibrated_rom_config("modern", near_hard_beta=True)
    rom = MuseumROM(cfg)

    traj_f0 = build_f0_trajectory(n_hours=720)
    ev_f0 = evaluate_rollout(rom, forcing, traj_f0)
    e_f0 = ev_f0["energy"]["total_elec_kwh"]
    assert e_f0 > 0.0
    assert ev_f0["compliance"]["ASHRAE_AA"]["combined_compliance_frac"] >= 0.99
    assert ev_f0["damage"]["panel_painting"]["lm_eq_worst"] > 0.5
    assert ev_f0["damage"]["bronze"]["hours_above_42_worst"] > 0.0

    for env_cls in SUPPORTED_ENVELOPES:
        traj = build_f2_deadband_trajectory(rom, forcing, env_cls, seasonal_window_hours=180)
        if env_cls != "Bizot_2023":
            assert traj.metadata["seasonal_reference"] == "indoor_free_float"
        out = rom.forward(
            t_out_c=forcing["t_out_c"],
            rh_out_percent=forcing["rh_out_percent"],
            solar_rad_w_m2=forcing["solar_rad_w_m2"],
            occupancy_frac=forcing["occupancy_frac"],
            lighting_frac=forcing["lighting_frac"],
            equipment_frac=forcing["equipment_frac"],
            t_ground_c=forcing["t_ground_c"],
            t_heat_sp_c=traj.t_heat_sp_c,
            t_cool_sp_c=traj.t_cool_sp_c,
            rh_hum_sp_percent=traj.rh_hum_sp_percent,
            rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
            pressure_pa=forcing["pressure_pa"],
        )
        ev = evaluate_rollout(rom, forcing, traj, rom_output=out)
        assert ev["energy"]["total_elec_kwh"] < e_f0, f"F2 {env_cls} should save energy vs F0"
        comp = check_envelope_compliance(
            out["t_air_c"],
            out["rh_air_percent"],
            env_cls,
            seasonal_window_hours=180,
        )
        assert comp["combined_compliance_frac"] >= 0.95, f"Low compliance on F2 {env_cls}: {comp}"


@pytest.mark.parametrize("include_comfort", [False, True])
def test_f2_looser_classes_do_not_consume_more_energy_than_aa(include_comfort: bool):
    """PR #17 regression test: on identical climate & tier, E(F2_A1) <= 1.01*E(F2_AA) and E(F2_A2) <= 1.01*E(F2_AA)."""
    forcing = _synthetic_forcing(n_hours=720)
    cfg = build_calibrated_rom_config("modern", near_hard_beta=True)
    rom = MuseumROM(cfg)

    energies: dict[str, float] = {}
    for env_cls in ("ASHRAE_AA", "ASHRAE_A1", "ASHRAE_A2", "ASHRAE_B"):
        traj = build_f2_deadband_trajectory(
            rom,
            forcing,
            env_cls,
            seasonal_window_hours=180,
            include_visitor_comfort=include_comfort,
        )
        ev = evaluate_rollout(rom, forcing, traj)
        energies[env_cls] = ev["energy"]["total_elec_kwh"]
        if include_comfort:
            assert ev["comfort"]["atl_90_open_compliance_frac"] >= 0.90, (
                f"F2 {env_cls}_ATL open-hour ATL comfort too low: {ev['comfort']}"
            )

    assert energies["ASHRAE_A1"] <= 1.01 * energies["ASHRAE_AA"], (
        f"E(F2_A1)={energies['ASHRAE_A1']:.1f} exceeded 1.01*E(F2_AA)={1.01*energies['ASHRAE_AA']:.1f}"
    )
    assert energies["ASHRAE_A2"] <= 1.01 * energies["ASHRAE_AA"], (
        f"E(F2_A2)={energies['ASHRAE_A2']:.1f} exceeded 1.01*E(F2_AA)={1.01*energies['ASHRAE_AA']:.1f}"
    )
    assert energies["ASHRAE_B"] <= 1.01 * energies["ASHRAE_AA"], (
        f"E(F2_B)={energies['ASHRAE_B']:.1f} exceeded 1.01*E(F2_AA)={1.01*energies['ASHRAE_AA']:.1f}"
    )


def test_f1_best_static_grid_refinement_and_atl_comfort():
    """F1 coarse + local-fine grid refinement beats F0, respects <=0.5 C / <=2.5% fine step, and supports ATL comfort."""
    forcing = _synthetic_forcing(n_hours=480)
    cfg = build_calibrated_rom_config("modern", near_hard_beta=True)
    rom = MuseumROM(cfg)

    e_f0 = evaluate_rollout(rom, forcing, build_f0_trajectory(n_hours=480))["energy"]["total_elec_kwh"]

    # 1. No-comfort annual Bizot_2023 with coarse + fine refinement
    traj_f1, rep = optimize_f1_best_static(
        rom,
        forcing,
        envelope_class="Bizot_2023",
        seasonal=False,
        t_step_c=2.0,
        rh_step_percent=5.0,
        t_fine_step_c=0.5,
        rh_fine_step_percent=2.5,
        max_sweeps=1,
        fine_sweeps=1,
        include_visitor_comfort=False,
    )
    ev_f1 = evaluate_rollout(rom, forcing, traj_f1)
    assert rep.t_fine_step_c <= 0.5
    assert rep.rh_fine_step_percent <= 2.5
    assert rep.n_coarse_evaluations >= len(rep.t_grid_c) * len(rep.rh_grid_percent)
    assert rep.n_fine_evaluations > 0
    assert rep.refined_best_elec_kwh <= rep.coarse_best_elec_kwh + 1e-6
    assert ev_f1["energy"]["total_elec_kwh"] < e_f0
    assert ev_f1["compliance"]["Bizot_2023"]["combined_compliance_frac"] >= 0.99

    # 2. ATL comfort-constrained Bizot_2023 achieves high opening-hour comfort and Bizot compliance
    traj_f1_atl, rep_atl = optimize_f1_best_static(
        rom,
        forcing,
        envelope_class="Bizot_2023",
        seasonal=False,
        t_step_c=3.0,
        rh_step_percent=10.0,
        t_fine_step_c=0.5,
        rh_fine_step_percent=2.5,
        max_sweeps=1,
        fine_sweeps=1,
        include_visitor_comfort=True,
    )
    ev_f1_atl = evaluate_rollout(rom, forcing, traj_f1_atl)
    assert rep_atl.include_visitor_comfort is True
    assert traj_f1_atl.name.endswith("_ATL")
    assert ev_f1_atl["energy"]["total_elec_kwh"] < e_f0
    assert ev_f1_atl["comfort"]["atl_90_open_compliance_frac"] >= 0.90
    assert ev_f1_atl["compliance"]["Bizot_2023"]["combined_compliance_frac"] >= 0.99


def test_f3_kramer_2017_seven_steps_all_classes():
    """F3 executes all 7 Kramer (2017) steps cleanly across AA/A1/A2/B and reduces energy vs F0."""
    forcing = _synthetic_forcing(n_hours=720)
    cfg = build_calibrated_rom_config("modern", near_hard_beta=True)
    rom = MuseumROM(cfg)

    e_f0 = evaluate_rollout(rom, forcing, build_f0_trajectory(n_hours=720))["energy"]["total_elec_kwh"]
    for ash_cls in KRAMER_ASHRAE_CLASSES:
        kres = run_kramer_2017_f3(rom, forcing, ashrae_class=ash_cls, seasonal_window_hours=180)
        assert kres.step1_t_comf_lo.shape == (720, 5)
        assert kres.step6_rh_hi.shape == (720, 5)
        assert np.all(kres.step4_t_lo <= kres.step4_t_hi + 1e-9)
        assert np.all(kres.step6_rh_lo <= kres.step6_rh_hi + 1e-9)
        ev = evaluate_rollout(rom, forcing, kres.trajectory, rom_output=kres.rom_output)
        assert ev["energy"]["total_elec_kwh"] < e_f0
        # Opening-hour visitor comfort compliance should be high thanks to Step 4 ATL intersection
        assert ev["comfort"]["atl_90_open_compliance_frac"] >= 0.85
