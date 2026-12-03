"""Unit tests for Task S3.4 Gate G1 Layer B EnergyPlus evaluation helpers."""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.v2.run_g1_eplus_verify import _pct_saving, evaluate_eplus_trajectory_metrics
from src.museum_v2.eplus import CONTROLLED_ZONES, EnergyPlusResult
from src.museum_v2.rom import load_building_tier


def test_evaluate_eplus_trajectory_metrics_energy_comfort_and_damage():
    """Layer B evaluator reproduces exact plant electricity, ATL comfort, and benign 20 C/50% RH damage."""
    n = 168  # 1 week
    tier_cfg = load_building_tier("modern")
    area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))

    sh = np.full((n, 5), 2.0)
    sc = np.full((n, 5), 3.2)
    hu = np.full((n, 5), 1.9)
    de = np.full((n, 5), 3.2)
    t_out = np.full(n, 15.0)

    ep = EnergyPlusResult(
        tier="modern",
        n_hours=n,
        zone_names=CONTROLLED_ZONES,
        t_out_c=t_out,
        rh_out_percent=np.full(n, 50.0),
        t_air_c=np.full((n, 5), 21.0),
        rh_air_percent=np.full((n, 5), 50.0),
        w_air_kg_kg=np.full((n, 5), 0.0078),
        e_sens_heat_kwh=sh,
        e_sens_cool_kwh=sc,
        e_hum_kwh=hu,
        e_dehum_kwh=de,
        e_total_heat_kwh=sh + hu,
        e_total_cool_kwh=sc + de,
        e_zone_sens_heat_kwh=sh,
        e_zone_sens_cool_kwh=sc,
        e_zone_hum_kwh=hu,
        e_zone_dehum_kwh=de,
        e_zone_total_heat_kwh=sh + hu,
        e_zone_total_cool_kwh=sc + de,
        m_oa_kg_s=np.zeros((n, 5)),
        m_infil_kg_s=np.zeros((n, 5)),
        warnings=(),
        severe_errors=(),
    )

    out = evaluate_eplus_trajectory_metrics(
        ep,
        hvac_cfg=tier_cfg.hvac,
        total_area_m2=area,
        t_out_c=t_out,
        start_day_of_week="Tuesday",
    )
    hv = tier_cfg.hvac
    expected_thermal = float(np.sum(sh + sc + hu + de))
    expected_elec = float(
        np.sum(sh / hv.eta_heating + (sc + de) / hv.cop_cooling + hu / hv.eta_humidification)
        + hv.fan_w_per_w_sensible * expected_thermal
    )
    assert np.isclose(out["energy_b"]["thermal_total_kwh"], expected_thermal, rtol=1e-12)
    assert np.isclose(out["energy_b"]["elec_ideal_kwh"], expected_elec, rtol=1e-12)
    assert out["comfort_b"]["atl_90_open_compliance_frac"] == 1.0
    assert out["damage_b"]["panel_painting"]["mech_max_strain_ratio_worst"] < 1e-6
    assert out["damage_b"]["paper"]["mould_index_max"] < 1e-6
    assert out["profile_damage_violation_b"]["mixed_organic"] == 0.0
    assert np.isclose(_pct_saving(100.0, 80.0), 20.0)
