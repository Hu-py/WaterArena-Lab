"""W8.14: non-mutating catchment diagnostics at raster, vector and INP stages.

The 4-neighbour polygonization is a counterfactual on identical D8 labels,
not a geometry repair or changed routing. Actual upstream outputs are returned
unchanged. Invalid geometry prevents full overlap and formal acceptance.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from contextlib import contextmanager
import functools
import math
from pathlib import Path
import json
from .world_validity import parse_sections, model, catchment_targets, quantiles, require, file_sha, write

def polygon_stats(geometries,ids=None):
    from shapely.validation import explain_validity
    items=list(geometries);valid=[];reasons=Counter();types=Counter();invalid_ids=set()
    if ids is not None:ids=list(map(str,ids))
    for i,g in enumerate(items):
        if g is None or g.is_empty:
            reasons["empty_or_missing"]+=1
        elif not g.is_valid:
            reasons[explain_validity(g).split("[",1)[0]]+=1
        elif g.geom_type not in ("Polygon","MultiPolygon") or g.area<=0:
            reasons["nonpositive_or_nonpolygon"]+=1
        else:
            valid.append(g)
            types[g.geom_type]+=1
            continue
        if ids is not None:invalid_ids.add(ids[i])
    areas=[g.area for g in items if g is not None and math.isfinite(g.area)]
    result={"rows":len(items),"valid_positive_polygons":len(valid),"invalid_rows":len(items)-len(valid),
            "invalid_reasons":dict(reasons),"valid_types":dict(types),
            "area_sum_raw_m2":sum(areas),"valid_area_sum_m2":sum(g.area for g in valid),
            "hole_count_valid":sum(len(p.interiors) for g in valid for p in (g.geoms if g.geom_type=="MultiPolygon" else (g,)))}
    if ids is not None:
        count=Counter(ids)
        result.update(unique_ids=len(count),duplicate_id_rows=sum(v-1 for v in count.values()),
                      invalid_id_count=len(invalid_ids),invalid_id_examples=sorted(invalid_ids)[:20])
    return result

def raster_counterfactual(data,nodata,transform):
    import numpy as np
    from rasterio.features import shapes
    from shapely.geometry import shape
    require(data.ndim==2 and data.dtype.kind in "iu","Counterfactual expects integer basin labels")
    mask=data!=nodata
    pixel=abs(transform.a*transform.e-transform.b*transform.d)
    expected=int(np.count_nonzero(mask))*pixel
    result={"label_cells":int(np.count_nonzero(mask)),"expected_cell_area_m2":expected,
            "distinct_nonzero_labels":int(np.unique(data[mask]).size),"same_d8_labels":True}
    for connectivity in (8,4):
        geoms=[];ids=[]
        for g,v in shapes(data,mask=mask,transform=transform,connectivity=connectivity):
            geoms.append(shape(g));ids.append(int(v))
        p=polygon_stats(geoms,ids);p["area_difference_vs_cells_m2"]=p["area_sum_raw_m2"]-expected
        result[str(connectivity)]=p
    return result

@contextmanager
def trace_upstream(path):
    """Patch only bounded instrumentation around exact upstream functions."""
    from swmmanywhere import geospatial_utilities as geo
    import importlib.metadata as md
    require(md.version("swmmanywhere")=="0.2.4","Unexpected upstream package")
    path=Path(path);state={"record_type":"w8_catchment_upstream_trace","stages":[],
                           "mutates_upstream_geometry":False,"scientific_acceptance":False}
    orig={k:getattr(geo,k) for k in ("vectorize","delineate_catchment_pyflwdir",
           "attach_unconnected_subareas","derive_subcatchments","derive_rc")}
    inside=0
    def record(name,**data):
        state["stages"].append({"stage":name,**data});write(path,state)
    @functools.wraps(orig["vectorize"])
    def vectorize(data,nodata,transform,crs,name="value"):
        actual=orig["vectorize"](data,nodata,transform,crs,name)
        if inside:
            record("same_label_raster_polygonization",actual=polygon_stats(actual.geometry,actual[name]),
                   counterfactual=raster_counterfactual(data,nodata,transform))
        return actual
    @functools.wraps(orig["delineate_catchment_pyflwdir"])
    def delineate(*args,**kwargs):
        nonlocal inside
        inside+=1
        try:
            g=orig["delineate_catchment_pyflwdir"](*args,**kwargs)
            record("after_d8_delineation",stats=polygon_stats(g.geometry,g.id))
            return g
        finally:inside-=1
    @functools.wraps(orig["attach_unconnected_subareas"])
    def attach(g,subareas):
        record("before_fragment_attachment",stats=polygon_stats(g.geometry,g.id),
               detached=polygon_stats(subareas))
        result=orig["attach_unconnected_subareas"](g,subareas)
        record("after_fragment_attachment",stats=polygon_stats(result.geometry,result.id))
        return result
    def wrapping(name):
        @functools.wraps(orig[name])
        def call(*args,**kwargs):
            g=orig[name](*args,**kwargs)
            record("after_"+name,stats=polygon_stats(g.geometry,g.id))
            return g
        return call
    try:
        geo.vectorize=vectorize;geo.delineate_catchment_pyflwdir=delineate
        geo.attach_unconnected_subareas=attach
        geo.derive_subcatchments=wrapping("derive_subcatchments")
        geo.derive_rc=wrapping("derive_rc")
        write(path,state);yield
    finally:
        for k,v in orig.items():setattr(geo,k,v)

def overlap(geoms):
    from shapely.ops import unary_union
    valid=[g for g in geoms if g is not None and not g.is_empty and g.is_valid and
           g.geom_type in ("Polygon","MultiPolygon") and g.area>0]
    total=sum(g.area for g in valid)
    area=unary_union(valid).area if valid else 0.0
    return {"scope":"all" if len(valid)==len(geoms) else "valid_subset_only",
            "valid_rows":len(valid),"excluded_rows":len(geoms)-len(valid),
            "sum_m2":total,"union_m2":area,"overlap_excess_m2":max(0.0,total-area),
            "overlap_fraction_of_sum":max(0.0,total-area)/total if total else None}

def audit_candidate(inp,subpath,nodepath,dem,trace,crs):
    import geopandas as gpd
    import rasterio
    from shapely.geometry import Polygon,Point
    from pyproj import CRS
    import numpy as np
    from .graz_spatial_trial import polygon_groups
    inp,subpath,nodepath,dem,trace=map(Path,(inp,subpath,nodepath,dem,trace))
    sections=parse_sections(inp.read_text(encoding="utf-8-sig"));m=model(inp)
    subs=gpd.read_parquet(subpath);nodes=gpd.read_parquet(nodepath)
    target=CRS.from_user_input(crs)
    require(target.is_projected and all(ax.unit_name=="metre" for ax in target.axis_info),"Projected metre CRS required")
    require(CRS.from_user_input(subs.crs)==target and CRS.from_user_input(nodes.crs)==target,"GeoParquet CRS mismatch")
    subs=subs.copy();nodes=nodes.copy();subs["audit_key"]=subs.id.astype(str).str.upper()+"-SUB"
    nodes["audit_key"]=nodes.id.astype(str).str.upper()
    selected=subs[subs.audit_key.isin(m["catchments"])]
    by_id=defaultdict(list)
    for row in selected.itertuples():by_id[row.audit_key].append(row)
    node_by_id=defaultdict(list)
    for row in nodes.itertuples():node_by_id[row.audit_key].append(row)
    groups=polygon_groups(sections);polys={k:Polygon(v) for k,v in groups.items()}
    matches=[];missing=[];ambiguous=[];gvalid_to_invalid=0;ginvalid_to_valid=0
    geometry_hole_loss=0;area_errors=[];width_errors=[];slope_errors=[];rc_errors=[];node_dists=[]
    targets,bad=catchment_targets(m)
    for k,c in m["catchments"].items():
        v=by_id.get(k,[])
        if not v or k not in polys:missing.append(k);continue
        if len(v)!=1:ambiguous.append(k);continue
        row=v[0];p=polys[k];g=row.geometry
        if g is None or g.is_empty:missing.append(k);continue
        matches.append(k)
        gvalid_to_invalid+=bool(g.is_valid and not p.is_valid)
        ginvalid_to_valid+=bool(not g.is_valid and p.is_valid)
        if g.geom_type=="Polygon" and g.is_valid and p.is_valid:geometry_hole_loss+=len(g.interiors)
        if p.is_valid and p.area>0:area_errors.append(abs(c["area_ha"]*10000-p.area)/p.area)
        if g.is_valid and g.area>0:
            # Native declared hydraulic area can differ from the exported map.
            width_errors.append(abs(c["width_m"]-math.sqrt(g.area/math.pi)))
        if math.isfinite(float(row.slope)):slope_errors.append(abs(c["slope_pct"]-float(row.slope)*100))
        if math.isfinite(float(row.rc)):rc_errors.append(abs(c["impervious_pct"]-float(row.rc)))
        if p.is_valid and p.area>0 and targets.get(k) in m["coordinates"]:
            node_dists.append(p.distance(Point(m["coordinates"][targets[k]])))
    terrain={"status":"not_assessed"}
    with rasterio.open(dem) as ds:
        require(CRS.from_user_input(ds.crs)==target,"DEM CRS differs from candidate")
        coords=[];surface=[]
        for k,xy in m["coordinates"].items():
            g=node_by_id.get(k,[])
            if len(g)==1 and hasattr(g[0],"surface_elevation") and math.isfinite(float(g[0].surface_elevation)):
                coords.append(xy);surface.append(float(g[0].surface_elevation))
        diffs=[];masked=0
        for observed,expected,xy in zip(ds.sample(coords,masked=True),surface,coords):
            v=observed[0]
            if np.ma.is_masked(v) or not math.isfinite(float(v)) or not (ds.bounds.left<=xy[0]<=ds.bounds.right and ds.bounds.bottom<=xy[1]<=ds.bounds.top):
                masked+=1
            else:diffs.append(expected-float(v))
        terrain={"status":"descriptive_only","matched_native_geoparquet_nodes":len(coords),
                 "dem_missing_or_outside":masked,"surface_minus_raw_dem_m":quantiles(diffs),
                 "dem_resolution_m":list(ds.res),"not_d8_path_validation":True,
                 "scope":"raw elevation point samples; no assertion of true pipe invert or conditioned raster flow path"}
    return {"record_type":"w8_catchment_spatial_audit","status":"diagnostic_only",
            "exact_files_sha256":{k:file_sha(v) for k,v in {"inp":inp,"subcatchments":subpath,"nodes":nodepath,"dem":dem,"upstream_trace":trace}.items()},
            "upstream_trace":json.loads(trace.read_text()),"geoparquet_all":polygon_stats(subs.geometry,subs.audit_key),
            "geoparquet_exported_ids":polygon_stats(selected.geometry,selected.audit_key),
            "inp_polygon_stats":polygon_stats(polys.values(),polys.keys()),
            "id_binding":{"one_to_one_rows":len(matches),"missing_rows":len(missing),"ambiguous_rows":len(ambiguous),
                          "unresolved_hydraulic_receivers":len(bad),"valid_source_to_invalid_inp":gvalid_to_invalid,
                          "invalid_source_to_valid_inp":ginvalid_to_valid,"source_holes_not_represented_by_inp_exterior":geometry_hole_loss},
            "hydraulic_area_vs_valid_inp_polygon_relative_absolute_error":quantiles(area_errors),
            "hydraulic_width_vs_sqrt_valid_source_area_over_pi_absolute_m":quantiles(width_errors),
            "hydraulic_slope_vs_source_absolute_pct_points":quantiles(slope_errors),
            "hydraulic_imperviousness_vs_source_absolute_pct_points":quantiles(rc_errors),
            "distance_valid_inp_polygon_to_receiving_node_m":quantiles(node_dists),
            "overlap":overlap(list(polys.values())),"terrain":terrain,
            "design_scope":"diagnostic only; not sufficient to establish service area, drainage direction or facility equivalence",
            "scientific_acceptance":False,"world_admission":"blocked"}
