"""F6 Controller: damage-model-derived widest safe static deadband (annual or seasonal).

Implements Task S3.2 (``docs/PLAN_ISCIENCE.md`` Sec 5.4 & ``docs/TASKS.md`` S3.2):
keeps the simple dual-setpoint deadband control architecture of F2, but derives
the temperature and relative-humidity deadband ``[T_lo, T_hi] x [RH_lo, RH_hi]``
directly from the museum object response and damage models (S2.2/S2.3) so that
all active preservation risk indicators remain strictly within literature-backed
thresholds while minimizing annual HVAC electricity (breaking ties toward the
widest safe deadband).

Default comparison basis (``docs/DECISIONS.md``, 2026-12-01):
  ``include_visitor_comfort=True`` enforces Kramer (2017) 90% Adaptive
  Temperature Limits (ATL) during museum opening hours (+1 h preconditioning).
  No-comfort results (``include_visitor_comfort=False``) are supported in
  parallel as supplementary reference.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from ..damage import (
    ACTIVATION_ENERGY_PAPER_J_MOL,
    ACTIVATION_ENERGY_VARNISH_J_MOL,
    METAL_CRH_PRESETS,
    biological_mould_risk,
    chemical_degradation_risk,
    mechanical_strain_risk,
    metal_corrosion_risk,
)
from ..objects import first_order_lowpass, load_object_specs
from ..rom import MuseumROM
from .best_static import SEASON_NAMES, _season_indices, _smooth_circular_time_axis
from .common import (
    SetpointTrajectory,
    kramer_adaptive_temperature_limits,
    opening_hours_mask,
)

OBJECT_PROFILES: tuple[str, ...] = (
    "panel_painting",
    "wooden_sculpture",
    "wooden_furniture",
    "paper",
    "bronze",
    "mixed_organic",
    "mixed_all",
)

SENSITIVITY_MODES: tuple[str, ...] = ("stricter_20pct", "nominal", "looser_20pct")

# Physical outer air safety bounds for F6 search (documented in docs/DAMAGE_MODELS.md & envelopes.yaml):
#   T in [10, 30] C: ASHRAE Class B outer temperature safety bounds (freeze/condensation to wax softening)
#   RH in [15, 75]% RH: wood tensile-failure cliff (~14% RH) to Sedlbauer LIM_I mould onset (~75% RH)
F6_OUTER_T_MIN_C: float = 10.0
F6_OUTER_T_MAX_C: float = 30.0
F6_OUTER_RH_MIN_PERCENT: float = 15.0
F6_OUTER_RH_MAX_PERCENT: float = 75.0

_OBJECT_SPECS_CACHE = load_object_specs()


@dataclass(frozen=True)
class DamageThresholds:
    """Literature-backed preservation risk thresholds for F6 (and F4) constraints.

    Provenance (detailed in ``docs/DAMAGE_MODELS.md`` & ``paper/iscience/references.bib``):
      * ``lm_min = 0.75``: Martens (2012, Ch. 5 Sec 5.3, p. 106, Fig. 5.15) chemical
        degradation risk boundary (``LM < 0.75`` high risk; ``0.75 <= LM < 1.0`` medium;
        ``LM >= 1.0`` low risk).
      * ``mould_index_max = 0.10``: Sedlbauer (2001), Krus, Kilian & Sedlbauer (2007,
        Fig. 1, p. 186), and Martens (2012, Sec 5.2.2, p. 102) germination initiation
        occurs at ``G = 1.0``; ``0.10`` enforces a 10x margin below germination onset.
      * ``mech_strain_ratio_max = 0.80``: Mecklenburg, Tumosa & Erhardt (1998, pp. 466-468,
        Fig. 4a) and Martens (2012, p. 53 Fig. 3.3, p. 56 Fig. 3.5, p. 105 Fig. 5.13)
        tangential wood yield strain ``eps_yield = 0.004``; ``0.80`` keeps peak elastic
        strain 20% below irreversible yield so even the ``+20%`` looser sensitivity
        (``0.96``) remains strictly inside the elastic regime ``< 1.0``.
      * ``bronze_rh_crit_percent = 42.0``: CCI *Caring for Metal Objects* citing Rimmer,
        Thickett, Watkinson & Ganiaris (2013) (``< 42% RH`` low corrosion risk for
        chloride-contaminated copper/bronze; ``-20%`` stricter = ``33.6%`` sits between
        Scott 1990 ``35%`` and ASHRAE dry-room ``30%``; ``+20%`` looser = ``50.4%`` sits
        below the ``55%`` cyclic bronze-disease outbreak level).
      * ``bronze_exceed_frac_max = 0.05``: allows at most 5% of annual hours (438 h/yr)
        above ``bronze_rh_crit_percent``, matching standard 95% compliance tolerance.
    """

    sensitivity_mode: str = "nominal"
    lm_min: float = 0.75
    mould_index_max: float = 0.10
    mech_strain_ratio_max: float = 0.80
    bronze_rh_crit_percent: float = float(METAL_CRH_PRESETS["bronze_chloride"])
    bronze_exceed_frac_max: float = 0.05

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_damage_thresholds(sensitivity_mode: str = "nominal") -> DamageThresholds:
    """Return nominal or +-20% sensitivity ``DamageThresholds``."""
    if sensitivity_mode == "nominal":
        return DamageThresholds(
            sensitivity_mode="nominal",
            lm_min=0.75,
            mould_index_max=0.10,
            mech_strain_ratio_max=0.80,
            bronze_rh_crit_percent=42.0,
            bronze_exceed_frac_max=0.05,
        )
    if sensitivity_mode == "stricter_20pct":
        return DamageThresholds(
            sensitivity_mode="stricter_20pct",
            lm_min=round(0.75 * 1.2, 4),
            mould_index_max=round(0.10 * 0.8, 4),
            mech_strain_ratio_max=round(0.80 * 0.8, 4),
            bronze_rh_crit_percent=round(42.0 * 0.8, 4),
            bronze_exceed_frac_max=0.05,
        )
    if sensitivity_mode == "looser_20pct":
        return DamageThresholds(
            sensitivity_mode="looser_20pct",
            lm_min=round(0.75 * 0.8, 4),
            mould_index_max=round(0.10 * 1.2, 4),
            mech_strain_ratio_max=round(0.80 * 1.2, 4),
            bronze_rh_crit_percent=round(42.0 * 1.2, 4),
            bronze_exceed_frac_max=0.05,
        )
    raise ValueError(f"Unknown sensitivity_mode '{sensitivity_mode}'. Expected one of {SENSITIVITY_MODES}.")


def _active_categories(object_profile: str) -> tuple[str, ...]:
    if object_profile in ("panel_painting", "wooden_sculpture", "wooden_furniture", "paper", "bronze"):
        return (object_profile,)
    if object_profile == "mixed_organic":
        return ("panel_painting", "wooden_sculpture", "wooden_furniture", "paper")
    if object_profile == "mixed_all":
        return ("panel_painting", "wooden_sculpture", "wooden_furniture", "paper", "bronze")
    raise ValueError(f"Unknown object_profile '{object_profile}'. Expected one of {OBJECT_PROFILES}.")


@dataclass(frozen=True)
class F6SearchReport:
    """Audit record of F6 object-band optimization, derived bounds, and constraint margins."""

    object_profile: str
    seasonal: bool
    include_visitor_comfort: bool
    thresholds: DamageThresholds
    outer_bounds: dict[str, float]
    derived_band: dict[str, Any]
    feasible: bool
    max_violation: float
    best_total_elec_kwh: float
    coarse_best_elec_kwh: float
    n_rom_evaluations: int
    transition_days: float
    binding_margins: dict[str, float]


def check_object_damage_violation(
    t_air_batch: np.ndarray,
    rh_air_batch: np.ndarray,
    object_profile: str,
    thresholds: DamageThresholds,
    *,
    tau_scale: float = 1.0,
) -> tuple[np.ndarray, list[dict[str, float]]]:
    """Vectorized exact damage constraint evaluation for batch ``(B, T, 5)`` air trajectories.

    Uses periodic 2-year warm-up (identical to ``evaluate_rollout`` in ``common.py``) and
    evaluates only the hygroscopic response channels required by ``object_profile``.
    """
    cats = _active_categories(object_profile)
    b_size, n_hours, _ = t_air_batch.shape
    max_viol = np.zeros(b_size, dtype=np.float64)
    margins: list[dict[str, float]] = [{} for _ in range(b_size)]

    rh_periodic = None
    if any(c in ("panel_painting", "wooden_sculpture", "wooden_furniture") for c in cats):
        rh_periodic = np.concatenate([rh_air_batch, rh_air_batch], axis=1)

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

            chem = chemical_degradation_risk(t_air_batch, rh_surf, ACTIVATION_ENERGY_VARNISH_J_MOL, time_axis=1)
            lm_worst = np.min(chem.lm_equivalent, axis=1)
            v_lm = np.maximum(0.0, (thresholds.lm_min - lm_worst) / max(thresholds.lm_min, 1e-6))

            bio = biological_mould_risk(t_air_batch, rh_surf, substrate="I", dt_hours=1.0, time_axis=1)
            mould_max = np.max(bio.germination_index, axis=1)
            v_mould = np.maximum(0.0, (mould_max - thresholds.mould_index_max) / max(thresholds.mould_index_max, 1e-6))

            if cat == "wooden_furniture":
                mech = mechanical_strain_risk(rh_bulk, None, mode="acclimatized", time_axis=1)
            else:
                mech = mechanical_strain_risk(rh_surf, rh_bulk, mode="gradient", time_axis=1)
            sr_worst = np.max(mech.exact_max_strain_ratio, axis=1)
            v_sr = np.maximum(0.0, (sr_worst - thresholds.mech_strain_ratio_max) / max(thresholds.mech_strain_ratio_max, 1e-6))

            max_viol = np.maximum(max_viol, np.maximum(v_lm, np.maximum(v_mould, v_sr)))
            for i in range(b_size):
                margins[i][f"{cat}_lm_margin"] = float(lm_worst[i] - thresholds.lm_min)
                margins[i][f"{cat}_mould_margin"] = float(thresholds.mould_index_max - mould_max[i])
                margins[i][f"{cat}_sr_margin"] = float(thresholds.mech_strain_ratio_max - sr_worst[i])

        elif cat == "paper":
            chem_p = chemical_degradation_risk(t_air_batch, rh_air_batch, ACTIVATION_ENERGY_PAPER_J_MOL, time_axis=1)
            lm_worst = np.min(chem_p.lm_equivalent, axis=1)
            v_lm = np.maximum(0.0, (thresholds.lm_min - lm_worst) / max(thresholds.lm_min, 1e-6))

            bio_p = biological_mould_risk(t_air_batch, rh_air_batch, substrate="I", dt_hours=1.0, time_axis=1)
            mould_max = np.max(bio_p.germination_index, axis=1)
            v_mould = np.maximum(0.0, (mould_max - thresholds.mould_index_max) / max(thresholds.mould_index_max, 1e-6))

            max_viol = np.maximum(max_viol, np.maximum(v_lm, v_mould))
            for i in range(b_size):
                margins[i]["paper_lm_margin"] = float(lm_worst[i] - thresholds.lm_min)
                margins[i]["paper_mould_margin"] = float(thresholds.mould_index_max - mould_max[i])

        elif cat == "bronze":
            met = metal_corrosion_risk(
                rh_air_batch,
                rh_crit=thresholds.bronze_rh_crit_percent,
                dt_hours=1.0,
                time_axis=1,
            )
            frac_worst = np.max(met.exceedance_fraction_exact, axis=1)
            v_met = np.maximum(
                0.0,
                (frac_worst - thresholds.bronze_exceed_frac_max) / max(thresholds.bronze_exceed_frac_max, 1e-6),
            )
            max_viol = np.maximum(max_viol, v_met)
            for i in range(b_size):
                margins[i]["bronze_exceed_frac_margin"] = float(thresholds.bronze_exceed_frac_max - frac_worst[i])

    return max_viol, margins


def _apply_atl_comfort_to_band(
    t_lo_b: np.ndarray,
    t_hi_b: np.ndarray,
    t_lo_atl: np.ndarray,
    t_hi_atl: np.ndarray,
    open_mask_1d: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Intersect ``[t_lo, t_hi]`` with opening-hour ATL; enforce ATL when disjoint so comfort stays 100%."""
    atl_lo = t_lo_atl[None, :, None]
    atl_hi = t_hi_atl[None, :, None]
    lo_int = np.maximum(t_lo_b, atl_lo)
    hi_int = np.minimum(t_hi_b, atl_hi)
    below = t_hi_b < atl_lo
    above = t_lo_b > atl_hi
    lo_int = np.where(below, atl_lo, np.where(above, atl_hi, lo_int))
    hi_int = np.where(below, atl_lo, np.where(above, atl_hi, hi_int))
    mask = open_mask_1d[None, :, None]
    return np.where(mask, lo_int, t_lo_b), np.where(mask, hi_int, t_hi_b)


def _eval_band_candidates(
    rom: MuseumROM,
    forcing: dict[str, Any],
    t_lo_b: np.ndarray,
    t_hi_b: np.ndarray,
    rh_lo_b: np.ndarray,
    rh_hi_b: np.ndarray,
    object_profile: str,
    thresholds: DamageThresholds,
    *,
    chunk_size: int = 32,
    tau_scale: float = 1.0,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, float]]]:
    """Evaluate batch ``(B, T, 5)`` deadbands for annual electricity [kWh] and exact damage violation."""
    n_cand = t_lo_b.shape[0]
    elecs = np.empty(n_cand, dtype=np.float64)
    viols = np.empty(n_cand, dtype=np.float64)
    all_margins: list[dict[str, float]] = []

    t_out = forcing["t_out_c"]
    rh_out = forcing["rh_out_percent"]
    solar = forcing["solar_rad_w_m2"]
    occ = forcing["occupancy_frac"]
    lts = forcing["lighting_frac"]
    eqp = forcing["equipment_frac"]
    t_gnd = forcing["t_ground_c"]
    patm = forcing["pressure_pa"]

    for start in range(0, n_cand, chunk_size):
        end = min(start + chunk_size, n_cand)
        b = end - start
        out = rom.forward(
            t_out_c=np.broadcast_to(t_out[None, :], (b, t_out.shape[0])),
            rh_out_percent=np.broadcast_to(rh_out[None, :], (b, rh_out.shape[0])),
            solar_rad_w_m2=np.broadcast_to(solar[None, :, :], (b,) + solar.shape),
            occupancy_frac=np.broadcast_to(occ[None, :], (b, occ.shape[0])),
            lighting_frac=np.broadcast_to(lts[None, :], (b, lts.shape[0])),
            equipment_frac=np.broadcast_to(eqp[None, :], (b, eqp.shape[0])),
            t_ground_c=np.broadcast_to(t_gnd[None, :], (b, t_gnd.shape[0])),
            t_heat_sp_c=t_lo_b[start:end],
            t_cool_sp_c=t_hi_b[start:end],
            rh_hum_sp_percent=rh_lo_b[start:end],
            rh_dehum_sp_percent=rh_hi_b[start:end],
            pressure_pa=patm,
        )
        elecs[start:end] = np.sum(out["total_elec_kwh"], axis=1)
        v_chunk, m_chunk = check_object_damage_violation(
            out["t_air_c"], out["rh_air_percent"], object_profile, thresholds, tau_scale=tau_scale
        )
        viols[start:end] = v_chunk
        all_margins.extend(m_chunk)

    return elecs, viols, all_margins


def _make_grid_vals(lo: float, hi: float, step: float, extra: tuple[float, ...] = ()) -> np.ndarray:
    vals = np.round(np.arange(lo, hi + 1e-9, float(step)), 4)
    if vals.size == 0 or vals[-1] < hi - 1e-6:
        vals = np.append(vals, round(float(hi), 4))
    for ex in extra:
        if lo - 1e-6 <= ex <= hi + 1e-6:
            vals = np.append(vals, round(float(ex), 4))
    return np.unique(np.clip(vals, lo, hi))


def _band_pairs(vals_lo: np.ndarray, vals_hi: np.ndarray) -> list[tuple[float, float]]:
    return [(float(a), float(b)) for a in vals_lo for b in vals_hi if a <= b + 1e-9]


def _coord_and_shift_pairs(
    cur_lo: float,
    cur_hi: float,
    *,
    bound_lo: float,
    bound_hi: float,
    step: float,
    radius: float | None = None,
    extra: tuple[float, ...] = (),
) -> list[tuple[float, float]]:
    """Generate O(N) candidate ``(lo, hi)`` moves: vary ``lo``, vary ``hi``, and shift ``(lo+d, hi+d)``.

    Includes simultaneous shift moves so width-constrained bands (e.g., mechanical strain limit)
    can slide cleanly across the domain without needing an O(N^2) Cartesian grid.
    """
    if radius is None:
        lo_vals = _make_grid_vals(bound_lo, cur_hi, step, extra=extra + (cur_lo,))
        hi_vals = _make_grid_vals(cur_lo, bound_hi, step, extra=extra + (cur_hi,))
        shifts = np.arange(-(cur_lo - bound_lo), (bound_hi - cur_hi) + 1e-9, float(step))
    else:
        lo_vals = _make_grid_vals(
            max(bound_lo, cur_lo - radius), min(cur_hi, cur_lo + radius), step, extra=extra + (cur_lo,)
        )
        hi_vals = _make_grid_vals(
            max(cur_lo, cur_hi - radius), min(bound_hi, cur_hi + radius), step, extra=extra + (cur_hi,)
        )
        shifts = np.arange(-radius, radius + 1e-9, float(step))

    cur_lo_c = float(np.clip(cur_lo, bound_lo, bound_hi))
    cur_hi_c = float(np.clip(cur_hi, cur_lo_c, bound_hi))
    out: list[tuple[float, float]] = [(round(cur_lo_c, 4), round(cur_hi_c, 4))]
    for lv in lo_vals:
        if lv <= cur_hi + 1e-9:
            out.append((round(float(lv), 4), round(cur_hi, 4)))
    for hv in hi_vals:
        if cur_lo <= hv + 1e-9:
            out.append((round(cur_lo, 4), round(float(hv), 4)))
    for d in shifts:
        nlo = round(float(np.clip(cur_lo + d, bound_lo, bound_hi)), 4)
        nhi = round(float(np.clip(cur_hi + d, bound_lo, bound_hi)), 4)
        if nlo <= nhi + 1e-9:
            out.append((nlo, nhi))
    return list(dict.fromkeys(out))


def _score_candidate(
    elec_kwh: float,
    viol: float,
    width_score: float,
    width_tiebreak: float = 0.05,
) -> tuple[int, float]:
    """Lexicographic key: strictly feasible beats infeasible; among feasible, minimize elec with wider-band tiebreak."""
    if viol <= 1e-12:
        return (0, float(elec_kwh) - width_tiebreak * float(width_score))
    return (1, float(viol) * 1e9 + float(elec_kwh))


def optimize_f6_object_band(
    rom: MuseumROM,
    forcing: dict[str, Any],
    *,
    object_profile: str = "panel_painting",
    seasonal: bool = False,
    include_visitor_comfort: bool = True,
    preconditioning_hours: int = 1,
    thresholds: DamageThresholds | None = None,
    sensitivity_mode: str = "nominal",
    t_outer_min_c: float = F6_OUTER_T_MIN_C,
    t_outer_max_c: float = F6_OUTER_T_MAX_C,
    rh_outer_min_percent: float = F6_OUTER_RH_MIN_PERCENT,
    rh_outer_max_percent: float = F6_OUTER_RH_MAX_PERCENT,
    t_coarse_step_c: float = 2.0,
    rh_coarse_step_percent: float = 5.0,
    t_fine_step_c: float = 0.5,
    rh_fine_step_percent: float = 1.0,
    transition_days: float = 3.0,
    warm_start_annual: tuple[float, float, float, float] | None = None,
    extra_seed_bands: list[dict[str, Any]] | None = None,
    tau_scale: float = 1.0,
) -> tuple[SetpointTrajectory, F6SearchReport]:
    """Search the widest lowest-energy safe static deadband (annual or 4-season) for ``object_profile``.

    Procedure (deterministic, batched, and exact against Sec 5.5 damage metrics):
      1. **Annual search** (always run unless ``warm_start_annual`` is provided for seasonal mode):
         - Stage 1: Global structured screening over guaranteed-feasible seeds + coarse RH & T bands.
         - Stage 2: Alternating coarse coordinate + simultaneous window-shift sweeps over
           ``(T_lo, T_hi)`` (step ``t_coarse_step_c``) and ``(RH_lo, RH_hi)`` (step
           ``rh_coarse_step_percent``).
         - Stage 3: Local fine coordinate + shift refinement (``t_fine_step_c = 0.5 C``,
           ``rh_fine_step_percent = 1.0% RH``).
      2. **Seasonal search** (when ``seasonal=True``):
         - Warm-starts all 4 meteorological seasons (DJF/MAM/JJA/SON) at the optimal annual band
           so ``E(F6_seasonal) <= E(F6_annual)`` is guaranteed.
         - Applies a 3-day (``72 h``) circular linear transition ramp across season boundaries.
         - Alternates per-season coarse and local-fine coordinate + shift sweeps enforcing exact
           full-year preservation feasibility across all active mechanisms.
    """
    if object_profile not in OBJECT_PROFILES:
        raise ValueError(f"Unknown object_profile '{object_profile}'. Expected one of {OBJECT_PROFILES}.")

    thr = thresholds if thresholds is not None else make_damage_thresholds(sensitivity_mode)
    t_out = np.asarray(forcing["t_out_c"], dtype=np.float64)
    n_hours = int(t_out.shape[0])
    n_zones = rom.n_zones

    t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out)
    open_mask_1d = opening_hours_mask(
        n_hours,
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
        preconditioning_hours=preconditioning_hours,
    )

    extra_rh = (round(thr.bronze_rh_crit_percent, 4), round(thr.bronze_rh_crit_percent - 1.0, 4))
    n_evals = 0

    def _build_annual_batch(
        bands: list[tuple[float, float, float, float]],
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        b = len(bands)
        tl = np.empty((b, n_hours, n_zones), dtype=np.float64)
        th = np.empty((b, n_hours, n_zones), dtype=np.float64)
        rl = np.empty((b, n_hours, n_zones), dtype=np.float64)
        rh = np.empty((b, n_hours, n_zones), dtype=np.float64)
        for i, (a, c, d, e) in enumerate(bands):
            tl[i] = a
            th[i] = c
            rl[i] = d
            rh[i] = e
        if include_visitor_comfort:
            tl, th = _apply_atl_comfort_to_band(tl, th, t_lo_atl, t_hi_atl, open_mask_1d)
        return tl, th, rl, rh

    def _eval_annual_list(
        bands: list[tuple[float, float, float, float]],
    ) -> tuple[int, float, float, dict[str, float]]:
        nonlocal n_evals
        tl, th, rl, rh = _build_annual_batch(bands)
        elecs, viols, margs = _eval_band_candidates(rom, forcing, tl, th, rl, rh, object_profile, thr, tau_scale=tau_scale)
        n_evals += len(bands)
        best_idx = 0
        best_key = _score_candidate(
            elecs[0], viols[0], (bands[0][1] - bands[0][0]) + 0.5 * (bands[0][3] - bands[0][2])
        )
        for i in range(1, len(bands)):
            w = (bands[i][1] - bands[i][0]) + 0.5 * (bands[i][3] - bands[i][2])
            k = _score_candidate(elecs[i], viols[i], w)
            if k < best_key:
                best_key = k
                best_idx = i
        return best_idx, float(elecs[best_idx]), float(viols[best_idx]), margs[best_idx]

    if seasonal and warm_start_annual is not None:
        cur_t_lo, cur_t_hi, cur_rh_lo, cur_rh_hi = (float(x) for x in warm_start_annual)
        _, best_elec, best_viol, best_marg = _eval_annual_list([(cur_t_lo, cur_t_hi, cur_rh_lo, cur_rh_hi)])
        coarse_best_elec = best_elec
    else:
        # --- Annual Stage 1: guaranteed-feasible seeds + structured global coarse screening ---
        br_cap = round(min(rh_outer_max_percent, max(rh_outer_min_percent, thr.bronze_rh_crit_percent - 0.5)), 2)
        raw_seed_bands: list[tuple[float, float, float, float]] = [
            (21.0, 21.0, 50.0, 50.0),
            (18.0, 21.0, 35.0, 40.0),
            (16.0, 20.0, 25.0, 32.0),
            (14.0, 20.0, 15.0, br_cap),
            (10.0, 30.0, 15.0, br_cap),
            (10.0, 30.0, 15.0, 75.0),
            (10.0, 30.0, 25.0, 65.0),
            (10.0, 30.0, 35.0, 60.0),
            (10.0, 26.0, 20.0, 70.0),
            (10.0, 24.0, 25.0, 55.0),
            (14.0, 26.0, 30.0, 65.0),
            (16.0, 25.0, 40.0, 60.0),
            (16.0, 22.0, 25.0, 45.0),
            (14.0, 22.0, 15.0, 45.0),
            (10.0, 22.0, 30.0, 50.0),
            (10.0, 28.0, 40.0, 70.0),
        ]
        # Add coarse RH pairs at wide-T=[12, 26] and a coupled (T_hi, RH_hi) iso-LM grid for warm-humid climates
        rh_scr_vals = _make_grid_vals(rh_outer_min_percent, rh_outer_max_percent, 15.0, extra=extra_rh)
        for rl_v, rh_v in _band_pairs(rh_scr_vals, rh_scr_vals):
            raw_seed_bands.append((12.0, 26.0, rl_v, rh_v))
        for th_v in (16.0, 18.5, 21.0, 24.0, 27.0):
            for rh_v in (45.0, 52.0, 58.0, 65.0, 72.0):
                raw_seed_bands.append((t_outer_min_c, th_v, rh_outer_min_percent, rh_v))
        # Clamp all seeds to active outer bounds (no-op for default [10, 30] C x [15, 75]% RH)
        seed_bands: list[tuple[float, float, float, float]] = []
        for tl_s, th_s, rl_s, rh_s in raw_seed_bands:
            tl_c = float(np.clip(tl_s, t_outer_min_c, t_outer_max_c))
            th_c = float(np.clip(th_s, t_outer_min_c, t_outer_max_c))
            rl_c = float(np.clip(rl_s, rh_outer_min_percent, rh_outer_max_percent))
            rh_c = float(np.clip(rh_s, rh_outer_min_percent, rh_outer_max_percent))
            if tl_c <= th_c + 1e-9 and rl_c <= rh_c + 1e-9:
                seed_bands.append((tl_c, th_c, rl_c, rh_c))
        seed_bands = list(dict.fromkeys(seed_bands))

        bi, best_elec, best_viol, best_marg = _eval_annual_list(seed_bands)
        cur_t_lo, cur_t_hi, cur_rh_lo, cur_rh_hi = seed_bands[bi]
        best_key = _score_candidate(best_elec, best_viol, (cur_t_hi - cur_t_lo) + 0.5 * (cur_rh_hi - cur_rh_lo))

        # --- Annual Stage 2: alternating coarse coordinate + window-shift + coupled (T_hi, RH_hi) sweeps ---
        for _ in range(3):
            improved = False
            t_moves = _coord_and_shift_pairs(
                cur_t_lo, cur_t_hi, bound_lo=t_outer_min_c, bound_hi=t_outer_max_c, step=t_coarse_step_c
            )
            cands_t = [(a, b, cur_rh_lo, cur_rh_hi) for a, b in t_moves]
            idx_t, e_t, v_t, m_t = _eval_annual_list(cands_t)
            bt = cands_t[idx_t]
            kt = _score_candidate(e_t, v_t, (bt[1] - bt[0]) + 0.5 * (bt[3] - bt[2]))
            if kt < best_key:
                best_key, best_elec, best_viol, best_marg = kt, e_t, v_t, m_t
                cur_t_lo, cur_t_hi = bt[0], bt[1]
                improved = True

            rh_moves = _coord_and_shift_pairs(
                cur_rh_lo,
                cur_rh_hi,
                bound_lo=rh_outer_min_percent,
                bound_hi=rh_outer_max_percent,
                step=rh_coarse_step_percent,
                extra=extra_rh,
            )
            cands_r = [(cur_t_lo, cur_t_hi, a, b) for a, b in rh_moves]
            idx_r, e_r, v_r, m_r = _eval_annual_list(cands_r)
            br = cands_r[idx_r]
            kr = _score_candidate(e_r, v_r, (br[1] - br[0]) + 0.5 * (br[3] - br[2]))
            if kr < best_key:
                best_key, best_elec, best_viol, best_marg = kr, e_r, v_r, m_r
                cur_rh_lo, cur_rh_hi = br[2], br[3]
                improved = True

            # Coupled anti-diagonal (T_hi, RH_hi) trade-off move along constant-LM ridge
            cands_tr: list[tuple[float, float, float, float]] = [(cur_t_lo, cur_t_hi, cur_rh_lo, cur_rh_hi)]
            for dt in (-6.0, -4.0, -2.0, -1.0, 1.0, 2.0, 4.0, 6.0):
                for slope in (2.5, 3.5, 5.0):
                    nth = round(float(np.clip(cur_t_hi + dt, cur_t_lo, t_outer_max_c)), 4)
                    nrh = round(float(np.clip(cur_rh_hi - slope * dt, cur_rh_lo, rh_outer_max_percent)), 4)
                    cands_tr.append((cur_t_lo, nth, cur_rh_lo, nrh))
            cands_tr = list(dict.fromkeys(cands_tr))
            idx_tr, e_tr, v_tr, m_tr = _eval_annual_list(cands_tr)
            btr = cands_tr[idx_tr]
            ktr = _score_candidate(e_tr, v_tr, (btr[1] - btr[0]) + 0.5 * (btr[3] - btr[2]))
            if ktr < best_key:
                best_key, best_elec, best_viol, best_marg = ktr, e_tr, v_tr, m_tr
                cur_t_hi, cur_rh_hi = btr[1], btr[3]
                improved = True

            if not improved:
                break

        coarse_best_elec = best_elec

        # --- Annual Stage 3: local fine coordinate + shift refinement (<=0.5 C, <=1.0% RH) ---
        for _ in range(2):
            improved = False
            tf_moves = _coord_and_shift_pairs(
                cur_t_lo,
                cur_t_hi,
                bound_lo=t_outer_min_c,
                bound_hi=t_outer_max_c,
                step=t_fine_step_c,
                radius=t_coarse_step_c,
            )
            cands_tf = [(a, b, cur_rh_lo, cur_rh_hi) for a, b in tf_moves]
            idx_tf, e_tf, v_tf, m_tf = _eval_annual_list(cands_tf)
            btf = cands_tf[idx_tf]
            ktf = _score_candidate(e_tf, v_tf, (btf[1] - btf[0]) + 0.5 * (btf[3] - btf[2]))
            if ktf < best_key:
                best_key, best_elec, best_viol, best_marg = ktf, e_tf, v_tf, m_tf
                cur_t_lo, cur_t_hi = btf[0], btf[1]
                improved = True

            rf_moves = _coord_and_shift_pairs(
                cur_rh_lo,
                cur_rh_hi,
                bound_lo=rh_outer_min_percent,
                bound_hi=rh_outer_max_percent,
                step=rh_fine_step_percent,
                radius=rh_coarse_step_percent,
                extra=extra_rh,
            )
            cands_rf = [(cur_t_lo, cur_t_hi, a, b) for a, b in rf_moves]
            idx_rf, e_rf, v_rf, m_rf = _eval_annual_list(cands_rf)
            brf = cands_rf[idx_rf]
            krf = _score_candidate(e_rf, v_rf, (brf[1] - brf[0]) + 0.5 * (brf[3] - brf[2]))
            if krf < best_key:
                best_key, best_elec, best_viol, best_marg = krf, e_rf, v_rf, m_rf
                cur_rh_lo, cur_rh_hi = brf[2], brf[3]
                improved = True

            if not improved:
                break

    if not seasonal:
        tl_f, th_f, rl_f, rh_f = _build_annual_batch([(cur_t_lo, cur_t_hi, cur_rh_lo, cur_rh_hi)])
        final_t_lo, final_t_hi, final_rh_lo, final_rh_hi = tl_f[0], th_f[0], rl_f[0], rh_f[0]
        derived_band: dict[str, Any] = {
            "t_lo_c": float(cur_t_lo),
            "t_hi_c": float(cur_t_hi),
            "rh_lo_percent": float(cur_rh_lo),
            "rh_hi_percent": float(cur_rh_hi),
        }
        used_trans_days = 0.0
    else:
        s_idx_h = _season_indices(n_hours)
        active_seasons = [s for s in range(4) if np.any(s_idx_h == s)]
        trans_hours = 0
        if transition_days > 0.0 and n_hours >= 240:
            trans_hours = max(1, min(int(round(transition_days * 24.0)), n_hours // 12))
        used_trans_days = float(transition_days) if trans_hours > 1 else 0.0

        # Warm-start all 4 seasons from optimal annual band -> guarantees feasibility & E_seas <= E_ann
        seas_bands = np.tile(
            np.array([cur_t_lo, cur_t_hi, cur_rh_lo, cur_rh_hi], dtype=np.float64),
            (4, 1),
        )

        def _build_seasonal_batch(
            sb_batch: np.ndarray,
        ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
            b = sb_batch.shape[0]
            tl = np.broadcast_to(sb_batch[:, s_idx_h, 0:1], (b, n_hours, n_zones)).copy()
            th = np.broadcast_to(sb_batch[:, s_idx_h, 1:2], (b, n_hours, n_zones)).copy()
            rl = np.broadcast_to(sb_batch[:, s_idx_h, 2:3], (b, n_hours, n_zones)).copy()
            rh = np.broadcast_to(sb_batch[:, s_idx_h, 3:4], (b, n_hours, n_zones)).copy()
            if trans_hours > 1:
                tl = _smooth_circular_time_axis(tl, trans_hours)
                th = _smooth_circular_time_axis(th, trans_hours)
                rl = _smooth_circular_time_axis(rl, trans_hours)
                rh = _smooth_circular_time_axis(rh, trans_hours)
            if include_visitor_comfort:
                tl, th = _apply_atl_comfort_to_band(tl, th, t_lo_atl, t_hi_atl, open_mask_1d)
            return tl, th, rl, rh

        def _seasonal_width(sb: np.ndarray) -> float:
            return float(np.mean((sb[:, 1] - sb[:, 0]) + 0.5 * (sb[:, 3] - sb[:, 2])))

        def _eval_seasonal_batch(sb_batch: np.ndarray) -> tuple[int, float, float, dict[str, float]]:
            nonlocal n_evals
            tl, th, rl, rh = _build_seasonal_batch(sb_batch)
            elecs, viols, margs = _eval_band_candidates(rom, forcing, tl, th, rl, rh, object_profile, thr, tau_scale=tau_scale)
            n_evals += sb_batch.shape[0]
            best_idx = 0
            bkey = _score_candidate(elecs[0], viols[0], _seasonal_width(sb_batch[0]))
            for i in range(1, sb_batch.shape[0]):
                k = _score_candidate(elecs[i], viols[i], _seasonal_width(sb_batch[i]))
                if k < bkey:
                    bkey = k
                    best_idx = i
            return best_idx, float(elecs[best_idx]), float(viols[best_idx]), margs[best_idx]

        _, best_elec, best_viol, best_marg = _eval_seasonal_batch(seas_bands[None, :, :])
        best_key = _score_candidate(best_elec, best_viol, _seasonal_width(seas_bands))

        # Evaluate any caller-supplied feasible seed bands (guarantees strict monotonicity in threshold sweeps)
        if extra_seed_bands:
            seed_arrs = []
            for sb_dict in extra_seed_bands:
                if all(sn in sb_dict for sn in SEASON_NAMES):
                    arr = np.zeros((4, 4), dtype=np.float64)
                    for si, sn in enumerate(SEASON_NAMES):
                        tl_e = float(np.clip(float(sb_dict[sn]["t_lo_c"]), t_outer_min_c, t_outer_max_c))
                        th_e = float(np.clip(float(sb_dict[sn]["t_hi_c"]), tl_e, t_outer_max_c))
                        rl_e = float(np.clip(float(sb_dict[sn]["rh_lo_percent"]), rh_outer_min_percent, rh_outer_max_percent))
                        rh_e = float(np.clip(float(sb_dict[sn]["rh_hi_percent"]), rl_e, rh_outer_max_percent))
                        arr[si, 0] = tl_e
                        arr[si, 1] = th_e
                        arr[si, 2] = rl_e
                        arr[si, 3] = rh_e
                    seed_arrs.append(arr)
            if seed_arrs:
                sb_seeds = np.stack(seed_arrs, axis=0)
                idx_sd, e_sd, v_sd, m_sd = _eval_seasonal_batch(sb_seeds)
                ksd = _score_candidate(e_sd, v_sd, _seasonal_width(sb_seeds[idx_sd]))
                if ksd < best_key:
                    best_key, best_elec, best_viol, best_marg = ksd, e_sd, v_sd, m_sd
                    seas_bands = sb_seeds[idx_sd].copy()

        # Seasonal Stage 2: per-season coarse O(N) coordinate + window-shift sweeps (forward & reverse order)
        for pass_i in range(3):
            improved = False
            s_order = active_seasons if pass_i % 2 == 0 else list(reversed(active_seasons))
            for s in s_order:
                pt = _coord_and_shift_pairs(
                    float(seas_bands[s, 0]),
                    float(seas_bands[s, 1]),
                    bound_lo=t_outer_min_c,
                    bound_hi=t_outer_max_c,
                    step=t_coarse_step_c,
                )
                sb_b = np.broadcast_to(seas_bands[None, :, :], (len(pt), 4, 4)).copy()
                for i, (a, b) in enumerate(pt):
                    sb_b[i, s, 0] = a
                    sb_b[i, s, 1] = b
                idx_s, e_s, v_s, m_s = _eval_seasonal_batch(sb_b)
                ks = _score_candidate(e_s, v_s, _seasonal_width(sb_b[idx_s]))
                if ks < best_key:
                    best_key, best_elec, best_viol, best_marg = ks, e_s, v_s, m_s
                    seas_bands = sb_b[idx_s].copy()
                    improved = True

                pr = _coord_and_shift_pairs(
                    float(seas_bands[s, 2]),
                    float(seas_bands[s, 3]),
                    bound_lo=rh_outer_min_percent,
                    bound_hi=rh_outer_max_percent,
                    step=rh_coarse_step_percent,
                    extra=extra_rh,
                )
                sb_r = np.broadcast_to(seas_bands[None, :, :], (len(pr), 4, 4)).copy()
                for i, (a, b) in enumerate(pr):
                    sb_r[i, s, 2] = a
                    sb_r[i, s, 3] = b
                idx_r, e_r, v_r, m_r = _eval_seasonal_batch(sb_r)
                kr = _score_candidate(e_r, v_r, _seasonal_width(sb_r[idx_r]))
                if kr < best_key:
                    best_key, best_elec, best_viol, best_marg = kr, e_r, v_r, m_r
                    seas_bands = sb_r[idx_r].copy()
                    improved = True

                # Coupled (T_hi, RH_hi) trade-off move for season s along constant-LM ridge
                tr_moves: list[tuple[float, float]] = [(float(seas_bands[s, 1]), float(seas_bands[s, 3]))]
                for dt in (-4.0, -2.0, -1.0, 1.0, 2.0, 4.0):
                    for slope in (2.5, 4.0):
                        nth = round(float(np.clip(seas_bands[s, 1] + dt, seas_bands[s, 0], t_outer_max_c)), 4)
                        nrh = round(float(np.clip(seas_bands[s, 3] - slope * dt, seas_bands[s, 2], rh_outer_max_percent)), 4)
                        tr_moves.append((nth, nrh))
                tr_moves = list(dict.fromkeys(tr_moves))
                sb_tr = np.broadcast_to(seas_bands[None, :, :], (len(tr_moves), 4, 4)).copy()
                for i, (nth, nrh) in enumerate(tr_moves):
                    sb_tr[i, s, 1] = nth
                    sb_tr[i, s, 3] = nrh
                idx_tr, e_tr, v_tr, m_tr = _eval_seasonal_batch(sb_tr)
                ktr = _score_candidate(e_tr, v_tr, _seasonal_width(sb_tr[idx_tr]))
                if ktr < best_key:
                    best_key, best_elec, best_viol, best_marg = ktr, e_tr, v_tr, m_tr
                    seas_bands = sb_tr[idx_tr].copy()
                    improved = True
            if not improved:
                break

        coarse_best_elec = best_elec

        # Seasonal Stage 3: up to 2 passes of per-season local fine coordinate + shift + ridge refinement
        for fine_pass in range(2):
            fine_improved = False
            s_order_f = active_seasons if fine_pass % 2 == 0 else list(reversed(active_seasons))
            for s in s_order_f:
                pt_f = _coord_and_shift_pairs(
                    float(seas_bands[s, 0]),
                    float(seas_bands[s, 1]),
                    bound_lo=t_outer_min_c,
                    bound_hi=t_outer_max_c,
                    step=t_fine_step_c,
                    radius=t_coarse_step_c,
                )
                sb_tf = np.broadcast_to(seas_bands[None, :, :], (len(pt_f), 4, 4)).copy()
                for i, (a, b) in enumerate(pt_f):
                    sb_tf[i, s, 0] = a
                    sb_tf[i, s, 1] = b
                idx_tf, e_tf, v_tf, m_tf = _eval_seasonal_batch(sb_tf)
                ktf = _score_candidate(e_tf, v_tf, _seasonal_width(sb_tf[idx_tf]))
                if ktf < best_key:
                    best_key, best_elec, best_viol, best_marg = ktf, e_tf, v_tf, m_tf
                    seas_bands = sb_tf[idx_tf].copy()
                    fine_improved = True

                pr_f = _coord_and_shift_pairs(
                    float(seas_bands[s, 2]),
                    float(seas_bands[s, 3]),
                    bound_lo=rh_outer_min_percent,
                    bound_hi=rh_outer_max_percent,
                    step=rh_fine_step_percent,
                    radius=rh_coarse_step_percent,
                    extra=extra_rh,
                )
                sb_rf = np.broadcast_to(seas_bands[None, :, :], (len(pr_f), 4, 4)).copy()
                for i, (a, b) in enumerate(pr_f):
                    sb_rf[i, s, 2] = a
                    sb_rf[i, s, 3] = b
                idx_rf, e_rf, v_rf, m_rf = _eval_seasonal_batch(sb_rf)
                krf = _score_candidate(e_rf, v_rf, _seasonal_width(sb_rf[idx_rf]))
                if krf < best_key:
                    best_key, best_elec, best_viol, best_marg = krf, e_rf, v_rf, m_rf
                    seas_bands = sb_rf[idx_rf].copy()
                    fine_improved = True

                # Fine coupled (T_hi, RH_hi) ridge move for season s
                tr_f: list[tuple[float, float]] = [(float(seas_bands[s, 1]), float(seas_bands[s, 3]))]
                for dt in (-2.0, -1.0, -0.5, 0.5, 1.0, 2.0):
                    for slope in (2.0, 3.5):
                        nth = round(float(np.clip(seas_bands[s, 1] + dt, seas_bands[s, 0], t_outer_max_c)), 4)
                        nrh = round(float(np.clip(seas_bands[s, 3] - slope * dt, seas_bands[s, 2], rh_outer_max_percent)), 4)
                        tr_f.append((nth, nrh))
                tr_f = list(dict.fromkeys(tr_f))
                sb_trf = np.broadcast_to(seas_bands[None, :, :], (len(tr_f), 4, 4)).copy()
                for i, (nth, nrh) in enumerate(tr_f):
                    sb_trf[i, s, 1] = nth
                    sb_trf[i, s, 3] = nrh
                idx_trf, e_trf, v_trf, m_trf = _eval_seasonal_batch(sb_trf)
                ktrf = _score_candidate(e_trf, v_trf, _seasonal_width(sb_trf[idx_trf]))
                if ktrf < best_key:
                    best_key, best_elec, best_viol, best_marg = ktrf, e_trf, v_trf, m_trf
                    seas_bands = sb_trf[idx_trf].copy()
                    fine_improved = True
            if not fine_improved:
                break

        tl_f, th_f, rl_f, rh_f = _build_seasonal_batch(seas_bands[None, :, :])
        final_t_lo, final_t_hi, final_rh_lo, final_rh_hi = tl_f[0], th_f[0], rl_f[0], rh_f[0]
        derived_band = {
            SEASON_NAMES[s]: {
                "t_lo_c": float(seas_bands[s, 0]),
                "t_hi_c": float(seas_bands[s, 1]),
                "rh_lo_percent": float(seas_bands[s, 2]),
                "rh_hi_percent": float(seas_bands[s, 3]),
            }
            for s in range(4)
        }

    outer_bounds = {
        "t_outer_min_c": float(t_outer_min_c),
        "t_outer_max_c": float(t_outer_max_c),
        "rh_outer_min_percent": float(rh_outer_min_percent),
        "rh_outer_max_percent": float(rh_outer_max_percent),
    }
    report = F6SearchReport(
        object_profile=object_profile,
        seasonal=bool(seasonal),
        include_visitor_comfort=bool(include_visitor_comfort),
        thresholds=thr,
        outer_bounds=outer_bounds,
        derived_band=derived_band,
        feasible=bool(best_viol <= 1e-12),
        max_violation=float(best_viol),
        best_total_elec_kwh=float(best_elec),
        coarse_best_elec_kwh=float(coarse_best_elec),
        n_rom_evaluations=int(n_evals),
        transition_days=float(used_trans_days),
        binding_margins=dict(best_marg),
    )

    tag = "seasonal" if seasonal else "annual"
    cmf_suf = "_ATL" if include_visitor_comfort else ""
    sens_suf = "" if thr.sensitivity_mode == "nominal" else f"_{thr.sensitivity_mode}"
    traj = SetpointTrajectory(
        name=f"F6_{tag}_{object_profile}{cmf_suf}{sens_suf}",
        strategy="F6",
        envelope_class=f"object_{object_profile}",
        t_heat_sp_c=final_t_lo.copy(),
        t_cool_sp_c=final_t_hi.copy(),
        rh_hum_sp_percent=final_rh_lo.copy(),
        rh_dehum_sp_percent=final_rh_hi.copy(),
        metadata={
            "object_profile": object_profile,
            "seasonal": bool(seasonal),
            "include_visitor_comfort": bool(include_visitor_comfort),
            "preconditioning_hours": int(preconditioning_hours),
            "transition_days": float(used_trans_days),
            "thresholds": thr.to_dict(),
            "outer_bounds": outer_bounds,
            "derived_band": derived_band,
            "feasible": bool(best_viol <= 1e-12),
            "max_violation": float(best_viol),
            "n_rom_evaluations": int(n_evals),
            "binding_margins": dict(best_marg),
        },
    )
    traj.validate()
    return traj, report
