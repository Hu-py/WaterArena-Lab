"""Graz R05 source/forcing/measurement binding audit, not a holdout score.

Pichler et al. (2026), doi:10.3390/data11030045, Zenodo 15783832.
The published model was calibrated using dry and wet weather. No claim that
its calibration events are excluded from the archived observation record.
Raw archive and native model remain ephemeral, no private data.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import io
import json
import math
from pathlib import Path
import re
import zipfile
from .graz_intake import fetch, MD5
from .world_validity import parse_sections, model, file_sha, write, require

ARCHIVE_SHA="9721c4c9682cf60422a06f88cf7a8c1480f2bd8a5bc5a583368f3b872b1a98aa"
MODEL_SHA="f57bff9c5ad3f1055101b78ce1e1d186ab0225189d0862f6d2fcc35728df7932"
META_SHA="f87fecfe3546f1f42c4242df7691559154f206a6033fa209394716589a810e29"
STATIONS=("0033900601","0033901401","0033901601")
PAPER="10.3390/data11030045"

def metadata_review(raw):
    """Only exact unquoted manufacturer '?' placeholders -> unknown.
    Do not infer a value or repair unrelated errors, preserve raw SHA separately.
    """
    try:return json.loads(raw),[]
    except json.JSONDecodeError:pass
    pattern=r'(?m)^([ \t]*"manufacturer"[ \t]*:[ \t]*)\?([ \t]*[,}])'
    corrected,n=re.subn(pattern,r'\g<1>null\g<2>',raw)
    require(n>0,"No known metadata placeholder")
    return json.loads(corrected),[{"field":"manufacturer","original":"?","derived":None,"count":n,"status":"unknown_not_imputed"}]

def fields(obj,path=""):
    if isinstance(obj,dict):
        for k,v in obj.items():yield from fields(v,path+"/"+str(k))
    elif isinstance(obj,list):
        for i,v in enumerate(obj):yield from fields(v,path+"/"+str(i))
    else:yield path,obj

def parse_time(raw):
    t=datetime.fromisoformat(raw.replace("Z","+00:00"))
    require(t.tzinfo is not None and t.utcoffset() is not None,"Naive timestamp")
    return t.astimezone(timezone.utc)

def csv_rows(z,path):
    return csv.DictReader(io.StringIO(z.read(path).decode("utf-8-sig")))

def series_audit(z,path,timestamp="time"):
    reader=csv_rows(z,path);heads=reader.fieldnames
    require(heads and timestamp in heads,"No exact timestamp column")
    n=0;seen=set();duplicate=0;out_of_order=0;prev=None;offsets=Counter();interval=Counter();stats={k:{"finite":0,"blank":0,"invalid":0,"negative":0,"zero":0,"min":None,"max":None} for k in heads if k!=timestamp}
    for row in reader:
        raw=row[timestamp];t=parse_time(raw);n+=1
        offsets[str(datetime.fromisoformat(raw.replace("Z","+00:00")).utcoffset())]+=1
        duplicate+=int(t in seen);seen.add(t)
        if prev is not None:
            delta=int((t-prev).total_seconds());out_of_order+=int(delta<0)
            interval[delta]+=1
        prev=t
        for key,s in stats.items():
            raw=(row.get(key) or "").strip()
            if not raw:s["blank"]+=1;continue
            try:v=float(raw)
            except ValueError:s["invalid"]+=1;continue
            if not math.isfinite(v):s["invalid"]+=1;continue
            s["finite"]+=1;s["negative"]+=int(v<0);s["zero"]+=int(v==0)
            s["min"]=v if s["min"] is None else min(v,s["min"])
            s["max"]=v if s["max"] is None else max(v,s["max"])
    return {"path":path,"row_count":n,"unique_utc_timestamps":len(seen),"duplicate_timestamp_rows":duplicate,
            "out_of_order_rows":out_of_order,"utc_offsets":dict(offsets),"common_intervals_seconds":interval.most_common(6),
            "first_utc":min(seen).isoformat() if seen else None,"last_utc":max(seen).isoformat() if seen else None,
            "variables":stats}

def binding_candidates(meta,m,sections):
    """Exact metadata/native IDs are evidence; proximity is only a candidate."""
    from pyproj import Transformer
    transform=Transformer.from_crs("EPSG:4326","EPSG:31256",always_xy=True)
    found=[]
    def visit(x,path=""):
        if isinstance(x,dict):
            lower={str(k).lower():k for k in x}
            lat=lower.get("latitude",lower.get("lat"));lon=lower.get("longitude",lower.get("lon",lower.get("lng")))
            if lat is not None and lon is not None:
                try:
                    la,lo=float(x[lat]),float(x[lon])
                    require(46<la<49 and 14<lo<17,"Outside reviewed Graz region")
                    a,b=transform.transform(lo,la)
                    require(math.isfinite(a) and math.isfinite(b),"Invalid projected point")
                    closest=sorted(((math.dist((a,b),v),k) for k,v in m["coordinates"].items()),key=lambda x:x[0])[:6]
                    symbols=[(math.dist((a,b),(float(r[1]),float(r[2]))),r[0]) for r in sections.get("SYMBOLS",[]) if len(r)>=3]
                    found.append({"metadata_path":path,"nearest_native_nodes":[{"native_id":k,"distance_m":d} for d,k in closest],
                                  "nearest_rain_symbols":[{"native_id":k,"distance_m":d} for d,k in sorted(symbols)[:3]],
                                  "status":"candidate_only_no_sensor_port_or_gage_mapping_approval"})
                except (TypeError,ValueError,OverflowError):pass
            for k,v in x.items():visit(v,path+"/"+str(k))
        elif isinstance(x,list):
            for i,v in enumerate(x):visit(v,path+"/"+str(i))
    visit(meta)
    return found

def parse_model_clock(opt):
    def dt(day,hour):
        return datetime.strptime(opt[day]+" "+opt[hour],"%m/%d/%Y %H:%M:%S")
    return dt("START_DATE","START_TIME"),dt("END_DATE","END_TIME")

def native_original(inp,out,sections,options):
    """Run exactly the archived native model if self-contained and bounded."""
    start,end=parse_model_clock(options);h=(end-start).total_seconds()
    external=[r for r in sections.get("TIMESERIES",[]) if any(x.upper()=="FILE" for x in r[1:])]
    require(not external and not sections.get("FILES") and all(r[4].upper()=="TIMESERIES" for r in sections.get("RAINGAGES",[])),
            "Original model has external dependencies requiring source review")
    require(0<h<=86400*2,"Original model horizon outside bounded two-day diagnostic")
    # Existing exact-input sampler reads all native state, no physical change.
    from .reference_subworld import native_summary
    r=native_summary(inp,out,sample_seconds=300)
    return {"status":r["status"],"original_model_clock_start":start.isoformat(),"original_model_clock_end":end.isoformat(),
            "clock_timezone":"not_established","native":r,
            "scope":"archived original forcing only, not observed event validation"}

def run(archive,out,execute_original=False):
    archive,out=Path(archive).resolve(),Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    require(file_sha(archive)==ARCHIVE_SHA,"Archive pin mismatch")
    state={"record_type":"graz_r05_source_binding_audit","status":"running","source_doi":"10.5281/zenodo.15783832",
           "data_paper_doi":PAPER,"archive_sha256":ARCHIVE_SHA,"original_model_sha256":MODEL_SHA,
           "calibration_split":"published model dry/wet calibrated; exact source calibration events unknown",
           "scientific_acceptance":False,"world_admission":"blocked","observed_evaluation":"not_run"}
    write(out/"receipt.json",state)
    with zipfile.ZipFile(archive) as z:
        p=out/"original.inp";p.write_bytes(z.read("sewer model/model.inp"));require(file_sha(p)==MODEL_SHA,"Native model pin mismatch")
        raw=z.read("meta_data.json");mp=out/"original_metadata.json";mp.write_bytes(raw);require(file_sha(mp)==META_SHA,"Metadata pin mismatch")
        try:
            meta,changes=metadata_review(raw.decode("utf-8-sig"))
            state["metadata_review"]={"status":"derived_review_view","raw_sha256":META_SHA,"explicit_unknown_replacements":changes,
                                      "root_keys":list(meta),"field_paths_and_relevant_values":[{"path":k,"value":v} for k,v in fields(meta) if any(x in k.lower() for x in ("unit","limit","range","sensor","station","manufacturer","gap","timestamp","location","site","offset","resolution","volume","min","max","flow_rate","water_level")) and len(str(v))<700][:180]}
        except (ValueError,UnicodeError) as e:
            meta={};state["metadata_review"]={"status":"blocked","reason":str(e)[:300],"raw_sha256":META_SHA}
        s=parse_sections(p.read_text(encoding="utf-8-sig"));m=model(p)
        options={r[0].upper():r[1] for r in s["OPTIONS"] if len(r)>=2}
        state["model_options"]=options
        state["rain_gages"]=s.get("RAINGAGES",[])
        state["rain_symbols"]=s.get("SYMBOLS",[])
        state["native_series"]=s.get("TIMESERIES",[])[:30]
        state["native_series_count"]=len(s.get("TIMESERIES",[]))
        state["outfalls"]=s.get("OUTFALLS",[])
        state["weirs"]=s.get("WEIRS",[])
        # Candidate IDs around the actual native weirs and named CSO structures.
        boundary_ids={r[0].upper() for r in s.get("OUTFALLS",[])}
        structure_nodes={x.upper() for r in s.get("WEIRS",[]) for x in r[1:3]}|boundary_ids
        state["native_boundary_links"]=[{"native_id":k,**e} for k,e in m["links"].items() if e["from"] in structure_nodes or e["to"] in structure_nodes][:80]
        state["geo_candidate_bindings"]=binding_candidates(meta,m,s)
        state["direct_station_ids"]={station:[r[0] for r in s.get("RAINGAGES",[]) if station in r[0] or (len(r)>5 and station in r[5])] for station in STATIONS}
        state["hydraulic_audit"]=[]
        for name in ("inflow-analogue","inflow-digital","overflow","chamber"):
            state["hydraulic_audit"].append(series_audit(z,"hydraulic data/"+name+".csv"))
        state["rainfall_audit"]=[series_audit(z,"precipitation data/"+k+".csv") for k in STATIONS]
        reader=csv_rows(z,"evaluations/precipitation_events.csv");windows=[]
        for idx,row in enumerate(reader):
            try:
                a,b=parse_time(row["start"]),parse_time(row["end"]);require(a<b,"Invalid event interval")
                windows.append({"catalogue_index":idx,"start_utc":a.isoformat(),"end_utc":b.isoformat(),"duration_hours":(b-a).total_seconds()/3600})
            except (ValueError,KeyError):continue
        state["catalogue"]={"event_count":len(windows),"candidate_event_windows":windows[:12],"selection_scope":"catalogue order only, no score-based selection"}
        write(out/"receipt.json",state)
        if execute_original:
            try:state["original_native_run"]=native_original(p,out/"native-original",s,options)
            except Exception as e:state["original_native_run"]={"status":"blocked_or_failed","reason":type(e).__name__+": "+str(e)[:500]}
        else:state["original_native_run"]={"status":"not_requested"}
        state["status"]="source_binding_audit_completed"
        state["next_blockers"]=["Source-evidenced sensor-to-native-port bindings and measurement limits",
            "Three gauge-to-native TIMESERIES mappings and observed rainfall coverage/gap contract",
            "Native clock/timezone and warm-up/event selection; no new calibration leakage",
            "Same-site generated geography and independently audited response criteria; no cross-site transfer claim"]
        require(file_sha(p)==MODEL_SHA and file_sha(mp)==META_SHA and file_sha(archive)==ARCHIVE_SHA,"Source changed")
        write(out/"receipt.json",state)
    print(json.dumps({k:state[k] for k in ("status","model_options","rain_gages","native_series","outfalls","weirs","direct_station_ids","geo_candidate_bindings","catalogue","original_native_run")},allow_nan=False))
    return state

def main():
    p=argparse.ArgumentParser();p.add_argument("--archive",type=Path,required=True);p.add_argument("--out",type=Path,required=True);p.add_argument("--fetch",action="store_true");p.add_argument("--execute-original",action="store_true")
    a=p.parse_args()
    if a.fetch:fetch(a.archive)
    run(a.archive,a.out,a.execute_original)
if __name__=="__main__":main()
