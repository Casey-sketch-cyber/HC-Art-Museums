"""Room temperature and humidity under the air standards and the static limits (task S5.3).

Replays 42 annual EnergyPlus runs (six cities x four air standards and three static limits, modern
building) and records what the rooms were actually like. Nothing is optimised. The electricity of every
run must agree with the value already recorded in the repository, otherwise the script stops. The bronze
limits were recorded without reheat (S4.1); this replay adds their electricity with reheat.

    python scripts/v2/paper/make_room_conditions.py --epw-dir <folder with the six EPW files> --eplus-dir <EnergyPlus 23.2>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.v2.paper import paper_data as P  # noqa: E402

EPW = {
    "singapore": "SGP_Singapore.486980_IWEC.epw",
    "guangzhou": "CHN_Guangdong.Guangzhou.592870_CSWD.epw",
    "tampa": "USA_FL_Tampa.Intl.AP.722110_TMY3.epw",
    "amsterdam": "NLD_Amsterdam.062400_IWEC.epw",
    "chicago": "USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw",
    "golden": "USA_CO_Golden-NREL.724666_TMY3.epw",
}
WEEK_START_DAY = 195  # 15 July, day of year


def worker(job: dict[str, Any]) -> dict[str, Any]:
    for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[k] = "1"
    os.environ["PATH"] = job["eplus_dir"] + os.pathsep + os.environ["PATH"]
    from scripts.v2.run_f4_foresight import _reconstruct_f6_trajectory
    from scripts.v2.run_g1_eplus_verify import evaluate_eplus_trajectory_metrics
    from scripts.v2.run_matrix import _run_eplus_safe, _traj_to_hmap
    from src.museum_v2.controllers import (
        build_calibrated_rom_config,
        build_f0_trajectory,
        build_f2_deadband_trajectory,
        prepare_climate_forcing,
        run_kramer_2017_f3,
    )
    from src.museum_v2.controllers.common import opening_hours_mask
    from src.museum_v2.eplus import build_museum_epjson
    from src.museum_v2.rom import MuseumROM, load_building_tier
    from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw

    epw = Path(job["epw"])
    forcing = prepare_climate_forcing(parse_epw(str(epw)), ground_hourly=epjson_ground_temperatures_hourly())
    pressure = float(forcing["pressure_pa"])
    kind = job["kind"]
    if kind.startswith("static"):
        traj = _reconstruct_f6_trajectory(job["band"], forcing, object_profile=job["profile"], seasonal=True, include_visitor_comfort=True)
    else:
        rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=pressure, near_hard_beta=True))
        traj = {
            "fixed": lambda: build_f0_trajectory(len(forcing["t_out_c"])),
            "a1": lambda: build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True),
            "bizot": lambda: build_f2_deadband_trajectory(rom, forcing, "Bizot_2023", include_visitor_comfort=True),
            "kramer": lambda: run_kramer_2017_f3(rom, forcing, ashrae_class="ASHRAE_A1").trajectory,
        }[kind]()
    ep = _run_eplus_safe(build_museum_epjson(tier="modern", hourly_zone_setpoints=_traj_to_hmap(traj), align_people_latent=True), epw, "modern")
    tier = load_building_tier("modern")
    area = float(sum(z.floor_area_m2 for z in tier.zones))
    met = evaluate_eplus_trajectory_metrics(
        ep, hvac_cfg=tier.hvac, total_area_m2=area, t_out_c=forcing["t_out_c"],
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"), pressure_pa=pressure, rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
    )
    t, rh = np.asarray(ep.t_air_c, float), np.asarray(ep.rh_air_percent, float)
    op = opening_hours_mask(len(t), start_day_of_week=forcing.get("start_day_of_week", "Tuesday"))
    day = np.arange(len(t)) // 24
    summer = (day >= 151) & (day < 243)
    dew = lambda tc, r: 243.04 * (np.log(r / 100) + 17.625 * tc / (243.04 + tc)) / (17.625 - np.log(r / 100) - 17.625 * tc / (243.04 + tc))  # noqa: E731
    out = {
        "eui": met["energy_b"]["eui_reheat_kwh_m2"],
        "eui_no_reheat": met["energy_b"]["eui_ideal_kwh_m2"],
        "reheat_share_pct": met["energy_b"]["reheat_frac_pct"],
        "bronze_hours_over_42_pct": 100.0 * met["damage_b"]["bronze"]["frac_above_42_worst"],
        "t_mean_open": float(t[op].mean()), "t_mean_closed": float(t[~op].mean()), "t_mean": float(t.mean()),
        "rh_mean": float(rh.mean()), "rh_p95": float(np.percentile(rh, 95)),
        "dewpoint_mean": float(dew(t, rh).mean()), "dewpoint_mean_summer": float(dew(t, rh)[summer].mean()),
        "atl_pct": 100.0 * met["comfort_b"]["atl_90_open_compliance_frac"],
        "week": {},
    }
    h0 = WEEK_START_DAY * 24
    out["week"] = {
        "t": np.round(t[h0 : h0 + 168].mean(axis=1), 2).tolist(),
        "rh": np.round(rh[h0 : h0 + 168].mean(axis=1), 1).tolist(),
        "open": op[h0 : h0 + 168].astype(int).tolist(),
        "t_out": np.round(np.asarray(forcing["t_out_c"], float)[h0 : h0 + 168], 2).tolist(),
    }
    return {"key": f"{job['city']}|{kind}", **out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epw-dir", type=Path, required=True)
    ap.add_argument("--eplus-dir", required=True)
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    D = P.six_cities()
    s47 = P.load("S4.7/s47_static_baseline_audit.json")["groups"]
    s41 = P.load("S4.1/matrix_results.json")["f6_matrix"]
    jobs = []
    for c, f in EPW.items():
        base = {"city": c, "epw": str(a.epw_dir / f), "eplus_dir": a.eplus_dir}
        jobs += [{**base, "kind": k} for k in ("fixed", "a1", "bizot", "kramer")]
        for p in (*P.PAIR, "bronze"):
            audited = c in P.HOT and p != "bronze"
            band = s47[f"{c}__modern__{p}__orig"]["new_baseline"]["derived_band"] if audited else s41[f"{c}__modern__{p}"]["derived_band_m3"]
            jobs.append({**base, "kind": f"static_{p}", "profile": p, "band": band})
    t0 = time.time()
    with ProcessPoolExecutor(a.workers) as ex:
        rows = {r.pop("key"): r for r in ex.map(worker, jobs)}
    worst = 0.0
    for k, r in rows.items():
        c, kind = k.split("|")
        if kind == "static_bronze":
            worst = max(worst, abs(s41[f"{c}__modern__bronze"]["layer_b_m3"]["energy_b"]["eui_ideal_kwh_m2"] - r["eui_no_reheat"]))
        else:
            ref = D[c]["static"][kind[7:]] if kind.startswith("static_") else D[c]["standards"][kind]
            worst = max(worst, abs(ref["eui"] - r["eui"]))
    if worst > 0.01:
        raise SystemExit(f"electricity differs from the recorded value by up to {worst:.4f} kWh/m2")
    out = {
        "task": "S5.3", "script": "scripts/v2/paper/make_room_conditions.py",
        "git_commit": subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
        "epw_sha256": {c: hashlib.sha256((a.epw_dir / f).read_bytes()).hexdigest() for c, f in EPW.items()},
        "max_abs_eui_difference_kwh_m2": worst, "week_start": "15 July", "runs": rows,
    }
    path = P.OUT.parent / "room_conditions.json"
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(rows)} runs, {time.time() - t0:.0f} s, max EUI difference {worst:.2e}")


if __name__ == "__main__":
    main()
