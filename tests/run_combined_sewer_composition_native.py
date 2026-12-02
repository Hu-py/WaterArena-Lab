"""Public synthetic native smoke; no Graz values or private inputs."""
import argparse
from pathlib import Path
import math
from pyswmm import Simulation,Links,Nodes
from test_combined_sewer_composition import fixture
from waterlab.combined_sewer_composition import compile_candidate
from waterlab.world_validity import require,write,file_sha
from waterlab.swmm_tools import report_diagnostics

def main():
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    folder=a.out.resolve();folder.mkdir(parents=True,exist_ok=False)
    base,plan=fixture(folder);inp=folder/"combined.inp";r=compile_candidate(base,plan,inp)
    write(folder/"plan.json",plan);write(folder/"composition.json",r)
    b=r["bindings"][0];report=folder/"native.rpt"
    values=[]
    with Simulation(str(inp),str(report),str(folder/"native.out")) as sim:
        links=Links(sim);nodes=Nodes(sim);sim.step_advance(30)
        start=sim.start_time
        for _ in sim:
            t=(sim.current_time-start).total_seconds()
            v={"elapsed_s":t,"treatment_m3s":links[b["treatment_terminal"]].flow,
               "cso_m3s":links[b["receiving_terminal"]].flow,"chamber_depth_m":nodes[b["chamber"]].depth}
            require(all(math.isfinite(x) for x in v.values()),"Nonfinite native response")
            values.append(v)
        sim.report()
    require(values and file_sha(inp)==r["candidate_sha256"],"Missing response or changed INP")
    dry=[x for x in values if 0<x["elapsed_s"]<1800];wet=[x for x in values if x["elapsed_s"]>=1800]
    d=report_diagnostics(report.read_text(errors="replace"))
    runoff=d["runoff_continuity_error_pct"];routing=d["routing_continuity_error_pct"]
    result={"record_type":"w8_combined_sewer_native_mechanism","scope":"synthetic fixture only",
            "input_sha256":file_sha(inp),"sample_count":len(values),"dry_sample_count":len(dry),"wet_sample_count":len(wet),
            "dry_peak_treatment_m3s":max(x["treatment_m3s"] for x in dry),
            "dry_peak_cso_m3s":max(x["cso_m3s"] for x in dry),"wet_peak_cso_m3s":max(x["cso_m3s"] for x in wet),
            "runoff_continuity_error_pct":runoff,"routing_continuity_error_pct":routing,
            "native_error_count":len(d["error_lines"]),"scientific_acceptance":False,"world_admission":"blocked"}
    ok=(result["dry_peak_treatment_m3s"]>1e-5 and result["dry_peak_cso_m3s"]<1e-5 and
        result["wet_peak_cso_m3s"]>1e-4 and runoff is not None and routing is not None and
        abs(runoff)<=5 and abs(routing)<=5 and not d["error_lines"])
    result["status"]="passed_engineering_mechanism" if ok else "failed_engineering_mechanism"
    write(folder/"native_receipt.json",result)
    write(folder/"response.json",values)
    require(ok,"Native dry/wet mechanism or mass balance check failed")
if __name__=="__main__":main()
