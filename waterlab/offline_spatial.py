"""W8.3: actual SWMManywhere with immutable upstream spatial caches.

The named fixtures are public upstream test data, not as-built sewer models.
Acquisition is separated from generation. Generation only reads copies of
hash-pinned inputs; its Python network access is denied. Native subprocess
network isolation is not asserted. No private content is uploaded.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import hashlib
import importlib.metadata as metadata
import json
import math
from pathlib import Path
import shutil
import socket
import os
import subprocess
import sys
import urllib.request
from .world_validity import file_sha, model, profile, require, write

UPSTREAM="edefb8a0c45209dff798e423eb55bd471461c7b6"
VERSION="0.2.4"
ROOT="https://raw.githubusercontent.com/ImperialCollegeLondon/SWMManywhere/"+UPSTREAM+"/"
COMMON={
    "whiteboxtools_binaries_zip":("tests/wbt_zip/WhiteboxTools_linux_amd64.zip","282090eee7da09829d550a783f419f8d66e57b64"),
    "precipitation":("src/swmmanywhere/defs/storm.dat","97ed2c07f119e4bcd5e9e4c5dabaa51e33211c79"),
}
# Pin exact upstream fixture Git blobs; also record SHA256 of every fetched byte.
SITES={
    "andorra":{
        "bbox":[1.52740,42.50524,1.54273,42.51259],"crs":"EPSG:32631",
        "files":{
            "street":("tests/test_data/mvc/download/street.json","33cbc10162f7c2b49ed0e2aca8e143da57b53f3f"),
            "river":("tests/test_data/mvc/download/river.json","269bef1af0eda5cceb566b9f04c69bf38a911e42"),
            "elevation":("tests/test_data/mvc/download/elevation.tif","e3627911293d8d0976ab20343e1ef94511c43c8c"),
            "building":("tests/test_data/mvc/download/building.geoparquet","9095e53d58c4a52ea13c19c82d1bf25894ed83f9"),
        },"parameter_overrides":{},
    },
    "london":{
        "bbox":[0.05677,51.55656,0.07193,51.56726],"crs":"EPSG:32631",
        "files":{
            "street":("tests/test_data/demo_street.json","43e2aec8986c40ac20c00d7f5cff28b6ab2ebb75"),
            "river":("tests/test_data/demo_river.json","399edaf203132fc04d06835e30e0727b81b78fc1"),
            "elevation":("tests/test_data/demo_elevation.tif","4e0acd798530a0ae4c6873ce0c3c6d7c5898c0e4"),
            "building":("tests/test_data/building.geoparquet","a758595f36fdf13ab1179161a8bd9311bbae5d2d"),
        },"parameter_overrides":{"subcatchment_derivation":{"subbasin_streamorder":5}},
    },
}
ROLE_NAMES={"street":"street.json","river":"river.json","elevation":"elevation.tif",
            "building":"building.geoparquet","whiteboxtools_binaries_zip":"whitebox_tools.zip","precipitation":"storm.dat"}

def blob_sha(b):
    return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()

def public_cache(site,folder):
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=False)
    spec=SITES[site]; pins={}
    for role,(path,expected) in {**spec["files"],**COMMON}.items():
        dest=folder/ROLE_NAMES[role]
        with urllib.request.urlopen(ROOT+path,timeout=120) as r:
            # Bound downloads to 40 MiB; WBT archive is 24.6 MB.
            data=r.read(40*1024*1024+1)
        require(0<len(data)<=40*1024*1024 and blob_sha(data)==expected,"Upstream blob mismatch: "+role)
        dest.write_bytes(data)
        pins[role]={"name":dest.name,"sha256":file_sha(dest),"upstream_path":path,"git_blob":expected}
    record={"record_type":"public_upstream_spatial_cache","site":site,"upstream_commit":UPSTREAM,
            "bbox_wgs84":spec["bbox"],"crs":spec["crs"],"files":pins,
            "scope":"upstream public development fixture; input accuracy not independently established"}
    write(folder/"cache_manifest.json",record)
    return record

def verify_cache(site,folder):
    folder=Path(folder).resolve();r=json.loads((folder/"cache_manifest.json").read_text())
    spec=SITES[site]
    require(r["site"]==site and r["upstream_commit"]==UPSTREAM and r["bbox_wgs84"]==spec["bbox"] and r["crs"]==spec["crs"],"Cache scope mismatch")
    require(set(r["files"])==set(ROLE_NAMES),"Incomplete cache")
    for role,(source,expected) in {**spec["files"],**COMMON}.items():
        pin=r["files"][role];p=folder/ROLE_NAMES[role]
        require(pin["name"]==p.name and pin["upstream_path"]==source and pin["git_blob"]==expected
                and p.is_file() and file_sha(p)==pin["sha256"] and blob_sha(p.read_bytes())==expected,
                "Cache bytes differ: "+role)
    return r

@contextmanager
def deny_python_network():
    connect,connect_ex,addr=socket.socket.connect,socket.socket.connect_ex,socket.getaddrinfo
    def blocked(original):
        def call(sock,*args,**kwargs):
            if sock.family in (socket.AF_INET,socket.AF_INET6):
                raise RuntimeError("W8 generation attempted Python network connection")
            return original(sock,*args,**kwargs)
        return call
    def dns(*args,**kwargs):
        raise RuntimeError("W8 generation attempted DNS lookup")
    socket.socket.connect=blocked(connect);socket.socket.connect_ex=blocked(connect_ex);socket.getaddrinfo=dns
    try:yield
    finally:
        socket.socket.connect=connect;socket.socket.connect_ex=connect_ex;socket.getaddrinfo=addr

def spatial_checks(paths,crs):
    import geopandas as gpd
    from pyproj import CRS
    import rasterio
    from swmmanywhere.utilities import load_graph
    expected=CRS.from_user_input(crs)
    require(expected.is_projected and all(abs(x.unit_conversion_factor-1)<1e-8 for x in expected.axis_info[:2]),"Expected metre CRS")
    report={}
    with rasterio.open(paths["elevation"]) as ds:
        require(CRS.from_user_input(ds.crs)==expected,"DEM CRS mismatch")
        require(ds.width>0 and ds.height>0 and ds.count>0,"Empty DEM")
        values=ds.read(1,masked=True)
        require(values.count()>0,"No valid DEM cells")
        report["dem"]={"width":ds.width,"height":ds.height,"resolution_m":list(ds.res),"valid_cells":int(values.count())}
    buildings=gpd.read_parquet(paths["building"])
    require(CRS.from_user_input(buildings.crs)==expected and len(buildings)>0,"Building CRS/data mismatch")
    require(not buildings.geometry.is_empty.any() and not buildings.geometry.isna().any(),"Missing building geometry")
    report["buildings"]={"count":len(buildings),"invalid_geometry_count":int((~buildings.geometry.is_valid).sum())}
    for role in ("street","river"):
        graph=load_graph(paths[role])
        require(CRS.from_user_input(graph.graph["crs"])==expected and graph.number_of_edges()>0,"Graph CRS/data mismatch: "+role)
        require(all(math.isfinite(float(d[k])) for _,d in graph.nodes(data=True) for k in ("x","y")),"Nonfinite projected geometry")
        report[role]={"nodes":graph.number_of_nodes(),"edges":graph.number_of_edges()}
    return report

def run(site,cache,work,report,geometry_mode="upstream"):
    cache,work,report=(Path(x).resolve() for x in (cache,work,report))
    require(metadata.version("swmmanywhere")==VERSION,"Unexpected package version")
    manifest=verify_cache(site,cache)
    work.mkdir(parents=True,exist_ok=False)
    stage=work/"inputs";stage.mkdir()
    paths={role:stage/name for role,name in ROLE_NAMES.items()}
    for role,p in paths.items():shutil.copy2(cache/p.name,p)
    state={"record_type":"w8_offline_swmmanywhere_receipt","site":site,"upstream_package":VERSION,
           "upstream_commit":UPSTREAM,"cache_manifest_sha256":file_sha(cache/"cache_manifest.json"),
           "cache_manifest":manifest,"geometry_mode":geometry_mode,"status":"running","world_admission":"blocked_pending_independent_physical_validation",
           "scientific_acceptance":False,"registry_publication":False}
    write(report,state)
    try:
        from swmmanywhere.swmmanywhere import swmmanywhere,load_config
        from swmmanywhere.logging import set_verbose
        spec=SITES[site]
        state["spatial_inputs"]=spatial_checks(paths,spec["crs"])
        config={"base_dir":work,"project":site,"bbox":spec["bbox"],
                "address_overrides":paths,"parameter_overrides":spec["parameter_overrides"],
                "run_model":False}
        # The published upstream implementation deletes cached street data
        # if allowable_networks is overridden. Do not set that option here.
        default=load_config(validation=False)["graphfcn_list"]
        hooks=[]
        if geometry_mode=="reconciled":
            from .geometry_reconcile import register_hooks,pipeline_with_hooks
            hooks=register_hooks()
            config["graphfcn_list"]=pipeline_with_hooks(default)
        else:
            require(geometry_mode=="upstream","Unknown geometry mode")
        state["graph_functions"]=config.get("graphfcn_list",default)
        state["parameter_overrides"]=spec["parameter_overrides"]
        state["package_versions"]={k:metadata.version(k) for k in
            ("swmmanywhere","pyswmm","swmm-toolkit","numpy","networkx","affine","pywbt","rasterio")}
        set_verbose(True)
        with deny_python_network():
            inp,metrics=swmmanywhere(config)
        state["geometry_hook_reports"]=hooks
        if geometry_mode=="reconciled":require(len(hooks)==2,"Geometry hooks did not both execute")
        inp=Path(inp).resolve()
        require(inp.suffix.lower()==".inp" and inp.is_file() and work in inp.parents,"Upstream did not generate INP")
        require(metrics is None,"Unexpected self-comparison result")
        require(all(file_sha(paths[k])==v["sha256"] for k,v in manifest["files"].items()),"Generation mutated immutable staged source")
        verify_cache(site,cache)
        candidate=model(inp)
        result,_=profile(candidate,"projected_m",35)
        require(result["node_count"]>0 and result["link_count"]>0 and result["subcatchment_count"]>0,"Empty generated World")
        products={}
        for name in ("nodes.geoparquet","edges.geoparquet","subcatchments.geoparquet","graph.parquet"):
            p=inp.parent/name
            require(p.is_file(),"Missing upstream generated output: "+name)
            products[name]=file_sha(p)
        state.update(status="upstream_execution_completed",generated_inp_sha256=file_sha(inp),
                     candidate_profile=result,output_file_hashes=products,
                     download_file_hashes={k:v["sha256"] for k,v in manifest["files"].items()},
                     python_network_guard="passed",native_subprocess_network_guard="not_assessed",
                     reference_role="upstream spatial fixture, no same-site real sewer reference",
                     native_status="not_run",
                     limitations=["Inferred network; not as-built infrastructure.",
                                  "Upstream geodata fixture provenance, coverage and calibration not independently established.",
                                  "No RTC actuators are implied.",
                                  "No same-site observed/model response validation or scientific admission."])
        write(report,state)
        # The earlier same-byte in-process run intermittently produced
        # nonfinite runoff balance, while 18 independently launched runs
        # were finite/repeatable. Separate generator and validator processes.
        # No INP, forcing, physics or parameter edits here.
        from .native_repeatability import dependencies
        rain=dependencies(inp)
        env=dict(os.environ)
        env.update(PYTHONHASHSEED="0",OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1")
        dest=work/"native-original"
        state["native_validation_process"]="fresh_subprocess"
        write(report,state)
        subprocess.run([sys.executable,"-m","waterlab.native_repeatability","child",
                        "--inp",str(inp),"--out",str(dest),"--method","summary"],
                       check=True,timeout=300,env=env)
        native=json.loads((dest/"repeat_result.json").read_text())
        require(native["input_sha256"]==state["generated_inp_sha256"] and
                native["rainfall_sha256s"]==rain and dependencies(inp)==rain,
                "Fresh native process did not use exact generated model and forcing")
        state["native"]=native;state["native_status"]=native["status"]
        write(report,state)
        return state
    except Exception as e:
        state.update(status="failed" if state["status"]!="upstream_execution_completed" else state["status"],
                     failure_type=type(e).__name__,failure_reason=str(e)[:1000],
                     native_status="failed" if state["status"]=="upstream_execution_completed" else state.get("native_status","not_run"))
        write(report,state)
        raise

def main():
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=("fetch","run"));p.add_argument("--site",choices=SITES,required=True)
    p.add_argument("--cache",type=Path,required=True);p.add_argument("--work",type=Path);p.add_argument("--report",type=Path)
    p.add_argument("--geometry-mode",choices=("upstream","reconciled"),default="upstream")
    a=p.parse_args()
    if a.action=="fetch":public_cache(a.site,a.cache)
    else:
        require(a.work is not None and a.report is not None,"Work and receipt paths required")
        s=run(a.site,a.cache,a.work,a.report,a.geometry_mode)
        print(json.dumps({k:s.get(k) for k in ("site","status","geometry_mode","geometry_hook_reports","native_status","generated_inp_sha256","candidate_profile","native")},allow_nan=False))
        require(s["native_status"]=="passed_engineering_native","Generated original-forcing native gate failed")
        require(s["candidate_profile"]["structural_status"]=="passed","Generated World structural gate failed")
if __name__=="__main__":main()
