"""Heterogeneous, graph-driven SWMM construction (bounded synthetic v0.4).

District profiles are independent. Gravity edges obey invert slopes; optional
lift pumps close directed cycles, while split/rejoin permits undirected loops.
This is not a real-city reconstruction or unrestricted public dispatch endpoint.
"""
from __future__ import annotations
import itertools
import math
import random
from collections import Counter
from .common import require, digest
from .modular_drainage import validate_graph as base_validate, compile_inp as base_compile, synthetic_event

GENERATOR_ID="GEN-SWMM-HETEROGENEOUS-GRAPH"
VERSION="0.4.0"
MAX_DISTRICTS=6
MAX_CATCHMENTS=24
MAX_STORAGES=18
MAX_PUMPS=6

def validate_spec(p):
    require(isinstance(p,dict) and set(p)=={"generator_id","generator_version","seed","districts","outfall_count",
                                            "gravity_crosslinks","alternate_paths","lift_returns"},
            "Invalid graph specification keys")
    require(p["generator_id"]==GENERATOR_ID and p["generator_version"]==VERSION,"Wrong generator revision")
    require(type(p["seed"]) is int and 0<=p["seed"]<=2147483647,"Invalid seed")
    profiles=p["districts"]
    require(isinstance(profiles,list) and 2<=len(profiles)<=MAX_DISTRICTS,"Invalid district count")
    require(type(p["outfall_count"]) is int and 2<=p["outfall_count"]<=len(profiles),"Invalid outfalls")
    for row in profiles:
        require(isinstance(row,dict) and set(row)=={"catchments","storage","outfall","pump","weir"},"Invalid profile")
        require(type(row["catchments"]) is int and 1<=row["catchments"]<=6,"Invalid catchment count")
        require(type(row["storage"]) is int and 0<=row["storage"]<=3,"Invalid storage count")
        require(type(row["outfall"]) is int and 1<=row["outfall"]<=p["outfall_count"],"Invalid outlet assignment")
        require(type(row["pump"]) is bool and type(row["weir"]) is bool,"Invalid equipment flags")
        require(not row["pump"] or row["storage"]>=1,"Pump intake requires storage")
    require(sum(r["catchments"] for r in profiles)<=MAX_CATCHMENTS,"Catchment budget exceeded")
    require({r["outfall"] for r in profiles}==set(range(1,p["outfall_count"]+1)),"Unserved outfall")
    n=len(profiles)
    for key,limit in (("gravity_crosslinks",n*(n-1)//2),("alternate_paths",n*(n-1)//2),
                      ("lift_returns",MAX_PUMPS)):
        require(type(p[key]) is int and 0<=p[key]<=limit,"Invalid "+key)
    require(p["lift_returns"]+sum(r["pump"] for r in profiles)<=MAX_PUMPS,"Pump budget exceeded")
    require(p["lift_returns"]<=sum(r["storage"]>0 for r in profiles),"Lift returns require distinct storage sources")
    return p

def build_graph(spec):
    p=validate_spec(spec)
    rng=random.Random(p["seed"])
    n=len(p["districts"])
    nodes,links,catches,gauges,actions=[],[],[],[],{}
    def node(id_,kind,z,x,y,**kw):
        nodes.append({"id":id_,"type":kind,"invert_m":round(z,3),"x":x,"y":y,**kw})
    def link(id_,kind,a,b,**kw):
        links.append({"id":id_,"type":kind,"from":a,"to":b,**kw})
    def pipe(id_,a,b,d=0.8,length=120):
        link(id_,"conduit",a,b,diameter_m=d,length_m=length,roughness=0.013)
    def actuator(id_,kind,a,b,**kw):
        link(id_,kind,a,b,**kw)
        actions[id_]={"kind":"binary" if kind=="pump" else "continuous","minimum":0.0,"maximum":1.0,
                      "observe":a,"unit":"on_off" if kind=="pump" else "fraction_open"}
    for j in range(1,p["outfall_count"]+1):
        node(f"OC{j}","junction",94.0,j*250,0,max_depth_m=4.0)
        node(f"OF{j}","outfall",93.0,j*250,-100)
        pipe(f"OUT{j}",f"OC{j}",f"OF{j}",1.8)
    storage_sources=[]
    for i,row in enumerate(p["districts"],1):
        z=103.0-i*0.4
        x=i*250
        gauges.append({"id":f"RG{i}","series_id":f"TS{i}","interval_seconds":300})
        node(f"T{i}","junction",z-1,x,300,max_depth_m=4.0)
        for j in range(1,row["catchments"]+1):
            jid=f"J{i}_{j}"
            node(jid,"junction",z+0.4,x+j*30,500,max_depth_m=3.0)
            catches.append({"id":f"SC{i}_{j}","gauge":f"RG{i}","receiver":jid,"area_ha":round(rng.uniform(.7,1.8),3),
                            "impervious_pct":round(rng.uniform(40,72),2),"width_m":round(rng.uniform(50,110),2),
                            "slope_pct":round(rng.uniform(.5,2),3)})
            pipe(f"C{i}_{j}",jid,f"T{i}",.7)
        tail=f"T{i}"
        for j in range(1,row["storage"]+1):
            sid=f"ST{i}_{j}"
            area=round(rng.uniform(150,230),2)
            node(sid,"storage",z-1-j*.7,x,300-j*70,max_depth_m=3.0,
                 area_curve=[[0.0,area],[1.5,round(area*1.4,2)],[3.0,round(area*1.8,2)]])
            pipe(f"S{i}_{j}",tail,sid,1.05)
            tail=sid
        if row["storage"]:
            storage_sources.append((i,tail))
        dest=f"OC{row['outfall']}"
        actuator(f"V{i}","orifice",tail,dest,diameter_m=.55,crest_m=.1,discharge_coefficient=.65)
        if row["pump"]:
            actuator(f"P{i}","pump",tail,dest,curve=[[0.0,.12],[2.0,.08],[5.0,0.0]])
        if row["weir"]:
            link(f"W{i}","weir",tail,dest,crest_m=1.4,width_m=.8,height_m=.8,discharge_coefficient=1.7)
    # Select physically downhill edges from all eligible ordered pairs, not a
    # fixed adjacency template. Seeded ordering gives repeatable alternatives.
    pairs=list(itertools.combinations(range(1,n+1),2))
    rng.shuffle(pairs)
    for k,(i,j) in enumerate(pairs[:p["gravity_crosslinks"]],1):
        pipe(f"X{k}",f"T{i}",f"T{j}",.5,220)
    alternatives=list(itertools.combinations(range(1,n+1),2))
    rng.shuffle(alternatives)
    for k,(i,j) in enumerate(alternatives[:p["alternate_paths"]],1):
        pipe(f"B{k}",f"J{i}_1",f"T{j}",.5,260)
    rng.shuffle(storage_sources)
    for k,(i,tail) in enumerate(storage_sources[:p["lift_returns"]],1):
        # Pump returns water to its own upstream trunk: energy-bearing
        # directed cycle; every gravity-only edge still has positive slope.
        actuator(f"R{k}","pump",tail,f"T{i}",curve=[[0.0,.10],[2.0,.07],[6.0,0.0]])
    graph={"generator_id":GENERATOR_ID,"generator_version":VERSION,"parameters":p,
           "nodes":nodes,"links":links,"catchments":catches,"gauges":gauges,
           "action_schema":dict(sorted(actions.items())),
           "observation_schema":{x["id"]:"depth_m" for x in nodes if x["type"]!="outfall"},
           "scientific_acceptance":False}
    validate_graph(graph)
    return graph

def graph_traits(graph):
    # Graph-theoretic cycle rank of the undirected hydraulic multigraph.
    vertices={x["id"] for x in graph["nodes"]}
    parent={v:v for v in vertices}
    def root(v):
        while parent[v]!=v:
            parent[v]=parent[parent[v]]
            v=parent[v]
        return v
    for e in graph["links"]:
        a,b=root(e["from"]),root(e["to"])
        if a!=b:
            parent[b]=a
    components=len({root(v) for v in vertices})
    rank=len(graph["links"])-len(vertices)+components
    # Directed-cycle check independent of ID prefixes.
    outgoing={v:[] for v in vertices}
    indegree={v:0 for v in vertices}
    for e in graph["links"]:
        outgoing[e["from"]].append(e["to"])
        indegree[e["to"]]+=1
    ready=[v for v in vertices if indegree[v]==0]
    visited=0
    while ready:
        v=ready.pop()
        visited+=1
        for w in outgoing[v]:
            indegree[w]-=1
            if indegree[w]==0:
                ready.append(w)
    profiles=graph["parameters"]["districts"]
    return {"connected_components":components,"undirected_cycle_rank":rank,"directed_cycle":visited<len(vertices),
            "heterogeneous_profiles":len({(r["catchments"],r["storage"],r["pump"],r["weir"]) for r in profiles})>1,
            "shared_outfall":len(profiles)>graph["parameters"]["outfall_count"],
            "interdistrict_links":sum(e["id"].startswith("X") for e in graph["links"]),
            "alternate_paths":sum(e["id"].startswith("B") for e in graph["links"]),
            "lift_returns":sum(e["id"].startswith("R") for e in graph["links"])}

def validate_graph(graph):
    validate_spec(graph["parameters"])
    stats=base_validate(graph)
    nmap={x["id"]:x for x in graph["nodes"]}
    for e in graph["links"]:
        if e["type"]=="pump":
            require(nmap[e["from"]]["type"]=="storage","Pump intake must be a storage node")
            curve=e["curve"]
            require(len(curve)>=2 and curve[0][0]==0 and curve[-1][1]==0 and
                    all(a[0]<b[0] and a[1]>=b[1] for a,b in zip(curve,curve[1:])) and
                    all(x>=0 and y>=0 for x,y in curve),"Invalid pump head/discharge curve")
            require(curve[-1][0]>max(0,nmap[e["to"]]["invert_m"]-nmap[e["from"]]["invert_m"]),
                    "Pump shutoff head does not cover static lift")
        elif e["type"]=="weir":
            require(e["crest_m"]>=0 and e["width_m"]>0 and e["height_m"]>0,"Invalid weir")
    tr=graph_traits(graph)
    p=graph["parameters"]
    require(tr["interdistrict_links"]==p["gravity_crosslinks"] and tr["alternate_paths"]==p["alternate_paths"]
            and tr["lift_returns"]==p["lift_returns"],"Graph/spec connectivity mismatch")
    require(tr["directed_cycle"]==bool(p["lift_returns"]),"Unexpected directed cycle")
    expected=Counter(subcatchment=sum(r["catchments"] for r in p["districts"]),
                     storage=sum(r["storage"] for r in p["districts"]),outfall=p["outfall_count"],
                     orifice=len(p["districts"]),pump=sum(r["pump"] for r in p["districts"])+p["lift_returns"],
                     weir=sum(r["weir"] for r in p["districts"]))
    require(all(stats["component_counts"].get(k,0)==v for k,v in expected.items()),"Profile inventory mismatch")
    return {**stats,"traits":tr}

def compile_inp(graph,event):
    stats=validate_graph(graph)
    result=base_compile(graph,event)
    result["manifest"].update(generator={"id":GENERATOR_ID,"version":VERSION},**stats)
    return result

def generate(spec,variant="single"):
    graph=build_graph(spec)
    return compile_inp(graph,synthetic_event(graph,variant))
