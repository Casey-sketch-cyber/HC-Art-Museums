"""Unit tests for Task S3.2 F6 damage-model-derived static envelope controller."""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.museum_v2.controllers import (
    OBJECT_PROFILES,
    build_calibrated_rom_config,
    build_f0_trajectory,
    check_object_damage_violation,
    evaluate_rollout,
    make_damage_thresholds,
    optimize_f6_object_band,
)
from src.museum_v2.rom import MuseumROM, museum_operating_schedules


def _synthetic_forcing(n_hours: int = 720, seed: int = 11) -> dict:
    """Fast 30-day multi-regime synthetic forcing spanning cool/warm & dry/humid swings."""
    rng = np.random.default_rng(seed)
    h = np.arange(n_hours, dtype=np.float64)
    t_out = (
        16.0
        + 10.0 * np.sin(2.0 * np.pi * h / n_hours)
        + 4.0 * np.sin(2.0 * np.pi * h / 24.0)
        + rng.normal(0.0, 0.4, n_hours)
    )
    rh_out = np.clip(
        58.0
        + 24.0 * np.cos(2.0 * np.pi * h / n_hours)
        - 10.0 * np.sin(2.0 * np.pi * h / 24.0),
        12.0,
        96.0,
    )
    solar = np.zeros((n_hours, 5), dtype=np.float64)
    day = np.maximum(0.0, np.sin(2.0 * np.pi * (h % 24 - 6.0) / 24.0))
    solar[:, 0] = 420.0 * day
    solar[:, 1] = 280.0 * day
    solar[:, 2] = 110.0 * day
    solar[:, 3] = 280.0 * day
    scheds = museum_operating_schedules(n_hours, start_day_of_week="Tuesday")
    return {
        "city": "SyntheticCity",
        "t_out_c": t_out,
        "rh_out_percent": rh_out,
        "solar_rad_w_m2": solar,
        "occupancy_frac": scheds["occupancy_frac"],
        "lighting_frac": scheds["lighting_frac"],
        "equipment_frac": scheds["equipment_frac"],
        "t_ground_c": np.full(n_hours, 19.0, dtype=np.float64),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }


def test_damage_thresholds_provenance_and_sensitivity_ordering():
    """Verify +-20% sensitivity thresholds strictly order stricter vs nominal vs looser."""
    t_strict = make_damage_thresholds("stricter_20pct")
    t_nom = make_damage_thresholds("nominal")
    t_loose = make_damage_thresholds("looser_20pct")

    assert t_strict.lm_min == pytest.approx(0.90)
    assert t_nom.lm_min == pytest.approx(0.75)
    assert t_loose.lm_min == pytest.approx(0.60)

    assert t_strict.mould_index_max < t_nom.mould_index_max < t_loose.mould_index_max < 1.0
    assert t_strict.mech_strain_ratio_max < t_nom.mech_strain_ratio_max < t_loose.mech_strain_ratio_max < 1.0
    assert t_strict.bronze_rh_crit_percent < t_nom.bronze_rh_crit_percent < t_loose.bronze_rh_crit_percent
    assert t_nom.bronze_rh_crit_percent == pytest.approx(42.0)


@pytest.mark.parametrize("profile", OBJECT_PROFILES)
def test_f6_all_object_profiles_feasible_and_atl_compliant(profile: str):
    """Every object profile produces a strictly feasible deadband with ~100% ATL comfort."""
    forcing = _synthetic_forcing(n_hours=480)
    cfg = build_calibrated_rom_config("modern", near_hard_beta=True)
    rom = MuseumROM(cfg)

    traj, rep = optimize_f6_object_band(
        rom,
        forcing,
        object_profile=profile,
        seasonal=False,
        include_visitor_comfort=True,
        sensitivity_mode="nominal",
        t_coarse_step_c=4.0,
        rh_coarse_step_percent=10.0,
        t_fine_step_c=2.0,
        rh_fine_step_percent=5.0,
    )
    assert rep.feasible is True
    assert rep.max_violation <= 1e-12
    assert traj.name == f"F6_annual_{profile}_ATL"

    ev = evaluate_rollout(rom, forcing, traj)
    assert ev["comfort"]["atl_90_open_compliance_frac"] >= 0.98

    # Cross-check exact alignment with evaluate_rollout Sec 5.5 damage metrics
    thr = rep.thresholds
    if profile in ("panel_painting", "wooden_sculpture", "wooden_furniture"):
        d = ev["damage"][profile]
        assert d["lm_eq_worst"] >= thr.lm_min - 1e-6
        assert d["mould_index_max"] <= thr.mould_index_max + 1e-6
        assert d["mech_max_strain_ratio_worst"] <= thr.mech_strain_ratio_max + 1e-6
    elif profile == "paper":
        d = ev["damage"]["paper"]
        assert d["lm_eq_worst"] >= thr.lm_min - 1e-6
        assert d["mould_index_max"] <= thr.mould_index_max + 1e-6
    elif profile == "bronze":
        assert ev["damage"]["bronze"]["frac_above_42_worst"] <= thr.bronze_exceed_frac_max + 1e-6


def test_f6_sensitivity_monotonic_and_seasonal_never_worse_than_annual():
    """Relaxing thresholds by +20% cannot raise optimal F6 energy, and seasonal F6 <= annual F6."""
    forcing = _synthetic_forcing(n_hours=720)
    cfg = build_calibrated_rom_config("modern", near_hard_beta=True)
    rom = MuseumROM(cfg)

    e_f0 = evaluate_rollout(rom, forcing, build_f0_trajectory(n_hours=720))["energy"]["total_elec_kwh"]

    energies: dict[str, float] = {}
    bands: dict[str, dict] = {}
    for mode in ("stricter_20pct", "nominal", "looser_20pct"):
        traj, rep = optimize_f6_object_band(
            rom,
            forcing,
            object_profile="wooden_sculpture",
            seasonal=False,
            include_visitor_comfort=True,
            sensitivity_mode=mode,
            t_coarse_step_c=4.0,
            rh_coarse_step_percent=10.0,
            t_fine_step_c=1.0,
            rh_fine_step_percent=2.0,
        )
        assert rep.feasible is True
        energies[mode] = rep.best_total_elec_kwh
        bands[mode] = rep.derived_band

    assert energies["nominal"] < e_f0
    # Allow tiny width tie-break tolerance (<= 10 kWh)
    assert energies["looser_20pct"] <= energies["nominal"] + 10.0
    assert energies["nominal"] <= energies["stricter_20pct"] + 10.0

    # Seasonal warm-started from annual must be feasible and <= annual energy
    b_nom = bands["nominal"]
    traj_seas, rep_seas = optimize_f6_object_band(
        rom,
        forcing,
        object_profile="wooden_sculpture",
        seasonal=True,
        include_visitor_comfort=True,
        sensitivity_mode="nominal",
        t_coarse_step_c=5.0,
        rh_coarse_step_percent=10.0,
        t_fine_step_c=2.0,
        rh_fine_step_percent=5.0,
        warm_start_annual=(b_nom["t_lo_c"], b_nom["t_hi_c"], b_nom["rh_lo_percent"], b_nom["rh_hi_percent"]),
    )
    assert rep_seas.feasible is True
    assert rep_seas.best_total_elec_kwh <= energies["nominal"] + 10.0

    # Verify batch violation checker matches scalar single-trajectory rollout
    out = rom.forward(
        t_out_c=forcing["t_out_c"],
        rh_out_percent=forcing["rh_out_percent"],
        solar_rad_w_m2=forcing["solar_rad_w_m2"],
        occupancy_frac=forcing["occupancy_frac"],
        lighting_frac=forcing["lighting_frac"],
        equipment_frac=forcing["equipment_frac"],
        t_ground_c=forcing["t_ground_c"],
        t_heat_sp_c=traj_seas.t_heat_sp_c,
        t_cool_sp_c=traj_seas.t_cool_sp_c,
        rh_hum_sp_percent=traj_seas.rh_hum_sp_percent,
        rh_dehum_sp_percent=traj_seas.rh_dehum_sp_percent,
        pressure_pa=forcing["pressure_pa"],
    )
    v, _ = check_object_damage_violation(
        out["t_air_c"][None, :, :],
        out["rh_air_percent"][None, :, :],
        "wooden_sculpture",
        make_damage_thresholds("nominal"),
    )
    assert float(v[0]) <= 1e-12
