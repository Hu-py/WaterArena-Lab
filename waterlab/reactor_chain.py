"""Component-level ASM1 native reactor chains, not a complete BSM plant.

Use the installed pinned BSM2OL's initialized reactor objects and native
ASM1Reactor.output. Keep total working volume and influent fixed; split
the aerobic stage into two serial vessels in the second layout. No recycle,
settler, sludge treatment, complete COD/N balance, or BSM benchmark claim.
"""
from copy import deepcopy
from pathlib import Path
from .common import require,dump,digest
import math

def run_case(folder,layout):
    import numpy as np
    from importlib.metadata import version
    from bsm2_python import BSM2OL
    from bsm2_python.bsm2.asm1_bsm2 import ASM1Reactor
    require(version("bsm2-python")=="0.0.16","Unpinned native implementation")
    folder.mkdir(parents=True,exist_ok=False)
    dt=1/1440;duration=.25;n=359
    inflow=np.array([30,70,50,200,20,1,1,.5,.5,30,6,10,7,200,18446,15,0,0,0,0,0],dtype=float)
    source=np.array([[t,*inflow] for t in np.linspace(0,duration,7)],dtype=float)
    plant=BSM2OL(data_in=source,timestep=dt,endtime=duration,evaltime=np.array([0.,duration-dt]))
    require(layout in ("two_serial","three_serial"),"Unsupported layout")
    anoxic=deepcopy(plant.reactor1)
    aerobic=deepcopy(plant.reactor3)
    require(all(isinstance(x,ASM1Reactor) for x in (anoxic,aerobic)),"Native reactor class mismatch")
    anoxic.volume=1500.;anoxic.kla=0.;anoxic.carb=0.
    aerobic.volume=3000. if layout=="two_serial" else 1500.
    aerobic.kla=145.;aerobic.carb=0.
    units=[anoxic,aerobic] if layout=="two_serial" else [anoxic,aerobic,deepcopy(aerobic)]
    require(len({id(x) for x in units})==len(units) and sum(x.volume for x in units)==4500.,"Independent module volume gate")
    names=["ANX-1"]+["AER-"+str(i+1) for i in range(len(units)-1)]
    topology={"nodes":[{"id":name,"volume_m3":u.volume,"kla_per_day":u.kla} for name,u in zip(names,units)],
              "edges":[{"from":a,"to":b,"quantity":"ASM1_stream"} for a,b in zip(["IN"]+names,names+["OUT"])],
              "scope":"serial_native_reactor_subsystem"}
    trace=[];max_q_error=0.
    for k in range(n):
        entering=inflow.copy();streams=[]
        for name,u in zip(names,units):
            # Native state evolves from its own previous integrated state.
            # Copy stream arrays to avoid aliasing native mutable y0 values.
            before=np.asarray(u.y0,dtype=float).copy()
            y=np.asarray(u.output(dt,k*dt,entering.copy()),dtype=float).copy()
            require(y.shape==(21,) and np.isfinite(y).all() and np.min(y[:13])>=-1e-5,"Nonphysical native reactor output")
            require(np.allclose(np.asarray(u.y0),y,rtol=0.,atol=1e-10),"Native integrated state not persisted")
            require(abs(float(y[14])-float(entering[14]))<=1e-8,"Native constant-volume flow mismatch")
            max_q_error=max(max_q_error,abs(float(y[14])-float(entering[14])))
            streams.append({"reactor":name,"before":before.tolist(),"inlet":entering.tolist(),"outlet":y.tolist()})
            entering=y.copy()
        trace.append({"minute":k+1,"reactors":streams,"outlet":entering.tolist()})
    # Independent persisted trace audit checks exact stream binding and native
    # temporal state continuity; concentration changes within units are reactions.
    max_state_error=0.
    for i,row in enumerate(trace):
        for j,unit in enumerate(row["reactors"]):
            require(unit["inlet"]==(inflow.tolist() if j==0 else row["reactors"][j-1]["outlet"]),"Broken serial stream binding")
            if i:
                prev=trace[i-1]["reactors"][j]["outlet"]
                max_state_error=max(max_state_error,max(abs(a-b) for a,b in zip(prev,unit["before"])))
        require(row["outlet"]==row["reactors"][-1]["outlet"],"Outlet identity mismatch")
    require(max_state_error<=1e-8,"Native reactor state continuity failed")
    require(any(abs(x["outlet"][9]-inflow[9])>1e-4 for x in trace),"No native ammonium response")
    dump(folder/"topology.json",topology);dump(folder/"trace.json",trace)
    report={"layout":layout,"native_reactors":len(units),"native_steps":len(trace),"total_working_volume_m3":4500.,
            "influent_flow_m3_day":float(inflow[14]),"max_flow_handoff_error_m3_day":max_q_error,"max_native_state_discontinuity":max_state_error,
            "outlet_ammonium_g_m3":trace[-1]["outlet"][9],"outlet_oxygen_g_m3":trace[-1]["outlet"][7],"trace_sha256":digest(trace),
            "scope":"Native ASM1 serial reactor subsystem only; not full treatment plant, not constituent mass balance","scientific_acceptance":False}
    dump(folder/"report.json",report);return report

def run(out):
    import json
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    reports=[run_case(out/layout,layout) for layout in ("two_serial","three_serial")]
    require(reports[0]["native_reactors"]!=reports[1]["native_reactors"] and abs(reports[0]["outlet_ammonium_g_m3"]-reports[1]["outlet_ammonium_g_m3"])>1e-7,"No native structural response")
    summary={"status":"passed","group":"native-serial-reactors","cases":reports,"scientific_acceptance":False}
    dump(out/"summary.json",summary);print("LAB_REACTOR_SUMMARY="+json.dumps(summary,allow_nan=False))
if __name__=="__main__":
    import argparse
    a=argparse.ArgumentParser();a.add_argument("--out",type=Path,required=True);p=a.parse_args();run(p.out)
