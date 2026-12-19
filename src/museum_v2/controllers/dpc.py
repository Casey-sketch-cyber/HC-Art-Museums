"""F5a Controller: Differentiable Predictive Control (DPC) with causal observations & imperfect forecasts.

Implements Task S4.2 (``docs/PLAN_ISCIENCE.md`` Sec 5.4 & ``docs/TASKS.md`` S4.2):
  * Strictly causal neural feedback policy ``pi_theta(z_t, s_t)`` parameterized as a bounded
    residual around the feasible seasonal static baseline ``F6``, structurally projected onto:
      - outer air limits (``T in [10, 30] C``, ``RH in [15, 75]%``),
      - cooling setpoint floor ``T_cool_sp >= 13.5 C`` (PR #20 / S4.1),
      - ordering ``T_heat <= T_cool`` and ``RH_hum <= RH_dehum``,
      - opening-hour Kramer 90% ATL visitor comfort.
  * Uses **only** practically observable causal signals:
      - current indoor air sensors ``(T_air, RH_air)`` across 5 zones,
      - online causal hygroscopic object response state ``(RH_surf - RH_bulk)`` and running
        cumulative chemical degradation budget deficit ``running_mean(1/LM) - 1/LM_min``,
      - current outdoor weather ``(T_out, RH_out, GHI)`` and realistic imperfect 24h weather
        forecasts (lead-growing AR(1) forecast errors; never future exact weather),
      - calendar, opening-hours schedule, and Kramer ATL bounds.
  * Trained on multi-year perturbed synthetic weather realizations via 2-pass Differentiable
    Closed-Loop DPC through Layer A ``MuseumROM`` (``_MuseumRolloutFn`` discrete adjoint) +
    Rockafellar-Wets Augmented Lagrangian using S4.1 tiered safety margins.
  * Evaluated strictly in step-by-step causal closed-loop on the untouched held-out official
    EPW year with noisy forecasts (and re-verified in EnergyPlus 23.2 Layer B).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
from typing import Any

import numpy as np

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F

    HAS_TORCH = True
except ImportError:  # pragma: no cover - verified in torch-less .venv
    torch = None  # type: ignore[assignment]
    nn = None  # type: ignore[assignment]
    F = None  # type: ignore[assignment]
    HAS_TORCH = False

from ..damage import (
    ACTIVATION_ENERGY_PAPER_J_MOL,
    ACTIVATION_ENERGY_VARNISH_J_MOL,
    GAS_CONSTANT_J_MOL_K,
)
from ..objects import load_object_specs
from ..psychro import humidity_ratio_from_temp_rh, latent_heat_vaporization_j_per_kg, rh_from_temp_w
from ..rom import (
    MuseumROM,
    _coupled_deadband_solve_numpy,
    _sigmoid_np,
    _smooth_pos_diff,
    _softplus,
    with_smooth_betas,
)
from .common import (
    NEAR_HARD_BETA_T,
    NEAR_HARD_BETA_W,
    SetpointTrajectory,
    kramer_adaptive_temperature_limits,
    opening_hours_mask,
)
from .flexibility import torch_monthly_demand_cost
from .foresight import (
    F4_COOL_MIN_C,
    F4_VIOLATION_TOL,
    _torch_constraints_batch,
    audit_f4_constraints_exact,
    make_s35_tiered_thresholds,
    project_setpoints_np,
)
from .object_band import (
    F6_OUTER_RH_MAX_PERCENT,
    F6_OUTER_RH_MIN_PERCENT,
    F6_OUTER_T_MAX_C,
    F6_OUTER_T_MIN_C,
    DamageThresholds,
    make_damage_thresholds,
)

EXOG_FEATURE_DIM: int = 26
STATE_FEATURE_DIM: int = 17
CAUSAL_OBS_DIM: int = EXOG_FEATURE_DIM + STATE_FEATURE_DIM  # 43
RESIDUAL_ACT_DIM: int = 20  # 4 channels x 5 zones
DELTA_T_MAX_C: float = 10.0
DELTA_RH_MAX_PCT: float = 25.0

_OBJECT_SPECS_CACHE = load_object_specs()


# ---------------------------------------------------------------------------
# 1. Perturbed Weather Years (Train vs Held-Out Test) & Imperfect 24h Forecast
# ---------------------------------------------------------------------------
def _ar1_series(rng: np.random.Generator, n: int, tau_h: float, sigma: float) -> np.ndarray:
    alpha = math.exp(-1.0 / max(tau_h, 1e-6))
    scale = math.sqrt(max(1.0 - alpha * alpha, 0.0)) * sigma
    w = rng.normal(0.0, 1.0, size=n)
    out = np.empty(n, dtype=np.float64)
    out[0] = rng.normal(0.0, sigma)
    for t in range(1, n):
        out[t] = alpha * out[t - 1] + scale * w[t]
    return out


def generate_perturbed_forcing(
    base_forcing: dict[str, Any],
    *,
    seed: int,
    t_bias_sigma_c: float = 0.4,
    t_synoptic_sigma_c: float = 1.6,
    rh_synoptic_sigma_pct: float = 6.0,
    solar_sigma_rel: float = 0.14,
    occ_daily_sigma_rel: float = 0.15,
) -> dict[str, Any]:
    """Generate a physically consistent perturbed synthetic training year from a station forcing.

    Keeps the untouched official EPW year strictly held out for testing (``PLAN_ISCIENCE.md`` 5.7).
    """
    rng = np.random.default_rng(int(seed))
    n_h = int(len(base_forcing["t_out_c"]))
    t_idx = np.arange(n_h, dtype=np.float64)

    # Seasonal + synoptic outdoor temperature perturbation
    t_bias = float(rng.normal(0.0, t_bias_sigma_c))
    t_seas_amp = float(rng.normal(0.0, 0.6))
    t_seas_ph = float(rng.uniform(0.0, 2.0 * math.pi))
    t_syn = _ar1_series(rng, n_h, tau_h=72.0, sigma=t_synoptic_sigma_c)
    t_out_new = (
        np.asarray(base_forcing["t_out_c"], dtype=np.float64)
        + t_bias
        + t_seas_amp * np.sin(2.0 * math.pi * t_idx / 8760.0 + t_seas_ph)
        + t_syn
    )

    # Synoptic RH perturbation
    rh_bias = float(rng.normal(0.0, 2.5))
    rh_syn = _ar1_series(rng, n_h, tau_h=72.0, sigma=rh_synoptic_sigma_pct)
    rh_out_new = np.clip(
        np.asarray(base_forcing["rh_out_percent"], dtype=np.float64) + rh_bias + rh_syn,
        5.0,
        100.0,
    )

    # Cloudiness solar multiplier
    cloud_mult = np.clip(1.0 + _ar1_series(rng, n_h, tau_h=24.0, sigma=solar_sigma_rel), 0.45, 1.15)
    solar_new = np.maximum(0.0, np.asarray(base_forcing["solar_rad_w_m2"], dtype=np.float64) * cloud_mult[:, None])

    # Daily visitor attendance variation
    n_days = (n_h + 23) // 24
    day_mult = np.clip(1.0 + rng.normal(0.0, occ_daily_sigma_rel, size=n_days), 0.65, 1.35)
    occ_mult = np.repeat(day_mult, 24)[:n_h]
    occ_new = np.clip(np.asarray(base_forcing["occupancy_frac"], dtype=np.float64) * occ_mult, 0.0, 1.25)

    # Ground temperature shifts mildly with annual mean air bias
    t_gnd_new = np.asarray(base_forcing["t_ground_c"], dtype=np.float64) + 0.5 * t_bias

    out = dict(base_forcing)
    out["t_out_c"] = t_out_new
    out["rh_out_percent"] = rh_out_new
    out["solar_rad_w_m2"] = solar_new
    out["occupancy_frac"] = occ_new
    out["t_ground_c"] = t_gnd_new
    out["perturbation_seed"] = int(seed)
    return out


def generate_noisy_forecast(
    forcing: dict[str, Any],
    *,
    seed: int,
    t_err_base_c: float = 0.35,
    t_err_per_h_c: float = 0.08,
    rh_err_base_pct: float = 1.5,
    rh_err_per_h_pct: float = 0.25,
    ghi_rel_err: float = 0.15,
) -> dict[str, np.ndarray]:
    """Generate realistic imperfect causal 24h weather forecasts with lead-growing AR(1) errors.

    Returns arrays of shape ``(T,)`` containing noisy point forecasts at ``+3h, +6h, +12h, +24h``
    and noisy 24h-ahead mean outdoor temperature and RH. Strictly bounded to realistic NWP error
    levels (~0.6 C at +3h to ~2.3 C at +24h; ~2.2% RH at +3h to ~7.5% RH at +24h).
    """
    rng = np.random.default_rng(int(seed))
    t_out = np.asarray(forcing["t_out_c"], dtype=np.float64)
    rh_out = np.asarray(forcing["rh_out_percent"], dtype=np.float64)
    solar = np.asarray(forcing["solar_rad_w_m2"], dtype=np.float64)
    ghi_proxy = np.mean(solar, axis=1)
    n_h = len(t_out)

    def _shift(arr: np.ndarray, h: int) -> np.ndarray:
        idx = np.minimum(np.arange(n_h) + h, n_h - 1)
        return arr[idx]

    fc: dict[str, np.ndarray] = {}
    for h in (3, 6, 12, 24):
        sig_t = t_err_base_c + t_err_per_h_c * h
        fc[f"t_out_p{h}h"] = _shift(t_out, h) + _ar1_series(rng, n_h, tau_h=6.0, sigma=sig_t)
    for h in (6, 12, 24):
        sig_r = rh_err_base_pct + rh_err_per_h_pct * h
        fc[f"rh_out_p{h}h"] = np.clip(_shift(rh_out, h) + _ar1_series(rng, n_h, tau_h=6.0, sigma=sig_r), 5.0, 100.0)

    # 24h ahead mean with realistic synoptic forecast bias (~1.3 C, ~4.5% RH)
    cs_t = np.concatenate([[0.0], np.cumsum(t_out)])
    cs_r = np.concatenate([[0.0], np.cumsum(rh_out)])
    idx0 = np.arange(n_h)
    idx1 = np.minimum(idx0 + 24, n_h)
    cnt = np.maximum(idx1 - idx0, 1)
    t_mean_24 = (cs_t[idx1] - cs_t[idx0]) / cnt
    r_mean_24 = (cs_r[idx1] - cs_r[idx0]) / cnt
    fc["t_out_mean24h"] = t_mean_24 + _ar1_series(rng, n_h, tau_h=12.0, sigma=1.25)
    fc["rh_out_mean24h"] = np.clip(r_mean_24 + _ar1_series(rng, n_h, tau_h=12.0, sigma=4.5), 5.0, 100.0)
    fc["ghi_p6h"] = np.maximum(0.0, _shift(ghi_proxy, 6) * np.clip(1.0 + _ar1_series(rng, n_h, tau_h=6.0, sigma=ghi_rel_err), 0.3, 1.6))
    return fc


def build_exogenous_causal_features(
    forcing: dict[str, Any],
    forecast: dict[str, np.ndarray],
    *,
    preconditioning_hours: int = 1,
    ablate_day_of_year: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build ``(T, 26)`` normalized causal exogenous feature array plus ATL/open arrays."""
    t_out = np.asarray(forcing["t_out_c"], dtype=np.float64)
    rh_out = np.asarray(forcing["rh_out_percent"], dtype=np.float64)
    ghi_now = np.mean(np.asarray(forcing["solar_rad_w_m2"], dtype=np.float64), axis=1)
    occ = np.asarray(forcing["occupancy_frac"], dtype=np.float64)
    n_h = len(t_out)

    t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out)
    open_mask = opening_hours_mask(
        n_h,
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
        preconditioning_hours=preconditioning_hours,
    )
    h_arr = np.arange(n_h, dtype=np.float64)
    p_pa = float(forcing.get("pressure_pa", 101325.0))
    w_out = np.asarray(humidity_ratio_from_temp_rh(t_out, rh_out, pressure_pa=p_pa), dtype=np.float64)
    w_mean24 = np.asarray(
        humidity_ratio_from_temp_rh(forecast["t_out_mean24h"], forecast["rh_out_mean24h"], pressure_pa=p_pa),
        dtype=np.float64,
    )

    feats = np.stack(
        [
            (t_out - 20.0) / 10.0,
            (rh_out - 60.0) / 25.0,
            (w_out - 0.012) / 0.008,
            (t_out - forecast["t_out_mean24h"]) / 5.0,
            (w_out - w_mean24) / 0.004,
            ghi_now / 400.0,
            (forecast["t_out_p3h"] - 20.0) / 10.0,
            (forecast["t_out_p6h"] - 20.0) / 10.0,
            (forecast["t_out_p12h"] - 20.0) / 10.0,
            (forecast["t_out_p24h"] - 20.0) / 10.0,
            (forecast["rh_out_p6h"] - 60.0) / 25.0,
            (forecast["rh_out_p12h"] - 60.0) / 25.0,
            (forecast["rh_out_p24h"] - 60.0) / 25.0,
            (forecast["t_out_mean24h"] - 20.0) / 10.0,
            (forecast["rh_out_mean24h"] - 60.0) / 25.0,
            forecast["ghi_p6h"] / 400.0,
            np.sin(2.0 * math.pi * (h_arr % 24.0) / 24.0),
            np.cos(2.0 * math.pi * (h_arr % 24.0) / 24.0),
            np.sin(4.0 * math.pi * (h_arr % 24.0) / 24.0),
            np.cos(4.0 * math.pi * (h_arr % 24.0) / 24.0),
            np.zeros_like(h_arr) if ablate_day_of_year else np.sin(2.0 * math.pi * h_arr / 8760.0),
            np.zeros_like(h_arr) if ablate_day_of_year else np.cos(2.0 * math.pi * h_arr / 8760.0),
            np.zeros_like(h_arr) if ablate_day_of_year else np.sin(4.0 * math.pi * h_arr / 8760.0),
            open_mask.astype(np.float64),
            (t_lo_atl - 20.0) / 5.0,
            (t_hi_atl - 20.0) / 5.0,
        ],
        axis=1,
    )
    assert feats.shape == (n_h, EXOG_FEATURE_DIM)
    # Also ensure occupancy is reflected cleanly (note open_mask already encodes opening hours)
    _ = occ
    return feats, t_lo_atl, t_hi_atl, open_mask


def _inst_inv_lm_np(t_c: np.ndarray, rh_pct: np.ndarray, ea_j_mol: float) -> np.ndarray:
    """Instantaneous chemical degradation rate ``1 / LM(t)`` (annual mean <= 1/LM_min)."""
    rh_pos = np.maximum(rh_pct, 1.0)
    t_k = np.maximum(t_c + 273.15, 220.0)
    expo = np.clip((ea_j_mol / GAS_CONSTANT_J_MOL_K) * (1.0 / 293.15 - 1.0 / t_k), -40.0, 40.0)
    return ((rh_pos / 50.0) ** 1.3) * np.exp(expo)


# ---------------------------------------------------------------------------
# 2. Exact Step-by-Step Causal Museum Simulator (Bitwise Mirror of MuseumROM)
# ---------------------------------------------------------------------------
class ClosedLoopMuseumSimulator:
    """Step-by-step NumPy simulator matching ``MuseumROM.forward()`` to machine precision.

    Maintains both building thermal/hygroscopic state ``(T_air, T_mass, W_air, W_buffer)`` and
    strictly causal online object preservation state (1st-order surface/bulk RH filters and
    running cumulative chemical degradation rate ``cum_inv_lm``) for real-time feedback control.
    """

    def __init__(
        self,
        rom: MuseumROM,
        forcing: dict[str, Any],
        f6_traj: SetpointTrajectory,
        forecast: dict[str, np.ndarray],
        *,
        object_profile: str,
        thresholds: DamageThresholds,
        include_visitor_comfort: bool = True,
        t_cool_min_c: float = F4_COOL_MIN_C,
        rh_outer_min_percent: float = F6_OUTER_RH_MIN_PERCENT,
        dt_hours: float = 1.0,
        ablate_day_of_year: bool = False,
        extra_exog_features: np.ndarray | None = None,
    ) -> None:
        self.rom = rom
        self.forcing = forcing
        self.f6_traj = f6_traj
        self.forecast = forecast
        self.object_profile = object_profile
        self.thresholds = thresholds
        self.include_visitor_comfort = bool(include_visitor_comfort)
        self.t_cool_min_c = float(t_cool_min_c)
        self.rh_outer_min_percent = float(rh_outer_min_percent)
        self.dt_hours = float(dt_hours)
        self.pressure_pa = float(forcing["pressure_pa"])

        _, prep = rom._prepare_forcing_numpy(
            t_out_c=forcing["t_out_c"],
            rh_out_percent=forcing["rh_out_percent"],
            w_out_kg_kg=None,
            solar_rad_w_m2=forcing["solar_rad_w_m2"],
            occupancy_frac=forcing["occupancy_frac"],
            lighting_frac=forcing["lighting_frac"],
            equipment_frac=forcing["equipment_frac"],
            infiltration_scale=None,
            m_vent_kg_s=None,
            t_ground_c=forcing["t_ground_c"],
            q_extra_air_w=None,
            q_extra_mass_w=None,
            m_extra_vapor_kg_s=None,
            t_heat_sp_c=f6_traj.t_heat_sp_c,
            t_cool_sp_c=f6_traj.t_cool_sp_c,
            rh_hum_sp_percent=f6_traj.rh_hum_sp_percent,
            rh_dehum_sp_percent=f6_traj.rh_dehum_sp_percent,
            hvac_active=True,
            t_air_init_c=None,
            t_mass_init_c=None,
            w_air_init_kg_kg=None,
            w_buffer_init_kg_kg=None,
            pressure_pa=self.pressure_pa,
        )
        self.n_hours = int(prep["t_out"].shape[1])
        self.n_zones = rom.n_zones
        dt_sec = self.dt_hours * 3600.0
        cp = rom.config.constants.cp_air_j_kg_k

        self.c_a_dt = rom.c_air_np / dt_sec
        self.c_m_dt = rom.c_mass_np / dt_sec
        self.d_m = self.c_m_dt + rom.h_am_np + rom.h_ground_np
        self.alpha_m = rom.h_am_np / self.d_m
        h_am_eff = rom.h_am_np * (1.0 - self.alpha_m)

        self.m_a_dt = rom.m_air_np / dt_sec
        self.m_b_dt = rom.m_buffer_np / dt_sec
        self.d_b = self.m_b_dt + rom.k_ab_np
        self.alpha_b = rom.k_ab_np / self.d_b
        k_ab_eff = rom.k_ab_np * (1.0 - self.alpha_b)

        m_inf = prep["inf_scale"][0, :, None] * rom.m_inf_design_np[None, :]
        m_vent = prep["m_vent"][0]
        m_oa = m_inf + m_vent
        h_oa = cp * m_oa

        diag_t = (self.c_a_dt + rom.h_ext_np + h_am_eff)[None, :] + h_oa
        diag_w = (self.m_a_dt + k_ab_eff)[None, :] + m_oa
        eye = np.eye(self.n_zones, dtype=np.float64)[None, :, :]
        self.inv_at_all = np.linalg.inv(rom.laplacian_t_np[None, :, :] + diag_t[:, :, None] * eye)
        self.inv_aw_all = np.linalg.inv(rom.laplacian_w_np[None, :, :] + diag_w[:, :, None] * eye)

        self.t_out = prep["t_out"][0]
        self.w_out = prep["w_out"][0]
        self.t_gnd = prep["t_ground"][0]
        self.q_air_arr = prep["q_air"][0]
        self.q_mass_arr = prep["q_mass"][0]
        self.m_vap_arr = prep["m_vapor"][0]
        self.m_vent = m_vent
        self.m_oa = m_oa
        self.h_oa = h_oa

        self.t_air_init = prep["t_air_init"][0].copy()
        self.t_mass_init = prep["t_mass_init"][0].copy()
        self.w_air_init = prep["w_air_init"][0].copy()
        self.w_buf_init = prep["w_buffer_init"][0].copy()

        self.exog_feats, self.t_lo_atl, self.t_hi_atl, self.open_mask = build_exogenous_causal_features(
            forcing, forecast, ablate_day_of_year=ablate_day_of_year
        )
        if extra_exog_features is not None:
            extra_arr = np.asarray(extra_exog_features, dtype=np.float64)
            if extra_arr.ndim != 2 or extra_arr.shape[0] != self.n_hours:
                raise ValueError(f"Expected extra_exog_features shape ({self.n_hours}, K), got {extra_arr.shape}")
            self.exog_feats = np.concatenate([self.exog_feats, extra_arr], axis=1)
        self.total_area_m2 = float(sum(z.floor_area_m2 for z in rom.config.zones))

        # Object filter parameters for causal online preservation state
        spec_key = "wooden_sculpture" if object_profile in ("wooden_sculpture", "mixed_organic", "mixed_all") else "panel_painting"
        spec = _OBJECT_SPECS_CACHE[spec_key]
        self.obj_alpha_s = 1.0 - math.exp(-self.dt_hours / max(float(spec.surface.tau_hours), 1e-6))
        self.obj_alpha_b = 1.0 - math.exp(-self.dt_hours / max(float(spec.bulk.tau_hours), 1e-6))
        self.ea_chem = (
            ACTIVATION_ENERGY_PAPER_J_MOL
            if object_profile in ("paper", "mixed_organic", "mixed_all")
            else ACTIVATION_ENERGY_VARNISH_J_MOL
        )
        self.inv_lm_limit = 1.0 / max(float(thresholds.lm_min), 1e-6)

        self.reset()

    def reset(self) -> np.ndarray:
        self.t = 0
        self.t_a = self.t_air_init.copy()
        self.t_m = self.t_mass_init.copy()
        self.w_a = self.w_air_init.copy()
        self.w_b = self.w_buf_init.copy()
        self.rh_a = np.asarray(rh_from_temp_w(self.t_a, self.w_a, pressure_pa=self.pressure_pa, clip_upper=False), dtype=np.float64)
        self.rh_surf = self.rh_a.copy()
        self.rh_bulk = self.rh_a.copy()
        self.cum_inv_lm = np.zeros(self.n_zones, dtype=np.float64)
        return self.get_obs()

    def get_obs(self) -> np.ndarray:
        idx = min(self.t, self.n_hours - 1)
        mean_inv_lm = self.cum_inv_lm / max(self.t, 1) if self.t > 0 else np.full(self.n_zones, self.inv_lm_limit)
        lm_deficit = np.clip(mean_inv_lm - self.inv_lm_limit, -1.5, 1.5)
        grad = self.rh_surf - self.rh_bulk
        state_vec = np.concatenate(
            [
                (self.t_a - 21.0) / 5.0,
                (self.rh_a - 50.0) / 15.0,
                lm_deficit,
                np.array([float(np.max(grad)) / 10.0, float(np.min(grad)) / 10.0], dtype=np.float64),
            ]
        )
        return np.concatenate([self.exog_feats[idx], state_vec]).astype(np.float64)

    def residual_action_to_setpoints(self, action_norm: np.ndarray, step_idx: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Map bounded ``[-1, 1]^20`` residual action around ``F6`` into valid projected setpoints."""
        a = np.clip(np.asarray(action_norm, dtype=np.float64), -1.0, 1.0).reshape(4, self.n_zones)
        th_raw = self.f6_traj.t_heat_sp_c[step_idx] + DELTA_T_MAX_C * a[0]
        tc_raw = self.f6_traj.t_cool_sp_c[step_idx] + DELTA_T_MAX_C * a[1]
        rh_raw = self.f6_traj.rh_hum_sp_percent[step_idx] + DELTA_RH_MAX_PCT * a[2]
        rd_raw = self.f6_traj.rh_dehum_sp_percent[step_idx] + DELTA_RH_MAX_PCT * a[3]
        return self.project_single_step(th_raw, tc_raw, rh_raw, rd_raw, step_idx)

    def project_single_step(
        self,
        th: np.ndarray,
        tc: np.ndarray,
        rh: np.ndarray,
        rd: np.ndarray,
        step_idx: int,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        th_c = np.clip(th, F6_OUTER_T_MIN_C, F6_OUTER_T_MAX_C)
        tc_c = np.clip(tc, max(F6_OUTER_T_MIN_C, self.t_cool_min_c), F6_OUTER_T_MAX_C)
        inv_t = th_c > tc_c
        if np.any(inv_t):
            mid = np.maximum(self.t_cool_min_c, 0.5 * (th_c + tc_c))
            th_c = np.where(inv_t, mid, th_c)
            tc_c = np.where(inv_t, mid, tc_c)
        if self.include_visitor_comfort and bool(self.open_mask[step_idx]):
            al = float(np.clip(self.t_lo_atl[step_idx], F6_OUTER_T_MIN_C, F6_OUTER_T_MAX_C))
            ah = float(np.clip(self.t_hi_atl[step_idx], max(al, self.t_cool_min_c), F6_OUTER_T_MAX_C))
            th_c = np.clip(th_c, al, ah)
            tc_c = np.clip(tc_c, max(al, self.t_cool_min_c), ah)
            inv_o = th_c > tc_c
            if np.any(inv_o):
                mid_o = np.maximum(self.t_cool_min_c, 0.5 * (th_c + tc_c))
                th_c = np.where(inv_o, mid_o, th_c)
                tc_c = np.where(inv_o, mid_o, tc_c)
        rh_c = np.clip(rh, self.rh_outer_min_percent, F6_OUTER_RH_MAX_PERCENT)
        rd_c = np.clip(rd, self.rh_outer_min_percent, F6_OUTER_RH_MAX_PERCENT)
        inv_r = rh_c > rd_c
        if np.any(inv_r):
            mid_r = 0.5 * (rh_c + rd_c)
            rh_c = np.where(inv_r, mid_r, rh_c)
            rd_c = np.where(inv_r, mid_r, rd_c)
        return th_c, tc_c, rh_c, rd_c

    def step_setpoints(
        self,
        t_h_sp: np.ndarray,
        t_c_sp: np.ndarray,
        rh_h_sp: np.ndarray,
        rh_d_sp: np.ndarray,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        """Advance exactly one hour using identical equations to ``MuseumROM._forward_numpy``."""
        t = self.t
        rom = self.rom
        hv = rom.config.hvac
        c = rom.config.constants
        cp = c.cp_air_j_kg_k
        t_sup_min = float(hv.t_sup_cool_min_c) if hv.t_sup_cool_min_c is not None else -999.0

        inv_at = self.inv_at_all[t : t + 1]
        inv_aw = self.inv_aw_all[t : t + 1]

        term_m = (self.t_m * self.c_m_dt + self.t_gnd[t] * rom.h_ground_np + self.q_mass_arr[t]) / self.d_m
        r_t = (
            self.t_a * self.c_a_dt
            + self.t_out[t] * (rom.h_ext_np + self.h_oa[t])
            + rom.h_am_np * term_m
            + self.q_air_arr[t]
        )
        t_a_free = np.einsum("bij,bj->bi", inv_at, r_t[None, :])[0]

        term_b = (self.w_b * self.m_b_dt) / self.d_b
        r_w = (
            self.w_a * self.m_a_dt
            + self.w_out[t] * self.m_oa[t]
            + rom.k_ab_np * term_b
            + self.m_vap_arr[t]
        )

        t_a_next_b, q_sh_b, q_sc_b = _coupled_deadband_solve_numpy(
            inv_at,
            t_a_free[None, :],
            t_h_sp[None, :],
            t_c_sp[None, :],
            float(hv.smooth_beta_t),
            rom.q_heat_max_np,
            rom.q_cool_max_np,
            1.0,
            1.0e-2,
        )
        t_a_next = t_a_next_b[0]
        q_sh = q_sh_b[0]
        q_sc = q_sc_b[0]

        if t_sup_min > -100.0:
            q_oa_cool = self.m_vent[t] * cp * (self.t_out[t] - t_a_next)
            q_zone_cool = _softplus(q_sc - q_oa_cool, beta=0.02)
            dt_sup_max = np.maximum(t_a_next - t_sup_min, 0.5)
            m_sup_req = q_zone_cool / (cp * dt_sup_max)
            active_cool = _sigmoid_np(0.05 * (q_sc - 5.0))
            m_sup = np.maximum(m_sup_req, self.m_vent[t] * active_cool)
            m_ret = _softplus(m_sup - self.m_vent[t], beta=500.0)
            m_oa_coil = m_sup - m_ret
            t_sup = t_a_next - q_zone_cool / (cp * np.maximum(m_sup, 1.0e-6))
            w_sup_sat = humidity_ratio_from_temp_rh(t_sup, 100.0, pressure_pa=self.pressure_pa)
            w_mix = (m_oa_coil * self.w_out[t] + m_ret * self.w_a) / np.maximum(m_sup, 1.0e-6)
            m_cond = active_cool * m_sup * _softplus(w_mix - w_sup_sat, beta=float(hv.smooth_beta_w))
        else:
            m_cond = np.zeros_like(q_sc)

        w_a_free = np.einsum("bij,bj->bi", inv_aw, (r_w - m_cond)[None, :])[0]
        w_hum_sp = humidity_ratio_from_temp_rh(t_a_next, rh_h_sp, pressure_pa=self.pressure_pa)
        w_dehum_sp = humidity_ratio_from_temp_rh(t_a_next, rh_d_sp, pressure_pa=self.pressure_pa)
        w_a_raw_b, m_hu_b, m_de_b = _coupled_deadband_solve_numpy(
            inv_aw,
            w_a_free[None, :],
            w_hum_sp[None, :],
            w_dehum_sp[None, :],
            float(hv.smooth_beta_w),
            rom.m_hum_max_np,
            rom.m_dehum_max_np,
            1.0e-6,
            1.0e-14,
        )
        w_a_next = np.maximum(w_a_raw_b[0], 1.0e-7)
        m_hu = m_hu_b[0]
        m_de = m_de_b[0]

        # Step electricity [kWh] matching _package_outputs exactly
        w_to_kwh = self.dt_hours / 1000.0
        q_hum = m_hu * latent_heat_vaporization_j_per_kg(t_a_next)
        t_dp_target = np.asarray(
            rom._package_outputs(
                t_air=t_a_next[None, None, :],
                t_mass=(self.alpha_m * t_a_next + term_m)[None, None, :],
                w_air=w_a_next[None, None, :],
                w_buffer=(self.alpha_b * w_a_next + term_b)[None, None, :],
                t_a_free=t_a_free[None, None, :],
                w_a_free=w_a_free[None, None, :],
                m_vent_kg_s=self.m_vent[t : t + 1][None, :, :],
                m_infil_kg_s=(self.m_oa[t : t + 1] - self.m_vent[t : t + 1])[None, :, :],
                q_sens_heat=q_sh[None, None, :],
                q_sens_cool=q_sc[None, None, :],
                m_hum=m_hu[None, None, :],
                m_dehum=m_de[None, None, :],
                m_cond_coil=m_cond[None, None, :],
                w_dehum_sp=w_dehum_sp[None, None, :],
                hvac_active=True,
                dt_hours=self.dt_hours,
                pressure_pa=self.pressure_pa,
                batched=False,
                use_torch=False,
            )["e_total_elec_kwh"],
            dtype=np.float64,
        )
        step_elec_kwh = float(np.sum(t_dp_target))
        _ = (w_to_kwh, q_hum)

        # Advance building & causal object states
        self.t_a = t_a_next
        self.w_a = w_a_next
        self.t_m = self.alpha_m * t_a_next + term_m
        self.w_b = self.alpha_b * w_a_next + term_b
        self.rh_a = np.asarray(
            rh_from_temp_w(self.t_a, self.w_a, pressure_pa=self.pressure_pa, clip_upper=False),
            dtype=np.float64,
        )
        self.rh_surf = self.rh_surf + self.obj_alpha_s * (self.rh_a - self.rh_surf)
        self.rh_bulk = self.rh_bulk + self.obj_alpha_b * (self.rh_a - self.rh_bulk)
        inv_lm_t = _inst_inv_lm_np(self.t_a, self.rh_a if self.object_profile == "paper" else self.rh_surf, self.ea_chem)
        self.cum_inv_lm += inv_lm_t
        self.t += 1

        # Approximate causal instantaneous mechanical strain ratio (for RL cost signal)
        grad_max = float(np.max(np.abs(self.rh_surf - self.rh_bulk)))
        # Nominal wood yield gradient ~ 11.4% RH for cross-grain oak/limewood; used only for online RL shaping
        sr_proxy = grad_max / 11.4

        info = {
            "step_elec_kwh": step_elec_kwh,
            "t_air_c": self.t_a.copy(),
            "rh_air_percent": self.rh_a.copy(),
            "w_air_kg_kg": self.w_a.copy(),
            "inv_lm_max": float(np.max(inv_lm_t)),
            "inv_lm_mean_zones": float(np.mean(inv_lm_t)),
            "sr_proxy": sr_proxy,
            "done": self.t >= self.n_hours,
        }
        return self.get_obs(), info


# ---------------------------------------------------------------------------
# 3. PyTorch Causal Feedback Policy Network & Differentiable Projection
# ---------------------------------------------------------------------------
if HAS_TORCH:

    class CausalFeedbackPolicyNet(nn.Module):
        """Compact causal residual MLP outputting bounded 5-zone setpoint adjustments around F6."""

        def __init__(self, obs_dim: int = CAUSAL_OBS_DIM, hidden_dim: int = 64, act_dim: int = RESIDUAL_ACT_DIM) -> None:
            super().__init__()
            self.net = nn.Sequential(
                nn.Linear(obs_dim, hidden_dim),
                nn.SiLU(),
                nn.LayerNorm(hidden_dim),
                nn.Linear(hidden_dim, hidden_dim),
                nn.SiLU(),
                nn.Linear(hidden_dim, act_dim),
            )
            # Zero-initialize final layer so policy starts identically at feasible F6 baseline
            nn.init.zeros_(self.net[-1].weight)
            nn.init.zeros_(self.net[-1].bias)
            self.double()

        def forward(self, obs: torch.Tensor) -> torch.Tensor:
            return torch.tanh(self.net(obs))

        @torch.no_grad()
        def act_numpy(self, obs_np: np.ndarray) -> np.ndarray:
            x = torch.as_tensor(obs_np, dtype=torch.float64).unsqueeze(0)
            return self.forward(x).squeeze(0).cpu().numpy()


def _project_setpoints_torch(
    th: Any,
    tc: Any,
    rh: Any,
    rd: Any,
    *,
    t_lo_atl: Any,
    t_hi_atl: Any,
    open_mask: Any,
    include_visitor_comfort: bool,
    t_cool_min_c: float = F4_COOL_MIN_C,
    rh_outer_min_percent: float = F6_OUTER_RH_MIN_PERCENT,
) -> tuple[Any, Any, Any, Any]:
    """Differentiable box + cooling-floor + ordering + opening-hour ATL projection."""
    tc_lo = max(F6_OUTER_T_MIN_C, float(t_cool_min_c))
    th_c = torch.clamp(th, F6_OUTER_T_MIN_C, F6_OUTER_T_MAX_C)
    tc_c = torch.clamp(tc, tc_lo, F6_OUTER_T_MAX_C)
    mid_t = torch.clamp(0.5 * (th_c + tc_c), min=tc_lo)
    inv_t = th_c > tc_c
    th_c = torch.where(inv_t, mid_t, th_c)
    tc_c = torch.where(inv_t, mid_t, tc_c)

    if include_visitor_comfort:
        al = torch.clamp(t_lo_atl, F6_OUTER_T_MIN_C, F6_OUTER_T_MAX_C)
        al_cool = torch.clamp(al, min=tc_lo)
        ah = torch.clamp(torch.maximum(t_hi_atl, al_cool), max=F6_OUTER_T_MAX_C)
        th_o = torch.minimum(torch.maximum(th_c, al), ah)
        tc_o = torch.minimum(torch.maximum(tc_c, al_cool), ah)
        mid_o = torch.clamp(0.5 * (th_o + tc_o), min=tc_lo)
        inv_o = th_o > tc_o
        th_o = torch.where(inv_o, mid_o, th_o)
        tc_o = torch.where(inv_o, mid_o, tc_o)
        th_c = torch.where(open_mask, th_o, th_c)
        tc_c = torch.where(open_mask, tc_o, tc_c)

    rh_c = torch.clamp(rh, float(rh_outer_min_percent), F6_OUTER_RH_MAX_PERCENT)
    rd_c = torch.clamp(rd, float(rh_outer_min_percent), F6_OUTER_RH_MAX_PERCENT)
    inv_r = rh_c > rd_c
    mid_r = 0.5 * (rh_c + rd_c)
    rh_c = torch.where(inv_r, mid_r, rh_c)
    rd_c = torch.where(inv_r, mid_r, rd_c)
    return th_c, tc_c, rh_c, rd_c


def _causal_state_features_from_rollout_torch(
    t_air: Any,
    rh_air: Any,
    *,
    object_profile: str,
    lm_min: float,
    t_init_c: float = 20.0,
    rh_init_pct: float = 50.0,
) -> Any:
    """Build causal shifted ``(B, T, 17)`` state features ``s_t`` from ``0..t-1`` rollout outputs."""
    bsz, n_h, nz = t_air.shape
    dtype, device = t_air.dtype, t_air.device
    t0 = torch.full((bsz, 1, nz), t_init_c, dtype=dtype, device=device)
    r0 = torch.full((bsz, 1, nz), rh_init_pct, dtype=dtype, device=device)
    t_prev = torch.cat([t0, t_air[:, :-1, :]], dim=1)
    r_prev = torch.cat([r0, rh_air[:, :-1, :]], dim=1)

    # Differentiable causal exponential smoothing for surface & bulk RH via FFT / exact matrix or vectorized decay
    spec_key = "wooden_sculpture" if object_profile in ("wooden_sculpture", "mixed_organic", "mixed_all") else "panel_painting"
    spec = _OBJECT_SPECS_CACHE[spec_key]
    from ..objects import first_order_lowpass

    r_surf = first_order_lowpass(r_prev, float(spec.surface.tau_hours), dt_hours=1.0, time_axis=1)
    r_bulk = first_order_lowpass(r_prev, float(spec.bulk.tau_hours), dt_hours=1.0, time_axis=1)
    grad = r_surf - r_bulk
    grad_max = torch.max(grad, dim=2, keepdim=True).values / 10.0
    grad_min = torch.min(grad, dim=2, keepdim=True).values / 10.0

    ea = ACTIVATION_ENERGY_PAPER_J_MOL if object_profile in ("paper", "mixed_organic", "mixed_all") else ACTIVATION_ENERGY_VARNISH_J_MOL
    rh_chem = r_prev if object_profile == "paper" else r_surf
    t_k = torch.clamp(t_prev + 273.15, min=220.0)
    expo = torch.clamp((ea / GAS_CONSTANT_J_MOL_K) * (1.0 / 293.15 - 1.0 / t_k), -40.0, 40.0)
    inv_lm = (torch.clamp(rh_chem, min=1.0) / 50.0).pow(1.3) * torch.exp(expo)
    # Causal running mean of 1/LM over 0..t-1 (index 0 uses target limit)
    inv_lim = 1.0 / max(lm_min, 1e-6)
    csum = torch.cumsum(inv_lm, dim=1)
    denom = torch.arange(1, n_h + 1, dtype=dtype, device=device).view(1, n_h, 1)
    run_mean = csum / denom
    # Shift by 1 so step 0 has zero deficit
    zero_def = torch.zeros((bsz, 1, nz), dtype=dtype, device=device)
    lm_def = torch.cat([zero_def, torch.clamp(run_mean[:, :-1, :] - inv_lim, -1.5, 1.5)], dim=1)

    return torch.cat([(t_prev - 21.0) / 5.0, (r_prev - 50.0) / 15.0, lm_def, grad_max, grad_min], dim=2)


# ---------------------------------------------------------------------------
# 4. Strict Causal Closed-Loop Evaluation (Shared by F5a and F5b)
# ---------------------------------------------------------------------------
def evaluate_policy_closed_loop(
    act_fn: Any,
    rom_eval: MuseumROM,
    forcing: dict[str, Any],
    f6_traj: SetpointTrajectory,
    forecast: dict[str, np.ndarray],
    *,
    object_profile: str,
    thresholds_audit: DamageThresholds,
    thresholds_obs: DamageThresholds | None = None,
    include_visitor_comfort: bool = True,
    t_cool_min_c: float = F4_COOL_MIN_C,
    rh_outer_min_percent: float = F6_OUTER_RH_MIN_PERCENT,
    name: str = "F5_closed_loop",
    strategy: str = "F5a_DPC",
    ablate_day_of_year: bool = False,
    extra_exog_features: np.ndarray | None = None,
    hourly_objective_weight: np.ndarray | None = None,
    monthly_demand_spec: dict[str, Any] | None = None,
    action_blend_alpha: float = 1.0,
) -> tuple[SetpointTrajectory, dict[str, Any]]:
    """Run strict step-by-step causal closed-loop evaluation and audit on near-hard Layer A ROM.

    When ``0.0 <= action_blend_alpha < 1.0`` (S4.5b), each hour's causal setpoint action is
    ``alpha * F5a(obs_t) + (1 - alpha) * F6(t)`` followed by single-step feasibility projection,
    preserving strict causality while interpolating smoothly toward the static ``F6`` envelope.
    """
    alpha = float(action_blend_alpha)
    if not (0.0 <= alpha <= 1.0):
        raise ValueError(f"action_blend_alpha must be in [0.0, 1.0], got {action_blend_alpha}")
    sim = ClosedLoopMuseumSimulator(
        rom_eval,
        forcing,
        f6_traj,
        forecast,
        object_profile=object_profile,
        thresholds=thresholds_obs if thresholds_obs is not None else thresholds_audit,
        include_visitor_comfort=include_visitor_comfort,
        t_cool_min_c=t_cool_min_c,
        rh_outer_min_percent=rh_outer_min_percent,
        ablate_day_of_year=ablate_day_of_year,
        extra_exog_features=extra_exog_features,
    )
    n_h = sim.n_hours
    nz = sim.n_zones
    th_arr = np.empty((n_h, nz), dtype=np.float64)
    tc_arr = np.empty((n_h, nz), dtype=np.float64)
    rh_arr = np.empty((n_h, nz), dtype=np.float64)
    rd_arr = np.empty((n_h, nz), dtype=np.float64)

    obs = sim.reset()
    for t in range(n_h):
        if alpha <= 0.0:
            th, tc, rh, rd = sim.project_single_step(
                sim.f6_traj.t_heat_sp_c[t],
                sim.f6_traj.t_cool_sp_c[t],
                sim.f6_traj.rh_hum_sp_percent[t],
                sim.f6_traj.rh_dehum_sp_percent[t],
                t,
            )
        else:
            act = act_fn(obs)
            th_p, tc_p, rh_p, rd_p = sim.residual_action_to_setpoints(act, t)
            if alpha < 1.0:
                th, tc, rh, rd = sim.project_single_step(
                    alpha * th_p + (1.0 - alpha) * sim.f6_traj.t_heat_sp_c[t],
                    alpha * tc_p + (1.0 - alpha) * sim.f6_traj.t_cool_sp_c[t],
                    alpha * rh_p + (1.0 - alpha) * sim.f6_traj.rh_hum_sp_percent[t],
                    alpha * rd_p + (1.0 - alpha) * sim.f6_traj.rh_dehum_sp_percent[t],
                    t,
                )
            else:
                th, tc, rh, rd = th_p, tc_p, rh_p, rd_p
        th_arr[t], tc_arr[t], rh_arr[t], rd_arr[t] = th, tc, rh, rd
        obs, _ = sim.step_setpoints(th, tc, rh, rd)

    traj = SetpointTrajectory(
        name=name,
        strategy=strategy,
        envelope_class=f"object_{object_profile}",
        t_heat_sp_c=th_arr,
        t_cool_sp_c=tc_arr,
        rh_hum_sp_percent=rh_arr,
        rh_dehum_sp_percent=rd_arr,
        metadata={"t_cool_min_c": float(t_cool_min_c)},
    )
    e_arr, v_arr, bd_list = audit_f4_constraints_exact(
        rom_eval,
        forcing,
        th_arr[None],
        tc_arr[None],
        rh_arr[None],
        rd_arr[None],
        object_profile=object_profile,
        thresholds=thresholds_audit,
        include_visitor_comfort=include_visitor_comfort,
        t_cool_min_c=t_cool_min_c,
        rh_outer_min=rh_outer_min_percent,
        hourly_objective_weight=hourly_objective_weight,
        monthly_demand_spec=monthly_demand_spec,
    )
    total_area_m2 = float(sum(z.floor_area_m2 for z in rom_eval.config.zones))
    raw_elec_kwh = float(bd_list[0].get("total_elec_kwh", e_arr[0]))
    audit = {
        "total_elec_kwh": raw_elec_kwh,
        "eui_kwh_m2": raw_elec_kwh / total_area_m2,
        "objective_value": float(e_arr[0]),
        "violation_a": float(v_arr[0]),
        "feasible_a": bool(v_arr[0] <= F4_VIOLATION_TOL),
        "realized_min_t_cool_sp_c": float(np.min(tc_arr)),
        "breakdown": bd_list[0],
    }
    return traj, audit


# ---------------------------------------------------------------------------
# 5. F5a DPC Trainer (2-Pass Closed-Loop Differentiable Augmented Lagrangian)
# ---------------------------------------------------------------------------
@dataclass
class F5aDPCReport:
    """Training report for one seed of F5a Differentiable Predictive Control."""

    seed: int
    object_profile: str
    val_eui_a_kwh_m2: float
    val_violation_a: float
    val_feasible_a: bool
    n_outer_iters: int
    n_grad_steps: int
    history: list[dict[str, float]]
    policy_state_dict: dict[str, Any]
    val_violation_tol: float = F4_VIOLATION_TOL
    selected_outer_iter: int = 0
    selector_mode: str = "strict"
    alt_checkpoints: dict[str, dict[str, Any]] | None = None


def _f5a_checkpoint_rank_key(
    outer_iter: int,
    val_obj: float,
    val_viol_primary: float,
    *,
    val_violation_tol: float = F4_VIOLATION_TOL,
    val_viol_fallback: float | None = None,
) -> tuple[int, float, float]:
    """Deterministic lexicographic checkpoint ranking for F5a early stopping.

    * Legacy / single-tier (``val_viol_fallback is None``):
      - Tier 0: ``val_viol_primary <= val_violation_tol`` (minimize ``val_obj``).
      - Tier 1: infeasible (minimize ``val_viol_primary``, then ``val_obj``).
    * Two-tier Layer-B-consistent (``val_viol_fallback`` provided, e.g. nominal violation):
      - Tier 0: trained checkpoint (``outer_iter >= 1``) satisfying primary safety-margin
        tolerance ``val_viol_primary <= val_violation_tol`` (minimize ``val_obj``).
      - Tier 1: any checkpoint (including initial ``F6`` at ``outer_iter == 0``) satisfying
        nominal preservation tolerance ``val_viol_fallback <= val_violation_tol`` (minimize
        ``val_obj``). Prevents a small margin-only validation fluctuation from discarding a
        nominal-feasible, energy-saving trained policy back to ``F6``, while still preferring
        margin-safe trained checkpoints over under-trained iterations and safely falling back
        to ``F6`` if nominal constraints are violated.
      - Tier 2: infeasible under both tolerances (minimize ``val_viol_primary``, then ``val_obj``).
    """
    tol = float(val_violation_tol)
    if val_viol_fallback is None:
        if val_viol_primary <= tol:
            return (0, float(val_obj), 0.0)
        return (1, float(val_viol_primary), float(val_obj))
    if outer_iter >= 1 and val_viol_primary <= tol:
        return (0, float(val_obj), 0.0)
    if val_viol_fallback <= tol:
        return (1, float(val_obj), float(val_viol_primary))
    return (2, float(val_viol_primary), float(val_obj))


def train_f5a_dpc(
    rom_eval: MuseumROM,
    train_forcings: list[dict[str, Any]],
    train_forecasts: list[dict[str, np.ndarray]],
    val_forcing: dict[str, Any],
    val_forecast: dict[str, np.ndarray],
    f6_traj: SetpointTrajectory,
    *,
    object_profile: str,
    seed: int,
    thresholds: DamageThresholds | None = None,
    include_visitor_comfort: bool = True,
    t_cool_min_c: float = F4_COOL_MIN_C,
    rh_outer_min_percent: float = F6_OUTER_RH_MIN_PERCENT,
    hidden_dim: int = 96,
    n_outer: int = 10,
    n_inner: int = 14,
    lr: float = 4.0e-3,
    rho_init: float = 20.0,
    rho_mult: float = 2.5,
    rho_max: float = 5.0e4,
    safety_margin_al: float = 0.004,
    ablate_day_of_year: bool = False,
    train_extra_exog_list: list[np.ndarray] | None = None,
    val_extra_exog: np.ndarray | None = None,
    train_hourly_weights_list: list[np.ndarray] | None = None,
    val_hourly_weights: np.ndarray | None = None,
    monthly_demand_spec: dict[str, Any] | None = None,
    val_violation_tol: float = F4_VIOLATION_TOL,
    val_fallback_thresholds: DamageThresholds | None = None,
    track_alt_selectors: bool = False,
) -> tuple[Any, F5aDPCReport]:
    """Train causal neural feedback policy F5a via Differentiable Predictive Control.

    Uses 2-pass closed-loop differentiable rollout through ``MuseumROM`` (``_MuseumRolloutFn``):
      - Pass 0 (fast exact NumPy closed-loop rollout) collects causal state ``s^(0)``;
      - Pass 1 (differentiable ``_MuseumRolloutFn``) maps ``u^(1) = pi_theta(z, s^(0)) -> s^(1)(theta)``;
      - Pass 2 (differentiable ``_MuseumRolloutFn``) maps ``u^(2) = pi_theta(z, s^(1)(theta)) -> out^(2)``
        so gradients flow through **both** direct policy actions and closed-loop state feedback!
    Checkpoint selection uses strict causal closed-loop evaluation on ``val_forcing`` (never test EPW).
    """
    if not HAS_TORCH:  # pragma: no cover
        raise ImportError("PyTorch is required for F5a DPC training.")

    torch.manual_seed(int(seed))
    np.random.seed(int(seed) % (2**31 - 1))

    thr = thresholds if thresholds is not None else make_s35_tiered_thresholds(object_profile, "nominal", for_dynamic=True)
    rom_smooth = MuseumROM(with_smooth_betas(rom_eval.config, smooth_beta_t=10.0, smooth_beta_w=8000.0))
    total_area_m2 = float(sum(z.floor_area_m2 for z in rom_eval.config.zones))

    bsz = len(train_forcings)
    n_h = len(train_forcings[0]["t_out_c"])
    nz = rom_eval.n_zones

    # Pre-build batched training tensors
    exog_list, al_list, ah_list, om_list = [], [], [], []
    for idx_tr, (forc, fc) in enumerate(zip(train_forcings, train_forecasts)):
        ex, al, ah, om = build_exogenous_causal_features(forc, fc, ablate_day_of_year=ablate_day_of_year)
        if train_extra_exog_list is not None:
            ex = np.concatenate([ex, np.asarray(train_extra_exog_list[idx_tr], dtype=np.float64)], axis=1)
        exog_list.append(ex)
        al_list.append(al)
        ah_list.append(ah)
        om_list.append(om)

    z_t = torch.as_tensor(np.stack(exog_list, axis=0), dtype=torch.float64)  # (B, T, EXOG_DIM + K)
    obs_dim_eff = int(z_t.shape[2]) + STATE_FEATURE_DIM
    train_w_t = (
        torch.as_tensor(
            np.stack([np.asarray(w, dtype=np.float64)[:n_h] for w in train_hourly_weights_list], axis=0),
            dtype=torch.float64,
        )
        if train_hourly_weights_list is not None
        else None
    )
    al_t = torch.as_tensor(np.stack(al_list, axis=0), dtype=torch.float64).unsqueeze(-1).expand(bsz, n_h, nz)
    ah_t = torch.as_tensor(np.stack(ah_list, axis=0), dtype=torch.float64).unsqueeze(-1).expand(bsz, n_h, nz)
    om_t = torch.as_tensor(np.stack(om_list, axis=0), dtype=torch.bool).unsqueeze(-1).expand(bsz, n_h, nz)

    t_out_t = torch.as_tensor(np.stack([f["t_out_c"] for f in train_forcings], axis=0), dtype=torch.float64)
    rh_out_t = torch.as_tensor(np.stack([f["rh_out_percent"] for f in train_forcings], axis=0), dtype=torch.float64)
    solar_t = torch.as_tensor(np.stack([f["solar_rad_w_m2"] for f in train_forcings], axis=0), dtype=torch.float64)
    occ_t = torch.as_tensor(np.stack([f["occupancy_frac"] for f in train_forcings], axis=0), dtype=torch.float64)
    lts_t = torch.as_tensor(np.stack([f["lighting_frac"] for f in train_forcings], axis=0), dtype=torch.float64)
    eqp_t = torch.as_tensor(np.stack([f["equipment_frac"] for f in train_forcings], axis=0), dtype=torch.float64)
    tgnd_t = torch.as_tensor(np.stack([f["t_ground_c"] for f in train_forcings], axis=0), dtype=torch.float64)
    pressure_pa = float(train_forcings[0]["pressure_pa"])

    f6_th_t = torch.as_tensor(f6_traj.t_heat_sp_c, dtype=torch.float64).unsqueeze(0).expand(bsz, n_h, nz)
    f6_tc_t = torch.as_tensor(f6_traj.t_cool_sp_c, dtype=torch.float64).unsqueeze(0).expand(bsz, n_h, nz)
    f6_rh_t = torch.as_tensor(f6_traj.rh_hum_sp_percent, dtype=torch.float64).unsqueeze(0).expand(bsz, n_h, nz)
    f6_rd_t = torch.as_tensor(f6_traj.rh_dehum_sp_percent, dtype=torch.float64).unsqueeze(0).expand(bsz, n_h, nz)

    policy = CausalFeedbackPolicyNet(obs_dim=obs_dim_eff, hidden_dim=hidden_dim, act_dim=RESIDUAL_ACT_DIM)

    # Initial baseline validation audit (starts exactly at F6!)
    val_nom_thr = (
        val_fallback_thresholds
        if val_fallback_thresholds is not None
        else (make_damage_thresholds("nominal") if track_alt_selectors else None)
    )

    def _audit_val_checkpoint() -> tuple[dict[str, Any], float | None]:
        traj_v, ev_v = evaluate_policy_closed_loop(
            policy.act_numpy,
            rom_eval,
            val_forcing,
            f6_traj,
            val_forecast,
            object_profile=object_profile,
            thresholds_audit=thr,
            thresholds_obs=thr,
            include_visitor_comfort=include_visitor_comfort,
            t_cool_min_c=t_cool_min_c,
            rh_outer_min_percent=rh_outer_min_percent,
            ablate_day_of_year=ablate_day_of_year,
            extra_exog_features=val_extra_exog,
            hourly_objective_weight=val_hourly_weights,
            monthly_demand_spec=monthly_demand_spec,
        )
        v_nom_out: float | None = None
        if val_nom_thr is not None:
            _, v_nom_arr, _ = audit_f4_constraints_exact(
                rom_eval,
                val_forcing,
                traj_v.t_heat_sp_c[None],
                traj_v.t_cool_sp_c[None],
                traj_v.rh_hum_sp_percent[None],
                traj_v.rh_dehum_sp_percent[None],
                object_profile=object_profile,
                thresholds=val_nom_thr,
                include_visitor_comfort=include_visitor_comfort,
                t_cool_min_c=t_cool_min_c,
                rh_outer_min=rh_outer_min_percent,
                hourly_objective_weight=val_hourly_weights,
                monthly_demand_spec=monthly_demand_spec,
            )
            v_nom_out = float(v_nom_arr[0])
        return ev_v, v_nom_out

    val_init, val_init_nom = _audit_val_checkpoint()
    e_scale = max(float(val_init["objective_value"]), 1.0)
    best_state = {k: v.detach().clone() for k, v in policy.state_dict().items()}
    best_val_obj = float(val_init["objective_value"])
    best_val_eui = float(val_init["eui_kwh_m2"])
    best_val_viol = float(val_init["violation_a"])
    best_val_feas = bool(
        best_val_viol <= val_violation_tol
        or (val_fallback_thresholds is not None and val_init_nom is not None and val_init_nom <= val_violation_tol)
    )
    best_outer_iter = 0
    best_rank_key = _f5a_checkpoint_rank_key(
        0,
        best_val_obj,
        best_val_viol,
        val_violation_tol=val_violation_tol,
        val_viol_fallback=val_init_nom if val_fallback_thresholds is not None else None,
    )

    alt_trackers: dict[str, dict[str, Any]] | None = None
    if track_alt_selectors:
        assert val_init_nom is not None
        alt_specs = {
            "strict_1e6_s35": (F4_VIOLATION_TOL, False),
            "relaxed_1e3_s35": (1e-3, False),
            "relaxed_1e3_b_consistent": (1e-3, True),
        }
        alt_trackers = {}
        for aname, (atol, use_fb) in alt_specs.items():
            akey = _f5a_checkpoint_rank_key(
                0,
                best_val_obj,
                best_val_viol,
                val_violation_tol=atol,
                val_viol_fallback=val_init_nom if use_fb else None,
            )
            alt_trackers[aname] = {
                "tol": atol,
                "use_fb": use_fb,
                "rank_key": akey,
                "outer_iter": 0,
                "val_obj_a": best_val_obj,
                "val_eui_a": best_val_eui,
                "val_viol_a": best_val_viol,
                "val_viol_nom_a": val_init_nom,
                "state_dict": {k: v.detach().clone() for k, v in policy.state_dict().items()},
            }

    init_hist_entry: dict[str, float] = {
        "outer_iter": 0,
        "grad_steps": 0,
        "val_eui_a": best_val_eui,
        "val_viol_a": best_val_viol,
        "val_feas_a": float(best_val_feas),
        "train_eui_a": best_val_eui,
        "train_max_g": 0.0,
    }
    if val_init_nom is not None:
        init_hist_entry["val_viol_nom_a"] = float(val_init_nom)
    history: list[dict[str, float]] = [init_hist_entry]

    lam: torch.Tensor | None = None
    rho = float(rho_init)
    grad_steps = 0

    def _policy_setpoints_from_state(s_t: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        obs_all = torch.cat([z_t, s_t], dim=2)  # (B, T, 37)
        act_all = policy(obs_all).view(bsz, n_h, 4, nz)
        th_raw = f6_th_t + DELTA_T_MAX_C * act_all[:, :, 0, :]
        tc_raw = f6_tc_t + DELTA_T_MAX_C * act_all[:, :, 1, :]
        rh_raw = f6_rh_t + DELTA_RH_MAX_PCT * act_all[:, :, 2, :]
        rd_raw = f6_rd_t + DELTA_RH_MAX_PCT * act_all[:, :, 3, :]
        return _project_setpoints_torch(
            th_raw,
            tc_raw,
            rh_raw,
            rd_raw,
            t_lo_atl=al_t,
            t_hi_atl=ah_t,
            open_mask=om_t,
            include_visitor_comfort=include_visitor_comfort,
            t_cool_min_c=t_cool_min_c,
            rh_outer_min_percent=rh_outer_min_percent,
        )

    def _collect_pass0_states() -> torch.Tensor:
        t_list, r_list = [], []
        for idx_tr, (forc, fc) in enumerate(zip(train_forcings, train_forecasts)):
            sim = ClosedLoopMuseumSimulator(
                rom_smooth,
                forc,
                f6_traj,
                fc,
                object_profile=object_profile,
                thresholds=thr,
                include_visitor_comfort=include_visitor_comfort,
                t_cool_min_c=t_cool_min_c,
                rh_outer_min_percent=rh_outer_min_percent,
                ablate_day_of_year=ablate_day_of_year,
                extra_exog_features=train_extra_exog_list[idx_tr] if train_extra_exog_list is not None else None,
            )
            obs = sim.reset()
            ta = np.empty((n_h, nz), dtype=np.float64)
            ra = np.empty((n_h, nz), dtype=np.float64)
            for t in range(n_h):
                act = policy.act_numpy(obs)
                th, tc, rh, rd = sim.residual_action_to_setpoints(act, t)
                obs, info = sim.step_setpoints(th, tc, rh, rd)
                ta[t] = info["t_air_c"]
                ra[t] = info["rh_air_percent"]
            t_list.append(ta)
            r_list.append(ra)
        ta_t = torch.as_tensor(np.stack(t_list, axis=0), dtype=torch.float64)
        ra_t = torch.as_tensor(np.stack(r_list, axis=0), dtype=torch.float64)
        return _causal_state_features_from_rollout_torch(
            ta_t, ra_t, object_profile=object_profile, lm_min=thr.lm_min
        )

    for o_idx in range(n_outer):
        opt = torch.optim.Adam(policy.parameters(), lr=lr * (0.82 ** o_idx))
        s_pass0 = _collect_pass0_states()
        last_g: torch.Tensor | None = None
        last_eui = best_val_eui

        for inner_i in range(n_inner):
            opt.zero_grad()
            # Pass 1: rollout with pass-0 causal states -> differentiable closed-loop state s^(1)(theta)
            th1, tc1, rh1, rd1 = _policy_setpoints_from_state(s_pass0)
            out1 = rom_smooth.forward(
                t_out_c=t_out_t,
                rh_out_percent=rh_out_t,
                solar_rad_w_m2=solar_t,
                occupancy_frac=occ_t,
                lighting_frac=lts_t,
                equipment_frac=eqp_t,
                t_ground_c=tgnd_t,
                t_heat_sp_c=th1,
                t_cool_sp_c=tc1,
                rh_hum_sp_percent=rh1,
                rh_dehum_sp_percent=rd1,
                pressure_pa=pressure_pa,
            )
            s_pass1 = _causal_state_features_from_rollout_torch(
                out1["t_air_c"], out1["rh_air_percent"], object_profile=object_profile, lm_min=thr.lm_min
            )
            # Pass 2: closed-loop differentiable policy evaluation using s^(1)(theta)
            th2, tc2, rh2, rd2 = _policy_setpoints_from_state(s_pass1)
            out2 = rom_smooth.forward(
                t_out_c=t_out_t,
                rh_out_percent=rh_out_t,
                solar_rad_w_m2=solar_t,
                occupancy_frac=occ_t,
                lighting_frac=lts_t,
                equipment_frac=eqp_t,
                t_ground_c=tgnd_t,
                t_heat_sp_c=th2,
                t_cool_sp_c=tc2,
                rh_hum_sp_percent=rh2,
                rh_dehum_sp_percent=rd2,
                pressure_pa=pressure_pa,
            )

            elec_hr = torch.sum(out2["e_total_elec_kwh"], dim=2)  # (B, T)
            elec_b = torch.sum(elec_hr, dim=1)
            if train_w_t is not None:
                obj_b = torch.sum(elec_hr * train_w_t, dim=1)
            else:
                obj_b = elec_b
            if monthly_demand_spec is not None:
                obj_b = obj_b + torch_monthly_demand_cost(elec_hr, monthly_demand_spec)
            obj_e = torch.mean(obj_b) / e_scale

            g_shifted = _torch_constraints_batch(
                rom_smooth,
                out2,
                object_profile=object_profile,
                thresholds=thr,
                t_outer_min=F6_OUTER_T_MIN_C,
                t_outer_max=F6_OUTER_T_MAX_C,
                rh_outer_min=F6_OUTER_RH_MIN_PERCENT,
                rh_outer_max=F6_OUTER_RH_MAX_PERCENT,
                safety_margin=safety_margin_al,
            )
            if lam is None:
                lam = torch.zeros((bsz, g_shifted.shape[1]), dtype=torch.float64)

            pos = torch.clamp(lam + rho * g_shifted, min=0.0)
            al_pen = torch.mean(torch.sum((pos * pos - lam * lam) / (2.0 * rho), dim=1))
            # Mild action smoothness regularization
            tv_pen = 5.0e-5 * (
                torch.mean((tc2[:, 1:] - tc2[:, :-1]).pow(2))
                + 0.1 * torch.mean((rd2[:, 1:] - rd2[:, :-1]).pow(2))
            )
            loss = obj_e + al_pen + tv_pen
            loss.backward()
            torch.nn.utils.clip_grad_norm_(policy.parameters(), max_norm=5.0)
            opt.step()

            grad_steps += 1
            last_g = g_shifted.detach()
            last_eui = float(torch.mean(elec_b).item() / total_area_m2)
            # Refresh s_pass0 detach-updated from latest closed-loop pass1 for next inner step
            s_pass0 = s_pass1.detach()

        # Rockafellar-Wets dual multiplier update
        if last_g is not None and lam is not None:
            lam = torch.clamp(lam + rho * last_g, min=0.0, max=1.0e4)
            if float(torch.max(last_g).item()) > 0.0:
                rho = min(rho * rho_mult, rho_max)

        # Strict causal closed-loop validation checkpoint on held-out validation year
        val_ev, v_viol_nom = _audit_val_checkpoint()
        v_obj = float(val_ev["objective_value"])
        v_eui = float(val_ev["eui_kwh_m2"])
        v_viol = float(val_ev["violation_a"])
        v_feas = bool(
            v_viol <= val_violation_tol
            or (val_fallback_thresholds is not None and v_viol_nom is not None and v_viol_nom <= val_violation_tol)
        )
        cur_rank_key = _f5a_checkpoint_rank_key(
            o_idx + 1,
            v_obj,
            v_viol,
            val_violation_tol=val_violation_tol,
            val_viol_fallback=v_viol_nom if val_fallback_thresholds is not None else None,
        )
        if cur_rank_key < best_rank_key:
            best_rank_key = cur_rank_key
            best_state = {k: v.detach().clone() for k, v in policy.state_dict().items()}
            best_val_obj = v_obj
            best_val_eui = v_eui
            best_val_viol = v_viol
            best_val_feas = v_feas
            best_outer_iter = o_idx + 1

        if alt_trackers is not None:
            assert v_viol_nom is not None
            for trk in alt_trackers.values():
                ck = _f5a_checkpoint_rank_key(
                    o_idx + 1,
                    v_obj,
                    v_viol,
                    val_violation_tol=trk["tol"],
                    val_viol_fallback=v_viol_nom if trk["use_fb"] else None,
                )
                if ck < trk["rank_key"]:
                    trk["rank_key"] = ck
                    trk["outer_iter"] = o_idx + 1
                    trk["val_obj_a"] = v_obj
                    trk["val_eui_a"] = v_eui
                    trk["val_viol_a"] = v_viol
                    trk["val_viol_nom_a"] = v_viol_nom
                    trk["state_dict"] = {k: v.detach().clone() for k, v in policy.state_dict().items()}

        hist_entry: dict[str, float] = {
            "outer_iter": o_idx + 1,
            "grad_steps": grad_steps,
            "val_obj_a": v_obj,
            "val_eui_a": v_eui,
            "val_viol_a": v_viol,
            "val_feas_a": float(v_feas),
            "train_eui_a": last_eui,
            "train_max_g": float(torch.max(last_g).item()) if last_g is not None else 0.0,
        }
        if v_viol_nom is not None:
            hist_entry["val_viol_nom_a"] = float(v_viol_nom)
        history.append(hist_entry)

    policy.load_state_dict(best_state)
    sel_mode = (
        "two_tier_b_consistent"
        if val_fallback_thresholds is not None
        else ("relaxed" if val_violation_tol > F4_VIOLATION_TOL else "strict")
    )
    rep = F5aDPCReport(
        seed=int(seed),
        object_profile=object_profile,
        val_eui_a_kwh_m2=best_val_eui,
        val_violation_a=best_val_viol,
        val_feasible_a=best_val_feas,
        n_outer_iters=n_outer,
        n_grad_steps=grad_steps,
        history=history,
        policy_state_dict=best_state,
        val_violation_tol=float(val_violation_tol),
        selected_outer_iter=int(best_outer_iter),
        selector_mode=sel_mode,
        alt_checkpoints=alt_trackers,
    )
    return policy, rep
