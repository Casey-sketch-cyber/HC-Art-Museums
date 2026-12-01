"""F2 Baseline: envelope deadband floating controllers for ASHRAE AA/A1/A2/B and Bizot 2023."""

from __future__ import annotations

from typing import Any

import numpy as np

from .common import (
    SUPPORTED_ENVELOPES,
    SetpointTrajectory,
    centered_moving_average_circular,
    kramer_adaptive_temperature_limits,
    load_envelopes_config,
    opening_hours_mask,
)


def build_f2_deadband_trajectory(
    forcing: dict[str, Any],
    envelope_class: str,
    *,
    ref_temp_c: float = 21.0,
    ref_rh_percent: float = 50.0,
    seasonal_window_hours: int = 2190,
    include_visitor_comfort: bool = False,
    preconditioning_hours: int = 1,
    ashrae_b_min_temp_c: float = 10.0,
    envelopes_cfg: dict[str, Any] | None = None,
) -> SetpointTrajectory:
    """Build an F2 dual-setpoint deadband trajectory directly from ``configs/envelopes.yaml``.

    Supports all five air guidelines:
      * ``ASHRAE_AA``: seasonal T shift ``+-5 K`` inside ``[10, 25] C``, ``+-2 K`` short-term;
        constant RH center ``50%`` with ``+-5%`` deadband (``45-55% RH``).
      * ``ASHRAE_A1``: seasonal T shift ``[-10, +5] K`` inside ``[10, 25] C``, ``+-2 K`` short-term;
        seasonal RH shift ``+-10%`` inside ``[35, 65]%`` with ``+-5%`` deadband.
      * ``ASHRAE_A2``: seasonal T shift ``[-10, +5] K`` inside ``[10, 25] C``, ``+-2 K`` short-term;
        constant RH center ``50%`` with ``+-10%`` deadband (``40-60% RH``).
      * ``ASHRAE_B``: seasonal T shift ``[-20, +10] K`` (capped at ``outer_max = 30 C`` and
        documented floor ``ashrae_b_min_temp_c = 10 C``), ``+-5 K`` short-term;
        seasonal RH shift ``+-10%`` inside ``[30, 70]%`` with ``+-10%`` deadband.
      * ``Bizot_2023``: fixed hygroscopic band ``16-25 C`` and ``40-60% RH`` (no seasonal center shift).

    For classes permitting seasonal adjustments, the seasonal setpoint center follows the
    centered 3-month (``2190 h``) running mean of outdoor air temperature and RH, strictly
    clamped to the class seasonal shift limits and ``outer_min/outer_max`` (per
    ``configs/envelopes.yaml`` ``outer_limit_applies_to: seasonal_setpoint_not_short_term_peaks``).
    """
    if envelope_class not in SUPPORTED_ENVELOPES:
        raise ValueError(f"Unknown envelope_class '{envelope_class}'. Expected one of {SUPPORTED_ENVELOPES}.")

    cfg = envelopes_cfg if envelopes_cfg is not None else load_envelopes_config()
    spec = cfg["envelopes"][envelope_class]
    t_spec = spec["temperature"]
    rh_spec = spec["relative_humidity"]

    t_out = np.asarray(forcing["t_out_c"], dtype=np.float64)
    rh_out = np.asarray(forcing["rh_out_percent"], dtype=np.float64)
    n_hours = t_out.shape[0]

    if envelope_class == "Bizot_2023":
        t_lo_1d = np.full(n_hours, float(t_spec["outer_min_C"]), dtype=np.float64)
        t_hi_1d = np.full(n_hours, float(t_spec["outer_max_C"]), dtype=np.float64)
        rh_lo_1d = np.full(n_hours, float(rh_spec["outer_min_percent"]), dtype=np.float64)
        rh_hi_1d = np.full(n_hours, float(rh_spec["outer_max_percent"]), dtype=np.float64)
    else:
        t_out_seas = centered_moving_average_circular(t_out, seasonal_window_hours)
        rh_out_seas = centered_moving_average_circular(rh_out, seasonal_window_hours)

        t_outer_min = (
            float(t_spec["outer_min_C"])
            if t_spec["outer_min_C"] is not None
            else float(ashrae_b_min_temp_c)
        )
        t_outer_max = float(t_spec["outer_max_C"])
        t_seas_min = max(t_outer_min, ref_temp_c - float(t_spec["seasonal_decrease_C"]))
        t_seas_max = min(t_outer_max, ref_temp_c + float(t_spec["seasonal_increase_C"]))
        t_center = np.clip(t_out_seas, t_seas_min, t_seas_max)
        dt_short = float(t_spec["short_term_plus_minus_C"])
        t_lo_1d = np.clip(t_center - dt_short, 5.0, 35.0)
        t_hi_1d = np.clip(t_center + dt_short, t_lo_1d, 35.0)

        rh_outer_min = float(rh_spec["outer_min_percent"])
        rh_outer_max = float(rh_spec["outer_max_percent"])
        rh_seas_min = max(rh_outer_min, ref_rh_percent - float(rh_spec["seasonal_decrease_percent"]))
        rh_seas_max = min(rh_outer_max, ref_rh_percent + float(rh_spec["seasonal_increase_percent"]))
        rh_center = np.clip(rh_out_seas, rh_seas_min, rh_seas_max)
        drh_short = float(rh_spec["short_term_plus_minus_percent"])
        rh_lo_1d = np.clip(rh_center - drh_short, 10.0, 90.0)
        rh_hi_1d = np.clip(rh_center + drh_short, rh_lo_1d, 90.0)

    if include_visitor_comfort:
        t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out)
        mask_open = opening_hours_mask(
            n_hours,
            start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
            preconditioning_hours=preconditioning_hours,
        )
        lo_int = np.maximum(t_lo_1d, t_lo_atl)
        hi_int = np.minimum(t_hi_1d, t_hi_atl)
        # Guard against inversion if comfort and collection bands are disjoint: preserve collection midpoint
        inv = lo_int > hi_int
        if np.any(inv):
            mid = np.clip(0.5 * (t_lo_atl + t_hi_atl), t_lo_1d, t_hi_1d)
            lo_int = np.where(inv, mid, lo_int)
            hi_int = np.where(inv, mid, hi_int)
        t_lo_1d = np.where(mask_open, lo_int, t_lo_1d)
        t_hi_1d = np.where(mask_open, hi_int, t_hi_1d)

    t_h = np.broadcast_to(t_lo_1d[:, None], (n_hours, 5)).copy()
    t_c = np.broadcast_to(t_hi_1d[:, None], (n_hours, 5)).copy()
    rh_h = np.broadcast_to(rh_lo_1d[:, None], (n_hours, 5)).copy()
    rh_d = np.broadcast_to(rh_hi_1d[:, None], (n_hours, 5)).copy()

    suffix = "_ATL" if include_visitor_comfort else ""
    traj = SetpointTrajectory(
        name=f"F2_{envelope_class}{suffix}",
        strategy="F2",
        envelope_class=envelope_class,
        t_heat_sp_c=t_h,
        t_cool_sp_c=t_c,
        rh_hum_sp_percent=rh_h,
        rh_dehum_sp_percent=rh_d,
        metadata={
            "ref_temp_c": float(ref_temp_c),
            "ref_rh_percent": float(ref_rh_percent),
            "seasonal_window_hours": int(seasonal_window_hours),
            "include_visitor_comfort": bool(include_visitor_comfort),
            "ashrae_b_min_temp_c": float(ashrae_b_min_temp_c),
        },
    )
    traj.validate()
    return traj
