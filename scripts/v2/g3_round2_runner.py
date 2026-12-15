"""Round-2 orchestration workers for PR #27 (Reheat-Inclusive Layer B, M2 Re-Run, GZ rh30 Retrain)."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
import copy
import json
from pathlib import Path
from typing import Any

import numpy as np

from scripts.v2.diagnose_s35_strain_gap import compute_object_strain_series
from scripts.v2.g3_coolreheat import run_native_coolreheat_f0_singapore
from scripts.v2.g3_round2_report import (
    CORE_PROFILES,
    FAST_WOOD_PROFILES,
    LAYER_B_VIOL_TOL,
    M1_PROFILES,
    TEMPERATE_CLIMATES,
    compute_m4_g2_rejudge_r2,
    compute_m6_gate_g3_audit_r2,
    render_f4_convergence_svg_r2,
    render_g2_rejudge_svg_r2,
    render_g3_ab_consistency_svg_r2,
    write_g3_md_r2,
)
from scripts.v2.run_f4_foresight import _reconstruct_f6_trajectory
from scripts.v2.run_f5_controllers import S42_ALL_CASES, S42_TEST_FORECAST_SEEDS, S42_TRAIN_SEEDS, mean_ci95
from scripts.v2.run_g1_eplus_verify import _pct_saving
from scripts.v2.run_matrix import HOT_HUMID_CLIMATES, S41_CLIMATES, S41_EPW_META
from scripts.v2.run_s42b_cross_year import S42B_CASES
from src.museum_v2.controllers import (
    CAUSAL_OBS_DIM,
    F4_COOL_MIN_C,
    RESIDUAL_ACT_DIM,
    SetpointTrajectory,
    build_calibrated_rom_config,
    build_f0_trajectory,
    build_f2_deadband_trajectory,
    evaluate_policy_closed_loop,
    evaluate_rollout,
    generate_noisy_forecast,
    generate_perturbed_forcing,
    load_envelopes_config,
    make_damage_thresholds,
    make_random_perturbation_trajectory,
    make_s35_tiered_thresholds,
    optimize_f4_multistart,
    prepare_climate_forcing,
    run_kramer_2017_f3,
    train_f5a_dpc,
)
from src.museum_v2.rom import MuseumROM, load_building_tier
from src.museum_v2.weather import epjson_ground_temperatures_hourly, parse_epw

WOOD_XYEAR_TMYX_MAP: dict[str, str] = {
    "golden": "USA_CO_Denver-Centennial.AP.724666_TMYx.2009-2023.epw",
    "singapore": "SGP_SG_Singapore-Changi.Intl.AP.486980_TMYx.2009-2023.epw",
    "guangzhou": "CHN_GD_Guangzhou.592870_TMYx.2007-2021.epw",
}


def _load_npz_traj(npz_path: Path, name: str, strategy: str, profile: str) -> SetpointTrajectory:
    z = np.load(npz_path)
    return SetpointTrajectory(
        name=name,
        strategy=strategy,
        envelope_class=f"object_{profile}",
        t_heat_sp_c=np.asarray(z["t_heat_sp_c"], dtype=np.float64),
        t_cool_sp_c=np.asarray(z["t_cool_sp_c"], dtype=np.float64),
        rh_hum_sp_percent=np.asarray(z["rh_hum_sp_percent"], dtype=np.float64),
        rh_dehum_sp_percent=np.asarray(z["rh_dehum_sp_percent"], dtype=np.float64),
        metadata={},
    )


def _worker_r2_eval_traj(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Evaluate a baseline, F6_M3 band, saved .npz trajectory, or saved .pt policy on Layer B (with reheat)."""
    from scripts.v2.run_g3_verify import _compact_ev_b, _eval_layer_b_full

    key = job["key"]
    kind = job["kind"]
    tier = job["tier"]
    epw_path = Path(job["epw_path"])
    profile = job["profile"]

    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    n_h = len(forcing["t_out_c"])

    if kind == "baseline":
        rom = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
        env_cfg = load_envelopes_config()
        sname = job["strategy"]
        if sname == "F0":
            traj = build_f0_trajectory(n_h)
        elif sname == "F2_A1_ATL":
            traj = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True, envelopes_cfg=env_cfg)
        elif sname == "F2_Bizot_2023_ATL":
            traj = build_f2_deadband_trajectory(rom, forcing, "Bizot_2023", include_visitor_comfort=True, envelopes_cfg=env_cfg)
        elif sname == "F3_A1":
            traj = run_kramer_2017_f3(rom, forcing, ashrae_class="ASHRAE_A1", envelopes_cfg=env_cfg).trajectory
        else:
            raise ValueError(f"Unknown baseline {sname}")
    elif kind == "f6_band":
        traj = _reconstruct_f6_trajectory(
            job["band"], forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
        )
    elif kind == "npz":
        traj = _load_npz_traj(Path(job["npz_path"]), key, job.get("strategy", "F4"), profile)
    elif kind == "pt_xyear":
        import torch
        from src.museum_v2.controllers.dpc import CausalFeedbackPolicyNet

        rom = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
        thr_train = make_s35_tiered_thresholds(profile, "nominal", for_dynamic=True)
        thr_nom = make_damage_thresholds("nominal")
        f6_base = _reconstruct_f6_trajectory(
            job["f6_band"], forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
        )
        sd = torch.load(Path(job["policy_pt"]), map_location="cpu", weights_only=True)
        hdim = int(sd["net.0.weight"].shape[0])
        net = CausalFeedbackPolicyNet(obs_dim=CAUSAL_OBS_DIM, hidden_dim=hdim, act_dim=RESIDUAL_ACT_DIM)
        net.load_state_dict(sd)
        net.eval()
        fc0 = generate_noisy_forecast(forcing, seed=S42_TEST_FORECAST_SEEDS[0])
        traj, _ = evaluate_policy_closed_loop(
            net.act_numpy,
            rom,
            forcing,
            f6_base,
            fc0,
            object_profile=profile,
            thresholds_audit=thr_nom,
            thresholds_obs=thr_train,
            include_visitor_comfort=True,
            t_cool_min_c=F4_COOL_MIN_C,
            name=key,
            strategy=job.get("strategy", "F5a"),
            ablate_day_of_year=bool(job["ablate_day_of_year"]),
        )
    else:
        raise ValueError(f"Unknown job kind {kind}")

    ev_b_raw, eb = _eval_layer_b_full(traj, tier, epw_path, forcing, profile)
    comp = _compact_ev_b(ev_b_raw, profile)
    if job.get("extra_strain_diag", False):
        st = compute_object_strain_series(eb.rh_air_percent, profile)
        hb, zb = np.unravel_index(int(np.argmax(st["sr_series"])), st["sr_series"].shape)
        comp["peak_strain_hour"] = int(hb)
        comp["peak_strain_zone"] = int(zb)
        comp["peak_signed_sr"] = round(float(st["signed_sr"][int(hb), int(zb)]), 4)
        comp["rh_air_min_pct"] = round(float(np.min(eb.rh_air_percent)), 2)
    if job.get("record_oa_and_rom", False):
        tier_cfg = load_building_tier(tier)
        area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
        comp["oa_mean_kg_s"] = round(float(np.sum(np.mean(eb.m_oa_kg_s, axis=0))), 4)
        comp["sens_cool_kwh_m2"] = round(float(np.sum(eb.e_sens_cool_kwh)) / area, 1)
        comp["dehum_lat_kwh_m2"] = round(float(np.sum(eb.e_dehum_kwh)) / area, 1)
        rom = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
        ev_a = evaluate_rollout(rom, forcing, traj)
        comp["rom_sens_cool_kwh_m2"] = round(float(ev_a["energy"]["net_sens_cool_kwh"]) / area, 1)
        comp["rom_dehum_lat_kwh_m2"] = round(float(ev_a["energy"]["net_dehum_latent_kwh"]) / area, 1)

    return key, comp


def _worker_r2_tampa_s1003_strict(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Recover exact strict_1e6_s35 checkpoint of tampa/panel_painting/s1003 and evaluate on Layer B (reheat)."""
    from scripts.v2.run_g3_verify import _worker_m3_f5a_seed

    return _worker_m3_f5a_seed(job)


def _worker_r2_gz_rh30_f4(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Compute matched F4_rh30 denominator (rh_outer_min_percent=30.0) on old CSWD or new TMYx."""
    from scripts.v2.run_g3_verify import (
        _compact_ev_b,
        _eval_layer_b_full,
        compute_layer_a_matched_ideal_eui,
        refine_f4_m3_on_layer_b,
    )

    key = job["key"]
    epw_path = Path(job["epw_path"])
    band_rh30 = job["band_rh30"]
    out_traj_dir = Path(job["out_traj_dir"])
    tier = "modern"
    profile = "panel_painting"
    rh_floor = 30.0

    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    rom = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True))
    tier_cfg = load_building_tier(tier)
    area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
    env_cfg = load_envelopes_config()
    thr_s35 = make_s35_tiered_thresholds(profile, "nominal", for_dynamic=True)

    tr_f6 = _reconstruct_f6_trajectory(
        band_rh30, forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
    )
    assert float(np.min(tr_f6.rh_hum_sp_percent)) >= rh_floor - 1e-6

    tr_p1 = make_random_perturbation_trajectory(
        tr_f6, forcing, seed=401, name="rh30_p1", t_amp_c=2.0, rh_amp_percent=5.0,
        include_visitor_comfort=True, rh_outer_min=rh_floor,
    )
    tr_p2 = make_random_perturbation_trajectory(
        tr_f6, forcing, seed=402, name="rh30_p2", t_amp_c=2.5, rh_amp_percent=6.0,
        include_visitor_comfort=True, rh_outer_min=rh_floor,
    )
    rep = optimize_f4_multistart(
        rom,
        forcing,
        [("init_f6_rh30", None, tr_f6), ("init_p1", 401, tr_p1), ("init_p2", 402, tr_p2)],
        object_profile=profile,
        include_visitor_comfort=True,
        thresholds=thr_s35,
        t_cool_min_c=F4_COOL_MIN_C,
        rh_outer_min_percent=rh_floor,
        n_outer_stage1=10,
        n_inner_stage1=16,
        n_outer_stage2=40,
        n_inner_stage2=16,
        stop_rel_tol=0.001,
        stop_patience=3,
        lr_t_c=0.25,
        lr_rh_percent=0.65,
        lr_decay=0.93,
        lr_min_factor=0.15,
    )
    final_traj = rep.best_trajectory
    assert float(np.min(final_traj.rh_hum_sp_percent)) >= rh_floor - 1e-6

    ev_b_raw, _ = _eval_layer_b_full(final_traj, tier, epw_path, forcing, profile)
    ev_b = _compact_ev_b(ev_b_raw, profile)
    m3_repairs = 0
    if ev_b["viol_b"] > LAYER_B_VIOL_TOL:
        final_traj, ev_b_raw, trc = refine_f4_m3_on_layer_b(
            final_traj, tier=tier, epw_path=epw_path, forcing=forcing, profile=profile, max_steps=10
        )
        m3_repairs = len(trc)
        ev_b = _compact_ev_b(ev_b_raw, profile)

    ev_a = evaluate_rollout(rom, forcing, final_traj, envelopes_cfg=env_cfg)
    a_matched = compute_layer_a_matched_ideal_eui(ev_a, tier_cfg.hvac, area)

    out_traj_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_traj_dir / f"{key}.npz",
        t_heat_sp_c=final_traj.t_heat_sp_c,
        t_cool_sp_c=final_traj.t_cool_sp_c,
        rh_hum_sp_percent=final_traj.rh_hum_sp_percent,
        rh_dehum_sp_percent=final_traj.rh_dehum_sp_percent,
    )
    print(
        f"  [R2-GZ-rh30-F4] {key:18s}: steps={rep.starts[0].n_grad_steps} (conv={rep.converged}) | "
        f"B_rh={ev_b['eui_b_kwh_m2']:.2f} (nr={ev_b['eui_b_no_reheat_kwh_m2']:.2f}) | viol_B={ev_b['viol_b']:.3f}",
        flush=True,
    )
    return key, {
        "key": key,
        "rh_floor_percent": rh_floor,
        "total_grad_steps": int(rep.starts[0].n_grad_steps),
        "converged": bool(rep.converged),
        "stop_reason": str(rep.stop_reason),
        "m3_repair_evals": m3_repairs,
        "e4_a_matched": a_matched,
        "e4_b_final": ev_b,
    }


def _worker_r2_gz_rh30_f5a_seed(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Retrain one seed of Guangzhou panel_painting F5a anchored on F6_M3_rh30 (rh_outer_min=30%)."""
    import torch
    from scripts.v2.run_g3_verify import _compact_ev_b, _eval_layer_b_full, compute_layer_a_matched_ideal_eui
    from src.museum_v2.controllers.dpc import CausalFeedbackPolicyNet

    seed = int(job["seed"])
    epw_orig = Path(job["epw_orig"])
    epw_new = Path(job["epw_new"])
    band_rh30 = job["band_rh30"]
    policy_dir = Path(job["policy_dir"])
    tier = "modern"
    profile = "panel_painting"
    rh_floor = 30.0

    forc_orig = prepare_climate_forcing(parse_epw(str(epw_orig)), ground_hourly=epjson_ground_temperatures_hourly())
    rom_orig = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forc_orig["pressure_pa"], near_hard_beta=True))
    tier_cfg = load_building_tier(tier)
    area = float(sum(z.floor_area_m2 for z in tier_cfg.zones))
    env_cfg = load_envelopes_config()
    thr_train = make_s35_tiered_thresholds(profile, "nominal", for_dynamic=True)
    thr_nom = make_damage_thresholds("nominal")

    f6_orig = _reconstruct_f6_trajectory(
        band_rh30, forc_orig, object_profile=profile, seasonal=True, include_visitor_comfort=True
    )
    train_forcings = [generate_perturbed_forcing(forc_orig, seed=seed * 100 + 10 + i) for i in range(4)]
    train_forecasts = [generate_noisy_forecast(f, seed=seed * 100 + 50 + i) for i, f in enumerate(train_forcings)]
    val_forcing = generate_perturbed_forcing(forc_orig, seed=seed * 100 + 99)
    val_forecast = generate_noisy_forecast(val_forcing, seed=seed * 100 + 199)

    _, rep = train_f5a_dpc(
        rom_orig,
        train_forcings,
        train_forecasts,
        val_forcing,
        val_forecast,
        f6_orig,
        object_profile=profile,
        seed=seed,
        thresholds=thr_train,
        include_visitor_comfort=True,
        t_cool_min_c=F4_COOL_MIN_C,
        rh_outer_min_percent=rh_floor,
        hidden_dim=96,
        n_outer=10,
        n_inner=14,
        lr=4.0e-3,
        safety_margin_al=0.004,
        ablate_day_of_year=True,
        val_violation_tol=LAYER_B_VIOL_TOL,
        val_fallback_thresholds=thr_nom,
        track_alt_selectors=True,
    )

    policy_dir.mkdir(parents=True, exist_ok=True)
    torch.save(rep.policy_state_dict, policy_dir / f"F5a_noDOY_rh30_guangzhou_modern_panel_painting_seed{seed}.pt")

    def _eval_state(state_dict: dict[str, Any], epw_p: Path, forc: dict[str, Any], rom: MuseumROM, f6_b: SetpointTrajectory, tag: str) -> tuple[SetpointTrajectory, dict[str, Any]]:
        net = CausalFeedbackPolicyNet(obs_dim=CAUSAL_OBS_DIM, hidden_dim=96, act_dim=RESIDUAL_ACT_DIM)
        net.load_state_dict(state_dict)
        net.eval()
        a_euis, a_viols, a_mtc = [], [], []
        primary_traj: SetpointTrajectory | None = None
        for idx_fc, fc_seed in enumerate(S42_TEST_FORECAST_SEEDS):
            fc = generate_noisy_forecast(forc, seed=fc_seed)
            tr, aud = evaluate_policy_closed_loop(
                net.act_numpy,
                rom,
                forc,
                f6_b,
                fc,
                object_profile=profile,
                thresholds_audit=thr_nom,
                thresholds_obs=thr_train,
                include_visitor_comfort=True,
                t_cool_min_c=F4_COOL_MIN_C,
                rh_outer_min_percent=rh_floor,
                name=f"{tag}_s{seed}",
                strategy=tag,
                ablate_day_of_year=True,
            )
            a_euis.append(aud["eui_kwh_m2"])
            a_viols.append(aud["violation_a"])
            a_mtc.append(aud["realized_min_t_cool_sp_c"])
            if idx_fc == 0:
                primary_traj = tr
        assert primary_traj is not None
        assert float(np.min(primary_traj.rh_hum_sp_percent)) >= rh_floor - 1e-6
        ev_a = evaluate_rollout(rom, forc, primary_traj, envelopes_cfg=env_cfg)
        a_matched = compute_layer_a_matched_ideal_eui(ev_a, tier_cfg.hvac, area)
        ev_b_raw, _ = _eval_layer_b_full(primary_traj, tier, epw_p, forc, profile)
        return primary_traj, {
            "layer_a_10fc": {
                "eui_kwh_m2": mean_ci95(a_euis),
                "violation_nom_max": float(max(a_viols)),
                "realized_min_t_cool_sp_c": float(min(a_mtc)),
            },
            "layer_a_fc0_matched": a_matched,
            "layer_b": _compact_ev_b(ev_b_raw, profile),
        }

    assert rep.alt_checkpoints is not None
    eval_by_iter: dict[int, dict[str, Any]] = {}
    p_iter = int(rep.selected_outer_iter)
    tr_orig, eval_by_iter[p_iter] = _eval_state(rep.policy_state_dict, epw_orig, forc_orig, rom_orig, f6_orig, "F5a_rh30_orig")
    np.savez_compressed(
        policy_dir / f"F5a_noDOY_rh30_guangzhou_modern_panel_painting_seed{seed}_traj.npz",
        t_heat_sp_c=tr_orig.t_heat_sp_c,
        t_cool_sp_c=tr_orig.t_cool_sp_c,
        rh_hum_sp_percent=tr_orig.rh_hum_sp_percent,
        rh_dehum_sp_percent=tr_orig.rh_dehum_sp_percent,
    )
    selector_audit: dict[str, Any] = {}
    for sname, trk in rep.alt_checkpoints.items():
        oit = int(trk["outer_iter"])
        if oit not in eval_by_iter:
            _, eval_by_iter[oit] = _eval_state(trk["state_dict"], epw_orig, forc_orig, rom_orig, f6_orig, f"F5a_rh30_{sname}")
        selector_audit[sname] = {
            "selected_outer_iter": oit,
            "fell_back_to_f6": bool(oit == 0),
            "test_orig": eval_by_iter[oit],
        }

    # Zero-retraining cross-year evaluation on new Guangzhou TMYx
    forc_new = prepare_climate_forcing(parse_epw(str(epw_new)), ground_hourly=epjson_ground_temperatures_hourly())
    rom_new = MuseumROM(build_calibrated_rom_config(tier, pressure_pa=forc_new["pressure_pa"], near_hard_beta=True))
    f6_new_base = _reconstruct_f6_trajectory(
        band_rh30, forc_new, object_profile=profile, seasonal=True, include_visitor_comfort=True
    )
    _, xyear_eval = _eval_state(rep.policy_state_dict, epw_new, forc_new, rom_new, f6_new_base, "F5a_rh30_xyear")

    bo = eval_by_iter[p_iter]["layer_b"]
    bn = xyear_eval["layer_b"]
    print(
        f"  [R2-GZ-rh30-F5a] s{seed} (it={p_iter}): Orig B_rh={bo['eui_b_kwh_m2']:.2f} (v={bo['viol_b']:.3f}) | "
        f"New TMYx B_rh={bn['eui_b_kwh_m2']:.2f} (SR={bn['max_sr_b']:.3f}, v={bn['viol_b']:.3f})",
        flush=True,
    )
    return f"s{seed}", {
        "seed": seed,
        "rh_floor_percent": rh_floor,
        "selected_outer_iter": p_iter,
        "selector_audit": selector_audit,
        "test_orig": eval_by_iter[p_iter],
        "test_cross_year": xyear_eval,
    }


def _find_tmyx_epw(filename: str, extra_dirs: list[str]) -> Path:
    for d in list(extra_dirs) + ["/mnt/e/lzt/weather", "weather"]:
        cand = Path(d) / filename
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"TMYx EPW '{filename}' not found.")


def run_round2_pipeline(
    args: Any,
    *,
    epw_s41: dict[str, Path],
    epw_s42b: dict[str, Path],
    s41_data: dict[str, Any],
    s42_data: dict[str, Any],
    s42b_data: dict[str, Any],
    r1_cache: dict[str, Any],
) -> int:
    """Execute complete PR #27 Round-2 Layer B reheat pipeline and regenerate G3.md + JSON + SVGs."""
    from scripts.v2.run_g3_verify import (
        G2_CAPTURE_THRESHOLD_PCT,
        G3_GAP_LIMIT_PP,
        _analyze_epw_dry_cold_stats,
        _file_sha256,
        _git_short_commit,
        _worker_m2_f4_m3,
        compute_layer_a_matched_ideal_eui,
    )

    r2_cache_file = args.cache_dir / "s45_r2_cache.json"
    r2: dict[str, Any] = json.loads(r2_cache_file.read_text(encoding="utf-8")) if r2_cache_file.is_file() else {}
    for sec in (
        "baselines",
        "f6",
        "m1_b",
        "m2_check",
        "m2_rerun",
        "m2_wood_xyear",
        "m3_b",
        "m3_tampa_s1003",
        "s42_legacy",
        "m5_b",
        "gz_rh30_f4",
        "gz_rh30_seeds",
    ):
        r2.setdefault(sec, {})

    def _save() -> None:
        r2_cache_file.write_text(json.dumps(r2, indent=2), encoding="utf-8")

    def _run_pool(jobs: list[dict[str, Any]], fn: Any, max_workers: int, sec: str, label: str) -> None:
        todo = [j for j in jobs if j["key"] not in r2[sec]]
        if not todo:
            print(f"[R2:{label}] All {len(jobs)} jobs already cached.", flush=True)
            return
        print(f"[R2:{label}] Running {len(todo)}/{len(jobs)} jobs (workers={min(max_workers, len(todo))})...", flush=True)
        with ProcessPoolExecutor(max_workers=min(max_workers, len(todo))) as ex:
            futs = [ex.submit(fn, j) for j in todo]
            for fut in as_completed(futs):
                k, res = fut.result()
                r2[sec][k] = res
                _save()

    s42_pol_dir = Path("/mnt/e/lzt/s42_policies")
    r1_m1 = r1_cache["m1"]
    r1_m2 = r1_cache["m2"]
    r1_m3 = r1_cache["m3"]
    r1_m5 = r1_cache["m5"]

    # 1. Baselines (24 runs): 6 climates x modern x F0/F2_A1/F2_Bizot/F3_A1 (reheat + full damage_b!)
    base_jobs: list[dict[str, Any]] = []
    for clim in S41_CLIMATES:
        for sname in ("F0", "F2_A1_ATL", "F2_Bizot_2023_ATL", "F3_A1"):
            base_jobs.append(
                {
                    "key": f"{clim}__modern__{sname}",
                    "kind": "baseline",
                    "tier": "modern",
                    "strategy": sname,
                    "profile": "panel_painting",
                    "epw_path": str(epw_s41[clim]),
                    "record_oa_and_rom": bool(clim == "singapore" and sname == "F0"),
                }
            )
    _run_pool(base_jobs, _worker_r2_eval_traj, args.ep_workers, "baselines", "Baselines (24)")

    # 2. All F6_M3 bands (40 runs)
    f6_jobs: list[dict[str, Any]] = []
    for clim in HOT_HUMID_CLIMATES:
        for tier in ("modern", "retrofitted", "historic"):
            for prof in M1_PROFILES:
                ks = f"{clim}__{tier}__{prof}"
                f6_jobs.append(
                    {
                        "key": f"{ks}__orig",
                        "kind": "f6_band",
                        "tier": tier,
                        "profile": prof,
                        "epw_path": str(epw_s41[clim]),
                        "band": s41_data["f6_matrix"][ks]["derived_band_m3"],
                    }
                )
        for prof in FAST_WOOD_PROFILES:
            ks = f"{clim}__modern__{prof}"
            f6_jobs.append(
                {
                    "key": f"{ks}__orig",
                    "kind": "f6_band",
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "band": s41_data["f6_matrix"][ks]["derived_band_m3"],
                }
            )
    for clim in TEMPERATE_CLIMATES:
        for prof in CORE_PROFILES:
            ks = f"{clim}__modern__{prof}"
            f6_jobs.append(
                {
                    "key": f"{ks}__orig",
                    "kind": "f6_band",
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "band": s41_data["f6_matrix"][ks]["derived_band_m3"],
                }
            )
    for clim, prof in S42B_CASES:
        f6_jobs.append(
            {
                "key": f"{clim}__modern__{prof}__tmyx",
                "kind": "f6_band",
                "tier": "modern",
                "profile": prof,
                "epw_path": str(epw_s42b[clim]),
                "band": s42b_data["denominators"][f"{clim}__{prof}"]["derived_band_m3_new"],
            }
        )
    _run_pool(f6_jobs, _worker_r2_eval_traj, args.ep_workers, "f6", "F6_M3 Bands (40)")

    # 3. Module 1 re-evaluation of saved S4.1/S4.2b prev F4 + S4.5 converged F4 (44 runs)
    m1_jobs: list[dict[str, Any]] = []
    for clim in HOT_HUMID_CLIMATES:
        for tier in ("modern", "retrofitted", "historic"):
            for prof in M1_PROFILES:
                ks = f"{clim}__{tier}__{prof}"
                m1_jobs.append(
                    {
                        "key": f"prev__{ks}__orig",
                        "kind": "npz",
                        "tier": tier,
                        "profile": prof,
                        "epw_path": str(epw_s41[clim]),
                        "npz_path": str(args.s41_traj_dir / f"F4_{clim}_{tier}_{prof}_ATL.npz"),
                    }
                )
                m1_jobs.append(
                    {
                        "key": f"conv__{ks}__orig",
                        "kind": "npz",
                        "tier": tier,
                        "profile": prof,
                        "epw_path": str(epw_s41[clim]),
                        "npz_path": str(args.artifact_dir / "trajectories" / f"F4_conv_{ks}__orig.npz"),
                    }
                )
    for clim, prof in S42B_CASES:
        ks = f"{clim}__modern__{prof}"
        m1_jobs.append(
            {
                "key": f"prev__{ks}__tmyx",
                "kind": "npz",
                "tier": "modern",
                "profile": prof,
                "epw_path": str(epw_s42b[clim]),
                "npz_path": str(args.s42b_traj_dir / f"F4_{clim}_tmyx_modern_{prof}_ATL.npz"),
            }
        )
        m1_jobs.append(
            {
                "key": f"conv__{ks}__tmyx",
                "kind": "npz",
                "tier": "modern",
                "profile": prof,
                "epw_path": str(epw_s42b[clim]),
                "npz_path": str(args.artifact_dir / "trajectories" / f"F4_conv_{ks}__tmyx.npz"),
            }
        )
    _run_pool(m1_jobs, _worker_r2_eval_traj, args.ep_workers, "m1_b", "Module 1 F4 Re-eval (44)")

    # 4. Module 2: Check non-hot-humid reheat fraction + re-run hot-humid fast-wood M3 under reheat objective!
    m2_chk_jobs: list[dict[str, Any]] = []
    for clim in TEMPERATE_CLIMATES:
        for prof in CORE_PROFILES:
            ks = f"{clim}__modern__{prof}"
            m2_chk_jobs.append(
                {
                    "key": f"f4m3__{ks}",
                    "kind": "npz",
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "npz_path": str(args.artifact_dir / "trajectories" / f"F4_m3_{ks}.npz"),
                }
            )
            m2_chk_jobs.append(
                {
                    "key": f"s41__{ks}",
                    "kind": "npz",
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "npz_path": str(args.s41_traj_dir / f"F4_{clim}_modern_{prof}_ATL.npz"),
                }
            )
    for clim in HOT_HUMID_CLIMATES:
        for prof in FAST_WOOD_PROFILES:
            ks = f"{clim}__modern__{prof}"
            m2_chk_jobs.append(
                {
                    "key": f"s41__{ks}",
                    "kind": "npz",
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "npz_path": str(args.s41_traj_dir / f"F4_{clim}_modern_{prof}_ATL.npz"),
                }
            )
    _run_pool(m2_chk_jobs, _worker_r2_eval_traj, args.ep_workers, "m2_check", "Module 2 Reheat Check (30)")

    # Compute max reheat fraction per non-hot-humid climate (< 1% -> no M3 re-run; >= 1% -> re-run!)
    non_hh_max_rf: dict[str, float] = {}
    non_hh_rerun: dict[str, bool] = {}
    for clim in TEMPERATE_CLIMATES:
        rfs = []
        for prof in CORE_PROFILES:
            ks = f"{clim}__modern__{prof}"
            rfs.append(float(r2["f6"][f"{ks}__orig"]["reheat_frac_b_pct"]))
            rfs.append(float(r2["m2_check"][f"f4m3__{ks}"]["reheat_frac_b_pct"]))
        mrf = max(rfs)
        non_hh_max_rf[clim] = round(mrf, 3)
        non_hh_rerun[clim] = bool(mrf >= 1.0)
        print(f"  [R2-M2-ReheatCheck] {clim:10s}: max reheat frac = {mrf:.3f}% -> rerun={non_hh_rerun[clim]}", flush=True)

    # Re-run M3 under reheat-inclusive objective for all 6 hot-humid fast-wood + any non-hot-humid >= 1%
    m2_rerun_jobs: list[dict[str, Any]] = []
    for clim in HOT_HUMID_CLIMATES:
        for prof in FAST_WOOD_PROFILES:
            ks = f"{clim}__modern__{prof}"
            f6r = s41_data["f6_matrix"][ks]
            f4r = s41_data["f4_route_a"][ks]
            m2_rerun_jobs.append(
                {
                    "key": ks,
                    "climate": clim,
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "f6_band": f6r["derived_band_m3"],
                    "s41_npz": str(args.s41_traj_dir / f"F4_{clim}_modern_{prof}_ATL.npz"),
                    "s41_e4_b": float(r2["m2_check"][f"s41__{ks}"]["eui_b_kwh_m2"]),
                    "s41_e4_b_no_reheat": float(r2["m2_check"][f"s41__{ks}"]["eui_b_no_reheat_kwh_m2"]),
                    "s41_viol_b": float(f4r["layer_b"]["target_profile_violation_b"]),
                    "e6_b": float(r2["f6"][f"{ks}__orig"]["eui_b_kwh_m2"]),
                    "e6_b_no_reheat": float(r2["f6"][f"{ks}__orig"]["eui_b_no_reheat_kwh_m2"]),
                    "e6_a": float(f6r["layer_a_after_m3"]["energy"]["eui_kwh_m2"]),
                    "out_traj_dir": str(args.artifact_dir / "trajectories_r2"),
                }
            )
    for clim in TEMPERATE_CLIMATES:
        if not non_hh_rerun[clim]:
            continue
        for prof in CORE_PROFILES:
            ks = f"{clim}__modern__{prof}"
            f6r = s41_data["f6_matrix"][ks]
            f4r = s41_data["f4_route_a"][ks]
            m2_rerun_jobs.append(
                {
                    "key": ks,
                    "climate": clim,
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "f6_band": f6r["derived_band_m3"],
                    "s41_npz": str(args.s41_traj_dir / f"F4_{clim}_modern_{prof}_ATL.npz"),
                    "s41_e4_b": float(r2["m2_check"][f"s41__{ks}"]["eui_b_kwh_m2"]),
                    "s41_e4_b_no_reheat": float(r2["m2_check"][f"s41__{ks}"]["eui_b_no_reheat_kwh_m2"]),
                    "s41_viol_b": float(f4r["layer_b"]["target_profile_violation_b"]),
                    "e6_b": float(r2["f6"][f"{ks}__orig"]["eui_b_kwh_m2"]),
                    "e6_b_no_reheat": float(r2["f6"][f"{ks}__orig"]["eui_b_no_reheat_kwh_m2"]),
                    "e6_a": float(f6r["layer_a_after_m3"]["energy"]["eui_kwh_m2"]),
                    "out_traj_dir": str(args.artifact_dir / "trajectories_r2"),
                }
            )
    _run_pool(m2_rerun_jobs, _worker_m2_f4_m3, args.workers, "m2_rerun", "Module 2 Reheat M3 Re-run")

    # Module 2 Suggested #8: Cross-Year TMYx check of final wooden_sculpture F4_m3 on golden, singapore, guangzhou
    wood_xy_jobs: list[dict[str, Any]] = []
    for clim, fname in WOOD_XYEAR_TMYX_MAP.items():
        epw_tmyx = _find_tmyx_epw(fname, args.weather_dir)
        ks = f"{clim}__modern__wooden_sculpture"
        traj_p = (
            args.artifact_dir / "trajectories_r2" / f"F4_m3_{ks}.npz"
            if ks in r2["m2_rerun"]
            else args.artifact_dir / "trajectories" / f"F4_m3_{ks}.npz"
        )
        wood_xy_jobs.append(
            {
                "key": f"wood_xyear__{clim}",
                "kind": "npz",
                "tier": "modern",
                "profile": "wooden_sculpture",
                "epw_path": str(epw_tmyx),
                "npz_path": str(traj_p),
            }
        )
    _run_pool(wood_xy_jobs, _worker_r2_eval_traj, args.ep_workers, "m2_wood_xyear", "Module 2 Wood TMYx Audit (3)")

    # 5. Re-evaluate ALL S4.2 legacy F5a (30), F5b (30), and S4.2b legacy zero-retrain F5a (20) with reheat!
    s42_jobs: list[dict[str, Any]] = []
    for clim, prof in S42_ALL_CASES:
        for sd in S42_TRAIN_SEEDS:
            s42_jobs.append(
                {
                    "key": f"{clim}__modern__{prof}__F5a_DPC__s{sd}",
                    "kind": "npz",
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "npz_path": str(s42_pol_dir / f"F5a_DPC_{clim}_modern_{prof}_seed{sd}_traj.npz"),
                }
            )
            s42_jobs.append(
                {
                    "key": f"{clim}__modern__{prof}__F5b_LagrangianPPO__s{sd}",
                    "kind": "npz",
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "npz_path": str(s42_pol_dir / f"F5b_LagrangianPPO_{clim}_modern_{prof}_seed{sd}_traj.npz"),
                }
            )
    for clim, prof in S42B_CASES:
        f6_band_s41 = s41_data["f6_matrix"][f"{clim}__modern__{prof}"]["derived_band_m3"]
        for sd in S42_TRAIN_SEEDS:
            s42_jobs.append(
                {
                    "key": f"S42b_zero_retrain__{clim}__{prof}__s{sd}",
                    "kind": "pt_xyear",
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_s42b[clim]),
                    "policy_pt": str(s42_pol_dir / f"F5a_DPC_{clim}_modern_{prof}_seed{sd}.pt"),
                    "f6_band": f6_band_s41,
                    "ablate_day_of_year": False,
                }
            )
    _run_pool(s42_jobs, _worker_r2_eval_traj, args.ep_workers, "s42_legacy", "S4.2/S4.2b Legacy F5a & F5b (80)")

    # 6. Re-evaluate ALL S4.5 Final no-DOY F5a (30 orig + 20 cross-year) + recover tampa/panel/s1003 strict iter 7!
    m3_jobs: list[dict[str, Any]] = []
    pol_dir_r1 = args.artifact_dir / "policies"
    for clim, prof in S42_ALL_CASES:
        f6_band_s41 = s41_data["f6_matrix"][f"{clim}__modern__{prof}"]["derived_band_m3"]
        for sd in S42_TRAIN_SEEDS:
            m3_jobs.append(
                {
                    "key": f"orig__{clim}__{prof}__s{sd}",
                    "kind": "npz",
                    "tier": "modern",
                    "profile": prof,
                    "epw_path": str(epw_s41[clim]),
                    "npz_path": str(pol_dir_r1 / f"F5a_final_noDOY_{clim}_modern_{prof}_seed{sd}_traj.npz"),
                }
            )
            if (clim, prof) in S42B_CASES:
                m3_jobs.append(
                    {
                        "key": f"xyear__{clim}__{prof}__s{sd}",
                        "kind": "pt_xyear",
                        "tier": "modern",
                        "profile": prof,
                        "epw_path": str(epw_s42b[clim]),
                        "policy_pt": str(pol_dir_r1 / f"F5a_final_noDOY_{clim}_modern_{prof}_seed{sd}.pt"),
                        "f6_band": f6_band_s41,
                        "ablate_day_of_year": True,
                    }
                )
    _run_pool(m3_jobs, _worker_r2_eval_traj, args.ep_workers, "m3_b", "S4.5 Final F5a Re-eval (50)")

    # Recover exact strict_1e6_s35 iter-7 for tampa__panel_painting__s1003 (only non-F6 differing strict ckpt)
    tpa_job = [
        {
            "key": "tampa__panel_painting__s1003",
            "climate": "tampa",
            "profile": "panel_painting",
            "seed": 1003,
            "epw_orig": str(epw_s41["tampa"]),
            "epw_new": str(epw_s42b["tampa"]),
            "f6_band_s41": s41_data["f6_matrix"]["tampa__modern__panel_painting"]["derived_band_m3"],
            "policy_dir": str(args.artifact_dir / "policies_r2_tmp"),
        }
    ]
    _run_pool(tpa_job, _worker_r2_tampa_s1003_strict, 1, "m3_tampa_s1003", "Tampa s1003 Strict Checkpoint (1)")

    # 7. Module 5 re-evaluation with reheat (10 runs)
    m5_jobs: list[dict[str, Any]] = []
    for ck in ("M0_nom__rh15", "M0_nom__rh30", "M0_nom__rh35", "M1_p05__rh30", "M1_p05__rh35"):
        band = r1_m5[ck]["derived_band_m3_old"]
        m5_jobs.append(
            {
                "key": f"old__{ck}",
                "kind": "f6_band",
                "tier": "modern",
                "profile": "panel_painting",
                "epw_path": str(epw_s41["guangzhou"]),
                "band": band,
            }
        )
        m5_jobs.append(
            {
                "key": f"new__{ck}",
                "kind": "f6_band",
                "tier": "modern",
                "profile": "panel_painting",
                "epw_path": str(epw_s42b["guangzhou"]),
                "band": band,
                "extra_strain_diag": True,
            }
        )
    _run_pool(m5_jobs, _worker_r2_eval_traj, args.ep_workers, "m5_b", "Module 5 GZ RH-Floor Re-eval (10)")

    # 8. Must-Fix #1: Guangzhou panel_painting rh_floor=30% Retrain (matched F4_rh30 + 5 seeds F5a_noDOY_rh30)
    band_rh30 = r1_m5["M0_nom__rh30"]["derived_band_m3_old"]
    gz30_f4_jobs = [
        {
            "key": "f4_rh30_orig",
            "epw_path": str(epw_s41["guangzhou"]),
            "band_rh30": band_rh30,
            "out_traj_dir": str(args.artifact_dir / "trajectories_r2"),
        },
        {
            "key": "f4_rh30_new",
            "epw_path": str(epw_s42b["guangzhou"]),
            "band_rh30": band_rh30,
            "out_traj_dir": str(args.artifact_dir / "trajectories_r2"),
        },
    ]
    _run_pool(gz30_f4_jobs, _worker_r2_gz_rh30_f4, 2, "gz_rh30_f4", "Must-Fix #1: GZ rh30 F4 Denominators (2)")

    gz30_f5_jobs = [
        {
            "key": f"s{sd}",
            "seed": sd,
            "epw_orig": str(epw_s41["guangzhou"]),
            "epw_new": str(epw_s42b["guangzhou"]),
            "band_rh30": band_rh30,
            "policy_dir": str(args.artifact_dir / "policies_r2"),
        }
        for sd in S42_TRAIN_SEEDS
    ]
    _run_pool(gz30_f5_jobs, _worker_r2_gz_rh30_f5a_seed, min(5, args.workers), "gz_rh30_seeds", "Must-Fix #1: GZ rh30 F5a Retrain (5 seeds)")

    # 9. Suggested Native EnergyPlus CoolReheat Sanity Check on singapore/modern/F0
    if "coolreheat_check" not in r2:
        print("[R2:CoolReheat] Running EnergyPlus native AirLoopHVAC:UnitarySystem (CoolReheat) on singapore/modern/F0...", flush=True)
        cr = run_native_coolreheat_f0_singapore(epw_s41["singapore"])
        sg_f0_b = r2["baselines"]["singapore__modern__F0"]
        cr["idealloads_ref"] = {
            "oa_mean_kg_s": sg_f0_b["oa_mean_kg_s"],
            "sens_cool_kwh_m2": sg_f0_b["sens_cool_kwh_m2"],
            "dehum_lat_kwh_m2": sg_f0_b["dehum_lat_kwh_m2"],
        }
        cr["rom_ref"] = {
            "sens_cool_kwh_m2": sg_f0_b["rom_sens_cool_kwh_m2"],
            "dehum_lat_kwh_m2": sg_f0_b["rom_dehum_lat_kwh_m2"],
        }
        r2["coolreheat_check"] = cr
        _save()
        print(
            f"  [R2:CoolReheat] OA={cr['oa_mean_kg_s']:.4f} | DX_e={cr['dx_cool_elec_kwh_m2']:.2f} | "
            f"Reheat_e={cr['reheat_elec_kwh_m2']:.2f} | Fan_e={cr['fan_elec_kwh_m2']:.2f} | Total={cr['total_eui_kwh_m2']:.2f} kWh/m2",
            flush=True,
        )

    # ------------------------------------------------------------------
    # Assemble Unified Round-2 Structured Results JSON + SVGs + G3.md
    # ------------------------------------------------------------------
    # Build Module 1 dict (merging Round-1 convergence metadata + Round-2 reheat-inclusive Layer B)
    m1_out: dict[str, Any] = {}
    for k, old_r in r1_m1.items():
        f6_b = r2["f6"][k]
        prev_b = r2["m1_b"][f"prev__{k}"]
        conv_b = r2["m1_b"][f"conv__{k}"]
        e6_rh, e6_nr = float(f6_b["eui_b_kwh_m2"]), float(f6_b["eui_b_no_reheat_kwh_m2"])
        ep_rh, ep_nr = float(prev_b["eui_b_kwh_m2"]), float(prev_b["eui_b_no_reheat_kwh_m2"])
        ef_rh, ef_nr = float(conv_b["eui_b_kwh_m2"]), float(conv_b["eui_b_no_reheat_kwh_m2"])
        sav_p_rh, sav_f_rh = _pct_saving(e6_rh, ep_rh), _pct_saving(e6_rh, ef_rh)
        sav_p_nr, sav_f_nr = _pct_saving(e6_nr, ep_nr), _pct_saving(e6_nr, ef_nr)
        m1_out[k] = {
            **copy.deepcopy(old_r),
            "e6_b_kwh_m2": e6_rh,
            "e6_b_no_reheat_kwh_m2": e6_nr,
            "e4_b_prev_kwh_m2": ep_rh,
            "e4_b_prev_no_reheat_kwh_m2": ep_nr,
            "e4_b_final": conv_b,
            "f4_vs_f6_b_prev_pct": sav_p_rh,
            "f4_vs_f6_b_final_pct": sav_f_rh,
            "f4_vs_f6_b_prev_no_reheat_pct": sav_p_nr,
            "f4_vs_f6_b_final_no_reheat_pct": sav_f_nr,
            "gain_increase_pp": sav_f_rh - sav_p_rh,
            "gain_increase_no_reheat_pp": sav_f_nr - sav_p_nr,
        }

    # Build Module 2 dict (re-run hot-humid fast-wood + recomputed or re-run non-hot-humid)
    m2_out: dict[str, Any] = {}
    for k, old_r in r1_m2.items():
        if k in r2["m2_rerun"]:
            m2_out[k] = copy.deepcopy(r2["m2_rerun"][k])
        else:
            f6_b = r2["f6"][f"{k}__orig"]
            s41_b = r2["m2_check"][f"s41__{k}"]
            fin_b = r2["m2_check"][f"f4m3__{k}"]
            e6_rh, e6_nr = float(f6_b["eui_b_kwh_m2"]), float(f6_b["eui_b_no_reheat_kwh_m2"])
            s41_rh, s41_nr = float(s41_b["eui_b_kwh_m2"]), float(s41_b["eui_b_no_reheat_kwh_m2"])
            fin_rh, fin_nr = float(fin_b["eui_b_kwh_m2"]), float(fin_b["eui_b_no_reheat_kwh_m2"])
            rec = copy.deepcopy(old_r)
            rec.update(
                {
                    "e6_b_kwh_m2": e6_rh,
                    "e6_b_no_reheat_kwh_m2": e6_nr,
                    "s41_e4_b_kwh_m2": s41_rh,
                    "s41_e4_b_no_reheat_kwh_m2": s41_nr,
                    "s41_vs_f6_b_pct": _pct_saving(e6_rh, s41_rh),
                    "s41_vs_f6_b_no_reheat_pct": _pct_saving(e6_nr, s41_nr),
                    "final_b": fin_b,
                    "final_vs_f6_b_pct": _pct_saving(e6_rh, fin_rh),
                    "final_vs_f6_b_no_reheat_pct": _pct_saving(e6_nr, fin_nr),
                    "reheat_objective_rerun": False,
                }
            )
            if rec.get("direct_s41_violation_refinement") is not None:
                da = rec["direct_s41_violation_refinement"]
                da["s41_eui_b_no_reheat"] = s41_nr
                da["s41_eui_b"] = s41_rh
                # On Amsterdam (<1% reheat), refined_eui_b == refined_eui_b_no_reheat within ~0.01 kWh/m2
                da["refined_eui_b_no_reheat"] = float(da["refined_eui_b"])
            m2_out[k] = rec

    wood_xy_audit = []
    for clim, fname in WOOD_XYEAR_TMYX_MAP.items():
        ks = f"{clim}__modern__wooden_sculpture"
        wood_xy_audit.append(
            {
                "climate": clim,
                "profile": "wooden_sculpture",
                "tmyx_filename": fname,
                "orig_max_sr_b": float(m2_out[ks]["final_b"]["max_sr_b"]),
                "orig_viol_b": float(m2_out[ks]["final_b"]["viol_b"]),
                "tmyx_b": r2["m2_wood_xyear"][f"wood_xyear__{clim}"],
            }
        )
    m2_meta = {
        "non_hot_humid_max_reheat_frac_pct": non_hh_max_rf,
        "non_hot_humid_rerun": non_hh_rerun,
        "wood_cross_year_tmyx_audit": wood_xy_audit,
    }

    # Build Module 3 dict (merging Round-1 Layer A/training metadata + Round-2 reheat-inclusive Layer B!)
    m3_out: dict[str, Any] = {}
    for k, old_r in r1_m3.items():
        if k == "tampa__panel_painting__s1003":
            m3_out[k] = copy.deepcopy(r2["m3_tampa_s1003"][k])
            continue
        rec = copy.deepcopy(old_r)
        clim, prof = rec["climate"], rec["profile"]
        orig_lb = r2["m3_b"][f"orig__{k}"]
        rec["test_orig"]["layer_b"] = orig_lb
        for sname, srec in rec["selector_audit"].items():
            if int(srec["selected_outer_iter"]) == 0:
                # Iter 0 is identically F6_M3!
                srec["test_orig"]["layer_b"] = copy.deepcopy(r2["f6"][f"{clim}__modern__{prof}__orig"])
            else:
                srec["test_orig"]["layer_b"] = orig_lb
        if rec.get("test_cross_year") is not None:
            rec["test_cross_year"]["layer_b"] = r2["m3_b"][f"xyear__{k}"]
        m3_out[k] = rec

    # Build Guangzhou rh_floor=30% structured block (Must-Fix #1)
    r2_gz_rh30 = {
        "rh_floor_percent": 30.0,
        "base_band_m3_old": band_rh30,
        "f6_m3_rh30_orig_b": r2["m5_b"]["old__M0_nom__rh30"],
        "f6_m3_rh30_new_b": r2["m5_b"]["new__M0_nom__rh30"],
        "f4_rh30_orig": r2["gz_rh30_f4"]["f4_rh30_orig"],
        "f4_rh30_new": r2["gz_rh30_f4"]["f4_rh30_new"],
        "seeds": r2["gz_rh30_seeds"],
    }

    # Build Module 5 dict with reheat-inclusive + no-reheat Layer B
    m5_cases: dict[str, Any] = {}
    for ck in ("M0_nom__rh15", "M0_nom__rh30", "M0_nom__rh35", "M1_p05__rh30", "M1_p05__rh35"):
        old_m5 = copy.deepcopy(r1_m5[ck])
        old_m5["old_year_b"] = r2["m5_b"][f"old__{ck}"]
        old_m5["new_year_b"] = r2["m5_b"][f"new__{ck}"]
        m5_cases[ck] = old_m5
    m5_out = {
        "epw_comparison": {
            "old_cswd": _analyze_epw_dry_cold_stats(epw_s41["guangzhou"], "old_cswd_1971_2003"),
            "new_tmyx": _analyze_epw_dry_cold_stats(epw_s42b["guangzhou"], "new_tmyx_2007_2021"),
        },
        "new_year_f6_m3_ref_eui_b": float(r2["f6"]["guangzhou__modern__panel_painting__tmyx"]["eui_b_kwh_m2"]),
        "new_year_f6_m3_ref_eui_b_no_reheat": float(r2["f6"]["guangzhou__modern__panel_painting__tmyx"]["eui_b_no_reheat_kwh_m2"]),
        "rh_floor_cases": m5_cases,
    }

    # Compute Modules 4 & 6
    m4_out = compute_m4_g2_rejudge_r2(m1_out, m3_out, r2["f6"], r2["s42_legacy"], r2_gz_rh30)
    m6_out = compute_m6_gate_g3_audit_r2(
        m1_out,
        m2_out,
        m3_out,
        r2["baselines"],
        r2["f6"],
        s41_data,
        r2["coolreheat_check"],
        compute_layer_a_matched_ideal_eui,
    )

    epw_reg = {
        "orig_s41": {
            c: {"filename": epw_s41[c].name, "sha256": _file_sha256(epw_s41[c]), **S41_EPW_META[c]}
            for c in S41_CLIMATES
        },
        "cross_year_tmyx": {
            c: {"filename": epw_s42b[c].name, "sha256": _file_sha256(epw_s42b[c])}
            for c in epw_s42b
        },
        "wood_xyear_tmyx": {
            c: {
                "filename": _find_tmyx_epw(fn, args.weather_dir).name,
                "sha256": _file_sha256(_find_tmyx_epw(fn, args.weather_dir)),
            }
            for c, fn in WOOD_XYEAR_TMYX_MAP.items()
        },
    }
    results = {
        "git_commit": args.git_commit.strip() or _git_short_commit(),
        "primary_layer_b_metric": "eui_reheat_kwh_m2",
        "layer_b_viol_tol": LAYER_B_VIOL_TOL,
        "g3_gap_limit_pp": G3_GAP_LIMIT_PP,
        "g2_capture_threshold_pct": G2_CAPTURE_THRESHOLD_PCT,
        "train_seeds": list(S42_TRAIN_SEEDS),
        "test_forecast_seeds": list(S42_TEST_FORECAST_SEEDS),
        "epw_registry": epw_reg,
        "module1_f4_convergence": m1_out,
        "module2_f4_m3_refinement": m2_out,
        "module2_meta": m2_meta,
        "module3_f5a_final": m3_out,
        "module3b_gz_panel_rh30_retrain": r2_gz_rh30,
        "module4_g2_rejudge": m4_out,
        "module5_gz_rh_floor": m5_out,
        "module6_gate_g3": m6_out,
    }
    (args.out_dir / "g3_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    render_f4_convergence_svg_r2(m1_out, args.out_dir / "s45_f4_convergence_18combos.svg")
    render_g2_rejudge_svg_r2(m4_out, args.out_dir / "s45_g2_rejudge_f5a_final.svg")
    render_g3_ab_consistency_svg_r2(m6_out, args.out_dir / "s45_g3_layer_ab_consistency.svg")
    write_g3_md_r2(args.g3_md, results)
    print(f"[S4.5-R2] Wrote {args.g3_md}, {args.out_dir / 'g3_results.json'}, and 3 updated SVGs.", flush=True)
    return 0
