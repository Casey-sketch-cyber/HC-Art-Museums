"""F1 Baseline: optimal static per-zone (annual or seasonal) setpoints via documented grid search."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from ..rom import MuseumROM
from .common import SUPPORTED_ENVELOPES, SetpointTrajectory, load_envelopes_config

# Non-leap 8760h meteorological season hour ranges (DJF, MAM, JJA, SON)
SEASON_NAMES: tuple[str, ...] = ("winter_DJF", "spring_MAM", "summer_JJA", "autumn_SON")


def _season_masks(n_hours: int = 8760) -> list[np.ndarray]:
    """Return boolean masks for meteorological seasons DJF / MAM / JJA / SON over 8760 h."""
    month_days = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    month_of_h = np.empty(n_hours, dtype=np.int32)
    pos = 0
    for m_idx, d in enumerate(month_days, start=1):
        end = min(pos + d * 24, n_hours)
        month_of_h[pos:end] = m_idx
        pos = end
        if pos >= n_hours:
            break
    return [
        np.isin(month_of_h, (12, 1, 2)),
        np.isin(month_of_h, (3, 4, 5)),
        np.isin(month_of_h, (6, 7, 8)),
        np.isin(month_of_h, (9, 10, 11)),
    ]


@dataclass(frozen=True)
class F1GridSearchReport:
    """Audit record of F1 grid search range, step sizes, evaluation count, and optimal setpoints."""

    envelope_class: str
    seasonal: bool
    t_grid_c: tuple[float, ...]
    rh_grid_percent: tuple[float, ...]
    t_step_c: float
    rh_step_percent: float
    n_rom_evaluations: int
    best_total_elec_kwh: float
    best_setpoints: dict[str, Any]


def _default_f1_bounds(
    envelope_class: str,
    *,
    ref_temp_c: float = 21.0,
    ref_rh_percent: float = 50.0,
    ashrae_b_min_temp_c: float = 10.0,
    envelopes_cfg: dict[str, Any] | None = None,
) -> tuple[float, float, float, float]:
    """Return allowable static setpoint box ``(t_min, t_max, rh_min, rh_max)`` for ``envelope_class``."""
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
        )

    t_outer_min = (
        float(t_spec["outer_min_C"])
        if t_spec["outer_min_C"] is not None
        else float(ashrae_b_min_temp_c)
    )
    t_outer_max = float(t_spec["outer_max_C"])
    t_min = max(t_outer_min, ref_temp_c - float(t_spec["seasonal_decrease_C"]))
    t_max = min(t_outer_max, ref_temp_c + float(t_spec["seasonal_increase_C"]))

    rh_outer_min = float(rh_spec["outer_min_percent"])
    rh_outer_max = float(rh_spec["outer_max_percent"])
    # Static seasonal point shifts the 3-month running mean directly, so bound by seasonal shift limits
    rh_dec = float(rh_spec["seasonal_decrease_percent"])
    rh_inc = float(rh_spec["seasonal_increase_percent"])
    rh_min = max(rh_outer_min, ref_rh_percent - rh_dec)
    rh_max = min(rh_outer_max, ref_rh_percent + rh_inc)
    return t_min, t_max, rh_min, rh_max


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
    t_step_c: float = 1.0,
    rh_step_percent: float = 2.5,
    max_sweeps: int = 2,
    ref_temp_c: float = 21.0,
    ref_rh_percent: float = 50.0,
    ashrae_b_min_temp_c: float = 10.0,
    envelopes_cfg: dict[str, Any] | None = None,
) -> tuple[SetpointTrajectory, F1GridSearchReport]:
    """Find optimal static per-zone (annual or 4-season) point setpoints via batched grid search.

    Procedure (fully deterministic and auditable):
      1. Build discrete grid ``T_grid`` (step ``t_step_c``) x ``RH_grid`` (step ``rh_step_percent``)
         covering the envelope's allowable static setpoint box.
      2. **Global uniform sweep**: evaluate all ``(T, RH)`` pairs uniformly across all 5 zones in
         batched ``MuseumROM`` calls to obtain the best uniform seed.
      3. **Per-zone coordinate refinement** (``max_sweeps`` passes): optimize each zone ``z = 0..4``
         over the full ``T_grid x RH_grid`` holding the other 4 zones fixed (accounting for exact
         inter-zone thermal/moisture doorway coupling).
      4. When ``seasonal=True``, run the same batched global + per-zone coordinate grid search
         independently across the 4 meteorological seasons (DJF, MAM, JJA, SON).
    """
    if envelope_class not in SUPPORTED_ENVELOPES:
        raise ValueError(f"Unknown envelope_class '{envelope_class}'. Expected one of {SUPPORTED_ENVELOPES}.")

    t_min, t_max, rh_min, rh_max = _default_f1_bounds(
        envelope_class,
        ref_temp_c=ref_temp_c,
        ref_rh_percent=ref_rh_percent,
        ashrae_b_min_temp_c=ashrae_b_min_temp_c,
        envelopes_cfg=envelopes_cfg,
    )
    t_grid = np.round(np.arange(t_min, t_max + 1e-9, float(t_step_c)), 4)
    if t_grid[-1] < t_max - 1e-6:
        t_grid = np.append(t_grid, round(t_max, 4))
    rh_grid = np.round(np.arange(rh_min, rh_max + 1e-9, float(rh_step_percent)), 4)
    if rh_grid[-1] < rh_max - 1e-6:
        rh_grid = np.append(rh_grid, round(rh_max, 4))

    pairs = [(float(tv), float(rv)) for tv in t_grid for rv in rh_grid]
    n_pairs = len(pairs)
    n_hours = int(forcing["t_out_c"].shape[0])
    n_zones = rom.n_zones
    n_evals = 0

    # Stage 1: Uniform global grid over all (T, RH) pairs
    t_cand = np.empty((n_pairs, n_hours, n_zones), dtype=np.float64)
    rh_cand = np.empty((n_pairs, n_hours, n_zones), dtype=np.float64)
    for idx, (tv, rv) in enumerate(pairs):
        t_cand[idx] = tv
        rh_cand[idx] = rv
    e_init = _eval_batch_elec(rom, forcing, t_cand, rh_cand)
    n_evals += n_pairs
    best_i = int(np.argmin(e_init))
    best_elec = float(e_init[best_i])
    cur_t = t_cand[best_i].copy()
    cur_rh = rh_cand[best_i].copy()

    if not seasonal:
        zone_best = [pairs[best_i] for _ in range(n_zones)]
        for _ in range(int(max_sweeps)):
            changed = False
            for z in range(n_zones):
                t_b = np.broadcast_to(cur_t[None, :, :], (n_pairs, n_hours, n_zones)).copy()
                rh_b = np.broadcast_to(cur_rh[None, :, :], (n_pairs, n_hours, n_zones)).copy()
                for idx, (tv, rv) in enumerate(pairs):
                    t_b[idx, :, z] = tv
                    rh_b[idx, :, z] = rv
                e_z = _eval_batch_elec(rom, forcing, t_b, rh_b)
                n_evals += n_pairs
                bi = int(np.argmin(e_z))
                if float(e_z[bi]) + 1e-6 < best_elec:
                    best_elec = float(e_z[bi])
                    cur_t[:, z] = pairs[bi][0]
                    cur_rh[:, z] = pairs[bi][1]
                    zone_best[z] = pairs[bi]
                    changed = True
            if not changed:
                break
        best_sp_summary: dict[str, Any] = {
            rom.config.zones[z].name: {"t_c": zone_best[z][0], "rh_percent": zone_best[z][1]}
            for z in range(n_zones)
        }
    else:
        masks = _season_masks(n_hours)
        # First optimize uniform-across-zones per season, then per-zone per season
        seas_best: dict[str, dict[str, dict[str, float]]] = {
            s_name: {
                rom.config.zones[z].name: {"t_c": pairs[best_i][0], "rh_percent": pairs[best_i][1]}
                for z in range(n_zones)
            }
            for s_name in SEASON_NAMES
        }
        # Coarse seasonal uniform sweep
        for s_name, smask in zip(SEASON_NAMES, masks):
            t_b = np.broadcast_to(cur_t[None, :, :], (n_pairs, n_hours, n_zones)).copy()
            rh_b = np.broadcast_to(cur_rh[None, :, :], (n_pairs, n_hours, n_zones)).copy()
            for idx, (tv, rv) in enumerate(pairs):
                t_b[idx, smask, :] = tv
                rh_b[idx, smask, :] = rv
            e_s = _eval_batch_elec(rom, forcing, t_b, rh_b)
            n_evals += n_pairs
            bi = int(np.argmin(e_s))
            if float(e_s[bi]) + 1e-6 < best_elec:
                best_elec = float(e_s[bi])
                cur_t[smask, :] = pairs[bi][0]
                cur_rh[smask, :] = pairs[bi][1]
                for z in range(n_zones):
                    seas_best[s_name][rom.config.zones[z].name] = {"t_c": pairs[bi][0], "rh_percent": pairs[bi][1]}

        # Per-zone coordinate refinement within each season (1-2 sweeps)
        for _ in range(int(max_sweeps)):
            changed = False
            for s_name, smask in zip(SEASON_NAMES, masks):
                for z in range(n_zones):
                    t_b = np.broadcast_to(cur_t[None, :, :], (n_pairs, n_hours, n_zones)).copy()
                    rh_b = np.broadcast_to(cur_rh[None, :, :], (n_pairs, n_hours, n_zones)).copy()
                    for idx, (tv, rv) in enumerate(pairs):
                        t_b[idx, smask, z] = tv
                        rh_b[idx, smask, z] = rv
                    e_sz = _eval_batch_elec(rom, forcing, t_b, rh_b)
                    n_evals += n_pairs
                    bi = int(np.argmin(e_sz))
                    if float(e_sz[bi]) + 1e-6 < best_elec:
                        best_elec = float(e_sz[bi])
                        cur_t[smask, z] = pairs[bi][0]
                        cur_rh[smask, z] = pairs[bi][1]
                        seas_best[s_name][rom.config.zones[z].name] = {"t_c": pairs[bi][0], "rh_percent": pairs[bi][1]}
                        changed = True
            if not changed:
                break
        best_sp_summary = seas_best

    report = F1GridSearchReport(
        envelope_class=envelope_class,
        seasonal=bool(seasonal),
        t_grid_c=tuple(float(x) for x in t_grid),
        rh_grid_percent=tuple(float(x) for x in rh_grid),
        t_step_c=float(t_step_c),
        rh_step_percent=float(rh_step_percent),
        n_rom_evaluations=int(n_evals),
        best_total_elec_kwh=float(best_elec),
        best_setpoints=best_sp_summary,
    )
    tag = "seasonal" if seasonal else "annual"
    traj = SetpointTrajectory(
        name=f"F1_{tag}_{envelope_class}",
        strategy="F1",
        envelope_class=envelope_class,
        t_heat_sp_c=cur_t.copy(),
        t_cool_sp_c=cur_t.copy(),
        rh_hum_sp_percent=cur_rh.copy(),
        rh_dehum_sp_percent=cur_rh.copy(),
        metadata={
            "seasonal": bool(seasonal),
            "t_grid_range_c": [float(t_grid[0]), float(t_grid[-1])],
            "rh_grid_range_percent": [float(rh_grid[0]), float(rh_grid[-1])],
            "t_step_c": float(t_step_c),
            "rh_step_percent": float(rh_step_percent),
            "n_grid_pairs": n_pairs,
            "n_rom_evaluations": int(n_evals),
            "best_setpoints": best_sp_summary,
        },
    )
    traj.validate()
    return traj, report
