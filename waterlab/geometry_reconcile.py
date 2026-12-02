"""Geometry-consistency hooks before upstream topology and hydraulic design.

Use the upstream geometry repair (inferred straight segment if necessary),
then synchronize geometric length before slope/weight calculation and again
before pipe sizing. Do not edit the resulting INP or copy a real sewer.
"""
from __future__ import annotations
import math

def sync_street_geometry(graph,stage):
    from swmmanywhere.graph_utilities import graphfcns
    g=graphfcns.fix_geometries(graph)
    reviewed=changed=short=0;max_delta=0.0
    for u,v,d in g.edges(data=True):
        if d.get("edge_type","street")!="street":
            continue
        old=float(d["length"]); geom=d["geometry"]
        a=(float(g.nodes[u]["x"]),float(g.nodes[u]["y"]))
        b=(float(g.nodes[v]["x"]),float(g.nodes[v]["y"]))
        chord=math.dist(a,b); length=float(geom.length)
        if not math.isfinite(length) or not math.isfinite(old) or length<=0 or chord<=0:
            raise ValueError("Invalid inferred street geometry before design")
        if math.dist(tuple(geom.coords[0])[:2],a)>1e-6 or math.dist(tuple(geom.coords[-1])[:2],b)>1e-6:
            raise ValueError("Inferred street geometry endpoints differ from graph")
        if length+1e-6<chord:
            raise ValueError("Geometric length shorter than chord before design")
        reviewed+=1;short+=int(old+max(.1,.01*chord)<chord)
        changed+=int(abs(length-old)>1e-6)
        max_delta=max(max_delta,abs(length-old))
        d["length"]=length
    if not reviewed:raise ValueError("No street pipes to design")
    return g,{"stage":stage,"reviewed_street_edges":reviewed,
              "length_attributes_changed":changed,"short_chords_before_sync":short,
              "max_abs_length_change_m":max_delta,"short_chords_after_sync":0}

def register_hooks():
    from swmmanywhere.graph_utilities import BaseGraphFunction,register_graphfcn,graphfcns
    reports=[]
    names=("w8_geometry_pre_topology","w8_geometry_pre_sizing")
    if any(k in graphfcns for k in names):
        raise ValueError("Use a fresh process for each W8 geometry variant")
    @register_graphfcn
    class w8_geometry_pre_topology(BaseGraphFunction,
            required_edge_attributes=["geometry","length","edge_type"],
            required_node_attributes=["x","y"],adds_edge_attributes=["length"]):
        def __call__(self,G,**kwargs):
            g,r=sync_street_geometry(G,"before_slope_weights_and_topology")
            reports.append(r);return g
    @register_graphfcn
    class w8_geometry_pre_sizing(BaseGraphFunction,
            required_edge_attributes=["geometry","length","edge_type"],
            required_node_attributes=["x","y"],adds_edge_attributes=["length"]):
        def __call__(self,G,**kwargs):
            g,r=sync_street_geometry(G,"before_pipe_by_pipe_design")
            reports.append(r);return g
    return reports

def pipeline_with_hooks(default):
    steps=list(default)
    if steps.count("set_surface_slope")!=1 or steps.count("pipe_by_pipe")!=1:
        raise ValueError("Upstream graph pipeline changed; re-review hook placement")
    steps.insert(steps.index("set_surface_slope"),"w8_geometry_pre_topology")
    steps.insert(steps.index("pipe_by_pipe"),"w8_geometry_pre_sizing")
    return steps
