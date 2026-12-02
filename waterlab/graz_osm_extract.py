"""Acquire one public regional OSM PBF and derive street/waterway graphs offline.

The source is contemporary OpenStreetMap, not the reference sewer graph.
Complete way node IDs are preserved; OSMnx constructs graph topology, so a
geometric crossing without a shared OSM node is not made into an intersection.
No public Overpass requests are needed. Raw data stay in temporary storage.
"""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import importlib.metadata as md
import json
import math
from pathlib import Path
import re
import urllib.request
from xml.etree import ElementTree as ET
from .world_validity import require, file_sha, write
from .offline_spatial import deny_python_network, ROLE_NAMES

BASE="https://download.bbbike.org/osm/bbbike/Graz/"
NAME="Graz.osm.pbf"
MAX_BYTES=256*1024*1024
OSMNX="2.1.2"
OSMIUM="4.2.0"
CLAUSE=re.compile(r'\["([^"]+)"(?:!~"([^"]*)")?\]')

def checked_filter(query):
    """Translate only the fixed existence and negated-regex clauses of the
    pinned upstream OSMnx built-in network filters. Fail on other syntax."""
    matches=list(CLAUSE.finditer(query))
    require(matches and "".join(m.group(0) for m in matches)==query,
            "Unreviewed upstream network filter syntax")
    return [(m.group(1),re.compile(m.group(2)) if m.group(2) is not None else None) for m in matches]

def matches(tags,clauses):
    for k,pattern in clauses:
        if pattern is None:
            if k not in tags:return False
        elif k in tags and pattern.search(tags[k]):
            return False
    return True

def checksum(text):
    values=[r.split()[0].lower() for r in text.splitlines() if len(r.split())==2 and r.split()[1]==NAME]
    require(len(values)==1 and re.fullmatch(r"[0-9a-f]{32}",values[0]),"Missing exact Graz PBF checksum")
    return values[0]

def pad_bbox(bbox):
    """Conservative ~500 m acquisition margin, not a sewer boundary."""
    from pyproj import Transformer
    from shapely.geometry import box
    from shapely.ops import transform
    to_m=Transformer.from_crs("EPSG:4326","EPSG:32633",always_xy=True)
    back=Transformer.from_crs("EPSG:32633","EPSG:4326",always_xy=True)
    return transform(back.transform,transform(to_m.transform,box(*bbox)).buffer(500)).bounds

def download(work,bbox):
    from shapely.geometry import Polygon,box
    def small(name):
        with urllib.request.urlopen(BASE+name,timeout=45) as r:data=r.read(128*1024)
        require(0<len(data)<128*1024,"Provider manifest missing or unexpectedly large")
        return data.decode("utf-8")
    before=small("CHECKSUM.txt")
    expected=checksum(before)
    poly=small("Graz.poly")
    xy=[]
    for line in poly.splitlines():
        t=line.split()
        if len(t)==2:
            try:xy.append(tuple(map(float,t)))
            except ValueError:pass
    require(len(xy)>=4 and Polygon(xy).is_valid and Polygon(xy).covers(box(*pad_bbox(bbox))),"Provider extent does not cover requested padded scope")
    out=work/NAME;size=0;h=hashlib.sha256();m=hashlib.md5()
    with urllib.request.urlopen(BASE+NAME,timeout=90) as response,out.open("xb") as f:
        last_modified=response.headers.get("Last-Modified")
        while True:
            chunk=response.read(1024*1024)
            if not chunk:break
            size+=len(chunk);require(size<=MAX_BYTES,"Regional extract exceeds explicit size bound")
            f.write(chunk);h.update(chunk);m.update(chunk)
    require(size>0 and m.hexdigest()==expected and checksum(small("CHECKSUM.txt"))==expected,
            "Published PBF checksum mismatch or provider snapshot changed during acquisition")
    return out,{"provider":"BBBike regional OpenStreetMap extract","source_url":BASE+NAME,"license":"ODbL; OpenStreetMap contributors",
                "source_md5":expected,"source_sha256":h.hexdigest(),"source_bytes":size,"provider_last_modified":last_modified,
                "checksum_manifest_sha256":hashlib.sha256(before.encode()).hexdigest(),"region_boundary_sha256":hashlib.sha256(poly.encode()).hexdigest(),
                "acquired_utc":datetime.now(timezone.utc).isoformat(),"source_epoch":"current acquisition; not historical data"}

def write_xml(path,ways,nodes,node_tags):
    """Serialize raw selected OSM elements for public OSMnx XML input API."""
    require(bool(ways),"No selected raw ways")
    refs={i for row in ways for i in row[1]}
    require(refs<=nodes.keys(),"Raw OSM way node missing")
    root=ET.Element("osm",{"version":"0.6","generator":"WaterArena local PBF selector"})
    for i in sorted(refs):
        lon,lat=nodes[i]
        e=ET.SubElement(root,"node",{"id":str(i),"lon":str(lon),"lat":str(lat)})
        for k,v in sorted(node_tags.get(i,{}).items()):ET.SubElement(e,"tag",{"k":k,"v":v})
    for wid,ids,tags in sorted(ways,key=lambda x:x[0]):
        e=ET.SubElement(root,"way",{"id":str(wid)})
        for i in ids:ET.SubElement(e,"nd",{"ref":str(i)})
        for k,v in sorted(tags.items()):ET.SubElement(e,"tag",{"k":k,"v":v})
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)

def derive(pbf,bbox,work,cache):
    import osmium
    import osmnx as ox
    import networkx as nx
    from osmnx._overpass import _get_network_filter
    from shapely.geometry import LineString,box
    from swmmanywhere import geospatial_utilities as geo, parameters
    from swmmanywhere.utilities import save_graph
    require(md.version("osmnx")==OSMNX and md.version("osmium")==OSMIUM,"Unreviewed offline extraction dependency revision")
    types=list(parameters.get_full_parameters()["topology_derivation"].allowable_networks)
    require(types==["walk","drive"],"Unreviewed upstream network types")
    queries={k:_get_network_filter(k) for k in types}
    queries["river"]='["waterway"]'
    filters={k:checked_filter(v) for k,v in queries.items()}
    padded=pad_bbox(bbox);envelope=box(*padded)
    nodes={};ways={k:[] for k in filters};missing_outside=0;invalid_near=0
    class Select(osmium.SimpleHandler):
        def way(self,w):
            nonlocal missing_outside,invalid_near
            tags={x.k:x.v for x in w.tags}
            roles=[k for k,flt in filters.items() if matches(tags,flt)]
            if not roles:return
            valid=[];invalid=False
            for n in w.nodes:
                if n.location.valid():valid.append((int(n.ref),float(n.lon),float(n.lat)))
                else:invalid=True
            if len(valid)<2:
                if invalid:missing_outside+=1
                return
            xs=[x[1] for x in valid];ys=[x[2] for x in valid]
            if max(xs)<padded[0] or min(xs)>padded[2] or max(ys)<padded[1] or min(ys)>padded[3]:
                if invalid:missing_outside+=1
                return
            if not LineString(list(zip(xs,ys))).intersects(envelope):
                if invalid:missing_outside+=1
                return
            if invalid:
                invalid_near+=1;return
            ids=[x[0] for x in valid]
            for i,x,y in valid:
                require(i not in nodes or nodes[i]==(x,y),"Conflicting source OSM node coordinates")
                nodes[i]=(x,y)
            for k in roles:ways[k].append((int(w.id),ids,tags))
    with deny_python_network():
        Select().apply_file(str(pbf),locations=True,idx="flex_mem")
        require(invalid_near==0,"Incomplete way references intersect requested scope")
        # Preserve tags on exactly the selected node IDs in a second pass.
        node_tags={}
        class NodeTags(osmium.SimpleHandler):
            def node(self,n):
                if n.id in nodes and len(n.tags):node_tags[int(n.id)]={x.k:x.v for x in n.tags}
        NodeTags().apply_file(str(pbf))
        graphs={};stats={}
        ox.settings.useful_tags_way=list(dict.fromkeys([*ox.settings.useful_tags_way,"waterway","layer","access","foot","motor_vehicle","motorcar","service"]))
        for k,rows in ways.items():
            xml=work/(k+".osm");write_xml(xml,rows,nodes,node_tags)
            g=ox.graph_from_xml(xml,bidirectional=k=="walk",simplify=False,retain_all=True)
            g=ox.truncate.truncate_graph_bbox(g,tuple(padded),truncate_by_edge=True)
            if k!="river":g=ox.truncate.largest_component(g)
            g=ox.simplification.simplify_graph(g)
            g=ox.truncate.truncate_graph_bbox(g,tuple(bbox),truncate_by_edge=True)
            if k!="river":g=ox.truncate.largest_component(g)
            g.remove_nodes_from(list(nx.isolates(g)))
            require(g.number_of_nodes()>0 and g.number_of_edges()>0,"No connected graph for "+k)
            if k!="river":nx.set_edge_attributes(g,k,"network_type")
            stats[k]={"selected_raw_ways":len(rows),"raw_xml_sha256":file_sha(xml),"nodes":g.number_of_nodes(),"directed_edges":g.number_of_edges(),
                      "weak_components":nx.number_weakly_connected_components(g),"filter":queries[k]}
            graphs[k]=g
        street=nx.compose_all([graphs[k] for k in types])
        river=graphs["river"]
        roles={"street":street,"river":river};result={}
        for k,g in roles.items():
            g=geo.reproject_graph(g,"EPSG:4326","EPSG:32633")
            dest=cache/ROLE_NAMES[k]
            require(not dest.exists(),"Refuse graph overwrite")
            save_graph(g,dest)
            result[k]={"sha256":file_sha(dest),"bytes":dest.stat().st_size,"nodes":g.number_of_nodes(),"directed_edges":g.number_of_edges()}
    return result,{"selected_unique_nodes":len(nodes),"padded_bbox_wgs84":list(padded),"network_stats":stats,
                   "source_incomplete_nonintersecting_ways":missing_outside,"source_incomplete_intersecting_ways":invalid_near,
                   "scope":"local complete-way extraction and upstream OSMnx graph construction; not byte-identical to Overpass buffer/query results"}

def acquire_both(scope,cache,work):
    work.mkdir(parents=True,exist_ok=False)
    pbf,source=download(work,scope["bbox_wgs84"])
    write(work/"source_receipt.json",source)
    result,processing=derive(pbf,scope["bbox_wgs84"],work,cache)
    require(file_sha(pbf)==source["source_sha256"],"Source PBF changed")
    receipts={k:{"status":"acquired","role":k,"provider":source["provider"],**v,"source":source,
                 "processing":processing,"source_epoch":"acquired_now_not_historical"} for k,v in result.items()}
    write(work/"receipt.json",receipts)
    return receipts
