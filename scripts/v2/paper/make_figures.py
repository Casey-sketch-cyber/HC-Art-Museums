#!/usr/bin/env python3
"""Data figures (Figures 2-8 and S1-S3) of the iScience manuscript, in English and Chinese.

All values come from ``paper_data.build()``, ``results_summary/S5.3/fig3_example_trace.json`` and, for
Figure S1, ``results_summary/S5.3/room_conditions.json``.
Figure 1 and the graphical abstract are drawn by hand as SVG (``paper/iscience/figures/src``).

    python scripts/v2/paper/make_figures.py [--lang en zh] [--only 2 5 S1]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.v2.paper import paper_data as P  # noqa: E402

FIG_DIR = ROOT / "paper/iscience/figures"
MM = 1 / 25.4
W = 174 * MM  # Cell Press two-column width

# Colour = family of control, the same in every figure.
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
GRAY, GRAY_L = "#8c8c8c", "#d3d3d3"
ORANGE, ORANGE_L = "#f47230", "#fbcbb2"
BLUE, BLUE_L, BLUE_D = "#257de0", "#b6d5f8", "#0f4a96"
AQUA, AQUA_L = "#00b894", "#a6e6d8"
# Objects (Figure 3 only): one violet ramp from fast to slow response.
VIO_L, VIO, VIO_D = "#a99bf0", "#6d55d8", "#33208a"

EN = dict(
    singapore="Singapore", guangzhou="Guangzhou", tampa="Tampa", amsterdam="Amsterdam", chicago="Chicago", golden="Golden",
    panel_painting="Panel paintings", paper="Paper", wooden_sculpture="Wooden sculpture", mixed_organic="Mixed collection",
    hot="Hot and humid", cool="Cool or dry",
    fixed="Fixed 21 °C, 50% RH", a1="ASHRAE class A1", bizot="Bizot protocol", kramer="Kramer's algorithm",
    static="Static limits (damage-based)", static_panel="Static limits, panel paintings", static_paper="Static limits, paper",
    lm="Lifetime multiplier (1 = 20 °C, 50% RH; higher is better)", limit075="Limit 0.75", too_fast="ages too fast",
    air_rh="Relative humidity (%)", weeks="Week", measured="Room air (measured)", sc_s="Wooden sculpture, surface (calculated)",
    pp_s="Panel painting, surface (calculated)", pp_b="Panel painting, interior (calculated)",
    share="Share of the daily humidity swing in room air (%)",
    l1="Sculpture, surface", l2="Panel, surface", l3="Panel, interior", l4="Furniture, interior",
    vg="Vienna, galleries (175)", vb="Vienna, basement (22)", d1="Denmark, general stores (8)", d2="Denmark, dry stores (3)",
    s1="Salta, rooms (20)", s2="Salta, display cases (5)", s3="Salta, exterior and gallery (4)", m1="Medellín, stores (9)",
    eui="Annual electricity (kWh/m²)", base="Dark: without over-cooling and reheat", extra="Light: added by over-cooling and reheat",
    fails="Fails the ageing limit for panel paintings and paper",
    saving="Electricity saved relative to the static limits (%)", hist="Historic building", retro="Retrofitted building", mod="Modern building",
    foresight="Foresight control (benchmark)", forecast="Forecast-based control", learning="Safe reinforcement learning",
    hour="Hour of day", load="Mean load, April–October (W/m²)", onpeak="On-peak (weekdays)",
    f_energy="Forecast-based, trained for electricity", f_price="Forecast-based, trained for price",
    m_eui="Annual electricity", m_bill="Time-of-use bill", m_onpeak="On-peak electricity", m_demand="Reduction in the demand-tariff bill (%)", not_trained="Not trained: no saving to capture",
    reduction="Reduction relative to the static limits (%)",
    t_energy="Trained for electricity", t_price="Trained for time-of-use price", t_demand="Trained for demand tariff",
    vav="Variable-airflow system", cav="Constant-airflow unit", change="Electricity saved relative to the static limits (%)",
    floor="Heating limit after closing (°C)", mould="Mould progress (1 = germination)", mould_lim="Limit 0.10",
    recent="Recent weather", y45="2050, SSP2-4.5", y85="2050, SSP5-8.5", ok="within limits", ageing="ageing", strain="strain",
    cell_ok="Within all limits", cell_age="Ageing limit missed (lifetime multiplier below 0.75)", cell_str="Strain limit missed (above 0.80 of yield)",
    filled="Filled: within all limits", open="Open: mould limit missed",
    T5a="Foresight control in three buildings", T5b="Three controllers in the modern building",
    T6a="Tampa, panel paintings", T6b="Tampa, demand tariff", T6c="Control trained for the time-of-use price",
    T7a="Panel paintings", T7b="Paper: mould", T7c="Paper: electricity",
    t_room="Room temperature (°C)", outdoor="Outdoor air", open_h="Opening hours", days=("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
    st_panel="Static limits, panel paintings", save_f4="Foresight saving (%)", ref_case="Reference (EnergyPlus)", in_ep="EnergyPlus", in_fast="Fast model",
    tests=("Damage limits ±20%", "Object response time ×0.5–2", "Air leakage 0.11–1.00 per hour", "Insulation, modern to historic", "Moisture storage ×0.1–2",
           "Moisture time constant 0.5–24 h", "Internal heat ×0.5–2", "Moisture model"),
    ep_eui="EnergyPlus (kWh/m²)", fast_eui="Fast model (kWh/m²)", cv="Hourly error of the load (%)", rh_err="Hourly error of RH (points)", nyc="New York",
    seen="Fitted (New York)", unseen="Not seen before", TS3a="Annual electricity", TS3b="Load", TS3c="Humidity",
)
ZH = dict(
    singapore="新加坡", guangzhou="广州", tampa="坦帕", amsterdam="阿姆斯特丹", chicago="芝加哥", golden="戈尔登",
    panel_painting="板面画", paper="纸本", wooden_sculpture="木雕", mixed_organic="混合藏品",
    hot="湿热", cool="凉爽或干燥",
    fixed="固定 21 °C、50% RH", a1="ASHRAE A1 级", bizot="Bizot 协议", kramer="Kramer 算法",
    static="静态范围（按损伤定）", static_panel="静态范围，板面画", static_paper="静态范围，纸本",
    lm="寿命倍数（1 = 20 °C、50% RH；越高越好）", limit075="限值 0.75", too_fast="老化过快",
    air_rh="相对湿度（%）", weeks="周", measured="室内空气（实测）", sc_s="木雕表层（计算）",
    pp_s="板面画表层（计算）", pp_b="板面画内部（计算）",
    share="占室内空气湿度日波动的比例（%）",
    l1="木雕，表层", l2="板面画，表层", l3="板面画，内部", l4="家具，内部",
    vg="维也纳，展厅（175）", vb="维也纳，地下室（22）", d1="丹麦，普通库房（8）", d2="丹麦，干燥库房（3）",
    s1="萨尔塔，房间（20）", s2="萨尔塔，展柜（5）", s3="萨尔塔，室外和回廊（4）", m1="麦德林，库房（9）",
    eui="年用电（kWh/m²）", base="深色：不计过冷和再热", extra="浅色：过冷和再热增加的部分",
    fails="板面画和纸本都达不到老化限值",
    saving="相对静态范围节省的用电（%）", hist="历史建筑", retro="改造建筑", mod="现代建筑",
    foresight="全年预见控制（参照）", forecast="预报控制", learning="安全强化学习",
    hour="时刻", load="4–10 月平均负荷（W/m²）", onpeak="峰段（工作日）",
    f_energy="预报控制，按用电训练", f_price="预报控制，按电价训练",
    m_eui="年用电", m_bill="分时电费", m_onpeak="峰段用电", m_demand="需量电费的降幅（%）", not_trained="未训练：没有可争取的节能",
    reduction="相对静态范围的降幅（%）",
    t_energy="按用电训练", t_price="按分时电价训练", t_demand="按需量电价训练",
    vav="变风量系统", cav="定风量机组", change="相对静态范围节省的用电（%）",
    floor="闭馆后的供暖下限（°C）", mould="霉变进度（1 = 萌发）", mould_lim="限值 0.10",
    recent="近年气象", y45="2050 年，SSP2-4.5", y85="2050 年，SSP5-8.5", ok="达标", ageing="老化", strain="应变",
    cell_ok="所有限值都达标", cell_age="老化超限（寿命倍数低于 0.75）", cell_str="应变超限（高于屈服应变的 0.80）",
    filled="实心：全部达标", open="空心：霉变超限",
    T5a="三种建筑中的全年预见控制", T5b="现代建筑中的三种控制器",
    T6a="坦帕，板面画", T6b="坦帕，需量电价", T6c="按分时电价训练的控制",
    T7a="板面画", T7b="纸本：霉变", T7c="纸本：用电",
    t_room="室温（°C）", outdoor="室外空气", open_h="开馆时段", days=("周一", "周二", "周三", "周四", "周五", "周六", "周日"),
    st_panel="静态范围，板面画", save_f4="预见控制的降幅（%）", ref_case="基准（EnergyPlus）", in_ep="EnergyPlus", in_fast="快速模型",
    tests=("损伤限值 ±20%", "文物响应时间 0.5–2 倍", "空气渗透 0.11–1.00 次/h", "保温，现代到历史", "湿缓冲容量 0.1–2 倍", "湿缓冲时间常数 0.5–24 h", "室内发热 0.5–2 倍", "湿模型"),
    ep_eui="EnergyPlus（kWh/m²）", fast_eui="快速模型（kWh/m²）", cv="负荷的逐时误差（%）", rh_err="RH 的逐时误差（百分点）", nyc="纽约",
    seen="拟合用（纽约）", unseen="未参与拟合", TS3a="年用电", TS3b="负荷", TS3c="湿度",
)
TXT = {"en": EN, "zh": ZH}


def style(lang: str) -> None:
    plt.rcParams.update({
        "font.family": ["Arial"] if lang == "en" else ["Microsoft YaHei", "Arial"],
        "font.size": 7, "axes.labelsize": 7, "axes.titlesize": 7.5, "xtick.labelsize": 6.5, "ytick.labelsize": 7,
        "legend.fontsize": 6.5, "axes.linewidth": 0.5, "axes.edgecolor": AXIS, "axes.labelcolor": INK2,
        "xtick.color": INK2, "ytick.color": INK, "xtick.major.width": 0.5, "ytick.major.width": 0.5,
        "xtick.major.size": 2, "ytick.major.size": 0, "axes.spines.top": False, "axes.spines.right": False,
        "grid.color": GRID, "grid.linewidth": 0.5, "axes.axisbelow": True, "text.color": INK, "legend.frameon": False,
        "legend.handletextpad": 0.5, "legend.columnspacing": 1.2, "legend.labelcolor": INK2,
        "pdf.fonttype": 42, "svg.fonttype": "none", "axes.unicode_minus": False if lang == "zh" else True,
        "figure.dpi": 150, "savefig.dpi": 300,
    })


def letter(ax, s: str, x: float = 0.0, y: float = 1.0, dx: float = -14, dy: float = 6, title: str = "") -> None:
    ax.annotate(s, (x, y), xycoords="axes fraction", xytext=(dx, dy), textcoords="offset points", fontsize=9, fontweight="bold", va="baseline", ha="left", color=INK)
    if title:
        ax.annotate(title, (x, y), xycoords="axes fraction", xytext=(dx + 11, dy), textcoords="offset points", fontsize=7.2, fontweight="bold", va="baseline", ha="left", color=INK)


def save(fig, name: str, lang: str) -> None:
    out = FIG_DIR / lang
    out.mkdir(parents=True, exist_ok=True)
    for ext in ("pdf", "svg"):
        meta = {"Date": None} if ext == "svg" else {"CreationDate": None, "ModDate": None}
        fig.savefig(out / f"{name}.{ext}", metadata=meta)
    plt.close(fig)
    print("saved", lang, name)


def ref_line(ax, x: float, label: str, *, axis: str = "x", at: float = 1.0, ha: str = "left", pad: float = 2) -> None:
    if axis == "x":
        ax.axvline(x, color=INK2, lw=0.9, dashes=(5, 3), zorder=1.5)
        ax.annotate(label, (x, at), xycoords=("data", "axes fraction"), xytext=(pad, 0), textcoords="offset points", fontsize=6.5, color=INK2, ha=ha, va="top")
    else:
        ax.axhline(x, color=INK2, lw=0.9, dashes=(5, 3), zorder=1.5)
        ax.annotate(label, (at, x), xycoords=("axes fraction", "data"), xytext=(0, pad), textcoords="offset points", fontsize=6.5, color=INK2, ha=ha, va="bottom")


# --------------------------------------------------------------------------- Figure 2
def fig2(D: dict, lang: str) -> None:
    t = TXT[lang]
    fig, axes = plt.subplots(1, 2, figsize=(W, 82 * MM), sharey=True)
    fig.subplots_adjust(left=0.115, right=0.985, top=0.835, bottom=0.135, wspace=0.07)
    ypos = {c: -i - (0.45 if i > 2 else 0) for i, c in enumerate(P.CITIES)}
    marks = (("fixed", GRAY, "s", 26), ("a1", ORANGE, "o", 26), ("bizot", ORANGE, "^", 30), ("kramer", ORANGE, "D", 21))
    for ax, obj, let in zip(axes, P.PAIR, "AB"):
        for c in P.CITIES:
            ax.axhspan(ypos[c] - 0.44, ypos[c] + 0.44, color="#ececec", alpha=0.45, lw=0, zorder=0.2)
            r = D["six_cities"][c]
            for n_, (k, col, m, s) in enumerate(marks):
                ax.scatter(r["standards"][k]["lm"][obj], ypos[c] + 0.32 - 0.16 * n_, marker=m, s=s, color=col, edgecolor="white", linewidth=0.5, zorder=3)
            ax.scatter(r["static"][obj]["lm"], ypos[c] - 0.32, marker="o", s=30, color=BLUE, edgecolor="white", linewidth=0.5, zorder=4)
        ref_line(ax, 0.75, t["limit075"], at=0.995, pad=3)
        ax.text(0.735, 0.995, t["too_fast"], transform=ax.get_xaxis_transform(), fontsize=6.5, color=INK2, ha="right", va="top")
        ax.set_xlim(0.3, 1.6)
        ax.set_ylim(min(ypos.values()) - 0.55, 0.98)
        ax.set_yticks([ypos[c] for c in P.CITIES], [t[c] for c in P.CITIES])
        ax.spines["left"].set_visible(False)
        ax.set_title(t[obj], loc="left", pad=4, fontweight="bold")
        letter(ax, let, dx=-12 if obj == "paper" else -54, dy=3)
    fig.supxlabel(t["lm"], fontsize=7, color=INK2, y=0.02)
    hs = [Line2D([], [], ls="", marker=m, color=col, markersize=4.8 if m != "D" else 4.2, label=t[k]) for k, col, m, _ in marks]
    hs.append(Line2D([], [], ls="", marker="o", color=BLUE, markersize=5.4, label=t["static"]))
    fig.legend(handles=hs, loc="upper center", ncol=5, bbox_to_anchor=(0.54, 1.0))
    save(fig, "Figure2", lang)


# --------------------------------------------------------------------------- Figure 3
def fig3(D: dict, lang: str) -> None:
    t = TXT[lang]
    ex = json.loads((ROOT / "results_summary/S5.3/fig3_example_trace.json").read_text(encoding="utf-8"))
    fig = plt.figure(figsize=(W, 112 * MM))
    ax = fig.add_axes([0.075, 0.615, 0.905, 0.29])
    x = np.arange(len(ex["air_rh"])) / 168.0
    series = (
        (ex["air_rh"], GRAY, 0.7, t["measured"]),
        (ex["objects"]["wooden_sculpture|surface"], VIO_L, 1.0, t["sc_s"]),
        (ex["objects"]["panel_painting|surface"], VIO, 1.4, t["pp_s"]),
        (ex["objects"]["panel_painting|bulk"], VIO_D, 1.7, t["pp_b"]),
    )
    for y, col, lw, lab in series:
        ax.plot(x, y, color=col, lw=lw, label=lab, solid_joinstyle="round")
    ax.set_xlim(0, x[-1])
    ax.set_xticks(np.arange(0, 6) + 0.5, [str(i) for i in range(1, 7)])
    for w in range(1, 6):
        ax.axvline(w, color=GRID, lw=0.5, zorder=0)
    ax.tick_params(axis="x", length=0)
    ax.set_xlabel(t["weeks"], labelpad=2)
    ax.set_ylabel(t["air_rh"])
    ax.yaxis.grid(True)
    ax.legend(loc="lower center", ncol=4, bbox_to_anchor=(0.5, 1.0), handlelength=1.6)
    letter(ax, "A", dx=-32, dy=5)

    F = D["field_traces"]
    groups = (("vienna_galleries", "vg"), ("vienna_basement", "vb"), ("denmark_basic", "d1"), ("denmark_dry", "d2"),
              ("salta_rooms", "s1"), ("salta_cases", "s2"), ("salta_exterior", "s3"), ("medellin_storage", "m1"))
    layers = (("wooden_sculpture", "surf", VIO_L, "l1"), ("panel_painting", "surf", VIO, "l2"),
              ("panel_painting", "bulk", VIO_D, "l3"), ("wooden_furniture", "bulk", GRAY, "l4"))
    left, width, gap = 0.205, 0.185, 0.013
    for i, (obj, lay, col, lab) in enumerate(layers):
        a = fig.add_axes([left + i * (width + gap), 0.095, width, 0.375])
        for j, (g, _) in enumerate(groups):
            s = F[g][obj][lay]
            a.plot([100 * s["min"], 100 * s["max"]], [-j, -j], color=col, lw=1.1, alpha=0.55, solid_capstyle="round")
            a.scatter(100 * s["median"], -j, s=24, color=col, edgecolor="white", linewidth=0.7, zorder=3)
        a.set_xlim(0, 103)
        a.set_ylim(-len(groups) + 0.4, 0.6)
        a.set_xticks([0, 50, 100])
        for tick, side in zip(a.get_xticklabels(), ("left", "center", "right")):  # keeps "100" and the next "0" apart
            tick.set_ha(side)
        a.xaxis.grid(True)
        a.spines["left"].set_visible(False)
        a.set_yticks([-j for j in range(len(groups))], [t[k] for _, k in groups] if i == 0 else [""] * len(groups))
        a.set_title(t[lab], loc="left", pad=3, fontsize=7)
        if i == 0:
            letter(a, "B", dx=-98, dy=2)
    fig.text(0.60, 0.012, t["share"], ha="center", fontsize=7, color=INK2)
    save(fig, "Figure3", lang)


# --------------------------------------------------------------------------- Figure 4
def fig4(D: dict, lang: str) -> None:
    t = TXT[lang]
    fig, axes = plt.subplots(2, 3, figsize=(W, 103 * MM), sharex=True, sharey=True)
    fig.subplots_adjust(left=0.198, right=0.985, top=0.855, bottom=0.085, wspace=0.07, hspace=0.24)
    rows = ("fixed", "a1", "bizot", "kramer", "static_panel", "static_paper")
    for ax, c in zip(axes.flat, P.CITIES):
        r = D["six_cities"][c]
        for j, k in enumerate(rows):
            y = -j - (0.35 if j > 3 else 0)
            if k.startswith("static"):
                s = r["static"]["panel_painting" if k == "static_panel" else "paper"]
                col, light, bad = BLUE, BLUE_L, False
            else:
                s = r["standards"][k]
                col, light = (GRAY, GRAY_L) if k == "fixed" else (ORANGE, ORANGE_L)
                bad = not (s["meets"]["panel_painting"] or s["meets"]["paper"])
            a, b = s["eui_no_reheat"], s["eui"]
            ax.barh(y, a, height=0.66, color=col, lw=0)
            ax.barh(y, b - a, left=a, height=0.66, color=light, edgecolor="white", linewidth=0.8)
            if bad:
                ax.scatter(b + 6.5, y, marker="x", s=15, color=INK, linewidth=1.1, zorder=4)
            if k.startswith("static"):
                ax.annotate(f"{b:.0f}", (b, y), xytext=(3, 0), textcoords="offset points", va="center", fontsize=6.5, color=INK)
        ax.set_title(t[c], loc="left", pad=3, fontweight="bold")
        ax.set_xlim(0, 190)
        ax.set_xticks([0, 50, 100, 150])
        ax.xaxis.grid(True)
        ax.spines["left"].set_color(AXIS)
        ax.set_yticks([-j - (0.35 if j > 3 else 0) for j in range(6)], [t[k] for k in rows])
    fig.supxlabel(t["eui"], fontsize=7, color=INK2, y=0.005, x=0.585)
    hs = [Patch(color=GRAY, label=t["base"]), Patch(color=GRAY_L, label=t["extra"]),
          Line2D([], [], ls="", marker="x", color=INK, markersize=4, markeredgewidth=1.1, label=t["fails"])]
    fig.legend(handles=hs, loc="upper center", ncol=3, bbox_to_anchor=(0.55, 1.0))
    fig.text(0.004, 0.895, t["hot"], fontsize=7.5, color=INK2, va="center")
    fig.text(0.004, 0.462, t["cool"], fontsize=7.5, color=INK2, va="center")
    save(fig, "Figure4", lang)


# --------------------------------------------------------------------------- Figure 5
def fig5(D: dict, lang: str) -> None:
    t = TXT[lang]
    X = D["dynamic_control"]
    fig, (a, b) = plt.subplots(1, 2, figsize=(W, 92 * MM), sharey=True, gridspec_kw={"width_ratios": [1.0, 1.12]})
    fig.subplots_adjust(left=0.198, right=0.985, top=0.815, bottom=0.11, wspace=0.06)
    ypos, labels, y = {}, [], 0.0
    for c in P.CITIES:
        for p in P.PAIR:
            ypos[(c, p)] = y
            labels.append(f"{t[c]}, {t[p].lower()}" if lang == "en" else f"{t[c]}，{t[p]}")
            y -= 1.0
        y -= 0.75 if c == P.HOT[-1] else 0.25
    mk = {"historic": "^", "retrofitted": "s", "modern": "o"}
    for (c, p), yy in ypos.items():
        a.axhline(yy, color=GRID, lw=0.5, zorder=0)
        for tier in P.TIERS if c in P.HOT else ("modern",):
            v = X["foresight_groups"][f"{c}__{tier}__{p}__orig"]["saving_selected_pct"] if c in P.HOT else 0.0
            a.scatter(v, yy, marker=mk[tier], s=26, facecolor="white", edgecolor=AQUA, linewidth=1.1, zorder=3)
        if c in P.HOT:
            r = X["cases"][f"{c}__{p}__orig"]
            b.axhline(yy, color=GRID, lw=0.5, zorder=0)
            s = r["forecast_saving_pct"]
            b.plot([s["ci95_lo"], s["ci95_hi"]], [yy, yy], color=AQUA, lw=1.4, solid_capstyle="butt", zorder=2)
            b.scatter(s["mean"], yy, s=30, color=AQUA, edgecolor="white", linewidth=0.7, zorder=4)
            b.scatter(r["foresight_saving_pct"], yy, s=26, facecolor="white", edgecolor=AQUA, linewidth=1.1, zorder=3)
            b.scatter(r["learning_saving_pct"], yy, s=24, marker="D", color=GRAY, edgecolor="white", linewidth=0.6, zorder=3)
    b.text(0.6, np.mean([v for (c, _), v in ypos.items() if c in P.COOL]), t["not_trained"], fontsize=6.5, color=INK2, va="center")
    for ax, xl, tk in ((a, (-1.5, 20), [0, 5, 10, 15, 20]), (b, (-6.5, 20), [-5, 0, 5, 10, 15, 20])):
        ax.axvline(0, color=INK2, lw=0.7, zorder=1)
        ax.set_xlim(*xl)
        ax.set_xticks(tk)
        ax.spines["left"].set_visible(False)
    a.set_ylim(min(ypos.values()) - 0.6, 0.6)
    a.set_yticks(list(ypos.values()), labels)
    fig.supxlabel(t["saving"], fontsize=7, color=INK2, y=0.005, x=0.585)
    ha = [Line2D([], [], ls="", marker=mk[k], markerfacecolor="white", markeredgecolor=AQUA, markeredgewidth=1.1, markersize=4.6, label=t[n]) for k, n in (("historic", "hist"), ("retrofitted", "retro"), ("modern", "mod"))]
    a.legend(handles=ha, loc="lower left", ncol=1, bbox_to_anchor=(0.0, 1.0), handletextpad=0.2, labelspacing=0.25, borderaxespad=0.1)
    letter(a, "A", dx=-12, dy=36, title=t["T5a"])
    hb = [Line2D([], [], ls="", marker="o", markerfacecolor="white", markeredgecolor=AQUA, markeredgewidth=1.1, markersize=4.8, label=t["foresight"]),
          Line2D([], [], color=AQUA, lw=1.4, marker="o", markersize=5, markeredgecolor="white", markeredgewidth=0.6, label=t["forecast"]),
          Line2D([], [], ls="", marker="D", color=GRAY, markersize=4.3, label=t["learning"])]
    b.legend(handles=hb, loc="lower left", ncol=1, bbox_to_anchor=(0.03, 1.0), handletextpad=0.5, labelspacing=0.25, borderaxespad=0.1)
    letter(b, "B", dx=-2, dy=36, title=t["T5b"])
    save(fig, "Figure5", lang)


# --------------------------------------------------------------------------- Figure 6
def fig6(D: dict, lang: str) -> None:
    t = TXT[lang]
    F = D["flexibility"]
    fig = plt.figure(figsize=(W, 124 * MM))
    # A: summer-day load, Tampa panel paintings
    a = fig.add_axes([0.075, 0.565, 0.42, 0.29])
    d = F["tampa__panel_painting"]["diurnal_summer_w_m2"]
    h = np.arange(25)
    step = lambda v: np.append(v, v[-1])  # noqa: E731
    a.axvspan(12, 21, color="#f3f3f3", lw=0, zorder=0)
    a.text(16.5, 0.985, t["onpeak"], transform=a.get_xaxis_transform(), ha="center", va="top", fontsize=6.5, color=INK2)
    a.step(h, step(d["static"]), where="post", color=BLUE, lw=1.4, label=t["static"])
    a.step(h, step(d["causal|energy"]), where="post", color=AQUA, lw=1.1, ls=(0, (3, 1.5)), label=t["f_energy"])
    a.step(h, step(d["causal|cost_gst"]), where="post", color=AQUA, lw=1.6, label=t["f_price"])
    a.set_xlim(0, 24)
    a.set_xticks([0, 6, 12, 18, 24])
    a.set_ylim(0, 27)
    a.yaxis.grid(True)
    a.set_xlabel(t["hour"], labelpad=2)
    a.set_ylabel(t["load"])
    a.legend(loc="lower left", bbox_to_anchor=(-0.02, 1.0), ncol=1, handlelength=1.8, labelspacing=0.25)
    letter(a, "A", dx=-32, dy=37, title=t["T6a"])

    # B: demand tariff in Tampa, by training target
    b = fig.add_axes([0.72, 0.565, 0.265, 0.29])
    yt, labels, y = [], [], 0.0
    for p in P.PAIR:
        b.annotate(t[p], (0, y), xycoords=("axes fraction", "data"), xytext=(-3, 0), textcoords="offset points", fontsize=6.8, fontweight="bold", ha="right", va="center")
        for obj, lab in (("energy", "t_energy"), ("cost_gst", "t_price"), ("cost_gsdt", "t_demand")):
            y -= 1.0
            s = F[f"tampa__{p}"]["controllers"][f"causal|{obj}"]["metrics"]["demand_bill_per_m2"]["saving_vs_lead_static_pct"]
            b.axhline(y, color=GRID, lw=0.5, zorder=0)
            b.plot([s["ci95_low"], s["ci95_high"]], [y, y], color=AQUA, lw=1.4, zorder=2)
            b.scatter(s["mean"], y, s=28, color=AQUA, edgecolor="white", linewidth=0.7, zorder=3)
            yt.append(y)
            labels.append(t[lab])
        y -= 1.35
    b.axvline(0, color=INK2, lw=0.7)
    b.set_xlim(-19, 12)
    b.set_xticks([-15, -10, -5, 0, 5, 10])
    b.set_ylim(min(yt) - 0.6, 0.45)
    b.set_yticks(yt, labels)
    b.spines["left"].set_visible(False)
    b.set_xlabel(t["m_demand"], labelpad=2)
    letter(b, "B", dx=-108, dy=12, title=t["T6b"])
    # C: price-trained control, four cases x three metrics
    cases = [(c, p) for c in ("tampa", "guangzhou") for p in P.PAIR]
    left, width, gap = 0.198, 0.249, 0.020
    for i, (m, lab, xl, tk) in enumerate((("eui_kwh_m2", "m_eui", (-20, 62), None), ("tou_bill_per_m2", "m_bill", (-20, 62), None), ("on_peak_kwh_m2", "m_onpeak", (-20, 62), None))):
        ax = fig.add_axes([left + i * (width + gap), 0.088, width, 0.30])
        rows, labels = [], []
        yy = []
        for j, (c, p) in enumerate(cases):
            obj = "cost_gst" if c == "tampa" else "cost_gd"
            ctr = F[f"{c}__{p}"]["controllers"]
            y = -j
            ax.axhline(y, color=GRID, lw=0.5, zorder=0)
            f, k = ctr[f"foresight|{obj}"]["metrics"][m]["saving_vs_lead_static_pct"], ctr[f"causal|{obj}"]["metrics"][m]["saving_vs_lead_static_pct"]
            ax.plot([k["ci95_low"], k["ci95_high"]], [y, y], color=AQUA, lw=1.4, zorder=2)
            ax.scatter(f["mean"], y, s=26, facecolor="white", edgecolor=AQUA, linewidth=1.1, zorder=3)
            ax.scatter(k["mean"], y, s=30, color=AQUA, edgecolor="white", linewidth=0.7, zorder=4)
            yy.append(y)
            labels.append(f"{t[c]}, {t[p].lower()}" if lang == "en" else f"{t[c]}，{t[p]}")
        ax.axvline(0, color=INK2, lw=0.7)
        ax.set_xlim(*xl)
        ax.set_xticks([-20, 0, 20, 40, 60])
        ax.set_ylim(-3.6, 0.6)
        ax.set_yticks(yy, labels if i == 0 else [""] * 4)
        ax.spines["left"].set_visible(False)
        ax.set_title(t[lab], loc="left", pad=3, fontsize=7)
        if i == 0:
            letter(ax, "C", dx=-92, dy=22, title=t["T6c"])
    fig.text(0.585, 0.012, t["reduction"], ha="center", fontsize=7, color=INK2)
    hs = [Line2D([], [], ls="", marker="o", markerfacecolor="white", markeredgecolor=AQUA, markeredgewidth=1.1, markersize=4.8, label=t["foresight"]),
          Line2D([], [], color=AQUA, lw=1.4, marker="o", markersize=5, markeredgecolor="white", markeredgewidth=0.6, label=t["forecast"])]
    fig.legend(handles=hs, loc="center", bbox_to_anchor=(0.72, 0.4495), ncol=2)
    save(fig, "Figure6", lang)


# --------------------------------------------------------------------------- Figure 7
def fig7(D: dict, lang: str) -> None:
    t = TXT[lang]
    C, X = D["constant_airflow"], D["dynamic_control"]["cases"]
    fig = plt.figure(figsize=(W, 78 * MM))
    a = fig.add_axes([0.095, 0.135, 0.355, 0.665])
    y0 = 0
    yt = []
    for i, c in enumerate(P.HOT):
        base = -i * 2.7
        v = X[f"{c}__panel_painting__orig"]
        rows = (("vav", v["foresight_saving_pct"], v["forecast_saving_pct"]["mean"]),
                ("cav", C["panel_painting"][c]["foresight_replay_vs_static_pct"], C["panel_painting"][c]["forecast_vs_static_pct"]))
        for j, (sysk, f4, f5) in enumerate(rows):
            y = base - j
            for off, val, fc in ((0.2, f4, "white"), (-0.2, f5, AQUA)):
                a.barh(y + off, val, height=0.34, facecolor=fc, edgecolor=AQUA, linewidth=0.8, zorder=2)
            a.text(1.5 if sysk == "cav" else -1.5, y, t[sysk], ha="left" if sysk == "cav" else "right", va="center", fontsize=6.5, color=INK2)
        yt.append(base - 0.5)
    a.axvline(0, color=INK2, lw=0.7, zorder=3)
    a.set_xlim(-55, 33)
    a.set_xticks([-50, -25, 0, 25])
    a.xaxis.grid(True)
    a.set_yticks(yt, [t[c] for c in P.HOT])
    a.spines["left"].set_visible(False)
    a.set_xlabel(t["change"], x=0.42)
    a.legend(handles=[Patch(facecolor="white", edgecolor=AQUA, linewidth=0.8, label=t["foresight"]), Patch(color=AQUA, label=t["forecast"])],
             loc="lower left", bbox_to_anchor=(-0.05, 1.0), ncol=1, labelspacing=0.25)
    letter(a, "A", dx=-44, dy=28, title=t["T7a"])
    T = list(range(10, 19))
    sty = {"singapore": ("o", "-"), "guangzhou": ("s", "-"), "tampa": ("^", "-")}
    b = fig.add_axes([0.535, 0.135, 0.185, 0.645])
    c_ = fig.add_axes([0.80, 0.135, 0.185, 0.645])
    for c in P.HOT:
        sw = C["paper"][c]["sweep"]
        mk, ls = sty[c]
        ok = [sw[k]["viol"] <= P.VIOL_TOL for k in T]
        for ax, key in ((b, "mould"), (c_, "eui")):
            y = [sw[k][key] for k in T]
            ax.plot(T, y, color=BLUE, lw=1.0, ls=ls, zorder=2)
            for k, v, good in zip(T, y, ok):
                ax.scatter(k, v, marker=mk, s=17, facecolor=BLUE if good else "white", edgecolor=BLUE, linewidth=0.9, zorder=3)
    ref_line(b, 0.10, t["mould_lim"], axis="y", at=1.0, ha="right", pad=5.5)
    b.set_ylim(-0.12, 4.05)
    b.set_ylabel(t["mould"])
    c_.set_ylim(0, 260)
    c_.set_ylabel(t["eui"])
    for ax, let, ttl in ((b, "B", t["T7b"]), (c_, "C", t["T7c"])):
        ax.set_xlim(9.4, 18.6)
        ax.set_xticks([10, 12, 14, 16, 18])
        ax.yaxis.grid(True)
        ax.set_xlabel(t["floor"])
        letter(ax, let, dx=-30, dy=5, title=ttl)
    hs = [Line2D([], [], color=BLUE, lw=1.0, marker=sty[c][0], markerfacecolor=BLUE, markeredgecolor=BLUE, markersize=4.2, label=t[c]) for c in P.HOT]
    fig.legend(handles=hs, loc="upper center", bbox_to_anchor=(0.765, 0.995), ncol=3)
    hs = [Line2D([], [], ls="", marker="o", markerfacecolor=BLUE, markeredgecolor=BLUE, markersize=4.2, label=t["filled"]),
          Line2D([], [], ls="", marker="o", markerfacecolor="white", markeredgecolor=BLUE, markersize=4.2, label=t["open"])]
    fig.legend(handles=hs, loc="upper center", bbox_to_anchor=(0.765, 0.94), ncol=2)
    save(fig, "Figure7", lang)


# --------------------------------------------------------------------------- Figure 8
def fig8(D: dict, lang: str) -> None:
    t = TXT[lang]
    X = D["transfer"]["cells"]
    fig = plt.figure(figsize=(W, 92 * MM))
    left, width, gap = 0.12, 0.278, 0.015
    AGE, STR = ORANGE_L, "#cfc6f7"
    for i, (w, lab) in enumerate((("recent", "recent"), ("ssp245", "y45"), ("ssp585", "y85"))):
        ax = fig.add_axes([left + i * (width + gap), 0.13, width, 0.70])
        for r, c in enumerate(P.CITIES):
            for q, p in enumerate(P.FOUR):
                v = X[f"{c}__{p}"][w]
                y = -r - (0.25 if r > 2 else 0)
                age = bool(v["lm"] < 0.75 - 1e-9)
                strain = bool(v["strain"] is not None and np.isfinite(v["strain"]) and v["strain"] > 0.80 + 1e-9 and p != "paper")
                over = v["viol"] > P.VIOL_TOL
                parts = [(STR, f"{v['strain']:.2f}")] * strain + [(AGE, f"{v['lm']:.3f}")] * age if over else []
                assert bool(parts) == over, (c, p, w, v)
                if not parts:
                    ax.add_patch(plt.Rectangle((q, y - 0.46), 0.95, 0.92, color="#f1f1f1", lw=0))
                    ax.text(q + 0.475, y, "\u2713", ha="center", va="center", fontsize=7, color=INK2, fontfamily="Segoe UI Symbol")
                for n_, (col, txt) in enumerate(parts):
                    w_ = 0.95 / len(parts)
                    ax.add_patch(plt.Rectangle((q + n_ * w_, y - 0.46), w_, 0.92, color=col, lw=0))
                    ax.text(q + (n_ + 0.5) * w_, y, txt, ha="center", va="center", fontsize=6.8 if len(parts) == 1 else 5.8, color=INK)
        ax.set_xlim(0, 4)
        ax.set_ylim(-5.8, 0.55)
        ax.set_yticks([-r - (0.25 if r > 2 else 0) for r in range(6)], [t[c] for c in P.CITIES] if i == 0 else [""] * 6)
        names = {"en": ("Panel\npaintings", "Wooden\nsculpture", "Paper", "Mixed\ncollection"), "zh": ("板面画", "木雕", "纸本", "混合藏品")}[lang]
        ax.set_xticks([q + 0.475 for q in range(4)], names)
        ax.tick_params(axis="x", length=0)
        for s in ax.spines.values():
            s.set_visible(False)
        n = D["transfer"]["n_over"][w]
        ax.set_title(f"{t[lab]}", loc="left", pad=3, fontweight="bold")
        ax.text(1.0, 1.012, (f"{n} of 24 miss a limit" if lang == "en" else f"24 组中 {n} 组超限"), transform=ax.transAxes, ha="right", va="bottom", fontsize=6.5, color=INK2)
    hs = [Patch(color="#f1f1f1", label=t["cell_ok"]), Patch(color=AGE, label=t["cell_age"]), Patch(color=STR, label=t["cell_str"])]
    fig.legend(handles=hs, loc="upper center", ncol=3, bbox_to_anchor=(0.55, 1.0))
    save(fig, "Figure8", lang)


def fig_s1(D: dict, lang: str) -> None:
    """A July week in Tampa: room temperature and RH under class A1 and under static limits."""
    t = TXT[lang]
    runs = json.loads((ROOT / "results_summary/S5.3/room_conditions.json").read_text(encoding="utf-8"))["runs"]
    a1, st = runs["tampa|a1"]["week"], runs["tampa|static_panel_painting"]["week"]
    h = np.arange(168)
    op = np.asarray(a1["open"], bool)
    fig, axs = plt.subplots(2, 1, figsize=(W, 96 * MM), sharex=True)
    fig.subplots_adjust(left=0.075, right=0.985, top=0.885, bottom=0.075, hspace=0.24)
    for ax, k, lab, s in ((axs[0], "t", t["t_room"], "A"), (axs[1], "rh", t["air_rh"], "B")):
        for i in np.flatnonzero(op):
            ax.axvspan(i, i + 1, color="#f1f1f1", lw=0, zorder=0)
        if k == "t":
            ax.plot(h, a1["t_out"], color=GRAY, lw=0.8, ls=(0, (2, 1.5)), zorder=2)
        ax.plot(h, a1[k], color=ORANGE, lw=1.4, zorder=3)
        ax.plot(h, st[k], color=BLUE, lw=1.4, zorder=4)
        ax.set_ylabel(lab)
        ax.grid(axis="y")
        ax.set_xlim(0, 168)
        letter(ax, s, dx=-26, dy=5)
    axs[1].set_ylim(40, 75)
    # The files start on a Tuesday-like calendar; Monday is the closed day.
    closed = [d for d in range(7) if not op[24 * d : 24 * d + 24].any()]
    first = (0 - closed[0]) % 7 if closed else 0
    axs[1].set_xticks([24 * d + 12 for d in range(7)], [t["days"][(d + first) % 7] for d in range(7)])
    axs[1].tick_params(axis="x", length=0)
    hs = [Line2D([], [], color=ORANGE, lw=1.4, label=t["a1"]), Line2D([], [], color=BLUE, lw=1.4, label=t["st_panel"]),
          Line2D([], [], color=GRAY, lw=0.8, ls=(0, (2, 1.5)), label=t["outdoor"]), Patch(color="#e9e9e9", label=t["open_h"])]
    fig.legend(handles=hs, loc="upper center", ncol=4, bbox_to_anchor=(0.53, 1.0))
    save(fig, "FigureS1", lang)


def fig_s2(D: dict, lang: str) -> None:
    """Foresight saving in Tampa when one assumption changes."""
    t = TXT[lang]
    keys = ("damage_limits", "response_time", "air_leakage", "insulation", "moisture_capacity", "moisture_time", "internal_loads", "moisture_model")
    rows = D["sensitivity"]["tampa"]
    fig, axs = plt.subplots(1, 2, figsize=(W, 74 * MM), sharey=True)
    fig.subplots_adjust(left=0.235, right=0.985, top=0.83, bottom=0.125, wspace=0.08)
    for ax, p, s in zip(axs, P.PAIR, "AB"):
        ref = next(r[p]["saving_pct"] for r in rows if r["test"] == "damage_limits" and r["level"] == "nominal")
        ax.axvline(ref, color=INK2, lw=0.7, ls=(0, (4, 2)), zorder=1)
        for i, k in enumerate(keys):
            xs = [(r[p]["saving_pct"], r["model"]) for r in rows if r["test"] == k and r[p]]
            if not xs:
                ax.text(ref + 0.8, -i, "–", ha="left", va="center", color=INK2)
                continue
            v = [x for x, _ in xs]
            ax.plot([min(v), max(v)], [-i, -i], color=AQUA_L, lw=2.2, zorder=2, solid_capstyle="round")
            for x, m in xs:
                ax.scatter(x, -i, s=22, facecolor=AQUA if m == "eplus" else "white", edgecolor=AQUA, linewidth=1.0, zorder=3)
        ax.set_xlim(0, 30)
        ax.set_ylim(-len(keys) + 0.4, 0.6)
        ax.set_yticks([-i for i in range(len(keys))], t["tests"])
        ax.set_xlabel(t["save_f4"])
        ax.grid(axis="x")
        letter(ax, s, dx=0, dy=6, title=t[p])
    hs = [Line2D([], [], ls="", marker="o", markerfacecolor=AQUA, markeredgecolor=AQUA, markersize=4.6, label=t["in_ep"]),
          Line2D([], [], ls="", marker="o", markerfacecolor="white", markeredgecolor=AQUA, markersize=4.6, label=t["in_fast"]),
          Line2D([], [], color=INK2, lw=0.7, ls=(0, (4, 2)), label=t["ref_case"])]
    fig.legend(handles=hs, loc="upper center", ncol=3, bbox_to_anchor=(0.6, 1.0))
    save(fig, "FigureS2", lang)


def fig_s3(D: dict, lang: str) -> None:
    """Fast model against EnergyPlus: annual electricity, hourly load error and hourly RH error."""
    t = TXT[lang]
    runs = D["surrogate_validation"]["runs"]
    area = 463.59
    fig, axs = plt.subplots(1, 3, figsize=(W, 66 * MM), gridspec_kw={"width_ratios": [1.15, 1, 1]})
    fig.subplots_adjust(left=0.075, right=0.985, top=0.80, bottom=0.155, wspace=0.36)
    face = lambda r: "white" if r["climate"] == "nyc" else INK2  # noqa: E731
    a = axs[0]
    top = 100 * np.ceil(max(max(r["annual_a_kwh"], r["annual_b_kwh"]) for r in runs) / area / 100)
    x = np.array([0, top])
    a.plot(x, x, color=AXIS, lw=0.8, zorder=1)
    for q in (0.9, 1.1):
        a.plot(x, q * x, color=INK2, lw=0.7, ls=(0, (4, 2)), zorder=1)
    for r in runs:
        a.scatter(r["annual_b_kwh"] / area, r["annual_a_kwh"] / area, s=15, facecolor=face(r), edgecolor=INK2, linewidth=0.8, zorder=3)
    a.set_xlim(0, top)
    a.set_ylim(0, top)
    a.set_xlabel(t["ep_eui"])
    a.set_ylabel(t["fast_eui"])
    a.grid()
    letter(a, "A", dx=-14, dy=6, title=t["TS3a"])
    names = ("nyc", "tampa", "chicago", "golden")
    for ax, k, lim, lab, s, ttl in ((axs[1], "cv_rmse_percent", 30, t["cv"], "B", t["TS3b"]), (axs[2], "rh_rmse_percent", 5, t["rh_err"], "C", t["TS3c"])):
        for i, c in enumerate(names):
            rs = [r for r in runs if r["climate"] == c]
            for j, r in enumerate(sorted(rs, key=lambda z: z[k])):
                ax.scatter(i + 0.055 * (j - (len(rs) - 1) / 2), r[k], s=15, facecolor=face(r), edgecolor=INK2, linewidth=0.8, zorder=3)
        ax.axhline(lim, color=INK2, lw=0.7, ls=(0, (4, 2)), zorder=1)
        ax.set_xticks(range(4), [t[c] for c in names])
        ax.tick_params(axis="x", length=0)
        ax.set_xlim(-0.6, 3.6)
        ax.set_ylim(0, lim * 1.12)
        ax.set_ylabel(lab)
        ax.grid(axis="y")
        letter(ax, s, dx=-14, dy=6, title=ttl)
    hs = [Line2D([], [], ls="", marker="o", markerfacecolor="white", markeredgecolor=INK2, markersize=4.2, label=t["seen"]),
          Line2D([], [], ls="", marker="o", markerfacecolor=INK2, markeredgecolor=INK2, markersize=4.2, label=t["unseen"])]
    fig.legend(handles=hs, loc="upper center", ncol=2, bbox_to_anchor=(0.53, 1.0))
    save(fig, "FigureS3", lang)


FIGS = {"2": fig2, "3": fig3, "4": fig4, "5": fig5, "6": fig6, "7": fig7, "8": fig8, "S1": fig_s1, "S2": fig_s2, "S3": fig_s3}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", nargs="+", default=["en", "zh"], choices=["en", "zh"])
    ap.add_argument("--only", nargs="+", default=None)
    a = ap.parse_args()
    D = P.build()
    for lang in a.lang:
        style(lang)
        for k, fn in FIGS.items():
            if a.only is None or k in a.only:
                fn(D, lang)


if __name__ == "__main__":
    main()
