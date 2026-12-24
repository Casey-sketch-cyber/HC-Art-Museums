"""Unit tests for Task S4.7 static baseline selection rule, RH floor enforcement, and metric recomputation."""

from __future__ import annotations

import pytest

from scripts.v2.run_s47_static_baseline_audit import (
    GZ_PANEL_RH_FLOOR_PCT,
    apply_rh_floor_to_band,
    fmt_signed_delta,
    is_candidate_feasible,
    recompute_group_f4_metrics,
    required_rh_floor_percent,
    select_best_static_baseline,
    validate_band_rh_floor,
)


def _cand(cid: str, eui_reheat: float, eui_no_reheat: float, viol_b: float = 0.0, atl_pct: float = 100.0) -> dict:
    return {
        "candidate_id": cid,
        "eui_b_kwh_m2": eui_reheat,
        "eui_b_no_reheat_kwh_m2": eui_no_reheat,
        "viol_b": viol_b,
        "atl_pct": atl_pct,
    }


def test_select_best_static_baseline_excludes_infeasible_and_minimizes_reheat_eui() -> None:
    """Selection must ignore infeasible/low-ATL candidates and pick lowest REHEAT-INCLUSIVE Layer B EUI."""
    cands = [
        # Cheapest overall, but violates preservation limit (> 1e-3) -> must be excluded
        _cand("infeasible_damage", eui_reheat=75.0, eui_no_reheat=74.0, viol_b=0.0025, atl_pct=100.0),
        # Second cheapest, zero damage violation, but ATL < 100% -> must be excluded
        _cand("infeasible_atl", eui_reheat=78.0, eui_no_reheat=77.5, viol_b=0.0, atl_pct=99.94),
        # Feasible and lowest NO-REHEAT EUI (81.5), but higher reheat-inclusive EUI (87.2)
        _cand("low_no_reheat_high_reheat", eui_reheat=87.2, eui_no_reheat=81.5, viol_b=0.0, atl_pct=100.0),
        # Feasible and lowest REHEAT-INCLUSIVE EUI (86.36) despite higher no-reheat EUI (83.0) -> MUST WIN
        _cand("lowest_reheat_winner", eui_reheat=86.36, eui_no_reheat=83.0, viol_b=0.0008, atl_pct=100.0),
        # Original baseline, feasible but more expensive
        _cand("orig_baseline", eui_reheat=89.25, eui_no_reheat=89.23, viol_b=0.0, atl_pct=100.0),
    ]
    winner = select_best_static_baseline(cands)
    assert winner["candidate_id"] == "lowest_reheat_winner"
    assert is_candidate_feasible(cands[0]) is False
    assert is_candidate_feasible(cands[1]) is False
    assert is_candidate_feasible(cands[3]) is True


def test_select_best_static_baseline_reheat_vs_no_reheat_objectives_choose_distinct_winners() -> None:
    """When reheat-inclusive and no-reheat minima differ, each objective selects its own lowest feasible candidate."""
    cands = [
        # Infeasible despite lowest no-reheat EUI -> must be excluded under BOTH objectives
        _cand("infeasible_lowest", eui_reheat=80.0, eui_no_reheat=78.0, viol_b=0.01, atl_pct=100.0),
        # Lowest reheat-inclusive EUI (88.86), higher no-reheat EUI (87.72) -> wins reheat-inclusive
        _cand("s44_panel_painting_ach022", eui_reheat=88.86, eui_no_reheat=87.72, viol_b=0.0, atl_pct=100.0),
        # Higher reheat-inclusive EUI (96.14), lowest feasible no-reheat EUI (83.56) -> wins no-reheat
        _cand("s41_mixed_organic_m3", eui_reheat=96.14, eui_no_reheat=83.56, viol_b=0.0, atl_pct=100.0),
        # Original baseline, strictly worse under both objectives
        _cand("s41_paper_m3", eui_reheat=92.99, eui_no_reheat=92.93, viol_b=0.0, atl_pct=100.0),
    ]
    win_reheat = select_best_static_baseline(cands, eui_key="eui_b_kwh_m2", prefer_candidate_id="s41_paper_m3")
    win_no_reheat = select_best_static_baseline(
        cands, eui_key="eui_b_no_reheat_kwh_m2", prefer_candidate_id="s41_paper_m3"
    )
    assert win_reheat["candidate_id"] == "s44_panel_painting_ach022"
    assert win_no_reheat["candidate_id"] == "s41_mixed_organic_m3"
    with pytest.raises(ValueError, match="Unsupported eui_key"):
        select_best_static_baseline(cands, eui_key="invalid_metric")


def test_select_best_static_baseline_raises_when_no_feasible_candidate() -> None:
    """Selection raises ValueError if every candidate violates either viol_b > 1e-3 or ATL < 100%."""
    cands = [
        _cand("bad_viol", eui_reheat=80.0, eui_no_reheat=79.0, viol_b=0.01, atl_pct=100.0),
        _cand("bad_atl", eui_reheat=82.0, eui_no_reheat=81.0, viol_b=0.0, atl_pct=99.5),
    ]
    with pytest.raises(ValueError, match="No feasible static baseline"):
        select_best_static_baseline(cands)


def test_select_best_static_baseline_tolerance_boundary_and_deterministic_tiebreak() -> None:
    """Boundary viol_b == 1e-3 is feasible; exact EUI ties prefer original baseline ID then lower viol_b."""
    cands = [
        _cand("at_boundary_higher_viol", eui_reheat=85.0, eui_no_reheat=82.0, viol_b=1e-3, atl_pct=100.0),
        _cand("at_boundary_zero_viol", eui_reheat=85.0, eui_no_reheat=83.0, viol_b=0.0, atl_pct=100.0),
        _cand("just_above_boundary", eui_reheat=84.0, eui_no_reheat=81.0, viol_b=1.0001e-3, atl_pct=100.0),
    ]
    winner = select_best_static_baseline(cands)
    assert winner["candidate_id"] == "at_boundary_zero_viol"

    # Exact EUI tie (within 1e-6) preserves prefer_candidate_id instead of switching to an identical-band alias
    tied = [
        _cand("s41_mixed_organic_m3", eui_reheat=138.3588395, eui_no_reheat=136.07, viol_b=0.0, atl_pct=100.0),
        _cand("s41_paper_m3", eui_reheat=138.3588395, eui_no_reheat=136.07, viol_b=0.0, atl_pct=100.0),
    ]
    assert select_best_static_baseline(tied, prefer_candidate_id="s41_paper_m3")["candidate_id"] == "s41_paper_m3"
    # A strictly cheaper candidate still beats prefer_candidate_id
    cheaper = tied + [_cand("supp_coord", eui_reheat=138.30, eui_no_reheat=136.01, viol_b=0.0, atl_pct=100.0)]
    assert select_best_static_baseline(cheaper, prefer_candidate_id="s41_paper_m3")["candidate_id"] == "supp_coord"


def test_apply_rh_floor_to_band_enforces_guangzhou_modern_panel_30pct_only() -> None:
    """Only Guangzhou modern panel_painting requires RH >= 30%; historic/retrofitted and other cases use 15%."""
    assert required_rh_floor_percent("guangzhou", "modern", "panel_painting") == GZ_PANEL_RH_FLOOR_PCT
    assert required_rh_floor_percent("guangzhou", "historic", "panel_painting") == 15.0
    assert required_rh_floor_percent("guangzhou", "retrofitted", "panel_painting") == 15.0
    assert required_rh_floor_percent("guangzhou", "modern", "paper") == 15.0
    assert required_rh_floor_percent("tampa", "modern", "panel_painting") == 15.0
    assert fmt_signed_delta(-0.0004) == "0.00"
    assert fmt_signed_delta(0.0004) == "0.00"
    assert fmt_signed_delta(-0.35) == "-0.35"
    assert fmt_signed_delta(0.13) == "+0.13"

    raw = {
        "winter_DJF": {"t_lo_c": 10.0, "t_hi_c": 21.0, "rh_lo_percent": 15.0, "rh_hi_percent": 65.0},
        "spring_MAM": {"t_lo_c": 10.0, "t_hi_c": 20.0, "rh_lo_percent": 32.0, "rh_hi_percent": 62.0},
        "summer_JJA": {"t_lo_c": 10.0, "t_hi_c": 20.5, "rh_lo_percent": 15.0, "rh_hi_percent": 28.0},
        "autumn_SON": {"t_lo_c": 10.0, "t_hi_c": 20.5, "rh_lo_percent": 25.0, "rh_hi_percent": 61.0},
    }
    clamped = apply_rh_floor_to_band(raw, 30.0)
    assert raw["winter_DJF"]["rh_lo_percent"] == 15.0  # original unmutated
    assert validate_band_rh_floor(raw, 30.0) is False
    assert validate_band_rh_floor(clamped, 30.0) is True
    assert clamped["winter_DJF"]["rh_lo_percent"] == 30.0
    assert clamped["spring_MAM"]["rh_lo_percent"] == 32.0  # preserved when already > 30%
    assert clamped["summer_JJA"]["rh_lo_percent"] == 30.0
    assert clamped["summer_JJA"]["rh_hi_percent"] == 30.0  # lifted so rh_hi >= rh_lo
    assert clamped["autumn_SON"]["rh_lo_percent"] == 30.0


def test_recompute_group_f4_metrics_reports_reduced_or_negative_saving_honestly() -> None:
    """When new baseline beats old baseline (or beats F4), savings decrease or turn negative honestly."""
    # Guangzhou modern paper example from PR #31: 89.25 -> 86.36, F4_B_selected = 75.32, F4_A = 75.69
    m1 = recompute_group_f4_metrics(
        e6_old_rh=89.25,
        e6_old_nr=89.23,
        e6_new_rh=86.36,
        e6_new_nr=81.57,
        e4_a_rh=75.69,
        e4_a_nr=73.12,
        e4_sel_rh=75.32,
        e4_sel_nr=73.12,
    )
    assert m1["f4_b_selected_vs_old_pct"] == pytest.approx(15.6078, abs=1e-2)
    assert m1["f4_b_selected_vs_new_pct"] == pytest.approx(12.7837, abs=1e-2)
    assert m1["f4_a_replay_vs_new_pct"] == pytest.approx(12.3553, abs=1e-2)

    # Case where F4 no longer beats new baseline -> negative saving reported honestly
    m2 = recompute_group_f4_metrics(
        e6_old_rh=100.0,
        e6_old_nr=98.0,
        e6_new_rh=90.0,
        e6_new_nr=88.0,
        e4_a_rh=92.0,
        e4_a_nr=90.0,
        e4_sel_rh=91.0,
        e4_sel_nr=89.0,
    )
    assert m2["f4_a_replay_vs_new_pct"] < 0.0
    assert m2["f4_b_selected_vs_new_pct"] < 0.0
