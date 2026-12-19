"""Unit tests for Task S4.5 (Gate G3, F6 RH-floor clamping, F5a early-stopping selectors, F4 M3 tightening)."""

from __future__ import annotations

import numpy as np
import pytest

from scripts.v2.run_g3_verify import (
    compute_layer_a_matched_ideal_eui,
    tighten_hourly_trajectory_step,
)
from src.museum_v2.controllers import (
    F4_COOL_MIN_C,
    SetpointTrajectory,
    build_calibrated_rom_config,
    build_f2_deadband_trajectory,
    generate_noisy_forecast,
    generate_perturbed_forcing,
    make_damage_thresholds,
    make_s35_tiered_thresholds,
    optimize_f4_multistart,
    optimize_f6_object_band,
    train_f5a_dpc,
)
from src.museum_v2.controllers.best_static import SEASON_NAMES
from src.museum_v2.controllers.dpc import HAS_TORCH, _f5a_checkpoint_rank_key
from src.museum_v2.rom import MuseumROM, load_building_tier


def _synthetic_forcing(n_hours: int = 336) -> dict[str, object]:
    t_idx = np.arange(n_hours, dtype=np.float64)
    return {
        "t_out_c": 22.0 + 5.0 * np.sin(2.0 * np.pi * t_idx / 24.0) - 4.0 * np.cos(2.0 * np.pi * t_idx / max(n_hours, 24)),
        "rh_out_percent": np.clip(65.0 - 20.0 * np.sin(2.0 * np.pi * t_idx / 24.0), 15.0, 95.0),
        "solar_rad_w_m2": np.maximum(0.0, 300.0 * np.sin(2.0 * np.pi * (t_idx - 6.0) / 24.0))[:, None]
        * np.ones((1, 5), dtype=np.float64),
        "occupancy_frac": ((t_idx % 24 >= 9) & (t_idx % 24 < 17)).astype(np.float64),
        "lighting_frac": ((t_idx % 24 >= 8) & (t_idx % 24 < 18)).astype(np.float64),
        "equipment_frac": np.full(n_hours, 0.3, dtype=np.float64),
        "t_ground_c": np.full(n_hours, 20.0, dtype=np.float64),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }


def test_object_band_enforces_custom_rh_outer_min_and_preserves_default() -> None:
    forcing = _synthetic_forcing(240)
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=101325.0, near_hard_beta=True))

    for rh_floor in (30.0, 35.0):
        traj, rep = optimize_f6_object_band(
            rom,
            forcing,
            object_profile="panel_painting",
            seasonal=True,
            include_visitor_comfort=True,
            rh_outer_min_percent=rh_floor,
            t_coarse_step_c=4.0,
            rh_coarse_step_percent=10.0,
            t_fine_step_c=2.0,
            rh_fine_step_percent=5.0,
        )
        assert float(np.min(traj.rh_hum_sp_percent)) >= rh_floor - 1e-9
        for sn in SEASON_NAMES:
            assert float(rep.derived_band[sn]["rh_lo_percent"]) >= rh_floor - 1e-9
            assert float(rep.derived_band[sn]["rh_lo_percent"]) <= float(rep.derived_band[sn]["rh_hi_percent"]) + 1e-9

    # Default outer bound (15%) remains unchanged and permits lower rh_lo
    traj_def, rep_def = optimize_f6_object_band(
        rom,
        forcing,
        object_profile="panel_painting",
        seasonal=False,
        include_visitor_comfort=True,
        t_coarse_step_c=4.0,
        rh_coarse_step_percent=10.0,
        t_fine_step_c=2.0,
        rh_fine_step_percent=5.0,
    )
    assert rep_def.outer_bounds["rh_outer_min_percent"] == 15.0
    assert float(np.min(traj_def.rh_hum_sp_percent)) >= 15.0 - 1e-9


def test_f5a_checkpoint_rank_key_strict_vs_relaxed_and_twotier() -> None:
    # Simulate Guangzhou seed 1005 pattern: iter 0 (F6) has high EUI=81.0, v_train=0, v_nom=0;
    # iter 4 (trained) has low EUI=71.3, v_train=0.0133 (small S3.5 slack), v_nom=0.0;
    # iter 9 (cleanly converged) has EUI=72.0, v_train=0.0004 (within 1e-3), v_nom=0.0.

    # 1. Strict legacy (tol=1e-6, no fallback): iter 0 beats iter 4 (reproducing F6 fallback)
    k0_strict = _f5a_checkpoint_rank_key(0, 81.0, 0.0, val_violation_tol=1e-6)
    k4_strict = _f5a_checkpoint_rank_key(4, 71.3, 0.0133, val_violation_tol=1e-6)
    assert k0_strict < k4_strict

    # 2. Relaxed tol=1e-3 (no fallback): iter 9 (v=4e-4 <= 1e-3) beats iter 0; iter 4 (0.0133) does not
    k0_rel = _f5a_checkpoint_rank_key(0, 81.0, 0.0, val_violation_tol=1e-3)
    k4_rel = _f5a_checkpoint_rank_key(4, 71.3, 0.0133, val_violation_tol=1e-3)
    k9_rel = _f5a_checkpoint_rank_key(9, 72.0, 4e-4, val_violation_tol=1e-3)
    assert k9_rel < k0_rel < k4_rel

    # 3. Two-tier Layer-B-consistent (tol=1e-3, fallback=v_nom):
    #   (a) Margin-safe trained iter 9 beats under-trained iter 1 with lower EUI (70.2) & v_train=0.018
    k1_2t = _f5a_checkpoint_rank_key(1, 70.2, 0.018, val_violation_tol=1e-3, val_viol_fallback=0.0)
    k9_2t = _f5a_checkpoint_rank_key(9, 72.0, 4e-4, val_violation_tol=1e-3, val_viol_fallback=0.0)
    assert k9_2t < k1_2t

    #   (b) When NO trained iter meets v_train <= 1e-3, nominal-feasible iter 4 beats trivial iter 0 (F6)
    k0_2t = _f5a_checkpoint_rank_key(0, 81.0, 0.0, val_violation_tol=1e-3, val_viol_fallback=0.0)
    k4_2t = _f5a_checkpoint_rank_key(4, 71.3, 0.0133, val_violation_tol=1e-3, val_viol_fallback=0.0)
    assert k4_2t < k0_2t

    #   (c) When trained iter violates nominal threshold (v_nom=0.05 > 1e-3), trivial iter 0 (F6) still wins safely
    k_unsafe_2t = _f5a_checkpoint_rank_key(4, 65.0, 0.08, val_violation_tol=1e-3, val_viol_fallback=0.05)
    assert k0_2t < k_unsafe_2t


def test_tighten_hourly_trajectory_step_addresses_dry_strain_and_preserves_bounds() -> None:
    n_h = 336
    forcing = _synthetic_forcing(n_h)
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=101325.0, near_hard_beta=True))
    traj = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_B", include_visitor_comfort=True)
    # Widen RH band down to 15% and create a synthetic dry-side shock around hour 180
    traj = SetpointTrajectory(
        name="test_dry",
        strategy="F4",
        envelope_class="object_wooden_sculpture",
        t_heat_sp_c=traj.t_heat_sp_c.copy(),
        t_cool_sp_c=np.maximum(F4_COOL_MIN_C, traj.t_cool_sp_c.copy()),
        rh_hum_sp_percent=np.full((n_h, 5), 15.0, dtype=np.float64),
        rh_dehum_sp_percent=np.full((n_h, 5), 65.0, dtype=np.float64),
        metadata={},
    )
    t_air_b = np.full((n_h, 5), 21.0, dtype=np.float64)
    rh_air_b = np.full((n_h, 5), 52.0, dtype=np.float64)
    rh_air_b[170:190, 0] = 24.0  # sharp dry shock -> large negative signed_sr
    ev_b = {
        "damage_b": {
            "wooden_sculpture": {"mech_max_strain_ratio_worst": 1.15, "lm_eq_worst": 0.90, "mould_index_max": 0.0},
            "panel_painting": {"mech_max_strain_ratio_worst": 0.40, "lm_eq_worst": 0.90, "mould_index_max": 0.0},
            "wooden_furniture": {"mech_max_strain_ratio_worst": 0.30, "lm_eq_worst": 0.90, "mould_index_max": 0.0},
            "paper": {"lm_eq_worst": 0.90, "mould_index_max": 0.0},
        }
    }

    new_traj, changed, desc = tighten_hourly_trajectory_step(
        traj,
        t_air_b=t_air_b,
        rh_air_b=rh_air_b,
        ev_b=ev_b,
        forcing=forcing,
        profile="wooden_sculpture",
    )
    assert changed is True
    assert "mech_wooden_sculpture" in desc
    # Humidification floor raised above realized dip (24%) in the pre-peak shock window
    assert float(np.mean(new_traj.rh_hum_sp_percent[170:185, 0])) > 26.0
    # Strictly preserves setpoint ordering and cooling floor
    assert float(np.min(new_traj.t_cool_sp_c)) >= F4_COOL_MIN_C - 1e-9
    assert np.all(new_traj.t_heat_sp_c <= new_traj.t_cool_sp_c + 1e-9)
    assert np.all(new_traj.rh_hum_sp_percent <= new_traj.rh_dehum_sp_percent + 1e-9)


def test_compute_layer_a_matched_ideal_eui_excludes_reheat() -> None:
    cfg = load_building_tier("modern")
    area = float(sum(z.floor_area_m2 for z in cfg.zones))
    ev_a = {
        "energy": {
            "eui_kwh_m2": 180.0,
            "e_reheat_elec_kwh": 20000.0,
            "net_sens_heat_kwh": 1000.0,
            "net_sens_cool_kwh": 90000.0,
            "net_hum_kwh": 500.0,
            "net_dehum_latent_kwh": 80000.0,
        }
    }
    out = compute_layer_a_matched_ideal_eui(ev_a, cfg.hvac, area)
    expected_elec = (
        1000.0 / cfg.hvac.eta_heating
        + (90000.0 + 80000.0) / cfg.hvac.cop_cooling
        + 500.0 / cfg.hvac.eta_humidification
        + cfg.hvac.fan_w_per_w_sensible * (1000.0 + 90000.0 + 500.0 + 80000.0)
    )
    assert out["eui_a_with_reheat_kwh_m2"] == pytest.approx(180.0)
    assert out["eui_a_ideal_no_reheat_kwh_m2"] == pytest.approx(expected_elec / area, rel=1e-9)
    assert out["reheat_eui_a_kwh_m2"] == pytest.approx(20000.0 / area, rel=1e-9)


@pytest.mark.skipif(not HAS_TORCH, reason="PyTorch required for F4/F5a optimization tests")
def test_foresight_continuation_lr_decay_and_f5a_alt_selectors() -> None:
    forcing = _synthetic_forcing(168)
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=101325.0, near_hard_beta=True))
    traj_f2 = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True)
    thr_s35 = make_s35_tiered_thresholds("panel_painting", "nominal", for_dynamic=True)
    thr_nom = make_damage_thresholds("nominal")

    # Test F4 Stage-2-only continuation with lr_decay & lr_min_factor
    rep_f4 = optimize_f4_multistart(
        rom,
        forcing,
        [("warm", None, traj_f2)],
        object_profile="panel_painting",
        thresholds=thr_s35,
        n_outer_stage1=0,
        n_inner_stage1=0,
        n_outer_stage2=2,
        n_inner_stage2=3,
        lr_decay=0.93,
        lr_min_factor=0.15,
    )
    assert rep_f4.starts[0].n_grad_steps == 6
    assert np.isfinite(rep_f4.best_eui_kwh_m2)

    # Test F5a training with ablate_day_of_year=True, two-tier selector, and alt_checkpoints tracking
    tr_f = [generate_perturbed_forcing(forcing, seed=11)]
    tr_fc = [generate_noisy_forecast(tr_f[0], seed=21)]
    va_f = generate_perturbed_forcing(forcing, seed=31)
    va_fc = generate_noisy_forecast(va_f, seed=41)
    _, rep_f5 = train_f5a_dpc(
        rom,
        tr_f,
        tr_fc,
        va_f,
        va_fc,
        traj_f2,
        object_profile="panel_painting",
        seed=1001,
        thresholds=thr_s35,
        hidden_dim=16,
        n_outer=2,
        n_inner=2,
        ablate_day_of_year=True,
        val_violation_tol=1e-3,
        val_fallback_thresholds=thr_nom,
        track_alt_selectors=True,
    )
    assert rep_f5.selector_mode == "two_tier_b_consistent"
    assert rep_f5.alt_checkpoints is not None
    assert set(rep_f5.alt_checkpoints.keys()) == {"strict_1e6_s35", "relaxed_1e3_s35", "relaxed_1e3_b_consistent"}
    for trk in rep_f5.alt_checkpoints.values():
        assert isinstance(trk["state_dict"], dict) and len(trk["state_dict"]) > 0
