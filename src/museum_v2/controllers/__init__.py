"""Baseline and optimal museum microclimate controllers (Task S3.1+)."""

from .best_static import F1GridSearchReport, optimize_f1_best_static
from .common import (
    NEAR_HARD_BETA_T,
    NEAR_HARD_BETA_W,
    SUPPORTED_ENVELOPES,
    SetpointTrajectory,
    build_calibrated_rom_config,
    centered_moving_average_circular,
    check_envelope_compliance,
    evaluate_rollout,
    kramer_adaptive_temperature_limits,
    load_envelopes_config,
    load_s13_identified_params,
    opening_hours_mask,
    prepare_climate_forcing,
)
from .deadband import build_f2_deadband_trajectory
from .fixed import build_f0_trajectory
from .kramer import KRAMER_ASHRAE_CLASSES, KramerResult, run_kramer_2017_f3

__all__ = [
    "F1GridSearchReport",
    "KRAMER_ASHRAE_CLASSES",
    "KramerResult",
    "NEAR_HARD_BETA_T",
    "NEAR_HARD_BETA_W",
    "SUPPORTED_ENVELOPES",
    "SetpointTrajectory",
    "build_calibrated_rom_config",
    "build_f0_trajectory",
    "build_f2_deadband_trajectory",
    "centered_moving_average_circular",
    "check_envelope_compliance",
    "evaluate_rollout",
    "kramer_adaptive_temperature_limits",
    "load_envelopes_config",
    "load_s13_identified_params",
    "opening_hours_mask",
    "optimize_f1_best_static",
    "prepare_climate_forcing",
    "run_kramer_2017_f3",
]
