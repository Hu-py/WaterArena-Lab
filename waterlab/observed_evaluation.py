"""W8.11 explicit observed-response evaluation. No guessing sensor mapping.

Evaluation contracts and metrics must be frozen before inspecting the held-out
responses; exact timestamps only, no imputation/censoring-as-truth or fitting.
An authorized reviewer must establish geographic/port/time/quantity lineage.
"""
from __future__ import annotations
import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from .world_validity import file_sha,require,write

UNIT_FACTORS={"m":("depth",1.),"cm":("depth",.01),"mm":("depth",.001),
              "m3/s":("flow",1.),"L/s":("flow",.001)}

def clock(s):
    d=datetime.fromisoformat(s.replace("Z","+00:00"))
    require(d.tzinfo is not None and d.utcoffset() is not None,"Offset-aware timestamp required")
    return d.astimezone(timezone.utc)

def load_series(path,ref,kind):
    p=Path(path);require(file_sha(p)==ref["sha256"],"Exact time-series bytes mismatch")
    require(ref["unit"] in UNIT_FACTORS and UNIT_FACTORS[ref["unit"]][0]==kind,"Quantity/unit mismatch")
    values={};missing=0
    factor=UNIT_FACTORS[ref["unit"]][1]
    with p.open(encoding="utf-8-sig",newline="") as stream:
        reader=csv.DictReader(stream,delimiter=ref.get("delimiter",","))
        require(ref["timestamp_column"] in (reader.fieldnames or []) and ref["value_column"] in (reader.fieldnames or []),"Column binding absent")
        for row in reader:
            t=clock(row[ref["timestamp_column"]])
            require(t not in values,"Duplicate timestamp; no silent aggregation")
            raw=row[ref["value_column"]].strip()
            if raw in ref.get("missing_tokens",[""]):
                values[t]=None;missing+=1
            else:
                v=float(raw)*factor
                require(math.isfinite(v),"Nonfinite unmarked observation/simulation")
                values[t]=v
    return values,missing

def score(sim,obs,start,end,censor=None):
    expected={t:v for t,v in obs.items() if start<=t<end and v is not None}
    if censor is not None:expected={t:v for t,v in expected.items() if v<censor}
    require(expected,"No eligible observed values")
    shared=sorted(t for t in expected if t in sim and sim[t] is not None)
    require(len(shared)>=2,"Insufficient exact matched samples")
    y=[expected[t] for t in shared];p=[sim[t] for t in shared];d=[a-b for a,b in zip(p,y)]
    mean=sum(y)/len(y);den=sum((v-mean)**2 for v in y)
    nse=1-sum(v*v for v in d)/den if den>0 else None
    return {"observed_eligible_count":len(expected),"matched_count":len(shared),"coverage":len(shared)/len(expected),
            "rmse_si":math.sqrt(sum(v*v for v in d)/len(d)),"mae_si":sum(abs(v) for v in d)/len(d),
            "bias_si":sum(d)/len(d),"nse":nse,"observed_peak_si":max(y),"simulated_peak_on_matched_times_si":max(p),
            "peak_time_error_seconds":(shared[p.index(max(p))]-shared[y.index(max(y))]).total_seconds(),
            "alignment":"exact UTC intersection; no interpolation; censoring excluded only by frozen contract"}

def evaluate(contract_path,simulation_path,observation_path,out):
    contract_path=Path(contract_path);c=json.loads(contract_path.read_text())
    require(c["record_type"]=="frozen_observation_contract" and c["split"]=="held_out" and c["reviewer_id"] and c["site_binding_checked"] is True and c["model_port_binding_checked"] is True,
            "Explicit reviewed same-site holdout/port binding required")
    require(c["model_port"]["quantity"] in ("flow","depth") and c["model_port"]["native_id"],"Unbound quantity")
    kind=c["model_port"]["quantity"];sim,sm=load_series(simulation_path,c["simulation"],kind);obs,om=load_series(observation_path,c["observation"],kind)
    require(c.get("native_execution_receipt_sha256"),"Model response native execution receipt required")
    require(c["observation"]["source_id"] not in c["development_reference_source_ids"],"Holdout source overlaps development")
    criteria=c["criteria"]
    require(0<criteria["minimum_coverage"]<=1 and criteria["maximum_rmse_si"]>=0 and criteria["maximum_abs_bias_si"]>=0,"Unfrozen/invalid criteria")
    results=[];seen=set();prev=None
    for e in sorted(c["events"],key=lambda x:clock(x["start"])):
        start,end=clock(e["start"]),clock(e["end"])
        require(start<end and (prev is None or start>=prev) and e["event_id"] not in seen,"Overlapping or duplicate holdout events")
        prev=end;seen.add(e["event_id"])
        r=score(sim,obs,start,end,c.get("observed_upper_censor_si"))
        passed=r["coverage"]>=criteria["minimum_coverage"] and r["rmse_si"]<=criteria["maximum_rmse_si"] and abs(r["bias_si"])<=criteria["maximum_abs_bias_si"]
        if "minimum_nse" in criteria:passed=passed and r["nse"] is not None and r["nse"]>=criteria["minimum_nse"]
        results.append({"event_id":e["event_id"],"status":"passed" if passed else "review_required",**r})
    require(len(results)>=2,"At least two disjoint holdout events")
    r={"record_type":"w8_observed_response_evaluation","candidate_sha256":c["candidate_sha256"],
       "status":"passed_predeclared_metrics" if all(x["status"]=="passed" for x in results) else "review_required",
       "contract_sha256":file_sha(contract_path),"simulation_sha256":file_sha(simulation_path),"observation_sha256":file_sha(observation_path),
       "native_execution_receipt_sha256":c["native_execution_receipt_sha256"],"holdout_source_id":c["observation"]["source_id"],
       "site_binding_checked":True,"model_port_binding_checked":True,"split":"held_out","observed_data":True,
       "criteria":criteria,"model_port":c["model_port"],"simulation_missing_count":sm,"observation_missing_count":om,
       "event_results":results,"scientific_acceptance":False,
       "limitations":["Numerical comparison only; reviewer must independently verify timing, calibration split, sensor mapping and threshold rationale.",
                      "No holdout tuning or benchmark publication performed."]}
    write(out,r);return r

def main():
    p=argparse.ArgumentParser()
    for k in ("contract","simulation","observation","out"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args();print(json.dumps(evaluate(a.contract,a.simulation,a.observation,a.out),allow_nan=False))
if __name__=="__main__":main()
