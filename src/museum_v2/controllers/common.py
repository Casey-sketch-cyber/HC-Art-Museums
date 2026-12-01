"""Shared utilities, envelope loaders, Kramer ATL helpers, and Sec 5.5 evaluation metrics."""

from __future__ import annotations

from dataclasses import dataclass, replace
import json
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from ..damage import (
    ACTIVATION_ENERGY_PAPER_J_MOL,
    ACTIVATION_ENERGY_VARNISH_J_MOL,
    METAL_CRH_PRESETS,
    biological_mould_risk,
    chemical_degradation_risk,
    mechanical_strain_risk,
    metal_corrosion_risk,
)
from ..objects import compute_all_object_responses
from ..psychro import STANDARD_ATM_PRESSURE_PA
from ..rom import (
    MuseumROM,
    MuseumROMConfig,
    load_building_tier,
    museum_operating_schedules,
    with_smooth_betas,
)
from ..weather import (
    EPWData,
    compute_facade_irradiance,
    epjson_ground_temperatures_hourly,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENVELOPES_CONFIG = REPO_ROOT / "configs" / "envelopes.yaml"
DEFAULT_S13_PARAMS_PATH = REPO_ROOT / "results_summary" / "S1.3" / "identified_params.json"

SUPPORTED_ENVELOPES: tuple[str, ...] = (
    "ASHRAE_AA",
    "ASHRAE_A1",
    "ASHRAE_A2",
    "ASHRAE_B",
    "Bizot_2023",
)

NEAR_HARD_BETA_T: float = 200.0
NEAR_HARD_BETA_W: float = 200_000.0


@dataclass(frozen=True)
class SetpointTrajectory:
    """Full-year (T, 5) dual temperature and relative-humidity setpoint schedules."""

    name: str
    strategy: str
    envelope_class: str
    t_heat_sp_c: np.ndarray        # (T, 5)
    t_cool_sp_c: np.ndarray        # (T, 5)
    rh_hum_sp_percent: np.ndarray  # (T, 5)
    rh_dehum_sp_percent: np.ndarray  # (T, 5)
    metadata: dict[str, Any]

    def validate(self) -> None:
        shapes = {
            self.t_heat_sp_c.shape,
            self.t_cool_sp_c.shape,
            self.rh_hum_sp_percent.shape,
            self.rh_dehum_sp_percent.shape,
        }
        if len(shapes) != 1 or self.t_heat_sp_c.ndim != 2 or self.t_heat_sp_c.shape[1] != 5:
            raise ValueError(f"Expected identical (T, 5) setpoint arrays, got shapes {shapes}.")
        if np.any(self.t_heat_sp_c > self.t_cool_sp_c + 1e-9):
            raise ValueError(f"{self.name}: heating setpoint exceeds cooling setpoint.")
        if np.any(self.rh_hum_sp_percent > self.rh_dehum_sp_percent + 1e-9):
            raise ValueError(f"{self.name}: humidification setpoint exceeds dehumidification setpoint.")


def load_envelopes_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load air envelope specifications from ``configs/envelopes.yaml``."""
    cfg_path = Path(path) if path is not None else DEFAULT_ENVELOPES_CONFIG
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "envelopes" not in raw:
        raise ValueError(f"Invalid envelopes config in {cfg_path}")
    return raw


def load_s13_identified_params(path: str | Path | None = None) -> dict[str, dict[str, float]]:
    """Load S1.3 identified thermal-envelope parameters (S1.1b MBV buffer stays locked)."""
    p = Path(path) if path is not None else DEFAULT_S13_PARAMS_PATH
    data = json.loads(p.read_text(encoding="utf-8"))
    return dict(data["identified_params"])


def build_calibrated_rom_config(
    tier: str,
    *,
    pressure_pa: float = STANDARD_ATM_PRESSURE_PA,
    use_s13_params: bool = True,
    near_hard_beta: bool = True,
    s13_params_path: str | Path | None = None,
) -> MuseumROMConfig:
    """Build a climate-adapted Layer A ``MuseumROMConfig`` with optional S1.3 parameters.

    Strictly preserves S1.1b ``m_buffer_kg`` and ``tau_buffer_h = 8.0 h`` untouched.
    When ``near_hard_beta=True``, applies ``smooth_beta_t=200.0, smooth_beta_w=200000.0``
    per ``PLAN_ISCIENCE.md`` Sec 5.7 reporting convention.
    """
    cfg = load_building_tier(tier)
    rho_site = float(cfg.constants.rho_air_kg_m3) * (float(pressure_pa) / STANDARD_ATM_PRESSURE_PA)

    if use_s13_params:
        all_p = load_s13_identified_params(s13_params_path)
        p = all_p[tier.strip().lower()]
        new_const = replace(
            cfg.constants,
            rho_air_kg_m3=rho_site,
            solar_to_air_fraction=float(p["solar_to_air_fraction"]),
            internal_rad_fraction=float(p["internal_rad_fraction"]),
        )
        new_env = replace(
            cfg.envelope,
            u_wall_w_m2_k=float(p["u_wall_w_m2_k"]),
            u_roof_w_m2_k=float(p["u_roof_w_m2_k"]),
            u_window_w_m2_k=float(p["u_window_w_m2_k"]),
            u_ground_w_m2_k=float(p["u_ground_w_m2_k"]),
            window_shgc=float(p["window_shgc"]),
        )
        c_scale = float(p["c_mass_scale"])
        h_scale = float(p["h_am_scale"])
        new_zones = tuple(
            replace(z, c_mass_j_k=float(z.c_mass_j_k) * c_scale, h_am_w_k=float(z.h_am_w_k) * h_scale)
            for z in cfg.zones
        )
        cfg = replace(cfg, constants=new_const, envelope=new_env, zones=new_zones)
    else:
        cfg = replace(cfg, constants=replace(cfg.constants, rho_air_kg_m3=rho_site))

    if near_hard_beta:
        cfg = with_smooth_betas(cfg, NEAR_HARD_BETA_T, NEAR_HARD_BETA_W)
    return cfg


def prepare_climate_forcing(
    epw: EPWData,
    *,
    ground_hourly: np.ndarray | None = None,
    start_day_of_week: str = "Tuesday",
) -> dict[str, Any]:
    """Prepare S1.3-aligned Layer A forcing dictionary from an ``EPWData`` station file."""
    n_hours = epw.n_hours
    gnd = ground_hourly if ground_hourly is not None else epjson_ground_temperatures_hourly()
    if gnd.shape[0] != n_hours:
        gnd = np.resize(gnd, n_hours)

    scheds = museum_operating_schedules(n_hours, start_day_of_week=start_day_of_week)
    solar_5z = compute_facade_irradiance(epw, north_axis_deg=30.0)
    ref_zones = load_building_tier("modern").zones
    sw = np.array([z.solar_weight if z.solar_weight > 0.0 else 1.0 for z in ref_zones], dtype=np.float64)
    solar_norm = solar_5z / sw[None, :]

    return {
        "city": epw.city,
        "t_out_c": epw.t_out_c.copy(),
        "rh_out_percent": epw.rh_out_percent.copy(),
        "solar_rad_w_m2": solar_norm,
        "occupancy_frac": scheds["occupancy_frac"],
        "lighting_frac": scheds["lighting_frac"],
        "equipment_frac": scheds["equipment_frac"],
        "t_ground_c": gnd.astype(np.float64),
        "pressure_pa": float(epw.mean_pressure_pa),
        "start_day_of_week": start_day_of_week,
    }


def centered_moving_average_circular(values: np.ndarray, window_hours: int) -> np.ndarray:
    """Centered circular moving average over axis 0 matching Kramer (2017) Eq. (7).

    Uses periodic wrap-around across the TMY year so winter boundaries remain smooth
    and phase-aligned without edge distortion.
    """
    arr = np.asarray(values, dtype=np.float64)
    n_len = arr.shape[0]
    w = max(1, min(int(window_hours), n_len))
    left = w // 2
    right = w - left
    padded = np.concatenate([arr[-left:] if left > 0 else arr[:0], arr, arr[:right]], axis=0)
    cs = np.cumsum(padded, axis=0)
    cs = np.concatenate([np.zeros((1,) + arr.shape[1:], dtype=np.float64), cs], axis=0)
    return (cs[w : w + n_len] - cs[:n_len]) / float(w)


def kramer_adaptive_temperature_limits(t_out_c: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute Kramer et al. (2017) Adaptive Temperature Limits (90% acceptance, Eqs. 4-6).

    References
    ----------
    Kramer, R., van Schijndel, J., & Schellen, H. (2017), *Building and Environment*
    118:14-31, Sec. 3.4, Eqs. (4)-(6), p. 20:
      * ``Te,d = 0.5 * (min(T_out,d) + max(T_out,d))``
      * ``Te,ref,d = (Te,d + 0.8*Te,d-1 + 0.4*Te,d-2 + 0.2*Te,d-3) / 2.4``
      * ``T_lower = 18.3 + 0.175 * Te,ref``
      * ``T_upper = 20.7 + 0.175 * Te,ref``

    Returns hourly arrays ``(t_lower_c, t_upper_c, t_e_ref_c)`` of shape ``(T,)``.
    """
    t_out = np.asarray(t_out_c, dtype=np.float64)
    n_hours = t_out.shape[0]
    n_days = n_hours // 24
    rem = n_hours - n_days * 24
    days_mat = t_out[: n_days * 24].reshape(n_days, 24)
    t_e_day = 0.5 * (np.min(days_mat, axis=1) + np.max(days_mat, axis=1))

    # Periodic wrap-around over the 365-day year for days 0, 1, 2
    t_e_ref_day = (
        t_e_day
        + 0.8 * np.roll(t_e_day, 1)
        + 0.4 * np.roll(t_e_day, 2)
        + 0.2 * np.roll(t_e_day, 3)
    ) / 2.4

    t_e_ref_h = np.repeat(t_e_ref_day, 24)
    if rem > 0:
        t_e_ref_h = np.concatenate([t_e_ref_h, np.full(rem, t_e_ref_day[-1])])

    t_lower = 18.3 + 0.175 * t_e_ref_h
    t_upper = 20.7 + 0.175 * t_e_ref_h
    return t_lower, t_upper, t_e_ref_h


def opening_hours_mask(
    n_hours: int = 8760,
    *,
    start_day_of_week: str = "Tuesday",
    preconditioning_hours: int = 0,
) -> np.ndarray:
    """Boolean mask ``(T,)`` for museum visitor opening hours (Tue-Sun 09:00-17:00).

    When ``preconditioning_hours > 0`` (e.g. ``1`` matching Kramer 2017 Step 4b),
    comfort limits activate ``preconditioning_hours`` ahead of 09:00 opening.
    """
    days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    s_idx = days.index(start_day_of_week.strip().lower())
    h_start = max(0, 9 - int(preconditioning_hours))
    mask = np.zeros(n_hours, dtype=bool)
    for h in range(n_hours):
        day_idx = (s_idx + (h // 24)) % 7
        hod = h % 24
        if day_idx != 0 and h_start <= hod < 17:
            mask[h] = True
    return mask


def check_envelope_compliance(
    t_air_c: np.ndarray,
    rh_air_percent: np.ndarray,
    envelope_name: str,
    *,
    ref_temp_c: float = 21.0,
    ref_rh_percent: float = 50.0,
    seasonal_window_hours: int = 2190,
    ashrae_b_min_temp_c: float = 10.0,
    envelopes_cfg: dict[str, Any] | None = None,
) -> dict[str, float]:
    """Audit hourly zone compliance rates against ``configs/envelopes.yaml`` definitions.

    Returns fraction of ``(T, 5)`` zone-hours satisfying temperature, RH, and combined rules.
    """
    cfg = envelopes_cfg if envelopes_cfg is not None else load_envelopes_config()
    spec = cfg["envelopes"][envelope_name]
    t_spec = spec["temperature"]
    rh_spec = spec["relative_humidity"]

    t_arr = np.asarray(t_air_c, dtype=np.float64)
    rh_arr = np.asarray(rh_air_percent, dtype=np.float64)
    tol_t = 0.25
    tol_rh = 0.50

    if envelope_name == "Bizot_2023":
        t_ok = (t_arr >= float(t_spec["outer_min_C"]) - tol_t) & (t_arr <= float(t_spec["outer_max_C"]) + tol_t)
        rh_band_ok = (rh_arr >= float(rh_spec["outer_min_percent"]) - tol_rh) & (
            rh_arr <= float(rh_spec["outer_max_percent"]) + tol_rh
        )
        # Sliding 24h peak-to-peak swing <= 20% (+/-10% around 24h midpoint)
        n_h = rh_arr.shape[0]
        rh_swing_ok = np.ones_like(rh_band_ok)
        if n_h >= 24:
            # Check max(RH) - min(RH) in every 24h rolling window <= 20% (+ tolerance)
            from numpy.lib.stride_tricks import sliding_window_view

            win = sliding_window_view(rh_arr, 24, axis=0)  # (T-23, 5, 24)
            swing = np.max(win, axis=-1) - np.min(win, axis=-1)
            rh_swing_ok[23:] = swing <= (2.0 * float(rh_spec["short_term_plus_minus_percent"]) + 2.0 * tol_rh)
        rh_ok = rh_band_ok & rh_swing_ok
    else:
        # ASHRAE AA / A1 / A2 / B: seasonal moving average + short-term fluctuation around it
        t_seas = centered_moving_average_circular(t_arr, seasonal_window_hours)
        rh_seas = centered_moving_average_circular(rh_arr, seasonal_window_hours)

        t_lo_outer = float(t_spec["outer_min_C"]) if t_spec["outer_min_C"] is not None else float(ashrae_b_min_temp_c)
        t_hi_outer = float(t_spec["outer_max_C"])
        t_seas_lo = max(t_lo_outer, ref_temp_c - float(t_spec["seasonal_decrease_C"]))
        t_seas_hi = min(t_hi_outer, ref_temp_c + float(t_spec["seasonal_increase_C"]))
        dt_short = float(t_spec["short_term_plus_minus_C"])

        # Closest valid seasonal setpoint within class seasonal & outer limits
        t_sp_valid = np.clip(t_seas, t_seas_lo, t_seas_hi)
        t_ok = np.abs(t_arr - t_sp_valid) <= (dt_short + tol_t)

        rh_lo_outer = float(rh_spec["outer_min_percent"])
        rh_hi_outer = float(rh_spec["outer_max_percent"])
        rh_seas_lo = max(rh_lo_outer, ref_rh_percent - float(rh_spec["seasonal_decrease_percent"]))
        rh_seas_hi = min(rh_hi_outer, ref_rh_percent + float(rh_spec["seasonal_increase_percent"]))
        drh_short = float(rh_spec["short_term_plus_minus_percent"])

        rh_sp_valid = np.clip(rh_seas, rh_seas_lo, rh_seas_hi)
        rh_ok = np.abs(rh_arr - rh_sp_valid) <= (drh_short + tol_rh)

    both_ok = t_ok & rh_ok
    return {
        "temp_compliance_frac": float(np.mean(t_ok)),
        "rh_compliance_frac": float(np.mean(rh_ok)),
        "combined_compliance_frac": float(np.mean(both_ok)),
    }


def evaluate_rollout(
    rom: MuseumROM,
    forcing: dict[str, Any],
    trajectory: SetpointTrajectory,
    *,
    rom_output: dict[str, np.ndarray] | None = None,
    envelopes_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Simulate (if needed) and compute all Sec 5.5 energy, comfort, compliance, and damage metrics."""
    trajectory.validate()
    out = (
        rom_output
        if rom_output is not None
        else rom.forward(
            t_out_c=forcing["t_out_c"],
            rh_out_percent=forcing["rh_out_percent"],
            solar_rad_w_m2=forcing["solar_rad_w_m2"],
            occupancy_frac=forcing["occupancy_frac"],
            lighting_frac=forcing["lighting_frac"],
            equipment_frac=forcing["equipment_frac"],
            t_ground_c=forcing["t_ground_c"],
            t_heat_sp_c=trajectory.t_heat_sp_c,
            t_cool_sp_c=trajectory.t_cool_sp_c,
            rh_hum_sp_percent=trajectory.rh_hum_sp_percent,
            rh_dehum_sp_percent=trajectory.rh_dehum_sp_percent,
            pressure_pa=forcing["pressure_pa"],
        )
    )

    t_air = out["t_air_c"]  # (T, 5)
    rh_air = out["rh_air_percent"]  # (T, 5)
    n_hours = t_air.shape[0]
    total_area_m2 = float(np.sum(rom.floor_areas_np))

    # 1. Energy & emissions (Sec 5.5)
    elec_hr = np.asarray(out["total_elec_kwh"], dtype=np.float64)
    total_elec_kwh = float(np.sum(elec_hr))
    energy = {
        "total_elec_kwh": total_elec_kwh,
        "eui_kwh_m2": total_elec_kwh / total_area_m2,
        "primary_energy_kwh": float(np.sum(out["total_primary_kwh"])),
        "co2_kg": float(np.sum(out["total_co2_kg"])),
        "peak_elec_kw": float(np.max(elec_hr)),
        "e_cool_elec_kwh": float(np.sum(out["e_cool_elec_kwh"])),
        "e_heat_elec_kwh": float(np.sum(out["e_heat_elec_kwh"])),
        "e_reheat_elec_kwh": float(np.sum(out["e_reheat_elec_kwh"])),
        "e_hum_elec_kwh": float(np.sum(out["e_hum_elec_kwh"])),
        "e_fan_elec_kwh": float(np.sum(out["e_fan_elec_kwh"])),
        "net_sens_heat_kwh": float(np.sum(out["e_sens_heat_kwh"])),
        "net_sens_cool_kwh": float(np.sum(out["e_sens_cool_kwh"])),
        "net_hum_kwh": float(np.sum(out["e_hum_kwh"])),
        "net_dehum_latent_kwh": float(np.sum(out["e_dehum_latent_kwh"])),
        "net_reheat_kwh": float(np.sum(out["e_reheat_kwh"])),
    }

    # 2. Visitor thermal comfort during opening hours (Tue-Sun 09:00-17:00)
    open_mask = opening_hours_mask(n_hours, start_day_of_week=forcing.get("start_day_of_week", "Tuesday"))
    t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(forcing["t_out_c"])
    t_open = t_air[open_mask]
    atl_ok = (t_open >= t_lo_atl[open_mask, None] - 0.25) & (t_open <= t_hi_atl[open_mask, None] + 0.25)
    band_18_25_ok = (t_open >= 18.0 - 0.25) & (t_open <= 25.0 + 0.25)
    comfort = {
        "atl_90_open_compliance_frac": float(np.mean(atl_ok)),
        "band_18_25_open_compliance_frac": float(np.mean(band_18_25_ok)),
        "open_t_mean_c": float(np.mean(t_open)),
        "open_t_min_c": float(np.min(t_open)),
        "open_t_max_c": float(np.max(t_open)),
    }

    # 3. Air envelope compliance across all 5 standards
    env_cfg = envelopes_cfg if envelopes_cfg is not None else load_envelopes_config()
    compliance = {
        env_name: check_envelope_compliance(t_air, rh_air, env_name, envelopes_cfg=env_cfg)
        for env_name in SUPPORTED_ENVELOPES
    }

    # 4. Heritage object responses (periodic 2-year warm-up eliminating Jan-1 initial transient)
    rh_periodic = np.concatenate([rh_air, rh_air], axis=0)
    resp_2y = compute_all_object_responses(rh_periodic, dt_hours=1.0, time_axis=0)
    damage: dict[str, dict[str, float]] = {}

    for cat in ("panel_painting", "wooden_sculpture", "wooden_furniture"):
        rh_surf = resp_2y[cat].surface[n_hours:]
        rh_bulk = resp_2y[cat].bulk[n_hours:]
        chem = chemical_degradation_risk(t_air, rh_surf, ACTIVATION_ENERGY_VARNISH_J_MOL, time_axis=0)
        bio = biological_mould_risk(t_air, rh_surf, substrate="I", dt_hours=1.0, time_axis=0)
        if cat == "wooden_furniture":
            mech = mechanical_strain_risk(rh_bulk, None, mode="acclimatized", time_axis=0)
        else:
            mech = mechanical_strain_risk(rh_surf, rh_bulk, mode="gradient", time_axis=0)
        damage[cat] = {
            "lm_eq_mean": float(np.mean(chem.lm_equivalent)),
            "lm_eq_worst": float(np.min(chem.lm_equivalent)),
            "mould_index_max": float(np.max(bio.germination_index)),
            "mould_exceed_hours_max": float(np.max(bio.exceedance_hours_exact)),
            "mech_max_strain_ratio_worst": float(np.max(mech.exact_max_strain_ratio)),
            "mech_yield_exceed_frac_worst": float(np.max(mech.yield_exceedance_fraction_exact)),
            "mech_failure_exceed_frac_worst": float(np.max(mech.failure_exceedance_fraction_exact)),
        }

    # Exposed single-sheet paper (instantaneous air equilibrium per configs/objects.yaml & HERIe)
    chem_paper = chemical_degradation_risk(t_air, rh_air, ACTIVATION_ENERGY_PAPER_J_MOL, time_axis=0)
    bio_paper = biological_mould_risk(t_air, rh_air, substrate="I", dt_hours=1.0, time_axis=0)
    damage["paper"] = {
        "lm_eq_mean": float(np.mean(chem_paper.lm_equivalent)),
        "lm_eq_worst": float(np.min(chem_paper.lm_equivalent)),
        "mould_index_max": float(np.max(bio_paper.germination_index)),
        "mould_exceed_hours_max": float(np.max(bio_paper.exceedance_hours_exact)),
    }

    # Bronze / chloride-contaminated copper alloys (non-hygroscopic surface RH exceedance)
    metal_42 = metal_corrosion_risk(rh_air, rh_crit=METAL_CRH_PRESETS["bronze_chloride"], dt_hours=1.0, time_axis=0)
    metal_35 = metal_corrosion_risk(rh_air, rh_crit=METAL_CRH_PRESETS["bronze_conservative"], dt_hours=1.0, time_axis=0)
    damage["bronze"] = {
        "hours_above_42_mean": float(np.mean(metal_42.exceedance_hours_exact)),
        "hours_above_42_worst": float(np.max(metal_42.exceedance_hours_exact)),
        "frac_above_42_worst": float(np.max(metal_42.exceedance_fraction_exact)),
        "hours_above_35_worst": float(np.max(metal_35.exceedance_hours_exact)),
    }

    # Summary climate statistics
    climate_stats = {
        "t_air_mean_c": float(np.mean(t_air)),
        "t_air_min_c": float(np.min(t_air)),
        "t_air_max_c": float(np.max(t_air)),
        "rh_air_mean_percent": float(np.mean(rh_air)),
        "rh_air_min_percent": float(np.min(rh_air)),
        "rh_air_max_percent": float(np.max(rh_air)),
        "rh_air_std_percent": float(np.mean(np.std(rh_air, axis=0))),
    }

    return {
        "name": trajectory.name,
        "strategy": trajectory.strategy,
        "envelope_class": trajectory.envelope_class,
        "energy": energy,
        "comfort": comfort,
        "compliance": compliance,
        "damage": damage,
        "climate_stats": climate_stats,
        "metadata": trajectory.metadata,
    }
