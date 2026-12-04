"""Adaptive heterogeneous SWMM graph compiler v0.6.

Explicit budgets and versioned topology/profile/layout families. Candidate
geometry and parameters are schematic heuristics, never calibrated design.
The legacy v0.2/v0.4 generators remain unchanged.
"""
from __future__ import annotations

import hashlib
import math
import random
from collections import Counter, defaultdict

from .common import require, digest
from .modular_drainage import validate_graph as validate_base, compile_inp as compile_base
from .heterogeneous_drainage import graph_traits

GENERATOR_ID = "GEN-SWMM-ADAPTIVE-GRAPH"
VERSION = "0.6.0"
TOPOLOGY_MODES = ("parallel", "shared_outfall", "cross_connected",
                  "split_rejoin", "lift_return", "hybrid")
PROFILE_PATTERNS = ("balanced", "skewed", "heterogeneous", "fragmented")
LAYOUT_MODES = ("linear", "grid", "radial", "clustered")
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


def _entropy(values):
    counts = Counter(values)
    total = sum(counts.values())
    if total <= 1 or len(counts) <= 1:
        return 0.0
    return -sum((v/total)*math.log(v/total) for v in counts.values()) / math.log(len(counts))


def validate_spec(spec, budget):
    b = validate_budget(budget)
    required = {"generator_id", "generator_version", "seed", "districts", "outfall_count",
                "gauge_count", "gravity_crosslinks", "alternate_paths", "lift_returns",
                "topology_mode", "profile_pattern", "layout_mode"}
    require(isinstance(spec, dict) and set(spec) == required, "Invalid adaptive spec fields")
    require(spec["generator_id"] == GENERATOR_ID and spec["generator_version"] == VERSION,
            "Wrong adaptive generator revision")
    require(type(spec["seed"]) is int and 0 <= spec["seed"] <= 2147483647, "Invalid seed")
    require(spec["topology_mode"] in TOPOLOGY_MODES, "Unknown topology family")
    require(spec["profile_pattern"] in PROFILE_PATTERNS, "Unknown district profile family")
    require(spec["layout_mode"] in LAYOUT_MODES, "Unknown schematic layout family")
    ds = spec["districts"]
    require(isinstance(ds, list) and 2 <= len(ds) <= b["max_districts"], "District budget")
    n = len(ds)
    o, g = spec["outfall_count"], spec["gauge_count"]
    require(type(o) is int and 2 <= o <= min(n, b["max_outfalls"]), "Outfall budget")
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
    mode = spec["topology_mode"]
    if mode == "parallel":
        require(o == n and x == a == r == 0, "Parallel mode requires independent outfalls and no cross-links")
    elif mode == "shared_outfall":
        require(o < n and x == a == r == 0, "Shared-outfall mode requires shared boundary and no cross-links")
    elif mode == "cross_connected":
        require(x >= n-1 and a == r == 0, "Cross-connected mode requires a spanning gravity connection")
    elif mode == "split_rejoin":
        require(a >= 1 and r == 0, "Split/rejoin mode requires alternate runoff paths")
    elif mode == "lift_return":
        require(r >= 1, "Lift-return mode requires an energy-bearing pump cycle")
    else:
        mechanisms = int(o < n) + int(x > 0) + int(a > 0) + int(r > 0)
        require(mechanisms >= 2, "Hybrid mode requires at least two distinct coupling mechanisms")
    catchment_counts = [d["catchments"] for d in ds]
    profile_signatures = {(d["catchments"], d["storage"], d["gate"], d["pump"], d["weir"]) for d in ds}
    if spec["profile_pattern"] == "balanced":
        require(max(catchment_counts)-min(catchment_counts) <= 1, "Balanced profile distribution violated")
    elif spec["profile_pattern"] == "skewed":
        require(max(catchment_counts) >= math.ceil(1.5*c/n), "Skewed profile distribution violated")
    elif spec["profile_pattern"] == "heterogeneous":
        require(len(profile_signatures) >= min(3,n), "Heterogeneous district profiles not distinct enough")
    else:
        require(sum(v <= 2 for v in catchment_counts) >= math.ceil(n/2),
                "Fragmented profile requires at least half districts with <=2 catchments")
    actions = sum(d["gate"] + d["pump"] for d in ds) + r
    nodes = 2*o + n + c + s
    links = o + c + s + n + sum(d["pump"] + d["weir"] for d in ds) + x + a + r
    for val, cap in ((c,b["max_catchments"]), (s,b["max_storages"]),
                     (actions,b["max_actuators"]), (nodes,b["max_nodes"]), (links,b["max_links"])):
        require(val <= cap, "Construction budget exceeded before allocating graph")
    return {"nodes":nodes,"links":links,"catchments":c,"storage":s,"actuators":actions}


def sample_pairs(n, k, rng, required_chain=False):
    """Sparse pair sampling; a required chain guarantees weak district connectivity."""
    total = n*(n-1)//2
    required = [(i,i+1) for i in range(1,n)] if required_chain else []
    require(k >= len(required), "Cross-link budget cannot connect all districts")
    ranks = set()
    for i,j in required:
        ranks.add((i-1)*(2*n-i)//2 + (j-i-1))
    remaining = k-len(required)
    if remaining:
        if k > total//2:
            pool = [rank for rank in range(total) if rank not in ranks]
            ranks.update(rng.sample(pool, remaining))
        else:
            while len(ranks) < k:
                ranks.add(rng.randrange(total))
    for rank in sorted(ranks):
        lo, hi = 0, n-1
        while lo+1 < hi:
            mid = (lo+hi)//2
            if mid*(2*n-mid-1)//2 <= rank:
                lo = mid
            else:
                hi = mid
        start = lo*(2*n-lo-1)//2
        yield lo+1, lo+2+rank-start


def _district_position(index, count, layout):
    i = index-1
    if layout == "linear":
        return (index*250.0, 0.0)
    if layout == "grid":
        cols = math.ceil(math.sqrt(count))
        return ((i % cols)*420.0+120.0, (i // cols)*420.0+120.0)
    if layout == "radial":
        angle = 2*math.pi*i/count
        return (1200.0+650.0*math.cos(angle), 1200.0+650.0*math.sin(angle))
    cluster = i % 4
    within = i // 4
    return (cluster*700.0+(within%3)*90.0, (within//3)*220.0)


def _outfall_position(index, count, layout):
    if layout == "radial":
        angle = 2*math.pi*(index-1)/count
        return (1200.0+1100.0*math.cos(angle), 1200.0+1100.0*math.sin(angle))
    if layout == "grid":
        cols = math.ceil(math.sqrt(count))
        return ((index-1)%cols*420.0+120.0, (index-1)//cols*420.0-250.0)
    if layout == "clustered":
        return (index*700.0, -250.0)
    return (index*500.0, -200.0)


def structural_metrics(graph, stats=None):
    """Scale-independent structural descriptor; no seed or coordinate values."""
    nodes = graph["nodes"]
    links = graph["links"]
    nmap = {x["id"]:x for x in nodes}
    incoming, outgoing = {x:[] for x in nmap}, {x:[] for x in nmap}
    for e in links:
        incoming[e["to"]].append(e["from"])
        outgoing[e["from"]].append(e["to"])
    profiles = graph["parameters"]["districts"]
    outfall_load = Counter()
    gauge_load = Counter()
    for d in profiles:
        outfall_load[d["outfall"]] += d["catchments"]
        gauge_load[d["gauge"]] += d["catchments"]
    degree_in = [len(v) for v in incoming.values()]
    degree_out = [len(v) for v in outgoing.values()]
    merged = sum(v > 1 for v in degree_in)
    split = sum(v > 1 for v in degree_out)
    counts = stats["component_counts"] if stats else Counter(
        [x["type"] for x in nodes]+[x["type"] for x in links]+
        ["subcatchment"]*len(graph["catchments"])+["rain_gage"]*len(graph["gauges"]))
    traits = graph_traits(graph)
    return {
        "topology_mode":graph["parameters"]["topology_mode"],
        "profile_pattern":graph["parameters"]["profile_pattern"],
        "layout_mode":graph["parameters"]["layout_mode"],
        "component_counts":dict(sorted(counts.items())),
        "district_count":len(profiles),
        "catchment_profile_min":min(d["catchments"] for d in profiles),
        "catchment_profile_max":max(d["catchments"] for d in profiles),
        "catchment_profile_entropy":_entropy(d["catchments"] for d in profiles),
        "district_profile_diversity":len({(d["catchments"],d["storage"],d["gate"],d["pump"],d["weir"]) for d in profiles}),
        "storage_profile_entropy":_entropy(d["storage"] for d in profiles),
        "outfall_assignment_entropy":_entropy(d["outfall"] for d in profiles),
        "gauge_assignment_entropy":_entropy(d["gauge"] for d in profiles),
        "actuator_counts":{"orifice":sum(d["gate"] for d in profiles),
                           "pump":sum(d["pump"] for d in profiles)+graph["parameters"]["lift_returns"]},
        "weir_count":sum(d["weir"] for d in profiles),
        "in_degree_max":max(degree_in,default=0),"out_degree_max":max(degree_out,default=0),
        "merging_node_count":merged,"diverging_node_count":split,
        "directed_cycle":traits["directed_cycle"],
        "undirected_cycle_rank":traits["undirected_cycle_rank"],
        "interdistrict_links":traits["interdistrict_links"],
        "alternate_paths":traits["alternate_paths"],
        "lift_returns":traits["lift_returns"],
        "connected_components":traits["connected_components"],
        "weak_component_count":traits["connected_components"],
        "graph_density":len(links)/max(1,len(nodes)*(len(nodes)-1)),
    }


def build_graph(spec, budget):
    expected = validate_spec(spec, budget)
    rng = random.Random(spec["seed"])
    profiles = spec["districts"]
    n, o, g = len(profiles), spec["outfall_count"], spec["gauge_count"]
    layout = spec["layout_mode"]
    nodes, links, catches, gauges, actions = [], [], [], [], {}
    coords = {}
    def node(id_, kind, z, x, y, **kw):
        coords[id_] = (x,y)
        nodes.append({"id":id_, "type":kind, "invert_m":round(z,9), "x":round(x,3), "y":round(y,3), **kw})
    def link(id_, kind, a, b, **kw):
        links.append({"id":id_, "type":kind, "from":a, "to":b, **kw})
    def pipe(id_, a, b, diameter):
        length = max(20., math.dist(coords[a], coords[b]))
        link(id_, "conduit", a, b, diameter_m=round(diameter,4),
             length_m=round(length,3), roughness=0.013)
    def actuator(id_, kind, a, b, **kw):
        link(id_, kind, a, b, **kw)
        actions[id_] = {"kind":"binary" if kind=="pump" else "continuous",
                        "minimum":0.,"maximum":1.,"observe":a,
                        "unit":"on_off" if kind=="pump" else "fraction_open"}
    for j in range(1,g+1):
        gauges.append({"id":f"RG{j}","series_id":f"TS{j}","interval_seconds":300})
    loads = Counter()
    for d in profiles:
        loads[d["outfall"]] += d["catchments"]
    outfall_xy = {}
    for j in range(1,o+1):
        x,y = _outfall_position(j,o,layout)
        outfall_xy[j] = (x,y)
        node(f"OC{j}","junction",94.0,x,y,max_depth_m=4.0)
        node(f"OF{j}","outfall",93.0,x,y-100.0,max_depth_m=0.0)
        pipe(f"OUT{j}",f"OC{j}",f"OF{j}",max(1.2,.5*math.sqrt(loads[j])))
    storage_sources = []
    for i,d in enumerate(profiles,1):
        z = 103.0+3.0*(n-i)/max(1,n-1)
        x,y = _district_position(i,n,layout)
        node(f"T{i}","junction",z-1.0,x,y+300.0,max_depth_m=4.0)
        for j in range(1,d["catchments"]+1):
            jid=f"J{i}_{j}"
            node(jid,"junction",z+0.4,x+j*15.0,y+500.0,max_depth_m=3.0)
            catches.append({"id":f"SC{i}_{j}","gauge":f"RG{d['gauge']}","receiver":jid,
                "area_ha":round(rng.uniform(.7,1.8),3),"impervious_pct":round(rng.uniform(40,72),2),
                "width_m":round(rng.uniform(50,110),2),"slope_pct":round(rng.uniform(.5,2),3)})
            pipe(f"C{i}_{j}",jid,f"T{i}",.7)
        tail=f"T{i}"
        area_factor=max(1.0,d["catchments"]/4)
        for j in range(1,d["storage"]+1):
            sid=f"ST{i}_{j}"
            area=round(rng.uniform(150,230)*area_factor,2)
            node(sid,"storage",z-1.0-3.0*j/(d["storage"]+1),x,y+300.0-180.0*j,
                 max_depth_m=3.0,area_curve=[[0.0,area],[1.5,round(area*1.4,2)],[3.0,round(area*1.8,2)]])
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
            actuator(f"P{i}","pump",tail,dest,curve=[[0.0,.12],[2.0,.08],[6.0,0.0]])
        if d["weir"]:
            link(f"W{i}","weir",tail,dest,crest_m=1.4,width_m=.8,height_m=.8,discharge_coefficient=1.7)
    for k,(i,j) in enumerate(sample_pairs(n,spec["gravity_crosslinks"],rng,
            required_chain=spec["topology_mode"]=="cross_connected" or spec["topology_mode"]=="hybrid"),1):
        pipe(f"X{k}",f"T{i}",f"T{j}",.5)
    for k,(i,j) in enumerate(sample_pairs(n,spec["alternate_paths"],rng),1):
        pipe(f"B{k}",f"J{i}_1",f"T{j}",.5)
    rng.shuffle(storage_sources)
    for k,(i,tail) in enumerate(storage_sources[:spec["lift_returns"]],1):
        actuator(f"R{k}","pump",tail,f"T{i}",curve=[[0.0,.1],[2.0,.07],[6.0,0.0]])
    graph={"generator_id":GENERATOR_ID,"generator_version":VERSION,"parameters":spec,
           "construction_budget":dict(budget),"nodes":nodes,"links":links,"catchments":catches,
           "gauges":gauges,"action_schema":dict(sorted(actions.items())),
           "observation_schema":{x["id"]:"depth_m" for x in nodes if x["type"]!="outfall"},
           "scientific_acceptance":False}
    stats=validate_graph(graph,budget)
    require(stats["node_count"]==expected["nodes"] and stats["link_count"]==expected["links"],
            "Preallocation count mismatch")
    return graph


def validate_graph(graph,budget):
    expected=validate_spec(graph["parameters"],budget)
    require(graph["generator_id"]==GENERATOR_ID and graph["generator_version"]==VERSION
            and graph["construction_budget"]==budget,"Generator or budget identity changed")
    stats=validate_base(graph,max_nodes=budget["max_nodes"],max_links=budget["max_links"])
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
    metrics=structural_metrics(graph,stats)
    require(metrics["topology_mode"]==spec["topology_mode"] and metrics["layout_mode"]==spec["layout_mode"],
            "Structural descriptor mismatch")
    return {**stats,"traits":tr,"structural_metrics":metrics}


def compile_inp(graph,event,budget):
    stats=validate_graph(graph,budget)
    result=compile_base(graph,event,max_nodes=budget["max_nodes"],max_links=budget["max_links"])
    result["inp_text"]=result["inp_text"].replace(
        "WaterArena modular drainage v0.2 synthetic fixture",
        "WaterArena adaptive drainage v0.6 synthetic candidate",1)
    result["manifest"].update(generator={"id":GENERATOR_ID,"version":VERSION},
         inp_sha256=hashlib.sha256(result["inp_text"].encode()).hexdigest(),
         construction_budget=budget,**stats)
    return result
