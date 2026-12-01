"""Explicit public engineering experiments; no hidden model selection."""
import argparse,json,csv
from copy import deepcopy
from pathlib import Path
from .common import require,dump,read,digest,close
from .engines import reservoir,balance,coupled_input
from .native_exchange import audit_native_boundary

GR4J={"catchment_area_km2":18.0,"production_capacity_mm":350,"routing_capacity_mm":90,"hydrograph_time_days":2.0,"rainfall_mm_per_day":22.0,"potential_et_mm_per_day":2.0}
RESERVOIR={"reservoir_count":1,"area_m2":10000000,"inflow_m3s":5.0,"release_fraction":.4,"layout":"single"}

def run(group,out,morl_root):
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    reports=[]
    def experiment(name,fn,*args,**kwargs):
        path=out/name;path.mkdir()
        r=fn(*args,path,**kwargs)
        dump(path/"physical_result.json",r)
        d=r["diagnostics"]
        reports.append({"experiment":name,"engine":r["engine"],"diagnostics":d,"result_sha256":digest(r)})
        return r
    if group=="hydraulics":
        from .drainage import run as drainage
        from .river_native import river_world
        from .supply import pumped_supply
        experiment("urban-drainage",drainage)
        experiment("open-channel",river_world,{"reach_count":5,"reach_length_m":200.0,"bed_slope":.002,"bottom_width_m":6.0,"manning_n":.032,"peak_inflow_m3s":3.0,"layout":"confluence"})
        experiment("pumped-supply",pumped_supply,{"node_count":6,"demand_lps":1.8,"pump_shutoff_head_m":45.0,"tank_diameter_m":22.0,"tank_initial_level_m":8.0,"grammar":"loop"})
    elif group=="reservoir":
        for layout,count in (("single",1),("cascade",2)):
            experiment(layout,reservoir,{**RESERVOIR,"layout":layout,"reservoir_count":count},upstream=morl_root)
    elif group=="ef5":
        from .ef5_grid import ef5_world
        for name,rows,cols in (("comb",5,7),("convergent",8,6)):
            experiment(name,ef5_world,{"grid_rows":rows,"grid_cols":cols,"rain_peak_mm_h":7.0,"soil_capacity_mm":120.0,"layout":name})
    elif group=="bsm":
        from .modular_native import treatment
        for count in (2,3):
            experiment("trains-"+str(count),treatment,{"train_count":count,"aeration_kla_per_day":145})
    elif group=="dssat":
        from .modular_native import farm
        for count in (2,3):
            experiment("fields-"+str(count),farm,{"field_count":count,"field_area_ha":2.0,"irrigation_mm_per_event":25})
    elif group=="coupling":
        from .native_exchange import daily_port
        up=experiment("daily-runoff",daily_port,GR4J)
        down=experiment("native-reservoir",reservoir,RESERVOIR,upstream=morl_root,incoming=up["output_port"])
        audit=audit_native_boundary([up,down])
        dump(out/"boundary_audit.json",audit)
        reports.append({"experiment":"one-way-volume-boundary","diagnostics":audit})
    elif group=="full-balance":
        # Development path; must pass its own CI. Do not promote this path on
        # the strength of the ordinary boundary exchange experiment.
        from .balanced_native import balanced_port,full_state_ledger
        up=experiment("full-native-states",balanced_port,GR4J)
        down=experiment("native-reservoir",reservoir,RESERVOIR,upstream=morl_root,incoming=up["output_port"])
        supplied=coupled_input(up["output_port"]);u=up["ledger"];d=down["ledger"]
        require(len(supplied)==len(u)==len(d)==30,"Interval coverage")
        require(all(close(q,a["output_m3"],1e-10) and close(q,b["input_m3"],1e-10) for q,a,b in zip(supplied,u,d)),"Native volume boundary mismatch")
        ledger=[{"before_m3":a["before_m3"]+b["before_m3"],"after_m3":a["after_m3"]+b["after_m3"],"input_m3":a["input_m3"],"output_m3":b["output_m3"],"loss_m3":a["loss_m3"]+b["loss_m3"]} for a,b in zip(u,d)]
        audit=balance(ledger);dump(out/"combined_ledger.json",ledger)
        native=out/"full-native-states"
        with (native/"daily_native_full_states.csv").open(newline="") as f:rows=list(csv.DictReader(f))
        corrupt=deepcopy(rows);corrupt[17]["uh1_2"]=str(float(corrupt[17]["uh1_2"])+1.)
        try:full_state_ledger(corrupt,read(native/"native_full_source_result.json")["trace"],GR4J["catchment_area_km2"])
        except ValueError:pass
        else:raise AssertionError("Corrupted native storage accepted")
        reports.append({"experiment":"full-chain-balance","diagnostics":{**audit,"tamper_rejected":True,"scope":"bounded synthetic native model chain only"}})
    else:raise ValueError(group)
    summary={"status":"passed","group":group,"reports":reports,"scientific_acceptance":False}
    dump(out/"summary.json",summary)
    print("LAB_SUMMARY="+json.dumps(summary,allow_nan=False))
    return summary

if __name__=="__main__":
    a=argparse.ArgumentParser()
    a.add_argument("--group",choices=["hydraulics","reservoir","ef5","bsm","dssat","coupling","full-balance"],required=True)
    a.add_argument("--out",type=Path,required=True)
    a.add_argument("--morl-root")
    p=a.parse_args();run(p.group,p.out,p.morl_root)
