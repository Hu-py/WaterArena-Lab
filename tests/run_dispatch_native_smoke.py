"""Exercise the public dispatcher itself using only public synthetic fixtures."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys
import uuid

from waterlab.common import digest, dump, read, require
from waterlab.dispatch import TOOL_SPECS

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tool", choices=sorted(TOOL_SPECS), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--morl-root", default="/tmp/morl")
    parser.add_argument("--ef5-root", default="/tmp/EF5")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    spec = TOOL_SPECS[args.tool]
    request = {
        "scenario_ref": {"scenario_id": "PUBLIC-SYNTH-NATIVE-REGRESSION", "version": "0.2.0"},
        "scope": "synthetic_engineering_fixture",
        "execution_visibility": "public",
        "physical_requirements": copy.deepcopy(spec["physical"]),
        "duration_seconds": spec["duration_seconds"],
        "minimum_component_counts": copy.deepcopy(spec["minimum_supported_counts"]),
        "exchanges": copy.deepcopy(spec["exchanges"]),
    }
    payload = {
        "schema_version": "1.0.0", "request_id": uuid.uuid4().hex,
        "request": request, "request_sha256": digest(request),
        "tool_id": args.tool, "parameters": copy.deepcopy(spec["parameters"]),
    }
    event = {"inputs": {"request_id": payload["request_id"], "tool_id": args.tool,
                       "payload_json": json.dumps(payload, separators=(",", ":"))}}
    event_path = out / "synthetic_event.json"
    dump(event_path, event)
    cmd = [sys.executable, "-m", "waterlab.dispatch"]
    subprocess.run(cmd + ["validate-event", "--event", str(event_path),
                          "--out", str(out / "validated.json")], check=True)
    build = out / "build"
    subprocess.run(cmd + ["execute-event", "--event", str(event_path),
                          "--out", str(build), "--morl-root", args.morl_root,
                          "--ef5-root", args.ef5_root], check=True)
    evidence = read(build / "construction_evidence.json")
    require(evidence["status"] == "native_fixture_passed", "Native dispatcher did not pass")
    for key in ("request_id", "tool_id", "request_sha256"):
        require(evidence[key] == payload[key], "Evidence binding mismatch: " + key)
    for key in ("scientific_acceptance", "registry_publication", "original_scenario_reproduced"):
        require(evidence[key] is False, "Unexpected promotion: " + key)
    result_path = build / "native" / ("summary.json" if args.tool.startswith("coupling.")
                                       else "physical_result.json")
    result = read(result_path)
    require(digest(result) == evidence["native_result_sha256"], "Native result digest mismatch")
    diagnostics = result.get("diagnostics", {})
    if args.tool == "drainage.fixed":
        require(len(result["trace"]) >= 230, "Incomplete SWMM trace")
        require(all(abs(diagnostics[k]) <= 5 for k in
                    ("runoff_continuity_error_pct", "routing_continuity_error_pct")),
                "Continuity failure")
    elif args.tool == "coupling.reservoir_irrigation":
        cases = result["cases"]
        require(len(cases) == 2 and all(c["native_reservoir_days"] == 84
                    and c["native_fields"] == 2 and c["max_total_boundary_error_m3"] <= 1e-6
                    and c["tamper_rejected"] is True for c in cases), "Irrigation evidence mismatch")
        require(cases[0]["unmet_scheduled_demand_m3"] > 0
                and cases[1]["unmet_scheduled_demand_m3"] == 0, "No supply-response contrast")
        diagnostics = {"cases": cases}
    summary = {"status": "passed", "test_type": "native_dispatch_cli_with_public_fixture",
               "tool_id": args.tool, "request_id": evidence["request_id"],
               "source_commit": evidence["source_commit"], "result_sha256": digest(result),
               "diagnostics": diagnostics, "scientific_acceptance": False,
               "network_dispatch_tested": False}
    dump(out / "acceptance.json", summary)
    print("DISPATCH_ACCEPTANCE=" + json.dumps(summary, allow_nan=False))

if __name__ == "__main__":
    main()
