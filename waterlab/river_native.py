"""WFAM-02: native open-channel hydraulic World generation.

Use the same EPA SWMM engine as drainage, but a separate physical recipe:
no subcatchments, no closed pipes, explicit reach geometry, upstream
hydrographs and free downstream boundary. It is not a calibrated river,
an inundation map or an independent hydrodynamic solver.
"""
from collections import defaultdict
from datetime import datetime
import math
from .common import require,sha,dump
from .swmm_tools import report_diagnostics

def channel_input(p):
    n=p["reach_count"];length=p["reach_length_m"]
    # Each edge represents one open channel, including the outlet reach.
    nodes=["J"+str(i) for i in range(n)]
    if p["layout"]=="chain":
        pairs=list(zip(nodes,nodes[1:]+["OF1"]))
        heads=[nodes[0]]
    else:
        # Two tributary heads enter J2; the trunk continues to the outfall.
        pairs=[("J0","J2"),("J1","J2")]+list(zip(nodes[2:],nodes[3:]+["OF1"]))
        heads=["J0","J1"]
    down=dict(pairs);rank={"OF1":0}
    def depth_to_outlet(x):
        if x not in rank:rank[x]=1+depth_to_outlet(down[x])
        return rank[x]
    elev={x:100+length*p["bed_slope"]*depth_to_outlet(x) for x in nodes}
    sections=defaultdict(list)
    sections["TITLE"]=["WaterArena synthetic open-channel network"]
    sections["OPTIONS"]=["FLOW_UNITS CMS","INFILTRATION HORTON","FLOW_ROUTING DYNWAVE",
        "START_DATE 01/01/2020","START_TIME 00:00:00","REPORT_START_DATE 01/01/2020","REPORT_START_TIME 00:00:00",
        "END_DATE 01/01/2020","END_TIME 06:00:00","REPORT_STEP 00:01:00","WET_STEP 00:00:30",
        "DRY_STEP 00:15:00","ROUTING_STEP 00:00:10","ALLOW_PONDING NO","INERTIAL_DAMPING PARTIAL","VARIABLE_STEP 0.75"]
    sections["EVAPORATION"]=["CONSTANT 0.0"]
    for node in nodes:sections["JUNCTIONS"].append(f"{node} {elev[node]:.6f} 4.0 0 0 0")
    sections["OUTFALLS"]=["OF1 100 FREE NO"]
    links=[]
    for i,(a,b) in enumerate(pairs):
        key="R"+str(i+1)
        sections["CONDUITS"].append(f"{key} {a} {b} {length} {p['manning_n']} 0 0 0 0")
        sections["XSECTIONS"].append(f"{key} TRAPEZOIDAL 4.0 {p['bottom_width_m']} 1.5 1.5 1")
        links.append({"id":key,"from":a,"to":b,"cross_section":"TRAPEZOIDAL","length_m":length,
                      "bottom_width_m":p["bottom_width_m"],"side_slope_h_v":1.5,"bank_depth_m":4.0,
                      "manning_n":p["manning_n"],"bed_slope":p["bed_slope"]})
    forcing={}
    for i,node in enumerate(heads):
        ts="Q"+str(i+1);scale=1.0 if i==0 else .55
        sections["INFLOWS"].append(f"{node} FLOW {ts} FLOW 1.0 1.0 0")
        vals=[]
        for minute in range(0,361,15):
            q=scale*(.15+p["peak_inflow_m3s"]*max(0.,1.-abs(minute-150)/90.))
            vals.append({"seconds":minute*60,"flow_m3s":q})
            sections["TIMESERIES"].append(f"{ts} 01/01/2020 {minute//60:02d}:{minute%60:02d} {q:.9f}")
        forcing[node]=vals
    sections["REPORT"]=["INPUT YES","NODES ALL","LINKS ALL"]
    text="\n".join(f"[{k}]\n"+"\n".join(v)+"\n" for k,v in sections.items())
    return text,{"nodes":nodes+["OF1"],"edges":links,"elevations_m":{**elev,"OF1":100.},"headwater_nodes":heads,
                 "representation":"directed_open_channel_graph","layout":p["layout"]},forcing

def river_world(p,folder):
    from pyswmm import Simulation,Nodes,Links
    from .engines import result
    from .swmm_tools import inspect_inp
    text,top,forcing=channel_input(p)
    require(text==channel_input(p)[0],"Nondeterministic channel generation")
    inp=folder/"world.inp";inp.write_text(text,encoding="ascii")
    original=sha(inp);dump(folder/"topology.json",top);dump(folder/"forcing.json",forcing)
    # Native parser and engine are independent from the generator's graph.
    draft=inspect_inp(inp)
    dump(folder/"parsed_native.json",draft)
    trace=[]
    with Simulation(str(inp),str(folder/"world.rpt"),str(folder/"world.out")) as sim:
        ns=Nodes(sim);ls=Links(sim)
        require({n.nodeid for n in ns}==set(top["nodes"]),"Native node inventory mismatch")
        require({l.linkid for l in ls}=={x["id"] for x in top["edges"]},"Native reach inventory mismatch")
        sim.step_advance(60)
        start=sim.start_time
        for _ in sim:
            dt=(sim.current_time-start).total_seconds()
            stages={n:float(ns[n].depth)+top["elevations_m"][n] for n in top["nodes"]}
            depths={n:float(ns[n].depth) for n in top["nodes"]}
            flows={e["id"]:float(ls[e["id"]].flow) for e in top["edges"]}
            floods=[float(ns[n].flooding) for n in top["nodes"] if n!="OF1"]
            require(all(math.isfinite(v) for v in (*stages.values(),*depths.values(),*flows.values(),*floods)),"Nonfinite native channel states")
            require(min(depths.values())>=-1e-6 and max(depths.values())<4.0 and max(floods,default=0.)<=1e-7,"Channel overbank or flooding outside bounded fixture")
            trace.append({"seconds":dt,"river_depth_m":depths,"river_stage_m":stages,"river_discharge_m3s":flows})
    require(sha(inp)==original,"Native input changed")
    require(len(trace)>=350 and trace[-1]["seconds"]>=21500 and all(a["seconds"]<b["seconds"] for a,b in zip(trace,trace[1:])),"Incomplete native time coverage")
    diag=report_diagnostics((folder/"world.rpt").read_text(errors="replace"))
    require(diag["routing_continuity_error_pct"] is not None and abs(diag["routing_continuity_error_pct"])<=5 and not diag["error_lines"],"Native continuity/solver gate failed")
    require(diag["no_nodes_flooded_reported"] is True,"Native report does not establish nonflooded fixture")
    outlet=next(e["id"] for e in top["edges"] if e["to"]=="OF1")
    peak=max(r["river_discharge_m3s"][outlet] for r in trace)
    require(peak>.5 and max(r["river_depth_m"]["J2"] for r in trace)>.05,"Hydrograph or depth response absent")
    diag.update({"native_samples":len(trace),"last_seconds":trace[-1]["seconds"],"peak_outlet_m3s":peak,
                 "maximum_depth_m":max(max(r["river_depth_m"].values()) for r in trace),"native_input_sha256":original,
                 "hydraulic_engine":"SWMM DYNWAVE","channel_geometry":"trapezoidal","source_topology":p["layout"]})
    return result("EPA SWMM dynamic-wave open channels","external_native",["river_reach","river_junction","downstream_boundary"],
                  ["river_routing","open_channel_hydraulics"],["river_depth","river_stage","river_discharge"],trace,diag,
                  {**top,"nodes":len(top["nodes"]),"node_ids":top["nodes"]},forcing)
