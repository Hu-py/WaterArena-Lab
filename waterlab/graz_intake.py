"""W8.11: exact independent Graz-West source intake, not simulated validation.

No training/tuning on its response data in this step; inspect actual archive,
native model and sensor/time metadata. Do not infer sensor-to-link mapping,
units, or rainfall coverage from names alone. Only aggregate metadata exported.
"""
from __future__ import annotations
import argparse
import csv
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import urllib.request
import zipfile
from .world_validity import model,profile,require,write,file_sha,parse_sections

URL="https://zenodo.org/records/15783832/files/data-set.zip?download=1"
MD5="307525c96633e977e144357e014acfc8"
SOURCE="10.5281/zenodo.15783832"
MAX=50*1024*1024

def fetch(path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    require(not path.exists(),"Refuse archive overwrite")
    with urllib.request.urlopen(urllib.request.Request(URL,headers={"User-Agent":"WaterArena research data intake/0.1"}),timeout=120) as r:
        data=r.read(MAX+1)
    require(0<len(data)<=MAX and hashlib.md5(data).hexdigest()==MD5,"Archive bytes differ from Zenodo record")
    path.write_bytes(data)

def time_summary(data):
    reader=csv.reader(io.StringIO(data.decode("utf-8-sig",errors="strict")),delimiter=",")
    header=next(reader,[])
    if len(header)==1:
        reader=csv.reader(io.StringIO(data.decode("utf-8-sig")),delimiter=";");header=next(reader,[])
    require(bool(header),"Empty CSV")
    count=parsed=aware=0;first=last=None;bad=0
    for row in reader:
        if not row:continue
        count+=1
        try:t=datetime.fromisoformat(row[0].replace("Z","+00:00"))
        except (ValueError,IndexError):bad+=1;continue
        parsed+=1
        if t.tzinfo is not None:
            aware+=1
            if first is None or t<first:first=t
            if last is None or t>last:last=t
    return {"header":header,"rows":count,"first_column_iso_parse_count":parsed,"offset_aware_count":aware,
            "unparsed_first_column_count":bad,"first_offset_aware":first.isoformat() if first else None,
            "last_offset_aware":last.isoformat() if last else None}

def intake(archive,out):
    archive,out=Path(archive).resolve(),Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    require(hashlib.md5(archive.read_bytes()).hexdigest()==MD5,"Wrong archive MD5")
    state={"record_type":"w8_independent_reference_intake","source_doi":SOURCE,"data_paper_doi":"10.3390/data11030045",
          "license":"CC BY 4.0 (Zenodo record)","archive_sha256":file_sha(archive),"archive_md5":MD5,
          "role":"new geographic candidate not used for London/Andorra generation tuning; observed evaluation not run",
          "scientific_acceptance":False,"world_admission":"blocked_pending_observation_binding_and_independent_review","status":"running"}
    write(out/"receipt.json",state)
    with zipfile.ZipFile(archive) as z:
        files=[i for i in z.infolist() if not i.is_dir()]
        require(len(files)<1000 and sum(i.file_size for i in files)<500*1024*1024,"Unreviewed archive expansion")
        require(all(not PurePosixPath(i.filename).is_absolute() and ".." not in PurePosixPath(i.filename).parts for i in files),"Unsafe archive path")
        require(len({i.filename for i in files})==len(files),"Duplicate archive path")
        state["inventory"]=[{"path":i.filename,"bytes":i.file_size} for i in files]
        model_files=[i for i in files if PurePosixPath(i.filename).suffix.lower()==".inp"]
        meta=[i for i in files if PurePosixPath(i.filename).name.lower()=="meta_data.json"]
        require(len(model_files)==1 and len(meta)==1,"Ambiguous source model/metadata")
        p=out/"reference.inp";p.write_bytes(z.read(model_files[0]))
        state["model_sha256"]=file_sha(p)
        write(out/"receipt.json",state)
        # Independently retain source metadata even if native text parser
        # does not yet support a section. Never rewrite original INP.
        metadata=z.read(meta[0]);state["metadata_sha256"]=hashlib.sha256(metadata).hexdigest()
        raw_meta=metadata.decode("utf-8-sig")
        try:
            parsed=json.loads(raw_meta,parse_constant=lambda v: (_ for _ in ()).throw(ValueError("Nonfinite JSON token "+v)))
            state["metadata_status"]="parsed_strict";state["metadata_root_keys"]=list(parsed) if isinstance(parsed,dict) else []
        except (ValueError,UnicodeError) as exc:
            state["metadata_status"]="review_required_invalid_source_json"
            state["metadata_root_keys"]=[]
            state["metadata_parse_error"]=str(exc)
            if isinstance(exc,json.JSONDecodeError):
                state["metadata_error_context"]=raw_meta[max(0,exc.pos-45):exc.pos+45]
        # Source metadata remains exact; do not silently fill missing units or IDs.
        write(out/"receipt.json",state)
        state["native_dependency_counts"]={};state["native_gage_sources"]=[]
        try:
            # Data paper documents EPSG:31256.
            s=parse_sections(p.read_text(encoding="utf-8-sig"))
            state["native_dependency_counts"]={k:len(s.get(k,[])) for k in ("RAINGAGES","TIMESERIES","DWF","INFLOWS","RDII","CONTROLS","FILES","CURVES","PATTERNS","POLLUTANTS","SNOWPACKS")}
            state["native_gage_sources"]=[{"format":r[1],"interval":r[2],"source_type":r[4]} for r in s.get("RAINGAGES",[]) if len(r)>4]
            m=model(p);state["structural_profile"]=profile(m,"projected_m")[0]
            state["native_inventory_status"]="profiled"
        except (ValueError,KeyError,IndexError,UnicodeError) as exc:
            state["native_inventory_status"]="review_required"
            state["native_inventory_reason"]=str(exc)[:300]
        write(out/"receipt.json",state)
        # Summarize actual CSV columns/time coverage, not data rows.
        targets=[i for i in files if i.filename.lower().endswith(".csv") and any(k in i.filename.lower().replace("_"," ") for k in ("hydraulic data","precipitation data","wet weather","wet-weather","events"))]
        state["observation_files"]=[]
        for i in targets:
            data=z.read(i)
            try:row=time_summary(data)
            except (UnicodeError,ValueError,csv.Error) as e:row={"status":"review_required","reason":type(e).__name__}
            state["observation_files"].append({"path":i.filename,"sha256":hashlib.sha256(data).hexdigest(),**row})
        require(state["observation_files"],"No observation files identified; inspect exact archive inventory")
        state["status"]="source_inventory_completed" if state["native_inventory_status"]=="profiled" and state["metadata_status"]=="parsed_strict" else "source_inventory_completed_review_required"
        state["observed_response_evaluation"]="blocked_pending_exact_sensor_port_unit_time_and_event_contract"
        write(out/"receipt.json",state)
    print(json.dumps({k:state[k] for k in ("status","model_sha256","archive_sha256","metadata_status","metadata_root_keys","native_inventory_status","native_dependency_counts","native_gage_sources","observation_files")},allow_nan=False))
    return state

def main():
    p=argparse.ArgumentParser();p.add_argument("--archive",type=Path,required=True);p.add_argument("--out",type=Path,required=True);p.add_argument("--fetch",action="store_true")
    a=p.parse_args()
    if a.fetch:fetch(a.archive)
    intake(a.archive,a.out)
if __name__=="__main__":main()
