"""Independent multi-event physical smoke test (not a Task policy evaluation).

Limited to rainfall-runoff models with fixed simple outfall boundaries and no
other forcing/control dependencies. Never silently strip unsupported physics.
Original INP stays untouched; event-specific input variants are pinned.
"""
from __future__ import annotations
import argparse
import math
from pathlib import Path
import re
from .world_validity import model, parse_sections, profile, file_sha, require, write
from .swmm_tools import report_diagnostics

EVENTS={"dry":0,"low":15,"medium":35,"high":70}
HORIZON_SECONDS=7200
INTERVAL_SECONDS=300
SHAPE=[0,0,0,.1,.35,.65,1,.8,.55,.3,.12,0]+[0]*12
EVENT_SECTIONS={"RAINGAGES","TIMESERIES"}
BLOCKED_SECTIONS={"FILES","INFLOWS","DWF","RDII","HYDROGRAPHS","CONTROLS","POLLUTANTS",
                  "LANDUSES","BUILDUP","WASHOFF","TREATMENT","AQUIFERS","GROUNDWATER",
                  "LID_USAGE"}
OPTION_VALUES={"START_DATE":"01/01/2020","START_TIME":"00:00:00","REPORT_START_DATE":"01/01/2020",
               "REPORT_START_TIME":"00:00:00","END_DATE":"01/01/2020","END_TIME":"02:00:00",
               "REPORT_STEP":"00:05:00"}


def forcing_variant(text,intensity):
    require(intensity in EVENTS.values(),"Unregistered test storm")
    sections=parse_sections(text)
    active=sorted(k for k in BLOCKED_SECTIONS if sections.get(k))
    require(not active,"Unsupported non-rainfall process/control dependency: "+", ".join(active))
    # Preserve unused definitions. A snowpack actually assigned to a
    # subcatchment is not a rainfall-only model and remains blocked.
    require(not any(len(x)>8 and x[8].upper() not in ("*","NONE","0","") for x in sections.get("SUBCATCHMENTS",[])),
            "Active snowpack requires a separately reviewed temperature/forcing contract")
    for x in sections.get("EVAPORATION",[]):
        require(x[0].upper() not in ("FILE","TIMESERIES","TEMPERATURE"),
                "External or time-dependent evaporation requires separate review")
    require(sections.get("RAINGAGES"),"No rain gauges")
    require(all(len(x)>=3 and x[2].upper() in ("FREE","NORMAL") for x in sections.get("OUTFALLS",[])),
            "Nonconstant boundary requires separately reviewed forcing contract")
    # Do not alter US-unit INPs with SI rainfall values.
    opts={x[0].upper():x[1].upper() for x in sections.get("OPTIONS",[]) if len(x)>=2}
    require(opts.get("FLOW_UNITS") in ("CMS","LPS","MLD"),"Test storm requires SI model")
    # Preserve every unrelated line; replace only time options and rain source.
    output=[]; current=None; seen_options=set()
    def close():
        if current=="OPTIONS":
            for k,v in OPTION_VALUES.items():
                if k not in seen_options:output.append(k+" "+v)
    for raw in text.splitlines():
        s=raw.strip()
        if s.startswith("["):
            close()
            current=s.split("]",1)[0][1:].upper()
            if current not in EVENT_SECTIONS:output.append(raw)
            continue
        if current in EVENT_SECTIONS:continue
        if current=="OPTIONS" and s and not s.startswith(";"):
            k=s.split()[0].upper()
            if k in OPTION_VALUES:
                if k not in seen_options:output.append(k+" "+OPTION_VALUES[k]);seen_options.add(k)
                continue
        output.append(raw)
    close()
    output.extend(["","[RAINGAGES]"])
    for i,row in enumerate(sections["RAINGAGES"],1):
        output.append(f"{row[0]} INTENSITY 00:05 1 TIMESERIES W8TS{i}")
    output.extend(["","[TIMESERIES]"])
    for i,_ in enumerate(sections["RAINGAGES"],1):
        for j,factor in enumerate(SHAPE+[0]):
            output.append(f"W8TS{i} 01/01/2020 {j//12:02d}:{(j%12)*5:02d} {intensity*factor:.6f}")
    return "\n".join(output)+"\n"


def run_case(inp,folder,event):
    from pyswmm import Simulation, Nodes, Links
    folder.mkdir(parents=True,exist_ok=False)
    text=Path(inp).read_text(encoding="utf-8-sig")
    variant=folder/"variant.inp";variant.write_text(forcing_variant(text,EVENTS[event]))
    m=model(variant)
    raw=model(inp)
    # No topology, link geometry, or subcatchment parameter mutation.
    require(all(raw[k]==m[k] for k in ("nodes","links","catchments","coordinates","gages")),
            "Storm changed fixed World")
    rpt=folder/"native.rpt"; out=folder/"native.out"
    max_depth=0.; max_abs_flow=0.; last_elapsed=0.; steps=0
    with Simulation(str(variant),str(rpt),str(out)) as sim:
        nodes,links=Nodes(sim),Links(sim)
        node_ids=[x.nodeid for x in nodes]
        link_ids=[x.linkid for x in links]
        require(node_ids and link_ids,"Empty native inventory")
        sim.step_advance(30)
        sim.start(); start=sim.start_time
        for _ in sim:
            elapsed=(sim.current_time-start).total_seconds()
            if elapsed<=last_elapsed:continue
            depths=[float(nodes[k].depth) for k in node_ids]
            flows=[float(links[k].flow) for k in link_ids]
            require(all(math.isfinite(x) for x in depths+flows),"Nonfinite native state")
            require(min(depths)>=-1e-9,"Negative native depth: "+str(min(depths)))
            max_depth=max(max_depth,max(depths));max_abs_flow=max(max_abs_flow,max(map(abs,flows)))
            last_elapsed=elapsed;steps+=1
    require(7170<=last_elapsed<=HORIZON_SECONDS and steps>=239,"Native horizon incomplete")
    diag=report_diagnostics(rpt.read_text(errors="replace"))
    continuity={k:diag[k] for k in ("runoff_continuity_error_pct","routing_continuity_error_pct")}
    # Explicit development diagnostic, not domain acceptance threshold.
    require(not diag["error_lines"] and all(v is not None and abs(v)<=5 for v in continuity.values()),"Native continuity/error gate")
    return {"event":event,"peak_intensity_mm_h":EVENTS[event],"total_rain_mm":sum(SHAPE)*EVENTS[event]/12,
            "variant_inp_sha256":file_sha(variant),"report_sha256":file_sha(rpt),"steps":steps,
            "last_observed_seconds":last_elapsed,"max_depth_m":max_depth,
            "max_abs_link_flow_native_units":max_abs_flow,"flow_units":m["flow_units"],**continuity,
            "native_warning_count":len(diag["warning_lines"]),
            "no_nodes_flooded_reported":diag["no_nodes_flooded_reported"],
            "status":"passed"}


def run(inp,out,coordinates):
    inp=Path(inp).resolve();out=Path(out).resolve()
    out.mkdir(parents=True,exist_ok=False)
    structural,_=profile(model(inp),coordinates)
    state={"source_sha256":file_sha(inp),"coordinate_semantics":coordinates,
           "structural":structural,"native_cases":[],"status":"running",
           "world_admission":"blocked_pending_independent_physical_validation",
           "scientific_acceptance":False}
    # Pre-check and clearly mark unsupported process scope.
    try:
        forcing_variant(inp.read_text(encoding="utf-8-sig"),0)
    except ValueError as e:
        state.update(status="blocked_unsupported_forcing_contract",reason=str(e))
        write(out/"stress_receipt.json",state);return state
    for event in EVENTS:
        try:
            row=run_case(inp,out/event,event)
        except Exception as e:
            row={"event":event,"status":"failed","reason":type(e).__name__+": "+str(e)}
        state["native_cases"].append(row)
    ok=all(x["status"]=="passed" for x in state["native_cases"])
    if ok:
        rows=state["native_cases"]
        # Wet/dry response check only, not universal monotonic peak behavior
        # under network backwater or non-linear storage.
        responsive=max(x["max_abs_link_flow_native_units"] for x in rows[1:])>rows[0]["max_abs_link_flow_native_units"]+1e-8
        state["wet_dry_response"]=responsive; ok=responsive
    state["status"]="passed_engineering_stress" if ok else "failed"
    write(out/"stress_receipt.json",state)
    return state


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--inp",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--coordinates",choices=("unknown","projected_m","schematic"),default="unknown")
    a=p.parse_args(); r=run(a.inp,a.out,a.coordinates)
    if r["status"]=="failed":raise SystemExit(1)

if __name__=="__main__":main()
