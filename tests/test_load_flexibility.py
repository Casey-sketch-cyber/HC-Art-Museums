"""Unit tests for Task S4.3 load flexibility tariffs, hourly carbon, demand charges, and causal signals."""

from __future__ import annotations

import numpy as np
import pytest

from src.museum_v2.controllers import (
    CAUSAL_OBS_DIM,
    GRID_SIGNAL_DIM,
    ClosedLoopMuseumSimulator,
    audit_f4_constraints_exact,
    build_calibrated_rom_config,
    build_causal_grid_signal_features,
    build_f2_deadband_trajectory,
    build_guangdong_tou_tariff,
    build_teco_gsdt_tariff,
    build_teco_gst_tariff,
    evaluate_flexibility_metrics,
    exact_monthly_demand_cost,
    generate_noisy_carbon_forecast,
    generate_noisy_forecast,
    generate_perturbed_carbon_series,
    load_oge_tec_carbon_profile,
    make_damage_thresholds,
    torch_monthly_demand_cost,
)
from src.museum_v2.controllers.flexibility import HAS_TORCH, build_calendar_arrays
from src.museum_v2.rom import MuseumROM


def test_teco_gst_and_gsdt_official_rates_and_windows() -> None:
    gst = build_teco_gst_tariff(8760, start_day_of_week="Tuesday")
    gsdt = build_teco_gsdt_tariff(8760, start_day_of_week="Tuesday")

    assert gst.hourly_energy_rate.shape == (8760,)
    assert np.all(gst.is_peak_mask == gsdt.is_peak_mask)
    assert np.isclose(np.max(gst.hourly_energy_rate), 0.18921, atol=1e-9)
    assert np.isclose(np.min(gst.hourly_energy_rate), 0.11876, atol=1e-9)
    assert np.isclose(np.max(gsdt.hourly_energy_rate), 0.05216, atol=1e-9)
    assert np.isclose(np.min(gsdt.hourly_energy_rate), 0.04081, atol=1e-9)
    assert np.isclose(gsdt.all_demand_rate_per_kw_mo, 11.41, atol=1e-9)
    assert np.isclose(gsdt.peak_demand_rate_per_kw_mo, 12.34, atol=1e-9)

    month, dom, hod, dow = build_calendar_arrays(8760, start_day_of_week="Tuesday")
    # Weekends must be 100% off-peak
    assert not np.any(gst.is_peak_mask[(dow == 5) | (dow == 6)])
    # New Year's Day (Jan 1), Jul 4, Dec 25 must be 100% off-peak
    assert not np.any(gst.is_peak_mask[(month == 1) & (dom == 1)])
    assert not np.any(gst.is_peak_mask[(month == 7) & (dom == 4)])
    assert not np.any(gst.is_peak_mask[(month == 12) & (dom == 25)])
    # Summer weekday (Jul 10) noon-9pm must be on-peak; 11am & 9pm off-peak
    jul10 = (month == 7) & (dom == 10)
    assert dow[jul10][0] <= 4  # Wednesday when Jan 1 = Tuesday
    assert np.all(gst.is_peak_mask[jul10 & (hod >= 12) & (hod < 21)])
    assert not np.any(gst.is_peak_mask[jul10 & ((hod < 12) | (hod >= 21))])
    # Winter weekday (Jan 2 = Wed) 6-10am & 6-10pm on-peak; noon off-peak
    jan2 = (month == 1) & (dom == 2)
    assert np.all(gst.is_peak_mask[jan2 & (((hod >= 6) & (hod < 10)) | ((hod >= 18) & (hod < 22)))])
    assert not np.any(gst.is_peak_mask[jan2 & (hod == 12)])


def test_guangdong_tou_official_ratios_and_critical_peak() -> None:
    t_out = np.full(8760, 25.0, dtype=np.float64)
    # Inject one 36 C hot day in May (day 130) to verify T_max >= 35 C critical peak trigger
    t_out[130 * 24 + 14] = 36.0
    gd = build_guangdong_tou_tariff(t_out_c=t_out)

    assert np.isclose(np.min(gd.hourly_energy_rate), 0.38, atol=1e-9)
    assert np.isclose(np.max(gd.hourly_energy_rate), 2.125, atol=1e-9)
    # Day 130 (May) hour 11 & 15-16 should trigger critical peak 2.125
    assert np.isclose(gd.hourly_energy_rate[130 * 24 + 11], 2.125, atol=1e-9)
    assert np.isclose(gd.hourly_energy_rate[130 * 24 + 15], 2.125, atol=1e-9)
    assert np.isclose(gd.hourly_energy_rate[130 * 24 + 10], 1.70, atol=1e-9)
    assert np.isclose(gd.hourly_energy_rate[130 * 24 + 3], 0.38, atol=1e-9)
    # Day 129 (May, 25 C) hour 11 is normal peak 1.70, not critical peak
    assert np.isclose(gd.hourly_energy_rate[129 * 24 + 11], 1.70, atol=1e-9)


def test_oge_2023_tec_carbon_profile_integrity() -> None:
    carbon = load_oge_tec_carbon_profile()
    assert carbon.hourly_kg_co2e_per_kwh.shape == (8760,)
    assert np.all(np.isfinite(carbon.hourly_kg_co2e_per_kwh))
    assert carbon.provenance["doi"] == "10.5281/zenodo.22052851"
    assert len(carbon.provenance["source_csv_sha256"]) == 64

    # Verify real Florida solar midday valley (10:00-14:00) is cleaner than overnight (00:00-04:00)
    mat = carbon.hourly_kg_co2e_per_kwh.reshape(365, 24)
    midday_mean = float(np.mean(mat[:, 10:15]))
    overnight_mean = float(np.mean(mat[:, 0:5]))
    assert midday_mean < overnight_mean - 0.04


def test_naive_loop_reference_flexibility_and_monthly_demand() -> None:
    """Naive step-by-step loop reference test per docs/TASKS.md general conventions."""
    rng = np.random.default_rng(42)
    elec_hr = rng.uniform(2.0, 28.0, size=8760)
    area = 463.6
    gsdt = build_teco_gsdt_tariff(8760)
    carbon = load_oge_tec_carbon_profile()

    vec = evaluate_flexibility_metrics(elec_hr, total_area_m2=area, tariff=gsdt, carbon=carbon)

    # Naive explicit loop over all 8,760 hours and 12 months
    ref_energy_cost = 0.0
    ref_co2e = 0.0
    ref_on_peak_kwh = 0.0
    ref_m_all = [0.0] * 12
    ref_m_pk = [0.0] * 12
    for h in range(8760):
        p = float(elec_hr[h])
        m = int(gsdt.month_of_hour[h]) - 1
        ref_energy_cost += p * float(gsdt.hourly_energy_rate[h])
        ref_co2e += p * float(carbon.hourly_kg_co2e_per_kwh[h])
        if p > ref_m_all[m]:
            ref_m_all[m] = p
        if bool(gsdt.is_peak_mask[h]):
            ref_on_peak_kwh += p
            if p > ref_m_pk[m]:
                ref_m_pk[m] = p
    ref_dem_all = sum(ref_m_all) * gsdt.all_demand_rate_per_kw_mo
    ref_dem_pk = sum(ref_m_pk) * gsdt.peak_demand_rate_per_kw_mo

    assert np.isclose(vec["energy_cost"], ref_energy_cost, rtol=1e-12, atol=1e-10)
    assert np.isclose(vec["demand_cost_all"], ref_dem_all, rtol=1e-12, atol=1e-10)
    assert np.isclose(vec["demand_cost_peak"], ref_dem_pk, rtol=1e-12, atol=1e-10)
    assert np.isclose(vec["on_peak_kwh"], ref_on_peak_kwh, rtol=1e-12, atol=1e-10)
    assert np.isclose(vec["carbon"]["total_co2e_kg"], ref_co2e, rtol=1e-12, atol=1e-10)


def test_causal_carbon_forecast_no_future_leakage() -> None:
    carbon = load_oge_tec_carbon_profile()
    c_pert = generate_perturbed_carbon_series(carbon.hourly_kg_co2e_per_kwh, seed=123)
    assert c_pert.shape == (8760,)
    assert not np.allclose(c_pert, carbon.hourly_kg_co2e_per_kwh)

    # Perturbing true carbon beyond hour 100 must NOT alter causal features at hours 0..70
    c_base = carbon.hourly_kg_co2e_per_kwh.copy()
    c_mod = c_base.copy()
    c_mod[100:] = 0.99
    fc_base = generate_noisy_carbon_forecast(c_base, seed=777)
    fc_mod = generate_noisy_carbon_forecast(c_mod, seed=777)
    f_base = build_causal_grid_signal_features(c_base, noisy_forecast=fc_base, ref_mean=0.40, ref_scale=0.05)
    f_mod = build_causal_grid_signal_features(c_mod, noisy_forecast=fc_mod, ref_mean=0.40, ref_scale=0.05)
    assert f_base.shape == (8760, GRID_SIGNAL_DIM)
    assert np.allclose(f_base[:70], f_mod[:70], atol=1e-12)


@pytest.mark.skipif(not HAS_TORCH, reason="PyTorch required for differentiable demand charge test")
def test_torch_monthly_demand_cost_finite_difference_gradient() -> None:
    import torch

    gsdt = build_teco_gsdt_tariff(8760)
    spec = gsdt.monthly_demand_spec(smooth_beta_kw=2.0)
    assert spec is not None

    rng = np.random.default_rng(7)
    p0 = rng.uniform(5.0, 20.0, size=(2, 8760))
    # Inject clear peak in month 1 on-peak
    pk_jan = np.nonzero((gsdt.month_of_hour == 1) & gsdt.is_peak_mask)[0]
    p0[0, pk_jan[5]] = 30.0

    p_t = torch.tensor(p0, dtype=torch.float64, requires_grad=True)
    cost_t = torch_monthly_demand_cost(p_t, spec)
    cost_t.sum().backward()
    grad_ad = p_t.grad.detach().cpu().numpy()

    # Check tightness vs exact non-smooth demand cost on sample 0
    exact0 = exact_monthly_demand_cost(
        p0[0],
        gsdt.month_of_hour,
        gsdt.is_peak_mask,
        all_rate_per_kw_mo=gsdt.all_demand_rate_per_kw_mo,
        peak_rate_per_kw_mo=gsdt.peak_demand_rate_per_kw_mo,
    )["total_demand_cost"]
    assert abs(float(cost_t[0].item()) - exact0) / exact0 < 0.05

    # Finite-difference check on active peak hour and non-peak hour
    eps = 1e-5
    for idx in [int(pk_jan[5]), int(pk_jan[0]), 100]:
        p_plus = p0.copy()
        p_minus = p0.copy()
        p_plus[0, idx] += eps
        p_minus[0, idx] -= eps
        c_p = float(torch_monthly_demand_cost(torch.tensor(p_plus), spec)[0].item())
        c_m = float(torch_monthly_demand_cost(torch.tensor(p_minus), spec)[0].item())
        fd = (c_p - c_m) / (2.0 * eps)
        assert np.isclose(grad_ad[0, idx], fd, rtol=1e-4, atol=1e-5)


def test_simulator_with_extra_exog_and_weighted_audit() -> None:
    """Verify extra causal grid features & weighted objective preserve exact ROM physics."""
    n_h = 168
    t_idx = np.arange(n_h, dtype=np.float64)
    forcing = {
        "t_out_c": 26.0 + 4.0 * np.sin(2.0 * np.pi * t_idx / 24.0),
        "rh_out_percent": np.full(n_h, 75.0),
        "solar_rad_w_m2": np.zeros((n_h, 5), dtype=np.float64),
        "occupancy_frac": np.zeros(n_h, dtype=np.float64),
        "lighting_frac": np.zeros(n_h, dtype=np.float64),
        "equipment_frac": np.zeros(n_h, dtype=np.float64),
        "t_ground_c": np.full(n_h, 22.0),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=101325.0, near_hard_beta=True))
    traj = build_f2_deadband_trajectory(rom, forcing, "ASHRAE_A1", include_visitor_comfort=True)
    fc = generate_noisy_forecast(forcing, seed=11)
    gst = build_teco_gst_tariff(n_h)
    extra = build_causal_grid_signal_features(gst.hourly_energy_rate, is_peak_mask=gst.is_peak_mask)

    sim = ClosedLoopMuseumSimulator(
        rom,
        forcing,
        traj,
        fc,
        object_profile="paper",
        thresholds=make_damage_thresholds("nominal"),
        extra_exog_features=extra,
    )
    obs = sim.reset()
    assert obs.shape == (CAUSAL_OBS_DIM + GRID_SIGNAL_DIM,)

    # Weighted audit must match manual sum(elec_hr * rate)
    obj_arr, _, bds = audit_f4_constraints_exact(
        rom,
        forcing,
        traj.t_heat_sp_c[None],
        traj.t_cool_sp_c[None],
        traj.rh_hum_sp_percent[None],
        traj.rh_dehum_sp_percent[None],
        object_profile="paper",
        thresholds=make_damage_thresholds("nominal"),
        hourly_objective_weight=gst.hourly_energy_rate,
    )
    out = rom.forward(
        t_out_c=forcing["t_out_c"][None],
        rh_out_percent=forcing["rh_out_percent"][None],
        solar_rad_w_m2=forcing["solar_rad_w_m2"][None],
        occupancy_frac=forcing["occupancy_frac"][None],
        lighting_frac=forcing["lighting_frac"][None],
        equipment_frac=forcing["equipment_frac"][None],
        t_ground_c=forcing["t_ground_c"][None],
        t_heat_sp_c=traj.t_heat_sp_c[None],
        t_cool_sp_c=traj.t_cool_sp_c[None],
        rh_hum_sp_percent=traj.rh_hum_sp_percent[None],
        rh_dehum_sp_percent=traj.rh_dehum_sp_percent[None],
        pressure_pa=101325.0,
    )
    expected_cost = float(np.sum(out["total_elec_kwh"][0] * gst.hourly_energy_rate))
    assert np.isclose(obj_arr[0], expected_cost, rtol=1e-10)
    assert np.isclose(bds[0]["total_elec_kwh"], float(np.sum(out["total_elec_kwh"][0])), rtol=1e-10)
