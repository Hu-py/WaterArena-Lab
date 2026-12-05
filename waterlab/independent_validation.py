"""Independent native SWMM execution gate for candidate INP files.

Requires the installed PySWMM/SWMM engine. Structural success alone is never
reported as physical acceptance. Missing continuity evidence is an incomplete
validation, not a pass.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
from importlib.metadata import version, PackageNotFoundError


def _pkg(name):
    try: return version(name)
    except PackageNotFoundError: return "unknown"


def run_independent(inp_path, out_dir, *, max_steps=1_000_000,
                    max_wall_steps=None, continuity_tolerance_percent=1.0):
    from pyswmm import Simulation
    inp=Path(inp_path).expanduser().resolve(strict=True)
    raw=inp.read_bytes()
    sha=hashlib.sha256(raw).hexdigest()
    if inp.suffix.lower()!=".inp" or not raw or len(raw)>128*1024*1024:
        raise ValueError("invalid or oversized SWMM INP")
    if type(max_steps) is not int or max_steps<1:
        raise ValueError("invalid step budget")
    if continuity_tolerance_percent is not None and (
        type(continuity_tolerance_percent) not in (int,float) or continuity_tolerance_percent<0):
        raise ValueError("invalid continuity threshold")
    out=Path(out_dir).expanduser().resolve()
    out.mkdir(parents=True,exist_ok=False)
    rpt,outfile=out/"candidate.rpt",out/"candidate.out"
    result={"schema_version":"0.1.0","record_type":"independent_swmm_validation",
        "source_sha256":sha,"engine":{"pyswmm":_pkg("pyswmm"),"swmm_toolkit":_pkg("swmm-toolkit")},
        "steps":0,"first_time":None,"last_time":None,"status":"failed",
        "continuity":{"status":"not_reported","lines":[],"max_abs_percent":None},
        "flooding_lines":[],"failure":None,"native_execution":"failed",
        "scientific_acceptance":False}
    try:
        with Simulation(str(inp),str(rpt),str(outfile)) as sim:
            for _ in sim:
                result["steps"]+=1
                if result["steps"]>max_steps:
                    raise RuntimeError("native simulation step budget exceeded")
                now=str(sim.current_time)
                if result["first_time"] is None: result["first_time"]=now
                result["last_time"]=now
            sim.report()
        if not rpt.is_file() or not outfile.is_file():
            raise RuntimeError("SWMM report or binary output missing")
        lines=rpt.read_text(encoding="utf-8",errors="replace").splitlines()
        continuity=[x.strip() for x in lines if re.search(r"(?:routing|runoff|overall).*continuity|continuity.*(?:error|loss|inflow)",x,re.I)]
        flooding=[x.strip() for x in lines if re.search(r"flooding|flooded",x,re.I)][:100]
        values=[]
        for line in continuity:
            for token in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?",line):
                try: values.append(float(token))
                except ValueError: pass
        # Report formats vary. Do not guess which numeric column is the
        # continuity error; preserve evidence and require an explicit parser.
        result["continuity"]["lines"]=continuity
        result["continuity"]["status"]="reported_needs_interpretation" if continuity else "not_reported"
        result["flooding_lines"]=flooding
        result["status"]="native_completed"
        result["native_execution"]="completed"
        result["failure"]=None
        result["continuity"]["numeric_tokens_not_interpreted"]=values[:100]
        result["interpretation_limits"]=[
            "Native completion is not proof of physical plausibility or calibration.",
            "Continuity report lines are preserved verbatim; numeric columns are not guessed.",
            "Flooding is a model outcome, not automatically a validation failure.",
            "Independent structural checks and domain-specific review remain required."]
    except Exception as exc:
        result["failure"]=type(exc).__name__+": "+str(exc)
    if hashlib.sha256(inp.read_bytes()).hexdigest()!=sha:
        raise RuntimeError("candidate INP changed during independent validation")
    result["report_sha256"]=hashlib.sha256(rpt.read_bytes()).hexdigest() if rpt.is_file() else None
    result["output_sha256"]=hashlib.sha256(outfile.read_bytes()).hexdigest() if outfile.is_file() else None
    result_path=out/"validation.json"
    result_path.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    return result


def main():
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--inp",required=True,type=Path)
    cli.add_argument("--out",required=True,type=Path)
    cli.add_argument("--max-steps",type=int,default=1_000_000)
    args=cli.parse_args()
    result=run_independent(args.inp,args.out,max_steps=args.max_steps)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["native_execution"]=="completed" else 1


if __name__=="__main__":
    raise SystemExit(main())
