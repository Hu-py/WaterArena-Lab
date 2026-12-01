"""Source-native WFAM-05/06 generation from reviewed, bounded recipe inputs.

These tools vary parameters in fixed native physical structures. They do not
assert topology generalization, constituent closure, crop harvest equivalence,
or interactive control. The earlier 14-day BSM and 120-day gym-DSSAT requests
remain unsupported. Validation checks exact time coverage and observed states.
"""
from .common import require,read,digest,DAY
from .source_probes import bsm,dssat

def source_world(key,p,folder):
    from .engines import result
    import math
    native=folder/"native"
    if key=="BSM2-PYTHON-SHORT":
        kla=p["aeration_kla_per_day"]
        report=bsm(native,kla_values=(kla,))["reports"][0]
        require(report["steps"]==359 and abs(report["simulated_duration_days"]*DAY-21540)<1e-5,"Native time coverage mismatch")
        trace=read(native/f"kla-{kla}.json")
        require(digest(trace)==report["trace_sha256"],"Native trace hash mismatch")
        rows=[{"interval_start_seconds":round(t*DAY),"dissolved_oxygen_g_m3":y[7],
               "effluent_ammonium_g_m3":y[9],"effluent_flow_m3_d":y[14]} for t,y in zip(trace["time_days"],trace["effluent_ASM1"])]
        require([x["interval_start_seconds"] for x in rows]==list(range(0,21540,60)),"Native minute time grid mismatch")
        require(all(math.isfinite(v) for x in rows for v in x.values()),"Nonfinite observed state")
        diagnostics={**report,"duration_seconds":21540,"full_constituent_balance":"not_assessed","source_topology":"fixed_native_plant_partial_inventory"}
        return result("bsm2-python BSM2OL","external_native",["reactor","clarifier","aeration"],
                      ["biological_chemical_reaction","oxygen_transfer","solids_separation"],
                      ["dissolved_oxygen","effluent_ammonium","effluent_flow"],rows,diagnostics,
                      {"nodes":len(report["component_inventory"]),"edges":[],"component_inventory":report["component_inventory"],"representation":"partial_native_liquid_line_inventory_not_complete_graph"},
                      {"native_configuration":read(native/"native_configuration.json"),"nominal_aeration_kla_per_day":kla})
    if key=="DSSAT-MAIZE-FORWARD":
        import pandas as pd
        import numpy as np
        amount=p["irrigation_mm_per_event"]
        source=dssat(native,amount_values=(amount,))
        report=source["reports"][0]
        require(report["last_days_after_planting"]==104 and report["growth_records"]==105,"Native season duration mismatch")
        case=native/f"irrigation-{amount}"
        growth=pd.read_csv(case/"PlantGro.csv")
        soil=pd.read_csv(case/"SoilWat.csv")
        gcols=["DAP","GSTD","GWAD"];scols=["@YEAR","DOY","SWTD","SW1D","IRRC","IR#C"]
        require(set(gcols)<=set(growth.columns) and set(scols)<=set(soil.columns),"Native observation fields missing")
        require(growth["DAP"].tolist()==list(range(105)),"Crop report grid mismatch")
        require(np.isfinite(growth[gcols].to_numpy(dtype=float)).all() and np.isfinite(soil[scols].to_numpy(dtype=float)).all(),"Nonfinite native states")
        require((soil["SWTD"]>=0).all() and ((soil["SW1D"]>=0)&(soil["SW1D"]<=1)).all(),"Soil water state outside physical bounds")
        # DSSAT DATA.CDE: IRRC is cumulative effective irrigation, not gross applied irrigation.
        require((soil["IRRC"]>=0).all() and soil["IRRC"].is_monotonic_increasing,"Invalid effective irrigation series")
        effective=float(soil["IRRC"].iloc[-1])
        count=int(soil["IR#C"].iloc[-1])
        require(0<effective<=amount*12+1e-5 and 0<count<=12,"Native irrigation effect absent or inconsistent with scheduled events")
        grain=[{"day_after_planting":int(x[0]),"crop_stage":float(x[1]),"grain_dry_mass_kg_DM_ha":float(x[2])} for x in growth[gcols].itertuples(index=False,name=None)]
        water=[{"year":int(x[0]),"day_of_year":int(x[1]),"soil_profile_water_mm":float(x[2]),"first_layer_water_volume_fraction":float(x[3]),"cumulative_effective_irrigation_mm":float(x[4]),"irrigation_event_count":int(x[5])} for x in soil[scols].itertuples(index=False,name=None)]
        diagnostics={**report,"duration_seconds":104*DAY,"effective_irrigation_mm":effective,"native_irrigation_event_count":count,
                     "full_water_balance":"not_assessed","yield_harvest_equivalence":"not_assessed"}
        return result("DSSAT-CSM maize forward season","external_native",["soil_profile","crop","irrigation"],
                      ["soil_water_movement","crop_growth","irrigation_application"],
                      ["soil_profile_water","soil_moisture","crop_stage","grain_dry_mass","effective_irrigation"],
                      {"plant_growth":grain,"soil_water":water},diagnostics,
                      {"nodes":1,"edges":[],"representation":"single_field_fixed_soil_profile_and_crop"},
                      {"weather_sha256":source["weather_sha256"],"management":read(case/"management_fixture.json")})
    raise ValueError("Unknown source-native recipe")
