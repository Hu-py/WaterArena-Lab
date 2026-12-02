"""Independent structural/design screening for SWMM World candidates.

No scientific or registry acceptance is implied. Profiles are descriptive, not
universal engineering standards. Coordinates must have an explicit semantics.
All model data stays at its original location; export aggregate diagnostics.
"""
from __future__ import annotations
import argparse
from collections import Counter, deque
import hashlib
import json
import math
from pathlib import Path
import shlex

VERSION = "0.1.0"
SI = {"CMS", "LPS", "MLD"}
US = {"CFS", "GPM", "MGD"}
NODE_SECTIONS = ("JUNCTIONS", "STORAGE", "DIVIDERS", "OUTFALLS")
LINK_SECTIONS = ("CONDUITS", "PUMPS", "ORIFICES", "WEIRS", "OUTLETS")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n")


def parse_sections(text):
    result = {}
    current = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("["):
            current = line.split("]", 1)[0][1:].upper()
            result.setdefault(current, [])
        elif current:
            # Keep semicolons within quoted external paths; no evaluation.
            if current == "TITLE":
                # Free-form title is not a tokenized hydraulic input.
                result[current].append([line])
                continue
            lexer = shlex.shlex(line, posix=True)
            lexer.whitespace_split = True
            # SWMM file paths and labels use double quotes. Apostrophes in
            # names and backslashes in Windows paths are literal characters.
            lexer.quotes = '"'
            lexer.escape = ""
            lexer.commenters = ";"
            try:
                parts = list(lexer)
            except ValueError as exc:
                raise ValueError("Unsupported SWMM token quoting in ["+current+"]") from exc
            if parts:
                result[current].append(parts)
    return result


def num(x):
    v = float(x)
    require(math.isfinite(v), "Non-finite numeric input")
    return v


def key(x):
    return x.upper()


def indexed(rows, label):
    result = {}
    for row in rows:
        k = key(row[0])
        require(k not in result, "Duplicate " + label + ": " + k)
        result[k] = row
    return result


def model(path):
    p = Path(path)
    s = parse_sections(p.read_text(encoding="utf-8-sig", errors="strict"))
    opts = {key(x[0]): key(x[1]) for x in s.get("OPTIONS", []) if len(x) >= 2}
    unit = opts.get("FLOW_UNITS")
    require(unit in SI | US, "FLOW_UNITS missing or unsupported")
    length_m = 1.0 if unit in SI else 0.3048
    area_ha = 1.0 if unit in SI else 0.40468564224
    nodes = {}
    links = {}
    for section in NODE_SECTIONS:
        for k, row in indexed(s.get(section, []), section).items():
            require(k not in nodes and len(row) >= 2, "Duplicate/invalid node")
            nodes[k] = {"kind": section.lower(), "invert_m": num(row[1]) * length_m}
    cross = indexed(s.get("XSECTIONS", []), "xsection")
    for section in LINK_SECTIONS:
        for k, row in indexed(s.get(section, []), section).items():
            require(k not in links and len(row) >= 3, "Duplicate/invalid link")
            item = {"kind": section.lower(), "from": key(row[1]), "to": key(row[2])}
            if section == "CONDUITS":
                require(len(row) >= 7, "Incomplete conduit row")
                length = num(row[3])*length_m
                n = num(row[4])
                off1, off2 = row[5:7]
                item.update(length_m=length, roughness=n, shape=None, diameter_m=None,
                            slope=None, full_flow_m3s=None, full_velocity_mps=None,
                            offset_mode=opts.get("LINK_OFFSETS", "DEPTH"))
                if k in cross:
                    x = cross[k]
                    item["shape"] = key(x[1])
                    if item["shape"] == "CIRCULAR":
                        item["diameter_m"] = num(x[2])*length_m
                        item["barrels"] = int(x[6]) if len(x) > 6 else 1
                a,b=item["from"],item["to"]
                if a in nodes and b in nodes and length > 0:
                    mode=item["offset_mode"]
                    if mode in ("DEPTH","ELEVATION"):
                        # '*' and legacy -99999 mean use the node invert in
                        # elevation mode. Keep slope unknown for other tokens.
                        def endpoint(node, token):
                            if token == "*" or (mode=="ELEVATION" and token=="-99999"):
                                return node["invert_m"]
                            value=num(token)*length_m
                            return node["invert_m"]+value if mode=="DEPTH" else value
                        try:
                            slope=(endpoint(nodes[a],off1)-endpoint(nodes[b],off2))/length
                            item["slope"]=slope
                        except ValueError:
                            pass
                    d=item["diameter_m"]
                    if item["slope"] is not None and item["slope"]>0 and n>0 and d and d>0 and item["barrels"]>0:
                        area=math.pi*d*d/4
                        v=(d/4)**(2/3)*math.sqrt(item["slope"])/n
                        item["full_velocity_mps"]=v
                        item["full_flow_m3s"]=area*v*item["barrels"]
            links[k]=item
    coords={}
    for k,row in indexed(s.get("COORDINATES",[]),"coordinate").items():
        coords[k]=(num(row[1]),num(row[2]))
    catches={}
    for k,row in indexed(s.get("SUBCATCHMENTS",[]),"subcatchment").items():
        require(len(row)>=7,"Incomplete subcatchment")
        catches[k]={"gage":key(row[1]),"receiver":key(row[2]),"area_ha":num(row[3])*area_ha,
                    "impervious_pct":num(row[4]),"width_m":num(row[5])*length_m,"slope_pct":num(row[6])}
    gages=set(indexed(s.get("RAINGAGES",[]),"rain gage"))
    return {"nodes":nodes,"links":links,"coordinates":coords,"catchments":catches,
            "gages":gages,"flow_units":unit,"source_sha256":file_sha(p),
            "routing":opts.get("FLOW_ROUTING","unknown"),"sections":sorted(s)}


def quantiles(values):
    v=sorted(values)
    if not v:
        return {"n":0,"q05":None,"q25":None,"median":None,"q75":None,"q95":None}
    def q(p):
        x=(len(v)-1)*p
        i=math.floor(x); j=math.ceil(x)
        return v[i]+(v[j]-v[i])*(x-i)
    return {"n":len(v),"q05":q(.05),"q25":q(.25),"median":q(.5),"q75":q(.75),"q95":q(.95)}


def adjacency(m):
    ids=set(m["nodes"])
    incoming={x:[] for x in ids}; outgoing={x:[] for x in ids}
    invalid=[]
    for k,e in m["links"].items():
        a,b=e["from"],e["to"]
        if a not in ids or b not in ids or a==b:
            invalid.append(k)
        else:
            outgoing[a].append(b);incoming[b].append(a)
    return incoming,outgoing,invalid


def reach(start,adj):
    seen=set(start); q=deque(start)
    while q:
        for v in adj[q.popleft()]:
            if v not in seen:
                seen.add(v);q.append(v)
    return seen


def catchment_targets(m):
    targets={}; bad=[]
    for k,c in m["catchments"].items():
        seen={k}; v=c["receiver"]
        while v in m["catchments"] and v not in seen:
            seen.add(v); v=m["catchments"][v]["receiver"]
        if v in m["nodes"]:
            targets[k]=v
        else:
            bad.append(k)
    return targets,bad


def profile(m, coordinates="unknown", design_rain_mm_h=None):
    """Fail hard on broken bindings, not on legitimate real-world exceptions.

    projected_m is an operator claim backed by CRS/coordinate provenance.
    Unknown/schematic geometry is incomplete, not interpreted as metres.
    Circular full-flow Manning capacity is a screen, not DYNWAVE prediction.
    """
    require(coordinates in ("unknown","schematic","projected_m"),"Coordinate semantics missing")
    n,l,c=m["nodes"],m["links"],m["catchments"]
    inc,out,invalid=adjacency(m)
    outs={k for k,v in n.items() if v["kind"]=="outfalls"}
    connected=reach(outs,inc)
    targets,bad_catch=catchment_targets(m)
    hard=[]; review=[]
    def check(condition, code, count=None):
        if not condition:
            hard.append({"code":code,"count":count})
    def note(code,count=None):
        review.append({"code":code,"count":count})
    check(bool(n) and bool(l) and bool(c) and bool(outs),"EMPTY_SYSTEM")
    check(not invalid,"INVALID_LINK_ENDPOINT",len(invalid))
    weak={k:inc[k]+out[k] for k in n}
    weak_outlet=reach(outs,weak)
    check(len(weak_outlet)==len(n),"NO_UNDIRECTED_OUTLET_PATH",len(n)-len(weak_outlet))
    if len(connected)!=len(n):
        if m["routing"]=="DYNWAVE":
            # Input orientation is not necessarily hydraulic flow direction.
            note("NO_DIRECTED_OUTLET_PATH_REVIEW_DYNAMIC_WAVE",len(n)-len(connected))
        else:
            check(False,"NO_DIRECTED_OUTLET_PATH",len(n)-len(connected))
    check(not bad_catch,"UNRESOLVED_CATCHMENT_OUTLET",len(bad_catch))
    check(all(v["gage"] in m["gages"] for v in c.values()),"UNRESOLVED_RAIN_GAGE",
          sum(v["gage"] not in m["gages"] for v in c.values()))
    check(all(v["area_ha"]>0 and 0<=v["impervious_pct"]<=100 and v["width_m"]>0 and v["slope_pct"]>=0 for v in c.values()),
          "INVALID_CATCHMENT_GEOMETRY")
    check(all(not out[x] and len(inc[x])==1 for x in outs),"INVALID_OUTFALL_DEGREE")
    pipes=[v for v in l.values() if v["kind"]=="conduits"]
    check(all(v["length_m"]>0 and v["roughness"]>0 for v in pipes),"INVALID_CONDUIT")
    check(all(v["shape"]!="CIRCULAR" or (v["diameter_m"]>0 and v["barrels"]>0) for v in pipes),"INVALID_CIRCULAR_SECTION")
    if any(v["shape"] is None for v in pipes):
        note("MISSING_CONDUIT_XSECTION",sum(v["shape"] is None for v in pipes))
    if any(v["slope"] is None for v in pipes):
        note("UNRESOLVED_PIPE_SLOPE",sum(v["slope"] is None for v in pipes))
    if any(v["slope"] is not None and v["slope"]<=0 for v in pipes):
        # Adverse or zero invert slopes in existing DYNWAVE networks are not
        # automatically errors. They need hydraulic/engineering justification.
        note("NONPOSITIVE_INVERT_SLOPE",sum(v["slope"] is not None and v["slope"]<=0 for v in pipes))
    comps=0; unseen=set(n)
    while unseen:
        comp=reach([next(iter(unseen))],weak)
        unseen-=comp;comps+=1
    distances={k:0 for k in outs}; q=deque(outs)
    while q:
        k=q.popleft()
        for u in inc[k]:
            if u not in distances:
                distances[u]=distances[k]+1;q.append(u)
    ratios=[]; missing_geometry=0; too_short=0
    if coordinates=="projected_m":
        for e in pipes:
            if e["from"] not in m["coordinates"] or e["to"] not in m["coordinates"]:
                missing_geometry+=1;continue
            a,b=m["coordinates"][e["from"]],m["coordinates"][e["to"]]
            chord=math.dist(a,b)
            if chord>0:
                ratios.append(e["length_m"]/chord)
                # Numerical/rounding tolerance, NOT design standard.
                too_short+= e["length_m"]+max(0.1,0.01*chord)<chord
        check(not too_short,"PIPE_SHORTER_THAN_CHORD",too_short)
        if missing_geometry or set(n)-set(m["coordinates"]):
            note("INCOMPLETE_PROJECTED_GEOMETRY",len(set(n)-set(m["coordinates"])))
    else:
        note("SPATIAL_COORDINATE_SEMANTICS_NOT_VERIFIED")
    # A rational-method design screening only for unique-outlet gravity
    # forests; it is inappropriate for storage/backwater/looped systems.
    screen={"status":"not_requested","assumption":"impervious fraction only; not calibrated runoff coefficient"}
    if design_rain_mm_h is not None:
        require(type(design_rain_mm_h) in (int,float) and math.isfinite(design_rain_mm_h) and design_rain_mm_h>0,"Invalid screening rainfall")
        screen={"status":"not_applicable","design_rain_mm_h":design_rain_mm_h,
                "assumption":"Q = rainfall intensity * connected impervious area; screening only"}
        if (not hard and len(distances)==len(n) and len(pipes)==len(l) and all(v["kind"] in ("junctions","outfalls") for v in n.values())
                and all(len(out[x])==(0 if x in outs else 1) for x in n)):
            loads={k:0.0 for k in n}
            for k,v in c.items():
                loads[targets[k]]+=v["area_ha"]*10000*v["impervious_pct"]/100
            ratios_q=[]; unknown=0
            for u in sorted(n,key=lambda x:distances[x],reverse=True):
                if out[u]:
                    e=next(v for v in l.values() if v["from"]==u)
                    qd=loads[u]*design_rain_mm_h/3600000
                    if e["full_flow_m3s"] is None:
                        unknown+=1
                    else:
                        ratios_q.append(qd/e["full_flow_m3s"])
                    loads[out[u][0]]+=loads[u]
            screen.update(status="screened",demand_capacity_ratio=quantiles(ratios_q),
                          count_above_one=sum(v>1 for v in ratios_q),unknown_capacity_count=unknown)
            if screen["count_above_one"]:
                note("DESIGN_LOAD_EXCEEDS_SCREENED_FULL_FLOW_CAPACITY",screen["count_above_one"])
            if unknown:
                note("UNKNOWN_DESIGN_SCREEN_CAPACITY",unknown)
        else:
            note("CAPACITY_SCREEN_REQUIRES_DYNAMIC_SIMULATION")
    values={
        "in_degree":list(map(len,inc.values())),"out_degree":list(map(len,out.values())),
        "shortest_directed_outfall_hops":list(distances.values()),
        "pipe_length_m":[e["length_m"] for e in pipes],
        "pipe_invert_slope":[e["slope"] for e in pipes if e["slope"] is not None],
        "pipe_diameter_m":[e["diameter_m"] for e in pipes if e["diameter_m"] is not None],
        "pipe_roughness":[e["roughness"] for e in pipes],
        "circular_full_flow_m3s":[e["full_flow_m3s"] for e in pipes if e["full_flow_m3s"] is not None],
        "circular_full_velocity_mps":[e["full_velocity_mps"] for e in pipes if e["full_velocity_mps"] is not None],
        "subcatchment_area_ha":[e["area_ha"] for e in c.values()],
        "subcatchment_impervious_pct":[e["impervious_pct"] for e in c.values()],
        "subcatchment_width_m":[e["width_m"] for e in c.values()],
        "subcatchment_slope_pct":[e["slope_pct"] for e in c.values()],
        "pipe_length_to_chord":ratios,
    }
    # Spatial gaps and physical/parameter plausibility are a separate review;
    # the hard structural screen deliberately cannot grant admission.
    report={"schema_version":VERSION,"source_sha256":m["source_sha256"],"flow_units":m["flow_units"],
        "routing":m["routing"],"coordinate_semantics":coordinates,
        "node_count":len(n),"link_count":len(l),"subcatchment_count":len(c),"gage_count":len(m["gages"]),
        "node_types":dict(Counter(v["kind"] for v in n.values())),
        "link_types":dict(Counter(v["kind"] for v in l.values())),
        "weak_components":comps,"undirected_multigraph_cycle_rank":len(l)-len(invalid)-len(n)+comps,
        "fraction_outlet_reachable":len(connected)/len(n) if n else 0,
        "fraction_weakly_outlet_reachable":len(weak_outlet)/len(n) if n else 0,
        "fraction_merging_nodes":sum(len(x)>1 for x in inc.values())/len(n) if n else 0,
        "fraction_diverging_nodes":sum(len(x)>1 for x in out.values())/len(n) if n else 0,
        "total_conduit_length_m":sum(v["length_m"] for v in pipes),
        "total_subcatchment_area_ha":sum(v["area_ha"] for v in c.values()),
        "distributions":{k:quantiles(v) for k,v in values.items()},
        "design_screen":screen,"hard_failures":hard,"review_flags":review,
        "structural_status":"rejected" if hard else "passed",
        "world_admission":"blocked_pending_independent_physical_validation",
        "scientific_acceptance":False,"registry_publication":False}
    return report,values


def ks(a,b):
    if not a or not b:
        return None
    x,y=sorted(a),sorted(b);i=j=0;d=0.0
    for z in sorted(set(x)|set(y)):
        while i<len(x) and x[i]<=z:i+=1
        while j<len(y) and y[j]<=z:j+=1
        d=max(d,abs(i/len(x)-j/len(y)))
    return d


def compare(candidate,reference,candidate_coordinates,reference_coordinates):
    c,cv=profile(candidate,candidate_coordinates)
    r,rv=profile(reference,reference_coordinates)
    return {"candidate_sha256":c["source_sha256"],"reference_sha256":r["source_sha256"],
            "candidate":c,"reference":r,
            "ks_distance":{k:ks(v,rv[k]) for k,v in cv.items()},
            "reference_role":"descriptive_pair_only",
            "acceptance_thresholds":"not_established",
            "scientific_acceptance":False,"world_admission":"blocked_pending_independent_physical_validation"}


def upstream_plan(m,outfall):
    """Find a reference-preserving upstream closure; do not silently cut
    hydraulic boundary links or route runoff differently. This is a selection
    plan, NOT a standalone INP or a guarantee of hydraulic equivalence."""
    outfall=key(outfall)
    require(outfall in m["nodes"] and m["nodes"][outfall]["kind"]=="outfalls","Expected original outfall")
    inc,out,invalid=adjacency(m)
    require(not invalid,"Invalid source endpoints")
    keep=reach([outfall],inc)
    crossing=[k for k,e in m["links"].items() if (e["from"] in keep)!=(e["to"] in keep)]
    targets,bad=catchment_targets(m)
    catches=sorted(k for k,v in targets.items() if v in keep)
    return {"source_sha256":m["source_sha256"],"native_outfall":outfall,
            "selected_node_count":len(keep),"selected_link_count":sum(e["from"] in keep and e["to"] in keep for e in m["links"].values()),
            "selected_catchment_count":len(catches),"crossing_link_count":len(crossing),
            "unresolved_catchment_count":len(bad),"selection_status":"blocked" if crossing or bad else "topologically_closed_candidate",
            "native_materialization":"not_implemented","dependency_review_required":["controls","curves","external files","routing/backwater","initial state"],
            "world_admission":"blocked_pending_independent_physical_validation"}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--inp",type=Path,required=True)
    p.add_argument("--coordinates",choices=["unknown","schematic","projected_m"],default="unknown")
    p.add_argument("--reference",type=Path)
    p.add_argument("--reference-coordinates",choices=["unknown","schematic","projected_m"],default="unknown")
    p.add_argument("--design-rain-mm-h",type=float)
    p.add_argument("--outfall")
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    m=model(a.inp)
    if a.reference:
        report=compare(m,model(a.reference),a.coordinates,a.reference_coordinates)
    elif a.outfall:
        report=upstream_plan(m,a.outfall)
    else:
        report,_=profile(m,a.coordinates,a.design_rain_mm_h)
    write(a.out,report)


if __name__=="__main__":
    main()
