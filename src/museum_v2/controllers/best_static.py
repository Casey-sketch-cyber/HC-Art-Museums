"""F1 Baseline: optimal static per-zone (annual or seasonal) setpoints via documented two-stage grid search."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from ..rom import MuseumROM
from .common import (
    SUPPORTED_ENVELOPES,
    SetpointTrajectory,
    kramer_adaptive_temperature_limits,
    load_envelopes_config,
    opening_hours_mask,
)

# Non-leap 8760h meteorological season hour ranges (DJF, MAM, JJA, SON)
SEASON_NAMES: tuple[str, ...] = ("winter_DJF", "spring_MAM", "summer_JJA", "autumn_SON")


def _season_indices(n_hours: int = 8760) -> np.ndarray:
    """Return integer season index ``0..3`` (DJF, MAM, JJA, SON) for each hour."""
    month_days = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    month_of_h = np.empty(n_hours, dtype=np.int32)
    pos = 0
    for m_idx, d in enumerate(month_days, start=1):
        end = min(pos + d * 24, n_hours)
        month_of_h[pos:end] = m_idx
        pos = end
        if pos >= n_hours:
            break
    s_idx = np.zeros(n_hours, dtype=np.int32)
    s_idx[np.isin(month_of_h, (3, 4, 5))] = 1
    s_idx[np.isin(month_of_h, (6, 7, 8))] = 2
    s_idx[np.isin(month_of_h, (9, 10, 11))] = 3
    return s_idx


def _smooth_circular_time_axis(arr: np.ndarray, window_hours: int) -> np.ndarray:
    """Centered circular moving average along axis -2 (time axis) for ``(T, Z)`` or ``(B, T, Z)``."""
    n_len = arr.shape[-2]
    w = max(1, min(int(window_hours), n_len))
    if w <= 1:
        return arr
    left = w // 2
    right = w - left
    padded = np.concatenate([arr[..., -left:, :], arr, arr[..., :right, :]], axis=-2)
    cs = np.cumsum(padded, axis=-2)
    zeros = np.zeros(arr.shape[:-2] + (1, arr.shape[-1]), dtype=np.float64)
    cs = np.concatenate([zeros, cs], axis=-2)
    return (cs[..., w : w + n_len, :] - cs[..., :n_len, :]) / float(w)


@dataclass(frozen=True)
class F1GridSearchReport:
    """Audit record of F1 coarse + local-fine grid search range, steps, refinement gain, and optimal setpoints."""

    envelope_class: str
    seasonal: bool
    include_visitor_comfort: bool
    t_grid_c: tuple[float, ...]
    rh_grid_percent: tuple[float, ...]
    t_step_c: float
    rh_step_percent: float
    t_fine_step_c: float
    rh_fine_step_percent: float
    transition_days: float
    n_coarse_evaluations: int
    n_fine_evaluations: int
    n_rom_evaluations: int
    coarse_best_elec_kwh: float
    refined_best_elec_kwh: float
    refinement_gain_kwh: float
    refinement_gain_percent: float
    best_total_elec_kwh: float
    best_setpoints: dict[str, Any]


def _default_f1_bounds(
    envelope_class: str,
    *,
    ref_temp_c: float = 21.0,
    ref_rh_percent: float = 50.0,
    ashrae_b_min_temp_c: float = 10.0,
    envelopes_cfg: dict[str, Any] | None = None,
) -> tuple[float, float, float, float, float | None]:
    """Return ``(t_min, t_max, rh_min, rh_max, dt_short_or_none)`` for ``envelope_class``."""
    cfg = envelopes_cfg if envelopes_cfg is not None else load_envelopes_config()
    spec = cfg["envelopes"][envelope_class]
    t_spec = spec["temperature"]
    rh_spec = spec["relative_humidity"]

    if envelope_class == "Bizot_2023":
        return (
            float(t_spec["outer_min_C"]),
            float(t_spec["outer_max_C"]),
            float(rh_spec["outer_min_percent"]),
            float(rh_spec["outer_max_percent"]),
            None,
        )

    t_outer_min = (
        float(t_spec["outer_min_C"])
        if t_spec["outer_min_C"] is not None
        else float(ashrae_b_min_temp_c)
    )
    t_outer_max = float(t_spec["outer_max_C"])
    t_min = max(t_outer_min, ref_temp_c - float(t_spec["seasonal_decrease_C"]))
    t_max = min(t_outer_max, ref_temp_c + float(t_spec["seasonal_increase_C"]))
    dt_short = float(t_spec["short_term_plus_minus_C"])

    rh_outer_min = float(rh_spec["outer_min_percent"])
    rh_outer_max = float(rh_spec["outer_max_percent"])
    rh_dec = float(rh_spec["seasonal_decrease_percent"])
    rh_inc = float(rh_spec["seasonal_increase_percent"])
    rh_min = max(rh_outer_min, ref_rh_percent - rh_dec)
    rh_max = min(rh_outer_max, ref_rh_percent + rh_inc)
    return t_min, t_max, rh_min, rh_max, dt_short


def _make_grid(lo: float, hi: float, step: float) -> np.ndarray:
    if hi <= lo + 1e-9:
        return np.array([round(float(lo), 4)], dtype=np.float64)
    arr = np.round(np.arange(lo, hi + 1e-9, float(step)), 4)
    if arr.size == 0 or arr[-1] < hi - 1e-6:
        arr = np.append(arr, round(float(hi), 4))
    return np.unique(arr)


def _local_fine_pairs(
    t0: float,
    rh0: float,
    *,
    t_lo: float,
    t_hi: float,
    rh_lo: float,
    rh_hi: float,
    t_radius: float,
    rh_radius: float,
    t_fine_step: float,
    rh_fine_step: float,
) -> list[tuple[float, float]]:
    """Build local fine (T, RH) grid around ``(t0, rh0)`` always including ``(t0, rh0)``."""
    t_min_loc = max(t_lo, t0 - t_radius)
    t_max_loc = min(t_hi, t0 + t_radius)
    rh_min_loc = max(rh_lo, rh0 - rh_radius)
    rh_max_loc = min(rh_hi, rh0 + rh_radius)

    tg = _make_grid(t_min_loc, t_max_loc, t_fine_step)
    if not np.any(np.isclose(tg, t0, atol=1e-4)):
        tg = np.sort(np.append(tg, round(float(t0), 4)))
    rhg = _make_grid(rh_min_loc, rh_max_loc, rh_fine_step)
    if not np.any(np.isclose(rhg, rh0, atol=1e-4)):
        rhg = np.sort(np.append(rhg, round(float(rh0), 4)))
    return [(float(tv), float(rv)) for tv in tg for rv in rhg]


def _comfort_compatible_t_bounds(
    t_min: float,
    t_max: float,
    dt_short: float | None,
    t_lo_atl: np.ndarray,
    t_hi_atl: np.ndarray,
    subset_mask: np.ndarray,
) -> tuple[float, float]:
    """Restrict static T box under ATL comfort only when the envelope has a short-term ``+-dt_short`` rule."""
    if dt_short is None:
        return t_min, t_max
    if not np.any(subset_mask):
        return t_min, t_max
    lo_ref = float(np.percentile(t_lo_atl[subset_mask], 85))
    hi_ref = float(np.percentile(t_hi_atl[subset_mask], 15))
    # Keep closed-hour static T within +-dt_short of opening-hour ATL so ASHRAE short-term rule holds
    c_lo = max(t_min, lo_ref - dt_short)
    c_hi = min(t_max, hi_ref + dt_short)
    if c_lo > c_hi:
        mid = float(np.clip(0.5 * (lo_ref + hi_ref), t_min, t_max))
        c_lo = max(t_min, mid - 0.5)
        c_hi = min(t_max, mid + 0.5)
    return round(c_lo, 4), round(c_hi, 4)


def _eval_batch_elec(
    rom: MuseumROM,
    forcing: dict[str, Any],
    t_batch: np.ndarray,
    rh_batch: np.ndarray,
    *,
    chunk_size: int = 32,
) -> np.ndarray:
    """Evaluate total annual site electricity [kWh] for ``B`` candidate point-setpoint trajectories."""
    n_cand = t_batch.shape[0]
    totals = np.empty(n_cand, dtype=np.float64)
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
        tb = t_batch[start:end]
        rhb = rh_batch[start:end]
        out = rom.forward(
            t_out_c=np.broadcast_to(t_out[None, :], (b, t_out.shape[0])),
            rh_out_percent=np.broadcast_to(rh_out[None, :], (b, rh_out.shape[0])),
            solar_rad_w_m2=np.broadcast_to(solar[None, :, :], (b,) + solar.shape),
            occupancy_frac=np.broadcast_to(occ[None, :], (b, occ.shape[0])),
            lighting_frac=np.broadcast_to(lts[None, :], (b, lts.shape[0])),
            equipment_frac=np.broadcast_to(eqp[None, :], (b, eqp.shape[0])),
            t_ground_c=np.broadcast_to(t_gnd[None, :], (b, t_gnd.shape[0])),
            t_heat_sp_c=tb,
            t_cool_sp_c=tb,
            rh_hum_sp_percent=rhb,
            rh_dehum_sp_percent=rhb,
            pressure_pa=patm,
        )
        totals[start:end] = np.sum(out["total_elec_kwh"], axis=1)
    return totals


def optimize_f1_best_static(
    rom: MuseumROM,
    forcing: dict[str, Any],
    *,
    envelope_class: str = "Bizot_2023",
    seasonal: bool = False,
    t_step_c: float = 1.5,
    rh_step_percent: float = 5.0,
    t_fine_step_c: float = 0.5,
    rh_fine_step_percent: float = 2.5,
    max_sweeps: int = 2,
    fine_sweeps: int = 1,
    include_visitor_comfort: bool = False,
    preconditioning_hours: int = 1,
    transition_days: float = 3.0,
    ref_temp_c: float = 21.0,
    ref_rh_percent: float = 50.0,
    ashrae_b_min_temp_c: float = 10.0,
    envelopes_cfg: dict[str, Any] | None = None,
) -> tuple[SetpointTrajectory, F1GridSearchReport]:
    """Find optimal static per-zone (annual or 4-season) point setpoints via two-stage grid search.

    Procedure (fully deterministic and auditable):
      1. **Coarse global sweep + per-zone coordinate descent** (``t_step_c`` x ``rh_step_percent``):
         evaluates all ``(T, RH)`` pairs uniformly across all 5 zones, then refines each zone
         (and each season when ``seasonal=True``) holding other zones/seasons fixed.
      2. **Smooth seasonal boundary ramp** (``seasonal=True``): applies a circular centered
         ``transition_days`` (default ``3.0 d = 72 h``) linear ramp across DJF/MAM/JJA/SON
         boundaries to eliminate artificial single-hour peak-power switching spikes.
      3. **Opening-hour ATL comfort clamp** (when ``include_visitor_comfort=True``): clamps the
         point temperature setpoint into Kramer ATL 90% limits (clipped to envelope outer bounds)
         during opening hours (+``preconditioning_hours``).
      4. **Stage 3 local fine grid refinement**: searches a fine neighborhood around each zone's
         (and season's) coarse optimum with step ``t_fine_step_c <= 0.5 C`` and
         ``rh_fine_step_percent <= 2.5%``, logging both pre- and post-refinement annual electricity.
    """
    if envelope_class not in SUPPORTED_ENVELOPES:
        raise ValueError(f"Unknown envelope_class '{envelope_class}'. Expected one of {SUPPORTED_ENVELOPES}.")

    t_min, t_max, rh_min, rh_max, dt_short = _default_f1_bounds(
        envelope_class,
        ref_temp_c=ref_temp_c,
        ref_rh_percent=ref_rh_percent,
        ashrae_b_min_temp_c=ashrae_b_min_temp_c,
        envelopes_cfg=envelopes_cfg,
    )
    t_out = np.asarray(forcing["t_out_c"], dtype=np.float64)
    n_hours = int(t_out.shape[0])
    n_zones = rom.n_zones

    t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(t_out)
    open_mask_1d = opening_hours_mask(
        n_hours,
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
        preconditioning_hours=preconditioning_hours,
    )
    # Clamp ATL limits to envelope outer temperature range so collection bounds are never broken
    t_atl_lo_env = np.clip(t_lo_atl, t_min, t_max)
    t_atl_hi_env = np.clip(t_hi_atl, t_atl_lo_env, t_max)

    trans_hours = 0
    if seasonal and transition_days > 0.0 and n_hours >= 240:
        trans_hours = max(1, min(int(round(transition_days * 24.0)), n_hours // 12))

    def _finalize_batch(t_raw: np.ndarray, rh_raw: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        t_out_b = _smooth_circular_time_axis(t_raw, trans_hours) if trans_hours > 1 else t_raw
        rh_out_b = _smooth_circular_time_axis(rh_raw, trans_hours) if trans_hours > 1 else rh_raw
        if include_visitor_comfort:
            t_clamped = np.clip(t_out_b, t_atl_lo_env[None, :, None], t_atl_hi_env[None, :, None])
            t_out_b = np.where(open_mask_1d[None, :, None], t_clamped, t_out_b)
        return t_out_b, rh_out_b

    rh_grid = _make_grid(rh_min, rh_max, rh_step_percent)
    n_coarse_evals = 0
    n_fine_evals = 0

    if not seasonal:
        if include_visitor_comfort:
            t_lo_box, t_hi_box = _comfort_compatible_t_bounds(
                t_min, t_max, dt_short, t_lo_atl, t_hi_atl, open_mask_1d
            )
        else:
            t_lo_box, t_hi_box = t_min, t_max
        t_grid = _make_grid(t_lo_box, t_hi_box, t_step_c)
        pairs = [(float(tv), float(rv)) for tv in t_grid for rv in rh_grid]
        n_pairs = len(pairs)

        # Stage 1: Uniform global coarse sweep
        t_cand = np.empty((n_pairs, n_hours, n_zones), dtype=np.float64)
        rh_cand = np.empty((n_pairs, n_hours, n_zones), dtype=np.float64)
        for idx, (tv, rv) in enumerate(pairs):
            t_cand[idx] = tv
            rh_cand[idx] = rv
        t_eval, rh_eval = _finalize_batch(t_cand, rh_cand)
        e_init = _eval_batch_elec(rom, forcing, t_eval, rh_eval)
        n_coarse_evals += n_pairs
        best_i = int(np.argmin(e_init))
        best_elec = float(e_init[best_i])
        zone_t = np.full(n_zones, pairs[best_i][0], dtype=np.float64)
        zone_rh = np.full(n_zones, pairs[best_i][1], dtype=np.float64)

        def _build_annual_batch(zt_mat: np.ndarray, zrh_mat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            tb = np.broadcast_to(zt_mat[:, None, :], (zt_mat.shape[0], n_hours, n_zones)).copy()
            rhb = np.broadcast_to(zrh_mat[:, None, :], (zrh_mat.shape[0], n_hours, n_zones)).copy()
            return _finalize_batch(tb, rhb)

        # Stage 2: Per-zone coarse coordinate sweeps
        for _ in range(int(max_sweeps)):
            changed = False
            for z in range(n_zones):
                zt_m = np.broadcast_to(zone_t[None, :], (n_pairs, n_zones)).copy()
                zrh_m = np.broadcast_to(zone_rh[None, :], (n_pairs, n_zones)).copy()
                for idx, (tv, rv) in enumerate(pairs):
                    zt_m[idx, z] = tv
                    zrh_m[idx, z] = rv
                te, rhe = _build_annual_batch(zt_m, zrh_m)
                e_z = _eval_batch_elec(rom, forcing, te, rhe)
                n_coarse_evals += n_pairs
                bi = int(np.argmin(e_z))
                if float(e_z[bi]) + 1e-6 < best_elec:
                    best_elec = float(e_z[bi])
                    zone_t[z] = pairs[bi][0]
                    zone_rh[z] = pairs[bi][1]
                    changed = True
            if not changed:
                break

        coarse_best_elec = best_elec

        # Stage 3: Local fine grid refinement around each zone's coarse optimum
        for _ in range(max(1, int(fine_sweeps))):
            changed = False
            for z in range(n_zones):
                fpairs = _local_fine_pairs(
                    float(zone_t[z]),
                    float(zone_rh[z]),
                    t_lo=t_lo_box,
                    t_hi=t_hi_box,
                    rh_lo=rh_min,
                    rh_hi=rh_max,
                    t_radius=float(t_step_c),
                    rh_radius=float(rh_step_percent),
                    t_fine_step=float(t_fine_step_c),
                    rh_fine_step=float(rh_fine_step_percent),
                )
                nf = len(fpairs)
                zt_m = np.broadcast_to(zone_t[None, :], (nf, n_zones)).copy()
                zrh_m = np.broadcast_to(zone_rh[None, :], (nf, n_zones)).copy()
                for idx, (tv, rv) in enumerate(fpairs):
                    zt_m[idx, z] = tv
                    zrh_m[idx, z] = rv
                te, rhe = _build_annual_batch(zt_m, zrh_m)
                e_f = _eval_batch_elec(rom, forcing, te, rhe)
                n_fine_evals += nf
                bi = int(np.argmin(e_f))
                if float(e_f[bi]) + 1e-6 < best_elec:
                    best_elec = float(e_f[bi])
                    zone_t[z] = fpairs[bi][0]
                    zone_rh[z] = fpairs[bi][1]
                    changed = True
            if not changed:
                break

        final_t_b, final_rh_b = _build_annual_batch(zone_t[None, :], zone_rh[None, :])
        final_t, final_rh = final_t_b[0], final_rh_b[0]
        best_sp_summary: dict[str, Any] = {
            rom.config.zones[z].name: {"t_c": float(zone_t[z]), "rh_percent": float(zone_rh[z])}
            for z in range(n_zones)
        }
        t_grid_report = t_grid
    else:
        s_idx_h = _season_indices(n_hours)
        active_seasons = [s for s in range(4) if np.any(s_idx_h == s)]
        # Determine per-season allowable T bounds (comfort-compatible when ATL + dt_short active)
        seas_t_bounds: list[tuple[float, float]] = []
        seas_pairs: list[list[tuple[float, float]]] = []
        for s in range(4):
            smask = s_idx_h == s
            if include_visitor_comfort:
                tl, th = _comfort_compatible_t_bounds(
                    t_min, t_max, dt_short, t_lo_atl, t_hi_atl, smask & open_mask_1d
                )
            else:
                tl, th = t_min, t_max
            seas_t_bounds.append((tl, th))
            tg_s = _make_grid(tl, th, t_step_c)
            seas_pairs.append([(float(tv), float(rv)) for tv in tg_s for rv in rh_grid])

        t_grid_report = _make_grid(t_min, t_max, t_step_c)
        global_pairs = [(float(tv), float(rv)) for tv in t_grid_report for rv in rh_grid]

        def _build_seasonal_batch(st_mat: np.ndarray, srh_mat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            # st_mat, srh_mat: (B, 4, Z) -> (B, T, Z)
            tb = st_mat[:, s_idx_h, :]
            rhb = srh_mat[:, s_idx_h, :]
            return _finalize_batch(tb, rhb)

        # Stage 1a: Uniform annual seed (clipped into per-season boxes)
        b0 = len(global_pairs)
        st0 = np.empty((b0, 4, n_zones), dtype=np.float64)
        srh0 = np.empty((b0, 4, n_zones), dtype=np.float64)
        for idx, (tv, rv) in enumerate(global_pairs):
            for s in range(4):
                tl, th = seas_t_bounds[s]
                st0[idx, s, :] = np.clip(tv, tl, th)
                srh0[idx, s, :] = rv
        te0, rhe0 = _build_seasonal_batch(st0, srh0)
        e_init = _eval_batch_elec(rom, forcing, te0, rhe0)
        n_coarse_evals += b0
        best_i = int(np.argmin(e_init))
        best_elec = float(e_init[best_i])
        seas_t = st0[best_i].copy()   # (4, Z)
        seas_rh = srh0[best_i].copy()  # (4, Z)

        # Stage 1b: Coarse uniform-across-zones sweep per active season
        for s in active_seasons:
            sp = seas_pairs[s]
            np_s = len(sp)
            st_b = np.broadcast_to(seas_t[None, :, :], (np_s, 4, n_zones)).copy()
            srh_b = np.broadcast_to(seas_rh[None, :, :], (np_s, 4, n_zones)).copy()
            for idx, (tv, rv) in enumerate(sp):
                st_b[idx, s, :] = tv
                srh_b[idx, s, :] = rv
            te, rhe = _build_seasonal_batch(st_b, srh_b)
            e_s = _eval_batch_elec(rom, forcing, te, rhe)
            n_coarse_evals += np_s
            bi = int(np.argmin(e_s))
            if float(e_s[bi]) + 1e-6 < best_elec:
                best_elec = float(e_s[bi])
                seas_t[s, :] = sp[bi][0]
                seas_rh[s, :] = sp[bi][1]

        # Stage 2: Coarse per-zone coordinate sweeps within each season
        for _ in range(int(max_sweeps)):
            changed = False
            for s in active_seasons:
                sp = seas_pairs[s]
                np_s = len(sp)
                for z in range(n_zones):
                    st_b = np.broadcast_to(seas_t[None, :, :], (np_s, 4, n_zones)).copy()
                    srh_b = np.broadcast_to(seas_rh[None, :, :], (np_s, 4, n_zones)).copy()
                    for idx, (tv, rv) in enumerate(sp):
                        st_b[idx, s, z] = tv
                        srh_b[idx, s, z] = rv
                    te, rhe = _build_seasonal_batch(st_b, srh_b)
                    e_sz = _eval_batch_elec(rom, forcing, te, rhe)
                    n_coarse_evals += np_s
                    bi = int(np.argmin(e_sz))
                    if float(e_sz[bi]) + 1e-6 < best_elec:
                        best_elec = float(e_sz[bi])
                        seas_t[s, z] = sp[bi][0]
                        seas_rh[s, z] = sp[bi][1]
                        changed = True
            if not changed:
                break

        coarse_best_elec = best_elec

        # Stage 3: Local fine grid refinement around each active (season, zone) coarse optimum
        for _ in range(max(1, int(fine_sweeps))):
            changed = False
            for s in active_seasons:
                tl, th = seas_t_bounds[s]
                for z in range(n_zones):
                    fpairs = _local_fine_pairs(
                        float(seas_t[s, z]),
                        float(seas_rh[s, z]),
                        t_lo=tl,
                        t_hi=th,
                        rh_lo=rh_min,
                        rh_hi=rh_max,
                        t_radius=float(t_step_c),
                        rh_radius=float(rh_step_percent),
                        t_fine_step=float(t_fine_step_c),
                        rh_fine_step=float(rh_fine_step_percent),
                    )
                    nf = len(fpairs)
                    st_b = np.broadcast_to(seas_t[None, :, :], (nf, 4, n_zones)).copy()
                    srh_b = np.broadcast_to(seas_rh[None, :, :], (nf, 4, n_zones)).copy()
                    for idx, (tv, rv) in enumerate(fpairs):
                        st_b[idx, s, z] = tv
                        srh_b[idx, s, z] = rv
                    te, rhe = _build_seasonal_batch(st_b, srh_b)
                    e_f = _eval_batch_elec(rom, forcing, te, rhe)
                    n_fine_evals += nf
                    bi = int(np.argmin(e_f))
                    if float(e_f[bi]) + 1e-6 < best_elec:
                        best_elec = float(e_f[bi])
                        seas_t[s, z] = fpairs[bi][0]
                        seas_rh[s, z] = fpairs[bi][1]
                        changed = True
            if not changed:
                break

        final_t_b, final_rh_b = _build_seasonal_batch(seas_t[None, :, :], seas_rh[None, :, :])
        final_t, final_rh = final_t_b[0], final_rh_b[0]
        best_sp_summary = {
            SEASON_NAMES[s]: {
                rom.config.zones[z].name: {"t_c": float(seas_t[s, z]), "rh_percent": float(seas_rh[s, z])}
                for z in range(n_zones)
            }
            for s in range(4)
        }

    refined_best_elec = best_elec
    ref_gain_kwh = max(0.0, coarse_best_elec - refined_best_elec)
    ref_gain_pct = 100.0 * ref_gain_kwh / max(coarse_best_elec, 1e-6)
    n_total_evals = n_coarse_evals + n_fine_evals

    report = F1GridSearchReport(
        envelope_class=envelope_class,
        seasonal=bool(seasonal),
        include_visitor_comfort=bool(include_visitor_comfort),
        t_grid_c=tuple(float(x) for x in t_grid_report),
        rh_grid_percent=tuple(float(x) for x in rh_grid),
        t_step_c=float(t_step_c),
        rh_step_percent=float(rh_step_percent),
        t_fine_step_c=float(t_fine_step_c),
        rh_fine_step_percent=float(rh_fine_step_percent),
        transition_days=float(transition_days if seasonal else 0.0),
        n_coarse_evaluations=int(n_coarse_evals),
        n_fine_evaluations=int(n_fine_evals),
        n_rom_evaluations=int(n_total_evals),
        coarse_best_elec_kwh=float(coarse_best_elec),
        refined_best_elec_kwh=float(refined_best_elec),
        refinement_gain_kwh=float(ref_gain_kwh),
        refinement_gain_percent=float(ref_gain_pct),
        best_total_elec_kwh=float(refined_best_elec),
        best_setpoints=best_sp_summary,
    )

    tag = "seasonal" if seasonal else "annual"
    suffix = "_ATL" if include_visitor_comfort else ""
    traj = SetpointTrajectory(
        name=f"F1_{tag}_{envelope_class}{suffix}",
        strategy="F1",
        envelope_class=envelope_class,
        t_heat_sp_c=final_t.copy(),
        t_cool_sp_c=final_t.copy(),
        rh_hum_sp_percent=final_rh.copy(),
        rh_dehum_sp_percent=final_rh.copy(),
        metadata={
            "seasonal": bool(seasonal),
            "include_visitor_comfort": bool(include_visitor_comfort),
            "preconditioning_hours": int(preconditioning_hours),
            "transition_days": float(transition_days if seasonal else 0.0),
            "t_grid_range_c": [float(t_grid_report[0]), float(t_grid_report[-1])],
            "rh_grid_range_percent": [float(rh_grid[0]), float(rh_grid[-1])],
            "t_step_c": float(t_step_c),
            "rh_step_percent": float(rh_step_percent),
            "t_fine_step_c": float(t_fine_step_c),
            "rh_fine_step_percent": float(rh_fine_step_percent),
            "n_coarse_evaluations": int(n_coarse_evals),
            "n_fine_evaluations": int(n_fine_evals),
            "n_rom_evaluations": int(n_total_evals),
            "coarse_best_elec_kwh": float(coarse_best_elec),
            "refined_best_elec_kwh": float(refined_best_elec),
            "refinement_gain_kwh": float(ref_gain_kwh),
            "refinement_gain_percent": float(ref_gain_pct),
            "best_setpoints": best_sp_summary,
        },
    )
    traj.validate()
    return traj, report
