"""W8.8 native repeatability: exact-byte input, fresh process, same forcing.

The comparison deliberately distinguishes the PySWMM samplers and the
toolkit's complete native run. Identical physical parameters are not enough
if execution-state sensitivity remains. No task admission is performed.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from .world_validity import file_sha,write,require,parse_sections
from .hydrology_diagnostics import physical_response,runoff_ledger,diagnostic_variant
from .reference_subworld import native_summary
from .swmm_tools import report_diagnostics

METHODS=("summary","physical","toolkit")
def dependencies(inp):
    s=parse_sections(inp.read_text(encoding="utf-8-sig"))
    result={}
    for r in s.get("RAINGAGES",[]):
        if len(r)>5 and r[4].upper()=="FILE":
            p=Path(r[5])
            if not p.is_absolute():p=inp.parent/p
            p=p.resolve();require(p.is_file(),"Missing rain forcing")
            result[r[0]]=file_sha(p)
    require(result,"This pilot requires actual external rainfall file")
    return result

def child(inp,out,method):
    inp,out=Path(inp).resolve(),Path(out).resolve()
    source=file_sha(inp);rain=dependencies(inp)
    if method=="summary":
        n=native_summary(inp,out,sample_seconds=300)
        n["runoff_ledger"]=runoff_ledger((out/"native.rpt").read_text(errors="replace"))
    elif method=="physical":
        n=physical_response(inp,out,sample=300)
    elif method=="toolkit":
        from swmm.toolkit import solver
        out.mkdir(parents=True,exist_ok=False)
        rpt=out/"native.rpt";b=out/"native.out"
        cwd=Path.cwd()
        try:
            os.chdir(inp.parent)
            solver.swmm_run(str(inp),str(rpt),str(b))
        finally:os.chdir(cwd)
        text=rpt.read_text(errors="replace");d=report_diagnostics(text)
        ledger=runoff_ledger(text)
        re=d["runoff_continuity_error_pct"];fe=d["routing_continuity_error_pct"]
        ok=re is not None and fe is not None and abs(re)<=5 and abs(fe)<=5 and not ledger["nonfinite_terms"] and not d["error_lines"]
        n={"status":"passed_engineering_native" if ok else "failed_engineering_native_gate",
           "runoff_continuity_error_pct":re,"routing_continuity_error_pct":fe,
           "report_sha256":file_sha(rpt),"runoff_ledger":ledger,"native_error_count":len(d["error_lines"])}
    else:raise ValueError("unknown method")
    require(file_sha(inp)==source and dependencies(inp)==rain,"Run mutated input or rainfall")
    n.update(input_sha256=source,rainfall_sha256s=rain,method=method)
    write(out/"repeat_result.json",n)

def repeat(inp,out,repeats=3):
    inp,out=Path(inp).resolve(),Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    require(2<=repeats<=5,"Bound repeats")
    pin=file_sha(inp);rain=dependencies(inp);rows=[]
    env=dict(os.environ);env.update(PYTHONHASHSEED="0",OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
    for method in METHODS:
        for i in range(repeats):
            p=out/f"{method}-{i+1}"
            try:
                subprocess.run([sys.executable,"-m","waterlab.native_repeatability","child","--inp",str(inp),"--out",str(p),"--method",method],check=True,env=env,timeout=150)
                n=json.loads((p/"repeat_result.json").read_text())
                require(n["input_sha256"]==pin and n["rainfall_sha256s"]==rain,"Repeat pin mismatch")
                rows.append({"method":method,"repeat":i+1,**n})
            except (OSError,subprocess.SubprocessError,ValueError) as e:
                rows.append({"method":method,"repeat":i+1,"status":"execution_failed","reason":str(e)[:250]})
            write(out/"receipt.json",{"record_type":"w8_repeatability","source_inp_sha256":pin,"rainfall_sha256s":rain,"status":"running","runs":rows})
    def span(records,k):
        v=[r.get(k) for r in records]
        return max(v)-min(v) if v and all(x is not None for x in v) else None
    groups=[]
    for method in METHODS:
        group=[r for r in rows if r["method"]==method]
        runoff_span=span(group,"runoff_continuity_error_pct");routing_span=span(group,"routing_continuity_error_pct")
        groups.append({"method":method,"run_count":len(group),"finite_pass_count":sum(r["status"]=="passed_engineering_native" for r in group),
                       "runoff_span_pct_points":runoff_span,"routing_span_pct_points":routing_span,
                       "nonfinite_terms":[r.get("runoff_ledger",{}).get("nonfinite_terms") for r in group]})
    # Toolkit uses report-rounded errors; within-method tolerances only. The
    # method cross-check is separate and must not imply sampled equality.
    ok=all(g["finite_pass_count"]==repeats and g["runoff_span_pct_points"] is not None and g["routing_span_pct_points"] is not None
           and g["runoff_span_pct_points"]<=.01 and g["routing_span_pct_points"]<=.01 for g in groups)
    cross={"runoff_span_pct_points":span(rows,"runoff_continuity_error_pct"),"routing_span_pct_points":span(rows,"routing_continuity_error_pct")}
    ok=ok and all(v is not None and v<=.05 for v in cross.values())
    state={"record_type":"w8_repeatability","source_inp_sha256":pin,"rainfall_sha256s":rain,"runs":rows,"method_groups":groups,
           "cross_method_spans":cross,"within_method_tolerance_pct_points":.01,"cross_method_tolerance_pct_points":.05,
           "status":"passed_engineering_repeatability" if ok else "review_required",
           "scope":"finite finalized native mass-balance reproducibility; not full trajectory equivalence or scientific validation",
           "scientific_acceptance":False}
    write(out/"receipt.json",state);return state

def main():
    p=argparse.ArgumentParser();p.add_argument("action",choices=("child","repeat","experiment"));p.add_argument("--inp",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--method",choices=METHODS);p.add_argument("--source-receipt",type=Path)
    a=p.parse_args()
    if a.action=="child":child(a.inp,a.out,a.method);return
    if a.action=="repeat":r=repeat(a.inp,a.out)
    else:
        inp=a.inp.resolve();source=json.loads(a.source_receipt.read_text())
        require(source["record_type"]=="w8_offline_swmmanywhere_receipt" and source["geometry_mode"]=="reconciled" and source["generated_inp_sha256"]==file_sha(inp),"Not a pinned synthetic generator output")
        a.out.mkdir(parents=True,exist_ok=False)
        v,_=diagnostic_variant(inp.read_text(encoding="utf-8-sig"),"combined")
        combined=a.out/"combined.inp";combined.write_text(v)
        r={"record_type":"w8_repeatability_experiment","source_inp_sha256":file_sha(inp),"baseline":repeat(inp,a.out/"baseline"),"combined":repeat(combined,a.out/"combined"),"scientific_acceptance":False}
        r["status"]="passed_engineering_repeatability" if all(r[k]["status"]=="passed_engineering_repeatability" for k in ("baseline","combined")) else "review_required"
        write(a.out/"receipt.json",r)
    def compact(x):
        return {"status":x["status"],"groups":x.get("method_groups"),"cross":x.get("cross_method_spans"),
                "runs":[{"method":v["method"],"repeat":v["repeat"],"status":v["status"],"runoff":v.get("runoff_continuity_error_pct"),"routing":v.get("routing_continuity_error_pct"),"nonfinite_terms":v.get("runoff_ledger",{}).get("nonfinite_terms")} for v in x.get("runs",[])]}
    print(json.dumps({k:compact(r[k]) for k in ("baseline","combined")} if a.action=="experiment" else compact(r),allow_nan=False))
if __name__=="__main__":main()
