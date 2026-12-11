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
from src.museum_v2.eplus import build_museum_epjson, compute_construction_u_value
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

    # Default modern wall/roof unchanged when only ACH is overridden
    assert ep_over["Construction"]["WALL-1"] == ep_default["Construction"]["WALL-1"]
    assert ep_over["Construction"]["ROOF-1"] == ep_default["Construction"]["ROOF-1"]

    # Verify U-value overrides on tier='modern' actually update WALL-1, ROOF-1, and glazing
    # while preserving modern structural thermal-mass layers (WD01/PW03/GP01 and RG01/BR01/WD01).
    u_wall_def = compute_construction_u_value(ep_default, "WALL-1")
    u_roof_def = compute_construction_u_value(ep_default, "ROOF-1")
    assert np.isclose(u_wall_def, cfg_mod.envelope.u_wall_w_m2_k, rtol=0.01)
    assert np.isclose(u_roof_def, cfg_mod.envelope.u_roof_w_m2_k, rtol=0.01)

    for target_tier in ("retrofitted", "historic"):
        t_cfg = load_building_tier(target_tier)
        cfg_u = replace(
            cfg_mod,
            envelope=replace(
                cfg_mod.envelope,
                u_wall_w_m2_k=t_cfg.envelope.u_wall_w_m2_k,
                u_roof_w_m2_k=t_cfg.envelope.u_roof_w_m2_k,
                u_window_w_m2_k=t_cfg.envelope.u_window_w_m2_k,
                window_shgc=t_cfg.envelope.window_shgc,
            ),
        )
        ep_u = build_museum_epjson(tier="modern", align_people_latent=True, config_override=cfg_u)
        assert ep_u["Construction"]["WALL-1"] != ep_default["Construction"]["WALL-1"]
        assert ep_u["Construction"]["ROOF-1"] != ep_default["Construction"]["ROOF-1"]
        u_wall_ovr = compute_construction_u_value(ep_u, "WALL-1")
        u_roof_ovr = compute_construction_u_value(ep_u, "ROOF-1")
        assert np.isclose(u_wall_ovr, t_cfg.envelope.u_wall_w_m2_k, rtol=0.01)
        assert np.isclose(u_roof_ovr, t_cfg.envelope.u_roof_w_m2_k, rtol=0.01)
        assert ep_u["WindowMaterial:SimpleGlazingSystem"]["MUSEUM-GLZ-MODERN"]["u_factor"] == t_cfg.envelope.u_window_w_m2_k
        assert ep_u["WindowMaterial:SimpleGlazingSystem"]["MUSEUM-GLZ-MODERN"]["solar_heat_gain_coefficient"] == t_cfg.envelope.window_shgc
        # Structural framing/sheathing layers remain identical (modern thermal mass preserved)
        assert ep_u["Construction"]["WALL-1"]["outside_layer"] == "WD01"
        assert ep_u["Construction"]["WALL-1"]["layer_2"] == "PW03"
        assert ep_u["Construction"]["WALL-1"]["layer_4"] == "GP01"
        assert ep_u["Construction"]["ROOF-1"]["outside_layer"] == "RG01"
        assert ep_u["Construction"]["ROOF-1"]["layer_2"] == "BR01"
        assert ep_u["Construction"]["ROOF-1"]["layer_4"] == "WD01"
        # Infiltration remains at modern 0.22 ACH
        assert np.isclose(
            ep_u["ZoneInfiltration:DesignFlowRate"]["SPACE1-1 Infil 1"]["air_changes_per_hour"],
            cfg_mod.envelope.infiltration_ach_design,
            rtol=1e-4,
        )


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
    n_h = 240
    t_idx = np.arange(n_h, dtype=np.float64)
    forcing = {
        "t_out_c": 22.0 + 4.0 * np.sin(2.0 * np.pi * t_idx / 24.0),
        "rh_out_percent": 50.0 + 25.0 * np.sin(2.0 * np.pi * t_idx / 24.0),
        "solar_rad_w_m2": np.zeros((n_h, 5), dtype=np.float64),
        "occupancy_frac": np.zeros(n_h, dtype=np.float64),
        "lighting_frac": np.zeros(n_h, dtype=np.float64),
        "equipment_frac": np.zeros(n_h, dtype=np.float64),
        "t_ground_c": np.full(n_h, 21.0),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=101325.0, near_hard_beta=True))
    # Force an active diurnal RH oscillation inside the zone so wooden_sculpture surface-bulk
    # gradient strain responds directly to tau_scale (0.5x tracks faster -> larger gradient strain).
    rh_wave = 50.0 + 18.0 * np.sin(2.0 * np.pi * t_idx / 24.0)
    t_h = np.full((1, n_h, 5), 20.0, dtype=np.float64)
    t_c = np.full((1, n_h, 5), 22.0, dtype=np.float64)
    rh_h = np.broadcast_to(rh_wave[None, :, None], (1, n_h, 5)).copy()
    rh_d = rh_h.copy()
    thr = replace(make_damage_thresholds("nominal"), mech_strain_ratio_max=0.10)

    e1, v1, b1 = audit_f4_constraints_exact(
        rom, forcing, t_h, t_c, rh_h, rh_d,
        object_profile="wooden_sculpture", thresholds=thr, include_visitor_comfort=False, tau_scale=1.0,
    )
    e2, v2, b2 = audit_f4_constraints_exact(
        rom, forcing, t_h, t_c, rh_h, rh_d,
        object_profile="wooden_sculpture", thresholds=thr, include_visitor_comfort=False, tau_scale=0.5,
    )
    assert np.allclose(e1, e2, atol=1e-12)
    assert np.all(np.isfinite(v1)) and np.all(np.isfinite(v2))
    # Faster surface response (tau_scale=0.5) produces strictly larger gradient strain violation
    assert b2[0]["damage_violation"] > b1[0]["damage_violation"] > 0.0
