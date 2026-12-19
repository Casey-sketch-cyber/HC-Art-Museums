"""Unit tests for Task S4.5c closed-hour heating floor modification and old-year-only floor selection."""

from __future__ import annotations

import numpy as np

from scripts.v2.run_s45c_paper_heating_floor import (
    F6_PRECONDITIONING_HOURS,
    T_FLOOR_GRID_C,
    apply_closed_hour_heating_floor,
    count_active_rh_gt_lim,
    select_per_climate_and_shared_floor,
)
from src.museum_v2.controllers import SetpointTrajectory, opening_hours_mask


def test_closed_hour_heating_floor_modifies_only_closed_hours_and_never_exceeds_cool_sp() -> None:
    """Heating floor must touch ONLY closed hours, keep open/cool/RH setpoints intact, and stay <= t_cool."""
    n_h, nz = 168, 5  # 1 full week
    start_dow = "Tuesday"
    open_mask = opening_hours_mask(n_h, start_day_of_week=start_dow, preconditioning_hours=F6_PRECONDITIONING_HOURS)
    closed_mask = ~open_mask

    t_heat = np.full((n_h, nz), 10.0, dtype=np.float64)
    t_cool = np.full((n_h, nz), 18.5, dtype=np.float64)
    # Give open hours distinct heating/cooling setpoints (e.g., Kramer ATL 19..24 C)
    t_heat[open_mask] = 19.2
    t_cool[open_mask] = 24.1
    # Give a few closed hours t_cool below requested floor (e.g., 15.0 C) to test capping
    closed_idx = np.where(closed_mask)[0]
    t_cool[closed_idx[:3], 0] = 15.0
    # Give a few closed hours t_heat already above floor (17.5 C) to test max()
    t_heat[closed_idx[3:6], 1] = 17.5

    rh_hum = np.full((n_h, nz), 25.0, dtype=np.float64)
    rh_dehum = np.full((n_h, nz), 70.0, dtype=np.float64)
    traj = SetpointTrajectory("F6_test", "F6", "object_paper", t_heat, t_cool, rh_hum, rh_dehum, {})

    mod, ret_closed = apply_closed_hour_heating_floor(
        traj, t_floor_c=16.0, start_day_of_week=start_dow, preconditioning_hours=F6_PRECONDITIONING_HOURS
    )

    assert np.array_equal(ret_closed, closed_mask)
    # 1. Open hours (+ 1h preconditioning) completely unchanged
    assert np.array_equal(mod.t_heat_sp_c[open_mask], traj.t_heat_sp_c[open_mask])
    # 2. Cooling, humidification, and dehumidification setpoints completely unchanged everywhere
    assert np.array_equal(mod.t_cool_sp_c, traj.t_cool_sp_c)
    assert np.array_equal(mod.rh_hum_sp_percent, traj.rh_hum_sp_percent)
    assert np.array_equal(mod.rh_dehum_sp_percent, traj.rh_dehum_sp_percent)
    # 3. Closed hours raised to 16.0 C where original < 16.0 and t_cool >= 16.0
    assert np.allclose(mod.t_heat_sp_c[closed_idx[6:], :], 16.0)
    # 4. Closed hours with original > 16.0 preserved (17.5 C)
    assert np.allclose(mod.t_heat_sp_c[closed_idx[3:6], 1], 17.5)
    # 5. Heating setpoint NEVER exceeds cooling setpoint (capped at 15.0 C where t_cool == 15.0 C)
    assert np.allclose(mod.t_heat_sp_c[closed_idx[:3], 0], 15.0)
    assert np.all(mod.t_heat_sp_c <= mod.t_cool_sp_c + 1e-12)


def test_per_climate_and_shared_floor_selection_strict_feasibility() -> None:
    """Selection picks lowest-EUI feasible floor per climate and lowest shared floor across all 3 climates."""
    def _rec(eui: float, viol: float, atl: float = 100.0) -> dict[str, float]:
        return {"total_eui_kwh_m2": eui, "viol_b": viol, "mould_max_b": 0.05 if viol == 0 else 0.5, "lm_eq_worst": 0.85, "atl_pct": atl}

    # Case 1: all 3 climates become feasible at different floors -> shared floor is max of min feasible floors
    sw1 = {
        "singapore": {f"T{tf:.0f}": _rec(200.0 + tf, 0.0 if tf >= 16 else 1.5) for tf in T_FLOOR_GRID_C},
        "guangzhou": {f"T{tf:.0f}": _rec(120.0 + (2.0 if tf == 14 else 0.0) + 0.5 * tf, 0.0 if tf >= 14 else 2.0) for tf in T_FLOOR_GRID_C},
        "tampa": {f"T{tf:.0f}": _rec(125.0 + tf, 0.0 if tf >= 15 else 0.8) for tf in T_FLOOR_GRID_C},
    }
    sel1 = select_per_climate_and_shared_floor(sw1)
    assert sel1["per_climate"]["singapore"]["selected_t_floor_c"] == 16.0
    assert sel1["per_climate"]["guangzhou"]["min_feasible_t_floor_c"] == 14.0
    assert sel1["per_climate"]["guangzhou"]["selected_t_floor_c"] == 15.0  # lower EUI than 14 C
    assert sel1["per_climate"]["tampa"]["selected_t_floor_c"] == 15.0
    assert sel1["shared"]["feasible"] is True
    assert sel1["shared"]["shared_t_floor_c"] == 16.0

    # Case 2: one climate never feasible -> shared rule must be NONE_FEASIBLE
    sw2 = {
        **sw1,
        "singapore": {f"T{tf:.0f}": _rec(200.0 + tf, 0.25) for tf in T_FLOOR_GRID_C},
    }
    sel2 = select_per_climate_and_shared_floor(sw2)
    assert sel2["per_climate"]["singapore"]["feasible"] is False
    assert sel2["per_climate"]["singapore"]["selected_t_floor_c"] is None
    assert sel2["shared"]["feasible"] is False
    assert sel2["shared"]["shared_t_floor_c"] is None


def test_count_active_rh_gt_lim_paper_vs_buffered_panel_painting() -> None:
    """Short air RH spikes exceed LIM_I on unbuffered paper but are attenuated on panel_painting surface."""
    n_h, nz = 240, 5
    t_air = np.full((n_h, nz), 15.0, dtype=np.float64)
    rh_air = np.full((n_h, nz), 55.0, dtype=np.float64)
    # 2-hour high-RH spike well above Sedlbauer LIM_I(15 C) ~ 76.5%
    rh_air[100:102, :] = 92.0
    air_p, act_p = count_active_rh_gt_lim(t_air, rh_air, "paper")
    air_pp, act_pp = count_active_rh_gt_lim(t_air, rh_air, "panel_painting")
    assert air_p == act_p == 10  # 2 h * 5 zones
    assert air_pp == 10
    assert act_pp == 0  # tau_surf = 34.4 h completely buffers a 2 h air spike
