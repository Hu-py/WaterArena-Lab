"""Synthetic combined-sewer storage/overflow mechanism pilot.

No external site, paper, calibration, or private input. Dry-weather wastewater
inflow, storm runoff, controlled transfer toward a treatment boundary, and a
separate passive overflow-to-receiving-water path are explicitly represented.
"""
from __future__ import annotations
import hashlib
import math
from copy import deepcopy
from .common import require,digest
from .heterogeneous_drainage import build_graph,GENERATOR_ID as BASE_ID,VERSION as BASE_VERSION
from .modular_drainage import validate_graph as validate_native_graph,compile_inp as compile_native

GENERATOR_ID="GEN-SWMM-COMBINED-SEWER"
VERSION="0.1.0"

def fixture(seed=1801,district_count=3):
    require(district_count in (3,4),"Fixture supports three or four districts")
    profiles=[{"catchments":[1,3,2,2][i],"storage":[1,2,1,2][i],
               "outfall":1+i%2,"pump":False,"weir":False} for i in range(district_count)]
    return {"generator_id":BASE_ID,"generator_version":BASE_VERSION,"seed":seed,"districts":profiles,
            "outfall_count":2,"gravity_crosslinks":district_count-1,"alternate_paths":1,"lift_returns":0}

def build_combined_graph(spec,dry_weather_m3s,overflow_crest_m):
    """Extend a heterogeneous runoff graph with explicit wastewater and CSO boundaries."""
    graph=build_graph(spec)
    districts=len(spec["districts"])
    require(set(dry_weather_m3s)=={f"J{i}_1" for i in range(1,districts+1)},"Dry-weather source missing")
    require(all(type(v) in (int,float) and math.isfinite(v) and 0<v<=0.1 for v in dry_weather_m3s.values()),
            "Invalid dry-weather rate")
    require(type(overflow_crest_m) in (int,float) and 0.1<=overflow_crest_m<=1.5,"Invalid crest")
    graph["generator_id"]=GENERATOR_ID;graph["generator_version"]=VERSION
    graph["dry_weather_inflows_m3s"]=dict(sorted(dry_weather_m3s.items()))
    graph["boundary_roles"]={n["id"]:"treatment_transfer" for n in graph["nodes"] if n["type"]=="outfall"}
    # Passive dedicated receiving-water boundary per district, not the node
    # flooding/loss statistic and not the treatment transfer discharge.
    for i in range(1,districts+1):
        valve=next(x for x in graph["links"] if x["id"]==f"V{i}")
        require(next(x for x in graph["nodes"] if x["id"]==valve["from"])["type"]=="storage",
                "Combined-sewer pilot needs storage before each transfer")
        valve["diameter_m"]=0.25
        collector,outfall=f"CSOC{i}",f"OFCSO{i}"
        graph["nodes"] += [
            {"id":collector,"type":"junction","invert_m":94.0,"x":i*250+85,"y":10,"max_depth_m":4.0},
            {"id":outfall,"type":"outfall","invert_m":93.0,"x":i*250+85,"y":-100}]
        graph["links"] += [
            {"id":f"CSOW{i}","type":"weir","from":valve["from"],"to":collector,
             "crest_m":overflow_crest_m,"width_m":0.8,"height_m":0.8,"discharge_coefficient":1.7},
            {"id":f"CSOL{i}","type":"conduit","from":collector,"to":outfall,
             "diameter_m":1.2,"length_m":100,"roughness":0.013}]
        graph["observation_schema"][collector]="depth_m"
        graph["boundary_roles"][outfall]="receiving_water_cso"
    validate_combined_graph(graph)
    return graph

def validate_combined_graph(graph):
    stats=validate_native_graph(graph)
    require(graph["generator_id"]==GENERATOR_ID and graph["generator_version"]==VERSION,"Wrong compiler")
    outfalls={n["id"] for n in graph["nodes"] if n["type"]=="outfall"}
    roles=graph["boundary_roles"]
    require(set(roles)==outfalls and set(roles.values())=={"treatment_transfer","receiving_water_cso"},
            "Every outfall needs one explicit nonoverlapping role")
    nodes={n["id"]:n for n in graph["nodes"]}
    dwf=graph["dry_weather_inflows_m3s"]
    require(bool(dwf) and all(k in nodes and nodes[k]["type"]=="junction" and
            type(v) in (int,float) and math.isfinite(v) and 0<v<=0.1 for k,v in dwf.items()),"Invalid wastewater inputs")
    # Each CSO boundary must have a dedicated upstream passive crest and one
    # outlet conduit; control actions cannot directly close the overflow path.
    for o,role in roles.items():
        if role!="receiving_water_cso":continue
        terminal=[e for e in graph["links"] if e["to"]==o]
        require(len(terminal)==1 and terminal[0]["type"]=="conduit","CSO terminal conduit required")
        upstream=[e for e in graph["links"] if e["to"]==terminal[0]["from"]]
        require(len(upstream)==1 and upstream[0]["type"]=="weir" and
                upstream[0]["id"] not in graph["action_schema"],"Dedicated passive CSO weir required")
    return stats

def compile_inp(graph,event):
    stats=validate_combined_graph(graph)
    result=compile_native(graph,event)
    text=result["inp_text"]+"\n[DWF]\n"+"\n".join(f"{k} FLOW {v:.9f}" for k,v in sorted(graph["dry_weather_inflows_m3s"].items()))+"\n"
    result["inp_text"]=text
    result["manifest"].update(generator={"id":GENERATOR_ID,"version":VERSION},**stats,
        inp_sha256=hashlib.sha256(text.encode()).hexdigest(),graph_sha256=digest(graph),
        boundary_roles=graph["boundary_roles"],dry_weather_inflows_m3s=graph["dry_weather_inflows_m3s"],
        metric_scope="Positive receiving-water CSO terminal discharge sampled at 30 s; not native flooding losses.")
    return result

def event_fixture(graph,scale=1.0):
    require(scale in (1.0,1.4),"Bounded synthetic event")
    base=[0]*6+[3,15,35,55,60,40,20,8,2,0]+[0]*8
    rainfall={}
    for i,g in enumerate(graph["gauges"]):
        lag=i
        rainfall[g["id"]]=[0]*lag+[round(x*scale,3) for x in base[:24-lag]]
    return {"origin":"synthetic_engineering_fixture","unit":"mm/h","interval_seconds":300,
            "duration_seconds":7200,"variant":"delayed_storm","rainfall":rainfall}

def score_cso(trace,graph):
    rows=trace["trace"]
    require(len(rows) in (239,240),"Incomplete observed trace")
    terminals={e["id"]:graph["boundary_roles"][e["to"]] for e in graph["links"] if e["to"] in graph["boundary_roles"]}
    sums={role:0.0 for role in ("treatment_transfer","receiving_water_cso")}
    for row in rows:
        for k,role in terminals.items():
            flow=row["link_flows_m3s"][k]
            require(math.isfinite(flow),"Nonfinite boundary discharge")
            sums[role]+=max(0,flow)*30
    return {"sampled_cso_volume_m3":sums["receiving_water_cso"],
            "sampled_treatment_transfer_m3":sums["treatment_transfer"],
            "observed_seconds":rows[-1]["elapsed_seconds"],
            "volume_definition":"Positive right-endpoint terminal discharge integral on observed intervals only.",
            "native_flooding_losses_not_used":True,"scientific_acceptance":False}
