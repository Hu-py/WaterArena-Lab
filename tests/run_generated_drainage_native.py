import argparse
import json
from pathlib import Path

from waterlab.generated_drainage import run_native

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--topology", required=True)
    p.add_argument("--branches", type=int, required=True)
    p.add_argument("--storage", choices=["yes", "no"], required=True)
    p.add_argument("--seed", type=int, default=4201)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    params = {"generator_id": "GEN-SWMM-DRAINAGE-GRAPH",
              "generator_version": "0.1.0", "seed": a.seed,
              "branch_count": a.branches, "topology_mode": a.topology,
              "include_storage": a.storage == "yes"}
    result = run_native(params, a.out)
    summary = {"status": "passed", "topology": a.topology, "branch_count": a.branches,
               "include_storage": a.storage == "yes",
               "native_steps": result["diagnostics"]["native_steps"],
               "max_trunk_depth_m": result["diagnostics"]["max_trunk_depth_m"],
               "max_orifice_flow_m3s": result["diagnostics"]["max_orifice_flow_m3s"],
               "action_error": result["diagnostics"]["action_application_max_abs_error"],
               "runoff_continuity_error_pct": result["diagnostics"]["runoff_continuity_error_pct"],
               "routing_continuity_error_pct": result["diagnostics"]["routing_continuity_error_pct"],
               "inp_sha256": result["generation_manifest"]["inp_sha256"],
               "scientific_acceptance": False}
    (a.out / "native_acceptance.json").write_text(json.dumps(summary, indent=2)+"\n")
    print("GENERATED_DRAINAGE_ACCEPTANCE=" + json.dumps(summary, allow_nan=False))

if __name__ == "__main__":
    main()
