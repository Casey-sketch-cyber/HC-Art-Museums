"""Unit tests for Layer B coil-dewpoint dehumidification + reheat post-processing (PR #27)."""

from __future__ import annotations

import numpy as np

from src.museum_v2.controllers import build_calibrated_rom_config
from src.museum_v2.eplus import (
    CONTROLLED_ZONES,
    EnergyPlusResult,
    compute_coil_reheat_from_arrays,
    compute_eplus_reheat_electricity,
)
from src.museum_v2.psychro import (
    dew_point_from_w,
    humidity_ratio_from_temp_rh,
    latent_heat_vaporization_j_per_kg,
)
from src.museum_v2.rom import MuseumROM, load_building_tier


def test_reheat_postprocess_matches_hand_calculation_single_hour() -> None:
    """Verify exact agreement (< 1%) against a hand-calculated single-hour cool-humid reheat case."""
    cfg = load_building_tier("modern")
    rom = MuseumROM(cfg)
    hv = cfg.hvac
    cp = float(cfg.constants.cp_air_j_kg_k)
    p_pa = 101325.0
    area = float(sum(z.floor_area_m2 for z in cfg.zones))

    # Cool-humid hour: T_air = 21 C, RH_air = 50% (at rh_dehum_sp = 50%), mild sensible cooling,
    # strong latent dehumidification load, zero heating/humidification, T_out = 21 C, RH_out = 90%.
    t_air = np.full((1, 5), 21.0)
    rh_air = np.full((1, 5), 50.0)
    w_air = humidity_ratio_from_temp_rh(t_air, rh_air, pressure_pa=p_pa)
    e_sh = np.zeros((1, 5))
    e_sc = np.array([[0.60, 0.30, 0.55, 0.30, 0.90]])  # kWh_th (= kW for dt=1h)
    e_zsc = e_sc.copy()  # T_out == T_air -> q_oa_sens = 0
    e_hu = np.zeros((1, 5))
    e_de = np.array([[1.80, 0.85, 1.75, 0.85, 2.60]])  # kWh_th
    m_oa = np.array([[0.030, 0.014, 0.030, 0.014, 0.055]])
    m_inf = np.array([[0.018, 0.008, 0.018, 0.008, 0.033]])
    t_out = np.array([21.0])
    rh_out = np.array([90.0])
    rh_dsp = np.full((1, 5), 50.0)

    res = compute_coil_reheat_from_arrays(
        t_air_c=t_air,
        rh_air_percent=rh_air,
        w_air_kg_kg=w_air,
        e_sens_heat_kwh=e_sh,
        e_sens_cool_kwh=e_sc,
        e_zone_sens_cool_kwh=e_zsc,
        e_hum_kwh=e_hu,
        e_dehum_kwh=e_de,
        m_oa_kg_s=m_oa,
        m_infil_kg_s=m_inf,
        t_out_c=t_out,
        rh_out_percent=rh_out,
        rom_config=cfg,
        pressure_pa=p_pa,
        rh_dehum_sp_percent=rh_dsp,
        w_air_prev_kg_kg=w_air,
    )

    # Independent step-by-step hand calculation following docs/MODEL.md Sec 3.2
    dt_s = 3600.0
    c_a_dt = rom.c_air_np / dt_s
    c_m_dt = rom.c_mass_np / dt_s
    h_am_eff = rom.h_am_np * (1.0 - rom.h_am_np / (c_m_dt + rom.h_am_np + rom.h_ground_np))
    m_a_dt = rom.m_air_np / dt_s
    m_b_dt = rom.m_buffer_np / dt_s
    k_ab_eff = rom.k_ab_np * (1.0 - rom.k_ab_np / (m_b_dt + rom.k_ab_np))
    m_oa_tot = (m_inf + m_oa)[0]
    mat_t = rom.laplacian_t_np + np.diag(c_a_dt + rom.h_ext_np + h_am_eff + cp * m_oa_tot)
    mat_w = rom.laplacian_w_np + np.diag(m_a_dt + k_ab_eff + m_oa_tot)

    t_dp = float(dew_point_from_w(w_air[0, 0], pressure_pa=p_pa))
    t_coil = t_dp - float(hv.coil_approach_dt_c)
    w_coil = float(humidity_ratio_from_temp_rh(t_coil, 100.0, pressure_pa=p_pa))
    h_fg_coil = float(latent_heat_vaporization_j_per_kg(t_coil))
    h_fg_cond = float(latent_heat_vaporization_j_per_kg(13.0))

    # Coincidental condensation at t_sup_min = 13 C
    w_out_val = float(humidity_ratio_from_temp_rh(21.0, 90.0, pressure_pa=p_pa))
    q_sc_w = e_sc[0] * 1000.0
    m_sup_req = q_sc_w / (cp * (21.0 - 13.0))
    m_sup = np.maximum(m_sup_req, m_oa[0])
    m_ret = np.maximum(m_sup - m_oa[0], 0.0)
    t_sup = 21.0 - q_sc_w / (cp * m_sup)
    w_sup_sat = humidity_ratio_from_temp_rh(t_sup, 100.0, pressure_pa=p_pa)
    w_mix = ((m_sup - m_ret) * w_out_val + m_ret * w_air[0]) / m_sup
    m_cond = np.minimum(m_sup * np.maximum(w_mix - w_sup_sat, 0.0), (e_de[0] * 1000.0) / h_fg_cond)
    m_de_exp = np.maximum(e_de[0] * 1000.0 - m_cond * h_fg_cond, 0.0) / h_fg_coil

    t_free = 21.0 + np.linalg.solve(mat_t, q_sc_w)
    w_free = w_air[0] + np.linalg.solve(mat_w, m_de_exp)
    m_proc = m_de_exp / (np.maximum(w_free - w_coil, 0.0) + 2.0e-4)
    q_dehum_sens = m_proc * cp * np.maximum(t_free - t_coil, 0.0)
    q_dehum_lat = m_de_exp * h_fg_coil + m_cond * h_fg_cond
    q_reheat = np.maximum(q_dehum_sens - q_sc_w, 0.0)
    q_cool_total = q_dehum_lat + q_dehum_sens + np.maximum(q_sc_w - q_dehum_sens, 0.0)

    e_cool_hand = (q_cool_total / 1000.0) / hv.cop_cooling
    e_reheat_hand = (q_reheat / 1000.0) / hv.eta_reheat
    e_fan_hand = hv.fan_w_per_w_sensible * (q_cool_total + q_reheat) / 1000.0
    tot_hand = float(np.sum(e_cool_hand + e_reheat_hand + e_fan_hand))
    reheat_hand = float(np.sum(e_reheat_hand))

    assert reheat_hand > 1.0, "Fixture must produce non-trivial reheat load."
    rel_err_tot = abs(res.total_elec_kwh - tot_hand) / tot_hand
    rel_err_rh = abs(res.total_reheat_elec_kwh - reheat_hand) / reheat_hand
    assert rel_err_tot < 1e-6, f"Total electricity mismatch vs hand calc: {rel_err_tot:.6f}"
    assert rel_err_rh < 1e-6, f"Reheat electricity mismatch vs hand calc: {rel_err_rh:.6f}"
    assert abs(res.eui_reheat_kwh_m2 - tot_hand / area) < 1e-9


def test_reheat_postprocess_matches_layer_a_rom_within_1pct() -> None:
    """Verify Layer B post-processor matches Layer A MuseumROM (< 1%) on identical single-hour conditions."""
    p_pa = 101325.0
    cfg = build_calibrated_rom_config("modern", pressure_pa=p_pa, near_hard_beta=True)
    rom = MuseumROM(cfg)
    cp = float(cfg.constants.cp_air_j_kg_k)

    # Case 1: Tropical humid night (24 C, 92% RH outside, zero solar, closed gallery) ->
    # simultaneous sensible cooling, coincidental condensation, explicit dehumidification, and reheat.
    t_out = np.array([24.0])
    rh_out = np.array([92.0])
    w_init = humidity_ratio_from_temp_rh(np.full(5, 21.0), np.full(5, 50.0), pressure_pa=p_pa)
    res_a = rom.forward(
        t_out_c=t_out,
        rh_out_percent=rh_out,
        solar_rad_w_m2=np.zeros((1, 5)),
        occupancy_frac=np.zeros(1),
        lighting_frac=np.zeros(1),
        equipment_frac=np.zeros(1),
        t_ground_c=np.array([23.0]),
        pressure_pa=p_pa,
        t_heat_sp_c=np.full((1, 5), 21.0),
        t_cool_sp_c=np.full((1, 5), 21.0),
        rh_hum_sp_percent=np.full((1, 5), 50.0),
        rh_dehum_sp_percent=np.full((1, 5), 50.0),
        t_air_init_c=np.full(5, 21.0),
        t_mass_init_c=np.full(5, 21.0),
        w_air_init_kg_kg=w_init,
        w_buffer_init_kg_kg=w_init,
    )

    q_oa_a = res_a["m_vent_kg_s"] * cp * (t_out[:, None] - res_a["t_air_c"])
    q_z_cool_a = np.maximum(res_a["q_sens_cool_w"] - q_oa_a, 0.0)

    res_post = compute_coil_reheat_from_arrays(
        t_air_c=res_a["t_air_c"],
        rh_air_percent=res_a["rh_air_percent"],
        w_air_kg_kg=res_a["w_air_kg_kg"],
        e_sens_heat_kwh=res_a["e_sens_heat_kwh"],
        e_sens_cool_kwh=res_a["e_sens_cool_kwh"],
        e_zone_sens_cool_kwh=q_z_cool_a / 1000.0,
        e_hum_kwh=res_a["e_hum_kwh"],
        e_dehum_kwh=res_a["e_dehum_latent_kwh"],
        m_oa_kg_s=res_a["m_vent_kg_s"],
        m_infil_kg_s=res_a["m_infil_kg_s"],
        t_out_c=t_out,
        rh_out_percent=rh_out,
        rom_config=cfg,
        pressure_pa=p_pa,
        rh_dehum_sp_percent=50.0,
        w_air_prev_kg_kg=w_init[None, :],
    )

    rom_tot = float(np.sum(res_a["e_total_elec_kwh"]))
    rom_rh = float(np.sum(res_a["e_reheat_elec_kwh"]))
    assert rom_rh > 2.0, f"Expected substantial reheat in humid night fixture, got {rom_rh}"
    rel_err_tot = abs(res_post.total_elec_kwh - rom_tot) / rom_tot
    rel_err_rh = abs(res_post.total_reheat_elec_kwh - rom_rh) / rom_rh
    assert rel_err_tot < 0.01, f"Total elec error vs ROM {rel_err_tot*100:.3f}% >= 1%"
    assert rel_err_rh < 0.01, f"Reheat elec error vs ROM {rel_err_rh*100:.3f}% >= 1%"


def test_reheat_gating_avoids_spurious_reheat_well_below_setpoint() -> None:
    """Sensible cooling with coincidental condensation well below rh_dehum_sp must produce zero reheat."""
    cfg = load_building_tier("modern")
    t_air = np.full((2, 5), 20.0)
    rh_air = np.full((2, 5), 40.0)  # 15% RH below rh_dehum_sp = 55%
    w_air = humidity_ratio_from_temp_rh(t_air, rh_air, pressure_pa=101325.0)
    res = compute_coil_reheat_from_arrays(
        t_air_c=t_air,
        rh_air_percent=rh_air,
        w_air_kg_kg=w_air,
        e_sens_heat_kwh=np.zeros((2, 5)),
        e_sens_cool_kwh=np.full((2, 5), 2.5),
        e_zone_sens_cool_kwh=np.full((2, 5), 2.0),
        e_hum_kwh=np.zeros((2, 5)),
        e_dehum_kwh=np.full((2, 5), 0.3),  # purely coincidental coil condensation
        m_oa_kg_s=np.full((2, 5), 0.03),
        m_infil_kg_s=np.full((2, 5), 0.01),
        t_out_c=np.full(2, 26.0),
        rh_out_percent=np.full(2, 85.0),
        rom_config=cfg,
        pressure_pa=101325.0,
        rh_dehum_sp_percent=55.0,
    )
    assert np.all(res.q_reheat_w == 0.0)
    assert res.total_reheat_elec_kwh == 0.0


def test_dpc_simulator_enforces_custom_rh_outer_min_percent() -> None:
    """F5a residual projection must respect rh_outer_min_percent (e.g. 30%) for Guangzhou rh_floor retrain."""
    from src.museum_v2.controllers import (
        build_f2_deadband_trajectory,
        generate_noisy_forecast,
        make_damage_thresholds,
    )
    from src.museum_v2.controllers.dpc import ClosedLoopMuseumSimulator

    n_h = 48
    t_idx = np.arange(n_h, dtype=np.float64)
    forcing = {
        "t_out_c": 18.0 + 3.0 * np.sin(2.0 * np.pi * t_idx / 24.0),
        "rh_out_percent": np.full(n_h, 55.0),
        "solar_rad_w_m2": np.zeros((n_h, 5)),
        "occupancy_frac": np.zeros(n_h),
        "lighting_frac": np.zeros(n_h),
        "equipment_frac": np.full(n_h, 0.2),
        "t_ground_c": np.full(n_h, 18.0),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=101325.0, near_hard_beta=True))
    f6 = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True)
    fc = generate_noisy_forecast(forcing, seed=11)
    sim = ClosedLoopMuseumSimulator(
        rom,
        forcing,
        f6,
        fc,
        object_profile="panel_painting",
        thresholds=make_damage_thresholds("nominal"),
        rh_outer_min_percent=30.0,
    )
    # Maximum negative residual action (-1.0) pushes RH downward by DELTA_RH_MAX_PCT,
    # yet projection must keep rh_hum_sp >= 30.0% and rh_dehum_sp >= 30.0%.
    _, _, rh_c, rd_c = sim.residual_action_to_setpoints(np.full(20, -1.0), 0)
    assert float(np.min(rh_c)) >= 30.0 - 1e-9
    assert float(np.min(rd_c)) >= 30.0 - 1e-9



def test_reheat_strictly_zero_when_no_dehumidification() -> None:
    """Hours with zero dehumidification must yield strictly 0.0 reheat and match IdealLoads no-reheat."""
    cfg = load_building_tier("modern")
    n_h = 24
    t_air = np.full((n_h, 5), 20.0)
    rh_air = np.full((n_h, 5), 45.0)
    w_air = humidity_ratio_from_temp_rh(t_air, rh_air, pressure_pa=101325.0)
    e_sh = np.full((n_h, 5), 1.5)
    e_sc = np.zeros((n_h, 5))
    e_hu = np.full((n_h, 5), 0.4)
    e_de = np.zeros((n_h, 5))
    # Mix in 4 hours of sensible cooling ONLY (still zero dehumidification)
    e_sh[:4, :] = 0.0
    e_sc[:4, :] = 2.0

    ep_res = EnergyPlusResult(
        tier="modern",
        n_hours=n_h,
        zone_names=CONTROLLED_ZONES,
        t_out_c=np.full(n_h, 5.0),
        rh_out_percent=np.full(n_h, 60.0),
        t_air_c=t_air,
        rh_air_percent=rh_air,
        w_air_kg_kg=w_air,
        e_sens_heat_kwh=e_sh,
        e_sens_cool_kwh=e_sc,
        e_hum_kwh=e_hu,
        e_dehum_kwh=e_de,
        e_total_heat_kwh=e_sh + e_hu,
        e_total_cool_kwh=e_sc,
        e_zone_sens_heat_kwh=e_sh,
        e_zone_sens_cool_kwh=e_sc,
        e_zone_hum_kwh=e_hu,
        e_zone_dehum_kwh=e_de,
        e_zone_total_heat_kwh=e_sh + e_hu,
        e_zone_total_cool_kwh=e_sc,
        m_oa_kg_s=np.full((n_h, 5), 0.02),
        m_infil_kg_s=np.full((n_h, 5), 0.01),
        warnings=(),
        severe_errors=(),
    )
    res = compute_eplus_reheat_electricity(ep_res, cfg, rh_dehum_sp_percent=55.0)

    assert np.all(res.q_reheat_w == 0.0)
    assert np.all(res.e_reheat_elec_kwh == 0.0)
    assert res.total_reheat_elec_kwh == 0.0
    assert res.reheat_frac_pct == 0.0
    assert np.allclose(res.e_total_elec_kwh, res.e_ideal_no_reheat_kwh, atol=1e-12)


def test_reheat_postprocess_matches_layer_a_rom_dynamic_historic_multi_hour() -> None:
    """PR #27 Round 2: verify reheat.py reproduces Layer A ROM on hourly-varying dynamic setpoints on historic tier."""
    p_pa = 101325.0
    cfg = build_calibrated_rom_config("historic", pressure_pa=p_pa, near_hard_beta=True)
    rom = MuseumROM(cfg)
    cp = float(cfg.constants.cp_air_j_kg_k)
    area = float(sum(z.floor_area_m2 for z in cfg.zones))

    n_h = 48
    t_idx = np.arange(n_h, dtype=np.float64)
    # Tropical humid diurnal forcing with hourly-varying dynamic T_cool / RH_dehum setpoints (like F4)
    t_out = 27.5 + 3.5 * np.sin(2.0 * np.pi * (t_idx - 8.0) / 24.0)
    rh_out = 84.0 - 10.0 * np.sin(2.0 * np.pi * (t_idx - 8.0) / 24.0)
    solar = np.maximum(0.0, np.sin(2.0 * np.pi * (t_idx - 6.0) / 24.0))[:, None] * np.array([250.0, 120.0, 60.0, 120.0, 0.0])
    occ = ((t_idx % 24 >= 9) & (t_idx % 24 < 17)).astype(np.float64) * 0.6

    t_heat_sp = np.full((n_h, 5), 16.0)
    t_cool_sp = (21.0 + 3.0 * np.sin(2.0 * np.pi * t_idx / 24.0))[:, None] + np.array([0.0, 0.3, -0.2, 0.4, 0.1])[None, :]
    rh_hum_sp = np.full((n_h, 5), 35.0)
    rh_dehum_sp = (52.0 + 6.0 * np.cos(2.0 * np.pi * (t_idx - 3.0) / 24.0))[:, None] + np.array([0.0, -1.0, 1.0, -0.5, 0.5])[None, :]

    res_a = rom.forward(
        t_out_c=t_out,
        rh_out_percent=rh_out,
        solar_rad_w_m2=solar,
        occupancy_frac=occ,
        lighting_frac=occ,
        equipment_frac=np.full(n_h, 0.4),
        t_ground_c=np.full(n_h, 25.0),
        pressure_pa=p_pa,
        t_heat_sp_c=t_heat_sp,
        t_cool_sp_c=t_cool_sp,
        rh_hum_sp_percent=rh_hum_sp,
        rh_dehum_sp_percent=rh_dehum_sp,
    )
    q_oa_a = res_a["m_vent_kg_s"] * cp * (t_out[:, None] - res_a["t_air_c"])
    q_z_cool_a = np.maximum(res_a["q_sens_cool_w"] - q_oa_a, 0.0)

    res_post = compute_coil_reheat_from_arrays(
        t_air_c=res_a["t_air_c"],
        rh_air_percent=res_a["rh_air_percent"],
        w_air_kg_kg=res_a["w_air_kg_kg"],
        e_sens_heat_kwh=res_a["e_sens_heat_kwh"],
        e_sens_cool_kwh=res_a["e_sens_cool_kwh"],
        e_zone_sens_cool_kwh=q_z_cool_a / 1000.0,
        e_hum_kwh=res_a["e_hum_kwh"],
        e_dehum_kwh=res_a["e_dehum_latent_kwh"],
        m_oa_kg_s=res_a["m_vent_kg_s"],
        m_infil_kg_s=res_a["m_infil_kg_s"],
        t_out_c=t_out,
        rh_out_percent=rh_out,
        rom_config=cfg,
        pressure_pa=p_pa,
        rh_dehum_sp_percent=rh_dehum_sp,
        total_area_m2=area,
    )

    rom_tot = float(np.sum(res_a["e_total_elec_kwh"]))
    rom_rh = float(np.sum(res_a["e_reheat_elec_kwh"]))
    assert rom_rh > 5.0, f"Dynamic historic fixture should induce non-trivial reheat, got {rom_rh}"
    rel_err_tot = abs(res_post.total_elec_kwh - rom_tot) / rom_tot
    rel_err_rh = abs(res_post.total_reheat_elec_kwh - rom_rh) / rom_rh
    assert rel_err_tot < 0.01, f"Dynamic historic total elec mismatch {rel_err_tot*100:.3f}% >= 1%"
    assert rel_err_rh < 0.05, f"Dynamic historic reheat elec mismatch {rel_err_rh*100:.3f}% >= 5%"
