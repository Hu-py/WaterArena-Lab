"""Native validation for heterogeneous graph worlds; reuse v0.2 vector runner."""
import argparse
import subprocess
import sys
from pathlib import Path
from .common import dump, read, require
from .heterogeneous_drainage import GENERATOR_ID, VERSION, build_graph, compile_inp, synthetic_event
from .modular_drainage_native import execute, evaluate

def profile(c,s,o,pump=False,weir=False):
    return {"catchments":c,"storage":s,"outfall":o,"pump":pump,"weir":weir}

def specification(profiles,outfalls,cross=0,alt=0,returns=0,seed=1301):
    return {"generator_id":GENERATOR_ID,"generator_version":VERSION,"seed":seed,
            "districts":profiles,"outfall_count":outfalls,"gravity_crosslinks":cross,
            "alternate_paths":alt,"lift_returns":returns}

CASES={
    "heterogeneous":specification([profile(1,0,1),profile(3,2,1),profile(2,1,2)],2,2,1),
    "equipment":specification([profile(3,1,1,True,True),profile(2,2,2,True,False),
                                profile(1,0,2,False,True)],2,2,2,seed=1302),
    "lift_cycle":specification([profile(3,2,1,False,True),profile(2,1,2),profile(1,0,2)],2,2,2,1,1303),
    "larger_graph":specification([profile(1,0,1),profile(2,1,2),profile(3,2,2),profile(4,3,3),
                                  profile(2,1,3),profile(1,2,4)],4,7,5,seed=1304)
}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--case",choices=CASES,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    graph=build_graph(CASES[args.case])
    event=synthetic_event(graph,"double" if args.case in ("equipment","lift_cycle") else "staggered")
    if args.case in ("equipment","lift_cycle"):
        event["rainfall"]={k:[round(v*1.5,3) for v in series] for k,series in event["rainfall"].items()}
    result=compile_inp(graph,event)
    out=args.out
    out.mkdir(parents=True,exist_ok=False)
    for k in ("manifest","graph","event"):
        dump(out/(k+".json"),result[k])
    (out/"world.inp").write_text(result["inp_text"],encoding="utf-8")
    scores=[]
    for policy in ("fixed_open","threshold","independent_probe"):
        folder=out/policy
        try:
            original=execute(out,folder,policy=policy)
            replay=out/(policy+"-replay")
            subprocess.run([sys.executable,"-m","waterlab.modular_drainage_native","--out",str(replay),
                            "--replay-source",str(out),"--replay-trace",str(folder/"trace.json")],
                           check=True,timeout=180)
            evaluation=evaluate(original,read(replay/"trace.json"),graph)
            dump(folder/"evaluation.json",evaluation)
            scores.append({"policy":policy,**evaluation})
        except Exception as e:
            scores.append({"policy":policy,"status":"failed","reason":str(e)})
    passed=all(x["status"]=="passed" for x in scores)
    dump(out/"summary.json",{"case":args.case,"manifest":result["manifest"],"results":scores,
                            "status":"passed" if passed else "failed","scientific_acceptance":False})
    require(passed,"Native fixture or replay failed")

if __name__=="__main__":
    main()
