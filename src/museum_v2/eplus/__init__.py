"""EnergyPlus Layer B museum model builder and headless runner (Task S1.2)."""

from .build_model import (
    CONTROLLED_ZONES,
    DEFAULT_BASE_EPJSON,
    build_museum_epjson,
    compute_construction_u_value,
    compute_humidity_capacity_multipliers,
)
from .reheat import (
    ReheatElectricityResult,
    compute_coil_reheat_from_arrays,
    compute_eplus_reheat_electricity,
)
from .runner import (
    EnergyPlusResult,
    find_energyplus_binary,
    parse_eplus_err,
    run_energyplus_simulation,
)

__all__ = [
    "CONTROLLED_ZONES",
    "DEFAULT_BASE_EPJSON",
    "EnergyPlusResult",
    "ReheatElectricityResult",
    "build_museum_epjson",
    "compute_coil_reheat_from_arrays",
    "compute_construction_u_value",
    "compute_eplus_reheat_electricity",
    "compute_humidity_capacity_multipliers",
    "find_energyplus_binary",
    "parse_eplus_err",
    "run_energyplus_simulation",
]
