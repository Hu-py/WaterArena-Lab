"""Independent native reservoir-to-crop engineering experiment.

The MORL reservoir is simulated over 84 aligned days before scheduling crop
inputs. A lossless, zero-storage distributor consumes only native measured
release during each irrigation event. Whole millimetres are allocated under
a common fractional demand cap; unallocated water exits as bypass. DSSAT
receives the exact derived schedule. This is a one-way boundary, not coupled
crop feedback, canal hydraulics, or full farm water balance.
"""
import math
from datetime import date,datetime,timedelta
from pathlib import Path
from .common import DAY,require,dump,read,digest
from .engines import balance
from .reservoir_native import native_class

PLANT=date(2020,4,15)
FIELDS=[{"id":"FIELD-1","area_ha":2.0,"soil":"SIL","demand_mm":30},
        {"id":"FIELD-2","area_ha":2.5,"soil":"SL","demand_mm":30}]
EVENTS=tuple(range(7,85,7))

def allocate(volume,fields):
    require(type(volume) in (float,int) and math.isfinite(volume) and volume>=0,"Invalid supply volume")
    require(fields and len({x["id"] for x in fields})==len(fields),"Invalid field IDs")
    require(all(type(f["demand_mm"]) is int and 0<=f["demand_mm"]<=35 and math.isfinite(f["area_ha"]) and f["area_ha"]>0 for f in fields),"Invalid field demand")
    requested=sum(f["area_ha"]*10*f["demand_mm"] for f in fields)
    ratio=min(1.,volume/requested) if requested else 0.
    depths={f["id"]:math.floor(f["demand_mm"]*ratio) for f in fields}
    delivered={f["id"]:depths[f["id"]]*f["area_ha"]*10 for f in fields}
    total=sum(delivered.values())
    require(total<=volume+1e-9,"Distributor overdrew native release")
    return {"available_m3":volume,"requested_m3":requested,"scheduled_depth_mm":depths,"scheduled_volume_m3":delivered,"bypass_m3":max(0.,volume-total),"unmet_demand_m3":requested-total}

def native_reservoir(folder,root,initial,release_cap):
    import numpy as np
    from dateutil.relativedelta import relativedelta
    cls=native_class(root);cap=40000.;area=5000.;maxq=0.04
    require(0<initial<cap and 0<release_cap<=maxq,"Reservoir fixture bounds")
    def simulate():
        r=cls(name="IRR",max_capacity=cap,max_action=[maxq],objective_function=lambda _:0.,
              integration_timestep_size=relativedelta(hours=1),evap_rates=np.zeros(365),
              evap_rates_timestep_size=relativedelta(days=1),storage_to_minmax_rel=[[0,cap],[0,0],[maxq,maxq]],
              storage_to_level_rel=[[0,cap],[0,cap/area]],storage_to_surface_rel=[[0,cap],[area,area]],stored_water=initial)
        r.current_date=datetime.combine(PLANT,datetime.min.time());r.timestep_size=relativedelta(days=1)
        rows=[]
        for d in range(1,85):
            before=float(r.stored_water)
            # External synthetic inflow 120 m3/day. Release request made
            # before any same-day inflow credit; retain explicit reserve.
            inflow=120.
            requested=min(release_cap*DAY,max(0.,before-1000.)) if d in EVENTS else 0.
            r.set_inflow(d-1,inflow/DAY)
            actual=float(r.determine_outflow(np.array([requested/(DAY*maxq)],dtype=np.float64)))*DAY
            r.timestep+=1
            after=float(r.stored_water)
            require(not r.is_terminated() and 0<=after<=cap and abs(actual-requested)<=1e-6,"Native release or storage bound failed")
            rows.append({"day_after_planting":d,"date":str(PLANT+timedelta(days=d)),"before_m3":before,"input_m3":inflow,
                         "output_m3":actual,"loss_m3":0.,"after_m3":after,"requested_release_m3":requested})
        return rows
    ledger=simulate()
    require(digest(ledger)==digest(simulate()),"Native reservoir deterministic replay failed")
    require(all(abs(a["after_m3"]-b["before_m3"])<=1e-7 for a,b in zip(ledger,ledger[1:])),"Reservoir storage discontinuity")
    dump(folder/"reservoir_native_ledger.json",ledger)
    return ledger,balance(ledger)

def audit_schedule(rows,fields,management):
    totals={f["id"]:0. for f in fields};expected={f["id"]:[] for f in fields}
    for row in rows:
        a=row["allocation"];q=row["output_m3"]
        require(abs(q-a["available_m3"])<=1e-7,"Native boundary mismatch")
        require(abs(q-sum(a["scheduled_volume_m3"].values())-a["bypass_m3"])<=1e-7,"Distributor volume closure")
        if row["day_after_planting"] in EVENTS:
            for f in fields:
                k=f["id"];depth=a["scheduled_depth_mm"][k]
                require(type(depth) is int and 0<=depth<=f["demand_mm"] and abs(depth*f["area_ha"]*10-a["scheduled_volume_m3"][k])<=1e-7,"Depth-volume binding")
                expected[k].append({"date":row["date"]+"T00:00:00","amount_mm":float(depth)})
                totals[k]+=a["scheduled_volume_m3"][k]
        else:require(sum(a["scheduled_volume_m3"].values())==0,"Unexpected off-event irrigation")
    require(management==expected,"DSSAT input schedule differs from allocated native release")
    return totals

def case(folder,root,initial,release_cap):
    import pandas as pd
    from .source_probes import dssat
    folder.mkdir(parents=True,exist_ok=False)
    ledger,diag=native_reservoir(folder,root,initial,release_cap)
    rows=[]
    for row in ledger:
        a=allocate(row["output_m3"],FIELDS) if row["day_after_planting"] in EVENTS else allocate(row["output_m3"],[{**f,"demand_mm":0} for f in FIELDS])
        rows.append({**row,"allocation":a})
    schedules={f["id"]:[r["allocation"]["scheduled_depth_mm"][f["id"]] for r in rows if r["day_after_planting"] in EVENTS] for f in FIELDS}
    management={};native_fields=[];native_applied=0.
    for f in FIELDS:
        k=f["id"];path=folder/k
        dssat(path,amount_values=(30,),soil_texture=f["soil"],inspect_soil=True,event_depths_mm=schedules[k])
        native=path/"irrigation-30"
        man=read(native/"management_fixture.json");management[k]=man["irrigation_schedule"]
        growth=pd.read_csv(native/"PlantGro.csv");soil=pd.read_csv(native/"SoilWat.csv")
        g=growth[growth["DAP"]<=84]
        dates=pd.to_datetime(soil["@YEAR"].astype(str)+soil["DOY"].astype(str).str.zfill(3),format="%Y%j").dt.date
        sw=soil[(dates>=PLANT)&(dates<=PLANT+timedelta(days=84))]
        require(g["DAP"].tolist()==list(range(85)) and len(sw) in (84,85) and dates[sw.index[-1]]==PLANT+timedelta(days=84),"Native crop time mismatch")
        depths=sw["IRRC"].astype(float).tolist()
        require(all(math.isfinite(x) and x>=0 for x in depths) and all(a<=b+1e-7 for a,b in zip(depths,depths[1:])),"Native irrigation cumulative output invalid")
        # Cumulative native IRRC at each calendar day cannot exceed the
        # volume actually scheduled up to that date; don't assume it equals
        # gross withdrawal or infer unobserved return flows.
        for idx,v in zip(sw.index,depths):
            limit=sum(schedules[k][i] for i,d in enumerate(EVENTS) if PLANT+timedelta(days=d)<=dates[idx])
            require(v<=limit+1e-5,"Native applied irrigation exceeds allocated water to date")
        scheduled=sum(schedules[k])*f["area_ha"]*10;applied=depths[-1]*f["area_ha"]*10
        require(0<applied<=scheduled+1e-5,"Native irrigation exceeds supplied allocation")
        grain=float(g["GWAD"].iloc[-1]);require(math.isfinite(grain) and grain>=0,"Invalid grain state")
        native_fields.append({"field":k,"scheduled_m3":scheduled,"native_effective_m3":applied,"day84_grain_kg_DM_ha":grain,"schedule_mm":schedules[k]})
        native_applied+=applied
    totals=audit_schedule(rows,FIELDS,management)
    require(all(abs(totals[f["field"]]-f["scheduled_m3"])<=1e-7 for f in native_fields),"Native schedule total mismatch")
    gross=sum(r["output_m3"] for r in rows);allocated=sum(totals.values());bypass=sum(r["allocation"]["bypass_m3"] for r in rows)
    require(abs(gross-allocated-bypass)<=1e-6,"Total distributor closure")
    bad={k:[dict(x) for x in v] for k,v in management.items()};bad["FIELD-1"][0]["amount_mm"]+=1
    try:audit_schedule(rows,FIELDS,bad)
    except ValueError:pass
    else:raise AssertionError("Altered crop schedule accepted")
    from .physical_ports import volume_port,audit_split
    start=str(PLANT)+"T00:00:00Z"
    source_port=volume_port(start,DAY,[r["output_m3"] for r in rows])
    branch_ports={f["id"]:volume_port(start,DAY,[r["allocation"]["scheduled_volume_m3"][f["id"]] for r in rows]) for f in FIELDS}
    branch_ports["BYPASS"]=volume_port(start,DAY,[r["allocation"]["bypass_m3"] for r in rows])
    port_audit=audit_split(source_port,branch_ports)
    dump(folder/"physical_ports.json",{"source":source_port,"branches":branch_ports,"audit":port_audit,
        "calendar_binding":"Daily release integrated over [previous midnight, event-day midnight); DSSAT event at interval end date; no subdaily timing assertion."})
    dump(folder/"coupling_trace.json",rows)
    report={"native_reservoir_days":84,"native_fields":2,"native_reservoir_release_m3":gross,"scheduled_allocation_m3":allocated,"bypass_m3":bypass,
            "native_effective_irrigation_m3":native_applied,"unassigned_or_ineffective_field_water_m3":allocated-native_applied,
            "unmet_scheduled_demand_m3":sum(r["allocation"]["unmet_demand_m3"] for r in rows),"reservoir_balance":diag,
            "max_total_boundary_error_m3":abs(gross-allocated-bypass),"typed_port_audit":port_audit,"fields":native_fields,"tamper_rejected":True,
            "scope":"one_way_native_release_to_prescribed_field_irrigation; no canal hydraulics, return flow, crop feedback or full farm balance","scientific_acceptance":False}
    dump(folder/"report.json",report);return report

def run(out,root):
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    cases=[case(out/"constrained",root,12000.,0.009),case(out/"adequate",root,28000.,0.020)]
    require(cases[0]["scheduled_allocation_m3"]<cases[1]["scheduled_allocation_m3"] and cases[0]["unmet_scheduled_demand_m3"]>0 and cases[1]["unmet_scheduled_demand_m3"]==0,"Demand/supply response not established")
    report={"status":"passed","group":"reservoir-irrigation","cases":cases,"scientific_acceptance":False}
    dump(out/"summary.json",report)
    import json
    print("LAB_IRRIGATION_SUMMARY="+json.dumps(report,allow_nan=False))

if __name__=="__main__":
    import argparse
    a=argparse.ArgumentParser();a.add_argument("--out",type=Path,required=True);a.add_argument("--morl-root",required=True);p=a.parse_args();run(p.out,p.morl_root)
