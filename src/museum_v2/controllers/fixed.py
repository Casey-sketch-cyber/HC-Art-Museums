"""F0 Baseline: constant annual museum setpoint (21 degC / 50% RH reference)."""

from __future__ import annotations

import numpy as np

from .common import SetpointTrajectory


def build_f0_trajectory(
    n_hours: int = 8760,
    *,
    t_sp_c: float = 21.0,
    rh_sp_percent: float = 50.0,
    n_zones: int = 5,
) -> SetpointTrajectory:
    """Build the F0 tight-constant reference setpoint trajectory (21 degC / 50% RH)."""
    shape = (int(n_hours), int(n_zones))
    t_arr = np.full(shape, float(t_sp_c), dtype=np.float64)
    rh_arr = np.full(shape, float(rh_sp_percent), dtype=np.float64)
    traj = SetpointTrajectory(
        name="F0_fixed_21C_50RH",
        strategy="F0",
        envelope_class="FIXED_21_50",
        t_heat_sp_c=t_arr,
        t_cool_sp_c=t_arr.copy(),
        rh_hum_sp_percent=rh_arr,
        rh_dehum_sp_percent=rh_arr.copy(),
        metadata={"t_sp_c": float(t_sp_c), "rh_sp_percent": float(rh_sp_percent)},
    )
    traj.validate()
    return traj
