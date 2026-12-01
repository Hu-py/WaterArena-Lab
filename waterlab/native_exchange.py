"""Explicit one-way daily volume boundary for two original native solvers.

GR4J daily Qsim is runoff depth (mm/day). Area conversion gives integrated
daily volume. Export the first 30 days of the pre-existing 60-day run.
Do not report complete system conservation without GR4J's full internal ledger.
"""
from datetime import date,timedelta
from .common import require,dump,close,digest,DAY

def daily_port(p,folder):
    from .hydrology_native import gr4j
    from .engines import port
    source=gr4j(p,folder)
    trace=source["trace"][:30]
    require(len(trace)==30 and [x["date"] for x in trace]==[str(date(2020,1,1)+timedelta(days=i)) for i in range(30)],"Native daily interval dates mismatch")
    values=[]
    for row in trace:
        value=row["runoff_mm"]*p["catchment_area_km2"]*1000.
        require(close(value,row["runoff_volume_m3"],1e-10),"Native runoff depth-volume conversion mismatch")
        values.append(value)
    dump(folder/"native_full_source_result.json",source)
    return {**source,"trace":trace,"output_port":port(values),"diagnostics":{**source["diagnostics"],"native_evaluated_days":60,"exported_days":30,"exported_volume_m3":sum(values),"full_source_result_sha256":digest(source),"coupling_export":"native_gr4j_daily_prefix","full_water_balance":"not_assessed"}}

def audit_native_boundary(results):
    from .engines import coupled_input,balance
    require(len(results)==2 and results[0]["diagnostics"].get("coupling_export")=="native_gr4j_daily_prefix" and results[0]["engine_level"]==results[1]["engine_level"]=="external_native" and results[1]["engine"]=="MORL4Water native Reservoir","Unsupported partially audited native coupling")
    up,down=results
    values=coupled_input(up["output_port"]);rows=down["ledger"]
    require(len(rows)==len(values)==30,"Native downstream interval count mismatch")
    for q,t,row in zip(values,up["trace"],rows):
        require(close(q,t["runoff_volume_m3"],1e-10) and close(q,row["input_m3"],1e-10),"Native coupling volume mismatch")
    downstream=balance(rows)
    residual=max(abs(q-row["input_m3"]) for q,row in zip(values,rows))
    return {"scope":"native_boundary_exchange_and_downstream_balance","native_components":2,"steps":30,"max_interface_exchange_error_m3":residual,"transferred_volume_m3":sum(values),"downstream_balance":downstream,"complete_system_conservation":"not_assessed","upstream_full_balance":"not_assessed","direction":"one_way","semantics":"daily_integrated_volume"}
