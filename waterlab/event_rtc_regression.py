"""Independent synthetic rainfall/RTC engineering regression for generated SWMM.

No private scenario, task-generation logic, or dispatch credentials are used.
The existing topology generator is unchanged; forcing is materialized separately.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

from .common import dump, require
from .generated_drainage import generate
from .swmm_tools import report_diagnostics

# 24 five-minute mean rainfall intensities, mm/h. Synthetic, not calibrated.
EVENTS = {
    "single_pulse": [0, 0, 2, 8, 18, 30, 42, 35, 22, 10, 4, 1] + [0] * 12,
    "double_pulse": [0, 3, 12, 25, 40, 22, 8, 2, 0, 0, 1, 5,
                     18, 38, 28, 14, 6, 2, 0, 0, 0, 0, 0, 0],
}
POLICIES = ("fixed_open", "depth_threshold")

def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()

def materialize(parameters, event_id):
    require(event_id in EVENTS, "Unknown synthetic event")
    base = generate(parameters)
    values = EVENTS[event_id]
    require(len(values) == 24 and all(math.isfinite(x) and 0 <= x <= 100 for x in values),
            "Rainfall series is not valid")
    rows = [f"TS1 01/01/2020 {i // 12:02d}:{(i % 12) * 5:02d} {x:.3f}"
            for i, x in enumerate(values)]
    rows.append("TS1 01/01/2020 02:00 0.000")
    text = base["inp_text"]
    start = text.index("[TIMESERIES]")
    end = text.index("[SUBCATCHMENTS]", start)
    text = text[:start] + "[TIMESERIES]\n" + "\n".join(rows) + "\n\n" + text[end:]
    event = {"event_id": event_id, "origin": "synthetic_engineering_fixture",
             "rainfall_unit": "mm/h", "interval_seconds": 300,
             "duration_seconds": 7200, "rainfall": values,
             "total_rainfall_mm": sum(values) / 12}
    return text, {"generator_manifest": base["manifest"], "event": event,
                  "bound_inp_sha256": hash_bytes(text.encode("utf-8")),
                  "scientific_acceptance": False}

def run_episode(inp_text, folder, policy=None, actions=None):
    require((policy in POLICIES) != (actions is not None), "Specify policy or replay actions")
    folder.mkdir(parents=True, exist_ok=False)
    inp, rpt, out = (folder / ("episode." + ext) for ext in ("inp", "rpt", "out"))
    inp.write_text(inp_text, encoding="utf-8")
    from pyswmm import Simulation, Nodes, Links
    trace = []
    with Simulation(str(inp), str(rpt), str(out)) as sim:
        nodes, links = Nodes(sim), Links(sim)
        actuator = links["V1"]
        sim.step_advance(30)
        sim.start()
        iterator = iter(sim)
        start = sim.start_time
        previous = sim.current_time
        for i in range(240):
            before = float(nodes["JT"].depth)
            require(math.isfinite(before) and before >= 0, "Invalid observation")
            if actions is not None:
                if i == len(actions):
                    # The native iterator terminates on the final boundary.
                    try:
                        next(iterator)
                    except StopIteration:
                        break
                    raise ValueError("Replay action sequence too short")
                setting = actions[i]
            else:
                setting = 1.0 if policy == "fixed_open" else (1.0 if before > 0.25 else 0.45)
            require(type(setting) in (int, float) and math.isfinite(setting) and 0 <= setting <= 1,
                    "Invalid action")
            actuator.target_setting = setting
            try:
                next(iterator)
            except StopIteration:
                break
            now = sim.current_time
            require((now - previous).total_seconds() == 30, "Unexpected native step")
            after, flow, actual = float(nodes["JT"].depth), float(actuator.flow), float(actuator.current_setting)
            require(all(math.isfinite(x) for x in (after, flow, actual)) and after >= 0,
                    "Nonfinite or negative native state")
            require(abs(actual - setting) <= 1e-9, "Action application error")
            trace.append({"elapsed_seconds": (now - start).total_seconds(),
                          "depth_before_m": before, "depth_m": after,
                          "flow_m3s": flow, "requested_setting": setting, "actual_setting": actual})
            previous = now
    diagnostics = report_diagnostics(rpt.read_text(encoding="utf-8", errors="replace"))
    require(len(trace) == 239 and trace[-1]["elapsed_seconds"] == 7170,
            "Unexpected recorded native horizon (final SWMM boundary is not a yielded step)")
    if actions is not None:
        require(len(trace) == len(actions), "Replay action count mismatch")
    require(not diagnostics["error_lines"], "SWMM solver error")
    for key in ("runoff_continuity_error_pct", "routing_continuity_error_pct"):
        require(diagnostics[key] is not None and abs(diagnostics[key]) <= 5,
                "SWMM continuity diagnostic failed: " + key)
    require(max(row["depth_m"] for row in trace) > 0, "No hydraulic response")
    result = {"trace": trace, "diagnostics": diagnostics,
              "inp_sha256": hash_bytes(inp.read_bytes()), "scientific_acceptance": False}
    dump(folder / "trace.json", result)
    return result

def independent_evaluation(original, replay):
    """Recompute metrics from saved traces; do not trust policy-side summaries."""
    require(original["inp_sha256"] == replay["inp_sha256"], "Input mismatch")
    a, b = original["trace"], replay["trace"]
    require(len(a) == len(b) == 239, "Trace length mismatch")
    for i, (x, y) in enumerate(zip(a, b), 1):
        require(x["elapsed_seconds"] == y["elapsed_seconds"] == i * 30, "Time mismatch")
        for key in ("depth_before_m", "depth_m", "flow_m3s", "requested_setting", "actual_setting"):
            require(math.isfinite(x[key]) and math.isfinite(y[key]) and
                    abs(x[key] - y[key]) <= 1e-7, "Replay parity failed: " + key)
        require(0 <= x["requested_setting"] <= 1 and
                abs(x["requested_setting"] - x["actual_setting"]) <= 1e-9, "Action bounds")
    for key in ("runoff_continuity_error_pct", "routing_continuity_error_pct"):
        require(abs(original["diagnostics"][key] - replay["diagnostics"][key]) <= 1e-7,
                "Native diagnostic replay mismatch")
    return {"status": "engineering_checks_passed", "recorded_steps": len(a),
            "recorded_seconds": a[-1]["elapsed_seconds"],
            "peak_trunk_depth_m": max(x["depth_m"] for x in a),
            "mean_trunk_depth_m": sum(x["depth_m"] for x in a) / len(a),
            "max_action_error": max(abs(x["actual_setting"] - x["requested_setting"]) for x in a),
            "replay_parity": True, "scientific_acceptance": False}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--replay-input", type=Path)
    parser.add_argument("--replay-trace", type=Path)
    args = parser.parse_args()
    if args.replay_input:
        require(args.replay_trace is not None, "Replay trace required")
        data = json.loads(args.replay_trace.read_text())
        run_episode(args.replay_input.read_text(), args.out,
                    actions=[x["requested_setting"] for x in data["trace"]])
        return
    args.out.mkdir(parents=True, exist_ok=False)
    cases = [
        ("fan_in", 3, False, 8103, "single_pulse"),
        ("balanced_merge", 2, True, 8107, "double_pulse"),
    ]
    summaries = []
    for topology, n, storage, seed, event_id in cases:
        params = {"generator_id": "GEN-SWMM-DRAINAGE-GRAPH", "generator_version": "0.1.0",
                  "seed": seed, "branch_count": n, "topology_mode": topology,
                  "include_storage": storage}
        text, manifest = materialize(params, event_id)
        folder = args.out / f"{topology}-{event_id}"
        folder.mkdir()
        dump(folder / "manifest.json", manifest)
        for policy in POLICIES:
            original_dir, replay_dir = folder / policy, folder / (policy + "-replay")
            original = run_episode(text, original_dir, policy=policy)
            require(original["inp_sha256"] == manifest["bound_inp_sha256"], "Binding digest mismatch")
            subprocess.run([sys.executable, "-m", "waterlab.event_rtc_regression",
                            "--out", str(replay_dir), "--replay-input", str(original_dir / "episode.inp"),
                            "--replay-trace", str(original_dir / "trace.json")], check=True)
            replay = json.loads((replay_dir / "trace.json").read_text())
            report = independent_evaluation(original, replay)
            dump(folder / (policy + "-evaluation.json"), report)
            summaries.append({"topology": topology, "event": event_id, "policy": policy, **report})
    dump(args.out / "summary.json", {"episodes": summaries, "scientific_acceptance": False,
         "scope": "independent public synthetic engineering regression; not a private Scenario execution"})

if __name__ == "__main__":
    main()
