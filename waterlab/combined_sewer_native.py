"""Independent native test of combined-sewer mechanism and CSO metric."""
import argparse
import subprocess
import sys
from pathlib import Path
from .common import dump,read,require
from .combined_sewer import fixture,build_combined_graph,compile_inp,event_fixture,score_cso
from .modular_drainage_native import execute,evaluate

def main():
    p=argparse.ArgumentParser();p.add_argument("--districts",type=int,choices=(3,4),required=True)
    p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    spec=fixture(1801+a.districts,a.districts)
    graph=build_combined_graph(spec,{f"J{i}_1":0.012+0.002*i for i in range(1,a.districts+1)},0.3)
    event=event_fixture(graph,1.0 if a.districts==3 else 1.4)
    result=compile_inp(graph,event)
    a.out.mkdir(parents=True,exist_ok=False)
    for k in ("manifest","graph","event"):dump(a.out/(k+".json"),result[k])
    (a.out/"world.inp").write_text(result["inp_text"],encoding="utf-8")
    rows=[]
    for policy in ("fixed_open","threshold","independent_probe"):
        folder=a.out/policy
        try:
            original=execute(a.out,folder,policy=policy)
            target=a.out/(policy+"-replay")
            subprocess.run([sys.executable,"-m","waterlab.modular_drainage_native","--out",str(target),
                "--replay-source",str(a.out),"--replay-trace",str(folder/"trace.json")],check=True,timeout=180)
            replay=read(target/"trace.json")
            parity=evaluate(original,replay,graph)
            scores=score_cso(original,graph)
            replay_scores=score_cso(replay,graph)
            require(all(abs(scores[k]-replay_scores[k])<=1e-6 for k in ("sampled_cso_volume_m3","sampled_treatment_transfer_m3")),
                    "Independent CSO metric recomputation mismatch")
            # No rainfall until 30 minutes: verify actual native positive
            # depth during the dry-weather-only interval, not just DWF syntax.
            dry=[r for r in original["trace"] if r["elapsed_seconds"]<=1740]
            require(any(r["after"][k]>1e-6 for r in dry for k in graph["dry_weather_inflows_m3s"]),
                    "No dry-weather-only hydraulic response")
            row={"policy":policy,**parity,**scores,"dry_weather_response":True}
            dump(folder/"evaluation.json",row);rows.append(row)
        except Exception as exc:
            rows.append({"policy":policy,"status":"failed","reason":str(exc)})
    ok=all(x["status"]=="passed" for x in rows)
    observed=any(x.get("sampled_cso_volume_m3",0)>0 for x in rows)
    dump(a.out/"summary.json",{"status":"passed" if ok and observed else "failed",
        "districts":a.districts,"results":rows,"positive_receiving_water_cso_observed":observed,
        "scientific_acceptance":False,"scope":"synthetic mechanism transfer pilot; not real-paper reproduction"})
    require(ok and observed,"Native or replay gate failed, or no positive CSO response")
if __name__=="__main__":main()
