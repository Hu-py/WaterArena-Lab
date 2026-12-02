"""Service-area and corridor-constrained gravity collector design (development)."""
from __future__ import annotations
import argparse
import hashlib
import heapq
import json
import math
from pathlib import Path
from shapely.geometry import shape, Point, LineString
from shapely.ops import unary_union
from pyproj import CRS

ROLES = {"service_area", "corridors", "terrain_and_inverts", "catchments_and_loads", "terminal_and_design"}

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()

def number(v, label, minimum=None):
    require(type(v) in (int, float) and math.isfinite(v) and (minimum is None or v >= minimum), "Invalid " + label)
    return float(v)

def polygon(g):
    p = shape(g)
    require(p.geom_type in ("Polygon", "MultiPolygon") and p.is_valid and not p.is_empty and p.area > 0, "Invalid polygon; do not repair or clip implicitly")
    return p

def load_bundle(path):
    path = Path(path).resolve()
    manifest = json.loads(path.read_text())
    scope = manifest["scope"]
    require(scope in ("synthetic_engineering_fixture", "independent_design_candidate"), "Invalid scope")
    require(set(manifest["sources"]) == ROLES, "Missing independent design roles")
    data, pins = {}, {}
    origin = "synthetic_assumption" if scope == "synthetic_engineering_fixture" else "independent_design_evidence"
    for role, item in manifest["sources"].items():
        p = (path.parent / item["file"]).resolve()
        require(path.parent in p.parents and p.is_file() and sha(p) == item["sha256"], "Missing/changed source: " + role)
        require(item.get("origin") == origin and bool(item.get("description")), "Explicit provenance required: " + role)
        data[role] = json.loads(p.read_text())
        pins[role] = sha(p)
    return data, pins, scope

def design(data):
    require(set(data) == ROLES, "Incomplete source bundle")
    domain = data["service_area"]
    crs = CRS.from_user_input(domain["crs"])
    require(crs.is_projected and all(a.unit_name == "metre" for a in crs.axis_info), "Projected metre CRS required")
    for role in ROLES - {"service_area"}:
        require(CRS.from_user_input(data[role]["crs"]) == crs, "CRS mismatch: " + role)
    area = polygon(domain["geometry"])
    settings = data["terminal_and_design"]
    root = settings["terminal_id"]
    slope_min = number(settings["min_gravity_slope"], "minimum slope", 1e-8)
    cover = number(settings["min_endpoint_cover_m"], "cover", 0)
    max_excavation = number(settings["max_endpoint_excavation_m"], "excavation", cover)
    rain = number(settings["screen_rain_mm_h"], "screen rain", 0)
    safety = number(settings["capacity_factor"], "capacity factor", 1)
    diameters = sorted(set(number(d, "catalogue diameter", 1e-8) for d in settings["diameters_m"]))
    roughness = number(settings["manning_n"], "Manning roughness", 1e-8)
    require(bool(diameters), "No available pipe sizes")
    lo, hi = settings["connected_area_fraction_range"]
    require(0 < lo <= hi <= 1, "Invalid connected footprint fraction")
    nodes = {}
    for n in data["terrain_and_inverts"]["nodes"]:
        k = n["id"]
        require(isinstance(k, str) and k and k not in nodes, "Duplicate/invalid node")
        xy = tuple(number(v, "coordinate") for v in n["xy"])
        require(len(xy) == 2 and area.covers(Point(xy)), "Node outside service area: " + k)
        surface, invert = number(n["surface_m"], "surface"), number(n["invert_m"], "invert")
        require(cover < surface - invert <= max_excavation, "Endpoint excavation violation: " + k)
        nodes[k] = {"xy": xy, "surface_m": surface, "invert_m": invert}
    require(root in nodes, "Missing explicitly bound terminal")
    catches, polygons, demand = {}, [], {k: 0.0 for k in nodes}
    for c in data["catchments_and_loads"]["catchments"]:
        k, receiver = c["id"], c["receiver_id"]
        require(isinstance(k, str) and k and k not in catches and receiver in nodes and receiver != root, "Invalid catchment binding")
        p = polygon(c["geometry"])
        require(area.covers(p), "Catchment crosses service boundary: " + k)
        # A receiver need not be inside its polygon, but its distance must be reviewed.
        distance = p.distance(Point(nodes[receiver]["xy"]))
        require(distance <= number(c["max_receiver_distance_m"], "receiver tolerance", 0), "Catchment receiver too distant: " + k)
        imp = number(c["impervious_fraction"], "impervious fraction", 0)
        coef = number(c["runoff_coefficient"], "screen coefficient", 0)
        require(imp <= 1 and imp <= coef <= 1, "Invalid impervious/runoff fraction")
        dwf = number(c["peak_dwf_m3s"], "peak wastewater", 0)
        flow = p.area * coef * rain / 3600000 + dwf
        demand[receiver] += flow
        catches[k] = {"receiver_id": receiver, "area_m2": p.area, "impervious_fraction": imp, "peak_dwf_m3s": dwf, "screen_flow_m3s": flow, "receiver_distance_m": distance}
        polygons.append(p)
    require(bool(catches), "Missing contributing catchments")
    footprint = unary_union(polygons).area
    area_sum = sum(p.area for p in polygons)
    require(area_sum - footprint <= max(1e-6, area_sum * 1e-9), "Overlapping contributing areas")
    require(lo <= footprint / area.area <= hi, "Connected footprint does not satisfy explicit coverage range")
    # Only explicitly allowed corridors, with endpoint invert and geometric checks.
    reverse = {k: [] for k in nodes}
    edges, rejected = {}, {}
    for e in data["corridors"]["edges"]:
        k, u, v = e["id"], e["u"], e["v"]
        require(isinstance(k, str) and k and k not in edges and k not in rejected and u in nodes and v in nodes and u != v, "Invalid corridor binding")
        line = shape(e["geometry"])
        require(line.geom_type == "LineString" and line.is_valid and line.is_simple and line.length > 0, "Invalid corridor geometry")
        require(Point(line.coords[0]).distance(Point(nodes[u]["xy"])) < .001 and Point(line.coords[-1]).distance(Point(nodes[v]["xy"])) < .001, "Corridor endpoints disagree with node IDs")
        if e.get("permitted") is not True or not area.covers(line):
            rejected[k] = "not_permitted_or_outside_service_area"
            continue
        if nodes[u]["invert_m"] < nodes[v]["invert_m"]:
            u, v = v, u
        slope = (nodes[u]["invert_m"] - nodes[v]["invert_m"]) / line.length
        if slope < slope_min:
            rejected[k] = "insufficient_gravity_slope"
            continue
        edges[k] = {"from": u, "to": v, "length_m": line.length, "slope": slope}
        reverse[v].append((u, k))
    # Reverse shortest paths form a rooted gravity tree; no cross-gap stitching.
    distance, parent, queue = {root: 0.0}, {}, [(0.0, root)]
    while queue:
        d, v = heapq.heappop(queue)
        if d != distance[v]:
            continue
        for u, k in sorted(reverse[v]):
            trial = d + edges[k]["length_m"]
            if trial < distance.get(u, math.inf):
                distance[u], parent[u] = trial, k
                heapq.heappush(queue, (trial, u))
    receivers = {c["receiver_id"] for c in catches.values()}
    require(receivers <= distance.keys(), "Unreachable contributing receivers: " + ", ".join(sorted(receivers - distance.keys())))
    active = {root}
    for u in sorted(receivers):
        while u not in active:
            active.add(u)
            u = edges[parent[u]]["to"]
    # Route the independent load screen downstream, then choose catalog sizes.
    flow = dict(demand)
    pipes = []
    for u in sorted(active - {root}, key=lambda n: (-distance[n], n)):
        k = parent[u]
        e = edges[k]
        v = e["to"]
        target = flow[u] * safety
        sizes = []
        for d in diameters:
            capacity = math.pi * d*d/4 * (d/4)**(2/3) * math.sqrt(e["slope"]) / roughness
            if capacity >= target and all(nodes[x]["surface_m"] - nodes[x]["invert_m"] - d >= cover for x in (u,v)):
                sizes.append((d, capacity))
        require(bool(sizes), "No feasible screened pipe at corridor: " + k)
        d, capacity = sizes[0]
        pipes.append({"id": k, **e, "diameter_m": d, "screen_flow_m3s": flow[u], "screen_capacity_m3s": capacity})
        flow[v] += flow[u]
    require(abs(flow[root] - sum(demand.values())) <= max(1e-9, flow[root]*1e-9), "Load conservation failure")
    return {"record_type": "w8_service_constrained_collector_plan", "status": "candidate_design_only", "crs": crs.to_string(), "terminal_id": root,
            "service_area_m2": area.area, "connected_area_m2": footprint, "connected_area_fraction": footprint/area.area,
            "nodes": {k: nodes[k] for k in sorted(active)}, "pipes": pipes, "catchments": catches,
            "rejected_corridors": rejected, "terminal_screen_flow_m3s": flow[root], "weak_components": 1,
            "scope_limit": "strict gravity tree; endpoint cover and steady full-flow screen only; no native run, facility placement, dynamic tailwater or surveyed network claim",
            "scientific_acceptance": False, "world_admission": "blocked"}

def run(manifest, out):
    data, pins, scope = load_bundle(manifest)
    plan = design(data)
    plan.update(scope=scope, source_sha256s=pins, manifest_sha256=sha(manifest), input_digest=digest(data))
    out = Path(out)
    require(not out.exists(), "Refuse overwrite")
    out.write_text(json.dumps(plan, indent=2, sort_keys=True, allow_nan=False)+"\n")
    return plan

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    run(a.manifest, a.out)
