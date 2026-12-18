"""Round-2 orchestration workers for PR #27 (Reheat-Inclusive Layer B, M2 Re-Run, GZ rh30 Retrain)."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
import copy
import json
from pathlib import Path
from typing import Any

import numpy as np

from scripts.v2.diagnose_s35_strain_gap import compute_object_strain_series
from scripts.v2.g3_coolreheat import run_native_coolreheat_f0_singapore, run_native_coolreheat_singapore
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
    "amsterdam": "NLD_NH_Amsterdam-Schipol.AP.062400_TMYx.2009-2023.epw",
    "chicago": "USA_IL_Chicago.OHare.Intl.AP.725300_TMYx.2009-2023.epw",
    "tampa": "USA_FL_Tampa.Intl.AP.722110_TMYx.2009-2023.epw",
}


def _worker_r3_m1_homotopy_blend(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Evaluate convex homotopy blend alpha*F4 + (1-alpha)*F6_M3 on Layer B (PR #27 Round 2 Must-Fix #2)."""
    from scripts.v2.run_g3_verify import _compact_ev_b, _eval_layer_b_full

    key = job["key"]
    tier = job["tier"]
    profile = job["profile"]
    alpha = float(job["alpha"])
    epw_path = Path(job["epw_path"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())

    f4_tr = _load_npz_traj(Path(job["f4_npz"]), key, "F4", profile)
    f6_tr = _reconstruct_f6_trajectory(
        job["f6_band"], forcing, object_profile=profile, seasonal=True, include_visitor_comfort=True
    )

    th = alpha * f4_tr.t_heat_sp_c + (1.0 - alpha) * f6_tr.t_heat_sp_c
    tc = np.maximum(F4_COOL_MIN_C, alpha * f4_tr.t_cool_sp_c + (1.0 - alpha) * f6_tr.t_cool_sp_c)
    th = np.minimum(th, tc)
    rhh = alpha * f4_tr.rh_hum_sp_percent + (1.0 - alpha) * f6_tr.rh_hum_sp_percent
    rhd = alpha * f4_tr.rh_dehum_sp_percent + (1.0 - alpha) * f6_tr.rh_dehum_sp_percent
    if "rh_floor_percent" in job and job["rh_floor_percent"] is not None:
        rfl = float(job["rh_floor_percent"])
        rhh = np.maximum(rhh, rfl)
        rhd = np.maximum(rhd, rfl)
    rhh = np.minimum(rhh, rhd)

    blend = SetpointTrajectory(
        name=key,
        strategy=f"F4_homotopy_a{alpha:.2f}",
        envelope_class=f"object_{profile}",
        t_heat_sp_c=th,
        t_cool_sp_c=tc,
        rh_hum_sp_percent=rhh,
        rh_dehum_sp_percent=rhd,
        metadata={"homotopy_alpha": alpha},
    )
    ev_b, _ = _eval_layer_b_full(blend, tier, epw_path, forcing, profile)
    comp = _compact_ev_b(ev_b, profile)
    comp["homotopy_alpha"] = alpha
    comp["realized_min_t_cool_sp_c"] = float(np.min(tc))
    return key, comp


def _worker_r3_coolreheat_case(job: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Run EnergyPlus native CoolReheat on singapore/modern/panel_painting for F0, F6_M3, F4, or F5a seed."""
    key = job["key"]
    epw_path = Path(job["epw_path"])
    forcing = prepare_climate_forcing(parse_epw(str(epw_path)), ground_hourly=epjson_ground_temperatures_hourly())
    kind = job["kind"]
    if kind == "F0":
        traj = None
    elif kind == "f6_band":
        traj = _reconstruct_f6_trajectory(
            job["band"], forcing, object_profile="panel_painting", seasonal=True, include_visitor_comfort=True
        )
    elif kind == "npz":
        traj = _load_npz_traj(Path(job["npz_path"]), key, job["strategy"], "panel_painting")
    else:
        raise ValueError(f"Unknown CoolReheat kind: {kind}")

    res = run_native_coolreheat_singapore(
        epw_path,
        trajectory=traj,
        case_label=job["label"],
        profile="panel_painting",
        forcing=forcing,
    )
    return key, res


def _run_r3_reheat_self_consistency_audit(
    epw_singapore: Path,
    s41_data: dict[str, Any],
    artifact_dir: Path,
) -> dict[str, Any]:
    """PR #27 Round-2 Must-Fix #1: apply reheat.py directly to Layer A's 8760h outputs (6 cases) + historic A vs B diagnostic."""
    from scripts.v2.run_g3_verify import _traj_to_hmap
    from src.museum_v2.eplus import (
        build_museum_epjson,
        compute_coil_reheat_from_arrays,
        compute_eplus_reheat_electricity,
        run_energyplus_simulation,
    )

    forcing = prepare_climate_forcing(parse_epw(str(epw_singapore)), ground_hourly=epjson_ground_temperatures_hourly())
    n_h = len(forcing["t_out_c"])

    audit_rows: list[dict[str, Any]] = []
    kink_rows: list[dict[str, Any]] = []

    for tier in ("modern", "historic"):
        cfg = build_calibrated_rom_config(tier, pressure_pa=forcing["pressure_pa"], near_hard_beta=True)
        rom = MuseumROM(cfg)
        area = float(sum(z.floor_area_m2 for z in cfg.zones))
        cp = float(cfg.constants.cp_air_j_kg_k)

        f6_band = s41_data["f6_matrix"][f"singapore__{tier}__panel_painting"]["derived_band_m3"]
        f4_npz = artifact_dir / "trajectories" / f"F4_conv_singapore__{tier}__panel_painting__orig.npz"
        trajs = {
            "F0": build_f0_trajectory(n_h),
            "F6_M3": _reconstruct_f6_trajectory(
                f6_band, forcing, object_profile="panel_painting", seasonal=True, include_visitor_comfort=True
            ),
            "F4_final": _load_npz_traj(f4_npz, f"F4_{tier}", "F4", "panel_painting"),
        }

        for sname, traj in trajs.items():
            out_a = rom.forward(
                t_out_c=forcing["t_out_c"],
                rh_out_percent=forcing["rh_out_percent"],
                solar_rad_w_m2=forcing["solar_rad_w_m2"],
                occupancy_frac=forcing["occupancy_frac"],
                lighting_frac=forcing["lighting_frac"],
                equipment_frac=forcing["equipment_frac"],
                t_ground_c=forcing["t_ground_c"],
                pressure_pa=forcing["pressure_pa"],
                t_heat_sp_c=traj.t_heat_sp_c,
                t_cool_sp_c=traj.t_cool_sp_c,
                rh_hum_sp_percent=traj.rh_hum_sp_percent,
                rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
            )
            q_oa_a = out_a["m_vent_kg_s"] * cp * (forcing["t_out_c"][:, None] - out_a["t_air_c"])
            q_z_cool_a = np.maximum(out_a["q_sens_cool_w"] - q_oa_a, 0.0)
            post = compute_coil_reheat_from_arrays(
                t_air_c=out_a["t_air_c"],
                rh_air_percent=out_a["rh_air_percent"],
                w_air_kg_kg=out_a["w_air_kg_kg"],
                e_sens_heat_kwh=out_a["e_sens_heat_kwh"],
                e_sens_cool_kwh=out_a["e_sens_cool_kwh"],
                e_zone_sens_cool_kwh=q_z_cool_a / 1000.0,
                e_hum_kwh=out_a["e_hum_kwh"],
                e_dehum_kwh=out_a["e_dehum_latent_kwh"],
                m_oa_kg_s=out_a["m_vent_kg_s"],
                m_infil_kg_s=out_a["m_infil_kg_s"],
                t_out_c=forcing["t_out_c"],
                rh_out_percent=forcing["rh_out_percent"],
                rom_config=cfg,
                pressure_pa=float(forcing["pressure_pa"]),
                rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
                total_area_m2=area,
            )
            a_rh = float(np.sum(out_a["e_reheat_elec_kwh"])) / area
            p_rh = float(post.reheat_eui_kwh_m2)
            a_tot = float(np.sum(out_a["e_total_elec_kwh"])) / area
            p_tot = float(post.eui_reheat_kwh_m2)
            abs_rh_diff = abs(p_rh - a_rh)
            rel_rh_pct = 100.0 * (p_rh - a_rh) / max(a_rh, 1e-6)
            rel_tot_pct = 100.0 * (p_tot - a_tot) / max(a_tot, 1e-6)
            pass_crit = bool((abs(rel_rh_pct) <= 5.0) or (abs_rh_diff < 1.0))
            audit_rows.append(
                {
                    "climate": "singapore",
                    "tier": tier,
                    "profile": "panel_painting",
                    "strategy": sname,
                    "layer_a_own_reheat_kwh_m2": round(a_rh, 4),
                    "reheat_py_on_a_kwh_m2": round(p_rh, 4),
                    "reheat_diff_kwh_m2": round(p_rh - a_rh, 4),
                    "reheat_rel_diff_pct": round(rel_rh_pct, 2),
                    "layer_a_own_total_kwh_m2": round(a_tot, 4),
                    "reheat_py_on_a_total_kwh_m2": round(p_tot, 4),
                    "total_rel_diff_pct": round(rel_tot_pct, 3),
                    "pass_5pct_or_1kwh": pass_crit,
                }
            )

            if tier == "historic" and sname in ("F6_M3", "F4_final"):
                epjson = build_museum_epjson(tier=tier, hourly_zone_setpoints=_traj_to_hmap(traj), align_people_latent=True)
                ep = run_energyplus_simulation(epjson, epw_singapore, tier=tier)
                rh_b = compute_eplus_reheat_electricity(
                    ep,
                    cfg,
                    pressure_pa=float(forcing["pressure_pa"]),
                    rh_dehum_sp_percent=traj.rh_dehum_sp_percent,
                    total_area_m2=area,
                )
                for src_tag, q_rh, q_ds, q_sc, rh_eui, tot_eui in (
                    ("Layer A (own rom.py)", out_a["q_reheat_w"], out_a["q_dehum_sens_w"], out_a["q_sens_cool_w"], a_rh, a_tot),
                    ("Layer A (reheat.py check)", post.q_reheat_w, post.q_dehum_sens_w, out_a["q_sens_cool_w"], p_rh, p_tot),
                    ("Layer B (EnergyPlus + reheat.py)", rh_b.q_reheat_w, rh_b.q_dehum_sens_w, ep.e_sens_cool_kwh * 1000.0, rh_b.reheat_eui_kwh_m2, rh_b.eui_reheat_kwh_m2),
                ):
                    mask_zh = q_rh > 1.0
                    mask_bh = np.any(mask_zh, axis=1)
                    diff_w = q_ds - q_sc
                    mean_diff = float(np.mean(diff_w[mask_zh])) if np.any(mask_zh) else 0.0
                    kink_rows.append(
                        {
                            "strategy": sname,
                            "source": src_tag,
                            "bldg_reheat_hours": int(np.sum(mask_bh)),
                            "zone_reheat_hours": int(np.sum(mask_zh)),
                            "mean_q_dehum_minus_sens_cool_w": round(mean_diff, 1),
                            "annual_reheat_kwh_m2": round(float(rh_eui), 2),
                            "annual_total_eui_kwh_m2": round(float(tot_eui), 2),
                        }
                    )

    return {
        "all_6_pass": bool(all(r["pass_5pct_or_1kwh"] for r in audit_rows)),
        "max_abs_reheat_diff_kwh_m2": round(max(abs(r["reheat_diff_kwh_m2"]) for r in audit_rows), 4),
        "max_abs_total_rel_diff_pct": round(max(abs(r["total_rel_diff_pct"]) for r in audit_rows), 3),
        "layer_a_self_consistency_rows": audit_rows,
        "singapore_historic_reheat_kink_rows": kink_rows,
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
        "r3_m1_homotopy",
        "r3_gz30_homotopy",
        "r3_coolreheat_stack",
    ):
        r2.setdefault(sec, {})

    def _save() -> None:
        r2_cache_file.write_text(json.dumps(r2, indent=2), encoding="utf-8")

    def _run_pool(jobs: list[dict[str, Any]], fn: Any, max_workers: int, sec: str, label: str) -> None:
        r2.setdefault(sec, {})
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

    # 10. PR #27 Round-2 Must-Fix #1: Full-year Layer A self-consistency audit of reheat.py (6 cases) + historic kink diagnostic
    if "r3_reheat_audit" not in r2:
        print("[R3:ReheatAudit] Running 6-case Layer A 8760h self-consistency check + historic kink diagnostic...", flush=True)
        r2["r3_reheat_audit"] = _run_r3_reheat_self_consistency_audit(epw_s41["singapore"], s41_data, args.artifact_dir)
        _save()
        ra = r2["r3_reheat_audit"]
        print(
            f"  [R3:ReheatAudit] all_6_pass={ra['all_6_pass']} | "
            f"max_abs_reheat_diff={ra['max_abs_reheat_diff_kwh_m2']:.4f} kWh/m2 | "
            f"max_abs_tot_rel={ra['max_abs_total_rel_diff_pct']:.3f}%",
            flush=True,
        )

    # 11. PR #27 Round-2 Must-Fix #2: Unified Layer B candidate selection (homotopy blends + F4_s41 + F6_M3_anchor) for Module 1 (22 combos) + GZ rh30 (2)
    m1_homo_jobs: list[dict[str, Any]] = []
    for clim in HOT_HUMID_CLIMATES:
        for tier in ("modern", "retrofitted", "historic"):
            for prof in M1_PROFILES:
                ks = f"{clim}__{tier}__{prof}"
                band = s41_data["f6_matrix"][ks]["derived_band_m3"]
                f4_npz = args.artifact_dir / "trajectories" / f"F4_conv_{ks}__orig.npz"
                for alpha in (0.25, 0.50, 0.75):
                    m1_homo_jobs.append(
                        {
                            "key": f"{ks}__orig__a{alpha:.2f}",
                            "tier": tier,
                            "profile": prof,
                            "alpha": alpha,
                            "epw_path": str(epw_s41[clim]),
                            "f4_npz": str(f4_npz),
                            "f6_band": band,
                        }
                    )
    for clim, prof in S42B_CASES:
        ks = f"{clim}__modern__{prof}"
        band = s42b_data["denominators"][f"{clim}__{prof}"]["derived_band_m3_new"]
        f4_npz = args.artifact_dir / "trajectories" / f"F4_conv_{ks}__tmyx.npz"
        for alpha in (0.25, 0.50, 0.75):
            m1_homo_jobs.append(
                {
                    "key": f"{ks}__tmyx__a{alpha:.2f}",
                    "tier": "modern",
                    "profile": prof,
                    "alpha": alpha,
                    "epw_path": str(epw_s42b[clim]),
                    "f4_npz": str(f4_npz),
                    "f6_band": band,
                }
            )
    _run_pool(m1_homo_jobs, _worker_r3_m1_homotopy_blend, args.ep_workers, "r3_m1_homotopy", "R3 Must-Fix #2: M1 Homotopy Blends (66)")

    gz30_homo_jobs: list[dict[str, Any]] = []
    for ykey, epw_p in (("f4_rh30_orig", epw_s41["guangzhou"]), ("f4_rh30_new", epw_s42b["guangzhou"])):
        f4_npz = args.artifact_dir / "trajectories_r2" / f"{ykey}.npz"
        for alpha in (0.25, 0.50, 0.75):
            gz30_homo_jobs.append(
                {
                    "key": f"{ykey}__a{alpha:.2f}",
                    "tier": "modern",
                    "profile": "panel_painting",
                    "alpha": alpha,
                    "epw_path": str(epw_p),
                    "f4_npz": str(f4_npz),
                    "f6_band": band_rh30,
                    "rh_floor_percent": 30.0,
                }
            )
    _run_pool(gz30_homo_jobs, _worker_r3_m1_homotopy_blend, args.ep_workers, "r3_gz30_homotopy", "R3 GZ rh30 Homotopy Blends (6)")

    # 12. PR #27 Round-2 Suggested #4: Native CoolReheat 4-strategy stack on singapore/modern/panel_painting (F0, F6_M3, F4_final, F5a 5 seeds)
    cr_stack_jobs: list[dict[str, Any]] = [
        {
            "key": "F0",
            "label": "F0",
            "kind": "F0",
            "epw_path": str(epw_s41["singapore"]),
        },
        {
            "key": "F6_M3",
            "label": "F6_M3_panel_painting",
            "kind": "f6_band",
            "epw_path": str(epw_s41["singapore"]),
            "band": s41_data["f6_matrix"]["singapore__modern__panel_painting"]["derived_band_m3"],
        },
        {
            "key": "F4_final",
            "label": "F4_final_panel_painting",
            "kind": "npz",
            "strategy": "F4",
            "epw_path": str(epw_s41["singapore"]),
            "npz_path": str(args.artifact_dir / "trajectories" / "F4_conv_singapore__modern__panel_painting__orig.npz"),
        },
    ]
    for sd in S42_TRAIN_SEEDS:
        cr_stack_jobs.append(
            {
                "key": f"F5a_s{sd}",
                "label": f"F5a_final_panel_painting_s{sd}",
                "kind": "npz",
                "strategy": "F5a",
                "epw_path": str(epw_s41["singapore"]),
                "npz_path": str(args.artifact_dir / "policies" / f"F5a_final_noDOY_singapore_modern_panel_painting_seed{sd}_traj.npz"),
            }
        )
    _run_pool(cr_stack_jobs, _worker_r3_coolreheat_case, min(8, args.ep_workers), "r3_coolreheat_stack", "R3 Suggested #4: Native CoolReheat Stack (8)")

    # ------------------------------------------------------------------
    # Assemble Unified Round-2/3 Structured Results JSON + SVGs + G3.md
    # ------------------------------------------------------------------
    def _select_best_layer_b_candidate(
        cands: list[tuple[str, dict[str, Any]]],
        anchor_b: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        """Unified Module 1/2 Layer B selection rule: lowest feasible reheat-inclusive Layer B EUI (fallback: F6_M3_anchor)."""
        best_src = "F6_M3_anchor"
        best_ev = anchor_b
        best_eui = float(anchor_b["eui_b_kwh_m2"])
        for sname, ev in cands:
            if float(ev["viol_b"]) <= LAYER_B_VIOL_TOL and float(ev.get("atl_pct", 100.0)) >= 99.99:
                e_val = float(ev["eui_b_kwh_m2"])
                if e_val < best_eui - 1e-6:
                    best_eui = e_val
                    best_src = sname
                    best_ev = ev
        return best_src, best_ev

    # Build Module 1 dict (preserving F4_A_replay for Gate G3 AND adding unified F4_B_selected for main-text dynamic savings!)
    m1_out: dict[str, Any] = {}
    for k, old_r in r1_m1.items():
        f6_b = r2["f6"][k]
        prev_b = r2["m1_b"][f"prev__{k}"]
        conv_b = r2["m1_b"][f"conv__{k}"]
        h_cands = [
            ("F4_A_replay", conv_b),
            ("F4_s41_baseline", prev_b),
            ("F4_homotopy_a0.75", r2["r3_m1_homotopy"][f"{k}__a0.75"]),
            ("F4_homotopy_a0.50", r2["r3_m1_homotopy"][f"{k}__a0.50"]),
            ("F4_homotopy_a0.25", r2["r3_m1_homotopy"][f"{k}__a0.25"]),
        ]
        sel_src, sel_b = _select_best_layer_b_candidate(h_cands, f6_b)

        e6_rh, e6_nr = float(f6_b["eui_b_kwh_m2"]), float(f6_b["eui_b_no_reheat_kwh_m2"])
        ep_rh, ep_nr = float(prev_b["eui_b_kwh_m2"]), float(prev_b["eui_b_no_reheat_kwh_m2"])
        ef_rh, ef_nr = float(conv_b["eui_b_kwh_m2"]), float(conv_b["eui_b_no_reheat_kwh_m2"])
        es_rh, es_nr = float(sel_b["eui_b_kwh_m2"]), float(sel_b["eui_b_no_reheat_kwh_m2"])
        sav_p_rh, sav_f_rh, sav_s_rh = _pct_saving(e6_rh, ep_rh), _pct_saving(e6_rh, ef_rh), _pct_saving(e6_rh, es_rh)
        sav_p_nr, sav_f_nr, sav_s_nr = _pct_saving(e6_nr, ep_nr), _pct_saving(e6_nr, ef_nr), _pct_saving(e6_nr, es_nr)
        m1_out[k] = {
            **copy.deepcopy(old_r),
            "e6_b_kwh_m2": e6_rh,
            "e6_b_no_reheat_kwh_m2": e6_nr,
            "e4_b_prev_kwh_m2": ep_rh,
            "e4_b_prev_no_reheat_kwh_m2": ep_nr,
            "e4_b_final": conv_b,
            "e4_b_selected": sel_b,
            "f4_b_selected_source": sel_src,
            "f4_vs_f6_b_prev_pct": sav_p_rh,
            "f4_vs_f6_b_final_pct": sav_f_rh,
            "f4_vs_f6_b_selected_pct": sav_s_rh,
            "f4_vs_f6_b_prev_no_reheat_pct": sav_p_nr,
            "f4_vs_f6_b_final_no_reheat_pct": sav_f_nr,
            "f4_vs_f6_b_selected_no_reheat_pct": sav_s_nr,
            "gain_increase_pp": sav_f_rh - sav_p_rh,
            "gain_increase_no_reheat_pp": sav_f_nr - sav_p_nr,
            "homotopy_candidates_b": {
                f"a{a:.2f}": {
                    "eui_b_kwh_m2": float(r2["r3_m1_homotopy"][f"{k}__a{a:.2f}"]["eui_b_kwh_m2"]),
                    "eui_b_no_reheat_kwh_m2": float(r2["r3_m1_homotopy"][f"{k}__a{a:.2f}"]["eui_b_no_reheat_kwh_m2"]),
                    "viol_b": float(r2["r3_m1_homotopy"][f"{k}__a{a:.2f}"]["viol_b"]),
                }
                for a in (0.25, 0.50, 0.75)
            },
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
                srec["test_orig"]["layer_b"] = copy.deepcopy(r2["f6"][f"{clim}__modern__{prof}__orig"])
            else:
                srec["test_orig"]["layer_b"] = orig_lb
        if rec.get("test_cross_year") is not None:
            rec["test_cross_year"]["layer_b"] = r2["m3_b"][f"xyear__{k}"]
        m3_out[k] = rec

    # Build Guangzhou rh_floor=30% structured block (with unified Layer B candidate selection on F4_rh30 too!)
    gz30_f4_orig = copy.deepcopy(r2["gz_rh30_f4"]["f4_rh30_orig"])
    gz30_f4_new = copy.deepcopy(r2["gz_rh30_f4"]["f4_rh30_new"])
    for ykey, f4_dict, f6_anchor in (
        ("f4_rh30_orig", gz30_f4_orig, r2["m5_b"]["old__M0_nom__rh30"]),
        ("f4_rh30_new", gz30_f4_new, r2["m5_b"]["new__M0_nom__rh30"]),
    ):
        cands30 = [
            ("F4_A_replay", f4_dict["e4_b_final"]),
            ("F4_homotopy_a0.75", r2["r3_gz30_homotopy"][f"{ykey}__a0.75"]),
            ("F4_homotopy_a0.50", r2["r3_gz30_homotopy"][f"{ykey}__a0.50"]),
            ("F4_homotopy_a0.25", r2["r3_gz30_homotopy"][f"{ykey}__a0.25"]),
        ]
        s_src, s_ev = _select_best_layer_b_candidate(cands30, f6_anchor)
        f4_dict["e4_b_selected"] = s_ev
        f4_dict["f4_b_selected_source"] = s_src

    r2_gz_rh30 = {
        "rh_floor_percent": 30.0,
        "base_band_m3_old": band_rh30,
        "f6_m3_rh30_orig_b": r2["m5_b"]["old__M0_nom__rh30"],
        "f6_m3_rh30_new_b": r2["m5_b"]["new__M0_nom__rh30"],
        "f4_rh30_orig": gz30_f4_orig,
        "f4_rh30_new": gz30_f4_new,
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
        reheat_self_audit=r2["r3_reheat_audit"],
        coolreheat_stack=r2["r3_coolreheat_stack"],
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
    print(f"[S4.5-R3] Wrote {args.g3_md}, {args.out_dir / 'g3_results.json'}, and 3 updated SVGs.", flush=True)
    return 0
