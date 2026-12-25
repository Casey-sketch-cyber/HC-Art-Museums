"""Tests for the S4.3b replay (S4.3 flexibility metrics with reheat). No EnergyPlus needed."""
from __future__ import annotations

from argparse import Namespace
import json
from pathlib import Path

import pytest

from scripts.v2 import run_s43b_flexibility_reheat as s43b

ROOT = Path(__file__).resolve().parents[1]
S47 = ROOT / "results_summary/S4.7/s47_static_baseline_audit.json"
S43 = ROOT / "results_summary/S4.3/flexibility_results.json"
OUT = ROOT / "results_summary/S4.3b/flexibility_reheat_results.json"


@pytest.fixture(scope="module")
def s47() -> dict:
    return json.loads(S47.read_text(encoding="utf-8"))


@pytest.fixture()
def jobs(s47, tmp_path) -> list[dict]:
    traj, energy = tmp_path / "traj", tmp_path / "energy"
    for sub in (traj, energy / "s41_trajectories", energy / "s42_policies"):
        sub.mkdir(parents=True)
    for city, objs in s43b.OBJECTIVES.items():
        for prof in s43b.PROFILES:
            (energy / "s41_trajectories" / f"F4_{city}_modern_{prof}_ATL.npz").touch()
            for s in s43b.SEEDS:
                (energy / "s42_policies" / f"F5a_DPC_{city}_modern_{prof}_seed{s}_traj.npz").touch()
            for obj in objs:
                (traj / f"F4_{city}__{prof}__{obj}.npz").touch()
                for s in s43b.SEEDS:
                    (traj / f"{city}__{prof}__{obj}__s{s}_traj.npz").touch()
    args = Namespace(s43_traj_dir=traj, energy_traj_dir=energy, epw_tampa="t.epw", epw_guangzhou="g.epw", eplus_dir="")
    return s43b.build_jobs(args, s47)


def test_static_pool_holds_only_feasible_candidates(jobs, s47):
    group = s47["groups"]["tampa__modern__paper__orig"]
    ok = {c["candidate_id"] for c in group["candidates"] if c["viol_b"] <= 1e-3 and c["atl_pct"] >= 100 - 1e-6}
    used = {j["key"].split("|")[3] for j in jobs if j["key"].startswith("tampa|paper|static|")}
    assert used and used <= ok
    # The cheapest feasible envelope of the audit must be among the replayed ones.
    best = min((c for c in group["candidates"] if c["candidate_id"] in ok), key=lambda c: c["eui_b_kwh_m2"])
    bands = [json.dumps(j["band"], sort_keys=True) for j in jobs if j["key"].startswith("tampa|paper|static|")]
    assert json.dumps(best["derived_band"], sort_keys=True) in bands


def test_every_dynamic_run_is_replayed_once(jobs):
    keys = [j["key"] for j in jobs]
    assert len(keys) == len(set(keys))
    n_dyn = sum(j["kind"] == "npz" for j in jobs)
    # (energy + tariffs/carbon) x (1 foresight + 5 seeds) x 2 collections
    assert n_dyn == 2 * 6 * ((1 + 3) + (1 + 1))


def test_saving_sign_and_missing_metric():
    assert s43b._saving(100.0, 90.0) == pytest.approx(10.0)
    assert s43b._saving(100.0, 110.0) == pytest.approx(-10.0)
    flex = {
        "eui_kwh_m2": 1, "var_plus_dem_cost_per_m2": 2, "on_peak_kwh_m2": 3,
        "mean_monthly_on_peak_w_m2": 4, "annual_peak_w_m2": 5,
        "secondary_tariff": None, "carbon": {"co2e_kg_per_m2": 6},
    }
    m = s43b._pick_metrics(flex)
    assert m["demand_bill_per_m2"] is None and m["co2e_kg_per_m2"] == 6.0


def test_saved_results_agree_with_s43_and_s47(s47):
    data = json.loads(OUT.read_text(encoding="utf-8"))
    s43 = json.loads(S43.read_text(encoding="utf-8"))
    chk = data["consistency_check"]
    assert chk["n_values"] == 552
    assert max(chk["s43_no_reheat"], chk["s47_no_reheat"], chk["s47_reheat"]) < 1e-4
    rec = s43["cases"]["tampa__paper"]["f5a_seeds"]["F5a_cost_gst"]["1003"]["layer_b"]["flex"]
    run = data["runs"]["tampa|paper|causal|cost_gst|1003"]
    assert run["no_reheat"]["tou_bill_per_m2"] == pytest.approx(rec["var_plus_dem_cost_per_m2"], abs=1e-4)
    # The lead static envelope is the S4.7 baseline, and every dynamic run keeps within the limits.
    for prof in s43b.PROFILES:
        lead = data["cases"][f"tampa__{prof}"]["reheat"]["lead_static"]["metrics"]["eui_kwh_m2"]
        assert lead == pytest.approx(s47["groups"][f"tampa__modern__{prof}__orig"]["new_baseline"]["eui_b_kwh_m2"], abs=1e-4)
    for case in data["cases"].values():
        for row in case["reheat"]["controllers"].values():
            assert row["max_viol_b"] <= 1e-3 and row["min_atl_pct"] >= 100 - 1e-6
