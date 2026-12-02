"""Independent Graz-area spatial synthesis pilot, not historical validation.

Reference INP defines only the acquisition envelope and post-generation
comparison. The generator gets no sewer graph, measured responses, original
pipe parameters or original catchment polygons. Contemporary geodata vs the
2009 reference introduces temporal mismatch. No R05 outlet equivalence is
assumed. Failed acquisition is retained rather than substituted.
"""
from __future__ import annotations
import argparse
from collections import defaultdict
from datetime import datetime,timezone
import importlib.metadata as md
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from .graz_binding_audit import ARCHIVE_SHA,MODEL_SHA
from .graz_intake import fetch
from .world_validity import model,profile,compare,parse_sections,require,file_sha,write
from .offline_spatial import VERSION,UPSTREAM,ROOT,COMMON,ROLE_NAMES,blob_sha,deny_python_network,spatial_checks

REF_CRS="EPSG:31256"
CRS="EPSG:32633"
ROLES=("elevation","building","street","river")
PROVIDERS={"elevation":"upstream NASADEM / Microsoft Planetary Computer",
           "building":"upstream Overture Maps buildings release",
           "street":"OpenStreetMap via OSMnx and Overpass",
           "river":"OpenStreetMap waterway via OSMnx and Overpass"}
ENDPOINT="https://overpass-api.de/api"

def polygon_groups(sections):
    groups=defaultdict(list)
    for r in sections.get("POLYGONS",[]):
        require(len(r)==3,"Unreviewed POLYGONS row")
        xy=tuple(map(float,r[1:]))
        require(all(math.isfinite(v) for v in xy),"Nonfinite polygon coordinate")
        groups[r[0].upper()].append(xy)
    require(groups and all(len(v)>=3 for v in groups.values()),"Missing/short reference polygons")
    return dict(groups)

def acquisition_scope(sections):
    from pyproj import Transformer,Geod
    groups=polygon_groups(sections)
    tr=Transformer.from_crs(REF_CRS,"EPSG:4326",always_xy=True)
    xy=[tr.transform(x,y) for ring in groups.values() for x,y in ring]
    require(all(15.15<x<15.65 and 46.85<y<47.25 for x,y in xy),"Reference polygons not located in Graz in source CRS")
    # Outward rounding plus ~100 m buffer, set without inspecting fit.
    w=math.floor((min(x for x,y in xy)-.001)*1000)/1000
    s=math.floor((min(y for x,y in xy)-.001)*1000)/1000
    e=math.ceil((max(x for x,y in xy)+.001)*1000)/1000
    n=math.ceil((max(y for x,y in xy)+.001)*1000)/1000
    area=abs(Geod(ellps="WGS84").polygon_area_perimeter([w,e,e,w],[s,s,n,n])[0])/1e6
    require(4.0<=area<=30,"Unreviewed envelope size")
    return {"bbox_wgs84":[w,s,e,n],"bbox_area_km2":area,"target_crs":CRS,
            "scope_definition":"published reference polygon extent only, outward rounding to 0.001 degree and 0.001 degree margin",
            "reference_geometry_year":2009,"spatial_inputs_epoch":"current acquisition; not historical reconstruction",
            "reference_graph_used_for_generation":False,"reference_response_used_for_generation":False}

def check_scope(scope):
    w,s,e,n=scope["bbox_wgs84"]
    require(scope["target_crs"]==CRS and 15.1<w<e<15.7 and 46.8<s<n<47.3 and 4<=scope["bbox_area_km2"]<=30,
            "Public Graz-only bounded scope")
    require(scope["reference_graph_used_for_generation"] is False and scope["reference_response_used_for_generation"] is False,"Reference leakage")

def acquire(role,scope_path,dest,work):
    """One independent upstream acquisition; no reference passed to process."""
    from swmmanywhere import preprocessing,parameters
    from swmmanywhere.filepaths import FilePaths
    import osmnx as ox
    scope=json.loads(Path(scope_path).read_text());check_scope(scope)
    dest,work=Path(dest).resolve(),Path(work).resolve()
    require(role in ROLES and not dest.exists(),"Invalid/overwritten role")
    work.mkdir(parents=True,exist_ok=False)
    addresses=FilePaths(work,"graz",tuple(scope["bbox_wgs84"]),**{role:dest})
    bbox=tuple(scope["bbox_wgs84"]);ox.settings.overpass_url=ENDPOINT
    ox.settings.requests_timeout=75;ox.settings.use_cache=True
    # Separate downloads are limited by the parent, not unbounded retries.
    cwd=Path.cwd()
    try:
        os.chdir(work)
        fn=getattr(preprocessing,"prepare_"+role)
        if role=="street":
            fn(bbox,addresses,CRS,network_types=list(parameters.get_full_parameters()["topology_derivation"].allowable_networks))
        else:fn(bbox,addresses,CRS)
    finally:os.chdir(cwd)
    require(dest.is_file() and dest.stat().st_size>0,"Missing role data")
    state={"status":"acquired","role":role,"provider":PROVIDERS[role],"sha256":file_sha(dest),
           "bytes":dest.stat().st_size,"acquired_utc":datetime.now(timezone.utc).isoformat(),
           "source_epoch":"acquired_now_not_historical"}
    if role=="building":
        p=work/".cache/overture_release.json"
        state["upstream_release_metadata"]=json.loads(p.read_text()) if p.exists() else None
    if role in ("street","river"):state["overpass_endpoint"]=ENDPOINT
    write(work/"receipt.json",state)

def common_inputs(folder):
    pins={}
    for role,(source,expected) in COMMON.items():
        p=folder/ROLE_NAMES[role]
        with urllib.request.urlopen(ROOT+source,timeout=90) as r:data=r.read(40*1024*1024+1)
        require(0<len(data)<=40*1024*1024 and blob_sha(data)==expected,"Common upstream blob mismatch")
        p.write_bytes(data)
        pins[role]={"status":"acquired","provider":"pinned SWMManywhere public fixture","upstream_commit":UPSTREAM,
                    "git_blob":expected,"sha256":file_sha(p),"bytes":p.stat().st_size}
    return pins

def generate(scope_path,cache,receipt_path,work,out):
    """No original sewer file or observations supplied to this subprocess."""
    from swmmanywhere.swmmanywhere import swmmanywhere,load_config
    from swmmanywhere.logging import set_verbose
    from .geometry_reconcile import register_hooks,pipeline_with_hooks
    scope=json.loads(Path(scope_path).read_text());check_scope(scope)
    cache,work,out=Path(cache).resolve(),Path(work).resolve(),Path(out).resolve()
    pins=json.loads(Path(receipt_path).read_text())
    require(set(pins)==set(ROLE_NAMES) and all(v["status"]=="acquired" for v in pins.values()),"Incomplete independent spatial inputs")
    require(md.version("swmmanywhere")==VERSION,"Unexpected package")
    work.mkdir(parents=True,exist_ok=False)
    staging=work/"inputs";staging.mkdir()
    paths={k:staging/v for k,v in ROLE_NAMES.items()}
    for k,p in paths.items():
        src=cache/p.name
        require(src.is_file() and file_sha(src)==pins[k]["sha256"],"Changed acquired bytes: "+k)
        shutil.copy2(src,p)
    state={"status":"running","scope":scope,"input_receipts":pins,"scientific_acceptance":False,
           "world_admission":"blocked","reference_used":"acquisition envelope only","generation_parameters":"upstream defaults plus geometry reconciliation"}
    write(out,state)
    checks=spatial_checks(paths,CRS);state["spatial_inputs"]=checks
    hooks=register_hooks();default=load_config(validation=False)["graphfcn_list"]
    cfg={"base_dir":work,"project":"graz_independent","bbox":scope["bbox_wgs84"],"address_overrides":paths,
         "graphfcn_list":pipeline_with_hooks(default),"parameter_overrides":{},"run_model":False}
    require("real" not in cfg and "starting_graph" not in cfg,"Reference passed into generation")
    set_verbose(True)
    from .catchment_spatial_audit import trace_upstream, audit_candidate
    with trace_upstream(work/"catchment_trace.json"), deny_python_network():inp,metrics=swmmanywhere(cfg)
    inp=Path(inp).resolve()
    require(inp.is_file() and inp.suffix.lower()==".inp" and work in inp.parents and metrics is None,"No new native INP")
    require(len(hooks)==2 and all(file_sha(paths[k])==v["sha256"] for k,v in pins.items()),"Input bytes or geometry hooks failed")
    m=model(inp);p,_=profile(m,"projected_m",35)
    require(p["node_count"]>0 and p["link_count"]>0 and p["subcatchment_count"]>0,"Empty candidate")
    state.update(status="candidate_generated",candidate_inp_sha256=file_sha(inp),candidate_path=str(inp),
                 candidate_profile=p,geometry_hook_reports=hooks,
                 physics_scope="stormwater-style upstream model; combined sewer and R05 facility not assumed",
                 output_file_hashes={x:file_sha(inp.parent/x) for x in ("nodes.geoparquet","edges.geoparquet","subcatchments.geoparquet","graph.parquet")})
    write(out,state)
    try:
        state["catchment_diagnostics"]=audit_candidate(inp,inp.parent/"subcatchments.geoparquet",inp.parent/"nodes.geoparquet",paths["elevation"],work/"catchment_trace.json",CRS)
    except Exception as exc:
        state["catchment_diagnostics"]={"status":"diagnostic_failed","reason":type(exc).__name__+": "+str(exc)[:500]}
    write(out,state)

def footprint_comparison(a,b):
    from shapely.geometry import Polygon
    from shapely.ops import transform,unary_union
    from pyproj import Transformer
    def get(path,source):
        s=parse_sections(path.read_text(encoding="utf-8-sig"));groups=polygon_groups(s)
        tr=Transformer.from_crs(source,CRS,always_xy=True)
        p=[transform(tr.transform,Polygon(x)) for x in groups.values()]
        invalid=sum(not v.is_valid or v.is_empty or v.area<=0 for v in p)
        return (unary_union(p) if not invalid else None),{"polygon_count":len(p),"invalid_polygon_count":invalid}
    ref,rr=get(a,REF_CRS);syn,ss=get(b,CRS)
    r={"reference":rr,"generated":ss,"scope":"union-of-polygons overlap, no implicit geometry repair"}
    if ref is None or syn is None:r["status"]="review_required_invalid_polygon";return r
    inter=ref.intersection(syn).area;union=ref.union(syn).area
    r.update(status="descriptive_only",reference_union_area_m2=ref.area,generated_union_area_m2=syn.area,
             intersection_m2=inter,reference_coverage=inter/ref.area,generated_inside_reference=inter/syn.area,iou=inter/union)
    return r

def subprocess_stage(args,timeout,log):
    env=dict(os.environ);env.update(PYTHONHASHSEED="0",OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
    with log.open("w") as f:
        try:
            p=subprocess.run([sys.executable,"-m","waterlab.graz_spatial_trial",*map(str,args)],env=env,stdout=f,stderr=subprocess.STDOUT,timeout=timeout)
            return p.returncode==0,("exit "+str(p.returncode))
        except subprocess.TimeoutExpired:return False,"bounded acquisition or generation timeout"

def run(archive,out,osm_source="overpass"):
    archive,out=Path(archive).resolve(),Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    require(file_sha(archive)==ARCHIVE_SHA,"Wrong published reference archive")
    ref=out/"reference.inp"
    with zipfile.ZipFile(archive) as z:ref.write_bytes(z.read("sewer model/model.inp"))
    require(file_sha(ref)==MODEL_SHA,"Reference model pin mismatch")
    scope=acquisition_scope(parse_sections(ref.read_text(encoding="utf-8-sig")));sp=out/"scope.json";write(sp,scope)
    state={"record_type":"graz_same_geographic_scope_generation","status":"acquiring","scope":scope,"scope_sha256":file_sha(sp),
           "reference_sha256":MODEL_SHA,"archive_sha256":ARCHIVE_SHA,"scientific_acceptance":False,"world_admission":"blocked",
           "comparison_scope":"geographic envelope only; modern geodata vs 2009 reference, no response equivalence",
           "input_receipts":{},"candidate_generated":False,"osm_source":osm_source}
    receipt=out/"receipt.json";write(receipt,state)
    cache=out/"cache";cache.mkdir();pins={}
    # Continue independent role attempts after a failure. No fake fallback.
    require(osm_source in ("overpass","bbbike-pbf"),"Unreviewed OSM acquisition mode")
    for role in (ROLES if osm_source=="overpass" else ROLES[:2]):
        work=out/("fetch-"+role);dest=cache/ROLE_NAMES[role];log=out/(role+".log")
        ok,reason=subprocess_stage(["acquire","--role",role,"--scope",sp,"--dest",dest,"--work",work],240,log)
        if ok and (work/"receipt.json").is_file():pins[role]=json.loads((work/"receipt.json").read_text())
        else:pins[role]={"status":"failed_or_blocked","provider":PROVIDERS[role],"reason":reason,"log_tail":log.read_text(errors="replace")[-1400:]}
        state["input_receipts"]=pins;write(receipt,state)
    if osm_source=="bbbike-pbf":
        work=out/"fetch-osm";log=out/"osm-pbf.log"
        ok,reason=subprocess_stage(["acquire-pbf","--scope",sp,"--cache",cache,"--work",work],480,log)
        if ok and (work/"receipt.json").is_file():pins.update(json.loads((work/"receipt.json").read_text()))
        else:
            extra={}
            if (work/"source_receipt.json").is_file():extra["source"]=json.loads((work/"source_receipt.json").read_text())
            for role in ("street","river"):
                pins[role]={"status":"failed_or_blocked","provider":"BBBike regional OpenStreetMap extract",
                            "reason":reason,"log_tail":log.read_text(errors="replace")[-2200:],**extra}
        state["input_receipts"]=pins;write(receipt,state)
    if set(pins)!=set(ROLES) or not all(v["status"]=="acquired" for v in pins.values()):
        state["status"]="blocked_spatial_acquisition";write(receipt,state)
    else:
        try:
            pins.update(common_inputs(cache));cp=out/"cache_receipt.json";write(cp,pins);state["input_receipts"]=pins
            gen=out/"generator.json";log=out/"generation.log"
            ok,reason=subprocess_stage(["generate","--scope",sp,"--cache",cache,"--cache-receipt",cp,"--work",out/"generation","--out",gen],480,log)
            if not ok:
                state.update(status="blocked_generation",reason=reason,log_tail=log.read_text(errors="replace")[-2000:])
                if gen.exists():state["generator_partial"]=json.loads(gen.read_text())
            else:
                g=json.loads(gen.read_text());candidate=Path(g.pop("candidate_path"))
                require(file_sha(candidate)==g["candidate_inp_sha256"] and file_sha(ref)==MODEL_SHA,"Exact model lineage mismatch")
                state.update(candidate_generated=True,generator=g,status="candidate_generated_development",
                             structural_comparison=compare(model(candidate),model(ref),"projected_m","projected_m"))
                try:state["footprint"]=footprint_comparison(ref,candidate)
                except (ValueError,KeyError) as exc:state["footprint"]={"status":"review_required","reason":str(exc)}
                write(receipt,state)
                # Native baseline forcing is not admissible after a structural failure.
                # Never conceal the previous timeout; this is a separate run.
                if g["candidate_profile"]["hard_failures"]:
                    state["native_original_template_forcing"]={"status":"blocked_structural_failure","reason":"Native stress deferred until catchment physical errors resolved"}
                    state["observed_comparison"]="blocked_missing_equivalent_R05_contributing_area_combined_sewer_boundary_and_independent_historical_input"
                    write(receipt,state)
                    print(json.dumps({"status":state["status"],"candidate_generated":True,"catchment_diagnostics":g.get("catchment_diagnostics"),"native_status":"blocked_structural_failure"},allow_nan=False))
                    return
                from .native_repeatability import dependencies
                rain=dependencies(candidate);nd=out/"native"
                try:
                    subprocess.run([sys.executable,"-m","waterlab.native_repeatability","child","--inp",str(candidate),"--out",str(nd),"--method","summary"],check=True,timeout=300)
                    n=json.loads((nd/"repeat_result.json").read_text())
                    require(n["input_sha256"]==g["candidate_inp_sha256"] and n["rainfall_sha256s"]==rain,"Native pin mismatch")
                    state["native_original_template_forcing"]=n
                except Exception as exc:state["native_original_template_forcing"]={"status":"failed_or_blocked","reason":str(exc)[:300]}
        except Exception as exc:state.update(status="failed_or_blocked",reason=type(exc).__name__+": "+str(exc)[:500])
        write(receipt,state)
    state["observed_comparison"]="blocked_missing_equivalent_R05_contributing_area_combined_sewer_boundary_and_independent_historical_input"
    write(receipt,state)
    print(json.dumps({"status":state["status"],"scope":scope,"roles":{k:{j:v.get(j) for j in ("status","provider","sha256","reason","log_tail")} for k,v in pins.items()},
                      "candidate_generated":state["candidate_generated"],"footprint":state.get("footprint"),
                      "native_status":state.get("native_original_template_forcing",{}).get("status")},allow_nan=False))
    # Blocked acquisition is a recorded diagnostic, never a World pass.
    require(state["candidate_generated"],"Independent candidate not generated; see exact diagnostic receipt")

def main():
    p=argparse.ArgumentParser();p.add_argument("action",choices=("run","acquire","acquire-pbf","generate"))
    p.add_argument("--archive",type=Path);p.add_argument("--fetch",action="store_true")
    for key in ("scope","dest","work","cache","cache-receipt","out"):p.add_argument("--"+key,type=Path)
    p.add_argument("--role",choices=ROLES);p.add_argument("--osm-source",choices=("overpass","bbbike-pbf"),default="overpass");a=p.parse_args()
    if a.action=="acquire":acquire(a.role,a.scope,a.dest,a.work)
    elif a.action=="acquire-pbf":
        from .graz_osm_extract import acquire_both
        scope=json.loads(a.scope.read_text());check_scope(scope)
        acquire_both(scope,a.cache.resolve(),a.work.resolve())
    elif a.action=="generate":generate(a.scope,a.cache,a.cache_receipt,a.work,a.out)
    else:
        if a.fetch:fetch(a.archive)
        run(a.archive,a.out,a.osm_source)
if __name__=="__main__":main()
