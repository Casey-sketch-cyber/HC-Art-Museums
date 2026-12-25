#!/usr/bin/env python3
"""Task S4.3b: S4.3 load-flexibility results with coil dehumidification and reheat included.

S4.3 scored tariffs, on-peak electricity, monthly on-peak peaks and CO2e on the EnergyPlus
IdealLoads electricity, which leaves out the reheat that follows cooling-coil dehumidification.
S4.5 and S4.7 use reheat-inclusive electricity (user decision, 2026-12-14). This script closes
the gap **without re-optimising or retraining anything**:

  1. Replays every saved S4.3 / S4.1 / S4.2 set-point trajectory (Tampa and Guangzhou, modern
     tier, panel painting and paper) in EnergyPlus 23.2 and scores the hourly electricity twice:
     as S4.3 did (no reheat) and with ``compute_eplus_reheat_electricity`` (reheat included).
  2. Scores every feasible static envelope of the S4.7 candidate pools the same way.
  3. Compares each dynamic controller with (a) the static envelope that uses the least
     reheat-inclusive electricity and (b) the lowest static value of the *same metric* in the
     pool, which is the strictest static reference for that metric.

The no-reheat columns must reproduce ``results_summary/S4.3/flexibility_results.json``; the
script stops if any of them differs by more than ``--tol-abs``.

Outputs ``results_summary/S4.3b/flexibility_reheat_results.json`` and ``summary.md``.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

PROFILES: tuple[str, ...] = ("panel_painting", "paper")
SEEDS: tuple[int, ...] = (1001, 1002, 1003, 1004, 1005)
OBJECTIVES: dict[str, tuple[str, ...]] = {
    "tampa": ("cost_gst", "cost_gsdt", "carbon_oge"),
    "guangzhou": ("cost_gd",),
}
STANDARDS: tuple[str, ...] = ("F0", "F2_A1_ATL", "F2_Bizot_2023_ATL", "F3_A1")
VIOL_TOL = 1.0e-3

# (output name, key in the flexibility dict or a (sub-dict, key) pair)
METRICS: tuple[tuple[str, Any], ...] = (
    ("eui_kwh_m2", "eui_kwh_m2"),
    ("tou_bill_per_m2", "var_plus_dem_cost_per_m2"),
    ("on_peak_kwh_m2", "on_peak_kwh_m2"),
    ("monthly_on_peak_w_m2", "mean_monthly_on_peak_w_m2"),
    ("annual_peak_w_m2", "annual_peak_w_m2"),
    ("demand_bill_per_m2", ("secondary_tariff", "var_plus_dem_cost_per_m2")),
    ("co2e_kg_per_m2", ("carbon", "co2e_kg_per_m2")),
)


def _git_short_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return "unknown"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pick_metrics(flex: dict[str, Any]) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for name, src in METRICS:
        if isinstance(src, tuple):
            sub = flex.get(src[0])
            out[name] = float(sub[src[1]]) if sub else None
        else:
            out[name] = float(flex[src])
    return out


def _worker(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[k] = "1"
    if job.get("eplus_dir"):
        os.environ["PATH"] = job["eplus_dir"] + os.pathsep + os.environ["PATH"]
    from dataclasses import replace

    from scripts.v2.run_g1_eplus_verify import evaluate_eplus_trajectory_metrics
    from scripts.v2.run_load_flexibility import _build_city_signals, _eplus_hourly_elec, _load_traj_npz
    from scripts.v2.run_matrix import _run_eplus_safe, _traj_to_hmap
    from scripts.v2.run_f4_foresight import _reconstruct_f6_trajectory
    from src.museum_v2.controllers import (
        build_calibrated_rom_config,
        build_f0_trajectory,
        build_f2_deadband_trajectory,
        evaluate_flexibility_metrics,
        prepare_climate_forcing,
        run_kramer_2017_f3,
    )
    from src.museum_v2.eplus import build_museum_epjson
    from src.museum_v2.eplus.reheat import compute_eplus_reheat_electricity
    from src.museum_v2.rom import MuseumROM, load_building_tier
    from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw

    t0 = time.time()
    climate, kind = job["climate"], job["kind"]
    epw_path = Path(job["epw_path"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    tar_p, tar_s, carbon = _build_city_signals(climate, forcing)
    pressure = float(forcing["pressure_pa"])

    if kind == "npz":
        traj = _load_traj_npz(Path(job["npz"]), job["key"], job["key"], job["profiles"][0])
    elif kind == "static":
        traj = _reconstruct_f6_trajectory(
            job["band"], forcing, object_profile=job["profiles"][0], seasonal=True, include_visitor_comfort=True
        )
    else:
        rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=pressure, near_hard_beta=True))
        if kind == "F0":
            traj = build_f0_trajectory(len(forcing["t_out_c"]))
        elif kind == "F2_A1_ATL":
            traj = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True)
        elif kind == "F2_Bizot_2023_ATL":
            traj = build_f2_deadband_trajectory(rom, forcing, "Bizot_2023", include_visitor_comfort=True)
        elif kind == "F3_A1":
            traj = run_kramer_2017_f3(rom, forcing, ashrae_class="ASHRAE_A1").trajectory
        else:
            raise ValueError(kind)

    epjson = build_museum_epjson(tier="modern", hourly_zone_setpoints=_traj_to_hmap(traj), align_people_latent=True)
    ep_res = _run_eplus_safe(epjson, epw_path, "modern")
    tier_cfg = load_building_tier("modern")
    area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
    met = evaluate_eplus_trajectory_metrics(
        ep_res,
        hvac_cfg=tier_cfg.hvac,
        total_area_m2=area,
        t_out_c=forcing["t_out_c"],
        start_day_of_week=forcing.get("start_day_of_week", "Tuesday"),
        pressure_pa=pressure,
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
    )
    # Same configuration as evaluate_eplus_trajectory_metrics, so annual totals are identical.
    cfg = replace(build_calibrated_rom_config("modern", pressure_pa=pressure, near_hard_beta=True), hvac=tier_cfg.hvac)
    rh = compute_eplus_reheat_electricity(
        ep_res, cfg, pressure_pa=pressure, rh_dehum_sp_percent=traj.rh_dehum_sp_percent, total_area_m2=area
    )
    hourly = {
        "no_reheat": _eplus_hourly_elec(ep_res, tier_cfg.hvac),
        "reheat": np.sum(np.asarray(rh.e_total_elec_kwh, dtype=np.float64), axis=1),
    }
    res: dict[str, Any] = {}
    for acc, elec in hourly.items():
        flex = evaluate_flexibility_metrics(
            elec, total_area_m2=area, tariff=tar_p, carbon=carbon, secondary_tariff=tar_s
        )
        res[acc] = _pick_metrics(flex)
        res[acc]["diurnal_summer_w_m2"] = flex["diurnal_summer_w_m2"]
    assert abs(res["reheat"]["eui_kwh_m2"] - met["energy_b"]["eui_reheat_kwh_m2"]) < 1e-9
    res["atl_pct"] = 100.0 * float(met["comfort_b"]["atl_90_open_compliance_frac"])
    res["viol_b"] = {p: float(met["profile_damage_violation_b"][p]) for p in job["profiles"]}
    res["lm_b"] = {p: float(met["damage_b"][p]["lm_eq_worst"]) for p in job["profiles"]}
    res["seconds"] = round(time.time() - t0, 2)
    return job["key"], res


def _summ(vals: list[float]) -> dict[str, float]:
    from scripts.v2.run_f5_controllers import mean_ci95

    m = mean_ci95(vals)
    return {"mean": m["mean"], "ci95_low": m["ci95_lo"], "ci95_high": m["ci95_hi"]}


def _saving(ref: float, val: float) -> float:
    return 100.0 * (ref - val) / ref


def build_jobs(args: argparse.Namespace, s47: dict[str, Any]) -> list[dict[str, Any]]:
    epw = {"tampa": str(args.epw_tampa), "guangzhou": str(args.epw_guangzhou)}
    pools = {
        ("tampa", "panel_painting"): s47["groups"]["tampa__modern__panel_painting__orig"],
        ("tampa", "paper"): s47["groups"]["tampa__modern__paper__orig"],
        # S4.3 used the 15% RH floor for Guangzhou panel painting; S4.7 audited that pool separately.
        ("guangzhou", "panel_painting"): s47["s43_gz_panel_rh15_audit"],
        ("guangzhou", "paper"): s47["groups"]["guangzhou__modern__paper__orig"],
    }
    jobs: list[dict[str, Any]] = []
    for climate, objectives in OBJECTIVES.items():
        base = {"climate": climate, "epw_path": epw[climate], "eplus_dir": args.eplus_dir}
        for std in STANDARDS:
            jobs.append({**base, "key": f"{climate}|std|{std}", "kind": std, "profiles": list(PROFILES)})
        for prof in PROFILES:
            files = {f"{climate}|{prof}|foresight|energy": args.energy_traj_dir / "s41_trajectories" / f"F4_{climate}_modern_{prof}_ATL.npz"}
            for s in SEEDS:
                files[f"{climate}|{prof}|causal|energy|{s}"] = (
                    args.energy_traj_dir / "s42_policies" / f"F5a_DPC_{climate}_modern_{prof}_seed{s}_traj.npz"
                )
            for obj in objectives:
                files[f"{climate}|{prof}|foresight|{obj}"] = args.s43_traj_dir / f"F4_{climate}__{prof}__{obj}.npz"
                for s in SEEDS:
                    files[f"{climate}|{prof}|causal|{obj}|{s}"] = args.s43_traj_dir / f"{climate}__{prof}__{obj}__s{s}_traj.npz"
            for key, path in files.items():
                if not path.exists():
                    raise FileNotFoundError(path)
                jobs.append({**base, "key": key, "kind": "npz", "npz": str(path), "profiles": [prof]})
            seen: dict[str, str] = {}
            for cand in pools[(climate, prof)]["candidates"]:
                if not (cand["viol_b"] <= VIOL_TOL and cand["atl_pct"] >= 100.0 - 1e-6):
                    continue
                band = json.dumps(cand["derived_band"], sort_keys=True)
                if band in seen:
                    continue
                seen[band] = cand["candidate_id"]
                jobs.append(
                    {
                        **base,
                        "key": f"{climate}|{prof}|static|{cand['candidate_id']}",
                        "kind": "static",
                        "band": cand["derived_band"],
                        "profiles": [prof],
                        "pool_eui": [cand["eui_b_no_reheat_kwh_m2"], cand["eui_b_kwh_m2"]],
                    }
                )
    return jobs


def check_against_records(runs: dict[str, Any], jobs: list[dict[str, Any]], s43: dict[str, Any]) -> dict[str, float]:
    """Largest absolute differences from the recorded S4.3 (no reheat) and S4.7 (both) values."""
    worst = {"s43_no_reheat": 0.0, "s47_no_reheat": 0.0, "s47_reheat": 0.0, "n_values": 0}

    def _cmp(rec: dict[str, Any], run: dict[str, Any]) -> None:
        ref = _pick_metrics(rec["layer_b"]["flex"])
        for m, v in ref.items():
            if v is None:
                continue
            worst["s43_no_reheat"] = max(worst["s43_no_reheat"], abs(v - run["no_reheat"][m]))
            worst["n_values"] += 1

    for climate, objectives in OBJECTIVES.items():
        for prof in PROFILES:
            case = s43["cases"][f"{climate}__{prof}"]
            for std in STANDARDS:
                _cmp(case["deterministic"][std], runs[f"{climate}|std|{std}"])
            for obj in ("energy", *objectives):
                _cmp(case["deterministic"][f"F4_{obj}"], runs[f"{climate}|{prof}|foresight|{obj}"])
                for s in SEEDS:
                    _cmp(case["f5a_seeds"][f"F5a_{obj}"][str(s)], runs[f"{climate}|{prof}|causal|{obj}|{s}"])
    for j in jobs:
        if j["kind"] == "static":
            r = runs[j["key"]]
            worst["s47_no_reheat"] = max(worst["s47_no_reheat"], abs(r["no_reheat"]["eui_kwh_m2"] - j["pool_eui"][0]))
            worst["s47_reheat"] = max(worst["s47_reheat"], abs(r["reheat"]["eui_kwh_m2"] - j["pool_eui"][1]))
    return worst


def assemble(runs: dict[str, Any]) -> dict[str, Any]:
    cases: dict[str, Any] = {}
    names = [m for m, _ in METRICS]
    for climate, objectives in OBJECTIVES.items():
        for prof in PROFILES:
            pre = f"{climate}|{prof}|"
            statics = {k.split("|")[3]: r for k, r in runs.items() if k.startswith(pre + "static|")}
            out: dict[str, Any] = {}
            for acc in ("reheat", "no_reheat"):
                lead_id = min(statics, key=lambda c: statics[c][acc]["eui_kwh_m2"])
                lead = {m: statics[lead_id][acc][m] for m in names}
                strict: dict[str, Any] = {}
                for m in names:
                    avail = {c: r[acc][m] for c, r in statics.items() if r[acc][m] is not None}
                    if avail:
                        cid = min(avail, key=avail.get)
                        strict[m] = {"envelope_id": cid, "value": avail[cid]}
                rows: dict[str, Any] = {}
                for obj in ("energy", *objectives):
                    for ctrl in ("foresight", "causal"):
                        if ctrl == "foresight":
                            r = runs[f"{pre}foresight|{obj}"]
                            vals = {m: [r[acc][m]] for m in names}
                            viol, atl = [r["viol_b"][prof]], [r["atl_pct"]]
                        else:
                            rr = [runs[f"{pre}causal|{obj}|{s}"] for s in SEEDS]
                            vals = {m: [r[acc][m] for r in rr] for m in names}
                            viol, atl = [r["viol_b"][prof] for r in rr], [r["atl_pct"] for r in rr]
                        row: dict[str, Any] = {"max_viol_b": max(viol), "min_atl_pct": min(atl), "n_seeds": len(viol), "metrics": {}}
                        for m in names:
                            if vals[m][0] is None:
                                continue
                            s_lead = [_saving(lead[m], v) for v in vals[m]]
                            s_strict = [_saving(strict[m]["value"], v) for v in vals[m]]
                            row["metrics"][m] = {
                                "value": _summ(vals[m]) if len(vals[m]) > 1 else {"mean": vals[m][0]},
                                "saving_vs_lead_static_pct": _summ(s_lead) if len(s_lead) > 1 else {"mean": s_lead[0]},
                                "saving_vs_lowest_static_of_metric_pct": _summ(s_strict) if len(s_strict) > 1 else {"mean": s_strict[0]},
                            }
                        rows[f"{ctrl}|{obj}"] = row
                stds = {
                    std: {
                        "metrics": {m: runs[f"{climate}|std|{std}"][acc][m] for m in names},
                        "viol_b": runs[f"{climate}|std|{std}"]["viol_b"][prof],
                        "lm_b": runs[f"{climate}|std|{std}"]["lm_b"][prof],
                        "atl_pct": runs[f"{climate}|std|{std}"]["atl_pct"],
                    }
                    for std in STANDARDS
                }
                diurnal = {"static": statics[lead_id][acc]["diurnal_summer_w_m2"]}
                for obj in ("energy", *objectives):
                    diurnal[f"foresight|{obj}"] = runs[f"{pre}foresight|{obj}"][acc]["diurnal_summer_w_m2"]
                    diurnal[f"causal|{obj}"] = np.mean(
                        [runs[f"{pre}causal|{obj}|{s}"][acc]["diurnal_summer_w_m2"] for s in SEEDS], axis=0
                    ).round(4).tolist()
                out[acc] = {
                    "lead_static": {"envelope_id": lead_id, "metrics": lead},
                    "lowest_static_per_metric": strict,
                    "n_static_candidates": len(statics),
                    "standards": stds,
                    "controllers": rows,
                    "diurnal_summer_w_m2": diurnal,
                }
            cases[f"{climate}__{prof}"] = out
    return cases


LABEL = {
    "energy": "只省电",
    "cost_gst": "分时电价",
    "cost_gsdt": "需量电价",
    "carbon_oge": "碳排",
    "cost_gd": "分时电价",
    "foresight": "全年预见",
    "causal": "因果控制",
}


def write_summary(data: dict[str, Any], path: Path) -> None:
    f = lambda x: "—" if x is None else f"{x:.1f}"  # noqa: E731

    def cell(d: dict[str, Any] | None) -> str:
        if d is None:
            return "—"
        if "ci95_low" in d:
            return f"{d['mean']:.1f}（{d['ci95_low']:.1f} 到 {d['ci95_high']:.1f}）"
        return f"{d['mean']:.1f}"

    chk = data["consistency_check"]
    L = [
        "# S4.3b 含再热的负荷灵活性复算",
        "",
        "S4.3 的电费、峰段用电、峰值和碳排没有计入冷却除湿后的再热。这里把 S4.3 保存的逐时设定点原样在 EnergyPlus 里重放，",
        "只把计分用的逐时用电换成含再热的，**没有重新优化或训练任何控制器**。",
        "",
        "## 核对",
        "",
        f"- 共 {data['n_runs']} 次年模拟。不含再热的一列与 S4.3 记录的 {chk['n_values']} 个数值最大相差 {chk['s43_no_reheat']:.2e}。",
        f"- 静态包络的年用电与 S4.7 最大相差 {max(chk['s47_no_reheat'], chk['s47_reheat']):.2e} kWh/m²。",
        "",
        "## 相对静态包络的降幅（%，含再热）",
        "",
        "对照是同一候选池里含再热年用电最低的可行静态包络；括号外第二个数是相对“该指标最低的静态包络”，是最严的静态对照。",
        "因果控制为 5 个种子的均值和 95% 置信区间。正数表示下降。",
        "",
    ]
    for ck, c in data["cases"].items():
        r = c["reheat"]
        names = [m for m, _ in METRICS if r["lead_static"]["metrics"][m] is not None and m != "annual_peak_w_m2"]
        head = {
            "eui_kwh_m2": "年用电",
            "tou_bill_per_m2": "分时电费",
            "on_peak_kwh_m2": "峰段用电",
            "monthly_on_peak_w_m2": "月均峰段峰值",
            "demand_bill_per_m2": "需量电费",
            "co2e_kg_per_m2": "碳排",
        }
        L += [f"### {ck}（对照包络 `{r['lead_static']['envelope_id']}`，{r['n_static_candidates']} 个可行候选）", ""]
        L += ["| 控制器 | 训练目标 | " + " | ".join(head[m] for m in names) + " | 最大违反 |", "|---|---|" + "---|" * (len(names) + 1)]
        L += ["| 静态包络（数值） | — | " + " | ".join(f"{r['lead_static']['metrics'][m]:.2f}" for m in names) + " | 0 |"]
        for k, row in r["controllers"].items():
            ctrl, obj = k.split("|")
            cells = []
            for m in names:
                a = row["metrics"][m]
                cells.append(cell(a["saving_vs_lead_static_pct"]) + " / " + f(a["saving_vs_lowest_static_of_metric_pct"]["mean"]))
            L.append(f"| {LABEL[ctrl]} | {LABEL[obj]} | " + " | ".join(cells) + f" | {row['max_viol_b']:.4f} |")
        L.append("")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--s43-traj-dir", type=Path, required=True, help="S4.3 *.npz set-point trajectories")
    ap.add_argument("--energy-traj-dir", type=Path, required=True, help="folder with s41_trajectories/ and s42_policies/")
    ap.add_argument("--epw-tampa", type=Path, required=True)
    ap.add_argument("--epw-guangzhou", type=Path, required=True)
    ap.add_argument("--eplus-dir", type=str, default="", help="folder of the EnergyPlus 23.2 binary if it is not on PATH")
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--tol-abs", type=float, default=0.01)
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT / "results_summary/S4.3b")
    ap.add_argument("--git-commit", type=str, default="")
    args = ap.parse_args()

    s47 = json.loads((REPO_ROOT / "results_summary/S4.7/s47_static_baseline_audit.json").read_text(encoding="utf-8"))
    s43 = json.loads((REPO_ROOT / "results_summary/S4.3/flexibility_results.json").read_text(encoding="utf-8"))
    jobs = build_jobs(args, s47)
    print(f"[S4.3b] {len(jobs)} annual EnergyPlus runs on {args.workers} workers", flush=True)
    t0 = time.time()
    runs: dict[str, Any] = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(_worker, j) for j in jobs]
        for i, fut in enumerate(as_completed(futs), 1):
            k, r = fut.result()
            runs[k] = r
            if i % 20 == 0:
                print(f"  {i}/{len(jobs)} ({time.time() - t0:.0f} s)", flush=True)
    chk = check_against_records(runs, jobs, s43)
    print("[S4.3b] consistency", chk, f"wall {time.time() - t0:.0f} s", flush=True)
    if max(chk["s43_no_reheat"], chk["s47_no_reheat"], chk["s47_reheat"]) > args.tol_abs:
        raise SystemExit("[S4.3b] replay does not reproduce the recorded S4.3/S4.7 values; nothing written")

    data = {
        "git_commit": args.git_commit or _git_short_commit(),
        "script": "scripts/v2/run_s43b_flexibility_reheat.py",
        "configs": ["configs/building_modern.yaml", "configs/envelopes.yaml", "configs/flexibility/"],
        "random_seeds": list(SEEDS),
        "note": "Replay only: controllers were optimised or trained in S4.1, S4.2 and S4.3; no re-optimisation.",
        "epw_registry": {
            c: {"file": p.name, "sha256": _sha256(p)} for c, p in (("tampa", args.epw_tampa), ("guangzhou", args.epw_guangzhou))
        },
        "n_runs": len(jobs),
        "consistency_check": chk,
        "cases": assemble(runs),
        "runs": {k: {kk: vv for kk, vv in r.items() if kk != "seconds"} for k, r in sorted(runs.items())},
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "flexibility_reheat_results.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    write_summary(data, args.out_dir / "summary.md")
    print(f"[S4.3b] written to {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
