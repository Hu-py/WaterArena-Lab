"""W8.8--W8.10: diagnose nonfinite hydrology and validate a fixed candidate.

Only synthetic SWMManywhere output is eligible for parameter perturbations.
Original file and forcing are pinned, parameter variants are distinct models,
and all failures are retained. No calibration or scientific approval.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
from .world_validity import model,profile,parse_sections,file_sha,require,write
from .reference_subworld import native_collect
from .world_native_stress import forcing_variant,EVENTS

# Explicit uncalibrated illustrative values for a controlled sensitivity experiment,
# not inferred London/Andorra soil, surfaces or design standards.
SURFACE=(.015,.20,1.5,4.,25.) # n_imperv, n_perv, depression mm, pct zero-storage
HORTON=(25.,5.,4.,7.,0.) # mm/h, mm/h, 1/h, days, unlimited total cap
VARIANTS={"baseline":(),"roughness":("roughness",),"depression":("depression",),
          "infiltration":("infiltration",),"no_placeholder_snow":("snow",),
          "combined":("roughness","depression","infiltration","snow")}
SNOW_TEMPLATE={
    "PLOWABLE":[.001,.001,32.,.10,0.,0.,0.],
    "IMPERVIOUS":[.001,.001,32.,.10,0.,0.,0.],
    "PERVIOUS":[.001,.001,32.,.10,0.,0.,0.],
    "REMOVAL":[1.,0.,0.,0.,0.,0.]
}
def finite(v):
    return v if math.isfinite(v) else None

def number(x):
    return float(x)

def indexed(rows):
    d={}
    for x in rows:
        k=x[0].upper()
        require(k not in d,"Duplicate hydrology row")
        d[k]=x
    return d

def opts(s):
    return {r[0].upper():r[1].upper() for r in s.get("OPTIONS",[]) if len(r)>=2}

def audit(inp,coordinates="projected_m"):
    """Distinct hard invalidities, scope-specific review flags, and joint loads."""
    m=model(inp);s=parse_sections(Path(inp).read_text(encoding="utf-8-sig"))
    structural,_=profile(m,coordinates,35)
    sub=indexed(s.get("SUBCATCHMENTS",[]));sa=indexed(s.get("SUBAREAS",[]));inf=indexed(s.get("INFILTRATION",[]))
    options=opts(s);hard=Counter();flags=Counter();rows=[]
    require(options.get("FLOW_UNITS") in {"CMS","LPS","MLD"},"Hydrology audit first version SI only")
    require(options.get("INFILTRATION") in {"HORTON","MODIFIED_HORTON"},"Unreviewed infiltration method")
    hard["missing_subareas"]=len(set(sub)-set(sa));hard["missing_infiltration"]=len(set(sub)-set(inf))
    hard["orphan_subareas"]=len(set(sa)-set(sub));hard["orphan_infiltration"]=len(set(inf)-set(sub))
    for k,x in sub.items():
        a,imp,w,sl=map(number,x[3:7]);p=imp/100
        hard["nonpositive_area"]+=int(not math.isfinite(a) or a<=0)
        hard["invalid_impervious_fraction"]+=int(not math.isfinite(p) or not 0<=p<=1)
        hard["nonpositive_width"]+=int(not math.isfinite(w) or w<=0)
        hard["invalid_slope"]+=int(not math.isfinite(sl) or sl<0)
        if k not in sa or k not in inf:continue
        y,z=sa[k],inf[k]
        require(len(y)>=7 and len(z)>=5,"Truncated hydrology row")
        ni,np,di,dp,zero=map(number,y[1:6])
        h=list(map(number,z[1:6]));h=h+[0.]*(5-len(h))
        fmax,fmin,decay,drydays,totalcap=h
        hard["invalid_surface_parameters"]+=int(not all(math.isfinite(v) and v>=0 for v in (ni,np,di,dp)) or not math.isfinite(zero) or not 0<=zero<=100)
        hard["invalid_horton_parameters"]+=int(not all(math.isfinite(v) and v>=0 for v in h) or fmax<fmin)
        flags["zero_impervious_n"]+=int(p>0 and ni==0)
        flags["zero_pervious_n"]+=int(p<1 and np==0)
        flags["zero_depression_both"]+=int(di==dp==0)
        flags["zero_horton_rates_pervious"]+=int(p<1 and fmax==fmin==0)
        flags["zero_horton_drying_days_pervious"]+=int(p<1 and drydays==0)
        flags["placeholder_snowpack"]+=int(len(x)>8 and x[8].upper()=="EMPTY")
        flags["flat_catchment"]+=int(sl==0)
        if len(x)>8 and x[8].upper() not in ("EMPTY","*","NONE","0"):flags["other_snowpack"]+=1
        if not all(math.isfinite(v) for v in (a,p,w,sl,ni,np,di,dp,*h)) or a<=0 or w<=0:continue
        # Joint screening indicators, not universal pass thresholds.
        # Area [ha] -> m2; mm/h -> m/s. Depression storage m3.
        rows.append({"area_m2":a*1e4,"effective_width_m":w,
                     "characteristic_flow_path_m":a*1e4/w,
                     "impervious_area_m2":a*1e4*p,
                     "pervious_area_m2":a*1e4*(1-p),
                     "surface_depression_volume_m3":a*10*(p*(1-zero/100)*di+(1-p)*dp),
                     "initial_infiltration_capacity_m3s":a*1e4*(1-p)*fmax/3.6e6,
                     "impervious_rainfall_load_35mmh_m3s":a*1e4*p*35/3.6e6})
    def summary(key):
        from .world_validity import quantiles
        return quantiles([r[key] for r in rows])
    joint={k:summary(k) for k in rows[0]} if rows else {}
    hard={k:v for k,v in hard.items() if v};flags={k:v for k,v in flags.items() if v}
    return {"input_sha256":file_sha(inp),"catchment_count":len(sub),"structural":structural,
            "hard_failures":hard,"review_flags":flags,"joint_distributions":joint,
            "joint_scope":"surface/soil/rainfall load indicators; no site design thresholds or calibration",
            "status":"rejected" if hard or structural["structural_status"]=="rejected" else "review_required" if flags else "passed_parameter_screen",
            "scientific_acceptance":False}

def diagnostic_variant(text,variant):
    """Change exactly named template-default fields; never alter a real import."""
    require(variant in VARIANTS,"Unregistered sensitivity variant")
    chosen=set(VARIANTS[variant]);s=parse_sections(text)
    require(opts(s).get("INFILTRATION")=="HORTON","Expected upstream Horton template")
    require(opts(s).get("FLOW_UNITS") in {"CMS","LPS","MLD"},"Expected SI units")
    require(not any(s.get(k) for k in ("FILES","CONTROLS","DWF","INFLOWS","RDII","TEMPERATURE","AQUIFERS","GROUNDWATER","LID_USAGE","POLLUTANTS")),"Unreviewed physical dependencies")
    # Detaching a template placeholder is an explicit rain-only hypothesis,
    # not a repair permitted on imported real models.
    if "snow" in chosen:
        snow=s.get("SNOWPACKS",[])
        require(len(snow)==4 and all(x[0].upper()=="EMPTY" and x[1].upper() in SNOW_TEMPLATE and list(map(float,x[2:]))==SNOW_TEMPLATE[x[1].upper()] for x in snow),
                "Snowpack is not the exact zero-initial-storage upstream template")
        require(all(len(x)>8 and x[8].upper()=="EMPTY" for x in s.get("SUBCATCHMENTS",[])),"Unexpected snowpack assignment")
    changed=Counter();result=[];sec=None
    for line in text.splitlines(keepends=True):
        t=line.strip()
        if t.startswith("["):
            sec=t.split("]",1)[0][1:].upper();result.append(line);continue
        if not t or t.startswith(";"):result.append(line);continue
        row=t.split(";",1)[0].split()
        if sec=="SUBAREAS" and chosen&{"roughness","depression"}:
            require(len(row)>=7 and all(float(row[i])==0 for i in range(1,6)),"Not the exact zero surface defaults")
            if "roughness" in chosen:
                row[1:3]=map(str,SURFACE[:2]);changed["roughness_rows"]+=1
            if "depression" in chosen:
                row[3:6]=map(str,SURFACE[2:]);changed["depression_rows"]+=1
            result.append(" ".join(row)+"\n")
        elif sec=="INFILTRATION" and "infiltration" in chosen:
            require(len(row)>=5 and all(float(v)==0 for v in row[1:]),"Not zero Horton template")
            result.append(" ".join([row[0],*map(str,HORTON)])+"\n");changed["infiltration_rows"]+=1
        elif sec=="SUBCATCHMENTS" and "snow" in chosen:
            result.append(" ".join(row[:8]+row[9:])+"\n");changed["snow_assignments_detached"]+=1
        else:result.append(line)
    out="".join(result);new=parse_sections(out)
    allowed=set()
    if chosen&{"roughness","depression"}:allowed.add("SUBAREAS")
    if "infiltration" in chosen:allowed.add("INFILTRATION")
    if "snow" in chosen:allowed.add("SUBCATCHMENTS")
    require(set(s)==set(new) and all(s[k]==new[k] for k in s if k not in allowed),"Unexpected process/forcing mutation")
    if "snow" in chosen:
        require([x[:8] for x in s["SUBCATCHMENTS"]]==[x[:8] for x in new["SUBCATCHMENTS"]],"Catchment geometry modified")
    return out,dict(changed)

ROW=re.compile(r"^\s*([A-Za-z][A-Za-z /()%-]*?)\s*\.{2,}\s*(.*?)\s*$")
def runoff_ledger(report):
    """Preserve named RPT mass balance terms, including actual nonfinite tokens."""
    rows={};active=False
    for line in report.splitlines():
        t=line.strip()
        if t.startswith("Runoff Quantity Continuity"):active=True;continue
        if not active:continue
        if t.startswith(("Flow Routing Continuity","Groundwater Continuity","Runoff Quality Continuity")):break
        if t.startswith("***") and rows:break
        m=ROW.match(t)
        if not m:continue
        vals=[]
        for token in m.group(2).split():
            try:
                v=float(token);vals.append({"value":finite(v),"token":token})
            except ValueError:pass
        if vals:rows[m.group(1).strip()]=vals
    return {"terms":rows,"nonfinite_terms":[k for k,v in rows.items() if any(x["value"] is None for x in v)],
            "source":"native RPT; rounded values and tokens, not reconstructed ledger"}

def physical_response(inp,out,sample=300):
    """Use native mass balance + sampled flow/depth/capacity indicators.
    Flooding/surcharge is a task outcome, not automatically a bad World."""
    from pyswmm import Simulation,Nodes,Links,Subcatchments
    from .reference_subworld import FLOW_TO_CMS
    from .swmm_tools import report_diagnostics
    inp,out=Path(inp).resolve(),Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    m=model(inp);factor=FLOW_TO_CMS[m["flow_units"]];source_sha=file_sha(inp)
    require(m["flow_units"] in ("CMS","LPS","MLD"),"SI-only pilot")
    api={};rpt=out/"native.rpt";output=out/"native.out";start_cwd=Path.cwd()
    last=0.;steps=0;horizon=0.;peakdepth=peakflow=peakflood=peakrunoff=0.
    full=set();surcharge=set();floodnodes=set();flowratios={};depthratios={};terminal_volume=0.;flood_volume=0.
    prev_out=prev_flood=0.; terminal={k for k,e in m["links"].items() if m["nodes"][e["to"]]["kind"]=="outfalls"}
    try:
        os.chdir(inp.parent)
        with Simulation(str(inp),str(rpt),str(output)) as sim:
            ns,ls,ss=Nodes(sim),Links(sim),Subcatchments(sim)
            ni={x.nodeid.upper():x.nodeid for x in ns};li={x.linkid.upper():x.linkid for x in ls};si={x.subcatchmentid.upper():x.subcatchmentid for x in ss}
            require(set(ni)==set(m["nodes"]) and set(li)==set(m["links"]) and set(si)==set(m["catchments"]),"Native inventory mismatch")
            def close():
                api.update(runoff=float(sim.runoff_error),routing=float(sim.flow_routing_error))
            sim.add_after_end(close);sim.step_advance(sample);sim.start()
            start=sim.start_time;horizon=(sim.end_time-start).total_seconds()
            require(0<horizon<=172800,"Unreviewed native horizon")
            for _ in sim:
                t=(sim.current_time-start).total_seconds()
                if t<=last:continue
                outflow=floodsum=0.
                for k,n in ni.items():
                    node=ns[n];d=float(node.depth);f=float(node.flooding)*factor
                    require(math.isfinite(d) and math.isfinite(f) and d>=-1e-8,"Invalid native node state")
                    peakdepth=max(peakdepth,d);peakflood=max(peakflood,f);floodsum+=max(f,0.)
                    if f>1e-9:floodnodes.add(k)
                    # Full depth is a native geometric indicator; outfalls excluded.
                    if m["nodes"][k]["kind"]!="outfalls":
                        fd=float(node.full_depth)
                        if math.isfinite(fd) and fd>0 and d>fd+1e-6:surcharge.add(k)
                for k,n in li.items():
                    link=ls[n];q=float(link.flow)*factor;d=float(link.depth)
                    require(math.isfinite(q) and math.isfinite(d),"Invalid native link state")
                    peakflow=max(peakflow,abs(q));e=m["links"][k]
                    if k in terminal:outflow+=max(0.,q)
                    if e.get("diameter_m") and e["diameter_m"]>0:
                        ratio=d/e["diameter_m"];depthratios[k]=max(depthratios.get(k,0.),ratio)
                        if ratio>=.99:full.add(k)
                    if e.get("full_flow_m3s") and e["full_flow_m3s"]>0:
                        flowratios[k]=max(flowratios.get(k,0.),abs(q)/e["full_flow_m3s"])
                for n in si.values():
                    q=float(ss[n].runoff)*factor
                    require(math.isfinite(q),"Nonfinite sampled runoff");peakrunoff=max(peakrunoff,q)
                # No endpoint at t=0, no extrapolation to unsampled end.
                if steps:
                    terminal_volume+=(prev_out+outflow)/2*(t-last)
                    flood_volume+=(prev_flood+floodsum)/2*(t-last)
                prev_out,prev_flood=outflow,floodsum;last=t;steps+=1
    finally:os.chdir(start_cwd)
    require(steps>0 and horizon-sample-1<=last<=horizon+1 and file_sha(inp)==source_sha,"Incomplete horizon or mutated INP")
    text=rpt.read_text(errors="replace");diag=report_diagnostics(text);ledger=runoff_ledger(text)
    runoff=finite(api["runoff"]);routing=finite(api["routing"])
    rep={"runoff":diag["runoff_continuity_error_pct"],"routing":diag["routing_continuity_error_pct"]}
    consistent=all(rep[k] is None or (finite(api[k]) is not None and abs(rep[k]-api[k])<=.0011) for k in rep)
    ok=runoff is not None and routing is not None and abs(runoff)<=5 and abs(routing)<=5 and consistent and not diag["error_lines"] and not ledger["nonfinite_terms"]
    r={"input_sha256":source_sha,"report_sha256":file_sha(rpt),"status":"passed_engineering_native" if ok else "failed_engineering_native_gate",
       "runoff_continuity_error_pct":runoff,"routing_continuity_error_pct":routing,"report_api_consistency":consistent,
       "runoff_ledger":ledger,"native_error_count":len(diag["error_lines"]),"native_warning_count":len(diag["warning_lines"]),
       "sample_seconds":sample,"observed_steps":steps,"last_observed_seconds":last,"horizon_seconds":horizon,
       "peak_depth_m":peakdepth,"peak_abs_link_flow_m3s":peakflow,"peak_node_flooding_m3s":peakflood,"peak_subcatchment_runoff_m3s":peakrunoff,
       "full_circular_pipe_count":len(full),"circular_pipe_depth_screen_count":len(depthratios),"max_depth_to_diameter":max(depthratios.values(),default=None),
       "conduits_above_manning_full_flow_count":sum(v>1 for v in flowratios.values()),"manning_capacity_screen_count":len(flowratios),
       "max_abs_flow_to_manning_full_flow":max(flowratios.values(),default=None),
       "surcharged_node_count":len(surcharge),"flooded_node_count":len(floodnodes),
       "sampled_positive_terminal_volume_m3":terminal_volume,"sampled_node_flood_volume_m3":flood_volume,
       "volume_scope":"trapezoid between actual observed samples only; not exact native volume",
       "capacity_scope":"diagnostic sampled circular-pipe depth and Manning full-flow ratios, not design standard; flood/surcharge not automatic rejection"}
    write(out/"native_summary.json",r);return r

def run(inp,source_receipt,out):
    inp,out=Path(inp).resolve(),Path(out).resolve();source=json.loads(Path(source_receipt).read_text())
    require(source["record_type"]=="w8_offline_swmmanywhere_receipt" and source["status"]=="upstream_execution_completed"
            and source["geometry_mode"]=="reconciled" and source["generated_inp_sha256"]==file_sha(inp),"Not an exact reconciled upstream synthetic candidate")
    out.mkdir(parents=True,exist_ok=False);text=inp.read_text(encoding="utf-8-sig")
    baseline_hash=file_sha(inp)
    state={"record_type":"w8_hydrology_diagnosis","site":source["site"],"source_inp_sha256":baseline_hash,
           "source_receipt_sha256":file_sha(source_receipt),"scope":"controlled uncalibrated synthetic variants; not actual site parameters",
           "parameter_assumptions":{"surface":list(SURFACE),"horton":list(HORTON),"placeholder_snow":"detached only in explicit diagnostic variants"},
           "baseline_parameter_audit":audit(inp),"variants":[],"stress":[],"status":"running","scientific_acceptance":False,
           "world_admission":"blocked_pending_independent_physical_validation"}
    write(out/"receipt.json",state)
    combined=None
    for name in VARIANTS:
        row={"variant":name}
        try:
            v,changes=diagnostic_variant(text,name);folder=out/name;folder.mkdir()
            # Source rainfall path is absolute in generated file; preserve it.
            p=folder/"variant.inp";p.write_text(v)
            raw,new=model(inp),model(p)
            require(all(raw[k]==new[k] for k in ("nodes","links","coordinates","catchments","gages")),"Hydrology perturbation changed geometry")
            row.update(changes=changes,audit=audit(p),native=physical_response(p,folder/"native"))
            row["status"]=row["native"]["status"]
            if name=="combined":combined=p
        except Exception as e:row.update(status="execution_failed",reason=type(e).__name__+": "+str(e)[:400])
        state["variants"].append(row);write(out/"receipt.json",state)
    if combined is not None:
        for name,intensity in EVENTS.items():
            row={"event":name,"peak_intensity_mm_h":intensity}
            try:
                folder=out/("stress-"+name);folder.mkdir()
                p=folder/"variant.inp";p.write_text(forcing_variant(combined.read_text(),intensity))
                a,b=model(combined),model(p)
                require(all(a[k]==b[k] for k in ("nodes","links","coordinates","catchments","gages")),"Stress changed World geometry")
                from .world_native_stress import OPTION_VALUES
                def physical_sections(path):
                    s=parse_sections(path.read_text())
                    s={k:v for k,v in s.items() if k not in ("RAINGAGES","TIMESERIES")}
                    s["OPTIONS"]=[r for r in s["OPTIONS"] if r[0].upper() not in OPTION_VALUES]
                    return s
                fixed=physical_sections(combined)
                require(fixed==physical_sections(p),"Stress changed fixed native physics")
                def digest(value):
                    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
                row.update(fixed_world_inp_sha256=file_sha(combined),physical_sections_sha256=digest(fixed),
                           forcing_contract_sha256=digest({k:v for k,v in parse_sections(p.read_text()).items() if k in ("OPTIONS","RAINGAGES","TIMESERIES")}),
                           fixed_physics_verified=True,native=physical_response(p,folder/"native",sample=30))
                row["status"]=row["native"]["status"]
            except Exception as e:row.update(status="execution_failed",reason=type(e).__name__+": "+str(e)[:400])
            state["stress"].append(row);write(out/"receipt.json",state)
    require(file_sha(inp)==baseline_hash,"Source changed")
    state["status"]="diagnostics_completed" if len(state["variants"])==len(VARIANTS) and len(state["stress"])==len(EVENTS) and all(x["status"]!="execution_failed" for x in state["variants"]+state["stress"]) else "diagnostics_incomplete"
    state["multi_event_engineering_gate"]="passed" if len(state["stress"])==len(EVENTS) and all(x["status"]=="passed_engineering_native" for x in state["stress"]) else "failed_or_blocked"
    write(out/"receipt.json",state)
    return state

def main():
    p=argparse.ArgumentParser();p.add_argument("--inp",type=Path,required=True);p.add_argument("--source-receipt",type=Path,required=True);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();r=run(a.inp,a.source_receipt,a.out)
    # Emit compact diagnostic summary for audit without leaking native data.
    def compact(row):
        n=row.get("native",{});return {**{k:row.get(k) for k in ("variant","event","status","reason") if k in row},
          **{k:n.get(k) for k in ("runoff_continuity_error_pct","routing_continuity_error_pct","peak_depth_m","peak_abs_link_flow_m3s","full_circular_pipe_count","surcharged_node_count","flooded_node_count")},
          "nonfinite_terms":n.get("runoff_ledger",{}).get("nonfinite_terms")}
    print(json.dumps({"site":r["site"],"status":r["status"],"parameter_hard":r["baseline_parameter_audit"]["hard_failures"],
       "parameter_flags":r["baseline_parameter_audit"]["review_flags"],"variants":[compact(x) for x in r["variants"]],"stress":[compact(x) for x in r["stress"]],
       "multi_event_engineering_gate":r["multi_event_engineering_gate"]},allow_nan=False))
    require(r["status"]=="diagnostics_completed","Incomplete diagnostic runs")
if __name__=="__main__":main()
