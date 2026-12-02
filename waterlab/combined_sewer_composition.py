"""W8.15: explicit, evidence-bound composition of a generated rain-only INP.

This restricted native compiler never guesses wastewater loads, locations,
dimensions or receiving/treatment boundaries. It cannot certify a site.
Existing rain-only physics is preserved except explicitly mapped terminal
conduit endpoints. Unsupported configurations fail closed.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from .world_validity import (parse_sections,model,profile,require,file_sha,
                             adjacency,reach,catchment_targets,write)

VERSION="0.1.0"
EVIDENCE_ROLES={"wastewater_load","facility_design","receiving_boundary","treatment_boundary"}
def positive(x,label,allow_zero=False):
    require(type(x) in (int,float) and math.isfinite(x) and (x>=0 if allow_zero else x>0), "Invalid "+label)
    return x
def numeric(x,label):
    require(type(x) in (int,float) and math.isfinite(x),"Invalid "+label)
    return x
def fmt(x):
    return format(x,".12g")
def source_checks(plan,evidence_dir):
    scope=plan["scope"]
    require(scope in ("synthetic_engineering_fixture","independent_design_candidate"),"Unknown design scope")
    refs=plan["sources"]
    require(set(refs)==EVIDENCE_ROLES,"Missing explicit wastewater, facility or boundary evidence role")
    for role,ref in refs.items():
        require(isinstance(ref,dict) and isinstance(ref.get("description"),str) and ref["description"].strip(),"Missing source description")
        if scope=="synthetic_engineering_fixture":
            require(ref.get("origin")=="synthetic_assumption","Fixture must label assumed parameters")
        else:
            require(ref.get("origin")=="independent_design_evidence","No archive parameter/response transfer or synthetic substitution")
            require(evidence_dir is not None,"Evidence directory required")
            root=Path(evidence_dir).resolve()
            p=(root/ref["file"]).resolve()
            require(root in p.parents and p.is_file() and file_sha(p)==ref["sha256"],"Missing or changed evidence file: "+role)
    return scope

def rewrite(text,replace,adds):
    """Keep untouched raw sections (including quoted external paths) intact."""
    headers=list(re.finditer(r"(?m)^[ \t]*\[([A-Za-z0-9_]+)\][ \t]*(?:;[^\r\n]*)?\r?$",text))
    require(bool(headers),"No INP sections")
    parts=[text[:headers[0].start()]];seen=set();changed=set()
    for i,h in enumerate(headers):
        k=h.group(1).upper()
        require(k not in seen,"Repeated native section not supported: "+k)
        seen.add(k)
        body=text[h.start():headers[i+1].start() if i+1<len(headers) else len(text)]
        if k=="CONDUITS":
            lines=body.splitlines(keepends=True)
            for j,line in enumerate(lines[1:],1):
                rows=parse_sections("[CONDUITS]\n"+line).get("CONDUITS",[])
                if rows and rows[0][0].upper() in replace:
                    row=rows[0];key=row[0].upper()
                    require(key not in changed,"Duplicate terminal")
                    row[2]=replace[key];changed.add(key)
                    lines[j]=" ".join(row)+"\n"
            body="".join(lines)
        if adds.get(k):body=body.rstrip("\r\n")+"\n"+"\n".join(adds[k])+"\n\n"
        parts.append(body)
    require(changed==set(replace),"Unresolved terminal rewrite")
    for k,rows in adds.items():
        if k not in seen and rows:parts.append("\n["+k+"]\n"+"\n".join(rows)+"\n")
    return "".join(parts)

def inventory(path):
    s=parse_sections(Path(path).read_text(encoding="utf-8-sig"))
    m=model(path)
    return {"sha256":m["source_sha256"],"flow_units":m["flow_units"],"routing":m["routing"],
            "dry_weather_flow_rows":sum(len(v)>1 and v[1].upper()=="FLOW" for v in s.get("DWF",[])),
            "pattern_ids":sorted({x[0].upper() for x in s.get("PATTERNS",[])}),
            "facility_counts":{k:len(s.get(k,[])) for k in ("STORAGE","WEIRS","ORIFICES","PUMPS","OUTFALLS")},
            "outfall_boundary_types":{x[0].upper():x[2].upper() for x in s.get("OUTFALLS",[]) if len(x)>2},
            "boundary_roles":"not inferred from native syntax; needs independent binding"}

def compile_candidate(base,plan,out,evidence_dir=None):
    base,out=Path(base).resolve(),Path(out).resolve()
    require(out!=base and not out.exists(),"Refuse overwrite")
    require(plan["source_inp_sha256"]==file_sha(base),"Base INP pin mismatch")
    scope=source_checks(plan,evidence_dir)
    text=base.read_text(encoding="utf-8-sig");s=parse_sections(text);m=model(base)
    opts={r[0].upper():r[1].upper() for r in s["OPTIONS"] if len(r)>1}
    require(m["flow_units"]=="CMS" and m["routing"]=="DYNWAVE" and opts.get("LINK_OFFSETS","DEPTH")=="DEPTH",
            "Pilot supports CMS/DYNWAVE/depth offsets only")
    require(not any(s.get(k) for k in ("DWF","INFLOWS","PATTERNS","CONTROLS","DIVIDERS","PUMPS","ORIFICES","WEIRS","OUTLETS","TREATMENT","POLLUTANTS")),
            "Base must be unregulated rain-only gravity system; other cases need a reviewed compiler")
    bp,_=profile(m,"projected_m")
    require(not bp["hard_failures"],"Base structural gate failed")
    require(set(m["nodes"])<=set(m["coordinates"]),"Missing projected node coordinates")
    outfalls={k for k,v in m["nodes"].items() if v["kind"]=="outfalls"}
    facilities=plan["facilities"]
    require(isinstance(facilities,list) and len(facilities)==len(outfalls) and
            {f["receiving_outfall"].upper() for f in facilities}==outfalls,
            "Every original outfall must have exactly one explicit receiving-boundary design; no automatic relabel")
    inc,adj,_=adjacency(m)
    ids=set(m["nodes"])|set(m["links"])|{r[0].upper() for k in ("CURVES","TIMESERIES","PATTERNS","SUBCATCHMENTS","RAINGAGES") for r in s.get(k,[])}
    adds={};replace={};bindings=[];positions=dict(m["coordinates"])
    def add(k,*rows):adds.setdefault(k,[]).extend(rows)
    def reserve(k):
        require(k not in ids,"Generated ID collision: "+k);ids.add(k);return k
    def node(k,v,section):
        z=numeric(v["invert_m"],"invert elevation");xy=(numeric(v["x_m"],"x"),numeric(v["y_m"],"y"))
        require(xy not in positions.values(),"Coincident generated node coordinate")
        positions[k]=xy;add("COORDINATES",f"{k} {fmt(xy[0])} {fmt(xy[1])}")
        if section=="JUNCTIONS":
            d=positive(v["max_depth_m"],"junction max depth");add(section,f"{k} {fmt(z)} {fmt(d)} 0 0 0")
        elif section=="STORAGE":
            d=positive(v["max_depth_m"],"chamber depth");area=positive(v["area_m2"],"chamber area");curve=reserve(k+"_A")
            add(section,f"{k} {fmt(z)} {fmt(d)} 0 TABULAR {curve} 0 0 0")
            add("CURVES",f"{curve} STORAGE 0 {fmt(area)}",f"{curve} {fmt(d)} {fmt(area)}")
        else:
            mode=v["mode"];require(mode in ("FREE","FIXED"),"Treatment boundary needs explicit supported stage mode")
            if mode=="FIXED":
                stage=numeric(v["stage_m"],"treatment stage")
                require(stage>=z,"Stage below invert")
                stage_field=" "+fmt(stage)
            else:
                require("stage_m" not in v,"FREE boundary must not hide a fixed stage");stage_field=""
            add(section,f"{k} {fmt(z)} {mode}{stage_field} NO")
    def pipe(k,a,b,v):
        length=positive(v["length_m"],"pipe length");d=positive(v["diameter_m"],"pipe diameter");n=positive(v["roughness"],"pipe roughness")
        chord=math.dist(positions[a],positions[b]);require(chord>0 and length+max(.1,.01*chord)>=chord,"New pipe shorter than chord")
        add("CONDUITS",f"{k} {a} {b} {fmt(length)} {fmt(n)} 0 0 0")
        add("XSECTIONS",f"{k} CIRCULAR {fmt(d)} 0 0 0 1")
    dwf=plan["dry_weather"]
    require(isinstance(dwf,list) and bool(dwf),"Missing positive wastewater loads")
    dnodes=set()
    for i,d in enumerate(dwf,1):
        k=d["node"].upper();require(k not in dnodes and k in m["nodes"] and m["nodes"][k]["kind"]=="junctions","Invalid/duplicate wastewater source node")
        dnodes.add(k);q=positive(d["mean_m3s"],"mean wastewater flow")
        factors=d["hourly_factors"]
        require(len(factors)==24 and all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in factors)
                and abs(sum(factors)/24-1)<1e-6,"DWF hourly factors must be finite, nonnegative and normalized to mean 1")
        pat=reserve(f"W8_DWF{i}")
        for j in range(0,24,6):
            add("PATTERNS",pat+(" HOURLY" if j==0 else "")+" "+" ".join(fmt(x) for x in factors[j:j+6]))
        add("DWF",f"{k} FLOW {fmt(q)} {pat}")
    for i,f in enumerate(sorted(facilities,key=lambda x:x["receiving_outfall"].upper()),1):
        o=f["receiving_outfall"].upper()
        require(len(inc[o])==1 and not adj[o],"Original receiving boundary must have one incoming terminal")
        terminal=f["terminal_conduit"].upper()
        require(terminal in m["links"] and m["links"][terminal]["kind"]=="conduits" and m["links"][terminal]["to"]==o,
                "Design terminal does not bind exact native conduit")
        require(bool(set(reach([o],inc))&dnodes),"No upstream wastewater source for facility")
        prefix=f"W8C{i}_"
        ch,rc,tc,to,w,t,rp,tp=[reserve(prefix+k) for k in ("CH","RC","TC","TO","W","T","RP","TP")]
        node(ch,f["chamber"],"STORAGE");node(rc,f["receiving_collector"],"JUNCTIONS")
        node(tc,f["treatment_collector"],"JUNCTIONS");node(to,f["treatment_outfall"],"OUTFALLS")
        replace[terminal]=ch
        wv=f["weir"];crest=positive(wv["crest_m"],"overflow crest")
        height=positive(wv["height_m"],"weir height");width=positive(wv["width_m"],"weir width");coef=positive(wv["coefficient"],"weir coefficient")
        require(crest+height<=f["chamber"]["max_depth_m"],"Weir exceeds chamber depth")
        add("WEIRS",f"{w} {ch} {rc} TRANSVERSE {fmt(crest)} {fmt(coef)} NO 0 0 YES")
        add("XSECTIONS",f"{w} RECT_OPEN {fmt(height)} {fmt(width)} 0 0 1")
        tv=f["throttle"];off=positive(tv["crest_m"],"throttle offset",True)
        d=positive(tv["diameter_m"],"throttle diameter");c=positive(tv["coefficient"],"throttle coefficient")
        require(off+d<=crest,"Throttle opening must be below overflow crest in this scoped layout")
        add("ORIFICES",f"{t} {ch} {tc} BOTTOM {fmt(off)} {fmt(c)} NO 0")
        add("XSECTIONS",f"{t} CIRCULAR {fmt(d)} 0 0 0 1")
        pipe(rp,rc,o,f["receiving_pipe"]);pipe(tp,tc,to,f["treatment_pipe"])
        bindings.append({"incoming_conduit":terminal,"chamber":ch,"passive_overflow_weir":w,"passive_throttle":t,
                         "receiving_terminal":rp,"receiving_outfall":o,"treatment_terminal":tp,"treatment_outfall":to})
    updated=rewrite(text,replace,adds)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(updated,encoding="utf-8")
    try:
        cm=model(out);cp,_=profile(cm,"projected_m")
        require(not cp["hard_failures"],"Combined structural gate failed: "+str(cp["hard_failures"]))
        require(cm["catchments"]==m["catchments"] and cm["gages"]==m["gages"],"Rainfall/catchment physics mutated")
        # Ensure every original physical record except the declared endpoint remains unchanged.
        cs=parse_sections(updated)
        for k,rows in s.items():
            if k=="CONDUITS":
                expected=[r[:2]+[replace.get(r[0].upper(),r[2])]+r[3:] for r in rows]
            else:expected=rows
            require(cs.get(k,[])[:len(expected)]==expected,"Unexpected native section mutation: "+k)
        ci,co,_=adjacency(cm)
        for b in bindings:
            require(set(co[b["chamber"]])=={cm["links"][b["passive_overflow_weir"]]["to"],cm["links"][b["passive_throttle"]]["to"]},
                    "Missing or extra chamber route")
            require(b["receiving_outfall"] in reach([b["chamber"]],co) and b["treatment_outfall"] in reach([b["chamber"]],co),
                    "Incomplete dual boundary route")
        for d in dnodes:
            reached=reach([d],co)
            require(any(b["receiving_outfall"] in reached and b["treatment_outfall"] in reached for b in bindings),"Wastewater source has no dual-path facility")
        require(file_sha(base)==plan["source_inp_sha256"],"Base changed during composition")
    except Exception:
        out.unlink(missing_ok=True)
        raise
    return {"record_type":"w8_combined_sewer_composition","version":VERSION,"scope":scope,
            "status":"compiled_development_candidate","base_sha256":file_sha(base),"candidate_sha256":file_sha(out),
            "plan_sha256":hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest(),
            "sources":plan["sources"],"bindings":bindings,"base_inventory":inventory(base),"candidate_inventory":inventory(out),
            "base_structure":bp,"candidate_structure":cp,"native_validation":"not_run",
            "scientific_acceptance":False,"world_admission":"blocked_pending_independent_site_and_native_review"}

def main():
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,required=True);p.add_argument("--plan",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--receipt",type=Path,required=True);p.add_argument("--evidence-dir",type=Path)
    a=p.parse_args();plan=json.loads(a.plan.read_text());write(a.receipt,compile_candidate(a.base,plan,a.out,a.evidence_dir))
if __name__=="__main__":main()
