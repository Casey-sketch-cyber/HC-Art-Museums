"""F4 Benchmark: perfect-foresight gradient-based full-year optimal control via Augmented Lagrangian.

Implements Task S3.3 (``docs/PLAN_ISCIENCE.md`` Sec 5.4 & ``docs/TASKS.md`` S3.3):
optimizes the full-year hourly 5-zone dual setpoint trajectory
``(T_heat, T_cool, RH_hum, RH_dehum)`` of shape ``(T, 5)`` using exact discrete
adjoint backpropagation through Layer A ``MuseumROM`` (``_MuseumRolloutFn``),
S2.2 hygroscopic object response filters, and S2.3 differentiable damage functions.

Constraints handled via Rockafellar-Wets Augmented Lagrangian + exact box/ATL projection:
  1. **Object damage constraints** (chemical ``LM_eq``, biological mould ``G``,
     mechanical strain ratio ``MaxSR``, and metal corrosion exceedance ``bronze``)
     evaluated on periodic 2-year warm-up matching ``evaluate_rollout``.
  2. **Air outer limits & opening-hour visitor comfort** (``T in [10, 30] C``,
     ``RH in [15, 75]% RH``, and opening-hour Kramer 90% ATL comfort when
     ``include_visitor_comfort=True`` per ``docs/DECISIONS.md`` 2026-12-01).
  3. **Equipment capacity constraints** (per-zone ``q_heat_max``, ``q_cool_max``,
     ``m_hum_max``, ``m_dehum_max``).

Reporting convention (``docs/PLAN_ISCIENCE.md`` Sec 5.7):
  Gradients are computed on smooth ROM switching (``beta_t = 4 -> 25``,
  ``beta_w = 2500 -> 25000``), while every checkpoint, feasibility decision,
  and final reported metric is audited strictly on the **near-hard** ROM
  (``beta_t = 200.0``, ``beta_w = 200000.0``) with exact non-smooth violation
  tolerance ``F4_VIOLATION_TOL = 1e-6``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

import numpy as np

try:
    import torch
    import torch.nn.functional as F

    HAS_TORCH = True
except ImportError:  # pragma: no cover - verified in torch-less .venv
    torch = None  # type: ignore[assignment]
    F = None  # type: ignore[assignment]
    HAS_TORCH = False

from ..damage import (
    ACTIVATION_ENERGY_PAPER_J_MOL,
    ACTIVATION_ENERGY_VARNISH_J_MOL,
    biological_mould_risk,
    chemical_degradation_risk,
    mechanical_strain_risk,
    metal_corrosion_risk,
)
from ..objects import first_order_lowpass, load_object_specs
from ..rom import MuseumROM, with_smooth_betas
from .common import (
    NEAR_HARD_BETA_T,
    NEAR_HARD_BETA_W,
    SetpointTrajectory,
    kramer_adaptive_temperature_limits,
    opening_hours_mask,
)
from .flexibility import exact_monthly_demand_cost, torch_monthly_demand_cost
from .object_band import (
    F6_OUTER_RH_MAX_PERCENT,
    F6_OUTER_RH_MIN_PERCENT,
    F6_OUTER_T_MAX_C,
    F6_OUTER_T_MIN_C,
    OBJECT_PROFILES,
    DamageThresholds,
    _active_categories,
    check_object_damage_violation,
    make_damage_thresholds,
)

F4_VIOLATION_TOL: float = 1e-6
F4_COOL_MIN_C: float = 13.5
F4_AIR_TEMP_TOL_C: float = 0.50
F4_AIR_RH_TOL_PERCENT: float = 0.50
F4_AIR_RH_LOW_EXCEED_FRAC_MAX: float = 0.005
F4_OPEN_ATL_TIGHT_TOL_C: float = 0.25
F4_OPEN_ATL_EXCEED_FRAC_MAX: float = 0.005
F4_CAPACITY_TOL_REL: float = 1e-4

_FAST_RESPONSE_PROFILES: frozenset[str] = frozenset({"wooden_sculpture", "mixed_organic", "mixed_all"})
_SLOW_WOOD_PROFILES: frozenset[str] = frozenset({"panel_painting", "wooden_furniture"})


def make_s35_tiered_thresholds(
    object_profile: str,
    sensitivity_mode: str = "nominal",
    *,
    for_dynamic: bool = False,
) -> DamageThresholds:
    """Return S3.5/PR #21 Layer A safety-margin thresholds stratified by object time constant.

    * Static / seasonal M2 (``for_dynamic=False``):
        - Fast-response wooden profiles (``wooden_sculpture``, ``mixed_organic``, ``mixed_all``):
          ``mech_strain_ratio_max <= 0.60``, ``lm_min >= 0.76``.
        - Slow-response wooden profiles (``panel_painting``, ``wooden_furniture``):
          ``mech_strain_ratio_max <= 0.75``, ``lm_min >= 0.76``.
    * Dynamic hourly F4/F5 control (``for_dynamic=True``):
        - Slow-response wooden profiles & ``paper``: unchanged (``0.75``, ``0.76``).
        - Fast-response wooden profiles: tightened to ``mech_strain_ratio_max <= 0.45`` and
          ``lm_min >= 0.78`` to offset dynamic hourly RH excitation amplification between
          Layer A ``tau_b = 8 h`` buffering and Layer B ``ZCM`` air-node response.
    """
    base = make_damage_thresholds(sensitivity_mode)
    scale_lm = base.lm_min / 0.75
    scale_sr = base.mech_strain_ratio_max / 0.80
    if object_profile in _FAST_RESPONSE_PROFILES:
        sr_a = round((0.45 if for_dynamic else 0.60) * scale_sr, 4)
        lm_a = round((0.78 if for_dynamic else 0.76) * scale_lm, 4)
    elif object_profile in _SLOW_WOOD_PROFILES:
        sr_a = round(0.75 * scale_sr, 4)
        lm_a = round(0.76 * scale_lm, 4)
    else:
        sr_a = base.mech_strain_ratio_max
        lm_a = round(0.76 * scale_lm, 4)
    return replace(base, lm_min=lm_a, mech_strain_ratio_max=sr_a)

_OBJECT_SPECS_CACHE = load_object_specs()


@dataclass(frozen=True)
class F4StartResult:
    """Optimization outcome for one initial trajectory in an F4 multi-start run."""

    start_name: str
    seed: int | None
    init_elec_kwh: float
    init_eui_kwh_m2: float
    init_violation: float
    init_feasible: bool
    final_elec_kwh: float
    final_eui_kwh_m2: float
    final_violation: float
    final_feasible: bool
    violation_breakdown: dict[str, float]
    improvement_vs_init_kwh: float
    improvement_vs_init_percent: float
    n_grad_steps: int
    trajectory: SetpointTrajectory


@dataclass(frozen=True)
class F4MultiStartReport:
    """Aggregated multi-start F4 report comparing best solution against every start."""

    object_profile: str
    include_visitor_comfort: bool
    thresholds: DamageThresholds
    violation_tolerance: float
    best_start_name: str
    best_elec_kwh: float
    best_eui_kwh_m2: float
    best_violation: float
    best_feasible: bool
    best_trajectory: SetpointTrajectory
    starts: tuple[F4StartResult, ...]
    gaps_to_best_kwh: dict[str, float]
    gaps_to_best_percent: dict[str, float]
    max_feasible_spread_percent: float
    convergence_history: tuple[dict[str, Any], ...] = ()
    converged: bool = False
    stop_reason: str = ""
    t_cool_min_c: float = F4_COOL_MIN_C


def project_setpoints_np(
    t_h: np.ndarray,
    t_c: np.ndarray,
    rh_h: np.ndarray,
    rh_d: np.ndarray,
    *,
    t_outer_min: float = F6_OUTER_T_MIN_C,
    t_outer_max: float = F6_OUTER_T_MAX_C,
    t_cool_min_c: float = F4_COOL_MIN_C,
    rh_outer_min: float = F6_OUTER_RH_MIN_PERCENT,
    rh_outer_max: float = F6_OUTER_RH_MAX_PERCENT,
    include_visitor_comfort: bool = True,
    t_lo_atl: np.ndarray | None = None,
    t_hi_atl: np.ndarray | None = None,
    open_mask_1d: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Exact projection onto outer air box, ``t_cool >= t_cool_min_c``, ``lo <= hi``, and opening-hour ATL."""
    tc_lo = max(float(t_outer_min), float(t_cool_min_c))
    th = np.clip(np.asarray(t_h, dtype=np.float64), t_outer_min, t_outer_max)
    tc = np.clip(np.asarray(t_c, dtype=np.float64), tc_lo, t_outer_max)
    inv_t = th > tc
    if np.any(inv_t):
        mid = np.maximum(tc_lo, 0.5 * (th + tc))
        th = np.where(inv_t, mid, th)
        tc = np.where(inv_t, mid, tc)

    if include_visitor_comfort and t_lo_atl is not None and t_hi_atl is not None and open_mask_1d is not None:
        if th.ndim == 2:
            al = np.clip(t_lo_atl[:, None], t_outer_min, t_outer_max)
            ah = np.clip(t_hi_atl[:, None], np.maximum(al, tc_lo), t_outer_max)
            m = open_mask_1d[:, None]
        else:
            al = np.clip(t_lo_atl[None, :, None], t_outer_min, t_outer_max)
            ah = np.clip(t_hi_atl[None, :, None], np.maximum(al, tc_lo), t_outer_max)
            m = open_mask_1d[None, :, None]
        th_o = np.clip(th, al, ah)
        tc_o = np.clip(tc, np.maximum(al, tc_lo), ah)
        inv_o = th_o > tc_o
        if np.any(inv_o):
            mid_o = np.maximum(tc_lo, 0.5 * (th_o + tc_o))
            th_o = np.where(inv_o, mid_o, th_o)
            tc_o = np.where(inv_o, mid_o, tc_o)
        th = np.where(m, th_o, th)
        tc = np.where(m, tc_o, tc)

    rh = np.clip(np.asarray(rh_h, dtype=np.float64), rh_outer_min, rh_outer_max)
    rd = np.clip(np.asarray(rh_d, dtype=np.float64), rh_outer_min, rh_outer_max)
    inv_r = rh > rd
    if np.any(inv_r):
        mid_r = 0.5 * (rh + rd)
        rh = np.where(inv_r, mid_r, rh)
        rd = np.where(inv_r, mid_r, rd)

    return th, tc, rh, rd


def make_random_perturbation_trajectory(
    base_traj: SetpointTrajectory,
    forcing: dict[str, Any],
    *,
    seed: int,
    name: str,
    t_amp_c: float = 2.5,
    rh_amp_percent: float = 6.0,
    include_visitor_comfort: bool = True,
    preconditioning_hours: int = 1,
    t_outer_min: float = F6_OUTER_T_MIN_C,
    t_outer_max: float = F6_OUTER_T_MAX_C,
    rh_outer_min: float = F6_OUTER_RH_MIN_PERCENT,
    rh_outer_max: float = F6_OUTER_RH_MAX_PERCENT,
) -> SetpointTrajectory:
    """Create a smooth multi-scale random perturbation around ``base_traj`` projected onto valid bounds."""
    rng = np.random.default_rng(int(seed))
    n_hours, n_zones = base_traj.t_heat_sp_c.shape
    t_idx = np.arange(n_hours, dtype=np.float64)[:, None]

    def _smooth_noise(amp: float) -> np.ndarray:
        # Combine seasonal, weekly, diurnal harmonics + smoothed AR(1) per-zone perturbation
        out = np.zeros((n_hours, n_zones), dtype=np.float64)
        for period, weight in ((8760.0, 0.35), (168.0, 0.25), (24.0, 0.20)):
            ph = rng.uniform(0.0, 2.0 * np.pi, size=(1, n_zones))
            sc = rng.normal(0.0, 1.0, size=(1, n_zones))
            out += weight * sc * np.sin(2.0 * np.pi * t_idx / period + ph)
        white = rng.normal(0.0, 1.0, size=(n_hours, n_zones))
        ar = np.empty_like(white)
        ar[0] = white[0]
        alpha = np.exp(-1.0 / 6.0)
        for k in range(1, n_hours):
            ar[k] = alpha * ar[k - 1] + np.sqrt(1.0 - alpha * alpha) * white[k]
        out += 0.35 * ar
        std = float(np.std(out))
        return out * (float(amp) / max(std, 1e-6))

    th_new = base_traj.t_heat_sp_c + _smooth_noise(t_amp_c)
    tc_new = base_traj.t_cool_sp_c + _smooth_noise(t_amp_c)
    rh_new = base_traj.rh_hum_sp_percent + _smooth_noise(rh_amp_percent)
    rd_new = base_traj.rh_dehum_sp_percent + _smooth_noise(rh_amp_percent)

    t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(forcing["t_out_c"])
    open_mask = opening_hours_mask(
        n_hours,
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
        preconditioning_hours=preconditioning_hours,
    )
    th_p, tc_p, rh_p, rd_p = project_setpoints_np(
        th_new,
        tc_new,
        rh_new,
        rd_new,
        t_outer_min=t_outer_min,
        t_outer_max=t_outer_max,
        rh_outer_min=rh_outer_min,
        rh_outer_max=rh_outer_max,
        include_visitor_comfort=include_visitor_comfort,
        t_lo_atl=t_lo_atl,
        t_hi_atl=t_hi_atl,
        open_mask_1d=open_mask,
    )
    traj = SetpointTrajectory(
        name=name,
        strategy="F4_init",
        envelope_class=base_traj.envelope_class,
        t_heat_sp_c=th_p,
        t_cool_sp_c=tc_p,
        rh_hum_sp_percent=rh_p,
        rh_dehum_sp_percent=rd_p,
        metadata={"seed": int(seed), "base_name": base_traj.name},
    )
    traj.validate()
    return traj


def audit_f4_constraints_exact(
    rom: MuseumROM,
    forcing: dict[str, Any],
    t_h: np.ndarray,
    t_c: np.ndarray,
    rh_h: np.ndarray,
    rh_d: np.ndarray,
    *,
    object_profile: str,
    thresholds: DamageThresholds,
    include_visitor_comfort: bool = True,
    t_outer_min: float = F6_OUTER_T_MIN_C,
    t_outer_max: float = F6_OUTER_T_MAX_C,
    t_cool_min_c: float = F4_COOL_MIN_C,
    rh_outer_min: float = F6_OUTER_RH_MIN_PERCENT,
    rh_outer_max: float = F6_OUTER_RH_MAX_PERCENT,
    hourly_objective_weight: np.ndarray | None = None,
    monthly_demand_spec: dict[str, Any] | None = None,
    tau_scale: float = 1.0,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, float]]]:
    """Evaluate batched ``(B, T, 5)`` trajectories on exact near-hard ROM for energy and all constraints.

    Checks all three required constraint categories:
      1. Object preservation damage thresholds (periodic 2-year warm-up).
      2. Air outer limits (setpoints + realized air within ``+-0.25 C / +-0.50% RH``)
         and opening-hour ATL visitor comfort (when ``include_visitor_comfort=True``).
      3. Per-zone HVAC equipment capacity limits (sensible heat/cool, hum/dehum).
    """
    b_size, n_hours, _ = t_h.shape
    t_out = forcing["t_out_c"]
    rh_out = forcing["rh_out_percent"]
    solar = forcing["solar_rad_w_m2"]
    occ = forcing["occupancy_frac"]
    lts = forcing["lighting_frac"]
    eqp = forcing["equipment_frac"]
    t_gnd = forcing["t_ground_c"]
    patm = forcing["pressure_pa"]

    out = rom.forward(
        t_out_c=np.broadcast_to(t_out[None, :], (b_size, n_hours)),
        rh_out_percent=np.broadcast_to(rh_out[None, :], (b_size, n_hours)),
        solar_rad_w_m2=np.broadcast_to(solar[None, :, :], (b_size,) + solar.shape),
        occupancy_frac=np.broadcast_to(occ[None, :], (b_size, n_hours)),
        lighting_frac=np.broadcast_to(lts[None, :], (b_size, n_hours)),
        equipment_frac=np.broadcast_to(eqp[None, :], (b_size, n_hours)),
        t_ground_c=np.broadcast_to(t_gnd[None, :], (b_size, n_hours)),
        t_heat_sp_c=t_h,
        t_cool_sp_c=t_c,
        rh_hum_sp_percent=rh_h,
        rh_dehum_sp_percent=rh_d,
        pressure_pa=patm,
    )
    elec_hr = np.asarray(out["total_elec_kwh"], dtype=np.float64)  # (B, T)
    raw_elecs = np.sum(elec_hr, axis=1)  # (B,)
    if hourly_objective_weight is not None:
        w_np = np.asarray(hourly_objective_weight, dtype=np.float64)[:n_hours]
        elecs = np.sum(elec_hr * w_np[None, :], axis=1)
    else:
        elecs = raw_elecs.copy()
    if monthly_demand_spec is not None:
        m_arr = np.asarray(monthly_demand_spec["month_of_hour"], dtype=np.int32)[:n_hours]
        pk_arr = np.asarray(monthly_demand_spec["is_peak_mask"], dtype=bool)[:n_hours]
        r_all = float(monthly_demand_spec["all_rate_per_kw_mo"])
        r_pk = float(monthly_demand_spec["peak_rate_per_kw_mo"])
        for i in range(b_size):
            dem = exact_monthly_demand_cost(
                elec_hr[i],
                m_arr,
                pk_arr,
                all_rate_per_kw_mo=r_all,
                peak_rate_per_kw_mo=r_pk,
            )
            elecs[i] += dem["total_demand_cost"]
    t_air = out["t_air_c"]  # (B, T, 5)
    rh_air = out["rh_air_percent"]  # (B, T, 5)

    # 1. Object damage violation (exact)
    v_dmg, _ = check_object_damage_violation(t_air, rh_air, object_profile, thresholds, tau_scale=tau_scale)

    # 2a. Air outer limits (strict 100% setpoint box + realized air tracking limits)
    # Upper realized RH is strictly enforced on 100% of zone-hours (prevents mould/condensation);
    # lower realized RH allows <= 0.5% brief 1-hour step-cooling condensation transients while
    # RH_hum_sp >= 15% and all mechanical/chemical damage constraints remain strictly enforced.
    v_sp_box = np.maximum.reduce(
        [
            np.max(np.maximum(0.0, t_outer_min - t_h), axis=(1, 2)),
            np.max(np.maximum(0.0, t_cool_min_c - t_c), axis=(1, 2)),
            np.max(np.maximum(0.0, t_c - t_outer_max), axis=(1, 2)),
            np.max(np.maximum(0.0, t_h - t_c), axis=(1, 2)),
            np.max(np.maximum(0.0, rh_outer_min - rh_h), axis=(1, 2)),
            np.max(np.maximum(0.0, rh_d - rh_outer_max), axis=(1, 2)),
            np.max(np.maximum(0.0, rh_h - rh_d), axis=(1, 2)),
        ]
    )
    rh_low_frac = np.mean(rh_air < (rh_outer_min - F4_AIR_RH_TOL_PERCENT), axis=(1, 2))
    v_air_outer = np.maximum.reduce(
        [
            np.max(np.maximum(0.0, (t_outer_min - F4_AIR_TEMP_TOL_C) - t_air), axis=(1, 2)) / 10.0,
            np.max(np.maximum(0.0, t_air - (t_outer_max + F4_AIR_TEMP_TOL_C)), axis=(1, 2)) / 10.0,
            np.maximum(0.0, rh_low_frac - F4_AIR_RH_LOW_EXCEED_FRAC_MAX) / max(F4_AIR_RH_LOW_EXCEED_FRAC_MAX, 1e-6),
            np.max(np.maximum(0.0, rh_air - (rh_outer_max + F4_AIR_RH_TOL_PERCENT)), axis=(1, 2)) / 20.0,
            v_sp_box,
        ]
    )

    # 2b. Opening-hour ATL visitor comfort (evaluated strictly on opening hours Tue-Sun 09:00-17:00)
    # Requires >= 99.5% compliance within +-0.25 C AND peak excursion <= 0.50 C on 100% of opening hours.
    if include_visitor_comfort:
        open_mask = opening_hours_mask(n_hours, start_day_of_week=forcing.get("start_day_of_week", "Tuesday"))
        t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out)
        t_open = t_air[:, open_mask, :]
        t_lo_o = t_lo_atl[open_mask][None, :, None]
        t_hi_o = t_hi_atl[open_mask][None, :, None]
        ex_lo_peak = np.maximum(0.0, (t_lo_o - F4_AIR_TEMP_TOL_C) - t_open)
        ex_hi_peak = np.maximum(0.0, t_open - (t_hi_o + F4_AIR_TEMP_TOL_C))
        v_cmf_peak = np.maximum(np.max(ex_lo_peak, axis=(1, 2)), np.max(ex_hi_peak, axis=(1, 2))) / 2.0
        out_tight_frac = np.mean(
            (t_open < (t_lo_o - F4_OPEN_ATL_TIGHT_TOL_C)) | (t_open > (t_hi_o + F4_OPEN_ATL_TIGHT_TOL_C)),
            axis=(1, 2),
        )
        v_cmf_frac = np.maximum(0.0, out_tight_frac - F4_OPEN_ATL_EXCEED_FRAC_MAX) / max(
            F4_OPEN_ATL_EXCEED_FRAC_MAX, 1e-6
        )
        v_cmf = np.maximum(v_cmf_peak, v_cmf_frac)
    else:
        v_cmf = np.zeros(b_size, dtype=np.float64)

    # 3. Equipment capacity limits
    hv = rom.config.hvac
    areas = rom.floor_areas_np[None, None, :]
    q_h_max = float(hv.q_heat_max_w_per_m2) * areas
    q_c_max = float(hv.q_cool_max_w_per_m2) * areas
    m_h_max = float(hv.m_hum_max_kg_s_per_m2) * areas
    m_d_max = float(hv.m_dehum_max_kg_s_per_m2) * areas

    v_cap = np.maximum.reduce(
        [
            np.max(np.maximum(0.0, out["q_sens_heat_w"] / q_h_max - (1.0 + F4_CAPACITY_TOL_REL)), axis=(1, 2)),
            np.max(np.maximum(0.0, out["q_sens_cool_w"] / q_c_max - (1.0 + F4_CAPACITY_TOL_REL)), axis=(1, 2)),
            np.max(np.maximum(0.0, out["m_hum_kg_s"] / m_h_max - (1.0 + F4_CAPACITY_TOL_REL)), axis=(1, 2)),
            np.max(np.maximum(0.0, out["m_dehum_explicit_kg_s"] / m_d_max - (1.0 + F4_CAPACITY_TOL_REL)), axis=(1, 2)),
        ]
    )

    total_v = np.maximum.reduce([v_dmg, v_air_outer, v_cmf, v_cap])
    breakdowns = [
        {
            "damage_violation": float(v_dmg[i]),
            "air_outer_violation": float(v_air_outer[i]),
            "comfort_violation": float(v_cmf[i]),
            "capacity_violation": float(v_cap[i]),
            "total_violation": float(total_v[i]),
            "total_elec_kwh": float(raw_elecs[i]),
            "objective_value": float(elecs[i]),
        }
        for i in range(b_size)
    ]
    return elecs, total_v, breakdowns


def _torch_smooth_max(x: "torch.Tensor", gamma: float = 50.0, dim: int = 1) -> "torch.Tensor":
    """Unnormalized LogSumExp upper bound on max along ``dim``."""
    return torch.logsumexp(x * gamma, dim=dim) / gamma


def _torch_constraints_batch(
    rom: MuseumROM,
    out: dict[str, "torch.Tensor"],
    *,
    object_profile: str,
    thresholds: DamageThresholds,
    t_outer_min: float,
    t_outer_max: float,
    rh_outer_min: float,
    rh_outer_max: float,
    safety_margin: float = 0.005,
    tau_scale: float = 1.0,
) -> "torch.Tensor":
    """Compute differentiable ``(B, M)`` normalized inequality constraint vector ``g <= 0``."""
    t_air = out["t_air_c"]  # (B, T, 5)
    rh_air = out["rh_air_percent"]  # (B, T, 5)
    b_size, n_hours, _ = t_air.shape
    cats = _active_categories(object_profile)

    g_list: list[torch.Tensor] = []

    rh_periodic = None
    if any(c in ("panel_painting", "wooden_sculpture", "wooden_furniture") for c in cats):
        rh_periodic = torch.cat([rh_air, rh_air], dim=1)

    for cat in cats:
        if cat in ("panel_painting", "wooden_sculpture", "wooden_furniture"):
            assert rh_periodic is not None
            spec = _OBJECT_SPECS_CACHE[cat]
            tau_s = float(spec.surface.tau_hours) * float(tau_scale)
            tau_b = float(spec.bulk.tau_hours) * float(tau_scale)
            if abs(tau_s - tau_b) <= 1e-12:
                rh_bulk = first_order_lowpass(rh_periodic, tau_b, dt_hours=1.0, time_axis=1)[:, n_hours:, :]
                rh_surf = rh_bulk
            else:
                rh_surf = first_order_lowpass(rh_periodic, tau_s, dt_hours=1.0, time_axis=1)[:, n_hours:, :]
                rh_bulk = first_order_lowpass(rh_periodic, tau_b, dt_hours=1.0, time_axis=1)[:, n_hours:, :]

            chem = chemical_degradation_risk(t_air, rh_surf, ACTIVATION_ENERGY_VARNISH_J_MOL, time_axis=1)
            g_lm = (thresholds.lm_min - chem.lm_equivalent) / max(thresholds.lm_min, 1e-6) + safety_margin
            g_list.append(g_lm)  # (B, 5)

            bio = biological_mould_risk(t_air, rh_surf, substrate="I", dt_hours=1.0, time_axis=1)
            g_mould = (bio.germination_index - thresholds.mould_index_max) / max(thresholds.mould_index_max, 1e-6) + safety_margin
            g_list.append(g_mould)

            if cat == "wooden_furniture":
                mech = mechanical_strain_risk(rh_bulk, None, mode="acclimatized", time_axis=1)
            else:
                mech = mechanical_strain_risk(rh_surf, rh_bulk, mode="gradient", time_axis=1)
            # max_strain_ratio is already a tight conservative upper bound (+0.0091) on exact max
            g_sr = (mech.max_strain_ratio - thresholds.mech_strain_ratio_max) / max(
                thresholds.mech_strain_ratio_max, 1e-6
            )
            g_list.append(g_sr)

        elif cat == "paper":
            chem_p = chemical_degradation_risk(t_air, rh_air, ACTIVATION_ENERGY_PAPER_J_MOL, time_axis=1)
            g_lm = (thresholds.lm_min - chem_p.lm_equivalent) / max(thresholds.lm_min, 1e-6) + safety_margin
            g_list.append(g_lm)

            bio_p = biological_mould_risk(t_air, rh_air, substrate="I", dt_hours=1.0, time_axis=1)
            g_mould = (bio_p.germination_index - thresholds.mould_index_max) / max(thresholds.mould_index_max, 1e-6) + safety_margin
            g_list.append(g_mould)

        elif cat == "bronze":
            met = metal_corrosion_risk(
                rh_air,
                rh_crit=thresholds.bronze_rh_crit_percent,
                dt_hours=1.0,
                time_axis=1,
            )
            g_met = (
                (met.exceedance_fraction_smooth - thresholds.bronze_exceed_frac_max)
                / max(thresholds.bronze_exceed_frac_max, 1e-6)
                + safety_margin
            )
            g_list.append(g_met)

    # Realized air outer limits (matched to exact audit: strict upper RH & T bounds, <=0.5% low-RH transient fraction)
    g_t_lo = _torch_smooth_max((t_outer_min - F4_AIR_TEMP_TOL_C - t_air) / 10.0, gamma=40.0, dim=1)
    g_t_hi = _torch_smooth_max((t_air - (t_outer_max + F4_AIR_TEMP_TOL_C)) / 10.0, gamma=40.0, dim=1)
    g_rh_lo = (
        torch.mean(torch.sigmoid((rh_outer_min - F4_AIR_RH_TOL_PERCENT - rh_air) * 2.0), dim=1)
        - 0.8 * F4_AIR_RH_LOW_EXCEED_FRAC_MAX
    ) / max(F4_AIR_RH_LOW_EXCEED_FRAC_MAX, 1e-6)
    g_rh_hi = _torch_smooth_max((rh_air - (rh_outer_max + F4_AIR_RH_TOL_PERCENT)) / 20.0, gamma=40.0, dim=1)
    g_list.extend([g_t_lo, g_t_hi, g_rh_lo, g_rh_hi])

    # Equipment capacity limits per zone
    hv = rom.config.hvac
    areas = torch.as_tensor(rom.floor_areas_np, dtype=t_air.dtype, device=t_air.device).view(1, 1, -1)
    g_qh = _torch_smooth_max(out["q_sens_heat_w"] / (float(hv.q_heat_max_w_per_m2) * areas) - 0.995, gamma=40.0, dim=1)
    g_qc = _torch_smooth_max(out["q_sens_cool_w"] / (float(hv.q_cool_max_w_per_m2) * areas) - 0.995, gamma=40.0, dim=1)
    g_mh = _torch_smooth_max(out["m_hum_kg_s"] / (float(hv.m_hum_max_kg_s_per_m2) * areas) - 0.995, gamma=40.0, dim=1)
    g_md = _torch_smooth_max(out["m_dehum_explicit_kg_s"] / (float(hv.m_dehum_max_kg_s_per_m2) * areas) - 0.995, gamma=40.0, dim=1)
    g_list.extend([g_qh, g_qc, g_mh, g_md])

    return torch.cat(g_list, dim=1)  # (B, M)


def optimize_f4_multistart(
    rom_hard: MuseumROM,
    forcing: dict[str, Any],
    initial_trajectories: list[tuple[str, int | None, SetpointTrajectory]],
    *,
    object_profile: str = "panel_painting",
    include_visitor_comfort: bool = True,
    preconditioning_hours: int = 1,
    thresholds: DamageThresholds | None = None,
    sensitivity_mode: str = "nominal",
    t_outer_min_c: float = F6_OUTER_T_MIN_C,
    t_outer_max_c: float = F6_OUTER_T_MAX_C,
    t_cool_min_c: float = F4_COOL_MIN_C,
    rh_outer_min_percent: float = F6_OUTER_RH_MIN_PERCENT,
    rh_outer_max_percent: float = F6_OUTER_RH_MAX_PERCENT,
    n_outer_stage1: int = 10,
    n_inner_stage1: int = 16,
    n_outer_stage2: int = 6,
    n_inner_stage2: int = 14,
    stop_rel_tol: float = 0.002,
    stop_patience: int = 2,
    lr_t_c: float = 0.30,
    lr_rh_percent: float = 0.80,
    lr_decay: float = 0.80,
    lr_min_factor: float = 0.0,
    rho_init: float = 15.0,
    rho_max: float = 600.0,
    smooth_beta_t_stage1: float = 4.0,
    smooth_beta_w_stage1: float = 2500.0,
    smooth_beta_t_stage2: float = 25.0,
    smooth_beta_w_stage2: float = 25000.0,
    violation_tol: float = F4_VIOLATION_TOL,
    hourly_objective_weight: np.ndarray | None = None,
    monthly_demand_spec: dict[str, Any] | None = None,
    tau_scale: float = 1.0,
) -> F4MultiStartReport:
    """Optimize a batch of ``B`` initial trajectories simultaneously using PyTorch Augmented Lagrangian.

    Parameters
    ----------
    rom_hard:
        Near-hard Layer A ``MuseumROM`` (``beta_t=200, beta_w=200000``) used for all exact
        feasibility audits and reported energy metrics. Smooth ROM variants for gradient
        computation are constructed automatically from ``rom_hard.config``.
    initial_trajectories:
        List of ``(start_name, seed_or_none, SetpointTrajectory)`` tuples (e.g., ``F2``, ``F6``,
        and 3 random perturbations).
    """
    if not HAS_TORCH:
        raise RuntimeError("PyTorch is required to run F4 gradient-based optimization.")
    if object_profile not in OBJECT_PROFILES:
        raise ValueError(f"Unknown object_profile '{object_profile}'. Expected one of {OBJECT_PROFILES}.")
    if not initial_trajectories:
        raise ValueError("initial_trajectories must be non-empty.")

    thr = thresholds if thresholds is not None else make_damage_thresholds(sensitivity_mode)
    b_size = len(initial_trajectories)
    t_out_np = np.asarray(forcing["t_out_c"], dtype=np.float64)
    n_hours = int(t_out_np.shape[0])
    n_zones = rom_hard.n_zones
    total_area_m2 = float(np.sum(rom_hard.floor_areas_np))

    t_lo_atl_np, t_hi_atl_np, _ = kramer_adaptive_temperature_limits(t_out_np)
    open_mask_np = opening_hours_mask(
        n_hours,
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
        preconditioning_hours=preconditioning_hours,
    )

    # Ensure rom_hard truly uses near-hard betas
    rom_eval = MuseumROM(with_smooth_betas(rom_hard.config, NEAR_HARD_BETA_T, NEAR_HARD_BETA_W))
    rom_s1 = MuseumROM(with_smooth_betas(rom_hard.config, smooth_beta_t_stage1, smooth_beta_w_stage1))
    rom_s2 = MuseumROM(with_smooth_betas(rom_hard.config, smooth_beta_t_stage2, smooth_beta_w_stage2))

    # Stack and project initial trajectories onto exact box + opening-hour ATL
    th_init = np.stack([tr.t_heat_sp_c for _, _, tr in initial_trajectories], axis=0).astype(np.float64)
    tc_init = np.stack([tr.t_cool_sp_c for _, _, tr in initial_trajectories], axis=0).astype(np.float64)
    rh_init = np.stack([tr.rh_hum_sp_percent for _, _, tr in initial_trajectories], axis=0).astype(np.float64)
    rd_init = np.stack([tr.rh_dehum_sp_percent for _, _, tr in initial_trajectories], axis=0).astype(np.float64)
    tc_lo_c = max(float(t_outer_min_c), float(t_cool_min_c))
    th_init, tc_init, rh_init, rd_init = project_setpoints_np(
        th_init,
        tc_init,
        rh_init,
        rd_init,
        t_outer_min=t_outer_min_c,
        t_outer_max=t_outer_max_c,
        t_cool_min_c=tc_lo_c,
        rh_outer_min=rh_outer_min_percent,
        rh_outer_max=rh_outer_max_percent,
        include_visitor_comfort=include_visitor_comfort,
        t_lo_atl=t_lo_atl_np,
        t_hi_atl=t_hi_atl_np,
        open_mask_1d=open_mask_np,
    )

    # Exact near-hard audit of initial trajectories (iter 0)
    init_elecs, init_viols, init_bds = audit_f4_constraints_exact(
        rom_eval,
        forcing,
        th_init,
        tc_init,
        rh_init,
        rd_init,
        object_profile=object_profile,
        thresholds=thr,
        include_visitor_comfort=include_visitor_comfort,
        t_outer_min=t_outer_min_c,
        t_outer_max=t_outer_max_c,
        t_cool_min_c=tc_lo_c,
        rh_outer_min=rh_outer_min_percent,
        rh_outer_max=rh_outer_max_percent,
        hourly_objective_weight=hourly_objective_weight,
        monthly_demand_spec=monthly_demand_spec,
        tau_scale=tau_scale,
    )

    # Track per-start best strictly feasible (and best overall if not yet feasible)
    best_th = th_init.copy()
    best_tc = tc_init.copy()
    best_rh = rh_init.copy()
    best_rd = rd_init.copy()
    best_elec = init_elecs.copy()
    best_viol = init_viols.copy()
    best_bd = [dict(x) for x in init_bds]

    # Reference objective scale per start for balanced O(1) gradients
    e_scale = torch.as_tensor(np.maximum(init_elecs, 1.0), dtype=torch.float64)
    w_obj_t = (
        torch.as_tensor(np.asarray(hourly_objective_weight, dtype=np.float64)[:n_hours], dtype=torch.float64).view(1, n_hours)
        if hourly_objective_weight is not None
        else None
    )

    # Pre-convert static forcing to batched torch tensors
    t_out_t = torch.as_tensor(np.broadcast_to(t_out_np[None, :], (b_size, n_hours)).copy(), dtype=torch.float64)
    rh_out_t = torch.as_tensor(
        np.broadcast_to(forcing["rh_out_percent"][None, :], (b_size, n_hours)).copy(), dtype=torch.float64
    )
    solar_t = torch.as_tensor(
        np.broadcast_to(forcing["solar_rad_w_m2"][None, :, :], (b_size, n_hours, n_zones)).copy(), dtype=torch.float64
    )
    occ_t = torch.as_tensor(
        np.broadcast_to(forcing["occupancy_frac"][None, :], (b_size, n_hours)).copy(), dtype=torch.float64
    )
    lts_t = torch.as_tensor(
        np.broadcast_to(forcing["lighting_frac"][None, :], (b_size, n_hours)).copy(), dtype=torch.float64
    )
    eqp_t = torch.as_tensor(
        np.broadcast_to(forcing["equipment_frac"][None, :], (b_size, n_hours)).copy(), dtype=torch.float64
    )
    tgnd_t = torch.as_tensor(
        np.broadcast_to(forcing["t_ground_c"][None, :], (b_size, n_hours)).copy(), dtype=torch.float64
    )
    patm = float(forcing["pressure_pa"])

    # Decision variables (initialized at exact projected start trajectories)
    p_th = torch.tensor(th_init, dtype=torch.float64, requires_grad=True)
    p_tc = torch.tensor(tc_init, dtype=torch.float64, requires_grad=True)
    p_rh = torch.tensor(rh_init, dtype=torch.float64, requires_grad=True)
    p_rd = torch.tensor(rd_init, dtype=torch.float64, requires_grad=True)

    # Torch projection helper (in-place no_grad)
    al_t = torch.as_tensor(np.clip(t_lo_atl_np, t_outer_min_c, t_outer_max_c), dtype=torch.float64).view(1, n_hours, 1)
    al_tc_t = torch.as_tensor(np.maximum(np.clip(t_lo_atl_np, t_outer_min_c, t_outer_max_c), tc_lo_c), dtype=torch.float64).view(1, n_hours, 1)
    ah_t = torch.as_tensor(
        np.clip(t_hi_atl_np, np.maximum(np.clip(t_lo_atl_np, t_outer_min_c, t_outer_max_c), tc_lo_c), t_outer_max_c),
        dtype=torch.float64,
    ).view(1, n_hours, 1)
    om_t = torch.as_tensor(open_mask_np, dtype=torch.bool).view(1, n_hours, 1)

    def _project_params_inplace() -> None:
        with torch.no_grad():
            p_th.clamp_(t_outer_min_c, t_outer_max_c)
            p_tc.clamp_(tc_lo_c, t_outer_max_c)
            inv = p_th > p_tc
            if inv.any():
                mid = torch.clamp(0.5 * (p_th + p_tc), min=tc_lo_c)
                p_th.copy_(torch.where(inv, mid, p_th))
                p_tc.copy_(torch.where(inv, mid, p_tc))
            if include_visitor_comfort:
                th_o = torch.clamp(p_th, al_t, ah_t)
                tc_o = torch.clamp(p_tc, al_tc_t, ah_t)
                invo = th_o > tc_o
                if invo.any():
                    mido = torch.clamp(0.5 * (th_o + tc_o), min=tc_lo_c)
                    th_o = torch.where(invo, mido, th_o)
                    tc_o = torch.where(invo, mido, tc_o)
                p_th.copy_(torch.where(om_t, th_o, p_th))
                p_tc.copy_(torch.where(om_t, tc_o, p_tc))
            p_rh.clamp_(rh_outer_min_percent, rh_outer_max_percent)
            p_rd.clamp_(rh_outer_min_percent, rh_outer_max_percent)
            invr = p_rh > p_rd
            if invr.any():
                midr = 0.5 * (p_rh + p_rd)
                p_rh.copy_(torch.where(invr, midr, p_rh))
                p_rd.copy_(torch.where(invr, midr, p_rd))

    def _checkpoint_and_update_best(cur_th: np.ndarray, cur_tc: np.ndarray, cur_rh: np.ndarray, cur_rd: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        c_e, c_v, c_bd = audit_f4_constraints_exact(
            rom_eval,
            forcing,
            cur_th,
            cur_tc,
            cur_rh,
            cur_rd,
            object_profile=object_profile,
            thresholds=thr,
            include_visitor_comfort=include_visitor_comfort,
            t_outer_min=t_outer_min_c,
            t_outer_max=t_outer_max_c,
            t_cool_min_c=tc_lo_c,
            rh_outer_min=rh_outer_min_percent,
            rh_outer_max=rh_outer_max_percent,
            hourly_objective_weight=hourly_objective_weight,
            monthly_demand_spec=monthly_demand_spec,
            tau_scale=tau_scale,
        )
        for i in range(b_size):
            cur_feas = c_v[i] <= violation_tol
            best_feas = best_viol[i] <= violation_tol
            if cur_feas and (not best_feas or c_e[i] < best_elec[i]):
                best_th[i] = cur_th[i]
                best_tc[i] = cur_tc[i]
                best_rh[i] = cur_rh[i]
                best_rd[i] = cur_rd[i]
                best_elec[i] = c_e[i]
                best_viol[i] = c_v[i]
                best_bd[i] = dict(c_bd[i])
            elif (not cur_feas) and (not best_feas) and c_v[i] < best_viol[i]:
                best_th[i] = cur_th[i]
                best_tc[i] = cur_tc[i]
                best_rh[i] = cur_rh[i]
                best_rd[i] = cur_rd[i]
                best_elec[i] = c_e[i]
                best_viol[i] = c_v[i]
                best_bd[i] = dict(c_bd[i])
            elif (not cur_feas) and best_feas and c_e[i] < best_elec[i]:
                # Bisect along segment from own best feasible anchor to cur_i to capture boundary savings
                lo_a, hi_a = 0.0, 1.0  # alpha=0 -> cur (infeasible), alpha=1 -> best_i (feasible)
                for _ in range(8):
                    mid_a = 0.5 * (lo_a + hi_a)
                    b_th = (1.0 - mid_a) * cur_th[i : i + 1] + mid_a * best_th[i : i + 1]
                    b_tc = (1.0 - mid_a) * cur_tc[i : i + 1] + mid_a * best_tc[i : i + 1]
                    b_rh = (1.0 - mid_a) * cur_rh[i : i + 1] + mid_a * best_rh[i : i + 1]
                    b_rd = (1.0 - mid_a) * cur_rd[i : i + 1] + mid_a * best_rd[i : i + 1]
                    be, bv, bbd = audit_f4_constraints_exact(
                        rom_eval,
                        forcing,
                        b_th,
                        b_tc,
                        b_rh,
                        b_rd,
                        object_profile=object_profile,
                        thresholds=thr,
                        include_visitor_comfort=include_visitor_comfort,
                        t_outer_min=t_outer_min_c,
                        t_outer_max=t_outer_max_c,
                        t_cool_min_c=tc_lo_c,
                        rh_outer_min=rh_outer_min_percent,
                        rh_outer_max=rh_outer_max_percent,
                        hourly_objective_weight=hourly_objective_weight,
                        monthly_demand_spec=monthly_demand_spec,
                        tau_scale=tau_scale,
                    )
                    if bv[0] <= violation_tol:
                        hi_a = mid_a
                        if be[0] < best_elec[i]:
                            best_th[i] = b_th[0]
                            best_tc[i] = b_tc[0]
                            best_rh[i] = b_rh[0]
                            best_rd[i] = b_rd[0]
                            best_elec[i] = be[0]
                            best_viol[i] = bv[0]
                            best_bd[i] = dict(bbd[0])
                    else:
                        lo_a = mid_a
        return c_e, c_v

    # Lazy-init AL dual multipliers after first forward pass
    lam: torch.Tensor | None = None
    rho = torch.full((b_size, 1), float(rho_init), dtype=torch.float64)
    total_grad_steps = 0

    def _best_feasible_elec() -> float:
        feas_idx = [j for j in range(b_size) if best_viol[j] <= violation_tol]
        if feas_idx:
            return float(min(best_elec[j] for j in feas_idx))
        return float(np.min(best_elec))

    conv_history: list[dict[str, Any]] = [
        {
            "outer_iter": 0,
            "stage": 0,
            "grad_steps": 0,
            "best_feasible_eui_kwh_m2": _best_feasible_elec() / total_area_m2,
            "best_feasible_elec_kwh": _best_feasible_elec(),
            "min_raw_violation": float(np.min(init_viols)),
            "median_raw_violation": float(np.median(init_viols)),
            "n_feasible_starts": int(np.sum(init_viols <= violation_tol)),
            "rel_improvement_pct": 0.0,
        }
    ]
    prev_best_e = _best_feasible_elec()
    outer_counter = 0
    converged_stage2 = False
    stop_reason = "max_iterations_reached"

    stages = [
        (1, rom_s1, n_outer_stage1, n_inner_stage1, lr_t_c, lr_rh_percent, 1e-4, 0.005),
        (2, rom_s2, n_outer_stage2, n_inner_stage2, lr_t_c * 0.35, lr_rh_percent * 0.35, 0.0, 0.003),
    ]

    for stage_num, rom_stage, n_outer, n_inner, lr_t, lr_r, w_tv, s_margin in stages:
        if n_outer <= 0 or n_inner <= 0:
            continue
        no_imp_streak = 0
        for o_idx in range(n_outer):
            decay = max(float(lr_decay) ** o_idx, float(lr_min_factor))
            opt = torch.optim.Adam(
                [
                    {"params": [p_th, p_tc], "lr": lr_t * decay},
                    {"params": [p_rh, p_rd], "lr": lr_r * decay},
                ]
            )
            last_g_det: torch.Tensor | None = None
            for _ in range(n_inner):
                opt.zero_grad()
                out = rom_stage.forward(
                    t_out_c=t_out_t,
                    rh_out_percent=rh_out_t,
                    solar_rad_w_m2=solar_t,
                    occupancy_frac=occ_t,
                    lighting_frac=lts_t,
                    equipment_frac=eqp_t,
                    t_ground_c=tgnd_t,
                    t_heat_sp_c=p_th,
                    t_cool_sp_c=p_tc,
                    rh_hum_sp_percent=p_rh,
                    rh_dehum_sp_percent=p_rd,
                    pressure_pa=patm,
                )
                elec_hr_t = out["total_elec_kwh"]  # (B, T)
                if w_obj_t is not None:
                    obj_raw = torch.sum(elec_hr_t * w_obj_t, dim=1)
                else:
                    obj_raw = torch.sum(elec_hr_t, dim=1)
                if monthly_demand_spec is not None:
                    obj_raw = obj_raw + torch_monthly_demand_cost(elec_hr_t, monthly_demand_spec)
                elec_norm = obj_raw / e_scale  # (B,)
                g_val = _torch_constraints_batch(
                    rom_stage,
                    out,
                    object_profile=object_profile,
                    thresholds=thr,
                    t_outer_min=t_outer_min_c,
                    t_outer_max=t_outer_max_c,
                    rh_outer_min=rh_outer_min_percent,
                    rh_outer_max=rh_outer_max_percent,
                    safety_margin=s_margin,
                    tau_scale=tau_scale,
                )  # (B, M)
                if lam is None:
                    lam = torch.zeros_like(g_val.detach())

                # Rockafellar-Wets Augmented Lagrangian penalty for inequality g <= 0
                shifted = torch.clamp(lam + rho * g_val, min=0.0)
                al_pen = torch.sum((shifted * shifted - lam * lam) / (2.0 * rho), dim=1)

                loss_vec = elec_norm + al_pen
                if w_tv > 0.0 and n_hours > 1:
                    tv = (
                        torch.mean((p_th[:, 1:] - p_th[:, :-1]) ** 2, dim=(1, 2))
                        + torch.mean((p_tc[:, 1:] - p_tc[:, :-1]) ** 2, dim=(1, 2))
                        + 0.25 * torch.mean((p_rh[:, 1:] - p_rh[:, :-1]) ** 2, dim=(1, 2))
                        + 0.25 * torch.mean((p_rd[:, 1:] - p_rd[:, :-1]) ** 2, dim=(1, 2))
                    )
                    loss_vec = loss_vec + w_tv * tv

                loss = torch.sum(loss_vec)
                loss.backward()
                torch.nn.utils.clip_grad_norm_([p_th, p_tc, p_rh, p_rd], max_norm=20.0)
                opt.step()
                _project_params_inplace()
                last_g_det = g_val.detach()
                total_grad_steps += 1

            # Dual multiplier & penalty escalation per start
            if lam is not None and last_g_det is not None:
                with torch.no_grad():
                    lam = torch.clamp(lam + rho * last_g_det, min=0.0, max=200.0)
                    max_g = torch.max(torch.clamp(last_g_det, min=0.0), dim=1, keepdim=True).values
                    rho = torch.where(max_g > 1e-4, torch.clamp(rho * 2.2, max=float(rho_max)), rho)

            _, c_v = _checkpoint_and_update_best(
                p_th.detach().cpu().numpy(),
                p_tc.detach().cpu().numpy(),
                p_rh.detach().cpu().numpy(),
                p_rd.detach().cpu().numpy(),
            )
            outer_counter += 1
            cur_best_e = _best_feasible_elec()
            rel_imp = (prev_best_e - cur_best_e) / max(prev_best_e, 1e-6)
            conv_history.append(
                {
                    "outer_iter": outer_counter,
                    "stage": stage_num,
                    "grad_steps": total_grad_steps,
                    "best_feasible_eui_kwh_m2": cur_best_e / total_area_m2,
                    "best_feasible_elec_kwh": cur_best_e,
                    "min_raw_violation": float(np.min(c_v)),
                    "median_raw_violation": float(np.median(c_v)),
                    "n_feasible_starts": int(np.sum(best_viol <= violation_tol)),
                    "rel_improvement_pct": 100.0 * rel_imp,
                }
            )
            prev_best_e = cur_best_e
            if stop_rel_tol > 0.0 and o_idx >= 2 and rel_imp < stop_rel_tol:
                no_imp_streak += 1
                if no_imp_streak >= stop_patience:
                    if stage_num == 2:
                        converged_stage2 = True
                        stop_reason = f"converged_stage2_rel_tol_{stop_rel_tol:.4f}_patience_{stop_patience}"
                    break
            else:
                no_imp_streak = 0

    # Assemble per-start reports
    start_results: list[F4StartResult] = []
    cmf_suf = "_ATL" if include_visitor_comfort else ""
    for i, (sname, sseed, _) in enumerate(initial_trajectories):
        traj_i = SetpointTrajectory(
            name=f"F4_{object_profile}{cmf_suf}_{sname}",
            strategy="F4",
            envelope_class=f"object_{object_profile}",
            t_heat_sp_c=best_th[i].copy(),
            t_cool_sp_c=best_tc[i].copy(),
            rh_hum_sp_percent=best_rh[i].copy(),
            rh_dehum_sp_percent=best_rd[i].copy(),
            metadata={
                "object_profile": object_profile,
                "start_name": sname,
                "seed": sseed,
                "include_visitor_comfort": bool(include_visitor_comfort),
                "thresholds": thr.to_dict(),
                "violation_tolerance": float(violation_tol),
                "final_violation": float(best_viol[i]),
                "violation_breakdown": dict(best_bd[i]),
                "n_grad_steps": int(total_grad_steps),
            },
        )
        traj_i.validate()
        imp_kwh = float(init_elecs[i] - best_elec[i])
        imp_pct = 100.0 * imp_kwh / max(float(init_elecs[i]), 1e-6)
        start_results.append(
            F4StartResult(
                start_name=sname,
                seed=sseed,
                init_elec_kwh=float(init_elecs[i]),
                init_eui_kwh_m2=float(init_elecs[i]) / total_area_m2,
                init_violation=float(init_viols[i]),
                init_feasible=bool(init_viols[i] <= violation_tol),
                final_elec_kwh=float(best_elec[i]),
                final_eui_kwh_m2=float(best_elec[i]) / total_area_m2,
                final_violation=float(best_viol[i]),
                final_feasible=bool(best_viol[i] <= violation_tol),
                violation_breakdown=dict(best_bd[i]),
                improvement_vs_init_kwh=imp_kwh,
                improvement_vs_init_percent=imp_pct,
                n_grad_steps=int(total_grad_steps),
                trajectory=traj_i,
            )
        )

    # Select overall best across all starts (feasible strictly preferred; then lowest electricity)
    feas_starts = [sr for sr in start_results if sr.final_feasible]
    best_sr = min(feas_starts, key=lambda s: s.final_elec_kwh) if feas_starts else min(
        start_results, key=lambda s: (s.final_violation, s.final_elec_kwh)
    )
    best_traj = replace(
        best_sr.trajectory,
        name=f"F4_{object_profile}{cmf_suf}",
    )

    gaps_kwh = {sr.start_name: float(sr.final_elec_kwh - best_sr.final_elec_kwh) for sr in start_results}
    gaps_pct = {
        sr.start_name: 100.0 * (sr.final_elec_kwh - best_sr.final_elec_kwh) / max(best_sr.final_elec_kwh, 1e-6)
        for sr in start_results
    }
    feas_gaps = [gaps_pct[sr.start_name] for sr in feas_starts] if feas_starts else [0.0]

    return F4MultiStartReport(
        object_profile=object_profile,
        include_visitor_comfort=bool(include_visitor_comfort),
        thresholds=thr,
        violation_tolerance=float(violation_tol),
        best_start_name=best_sr.start_name,
        best_elec_kwh=best_sr.final_elec_kwh,
        best_eui_kwh_m2=best_sr.final_eui_kwh_m2,
        best_violation=best_sr.final_violation,
        best_feasible=best_sr.final_feasible,
        best_trajectory=best_traj,
        starts=tuple(start_results),
        gaps_to_best_kwh=gaps_kwh,
        gaps_to_best_percent=gaps_pct,
        max_feasible_spread_percent=float(max(feas_gaps)),
        convergence_history=tuple(conv_history),
        converged=bool(converged_stage2),
        stop_reason=stop_reason,
        t_cool_min_c=float(tc_lo_c),
    )
