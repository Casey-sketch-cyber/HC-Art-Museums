"""Layer B EnergyPlus coil-dewpoint dehumidification + reheat electricity post-processor.

Implements the exact Layer A cooling-coil dewpoint dehumidification, overcooling reheat,
and auxiliary fan/efficiency equations from ``src/museum_v2/rom.py`` (``docs/MODEL.md`` Sec. 3.2)
as a pure post-processing layer on top of ``ZoneHVAC:IdealLoadsAirSystem`` hourly outputs.

Because ``IdealLoadsAirSystem`` already supplies the exact net sensible/latent loads that
determine room air temperature, relative humidity, and object preservation damage, this
post-processor leaves indoor microclimate and object damage trajectories strictly unchanged
while mapping hourly net zone loads to realistic cooling-coil + reheat terminal electricity.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..psychro import (
    STANDARD_ATM_PRESSURE_PA,
    dew_point_from_w,
    humidity_ratio_from_temp_rh,
    latent_heat_vaporization_j_per_kg,
)
from ..rom import MuseumROM, MuseumROMConfig, load_building_tier
from .runner import EnergyPlusResult


@dataclass(frozen=True)
class ReheatElectricityResult:
    """Hourly and annual Layer B terminal electricity accounting with coil-dehumidification reheat."""

    e_cool_elec_kwh: np.ndarray          # (T, N)
    e_heat_elec_kwh: np.ndarray          # (T, N)
    e_reheat_elec_kwh: np.ndarray        # (T, N)
    e_hum_elec_kwh: np.ndarray           # (T, N)
    e_fan_elec_kwh: np.ndarray           # (T, N)
    e_total_elec_kwh: np.ndarray         # (T, N)
    e_ideal_no_reheat_kwh: np.ndarray    # (T, N)
    q_reheat_w: np.ndarray               # (T, N)
    q_dehum_sens_w: np.ndarray           # (T, N)
    q_dehum_coil_w: np.ndarray           # (T, N)
    q_cool_total_w: np.ndarray           # (T, N)
    m_dehum_explicit_kg_s: np.ndarray    # (T, N)
    m_cond_coil_kg_s: np.ndarray         # (T, N)
    total_elec_kwh: float
    total_reheat_elec_kwh: float
    total_cool_elec_kwh: float
    total_heat_elec_kwh: float
    total_hum_elec_kwh: float
    total_fan_elec_kwh: float
    total_ideal_no_reheat_elec_kwh: float
    eui_reheat_kwh_m2: float
    eui_ideal_no_reheat_kwh_m2: float
    reheat_eui_kwh_m2: float
    reheat_frac_pct: float
    peak_elec_reheat_kw: float


def compute_coil_reheat_from_arrays(
    *,
    t_air_c: np.ndarray,
    rh_air_percent: np.ndarray,
    w_air_kg_kg: np.ndarray,
    e_sens_heat_kwh: np.ndarray,
    e_sens_cool_kwh: np.ndarray,
    e_zone_sens_cool_kwh: np.ndarray,
    e_hum_kwh: np.ndarray,
    e_dehum_kwh: np.ndarray,
    m_oa_kg_s: np.ndarray,
    m_infil_kg_s: np.ndarray,
    t_out_c: np.ndarray,
    rh_out_percent: np.ndarray,
    rom_config: MuseumROMConfig,
    pressure_pa: float = STANDARD_ATM_PRESSURE_PA,
    rh_dehum_sp_percent: np.ndarray | float | None = None,
    dt_hours: float = 1.0,
    total_area_m2: float | None = None,
    w_air_prev_kg_kg: np.ndarray | None = None,
    humidistat_active_tol_rh: float = 0.5,
) -> ReheatElectricityResult:
    """Post-process hourly zone thermal loads into cooling-coil + reheat electricity.

    Mirrors ``MuseumROM._package_outputs`` and ``MuseumROM._rollout_numpy`` coincidental
    condensation separation (``src/museum_v2/rom.py``) with exact hard thresholds so that:
      1. Hours with zero dehumidification (``e_dehum_kwh <= 0``) produce strictly ``0.0``
         reheat power and reduce identically to IdealLoads no-reheat electricity.
      2. Coincidental condensation on the ``T_sup_min`` (13 C) sensible-cooling coil is
         separated from explicit humidistat-driven subcooling dehumidification, avoiding
         spurious reheat during sensible cooling when room RH is below ``rh_dehum_sp``.
      3. Pre-control entering-coil state ``(t_a_free, w_a_free)`` is reconstructed via the
         exact 5-zone backward-Euler Schur matrices ``(A_T^{-1}, A_W^{-1})`` of ``rom_config``,
         matching ``MuseumROM`` to ``< 1%`` on identical single-hour and annual conditions.
    """
    t_air = np.asarray(t_air_c, dtype=np.float64)
    rh_air = np.asarray(rh_air_percent, dtype=np.float64)
    w_air = np.asarray(w_air_kg_kg, dtype=np.float64)
    sh_kwh = np.maximum(np.asarray(e_sens_heat_kwh, dtype=np.float64), 0.0)
    sc_kwh = np.maximum(np.asarray(e_sens_cool_kwh, dtype=np.float64), 0.0)
    zsc_kwh = np.maximum(np.asarray(e_zone_sens_cool_kwh, dtype=np.float64), 0.0)
    hu_kwh = np.maximum(np.asarray(e_hum_kwh, dtype=np.float64), 0.0)
    de_kwh = np.maximum(np.asarray(e_dehum_kwh, dtype=np.float64), 0.0)
    m_oa_v = np.maximum(np.asarray(m_oa_kg_s, dtype=np.float64), 0.0)
    m_inf = np.maximum(np.asarray(m_infil_kg_s, dtype=np.float64), 0.0)
    t_out = np.asarray(t_out_c, dtype=np.float64)
    rh_out = np.asarray(rh_out_percent, dtype=np.float64)

    if t_air.ndim == 1:
        # Promote single-hour (N,) inputs to (1, N) cleanly
        t_air = t_air[None, :]
        rh_air = rh_air[None, :]
        w_air = w_air[None, :]
        sh_kwh = sh_kwh[None, :]
        sc_kwh = sc_kwh[None, :]
        zsc_kwh = zsc_kwh[None, :]
        hu_kwh = hu_kwh[None, :]
        de_kwh = de_kwh[None, :]
        m_oa_v = m_oa_v[None, :]
        m_inf = m_inf[None, :]
    if t_out.ndim == 0:
        t_out = np.full((t_air.shape[0],), float(t_out), dtype=np.float64)
    if rh_out.ndim == 0:
        rh_out = np.full((t_air.shape[0],), float(rh_out), dtype=np.float64)

    n_hours, n_zones = t_air.shape
    hv = rom_config.hvac
    cp = float(rom_config.constants.cp_air_j_kg_k)
    dt_sec = float(dt_hours) * 3600.0
    w_to_kwh = float(dt_hours) / 1000.0
    kwh_to_w = 1000.0 / float(dt_hours)

    area = float(total_area_m2) if total_area_m2 is not None else float(sum(z.floor_area_m2 for z in rom_config.zones))

    q_sh = sh_kwh * kwh_to_w
    q_sc = sc_kwh * kwh_to_w
    q_z_cool = zsc_kwh * kwh_to_w
    q_hu = hu_kwh * kwh_to_w
    q_de_tot = de_kwh * kwh_to_w

    # Build exact 5-zone backward-Euler Schur matrices (A_T, A_W) matching MuseumROM
    rom_ref = MuseumROM(rom_config)
    c_a_dt = rom_ref.c_air_np / dt_sec
    c_m_dt = rom_ref.c_mass_np / dt_sec
    d_m = c_m_dt + rom_ref.h_am_np + rom_ref.h_ground_np
    h_am_eff = rom_ref.h_am_np * (1.0 - rom_ref.h_am_np / d_m)

    m_a_dt = rom_ref.m_air_np / dt_sec
    m_b_dt = rom_ref.m_buffer_np / dt_sec
    d_b = m_b_dt + rom_ref.k_ab_np
    k_ab_eff = rom_ref.k_ab_np * (1.0 - rom_ref.k_ab_np / d_b)

    m_oa_tot = m_inf + m_oa_v
    diag_t = (c_a_dt + rom_ref.h_ext_np + h_am_eff)[None, :] + cp * m_oa_tot
    diag_w = (m_a_dt + k_ab_eff)[None, :] + m_oa_tot
    eye = np.eye(n_zones, dtype=np.float64)[None, :, :]
    inv_at = np.linalg.inv(rom_ref.laplacian_t_np[None, :, :] + diag_t[:, :, None] * eye)
    inv_aw = np.linalg.inv(rom_ref.laplacian_w_np[None, :, :] + diag_w[:, :, None] * eye)

    # Target dehumidification humidity ratio & cooling coil apparatus dew point
    if rh_dehum_sp_percent is not None:
        rh_dsp = np.broadcast_to(np.asarray(rh_dehum_sp_percent, dtype=np.float64), (n_hours, n_zones))
        w_dehum_sp = humidity_ratio_from_temp_rh(t_air, rh_dsp, pressure_pa=pressure_pa)
    else:
        rh_dsp = None
        w_dehum_sp = w_air

    t_dp_target = dew_point_from_w(np.maximum(w_dehum_sp, 1.0e-7), pressure_pa=pressure_pa)
    t_coil = t_dp_target - float(hv.coil_approach_dt_c)
    w_coil = humidity_ratio_from_temp_rh(t_coil, 100.0, pressure_pa=pressure_pa)

    # Coincidental sensible-cooling condensation at T_sup_min (exact mirror of rom.py)
    w_out = humidity_ratio_from_temp_rh(t_out, rh_out, pressure_pa=pressure_pa)[:, None]
    if w_air_prev_kg_kg is not None:
        w_air_prev = np.broadcast_to(np.asarray(w_air_prev_kg_kg, dtype=np.float64), (n_hours, n_zones))
    else:
        w_air_prev = np.vstack([w_air[:1], w_air[:-1]]) if n_hours > 1 else w_air

    t_sup_min = float(hv.t_sup_cool_min_c) if hv.t_sup_cool_min_c is not None else 13.0
    h_fg_cond = float(latent_heat_vaporization_j_per_kg(t_sup_min))
    h_fg_coil = latent_heat_vaporization_j_per_kg(t_coil)

    if hv.t_sup_cool_min_c is not None and t_sup_min > -100.0:
        dt_sup_max = np.maximum(t_air - t_sup_min, 0.5)
        m_sup_req = q_z_cool / (cp * dt_sup_max)
        active_cool = (q_sc > 5.0).astype(np.float64)
        m_sup = np.maximum(m_sup_req, m_oa_v * active_cool)
        m_ret = np.maximum(m_sup - m_oa_v, 0.0)
        m_oa_coil = m_sup - m_ret
        t_sup = t_air - q_z_cool / (cp * np.maximum(m_sup, 1.0e-6))
        w_sup_sat = humidity_ratio_from_temp_rh(t_sup, 100.0, pressure_pa=pressure_pa)
        w_mix_cool = (m_oa_coil * w_out + m_ret * w_air_prev) / np.maximum(m_sup, 1.0e-6)
        m_cond_est = active_cool * m_sup * np.maximum(w_mix_cool - w_sup_sat, 0.0)
    else:
        m_cond_est = np.zeros_like(q_sc)

    has_dehum = q_de_tot > 0.0
    m_cond = np.where(has_dehum, np.minimum(m_cond_est, q_de_tot / h_fg_cond), 0.0)
    q_de_exp = np.where(has_dehum, np.maximum(q_de_tot - m_cond * h_fg_cond, 0.0), 0.0)

    # When rh_dehum_sp is known, humidistat-driven explicit dehumidification only activates when
    # room RH reaches within tolerance of rh_dehum_sp (or when sensible cooling is inactive);
    # otherwise latent cooling during sensible cooling with RH well below setpoint is coincidental.
    if rh_dsp is not None:
        hum_active = (rh_air >= rh_dsp - float(humidistat_active_tol_rh)) | (q_sc <= 1.0)
        q_de_exp = np.where(hum_active, q_de_exp, 0.0)
        m_cond = np.where(has_dehum & (~hum_active), q_de_tot / h_fg_cond, m_cond)

    m_de_exp = np.where(has_dehum & (q_de_exp > 0.0), q_de_exp / h_fg_coil, 0.0)
    m_hu = np.where(q_hu > 0.0, q_hu / latent_heat_vaporization_j_per_kg(t_air), 0.0)

    # Reconstruct pre-control free state (t_a_free, w_a_free) identically to MuseumROM
    t_a_free = t_air + np.einsum("tij,tj->ti", inv_at, q_sc - q_sh)
    w_a_free = w_air + np.einsum("tij,tj->ti", inv_aw, m_de_exp - m_hu)

    # Cooling-coil process airflow, subcooling sensible load, and reheat (MODEL.md Sec. 3.2)
    delta_w_coil = np.maximum(w_a_free - w_coil, 0.0) + 2.0e-4
    m_proc = np.where(m_de_exp > 0.0, m_de_exp / delta_w_coil, 0.0)
    delta_t_coil = np.maximum(t_a_free - t_coil, 0.0)

    # Preserve exact EnergyPlus total latent cooling energy when split into explicit + coincidental
    q_dehum_latent = m_de_exp * h_fg_coil + m_cond * h_fg_cond
    q_dehum_sens = np.where(m_de_exp > 0.0, m_proc * cp * delta_t_coil, 0.0)
    q_dehum_coil = q_dehum_latent + q_dehum_sens

    # Strictly zero reheat whenever explicit dehumidification is zero (or total dehumidification is zero)
    q_reheat = np.where(has_dehum & (m_de_exp > 0.0), np.maximum(q_dehum_sens - q_sc, 0.0), 0.0)
    q_extra_sens_cool = np.maximum(q_sc - q_dehum_sens, 0.0)
    q_cool_total = q_dehum_coil + q_extra_sens_cool

    # Terminal electricity using exact tier COP / eta / fan coefficients
    e_cool_elec = (q_cool_total * w_to_kwh) / float(hv.cop_cooling)
    e_heat_elec = (q_sh * w_to_kwh) / float(hv.eta_heating)
    e_reheat_elec = (q_reheat * w_to_kwh) / float(hv.eta_reheat)
    e_hum_elec = (q_hu * w_to_kwh) / float(hv.eta_humidification)
    e_fan_elec = (
        float(hv.fan_w_per_w_sensible)
        * (q_cool_total + q_sh + q_reheat + q_hu)
        * w_to_kwh
    )
    e_total_elec = e_cool_elec + e_heat_elec + e_reheat_elec + e_hum_elec + e_fan_elec

    # Parallel IdealLoads no-reheat reference electricity (exact previous Layer B formula)
    e_ideal_no_reheat = (
        sh_kwh / float(hv.eta_heating)
        + (sc_kwh + de_kwh) / float(hv.cop_cooling)
        + hu_kwh / float(hv.eta_humidification)
        + float(hv.fan_w_per_w_sensible) * (sh_kwh + sc_kwh + hu_kwh + de_kwh)
    )

    total_elec_kwh = float(np.sum(e_total_elec))
    total_reheat_elec_kwh = float(np.sum(e_reheat_elec))
    total_ideal_no_reheat_kwh = float(np.sum(e_ideal_no_reheat))
    reheat_frac_pct = (100.0 * total_reheat_elec_kwh / total_elec_kwh) if total_elec_kwh > 1e-12 else 0.0
    elec_hr_kw = np.sum(e_total_elec, axis=1) / float(dt_hours)

    return ReheatElectricityResult(
        e_cool_elec_kwh=e_cool_elec,
        e_heat_elec_kwh=e_heat_elec,
        e_reheat_elec_kwh=e_reheat_elec,
        e_hum_elec_kwh=e_hum_elec,
        e_fan_elec_kwh=e_fan_elec,
        e_total_elec_kwh=e_total_elec,
        e_ideal_no_reheat_kwh=e_ideal_no_reheat,
        q_reheat_w=q_reheat,
        q_dehum_sens_w=q_dehum_sens,
        q_dehum_coil_w=q_dehum_coil,
        q_cool_total_w=q_cool_total,
        m_dehum_explicit_kg_s=m_de_exp,
        m_cond_coil_kg_s=m_cond,
        total_elec_kwh=total_elec_kwh,
        total_reheat_elec_kwh=total_reheat_elec_kwh,
        total_cool_elec_kwh=float(np.sum(e_cool_elec)),
        total_heat_elec_kwh=float(np.sum(e_heat_elec)),
        total_hum_elec_kwh=float(np.sum(e_hum_elec)),
        total_fan_elec_kwh=float(np.sum(e_fan_elec)),
        total_ideal_no_reheat_elec_kwh=total_ideal_no_reheat_kwh,
        eui_reheat_kwh_m2=total_elec_kwh / area,
        eui_ideal_no_reheat_kwh_m2=total_ideal_no_reheat_kwh / area,
        reheat_eui_kwh_m2=total_reheat_elec_kwh / area,
        reheat_frac_pct=reheat_frac_pct,
        peak_elec_reheat_kw=float(np.max(elec_hr_kw)) if elec_hr_kw.size else 0.0,
    )


def compute_eplus_reheat_electricity(
    ep_res: EnergyPlusResult,
    rom_config: MuseumROMConfig | None = None,
    *,
    pressure_pa: float = STANDARD_ATM_PRESSURE_PA,
    rh_dehum_sp_percent: np.ndarray | float | None = None,
    dt_hours: float = 1.0,
    total_area_m2: float | None = None,
    humidistat_active_tol_rh: float = 0.5,
) -> ReheatElectricityResult:
    """Compute Layer B cooling-coil + reheat terminal electricity from an ``EnergyPlusResult``."""
    cfg = rom_config if rom_config is not None else load_building_tier(ep_res.tier)
    return compute_coil_reheat_from_arrays(
        t_air_c=ep_res.t_air_c,
        rh_air_percent=ep_res.rh_air_percent,
        w_air_kg_kg=ep_res.w_air_kg_kg,
        e_sens_heat_kwh=ep_res.e_sens_heat_kwh,
        e_sens_cool_kwh=ep_res.e_sens_cool_kwh,
        e_zone_sens_cool_kwh=ep_res.e_zone_sens_cool_kwh,
        e_hum_kwh=ep_res.e_hum_kwh,
        e_dehum_kwh=ep_res.e_dehum_kwh,
        m_oa_kg_s=ep_res.m_oa_kg_s,
        m_infil_kg_s=ep_res.m_infil_kg_s,
        t_out_c=ep_res.t_out_c,
        rh_out_percent=ep_res.rh_out_percent,
        rom_config=cfg,
        pressure_pa=pressure_pa,
        rh_dehum_sp_percent=rh_dehum_sp_percent,
        dt_hours=dt_hours,
        total_area_m2=total_area_m2,
        humidistat_active_tol_rh=humidistat_active_tol_rh,
    )
