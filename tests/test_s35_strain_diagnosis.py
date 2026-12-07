"""Unit tests for Task S3.5 fast-response object A/B mechanical strain diagnostics."""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.v2.diagnose_s35_strain_gap import (
    apply_empd_to_epjson,
    compute_diurnal_rh_swing_stats,
    compute_object_strain_series,
)
from src.museum_v2.eplus import build_museum_epjson


def test_strain_series_and_diurnal_swing_detect_fast_diurnal_excursion():
    """Diurnal RH oscillation excites wooden_sculpture much more strongly than panel_painting."""
    n = 720  # 30 days
    h = np.arange(n, dtype=np.float64)
    # 20% peak-to-peak diurnal oscillation around 50% RH across 5 zones
    rh = 50.0 + 10.0 * np.sin(2.0 * np.pi * h / 24.0)[:, None] * np.ones((1, 5))

    sw = compute_diurnal_rh_swing_stats(rh)
    assert np.isclose(sw["max"], 20.0, atol=0.2)
    assert np.isclose(sw["p50"], 20.0, atol=0.2)

    ws = compute_object_strain_series(rh, "wooden_sculpture")
    pp = compute_object_strain_series(rh, "panel_painting")
    assert ws["max_sr"] > 3.0 * pp["max_sr"]
    assert ws["sr_series"].shape == (n, 5)


def test_apply_empd_to_epjson_replaces_zcm_and_attaches_surface_materials():
    """EMPD helper sets HeatBalanceAlgorithm, resets ZCM humidity multiplier to 1.0, and binds valid Materials."""
    ep = build_museum_epjson(tier="modern")
    ep_empd = apply_empd_to_epjson(ep)

    hb = ep_empd["HeatBalanceAlgorithm"]["HeatBalanceAlgorithm 1"]
    assert hb["algorithm"] == "MoisturePenetrationDepthConductionTransferFunction"
    for cm in ep_empd["ZoneCapacitanceMultiplier:ResearchSpecial"].values():
        assert cm["humidity_capacity_multiplier"] == 1.0

    empd_set = ep_empd["MaterialProperty:MoisturePenetrationDepth:Settings"]
    assert len(empd_set) >= 2
    for mat_name in empd_set:
        assert mat_name in ep_empd["Material"]
