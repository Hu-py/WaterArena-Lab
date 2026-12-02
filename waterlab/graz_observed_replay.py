"""Graz R05 archived-model replay with recorded rain tips, not a held-out test.

Source: Pichler et al. (2026), doi:10.3390/data11030045, sections 2.1,
3.2--3.4, 3.7--3.8, 4; Zenodo 15783832. All parameter changes are forbidden.
Three distinct dates selected by predeclared coverage and calendar rules,
not by response fit. Candidate sensor bindings are structural hypotheses.
Do not use these scores for World admission or claim model calibration split.
"""
from __future__ import annotations
import argparse
import csv
from datetime import datetime,timedelta,timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import struct
import sys
import zipfile
from .graz_binding_audit import ARCHIVE_SHA,MODEL_SHA,STATIONS,PAPER,csv_rows,parse_time
from .graz_intake import fetch
from .world_validity import parse_sections,model,require,file_sha,write
from .hydrology_diagnostics import runoff_ledger
from .swmm_tools import report_diagnostics
from .observed_evaluation import score

CET=timezone(timedelta(hours=1))
MINUTE=timedelta(minutes=1)
SOURCE="10.5281/zenodo.15783832"
# Dates from source paper section 4. Treat stated days inclusively and
# pad by one local day, a conservative development decision. Not exhaustive.
RAIN_GAPS={
    "0033900601":[("2009-06-30","2009-08-29"),("2009-12-08","2010-09-26")],
    "0033901401":[("2008-06-01","2008-11-28")],
    "0033901601":[("2009-10-09","2009-11-05")]
}
SEWER_GAPS=[("2009-08-10","2009-10-22"),("2010-04-01","2010-04-30"),
            ("2010-11-05","2010-11-23"),("2011-01-07","2011-01-17")]
PORTS={"inflow":{"native_id":"C_6500050","quantity":"flow","file":"hydraulic data/inflow-analogue.csv","column":"flow_rate","factor":.001},
       "overflow":{"native_id":"C_AR05","quantity":"flow","file":"hydraulic data/overflow.csv","column":"flow_rate","factor":.001},
       "chamber":{"native_id":"J_R05","quantity":"depth","file":"hydraulic data/chamber.csv","column":"water_level","factor":1.}}
# Analogue upper limit is 2500 L/s. Exclude near-limit values from one
# provisional comparison at a conservative predeclared 2400 L/s cutoff;
# source does not establish that every value below this is uncensored.
ANALOG_CENSOR_M3S=2.4
CLOCK_KEYS={"START_DATE","START_TIME","REPORT_START_DATE","REPORT_START_TIME","END_DATE","END_TIME","REPORT_STEP"}

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def minute(t):
    return t.replace(second=0,microsecond=0)

def local_day(s):
    return datetime.fromisoformat(s).replace(tzinfo=CET).astimezone(timezone.utc)

def overlaps(a,b,gaps):
    return any(a<local_day(y)+timedelta(days=2) and b>local_day(x)-timedelta(days=1) for x,y in gaps)

def bins(tips,start,end):
    require(start==minute(start) and end==minute(end) and end>start,"Minute-aligned horizon")
    result={start+i*MINUTE:0 for i in range(int((end-start).total_seconds()/60))}
    total=0
    for t,count in tips.items():
        if start<=t<end:
            require(isinstance(count,int) and count>=0,"Invalid minute tip count")
            result[minute(t)]+=count;total+=count
    require(sum(result.values())==total,"Tip mass not conserved")
    return result

def read_tips(z,station):
    data={}
    for row in csv_rows(z,"precipitation data/"+station+".csv"):
        t=parse_time(row["time"]);v=float(row[station])
        require(t not in data and abs(v-.1)<1e-9,"Unexpected rain observation or duplicate")
        data[t]=1
    require(bool(data),"Empty station")
    return data

def read_obs(z,port):
    d={}
    for row in csv_rows(z,port["file"]):
        t=parse_time(row["time"]);require(t not in d,"Duplicate observation clock")
        value=row[port["column"]].strip()
        if not value:d[t]=None;continue
        v=float(value)*port["factor"];require(math.isfinite(v),"Invalid unmarked observation");d[t]=v
    return d

def check_bindings(m,s):
    r={x[0]:x for x in s["RAINGAGES"]}
    require(set(r)=={"RG_"+k for k in STATIONS},"Station set differs")
    for k in STATIONS:
        require(r["RG_"+k][1:]==["VOLUME","0:01","1","TIMESERIES","TS_"+k],"Rain gage semantics changed")
    # Exact topology supports the candidate flow paths, not the exact sensor
    # cross-section or chamber depth datum. Keep this explicit in receipt.
    links=m["links"]
    require(links["C_6500050"]["to"]=="J_R05" and links["W_R05"]["from"]=="J_R05"
            and links["W_R05"]["to"]=="J_WR05" and links["C_AR05"]["from"]=="J_WR05"
            and links["C_AR05"]["to"]=="O_6509059" and links["C_DR05"]["from"]=="J_R05","R05 topology changed")
    require([k for k,v in links.items() if v["to"]=="J_R05"]==["C_6500050"],"Ambiguous chamber upstream link")
    require(m["flow_units"]=="LPS" and not s.get("FILES") and not any("FILE" in [v.upper() for v in x[1:]] for x in s["TIMESERIES"]),"Unreviewed model dependency")
    require(len(s["TIMESERIES"])==6 and all(len(x)==3 and float(x[-1])==0 for x in s["TIMESERIES"]),"Not the exact archived rainfall placeholder")

def choose(z,tips,obs):
    """No fitting, no event selection by simulation score or flow magnitude."""
    events=[]
    for idx,row in enumerate(csv_rows(z,"evaluations/precipitation_events.csv")):
        a,b=parse_time(row["start"]),parse_time(row["end"])
        events.append((idx,a,b,row))
    selected=[];counters={}
    for year in (2009,2010,2011):
        rejected=CounterLike();chosen=None
        for idx,a,b,row in sorted(events,key=lambda x:x[1]):
            if a.astimezone(CET).year!=year:continue
            dur=(b-a).total_seconds()/3600
            if a!=minute(a) or b!=minute(b) or not 1<=dur<=12:rejected.add("duration_or_grid");continue
            start=a-timedelta(hours=24);end=b+timedelta(hours=6)
            if any(start<min(tips[k]) or end>max(tips[k]) or overlaps(start,end,RAIN_GAPS[k]) for k in STATIONS):
                rejected.add("station_extent_or_documented_gap");continue
            if overlaps(a,end,SEWER_GAPS):rejected.add("documented_sewer_gap");continue
            totals={k:sum(v for t,v in tips[k].items() if a<=t<b) for k in STATIONS}
            if not all(v>0 for v in totals.values()):rejected.add("no_recorded_event_tip_at_a_station");continue
            counts={k:sum(v is not None for t,v in obs[k].items() if a<=t<end) for k in PORTS}
            # At least half the nominal 3-minute cadence across event+6h;
            # check availability only, not the hydraulic magnitudes.
            minimum=max(20,int((end-a).total_seconds()/180*.5))
            if min(counts.values())<minimum:rejected.add("insufficient_observation_availability");continue
            chosen={"event_id":"GRAZ-R05-SRC-"+str(idx).zfill(3),"catalogue_index":idx,"year":year,
                    "start_utc":a.isoformat(),"end_utc":b.isoformat(),"warmup_start_utc":start.isoformat(),"replay_end_utc":end.isoformat(),
                    "tip_counts_event":totals,"catalogue_rain_mm":{k:float(row["sum_"+k]) if row.get("sum_"+k,"").strip() else None for k in STATIONS},
                    "observed_available_rows_event_plus_tail":counts,"eligibility":"first eligible catalogue event in year; no fit selection"}
            selected.append(chosen);break
        counters[str(year)]={"rejected_before_selection":rejected.d,"selected":chosen is not None}
    return selected,counters

class CounterLike:
    def __init__(self):self.d={}
    def add(self,k):self.d[k]=self.d.get(k,0)+1

def variant(original,event,tips):
    a,b=parse_time(event["warmup_start_utc"]),parse_time(event["replay_end_utc"])
    start,end=a.astimezone(CET),b.astimezone(CET)
    options={"START_DATE":start.strftime("%m/%d/%Y"),"START_TIME":start.strftime("%H:%M:%S"),
             "REPORT_START_DATE":start.strftime("%m/%d/%Y"),"REPORT_START_TIME":start.strftime("%H:%M:%S"),
             "END_DATE":end.strftime("%m/%d/%Y"),"END_TIME":end.strftime("%H:%M:%S"),"REPORT_STEP":"00:01:00"}
    s=parse_sections(original);parts=[];sec=None;found=set();times=0
    rain={}
    for k in STATIONS:
        r=bins(tips[k],a,b);rain[k]={"minute_count":len(r),"tip_count":sum(r.values()),"recorded_depth_mm":sum(r.values())/10,
                                     "source_values":"0.1 mm per recorded tip; no recorded tip -> zero for this diagnostic only"}
    for raw in original.splitlines(keepends=True):
        t=raw.strip()
        if t.startswith("["):
            sec=t.split("]",1)[0][1:].upper()
            parts.append(raw)
            if sec=="TIMESERIES":
                times+=1
                for k in STATIONS:
                    r=bins(tips[k],a,b)
                    for dt,count in r.items():
                        parts.append("TS_"+k+" "+dt.astimezone(CET).strftime("%m/%d/%Y %H:%M")+" "+f"{count/10:.1f}"+"\n")
                    parts.append("TS_"+k+" "+end.strftime("%m/%d/%Y %H:%M")+" 0.0\n")
            continue
        if sec=="TIMESERIES":
            if not t or t.startswith(";"):parts.append(raw)
            continue
        if sec=="OPTIONS" and t and not t.startswith(";"):
            k=t.split()[0].upper()
            if k in options:
                require(k not in found,"Duplicate clock option");found.add(k);parts.append(k+" "+options[k]+"\n");continue
        parts.append(raw)
    require(times==1 and found==CLOCK_KEYS,"Required clock/forcing fields absent")
    result="".join(parts);new=parse_sections(result)
    def physical(sections):
        d={k:v for k,v in sections.items() if k!="TIMESERIES"}
        d["OPTIONS"]=[v for v in d["OPTIONS"] if v[0].upper() not in CLOCK_KEYS]
        return d
    require(physical(s)==physical(new),"Physical World sections changed")
    require(all(new["RAINGAGES"]==s["RAINGAGES"] for _ in (0,)),"Rain station semantics changed")
    return result,{"physical_sections_sha256":digest(physical(s)),"clock_changes":options,"rainfall":rain,
                   "forcing_sha256":digest(new["TIMESERIES"]),"physical_sections_unchanged":True}

def reporting_copy(original):
    """Native output selection only, no changes to physics, event or solver."""
    before=parse_sections(original)
    selectors={"NODES":["NODES","J_R05"],"LINKS":["LINKS","C_6500050","C_AR05","W_R05"]}
    report=before.get("REPORT",[])
    aliases={"NODE":"NODES","LINK":"LINKS"}
    def key(row):return aliases.get(row[0].upper(),row[0].upper())
    require(not any(r[0].upper()=="DISABLED" and r[1].upper()=="YES" for r in report),"Source reporting disabled; review required")
    rows=[r for r in report if key(r) not in selectors]
    rows+=list(selectors.values())
    result=[];active=False;done=False
    for line in original.splitlines(keepends=True):
        t=line.strip()
        if t.startswith("["):
            active=t.split("]",1)[0][1:].upper()=="REPORT"
            if active:
                require(not done,"Duplicate REPORT section");done=True
                result.append("[REPORT]\n"+"\n".join(" ".join(r) for r in rows)+"\n");continue
        if not active:result.append(line)
    if not done:result.append("\n[REPORT]\n"+"\n".join(" ".join(r) for r in rows)+"\n")
    result="".join(result);after=parse_sections(result)
    require({k:v for k,v in before.items() if k!="REPORT"}=={k:v for k,v in after.items() if k!="REPORT"},"Reporting selection changed native configuration")
    require([r for r in report if key(r) not in selectors]==[r for r in after["REPORT"] if key(r) not in selectors],"Non-selector report options changed")
    require({key(r):r for r in after["REPORT"] if key(r) in selectors}==selectors,"Missing target reports")
    return result,{"original_report":report,"execution_report":after["REPORT"],"only_output_selectors_changed":True,
                   "scope":"reporting nodes/links only; unchanged physical model and original aggregation settings"}

def raw_binary_report_grid(binary,wrapper_times,expected_start,expected_end,step_seconds):
    """Verify the actual SWMM binary REAL8 dates, not the wrapper's labels.

    EPA SWMM 5.2.4 output.c: each period begins with REAL8 reportDate.
    Footer: IDStartPos, InputStartPos, OutputStartPos, Nperiods, ErrorCode,
    MAGICNUMBER (six little-endian INT4 fields in this Linux pilot).
    datetime.c DateDelta=693594. PySWMM 2.1.0 Output.open adds a Julian
    epoch and truncates microseconds, which can label a minute 1 s early.
    The raw binary dates, declared report grid and period indices must
    independently agree within 1 ms. Never round real observed clock lag.
    """
    require(step_seconds==60 and wrapper_times and expected_start.tzinfo is None and expected_end.tzinfo is None,"Unexpected report contract")
    path=Path(binary);size=path.stat().st_size;magic=516114522
    require(size>52,"Truncated native binary")
    n_expected=int((expected_end-expected_start).total_seconds()/step_seconds)
    require(n_expected>=1 and expected_start+timedelta(seconds=n_expected*step_seconds)==expected_end,
            "Configured native horizon not exactly divisible by report step")
    epoch=datetime.fromordinal(693594)
    mapping={};maximum=0.;raw_first=raw_last=None;max_wrapper_delta=0.
    with path.open("rb") as f:
        header=struct.unpack("<7i",f.read(28))
        f.seek(-24,2);ids,input_pos,output_pos,periods,error,tail_magic=struct.unpack("<6i",f.read(24))
        require(header[0]==tail_magic==magic and 28<=ids<=input_pos<=output_pos<size-24 and error==0,
                "Unsupported/corrupt SWMM binary header/footer or native error")
        require(periods==len(wrapper_times)==n_expected,"Binary period count does not cover configured report horizon")
        byte_count=size-24-output_pos
        require(byte_count%periods==0,"Native result records have inconsistent stride")
        stride=byte_count//periods
        require(stride>=8 and stride%4==0,"Unreviewed native result record layout")
        for i,label in enumerate(wrapper_times):
            f.seek(output_pos+i*stride);days=struct.unpack("<d",f.read(8))[0]
            require(math.isfinite(days) and 35000<days<50000,"Invalid native date serial")
            raw=epoch+timedelta(days=days)
            expected=expected_start+timedelta(seconds=(i+1)*step_seconds)
            err=abs((raw-expected).total_seconds())
            require(err<=.001,"Raw native period date differs from configured grid: "+raw.isoformat()+" vs "+expected.isoformat())
            maximum=max(maximum,err)
            if raw_first is None:raw_first=raw.isoformat()
            raw_last=raw.isoformat()
            # Wrapper keys identify output array positions only. Do not use
            # them as observation timestamps; raw native records determine dates.
            require(label not in mapping and label.tzinfo is None,"Duplicate/aware wrapper label")
            wrapper_delta=abs((label-expected).total_seconds())
            require(wrapper_delta<=1.001,"Wrapper label disagrees with native record index beyond known numeric truncation")
            max_wrapper_delta=max(max_wrapper_delta,wrapper_delta);mapping[label]=expected
    return mapping,{"max_abs_raw_binary_date_residual_seconds":maximum,"raw_date_tolerance_seconds":.001,
                    "max_abs_wrapper_label_error_seconds":max_wrapper_delta,
                    "raw_binary_first_report":raw_first,"raw_binary_last_report":raw_last,
                    "wrapper_first_report":wrapper_times[0].isoformat(),"wrapper_last_report":wrapper_times[-1].isoformat(),
                    "first_normalized":next(iter(mapping.values())).isoformat(),"last_normalized":list(mapping.values())[-1].isoformat(),
                    "period_count":periods,"record_stride_bytes":stride,"binary_swmm_version_code":header[1],
                    "scope":"binary REAL8 dates independently verified against configured report grid; no lag fit or observation time shift"}

def native_child(inp,out):
    from swmm.toolkit import solver
    from pyswmm import Output
    from swmm.toolkit.shared_enum import LinkAttribute,NodeAttribute
    inp,out=Path(inp).resolve(),Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    src=file_sha(inp);rpt=out/"native.rpt";binary=out/"native.out"
    text,reporting=reporting_copy(inp.read_text(encoding="utf-8-sig"))
    execution=out/"reporting.inp";execution.write_text(text)
    execution_sha=file_sha(execution)
    write(out/"receipt.json",{"status":"running","input_sha256":src,"execution_inp_sha256":execution_sha,"reporting":reporting})
    cwd=Path.cwd()
    try:
        os.chdir(inp.parent);solver.swmm_run(str(execution),str(rpt),str(binary))
    finally:os.chdir(cwd)
    require(file_sha(inp)==src and file_sha(execution)==execution_sha,"Native input mutated")
    text=rpt.read_text(errors="replace");diag=report_diagnostics(text);ledger=runoff_ledger(text)
    with Output(str(binary)) as result:
        times=result.times
        options={r[0].upper():r[1] for r in parse_sections(inp.read_text(encoding="utf-8-sig"))["OPTIONS"]}
        expected_start=datetime.strptime(options["REPORT_START_DATE"]+" "+options["REPORT_START_TIME"],"%m/%d/%Y %H:%M:%S")
        expected_end=datetime.strptime(options["END_DATE"]+" "+options["END_TIME"],"%m/%d/%Y %H:%M:%S")
        mapping,grid=raw_binary_report_grid(binary,times,expected_start,expected_end,result.report)
        # Record dates and available reports even if port lookup later fails.
        nodes={x.upper():x for x in result.nodes};links={x.upper():x for x in result.links}
        report_inventory={"nodes":sorted(nodes),"links":sorted(links)}
        write(out/"receipt.json",{"status":"report_grid_verified","input_sha256":src,"execution_inp_sha256":execution_sha,
            "reporting":reporting,"report_grid":grid,"report_inventory":report_inventory,"report_sha256":file_sha(rpt),"binary_sha256":file_sha(binary)})
        require(all(v["native_id"] in (links if v["quantity"]=="flow" else nodes) for v in PORTS.values()) and "W_R05" in links,
                "Requested output port missing: "+str(report_inventory))
        ids={k:(links if v["quantity"]=="flow" else nodes)[v["native_id"]] for k,v in PORTS.items()}
        streams={}
        for k,v in PORTS.items():
            data=result.link_series(ids[k],LinkAttribute.FLOW_RATE) if v["quantity"]=="flow" else result.node_series(ids[k],NodeAttribute.INVERT_DEPTH)
            require(set(data)==set(times),"Binary time-series grid differs")
            vals={mapping[t].replace(tzinfo=CET).astimezone(timezone.utc).isoformat():float(val)*v["factor"] for t,val in data.items()}
            require(all(math.isfinite(v) for v in vals.values()),"Nonfinite binary native state")
            streams[k]=vals
        weir=next(x for x in result.links if x.upper()=="W_R05")
        weir_flow=result.link_series(weir,LinkAttribute.FLOW_RATE)
        require(set(weir_flow)==set(times),"Weir binary time-series grid differs")
        streams["weir"]={mapping[t].replace(tzinfo=CET).astimezone(timezone.utc).isoformat():float(v)/1000 for t,v in weir_flow.items()}
        require(all(math.isfinite(v) for v in streams["weir"].values()),"Nonfinite weir flow")
        counts=list(result.project_size)
    re=diag["runoff_continuity_error_pct"];fe=diag["routing_continuity_error_pct"]
    ok=re is not None and fe is not None and abs(re)<=5 and abs(fe)<=5 and not ledger["nonfinite_terms"] and not diag["error_lines"]
    p=out/"streams.json";write(p,streams)
    state={"status":"passed_engineering_native" if ok else "failed_engineering_native_gate","input_sha256":src,
           "report_sha256":file_sha(rpt),"binary_sha256":file_sha(binary),"streams_sha256":file_sha(p),"execution_inp_sha256":execution_sha,"reporting":reporting,"report_inventory":report_inventory,
           "reported_period_count":len(times),"first_report_local":mapping[times[0]].isoformat(),"last_report_local":mapping[times[-1]].isoformat(),"report_grid":grid,
           "native_project_size":counts,"runoff_continuity_error_pct":re,"routing_continuity_error_pct":fe,
           "native_warning_count":len(diag["warning_lines"]),"native_error_count":len(diag["error_lines"]),"runoff_ledger":ledger}
    write(out/"receipt.json",state)

def run(archive,out):
    archive,out=Path(archive).resolve(),Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    require(file_sha(archive)==ARCHIVE_SHA,"Archive pin mismatch")
    state={"record_type":"graz_r05_archived_model_observed_replay","status":"running","archive_sha256":ARCHIVE_SHA,"source_model_sha256":MODEL_SHA,
           "source_doi":SOURCE,"data_paper_doi":PAPER,"split":"source_replay_development","scientific_acceptance":False,
           "observed_data":True,"formal_holdout":False,"world_admission":"blocked","port_binding_status":"topology_evidenced_candidate_not_reviewed",
           "clock_contract":"source fixed UTC+01 converted to naive SWMM local standard clock, assumed for DWF patterns",
           "rainfall_contract":"floor UTC tip to one-minute VOLUME interval; 0.1mm/tip; no recorded tip treated as zero only in diagnostic, station uptime not proven",
           "documented_gap_policy":"paper section 4 dates inclusive, padded one day; not exhaustive",
           "port_hypotheses":PORTS,"analogue_upper_censor_m3s":ANALOG_CENSOR_M3S,
           "initial_state":"original cold start with 24-hour warmup from recorded rain, not established historical initial condition",
           "observation_comparison_scope":"exact UTC intersections, no time shifting, filling or parameter tuning; overflow backflow and chamber datum not reviewed",
           "events":[]}
    write(out/"receipt.json",state)
    with zipfile.ZipFile(archive) as z:
        orig=out/"original.inp";orig.write_bytes(z.read("sewer model/model.inp"))
        require(file_sha(orig)==MODEL_SHA,"Original model pin mismatch")
        original=orig.read_text(encoding="utf-8-sig");s=parse_sections(original);m=model(orig);check_bindings(m,s)
        tips={k:read_tips(z,k) for k in STATIONS};obs={k:read_obs(z,v) for k,v in PORTS.items()}
        state["source_data_sha256s"]={k:hashlib.sha256(z.read(k)).hexdigest() for k in
            ["evaluations/precipitation_events.csv",*["precipitation data/"+v+".csv" for v in STATIONS],*[v["file"] for v in PORTS.values()]]}
        selected,criteria=choose(z,tips,obs);state["selection"]=criteria;state["selected_events"]=selected
        write(out/"receipt.json",state)
        require(len(selected)>=2,"Insufficient actual events under predeclared coverage rules")
        for e in selected:
            row={"event":e}
            try:
                folder=out/e["event_id"];folder.mkdir()
                text,lineage=variant(original,e,tips);inp=folder/"event.inp";inp.write_text(text)
                v=model(inp);require(all(m[k]==v[k] for k in ("nodes","links","catchments","coordinates","gages")),"Fixed network changed")
                row["binding"]={**lineage,"event_inp_sha256":file_sha(inp)}
                env=dict(os.environ);env.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",PYTHONHASHSEED="0")
                subprocess.run([sys.executable,"-m","waterlab.graz_observed_replay","child","--inp",str(inp),"--out",str(folder/"native")],check=True,env=env,timeout=240)
                native=json.loads((folder/"native/receipt.json").read_text());row["native"]=native
                p=folder/"native/streams.json";require(file_sha(p)==native["streams_sha256"] and native["input_sha256"]==file_sha(inp),"Native receipt mismatch")
                streams={k:{parse_time(t):v for t,v in values.items()} for k,values in json.loads(p.read_text()).items()}
                a,b=parse_time(e["start_utc"]),parse_time(e["replay_end_utc"])
                require(all(min(v)<=a and max(v)>=b-MINUTE for v in streams.values()),"Native output does not cover event")
                row["comparisons"]={}
                for k in PORTS:
                    try:
                        result=score(streams[k],obs[k],a,b,censor=ANALOG_CENSOR_M3S if k=="inflow" else None)
                        result["status"]="provisional_topology_binding"
                        if k=="inflow":
                            result["excluded_near_analogue_limit_count"]=sum(v is not None and v>=ANALOG_CENSOR_M3S for t,v in obs[k].items() if a<=t<b)
                        if k=="chamber":result["warning"]="Unverified observation and model depth datum; no offset fitted"
                        if k=="overflow":result["warning"]="Backflow/low-flow and measured cross-section uncertain; no correction"
                        row["comparisons"][k]=result
                    except ValueError as exc:row["comparisons"][k]={"status":"unavailable","reason":str(exc)}
                row["weir_peak_m3s"]=max(v for t,v in streams["weir"].items() if a<=t<b)
                row["status"]="source_replay_completed" if native["status"]=="passed_engineering_native" else "native_gate_failed"
            except Exception as exc:
                row.update(status="failed",reason=type(exc).__name__+": "+str(exc)[:500])
                partial=out/e["event_id"]/"native/receipt.json"
                if partial.is_file():row["native_partial_receipt"]=json.loads(partial.read_text())
            state["events"].append(row);write(out/"receipt.json",state)
        require(file_sha(orig)==MODEL_SHA and file_sha(archive)==ARCHIVE_SHA,"Original source changed")
    state["status"]="source_replay_diagnostics_completed" if len(state["events"])==len(selected) and all(x["status"]!="failed" for x in state["events"]) else "source_replay_incomplete"
    write(out/"receipt.json",state)
    print(json.dumps({"status":state["status"],"selection":state["selection"],"events":[{"event":r["event"],"status":r["status"],"reason":r.get("reason"),"native":{k:r.get("native",{}).get(k) for k in ("status","runoff_continuity_error_pct","routing_continuity_error_pct","reported_period_count")},"comparisons":r.get("comparisons"),"weir_peak_m3s":r.get("weir_peak_m3s")} for r in state["events"]]},allow_nan=False))
    require(state["status"]=="source_replay_diagnostics_completed","Incomplete native source replay")

def main():
    p=argparse.ArgumentParser();p.add_argument("action",choices=("run","child"))
    p.add_argument("--archive",type=Path);p.add_argument("--inp",type=Path);p.add_argument("--out",type=Path,required=True);p.add_argument("--fetch",action="store_true")
    a=p.parse_args()
    if a.action=="child":native_child(a.inp,a.out)
    else:
        if a.fetch:fetch(a.archive)
        run(a.archive,a.out)
if __name__=="__main__":main()
