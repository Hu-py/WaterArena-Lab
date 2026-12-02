import copy
import json
from pathlib import Path
import tempfile
import unittest
from shapely.geometry import box, LineString, mapping
from waterlab.service_constrained_network import design, run, sha

CRS = "EPSG:32633"
def fixture():
    def node(k,x,y,z):
        return {"id":k,"xy":[x,y],"surface_m":z+3,"invert_m":z}
    nodes = [node("A",20,20,12),node("B",20,80,12),node("M",60,50,11),node("R",100,50,10)]
    xy = {n["id"]: n["xy"] for n in nodes}
    def edge(k,u,v,permitted=True):
        return {"id":k,"u":u,"v":v,"geometry":mapping(LineString([xy[u],xy[v]])),"permitted":permitted}
    def catch(k,n,p):
        return {"id":k,"receiver_id":n,"geometry":mapping(p),"impervious_fraction":.5,"runoff_coefficient":.6,"peak_dwf_m3s":.002,"max_receiver_distance_m":0}
    return {"service_area":{"crs":CRS,"geometry":mapping(box(0,0,110,100))},
            "terrain_and_inverts":{"crs":CRS,"nodes":nodes},
            "corridors":{"crs":CRS,"edges":[edge("AM","A","M"),edge("BM","B","M"),edge("MR","M","R"),edge("AR","A","R",False),edge("AB","A","B")]},
            "catchments_and_loads":{"crs":CRS,"catchments":[catch("C1","A",box(0,0,50,50)),catch("C2","B",box(0,50,50,100))]},
            "terminal_and_design":{"crs":CRS,"terminal_id":"R","min_gravity_slope":.001,"min_endpoint_cover_m":.5,"max_endpoint_excavation_m":5,"screen_rain_mm_h":60,"capacity_factor":1.2,"diameters_m":[.2,.3,.4,.6],"manning_n":.013,"connected_area_fraction_range":[.4,.6]}}

class ServiceTests(unittest.TestCase):
    def test_convergent_tree(self):
        p=design(fixture())
        self.assertEqual({x["id"] for x in p["pipes"]},{"AM","BM","MR"})
        self.assertEqual(p["weak_components"],1)
        self.assertAlmostEqual(p["terminal_screen_flow_m3s"],.054)
        q={x["id"]:x for x in p["pipes"]}
        self.assertAlmostEqual(q["MR"]["screen_flow_m3s"],q["AM"]["screen_flow_m3s"]+q["BM"]["screen_flow_m3s"])
        self.assertEqual(p["rejected_corridors"]["AB"],"insufficient_gravity_slope")
        self.assertFalse(p["scientific_acceptance"])
    def test_no_gap_stitch(self):
        f=fixture();f["corridors"]["edges"]=f["corridors"]["edges"][:2]
        with self.assertRaisesRegex(ValueError,"Unreachable"):design(f)
    def test_no_implicit_clip(self):
        f=fixture();f["catchments_and_loads"]["catchments"][0]["geometry"]=mapping(box(-1,0,50,50))
        with self.assertRaisesRegex(ValueError,"crosses"):design(f)
    def test_no_overlap(self):
        f=fixture();f["catchments_and_loads"]["catchments"][0]["geometry"]=mapping(box(0,0,50,60))
        with self.assertRaisesRegex(ValueError,"Overlapping"):design(f)
    def test_capacity_failure(self):
        f=fixture();f["terminal_and_design"]["diameters_m"]=[.01]
        with self.assertRaisesRegex(ValueError,"No feasible"):design(f)
    def test_coverage_failure(self):
        f=fixture();f["terminal_and_design"]["connected_area_fraction_range"]=[.8,1]
        with self.assertRaisesRegex(ValueError,"coverage"):design(f)
    def test_pin_and_determinism(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);refs={}
            for k,v in fixture().items():
                f=p/(k+".json");f.write_text(json.dumps(v));refs[k]={"file":f.name,"sha256":sha(f),"origin":"synthetic_assumption","description":"test fixture"}
            m=p/"manifest.json";m.write_text(json.dumps({"scope":"synthetic_engineering_fixture","sources":refs}))
            a=run(m,p/"a.json");b=run(m,p/"b.json");self.assertEqual(a,b)
            (p/"service_area.json").write_text("{}")
            with self.assertRaisesRegex(ValueError,"changed source"):run(m,p/"c.json")
    def test_crs_mismatch(self):
        f=fixture();f["corridors"]["crs"]="EPSG:4326"
        with self.assertRaisesRegex(ValueError,"CRS mismatch"):design(f)

if __name__=="__main__":unittest.main()
