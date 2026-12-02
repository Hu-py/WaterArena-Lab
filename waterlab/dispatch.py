"""Public, allowlisted execution boundary for private World Agent requests.

Only sanitized synthetic engineering fixtures may cross into this public
repository. The event payload is untrusted input: it is validated against a
fixed tool catalog before any native model is installed or executed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

from .common import DAY, dump, read, digest, require

DRAIN = "WTYPE-URBAN-DRAINAGE"
RIVER = "WTYPE-RIVER-NETWORK"
RES = "WTYPE-RESERVOIR-DAM"
HYD = "WTYPE-WATERSHED-HYDROLOGY"
SUP = "WTYPE-WATER-SUPPLY"
WW = "WTYPE-WASTEWATER-TREATMENT"
AGR = "WTYPE-AGRICULTURAL-WATER"
CAPS = ["run_forward_model", "read_state"]
REQ_FIELDS = ("component_types", "process_types", "state_variables",
              "data_roles", "required_capabilities")

def _edge(source, sink, start, days):
    return {"from": source, "to": sink, "quantity": "water_volume",
            "unit": "m3", "semantics": "integrated_over_half_open_interval",
            "interval_seconds": DAY, "start_utc": start,
            "interval_count": days, "direction": "one_way"}

def _physical(types, components, processes, states):
    return {
        "compatible_world_type_ids": types,
        "component_types": components.split(),
        "process_types": processes.split(),
        "state_variables": states.split(),
        "data_roles": ["forcing"],
        "required_capabilities": list(CAPS),
    }

RES_COMP = "reservoir outlet"
RES_PROC = "reservoir_storage_balance controlled_release"
RES_STATE = "reservoir_storage reservoir_level release"
GR_COMP = "catchment production_store routing_store"
GR_PROC = "rainfall_runoff soil_water_storage evapotranspiration unit_hydrograph_routing"
GR_STATE = "production_store routing_store runoff_volume actual_evapotranspiration"
RUNOFF_EDGE = _edge(HYD, RES, "2020-01-01T00:00:00Z", 30)
IRRIGATION_EDGE = _edge(RES, AGR, "2020-04-15T00:00:00Z", 84)

# This catalog is deliberately duplicated at the public trust boundary.
# It is an allowlist, not a general Python plugin/import interface.
TOOL_SPECS = {
    "drainage.generated_rtc": {
        "world_types": [DRAIN],
        "physical": {**_physical([DRAIN],
            "rain_gage subcatchment junction conduit outfall orifice storage",
            "rainfall_runoff infiltration hydraulic_routing",
            "junction_depth orifice_flow"),
            "required_capabilities": ["run_forward_model", "read_state", "control_component"]},
        "duration_seconds": 7200,
        "parameters": None,
        "minimum_supported_counts": {"rain_gage": 1, "subcatchment": 1,
            "junction": 2, "outfall": 1, "orifice": 1},
        "exchanges": [],
        "mode": "generated_drainage",
        "scope": "bounded deterministic multi-topology SWMM RTC fixture; synthetic and uncalibrated",
    },
    "drainage.fixed": {
        "world_types": [DRAIN],
        "physical": _physical([DRAIN],
            "rain_gage subcatchment junction conduit outfall",
            "rainfall_runoff infiltration hydraulic_routing",
            "junction_depth outlet_flow"),
        "duration_seconds": 7200,
        "parameters": {},
        "minimum_supported_counts": {"junction": 2},
        "exchanges": [],
        "mode": "drainage",
        "scope": "EPA SWMM fixed synthetic drainage fixture; no controllable actuator",
    },
    "river.confluence": {
        "world_types": [RIVER],
        "physical": _physical([RIVER],
            "river_reach river_junction downstream_boundary",
            "river_routing open_channel_hydraulics",
            "river_depth river_stage river_discharge"),
        "duration_seconds": 21600,
        "parameters": {"reach_count": 5, "reach_length_m": 200.0,
            "bed_slope": 0.002, "bottom_width_m": 6.0,
            "manning_n": 0.032, "peak_inflow_m3s": 3.0,
            "layout": "confluence"},
        "minimum_supported_counts": {"river_reach": 5},
        "exchanges": [],
        "mode": "river",
        "scope": "SWMM dynamic-wave open-channel hydraulics; not floodplain inundation",
    },
    "supply.loop": {
        "world_types": [SUP],
        "physical": _physical([SUP],
            "junction pipe source_reservoir pump tank",
            "pressurized_hydraulics demand_response pumping tank_storage pressure_driven_demand",
            "nodal_pressure pipe_flow pump_flow pump_head_gain tank_level delivered_demand"),
        "duration_seconds": DAY,
        "parameters": {"node_count": 6, "demand_lps": 1.8,
            "pump_shutoff_head_m": 45.0, "tank_diameter_m": 22.0,
            "tank_initial_level_m": 8.0, "grammar": "loop"},
        "minimum_supported_counts": {"junction": 6, "pump": 1, "tank": 1},
        "exchanges": [],
        "mode": "supply",
        "scope": "EPANET 2.2 / WNTR pressure-driven supply; fixed-speed pump",
    },
    "reservoir.single": {
        "world_types": [RES],
        "physical": _physical([RES], RES_COMP, RES_PROC, RES_STATE),
        "duration_seconds": 30 * DAY,
        "parameters": {"area_m2": 10000000, "inflow_m3s": 5.0,
            "release_fraction": 0.4, "reservoir_count": 1, "layout": "single"},
        "minimum_supported_counts": {"reservoir": 1},
        "exchanges": [],
        "mode": "reservoir",
        "scope": "MORL4Water native single reservoir storage and release",
    },
    "reservoir.cascade": {
        "world_types": [RES],
        "physical": _physical([RES], RES_COMP + " river_reach", RES_PROC, RES_STATE),
        "duration_seconds": 30 * DAY,
        "parameters": {"area_m2": 10000000, "inflow_m3s": 5.0,
            "release_fraction": 0.4, "reservoir_count": 2, "layout": "cascade"},
        "minimum_supported_counts": {"reservoir": 2},
        "exchanges": [],
        "mode": "reservoir",
        "scope": "MORL4Water native cascade reservoir and reach transit",
    },
    "ef5.comb": {
        "world_types": [HYD],
        "physical": _physical([HYD],
            "catchment grid_cell outlet_gauge",
            "rainfall_runoff soil_water_storage channel_routing distributed_hydrology",
            "soil_moisture_grid outlet_discharge"),
        "duration_seconds": 48 * 3600,
        "parameters": {"grid_rows": 5, "grid_cols": 7, "rain_peak_mm_h": 7.0,
            "soil_capacity_mm": 120.0, "layout": "comb"},
        "minimum_supported_counts": {"grid_cell": 35},
        "exchanges": [],
        "mode": "ef5",
        "scope": "EF5 CREST-KW native distributed synthetic grid; full water balance not assessed",
    },
    "ef5.convergent": {
        "world_types": [HYD],
        "physical": _physical([HYD],
            "catchment grid_cell outlet_gauge",
            "rainfall_runoff soil_water_storage channel_routing distributed_hydrology",
            "soil_moisture_grid outlet_discharge"),
        "duration_seconds": 48 * 3600,
        "parameters": {"grid_rows": 8, "grid_cols": 6, "rain_peak_mm_h": 7.0,
            "soil_capacity_mm": 120.0, "layout": "convergent"},
        "minimum_supported_counts": {"grid_cell": 48},
        "exchanges": [],
        "mode": "ef5",
        "scope": "EF5 CREST-KW native distributed synthetic grid; full water balance not assessed",
    },
    "bsm.trains2": {
        "world_types": [WW],
        "physical": _physical([WW],
            "reactor clarifier aeration treatment_train influent_splitter effluent_mixer",
            "biological_chemical_reaction oxygen_transfer solids_separation parallel_treatment constituent_mixing",
            "dissolved_oxygen effluent_ammonium effluent_flow train_effluent"),
        "duration_seconds": 21540,
        "parameters": {"train_count": 2, "aeration_kla_per_day": 145},
        "minimum_supported_counts": {"treatment_train": 2},
        "exchanges": [],
        "mode": "bsm",
        "scope": "BSM2OL parallel native treatment trains; fixed internal plant topology",
    },
    "bsm.trains3": {
        "world_types": [WW],
        "physical": _physical([WW],
            "reactor clarifier aeration treatment_train influent_splitter effluent_mixer",
            "biological_chemical_reaction oxygen_transfer solids_separation parallel_treatment constituent_mixing",
            "dissolved_oxygen effluent_ammonium effluent_flow train_effluent"),
        "duration_seconds": 21540,
        "parameters": {"train_count": 3, "aeration_kla_per_day": 145},
        "minimum_supported_counts": {"treatment_train": 3},
        "exchanges": [],
        "mode": "bsm",
        "scope": "BSM2OL parallel native treatment trains; fixed internal plant topology",
    },
    "dssat.fields2": {
        "world_types": [AGR],
        "physical": _physical([AGR],
            "soil_profile crop irrigation field irrigation_distributor",
            "soil_water_movement crop_growth irrigation_application field_water_allocation",
            "field_soil_water field_grain_dry_mass field_effective_irrigation irrigation_volume"),
        "duration_seconds": 84 * DAY,
        "parameters": {"field_count": 2, "field_area_ha": 2.0,
            "irrigation_mm_per_event": 25},
        "minimum_supported_counts": {"field": 2},
        "exchanges": [],
        "mode": "dssat",
        "scope": "DSSAT native independent fields; no lateral field water flow",
    },
    "dssat.fields3": {
        "world_types": [AGR],
        "physical": _physical([AGR],
            "soil_profile crop irrigation field irrigation_distributor",
            "soil_water_movement crop_growth irrigation_application field_water_allocation",
            "field_soil_water field_grain_dry_mass field_effective_irrigation irrigation_volume"),
        "duration_seconds": 84 * DAY,
        "parameters": {"field_count": 3, "field_area_ha": 2.0,
            "irrigation_mm_per_event": 25},
        "minimum_supported_counts": {"field": 3},
        "exchanges": [],
        "mode": "dssat",
        "scope": "DSSAT native independent fields; no lateral field water flow",
    },
    "coupling.gr4j_reservoir": {
        "world_types": [HYD, RES],
        "physical": _physical([HYD, RES],
            GR_COMP + " " + RES_COMP,
            GR_PROC + " " + RES_PROC,
            GR_STATE + " " + RES_STATE),
        "duration_seconds": 30 * DAY,
        "parameters": {"catchment_area_km2": 18.0,
            "production_capacity_mm": 350, "routing_capacity_mm": 90,
            "hydrograph_time_days": 2.0, "rainfall_mm_per_day": 22.0,
            "potential_et_mm_per_day": 2.0, "reservoir_count": 1,
            "reservoir_area_m2": 10000000, "reservoir_inflow_m3s": 5.0,
            "reservoir_release_fraction": 0.4},
        "minimum_supported_counts": {"reservoir": 1},
        "exchanges": [RUNOFF_EDGE],
        "mode": "gr4j_reservoir",
        "scope": "one-way daily GR4J runoff volume to native reservoir; no full upstream ledger",
    },
    "coupling.reservoir_irrigation": {
        "world_types": [RES, AGR],
        "physical": _physical([RES, AGR],
            RES_COMP + " field irrigation crop soil_profile irrigation_distributor",
            RES_PROC + " irrigation_application field_water_allocation crop_growth",
            RES_STATE + " field_effective_irrigation field_grain_dry_mass"),
        "duration_seconds": 84 * DAY,
        "parameters": {},
        "minimum_supported_counts": {"reservoir": 1, "field": 2},
        "exchanges": [IRRIGATION_EDGE],
        "mode": "reservoir_irrigation",
        "scope": "one-way native reservoir release to DSSAT field schedules; no crop feedback or canal hydraulics",
    },
}

def validate_request(request: dict, tool_id: str, parameters: dict) -> dict:
    require(isinstance(request, dict), "Build request must be an object")
    base_keys = {"scenario_ref", "scope", "execution_visibility", "physical_requirements",
                 "duration_seconds", "minimum_component_counts", "exchanges"}
    expected_keys = base_keys | ({"generation_spec"} if tool_id == "drainage.generated_rtc" else set())
    require(set(request) == expected_keys, "Unknown or missing build request fields")
    require(request["scope"] == "synthetic_engineering_fixture",
            "Only synthetic engineering fixtures are accepted by the public runner")
    require(request["execution_visibility"] == "public",
            "Public execution requires explicit public visibility consent")
    ref = request["scenario_ref"]
    require(isinstance(ref, dict) and set(ref) == {"scenario_id", "version"},
            "A sanitized versioned Scenario reference is required")
    require(isinstance(ref["scenario_id"], str) and
            re.fullmatch(r"PUBLIC-SYNTH-[A-Z0-9][A-Z0-9-]{0,47}", ref["scenario_id"]) is not None,
            "Only PUBLIC-SYNTH-* Scenario identifiers may be sent to the public runner")
    require(isinstance(ref["version"], str) and
            re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", ref["version"]) is not None,
            "Scenario version must be semantic version text")

    require(tool_id in TOOL_SPECS, "Unknown or unregistered public construction tool")
    spec = TOOL_SPECS[tool_id]
    if tool_id == "drainage.generated_rtc":
        from .generated_drainage import generate, validate_parameters
        params = validate_parameters(parameters)
        require(params == request["generation_spec"], "Generation parameters differ from request")
        generated = generate(params)["manifest"]
        require(type(request["duration_seconds"]) is int and request["duration_seconds"] == 7200,
                "Generated drainage horizon must be exactly two hours")
    else:
        require(parameters == spec["parameters"], "Parameters differ from the public allowlisted fixture")
        require(type(request["duration_seconds"]) is int and
                request["duration_seconds"] == spec["duration_seconds"],
                "Duration differs from the public allowlisted fixture")

    physical = request["physical_requirements"]
    require(isinstance(physical, dict) and set(physical) ==
            set(REQ_FIELDS) | {"compatible_world_type_ids"},
            "Unknown or missing physical requirement fields")
    for key, values in physical.items():
        require(isinstance(values, list) and all(isinstance(x, str) and x for x in values)
                and len(values) == len(set(values)), "Invalid physical requirement list: " + key)
    require(set(physical["compatible_world_type_ids"]) == set(spec["world_types"]),
            "World Type mismatch")
    if tool_id == "drainage.generated_rtc":
        if "storage" in physical["component_types"]:
            require(parameters["include_storage"], "Scenario requires storage but generator disabled it")
    for key in REQ_FIELDS:
        require(set(physical[key]) <= set(spec["physical"][key]),
                "Unsupported physical requirement: " + key)

    counts = request["minimum_component_counts"]
    require(isinstance(counts, dict), "Minimum component counts must be an object")
    for key, value in counts.items():
        require(key in physical["component_types"] and type(value) is int and value > 0,
                "Invalid minimum component count: " + key)
        maximum = (generated["component_counts"].get(key, 0) if tool_id == "drainage.generated_rtc"
                   else spec["minimum_supported_counts"].get(key, 0))
        require(value <= maximum, "Requested component count exceeds this fixture: " + key)
    require(request["exchanges"] == spec["exchanges"],
            "Exchange contract differs from the public allowlisted fixture")
    return spec

def validate_event(event: dict) -> dict:
    require(isinstance(event, dict), "Workflow event must be an object")
    inputs = event.get("inputs")
    require(isinstance(inputs, dict) and set(inputs) == {"request_id", "tool_id", "payload_json"},
            "Malformed workflow_dispatch inputs")
    raw = inputs["payload_json"]
    require(isinstance(raw, str) and 0 < len(raw.encode("utf-8")) <= 60000,
            "Dispatch JSON must be a nonempty string no larger than 60 KB")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid dispatch JSON") from exc
    require(isinstance(payload, dict) and set(payload) == {
        "schema_version", "request_id", "request", "request_sha256", "tool_id", "parameters"
    }, "Malformed dispatch payload")
    require(payload["schema_version"] == "1.0.0", "Unsupported dispatch schema version")
    require(isinstance(payload["request_id"], str) and
            re.fullmatch(r"[0-9a-f]{32}", payload["request_id"]) is not None,
            "Invalid request ID")
    require(inputs["request_id"] == payload["request_id"] and inputs["tool_id"] == payload["tool_id"],
            "Workflow input metadata differs from the signed payload fields")
    require(isinstance(payload["request_sha256"], str) and
            payload["request_sha256"] == digest(payload["request"]),
            "Build request digest mismatch")
    spec = validate_request(payload["request"], payload["tool_id"], payload["parameters"])
    return {"payload": payload, "spec": spec}

def _write_native_result(folder: Path, result: dict, spec: dict, tool_id: str) -> None:
    if tool_id == "drainage.fixed":
        from .swmm_tools import inspect_inp
        result.update({
            "engine_level": "external_native",
            "components": spec["physical"]["component_types"],
            "processes": spec["physical"]["process_types"],
            "states": spec["physical"]["state_variables"],
            "capabilities": list(CAPS),
            "data_roles": ["forcing"],
            "topology": inspect_inp(folder / "drainage.inp"),
            "scientific_acceptance": False,
        })
    require(result.get("scientific_acceptance") is False,
            "Native result must not claim scientific acceptance")
    require(result.get("engine_level") == "external_native",
            "Selected tool did not return native-engine evidence")
    for requested, actual in (
        ("component_types", "components"),
        ("process_types", "processes"),
        ("state_variables", "states"),
        ("required_capabilities", "capabilities"),
        ("data_roles", "data_roles"),
    ):
        require(set(spec["physical"][requested]) <= set(result.get(actual, [])),
                "Native result does not substantiate " + requested)
    require(result.get("trace") and result.get("diagnostics"),
            "Native result is missing trace or diagnostics")
    dump(folder / "physical_result.json", result)

def execute(event: dict, output: Path, morl_root: str | None = None,
            ef5_root: str | None = None) -> dict:
    validated = validate_event(event)
    payload, spec = validated["payload"], validated["spec"]
    tool_id, params = payload["tool_id"], payload["parameters"]
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    dump(output / "build_request.json", payload["request"])
    dump(output / "dispatch_payload.json", payload)
    dump(output / "tool_spec.json", {
        "tool_id": tool_id, "duration_seconds": spec["duration_seconds"],
        "parameters": params, "scope": spec["scope"],
    })
    native = output / "native"
    native_result = None
    try:
        mode = spec["mode"]
        if mode == "drainage":
            from .drainage import run
            native.mkdir()
            native_result = run(native)
            _write_native_result(native, native_result, spec, tool_id)
        elif mode == "generated_drainage":
            from .generated_drainage import run_native
            native_result = run_native(params, native)
            _write_native_result(native, native_result, spec, tool_id)
        elif mode == "river":
            from .river_native import river_world
            native.mkdir()
            native_result = river_world(params, native)
            _write_native_result(native, native_result, spec, tool_id)
        elif mode == "supply":
            from .supply import pumped_supply
            native.mkdir()
            native_result = pumped_supply(params, native)
            _write_native_result(native, native_result, spec, tool_id)
        elif mode == "reservoir":
            require(morl_root, "Pinned MORL4Water dependency was not installed")
            from .engines import reservoir
            native.mkdir()
            native_result = reservoir(params, native, morl_root)
            _write_native_result(native, native_result, spec, tool_id)
        elif mode == "ef5":
            require(ef5_root, "Pinned EF5 dependency was not installed")
            os.environ["WATERARENA_EF5_ROOT"] = ef5_root
            from .ef5_grid import ef5_world
            native.mkdir()
            native_result = ef5_world(params, native)
            _write_native_result(native, native_result, spec, tool_id)
        elif mode == "bsm":
            from .modular_native import treatment
            native.mkdir()
            native_result = treatment(params, native)
            _write_native_result(native, native_result, spec, tool_id)
        elif mode == "dssat":
            from .modular_native import farm
            native.mkdir()
            native_result = farm(params, native)
            _write_native_result(native, native_result, spec, tool_id)
        elif mode == "gr4j_reservoir":
            require(morl_root, "Pinned MORL4Water dependency was not installed")
            from .run import run
            native_result = run("coupling", native, morl_root)
            require(native_result.get("status") == "passed",
                    "GR4J-to-reservoir native coupling did not pass")
            boundary = read(native / "boundary_audit.json")
            require(boundary.get("steps") == 30,
                    "GR4J-to-reservoir exchange interval audit incomplete")
        elif mode == "reservoir_irrigation":
            require(morl_root, "Pinned MORL4Water dependency was not installed")
            from .irrigation_coupling import run
            run(native, morl_root)
            native_result = read(native / "summary.json")
            require(native_result.get("status") == "passed",
                    "Reservoir-to-irrigation native coupling did not pass")
        else:
            raise ValueError("No execution handler registered for " + tool_id)

        evidence = {
            "schema_version": "1.0.0",
            "record_type": "public_world_construction_evidence",
            "status": "native_fixture_passed",
            "request_id": payload["request_id"],
            "scenario_ref": payload["request"]["scenario_ref"],
            "tool_id": tool_id,
            "request_sha256": payload["request_sha256"],
            "public_repository": "Hu-py/WaterArena-Lab",
            "source_commit": os.environ.get("GITHUB_SHA", "local"),
            "workflow_run_id": os.environ.get("GITHUB_RUN_ID"),
            "workflow_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
            "native_scope": spec["scope"],
            "native_result_sha256": digest(native_result),
            "scientific_acceptance": False,
            "registry_publication": False,
            "original_scenario_reproduced": False,
        }
        dump(output / "construction_evidence.json", evidence)
        summary = {
            "status": evidence["status"],
            "request_id": evidence["request_id"],
            "tool_id": tool_id,
            "source_commit": evidence["source_commit"],
            "native_result_sha256": evidence["native_result_sha256"],
            "scientific_acceptance": False,
            "registry_publication": False,
        }
        dump(output / "summary.json", summary)
        return evidence
    except Exception as exc:
        dump(output / "construction_evidence.json", {
            "schema_version": "1.0.0",
            "record_type": "public_world_construction_evidence",
            "status": "failed",
            "request_id": payload["request_id"],
            "tool_id": tool_id,
            "request_sha256": payload["request_sha256"],
            "public_repository": "Hu-py/WaterArena-Lab",
            "source_commit": os.environ.get("GITHUB_SHA", "local"),
            "error": str(exc),
            "scientific_acceptance": False,
            "registry_publication": False,
        })
        raise

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate-event")
    validate.add_argument("--event", type=Path, required=True)
    validate.add_argument("--out", type=Path, required=True)
    run = sub.add_parser("execute-event")
    run.add_argument("--event", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--morl-root")
    run.add_argument("--ef5-root")
    args = parser.parse_args()
    event = read(args.event)
    if args.command == "validate-event":
        value = validate_event(event)
        dump(args.out, {
            "request_id": value["payload"]["request_id"],
            "tool_id": value["payload"]["tool_id"],
            "parameters": value["payload"]["parameters"],
            "request_sha256": value["payload"]["request_sha256"],
            "scope": value["spec"]["scope"],
        })
        print(json.dumps({"status": "accepted", "request_id": value["payload"]["request_id"],
                          "tool_id": value["payload"]["tool_id"]}, indent=2))
    else:
        evidence = execute(event, args.out, args.morl_root, args.ef5_root)
        print(json.dumps(evidence, indent=2, allow_nan=False))

if __name__ == "__main__":
    main()
