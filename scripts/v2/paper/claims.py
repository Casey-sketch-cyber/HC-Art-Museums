#!/usr/bin/env python3
"""Numbers and data-based statements in the running text of the manuscript (task S5.3).

Every claim holds one text snippet per language. Placeholders <<name>> are filled with values that are
recomputed from the result files, so a wrong or outdated number in the text is found by
``check_manuscript.py``. Statements without a number carry an assertion instead.

    python scripts/v2/paper/claims.py        # writes docs/CLAIMS.md
"""
from __future__ import annotations

from functools import lru_cache
import math
from pathlib import Path
import re
import sys
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.v2.paper import paper_data as P  # noqa: E402

RELAXED = ("a1", "bizot", "kramer")
OUT = ROOT / "docs" / "CLAIMS.md"
CLAIMS: list[dict[str, Any]] = []
NEAR_HALF: list[tuple[str, float]] = []
_current = ""


@lru_cache(maxsize=None)
def data() -> dict[str, Any]:
    return P.build()


def r(x: float, nd: int = 0) -> str:
    """Absolute value, rounded. Values close to a rounding boundary are listed for a manual look."""
    y = abs(x) * 10 ** nd
    if abs(y - math.floor(y) - 0.5) < 0.02:
        NEAR_HALF.append((_current, x))
    return f"{abs(x):.{nd}f}"


def span(xs: list[float], nd: int = 0) -> dict[str, str]:
    """Smallest and largest absolute value."""
    xs = [abs(x) for x in xs]
    return {"lo": r(min(xs), nd), "hi": r(max(xs), nd)}


def claim(id: str, where: str, source: str, en: str, zh: str, fn: Callable[[dict[str, Any]], dict[str, Any] | None], count: int = 1) -> None:
    CLAIMS.append({"id": id, "where": where, "source": source, "en": en, "zh": zh, "fn": fn, "count": count})


def values(c: dict[str, Any]) -> dict[str, Any]:
    global _current
    _current = c["id"]
    return c["fn"](data()) or {}


def fill(c: dict[str, Any], lang: str) -> str:
    v = values(c)
    out = re.sub(r"<<(\w+)>>", lambda m: str(v[m.group(1)]), c[lang])
    assert "<<" not in out
    return out


# ---------------------------------------------------------------- shortcuts into the data table
def static_saving(D: dict, cities: tuple, ref: str | tuple, coll: tuple = P.PAIR, key: str = "saving_pct") -> list[float]:
    refs = (ref,) if isinstance(ref, str) else ref
    return [D["six_cities"][c]["static"][p][key][s] for c in cities for p in coll for s in refs]


def relaxed_saving(D: dict, cities: tuple = P.CITIES) -> list[float]:
    return [P.pct(D["six_cities"][c]["standards"]["fixed"]["eui"], D["six_cities"][c]["standards"][s]["eui"]) for c in cities for s in RELAXED]


def case(D: dict, city: str, coll: str, tag: str = "orig") -> dict:
    return D["dynamic_control"]["cases"][f"{city}__{coll}__{tag}"]


def flex(D: dict, city: str, coll: str, ctrl: str, metric: str) -> dict:
    return D["flexibility"][f"{city}__{coll}"]["controllers"][ctrl]["metrics"][metric]["saving_vs_lead_static_pct"]


def ensure(ok: bool) -> dict:
    assert ok
    return {}


GROUPS = ("vienna_galleries", "vienna_basement", "denmark_basic", "denmark_dry", "salta_rooms", "salta_cases", "salta_exterior", "medellin_storage")
S1, S2 = "S4.5/g3_results.json, S4.7/s47_static_baseline_audit.json", "S4.7/s47_static_baseline_audit.json"

# ---------------------------------------------------------------- Summary
claim("SUM-1", "Summary", S1,
      "Seasonal limits derived from damage avoided this and used <<lo>>%--<<hi>>% less electricity than fixed conditions.",
      "按损伤推出的季节性范围避免了这个问题，用电比固定状态少 <<lo>>%--<<hi>>%。",
      lambda D: span(static_saving(D, P.HOT, "fixed")))
claim("SUM-2", "Summary", S1,
      "In cool or dry cities they used <<lo>>%--<<hi>>% less.", "在凉爽或干燥的城市，用电少 <<lo>>%--<<hi>>%。",
      lambda D: span(static_saving(D, P.COOL, "fixed")))

# ---------------------------------------------------------------- Results 1: air standards
claim("R1-1", "Results 1", "S4.5/g3_results.json",
      "They used <<lo>>%--<<hi>>% less electricity than the fixed set point. In all three hot, humid cities, however, panel paintings and paper aged too fast under each of them.",
      "它们的用电比固定设定值少 <<lo>>%--<<hi>>%。但是在三个湿热城市，无论采用哪一种，板面画和纸本都老化过快。",
      lambda D: (ensure(all(D["six_cities"][c]["standards"][s]["lm"][p] < 0.75 for c in P.HOT for s in RELAXED for p in P.PAIR)), span(relaxed_saving(D)))[1])
claim("R1-2", "Results 1", "S4.5/g3_results.json",
      "Their expected chemical lifetime fell to <<a>>--<<b>> times the reference for panel paintings and to <<c>>--<<d>> times for paper (Table S2).",
      "它们的预期化学寿命，板面画降到参照值的 <<a>>--<<b>> 倍，纸本降到 <<c>>--<<d>> 倍（表 S2）。",
      lambda D: (lambda a, b: {"a": a["lo"], "b": a["hi"], "c": b["lo"], "d": b["hi"]})(
          span([D["six_cities"][c]["standards"][s]["lm"]["panel_painting"] for c in P.HOT for s in RELAXED], 2),
          span([D["six_cities"][c]["standards"][s]["lm"]["paper"] for c in P.HOT for s in RELAXED], 2)))
claim("R1-3", "Results 1", "S5.3/room_conditions.json",
      "Under class A1 they averaged <<lo>>--<<hi>> °C in these cities (Table S3)", "按 A1 级控制时，三个城市的室温平均为 <<lo>>--<<hi>> °C（表 S3）",
      lambda D: span([D["room_conditions"][f"{c}|a1"]["t_mean"] for c in P.HOT]))
claim("R1-4", "Results 1", "S4.5/g3_results.json",
      "Mould and wood strain stayed within their limits, so a check of these two risks alone would have missed the problem.",
      "霉变和木材应变都在限值以内，所以只检查这两种风险就会漏掉这个问题。",
      lambda D: ensure(all(D["six_cities"][c]["standards"][s]["mould_max"] <= 0.10 and max(D["six_cities"][c]["standards"][s]["strain"].values()) <= 0.80
                           for c in P.HOT for s in RELAXED)))
claim("R1-5", "Results 1", "S4.5/g3_results.json",
      "In the cool and dry cities the same standards met every damage limit. The fixed set point met the damage limits everywhere but used the most electricity.",
      "在凉爽和干燥的城市，同样的标准满足全部损伤限值。固定设定值在各地都满足损伤限值，但用电最多。",
      lambda D: ensure(all(all(D["six_cities"][c]["standards"][s]["meets"].values()) and max(D["six_cities"][c]["standards"][s]["strain"].values()) <= 0.80
                           for c in P.COOL for s in RELAXED)
                       and all(all(D["six_cities"][c]["standards"]["fixed"]["meets"].values()) for c in P.CITIES)
                       and all(D["six_cities"][c]["standards"]["fixed"]["eui"] > D["six_cities"][c]["standards"][s]["eui"] for c in P.CITIES for s in RELAXED)))


def _const(D: dict) -> dict:
    K = D["constant_set_points"]
    d = {c: [100 * (K[c][f"{n}_best_constant"] / K[c][f"{n}_floating"] - 1) for n in ("a1", "bizot")] for c in P.CITIES}
    assert all(x < 0 for x in d["singapore"]) and all(x > 0 for c in P.CITIES[1:] for x in d[c])
    assert all(K[c]["lm"][n][p] < 0.75 for c in P.HOT for n in ("a1", "bizot") for p in P.PAIR)
    a, b = span(d["singapore"]), span([x for c in P.CITIES[1:] for x in d[c]])
    return {"a": a["lo"], "b": a["hi"], "c": b["lo"], "d": b["hi"]}


claim("R1-6", "Results 1", "S4.1/matrix_results.json",
      "The best constant set points used <<a>>%--<<b>>% less electricity than drifting in Singapore but <<c>>%--<<d>>% more elsewhere, and in the hot, humid cities they still let objects age too fast (Table S4).",
      "最佳的恒定设定值在新加坡比自由漂移少用电 <<a>>%--<<b>>%，在其他城市却多用 <<c>>%--<<d>>%，而且在湿热城市仍然让文物老化过快（表 S4）。", _const)
claim("R1-7", "Results 1", "S3.1/baseline_results.json",
      "Kramer's algorithm used more electricity than drifting in <<m>> of <<n>> combinations of city, building and class (Table S5).",
      "Kramer 算法在城市、建筑和等级的 <<n>> 种组合中，有 <<m>> 种比自由漂移用电更多（表 S5）。",
      lambda D: {"m": D["kramer_vs_floating"]["n_more"], "n": D["kramer_vs_floating"]["n"]})

# ---------------------------------------------------------------- Results 2: objects as filters
claim("R2-1", "Results 2", "S2.4/real_traces_summary.json",
      "We used <<n>> records from museums and stores in Austria, Denmark, Argentina and Colombia.",
      "我们使用了来自奥地利、丹麦、阿根廷和哥伦比亚的博物馆和库房的 <<n>> 条记录",
      lambda D: {"n": sum(D["field_traces"][g]["n"] for g in GROUPS)})


def _swing(D: dict) -> dict:
    f = D["field_traces"]
    q = lambda o, m: span([100 * f[g][o][m]["median"] for g in GROUPS])  # noqa: E731
    a, b, c = q("panel_painting", "surf"), q("panel_painting", "bulk"), q("wooden_sculpture", "surf")
    return {"a": a["lo"], "b": a["hi"], "c": b["lo"], "d": b["hi"], "e": c["lo"], "f": c["hi"]}


claim("R2-2", "Results 2", "S2.4/real_traces_summary.json",
      "The median share was <<a>>%--<<b>>% at the surface of a panel painting and <<c>>%--<<d>>% in its interior. A wooden sculpture exchanges moisture faster, and its surface took up <<e>>%--<<f>>%.",
      "按中位数计算，板面画表层为 <<a>>%--<<b>>%，内部为 <<c>>%--<<d>>%。木雕与空气交换水分更快，表层为 <<e>>%--<<f>>%。", _swing)
claim("R2-3", "Results 2", "S2.4/real_traces_summary.json",
      "In the long records from Austria and Denmark, the interior of a panel painting still showed about nine-tenths of the variation in the air.",
      "在奥地利和丹麦的长期记录中，板面画内部仍然表现出空气波动的约九成。",
      lambda D: ensure(all(0.85 <= D["field_traces"][g]["panel_painting"]["bulk_std"]["median"] < 0.96 for g in GROUPS[:4])))
claim("R2-4", "Results 2", "S2.4/real_traces_summary.json",
      "In a basement in Vienna it exceeded the yield point for sculpture", "在维也纳的一间地下室，木雕的计算应变超过了屈服点",
      lambda D: ensure(D["field_traces"]["vienna_basement"]["wooden_sculpture"]["strain"]["median"] > 1))


# ---------------------------------------------------------------- Results 3: static limits
def _tampa(D: dict) -> dict:
    L = D["six_cities"]["tampa"]["static"]["panel_painting"]["limits"].values()
    assert all(19.5 <= x[1] <= 20.0 for x in L)
    return {"lo": f"{math.floor(min(x[3] for x in L) + 0.5)}", "hi": f"{math.floor(max(x[3] for x in L) + 0.5)}"}


claim("R3-1", "Results 3", S2,
      "rooms with panel paintings had to stay below about 20 °C after closing and, depending on the season, below about <<lo>>%--<<hi>>% RH.",
      "存放板面画的房间闭馆后要保持在约 20 °C 以下，RH 则随季节保持在约 <<lo>>%--<<hi>>% 以下。", _tampa)
claim("R3-2", "Results 3", "S4.5/g3_results.json",
      "static limits for panel paintings and paper used <<lo>>%--<<hi>>% less electricity than the fixed set point (Figure 4 and Table 1).",
      "板面画和纸本的静态范围比固定设定值少用电 <<lo>>%--<<hi>>%（图 4 和表 1）",
      lambda D: span(static_saving(D, P.COOL, "fixed")))
claim("R3-3", "Results 3", "S4.5/g3_results.json",
      "They used <<lo>>%--<<hi>>% less than the relaxed air standards.", "比放宽的标准少用 <<lo>>%--<<hi>>%。",
      lambda D: span(static_saving(D, P.COOL, RELAXED)))


def _edge(D: dict) -> dict:
    """Share of the limits that lie on the bounds of the search (10-30 degC, 15-75% RH) in the cool and dry cities."""
    n = on = 0
    for c in P.COOL:
        for p in P.PAIR:
            for x in D["six_cities"][c]["static"][p]["limits"].values():
                for v, b in zip(x, (10.0, 30.0, 15.0, 75.0)):
                    n += 1
                    on += abs(v - b) < 1e-6
    assert on / n > 0.75, (on, n)
    return {}


claim("R3-4", "Results 3", "S4.1/matrix_results.json",
      "Most of these limits lay at the edge of the range we searched, 10--30 °C and 15%--75% RH (Table S7).",
      "这些限值大多落在我们搜索范围的边界上，即 10--30 °C 和 15%--75% RH（表 S7）。", _edge)
claim("R3-5", "Results 3", S2,
      "static limits met the ageing limit that every relaxed standard failed. They used <<lo>>%--<<hi>>% less electricity than the fixed set point.",
      "静态范围达到了所有放宽标准都没有达到的老化限值，用电比固定设定值少 <<lo>>%--<<hi>>%。",
      lambda D: (ensure(all(D["six_cities"][c]["static"][p]["lm"] >= 0.75 for c in P.HOT for p in P.PAIR)), span(static_saving(D, P.HOT, "fixed")))[1])


def _against_relaxed(D: dict) -> dict:
    best = max((D["six_cities"][c]["static"][p]["saving_pct"][s], c) for c in P.HOT for p in P.PAIR for s in RELAXED)
    worst = min((D["six_cities"][c]["static"][p]["saving_pct"][s], c) for c in P.HOT for p in P.PAIR for s in RELAXED)
    assert best[1] == "guangzhou" and worst[1] == "singapore" and worst[0] < 0
    return {"a": r(best[0]), "b": r(worst[0], 1)}


claim("R3-6", "Results 3", S1,
      "Against the relaxed standards the result was mixed, from <<a>>% less in Guangzhou to <<b>>% more in Singapore.",
      "与放宽的标准相比，结果有好有坏：在广州少用 <<a>>%，在新加坡多用 <<b>>%。", _against_relaxed)
claim("R3-7", "Results 3", "S4.5/g3_results.json",
      "This reheat took <<lo>>%--<<hi>>% of the electricity under the relaxed standards.", "在放宽的标准下，这部分再热占用电的 <<lo>>%--<<hi>>%。",
      lambda D: span([D["six_cities"][c]["standards"][s]["reheat_share_pct"] for c in P.HOT for s in RELAXED]))


def _cooler(D: dict) -> dict:
    R = D["room_conditions"]
    assert all(abs(R[f"{c}|a1"]["rh_mean"] - R[f"{c}|static_{p}"]["rh_mean"]) < 5 for c in P.HOT for p in P.PAIR)
    return span([R[f"{c}|a1"]["t_mean"] - R[f"{c}|static_{p}"]["t_mean"] for c in P.HOT for p in P.PAIR])


claim("R3-8", "Results 3", "S5.3/room_conditions.json",
      "Static limits kept the rooms about <<lo>>--<<hi>> °C cooler than class A1 at a similar RH (Figure S1 and Table S3).",
      "静态范围让房间比 A1 级低约 <<lo>>--<<hi>> °C，而 RH 相近（图 S1 和表 S3）。", _cooler)
claim("R3-9", "Results 3", S2,
      "Normal cooling then removed most of the moisture, and reheat fell to <<lo>>%--<<hi>>%.", "这样，正常制冷就能带走大部分水分，再热降到 <<lo>>%--<<hi>>%。",
      lambda D: span([D["six_cities"][c]["static"][p]["reheat_share_pct"] for c in P.HOT for p in P.PAIR]))
claim("R3-10", "Results 3", S1,
      "Without over-cooling and reheat, static limits would use <<lo>>%--<<hi>>% more electricity than the relaxed standards (Table S8).",
      "如果不计过冷和再热，静态范围的用电会比放宽的标准多 <<lo>>%--<<hi>>%（表 S8）。",
      lambda D: (ensure(all(x < 0 for x in static_saving(D, P.HOT, RELAXED, key="saving_no_reheat_pct"))), span(static_saving(D, P.HOT, RELAXED, key="saving_no_reheat_pct")))[1])
OTHER = ("wooden_sculpture", "mixed_organic")
claim("R3-11", "Results 3", "S4.6/s46_future_climate_results.json",
      "Static limits for wooden sculpture and mixed collections used <<a>>%--<<b>>% less electricity than the fixed set point in the cool and dry cities and <<c>>%--<<d>>% less in the hot, humid ones.",
      "与固定设定值相比，木雕和混合藏品的静态范围在凉爽和干燥的城市少用电 <<a>>%--<<b>>%，在湿热城市少用 <<c>>%--<<d>>%。",
      lambda D: (lambda a, b: {"a": a["lo"], "b": a["hi"], "c": b["lo"], "d": b["hi"]})(
          span(static_saving(D, P.COOL, "fixed", OTHER)), span(static_saving(D, P.HOT, "fixed", OTHER))))
claim("R3-12", "Results 3", "S5.3/room_conditions.json",
      "Keeping the air below 42% RH for bronze used <<lo>>%--<<hi>>% more electricity than the fixed set point in the hot, humid cities, and the fixed set point itself would not protect bronze.",
      "为青铜把空气保持在 42% RH 以下，在湿热城市比固定设定值多用电 <<lo>>%--<<hi>>%，而固定设定值本身也保护不了青铜。",
      lambda D: (ensure(all(D["bronze"][c]["saving_vs_fixed_pct"] < 0 and D["bronze"][c]["fixed_hours_over_42_pct"] > 5 and D["bronze"][c]["hours_over_42_pct"] <= 5 for c in P.HOT)),
                 span([D["bronze"][c]["saving_vs_fixed_pct"] for c in P.HOT]))[1])

# ---------------------------------------------------------------- Results 4: dynamic control
claim("R4-1", "Results 4", S2,
      "foresight saved a further <<lo>>%--<<hi>>% in the hot, humid cities (Figure 5A and Table S10). The saving was at least 5% in <<m>> of <<n>> combinations of city, building and collection.",
      "预见控制在湿热城市又省了 <<lo>>%--<<hi>>%（图 5A 和表 S10）。在城市、建筑和藏品的 <<n>> 种组合中，有 <<m>> 种至少节省 5%。",
      lambda D: (lambda s: {"lo": r(s["foresight_min_pct"]), "hi": r(s["foresight_max_pct"]), "m": s["foresight_ge5"], "n": s["n_groups"]})(D["dynamic_control"]["summary"]))
claim("R4-2", "Results 4", "S4.5/g3_results.json",
      "In the modern building in Amsterdam, Chicago and Golden it was zero.", "在阿姆斯特丹、芝加哥和戈尔登的现代建筑中，节省为零。",
      lambda D: ensure(all(abs(P.load("S4.5/g3_results.json")["module2_f4_m3_refinement"][f"{c}__modern__{p}"]["final_vs_f6_b_pct"]) < 0.05 for c in P.COOL for p in P.PAIR)))
CASES6 = [(c, p) for c in P.HOT for p in P.PAIR]
claim("R4-3", "Results 4", S2,
      "Forecast-based control used <<lo>>%--<<hi>>% less electricity than static limits (Figure 5B and Table 2). All <<n>> trained controllers kept damage and comfort within limits.",
      "预报控制的用电比静态范围少 <<lo>>%--<<hi>>%（图 5B 和表 2）。训练出的 <<n>> 个控制器都把损伤和舒适度保持在限值以内。",
      lambda D: {**span([case(D, c, p)["forecast_saving_pct"]["mean"] for c, p in CASES6]), "n": sum(int(str(case(D, c, p)["seeds_within_limits"]).split("/")[0]) for c, p in CASES6)})
claim("R4-4", "Results 4", S2,
      "On average they achieved <<m>>% of the foresight saving (95% confidence interval [CI] <<lo>>%--<<hi>>%), but only <<a>>% and <<b>>% in Singapore.",
      "平均来看，它们实现了预见控制所节省电量的 <<m>>%（95% 置信区间 [CI] <<lo>>%--<<hi>>%），但在新加坡只有 <<a>>% 和 <<b>>%。",
      lambda D: (lambda s: {"m": r(s["mean"]), "lo": r(s["ci95_lo"]), "hi": r(s["ci95_hi"]), "a": r(case(D, "singapore", "panel_painting")["forecast_share_pct"]["mean"]),
                            "b": r(case(D, "singapore", "paper")["forecast_share_pct"]["mean"])})(D["dynamic_control"]["summary"]["share_orig"]))
claim("R4-5", "Results 4", S2,
      "The average is <<a>>% if the best available foresight plan is the benchmark, and <<b>>% if reheat is ignored (Table S11).",
      "如果以现有最好的预见方案为基准，平均值为 <<a>>%；如果不计再热，则为 <<b>>%（表 S11）。",
      lambda D: {"a": r(D["dynamic_control"]["summary"]["share_orig_selected"]["mean"]), "b": r(D["dynamic_control"]["summary"]["share_orig_no_reheat"]["mean"])})
claim("R4-6", "Results 4", S2,
      "On recent weather in Guangzhou and Tampa, the same controllers achieved <<m>>% (95% CI <<lo>>%--<<hi>>%) without retraining.",
      "换到广州和坦帕的近年气象，同一批控制器不经重新训练就实现了 <<m>>%（95% CI <<lo>>%--<<hi>>%）。",
      lambda D: (lambda s: {"m": r(s["mean"]), "lo": r(s["ci95_lo"]), "hi": r(s["ci95_hi"])})(D["dynamic_control"]["summary"]["share_recent"]))
claim("R4-7", "Results 4", S2,
      "Safe reinforcement learning, which learns by trial and error, used <<lo>>%--<<hi>>% more electricity than static limits.",
      "安全强化学习靠反复试错来学习，用电比静态范围多 <<lo>>%--<<hi>>%。",
      lambda D: (ensure(all(case(D, c, p)["learning_saving_pct"] < 0 for c, p in CASES6)), span([case(D, c, p)["learning_saving_pct"] for c, p in CASES6]))[1])
claim("R4-8", "Results 4", "S4.4/sensitivity_results.json",
      "Foresight still saved <<a>>%--<<b>>% for panel paintings and <<c>>%--<<d>>% for paper, compared before reheat. In the tests repeated in Amsterdam, it never exceeded 0.2%.",
      "在不计再热的比较中，预见控制对板面画仍节省 <<a>>%--<<b>>%，对纸本节省 <<c>>%--<<d>>%。在阿姆斯特丹重复的测试中，节省从未超过 0.2%。",
      lambda D: (ensure(all(v["max_pct"] < 0.2 for v in D["sensitivity"]["amsterdam"].values())),
                 (lambda a, b: {"a": a["lo"], "b": a["hi"], "c": b["lo"], "d": b["hi"]})(*[span([x[p]["saving_pct"] for x in D["sensitivity"]["tampa"] if x.get(p)]) for p in P.PAIR]))[1])
claim("R4-9", "Results 4", "S4.5/g3_results.json",
      "Foresight plans saved <<lo>>%--<<hi>>% for them in all six cities under the design weather (Table S9).",
      "在设计气象下，预见方案在六个城市都为它们节省了 <<lo>>%--<<hi>>%（表 S9）。",
      lambda D: {"lo": r(D["sculpture_mixed"]["summary"]["min_pct"]), "hi": r(D["sculpture_mixed"]["summary"]["max_pct"])})
claim("R4-10", "Results 4", "S4.5/g3_results.json",
      "each sculpture plan broke a damage or comfort limit when we replayed it on recent weather.",
      "把木雕的方案放到近年气象下回放时，每一个都突破了某项损伤或舒适限值。",
      lambda D: ensure(all(D["sculpture_mixed"]["cities"][c]["wooden_sculpture"]["recent"]["viol"] > P.VIOL_TOL
                           or D["sculpture_mixed"]["cities"][c]["wooden_sculpture"]["recent"]["comfort_pct"] < 99.95 for c in P.CITIES)))

# ---------------------------------------------------------------- Results 5: tariffs
S43 = "S4.3b/flexibility_reheat_results.json"
claim("R5-1", "Results 5", S43,
      "In Tampa, the controllers used <<a>>% less on-peak electricity than static limits for panel paintings and <<b>>% less for paper, and the bills fell by <<c>>% and <<d>>%.",
      "在坦帕，与静态范围相比，控制器的峰段用电对板面画减少 <<a>>%，对纸本减少 <<b>>%，电费分别下降 <<c>>% 和 <<d>>%。",
      lambda D: dict(zip("abcd", [r(flex(D, "tampa", p, "causal|cost_gst", m)["mean"]) for m in ("on_peak_kwh_m2", "tou_bill_per_m2") for p in P.PAIR])))
claim("R5-2", "Results 5", S43,
      "In Guangzhou the bills fell by <<a>>% and <<b>>%, although total electricity rose by <<c>>%--<<d>>%.",
      "在广州，电费分别下降 <<a>>% 和 <<b>>%，但总用电增加了 <<c>>%--<<d>>%。",
      lambda D: (lambda e: (ensure(all(x < 0 for x in e)), {"a": r(flex(D, "guangzhou", "panel_painting", "causal|cost_gd", "tou_bill_per_m2")["mean"]),
                 "b": r(flex(D, "guangzhou", "paper", "causal|cost_gd", "tou_bill_per_m2")["mean"]), "c": span(e)["lo"], "d": span(e)["hi"]})[1])(
          [flex(D, "guangzhou", p, "causal|cost_gd", "eui_kwh_m2")["mean"] for p in P.PAIR]))


def _gz_ci(D: dict) -> dict:
    x = flex(D, "guangzhou", "panel_painting", "causal|cost_gd", "tou_bill_per_m2")
    return {"lo": r(x["ci95_low"]), "hi": r(x["ci95_high"])}


claim("R5-3", "Results 5", S43,
      "The Guangzhou result for panel paintings varied widely between training runs (95% CI <<lo>>%--<<hi>>%).",
      "广州板面画的结果在各次训练之间差别很大（95% CI <<lo>>%--<<hi>>%）。", _gz_ci)


def _demand(D: dict) -> dict:
    s = {k: [flex(D, "tampa", p, f"causal|{k}", "demand_bill_per_m2")["mean"] for p in P.PAIR] for k in ("energy", "cost_gst", "cost_gsdt", "carbon_oge")}
    assert all(x > 0 for x in s["cost_gsdt"]) and all(min(v) < 0 for k, v in s.items() if k != "cost_gsdt")
    return {"a": r(s["cost_gsdt"][0]), "b": r(s["cost_gsdt"][1])}


claim("R5-4", "Results 5", S43,
      "only controllers trained on that tariff lowered the bill for both collections, by <<a>>% and <<b>>%.",
      "只有按这种电价训练的控制器能让两类藏品的电费都下降，降幅为 <<a>>% 和 <<b>>%。", _demand)
claim("R5-5", "Results 5", S43,
      "Training on hourly grid emissions cut them by <<a>>% for panel paintings, compared with <<b>>% after training on electricity alone.",
      "按电网逐时碳排放训练，板面画的排放减少 <<a>>%，而只按用电训练时减少 <<b>>%。",
      lambda D: {"a": r(flex(D, "tampa", "panel_painting", "causal|carbon_oge", "co2e_kg_per_m2")["mean"]), "b": r(flex(D, "tampa", "panel_painting", "causal|energy", "co2e_kg_per_m2")["mean"])})

# ---------------------------------------------------------------- Results 6: constant-airflow units
S45B, S45C = "S4.5b/s45b_coolreheat_results.json", "S4.5c/s45c_heating_floor_results.json"


def _caf(D: dict, key: str) -> list[float]:
    return [D["constant_airflow"]["panel_painting"][c][key] for c in P.HOT]


claim("R6-1", "Results 6", S45B,
      "the foresight plans used <<a>>%--<<b>>% more electricity than static limits, and forecast-based control used <<c>>%--<<d>>% more (Figure 7A and Table S14). Blending the foresight plan with static limits recovered at most <<e>>%.",
      "预见方案的用电比静态范围多 <<a>>%--<<b>>%，预报控制多 <<c>>%--<<d>>%（图 7A 和表 S14）。把预见方案与静态范围混合，最多只能挽回 <<e>>%。",
      lambda D: (ensure(all(x < 0 for k in ("foresight_replay_vs_static_pct", "forecast_vs_static_pct") for x in _caf(D, k))),
                 (lambda a, b: {"a": a["lo"], "b": a["hi"], "c": b["lo"], "d": b["hi"], "e": r(max(_caf(D, "best_blend_vs_static_pct")), 1)})(
                     span(_caf(D, "foresight_replay_vs_static_pct")), span(_caf(D, "forecast_vs_static_pct"))))[1])
claim("R6-1b", "Results 6", S45B + ", " + S45C,
      "The dynamic plans for paper also used more electricity than static limits (Table S15).", "纸本的动态方案同样比静态范围更费电（表 S15）。",
      lambda D: ensure(all(a[k]["eui"] > v["eui"] for a in D["constant_airflow"]["paper"].values() for k in ("foresight", "forecast")
                           for t, v in a["sweep"].items() if int(t) in (10, 17))))
claim("R6-2", "Results 6", S45B,
      "For panel paintings they used <<lo>>%--<<hi>>% less electricity than the fixed set point on the same units.",
      "对板面画，在同样的机组上，静态范围比固定设定值少用电 <<lo>>%--<<hi>>%。", lambda D: span(_caf(D, "static_vs_fixed_pct")))


def _floor(D: dict) -> dict:
    A = D["constant_airflow"]["paper"]
    assert D["constant_airflow"]["shared_floor_c"] == 17.0
    at = lambda c, t: next(v for k, v in A[c]["sweep"].items() if int(k) == t)  # noqa: E731
    assert all(at(c, 10)["mould"] > 1 and at(c, 17)["mould"] <= 0.10 and at(c, 17)["viol"] <= P.VIOL_TOL for c in P.HOT)
    d = [100 * (at(c, 17)["eui"] / at(c, 10)["eui"] - 1) for c in P.HOT]
    assert min(d) < 0 < max(d)
    return {"a": r(min(d)), "b": r(max(d))}


claim("R6-3", "Results 6", S45C,
      "Raising this heating limit to 17 °C kept mould within its limit and changed electricity by $-$<<a>>% to $+$<<b>>% (Figure 7C and Table S15).",
      "把这个供暖下限提高到 17 °C，霉变就保持在限值以内，用电变化为 $-$<<a>>% 到 $+$<<b>>%（图 7C 和表 S15）。", _floor)
claim("R6-4", "Results 6", S45C,
      "The saving over the fixed set point was <<lo>>%--<<hi>>%, on both design and recent weather.",
      "无论在设计气象还是近年气象下，都比固定设定值节省 <<lo>>%--<<hi>>%。",
      lambda D: (ensure(all(D["constant_airflow"]["paper"][c]["recent"]["shared_floor"]["viol"] <= P.VIOL_TOL for c in P.HOT)),
                 span([D["constant_airflow"]["paper"][c]["saving_17c_pct"][w] for c in P.HOT for w in ("orig", "recent")]))[1])

# ---------------------------------------------------------------- Results 7: other weather
S46 = "S4.6/s46_future_climate_results.json"
claim("R7-1", "Results 7", f"S4.4/sensitivity_results.json, {S46}",
      "On recent weather, <<a>> of <<n>> combinations of city and collection exceeded a damage limit, and in 2050 <<b>> of <<n>> did so under both pathways (Table S16).",
      "在近年气象下，城市和藏品的 <<n>> 种组合中有 <<a>> 种超过了某项损伤限值；到 2050 年，两种路径下 <<n>> 种中都有 <<b>> 种超限（表 S16）。",
      lambda D: (lambda t: (ensure(t["n_over"]["ssp245"] == t["n_over"]["ssp585"]), {"a": t["n_over"]["recent"], "b": t["n_over"]["ssp245"], "n": t["n_cells"]})[1])(D["transfer"]))


def _why(D: dict) -> dict:
    for k, v in D["transfer"]["cells"].items():
        city = k.split("__")[0]
        for sc in ("ssp245", "ssp585"):
            x = v[sc]
            over = x["viol"] > P.VIOL_TOL
            if city == "singapore":
                assert not over and v["recent"]["viol"] <= P.VIOL_TOL
            elif over and city in P.HOT:
                assert x["lm"] < 0.75
            elif over:
                assert x["strain"] > 0.80 and x["lm"] >= 0.75
    return {}


claim("R7-2", "Results 7", S46,
      "By 2050, objects aged too fast in Guangzhou and Tampa, whereas wood strain was too high in the cool and dry cities. All limits set for Singapore held.",
      "到 2050 年，广州和坦帕的文物老化过快，而凉爽和干燥城市的木材应变过大。为新加坡设定的范围全部有效。", _why)


def _reset(D: dict) -> dict:
    T = D["transfer"]["cells"]
    assert D["transfer"]["n_reset_ok"] == {"ssp245": 24, "ssp585": 24}
    d = [100 * (T[f"{c}__{p}"][sc]["reset_eui"] / T[f"{c}__{p}"][sc]["eui"] - 1) for c in P.CITIES for p in P.PAIR for sc in ("ssp245", "ssp585")]
    return {"x": r(max(abs(v) for v in d))}


claim("R7-3", "Results 7", S46,
      "For panel paintings and paper, resetting changed electricity use by about <<x>>% at most.", "对板面画和纸本，重设对用电的影响最多约 <<x>>%。", _reset)


def _warm(D: dict) -> dict:
    T = D["transfer"]["cells"]
    q = lambda cs: span([100 * (T[f"{c}__{p}"][sc]["reset_eui"] / T[f"{c}__{p}"]["present_eui"] - 1) for c in cs for p in P.PAIR for sc in ("ssp245", "ssp585")])  # noqa: E731
    a, b = q(P.HOT), q(P.COOL)
    return {"a": a["lo"], "b": a["hi"], "c": b["lo"], "d": b["hi"]}


claim("R7-4", "Results 7", S46,
      "with reset limits, electricity use for these two collections rose by <<a>>%--<<b>>% in the hot, humid cities and by <<c>>%--<<d>>% elsewhere (Table S17).",
      "重设范围以后，这两类藏品的用电在湿热城市上升 <<a>>%--<<b>>%，在其他城市上升 <<c>>%--<<d>>%（表 S17）。", _warm)
claim("R7-5", "Results 7", S46,
      "Without retraining, <<a>> of <<b>> controllers stayed within limits in 2050, whereas the unchanged static limits failed in <<c>> of the same <<d>> cases.",
      "不经重新训练，<<b>> 个控制器中有 <<a>> 个在 2050 年仍保持在限值以内；而在同样的 <<d>> 种情况中，不作改动的静态范围有 <<c>> 种失效。",
      lambda D: {"a": D["transfer"]["forecast_seeds_ok"], "b": D["transfer"]["forecast_seeds_total"],
                 "c": sum(D["transfer"]["cells"][f"{c}__{p}"][sc]["viol"] > P.VIOL_TOL for c in P.HOT for p in P.PAIR for sc in ("ssp245", "ssp585")),
                 "d": 2 * len(CASES6)})

# ---------------------------------------------------------------- Discussion
claim("D-1", "Discussion", "S3.1/baseline_results.json",
      "our simulated savings for Amsterdam agree with published simulations to within about <<x>> percentage points (Table S18)",
      "我们对阿姆斯特丹算出的节能幅度与已发表的模拟结果相差不超过约 <<x>> 个百分点（表 S18）",
      lambda D: {"x": r(D["kramer_vs_floating"]["amsterdam_max_difference_pp"])})


def _where(D: dict) -> dict:
    a = span([case(D, c, p)["forecast_saving_pct"]["mean"] for c in ("guangzhou", "tampa") for p in P.PAIR])
    s = {r(case(D, "singapore", p)["forecast_saving_pct"]["mean"]) for p in P.PAIR}
    assert len(s) == 1
    return {**a, "s": s.pop()}


claim("D-2", "Discussion", S2,
      "forecast-based control can add <<lo>>%--<<hi>>% in Guangzhou and Tampa but only about <<s>>% in Singapore.",
      "预报控制在广州和坦帕能再省 <<lo>>%--<<hi>>%，在新加坡只有约 <<s>>%。", _where)


def _strict(D: dict) -> dict:
    t = {x["level"]: x for x in D["sensitivity"]["tampa"] if x["test"] == "damage_limits"}
    v = {r(100 * (t["stricter_20pct"][p]["static_eui"] / t["nominal"][p]["static_eui"] - 1)) for p in P.PAIR}
    assert len(v) == 1
    return {"x": v.pop()}


claim("D-3", "Limitations", "S4.4/sensitivity_results.json",
      "Limits made 20% stricter, for example 0.90 for ageing, would raise the electricity use of static limits in Tampa by <<x>>%.",
      "如果把各项限值收紧 20%（例如老化限值提高到 0.90），坦帕静态范围的用电会增加 <<x>>%。", _strict)

# ---------------------------------------------------------------- STAR Methods
claim("M-1", "STAR Methods", "S1.3/validation_metrics.json",
      "The model then passed <<a>> of <<b>> tests with other cities and set points (Figure S3).",
      "模型通过了 <<b>> 项测试中的 <<a>> 项，这些测试采用别的城市和设定值（图 S3）。",
      lambda D: {"a": D["surrogate_validation"]["n_passed"], "b": D["surrogate_validation"]["n"]})
claim("M-2", "STAR Methods", S2,
      "This audit lowered the electricity use of static limits in <<a>> of <<b>> cases.", "这次复核在 <<b>> 种情况中降低了 <<a>> 种的静态范围用电。",
      lambda D: {"a": D["dynamic_control"]["summary"]["n_static_improved"], "b": D["dynamic_control"]["summary"]["n_groups"]})
claim("M-3", "STAR Methods", "S2.4/real_traces_summary.json",
      "Three intermittent records from Medellín were left out, which gives <<a>> of <<b>> records.", "麦德林有三条断续的记录没有采用，因此从 <<b>> 条中得到 <<a>> 条。",
      lambda D: (lambda f: (ensure(f["medellin_all"]["n"] - f["medellin_storage"]["n"] == 3),
                            {"a": sum(f[g]["n"] for g in GROUPS), "b": sum(f[g]["n"] for g in GROUPS) + 3})[1])(D["field_traces"]))


def main() -> None:
    rows = ["# 论文数字与结论核对清单", "",
            "> 由 `scripts/v2/paper/claims.py` 生成，不要手改。正文每条带数字或依赖数据的结论都列在这里：数值从结果文件重新计算，"
            "再由 `scripts/v2/paper/check_manuscript.py` 逐条比对中英文正文。图和表由同一份数据表（`scripts/v2/paper/paper_data.py`）直接生成。",
            "> 结果文件路径都在 `results_summary/` 下。",
            "> `S4.4` 中跨年份、渗透深度模型和空气渗透三个模块的回放沿用了修复前的缓存；复查确认默认建筑模型没有变化，结果可以采用（PR #26 审查记录）。", "",
            f"共 {len(CLAIMS)} 条。", "", "| 编号 | 位置 | 中文正文 | 英文正文 | 结果文件 |", "|---|---|---|---|---|"]
    for c in CLAIMS:
        rows.append("| " + " | ".join([c["id"], c["where"], fill(c, "zh").replace("|", "\\|"), fill(c, "en").replace("|", "\\|"), "<br>".join(f"`{s.strip()}`" for s in c["source"].split(","))]) + " |")
    OUT.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(CLAIMS)} claims -> {OUT.relative_to(ROOT)}")
    for i, x in NEAR_HALF:
        print(f"  close to a rounding boundary: {i}: {x}")


if __name__ == "__main__":
    main()
