"""EnergyPlus 23.2 native CoolReheat (AirLoopHVAC:UnitarySystem) sanity check on Singapore F0.

Implements the PR #27 suggested validation (``docs/TASKS.md`` S4.5): runs a 5-zone
independent single-zone ``AirLoopHVAC:UnitarySystem`` with ``Dehumidification Control Type = CoolReheat``,
``Latent Load Control = LatentOrSensibleLoadControl``, constant-COP DX cooling coil
(``COP = 3.2``, ``SHR = 0.66``, ``140 W/m2`` matching ``building_modern.yaml``), electric reheat
(``eta = 1.0``), and ASHRAE 62.1 DCV outdoor air on ``singapore / modern / F0`` (21 C / 50% RH),
comparing its cooling + reheat electricity against ``IdealLoads`` (no reheat), Layer A ROM, and
Layer B ``IdealLoads + eplus/reheat.py`` post-processing.
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any

import numpy as np

from src.museum_v2.eplus import (
    CONTROLLED_ZONES,
    build_museum_epjson,
    find_energyplus_binary,
    parse_eplus_err,
)
from src.museum_v2.rom import load_building_tier

J_TO_KWH = 1.0 / 3_600_000.0


def build_singapore_coolreheat_epjson(
    *,
    tier: str = "modern",
    q_cap_w_per_m2: float = 140.0,
    rated_shr: float = 0.66,
    flow_m3_s_per_w: float = 4.1e-5,
    hourly_zone_setpoints: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Build 5-zone single-zone AirLoopHVAC:UnitarySystem (CoolReheat) epJSON for F0 or any hourly trajectory."""
    cfg = load_building_tier(tier)
    if hourly_zone_setpoints is not None:
        ep = build_museum_epjson(
            tier=tier,
            hourly_zone_setpoints=hourly_zone_setpoints,
            align_people_latent=True,
        )
    else:
        ep = build_museum_epjson(
            tier=tier,
            t_heat_sp_c=21.0,
            t_cool_sp_c=21.0,
            rh_hum_sp_percent=50.0,
            rh_dehum_sp_percent=50.0,
            align_people_latent=True,
        )
    extra_files = dict(ep.pop("_museum_extra_files", {}) or {})
    for k in (
        "ZoneHVAC:IdealLoadsAirSystem",
        "ZoneHVAC:EquipmentList",
        "ZoneHVAC:EquipmentConnections",
        "NodeList",
        "OutdoorAir:NodeList",
        "Output:Variable",
    ):
        ep.pop(k, None)

    ep["SizingPeriod:DesignDay"] = {
        "Singapore Summer Design Day": {
            "month": 5,
            "day_of_month": 21,
            "day_type": "SummerDesignDay",
            "maximum_dry_bulb_temperature": 34.0,
            "daily_dry_bulb_temperature_range": 4.0,
            "humidity_condition_type": "WetBulb",
            "wetbulb_or_dewpoint_at_maximum_dry_bulb": 27.5,
            "barometric_pressure": 101135.0,
            "wind_speed": 3.0,
            "wind_direction": 180.0,
            "solar_model_indicator": "ASHRAEClearSky",
            "sky_clearness": 1.0,
        },
        "Singapore Mild Design Day": {
            "month": 12,
            "day_of_month": 21,
            "day_type": "WinterDesignDay",
            "maximum_dry_bulb_temperature": 21.0,
            "daily_dry_bulb_temperature_range": 0.0,
            "humidity_condition_type": "WetBulb",
            "wetbulb_or_dewpoint_at_maximum_dry_bulb": 20.0,
            "barometric_pressure": 101135.0,
            "wind_speed": 2.0,
            "wind_direction": 0.0,
            "solar_model_indicator": "ASHRAEClearSky",
            "sky_clearness": 0.0,
        },
    }
    ep["SimulationControl"] = {
        "SimulationControl 1": {
            "do_zone_sizing_calculation": "Yes",
            "do_system_sizing_calculation": "Yes",
            "do_plant_sizing_calculation": "No",
            "run_simulation_for_sizing_periods": "No",
            "run_simulation_for_weather_file_run_periods": "Yes",
        }
    }
    # Flat unit performance curves so effective DX COP equals tier COP_cooling = 3.2 directly
    ep["Curve:Biquadratic"] = {
        "DX_Flat": {
            "coefficient1_constant": 1.0,
            "coefficient2_x": 0.0,
            "coefficient3_x_2": 0.0,
            "coefficient4_y": 0.0,
            "coefficient5_y_2": 0.0,
            "coefficient6_x_y": 0.0,
            "minimum_value_of_x": 5.0,
            "maximum_value_of_x": 35.0,
            "minimum_value_of_y": 10.0,
            "maximum_value_of_y": 50.0,
        }
    }
    ep["Curve:Quadratic"] = {
        "DX_QuadFlat": {
            "coefficient1_constant": 1.0,
            "coefficient2_x": 0.0,
            "coefficient3_x_2": 0.0,
            "minimum_value_of_x": 0.0,
            "maximum_value_of_x": 2.0,
        }
    }

    for sec in (
        "AirLoopHVAC",
        "AirLoopHVAC:SupplyPath",
        "AirLoopHVAC:ReturnPath",
        "AirLoopHVAC:ZoneSplitter",
        "AirLoopHVAC:ZoneMixer",
        "AirLoopHVAC:ControllerList",
        "Branch",
        "BranchList",
        "OutdoorAir:Mixer",
        "OutdoorAir:NodeList",
        "AirLoopHVAC:OutdoorAirSystem",
        "AirLoopHVAC:OutdoorAirSystem:EquipmentList",
        "Controller:OutdoorAir",
        "Controller:MechanicalVentilation",
        "AirLoopHVAC:UnitarySystem",
        "Fan:ConstantVolume",
        "Coil:Cooling:DX:SingleSpeed",
        "Coil:Heating:Electric",
        "AirTerminal:SingleDuct:ConstantVolume:NoReheat",
        "ZoneHVAC:AirDistributionUnit",
        "ZoneHVAC:EquipmentList",
        "ZoneHVAC:EquipmentConnections",
        "Sizing:System",
        "Sizing:Zone",
    ):
        ep[sec] = {}

    oa_nodes: list[dict[str, str]] = []
    for idx, z in enumerate(cfg.zones, start=1):
        zn = z.name
        loop = f"{zn} Loop"
        q_cap = float(q_cap_w_per_m2) * float(z.floor_area_m2)
        v_flow = q_cap * float(flow_m3_s_per_w)

        ep["Sizing:Zone"][f"SZ_{zn}"] = {
            "zone_or_zonelist_name": zn,
            "zone_cooling_design_supply_air_temperature_input_method": "SupplyAirTemperature",
            "zone_cooling_design_supply_air_temperature": 12.0,
            "zone_heating_design_supply_air_temperature_input_method": "SupplyAirTemperature",
            "zone_heating_design_supply_air_temperature": 40.0,
            "zone_cooling_design_supply_air_humidity_ratio": 0.007,
            "zone_heating_design_supply_air_humidity_ratio": 0.008,
            "design_specification_outdoor_air_object_name": f"SZ DSOA {zn}",
            "zone_load_sizing_method": "Sensible And Latent Load",
        }
        ep["Sizing:System"][f"SS_{zn}"] = {
            "airloop_name": loop,
            "type_of_load_to_size_on": "Total",
            "design_outdoor_air_flow_rate": "Autosize",
            "central_heating_maximum_system_air_flow_ratio": 1.0,
            "preheat_design_temperature": 7.0,
            "preheat_design_humidity_ratio": 0.008,
            "precool_design_temperature": 12.0,
            "precool_design_humidity_ratio": 0.007,
            "central_cooling_design_supply_air_temperature": 12.0,
            "central_heating_design_supply_air_temperature": 40.0,
            "type_of_zone_sum_to_use": "NonCoincident",
            "100_outdoor_air_in_cooling": "No",
            "100_outdoor_air_in_heating": "No",
            "central_cooling_design_supply_air_humidity_ratio": 0.007,
            "central_heating_design_supply_air_humidity_ratio": 0.008,
            "cooling_supply_air_flow_rate_method": "DesignDay",
            "heating_supply_air_flow_rate_method": "DesignDay",
            "system_outdoor_air_method": "ZoneSum",
        }

        sup_in = f"{zn} Supply Inlet"
        oa_in = f"{zn} OA Inlet"
        oa_rel = f"{zn} OA Relief"
        mixed = f"{zn} Mixed Air"
        sup_out = f"{zn} Supply Outlet"
        dem_in = f"{zn} Demand Inlet"
        zone_in = f"{zn} Zone Inlet"
        zone_out = f"{zn} Zone Outlet"
        dem_out = f"{zn} Demand Outlet"
        fan_out = f"{zn} Fan Outlet"
        cool_out = f"{zn} Cool Outlet"
        heat_out = f"{zn} Heat Outlet"
        oa_nodes.append({"node_or_nodelist_name": oa_in})

        ep["OutdoorAir:Mixer"][f"{zn} OAMixer"] = {
            "mixed_air_node_name": mixed,
            "outdoor_air_stream_node_name": oa_in,
            "relief_air_stream_node_name": oa_rel,
            "return_air_stream_node_name": sup_in,
        }
        ep["Controller:MechanicalVentilation"][f"{zn} MechVent"] = {
            "availability_schedule_name": "AlwaysOn",
            "demand_controlled_ventilation": "Yes",
            "system_outdoor_air_method": "ZoneSum",
            "zone_specifications": [
                {
                    "zone_or_zonelist_name": zn,
                    "design_specification_outdoor_air_object_name": f"SZ DSOA {zn}",
                }
            ],
        }
        ep["Controller:OutdoorAir"][f"{zn} OACtrl"] = {
            "relief_air_outlet_node_name": oa_rel,
            "return_air_node_name": sup_in,
            "mixed_air_node_name": mixed,
            "actuator_node_name": oa_in,
            "minimum_outdoor_air_flow_rate": 0.0,
            "maximum_outdoor_air_flow_rate": v_flow,
            "economizer_control_type": "NoEconomizer",
            "mechanical_ventilation_controller_name": f"{zn} MechVent",
        }
        ep["AirLoopHVAC:OutdoorAirSystem:EquipmentList"][f"{zn} OAEqList"] = {
            "component_1_object_type": "OutdoorAir:Mixer",
            "component_1_name": f"{zn} OAMixer",
        }
        ep["AirLoopHVAC:OutdoorAirSystem"][f"{zn} OASys"] = {
            "controller_list_name": f"{zn} OACtrlList",
            "outdoor_air_equipment_list_name": f"{zn} OAEqList",
        }
        ep["AirLoopHVAC:ControllerList"][f"{zn} OACtrlList"] = {
            "controller_1_object_type": "Controller:OutdoorAir",
            "controller_1_name": f"{zn} OACtrl",
        }
        ep["Fan:ConstantVolume"][f"{zn} Fan"] = {
            "availability_schedule_name": "AlwaysOn",
            "fan_total_efficiency": 0.65,
            "pressure_rise": 300.0,
            "maximum_flow_rate": v_flow,
            "motor_efficiency": 0.90,
            "motor_in_airstream_fraction": 0.0,
            "air_inlet_node_name": mixed,
            "air_outlet_node_name": fan_out,
        }
        ep["Coil:Cooling:DX:SingleSpeed"][f"{zn} DXCoil"] = {
            "availability_schedule_name": "AlwaysOn",
            "gross_rated_total_cooling_capacity": q_cap,
            "gross_rated_sensible_heat_ratio": float(rated_shr),
            "gross_rated_cooling_cop": float(cfg.hvac.cop_cooling),
            "rated_air_flow_rate": v_flow,
            "air_inlet_node_name": fan_out,
            "air_outlet_node_name": cool_out,
            "total_cooling_capacity_function_of_temperature_curve_name": "DX_Flat",
            "total_cooling_capacity_function_of_flow_fraction_curve_name": "DX_QuadFlat",
            "energy_input_ratio_function_of_temperature_curve_name": "DX_Flat",
            "energy_input_ratio_function_of_flow_fraction_curve_name": "DX_QuadFlat",
            "part_load_fraction_correlation_curve_name": "DX_QuadFlat",
        }
        ep["Coil:Heating:Electric"][f"{zn} PrimHeat"] = {
            "availability_schedule_name": "AlwaysOn",
            "efficiency": float(cfg.hvac.eta_heating),
            "nominal_capacity": q_cap,
            "air_inlet_node_name": cool_out,
            "air_outlet_node_name": heat_out,
        }
        ep["Coil:Heating:Electric"][f"{zn} SuppReheat"] = {
            "availability_schedule_name": "AlwaysOn",
            "efficiency": float(cfg.hvac.eta_reheat),
            "nominal_capacity": q_cap,
            "air_inlet_node_name": heat_out,
            "air_outlet_node_name": sup_out,
        }
        ep["AirLoopHVAC:UnitarySystem"][f"{zn} Unitary"] = {
            "control_type": "Load",
            "controlling_zone_or_thermostat_location": zn,
            "dehumidification_control_type": "CoolReheat",
            "latent_load_control": "LatentOrSensibleLoadControl",
            "availability_schedule_name": "AlwaysOn",
            "air_inlet_node_name": mixed,
            "air_outlet_node_name": sup_out,
            "supply_fan_object_type": "Fan:ConstantVolume",
            "supply_fan_name": f"{zn} Fan",
            "fan_placement": "BlowThrough",
            "supply_air_fan_operating_mode_schedule_name": "AlwaysOn",
            "heating_coil_object_type": "Coil:Heating:Electric",
            "heating_coil_name": f"{zn} PrimHeat",
            "cooling_coil_object_type": "Coil:Cooling:DX:SingleSpeed",
            "cooling_coil_name": f"{zn} DXCoil",
            "supplemental_heating_coil_object_type": "Coil:Heating:Electric",
            "supplemental_heating_coil_name": f"{zn} SuppReheat",
            "cooling_supply_air_flow_rate_method": "SupplyAirFlowRate",
            "cooling_supply_air_flow_rate": v_flow,
            "heating_supply_air_flow_rate_method": "SupplyAirFlowRate",
            "heating_supply_air_flow_rate": v_flow,
            "no_load_supply_air_flow_rate_method": "SupplyAirFlowRate",
            "no_load_supply_air_flow_rate": v_flow,
            "maximum_supply_air_temperature": 50.0,
            "maximum_outdoor_dry_bulb_temperature_for_supplemental_heater_operation": 45.0,
        }
        ep["Branch"][f"{zn} MainBranch"] = {
            "components": [
                {
                    "component_object_type": "AirLoopHVAC:OutdoorAirSystem",
                    "component_name": f"{zn} OASys",
                    "component_inlet_node_name": sup_in,
                    "component_outlet_node_name": mixed,
                },
                {
                    "component_object_type": "AirLoopHVAC:UnitarySystem",
                    "component_name": f"{zn} Unitary",
                    "component_inlet_node_name": mixed,
                    "component_outlet_node_name": sup_out,
                },
            ]
        }
        ep["BranchList"][f"{zn} Branches"] = {"branches": [{"branch_name": f"{zn} MainBranch"}]}
        ep["AirLoopHVAC:ZoneSplitter"][f"{zn} Splitter"] = {
            "inlet_node_name": dem_in,
            "nodes": [{"outlet_node_name": f"{zn} ATU Inlet"}],
        }
        ep["AirLoopHVAC:SupplyPath"][f"{zn} SupPath"] = {
            "supply_air_path_inlet_node_name": dem_in,
            "components": [
                {
                    "component_object_type": "AirLoopHVAC:ZoneSplitter",
                    "component_name": f"{zn} Splitter",
                }
            ],
        }
        ep["AirLoopHVAC:ZoneMixer"][f"{zn} Mixer"] = {
            "outlet_node_name": dem_out,
            "nodes": [{"inlet_node_name": zone_out}],
        }
        ep["AirLoopHVAC:ReturnPath"][f"{zn} RetPath"] = {
            "return_air_path_outlet_node_name": dem_out,
            "components": [
                {
                    "component_object_type": "AirLoopHVAC:ZoneMixer",
                    "component_name": f"{zn} Mixer",
                }
            ],
        }
        ep["AirTerminal:SingleDuct:ConstantVolume:NoReheat"][f"{zn} ATU"] = {
            "availability_schedule_name": "AlwaysOn",
            "air_inlet_node_name": f"{zn} ATU Inlet",
            "air_outlet_node_name": zone_in,
            "maximum_air_flow_rate": v_flow,
        }
        ep["ZoneHVAC:AirDistributionUnit"][f"{zn} ADU"] = {
            "air_distribution_unit_outlet_node_name": zone_in,
            "air_terminal_object_type": "AirTerminal:SingleDuct:ConstantVolume:NoReheat",
            "air_terminal_name": f"{zn} ATU",
        }
        ep["ZoneHVAC:EquipmentList"][f"{zn} Eq"] = {
            "load_distribution_scheme": "SequentialLoad",
            "equipment": [
                {
                    "zone_equipment_object_type": "ZoneHVAC:AirDistributionUnit",
                    "zone_equipment_name": f"{zn} ADU",
                    "zone_equipment_cooling_sequence": 1,
                    "zone_equipment_heating_or_no_load_sequence": 1,
                }
            ],
        }
        ep["ZoneHVAC:EquipmentConnections"][f"ZEC_{idx}"] = {
            "zone_name": zn,
            "zone_conditioning_equipment_list_name": f"{zn} Eq",
            "zone_air_inlet_node_or_nodelist_name": zone_in,
            "zone_air_node_name": f"{zn} Node",
            "zone_return_air_node_or_nodelist_name": zone_out,
        }
        ep["AirLoopHVAC"][loop] = {
            "branch_list_name": f"{zn} Branches",
            "supply_side_inlet_node_name": sup_in,
            "demand_side_outlet_node_name": dem_out,
            "demand_side_inlet_node_names": dem_in,
            "supply_side_outlet_node_names": sup_out,
            "design_supply_air_flow_rate": v_flow,
        }

    ep["OutdoorAir:NodeList"] = {"OutdoorAir:NodeList 1": {"nodes": oa_nodes}}
    ep["Output:Variable"] = {
        "OV1": {"key_value": "*", "variable_name": "Zone Air Temperature", "reporting_frequency": "Hourly"},
        "OV2": {"key_value": "*", "variable_name": "Zone Air Relative Humidity", "reporting_frequency": "Hourly"},
        "OV3": {"key_value": "*", "variable_name": "Cooling Coil Electricity Energy", "reporting_frequency": "Hourly"},
        "OV4": {"key_value": "*", "variable_name": "Heating Coil Electricity Energy", "reporting_frequency": "Hourly"},
        "OV5": {"key_value": "*", "variable_name": "Fan Electricity Energy", "reporting_frequency": "Hourly"},
        "OV6": {"key_value": "*", "variable_name": "Cooling Coil Total Cooling Energy", "reporting_frequency": "Hourly"},
        "OV7": {"key_value": "*", "variable_name": "Cooling Coil Sensible Cooling Energy", "reporting_frequency": "Hourly"},
        "OV8": {"key_value": "*", "variable_name": "Cooling Coil Latent Cooling Energy", "reporting_frequency": "Hourly"},
        "OV9": {"key_value": "*", "variable_name": "Air System Outdoor Air Mass Flow Rate", "reporting_frequency": "Hourly"},
    }
    return ep, extra_files


def build_singapore_f0_coolreheat_epjson(
    *,
    tier: str = "modern",
    q_cap_w_per_m2: float = 140.0,
    rated_shr: float = 0.66,
    flow_m3_s_per_w: float = 4.1e-5,
) -> dict[str, Any]:
    """Backward-compatible wrapper returning F0 CoolReheat epJSON."""
    ep, _ = build_singapore_coolreheat_epjson(
        tier=tier,
        q_cap_w_per_m2=q_cap_w_per_m2,
        rated_shr=rated_shr,
        flow_m3_s_per_w=flow_m3_s_per_w,
        hourly_zone_setpoints=None,
    )
    return ep


def run_native_coolreheat_singapore(
    epw_path: Path,
    *,
    trajectory: Any | None = None,
    case_label: str = "F0",
    profile: str = "panel_painting",
    forcing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run EnergyPlus 23.2 native CoolReheat on singapore/modern for F0 or any SetpointTrajectory."""
    from src.museum_v2.controllers import (
        check_object_damage_violation,
        kramer_adaptive_temperature_limits,
        make_damage_thresholds,
        opening_hours_mask,
    )

    cfg = load_building_tier("modern")
    area = float(sum(z.floor_area_m2 for z in cfg.zones))
    hmap = None
    if trajectory is not None:
        hmap = {
            z: (
                trajectory.t_heat_sp_c[:, i],
                trajectory.t_cool_sp_c[:, i],
                trajectory.rh_hum_sp_percent[:, i],
                trajectory.rh_dehum_sp_percent[:, i],
            )
            for i, z in enumerate(CONTROLLED_ZONES)
        }
    ep, extra_files = build_singapore_coolreheat_epjson(
        tier="modern",
        q_cap_w_per_m2=140.0,
        rated_shr=0.66,
        flow_m3_s_per_w=4.1e-5,
        hourly_zone_setpoints=hmap,
    )

    ep_bin, extra_lib = find_energyplus_binary()
    env = dict(os.environ)
    if extra_lib is not None:
        prev_ld = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{extra_lib}:{prev_ld}" if prev_ld else str(extra_lib)

    with tempfile.TemporaryDirectory(prefix="eplus_coolreheat_") as td_str:
        td = Path(td_str)
        for fname, content in extra_files.items():
            (td / fname).write_text(content, encoding="utf-8")
        (td / "in.epJSON").write_text(json.dumps(ep, indent=2), encoding="utf-8")
        proc = subprocess.run(
            [str(ep_bin), "--readvars", "--weather", str(epw_path.resolve()), "--output-directory", str(td), str(td / "in.epJSON")],
            env=env,
            cwd=str(td),
            capture_output=True,
            text=True,
            check=False,
        )
        warnings, severe = parse_eplus_err(td / "eplusout.err") if (td / "eplusout.err").is_file() else ((), ())
        if proc.returncode != 0 or any("Fatal" in s for s in severe):
            raise RuntimeError(f"Native CoolReheat EnergyPlus failed ({case_label}): severe={severe}, stderr={proc.stderr[-400:]}")

        with (td / "eplusout.csv").open("r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            headers = [h.strip() for h in next(reader)]
            cols: dict[str, list[float]] = {h: [] for h in headers[1:]}
            for row in reader:
                if not row or not row[0].strip():
                    continue
                for i in range(1, len(headers)):
                    cols[headers[i]].append(float(row[i]))

    dx_elec = sum(sum(v) for k, v in cols.items() if "Cooling Coil Electricity Energy" in k) * J_TO_KWH / area
    prim_heat = sum(sum(v) for k, v in cols.items() if "PRIMHEAT:Heating Coil Electricity Energy" in k) * J_TO_KWH / area
    reheat_elec = sum(sum(v) for k, v in cols.items() if "SUPPREHEAT:Heating Coil Electricity Energy" in k) * J_TO_KWH / area
    fan_elec = sum(sum(v) for k, v in cols.items() if "Fan Electricity Energy" in k) * J_TO_KWH / area
    dx_tot_th = sum(sum(v) for k, v in cols.items() if "Cooling Coil Total Cooling Energy" in k) * J_TO_KWH / area
    dx_sens_th = sum(sum(v) for k, v in cols.items() if "Cooling Coil Sensible Cooling Energy" in k) * J_TO_KWH / area
    dx_lat_th = sum(sum(v) for k, v in cols.items() if "Cooling Coil Latent Cooling Energy" in k) * J_TO_KWH / area
    oa_mean = sum(float(np.mean(v)) for k, v in cols.items() if "Air System Outdoor Air Mass Flow Rate" in k)

    t_cols, rh_cols = [], []
    t_means, rh_means, rh_maxs, t_in_band, rh_in_band = [], [], [], [], []
    for z in CONTROLLED_ZONES:
        tk = next(h for h in cols if h.startswith(f"{z}:Zone Air Temperature"))
        rk = next(h for h in cols if h.startswith(f"{z}:Zone Air Relative Humidity"))
        ta = np.asarray(cols[tk], dtype=np.float64)
        ra = np.asarray(cols[rk], dtype=np.float64)
        t_cols.append(ta)
        rh_cols.append(ra)
        t_means.append(float(np.mean(ta)))
        rh_means.append(float(np.mean(ra)))
        rh_maxs.append(float(np.max(ra)))
        t_in_band.append(float(np.mean((ta >= 20.0) & (ta <= 22.0))))
        rh_in_band.append(float(np.mean((ra >= 45.0) & (ra <= 55.0))))

    t_air = np.column_stack(t_cols)
    rh_air = np.column_stack(rh_cols)
    thr_nom = make_damage_thresholds("nominal")
    v_arr, _ = check_object_damage_violation(t_air[None], rh_air[None], profile, thr_nom)
    viol_b = float(v_arr[0])

    atl_pct = None
    if forcing is not None:
        n_h = t_air.shape[0]
        open_mask = opening_hours_mask(n_h, start_day_of_week=forcing["start_day_of_week"])
        t_lo_atl, t_hi_atl, _ = kramer_adaptive_temperature_limits(forcing["t_out_c"])
        t_open = t_air[open_mask]
        atl_ok = (t_open >= t_lo_atl[open_mask, None] - 0.25) & (t_open <= t_hi_atl[open_mask, None] + 0.25)
        atl_pct = round(100.0 * float(np.mean(atl_ok)), 2)

    total_eui = dx_elec + prim_heat + reheat_elec + fan_elec
    return {
        "case": f"singapore/modern/{case_label}",
        "strategy": case_label,
        "system_type": "5x AirLoopHVAC:UnitarySystem (CoolReheat, DX SingleSpeed 140 W/m2, SHR=0.66, COP=3.2, Fan:ConstantVolume)",
        "n_warnings": len(warnings),
        "n_severe_errors": len(severe),
        "oa_mean_kg_s": round(oa_mean, 4),
        "t_mean_c": round(float(np.mean(t_means)), 2),
        "rh_mean_pct": round(float(np.mean(rh_means)), 2),
        "rh_max_pct": round(float(max(rh_maxs)), 2),
        "t_21pm1_compliance_pct": round(100.0 * float(np.mean(t_in_band)), 2),
        "rh_50pm5_compliance_pct": round(100.0 * float(np.mean(rh_in_band)), 2),
        "viol_b": round(viol_b, 5),
        "atl_pct": atl_pct,
        "dx_cool_elec_kwh_m2": round(dx_elec, 2),
        "prim_heat_elec_kwh_m2": round(prim_heat, 2),
        "reheat_elec_kwh_m2": round(reheat_elec, 2),
        "fan_elec_kwh_m2": round(fan_elec, 2),
        "total_eui_kwh_m2": round(total_eui, 2),
        "reheat_frac_pct": round(100.0 * reheat_elec / max(total_eui, 1e-9), 2),
        "dx_total_thermal_kwh_m2": round(dx_tot_th, 1),
        "dx_sens_thermal_kwh_m2": round(dx_sens_th, 1),
        "dx_lat_thermal_kwh_m2": round(dx_lat_th, 1),
        "effective_cop": round(dx_tot_th / max(dx_elec, 1e-9), 2),
    }


def run_native_coolreheat_f0_singapore(epw_path: Path) -> dict[str, Any]:
    """Run EnergyPlus 23.2 native CoolReheat sanity check on singapore/modern/F0."""
    return run_native_coolreheat_singapore(epw_path, trajectory=None, case_label="F0")
