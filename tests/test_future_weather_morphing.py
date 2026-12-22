"""Unit tests for Belcher et al. (2005) CMIP6 future EPW morphing (Task S4.6)."""

from __future__ import annotations

from pathlib import Path
import tempfile

import numpy as np

from src.museum_v2.future_weather import (
    MonthlyClimateAnomalies,
    dew_point_from_temp_rh,
    load_cmip6_anomalies,
    morph_epw_file,
    morph_hourly_arrays,
)
from src.museum_v2.psychro import humidity_ratio_from_temp_rh, rh_from_temp_w
from src.museum_v2.weather import MONTH_DAYS, parse_epw


def _make_synthetic_year() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build a deterministic 8760-hour synthetic weather year with realistic diurnal/seasonal cycles."""
    months = np.concatenate([np.full(d * 24, m + 1, dtype=np.int32) for m, d in enumerate(MONTH_DAYS)])
    hrs = np.arange(8760, dtype=np.float64)
    day_of_yr = hrs / 24.0
    hr_of_day = hrs % 24.0

    # Seasonal + diurnal dry-bulb cycle (-2..33 C)
    t_db = 15.0 - 12.0 * np.cos(2.0 * np.pi * day_of_yr / 365.0) - 4.5 * np.cos(2.0 * np.pi * (hr_of_day - 3.0) / 24.0)
    rh = np.clip(65.0 + 12.0 * np.cos(2.0 * np.pi * (hr_of_day - 3.0) / 24.0), 20.0, 95.0)
    # Daytime solar bell curve, strictly zero at night (hours 0..5 and 19..23)
    sun_elev = np.maximum(0.0, np.sin(np.pi * (hr_of_day - 6.0) / 12.0))
    sun_elev = np.where((hr_of_day >= 6.0) & (hr_of_day <= 18.0), sun_elev, 0.0)
    ghi = 650.0 * sun_elev * (0.75 + 0.25 * np.sin(2.0 * np.pi * (day_of_yr - 80.0) / 365.0))
    dni = 0.70 * ghi
    dhi = 0.30 * ghi
    horiz_ir = 310.0 + 50.0 * np.sin(2.0 * np.pi * (day_of_yr - 80.0) / 365.0)
    return months, t_db, rh, ghi, dni, dhi, horiz_ir


def test_belcher_morphing_preserves_monthly_mean_dtr_and_radiation_deltas() -> None:
    """Verify exact Belcher et al. (2005) monthly mean T, DTR, RH, night-zero solar, and dew-point consistency."""
    months, t_db_0, rh_0, ghi_0, dni_0, dhi_0, ir_0 = _make_synthetic_year()
    anom = MonthlyClimateAnomalies(
        city="synthetic",
        scenario="ssp585",
        horizon="2040-2059",
        reference_period="1995-2014",
        d_tas_c=np.linspace(1.5, 3.0, 12),
        d_tasmax_c=np.linspace(1.8, 3.6, 12),
        d_tasmin_c=np.linspace(1.2, 2.4, 12),
        d_hurs_pct=np.array([-2.0, -1.5, -1.0, 0.0, 0.5, 1.0, 1.5, 1.0, 0.0, -0.5, -1.0, -1.5]),
        d_rsds_w_m2=np.linspace(-6.0, 12.0, 12),
        d_rlds_w_m2=np.full(12, 10.0),
    )
    res = morph_hourly_arrays(months, t_db_0, rh_0, ghi_0, dni_0, dhi_0, anom, horiz_ir_0=ir_0)
    t_db = res["t_db_c"]
    t_dp = res["t_dp_c"]
    rh = res["rh_percent"]
    ghi = res["ghi_w_m2"]
    dni = res["dni_w_m2"]
    dhi = res["dhi_w_m2"]
    ir = res["horiz_ir_w_m2"]

    for m in range(12):
        mask = months == (m + 1)
        # 1. Exact monthly mean temperature shift
        assert np.isclose(np.mean(t_db[mask]) - np.mean(t_db_0[mask]), anom.d_tas_c[m], atol=1e-10)
        # 2. Exact monthly diurnal temperature range change (dT_max - dT_min)
        dtr0 = float(np.mean(np.max(t_db_0[mask].reshape(-1, 24), axis=1) - np.min(t_db_0[mask].reshape(-1, 24), axis=1)))
        dtr1 = float(np.mean(np.max(t_db[mask].reshape(-1, 24), axis=1) - np.min(t_db[mask].reshape(-1, 24), axis=1)))
        assert np.isclose(dtr1 - dtr0, anom.d_tasmax_c[m] - anom.d_tasmin_c[m], atol=1e-10)
        # 3. Exact monthly mean RH shift (since synthetic RH is strictly inside [20%, 95%], no clipping)
        assert np.isclose(np.mean(rh[mask]) - np.mean(rh_0[mask]), anom.d_hurs_pct[m], atol=1e-10)
        # 4. Exact monthly mean GHI shift
        assert np.isclose(np.mean(ghi[mask]) - np.mean(ghi_0[mask]), anom.d_rsds_w_m2[m], atol=1e-9)
        # 5. Exact monthly mean IR shift
        assert np.isclose(np.mean(ir[mask]) - np.mean(ir_0[mask]), anom.d_rlds_w_m2[m], atol=1e-10)

    # 6. Nighttime solar radiation stays identically 0
    night = ghi_0 == 0.0
    assert np.all(ghi[night] == 0.0)
    assert np.all(dni[night] == 0.0)
    assert np.all(dhi[night] == 0.0)

    # 7. Psychrometric consistency: T_dp <= T_db everywhere, and RH from (T_db, W(T_dp)) recovers morphed RH
    assert np.all(t_dp <= t_db + 1e-12)
    assert np.all((rh >= 1.0) & (rh <= 100.0))
    w_from_dp = humidity_ratio_from_temp_rh(t_dp, np.full_like(t_dp, 100.0))
    rh_rec = rh_from_temp_w(t_db, w_from_dp)
    assert float(np.max(np.abs(rh_rec - rh))) < 0.05

    # 8. Clausius-Clapeyron moistening: warmer air at ~constant RH increases specific humidity
    w0 = humidity_ratio_from_temp_rh(t_db_0, rh_0)
    w1 = humidity_ratio_from_temp_rh(t_db, rh)
    assert float(np.mean(w1)) > float(np.mean(w0)) * 1.10


def test_morph_epw_file_roundtrip_and_zero_anomaly_identity() -> None:
    """Writing a morphed EPW file must round-trip cleanly via parse_epw and preserve identity at zero anomalies."""
    months, t_db_0, rh_0, ghi_0, dni_0, dhi_0, ir_0 = _make_synthetic_year()
    t_dp_0 = dew_point_from_temp_rh(t_db_0, rh_0)

    header = [
        "LOCATION,TESTCITY,-,TST,SYNTH,999999,23.17,113.33,8.0,41.0",
        "DESIGN CONDITIONS,0",
        "TYPICAL/EXTREME PERIODS,0",
        "GROUND TEMPERATURES,0",
        "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0",
        "COMMENTS 1,Synthetic baseline EPW",
        "COMMENTS 2,",
        "DATA PERIODS,1,1,Data,Tuesday,1/1,12/31",
    ]
    rows = []
    idx = 0
    for m_idx, ndays in enumerate(MONTH_DAYS):
        for d in range(1, ndays + 1):
            for h in range(1, 25):
                cols = ["2000", str(m_idx + 1), str(d), str(h), "0", "?9?9?9?9E0?9?9?9?9?9?9?9?9?9?9?9?9?9?9?9*9*9?9?9?9"]
                cols += [
                    f"{t_db_0[idx]:.2f}",
                    f"{t_dp_0[idx]:.2f}",
                    f"{int(round(rh_0[idx])):d}",
                    "101325",
                    "0",
                    "1367",
                    f"{int(round(ir_0[idx])):d}",
                    f"{int(round(ghi_0[idx])):d}",
                    f"{int(round(dni_0[idx])):d}",
                    f"{int(round(dhi_0[idx])):d}",
                ]
                cols += ["0"] * 19  # remaining standard EPW fields up to 35 columns
                rows.append(",".join(cols))
                idx += 1

    with tempfile.TemporaryDirectory() as td:
        base_epw = Path(td) / "base.epw"
        zero_epw = Path(td) / "zero.epw"
        warm_epw = Path(td) / "warm.epw"
        base_epw.write_text("\n".join(header + rows) + "\n", encoding="utf-8")

        zero_anom = MonthlyClimateAnomalies(
            city="test",
            scenario="ssp245",
            horizon="2040-2059",
            reference_period="1995-2014",
            d_tas_c=np.zeros(12),
            d_tasmax_c=np.zeros(12),
            d_tasmin_c=np.zeros(12),
            d_hurs_pct=np.zeros(12),
            d_rsds_w_m2=np.zeros(12),
            d_rlds_w_m2=np.zeros(12),
        )
        info0 = morph_epw_file(base_epw, zero_epw, zero_anom)
        ep0 = parse_epw(base_epw)
        epz = parse_epw(zero_epw)
        assert epz.n_hours == 8760
        assert float(np.max(np.abs(epz.t_out_c - ep0.t_out_c))) < 0.02
        assert float(np.max(np.abs(epz.rh_out_percent - ep0.rh_out_percent))) == 0.0
        assert float(np.max(np.abs(epz.ghi_w_m2 - ep0.ghi_w_m2))) == 0.0
        assert abs(info0["delta_t_mean_c"]) < 0.01

        warm_anom = MonthlyClimateAnomalies(
            city="test",
            scenario="ssp585",
            horizon="2040-2059",
            reference_period="1995-2014",
            d_tas_c=np.full(12, 2.5),
            d_tasmax_c=np.full(12, 2.5),
            d_tasmin_c=np.full(12, 2.5),
            d_hurs_pct=np.full(12, -1.0),
            d_rsds_w_m2=np.full(12, 5.0),
            d_rlds_w_m2=np.full(12, 12.0),
        )
        infow = morph_epw_file(base_epw, warm_epw, warm_anom)
        epw_w = parse_epw(warm_epw)
        assert abs(infow["delta_t_mean_c"] - 2.5) < 0.02
        assert abs(float(np.mean(epw_w.t_out_c - ep0.t_out_c)) - 2.5) < 0.02
        assert abs(float(np.mean(epw_w.rh_out_percent - ep0.rh_out_percent)) - (-1.0)) < 0.05
        assert "SSP585 2040-2059" in warm_epw.read_text(encoding="utf-8").splitlines()[5]


def test_cmip6_anomaly_registry_completeness_and_physical_plausibility() -> None:
    """Verify configs/cmip6_2050_anomalies.json covers all 6 cities x 2 scenarios with SSP5-8.5 > SSP2-4.5 warming."""
    for city in ("singapore", "guangzhou", "tampa", "amsterdam", "chicago", "golden"):
        a245 = load_cmip6_anomalies(city, "ssp245")
        a585 = load_cmip6_anomalies(city, "ssp585")
        assert a245.d_rlds_w_m2 is not None and a585.d_rlds_w_m2 is not None
        # Positive warming in all 6 cities under both scenarios, with SSP5-8.5 warmer than SSP2-4.5
        assert float(np.mean(a245.d_tas_c)) > 0.5
        assert float(np.mean(a585.d_tas_c)) > float(np.mean(a245.d_tas_c))
        # Downwelling longwave radiation increases with greenhouse forcing
        assert float(np.mean(a585.d_rlds_w_m2)) > 0.0


def test_s46_candidate_selection_and_present_refs() -> None:
    """Strict feasibility-first selection never picks an infeasible candidate and S4.5 refs parse cleanly."""
    import json
    from scripts.v2.run_s46_future_climate import _extract_present_refs, select_best_feasible_candidate

    cands = {
        "infeas_low_eui": {"eui_b_kwh_m2": 50.0, "viol_b": 0.05, "atl_pct": 100.0},
        "feas_high_eui": {"eui_b_kwh_m2": 80.0, "viol_b": 0.0, "atl_pct": 100.0},
        "feas_low_eui": {"eui_b_kwh_m2": 70.0, "viol_b": 0.0005, "atl_pct": 100.0},
    }
    sel = select_best_feasible_candidate(cands)
    assert sel["feasible"] is True
    assert sel["source"] == "feas_low_eui"

    sel_none = select_best_feasible_candidate({"a": {"eui_b_kwh_m2": 50.0, "viol_b": 0.2, "atl_pct": 100.0}})
    assert sel_none["feasible"] is False
    assert sel_none["source"] == "NONE_FEASIBLE"

    s41 = json.loads((Path(__file__).resolve().parents[1] / "results_summary" / "S4.1" / "matrix_results.json").read_text(encoding="utf-8"))
    g3 = json.loads((Path(__file__).resolve().parents[1] / "results_summary" / "S4.5" / "g3_results.json").read_text(encoding="utf-8"))
    pf4, pf5a = _extract_present_refs(s41, g3)
    assert set(pf4.keys()) == {"singapore", "guangzhou", "tampa"}
    assert pf5a["guangzhou"]["panel_painting"]["n_feasible_seeds"] == 5
    assert pf4["guangzhou"]["panel_painting"]["eui_b_kwh_m2"] > 0.0
