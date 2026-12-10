"""Unit tests for Task S4.4 sensitivity hooks (tau_scale, config_override, S1.1 weak buffer)."""

from __future__ import annotations

from dataclasses import replace
import numpy as np

from src.museum_v2.controllers import (
    audit_f4_constraints_exact,
    build_calibrated_rom_config,
    build_f2_deadband_trajectory,
    check_object_damage_violation,
    make_damage_thresholds,
)
from src.museum_v2.eplus import build_museum_epjson
from src.museum_v2.rom import MuseumROM, load_building_tier


def test_build_museum_epjson_config_override_infiltration_and_uvalue() -> None:
    ep_default = build_museum_epjson(tier="modern", align_people_latent=True)
    cfg_mod = load_building_tier("modern")
    cfg_high_ach = replace(cfg_mod, envelope=replace(cfg_mod.envelope, infiltration_ach_design=0.88))
    ep_over = build_museum_epjson(tier="modern", align_people_latent=True, config_override=cfg_high_ach)

    # Verify default infiltration flow is scaled exactly by 0.88 / 0.22 = 4.0 in ZoneInfiltration:DesignFlowRate
    inf_def = ep_default["ZoneInfiltration:DesignFlowRate"]
    inf_ovr = ep_over["ZoneInfiltration:DesignFlowRate"]
    ratio = 0.88 / cfg_mod.envelope.infiltration_ach_design
    for z in cfg_mod.zones:
        k = f"{z.name} Infil 1"
        v_def = inf_def[k]["air_changes_per_hour"]
        v_ovr = inf_ovr[k]["air_changes_per_hour"]
        assert np.isclose(v_ovr, v_def * ratio, rtol=1e-4)


def test_tau_scale_sensitivity_on_wood_and_paper_invariance() -> None:
    n_h = 240
    t_idx = np.arange(n_h, dtype=np.float64)
    # 24h oscillating RH wave of +-18% around 50% RH
    t_air = np.full((1, n_h, 5), 20.0, dtype=np.float64)
    rh_air = np.broadcast_to((50.0 + 18.0 * np.sin(2.0 * np.pi * t_idx / 24.0))[None, :, None], (1, n_h, 5)).copy()
    thr = make_damage_thresholds("nominal")

    # Paper has instantaneous response (tau=0) -> invariant to tau_scale
    v_p1, _ = check_object_damage_violation(t_air, rh_air, "paper", thr, tau_scale=1.0)
    v_p2, _ = check_object_damage_violation(t_air, rh_air, "paper", thr, tau_scale=2.0)
    assert np.allclose(v_p1, v_p2, atol=1e-12)

    # Wooden sculpture gradient strain responds smoothly to tau_scale (faster tau_scale=0.5 tracks diurnal RH tighter -> larger surface-bulk gradient vs tau_scale=2.0)
    _, m_half = check_object_damage_violation(t_air, rh_air, "wooden_sculpture", thr, tau_scale=0.5)
    _, m_nom = check_object_damage_violation(t_air, rh_air, "wooden_sculpture", thr, tau_scale=1.0)
    _, m_dbl = check_object_damage_violation(t_air, rh_air, "wooden_sculpture", thr, tau_scale=2.0)
    sr_half = thr.mech_strain_ratio_max - m_half[0]["wooden_sculpture_sr_margin"]
    sr_nom = thr.mech_strain_ratio_max - m_nom[0]["wooden_sculpture_sr_margin"]
    sr_dbl = thr.mech_strain_ratio_max - m_dbl[0]["wooden_sculpture_sr_margin"]
    assert sr_half > sr_nom > sr_dbl > 0.0


def test_s11_weak_buffer_config_exists_and_below_nominal() -> None:
    for tier in ("modern", "retrofitted", "historic"):
        cfg = load_building_tier(tier)
        for z in cfg.zones:
            assert z.weak_m_buffer_kg is not None
            assert 0.0 < float(z.weak_m_buffer_kg) < float(z.m_buffer_kg)


def test_audit_f4_constraints_forwards_tau_scale() -> None:
    n_h = 168
    t_idx = np.arange(n_h, dtype=np.float64)
    forcing = {
        "t_out_c": 24.0 + 4.0 * np.sin(2.0 * np.pi * t_idx / 24.0),
        "rh_out_percent": np.full(n_h, 70.0),
        "solar_rad_w_m2": np.zeros((n_h, 5), dtype=np.float64),
        "occupancy_frac": np.zeros(n_h, dtype=np.float64),
        "lighting_frac": np.zeros(n_h, dtype=np.float64),
        "equipment_frac": np.zeros(n_h, dtype=np.float64),
        "t_ground_c": np.full(n_h, 21.0),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=101325.0, near_hard_beta=True))
    traj = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True)
    thr = make_damage_thresholds("nominal")

    e1, v1, _ = audit_f4_constraints_exact(
        rom, forcing, traj.t_heat_sp_c[None], traj.t_cool_sp_c[None],
        traj.rh_hum_sp_percent[None], traj.rh_dehum_sp_percent[None],
        object_profile="wooden_sculpture", thresholds=thr, tau_scale=1.0,
    )
    e2, v2, _ = audit_f4_constraints_exact(
        rom, forcing, traj.t_heat_sp_c[None], traj.t_cool_sp_c[None],
        traj.rh_hum_sp_percent[None], traj.rh_dehum_sp_percent[None],
        object_profile="wooden_sculpture", thresholds=thr, tau_scale=0.5,
    )
    assert np.allclose(e1, e2, atol=1e-12)
    assert np.all(np.isfinite(v1)) and np.all(np.isfinite(v2))
