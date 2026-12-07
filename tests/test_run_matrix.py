"""Unit tests for Task S4.1 6-climate matrix definitions and helper contracts."""

from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.v2.run_matrix import (
    F4_CORE_PROFILES,
    HOT_HUMID_CLIMATES,
    S41_CLIMATES,
    S41_EPW_META,
    TIERS,
)
from src.museum_v2.controllers import F4_COOL_MIN_C, OBJECT_PROFILES, make_s35_tiered_thresholds


def test_s41_climate_matrix_satisfies_route_a_requirements():
    """S4.1 covers >= 6 climates with >= 3 hot-humid/tropical climates, 3 tiers, and all 7 profiles."""
    assert len(S41_CLIMATES) >= 6
    assert len(HOT_HUMID_CLIMATES) >= 3
    assert set(HOT_HUMID_CLIMATES).issubset(set(S41_CLIMATES))
    assert set(TIERS) == {"historic", "retrofitted", "modern"}
    assert len(OBJECT_PROFILES) == 7
    for c in S41_CLIMATES:
        meta = S41_EPW_META[c]
        assert meta["filename"].endswith(".epw")
        assert meta["wmo"].isdigit()
        assert meta["koppen"]


def test_s41_f4_safety_margins_and_cooling_floor():
    """Route A F4 enforces T_cool >= 13.5 C and S3.5 tiered mechanical/chemical margins."""
    assert F4_COOL_MIN_C == 13.5
    for p in F4_CORE_PROFILES:
        thr = make_s35_tiered_thresholds(p)
        thr_dyn = make_s35_tiered_thresholds(p, for_dynamic=True)
        assert thr.lm_min >= 0.76
        if p in ("wooden_sculpture", "mixed_organic"):
            assert thr.mech_strain_ratio_max <= 0.60
            assert thr_dyn.mech_strain_ratio_max <= 0.45
            assert thr_dyn.lm_min >= 0.78
        elif p == "panel_painting":
            assert thr.mech_strain_ratio_max <= 0.75
            assert thr_dyn.mech_strain_ratio_max <= 0.75
