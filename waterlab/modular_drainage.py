"""Versioned graph-to-SWMM compiler for bounded multi-district synthetic drainage.

Each district contains catchments, a trunk, 0-2 storage units and a controlled
outlet. Districts may exchange flow through conduits. Multiple districts may
share an outfall collector; each physical outfall has only one incident link.
Public synthetic model generation only. No private planning logic.
"""
from __future__ import annotations
import hashlib
import math
import random
from collections import Counter
from .common import require, digest

GENERATOR_ID = "GEN-SWMM-MODULAR-DRAINAGE"
VERSION = "0.2.0"
MODES = ("parallel", "cross_connected", "split_rejoin")
MAX_NODES = 80
MAX_LINKS = 120

def validate_parameters(p):
    require(isinstance(p, dict) and set(p) == {"generator_id", "generator_version",
        "seed", "district_count", "branches_per_district", "storage_per_district",
        "outfall_count", "topology_mode", "equipment"}, "Invalid parameter keys")
    require(p["generator_id"] == GENERATOR_ID and p["generator_version"] == VERSION,
            "Unsupported generator")
    bounds = {"seed": (0, 2147483647), "district_count": (2, 4),
              "branches_per_district": (1, 4), "storage_per_district": (0, 2),
              "outfall_count": (2, 4)}
    for key, (lo, hi) in bounds.items():
        require(type(p[key]) is int and lo <= p[key] <= hi, "Invalid " + key)
    require(p["outfall_count"] <= p["district_count"], "Each outfall needs a contributing district")
    require(p["topology_mode"] in MODES, "Unsupported topology")
    require(p["equipment"] in ("orifices", "mixed_pump_weir"), "Unsupported equipment")
    require(p["equipment"] != "mixed_pump_weir" or p["storage_per_district"] >= 1,
            "Pump/weir fixture requires storage")
    return dict(p)

def build_graph(parameters):
    p = validate_parameters(parameters)
    rng = random.Random(p["seed"])
    nodes, links, catchments, gauges, actions = [], [], [], [], {}
    def node(id_, kind, z, x, y, **attrs):
        nodes.append({"id": id_, "type": kind, "invert_m": z, "x": x, "y": y, **attrs})
    def link(id_, kind, up, down, **attrs):
        links.append({"id": id_, "type": kind, "from": up, "to": down, **attrs})
    def pipe(id_, up, down, diameter=0.8, length=100):
        link(id_, "conduit", up, down, diameter_m=diameter, length_m=length, roughness=0.013)
    d, b, s, o = (p[k] for k in ("district_count", "branches_per_district", "storage_per_district", "outfall_count"))
    for j in range(1, o + 1):
        node(f"OC{j}", "junction", 94.5, j * 250, 0, max_depth_m=4.0)
        node(f"OF{j}", "outfall", 93.5, j * 250, -100)
        pipe(f"OUT{j}", f"OC{j}", f"OF{j}", 1.6)
    for i in range(1, d + 1):
        x = i * 250
        z = 101.5 - i * 0.25
        gauges.append({"id": f"RG{i}", "series_id": f"TS{i}", "interval_seconds": 300})
        node(f"T{i}", "junction", z - 1.0, x, 300, max_depth_m=4.0)
        for j in range(1, b + 1):
            jid = f"J{i}_{j}"
            node(jid, "junction", z + 0.3, x + j * 25, 500, max_depth_m=3.0)
            catchments.append({"id": f"SC{i}_{j}", "gauge": f"RG{i}", "receiver": jid,
                "area_ha": round(rng.uniform(0.8, 2.2), 3),
                "impervious_pct": round(rng.uniform(40, 75), 2),
                "width_m": round(rng.uniform(50, 120), 2),
                "slope_pct": round(rng.uniform(0.5, 2.0), 3)})
            pipe(f"C{i}_{j}", jid, f"T{i}", 0.7)
        previous = f"T{i}"
        for j in range(1, s + 1):
            sid = f"ST{i}_{j}"
            node(sid, "storage", z - 1.0 - j * 0.7, x, 300-j*80,
                 max_depth_m=3.0, area_curve=[[0.0, 180.0], [1.5, 260.0], [3.0, 350.0]])
            pipe(f"S{i}_{j}", previous, sid, 1.0)
            previous = sid
        receiver = f"OC{1+(i-1)%o}"
        vid = f"V{i}"
        link(vid, "orifice", previous, receiver, diameter_m=0.48,
             crest_m=0.15, discharge_coefficient=0.65)
        actions[vid] = {"kind": "continuous", "minimum": 0.0, "maximum": 1.0,
                        "observe": previous, "unit": "fraction_open"}
        if p["equipment"] == "mixed_pump_weir" and i == 1:
            link("P1", "pump", previous, receiver, curve=[[0.0,0.12],[2.0,0.08],[5.0,0.0]])
            actions["P1"] = {"kind": "binary", "minimum": 0.0, "maximum": 1.0,
                             "observe": previous, "unit": "on_off"}
            link("W1", "weir", previous, f"OC{1+i%o}", crest_m=1.5,
                 width_m=0.8, height_m=0.8, discharge_coefficient=1.7)
    if p["topology_mode"] in ("cross_connected", "split_rejoin"):
        for i in range(1, d):
            pipe(f"X{i}", f"T{i}", f"T{i+1}", 0.5, 200)
    if p["topology_mode"] == "split_rejoin":
        # Alternate runoff pathway, not just an extra branch count.
        for i in range(1, d):
            pipe(f"B{i}", f"J{i}_1", f"T{i+1}", 0.5, 230)
    graph = {"generator_id": GENERATOR_ID, "generator_version": VERSION, "parameters": p,
             "nodes": nodes, "links": links, "catchments": catchments, "gauges": gauges,
             "action_schema": actions,
             "observation_schema": {n["id"]: "depth_m" for n in nodes if n["type"] != "outfall"},
             "scientific_acceptance": False}
    validate_graph(graph)
    return graph

def validate_graph(graph, *, max_nodes=MAX_NODES, max_links=MAX_LINKS, min_outfalls=2):
    nodes, links, catches, gauges = (graph[k] for k in ("nodes", "links", "catchments", "gauges"))
    require(type(max_nodes) is int and max_nodes > 0 and type(max_links) is int and max_links > 0, "Invalid graph budget")
    require(0 < len(nodes) <= max_nodes and 0 < len(links) <= max_links, "Graph size outside authorized budget")
    ids = [x["id"] for x in nodes+links+catches+gauges]
    require(len(ids) == len(set(ids)), "Duplicate component ID")
    nmap = {n["id"]: n for n in nodes}
    outfalls = {n["id"] for n in nodes if n["type"] == "outfall"}
    require(type(min_outfalls) is int and min_outfalls >= 1, "Invalid outlet bound")
    require(len(outfalls) >= min_outfalls, "Required outfalls missing")
    require(all(x["type"] in ("junction", "storage", "outfall") for x in nodes), "Unsupported node type")
    incoming, outgoing = {n: [] for n in nmap}, {n: [] for n in nmap}
    for e in links:
        a, b = e["from"], e["to"]
        require(a in nmap and b in nmap and a != b and a not in outfalls, "Invalid link endpoints")
        require(e["type"] in ("conduit","orifice","pump","weir"), "Unsupported link type")
        incoming[b].append(a)
        outgoing[a].append(b)
        if e["type"] == "conduit":
            require(nmap[a]["invert_m"] > nmap[b]["invert_m"], "Nonpositive gravity slope")
            require(e["diameter_m"] > 0 and e["length_m"] > 0 and e["roughness"] > 0, "Invalid conduit")
    require(all(len(incoming[x]) == 1 and not outgoing[x] for x in outfalls),
            "SWMM outfall must have exactly one incoming link")
    # Directed reachability is a construction check, not a claim that DYNWAVE
    # cannot reverse flow. All native nodes must reach a boundary.
    def reachable(starts, adjacency):
        todo, seen = list(starts), set()
        while todo:
            x = todo.pop()
            if x not in seen:
                seen.add(x)
                todo.extend(adjacency[x])
        return seen
    # One reverse traversal from all outfalls is equivalent to checking
    # each node's forward reachability; scales linearly in graph size.
    require(reachable(outfalls, incoming) == set(nmap), "Node without outlet path")
    gs = {g["id"] for g in gauges}
    require(all(c["receiver"] in nmap and c["receiver"] not in outfalls and c["gauge"] in gs
                for c in catches), "Invalid catchment binding")
    active = reachable((c["receiver"] for c in catches), outgoing)
    require(active == set(nmap), "Unused or disconnected hydraulic node")
    expected_actions = {e["id"] for e in links if e["type"] in ("orifice","pump")}
    require(set(graph["action_schema"]) == expected_actions, "Action inventory mismatch")
    for e in links:
        if e["id"] in expected_actions:
            a = graph["action_schema"][e["id"]]
            require(a["observe"] == e["from"] and a["minimum"] == 0 and a["maximum"] == 1,
                    "Actuator observation/bounds mismatch")
            require(a["kind"] == ("binary" if e["type"] == "pump" else "continuous"), "Actuator kind mismatch")
    require(set(graph["observation_schema"]) == set(nmap)-outfalls, "Observation inventory mismatch")
    for n in nodes:
        if n["type"] == "storage":
            pts = n["area_curve"]
            require(len(pts) >= 2 and pts[0][0] == 0 and pts[-1][0] >= n["max_depth_m"] and
                    all(a[0] < b[0] for a,b in zip(pts,pts[1:])) and all(y > 0 for _,y in pts),
                    "Invalid storage area curve")
    return {"node_count": len(nodes), "link_count": len(links), "component_counts":
            dict(Counter([n["type"] for n in nodes]+[e["type"] for e in links]+
                         ["subcatchment"]*len(catches)+["rain_gage"]*len(gauges)))}

def synthetic_event(graph, variant="single"):
    require(variant in ("single","staggered","double"), "Unsupported public event")
    base = [0,2,8,16,28,35,28,16,8,3,0,0] + [0]*12
    if variant == "double":
        base = [0,2,8,25,30,15,4,0,0,4,14,28,35,16,7,2] + [0]*8
    rainfall = {}
    for i,g in enumerate(graph["gauges"]):
        lag = i*2 if variant == "staggered" else 0
        rainfall[g["id"]] = [0]*lag + base[:24-lag]
    return {"origin":"synthetic_engineering_fixture", "unit":"mm/h",
            "interval_seconds":300,"duration_seconds":7200,"variant":variant,"rainfall":rainfall}

def compile_inp(graph, event, *, max_nodes=MAX_NODES, max_links=MAX_LINKS, min_outfalls=2):
    stats = validate_graph(graph, max_nodes=max_nodes, max_links=max_links, min_outfalls=min_outfalls)
    require(event["origin"] == "synthetic_engineering_fixture" and event["unit"] == "mm/h" and
            event["interval_seconds"] == 300 and event["duration_seconds"] == 7200, "Forcing contract mismatch")
    require(set(event["rainfall"]) == {g["id"] for g in graph["gauges"]}, "Gauge event mismatch")
    for series in event["rainfall"].values():
        require(len(series)==24 and all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=100 for v in series),
                "Invalid rainfall series")
    require(any(max(v)>0 for v in event["rainfall"].values()), "Empty event")
    sections = {}
    def add(k, *rows):
        sections.setdefault(k,[]).extend(rows)
    add("TITLE","WaterArena modular drainage v0.2 synthetic fixture")
    add("OPTIONS","FLOW_UNITS CMS","INFILTRATION HORTON","FLOW_ROUTING DYNWAVE",
        "START_DATE 01/01/2020","START_TIME 00:00:00","REPORT_START_DATE 01/01/2020",
        "REPORT_START_TIME 00:00:00","END_DATE 01/01/2020","END_TIME 02:00:00",
        "REPORT_STEP 00:05:00","WET_STEP 00:00:30","DRY_STEP 01:00:00","ROUTING_STEP 00:00:10",
        "ALLOW_PONDING NO","INERTIAL_DAMPING PARTIAL","VARIABLE_STEP 0.75")
    add("EVAPORATION","CONSTANT 0.0")
    for g in graph["gauges"]:
        add("RAINGAGES",f"{g['id']} INTENSITY 00:05 1.0 TIMESERIES {g['series_id']}")
        for i,value in enumerate(event["rainfall"][g["id"]]+[0]):
            add("TIMESERIES",f"{g['series_id']} 01/01/2020 {i//12:02d}:{i%12*5:02d} {value}")
    for c in graph["catchments"]:
        id_ = c["id"]
        add("SUBCATCHMENTS",f"{id_} {c['gauge']} {c['receiver']} {c['area_ha']} {c['impervious_pct']} {c['width_m']} {c['slope_pct']} 0")
        add("SUBAREAS",f"{id_} 0.015 0.20 2.0 1.0 25 OUTLET 100")
        add("INFILTRATION",f"{id_} 3.0 0.5 4.0 7.0 0")
    for n in graph["nodes"]:
        id_,z = n["id"],n["invert_m"]
        if n["type"]=="junction":
            add("JUNCTIONS",f"{id_} {z} {n['max_depth_m']} 0 0 0")
        elif n["type"]=="outfall":
            add("OUTFALLS",f"{id_} {z} FREE NO")
        else:
            curve = "A_"+id_
            add("STORAGE",f"{id_} {z} {n['max_depth_m']} 0 TABULAR {curve} 0 0 0")
            for i,(x,y) in enumerate(n["area_curve"]):
                add("CURVES",f"{curve} {'STORAGE ' if i==0 else ''}{x} {y}")
        add("COORDINATES",f"{id_} {n['x']} {n['y']}")
    for e in graph["links"]:
        id_,a,b=e["id"],e["from"],e["to"]
        if e["type"]=="conduit":
            add("CONDUITS",f"{id_} {a} {b} {e['length_m']} {e['roughness']} 0 0 0")
            add("XSECTIONS",f"{id_} CIRCULAR {e['diameter_m']} 0 0 0 1")
        elif e["type"]=="orifice":
            add("ORIFICES",f"{id_} {a} {b} BOTTOM {e['crest_m']} {e['discharge_coefficient']} NO 0")
            add("XSECTIONS",f"{id_} CIRCULAR {e['diameter_m']} 0 0 0 1")
        elif e["type"]=="pump":
            curve="PC_"+id_
            add("PUMPS",f"{id_} {a} {b} {curve} OFF 0 0")
            for i,(x,y) in enumerate(e["curve"]):
                add("CURVES",f"{curve} {'PUMP3 ' if i==0 else ''}{x} {y}")
        else:
            add("WEIRS",f"{id_} {a} {b} TRANSVERSE {e['crest_m']} {e['discharge_coefficient']} NO 0 0 YES")
            add("XSECTIONS",f"{id_} RECT_OPEN {e['height_m']} {e['width_m']} 0 0 1")
    add("REPORT","INPUT YES","SUBCATCHMENTS ALL","NODES ALL","LINKS ALL")
    inp="\n\n".join("["+k+"]\n"+"\n".join(v) for k,v in sections.items())+"\n"
    manifest={"generator":{"id":GENERATOR_ID,"version":VERSION},"parameters":graph["parameters"],
              **stats,"graph_sha256":digest(graph),"event_sha256":digest(event),
              "inp_sha256":hashlib.sha256(inp.encode()).hexdigest(),
              "actuator_ids":list(graph["action_schema"]),"scientific_acceptance":False}
    return {"manifest":manifest,"graph":graph,"event":event,"inp_text":inp}

def generate(parameters, event_variant="single"):
    graph=build_graph(parameters)
    return compile_inp(graph,synthetic_event(graph,event_variant))
