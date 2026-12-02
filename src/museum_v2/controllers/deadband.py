"""F2 Baseline: indoor-reference envelope deadband floating controllers for ASHRAE AA/A1/A2/B and Bizot 2023."""

from __future__ import annotations

from typing import Any

import numpy as np

from ..rom import MuseumROM
from .common import (
    SUPPORTED_ENVELOPES,
    SetpointTrajectory,
    centered_moving_average_circular,
    kramer_adaptive_temperature_limits,
    load_envelopes_config,
    opening_hours_mask,
)


def _rollout_rom(
    rom: MuseumROM,
    forcing: dict[str, Any],
    t_h: np.ndarray,
    t_c: np.ndarray,
    rh_h: np.ndarray,
    rh_d: np.ndarray,
) -> dict[str, np.ndarray]:
    return rom.forward(
        t_out_c=forcing["t_out_c"],
        rh_out_percent=forcing["rh_out_percent"],
        solar_rad_w_m2=forcing["solar_rad_w_m2"],
        occupancy_frac=forcing["occupancy_frac"],
        lighting_frac=forcing["lighting_frac"],
        equipment_frac=forcing["equipment_frac"],
        t_ground_c=forcing["t_ground_c"],
        t_heat_sp_c=t_h,
        t_cool_sp_c=t_c,
        rh_hum_sp_percent=rh_h,
        rh_dehum_sp_percent=rh_d,
        pressure_pa=forcing["pressure_pa"],
    )


def build_f2_deadband_trajectory(
    rom: MuseumROM,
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

    Indoor-reference seasonal center (ASHRAE historic indoor average basis):
      For classes permitting seasonal adjustments (``ASHRAE_AA/A1/A2/B``), the seasonal center
      follows the per-zone centered 3-month (``2190 h``) running mean of **indoor** free-floating
      temperature and RH (analogous to Kramer et al. 2017 Steps 3-7, without forcing 24 h comfort
      during Step 2):
        1. Simulate indoor air temperature floating inside the class outer temperature limits
           ``[t_outer_min, t_outer_max]`` with RH free-floating (``1-99%``).
        2. Compute the centered ``seasonal_window_hours`` running mean of indoor ``T_air`` and clamp
           to the class seasonal temperature range ``[t_seas_min, t_seas_max]``. When
           ``include_visitor_comfort=True``, additionally keep the smooth seasonal center within
           overlap range of opening-hour ATL 90% comfort so collection short-term ``+-dt_short`` and
           opening-hour ATL remain mutually feasible.
        3. Superpose ``+-dt_short`` (and intersect with ATL during opening hours + preconditioning
           when ``include_visitor_comfort=True``).
        4. For classes permitting seasonal RH shift (``A1``, ``B``), simulate indoor ``RH_air``
           free-floating under Step 3's temperature setpoints, take its centered 3-month running
           mean clamped to ``[rh_seas_min, rh_seas_max]``, and superpose ``+-drh_short``.
    """
    if envelope_class not in SUPPORTED_ENVELOPES:
        raise ValueError(f"Unknown envelope_class '{envelope_class}'. Expected one of {SUPPORTED_ENVELOPES}.")

    cfg = envelopes_cfg if envelopes_cfg is not None else load_envelopes_config()
    spec = cfg["envelopes"][envelope_class]
    t_spec = spec["temperature"]
    rh_spec = spec["relative_humidity"]

    t_out = np.asarray(forcing["t_out_c"], dtype=np.float64)
    n_hours = int(t_out.shape[0])
    n_zones = rom.n_zones

    if envelope_class == "Bizot_2023":
        t_lo = np.full((n_hours, n_zones), float(t_spec["outer_min_C"]), dtype=np.float64)
        t_hi = np.full((n_hours, n_zones), float(t_spec["outer_max_C"]), dtype=np.float64)
        rh_lo = np.full((n_hours, n_zones), float(rh_spec["outer_min_percent"]), dtype=np.float64)
        rh_hi = np.full((n_hours, n_zones), float(rh_spec["outer_max_percent"]), dtype=np.float64)

        if include_visitor_comfort:
            t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out)
            mask_open = opening_hours_mask(
                n_hours,
                start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
                preconditioning_hours=preconditioning_hours,
            )[:, None]
            lo_int = np.maximum(t_lo, t_lo_atl[:, None])
            hi_int = np.minimum(t_hi, t_hi_atl[:, None])
            inv = lo_int > hi_int
            if np.any(inv):
                mid = np.clip(0.5 * (t_lo_atl + t_hi_atl)[:, None], t_lo, t_hi)
                lo_int = np.where(inv, mid, lo_int)
                hi_int = np.where(inv, mid, hi_int)
            t_lo = np.where(mask_open, lo_int, t_lo)
            t_hi = np.where(mask_open, hi_int, t_hi)
    else:
        rh_free_lo = np.full((n_hours, n_zones), 1.0, dtype=np.float64)
        rh_free_hi = np.full((n_hours, n_zones), 99.0, dtype=np.float64)

        t_outer_min = (
            float(t_spec["outer_min_C"])
            if t_spec["outer_min_C"] is not None
            else float(ashrae_b_min_temp_c)
        )
        t_outer_max = float(t_spec["outer_max_C"])
        t_seas_min = max(t_outer_min, ref_temp_c - float(t_spec["seasonal_decrease_C"]))
        t_seas_max = min(t_outer_max, ref_temp_c + float(t_spec["seasonal_increase_C"]))
        dt_short = float(t_spec["short_term_plus_minus_C"])

        # Step A: indoor free-floating temperature inside class outer limits (shared across AA/A1/A2)
        t_float_lo = np.full((n_hours, n_zones), t_outer_min, dtype=np.float64)
        t_float_hi = np.full((n_hours, n_zones), t_outer_max, dtype=np.float64)
        out_t_ref = _rollout_rom(rom, forcing, t_float_lo, t_float_hi, rh_free_lo, rh_free_hi)
        t_in_seas = centered_moving_average_circular(out_t_ref["t_air_c"], seasonal_window_hours)

        if include_visitor_comfort:
            t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out)
            t_lo_atl_seas = centered_moving_average_circular(t_lo_atl, seasonal_window_hours)
            t_hi_atl_seas = centered_moving_average_circular(t_hi_atl, seasonal_window_hours)
            # Keep smooth seasonal center within overlap margin of opening-hour ATL
            overlap_slack = max(0.0, dt_short - min(1.0, 0.5 * dt_short))
            c_lo = np.maximum(t_seas_min, t_lo_atl_seas - overlap_slack)[:, None]
            c_hi = np.minimum(t_seas_max, t_hi_atl_seas + overlap_slack)[:, None]
            inv_c = c_lo > c_hi
            if np.any(inv_c):
                c_mid = np.clip(0.5 * (t_lo_atl_seas + t_hi_atl_seas)[:, None], t_seas_min, t_seas_max)
                c_lo = np.where(inv_c, c_mid, c_lo)
                c_hi = np.where(inv_c, c_mid, c_hi)
            t_center = np.clip(t_in_seas, c_lo, c_hi)
        else:
            t_center = np.clip(t_in_seas, t_seas_min, t_seas_max)

        t_lo = np.clip(t_center - dt_short, 5.0, 35.0)
        t_hi = np.clip(t_center + dt_short, t_lo, 35.0)

        if include_visitor_comfort:
            mask_open = opening_hours_mask(
                n_hours,
                start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
                preconditioning_hours=preconditioning_hours,
            )[:, None]
            lo_int = np.maximum(t_lo, t_lo_atl[:, None])
            hi_int = np.minimum(t_hi, t_hi_atl[:, None])
            inv = lo_int > hi_int
            if np.any(inv):
                mid = np.clip(0.5 * (t_lo_atl + t_hi_atl)[:, None], t_lo, t_hi)
                lo_int = np.where(inv, mid, lo_int)
                hi_int = np.where(inv, mid, hi_int)
            t_lo = np.where(mask_open, lo_int, t_lo)
            t_hi = np.where(mask_open, hi_int, t_hi)

        # Step B: indoor free-floating RH under Step A temperature setpoints
        rh_outer_min = float(rh_spec["outer_min_percent"])
        rh_outer_max = float(rh_spec["outer_max_percent"])
        rh_seas_min = max(rh_outer_min, ref_rh_percent - float(rh_spec["seasonal_decrease_percent"]))
        rh_seas_max = min(rh_outer_max, ref_rh_percent + float(rh_spec["seasonal_increase_percent"]))
        drh_short = float(rh_spec["short_term_plus_minus_percent"])

        if rh_seas_max - rh_seas_min <= 1e-9:
            rh_center = np.full((n_hours, n_zones), rh_seas_min, dtype=np.float64)
        else:
            # Float RH inside class outer RH limits (symmetric with Step A) so extreme unconditioned
            # spikes do not distort the 3-month indoor average relative to the controlled trajectory.
            rh_float_lo = np.full((n_hours, n_zones), rh_outer_min, dtype=np.float64)
            rh_float_hi = np.full((n_hours, n_zones), rh_outer_max, dtype=np.float64)
            out_rh_ref = _rollout_rom(rom, forcing, t_lo, t_hi, rh_float_lo, rh_float_hi)
            rh_in_seas = centered_moving_average_circular(out_rh_ref["rh_air_percent"], seasonal_window_hours)
            rh_center = np.clip(rh_in_seas, rh_seas_min, rh_seas_max)

        rh_lo = np.clip(rh_center - drh_short, 5.0, 95.0)
        rh_hi = np.clip(rh_center + drh_short, rh_lo, 95.0)

    suffix = "_ATL" if include_visitor_comfort else ""
    traj = SetpointTrajectory(
        name=f"F2_{envelope_class}{suffix}",
        strategy="F2",
        envelope_class=envelope_class,
        t_heat_sp_c=t_lo,
        t_cool_sp_c=t_hi,
        rh_hum_sp_percent=rh_lo,
        rh_dehum_sp_percent=rh_hi,
        metadata={
            "seasonal_reference": "fixed_band" if envelope_class == "Bizot_2023" else "indoor_free_float",
            "ref_temp_c": float(ref_temp_c),
            "ref_rh_percent": float(ref_rh_percent),
            "seasonal_window_hours": int(seasonal_window_hours),
            "include_visitor_comfort": bool(include_visitor_comfort),
            "preconditioning_hours": int(preconditioning_hours),
            "ashrae_b_min_temp_c": float(ashrae_b_min_temp_c),
        },
    )
    traj.validate()
    return traj
