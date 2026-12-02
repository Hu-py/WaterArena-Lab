import argparse
import json
from pathlib import Path
import uuid

from waterlab.common import digest, read
from waterlab.dispatch import execute

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--request", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    request = read(args.request)
    tool_id = "drainage.generated_rtc"
    request_id = "e2e98210000000000000000000000000"
    payload = {"schema_version":"1.0.0","request_id":request_id,
               "request":request,"request_sha256":digest(request),
               "tool_id":tool_id,"parameters":request["generation_spec"]}
    event = {"inputs":{"request_id":request_id,"tool_id":tool_id,
                       "payload_json":json.dumps(payload,separators=(",",":"))}}
    evidence = execute(event,args.out)
    result = read(args.out/"native"/"physical_result.json")
    assert evidence["status"] == "native_fixture_passed"
    assert evidence["tool_id"] == tool_id
    assert evidence["request_sha256"] == digest(request)
    assert digest(result) == evidence["native_result_sha256"]
    manifest = result["generation_manifest"]
    assert manifest["parameters"] == request["generation_spec"]
    assert manifest["component_counts"] == {"rain_gage":1,"subcatchment":4,
        "junction":7,"conduit":7,"storage":1,"outfall":1,"orifice":1}
    assert result["diagnostics"]["native_steps"] >= 230
    assert result["diagnostics"]["action_application_max_abs_error"] == 0
    assert "control_component" in result["capabilities"]
    summary = {"status":"passed","dispatch_path":"waterlab.dispatch.execute-event",
               "tool_id":tool_id,"request_id":request_id,
               "native_steps":result["diagnostics"]["native_steps"],
               "max_trunk_depth_m":result["diagnostics"]["max_trunk_depth_m"],
               "max_orifice_flow_m3s":result["diagnostics"]["max_orifice_flow_m3s"],
               "action_error":result["diagnostics"]["action_application_max_abs_error"],
               "runoff_continuity_error_pct":result["diagnostics"]["runoff_continuity_error_pct"],
               "routing_continuity_error_pct":result["diagnostics"]["routing_continuity_error_pct"],
               "inp_sha256":manifest["inp_sha256"],
               "native_result_sha256":evidence["native_result_sha256"],
               "scientific_acceptance":False}
    (args.out/"dispatch_e2e_acceptance.json").write_text(json.dumps(summary,indent=2)+"\n")
    print("GENERATED_DISPATCH_E2E=" + json.dumps(summary,allow_nan=False))

if __name__=="__main__":
    main()
