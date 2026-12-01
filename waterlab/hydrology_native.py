"""WFAM-03 native GR4J lumped basin generation using airGR's compiled kernel.

The physical scope is daily lumped rainfall-runoff, not distributed EF5.
Synthetic forcing and explicit warm-up are mandatory. No calibrated basin,
full mass-balance or transferability claim is made.
"""
import csv, math, subprocess
from datetime import date,timedelta
from pathlib import Path
from .common import require,sha,dump,close,DAY

def gr4j(p,folder):
    from .engines import result
    first=date(2019,1,1)
    forcing=[]
    for i in range(425):
        # Repeatable spin-up forcing; evaluation uses a distinct pulse.
        q=(3.0 if i%4==0 else 0.5) if i<365 else (p["rainfall_mm_per_day"] if 15<=i-365<25 else .5)
        forcing.append({"date":str(first+timedelta(days=i)),"rain_mm":q,"pet_mm":p["potential_et_mm_per_day"]})
    fp=folder/"forcing.csv"
    with fp.open("w",newline="",encoding="ascii") as f:
        w=csv.DictWriter(f,fieldnames=["date","rain_mm","pet_mm"]);w.writeheader();w.writerows(forcing)
    script=Path(__file__).with_name("airgr_run.R")
    config={"engine":"airGR 1.7.6","model":"GR4J","X1_mm":p["production_capacity_mm"],"X2_mm_per_day":0.0,
            "X3_mm":p["routing_capacity_mm"],"X4_days":p["hydrograph_time_days"],
            "catchment_area_km2":p["catchment_area_km2"],"warmup_days":365,"evaluation_days":60,"forcing_sha256":sha(fp),"runner_sha256":sha(script)}
    dump(folder/"native_configuration.json",config)
    def native(label):
        out=folder/(label+".csv");state=folder/(label+"-end-state.txt")
        args=["Rscript",str(script),str(fp),str(out),str(config["X1_mm"]),str(config["X3_mm"]),str(config["X4_days"]),str(state)]
        run=subprocess.run(args,capture_output=True,text=True,timeout=120)
        (folder/(label+".log")).write_text(run.stdout+"\n"+run.stderr)
        require(run.returncode==0 and "AIRGR_NATIVE_VERSION=1.7.6" in run.stdout,"Pinned native GR4J execution failed: "+run.stderr[-1200:])
        with out.open(newline="") as f:return list(csv.DictReader(f))
    raw=native("simulation");repeat=native("replay")
    require(raw==repeat and sha(fp)==config["forcing_sha256"],"Native replay or immutable forcing mismatch")
    require(len(raw)==60,"Incomplete evaluated period")
    trace=[]
    for i,(row,expected) in enumerate(zip(raw,forcing[365:])):
        require(row["date"]==expected["date"],"Native time index mismatch")
        vals={k:float(v) for k,v in row.items() if k!="date"}
        require(all(math.isfinite(v) for v in vals.values()),"Nonfinite native hydro state")
        require(close(vals["precipitation_mm"],expected["rain_mm"]) and close(vals["potential_et_mm"],expected["pet_mm"]),"Native forcing mismatch")
        require(0<=vals["production_store_mm"]<=config["X1_mm"]+1e-6,"Production store outside capacity")
        require(0<=vals["routing_store_mm"] and 0<=vals["runoff_mm"] and 0<=vals["actual_et_mm"]<=expected["pet_mm"]+1e-6,"Invalid native hydro flux/store")
        require(abs(vals["actual_exchange_mm"])<=1e-6,"Unexpected intercatchment exchange")
        trace.append({"day":i,"date":row["date"],**vals,"runoff_volume_m3":vals["runoff_mm"]*p["catchment_area_km2"]*1000.})
    peak=max(x["runoff_mm"] for x in trace);require(peak>.01,"No runoff response")
    require(max(x["runoff_mm"] for x in trace[15:40])>max(x["runoff_mm"] for x in trace[:15]),"Rainfall pulse response absent")
    diag={"native_days":60,"warmup_days":365,"peak_runoff_mm_per_day":peak,"total_runoff_m3":sum(x["runoff_volume_m3"] for x in trace),
          "actual_et_mm":sum(x["actual_et_mm"] for x in trace),"replay_identical":True,"native_source":"airGR 1.7.6",
          "full_water_balance":"not_assessed","geometry":"lumped_area_no_dem_or_grid","X2_fixed":0}
    return result("airGR GR4J compiled native model","external_native",["catchment","production_store","routing_store"],
                  ["rainfall_runoff","soil_water_storage","evapotranspiration","unit_hydrograph_routing"],
                  ["production_store","routing_store","runoff_volume","actual_evapotranspiration"],trace,diag,
                  {"nodes":1,"edges":[],"representation":"single_lumped_basin","area_km2":p["catchment_area_km2"]},config)
