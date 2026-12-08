"""F5b Controller: Model-Free Lagrangian PPO with Independent Cost Value Network & Cross-Process Sync.

Implements Task S4.2 (``docs/PLAN_ISCIENCE.md`` Sec 5.4 & ``docs/TASKS.md`` S4.2):
  * Upgraded from the legacy single-critic reward wrapper (``src/algorithms/lagrangian_ppo.py``)
    to a true Constrained MDP PPO-Lagrangian architecture (Ray et al. 2019; Stooke et al. 2020):
      1. **Independent Cost Value Network** (``cost_critic``) completely decoupled from
         ``reward_critic`` (zero shared weights), computing separate GAE advantages ``A_r`` and
         ``A_c`` and combining them as ``A_comb = (A_r_norm - lambda * A_c_norm) / (1 + lambda)``
         so changes in ``lambda`` never invalidate value baselines.
      2. **PID Lagrangian Multiplier Controller** (``PIDLagrangianUpdater``) with anti-windup
         clamping and explicit unit-tested dynamics.
      3. **Cross-Process ``lambda`` Synchronization** (``SubprocMuseumVecEnv``) over
         ``multiprocessing.Pipe`` IPC so ``set_attr("_lambda_scalar", new_lambda)`` propagates
         consistently to every worker process.
  * Shares the **exact same** strictly causal 37-dim observation space, imperfect 24h forecast
    inputs, bounded residual ``F6`` action space (``T_cool >= 13.5 C`` + opening-hour ATL),
    perturbed training weather years, and held-out official EPW test protocol as F5a (DPC)
    for a completely fair Gate G2 comparison.
"""

from __future__ import annotations

from dataclasses import dataclass
import multiprocessing as mp
from typing import Any, Callable

import numpy as np

try:
    import torch
    import torch.nn as nn
    from torch.distributions import Normal

    HAS_TORCH = True
except ImportError:  # pragma: no cover - verified in torch-less .venv
    torch = None  # type: ignore[assignment]
    nn = None  # type: ignore[assignment]
    Normal = None  # type: ignore[assignment]
    HAS_TORCH = False

from ..rom import MuseumROM
from .common import SetpointTrajectory
from .dpc import (
    CAUSAL_OBS_DIM,
    RESIDUAL_ACT_DIM,
    ClosedLoopMuseumSimulator,
    evaluate_policy_closed_loop,
)
from .foresight import F4_COOL_MIN_C, make_s35_tiered_thresholds
from .object_band import DamageThresholds


# ---------------------------------------------------------------------------
# 1. PID Lagrangian Multiplier Updater (Stooke et al. 2020)
# ---------------------------------------------------------------------------
@dataclass
class PIDLagrangianConfig:
    """Configuration for the PID Lagrangian multiplier controller."""

    cost_limit: float = 0.0
    lambda_init: float = 1.0
    kp: float = 0.5
    ki: float = 0.15
    kd: float = 0.05
    lambda_min: float = 0.0
    lambda_max: float = 50.0
    integral_min: float = 0.0
    integral_max: float = 200.0


class PIDLagrangianUpdater:
    """Stateful PID controller updating the Lagrange multiplier ``lambda >= 0``."""

    def __init__(self, cfg: PIDLagrangianConfig | None = None) -> None:
        self.cfg = cfg if cfg is not None else PIDLagrangianConfig()
        self.current_lambda = float(np.clip(self.cfg.lambda_init, self.cfg.lambda_min, self.cfg.lambda_max))
        self.integral = max(0.0, self.current_lambda / max(self.cfg.ki, 1e-6)) if self.cfg.ki > 0 else 0.0
        self.integral = float(np.clip(self.integral, self.cfg.integral_min, self.cfg.integral_max))
        self.prev_cost: float | None = None
        self.history: list[dict[str, float]] = []

    def update(self, mean_cost: float) -> float:
        """Update ``lambda`` from empirical rollout ``mean_cost`` relative to ``cost_limit``."""
        c = float(mean_cost)
        viol = c - float(self.cfg.cost_limit)
        p_term = max(0.0, viol)
        self.integral = float(np.clip(self.integral + viol, self.cfg.integral_min, self.cfg.integral_max))
        if self.prev_cost is None:
            d_term = 0.0
        else:
            d_term = max(0.0, c - self.prev_cost)
        self.prev_cost = c

        raw_lam = self.cfg.kp * p_term + self.cfg.ki * self.integral + self.cfg.kd * d_term
        self.current_lambda = float(np.clip(raw_lam, self.cfg.lambda_min, self.cfg.lambda_max))
        self.history.append(
            {
                "mean_cost": c,
                "violation": viol,
                "p_term": p_term,
                "integral": self.integral,
                "d_term": d_term,
                "lambda": self.current_lambda,
            }
        )
        return self.current_lambda


# ---------------------------------------------------------------------------
# 2. Causal Museum RL Environment & Multi-Process VecEnv with Cross-Process Sync
# ---------------------------------------------------------------------------
class CausalMuseumRLEnv:
    """Single-worker causal CMDP museum environment backed by ``ClosedLoopMuseumSimulator``.

    Emits:
      * ``reward``: negative scaled hourly electricity per floor area (``-step_elec / area * 100``).
      * ``cost``: exact signed chemical degradation rate ``(inv_lm_max - 1/LM_min) + safety_bias``
        plus nonnegative instantaneous mechanical strain exceedance penalty, so annual mean cost
        ``<= 0`` corresponds directly to ``LM_eq >= LM_min`` while permitting diurnal/seasonal
        chemical lifetime banking!
      * ``_lambda_scalar``: synchronized from the parent process via ``VecEnv.set_attr``.
    """

    def __init__(
        self,
        rom: MuseumROM,
        forcing: dict[str, Any],
        f6_traj: SetpointTrajectory,
        forecast: dict[str, np.ndarray],
        *,
        object_profile: str,
        thresholds: DamageThresholds,
        include_visitor_comfort: bool = True,
        t_cool_min_c: float = F4_COOL_MIN_C,
        lambda_init: float = 0.5,
        cost_margin: float = 0.004,
    ) -> None:
        self.sim = ClosedLoopMuseumSimulator(
            rom,
            forcing,
            f6_traj,
            forecast,
            object_profile=object_profile,
            thresholds=thresholds,
            include_visitor_comfort=include_visitor_comfort,
            t_cool_min_c=t_cool_min_c,
        )
        self.object_profile = object_profile
        self.thresholds = thresholds
        self.inv_lm_limit = 1.0 / max(float(thresholds.lm_min), 1e-6)
        self.cost_margin = float(cost_margin)
        self._lambda_scalar = float(lambda_init)
        self._step_costs: list[float] = []
        self.obs_dim = CAUSAL_OBS_DIM
        self.act_dim = RESIDUAL_ACT_DIM

    def reset(self) -> np.ndarray:
        self._step_costs.clear()
        return self.sim.reset()

    def step(self, action_norm: np.ndarray) -> tuple[np.ndarray, float, float, bool, dict[str, Any]]:
        step_idx = self.sim.t
        th, tc, rh, rd = self.sim.residual_action_to_setpoints(action_norm, step_idx)
        next_obs, info = self.sim.step_setpoints(th, tc, rh, rd)

        reward = -(info["step_elec_kwh"] / self.sim.total_area_m2) * 100.0
        # Unbiased signed chemical rate excess across zones (avoids Jensen bias of hourly max_z)
        # plus responsive worst-zone running-budget feedback when any single zone lags target LM_min
        mean_inv_z = self.sim.cum_inv_lm / max(self.sim.t, 1)
        worst_def = max(0.0, float(np.max(mean_inv_z)) - self.inv_lm_limit)
        c_chem = (info["inv_lm_mean_zones"] - self.inv_lm_limit) + 2.5 * worst_def + self.cost_margin
        c_mech = 0.0
        if self.object_profile in ("panel_painting", "wooden_sculpture", "wooden_furniture", "mixed_organic", "mixed_all"):
            sr_ex = max(0.0, info["sr_proxy"] - float(self.thresholds.mech_strain_ratio_max))
            c_mech = 8.0 * sr_ex
        cost = float(c_chem + c_mech)
        self._step_costs.append(cost)

        info["raw_reward"] = float(reward)
        info["cost"] = cost
        info["lambda_scalar"] = float(self._lambda_scalar)
        info["lagrangian_reward"] = float(reward - self._lambda_scalar * cost)
        done = bool(info["done"])
        return next_obs, float(reward), cost, done, info

    def pop_cost_buffer(self) -> list[float]:
        out = self._step_costs[:]
        self._step_costs.clear()
        return out


def _vec_worker_loop(conn: Any, env_fn: Callable[[], CausalMuseumRLEnv]) -> None:
    env = env_fn()
    try:
        while True:
            cmd, payload = conn.recv()
            if cmd == "reset":
                conn.send(env.reset())
            elif cmd == "step":
                conn.send(env.step(payload))
            elif cmd == "set_attr":
                name, val = payload
                setattr(env, name, val)
                conn.send(True)
            elif cmd == "get_attr":
                conn.send(getattr(env, payload))
            elif cmd == "env_method":
                mname, args, kwargs = payload
                conn.send(getattr(env, mname)(*args, **kwargs))
            elif cmd == "close":
                conn.send(True)
                break
            else:  # pragma: no cover
                raise ValueError(f"Unknown worker cmd '{cmd}'")
    finally:
        conn.close()


class SubprocMuseumVecEnv:
    """True multiprocessing vectorized environment with cross-process ``set_attr`` / ``get_attr`` sync."""

    def __init__(self, env_fns: list[Callable[[], CausalMuseumRLEnv]], start_method: str | None = "spawn") -> None:
        self.num_envs = len(env_fns)
        ctx = mp.get_context(start_method) if start_method is not None else mp.get_context()
        self._parent_conns: list[Any] = []
        self._procs: list[Any] = []
        for fn in env_fns:
            p_conn, c_conn = ctx.Pipe()
            proc = ctx.Process(target=_vec_worker_loop, args=(c_conn, fn), daemon=True)
            proc.start()
            c_conn.close()
            self._parent_conns.append(p_conn)
            self._procs.append(proc)
        self._closed = False

    def reset(self) -> np.ndarray:
        for c in self._parent_conns:
            c.send(("reset", None))
        return np.stack([c.recv() for c in self._parent_conns], axis=0)

    def step(self, actions: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[dict[str, Any]]]:
        for c, act in zip(self._parent_conns, actions):
            c.send(("step", act))
        results = [c.recv() for c in self._parent_conns]
        obs, rews, costs, dones, infos = zip(*results)
        return (
            np.stack(obs, axis=0),
            np.asarray(rews, dtype=np.float64),
            np.asarray(costs, dtype=np.float64),
            np.asarray(dones, dtype=bool),
            list(infos),
        )

    def set_attr(self, attr_name: str, value: Any) -> None:
        for c in self._parent_conns:
            c.send(("set_attr", (attr_name, value)))
        for c in self._parent_conns:
            c.recv()

    def get_attr(self, attr_name: str) -> list[Any]:
        for c in self._parent_conns:
            c.send(("get_attr", attr_name))
        return [c.recv() for c in self._parent_conns]

    def env_method(self, method_name: str, *args: Any, **kwargs: Any) -> list[Any]:
        for c in self._parent_conns:
            c.send(("env_method", (method_name, args, kwargs)))
        return [c.recv() for c in self._parent_conns]

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for c in self._parent_conns:
            try:
                c.send(("close", None))
                c.recv()
            except Exception:
                pass
            c.close()
        for p in self._procs:
            p.join(timeout=5.0)
            if p.is_alive():
                p.terminate()


class DummyMuseumVecEnv:
    """In-process vectorized environment with identical API to ``SubprocMuseumVecEnv``."""

    def __init__(self, env_fns: list[Callable[[], CausalMuseumRLEnv]]) -> None:
        self.envs = [fn() for fn in env_fns]
        self.num_envs = len(self.envs)

    def reset(self) -> np.ndarray:
        return np.stack([e.reset() for e in self.envs], axis=0)

    def step(self, actions: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[dict[str, Any]]]:
        results = [e.step(a) for e, a in zip(self.envs, actions)]
        obs, rews, costs, dones, infos = zip(*results)
        return (
            np.stack(obs, axis=0),
            np.asarray(rews, dtype=np.float64),
            np.asarray(costs, dtype=np.float64),
            np.asarray(dones, dtype=bool),
            list(infos),
        )

    def set_attr(self, attr_name: str, value: Any) -> None:
        for e in self.envs:
            setattr(e, attr_name, value)

    def get_attr(self, attr_name: str) -> list[Any]:
        return [getattr(e, attr_name) for e in self.envs]

    def env_method(self, method_name: str, *args: Any, **kwargs: Any) -> list[Any]:
        return [getattr(e, method_name)(*args, **kwargs) for e in self.envs]

    def close(self) -> None:
        return None


# ---------------------------------------------------------------------------
# 3. Independent-Cost-Critic Actor-Critic Network & GAE Computation
# ---------------------------------------------------------------------------
if HAS_TORCH:

    class LagrangianActorCritic(nn.Module):
        """PPO-Lagrangian policy with completely independent reward and cost value networks."""

        def __init__(
            self,
            obs_dim: int = CAUSAL_OBS_DIM,
            act_dim: int = RESIDUAL_ACT_DIM,
            hidden_dim: int = 96,
            init_log_std: float = -1.5,
        ) -> None:
            super().__init__()
            self.actor_mean = nn.Sequential(
                nn.Linear(obs_dim, hidden_dim),
                nn.Tanh(),
                nn.Linear(hidden_dim, hidden_dim),
                nn.Tanh(),
                nn.Linear(hidden_dim, act_dim),
            )
            # Zero-init mean head so policy starts centered at feasible F6 baseline
            nn.init.zeros_(self.actor_mean[-1].weight)
            nn.init.zeros_(self.actor_mean[-1].bias)
            self.log_std = nn.Parameter(torch.full((act_dim,), float(init_log_std), dtype=torch.float32))

            # Independent reward value network V_r(s)
            self.reward_critic = nn.Sequential(
                nn.Linear(obs_dim, hidden_dim),
                nn.Tanh(),
                nn.Linear(hidden_dim, hidden_dim),
                nn.Tanh(),
                nn.Linear(hidden_dim, 1),
            )

            # Completely independent cost value network V_c(s) (zero shared weights with V_r)
            self.cost_critic = nn.Sequential(
                nn.Linear(obs_dim, hidden_dim),
                nn.Tanh(),
                nn.Linear(hidden_dim, hidden_dim),
                nn.Tanh(),
                nn.Linear(hidden_dim, 1),
            )

        def get_dist(self, obs: torch.Tensor) -> Normal:
            mean = torch.tanh(self.actor_mean(obs))
            std = torch.exp(torch.clamp(self.log_std, -3.0, 0.5)).expand_as(mean)
            return Normal(mean, std)

        def value_reward(self, obs: torch.Tensor) -> torch.Tensor:
            return self.reward_critic(obs).squeeze(-1)

        def value_cost(self, obs: torch.Tensor) -> torch.Tensor:
            return self.cost_critic(obs).squeeze(-1)

        @torch.no_grad()
        def sample_action(self, obs_np: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
            x = torch.as_tensor(obs_np, dtype=torch.float32)
            dist = self.get_dist(x)
            raw_act = dist.sample()
            logp = dist.log_prob(raw_act).sum(dim=-1)
            vr = self.value_reward(x)
            vc = self.value_cost(x)
            return (
                raw_act.cpu().numpy().astype(np.float64),
                logp.cpu().numpy().astype(np.float64),
                vr.cpu().numpy().astype(np.float64),
                vc.cpu().numpy().astype(np.float64),
            )

        @torch.no_grad()
        def act_deterministic(self, obs_np: np.ndarray) -> np.ndarray:
            x = torch.as_tensor(obs_np, dtype=torch.float32).unsqueeze(0)
            return torch.tanh(self.actor_mean(x)).squeeze(0).cpu().numpy().astype(np.float64)


def compute_gae_np(
    rewards: np.ndarray,
    values: np.ndarray,
    dones: np.ndarray,
    last_values: np.ndarray,
    *,
    gamma: float = 0.99,
    gae_lambda: float = 0.95,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute Generalized Advantage Estimation (GAE) for shape ``(T, N_envs)``."""
    n_steps, n_envs = rewards.shape
    adv = np.zeros((n_steps, n_envs), dtype=np.float64)
    last_gae = np.zeros(n_envs, dtype=np.float64)
    for t in reversed(range(n_steps)):
        next_non_term = 1.0 - dones[t].astype(np.float64)
        next_val = last_values if t == n_steps - 1 else values[t + 1]
        delta = rewards[t] + gamma * next_val * next_non_term - values[t]
        last_gae = delta + gamma * gae_lambda * next_non_term * last_gae
        adv[t] = last_gae
    returns = adv + values
    return adv, returns


# ---------------------------------------------------------------------------
# 4. F5b Model-Free Lagrangian PPO Trainer
# ---------------------------------------------------------------------------
@dataclass
class F5bPPOReport:
    """Training report for one seed of F5b model-free Lagrangian PPO."""

    seed: int
    object_profile: str
    val_eui_a_kwh_m2: float
    val_violation_a: float
    val_feasible_a: bool
    n_updates: int
    total_env_steps: int
    final_lambda: float
    history: list[dict[str, float]]
    policy_state_dict: dict[str, Any]


def train_f5b_lagrangian_ppo(
    rom_eval: MuseumROM,
    train_forcings: list[dict[str, Any]],
    train_forecasts: list[dict[str, np.ndarray]],
    val_forcing: dict[str, Any],
    val_forecast: dict[str, np.ndarray],
    f6_traj: SetpointTrajectory,
    *,
    object_profile: str,
    seed: int,
    thresholds: DamageThresholds | None = None,
    include_visitor_comfort: bool = True,
    t_cool_min_c: float = F4_COOL_MIN_C,
    hidden_dim: int = 96,
    n_updates: int = 40,
    ppo_epochs: int = 4,
    minibatch_size: int = 1024,
    lr_actor: float = 5.0e-4,
    lr_critic: float = 1.0e-3,
    clip_eps: float = 0.2,
    ent_coef: float = 5.0e-4,
    gamma: float = 0.995,
    gae_lambda: float = 0.95,
    pid_cfg: PIDLagrangianConfig | None = None,
    use_subproc: bool = False,
    val_every: int = 5,
) -> tuple[Any, F5bPPOReport]:
    """Train F5b model-free Lagrangian PPO with independent reward & cost critics."""
    if not HAS_TORCH:  # pragma: no cover
        raise ImportError("PyTorch is required for F5b Lagrangian PPO training.")

    torch.manual_seed(int(seed))
    np.random.seed(int(seed) % (2**31 - 1))

    thr = thresholds if thresholds is not None else make_s35_tiered_thresholds(object_profile, "nominal", for_dynamic=True)
    lag_updater = PIDLagrangianUpdater(pid_cfg if pid_cfg is not None else PIDLagrangianConfig())

    def _make_env(forc: dict[str, Any], fc: dict[str, np.ndarray]) -> Callable[[], CausalMuseumRLEnv]:
        def _init() -> CausalMuseumRLEnv:
            return CausalMuseumRLEnv(
                rom_eval,
                forc,
                f6_traj,
                fc,
                object_profile=object_profile,
                thresholds=thr,
                include_visitor_comfort=include_visitor_comfort,
                t_cool_min_c=t_cool_min_c,
                lambda_init=lag_updater.current_lambda,
            )

        return _init

    env_fns = [_make_env(f, fc) for f, fc in zip(train_forcings, train_forecasts)]
    vec_env: SubprocMuseumVecEnv | DummyMuseumVecEnv = (
        SubprocMuseumVecEnv(env_fns) if use_subproc else DummyMuseumVecEnv(env_fns)
    )

    n_envs = len(env_fns)
    n_steps = len(train_forcings[0]["t_out_c"])

    model = LagrangianActorCritic(obs_dim=CAUSAL_OBS_DIM, act_dim=RESIDUAL_ACT_DIM, hidden_dim=hidden_dim)
    opt_actor = torch.optim.Adam(list(model.actor_mean.parameters()) + [model.log_std], lr=lr_actor)
    opt_vr = torch.optim.Adam(model.reward_critic.parameters(), lr=lr_critic)
    opt_vc = torch.optim.Adam(model.cost_critic.parameters(), lr=lr_critic)

    # Initial baseline validation audit (starts at feasible F6!)
    _, val_init = evaluate_policy_closed_loop(
        model.act_deterministic,
        rom_eval,
        val_forcing,
        f6_traj,
        val_forecast,
        object_profile=object_profile,
        thresholds_audit=thr,
        include_visitor_comfort=include_visitor_comfort,
        t_cool_min_c=t_cool_min_c,
        strategy="F5b_LagrangianPPO",
    )
    best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
    best_val_eui = float(val_init["eui_kwh_m2"])
    best_val_viol = float(val_init["violation_a"])
    best_val_feas = bool(val_init["feasible_a"])

    history: list[dict[str, float]] = [
        {
            "update": 0,
            "env_steps": 0,
            "lambda": lag_updater.current_lambda,
            "mean_cost": 0.0,
            "val_eui_a": best_val_eui,
            "val_viol_a": best_val_viol,
            "val_feas_a": float(best_val_feas),
        }
    ]

    total_env_steps = 0
    rng = np.random.default_rng(int(seed) + 777)

    try:
        for upd in range(1, n_updates + 1):
            obs_buf = np.empty((n_steps, n_envs, CAUSAL_OBS_DIM), dtype=np.float32)
            act_buf = np.empty((n_steps, n_envs, RESIDUAL_ACT_DIM), dtype=np.float32)
            logp_buf = np.empty((n_steps, n_envs), dtype=np.float32)
            rew_buf = np.empty((n_steps, n_envs), dtype=np.float64)
            cost_buf = np.empty((n_steps, n_envs), dtype=np.float64)
            done_buf = np.empty((n_steps, n_envs), dtype=bool)
            vr_buf = np.empty((n_steps, n_envs), dtype=np.float64)
            vc_buf = np.empty((n_steps, n_envs), dtype=np.float64)

            obs = vec_env.reset()
            for t in range(n_steps):
                act, logp, vr, vc = model.sample_action(obs)
                next_obs, rew, cost, done, _ = vec_env.step(act)
                obs_buf[t] = obs
                act_buf[t] = act
                logp_buf[t] = logp
                rew_buf[t] = rew
                cost_buf[t] = cost
                done_buf[t] = done
                vr_buf[t] = vr
                vc_buf[t] = vc
                obs = next_obs
            total_env_steps += n_steps * n_envs

            # Drain worker cost buffers and update PID Lagrange multiplier + broadcast cross-process
            worker_costs = vec_env.env_method("pop_cost_buffer")
            flat_costs = [c for wc in worker_costs for c in wc]
            mean_ep_cost = float(np.mean(flat_costs)) if flat_costs else float(np.mean(cost_buf))
            lam_now = lag_updater.update(mean_ep_cost)
            vec_env.set_attr("_lambda_scalar", lam_now)

            # Separate GAE for reward and cost critics
            zeros_last = np.zeros(n_envs, dtype=np.float64)
            adv_r, ret_r = compute_gae_np(rew_buf, vr_buf, done_buf, zeros_last, gamma=gamma, gae_lambda=gae_lambda)
            adv_c, ret_c = compute_gae_np(cost_buf, vc_buf, done_buf, zeros_last, gamma=gamma, gae_lambda=gae_lambda)

            # Normalize reward & cost advantages separately before Lagrangian combination
            adv_r_flat = adv_r.reshape(-1)
            adv_c_flat = adv_c.reshape(-1)
            adv_r_norm = (adv_r_flat - adv_r_flat.mean()) / (adv_r_flat.std() + 1e-8)
            adv_c_norm = (adv_c_flat - adv_c_flat.mean()) / (adv_c_flat.std() + 1e-8)
            adv_comb = (adv_r_norm - lam_now * adv_c_norm) / (1.0 + lam_now)

            obs_t = torch.as_tensor(obs_buf.reshape(-1, CAUSAL_OBS_DIM), dtype=torch.float32)
            act_t = torch.as_tensor(act_buf.reshape(-1, RESIDUAL_ACT_DIM), dtype=torch.float32)
            old_logp_t = torch.as_tensor(logp_buf.reshape(-1), dtype=torch.float32)
            adv_t = torch.as_tensor(adv_comb, dtype=torch.float32)
            ret_r_t = torch.as_tensor(ret_r.reshape(-1), dtype=torch.float32)
            ret_c_t = torch.as_tensor(ret_c.reshape(-1), dtype=torch.float32)

            n_batch = obs_t.shape[0]
            for _ in range(ppo_epochs):
                perm = rng.permutation(n_batch)
                for start in range(0, n_batch, minibatch_size):
                    idx = perm[start : start + minibatch_size]
                    mb_obs = obs_t[idx]
                    mb_act = act_t[idx]
                    mb_old_lp = old_logp_t[idx]
                    mb_adv = adv_t[idx]
                    mb_ret_r = ret_r_t[idx]
                    mb_ret_c = ret_c_t[idx]

                    # Actor update (clipped PPO surrogate)
                    dist = model.get_dist(mb_obs)
                    new_lp = dist.log_prob(mb_act).sum(dim=-1)
                    ent = dist.entropy().sum(dim=-1).mean()
                    ratio = torch.exp(torch.clamp(new_lp - mb_old_lp, -10.0, 10.0))
                    surr1 = ratio * mb_adv
                    surr2 = torch.clamp(ratio, 1.0 - clip_eps, 1.0 + clip_eps) * mb_adv
                    loss_actor = -torch.min(surr1, surr2).mean() - ent_coef * ent

                    opt_actor.zero_grad()
                    loss_actor.backward()
                    torch.nn.utils.clip_grad_norm_(list(model.actor_mean.parameters()) + [model.log_std], 0.5)
                    opt_actor.step()

                    # Independent reward critic update
                    loss_vr = 0.5 * torch.mean((model.value_reward(mb_obs) - mb_ret_r).pow(2))
                    opt_vr.zero_grad()
                    loss_vr.backward()
                    torch.nn.utils.clip_grad_norm_(model.reward_critic.parameters(), 0.5)
                    opt_vr.step()

                    # Independent cost critic update
                    loss_vc = 0.5 * torch.mean((model.value_cost(mb_obs) - mb_ret_c).pow(2))
                    opt_vc.zero_grad()
                    loss_vc.backward()
                    torch.nn.utils.clip_grad_norm_(model.cost_critic.parameters(), 0.5)
                    opt_vc.step()

            if upd % val_every == 0 or upd == n_updates:
                _, val_ev = evaluate_policy_closed_loop(
                    model.act_deterministic,
                    rom_eval,
                    val_forcing,
                    f6_traj,
                    val_forecast,
                    object_profile=object_profile,
                    thresholds_audit=thr,
                    include_visitor_comfort=include_visitor_comfort,
                    t_cool_min_c=t_cool_min_c,
                    strategy="F5b_LagrangianPPO",
                )
                v_eui = float(val_ev["eui_kwh_m2"])
                v_viol = float(val_ev["violation_a"])
                v_feas = bool(val_ev["feasible_a"])
                better = (v_feas and not best_val_feas) or (v_feas and best_val_feas and v_eui < best_val_eui) or (
                    (not v_feas) and (not best_val_feas) and v_viol < best_val_viol
                )
                if better:
                    best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
                    best_val_eui = v_eui
                    best_val_viol = v_viol
                    best_val_feas = v_feas

                history.append(
                    {
                        "update": upd,
                        "env_steps": total_env_steps,
                        "lambda": lam_now,
                        "mean_cost": mean_ep_cost,
                        "val_eui_a": v_eui,
                        "val_viol_a": v_viol,
                        "val_feas_a": float(v_feas),
                    }
                )
    finally:
        vec_env.close()

    model.load_state_dict(best_state)
    rep = F5bPPOReport(
        seed=int(seed),
        object_profile=object_profile,
        val_eui_a_kwh_m2=best_val_eui,
        val_violation_a=best_val_viol,
        val_feasible_a=best_val_feas,
        n_updates=n_updates,
        total_env_steps=total_env_steps,
        final_lambda=lag_updater.current_lambda,
        history=history,
        policy_state_dict=best_state,
    )
    return model, rep
