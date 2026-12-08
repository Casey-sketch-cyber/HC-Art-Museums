"""Unit tests for Task S4.2 F5a Differentiable Predictive Control (dpc.py)."""

from __future__ import annotations

import numpy as np
import pytest

from src.museum_v2.controllers import (
    CAUSAL_OBS_DIM,
    F4_COOL_MIN_C,
    RESIDUAL_ACT_DIM,
    ClosedLoopMuseumSimulator,
    build_calibrated_rom_config,
    build_f2_deadband_trajectory,
    evaluate_policy_closed_loop,
    generate_noisy_forecast,
    generate_perturbed_forcing,
    make_s35_tiered_thresholds,
    train_f5a_dpc,
)
from src.museum_v2.controllers.dpc import HAS_TORCH
from src.museum_v2.rom import MuseumROM, museum_operating_schedules


def _synthetic_hot_humid_forcing(n_hours: int = 336) -> dict:
    h = np.arange(n_hours, dtype=np.float64)
    t_out = 26.5 + 4.5 * np.sin(2.0 * np.pi * (h - 8.0) / 24.0) + 1.5 * np.sin(2.0 * np.pi * h / 168.0)
    rh_out = np.clip(78.0 - 12.0 * np.sin(2.0 * np.pi * (h - 8.0) / 24.0), 40.0, 98.0)
    day = np.maximum(0.0, np.sin(2.0 * np.pi * (h - 6.0) / 24.0))
    solar = (320.0 * day)[:, None] * np.array([[1.1, 0.9, 0.5, 0.8, 0.1]])
    sched = museum_operating_schedules(n_hours, start_day_of_week="Tuesday")
    return {
        "t_out_c": t_out,
        "rh_out_percent": rh_out,
        "solar_rad_w_m2": solar,
        "occupancy_frac": sched["occupancy_frac"],
        "lighting_frac": sched["lighting_frac"],
        "equipment_frac": sched["equipment_frac"],
        "t_ground_c": np.full(n_hours, 23.0, dtype=np.float64),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }


def test_closed_loop_simulator_matches_museum_rom_forward_exactly():
    """Naive step-by-step reference check: ClosedLoopMuseumSimulator == MuseumROM.forward() < 1e-10."""
    forc = _synthetic_hot_humid_forcing(240)
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forc["pressure_pa"], near_hard_beta=True))
    f2 = build_f2_deadband_trajectory(rom, forc, "ASHRAE_A1", include_visitor_comfort=True)
    fc = generate_noisy_forecast(forc, seed=11)
    thr = make_s35_tiered_thresholds("panel_painting", "nominal", for_dynamic=True)

    sim = ClosedLoopMuseumSimulator(rom, forc, f2, fc, object_profile="panel_painting", thresholds=thr)
    obs = sim.reset()
    assert obs.shape == (CAUSAL_OBS_DIM,)
    assert np.all(np.isfinite(obs))

    ta_step = np.empty((240, 5), dtype=np.float64)
    rh_step = np.empty((240, 5), dtype=np.float64)
    elec_sum = 0.0
    for t in range(240):
        obs, info = sim.step_setpoints(
            f2.t_heat_sp_c[t], f2.t_cool_sp_c[t], f2.rh_hum_sp_percent[t], f2.rh_dehum_sp_percent[t]
        )
        ta_step[t] = info["t_air_c"]
        rh_step[t] = info["rh_air_percent"]
        elec_sum += info["step_elec_kwh"]

    out_ref = rom.forward(
        t_out_c=forc["t_out_c"],
        rh_out_percent=forc["rh_out_percent"],
        solar_rad_w_m2=forc["solar_rad_w_m2"],
        occupancy_frac=forc["occupancy_frac"],
        lighting_frac=forc["lighting_frac"],
        equipment_frac=forc["equipment_frac"],
        t_ground_c=forc["t_ground_c"],
        t_heat_sp_c=f2.t_heat_sp_c,
        t_cool_sp_c=f2.t_cool_sp_c,
        rh_hum_sp_percent=f2.rh_hum_sp_percent,
        rh_dehum_sp_percent=f2.rh_dehum_sp_percent,
        pressure_pa=forc["pressure_pa"],
    )
    assert np.max(np.abs(ta_step - out_ref["t_air_c"])) < 1e-10
    assert np.max(np.abs(rh_step - out_ref["rh_air_percent"])) < 1e-10
    assert abs(elec_sum - float(np.sum(out_ref["e_total_elec_kwh"]))) < 1e-8


def test_perturbed_forcing_and_noisy_forecast_causality_and_error_growth():
    """Verify train/test forcings differ, forecasts have realistic growing errors, and >24h future never leaks."""
    base = _synthetic_hot_humid_forcing(480)
    pert = generate_perturbed_forcing(base, seed=42)
    assert float(np.std(pert["t_out_c"] - base["t_out_c"])) > 0.8
    assert float(np.std(pert["rh_out_percent"] - base["rh_out_percent"])) > 2.0

    fc = generate_noisy_forecast(base, seed=7)
    rmse_3 = float(np.sqrt(np.mean((fc["t_out_p3h"][:-24] - base["t_out_c"][3:-21]) ** 2)))
    rmse_24 = float(np.sqrt(np.mean((fc["t_out_p24h"][:-24] - base["t_out_c"][24:]) ** 2)))
    assert rmse_3 > 0.3
    assert rmse_24 > rmse_3 * 2.0

    # Strict horizon cutoff check: perturbing weather at t >= 150 must NOT affect forecast at t <= 120
    base_mod = dict(base)
    t_mod = base["t_out_c"].copy()
    t_mod[150:] += 15.0
    base_mod["t_out_c"] = t_mod
    fc_mod = generate_noisy_forecast(base_mod, seed=7)
    assert np.allclose(fc["t_out_p24h"][:120], fc_mod["t_out_p24h"][:120])
    assert np.allclose(fc["t_out_mean24h"][:120], fc_mod["t_out_mean24h"][:120])


@pytest.mark.skipif(not HAS_TORCH, reason="PyTorch not installed in this environment")
def test_f5a_dpc_gradient_flow_and_training_smoke():
    """Verify 2-pass closed-loop DPC trains cleanly, enforces T_cool >= 13.5 C, and updates state feedback weights."""
    import torch

    forc_base = _synthetic_hot_humid_forcing(336)
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forc_base["pressure_pa"], near_hard_beta=True))
    f6_seed = build_f2_deadband_trajectory(rom, forc_base, "ASHRAE_A1", include_visitor_comfort=True)

    train_f = [generate_perturbed_forcing(forc_base, seed=10 + i) for i in range(2)]
    train_fc = [generate_noisy_forecast(f, seed=100 + i) for i, f in enumerate(train_f)]
    val_f = generate_perturbed_forcing(forc_base, seed=99)
    val_fc = generate_noisy_forecast(val_f, seed=199)

    thr = make_s35_tiered_thresholds("panel_painting", "nominal", for_dynamic=True)
    policy, rep = train_f5a_dpc(
        rom,
        train_f,
        train_fc,
        val_f,
        val_fc,
        f6_seed,
        object_profile="panel_painting",
        seed=1001,
        thresholds=thr,
        n_outer=2,
        n_inner=2,
        hidden_dim=32,
    )
    assert rep.n_grad_steps == 4
    assert len(rep.history) == 3

    # Verify policy weights moved from zero initialization (including feedback connections)
    w_out = policy.net[-1].weight.detach()
    assert float(torch.norm(w_out).item()) > 0.0

    # Strict causal closed-loop evaluation on held-out base forcing
    test_fc = generate_noisy_forecast(forc_base, seed=555)
    traj, audit = evaluate_policy_closed_loop(
        policy.act_numpy,
        rom,
        forc_base,
        f6_seed,
        test_fc,
        object_profile="panel_painting",
        thresholds_audit=thr,
        t_cool_min_c=F4_COOL_MIN_C,
    )
    assert traj.t_cool_sp_c.shape == (336, 5)
    assert audit["realized_min_t_cool_sp_c"] >= F4_COOL_MIN_C - 1e-6
    assert np.all(traj.t_heat_sp_c <= traj.t_cool_sp_c + 1e-9)
    assert np.all(traj.rh_hum_sp_percent <= traj.rh_dehum_sp_percent + 1e-9)
