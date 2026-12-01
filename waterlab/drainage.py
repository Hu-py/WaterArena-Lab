"""Small explicit synthetic drainage fixtures, independent of research generators."""
from .common import require,sha,dump
from .swmm_tools import inspect_inp,report_diagnostics

def run(folder):
    from pyswmm import Simulation,Nodes,Links
    import math
    # A fixed two-junction catchment with a free outfall; deliberately no
    # general topology generation algorithm or unpublished benchmark cases.
    inp=folder/"drainage.inp"
    inp.write_text("""[TITLE]
Public two-junction drainage demonstration

[OPTIONS]
FLOW_UNITS CMS
INFILTRATION HORTON
FLOW_ROUTING DYNWAVE
START_DATE 01/01/2020
START_TIME 00:00:00
REPORT_START_DATE 01/01/2020
REPORT_START_TIME 00:00:00
END_DATE 01/01/2020
END_TIME 02:00:00
REPORT_STEP 00:05:00
WET_STEP 00:00:30
DRY_STEP 01:00:00
ROUTING_STEP 00:00:30
ALLOW_PONDING NO
VARIABLE_STEP 0.75

[EVAPORATION]
CONSTANT 0.0

[RAINGAGES]
RG1 INTENSITY 00:05 1.0 TIMESERIES TS1

[TIMESERIES]
"""+ "\n".join("TS1 01/01/2020 %02d:%02d %.6f"%(m//60,m%60,30*max(0,1-abs(m-45)/35)) for m in range(0,121,5))+"""

[SUBCATCHMENTS]
S1 RG1 J1 0.75 55 65 1.2 0
S2 RG1 J2 0.65 60 55 1.0 0

[SUBAREAS]
S1 0.015 0.20 2.0 1.0 25 OUTLET 100
S2 0.015 0.20 2.0 1.0 25 OUTLET 100

[INFILTRATION]
S1 25 5 4 7 0
S2 25 5 4 7 0

[JUNCTIONS]
J1 101 2 0 0 0
J2 100 2 0 0 0

[OUTFALLS]
OF1 98 FREE NO

[CONDUITS]
C1 J1 J2 100 0.013 0 0 0
C2 J2 OF1 100 0.013 0 0 0

[XSECTIONS]
C1 CIRCULAR 0.6 0 0 0 1
C2 CIRCULAR 0.8 0 0 0 1

[REPORT]
INPUT YES
NODES ALL
LINKS ALL
SUBCATCHMENTS ALL
""",encoding="ascii")
    before=sha(inp);inventory=inspect_inp(inp)
    trace=[]
    with Simulation(str(inp),str(folder/"drainage.rpt"),str(folder/"drainage.out")) as sim:
        ns=Nodes(sim);ls=Links(sim)
        require({x.nodeid for x in ns}==set(inventory["nodes"]),"Native node inventory mismatch")
        require({x.linkid for x in ls}=={"C1","C2"},"Native link inventory mismatch")
        sim.step_advance(30)
        start=sim.start_time
        for _ in sim:
            row={"seconds":(sim.current_time-start).total_seconds(),"depth_m":float(ns["J2"].depth),"outlet_flow_m3s":float(ls["C2"].flow)}
            require(all(math.isfinite(v) for v in row.values()) and row["depth_m"]>=0,"Nonphysical native trace")
            trace.append(row)
    diag=report_diagnostics((folder/"drainage.rpt").read_text(errors="replace"))
    require(sha(inp)==before and len(trace)>=230 and trace[-1]["seconds"]>=7170,"Input/time coverage failure")
    require(max(x["depth_m"] for x in trace)>0 and max(x["outlet_flow_m3s"] for x in trace)>0,"No rainfall response")
    for k in ("runoff_continuity_error_pct","routing_continuity_error_pct"):
        require(diag[k] is not None and abs(diag[k])<=5,"Native SWMM continuity failure")
    require(not diag["error_lines"],"Native solver error")
    return {"engine":"EPA SWMM / PySWMM","diagnostics":{**diag,"native_samples":len(trace),"maximum_junction_depth_m":max(x["depth_m"] for x in trace),"native_input_sha256":before},"trace":trace,"scientific_acceptance":False}
