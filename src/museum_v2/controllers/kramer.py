"""F3 Baseline: exact 7-step dynamic setpoint algorithm of Kramer, van Schijndel & Schellen (2017).

Reference
---------
Kramer, R. P., van Schijndel, A. W. M., & Schellen, H. L. (2017).
"Dynamic setpoint control for museum indoor climate conditioning integrating
collection and comfort requirements: Development and energy impact for Europe."
*Building and Environment*, 118, 14-31. DOI: 10.1016/j.buildenv.2017.03.028.
(Algorithm: Sec. 3.4-3.5 & Sec. 4.1, Eqs. 4-7 and Fig. 5, pp. 20-21.)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from ..rom import MuseumROM
from .common import (
    SetpointTrajectory,
    centered_moving_average_circular,
    kramer_adaptive_temperature_limits,
    load_envelopes_config,
    opening_hours_mask,
)

KRAMER_ASHRAE_CLASSES: tuple[str, ...] = ("ASHRAE_AA", "ASHRAE_A1", "ASHRAE_A2", "ASHRAE_B")


@dataclass(frozen=True)
class KramerResult:
    """Outputs and intermediate 7-step traces of the Kramer et al. (2017) F3 algorithm."""

    trajectory: SetpointTrajectory
    rom_output: dict[str, np.ndarray]
    step1_t_comf_lo: np.ndarray    # (T, 5)
    step1_t_comf_hi: np.ndarray    # (T, 5)
    step2_t_air: np.ndarray        # (T, 5)
    step3_t_coll_lo: np.ndarray    # (T, 5)
    step3_t_coll_hi: np.ndarray    # (T, 5)
    step4_t_lo: np.ndarray         # (T, 5)
    step4_t_hi: np.ndarray         # (T, 5)
    step5_rh_free: np.ndarray      # (T, 5)
    step6_rh_lo: np.ndarray        # (T, 5)
    step6_rh_hi: np.ndarray        # (T, 5)


def _rollout_with_setpoints(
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


def run_kramer_2017_f3(
    rom: MuseumROM,
    forcing: dict[str, Any],
    *,
    ashrae_class: str = "ASHRAE_A1",
    ref_temp_c: float = 21.0,
    ref_rh_percent: float = 50.0,
    seasonal_window_hours: int = 2190,
    preconditioning_hours: int = 1,
    enforce_outer_limits: bool = True,
    ashrae_b_min_temp_c: float = 10.0,
    envelopes_cfg: dict[str, Any] | None = None,
) -> KramerResult:
    """Execute the 7-step Kramer et al. (2017) setpoint algorithm for an ASHRAE class.

    Mapping between ASHRAE 2011/2017 subclass notation and ``configs/envelopes.yaml``:
      * ``ASHRAE_AA`` -> Class AA (no seasonal RH shift, +-5 K T shift, +-2 K / +-5% RH short-term)
      * ``ASHRAE_A1`` -> Subclass As (seasonal +-10% RH & +5/-10 K T shift, +-2 K / +-5% RH short-term)
      * ``ASHRAE_A2`` -> Subclass Ad (no seasonal RH shift, +5/-10 K T shift, +-2 K / +-10% RH short-term)
      * ``ASHRAE_B``  -> Class B (seasonal +-10% RH & +10/-20 K T shift, +-5 K / +-10% RH short-term)
    """
    if ashrae_class not in KRAMER_ASHRAE_CLASSES:
        raise ValueError(f"Unknown ashrae_class '{ashrae_class}'. Expected one of {KRAMER_ASHRAE_CLASSES}.")

    cfg = envelopes_cfg if envelopes_cfg is not None else load_envelopes_config()
    spec = cfg["envelopes"][ashrae_class]
    t_spec = spec["temperature"]
    rh_spec = spec["relative_humidity"]

    t_out = np.asarray(forcing["t_out_c"], dtype=np.float64)
    n_hours = t_out.shape[0]
    n_zones = rom.n_zones
    rh_free_lo = np.full((n_hours, n_zones), 1.0, dtype=np.float64)
    rh_free_hi = np.full((n_hours, n_zones), 99.0, dtype=np.float64)

    # Step 1: Adaptive Temperature Limits (90% visitor acceptance, Kramer 2017 Eqs. 4-6, p. 20)
    t_comf_lo_1d, t_comf_hi_1d, _ = kramer_adaptive_temperature_limits(t_out)
    step1_lo = np.broadcast_to(t_comf_lo_1d[:, None], (n_hours, n_zones)).copy()
    step1_hi = np.broadcast_to(t_comf_hi_1d[:, None], (n_hours, n_zones)).copy()

    # Step 2: Simulate Ti using Step 1 comfort limits with RH free-floating
    out_step2 = _rollout_with_setpoints(rom, forcing, step1_lo, step1_hi, rh_free_lo, rh_free_hi)
    step2_t_air = out_step2["t_air_c"]

    # Step 3: Centered 3-month seasonal running average of Ti (Eq. 7) + seasonal clamp + short-term T band
    t_run = centered_moving_average_circular(step2_t_air, seasonal_window_hours)
    t_seas_lo = ref_temp_c - float(t_spec["seasonal_decrease_C"])
    t_seas_hi = ref_temp_c + float(t_spec["seasonal_increase_C"])
    if enforce_outer_limits:
        t_outer_min = (
            float(t_spec["outer_min_C"])
            if t_spec["outer_min_C"] is not None
            else float(ashrae_b_min_temp_c)
        )
        t_outer_max = float(t_spec["outer_max_C"])
        t_seas_lo = max(t_seas_lo, t_outer_min)
        t_seas_hi = min(t_seas_hi, t_outer_max)
    else:
        # Match ASHRAE 2011 upper ceiling 30 C for Class B even without 2023 25 C cap
        if ashrae_class == "ASHRAE_B":
            t_seas_hi = min(t_seas_hi, 30.0)
            t_seas_lo = max(t_seas_lo, float(ashrae_b_min_temp_c))
    t_seas_clamped = np.clip(t_run, t_seas_lo, t_seas_hi)
    dt_short = float(t_spec["short_term_plus_minus_C"])
    step3_lo = np.clip(t_seas_clamped - dt_short, 5.0, 35.0)
    step3_hi = np.clip(t_seas_clamped + dt_short, step3_lo, 35.0)

    # Step 4a: Choose most stringent hourly T limits between Step 1 (comfort) and Step 3 (collection)
    t_both_lo = np.maximum(step1_lo, step3_lo)
    t_both_hi = np.minimum(step1_hi, step3_hi)
    inv_mask = t_both_lo > t_both_hi
    if np.any(inv_mask):
        # Preserve collection preservation band when extreme weather pushes ATL outside collection limits
        t_mid = np.clip(0.5 * (step1_lo + step1_hi), step3_lo, step3_hi)
        t_both_lo = np.where(inv_mask, t_mid, t_both_lo)
        t_both_hi = np.where(inv_mask, t_mid, t_both_hi)

    # Step 4b: Apply Step 4a during opening hours (+1 h preconditioning); Step 3 during closed hours
    mask_open = opening_hours_mask(
        n_hours,
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
        preconditioning_hours=preconditioning_hours,
    )[:, None]
    step4_lo = np.where(mask_open, t_both_lo, step3_lo)
    step4_hi = np.where(mask_open, t_both_hi, step3_hi)

    # Step 5: Simulate Ti with Step 4 limits and RHi free-floating
    out_step5 = _rollout_with_setpoints(rom, forcing, step4_lo, step4_hi, rh_free_lo, rh_free_hi)
    step5_rh_free = out_step5["rh_air_percent"]

    # Step 6: Centered 3-month seasonal running average of RHi + seasonal clamp + short-term RH band
    rh_run = centered_moving_average_circular(step5_rh_free, seasonal_window_hours)
    rh_seas_lo = ref_rh_percent - float(rh_spec["seasonal_decrease_percent"])
    rh_seas_hi = ref_rh_percent + float(rh_spec["seasonal_increase_percent"])
    if enforce_outer_limits:
        rh_seas_lo = max(rh_seas_lo, float(rh_spec["outer_min_percent"]))
        rh_seas_hi = min(rh_seas_hi, float(rh_spec["outer_max_percent"]))
    rh_seas_clamped = np.clip(rh_run, rh_seas_lo, rh_seas_hi)
    drh_short = float(rh_spec["short_term_plus_minus_percent"])
    step6_lo = np.clip(rh_seas_clamped - drh_short, 5.0, 95.0)
    step6_hi = np.clip(rh_seas_clamped + drh_short, step6_lo, 95.0)

    # Step 7: Final coupled simulation using Step 4 T limits and Step 6 RH limits
    out_step7 = _rollout_with_setpoints(rom, forcing, step4_lo, step4_hi, step6_lo, step6_hi)

    traj = SetpointTrajectory(
        name=f"F3_Kramer2017_{ashrae_class}",
        strategy="F3",
        envelope_class=ashrae_class,
        t_heat_sp_c=step4_lo,
        t_cool_sp_c=step4_hi,
        rh_hum_sp_percent=step6_lo,
        rh_dehum_sp_percent=step6_hi,
        metadata={
            "algorithm": "Kramer_van_Schijndel_Schellen_2017_7step",
            "ref_temp_c": float(ref_temp_c),
            "ref_rh_percent": float(ref_rh_percent),
            "seasonal_window_hours": int(seasonal_window_hours),
            "preconditioning_hours": int(preconditioning_hours),
            "enforce_outer_limits": bool(enforce_outer_limits),
            "ashrae_b_min_temp_c": float(ashrae_b_min_temp_c),
        },
    )
    traj.validate()
    return KramerResult(
        trajectory=traj,
        rom_output=out_step7,
        step1_t_comf_lo=step1_lo,
        step1_t_comf_hi=step1_hi,
        step2_t_air=step2_t_air,
        step3_t_coll_lo=step3_lo,
        step3_t_coll_hi=step3_hi,
        step4_t_lo=step4_lo,
        step4_t_hi=step4_hi,
        step5_rh_free=step5_rh_free,
        step6_rh_lo=step6_lo,
        step6_rh_hi=step6_hi,
    )
