"""W8.4: exact closed-component extraction and native equivalence evidence.

Use the entire weak hydraulic component including original outfall(s), not
a directed upstream tree cut. Preserve all retained source records verbatim.
This first extractor only supports an explicitly bounded INP vocabulary;
complex inter-component coupling is rejected, not silently simplified.
"""
from __future__ import annotations
import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import shlex
from .world_validity import (model,profile,parse_sections,file_sha,write,require,
    adjacency,reach,catchment_targets,NODE_SECTIONS,LINK_SECTIONS)
from .swmm_tools import report_diagnostics

GLOBAL={"TITLE","OPTIONS","EVAPORATION","RAINGAGES","TIMESERIES","CURVES","PATTERNS",
        "SNOWPACKS","MAP","SYMBOLS","REPORT"}
NODE_LOCAL=set(NODE_SECTIONS)|{"COORDINATES","DWF"}
LINK_LOCAL=set(LINK_SECTIONS)|{"XSECTIONS","LOSSES","VERTICES"}
CATCH_LOCAL={"SUBCATCHMENTS","SUBAREAS","INFILTRATION","POLYGONS"}
ALLOWED=GLOBAL|NODE_LOCAL|LINK_LOCAL|CATCH_LOCAL
FLOW_TO_CMS={"CMS":1.0,"LPS":0.001,"MLD":1000/86400,"CFS":0.028316846592,
             "GPM":0.003785411784/60,"MGD":3785.411784/86400}

def tokens(line):
    l=shlex.shlex(line,posix=True);l.whitespace_split=True;l.commenters=";"
    return list(l)

def extraction_plan(src,outfall):
    text=Path(src).read_text(encoding="utf-8-sig")
    sections=parse_sections(text);m=model(src)
    unsupported=sorted(k for k,v in sections.items() if v and k not in ALLOWED)
    require(not unsupported,"Unreviewed active sections: "+", ".join(unsupported))
    require(not sections.get("DIVIDERS"),"Divider routing reference needs separate review")
    require(all(x[2].upper() in ("FREE","NORMAL") and
                (len(x)==3 or (len(x)==4 and x[3].upper() in ("YES","NO")))
                for x in sections.get("OUTFALLS",[])),"Nontrivial outfall or runon dependency")
    require(not any(x[0].upper() in ("FILE","TIMESERIES","TEMPERATURE") for x in sections.get("EVAPORATION",[])),"Evaporation dependency")
    require(not any("FILE" in [v.upper() for v in x[1:]] for x in sections.get("TIMESERIES",[])),"External time series needs a pinned file contract")
    require(all(len(x)>=6 and x[4].upper()=="TIMESERIES" for x in sections.get("RAINGAGES",[])),
            "This extraction path only supports native inline rain time series")
    require(all(len(x)>=2 and (x[0].upper() not in ("NODES","LINKS","SUBCATCHMENTS") or x[1].upper() in ("ALL","NONE"))
                for x in sections.get("REPORT",[])),"Explicit report ID list not supported")
    # Optionally there may be global patterns, curves and unused snowpack
    # definitions; preserve all byte-for-byte, no parameter fitting.
    i,o,bad=adjacency(m);require(not bad,"Invalid parent link endpoints")
    outfall=outfall.upper()
    require(m["nodes"].get(outfall,{}).get("kind")=="outfalls","Unknown original outfall")
    keep=reach([outfall],{k:i[k]+o[k] for k in i})
    require(0<len(keep)<len(m["nodes"]),"No genuine smaller closed hydraulic component")
    links={k for k,e in m["links"].items() if e["from"] in keep and e["to"] in keep}
    crossing=[k for k,e in m["links"].items() if (e["from"] in keep)!=(e["to"] in keep)]
    require(not crossing,"Crossing hydraulic link")
    target,unresolved=catchment_targets(m);require(not unresolved,"Unresolved parent catchment routing")
    catches={k for k,v in target.items() if v in keep}
    require(links and catches,"Empty retained system")
    # Reject node-catch ID collision rather than guessing receiver namespace.
    require(not set(m["nodes"])&set(m["catchments"]),"Ambiguous catchment receiver namespace")
    for k in catches:
        r=m["catchments"][k]["receiver"]
        require(r in keep or r in catches,"Crossing catchment routing dependency")
    for x in sections.get("SUBAREAS",[]):
        if x[0].upper() in catches:
            require(len(x)>=7 and x[6].upper() in ("OUTLET","IMPERVIOUS","PERVIOUS"),
                    "Unreviewed subarea routing")
    return m,sections,keep,links,catches

def extract(src,out,outfall,coordinates="unknown"):
    src,out=Path(src).resolve(),Path(out).resolve()
    require(not out.exists(),"Refuse overwrite")
    m,sections,keep,links,catches=extraction_plan(src,outfall)
    def retain(section,row):
        if not row:return True
        if section in NODE_LOCAL:return row[0].upper() in keep
        if section in LINK_LOCAL:return row[0].upper() in links
        if section in CATCH_LOCAL:return row[0].upper() in catches
        return True
    lines=[];section=None
    for raw in src.read_text(encoding="utf-8-sig").splitlines(keepends=True):
        s=raw.strip()
        if s.startswith("["):
            section=s.split("]",1)[0][1:].upper()
            lines.append(raw)
        elif not s or s.startswith(";") or section is None or retain(section,tokens(raw)):
            lines.append(raw)
    out.mkdir(parents=True,exist_ok=False)
    child=out/"subworld.inp";child.write_text("".join(lines),encoding="utf-8",newline="")
    selected=model(child);selected_sections=parse_sections(child.read_text())
    require(set(selected_sections)==set(sections) and all(selected_sections[k]==[row for row in v if retain(k,row)]
                for k,v in sections.items()),"Native source records changed unexpectedly")
    for k,ids in (("nodes",keep),("links",links),("catchments",catches)):
        require(set(selected[k])==ids and all(selected[k][i]==m[k][i] for i in ids),"Physical property mismatch: "+k)
    require(selected["gages"]==m["gages"] and file_sha(src)==m["source_sha256"],"Parent input/forcing modified")
    parent,_=profile(m,coordinates);candidate,_=profile(selected,coordinates)
    receipt={"record_type":"closed_component_extraction","status":"materialized_candidate",
             "parent_inp_sha256":m["source_sha256"],"child_inp_sha256":file_sha(child),
             "parent_profile":parent,"candidate_profile":candidate,
             "retained_nodes":len(keep),"retained_links":len(links),"retained_subcatchments":len(catches),
             "crossing_hydraulic_links":0,"crossing_catchment_routes":0,
             "native_record_rows_preserved":sum(len(v) for v in selected_sections.values()),
             "removed_record_rows_by_section":{k:len(v)-len(selected_sections[k]) for k,v in sections.items() if len(v)!=len(selected_sections[k])},
             "global_sections_unchanged":sorted(GLOBAL&set(sections)),
             "boundary_policy":"retain entire weak component with original outfall(s); no new boundary",
             "scientific_acceptance":False,"world_admission":"blocked_pending_independent_physical_validation"}
    write(out/"extraction_receipt.json",receipt)
    return child,receipt,{"nodes":keep,"links":links,"catchments":catches}

def native_collect(inp,out,sample_seconds=300,selection=None):
    """Run exact INP without editing and record SI values for selected IDs."""
    from pyswmm import Simulation,Nodes,Links,Subcatchments
    inp,out=Path(inp).resolve(),Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    m=model(inp);flow_factor=FLOW_TO_CMS[m["flow_units"]]
    depth_factor=.3048 if m["flow_units"] in ("CFS","GPM","MGD") else 1.
    if selection is None:selection={k:set(m[k]) for k in ("nodes","links","catchments")}
    rpt,binfile=out/"native.rpt",out/"native.out"
    last=0.; samples={}; start_cwd=Path.cwd();maxdepth=0.;maxflow=0.;maxflood=0.
    mass_balance_api={}; maxrunoff=0.
    try:
        os.chdir(inp.parent)
        with Simulation(str(inp),str(rpt),str(binfile)) as sim:
            nodes,links,subs=Nodes(sim),Links(sim),Subcatchments(sim)
            ni={x.nodeid.upper():x.nodeid for x in nodes}
            li={x.linkid.upper():x.linkid for x in links}
            si={x.subcatchmentid.upper():x.subcatchmentid for x in subs}
            require(set(ni)==set(m["nodes"]) and set(li)==set(m["links"]) and set(si)==set(m["catchments"]),"Native inventory mismatch")
            require(selection["nodes"]<=set(ni) and selection["links"]<=set(li) and selection["catchments"]<=set(si),"Selected native inventory absent")
            def final_mass_balance():
                # PySWMM 2.1.0 invokes after_end after swmm_end and before
                # swmm_close. This is the finalized solver-native ledger.
                mass_balance_api.update(runoff_continuity_error_pct=float(sim.runoff_error),
                                        routing_continuity_error_pct=float(sim.flow_routing_error))
            sim.add_after_end(final_mass_balance)
            sim.step_advance(sample_seconds);sim.start()
            start=sim.start_time;horizon=(sim.end_time-start).total_seconds()
            require(0<horizon<=86400*2,"Pilot horizon limited to two days")
            for _ in sim:
                t=(sim.current_time-start).total_seconds()
                if t<=last:continue
                last=t
                d={k:float(nodes[ni[k]].depth)*depth_factor for k in sorted(selection["nodes"])}
                f={k:float(links[li[k]].flow)*flow_factor for k in sorted(selection["links"])}
                flood={k:float(nodes[ni[k]].flooding)*flow_factor for k in sorted(selection["nodes"])}
                runoff={k:float(subs[si[k]].runoff)*flow_factor for k in sorted(selection["catchments"])}
                require(all(math.isfinite(v) for row in (d,f,flood,runoff) for v in row.values()),"Nonfinite native state")
                require(min(d.values(),default=0)>=-1e-8,"Negative depth")
                samples[t]={"depth_m":d,"flow_m3s":f,"flooding_m3s":flood,"runoff_m3s":runoff}
                maxdepth=max(maxdepth,max(d.values(),default=0));maxflow=max(maxflow,max(map(abs,f.values()),default=0));maxflood=max(maxflood,max(flood.values(),default=0));maxrunoff=max(maxrunoff,max(runoff.values(),default=0))
    finally:os.chdir(start_cwd)
    require(len(samples)>0 and horizon-sample_seconds-1<=last<=horizon+1,"Incomplete native horizon")
    require(file_sha(inp)==m["source_sha256"],"Input changed during native run")
    diag=report_diagnostics(rpt.read_text(errors="replace"))
    report_values={k:diag[k] for k in ("runoff_continuity_error_pct","routing_continuity_error_pct")}
    # Report parser may miss a table; preserve missing status and independently
    # record the finalized SWMM API values. Never set missing values to zero.
    continuity={k:mass_balance_api.get(k) for k in report_values}
    continuity={k:v if v is not None and math.isfinite(v) else None for k,v in continuity.items()}
    consistent=all(rv is None or (continuity[k] is not None and abs(rv-continuity[k])<=.0011)
                   for k,rv in report_values.items())
    passed=not diag["error_lines"] and consistent and all(v is not None and abs(v)<=5 for v in continuity.values())
    continuity_lines=[line.strip() for line in rpt.read_text(errors="replace").splitlines()
                      if re.search(r"Runoff Quantity Continuity|Flow Routing Continuity|Continuity Error\s*\(%\)",line,re.I)]
    result={"status":"passed_engineering_native" if passed else "failed_engineering_native_gate",
            "input_sha256":file_sha(inp),"report_sha256":file_sha(rpt),"horizon_seconds":horizon,
            "last_observed_seconds":last,"observed_steps":len(samples),"sample_seconds":sample_seconds,
            "selected_node_count":len(selection["nodes"]),"selected_link_count":len(selection["links"]),
            "selected_catchment_count":len(selection["catchments"]),"max_depth_m":maxdepth,
            "max_abs_link_flow_m3s":maxflow,"max_node_flooding_m3s":maxflood,"max_subcatchment_runoff_m3s":maxrunoff,**continuity,
            "mass_balance_api":"PySWMM 2.1.0 after_end, finalized solver ledger",
            "mass_balance_report_values":report_values,
            "report_and_api_consistent_where_available":consistent,
            "report_missing_mass_balance_fields":[k for k,v in report_values.items() if v is None],
            "report_continuity_heading_and_error_lines":continuity_lines,
            "native_warning_count":len(diag["warning_lines"]),"native_error_count":len(diag["error_lines"]),
            "no_nodes_flooded_reported":diag["no_nodes_flooded_reported"],
            "scope":"sampled native response, not calibration or independent observed-data validity"}
    write(out/"native_summary.json",result)
    return result,samples

def native_summary(inp,out,sample_seconds=300):
    return native_collect(inp,out,sample_seconds)[0]

def paired_response(parent,child,out,ids,sample_seconds=300):
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    a,ta=native_collect(parent,out/"parent",sample_seconds,ids)
    b,tb=native_collect(child,out/"child",sample_seconds,ids)
    shared=sorted(set(ta)&set(tb));same_time=set(ta)==set(tb)
    peaks={};rmse={};counts={}
    for kind in ("depth_m","flow_m3s","flooding_m3s","runoff_m3s"):
        diffs=[]
        for t in shared:
            require(set(ta[t][kind])==set(tb[t][kind]),"Response ID mismatch")
            diffs.extend(abs(v-tb[t][kind][k]) for k,v in ta[t][kind].items())
        peaks[kind]=max(diffs) if diffs else None
        rmse[kind]=math.sqrt(sum(d*d for d in diffs)/len(diffs)) if diffs else None
        counts[kind]=len(diffs)
    # A strict numerical screening tolerance, not a scientific equivalence standard.
    tolerances={"depth_m":1e-4,"flow_m3s":1e-4,"flooding_m3s":1e-4,"runoff_m3s":1e-4}
    ok=(a["status"]==b["status"]=="passed_engineering_native" and same_time and bool(shared) and
        all(peaks[k] is not None and peaks[k]<=v for k,v in tolerances.items()))
    receipt={"status":"passed_sampled_equivalence_screen" if ok else "review_required",
             "parent_native":a,"child_native":b,"shared_sample_count":len(shared),"identical_sample_times":same_time,
             "max_abs_difference":peaks,"rmse":rmse,"compared_scalar_counts":counts,"screen_tolerances":tolerances,
             "tolerance_scope":"pilot numeric diagnostic only; global adaptive time step may change after extraction",
             "scientific_acceptance":False}
    write(out/"pair_receipt.json",receipt)
    return receipt

def run(source,out,outfall,coordinates):
    source,out=Path(source).resolve(),Path(out).resolve()
    child,receipt,ids=extract(source,out,outfall,coordinates)
    result={"record_type":"reference_component_native_experiment","extraction":receipt,
            "event_results":[],"status":"running","scientific_acceptance":False,
            "world_admission":"blocked_pending_independent_physical_validation"}
    write(out/"experiment_receipt.json",result)
    try:
        result["event_results"].append({"event":"original",**paired_response(source,child,out/"pair-original",ids)})
    except Exception as exc:
        result["event_results"].append({"event":"original","status":"failed","reason":str(exc)[:500]})
    from .world_native_stress import forcing_variant,EVENTS
    for name,intensity in EVENTS.items():
        try:
            p=out/("variants-"+name);p.mkdir()
            pa,ca=p/"parent.inp",p/"child.inp"
            pa.write_text(forcing_variant(source.read_text(encoding="utf-8-sig"),intensity))
            ca.write_text(forcing_variant(child.read_text(encoding="utf-8-sig"),intensity))
            # Only declared forcing and clock changes; verify common retained
            # object semantics and unchanged rain definitions between variants.
            am,bm=model(pa),model(ca)
            for k in ("nodes","links","catchments"):
                require(all(am[k][i]==bm[k][i] for i in ids[k]),"Variant physical mismatch")
            sa,sb=parse_sections(pa.read_text()),parse_sections(ca.read_text())
            require(all(sa[k]==sb[k] for k in ("OPTIONS","RAINGAGES","TIMESERIES")),"Variant forcing mismatch")
            result["event_results"].append({"event":name,"peak_intensity_mm_h":intensity,
                **paired_response(pa,ca,out/("pair-"+name),ids)})
        except Exception as exc:
            result["event_results"].append({"event":name,"status":"failed","reason":str(exc)[:500]})
    result["status"]="passed_sampled_equivalence_screen" if all(x["status"]=="passed_sampled_equivalence_screen" for x in result["event_results"]) else "review_required"
    write(out/"experiment_receipt.json",result)
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument("--inp",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--outfall",required=True)
    p.add_argument("--coordinates",choices=("unknown","projected_m","schematic"),default="unknown")
    a=p.parse_args();r=run(a.inp,a.out,a.outfall,a.coordinates)
    print(json.dumps({"status":r["status"],"counts":{k:r["extraction"][k] for k in ("retained_nodes","retained_links","retained_subcatchments","crossing_hydraulic_links")},"event_results":r["event_results"]},allow_nan=False))
    # Review-required numerical results are valid diagnostics, not an admission.
    require(all(x["status"]!="failed" for x in r["event_results"]),"One or more native pairs failed")
if __name__=="__main__":main()
