"""Unit tests for Task S4.2 F5b Lagrangian PPO: independent cost critic, PID lambda, cross-process sync."""

from __future__ import annotations

import numpy as np
import pytest

from src.museum_v2.controllers import (
    CAUSAL_OBS_DIM,
    F4_COOL_MIN_C,
    RESIDUAL_ACT_DIM,
    CausalMuseumRLEnv,
    PIDLagrangianConfig,
    PIDLagrangianUpdater,
    SubprocMuseumVecEnv,
    build_calibrated_rom_config,
    build_f2_deadband_trajectory,
    compute_gae_np,
    evaluate_policy_closed_loop,
    generate_noisy_forecast,
    generate_perturbed_forcing,
    make_s35_tiered_thresholds,
    train_f5b_lagrangian_ppo,
)
from src.museum_v2.controllers.lagrangian_ppo import HAS_TORCH
from src.museum_v2.rom import MuseumROM, museum_operating_schedules


def _mini_forcing(n_hours: int = 168) -> dict:
    h = np.arange(n_hours, dtype=np.float64)
    t_out = 26.0 + 4.0 * np.sin(2.0 * np.pi * (h - 8.0) / 24.0)
    rh_out = np.clip(76.0 - 10.0 * np.sin(2.0 * np.pi * (h - 8.0) / 24.0), 40.0, 96.0)
    day = np.maximum(0.0, np.sin(2.0 * np.pi * (h - 6.0) / 24.0))
    solar = (300.0 * day)[:, None] * np.array([[1.0, 0.8, 0.4, 0.7, 0.1]])
    sched = museum_operating_schedules(n_hours, start_day_of_week="Tuesday")
    return {
        "t_out_c": t_out,
        "rh_out_percent": rh_out,
        "solar_rad_w_m2": solar,
        "occupancy_frac": sched["occupancy_frac"],
        "lighting_frac": sched["lighting_frac"],
        "equipment_frac": sched["equipment_frac"],
        "t_ground_c": np.full(n_hours, 23.0, dtype=np.float64),
        "pressure_pa": 101325.0,
        "start_day_of_week": "Tuesday",
    }


def _make_worker_env(seed: int) -> CausalMuseumRLEnv:
    base = _mini_forcing(168)
    forc = generate_perturbed_forcing(base, seed=seed)
    fc = generate_noisy_forecast(forc, seed=seed + 100)
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=forc["pressure_pa"], near_hard_beta=True))
    f2 = build_f2_deadband_trajectory(rom, forc, "ASHRAE_A1", include_visitor_comfort=True)
    thr = make_s35_tiered_thresholds("panel_painting", "nominal", for_dynamic=True)
    return CausalMuseumRLEnv(rom, forc, f2, fc, object_profile="panel_painting", thresholds=thr, lambda_init=1.0)


def _env_fn_0() -> CausalMuseumRLEnv:
    return _make_worker_env(10)


def _env_fn_1() -> CausalMuseumRLEnv:
    return _make_worker_env(20)


def test_pid_lagrangian_updater_dynamics_and_clamping():
    """Unit test for PID lambda update: positive violation grows lambda, negative decays to floor, max clamps."""
    cfg = PIDLagrangianConfig(cost_limit=0.0, lambda_init=1.0, kp=2.0, ki=0.5, kd=0.25, lambda_min=0.0, lambda_max=10.0)
    pid = PIDLagrangianUpdater(cfg)

    # Positive violation increases lambda
    l1 = pid.update(mean_cost=0.5)
    assert l1 > 1.0
    # Rising violation triggers positive D term as well
    l2 = pid.update(mean_cost=1.0)
    assert l2 > l1
    # Huge sustained violation clamps cleanly at lambda_max
    for _ in range(30):
        l_hi = pid.update(mean_cost=5.0)
    assert abs(l_hi - 10.0) < 1e-12
    # Sustained negative cost (well within budget) decays integral and returns lambda to lambda_min
    for _ in range(80):
        l_lo = pid.update(mean_cost=-5.0)
    assert abs(l_lo - 0.0) < 1e-12
    assert pid.integral >= cfg.integral_min


def test_subproc_vec_env_cross_process_lambda_sync():
    """Real multi-process test verifying set_attr('_lambda_scalar') propagates across worker subprocesses."""
    vec = SubprocMuseumVecEnv([_env_fn_0, _env_fn_1])
    try:
        obs0 = vec.reset()
        assert obs0.shape == (2, CAUSAL_OBS_DIM)
        assert vec.get_attr("_lambda_scalar") == [1.0, 1.0]

        # Push updated lambda from parent to all worker subprocesses
        vec.set_attr("_lambda_scalar", 7.25)
        assert vec.get_attr("_lambda_scalar") == [7.25, 7.25]

        # Step workers and confirm subprocess reward calculation uses the synced 7.25 scalar
        zeros = np.zeros((2, RESIDUAL_ACT_DIM), dtype=np.float64)
        obs1, rews, costs, dones, infos = vec.step(zeros)
        assert obs1.shape == (2, CAUSAL_OBS_DIM)
        for i in range(2):
            assert infos[i]["lambda_scalar"] == pytest.approx(7.25)
            assert infos[i]["lagrangian_reward"] == pytest.approx(rews[i] - 7.25 * costs[i], abs=1e-10)
        drained = vec.env_method("pop_cost_buffer")
        assert [len(d) for d in drained] == [1, 1]
    finally:
        vec.close()


def test_compute_gae_np_exact_two_step():
    """Verify GAE matches exact discounted return formula."""
    rews = np.array([[1.0], [2.0]], dtype=np.float64)
    vals = np.array([[0.5], [0.5]], dtype=np.float64)
    dones = np.array([[False], [True]], dtype=bool)
    adv, ret = compute_gae_np(rews, vals, dones, np.array([0.0]), gamma=0.9, gae_lambda=1.0)
    assert ret[1, 0] == pytest.approx(2.0)
    assert ret[0, 0] == pytest.approx(1.0 + 0.9 * 2.0)
    assert adv[0, 0] == pytest.approx(ret[0, 0] - 0.5)


@pytest.mark.skipif(not HAS_TORCH, reason="PyTorch not installed in this environment")
def test_independent_cost_value_network_and_ppo_smoke():
    """Verify reward_critic & cost_critic share zero weights, update independently, and run full PPO smoke."""
    import torch
    from src.museum_v2.controllers.lagrangian_ppo import LagrangianActorCritic

    ac = LagrangianActorCritic(obs_dim=CAUSAL_OBS_DIM, act_dim=RESIDUAL_ACT_DIM, hidden_dim=32)
    r_ids = {id(p) for p in ac.reward_critic.parameters()}
    c_ids = {id(p) for p in ac.cost_critic.parameters()}
    a_ids = {id(p) for p in ac.actor_mean.parameters()}
    assert r_ids.isdisjoint(c_ids)
    assert r_ids.isdisjoint(a_ids)
    assert c_ids.isdisjoint(a_ids)

    # Confirm cost critic loss does NOT touch reward critic gradients
    x = torch.randn(16, CAUSAL_OBS_DIM)
    ac.zero_grad()
    loss_c = 0.5 * torch.mean((ac.value_cost(x) - 3.5).pow(2))
    loss_c.backward()
    assert all(p.grad is None for p in ac.reward_critic.parameters())
    assert any(p.grad is not None and float(torch.norm(p.grad)) > 0.0 for p in ac.cost_critic.parameters())

    # Mini end-to-end training smoke test
    base = _mini_forcing(168)
    rom = MuseumROM(build_calibrated_rom_config("modern", pressure_pa=base["pressure_pa"], near_hard_beta=True))
    f6_seed = build_f2_deadband_trajectory(rom, base, "ASHRAE_A1", include_visitor_comfort=True)
    train_f = [generate_perturbed_forcing(base, seed=10 + i) for i in range(2)]
    train_fc = [generate_noisy_forecast(f, seed=100 + i) for i, f in enumerate(train_f)]
    val_f = generate_perturbed_forcing(base, seed=99)
    val_fc = generate_noisy_forecast(val_f, seed=199)
    thr = make_s35_tiered_thresholds("panel_painting", "nominal", for_dynamic=True)

    model, rep = train_f5b_lagrangian_ppo(
        rom,
        train_f,
        train_fc,
        val_f,
        val_fc,
        f6_seed,
        object_profile="panel_painting",
        seed=2001,
        thresholds=thr,
        hidden_dim=32,
        n_updates=2,
        ppo_epochs=2,
        minibatch_size=64,
        val_every=1,
        use_subproc=False,
    )
    assert rep.total_env_steps == 2 * 2 * 168
    assert len(rep.history) == 3

    test_fc = generate_noisy_forecast(base, seed=555)
    traj, audit = evaluate_policy_closed_loop(
        model.act_deterministic,
        rom,
        base,
        f6_seed,
        test_fc,
        object_profile="panel_painting",
        thresholds_audit=thr,
        t_cool_min_c=F4_COOL_MIN_C,
        strategy="F5b_LagrangianPPO",
    )
    assert audit["realized_min_t_cool_sp_c"] >= F4_COOL_MIN_C - 1e-6
    assert traj.t_heat_sp_c.shape == (168, 5)
