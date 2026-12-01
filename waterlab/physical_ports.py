"""Strict engineering exchange primitives; water-volume intervals only."""
from datetime import datetime,timedelta,timezone
from .common import require,finite,digest

def utc(value):
    require(isinstance(value,str) and value.endswith("Z"),"Explicit UTC timestamp required")
    try:t=datetime.fromisoformat(value[:-1]+"+00:00")
    except ValueError as e:raise ValueError("Invalid UTC timestamp") from e
    require(t.tzinfo==timezone.utc and t.microsecond==0,"UTC second-resolution timestamp required")
    return t

def stamp(t):return t.isoformat(timespec="seconds").replace("+00:00","Z")

def volume_port(start_utc,interval_seconds,values):
    require(type(interval_seconds) is int and interval_seconds>0,"Positive whole-second interval required")
    start=utc(start_utc)
    require(isinstance(values,list) and values and all(finite(x) and x>=0 for x in values),"Finite nonnegative integrated volumes required")
    return {"schema_version":"1.0.0","quantity":"water_volume","unit":"m3","semantics":"integrated_over_half_open_interval",
            "start_utc":stamp(start),"end_utc":stamp(start+timedelta(seconds=interval_seconds*len(values))),
            "interval_seconds":interval_seconds,"values":list(values)}

def check_port(record):
    keys={"schema_version","quantity","unit","semantics","start_utc","end_utc","interval_seconds","values"}
    require(isinstance(record,dict) and set(record)==keys,"Unrecognized exchange fields")
    reconstructed=volume_port(record["start_utc"],record["interval_seconds"],record["values"])
    require(record==reconstructed,"Quantity, unit, time or semantic mismatch")
    return reconstructed

def audit_exchange(source,sink):
    a=check_port(source);b=check_port(sink)
    require({k:v for k,v in a.items() if k!="values"}=={k:v for k,v in b.items() if k!="values"},"Incompatible exchange contracts")
    require(len(a["values"])==len(b["values"]),"Interval coverage mismatch")
    errors=[abs(x-y) for x,y in zip(a["values"],b["values"])]
    require(max(errors)<=1e-7,"Interval water-volume mismatch")
    return {"intervals":len(errors),"max_interval_error_m3":max(errors),"source_port_sha256":digest(a),"sink_port_sha256":digest(b),
            "scope":"aligned interval exchange; not whole-system conservation"}

def audit_split(source,branches):
    a=check_port(source);require(isinstance(branches,dict) and branches,"At least one branch required")
    bs={k:check_port(v) for k,v in branches.items()}
    keys={k:v for k,v in a.items() if k!="values"}
    require(all({k:v for k,v in p.items() if k!="values"}==keys and len(p["values"])==len(a["values"]) for p in bs.values()),"Incompatible branch contracts")
    total=volume_port(a["start_utc"],a["interval_seconds"],[sum(p["values"][i] for p in bs.values()) for i in range(len(a["values"]))])
    report=audit_exchange(a,total)
    report["branches"]={k:digest(v) for k,v in bs.items()}
    return report
