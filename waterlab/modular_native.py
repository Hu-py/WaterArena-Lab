"""World-level structural generation using complete independent native modules.

BSM2: multiple complete plants, an explicit influent distributor, and a
flow-weighted effluent mixer. The source plant's internal topology remains
fixed. DSSAT: multiple separate native field profiles sharing an irrigation
allocation boundary. No unsupported lateral flows, internal process
replacement or full mass-balance claims are made.
"""
from datetime import date,timedelta
import math
from .common import require,read,dump,close,digest,DAY
from .source_probes import bsm,dssat

def treatment(p,folder):
    from .engines import result
    n=p["train_count"];trains=[];configs=[]
    for i in range(n):
        kla=p["aeration_kla_per_day"]+5*i
        path=folder/("train-"+str(i+1))
        source=bsm(path,kla_values=(kla,))
        rep=source["reports"][0];trace=read(path/f"kla-{kla}.json")
        cfg=read(path/"native_configuration.json")
        require(rep["steps"]==359 and digest(trace)==rep["trace_sha256"] and len(trace["effluent_ASM1"])==359,"Incomplete native train trace")
        trains.append(trace);configs.append(cfg)
    require(all(x["time_days"]==trains[0]["time_days"] for x in trains),"Train time axes differ")
    total_inflow=[sum(c["synthetic_influent"][i][15] for c in configs) for i in range(len(configs[0]["synthetic_influent"]))]
    # Native source column 0 is time; ASM1 Q is state column 14.
    require(all(close(v,18446*n) for v in total_inflow),"Unexpected native influent allocation")
    require(all(c["synthetic_influent"]==configs[0]["synthetic_influent"] for c in configs),"Influent splitter fixture changed")
    trace=[];max_residual=0.;max_q_residual=0.
    for j,t in enumerate(trains[0]["time_days"]):
        rows=[x["effluent_ASM1"][j] for x in trains]
        flows=[r[14] for r in rows];total=sum(flows)
        require(total>0 and all(q>0 and math.isfinite(q) for q in flows),"Invalid native effluent flow")
        # Each first 13 native constituents is mixed in its own source unit;
        # no conversion between mass concentrations and alkalinity is made.
        mixed=[sum(q*r[k] for q,r in zip(flows,rows))/total for k in range(13)]
        require(all(math.isfinite(c) and c>=-1e-5 for c in mixed),"Invalid mixed state")
        for k,c in enumerate(mixed):
            require(min(r[k] for r in rows)-1e-8<=c<=max(r[k] for r in rows)+1e-8,"Mixing outside source concentration range")
            residual=abs(total*c-sum(q*r[k] for q,r in zip(flows,rows)))
            max_residual=max(max_residual,residual)
        trace.append({"seconds":round(t*DAY),"train_flow_m3_d":flows,"train_effluent_native_ASM1":rows,"mixed_flow_m3_d":total,"mixed_constituents_native_units":mixed})
        max_q_residual=max(max_q_residual,abs(total-sum(flows)))
    require(max_residual<=1e-5 and max_q_residual<=1e-8 and [r["seconds"] for r in trace]==list(range(0,21540,60)),"Native mixing balance/time gate")
    nodes=["SPLITTER"]+["TRAIN-"+str(i+1) for i in range(n)]+["MIXER"]
    edges=[{"from":"SPLITTER","to":x,"quantity":"influent_flow_and_constituents"} for x in nodes[1:-1]]+[{"from":x,"to":"MIXER","quantity":"effluent_flow_and_constituents"} for x in nodes[1:-1]]
    top={"nodes":len(nodes),"node_ids":nodes,"edges":edges,"representation":"parallel_native_plant_modules","train_count":n,"native_internal_topology":"fixed_BSM2OL_partial_inventory"}
    diag={"native_trains":n,"native_intervals_per_train":359,"max_instantaneous_constituent_mixing_residual_native_units_per_day":max_residual,"max_flow_mixing_residual_m3_d":max_q_residual,"mean_mixed_effluent_oxygen_g_m3":sum(r["mixed_constituents_native_units"][7] for r in trace)/359,"mean_mixed_effluent_ammonium_g_m3":sum(r["mixed_constituents_native_units"][9] for r in trace)/359,"internal_mass_balance":"not_assessed","time_semantics":"sampled_rates_not_integrated_volumes"}
    dump(folder/"topology.json",top)
    return result("BSM2OL native parallel treatment","external_native",["reactor","clarifier","aeration","treatment_train","influent_splitter","effluent_mixer"],["biological_chemical_reaction","oxygen_transfer","solids_separation","parallel_treatment","constituent_mixing"],["dissolved_oxygen","effluent_ammonium","effluent_flow","train_effluent"],trace,diag,top,{"native_train_inputs":configs,"total_scheduled_influent_m3_d":total_inflow,"split_fractions":[1/n]*n})

def farm(p,folder):
    import pandas as pd
    import numpy as np
    from .engines import result
    n=p["field_count"];fields=[];trace={};profiles=[];schedule=[]
    plant=date(2020,4,15);end=plant+timedelta(days=84)
    for i in range(n):
        key="FIELD-"+str(i+1);area=p["field_area_ha"]*(1+.25*i);soil_texture=("SIL","SL")[i%2]
        amount=p["irrigation_mm_per_event"]+i
        path=folder/key
        source=dssat(path,amount_values=(amount,),soil_texture=soil_texture,inspect_soil=True)
        case=path/f"irrigation-{amount}"
        profile=read(case/"soil_profile_inventory.json");management=read(case/"management_fixture.json")
        require(profile["soil_texture"]==soil_texture and management["soil_texture"]==soil_texture,"Native field soil mismatch")
        growth=pd.read_csv(case/"PlantGro.csv");soil=pd.read_csv(case/"SoilWat.csv")
        g=growth[growth["DAP"]<=84]
        require(g["DAP"].tolist()==list(range(85)),"Native field does not span common 84-day interval")
        day=pd.to_datetime(soil["@YEAR"].astype(str)+soil["DOY"].astype(str).str.zfill(3),format="%Y%j").dt.date
        s=soil[(day>=plant)&(day<=end)]
        require(len(s)>=84 and len(s)<=85 and day[s.index[-1]]==end,"Native soil time coverage mismatch")
        gcols=["DAP","GSTD","GWAD"];scols=["@YEAR","DOY","SWTD","SW1D","IRRC","IR#C"]
        require(np.isfinite(g[gcols].to_numpy(dtype=float)).all() and np.isfinite(s[scols].to_numpy(dtype=float)).all(),"Nonfinite native field states")
        require((g["GWAD"]>=0).all() and (s["SWTD"]>=0).all() and ((s["SW1D"]>=0)&(s["SW1D"]<=1)).all() and s["IRRC"].is_monotonic_increasing,"Native field physical gate")
        applied=float(s["IRRC"].iloc[-1]);count=int(s["IR#C"].iloc[-1])
        requested=sum(x["amount_mm"] for x in management["irrigation_schedule"])
        require(len(management["irrigation_schedule"])==12 and 0<applied<=requested+1e-5 and 0<count<=12,"Native irrigation mismatch")
        volume=requested*area*10.;effective=applied*area*10.
        fields.append({"field_id":key,"area_ha":area,"soil_texture":soil_texture,"native_soil_layer_count":len(profile["layers"]),"scheduled_irrigation_m3":volume,"native_effective_irrigation_m3":effective,"native_event_count":count,"day84_grain_kg_DM_ha":float(g["GWAD"].iloc[-1])})
        profiles.append(profile);schedule.append({"field_id":key,"area_ha":area,"irrigation_schedule":management["irrigation_schedule"],"weather_sha256":source["weather_sha256"]})
        trace[key]={"growth":g[gcols].to_dict(orient="records"),"soil_water":s[scols].to_dict(orient="records")}
    require(len({digest(x["layers"]) for x in profiles})>=2,"Native soil profile heterogeneity not established")
    # Scheduled allocation at a lossless bookkeeping distributor. Actual
    # effective field irrigation is read from the engine, not inferred.
    total=sum(f["scheduled_irrigation_m3"] for f in fields);eff=sum(f["native_effective_irrigation_m3"] for f in fields)
    require(0<eff<=total+1e-5,"Farm allocation volume gate")
    allocations=[]
    for j in range(12):
        dates={s["irrigation_schedule"][j]["date"] for s in schedule};require(len(dates)==1,"Field event calendar mismatch")
        dest={s["field_id"]:s["area_ha"]*10*s["irrigation_schedule"][j]["amount_mm"] for s in schedule}
        allocations.append({"date":next(iter(dates)),"source_scheduled_m3":sum(dest.values()),"allocated_m3":dest})
    residual=abs(sum(a["source_scheduled_m3"] for a in allocations)-total)
    require(residual<=1e-5,"Scheduled distribution audit failed")
    top={"nodes":n+1,"node_ids":["IRRIGATION-SOURCE"]+[f["field_id"] for f in fields],"edges":[{"from":"IRRIGATION-SOURCE","to":f["field_id"],"quantity":"scheduled_irrigation_volume"} for f in fields],"representation":"shared_distribution_boundary_independent_native_fields","fields":fields}
    diag={"native_fields":n,"distinct_native_soil_profiles":len({digest(x["layers"]) for x in profiles}),"evaluated_days_after_planting":84,"scheduled_irrigation_total_m3":total,"effective_irrigation_total_m3":eff,"scheduled_allocation_residual_m3":residual,"source_withdrawal_or_full_water_balance":"not_assessed","crop_harvest_equivalence":"not_assessed"}
    dump(folder/"topology.json",top)
    return result("DSSAT-CSM native multi-field farm","external_native",["soil_profile","crop","irrigation","field","irrigation_distributor"],["soil_water_movement","crop_growth","irrigation_application","field_water_allocation"],["field_soil_water","field_grain_dry_mass","field_effective_irrigation","irrigation_volume"],trace,diag,top,{"field_schedules":schedule,"allocation":allocations,"source_soil_profiles":profiles})
