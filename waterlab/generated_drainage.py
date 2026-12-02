"""Bounded deterministic synthetic SWMM drainage graph generator and native RTC smoke.

This is a public engineering fixture grammar, not a real-city model generator.
Only enumerated topologies and bounded counts/parameters are accepted.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import random

from .common import require, dump
from .swmm_tools import inspect_inp, report_diagnostics

GENERATOR_ID = "GEN-SWMM-DRAINAGE-GRAPH"
GENERATOR_VERSION = "0.1.0"
TOPOLOGIES = ("fan_in", "serial_trunk", "balanced_merge")

def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def validate_parameters(p: dict) -> dict:
    require(isinstance(p, dict) and set(p) == {
        "generator_id", "generator_version", "seed", "branch_count",
        "topology_mode", "include_storage"
    }, "Unknown or missing drainage generation parameters")
    require(p["generator_id"] == GENERATOR_ID and p["generator_version"] == GENERATOR_VERSION,
            "Unsupported drainage generator revision")
    require(type(p["seed"]) is int and 0 <= p["seed"] <= 2147483647, "Seed out of range")
    require(type(p["branch_count"]) is int and 1 <= p["branch_count"] <= 4,
            "branch_count must be in [1,4]")
    require(p["topology_mode"] in TOPOLOGIES, "Unsupported topology grammar")
    require(type(p["include_storage"]) is bool, "include_storage must be boolean")
    return dict(p)

def _hydraulic_edges(branches, mode):
    if mode == "fan_in":
        return [(node, "JT") for node in branches], {node: 101.0 for node in branches}
    if mode == "serial_trunk":
        edges = []
        elevations = {}
        for i, node in enumerate(branches):
            elevations[node] = 102.0 - 0.4 * i
            target = branches[i + 1] if i + 1 < len(branches) else "JT"
            edges.append((node, target))
        return edges, elevations

    current = list(branches)
    elevations = {node: 102.0 for node in branches}
    edges = []
    merge_index = 1
    merge_level = 0
    while len(current) > 2:
        next_level = []
        for i in range(0, len(current), 2):
            pair = current[i:i + 2]
            if len(pair) == 1:
                next_level.append(pair[0])
                continue
            parent = f"M{merge_index}"
            merge_index += 1
            merge_level += 1
            elevations[parent] = 102.0 - 0.8 * merge_level
            edges.extend((child, parent) for child in pair)
            next_level.append(parent)
        current = next_level
    edges.extend((child, "JT") for child in current)
    return edges, elevations

def generate(parameters: dict) -> dict:
    p = validate_parameters(parameters)
    rng = random.Random(p["seed"])
    n = p["branch_count"]
    branches = [f"J{i + 1}" for i in range(n)]
    hydraulic_edges, elevations = _hydraulic_edges(branches, p["topology_mode"])
    elevations["JT"] = 99.5 if p["topology_mode"] != "serial_trunk" else 100.0
    storage = p["include_storage"]
    source = "ST1" if storage else "JT"

    lines = [
        "[TITLE]", "WaterArena generated drainage graph - synthetic engineering fixture", "",
        "[OPTIONS]", "FLOW_UNITS CMS", "INFILTRATION HORTON", "FLOW_ROUTING DYNWAVE",
        "START_DATE 01/01/2020", "START_TIME 00:00:00",
        "REPORT_START_DATE 01/01/2020", "REPORT_START_TIME 00:00:00",
        "END_DATE 01/01/2020", "END_TIME 02:00:00",
        "REPORT_STEP 00:05:00", "WET_STEP 00:00:30", "DRY_STEP 01:00:00",
        "ROUTING_STEP 00:00:30", "ALLOW_PONDING NO", "INERTIAL_DAMPING PARTIAL",
        "VARIABLE_STEP 0.75", "",
        "[EVAPORATION]", "CONSTANT 0.0", "",
        "[RAINGAGES]", "RG1 INTENSITY 00:05 1.0 TIMESERIES TS1", "",
        "[TIMESERIES]",
        "TS1 01/01/2020 00:00 0.0",
        "TS1 01/01/2020 00:15 10.0",
        "TS1 01/01/2020 00:30 25.0",
        "TS1 01/01/2020 00:45 15.0",
        "TS1 01/01/2020 01:00 0.0",
        "TS1 01/01/2020 02:00 0.0", "",
        "[SUBCATCHMENTS]"
    ]
    for i, node in enumerate(branches):
        area = round(rng.uniform(1.0, 3.0), 3)
        imperv = round(rng.uniform(35.0, 75.0), 2)
        width = round(rng.uniform(50.0, 150.0), 2)
        slope = round(rng.uniform(0.5, 2.0), 3)
        lines.append(f"SC{i + 1} RG1 {node} {area} {imperv} {width} {slope} 0")
    lines += ["", "[SUBAREAS]"]
    lines += [f"SC{i + 1} 0.015 0.20 2.0 1.0 25 OUTLET 100" for i in range(n)]
    lines += ["", "[INFILTRATION]"]
    lines += [f"SC{i + 1} 3.0 0.5 4.0 7.0 0" for i in range(n)]
    lines += ["", "[JUNCTIONS]"]
    for node in branches:
        lines.append(f"{node} {elevations[node]:.3f} 2.0 0.0 0.0 0.0")
    for node in sorted(k for k in elevations if k.startswith("M")):
        lines.append(f"{node} {elevations[node]:.3f} 2.0 0.0 0.0 0.0")
    lines.append(f"JT {elevations['JT']:.3f} 3.0 0.0 0.0 0.0")
    lines += ["", "[OUTFALLS]", "OF1 97.5 FREE NO", ""]
    if storage:
        lines += ["[STORAGE]", "ST1 98.5 2.0 0.0 TABULAR CURVE1 0 0 0", "",
                  "[CURVES]", "CURVE1 STORAGE 0.0 100.0", "CURVE1 1.0 150.0",
                  "CURVE1 2.0 200.0", ""]
    lines += ["[CONDUITS]"]
    for i, (up, down) in enumerate(hydraulic_edges, start=1):
        lines.append(f"C{i} {up} {down} 100.0 0.013 0 0 0")
    if storage:
        lines.append("CT JT ST1 120.0 0.013 0 0 0")
    lines += ["", "[ORIFICES]", f"V1 {source} OF1 BOTTOM 0.30 0.65 NO 0", "",
              "[XSECTIONS]"]
    for i in range(1, len(hydraulic_edges) + 1):
        lines.append(f"C{i} CIRCULAR 0.60 0 0 0 1")
    if storage:
        lines.append("CT CIRCULAR 0.80 0 0 0 1")
    lines.append("V1 CIRCULAR 0.30 0 0 0 1")
    lines += ["", "[COORDINATES]"]
    for i, node in enumerate(branches):
        lines.append(f"{node} {i * 100.0:.1f} 100.0")
    for i, node in enumerate(sorted(k for k in elevations if k.startswith("M"))):
        lines.append(f"{node} {i * 100.0 + 50.0:.1f} 75.0")
    lines.append(f"JT {n * 100.0:.1f} 50.0")
    if storage:
        lines.append(f"ST1 {n * 100.0 + 100.0:.1f} 50.0")
    lines.append(f"OF1 {n * 100.0 + 200.0:.1f} 50.0")
    lines += ["", "[REPORT]", "INPUT YES", "SUBCATCHMENTS ALL", "NODES ALL", "LINKS ALL", ""]
    inp = "\n".join(lines)
    topology = {
        "mode": p["topology_mode"],
        "branch_nodes": branches,
        "merge_nodes": sorted(k for k in elevations if k.startswith("M")),
        "trunk_node": "JT",
        "storage_node": "ST1" if storage else None,
        "outfall": "OF1",
        "actuators": ["V1"],
        "hydraulic_edges": [{"from": a, "to": b, "native_id": f"C{i + 1}", "type": "conduit"}
                            for i, (a, b) in enumerate(hydraulic_edges)]
                            + ([{"from": "JT", "to": "ST1", "native_id": "CT", "type": "conduit"}] if storage else [])
                            + [{"from": source, "to": "OF1", "native_id": "V1", "type": "orifice"}],
    }
    manifest = {
        "schema_version": "1.0.0", "record_type": "generated_swmm_world_manifest",
        "generator": {"id": GENERATOR_ID, "version": GENERATOR_VERSION},
        "parameters": p, "origin": "synthetic",
        "scientific_status": "not_calibrated_not_real_city",
        "topology": topology,
        "component_counts": {"rain_gage": 1, "subcatchment": n,
            "junction": len(elevations), "conduit": len(hydraulic_edges) + int(storage),
            "storage": int(storage), "outfall": 1, "orifice": 1},
        "inp_sha256": sha(inp),
    }
    validate_generated(manifest, inp)
    return {"manifest": manifest, "inp_text": inp}

def validate_generated(manifest: dict, inp: str) -> dict:
    topo = manifest["topology"]
    counts = manifest["component_counts"]
    require(sha(inp) == manifest["inp_sha256"], "INP digest mismatch")
    require(len(topo["branch_nodes"]) == manifest["parameters"]["branch_count"],
            "Branch count mismatch")
    require(len(set(topo["branch_nodes"] + topo["merge_nodes"] + ["JT", "OF1"]
                    + (["ST1"] if topo["storage_node"] else []))) ==
            len(topo["branch_nodes"] + topo["merge_nodes"] + ["JT", "OF1"]
                + (["ST1"] if topo["storage_node"] else [])), "Duplicate hydraulic node ID")
    known = set(topo["branch_nodes"] + topo["merge_nodes"] + ["JT", "OF1"]
                + (["ST1"] if topo["storage_node"] else []))
    edges = topo["hydraulic_edges"]
    require(all(e["from"] in known and e["to"] in known for e in edges),
            "Unresolved hydraulic endpoint")
    outgoing = {}
    for edge in edges:
        outgoing.setdefault(edge["from"], []).append(edge["to"])
    for branch in topo["branch_nodes"]:
        stack, seen = [branch], set()
        while stack:
            node = stack.pop()
            if node == "OF1":
                continue
            if node in seen:
                continue
            seen.add(node)
            stack.extend(outgoing.get(node, []))
        require("OF1" in {node for node in seen} | {child for parent in seen for child in outgoing.get(parent, [])},
                "Branch has no path to outfall")
    links = [e["native_id"] for e in edges]
    require(len(links) == len(set(links)), "Duplicate native link ID")
    require(topo["actuators"] == ["V1"], "Expected exactly one exposed native orifice")
    require(counts["orifice"] == 1 and counts["outfall"] == 1, "Actuator/outfall inventory mismatch")
    require("[CONTROLS]" not in inp.upper(), "Unreviewed native controls section is not allowed")
    return {"status": "structure_passed", "node_count": len(known), "link_count": len(edges)}

def run_native(parameters: dict, output: Path) -> dict:
    p = validate_parameters(parameters)
    generated = generate(p)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    inp_path = output / "generated_drainage.inp"
    rpt_path = output / "generated_drainage.rpt"
    out_path = output / "generated_drainage.out"
    inp_path.write_text(generated["inp_text"], encoding="utf-8")
    require(sha(inp_path.read_text(encoding="utf-8")) == generated["manifest"]["inp_sha256"],
            "Written native INP hash mismatch")
    inventory = inspect_inp(inp_path)
    topo = generated["manifest"]["topology"]
    require(set(inventory["nodes"]) == set(topo["branch_nodes"] + topo["merge_nodes"] + ["JT", "OF1"]
            + (["ST1"] if topo["storage_node"] else [])), "Native parser node inventory mismatch")
    require({x[0] for x in inventory["links"]} == set(
            [e["native_id"] for e in topo["hydraulic_edges"]]), "Native parser link inventory mismatch")

    from pyswmm import Links, Nodes, Simulation
    trace = []
    requested_settings = []
    max_depth = 0.0
    max_flow = 0.0
    action_error = 0.0
    with Simulation(str(inp_path), str(rpt_path), str(out_path)) as sim:
        nodes, links = Nodes(sim), Links(sim)
        require("JT" in {x.nodeid for x in nodes}, "Trunk observation node missing")
        require("V1" in {x.linkid for x in links}, "Native orifice actuator missing")
        actuator = links["V1"]
        sim.step_advance(30)
        sim.start()
        iterator = iter(sim)
        start = sim.start_time
        previous = sim.current_time
        for _ in range(240):
            depth_before = float(nodes["JT"].depth)
            require(math.isfinite(depth_before) and depth_before >= 0, "Invalid native trunk depth")
            setting = 0.35 if depth_before > 0.25 else 0.85
            actuator.target_setting = setting
            try:
                next(iterator)
            except StopIteration:
                break
            now = sim.current_time
            dt = (now - previous).total_seconds()
            require(dt == 30, "Unexpected SWMM native timestep")
            actual = float(actuator.current_setting)
            flow = float(actuator.flow)
            depth = float(nodes["JT"].depth)
            require(all(math.isfinite(v) for v in (actual, flow, depth)), "Nonfinite native state/action")
            require(abs(actual - setting) <= 1e-9 and 0 <= actual <= 1,
                    "Native orifice target_setting was not applied exactly")
            requested_settings.append(setting)
            action_error = max(action_error, abs(actual - setting))
            max_depth = max(max_depth, depth)
            max_flow = max(max_flow, flow)
            trace.append({"elapsed_seconds": (now - start).total_seconds(),
                          "trunk_depth_m": depth, "orifice_flow_m3s": flow,
                          "requested_setting": setting, "actual_setting": actual})
            previous = now
    diagnostics = report_diagnostics(rpt_path.read_text(encoding="utf-8", errors="replace"))
    require(len(trace) >= 230 and trace[-1]["elapsed_seconds"] >= 7170,
            "Native SWMM run did not cover the full two-hour horizon")
    require(max_flow > 0 and max_depth > 0, "No hydraulic response observed")
    for key in ("runoff_continuity_error_pct", "routing_continuity_error_pct"):
        require(diagnostics[key] is not None and abs(diagnostics[key]) <= 5,
                "SWMM continuity diagnostic failed: " + key)
    require(not diagnostics["error_lines"], "SWMM native solver reported an error")
    result = {
        "engine": "EPA SWMM / PySWMM", "engine_level": "external_native",
        "components": ["rain_gage", "subcatchment", "junction", "conduit", "outfall", "orifice"]
                     + (["storage"] if p["include_storage"] else []),
        "processes": ["rainfall_runoff", "infiltration", "hydraulic_routing"],
        "states": ["junction_depth", "orifice_flow"],
        "capabilities": ["run_forward_model", "read_state", "control_component"],
        "data_roles": ["forcing"], "trace": trace,
        "diagnostics": {**diagnostics, "native_steps": len(trace),
            "max_trunk_depth_m": max_depth, "max_orifice_flow_m3s": max_flow,
            "action_application_max_abs_error": action_error,
            "unique_settings_applied": sorted(set(requested_settings))},
        "topology": generated["manifest"]["topology"],
        "generation_manifest": generated["manifest"],
        "scientific_acceptance": False,
    }
    dump(output / "physical_result.json", result)
    return result
