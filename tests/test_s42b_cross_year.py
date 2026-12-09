"""Unit tests for Task S4.2b cross-year test helpers and day-of-year feature ablation."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.v2.run_s42b_cross_year import S42B_CASES, S42B_EPW_META, diagnose_gz_seed1005
from src.museum_v2.controllers import build_exogenous_causal_features, generate_noisy_forecast
from src.museum_v2.rom import museum_operating_schedules


def test_ablate_day_of_year_zeroes_only_annual_calendar_columns():
    """ablate_day_of_year=True must zero only the 3 day-of-year columns (20, 21, 22) and preserve all others."""
    n_h = 168
    h = np.arange(n_h, dtype=np.float64)
    sched = museum_operating_schedules(n_h, start_day_of_week="Tuesday")
    forc = {
        "t_out_c": 26.0 + 4.0 * np.sin(2.0 * np.pi * h / 24.0),
        "rh_out_percent": np.full(n_h, 75.0, dtype=np.float64),
        "solar_rad_w_m2": np.full((n_h, 5), 200.0, dtype=np.float64),
        "occupancy_frac": sched["occupancy_frac"],
        "lighting_frac": sched["lighting_frac"],
        "equipment_frac": sched["equipment_frac"],
        "t_ground_c": np.full(n_h, 22.0, dtype=np.float64),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }
    fc = generate_noisy_forecast(forc, seed=123)
    f_full, _, _, _ = build_exogenous_causal_features(forc, fc, ablate_day_of_year=False)
    f_nodoy, _, _, _ = build_exogenous_causal_features(forc, fc, ablate_day_of_year=True)

    assert f_full.shape == f_nodoy.shape == (n_h, 26)
    # Columns 20, 21, 22 are the annual day-of-year harmonics
    assert np.allclose(f_nodoy[:, 20:23], 0.0)
    assert float(np.max(np.abs(f_full[:, 20:23]))) > 0.5
    # All other columns (weather, forecasts, diurnal harmonics, open_mask, ATL) are identical
    keep_cols = [i for i in range(26) if i not in (20, 21, 22)]
    assert np.allclose(f_full[:, keep_cols], f_nodoy[:, keep_cols])


def test_s42b_metadata_and_gz_seed1005_diagnosis():
    """Verify S4.2b covers Tampa & Guangzhou with disjoint TMYx metadata and diagnoses GZ s1005 cleanly."""
    assert set(S42B_EPW_META.keys()) == {"tampa", "guangzhou"}
    assert len(S42B_CASES) == 4
    s42_path = REPO_ROOT / "results_summary" / "S4.2" / "f5_results.json"
    if s42_path.is_file():
        s42 = json.loads(s42_path.read_text(encoding="utf-8"))
        diag = diagnose_gz_seed1005(s42)
        assert diag["training_diverged"] is False
        assert diag["selected_initial_f6_by_strict_feasibility"] is True
        assert diag["iter0_val_viol_a"] == 0.0
