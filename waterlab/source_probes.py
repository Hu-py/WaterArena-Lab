"""Independent source-native pilots for previously blocked physical families.

These are source integration experiments, not substitutes for IWA's MATLAB
release or gym-DSSAT's interactive environment. Outputs stay development
evidence until their source, topology and physical validation gates pass.
"""
from __future__ import annotations
import argparse
import math
import os
from datetime import datetime,timedelta
from importlib.metadata import version
from pathlib import Path
from .common import require,dump,digest,sha

def bsm(out, kla_values=(120.,180.)):
    """Independent BSM2OL source path, retaining BSM1's failed gate separately."""
    import numpy as np
    from bsm2_python import BSM2OL
    out.mkdir(parents=True,exist_ok=False)
    require(version("bsm2-python")=="0.0.16","Unexpected source version")
    duration=.25;step=1/1440
    times=np.linspace(0,duration,7)
    v=[30,70,50,200,20,1,1,.5,.5,30,6,10,7,200,18446,15,0,0,0,0,0]
    source=np.array([[t,*v] for t in times],dtype=float)
    dump(out/"native_configuration.json",{"model":"BSM2OL","source_package":"bsm2-python==0.0.16","duration_days":duration,"step_days":step,"synthetic_influent":source.tolist()})
    reports=[]
    require(1<=len(kla_values)<=2 and all(type(k) in (int,float) and float(k).is_integer() and 120<=k<=180 for k in kla_values),"Unverified aeration parameter")
    for kla in kla_values:
        plant=BSM2OL(data_in=source.copy(),timestep=step,endtime=duration,evaltime=np.array([0.,duration-step]))
        inventory=["primclar","reactor1","reactor2","reactor3","reactor4","reactor5","settler"]
        require(all(hasattr(plant,x) for x in inventory),"Native BSM2 component inventory changed")
        n=len(plant.timesteps)
        require(n==359 and len(plant.simtime) in (n,n+1),"Unexpected BSM2 grid")
        for i in range(n):plant.step(i,np.array([0.,0.,kla,kla,kla]))
        y=np.asarray(plant.y_eff_all,dtype=float)[:n]
        require(y.ndim==2 and y.shape==(n,21),"Incomplete BSM2 effluent")
        finite_columns=[bool(np.isfinite(y[:,k]).all()) for k in range(y.shape[1])]
        diag={"shape":list(y.shape),"finite_columns":finite_columns,"column_minima":[float(y[:,k].min()) if ok else None for k,ok in enumerate(finite_columns)],"column_maxima":[float(y[:,k].max()) if ok else None for k,ok in enumerate(finite_columns)]}
        dump(out/f"kla-{int(kla)}-diagnostics.json",diag)
        print("BSM2_DIAGNOSTIC="+str(diag))
        require(np.isfinite(y).all() and np.min(y[:,:13])>=-1e-5 and np.min(y[:,14])>0,"Unphysical BSM2 effluent")
        covered=float(np.sum(plant.timesteps));require(abs(covered-n*step)<1e-8,"Unexpected BSM2 interval duration")
        trace={"time_days":np.asarray(plant.simtime)[:n].tolist(),"effluent_ASM1":y.tolist(),"kla_per_day":[0.,0.,kla,kla,kla]}
        dump(out/f"kla-{int(kla)}.json",trace)
        reports.append({"component_inventory":inventory,"kla_per_day":kla,"steps":n,"simulated_duration_days":covered,"mean_effluent_ammonium_g_m3":float(y[:,9].mean()),"mean_effluent_dissolved_oxygen_g_m3":float(y[:,7].mean()),"minimum_effluent_flow_m3_d":float(y[:,14].min()),"trace_sha256":digest(trace)})
    if len(reports)==2:require(reports[0]["trace_sha256"]!=reports[1]["trace_sha256"] and abs(reports[0]["mean_effluent_dissolved_oxygen_g_m3"]-reports[1]["mean_effluent_dissolved_oxygen_g_m3"])>1e-9,"Aeration response not established")
    summary={"status":"source_native_probe_passed","family":"WFAM-05","source":"bsm2-python==0.0.16","model":"BSM2OL Python implementation","reports":reports,"scientific_acceptance":False,"canonical_registration":False,"full_constituent_balance":"not_assessed","limitations":["Short synthetic probe, not standard benchmark or MATLAB equivalence. BSM1 negative effluent remains unresolved."]}
    dump(out/"summary.json",summary);return summary

def dssat(out, amount_values=(20.,35.), soil_texture="SIL", inspect_soil=False, event_depths_mm=None):
    import numpy as np
    import pandas as pd
    from DSSATTools import Crop,SoilProfile,Weather,Management,DSSAT
    out.mkdir(parents=True,exist_ok=False)
    require(version("DSSATTools")=="2.1.6","Unexpected DSSAT wrapper")
    dates=pd.date_range("2020-01-01","2020-12-31",freq="D")
    weather=pd.DataFrame({"TMIN":[18.0]*len(dates),"TMAX":[30.0]*len(dates),"SRAD":[20.0]*len(dates),
                          "RAIN":[3.0 if i%5==0 else 0.0 for i in range(len(dates))],"RHUM":[60.0]*len(dates)},index=dates)
    weather.to_csv(out/"synthetic_weather.csv",index_label="date")
    plant=datetime(2020,4,15)
    reports=[]
    require(1<=len(amount_values)<=2 and all(type(x) in (int,float) and float(x).is_integer() and 20<=x<=35 for x in amount_values),"Unverified irrigation parameter")
    if event_depths_mm is not None:
        require(len(amount_values)==1 and len(event_depths_mm)==12 and all(type(x) in (int,float) and math.isfinite(x) and float(x).is_integer() and 0<=x<=35 for x in event_depths_mm),"Invalid external irrigation schedule")
        require(any(x>0 for x in event_depths_mm),"All-zero schedule outside verified crop fixture")
    for amount in amount_values:
        depths=list(event_depths_mm) if event_depths_mm is not None else [amount]*12
        folder=out/f"irrigation-{int(amount)}";folder.mkdir()
        require(soil_texture in ("SIL","SL"),"Unsupported source soil class")
        soil=SoilProfile(default_class=soil_texture);crop=Crop("maize")
        if inspect_soil:
            layers=soil.layers
            require(isinstance(layers,dict) and len(layers)>=2,"Native soil profile layers not established")
            layer_rows=[]
            for depth,layer in sorted(layers.items()):
                row={"depth_cm":float(depth)}
                for key in ("SLLL","SDUL","SSAT"):
                    row[key]=float(layer[key])
                require(all(math.isfinite(v) for v in row.values()) and 0<=row["SLLL"]<=row["SDUL"]<=row["SSAT"]<=1,"Invalid native soil layer")
                layer_rows.append(row)
            dump(folder/"soil_profile_inventory.json",{"soil_texture":soil_texture,"layers":layer_rows})
        wth=Weather(weather.copy(),{"TMIN":"TMIN","TMAX":"TMAX","SRAD":"SRAD","RAIN":"RAIN","RHUM":"RHUM"},35.0,-83.0,100)
        man=Management(planting_date=plant,irrigation="R")
        man.simulation_controls["IRRIG"]="R"
        schedule=pd.DataFrame({"date":[plant+timedelta(days=7*i) for i in range(1,13)],"IRVAL":depths})
        schedule["IDATE"]=schedule.date.dt.strftime("%y%j");schedule["IROP"]="IR001"
        table_type=type(man.irrigation["table"])
        man.irrigation["table"]=table_type(schedule[["IDATE","IROP","IRVAL"]])
        dump(folder/"management_fixture.json",{"planting_date":plant.isoformat(),"soil_texture":soil_texture,"crop":"maize","irrigation_schedule":[{"date":x.date.isoformat(),"amount_mm":float(x.IRVAL)} for x in schedule.itertuples()]})
        # Keep the Fortran executable work path short and isolated; nested
        # World artifact paths are not passed into the native file interface.
        import tempfile, shutil
        scratch=Path(tempfile.mkdtemp(prefix="dssat-"))
        sim=DSSAT()
        try:
            sim.setup(cwd=str(scratch/"run"))
            sim.run(soil,wth,crop,man)
            growth=sim.output["PlantGro"].copy()
            growth.to_csv(folder/"PlantGro_raw.csv",index=True)
            dump(folder/"output_diagnostics.json",{"growth_records":len(growth),"columns":list(map(str,growth.columns)),"index_names":list(map(str,growth.index.names)),"available_outputs":list(map(str,sim.output.keys()))})
            # Maize PlantGro reports grain dry mass as GWAD, in kg DM/ha.
            require(len(growth)>20 and {"GWAD","DAP","GSTD"}<=set(growth.columns),"Native maize grain trajectory missing")
            grain=pd.to_numeric(growth["GWAD"],errors="raise")
            harvest=float(grain.iloc[-1])
            require(math.isfinite(harvest) and harvest>0,"Native simulated grain mass not established")
            require(np.isfinite(grain.to_numpy()).all() and (grain>=0).all(),"Invalid grain trajectory")
            require(pd.to_numeric(growth["DAP"]).is_monotonic_increasing,"Crop timeline invalid")
            growth.to_csv(folder/"PlantGro.csv",index=True)
            soilwat=sim.output.get("SoilWat")
            soil_water_columns=[]
            if soilwat is not None:
                soilwat.to_csv(folder/"SoilWat.csv",index=True)
                soil_water_columns=list(map(str,soilwat.columns))
            reports.append({"scheduled_irrigation_mm":sum(depths),"irrigation_amount_per_event_mm":amount,"growth_records":len(growth),
                            "last_days_after_planting":int(growth["DAP"].iloc[-1]),"final_GWAD_kg_DM_ha":harvest,"last_growth_stage":float(growth["GSTD"].iloc[-1]),
                            "plantgro_sha256":sha(folder/"PlantGro.csv"),"soil_water_output_columns":soil_water_columns})
        except Exception:
            for name in ("ERROR.OUT","WARNING.OUT"):
                path=scratch/"run"/name
                if path.is_file():
                    text=path.read_text(errors="replace")[-4000:]
                    (folder/name).write_text(text)
                    print("DSSAT_NATIVE_DIAGNOSTIC="+text)
            raise
        finally:
            try:sim.close()
            finally:shutil.rmtree(scratch,ignore_errors=True)
    if len(reports)==2:require(reports[0]["plantgro_sha256"]!=reports[1]["plantgro_sha256"],"Irrigation variants did not change native trace")
    summary={"status":"source_native_probe_passed","family":"WFAM-06","source":"DSSATTools==2.1.6",
             "model":"DSSAT-CSM maize forward season via DSSATTools","reports":reports,"weather_sha256":sha(out/"synthetic_weather.csv"),
             "scientific_acceptance":False,"canonical_registration":False,"limitations":["Synthetic weather and bundled default soil/cultivar; no field calibration.","Scheduled irrigation is input, not verified applied irrigation or measured water productivity. GWAD is terminal grain dry mass, not a verified harvest summary.","Not gym-DSSAT/PDI interactive runtime or full water-balance verification."]}
    dump(out/"summary.json",summary);return summary

