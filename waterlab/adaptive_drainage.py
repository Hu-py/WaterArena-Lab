"""Opt-in adaptive-scale SWMM synthetic compiler v0.5.

No changes to the frozen v0.4 interface or public dispatch allowlist.
All limits are explicit caller-owned construction budgets. This generates
schematic engineering candidates, not calibrated urban infrastructure.
"""
from __future__ import annotations

import hashlib
import math
import random
from collections import Counter

from .common import require, digest
from .modular_drainage import validate_graph as validate_base, compile_inp as compile_base
from .heterogeneous_drainage import graph_traits

GENERATOR_ID = "GEN-SWMM-ADAPTIVE-GRAPH"
VERSION = "0.5.1"
BUDGET_FIELDS = ("max_nodes", "max_links", "max_districts", "max_catchments",
                 "max_storages", "max_actuators", "max_gauges", "max_outfalls",
                 "max_catchments_per_district", "max_storage_per_district",
                 "max_crosslinks", "max_alternate_paths")


def validate_budget(budget):
    require(isinstance(budget, dict) and set(budget) == set(BUDGET_FIELDS),
            "An exact explicit construction budget is required")
    require(all(type(v) is int and v >= 0 for v in budget.values()), "Invalid budget")
    for key in ("max_nodes", "max_links", "max_districts", "max_catchments",
                "max_gauges", "max_outfalls", "max_catchments_per_district"):
        require(budget[key] > 0, "Positive resource bound required: " + key)
    return dict(budget)


def validate_spec(spec, budget):
    b = validate_budget(budget)
    require(isinstance(spec, dict) and set(spec) == {
        "generator_id", "generator_version", "seed", "districts", "outfall_count",
        "gauge_count", "gravity_crosslinks", "alternate_paths", "lift_returns"},
        "Invalid adaptive spec fields")
    require(spec["generator_id"] == GENERATOR_ID and spec["generator_version"] == VERSION,
            "Wrong adaptive generator revision")
    require(type(spec["seed"]) is int and 0 <= spec["seed"] <= 2147483647, "Invalid seed")
    ds = spec["districts"]
    require(isinstance(ds, list) and 2 <= len(ds) <= b["max_districts"], "District budget")
    n = len(ds)
    o, g = spec["outfall_count"], spec["gauge_count"]
    require(type(o) is int and 1 <= o <= min(n, b["max_outfalls"]), "Outfall budget")
    require(type(g) is int and 1 <= g <= min(n, b["max_gauges"]), "Gauge budget")
    for row in ds:
        require(isinstance(row, dict) and set(row) == {
            "catchments", "storage", "outfall", "gauge", "gate", "pump", "weir"},
            "Invalid district profile")
        for key, lo, hi in (("catchments", 1, b["max_catchments_per_district"]),
                            ("storage", 0, b["max_storage_per_district"]),
                            ("outfall", 1, o), ("gauge", 1, g)):
            require(type(row[key]) is int and lo <= row[key] <= hi, "Invalid district " + key)
        require(all(type(row[k]) is bool for k in ("gate", "pump", "weir")), "Invalid equipment flags")
        require(not row["pump"] or row["storage"] > 0, "Pump intake requires storage")
    require({d["outfall"] for d in ds} == set(range(1, o+1)), "Unserved outfall")
    require({d["gauge"] for d in ds} == set(range(1, g+1)), "Unserved gauge")
    c, s = sum(d["catchments"] for d in ds), sum(d["storage"] for d in ds)
    x, a, r = spec["gravity_crosslinks"], spec["alternate_paths"], spec["lift_returns"]
    for val, cap in ((x, min(b["max_crosslinks"], n*(n-1)//2)),
                     (a, min(b["max_alternate_paths"], n*(n-1)//2)),
                     (r, sum(d["storage"] > 0 for d in ds))):
        require(type(val) is int and 0 <= val <= cap, "Connection or lift budget")
    actions = sum(d["gate"] + d["pump"] for d in ds) + r
    nodes = 2*o + n + c + s
    links = o + c + s + n + sum(d["pump"] + d["weir"] for d in ds) + x + a + r
    for val, cap in ((c,b["max_catchments"]), (s,b["max_storages"]),
                     (actions,b["max_actuators"]), (nodes,b["max_nodes"]), (links,b["max_links"])):
        require(val <= cap, "Construction budget exceeded before allocating graph")
    return {"nodes": nodes, "links": links, "catchments": c, "storage": s, "actuators": actions}


def sample_pairs(n, k, rng):
    """Uniform pair-rank sampling without allocating the O(n^2) complete graph."""
    total = n*(n-1)//2
    for rank in rng.sample(range(total), k):
        lo, hi = 0, n-1
        while lo+1 < hi:
            mid = (lo+hi)//2
            if mid*(2*n-mid-1)//2 <= rank:
                lo = mid
            else:
                hi = mid
        start = lo*(2*n-lo-1)//2
        yield lo+1, lo+2+rank-start


def build_graph(spec, budget):
    expected = validate_spec(spec, budget)
    rng = random.Random(spec["seed"])
    profiles = spec["districts"]
    n, o, g = len(profiles), spec["outfall_count"], spec["gauge_count"]
    nodes, links, catches, gauges, actions = [], [], [], [], {}
    coords = {}
    def node(id_, kind, z, x, y, **kw):
        coords[id_] = (x,y)
        nodes.append({"id": id_, "type": kind, "invert_m": round(z, 9), "x": x, "y": y, **kw})
    def link(id_, kind, a, b, **kw):
        links.append({"id":id_, "type":kind, "from":a, "to":b, **kw})
    def pipe(id_, a, b, diameter):
        length = max(20., math.dist(coords[a], coords[b]))
        link(id_, "conduit", a, b, diameter_m=round(diameter, 4),
             length_m=round(length, 3), roughness=0.013)
    def actuator(id_, kind, a, b, **kw):
        link(id_, kind, a, b, **kw)
        actions[id_] = {"kind":"binary" if kind=="pump" else "continuous",
                        "minimum":0., "maximum":1., "observe":a,
                        "unit":"on_off" if kind=="pump" else "fraction_open"}
    for j in range(1, g+1):
        gauges.append({"id":f"RG{j}", "series_id":f"TS{j}", "interval_seconds":300})
    loads = Counter()
    for d in profiles:
        loads[d["outfall"]] += d["catchments"]
    for j in range(1, o+1):
        x = j*500
        node(f"OC{j}", "junction", 94., x, 0, max_depth_m=4.)
        node(f"OF{j}", "outfall", 93., x, -100)
        # Schematic sizing heuristic, not a calibrated hydraulic design.
        pipe(f"OUT{j}", f"OC{j}", f"OF{j}", max(1.2, .5*math.sqrt(loads[j])))
    storage_sources = []
    for i,d in enumerate(profiles,1):
        z = 103. + 3.*(n-i)/max(1,n-1)
        x = i*250
        node(f"T{i}", "junction", z-1, x, 300, max_depth_m=4.)
        for j in range(1,d["catchments"]+1):
            jid = f"J{i}_{j}"
            node(jid, "junction", z+.4, x+j*15, 500, max_depth_m=3.)
            catches.append({"id":f"SC{i}_{j}", "gauge":f"RG{d['gauge']}", "receiver":jid,
                "area_ha":round(rng.uniform(.7,1.8),3), "impervious_pct":round(rng.uniform(40,72),2),
                "width_m":round(rng.uniform(50,110),2), "slope_pct":round(rng.uniform(.5,2),3)})
            pipe(f"C{i}_{j}", jid, f"T{i}", .7)
        tail = f"T{i}"
        area_factor = max(1., d["catchments"]/4)
        for j in range(1,d["storage"]+1):
            sid = f"ST{i}_{j}"
            area = round(rng.uniform(150,230)*area_factor,2)
            node(sid,"storage",z-1-3*j/(d["storage"]+1),x,300-180*j/(d["storage"]+1),
                 max_depth_m=3., area_curve=[[0.,area],[1.5,round(area*1.4,2)],[3.,round(area*1.8,2)]])
            pipe(f"S{i}_{j}",tail,sid,max(1.05,.45*math.sqrt(d["catchments"])))
            tail=sid
        if d["storage"]:
            storage_sources.append((i,tail))
        dest=f"OC{d['outfall']}"
        if d["gate"]:
            actuator(f"V{i}","orifice",tail,dest,diameter_m=max(.55,.22*math.sqrt(d["catchments"])),
                     crest_m=.1,discharge_coefficient=.65)
        else:
            pipe(f"D{i}",tail,dest,max(.8,.35*math.sqrt(d["catchments"])))
        if d["pump"]:
            actuator(f"P{i}","pump",tail,dest,curve=[[0.,.12],[2.,.08],[6.,0.]])
        if d["weir"]:
            link(f"W{i}","weir",tail,dest,crest_m=1.4,width_m=.8,height_m=.8,discharge_coefficient=1.7)
    for k,(i,j) in enumerate(sample_pairs(n,spec["gravity_crosslinks"],rng),1):
        pipe(f"X{k}",f"T{i}",f"T{j}",.5)
    for k,(i,j) in enumerate(sample_pairs(n,spec["alternate_paths"],rng),1):
        pipe(f"B{k}",f"J{i}_1",f"T{j}",.5)
    rng.shuffle(storage_sources)
    for k,(i,tail) in enumerate(storage_sources[:spec["lift_returns"]],1):
        actuator(f"R{k}","pump",tail,f"T{i}",curve=[[0.,.1],[2.,.07],[6.,0.]])
    graph = {"generator_id":GENERATOR_ID,"generator_version":VERSION,"parameters":spec,
             "construction_budget":dict(budget),"nodes":nodes,"links":links,"catchments":catches,
             "gauges":gauges,"action_schema":dict(sorted(actions.items())),
             "observation_schema":{x["id"]:"depth_m" for x in nodes if x["type"]!="outfall"},
             "scientific_acceptance":False}
    stats=validate_graph(graph,budget)
    require(stats["node_count"]==expected["nodes"] and stats["link_count"]==expected["links"],
            "Preallocation count mismatch")
    return graph


def validate_graph(graph,budget):
    expected = validate_spec(graph["parameters"],budget)
    require(graph["generator_id"]==GENERATOR_ID and graph["generator_version"]==VERSION
            and graph["construction_budget"]==budget,"Generator or budget identity changed")
    stats=validate_base(graph,max_nodes=budget["max_nodes"],max_links=budget["max_links"],min_outfalls=1)
    require(stats["node_count"]==expected["nodes"] and stats["link_count"]==expected["links"]
            and len(graph["catchments"])==expected["catchments"]
            and stats["component_counts"].get("storage",0)==expected["storage"]
            and len(graph["action_schema"])==expected["actuators"],"Component inventory mismatch")
    nmap={x["id"]:x for x in graph["nodes"]}
    for e in graph["links"]:
        if e["type"]=="pump":
            curve=e["curve"]
            require(nmap[e["from"]]["type"]=="storage" and len(curve)>=2 and curve[0][0]==0
                and curve[-1][1]==0 and all(a[0]<b[0] and a[1]>=b[1] for a,b in zip(curve,curve[1:]))
                and all(x>=0 and y>=0 for x,y in curve)
                and curve[-1][0]>max(0,nmap[e["to"]]["invert_m"]-nmap[e["from"]]["invert_m"]),
                "Pump intake/head curve invalid")
    tr=graph_traits(graph)
    spec=graph["parameters"]
    require(tr["interdistrict_links"]==spec["gravity_crosslinks"] and tr["alternate_paths"]==spec["alternate_paths"]
            and tr["lift_returns"]==spec["lift_returns"] and tr["directed_cycle"]==bool(spec["lift_returns"]),
            "Topology inventory mismatch")
    return {**stats,"traits":tr}


def compile_inp(graph,event,budget):
    stats=validate_graph(graph,budget)
    result=compile_base(graph,event,max_nodes=budget["max_nodes"],max_links=budget["max_links"],min_outfalls=1)
    result["inp_text"]=result["inp_text"].replace(
        "WaterArena modular drainage v0.2 synthetic fixture",
        "WaterArena adaptive drainage v0.5 synthetic candidate",1)
    result["manifest"].update(generator={"id":GENERATOR_ID,"version":VERSION},
         inp_sha256=hashlib.sha256(result["inp_text"].encode()).hexdigest(),
         construction_budget=budget,**stats)
    return result
