"""Unit tests for Task S4.5b native CoolReheat DX helper, causal F5a blend, and reheat breakdown."""

from __future__ import annotations

import numpy as np

from scripts.v2.g3_coolreheat import build_singapore_coolreheat_epjson
from scripts.v2.run_s45b_coolreheat_dx import (
    ALPHA_GRID,
    build_homotopy_trajectory,
    compute_reheat_regime_breakdown,
    select_best_feasible_f4,
    select_best_feasible_f5a_alpha,
)
from src.museum_v2.controllers import (
    F4_COOL_MIN_C,
    SetpointTrajectory,
    build_calibrated_rom_config,
    evaluate_policy_closed_loop,
    generate_noisy_forecast,
    make_damage_thresholds,
    prepare_climate_forcing,
)
from src.museum_v2.eplus import CONTROLLED_ZONES
from src.museum_v2.rom import MuseumROM
from src.museum_v2.weather import EPWData


def _synthetic_epw(n_h: int = 72) -> EPWData:
    t_idx = np.arange(n_h, dtype=np.float64)
    t_out = 27.0 + 4.0 * np.sin(2.0 * np.pi * (t_idx - 8.0) / 24.0)
    rh_out = 78.0 - 8.0 * np.sin(2.0 * np.pi * (t_idx - 8.0) / 24.0)
    ghi = np.maximum(0.0, 500.0 * np.sin(2.0 * np.pi * (t_idx - 6.0) / 24.0))
    return EPWData(
        path="synthetic.epw",
        city="Synthetic",
        latitude_deg=1.35,
        longitude_deg=103.98,
        timezone_hours=8.0,
        elevation_m=10.0,
        t_out_c=t_out,
        rh_out_percent=rh_out,
        pressure_pa=np.full(n_h, 101325.0),
        ghi_w_m2=ghi,
        dni_w_m2=0.5 * ghi,
        dhi_w_m2=0.5 * ghi,
    )


def test_coolreheat_epjson_humidifier_preserves_exact_section65_dx_params() -> None:
    """Adding include_humidifier=True must keep all Section 6.5 DX, reheat, airflow, and fan params identical."""
    ep_no, _ = build_singapore_coolreheat_epjson(tier="modern", include_humidifier=False)
    ep_hum, _ = build_singapore_coolreheat_epjson(tier="modern", include_humidifier=True)

    assert "Humidifier:Steam:Electric" not in ep_no
    assert "Humidifier:Steam:Electric" in ep_hum
    assert "SetpointManager:SingleZone:Humidity:Minimum" in ep_hum
    assert len(ep_hum["Humidifier:Steam:Electric"]) == len(CONTROLLED_ZONES)

    for z in CONTROLLED_ZONES:
        dx_no = ep_no["Coil:Cooling:DX:SingleSpeed"][f"{z} DXCoil"]
        dx_hum = ep_hum["Coil:Cooling:DX:SingleSpeed"][f"{z} DXCoil"]
        assert dx_no == dx_hum
        assert dx_hum["gross_rated_sensible_heat_ratio"] == 0.66
        assert dx_hum["gross_rated_cooling_cop"] == 3.2

        fan_no = ep_no["Fan:ConstantVolume"][f"{z} Fan"]
        fan_hum = ep_hum["Fan:ConstantVolume"][f"{z} Fan"]
        assert fan_no == fan_hum

        unit_hum = ep_hum["AirLoopHVAC:UnitarySystem"][f"{z} Unitary"]
        assert unit_hum["dehumidification_control_type"] == "CoolReheat"
        assert unit_hum["air_outlet_node_name"] == f"{z} Hum Inlet"
        hum_obj = ep_hum["Humidifier:Steam:Electric"][f"{z} Humidifier"]
        assert hum_obj["air_inlet_node_name"] == f"{z} Hum Inlet"
        assert hum_obj["air_outlet_node_name"] == f"{z} Supply Outlet"
        spm = ep_hum["SetpointManager:SingleZone:Humidity:Minimum"][f"{z} HumSPM"]
        assert spm["control_zone_name"] == z
        assert spm["control_zone_air_node_name"] == f"{z} Node"
        assert spm["setpoint_node_or_nodelist_name"] == f"{z} Supply Outlet"


def test_causal_f5a_blend_endpoints_and_strict_causality() -> None:
    """evaluate_policy_closed_loop(action_blend_alpha=...) matches F6 at 0, F5a at 1, and stays strictly causal."""
    n_h = 72
    epw = _synthetic_epw(n_h)
    forc = prepare_climate_forcing(epw, ground_hourly=np.full(n_h, 24.0))
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forc["pressure_pa"], near_hard_beta=True))
    thr = make_damage_thresholds("nominal")

    f6_tr = SetpointTrajectory(
        name="F6_test",
        strategy="F6",
        envelope_class="object_panel_painting",
        t_heat_sp_c=np.full((n_h, 5), 16.0),
        t_cool_sp_c=np.full((n_h, 5), 22.0),
        rh_hum_sp_percent=np.full((n_h, 5), 30.0),
        rh_dehum_sp_percent=np.full((n_h, 5), 65.0),
        metadata={},
    )
    fc = generate_noisy_forecast(forc, seed=9001)

    def _const_act(obs: np.ndarray) -> np.ndarray:
        # Deterministic state-dependent residual action (moves cool down & dehum down)
        return np.clip(np.tanh(0.3 * obs[:20]) - 0.5, -1.0, 1.0)

    tr0, _ = evaluate_policy_closed_loop(
        _const_act, rom, forc, f6_tr, fc,
        object_profile="panel_painting", thresholds_audit=thr,
        include_visitor_comfort=False, rh_outer_min_percent=30.0,
        ablate_day_of_year=True, action_blend_alpha=0.0,
    )
    tr1, _ = evaluate_policy_closed_loop(
        _const_act, rom, forc, f6_tr, fc,
        object_profile="panel_painting", thresholds_audit=thr,
        include_visitor_comfort=False, rh_outer_min_percent=30.0,
        ablate_day_of_year=True, action_blend_alpha=1.0,
    )
    tr_mid, _ = evaluate_policy_closed_loop(
        _const_act, rom, forc, f6_tr, fc,
        object_profile="panel_painting", thresholds_audit=thr,
        include_visitor_comfort=False, rh_outer_min_percent=30.0,
        ablate_day_of_year=True, action_blend_alpha=0.5,
    )

    # alpha=0 reproduces F6 identically
    assert np.allclose(tr0.t_cool_sp_c, f6_tr.t_cool_sp_c)
    assert np.allclose(tr0.rh_dehum_sp_percent, f6_tr.rh_dehum_sp_percent)
    # Bounds & RH floor strictly enforced at alpha=0.5
    assert float(np.min(tr_mid.t_cool_sp_c)) >= F4_COOL_MIN_C - 1e-9
    assert float(np.min(tr_mid.rh_hum_sp_percent)) >= 30.0 - 1e-9
    assert np.all(tr_mid.t_heat_sp_c <= tr_mid.t_cool_sp_c + 1e-9)
    assert np.all(tr_mid.rh_hum_sp_percent <= tr_mid.rh_dehum_sp_percent + 1e-9)
    # At t=0 (identical initial obs), alpha=0.5 is exact midpoint of F6 and F5a (when interior)
    assert np.allclose(tr_mid.rh_dehum_sp_percent[0], 0.5 * tr1.rh_dehum_sp_percent[0] + 0.5 * f6_tr.rh_dehum_sp_percent[0], atol=1e-6)

    # Strict causality test: perturb weather & forecast AFTER t_cut; trajectory at 0..t_cut must be identical
    t_cut = 20
    forc2 = dict(forc)
    forc2["t_out_c"] = forc["t_out_c"].copy()
    forc2["t_out_c"][t_cut + 1 :] += 8.0
    fc2 = {k: v.copy() for k, v in fc.items()}
    fc2["t_out_p24h"][t_cut + 1 :] += 8.0
    fc2["t_out_mean24h"][t_cut + 1 :] += 8.0
    tr_mid2, _ = evaluate_policy_closed_loop(
        _const_act, rom, forc2, f6_tr, fc2,
        object_profile="panel_painting", thresholds_audit=thr,
        include_visitor_comfort=False, rh_outer_min_percent=30.0,
        ablate_day_of_year=True, action_blend_alpha=0.5,
    )
    assert np.allclose(tr_mid.t_cool_sp_c[: t_cut + 1], tr_mid2.t_cool_sp_c[: t_cut + 1], atol=1e-12)
    assert np.allclose(tr_mid.rh_dehum_sp_percent[: t_cut + 1], tr_mid2.rh_dehum_sp_percent[: t_cut + 1], atol=1e-12)


def test_homotopy_and_reheat_regime_breakdown_exact_conservation() -> None:
    """Regime breakdown must sum strictly to total delta_reheat and delta_total across all zone-hours."""
    n_h, nz = 24, 5
    f6 = SetpointTrajectory(
        "f6", "F6", "object_panel_painting",
        np.full((n_h, nz), 16.0), np.full((n_h, nz), 22.0),
        np.full((n_h, nz), 30.0), np.full((n_h, nz), 65.0), {},
    )
    tc_dyn = np.full((n_h, nz), 22.0)
    rd_dyn = np.full((n_h, nz), 65.0)
    rd_dyn[0:8, :] = 55.0   # rh_dehum_lowered
    tc_dyn[8:14, :] = 19.0  # t_cool_lowered_only
    tc_dyn[14:18, :] = 24.0 # t_cool_raised_only
    # 18:24 near_f6
    f4 = SetpointTrajectory(
        "f4", "F4", "object_panel_painting",
        np.full((n_h, nz), 16.0), tc_dyn,
        np.full((n_h, nz), 30.0), rd_dyn, {},
    )
    blend = build_homotopy_trajectory(f4, f6, alpha=0.5, profile="panel_painting", name="b", rh_floor_percent=30.0)
    assert np.allclose(blend.rh_dehum_sp_percent[0:8], 60.0)
    assert float(np.min(blend.rh_hum_sp_percent)) >= 30.0

    rng = np.random.default_rng(42)
    hr_f6 = {
        "reheat_kwh_zone": rng.uniform(0.1, 1.0, (n_h, nz)),
        "dx_kwh_zone": rng.uniform(1.0, 3.0, (n_h, nz)),
        "prim_heat_kwh_zone": np.zeros((n_h, nz)),
        "hum_kwh_zone": np.zeros((n_h, nz)),
        "fan_kwh_zone": np.full((n_h, nz), 0.2),
        "area_m2": np.array([463.6]),
    }
    hr_dyn = {k: v.copy() for k, v in hr_f6.items()}
    hr_dyn["reheat_kwh_zone"][0:8, :] += 5.0
    hr_dyn["dx_kwh_zone"][8:14, :] += 1.5
    hr_dyn["reheat_kwh_zone"][14:18, :] += 0.8

    open_mask = np.zeros(n_h, dtype=bool)
    open_mask[9:17] = True
    bd = compute_reheat_regime_breakdown(f4, f6, hr_dyn, hr_f6, open_mask=open_mask)

    sum_zh = sum(r["zone_hours"] for r in bd["regimes"].values())
    sum_dr = sum(r["delta_reheat_kwh_m2"] for r in bd["regimes"].values())
    sum_dt = sum(r["delta_total_kwh_m2"] for r in bd["regimes"].values())
    assert sum_zh == n_h * nz
    assert abs(sum_dr - bd["total_delta_reheat_kwh_m2"]) < 0.005
    assert abs(sum_dt - bd["total_delta_total_kwh_m2"]) < 0.005
    assert bd["regimes"]["rh_dehum_lowered"]["delta_reheat_share_pct"] > 80.0
    sum_oc = bd["open_vs_closed"]["open_hours"]["zone_hours"] + bd["open_vs_closed"]["closed_hours"]["zone_hours"]
    assert sum_oc == n_h * nz


def test_feasibility_first_selection_never_picks_infeasible_f6() -> None:
    """Strict feasibility-first selection must reject infeasible F6_M3 and return NONE_FEASIBLE if none pass."""
    f6_bad = {"total_eui_kwh_m2": 117.9, "viol_b": 37.28, "atl_pct": 100.0}
    f4_ok = {"total_eui_kwh_m2": 152.1, "viol_b": 0.0, "atl_pct": 100.0}
    f4_bad = {"total_eui_kwh_m2": 130.0, "viol_b": 2.5, "atl_pct": 100.0}

    sel1 = select_best_feasible_f4([("F6_M3", 0.0, f6_bad), ("F4_s41_baseline", 1.0, f4_ok), ("F4_hom_a0.50", 0.5, f4_bad)], 117.9, False)
    assert sel1["feasible"] is True
    assert sel1["source"] == "F4_s41_baseline"
    assert sel1["saving_vs_f6_pct"] is None

    sel2 = select_best_feasible_f4([("F6_M3", 0.0, f6_bad), ("F4_hom_a0.50", 0.5, f4_bad)], 117.9, False)
    assert sel2["feasible"] is False
    assert sel2["source"] == "NONE_FEASIBLE"

    # F5a: all infeasible -> NONE_FEASIBLE
    f5_bad = {f"a{a:.2f}": {"all_5_feasible": False, "viol_b_max": 10.0, "zero_viol_seeds": 0, "total_eui_kwh_m2": {"mean": 120.0, "ci95_half": 1.0}} for a in ALPHA_GRID}
    sel5 = select_best_feasible_f5a_alpha(f5_bad, 117.9)
    assert sel5["feasible"] is False
    assert sel5["alpha"] is None
