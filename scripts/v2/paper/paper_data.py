#!/usr/bin/env python3
"""Single source of numbers for the iScience manuscript (tasks S5.3 / S5.3b).

Reads the committed result files under ``results_summary/`` and returns one nested dict.
Figures, tables (English and Chinese) and the number check all use this dict, so the two
language versions cannot drift apart. Nothing is computed here beyond ratios, means and counts
of recorded values.

    python scripts/v2/paper/paper_data.py            # writes results_summary/S5.3/paper_numbers.json
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
RS = ROOT / "results_summary"
OUT = RS / "S5.3" / "paper_numbers.json"

CITIES = ("singapore", "guangzhou", "tampa", "amsterdam", "chicago", "golden")
HOT = CITIES[:3]
COOL = CITIES[3:]
TIERS = ("historic", "retrofitted", "modern")
PAIR = ("panel_painting", "paper")
FOUR = ("panel_painting", "wooden_sculpture", "paper", "mixed_organic")
SEASONS = ("winter_DJF", "spring_MAM", "summer_JJA", "autumn_SON")
AIR = {"fixed": "F0", "a1": "F2_A1_ATL", "bizot": "F2_Bizot_2023_ATL", "kramer": "F3_A1"}
VIOL_TOL = 1.0e-3
SEEDS = (1001, 1002, 1003, 1004, 1005)
# Two-sided 95% t quantile for five seeds.
T975_DF4 = 2.7764451051977987


@lru_cache(maxsize=None)
def load(rel: str) -> Any:
    return json.loads((RS / rel).read_text(encoding="utf-8"))


def pct(ref: float, val: float) -> float:
    """Saving of ``val`` against ``ref`` in percent (positive = lower)."""
    return 100.0 * (ref - val) / ref


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def seed_interval(xs: list[float]) -> dict[str, float]:
    """Mean of five seeds with the two-sided 95% t interval."""
    assert len(xs) == len(SEEDS)
    m = mean(xs)
    half = T975_DF4 * (sum((x - m) ** 2 for x in xs) / (len(xs) - 1) / len(xs)) ** 0.5
    return {"mean": m, "ci95_lo": m - half, "ci95_hi": m + half}


def _limits(band: dict[str, dict[str, float]]) -> dict[str, list[float]]:
    return {s: [band[s]["t_lo_c"], band[s]["t_hi_c"], band[s]["rh_lo_percent"], band[s]["rh_hi_percent"]] for s in SEASONS}


def six_cities() -> dict[str, Any]:
    """Modern building: electricity, ageing and strain for the air standards and the static limits."""
    g3 = load("S4.5/g3_results.json")["module6_gate_g3"]
    dam = {(r["climate"], r["strategy"]): r for r in g3["baseline_damage_rows"]}
    ab = {(r["climate"], r["strategy"]): r for r in g3["vs_f0_ab_rows"]}
    s47 = load("S4.7/s47_static_baseline_audit.json")["groups"]
    s41 = load("S4.1/matrix_results.json")["f6_matrix"]
    out: dict[str, Any] = {}
    for c in CITIES:
        row: dict[str, Any] = {"standards": {}, "static": {}}
        for name, sid in AIR.items():
            d, e = dam[(c, sid)], ab[(c, sid)]
            row["standards"][name] = {
                "eui": e["eui_b_reheat"],
                "eui_no_reheat": e["eui_b_no_reheat"],
                "reheat_share_pct": e["reheat_frac_b_pct"],
                "lm": {"panel_painting": d["panel_lm_b"], "paper": d["paper_lm_b"]},
                "strain": {"panel_painting": d["panel_sr_b"], "wooden_sculpture": d["wood_sr_b"]},
                "mould_max": max(d["panel_mould_b"], d["paper_mould_b"], d["wood_mould_b"]),
                "meets": {"panel_painting": d["panel_viol_b"] <= VIOL_TOL, "paper": d["paper_viol_b"] <= VIOL_TOL},
            }
        for p in PAIR:
            if c in HOT:
                b = s47[f"{c}__modern__{p}__orig"]["new_baseline"]
                st = {
                    "eui": b["eui_b_kwh_m2"],
                    "eui_no_reheat": b["eui_b_no_reheat_kwh_m2"],
                    "reheat_share_pct": b["reheat_frac_b_pct"],
                    "lm": b["lm_b"],
                    "strain": b["max_sr_b"] if p != "paper" else None,
                    "mould": b["mould_b"],
                    "viol": b["viol_b"],
                    "limits": _limits(b["derived_band"]),
                }
            else:
                e = ab[(c, f"F6_M3_{p}")]
                rec = s41[f"{c}__modern__{p}"]
                dmg = rec["layer_b_m3"]["damage_b"][p]
                st = {
                    "eui": e["eui_b_reheat"],
                    "eui_no_reheat": e["eui_b_no_reheat"],
                    "reheat_share_pct": e["reheat_frac_b_pct"],
                    "lm": dmg["lm_eq_worst"],
                    "strain": dmg.get("mech_max_strain_ratio_worst") if p != "paper" else None,
                    "mould": dmg["mould_index_max"],
                    "viol": rec["layer_b_m3"]["target_profile_violation_b"],
                    "limits": _limits(rec["derived_band_m3"]),
                }
            st["saving_pct"] = {n: pct(row["standards"][n]["eui"], st["eui"]) for n in AIR}
            st["saving_no_reheat_pct"] = {n: pct(row["standards"][n]["eui_no_reheat"], st["eui_no_reheat"]) for n in AIR}
            row["static"][p] = st
        # Wooden sculpture and mixed galleries: static limits before the S4.7 audit (S4.6 re-runs with reheat).
        pres = load("S4.6/s46_future_climate_results.json")["present_f6_m3"][c]
        for p in ("wooden_sculpture", "mixed_organic"):
            row["static"][p] = {
                "eui": pres[p]["eui_b_kwh_m2"],
                "limits": _limits(s41[f"{c}__modern__{p}"]["derived_band_m3"]),
                "saving_pct": {n: pct(row["standards"][n]["eui"], pres[p]["eui_b_kwh_m2"]) for n in AIR},
            }
        out[c] = row
    return out


def constant_set_points() -> dict[str, Any]:
    """Best constant set points inside the air classes (surrogate model, modern building)."""
    b = load("S4.1/matrix_results.json")["baselines"]
    out = {}
    for c in CITIES:
        r = b[f"{c}__modern"]
        e = {k: r[k]["layer_a"]["energy"]["eui_kwh_m2"] for k in r}
        out[c] = {
            "a1_best_constant": e["F1_seasonal_A1_ATL"], "a1_floating": e["F2_A1_ATL"],
            "bizot_best_constant": e["F1_seasonal_Bizot_2023_ATL"], "bizot_floating": e["F2_Bizot_2023_ATL"],
            "kramer_a1": e["F3_A1"], "fixed": e["F0"],
            "lm": {n: {p: r[k]["layer_a"]["damage"][p]["lm_eq_worst"] for p in PAIR}
                   for n, k in (("a1", "F1_seasonal_A1_ATL"), ("bizot", "F1_seasonal_Bizot_2023_ATL"))},
        }
    return out


def kramer_vs_floating() -> dict[str, Any]:
    """Kramer's algorithm against floating inside the same class (surrogate, 48 cases)."""
    d = load("S3.1/baseline_results.json")
    diffs: list[float] = []
    cases: dict[str, dict[str, float]] = {}
    ours: dict[str, dict[str, float]] = {}
    for c in d["cells"]:
        r = {x["name"]: x["energy"]["total_elec_kwh"] for x in c["results"]}
        row = {cl: 100.0 * (r[f"F3_Kramer2017_ASHRAE_{cl}"] / r[f"F2_ASHRAE_{cl}_ATL"] - 1.0) for cl in ("AA", "A1", "A2", "B")}
        cases[f"{c['climate']}__{c['tier']}"] = row
        diffs += row.values()
        if c["climate"] == "amsterdam":
            fixed = next(v for k, v in r.items() if k.startswith("F0"))
            ours[c["tier"]] = {cl: pct(fixed, r[f"F3_Kramer2017_ASHRAE_{cl}"]) for cl in ("AA", "A1", "A2", "B")}
    pub = d["kramer_2017_amsterdam_table4"]
    published = {"historic": pub["QoE1_historic"], "retrofitted": pub["QoE3_retrofitted"], "modern": pub["QoE4_modern"]}
    amsterdam = {b: {cl: {"ours": ours[b][cl], "published": published[b][f"ASHRAE_{cl}"]} for cl in ours[b]} for b in ours}
    more = [x for x in diffs if x > 0]
    less = [x for x in diffs if x <= 0]
    return {
        "n": len(diffs), "n_more": len(more), "more_min_pct": min(more), "more_max_pct": max(more),
        "less_min_pct": min(less), "less_max_pct": max(less), "cases": cases, "amsterdam_saving_pct": amsterdam,
        "amsterdam_max_difference_pp": max(abs(x["ours"] - x["published"]) for b in amsterdam.values() for x in b.values()),
    }


def field_traces() -> dict[str, Any]:
    d = load("S2.4/real_traces_summary.json")
    names = {
        "D1 Upper/Ground Floors (ex-K)": "vienna_galleries",
        "D1 Basement/Depot Floor (K)": "vienna_basement",
        "D2 Danish Basic Storage (8 zones)": "denmark_basic",
        "D2 Danish Dry Storage (3 zones)": "denmark_dry",
        "D3 Salta Cabildo Rooms (20 traces)": "salta_rooms",
        "D3 Salta Cabildo Vitrines (5 winter)": "salta_cases",
        "D3 Salta Exterior & Semi-open Gallery": "salta_exterior",
        "D4 Medellin Storage (9 cont. sensors)": "medellin_storage",
        "D1 Vienna NHM (All 197 loggers)": "vienna_all",
        "D4 Medellin All 12 Storage Sensors": "medellin_all",
    }
    zones = {
        "vienna_basement": ("D1", ("floor_K",)), "denmark_basic": ("D2", ("basic_storage",)), "denmark_dry": ("D2", ("dry_storage",)),
        "salta_rooms": ("D3", ("winter_room", "summer_room")), "salta_cases": ("D3", ("winter_vitrine",)),
        "medellin_storage": ("D4", ("continuous_storage_sensor",)),
    }

    def days(k: str) -> dict[str, float]:
        if k in zones:
            ds, zs = zones[k]
            xs = [t["duration_days"] for t in d["traces"] if t["dataset_id"] == ds and t["zone_group"] in zs]
        elif k == "vienna_galleries":
            xs = [t["duration_days"] for t in d["traces"] if t["dataset_id"] == "D1" and t["zone_group"] != "floor_K"]
        elif k == "salta_exterior":
            xs = [t["duration_days"] for t in d["traces"] if t["dataset_id"] == "D3" and ("exterior" in t["zone_group"] or "gallery" in t["zone_group"])]
        else:
            return {}
        xs = sorted(xs)
        m = len(xs) // 2
        return {"n": len(xs), "median": xs[m] if len(xs) % 2 else 0.5 * (xs[m - 1] + xs[m]), "min": xs[0], "max": xs[-1]}

    out: dict[str, Any] = {}
    for g in d["group_summaries"]:
        k = names[g["group"]]
        row: dict[str, Any] = {"n": g["n_traces"], "air_swing_24h_p95": g["air_rh"]["swing_24h_p95"], "days": days(k)}
        assert not row["days"] or row["days"]["n"] == g["n_traces"], (k, row["days"], g["n_traces"])
        for o in ("wooden_sculpture", "panel_painting", "wooden_furniture"):
            row[o] = {m: g[o][f"{m}_swing_24h_p95_ratio"] for m in ("surf", "bulk")}
            row[o]["bulk_std"] = g[o]["bulk_std_ratio"]
            row[o]["strain"] = g[o]["exact_max_strain_ratio"]
        out[k] = row
    return out


def _forecast_seed_eui(city: str, profile: str, tag: str, field: str = "eui_b_kwh_m2") -> list[float]:
    """Electricity of the five forecast-based controllers of one case (EnergyPlus)."""
    g3 = load("S4.5/g3_results.json")
    part = "test_orig" if tag == "orig" else "test_cross_year"
    if (city, profile) == ("guangzhou", "panel_painting"):  # retrained with the 30% humidity floor
        recs = [g3["module3b_gz_panel_rh30_retrain"]["seeds"][f"s{s}"] for s in SEEDS]
    else:
        recs = [g3["module3_f5a_final"][f"{city}__{profile}__s{s}"] for s in SEEDS]
    return [r[part]["layer_b"][field] for r in recs]


def dynamic_control() -> dict[str, Any]:
    """Savings of foresight, forecast-based and learning control against the audited static limits."""
    a = load("S4.7/s47_static_baseline_audit.json")
    f4 = {}
    for key, g in a["groups"].items():
        c, t, p, y = key.split("__")
        r = g["f4_recomputed"]
        f4[key] = {"saving_selected_pct": r["f4_b_selected_vs_new_pct"], "saving_replay_pct": r["f4_a_replay_vs_new_pct"],
                   "static_eui": g["new_baseline"]["eui_b_kwh_m2"], "static_improved": bool(g["changed_id"]),
                   "foresight_eui": g["f4"]["e4_b_selected_kwh_m2"]}
    rows: dict[str, Any] = {}
    for tag, src in (("orig", "orig_year_rows"), ("recent", "cross_year_rows")):
        for r in a["g2_recomputed"][src]:
            f5a = r["f5a_primary"] if tag == "orig" else r["f5a_xyear"]
            row = {
                "static_eui": r["e6_new_kwh_m2"],
                "foresight_eui": r["e4_a_replay_kwh_m2"],
                "foresight_saving_pct": r["f4_a_vs_new_pct"],
                "foresight_selected_eui": r["e4_b_selected_kwh_m2"],
                "foresight_selected_saving_pct": r["f4_sel_vs_new_pct"],
                "forecast_eui": f5a["eui_b_kwh_m2"],
                "forecast_saving_pct": f5a["saving_vs_new_pct"],
                "forecast_share_pct": f5a["capture_vs_f4_a_new_pct"],
                "forecast_share_selected_pct": f5a["capture_vs_f4_sel_new_pct"],
                "forecast_share_no_reheat_pct": f5a["capture_no_reheat_vs_f4_a_new_pct"],
                "seeds_within_limits": f5a["zero_viol_seeds"],
            }
            if tag == "orig":
                row["learning_eui"] = r["f5b"]["eui_b_kwh_m2"]["mean"]
                row["learning_saving_pct"] = pct(r["e6_new_kwh_m2"], r["f5b"]["eui_b_kwh_m2"]["mean"])
                row["learning_share_pct"] = r["f5b"]["capture_vs_f4_a_new_pct"]["mean"]
            rows[f"{r['climate']}__{r['profile']}__{tag}"] = row
    s = a["g2_recomputed"]["summary"]
    no_reheat = {f"{r['climate']}__{r['profile']}__{tag}": r for tag, src in (("orig", "orig_year_rows"), ("recent", "cross_year_rows"))
                 for r in a["g2_recomputed"][src]}

    def pooled(tag: str, kind: str = "replay") -> dict[str, float]:
        """Average share over the cases of one weather set: mean over cases for each seed, then the interval over seeds."""
        per_seed = [0.0] * len(SEEDS)
        cases = [k for k in rows if k.endswith(tag)]
        for k in cases:
            c, p, _ = k.split("__")
            v = rows[k]
            if kind == "no_reheat":
                r = no_reheat[k]
                e6, eui = r["e6_new_no_reheat_kwh_m2"], _forecast_seed_eui(c, p, tag, "eui_b_no_reheat_kwh_m2")
                # The no-reheat foresight value is implied by the recorded seed mean and share.
                m, sh = mean(eui), v["forecast_share_no_reheat_pct"]["mean"]
                e4 = e6 - 100.0 * (e6 - m) / sh
            else:
                e6, eui = v["static_eui"], _forecast_seed_eui(c, p, tag)
                e4 = v["foresight_eui"] if kind == "replay" else v["foresight_selected_eui"]
                assert abs(mean(eui) - v["forecast_eui"]["mean"]) < 1e-6, (k, mean(eui), v["forecast_eui"]["mean"])
            for i, e in enumerate(eui):
                per_seed[i] += 100.0 * (e6 - e) / (e6 - e4) / len(cases)
        return {**seed_interval(per_seed), "n_cases": len(cases)}

    ag = a["aggregate_18_orig"]
    n5 = [v["saving_selected_pct"] for k, v in f4.items() if k.endswith("__orig")]
    modern = [v["saving_selected_pct"] for k, v in f4.items() if k.endswith("__orig") and "__modern__" in k]
    return {
        "foresight_groups": f4,
        "cases": rows,
        "summary": {
            "n_groups": ag["n_groups"], "n_static_improved": ag["n_improved_reheat"],
            "foresight_min_pct": min(n5), "foresight_max_pct": max(n5), "foresight_ge5": sum(x >= 5 for x in n5),
            "foresight_modern_min_pct": min(modern), "foresight_modern_max_pct": max(modern),
            "share_orig": pooled("orig"), "share_recent": pooled("recent"),
            "share_orig_selected": pooled("orig", "selected"), "share_recent_selected": pooled("recent", "selected"),
            "share_orig_no_reheat": pooled("orig", "no_reheat"), "share_recent_no_reheat": pooled("recent", "no_reheat"),
            "learning_share_orig": mean([v["learning_share_pct"] for k, v in rows.items() if k.endswith("orig")]),
            "recorded": s,
        },
    }


def sculpture_mixed() -> dict[str, Any]:
    """Foresight control for sculpture and mixed galleries (modern building), and sculpture plans on recent weather."""
    g3 = load("S4.5/g3_results.json")
    m = g3["module2_f4_m3_refinement"]
    out: dict[str, Any] = {c: {} for c in CITIES}
    for c in CITIES:
        for p in ("wooden_sculpture", "mixed_organic"):
            r = m[f"{c}__modern__{p}"]
            out[c][p] = {"static_eui": r["e6_b_kwh_m2"], "foresight_eui": r["final_b"]["eui_b_kwh_m2"],
                         "foresight_saving_pct": r["final_vs_f6_b_pct"], "foresight_viol": r["final_b"]["viol_b"], "converged": r["sym_a_converged"]}
    for r in g3["module2_meta"]["wood_cross_year_tmyx_audit"]:
        b = r["tmyx_b"]
        out[r["climate"]]["wooden_sculpture"]["recent"] = {"viol": b["viol_b"], "comfort_pct": b["atl_pct"], "strain": b["max_sr_b"], "lm": b["lm_b"]}
    sav = [out[c][p]["foresight_saving_pct"] for c in CITIES for p in out[c]]
    rec = [out[c]["wooden_sculpture"]["recent"] for c in CITIES]
    return {"cities": out, "summary": {
        "min_pct": min(sav), "max_pct": max(sav), "n_strain_over": sum(x["strain"] > 0.80 for x in rec),
        "n_comfort_missed": sum(x["comfort_pct"] < 99.95 for x in rec), "comfort_min_pct": min(x["comfort_pct"] for x in rec),
        "comfort_max_pct": max(x["comfort_pct"] for x in rec)}}


def sensitivity() -> dict[str, Any]:
    """Foresight saving against static limits when one assumption changes (Tampa, modern building, no reheat)."""
    s = load("S4.4/sensitivity_results.json")
    m3, m4, m5 = s["module3_moisture_buffer"], s["module4_infiltration_vs_uvalue"], s["module5_sec57_oat"]
    rows: list[dict[str, Any]] = []

    def add(test: str, level: str, prefix: str, rec_of: Any) -> None:
        row: dict[str, Any] = {"test": test, "level": level}
        for p in PAIR:
            r = rec_of(f"{prefix}__tampa__{p}")
            row[p] = r
        rows.append(row)

    def fast(r: dict[str, Any]) -> dict[str, float]:
        return {"static_eui": r["f6_eui_a"], "saving_pct": r["f4_vs_f6_a_pct"]}

    def eplus(r: dict[str, Any]) -> dict[str, float]:
        return {"static_eui": r["f6_b"]["eui_b_kwh_m2"], "saving_pct": r["f4_vs_f6_b_pct"]}

    # Amsterdam: only the range over the tests repeated there is reported.
    for lv in ("stricter_20pct", "nominal", "looser_20pct"):
        add("damage_limits", lv, "m5", lambda k, lv=lv: eplus(m5[f"{k}__threshold__{lv}"]))
    for lv in ("0.5x", "1.0x_nom", "2.0x"):
        add("response_time", lv, "m5", lambda k, lv=lv: eplus(m5[f"{k}__tau__{lv}"]) if f"{k}__tau__{lv}" in m5 else None)
    for lv in ("ach_0.11", "ach_0.22_mod", "ach_0.45_ret", "ach_1.00_his"):
        add("air_leakage", lv, "m4", lambda k, lv=lv: eplus(m4[f"{k}__infiltration__{lv}"]))
    for lv in ("u_modern", "u_retrofitted", "u_historic"):
        add("insulation", lv, "m4", lambda k, lv=lv: eplus(m4[f"{k}__u_value__{lv}"]))
    for lv in ("S1.1_weak", "0.5x", "1.0x_nom", "2.0x"):
        add("moisture_capacity", lv, "m3a", lambda k, lv=lv: fast(m3["layer_a_sweep"][f"{k}__cap__{lv}"]))
    for lv in ("0.5h", "2.0h", "8.0h_nom", "24.0h"):
        add("moisture_time", lv, "m3a", lambda k, lv=lv: fast(m3["layer_a_sweep"][f"{k}__tau_b__{lv}"]))
    for lv in ("0.5x", "1.0x_nom", "2.0x"):
        add("internal_loads", lv, "m5", lambda k, lv=lv: fast(m5[f"{k}__internal_loads__{lv}"]))
    for lv in ("zcm", "empd"):
        add("moisture_model", lv, "m3b", lambda k, lv=lv: {
            "static_eui": m3["layer_b_zcm_vs_empd"][k][lv]["F6_M3"]["eui_b_kwh_m2"], "saving_pct": m3["layer_b_zcm_vs_empd"][k][f"f4_vs_f6_{lv}_pct"]})
    for r in rows:
        r["model"] = "fast" if r["test"] in ("moisture_capacity", "moisture_time", "internal_loads") else "eplus"
    ams = {p: [v["f4_vs_f6_b_pct"] if isinstance(v.get("f4_vs_f6_b_pct"), float) else v["f4_vs_f6_a_pct"]
               for m in (m4, m5, m3["layer_a_sweep"]) for k, v in m.items() if f"__amsterdam__{p}__" in k]
              + [m3["layer_b_zcm_vs_empd"][f"m3b__amsterdam__{p}"][f"f4_vs_f6_{lv}_pct"] for lv in ("zcm", "empd")] for p in PAIR}
    return {"tampa": rows, "amsterdam": {p: {"n": len(x), "min_pct": min(x), "max_pct": max(x)} for p, x in ams.items()}}


def weather() -> dict[str, Any]:
    """Design and recent weather files with their mean outdoor conditions."""
    reg = load("S4.1/epw_registry.json")
    rec = load("S4.4/sensitivity_results.json")["tmyx_registry"]
    return {c: {"koppen": reg[c]["koppen"], "design_file": reg[c]["filename"], "design_set": rec[c]["old_dataset"],
                "design_t": reg[c]["t_out_mean_c"], "design_rh": reg[c]["rh_out_mean_pct"], "recent_file": rec[c]["filename"],
                "recent_period": rec[c]["period"], "recent_t": rec[c]["mean_t_out_c"], "recent_rh": rec[c]["mean_rh_out_pct"]} for c in CITIES}


def room_conditions() -> dict[str, Any]:
    """What the rooms were like (replays of make_room_conditions.py, without the hourly week)."""
    return {k: {q: v for q, v in r.items() if q != "week"} for k, r in load("S5.3/room_conditions.json")["runs"].items()}


def bronze() -> dict[str, Any]:
    """Static limits for bronze (air below 42% RH), replayed with reheat."""
    r = load("S5.3/room_conditions.json")["runs"]
    band = load("S4.1/matrix_results.json")["f6_matrix"]
    out = {}
    for c in CITIES:
        b, fx, a1 = r[f"{c}|static_bronze"], r[f"{c}|fixed"], r[f"{c}|a1"]
        out[c] = {"eui": b["eui"], "reheat_share_pct": b["reheat_share_pct"], "hours_over_42_pct": b["bronze_hours_over_42_pct"],
                  "saving_vs_fixed_pct": pct(fx["eui"], b["eui"]), "saving_vs_a1_pct": pct(a1["eui"], b["eui"]),
                  "fixed_hours_over_42_pct": fx["bronze_hours_over_42_pct"], "a1_hours_over_42_pct": a1["bronze_hours_over_42_pct"],
                  "limits": _limits(band[f"{c}__modern__bronze"]["derived_band_m3"])}
    return out


def flexibility() -> dict[str, Any]:
    d = load("S4.3b/flexibility_reheat_results.json")
    return {k: v["reheat"] for k, v in d["cases"].items()}


def constant_airflow() -> dict[str, Any]:
    b = load("S4.5b/s45b_coolreheat_results.json")
    c = load("S4.5c/s45c_heating_floor_results.json")
    keep = ("total_eui_kwh_m2", "dx_cool_elec_kwh_m2", "reheat_elec_kwh_m2", "prim_heat_elec_kwh_m2", "hum_elec_kwh_m2",
            "fan_elec_kwh_m2", "viol_b", "mould_max_b", "lm_eq_worst", "max_sr_b", "atl_pct")
    out: dict[str, Any] = {"panel_painting": {}, "paper": {}}
    for city in HOT:
        o = b["combos"][f"{city}__modern__panel_painting"]["orig"]
        f0, f6 = o["F0"], o["F6_M3"]
        sweep = {a: v["total_eui_kwh_m2"] for a, v in o["f4_sweep"].items()}
        f4, f5 = o["f4_sweep"]["a1.00"], o["f5a_sweep"]["a1.00"]
        out["panel_painting"][city] = {
            "fixed": {k: f0.get(k) for k in keep}, "static": {k: f6.get(k) for k in keep},
            "foresight": {k: f4.get(k) for k in keep},
            "forecast": {k: (f5[k]["mean"] if isinstance(f5.get(k), dict) else f5.get(k)) for k in keep if k.endswith("kwh_m2")},
            "static_vs_fixed_pct": o["f6_vs_f0_saving_pct"],
            "foresight_replay_vs_static_pct": o["f4_a_replay_vs_f6_pct"],
            "forecast_vs_static_pct": o["f5a_verbatim_vs_f6_pct"],
            "best_blend_vs_static_pct": o["f4_selected"]["saving_vs_f6_pct"],
            "blend_sweep_eui": sweep,
        }
        w = c["paper_orig_sweep"][city]
        fx = c["s45b_references"][city]
        out["paper"][city] = {
            "sweep": {int(t[1:]): {"eui": v["total_eui_kwh_m2"], "mould": v["mould_max_b"], "lm": v["lm_eq_worst"], "viol": v["viol_b"]} for t, v in w.items()},
            "fixed_eui": {"orig": fx["orig_F0"]["total_eui_kwh_m2"], "recent": fx["tmyx_F0"]["total_eui_kwh_m2"]},
            "recent": {k: {"eui": v["total_eui_kwh_m2"], "mould": v["mould_max_b"], "lm": v["lm_eq_worst"], "viol": v["viol_b"]} for k, v in c["paper_tmyx_eval"][city].items()},
            "selection": c["selection"]["per_climate"][city],
        }
        q = b["combos"][f"{city}__modern__paper"]["orig"]
        g4, g5 = q["f4_sweep"]["a1.00"], q["f5a_sweep"]["a1.00"]
        out["paper"][city]["foresight"] = {"eui": g4["total_eui_kwh_m2"], "mould": g4["mould_max_b"]}
        out["paper"][city]["forecast"] = {"eui": g5["total_eui_kwh_m2"]["mean"], "mould": g5["mould_max"]}
        out["paper"][city]["saving_17c_pct"] = {
            "orig": pct(fx["orig_F0"]["total_eui_kwh_m2"], w["T17"]["total_eui_kwh_m2"]),
            "recent": pct(fx["tmyx_F0"]["total_eui_kwh_m2"], out["paper"][city]["recent"]["shared_floor"]["eui"]),
        }
    out["shared_floor_c"] = c["selection"]["shared"]["shared_t_floor_c"]
    return out


def transfer() -> dict[str, Any]:
    """Static limits set on the design weather file, applied unchanged to other weather."""
    v = load("S4.4/sensitivity_results.json")["module1_cross_year"]["verbatim_6x4"]
    s = load("S4.6/s46_future_climate_results.json")
    cells: dict[str, Any] = {}
    for c in CITIES:
        for p in FOUR:
            n = v[f"m1a__{c}__{p}"]["new_year_b"]
            row = {"recent": {"viol": n["viol_b_nominal"], "lm": n["lm_b_worst"], "strain": n["max_sr_b_worst"], "mould": n["mould_b_max"]}}
            for sc in ("ssp245", "ssp585"):
                f, a = s["frozen_f6_2050"][c][sc][p], s["adapted_f6_2050"][c][sc][p]
                row[sc] = {"viol": f["viol_b"], "lm": f["lm_b"], "strain": f["max_sr_b"], "mould": f["mould_b"], "eui": f["eui_b_kwh_m2"],
                           "reset_viol": a["viol_b"], "reset_eui": a["eui_b_kwh_m2"], "reset_feasible": a["feasible"]}
            row["present_eui"] = s["present_f6_m3"][c][p]["eui_b_kwh_m2"]
            cells[f"{c}__{p}"] = row
    n = {w: sum(r[w]["viol"] > VIOL_TOL for r in cells.values()) for w in ("recent", "ssp245", "ssp585")}
    seeds = [(q["n_feasible_seeds"], q["max_viol"]) for c in s["frozen_f5a_2050"].values() for sc in c.values() for q in sc.values()]
    air = {}
    for c in CITIES:
        air[c] = {sc: {n0: {"eui": x["eui_b_kwh_m2"], "lm_panel": x["damage_b"]["panel_painting"]["lm_eq_worst"], "lm_paper": x["damage_b"]["paper"]["lm_eq_worst"]}
                       for n0, x in ((k, s["air_baselines_2050"][c][sc][sid]) for k, sid in AIR.items())} for sc in ("ssp245", "ssp585")}
    return {"cells": cells, "n_cells": len(cells), "n_over": n,
            "n_reset_ok": {sc: sum(r[sc]["reset_viol"] <= VIOL_TOL for r in cells.values()) for sc in ("ssp245", "ssp585")},
            "forecast_seeds_ok": sum(x[0] for x in seeds), "forecast_seeds_total": 5 * len(seeds), "air_2050": air,
            "warming": {sc: {c: s["cmip6_anomalies_summary"][sc][c]["tas_median"] for c in CITIES} for sc in ("ssp245", "ssp585")},
            "audited_migration": load("S4.7/s47_static_baseline_audit.json")["cross_year_migration_4groups"]}


def surrogate_validation() -> dict[str, Any]:
    m = load("S1.3/validation_metrics.json")
    runs = m["runs"]
    return {"thresholds": m["thresholds"], "n": m["n_val_total"], "n_passed": m["n_val_passed"], "runs": runs,
            "max": {k: max(abs(r[k]) for r in runs) for k in ("cv_rmse_percent", "nmbe_percent", "annual_diff_percent", "rh_rmse_percent")}}


def build() -> dict[str, Any]:
    return {
        "six_cities": six_cities(), "constant_set_points": constant_set_points(), "kramer_vs_floating": kramer_vs_floating(),
        "field_traces": field_traces(), "dynamic_control": dynamic_control(), "sculpture_mixed": sculpture_mixed(),
        "sensitivity": sensitivity(), "weather": weather(), "room_conditions": room_conditions(), "bronze": bronze(), "flexibility": flexibility(),
        "constant_airflow": constant_airflow(), "transfer": transfer(), "surrogate_validation": surrogate_validation(),
    }


if __name__ == "__main__":
    data = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("written", OUT.relative_to(ROOT), f"{OUT.stat().st_size/1e3:.0f} kB")
