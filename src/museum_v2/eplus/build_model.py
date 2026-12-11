"""Build 5-zone IdealLoads museum epJSON models (Layer B) from Sinergym's geometry.

Generates EnergyPlus 23.2 ``epJSON`` models for ``historic``, ``retrofitted``,
and ``modern`` building tiers directly parameterized by ``configs/building_<tier>.yaml``:
  * Preserves exact 5-zone floorplan, partitions, windows, and passive return plenum
    from ``src/museum/assets/5ZoneAutoDXVAV_multizone.epJSON``.
  * Replaces central AirLoopHVAC VAV + central steam humidifier with independent per-zone
    ``ZoneHVAC:IdealLoadsAirSystem``, dual-setpoint thermostat, and dual-limit
    ``ZoneControl:Humidistat`` (separate humidifying & dehumidifying RH setpoints).
  * Applies per-zone ``ZoneCapacitanceMultiplier:ResearchSpecial`` moisture capacity
    multipliers ``1 + M_buffer / M_air`` synchronized with Task S1.1b NORDTEST MBV
    calibration, plus symmetric ``ZoneMixing`` doorway air exchange.
  * Replaces office schedules with museum opening schedules (Tue-Sun 09:00-17:00,
    Monday closed) and occupancy-coupled outdoor air ventilation.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from ..rom import MuseumROMConfig, load_building_tier

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_BASE_EPJSON = REPO_ROOT / "src" / "museum" / "assets" / "5ZoneAutoDXVAV_multizone.epJSON"

CONTROLLED_ZONES: tuple[str, ...] = (
    "SPACE1-1",
    "SPACE2-1",
    "SPACE3-1",
    "SPACE4-1",
    "SPACE5-1",
)

# Standard ISO 6946 opaque film resistances used to size construction layers [m2*K/W]
R_FILM_EXT = 0.17  # R_si (0.13) + R_se (0.04)
R_FILM_INT = 0.26  # 2 * R_si (0.13)

# Objects belonging solely to the legacy central VAV AirLoopHVAC system
_LEGACY_HVAC_KEYS = (
    "AirLoopHVAC",
    "AirLoopHVAC:ControllerList",
    "AirLoopHVAC:OutdoorAirSystem",
    "AirLoopHVAC:OutdoorAirSystem:EquipmentList",
    "AirLoopHVAC:ReturnPath",
    "AirLoopHVAC:ReturnPlenum",
    "AirLoopHVAC:SupplyPath",
    "AirLoopHVAC:ZoneSplitter",
    "AirTerminal:SingleDuct:VAV:Reheat",
    "AvailabilityManager:Scheduled",
    "AvailabilityManagerAssignmentList",
    "Branch",
    "BranchList",
    "Coil:Cooling:DX:TwoSpeed",
    "Coil:Heating:Electric",
    "CoilSystem:Cooling:DX",
    "Controller:OutdoorAir",
    "Curve:Biquadratic",
    "Curve:Cubic",
    "Curve:Quadratic",
    "Fan:VariableVolume",
    "Humidifier:Steam:Electric",
    "NodeList",
    "OutdoorAir:Mixer",
    "OutdoorAir:Node",
    "OutdoorAir:NodeList",
    "SetpointManager:MixedAir",
    "SetpointManager:SingleZone:Humidity:Minimum",
    "SetpointManager:Warmest",
    "Sizing:System",
    "ThermostatSetpoint:SingleCooling",
    "ThermostatSetpoint:SingleHeating",
    "ZoneHVAC:AirDistributionUnit",
)


def compute_humidity_capacity_multipliers(config: MuseumROMConfig) -> dict[str, float]:
    """Compute per-zone EnergyPlus ``humidity_capacity_multiplier`` matched to S1.1b ``M_buffer``.

    In the A-layer ROM, zone moisture capacitance sums zone air dry mass ``M_a = rho * V``
    and calibrated interior material buffer ``M_b``. Setting EnergyPlus
    ``ZoneCapacitanceMultiplier:ResearchSpecial.humidity_capacity_multiplier = 1 + M_b / M_a``
    aligns the B-layer room moisture capacitance to the identical NORDTEST MBV budget.
    """
    rho = config.constants.rho_air_kg_m3
    return {
        z.name: round(1.0 + z.m_buffer_kg / (rho * z.volume_m3), 4)
        for z in config.zones
    }


def _const_compact_schedule(value: float, limits_name: str = "Any Number") -> dict[str, Any]:
    return {
        "schedule_type_limits_name": limits_name,
        "data": [
            {"field": "Through: 12/31"},
            {"field": "For: AllDays"},
            {"field": "Until: 24:00"},
            {"field": float(value)},
        ],
    }


def _configure_museum_schedules(
    ep: dict[str, Any],
    config: MuseumROMConfig | None = None,
    *,
    align_people_latent: bool = True,
) -> None:
    """Install museum operating schedules (Tue-Sun 09:00-17:00 open, Mon closed)."""
    scheds = ep.setdefault("Schedule:Compact", {})
    limits = ep.setdefault("ScheduleTypeLimits", {})
    limits.setdefault(
        "Humidity",
        {"lower_limit_value": 0.0, "upper_limit_value": 100.0, "numeric_type": "Continuous"},
    )

    scheds["AlwaysOn"] = _const_compact_schedule(1.0, "On/Off")
    scheds["Zone Control Type Sched"] = _const_compact_schedule(4.0, "Control Type")
    scheds["INFIL-SCH"] = _const_compact_schedule(1.0, "Fraction")
    scheds["Min OARequirements Sched"] = _const_compact_schedule(1.0, "Fraction")

    # Align EnergyPlus People sensible/latent split with Layer A constants (75 W sens + ~45.4 W lat = 120.4 W)
    # eliminating the S3.5/PR #21 winter Autocalculate discrepancy (~27 W latent at 18 C vs 45 W in Layer A).
    if align_people_latent and config is not None:
        q_sens = float(config.constants.person_sensible_w)
        q_lat = float(config.constants.person_latent_kg_s) * 2_454_000.0  # h_fg at 20 C [J/kg]
        q_tot = q_sens + q_lat
        sens_frac = q_sens / max(q_tot, 1e-6)
        scheds["ActSchd"] = _const_compact_schedule(round(q_tot, 4), "Any Number")
        for pobj in ep.get("People", {}).values():
            pobj["sensible_heat_fraction"] = round(sens_frac, 6)

    # Visitor schedule: Closed Mondays (0.05 staff only), open Tue-Sun 09:00-17:00
    scheds["OCCUPY-1"] = {
        "schedule_type_limits_name": "Fraction",
        "data": [
            {"field": "Through: 12/31"},
            {"field": "For: Monday"},
            {"field": "Until: 09:00"},
            {"field": 0.0},
            {"field": "Until: 17:00"},
            {"field": 0.05},
            {"field": "Until: 24:00"},
            {"field": 0.0},
            {"field": "For: AllOtherDays"},
            {"field": "Until: 09:00"},
            {"field": 0.0},
            {"field": "Until: 11:00"},
            {"field": 0.65},
            {"field": "Until: 14:00"},
            {"field": 0.90},
            {"field": "Until: 16:00"},
            {"field": 0.85},
            {"field": "Until: 17:00"},
            {"field": 0.50},
            {"field": "Until: 24:00"},
            {"field": 0.0},
        ],
    }

    # Gallery exhibition lighting: low security baseline off-hours, exhibition lighting Tue-Sun 08:30-17:30
    scheds["LIGHTS-1"] = {
        "schedule_type_limits_name": "Fraction",
        "data": [
            {"field": "Through: 12/31"},
            {"field": "For: Monday"},
            {"field": "Until: 08:30"},
            {"field": 0.05},
            {"field": "Until: 17:30"},
            {"field": 0.25},
            {"field": "Until: 24:00"},
            {"field": 0.05},
            {"field": "For: AllOtherDays"},
            {"field": "Until: 08:30"},
            {"field": 0.05},
            {"field": "Until: 17:30"},
            {"field": 0.80},
            {"field": "Until: 24:00"},
            {"field": 0.05},
        ],
    }

    # Equipment (environmental sensors, AV displays, security)
    scheds["EQUIP-1"] = {
        "schedule_type_limits_name": "Fraction",
        "data": [
            {"field": "Through: 12/31"},
            {"field": "For: Monday"},
            {"field": "Until: 08:30"},
            {"field": 0.15},
            {"field": "Until: 17:30"},
            {"field": 0.35},
            {"field": "Until: 24:00"},
            {"field": 0.15},
            {"field": "For: AllOtherDays"},
            {"field": "Until: 08:30"},
            {"field": 0.15},
            {"field": "Until: 17:30"},
            {"field": 0.70},
            {"field": "Until: 24:00"},
            {"field": 0.15},
        ],
    }


def compute_construction_u_value(
    ep: dict[str, Any],
    construction_name: str,
    *,
    r_film: float = R_FILM_EXT,
) -> float:
    """Compute steady-state 1D U-value [W/(m2*K)] from an epJSON Construction's layers."""
    constr = ep["Construction"][construction_name]
    mats = ep.get("Material", {})
    nomass = ep.get("Material:NoMass", {})
    ordered_keys = ["outside_layer"] + sorted(
        (k for k in constr if k.startswith("layer_")),
        key=lambda s: int(s.split("_")[1]),
    )
    r_total = float(r_film)
    for k in ordered_keys:
        if k not in constr:
            continue
        mname = constr[k]
        if mname in mats:
            m = mats[mname]
            r_total += float(m["thickness"]) / float(m["conductivity"])
        elif mname in nomass:
            r_total += float(nomass[mname]["thermal_resistance"])
        else:
            raise KeyError(f"Material '{mname}' in construction '{construction_name}' not found.")
    return 1.0 / r_total


def _configure_envelope_and_infiltration(ep: dict[str, Any], config: MuseumROMConfig) -> None:
    """Apply tier U-values, glazing SHGC, partition U, and constant design ACH infiltration.

    Note: ``u_ground_w_m2_k`` is used only by the Layer A ROM; EnergyPlus ``FLOOR-SLAB-1``
    remains unchanged across all three tiers (coupled to ``Site:GroundTemperature:BuildingSurface``).
    """
    env = config.envelope
    mats = ep.setdefault("Material", {})
    nomass = ep.setdefault("Material:NoMass", {})
    constructions = ep.setdefault("Construction", {})

    # 1. Exterior Walls (WALL-1)
    if config.tier == "modern":
        # Preserve original lightweight framed WALL-1 (U_with_film = 0.3815 W/(m2*K)) by default.
        # When config_override supplies a different u_wall_w_m2_k (e.g., S4.4 U-value mechanism test),
        # adjust the insulation resistance while preserving WD01/PW03/GP01 modern thermal mass.
        wall_default_u = 0.382
        if abs(float(env.u_wall_w_m2_k) - wall_default_u) > 1e-3:
            r_target_mat = max(0.05, 1.0 / float(env.u_wall_w_m2_k) - R_FILM_EXT)
            r_struct = sum(
                float(mats[m]["thickness"]) / float(mats[m]["conductivity"])
                for m in ("WD01", "PW03", "GP01")
            )
            r_insul = r_target_mat - r_struct
            if r_insul >= 0.01:
                nomass["INSUL-WALL-MOD-OVR"] = {
                    "roughness": "Rough",
                    "thermal_resistance": round(r_insul, 4),
                    "thermal_absorptance": 0.9,
                    "solar_absorptance": 0.75,
                    "visible_absorptance": 0.75,
                }
                constructions["WALL-1"] = {
                    "outside_layer": "WD01",
                    "layer_2": "PW03",
                    "layer_3": "INSUL-WALL-MOD-OVR",
                    "layer_4": "GP01",
                }
            else:
                scale = r_struct / r_target_mat
                new_layers = []
                for m in ("WD01", "PW03", "GP01"):
                    m_ovr = f"{m}-WALL-OVR"
                    mc = dict(mats[m])
                    mc["conductivity"] = round(float(mc["conductivity"]) * scale, 5)
                    mats[m_ovr] = mc
                    new_layers.append(m_ovr)
                constructions["WALL-1"] = {
                    "outside_layer": new_layers[0],
                    "layer_2": new_layers[1],
                    "layer_3": new_layers[2],
                }
    elif config.tier == "retrofitted":
        # 240 mm brick masonry + mineral interior retrofit insulation yielding target U_wall
        mats["MASONRY-BRICK-240"] = {
            "roughness": "MediumRough",
            "thickness": 0.24,
            "conductivity": 0.72,
            "density": 1800.0,
            "specific_heat": 840.0,
        }
        r_insul = max(0.02, 1.0 / env.u_wall_w_m2_k - R_FILM_EXT - 0.24 / 0.72 - 0.0127 / 0.16)
        nomass["INSUL-WALL-RETRO"] = {
            "roughness": "MediumSmooth",
            "thermal_resistance": round(r_insul, 4),
            "thermal_absorptance": 0.9,
            "solar_absorptance": 0.7,
            "visible_absorptance": 0.7,
        }
        constructions["WALL-1"] = {
            "outside_layer": "MASONRY-BRICK-240",
            "layer_2": "INSUL-WALL-RETRO",
            "layer_3": "GP01",
        }
    elif config.tier == "historic":
        # Uninsulated heavyweight solid stone/brick wall sized to exact target U_wall
        r_wall_mat = max(0.05, 1.0 / env.u_wall_w_m2_k - R_FILM_EXT)
        thickness = 0.40
        mats["MASONRY-HIST-400"] = {
            "roughness": "Rough",
            "thickness": thickness,
            "conductivity": round(thickness / r_wall_mat, 4),
            "density": 1950.0,
            "specific_heat": 880.0,
        }
        constructions["WALL-1"] = {"outside_layer": "MASONRY-HIST-400"}

    # 2. Exterior Roof (ROOF-1)
    if config.tier == "modern":
        # Preserve original ROOF-1 (U_with_film = 0.2691 W/(m2*K)) by default; when overridden,
        # adjust insulation resistance while preserving RG01/BR01/WD01 modern roof thermal mass.
        roof_default_u = 0.269
        if abs(float(env.u_roof_w_m2_k) - roof_default_u) > 1e-3:
            r_target_mat = max(0.05, 1.0 / float(env.u_roof_w_m2_k) - R_FILM_EXT)
            r_struct = sum(
                float(mats[m]["thickness"]) / float(mats[m]["conductivity"])
                for m in ("RG01", "BR01", "WD01")
            )
            r_insul = r_target_mat - r_struct
            if r_insul >= 0.01:
                nomass["INSUL-ROOF-MOD-OVR"] = {
                    "roughness": "VeryRough",
                    "thermal_resistance": round(r_insul, 4),
                    "thermal_absorptance": 0.9,
                    "solar_absorptance": 0.5,
                    "visible_absorptance": 0.5,
                }
                constructions["ROOF-1"] = {
                    "outside_layer": "RG01",
                    "layer_2": "BR01",
                    "layer_3": "INSUL-ROOF-MOD-OVR",
                    "layer_4": "WD01",
                }
            else:
                scale = r_struct / r_target_mat
                new_layers = []
                for m in ("RG01", "BR01", "WD01"):
                    m_ovr = f"{m}-ROOF-OVR"
                    mc = dict(mats[m])
                    mc["conductivity"] = round(float(mc["conductivity"]) * scale, 5)
                    mats[m_ovr] = mc
                    new_layers.append(m_ovr)
                constructions["ROOF-1"] = {
                    "outside_layer": new_layers[0],
                    "layer_2": new_layers[1],
                    "layer_3": new_layers[2],
                }
    elif config.tier == "retrofitted":
        mats["CONC-SLAB-100"] = {
            "roughness": "MediumRough",
            "thickness": 0.10,
            "conductivity": 1.31,
            "density": 2240.0,
            "specific_heat": 840.0,
        }
        r_roof_insul = max(0.02, 1.0 / env.u_roof_w_m2_k - R_FILM_EXT - 0.10 / 1.31 - 0.0191 / 0.115)
        nomass["INSUL-ROOF-RETRO"] = {
            "roughness": "Rough",
            "thermal_resistance": round(r_roof_insul, 4),
            "thermal_absorptance": 0.9,
            "solar_absorptance": 0.7,
            "visible_absorptance": 0.7,
        }
        constructions["ROOF-1"] = {
            "outside_layer": "INSUL-ROOF-RETRO",
            "layer_2": "CONC-SLAB-100",
            "layer_3": "WD01",
        }
    elif config.tier == "historic":
        r_roof_mat = max(0.05, 1.0 / env.u_roof_w_m2_k - R_FILM_EXT)
        mats["TIMBER-ROOF-HIST"] = {
            "roughness": "Rough",
            "thickness": 0.12,
            "conductivity": round(0.12 / r_roof_mat, 4),
            "density": 650.0,
            "specific_heat": 1350.0,
        }
        constructions["ROOF-1"] = {"outside_layer": "TIMBER-ROOF-HIST"}

    # 3. Interior partitions (INT-WALL-1)
    if config.tier != "modern":
        r_part = max(0.05, 1.0 / env.u_interzone_wall_w_m2_k - R_FILM_INT)
        mats["PART-MASONRY"] = {
            "roughness": "MediumSmooth",
            "thickness": 0.16,
            "conductivity": round(0.16 / r_part, 4),
            "density": 1600.0,
            "specific_heat": 840.0,
        }
        constructions["INT-WALL-1"] = {"outside_layer": "PART-MASONRY"}

    # 4. Windows and Glass Doors via SimpleGlazingSystem (matches YAML U_window & SHGC cleanly)
    simple_glz = ep.setdefault("WindowMaterial:SimpleGlazingSystem", {})
    glz_name = f"MUSEUM-GLZ-{config.tier.upper()}"
    simple_glz[glz_name] = {
        "u_factor": float(env.u_window_w_m2_k),
        "solar_heat_gain_coefficient": float(env.window_shgc),
        "visible_transmittance": 0.65,
    }
    constructions["MUSEUM-WIN"] = {"outside_layer": glz_name}
    for fen in ep.get("FenestrationSurface:Detailed", {}).values():
        fen["construction_name"] = "MUSEUM-WIN"

    # 5. Infiltration (year-round constant ACH matched to config.envelope.infiltration_ach_design)
    infil_dict = ep.setdefault("ZoneInfiltration:DesignFlowRate", {})
    for z in config.zones:
        key = f"{z.name} Infil 1"
        infil_dict[key] = {
            "zone_or_zonelist_or_space_or_spacelist_name": z.name,
            "schedule_name": "INFIL-SCH",
            "design_flow_rate_calculation_method": "AirChanges/Hour",
            "air_changes_per_hour": float(env.infiltration_ach_design),
            "constant_term_coefficient": 1.0,
            "temperature_term_coefficient": 0.0,
            "velocity_term_coefficient": 0.0,
            "velocity_squared_term_coefficient": 0.0,
        }


def _configure_per_zone_idealloads(
    ep: dict[str, Any],
    config: MuseumROMConfig,
    zone_setpoints: dict[str, tuple[float, float, float, float]],
    hourly_zone_setpoints: dict[str, tuple[Any, Any, Any, Any]] | None = None,
) -> None:
    """Replace central VAV AirLoop with independent per-zone IdealLoads, Thermostat & Humidistat."""
    for legacy_key in _LEGACY_HVAC_KEYS:
        ep.pop(legacy_key, None)

    scheds = ep.setdefault("Schedule:Compact", {})
    # Remove stale centralized setpoint schedules before creating per-zone ones
    for obsolete in ("Htg-SetP-Sch", "Clg-SetP-Sch", "HUMIDIFY-SETP-SCH", "Humidifier Avail Sched"):
        scheds.pop(obsolete, None)

    dual_sp = ep["ThermostatSetpoint:DualSetpoint"] = {}
    thermostats = ep["ZoneControl:Thermostat"] = {}
    humidistats = ep["ZoneControl:Humidistat"] = {}
    ideal_loads = ep["ZoneHVAC:IdealLoadsAirSystem"] = {}
    eq_lists = ep["ZoneHVAC:EquipmentList"] = {}
    eq_conns = ep["ZoneHVAC:EquipmentConnections"] = {}
    nodelists = ep["NodeList"] = {}
    oa_nodes: list[dict[str, str]] = []
    cap_mult = ep["ZoneCapacitanceMultiplier:ResearchSpecial"] = {}
    zone_mixing = ep["ZoneMixing"] = {}

    # Occupancy-coupled fresh air requirements on DesignSpecification:OutdoorAir
    # Source: ASHRAE Standard 62.1 Table 6-1, Museums/galleries (R_p = 3.8 L/(s*person), R_a = 0.3 L/(s*m2))
    dsoa = ep.setdefault("DesignSpecification:OutdoorAir", {})
    dsoa.pop("ZoneMinOARequirements", None)
    for z in config.zones:
        dsoa[f"SZ DSOA {z.name}"] = {
            "outdoor_air_method": "Sum",
            "outdoor_air_flow_per_person": float(config.envelope.oa_flow_per_person_m3_s),
            "outdoor_air_flow_per_zone_floor_area": float(config.envelope.oa_flow_per_area_m3_s_m2),
            "outdoor_air_flow_per_zone": 0.0,
            "outdoor_air_schedule_name": "AlwaysOn",
        }

    hum_mults = compute_humidity_capacity_multipliers(config)
    hourly_map = hourly_zone_setpoints or {}
    file_cols: list[tuple[str, list[float]]] = []
    sched_files = ep.setdefault("Schedule:File", {}) if hourly_map else None

    for idx, z in enumerate(config.zones, start=1):
        htg_sch = f"Htg-SetP-Sch-{idx}"
        clg_sch = f"Clg-SetP-Sch-{idx}"
        hum_sch = f"Hum-SetP-Sch-{idx}"
        dehum_sch = f"Dehum-SetP-Sch-{idx}"

        if z.name in hourly_map:
            th_seq, tc_seq, rhh_seq, rhd_seq = hourly_map[z.name]
            th_vals = [float(x) for x in th_seq]
            tc_vals = [float(x) for x in tc_seq]
            rhh_vals = [float(x) for x in rhh_seq]
            rhd_vals = [float(x) for x in rhd_seq]
            n_hrs = len(th_vals)
            if not (len(tc_vals) == len(rhh_vals) == len(rhd_vals) == n_hrs) or n_hrs <= 0:
                raise ValueError(f"{z.name}: hourly setpoint series lengths must match and be > 0.")
            for h_i in range(n_hrs):
                if th_vals[h_i] > tc_vals[h_i]:
                    raise ValueError(f"{z.name} hour {h_i}: heating setpoint {th_vals[h_i]} > cooling {tc_vals[h_i]}")
                if rhh_vals[h_i] > rhd_vals[h_i]:
                    raise ValueError(f"{z.name} hour {h_i}: humidify {rhh_vals[h_i]} > dehumidify {rhd_vals[h_i]}")

            for sch_name, limits, hdr, vals in (
                (htg_sch, "Temperature", f"{z.name}_Htg", th_vals),
                (clg_sch, "Temperature", f"{z.name}_Clg", tc_vals),
                (hum_sch, "Humidity", f"{z.name}_Hum", rhh_vals),
                (dehum_sch, "Humidity", f"{z.name}_Dehum", rhd_vals),
            ):
                scheds.pop(sch_name, None)
                col_num = len(file_cols) + 1
                file_cols.append((hdr, vals))
                assert sched_files is not None
                sched_files[sch_name] = {
                    "schedule_type_limits_name": limits,
                    "file_name": "setpoints_schedule.csv",
                    "column_number": col_num,
                    "rows_to_skip_at_top": 1,
                    "number_of_hours_of_data": n_hrs,
                    "column_separator": "Comma",
                    "interpolate_to_timestep": "No",
                    "minutes_per_item": 60,
                    "adjust_schedule_for_daylight_savings": "No",
                }
        else:
            t_h, t_c, rh_h, rh_d = zone_setpoints[z.name]
            if t_h > t_c:
                raise ValueError(f"{z.name}: heating setpoint {t_h} > cooling setpoint {t_c}")
            if rh_h > rh_d:
                raise ValueError(f"{z.name}: humidify setpoint {rh_h} > dehumidify setpoint {rh_d}")

            scheds[htg_sch] = _const_compact_schedule(t_h, "Temperature")
            scheds[clg_sch] = _const_compact_schedule(t_c, "Temperature")
            scheds[hum_sch] = _const_compact_schedule(rh_h, "Humidity")
            scheds[dehum_sch] = _const_compact_schedule(rh_d, "Humidity")

        dual_name = f"DualSetPoint-{idx}"
        dual_sp[dual_name] = {
            "heating_setpoint_temperature_schedule_name": htg_sch,
            "cooling_setpoint_temperature_schedule_name": clg_sch,
        }

        thermostats[f"{z.name} Control"] = {
            "zone_or_zonelist_name": z.name,
            "control_type_schedule_name": "Zone Control Type Sched",
            "control_1_object_type": "ThermostatSetpoint:DualSetpoint",
            "control_1_name": dual_name,
        }

        humidistats[f"{z.name} Humidistat"] = {
            "zone_name": z.name,
            "humidifying_relative_humidity_setpoint_schedule_name": hum_sch,
            "dehumidifying_relative_humidity_setpoint_schedule_name": dehum_sch,
        }

        inlet_node = f"{z.name} Ideal Loads Supply Air Node"
        exhaust_node = f"{z.name} Ideal Loads Exhaust Air Node"
        oa_node = f"{z.name} Ideal Loads OA Node"
        oa_nodes.append({"node_or_nodelist_name": oa_node})
        inlet_list = f"{z.name} In Nodes"
        nodelists[inlet_list] = {"nodes": [{"node_name": inlet_node}]}

        sys_name = f"{z.name} Ideal Loads"
        ideal_loads[sys_name] = {
            "availability_schedule_name": "AlwaysOn",
            "zone_supply_air_node_name": inlet_node,
            "zone_exhaust_air_node_name": exhaust_node,
            "outdoor_air_inlet_node_name": oa_node,
            "maximum_heating_supply_air_temperature": 50.0,
            "minimum_cooling_supply_air_temperature": 13.0,
            "maximum_heating_supply_air_humidity_ratio": 0.025,
            "minimum_cooling_supply_air_humidity_ratio": 0.002,
            "heating_limit": "NoLimit",
            "cooling_limit": "NoLimit",
            "dehumidification_control_type": "Humidistat",
            "humidification_control_type": "Humidistat",
            "design_specification_outdoor_air_object_name": f"SZ DSOA {z.name}",
            "demand_controlled_ventilation_type": "OccupancySchedule",
            "outdoor_air_economizer_type": "NoEconomizer",
            "heat_recovery_type": "None",
        }

        eq_list_name = f"{z.name} Eq"
        eq_lists[eq_list_name] = {
            "load_distribution_scheme": "SequentialLoad",
            "equipment": [
                {
                    "zone_equipment_object_type": "ZoneHVAC:IdealLoadsAirSystem",
                    "zone_equipment_name": sys_name,
                    "zone_equipment_cooling_sequence": 1,
                    "zone_equipment_heating_or_no_load_sequence": 1,
                }
            ],
        }

        eq_conns[f"ZoneHVAC:EquipmentConnections {idx}"] = {
            "zone_name": z.name,
            "zone_conditioning_equipment_list_name": eq_list_name,
            "zone_air_inlet_node_or_nodelist_name": inlet_list,
            "zone_air_exhaust_node_or_nodelist_name": exhaust_node,
            "zone_air_node_name": f"{z.name} Node",
            "zone_return_air_node_or_nodelist_name": f"{z.name} Out Node",
        }

        cap_mult[f"{z.name} Moisture Buffer Multiplier"] = {
            "zone_or_zonelist_name": z.name,
            "temperature_capacity_multiplier": 1.0,
            "humidity_capacity_multiplier": hum_mults[z.name],
            "carbon_dioxide_capacity_multiplier": 1.0,
            "generic_contaminant_capacity_multiplier": 1.0,
        }

    ep["OutdoorAir:NodeList"] = {"OutdoorAir:NodeList 1": {"nodes": oa_nodes}}

    # Symmetric inter-zone doorway air mixing matching ROM m_inter
    vols = {z.name: z.volume_m3 for z in config.zones}
    ach_inter = config.envelope.interzone_air_exchange_ach
    for p_idx, part in enumerate(config.interzone_partitions, start=1):
        flow_m3_s = min(vols[part.zone_a], vols[part.zone_b]) * (ach_inter / 3600.0)
        if flow_m3_s <= 0.0:
            continue
        zone_mixing[f"Mix_{p_idx}_AB"] = {
            "zone_or_space_name": part.zone_a,
            "schedule_name": "AlwaysOn",
            "design_flow_rate_calculation_method": "Flow/Zone",
            "design_flow_rate": round(flow_m3_s, 6),
            "source_zone_or_space_name": part.zone_b,
            "delta_temperature": 0.0,
        }
        zone_mixing[f"Mix_{p_idx}_BA"] = {
            "zone_or_space_name": part.zone_b,
            "schedule_name": "AlwaysOn",
            "design_flow_rate_calculation_method": "Flow/Zone",
            "design_flow_rate": round(flow_m3_s, 6),
            "source_zone_or_space_name": part.zone_a,
            "delta_temperature": 0.0,
        }

    # Update People outdoor-air link? Sizing:Zone keeps DSOA object names cleanly
    for sz in ep.get("Sizing:Zone", {}).values():
        zname = sz.get("zone_or_zonelist_name", "")
        if zname in zone_setpoints:
            sz["design_specification_outdoor_air_object_name"] = f"SZ DSOA {zname}"
            sz["zone_load_sizing_method"] = "Sensible And Latent Load"

    if file_cols:
        n_rows = len(file_cols[0][1])
        lines = [",".join(hdr for hdr, _ in file_cols)]
        for r_idx in range(n_rows):
            lines.append(",".join(f"{vals[r_idx]:.6g}" for _, vals in file_cols))
        ep["_museum_extra_files"] = {"setpoints_schedule.csv": "\n".join(lines) + "\n"}


def _configure_outputs(ep: dict[str, Any]) -> None:
    """Request hourly outdoor, zone state, IdealLoads sensible/latent/total energy, and infiltration."""
    ep["Version"] = {"Version 1": {"version_identifier": "23.2"}}
    ep["SimulationControl"] = {
        "SimulationControl 1": {
            "do_zone_sizing_calculation": "No",
            "do_system_sizing_calculation": "No",
            "do_plant_sizing_calculation": "No",
            "run_simulation_for_sizing_periods": "No",
            "run_simulation_for_weather_file_run_periods": "Yes",
        }
    }

    vars_req = [
        ("Environment", "Site Outdoor Air Drybulb Temperature"),
        ("Environment", "Site Outdoor Air Relative Humidity"),
        ("*", "Zone Air Temperature"),
        ("*", "Zone Air Relative Humidity"),
        ("*", "Zone Air Humidity Ratio"),
        ("*", "Zone Ideal Loads Supply Air Sensible Heating Energy"),
        ("*", "Zone Ideal Loads Supply Air Sensible Cooling Energy"),
        ("*", "Zone Ideal Loads Supply Air Latent Heating Energy"),
        ("*", "Zone Ideal Loads Supply Air Latent Cooling Energy"),
        ("*", "Zone Ideal Loads Supply Air Total Heating Energy"),
        ("*", "Zone Ideal Loads Supply Air Total Cooling Energy"),
        ("*", "Zone Ideal Loads Zone Sensible Heating Energy"),
        ("*", "Zone Ideal Loads Zone Sensible Cooling Energy"),
        ("*", "Zone Ideal Loads Zone Latent Heating Energy"),
        ("*", "Zone Ideal Loads Zone Latent Cooling Energy"),
        ("*", "Zone Ideal Loads Zone Total Heating Energy"),
        ("*", "Zone Ideal Loads Zone Total Cooling Energy"),
        ("*", "Zone Ideal Loads Outdoor Air Mass Flow Rate"),
        ("*", "Zone Infiltration Mass Flow Rate"),
    ]
    out_vars: dict[str, Any] = {}
    for idx, (key_value, var_name) in enumerate(vars_req, start=1):
        out_vars[f"Output:Variable {idx}"] = {
            "key_value": key_value,
            "variable_name": var_name,
            "reporting_frequency": "Hourly",
        }
    ep["Output:Variable"] = out_vars
    ep["Output:VariableDictionary"] = {"Output:VariableDictionary 1": {"key_field": "IDF"}}
    ep["OutputControl:Table:Style"] = {"OutputControl:Table:Style 1": {"column_separator": "HTML"}}


def build_museum_epjson(
    tier: str = "modern",
    *,
    t_heat_sp_c: float = 21.0,
    t_cool_sp_c: float = 21.0,
    rh_hum_sp_percent: float = 50.0,
    rh_dehum_sp_percent: float = 50.0,
    zone_setpoints: dict[str, tuple[float, float, float, float]] | None = None,
    hourly_zone_setpoints: dict[str, tuple[Any, Any, Any, Any]] | None = None,
    base_epjson_path: str | Path | None = None,
    output_path: str | Path | None = None,
    timestep_per_hour: int = 4,
    align_people_latent: bool = True,
    config_override: MuseumROMConfig | None = None,
) -> dict[str, Any]:
    """Build an EnergyPlus 23.2 museum epJSON dictionary for the specified building tier.

    Parameters
    ----------
    tier:
        One of ``"historic"``, ``"retrofitted"``, or ``"modern"``.
    t_heat_sp_c, t_cool_sp_c, rh_hum_sp_percent, rh_dehum_sp_percent:
        Default uniform dual setpoints applied to all 5 controlled zones unless
        overridden by ``zone_setpoints`` or ``hourly_zone_setpoints``.
    zone_setpoints:
        Optional mapping ``zone_name -> (t_heat, t_cool, rh_hum, rh_dehum)``.
    hourly_zone_setpoints:
        Optional mapping ``zone_name -> (t_heat_seq, t_cool_seq, rh_hum_seq, rh_dehum_seq)``
        of 8760 hourly sequences exported via ``Schedule:File``.
    """
    config = config_override if config_override is not None else load_building_tier(tier)
    src_path = Path(base_epjson_path) if base_epjson_path is not None else DEFAULT_BASE_EPJSON
    ep = copy.deepcopy(json.loads(src_path.read_text(encoding="utf-8")))

    sp_map: dict[str, tuple[float, float, float, float]] = {
        z.name: (t_heat_sp_c, t_cool_sp_c, rh_hum_sp_percent, rh_dehum_sp_percent)
        for z in config.zones
    }
    if zone_setpoints is not None:
        for zname, vals in zone_setpoints.items():
            if zname not in sp_map:
                raise KeyError(f"Unknown zone '{zname}' in zone_setpoints.")
            sp_map[zname] = tuple(float(v) for v in vals)  # type: ignore[assignment]
    if hourly_zone_setpoints is not None:
        for zname in hourly_zone_setpoints:
            if zname not in sp_map:
                raise KeyError(f"Unknown zone '{zname}' in hourly_zone_setpoints.")

    ep["Timestep"] = {"Timestep 1": {"number_of_timesteps_per_hour": int(timestep_per_hour)}}
    _configure_museum_schedules(ep, config, align_people_latent=align_people_latent)
    _configure_envelope_and_infiltration(ep, config)
    _configure_per_zone_idealloads(ep, config, sp_map, hourly_zone_setpoints=hourly_zone_setpoints)
    _configure_outputs(ep)

    if output_path is not None:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        ep_to_write = dict(ep)
        extra_files = ep_to_write.pop("_museum_extra_files", None)
        if isinstance(extra_files, dict):
            for fname, content in extra_files.items():
                (out_p.parent / fname).write_text(str(content), encoding="utf-8")
        out_p.write_text(json.dumps(ep_to_write, indent=2), encoding="utf-8")

    return ep
