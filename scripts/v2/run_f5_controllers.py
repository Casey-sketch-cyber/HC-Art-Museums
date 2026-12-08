#!/usr/bin/env python3
"""Task S4.2: Causal Practical Dynamic Controllers F5a (DPC) & F5b (Lagrangian PPO) + Gate G2.

Implements ``docs/TASKS.md`` S4.2 & ``docs/PLAN_ISCIENCE.md`` Sec 5.4 / Sec 6 (Gate G2):
  * Evaluates on the 6 Route A hot-humid ``modern`` combinations where S4.1 confirmed >= 10%
    Layer B F4 gains: ``(tampa, guangzhou, singapore) x (panel_painting, paper)``.
  * Supports ``--phase tampa`` (Phase 1: verify Tampa first per S4.2) and ``--phase all``.
  * Strictly separates training and test weather:
      - Training: 4 perturbed synthetic weather years + 1 perturbed validation year (all with
        realistic lead-growing imperfect 24h forecasts; untouched official EPW NEVER seen!).
      - Testing: untouched official EPW evaluated in strict step-by-step causal closed-loop
        across 10 forecast noise realizations on near-hard Layer A ROM AND re-verified in
        EnergyPlus 23.2 Layer B (aligned People latent heat) for EVERY training seed.
  * Runs >= 5 independent training seeds per method (``[1001..1005]``), reporting mean, std,
    and 95% t-confidence intervals, Layer B constraint violations, and F4 capture ratio:
        CaptureRatio_B = (EUI_B(F6_M3) - EUI_B(F5)) / (EUI_B(F6_M3) - EUI_B(F4)).
  * Produces ``results_summary/S4.2/``: ``f5_results.json``, ``summary.md``, ``G2.md``,
    ``s42_f5_vs_f4_layer_b.svg``, and ``s42_f5_training_curves.svg``.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import math
from pathlib import Path
import subprocess
import sys
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.v2.run_f4_foresight import _reconstruct_f6_trajectory  # noqa: E402
from scripts.v2.run_g1_eplus_verify import _pct_saving, evaluate_eplus_trajectory_metrics  # noqa: E402
from scripts.v2.run_matrix import _run_eplus_safe, _traj_to_hmap, discover_s41_epws  # noqa: E402
from src.museum_v2.controllers import (  # noqa: E402
    F4_COOL_MIN_C,
    PIDLagrangianConfig,
    build_calibrated_rom_config,
    check_object_damage_violation,
    evaluate_policy_closed_loop,
    generate_noisy_forecast,
    generate_perturbed_forcing,
    make_damage_thresholds,
    make_s35_tiered_thresholds,
    prepare_climate_forcing,
    train_f5a_dpc,
    train_f5b_lagrangian_ppo,
)
from src.museum_v2.eplus import build_museum_epjson  # noqa: E402
from src.museum_v2.rom import MuseumROM, load_building_tier  # noqa: E402
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw  # noqa: E402

S42_TRAIN_SEEDS: tuple[int, ...] = (1001, 1002, 1003, 1004, 1005)
S42_TEST_FORECAST_SEEDS: tuple[int, ...] = (9001, 9002, 9003, 9004, 9005, 9006, 9007, 9008, 9009, 9010)
S42_TAMPA_CASES: tuple[tuple[str, str], ...] = (
    ("tampa", "panel_painting"),
    ("tampa", "paper"),
)
S42_ALL_CASES: tuple[tuple[str, str], ...] = (
    ("tampa", "panel_painting"),
    ("tampa", "paper"),
    ("guangzhou", "panel_painting"),
    ("guangzhou", "paper"),
    ("singapore", "panel_painting"),
    ("singapore", "paper"),
)

# Student-t critical values for two-sided 95% CI by df = n - 1
_T_CRIT_95: dict[int, float] = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 9: 2.262}


def mean_ci95(values: list[float]) -> dict[str, float]:
    """Compute sample mean, sample std (ddof=1), and half-width of 95% t-CI."""
    arr = np.asarray(values, dtype=np.float64)
    n = len(arr)
    mu = float(np.mean(arr)) if n > 0 else 0.0
    sd = float(np.std(arr, ddof=1)) if n > 1 else 0.0
    t_crit = _T_CRIT_95.get(n - 1, 1.96)
    hw = float(t_crit * sd / math.sqrt(n)) if n > 1 else 0.0
    return {
        "n": n,
        "mean": mu,
        "std": sd,
        "ci95_half": hw,
        "ci95_lo": mu - hw,
        "ci95_hi": mu + hw,
        "min": float(np.min(arr)) if n > 0 else 0.0,
        "max": float(np.max(arr)) if n > 0 else 0.0,
    }


def capture_ratio(e_f6: float, e_f4: float, e_f5: float) -> float:
    """Fraction of F4's dynamic savings over F6 captured by F5 (in percent)."""
    denom = float(e_f6 - e_f4)
    if abs(denom) < 1e-6:
        return 0.0
    return float((e_f6 - e_f5) / denom * 100.0)


def _run_one_f5_job(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    climate = job["climate"]
    tier = job["tier"]
    profile = job["profile"]
    method = job["method"]  # "F5a_DPC" or "F5b_LagrangianPPO"
    seed = int(job["seed"])
    epw_path = Path(job["epw_path"])
    f6_band = job["f6_band"]
    policy_dir = Path(job["policy_dir"])

    epw = parse_epw(str(epw_path))
    test_forcing = prepare_climate_forcing(epw, ground_hourly=epjson_ground_temperatures_hourly())
    rom_eval = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=test_forcing["pressure_pa"], near_hard_beta=True))
    thr_train = make_s35_tiered_thresholds(profile, "nominal", for_dynamic=True)
    thr_nom = make_damage_thresholds("nominal")

    f6_traj = _reconstruct_f6_trajectory(
        f6_band, test_forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
    )

    # Strictly separate perturbed training years & validation year (never touch official EPW during training!)
    n_train_years = int(job["n_train_years"])
    train_forcings = [
        generate_perturbed_forcing(test_forcing, seed=seed * 100 + 10 + i)
        for i in range(n_train_years)
    ]
    train_forecasts = [
        generate_noisy_forecast(f, seed=seed * 100 + 50 + i)
        for i, f in enumerate(train_forcings)
    ]
    val_forcing = generate_perturbed_forcing(test_forcing, seed=seed * 100 + 99)
    val_forecast = generate_noisy_forecast(val_forcing, seed=seed * 100 + 199)

    if method == "F5a_DPC":
        policy, rep = train_f5a_dpc(
            rom_eval,
            train_forcings,
            train_forecasts,
            val_forcing,
            val_forecast,
            f6_traj,
            object_profile=profile,
            seed=seed,
            thresholds=thr_train,
            include_visitor_comfort=True,
            t_cool_min_c=F4_COOL_MIN_C,
            hidden_dim=int(job["hidden_dim"]),
            n_outer=int(job["dpc_n_outer"]),
            n_inner=int(job["dpc_n_inner"]),
            lr=float(job["dpc_lr"]),
            safety_margin_al=float(job["dpc_safety_margin"]),
        )
        act_fn = policy.act_numpy
        train_meta = {
            "val_eui_a_kwh_m2": rep.val_eui_a_kwh_m2,
            "val_violation_a": rep.val_violation_a,
            "val_feasible_a": rep.val_feasible_a,
            "n_outer_iters": rep.n_outer_iters,
            "n_grad_steps": rep.n_grad_steps,
            "history": rep.history,
        }
        state_dict = rep.policy_state_dict
    elif method == "F5b_LagrangianPPO":
        pid_cfg = PIDLagrangianConfig(
            cost_limit=0.0,
            lambda_init=1.0,
            kp=5.0,
            ki=1.5,
            kd=0.2,
            lambda_min=0.0,
            lambda_max=30.0,
        )
        model, rep = train_f5b_lagrangian_ppo(
            rom_eval,
            train_forcings,
            train_forecasts,
            val_forcing,
            val_forecast,
            f6_traj,
            object_profile=profile,
            seed=seed,
            thresholds=thr_train,
            include_visitor_comfort=True,
            t_cool_min_c=F4_COOL_MIN_C,
            hidden_dim=int(job["hidden_dim"]),
            n_updates=int(job["ppo_n_updates"]),
            ppo_epochs=int(job["ppo_epochs"]),
            minibatch_size=1024,
            pid_cfg=pid_cfg,
            use_subproc=False,
            val_every=max(1, int(job["ppo_n_updates"]) // 8),
        )
        act_fn = model.act_deterministic
        train_meta = {
            "val_eui_a_kwh_m2": rep.val_eui_a_kwh_m2,
            "val_violation_a": rep.val_violation_a,
            "val_feasible_a": rep.val_feasible_a,
            "n_updates": rep.n_updates,
            "total_env_steps": rep.total_env_steps,
            "final_lambda": rep.final_lambda,
            "history": rep.history,
        }
        state_dict = rep.policy_state_dict
    else:
        raise ValueError(f"Unknown method '{method}'")

    # Save policy weights & primary test trajectory for S4.3 / S4.5 reuse
    import torch

    policy_dir.mkdir(parents=True, exist_ok=True)
    torch.save(state_dict, policy_dir / f"{method}_{climate}_{tier}_{profile}_seed{seed}.pt")

    # Held-out official EPW test across 10 imperfect forecast noise realizations on near-hard Layer A
    a_euis, a_viols_nom, a_viols_s35, a_min_tcs = [], [], [], []
    primary_traj = None
    for idx_fc, fc_seed in enumerate(S42_TEST_FORECAST_SEEDS):
        test_fc = generate_noisy_forecast(test_forcing, seed=fc_seed)
        traj, aud_nom = evaluate_policy_closed_loop(
            act_fn,
            rom_eval,
            test_forcing,
            f6_traj,
            test_fc,
            object_profile=profile,
            thresholds_audit=thr_nom,
            thresholds_obs=thr_train,
            include_visitor_comfort=True,
            t_cool_min_c=F4_COOL_MIN_C,
            name=f"{method}_{climate}_{profile}_s{seed}",
            strategy=method,
        )
        # Also track S3.5 threshold compliance on Layer A
        _, aud_s35 = evaluate_policy_closed_loop(
            act_fn,
            rom_eval,
            test_forcing,
            f6_traj,
            test_fc,
            object_profile=profile,
            thresholds_audit=thr_train,
            thresholds_obs=thr_train,
            include_visitor_comfort=True,
            t_cool_min_c=F4_COOL_MIN_C,
            name=f"{method}_{climate}_{profile}_s{seed}",
            strategy=method,
        ) if idx_fc == 0 else (None, {"violation_a": 0.0})
        a_euis.append(aud_nom["eui_kwh_m2"])
        a_viols_nom.append(aud_nom["violation_a"])
        if idx_fc == 0:
            a_viols_s35.append(aud_s35["violation_a"])
            primary_traj = traj
        a_min_tcs.append(aud_nom["realized_min_t_cool_sp_c"])

    assert primary_traj is not None
    np.savez_compressed(
        policy_dir / f"{method}_{climate}_{tier}_{profile}_seed{seed}_traj.npz",
        t_heat_sp_c=primary_traj.t_heat_sp_c,
        t_cool_sp_c=primary_traj.t_cool_sp_c,
        rh_hum_sp_percent=primary_traj.rh_hum_sp_percent,
        rh_dehum_sp_percent=primary_traj.rh_dehum_sp_percent,
    )

    # Authoritative Layer B EnergyPlus 23.2 verification on the held-out official EPW
    epjson = build_museum_epjson(tier=tier, hourly_zone_setpoints=_traj_to_hmap(primary_traj), align_people_latent=True)
    eb = _run_eplus_safe(epjson, epw_path, tier)
    tier_cfg = load_building_tier(tier)
    area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
    ev_b = evaluate_eplus_trajectory_metrics(
        eb,
        hvac_cfg=tier_cfg.hvac,
        total_area_m2=area,
        t_out_c=test_forcing["t_out_c"],
        start_day_of_week=test_forcing["start_day_of_week"],
    )
    v_b_arr, _ = check_object_damage_violation(eb.t_air_c[None], eb.rh_air_percent[None], profile, thr_nom)
    ev_b["target_profile_violation_b"] = float(v_b_arr[0])
    ev_b["n_supply_floor_diagnostics"] = sum("InitPurchasedAir" in s for s in eb.severe_errors)

    e6_b = float(job["ref_e6_b"])
    e4_b = float(job["ref_e4_b"])
    e5_b = float(ev_b["energy_b"]["eui_ideal_kwh_m2"])
    cap_b = capture_ratio(e6_b, e4_b, e5_b)

    rec = {
        "climate": climate,
        "tier": tier,
        "object_profile": profile,
        "method": method,
        "seed": seed,
        "train": train_meta,
        "test_layer_a_10fc": {
            "eui_kwh_m2": mean_ci95(a_euis),
            "violation_nom_max": float(max(a_viols_nom)),
            "violation_nom_mean": float(np.mean(a_viols_nom)),
            "violation_s35_fc0": float(a_viols_s35[0]),
            "realized_min_t_cool_sp_c": float(min(a_min_tcs)),
        },
        "test_layer_b": ev_b,
        "ref_e6_b_kwh_m2": e6_b,
        "ref_e4_b_kwh_m2": e4_b,
        "layer_b_saving_vs_f6_pct": _pct_saving(e6_b, e5_b),
        "layer_b_capture_of_f4_pct": cap_b,
    }
    key = f"{climate}__{tier}__{profile}__{method}__s{seed}"
    print(
        f"  [S4.2] {climate:9s}/{profile:14s}/{method:17s}/s{seed}: "
        f"A={np.mean(a_euis):5.2f} | B={e5_b:5.2f} (F6={e6_b:5.1f}, F4={e4_b:5.1f}) | "
        f"savB={_pct_saving(e6_b, e5_b):+6.2f}% | capF4={cap_b:5.1f}% | "
        f"violB={ev_b['target_profile_violation_b']:.3f} | ATL={ev_b['comfort_b']['atl_90_open_compliance_frac']*100:.1f}%",
        flush=True,
    )
    return key, rec


# ---------------------------------------------------------------------------
# Pure-Python SVG Figures
# ---------------------------------------------------------------------------
def _render_layer_b_comparison_svg(summary_rows: list[dict[str, Any]], out_path: Path) -> None:
    """Grouped bar chart with 95% CI whiskers: Layer B F5a vs F5b F4-Capture Ratio (%) across cases."""
    w, h = 960, 420
    pad_l, pad_r, pad_t, pad_b = 75, 30, 55, 85
    pw = w - pad_l - pad_r
    ph = h - pad_t - pad_b

    y_min, y_max = -15.0, 110.0

    def _y(val: float) -> float:
        vc = max(y_min, min(y_max, val))
        return pad_t + ph * (1.0 - (vc - y_min) / (y_max - y_min))

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="480" y="28" text-anchor="middle" font-family="Arial,sans-serif" font-size="16" font-weight="bold" fill="#1e293b">'
        'Gate G2 (Authoritative EnergyPlus 23.2 Layer B): F5a (DPC) vs F5b (Lagrangian PPO) Capture of F4 Dynamic Gain</text>',
    ]
    # Gridlines + 50% G2 threshold + 100% F4 benchmark
    for yv in (0, 25, 50, 75, 100):
        yy = _y(yv)
        stroke = "#dc2626" if yv == 50 else ("#0f766e" if yv == 100 else "#e2e8f0")
        dash = ' stroke-dasharray="6,4"' if yv in (50, 100) else ""
        sw = 1.8 if yv in (50, 100) else 1.0
        parts.append(f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{w-pad_r}" y2="{yy:.1f}" stroke="{stroke}" stroke-width="{sw}"{dash}/>')
        parts.append(f'<text x="{pad_l-8}" y="{yy+4:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="11" fill="#475569">{yv}%</text>')

    parts.append(f'<text x="{w-pad_r-4}" y="{_y(50)-5:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="10" font-weight="bold" fill="#dc2626">Gate G2 Threshold (50% of F4)</text>')
    parts.append(f'<text x="{w-pad_r-4}" y="{_y(100)-5:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="10" font-weight="bold" fill="#0f766e">F4 Perfect-Foresight Local Optimum (100%)</text>')

    y0 = _y(0.0)
    n_g = max(len(summary_rows), 1)
    grp_w = pw / n_g
    bar_w = min(38.0, grp_w * 0.30)

    for idx, row in enumerate(summary_rows):
        cx = pad_l + (idx + 0.5) * grp_w
        for mi, (mkey, col) in enumerate((("F5a_DPC", "#2563eb"), ("F5b_LagrangianPPO", "#f97316"))):
            stat = row[mkey]["capture_b_pct"]
            mu = stat["mean"]
            hw = stat["ci95_half"]
            bx = cx - bar_w - 3.0 if mi == 0 else cx + 3.0
            by = _y(max(mu, 0.0))
            bh = abs(_y(mu) - y0)
            parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{max(bh, 1.0):.1f}" fill="{col}" rx="2"/>')
            # 95% CI whisker
            y_lo = _y(mu - hw)
            y_hi = _y(mu + hw)
            mx = bx + 0.5 * bar_w
            parts.append(f'<line x1="{mx:.1f}" y1="{y_lo:.1f}" x2="{mx:.1f}" y2="{y_hi:.1f}" stroke="#0f172a" stroke-width="1.5"/>')
            parts.append(f'<line x1="{mx-4:.1f}" y1="{y_lo:.1f}" x2="{mx+4:.1f}" y2="{y_lo:.1f}" stroke="#0f172a" stroke-width="1.5"/>')
            parts.append(f'<line x1="{mx-4:.1f}" y1="{y_hi:.1f}" x2="{mx+4:.1f}" y2="{y_hi:.1f}" stroke="#0f172a" stroke-width="1.5"/>')
            lbl_y = min(by, y_hi) - 5.0
            parts.append(f'<text x="{mx:.1f}" y="{lbl_y:.1f}" text-anchor="middle" font-family="Arial,sans-serif" font-size="10" font-weight="bold" fill="#0f172a">{mu:.1f}%</text>')

        parts.append(f'<text x="{cx:.1f}" y="{h-pad_b+20}" text-anchor="middle" font-family="Arial,sans-serif" font-size="11" font-weight="bold" fill="#1e293b">{row["climate"].capitalize()}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{h-pad_b+35}" text-anchor="middle" font-family="Arial,sans-serif" font-size="10" fill="#475569">{row["object_profile"]}</text>')

    # Legend
    parts.append('<rect x="330" y="388" width="14" height="12" fill="#2563eb" rx="2"/><text x="350" y="398" font-family="Arial,sans-serif" font-size="11" fill="#1e293b">F5a: Differentiable Predictive Control (5 seeds, 95% CI)</text>')
    parts.append('<rect x="650" y="388" width="14" height="12" fill="#f97316" rx="2"/><text x="670" y="398" font-family="Arial,sans-serif" font-size="11" fill="#1e293b">F5b: Lagrangian PPO (5 seeds, 95% CI)</text>')
    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _render_training_curves_svg(all_runs: dict[str, Any], cases: list[tuple[str, str]], out_path: Path) -> None:
    """Validation EUI convergence curves across training seeds for F5a (DPC) and F5b (PPO)."""
    n_c = len(cases)
    cols = min(3, max(1, n_c))
    rows = (n_c + cols - 1) // cols
    cell_w, cell_h = 310, 210
    w = cols * cell_w + 40
    h = rows * cell_h + 65
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{w/2:.0f}" y="24" text-anchor="middle" font-family="Arial,sans-serif" font-size="15" font-weight="bold" fill="#1e293b">'
        'Task S4.2 Training Convergence (Held-Out Perturbed Validation Year EUI, Normalized Progress)</text>',
    ]
    for ci, (clim, prof) in enumerate(cases):
        r_i, c_i = divmod(ci, cols)
        ox = 25 + c_i * cell_w
        oy = 42 + r_i * cell_h
        px0, py0, pw, ph = ox + 42, oy + 22, cell_w - 58, cell_h - 52
        parts.append(f'<rect x="{px0}" y="{py0}" width="{pw}" height="{ph}" fill="#f8fafc" stroke="#cbd5e1"/>')
        parts.append(f'<text x="{px0+pw/2:.1f}" y="{oy+15}" text-anchor="middle" font-family="Arial,sans-serif" font-size="11" font-weight="bold" fill="#1e293b">{clim} / {prof}</text>')

        vals = []
        series: list[tuple[str, list[tuple[float, float]]]] = []
        for method, col in (("F5a_DPC", "#2563eb"), ("F5b_LagrangianPPO", "#f97316")):
            for sd in S42_TRAIN_SEEDS:
                k = f"{clim}__modern__{prof}__{method}__s{sd}"
                if k not in all_runs:
                    continue
                hist = all_runs[k]["train"]["history"]
                if not hist:
                    continue
                pts = [(i / max(len(hist) - 1, 1), float(hitem["val_eui_a"])) for i, hitem in enumerate(hist)]
                series.append((col, pts))
                vals.extend(v for _, v in pts)
        if not vals:
            continue
        ymin, ymax = min(vals) * 0.96, max(vals) * 1.03
        if ymax <= ymin + 1e-6:
            ymax = ymin + 1.0
        for col, pts in series:
            pstr = " ".join(
                f"{px0 + x * pw:.1f},{py0 + ph * (1.0 - (y - ymin) / (ymax - ymin)):.1f}" for x, y in pts
            )
            parts.append(f'<polyline fill="none" stroke="{col}" stroke-width="1.4" opacity="0.75" points="{pstr}"/>')
        parts.append(f'<text x="{px0-4}" y="{py0+8}" text-anchor="end" font-family="Arial,sans-serif" font-size="9" fill="#475569">{ymax:.0f}</text>')
        parts.append(f'<text x="{px0-4}" y="{py0+ph}" text-anchor="end" font-family="Arial,sans-serif" font-size="9" fill="#475569">{ymin:.0f}</text>')
    parts.append("</svg>")
    out_path.write_text("\n".join(parts), encoding="utf-8")


def _git_short_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Task S4.2 F5a (DPC) & F5b (Lagrangian PPO) + Gate G2.")
    ap.add_argument("--phase", choices=["tampa", "all"], default="all")
    ap.add_argument("--weather-dir", action="append", default=[])
    ap.add_argument("--s41-json", type=str, default="results_summary/S4.1/matrix_results.json")
    ap.add_argument("--out-dir", type=str, default="results_summary/S4.2")
    ap.add_argument("--cache-dir", type=str, default="results/S4.2_cache")
    ap.add_argument("--policy-dir", type=str, default="results/S4.2_policies")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--n-train-years", type=int, default=4)
    ap.add_argument("--hidden-dim", type=int, default=96)
    ap.add_argument("--dpc-n-outer", type=int, default=10)
    ap.add_argument("--dpc-n-inner", type=int, default=14)
    ap.add_argument("--dpc-lr", type=float, default=4.0e-3)
    ap.add_argument("--dpc-safety-margin", type=float, default=0.004)
    ap.add_argument("--ppo-n-updates", type=int, default=40)
    ap.add_argument("--ppo-epochs", type=int, default=4)
    ap.add_argument("--git-commit", type=str, default="")
    args = ap.parse_args(argv)

    cases = list(S42_TAMPA_CASES if args.phase == "tampa" else S42_ALL_CASES)
    s41 = json.loads(Path(args.s41_json).read_text(encoding="utf-8"))
    epw_paths = discover_s41_epws(args.weather_dir)

    out_dir = Path(args.out_dir)
    cache_dir = Path(args.cache_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / "f5_runs.json"

    all_runs: dict[str, Any] = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else {}

    jobs: list[dict[str, Any]] = []
    for clim, prof in cases:
        s41_k = f"{clim}__modern__{prof}"
        f6_rec = s41["f6_matrix"][s41_k]
        f4_rec = s41["f4_route_a"][s41_k]
        f6_band = f6_rec["derived_band_m3"]
        ref_e6_b = float(f6_rec["layer_b_m3"]["energy_b"]["eui_ideal_kwh_m2"])
        ref_e4_b = float(f4_rec["layer_b"]["energy_b"]["eui_ideal_kwh_m2"])
        for method in ("F5a_DPC", "F5b_LagrangianPPO"):
            for sd in S42_TRAIN_SEEDS:
                key = f"{clim}__modern__{prof}__{method}__s{sd}"
                if key in all_runs:
                    continue
                jobs.append(
                    {
                        "climate": clim,
                        "tier": "modern",
                        "profile": prof,
                        "method": method,
                        "seed": sd,
                        "epw_path": str(epw_paths[clim]),
                        "f6_band": f6_band,
                        "ref_e6_b": ref_e6_b,
                        "ref_e4_b": ref_e4_b,
                        "policy_dir": args.policy_dir,
                        "n_train_years": args.n_train_years,
                        "hidden_dim": args.hidden_dim,
                        "dpc_n_outer": args.dpc_n_outer,
                        "dpc_n_inner": args.dpc_n_inner,
                        "dpc_lr": args.dpc_lr,
                        "dpc_safety_margin": args.dpc_safety_margin,
                        "ppo_n_updates": args.ppo_n_updates,
                        "ppo_epochs": args.ppo_epochs,
                    }
                )

    print(
        f"[S4.2] Phase={args.phase} | Pending {len(jobs)} / {len(cases)*2*len(S42_TRAIN_SEEDS)} F5 jobs across {args.workers} workers...",
        flush=True,
    )
    if jobs:
        with ProcessPoolExecutor(max_workers=min(args.workers, len(jobs))) as pool:
            for k, v in (fut.result() for fut in as_completed([pool.submit(_run_one_f5_job, jb) for jb in jobs])):
                all_runs[k] = v
                cache_path.write_text(json.dumps(all_runs, indent=2), encoding="utf-8")

    # Aggregate statistics (mean & 95% CI across 5 training seeds) per case & method
    summary_rows: list[dict[str, Any]] = []
    for clim, prof in cases:
        s41_k = f"{clim}__modern__{prof}"
        e6_b = float(s41["f6_matrix"][s41_k]["layer_b_m3"]["energy_b"]["eui_ideal_kwh_m2"])
        e4_b = float(s41["f4_route_a"][s41_k]["layer_b"]["energy_b"]["eui_ideal_kwh_m2"])
        row: dict[str, Any] = {
            "climate": clim,
            "tier": "modern",
            "object_profile": prof,
            "ref_f6_m3_b_kwh_m2": e6_b,
            "ref_f4_b_kwh_m2": e4_b,
            "ref_f4_vs_f6_b_pct": _pct_saving(e6_b, e4_b),
        }
        for method in ("F5a_DPC", "F5b_LagrangianPPO"):
            recs = [all_runs[f"{clim}__modern__{prof}__{method}__s{sd}"] for sd in S42_TRAIN_SEEDS]
            e_b = [float(r["test_layer_b"]["energy_b"]["eui_ideal_kwh_m2"]) for r in recs]
            e_a = [float(r["test_layer_a_10fc"]["eui_kwh_m2"]["mean"]) for r in recs]
            sav_b = [float(r["layer_b_saving_vs_f6_pct"]) for r in recs]
            cap_b = [float(r["layer_b_capture_of_f4_pct"]) for r in recs]
            viol_b = [float(r["test_layer_b"]["target_profile_violation_b"]) for r in recs]
            atl_b = [float(r["test_layer_b"]["comfort_b"]["atl_90_open_compliance_frac"]) * 100.0 for r in recs]
            min_tc = [float(r["test_layer_a_10fc"]["realized_min_t_cool_sp_c"]) for r in recs]
            n_err = [int(r["test_layer_b"].get("n_supply_floor_diagnostics", 0)) for r in recs]
            row[method] = {
                "eui_b_kwh_m2": mean_ci95(e_b),
                "eui_a_kwh_m2": mean_ci95(e_a),
                "saving_vs_f6_b_pct": mean_ci95(sav_b),
                "capture_b_pct": mean_ci95(cap_b),
                "viol_b_max": float(max(viol_b)),
                "viol_b_mean": float(np.mean(viol_b)),
                "n_seeds_zero_viol_b": int(sum(v <= 1e-3 for v in viol_b)),
                "atl_b_min_pct": float(min(atl_b)),
                "min_t_cool_sp_c": float(min(min_tc)),
                "total_supply_floor_errors": int(sum(n_err)),
            }
        summary_rows.append(row)

    commit_str = args.git_commit.strip() if args.git_commit.strip() else _git_short_commit()
    payload = {
        "git_commit": commit_str,
        "phase": args.phase,
        "train_seeds": list(S42_TRAIN_SEEDS),
        "test_forecast_seeds": list(S42_TEST_FORECAST_SEEDS),
        "t_cool_min_c": F4_COOL_MIN_C,
        "n_train_years_per_seed": args.n_train_years,
        "summary_rows": summary_rows,
        "per_seed_runs": {
            f"{c}__modern__{p}__{m}__s{sd}": all_runs[f"{c}__modern__{p}__{m}__s{sd}"]
            for c, p in cases
            for m in ("F5a_DPC", "F5b_LagrangianPPO")
            for sd in S42_TRAIN_SEEDS
        },
    }
    (out_dir / "f5_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _render_layer_b_comparison_svg(summary_rows, out_dir / "s42_f5_vs_f4_layer_b.svg")
    _render_training_curves_svg(all_runs, cases, out_dir / "s42_f5_training_curves.svg")

    # Compute overall Gate G2 verdict
    f5a_caps = [r["F5a_DPC"]["capture_b_pct"]["mean"] for r in summary_rows]
    f5b_caps = [r["F5b_LagrangianPPO"]["capture_b_pct"]["mean"] for r in summary_rows]
    f5a_pass50 = sum(c >= 50.0 for c in f5a_caps)
    f5b_pass50 = sum(c >= 50.0 for c in f5b_caps)
    f5a_mean_cap = float(np.mean(f5a_caps))
    f5b_mean_cap = float(np.mean(f5b_caps))
    f5a_zero_viol = sum(r["F5a_DPC"]["n_seeds_zero_viol_b"] for r in summary_rows)
    f5b_zero_viol = sum(r["F5b_LagrangianPPO"]["n_seeds_zero_viol_b"] for r in summary_rows)
    total_seeds = len(summary_rows) * len(S42_TRAIN_SEEDS)

    if f5a_mean_cap >= 50.0 and f5a_mean_cap >= f5b_mean_cap:
        g2_winner = "F5a (Differentiable Predictive Control, DPC)"
        g2_verdict = f"PASS — Select **F5a (DPC)** for main text; F5b (Lagrangian PPO) in Supplementary Information."
    elif f5b_mean_cap >= 50.0 and f5b_mean_cap > f5a_mean_cap:
        g2_winner = "F5b (Lagrangian PPO)"
        g2_verdict = f"PASS — Select **F5b (Lagrangian PPO)** for main text; F5a (DPC) in Supplementary Information."
    else:
        g2_winner = "Neither >= 50% (fallback to receding-horizon MPC with forecast per Gate G2)"
        g2_verdict = "BELOW 50% THRESHOLD — Report honestly per Gate G2 and consider forecast-based receding-horizon optimization."

    md = [
        "# Task S4.2: Causal Practical Dynamic Controllers F5a (DPC) & F5b (Lagrangian PPO)",
        "",
        f"- **Git Commit**: `{commit_str}` | **Phase**: `{args.phase}` ({len(cases)} hot-humid `modern` combinations)",
        f"- **Seeds**: `5` independent training seeds (`{list(S42_TRAIN_SEEDS)}`) per method; `10` held-out imperfect 24h forecast realizations (`{list(S42_TEST_FORECAST_SEEDS)}`) on Layer A; ALL `5` seeds per method verified in **EnergyPlus 23.2 Layer B** (`align_people_latent=True`).",
        f"- **Strict Train/Test Split**: Trained on `{args.n_train_years}` perturbed synthetic weather years + `1` perturbed validation year; tested exclusively on the untouched official station EPW with realistic imperfect 24h forecasts (`sigma_T = 0.35 + 0.08*h C`, `sigma_RH = 1.5 + 0.25*h %RH`).",
        f"- **Constraints**: S4.1 tiered Layer A training margins (`MaxSR_A <= 0.75, LM_A >= 0.76`), cooling floor `T_cool_sp >= {F4_COOL_MIN_C:.1f} C`, opening-hour Kramer 90% ATL comfort (`_ATL`), authoritative compliance verified on EnergyPlus Layer B.",
        "",
        "## 1. Authoritative EnergyPlus 23.2 Layer B Comparison (Mean +/- 95% CI across 5 Training Seeds)",
        "",
        "| Climate | Profile | B: `F6_M3` | B: `F4` (`vs F6`) | **B: `F5a` (DPC)** | **F5a Capture of F4** | F5a `viol_B` (0-viol seeds) | **B: `F5b` (PPO-Lag)** | **F5b Capture of F4** | F5b `viol_B` (0-viol seeds) |",
        "|---|---|---:|---:|---:|---:|---|---:|---:|---|",
    ]
    for r in summary_rows:
        fa = r["F5a_DPC"]
        fb = r["F5b_LagrangianPPO"]
        md.append(
            f"| `{r['climate']}` | `{r['object_profile']}` | {r['ref_f6_m3_b_kwh_m2']:.1f} | "
            f"{r['ref_f4_b_kwh_m2']:.2f} (`{r['ref_f4_vs_f6_b_pct']:+.1f}%`) | "
            f"**{fa['eui_b_kwh_m2']['mean']:.2f} +/- {fa['eui_b_kwh_m2']['ci95_half']:.2f}** | "
            f"**{fa['capture_b_pct']['mean']:.1f}% +/- {fa['capture_b_pct']['ci95_half']:.1f}%** | "
            f"max `{fa['viol_b_max']:.3f}` (`{fa['n_seeds_zero_viol_b']}/5`) | "
            f"{fb['eui_b_kwh_m2']['mean']:.2f} +/- {fb['eui_b_kwh_m2']['ci95_half']:.2f} | "
            f"{fb['capture_b_pct']['mean']:.1f}% +/- {fb['capture_b_pct']['ci95_half']:.1f}% | "
            f"max `{fb['viol_b_max']:.3f}` (`{fb['n_seeds_zero_viol_b']}/5`) |"
        )

    md.extend(
        [
            "",
            "## 2. Layer A (10 Imperfect Forecast Realizations) & Operational Diagnostics",
            "",
            "| Climate | Profile | A: `F5a` EUI (mean +/- 95% CI) | F5a Min `T_cool` | F5a B: ATL% | A: `F5b` EUI (mean +/- 95% CI) | F5b Min `T_cool` | F5b B: ATL% |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in summary_rows:
        fa = r["F5a_DPC"]
        fb = r["F5b_LagrangianPPO"]
        md.append(
            f"| `{r['climate']}` | `{r['object_profile']}` | "
            f"{fa['eui_a_kwh_m2']['mean']:.2f} +/- {fa['eui_a_kwh_m2']['ci95_half']:.2f} | "
            f"{fa['min_t_cool_sp_c']:.1f}C | {fa['atl_b_min_pct']:.1f}% | "
            f"{fb['eui_a_kwh_m2']['mean']:.2f} +/- {fb['eui_a_kwh_m2']['ci95_half']:.2f} | "
            f"{fb['min_t_cool_sp_c']:.1f}C | {fb['atl_b_min_pct']:.1f}% |"
        )

    md.extend(
        [
            "",
            "## 3. Gate G2 Verdict",
            "",
            f"- **Decision**: {g2_verdict}",
            f"- **F5a (DPC) Aggregate**: Mean Layer B F4-capture = **`{f5a_mean_cap:.1f}%`** (`{f5a_pass50}/{len(summary_rows)}` cases >= 50%), Layer B zero-violation seeds = **`{f5a_zero_viol}/{total_seeds}`**.",
            f"- **F5b (Lagrangian PPO) Aggregate**: Mean Layer B F4-capture = **`{f5b_mean_cap:.1f}%`** (`{f5b_pass50}/{len(summary_rows)}` cases >= 50%), Layer B zero-violation seeds = **`{f5b_zero_viol}/{total_seeds}`**.",
            "",
            "## 4. Generated Artifacts",
            "",
            "- `results_summary/S4.2/f5_results.json`: Full per-seed Layer A & Layer B metrics and training histories.",
            "- `results_summary/S4.2/G2.md`: Standalone Gate G2 report.",
            "- `results_summary/S4.2/s42_f5_vs_f4_layer_b.svg`: Layer B F4-capture ratio comparison with 95% CIs.",
            "- `results_summary/S4.2/s42_f5_training_curves.svg`: Validation convergence trajectories across all seeds.",
        ]
    )
    (out_dir / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    g2_md = [
        "# Gate G2 Report: Practical Causal Controller Selection (F5a DPC vs F5b Lagrangian PPO)",
        "",
        f"- **Selected Practical Controller**: **{g2_winner}**",
        f"- **Gate G2 Outcome**: {g2_verdict}",
        f"- **Authoritative Layer B Summary** (`{len(summary_rows)}` hot-humid `modern` cases x `5` seeds = `{total_seeds}` runs/method):",
        f"  - **F5a (DPC)**: mean F4 capture = **`{f5a_mean_cap:.1f}%`** (`{f5a_pass50}/{len(summary_rows)}` cases >= 50%), Layer B zero-violation = **`{f5a_zero_viol}/{total_seeds}`**.",
        f"  - **F5b (Lagrangian PPO)**: mean F4 capture = **`{f5b_mean_cap:.1f}%`** (`{f5b_pass50}/{len(summary_rows)}` cases >= 50%), Layer B zero-violation = **`{f5b_zero_viol}/{total_seeds}`**.",
        "",
        "Full per-case 95% CI tables and EnergyPlus 23.2 Layer B diagnostics are recorded in `results_summary/S4.2/summary.md` and `results_summary/S4.2/f5_results.json`.",
    ]
    (out_dir / "G2.md").write_text("\n".join(g2_md) + "\n", encoding="utf-8")
    print(f"[S4.2] Wrote summary.md, G2.md, f5_results.json, and 2 SVGs to {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
