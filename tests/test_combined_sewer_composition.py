"""Negative controls and executable synthetic mechanism fixture."""
import copy
from pathlib import Path
import tempfile
import unittest
from waterlab.world_validity import file_sha,parse_sections
from waterlab.combined_sewer_composition import compile_candidate

BASE="""[TITLE]
synthetic gravity fixture, not Graz
[OPTIONS]
FLOW_UNITS CMS
INFILTRATION HORTON
FLOW_ROUTING DYNWAVE
START_DATE 01/01/2020
START_TIME 00:00:00
REPORT_START_DATE 01/01/2020
REPORT_START_TIME 00:00:00
END_DATE 01/01/2020
END_TIME 02:00:00
REPORT_STEP 00:01:00
WET_STEP 00:00:30
DRY_STEP 00:01:00
ROUTING_STEP 00:00:05
ALLOW_PONDING NO
[EVAPORATION]
CONSTANT 0
[RAINGAGES]
RG INTENSITY 00:05 1 TIMESERIES RAIN
[TIMESERIES]
"""+"\n".join(f"RAIN 01/01/2020 {i//12:02d}:{i%12*5:02d} {0 if i<6 or i>=18 else 70}" for i in range(25))+"""
[SUBCATCHMENTS]
S1 RG J1 1 85 100 1 0
[SUBAREAS]
S1 0.015 0.2 1 2 25 OUTLET 100
[INFILTRATION]
S1 10 2 4 7 0
[JUNCTIONS]
J1 10 3 0 0 0
[OUTFALLS]
O1 8 FREE NO
[CONDUITS]
L1 J1 O1 100 0.013 0 0 0
[XSECTIONS]
L1 CIRCULAR 0.8 0 0 0 1
[COORDINATES]
J1 0 0
O1 100 0
[REPORT]
INPUT YES
NODES ALL
LINKS ALL
SUBCATCHMENTS ALL
"""
def fixture(folder):
    folder=Path(folder);base=folder/"base.inp";base.write_text(BASE)
    def junction(x,y,z):return {"x_m":x,"y_m":y,"invert_m":z,"max_depth_m":2}
    def pipe():return {"length_m":6,"diameter_m":.8,"roughness":.013}
    plan={"scope":"synthetic_engineering_fixture","source_inp_sha256":file_sha(base),
          "sources":{k:{"origin":"synthetic_assumption","description":"illustrative fixture; not site evidence"} for k in
                     ("wastewater_load","facility_design","receiving_boundary","treatment_boundary")},
          "dry_weather":[{"node":"J1","mean_m3s":.002,"hourly_factors":[1]*24}],
          "facilities":[{"receiving_outfall":"O1","terminal_conduit":"L1",
                         "chamber":{**junction(90,0,8.5),"area_m2":25},
                         "receiving_collector":junction(95,0,8.2),"treatment_collector":junction(90,5,8.2),
                         "treatment_outfall":{"x_m":90,"y_m":10,"invert_m":8,"mode":"FREE"},
                         "receiving_pipe":pipe(),"treatment_pipe":pipe(),
                         "weir":{"crest_m":.3,"height_m":.5,"width_m":1,"coefficient":1.7},
                         "throttle":{"crest_m":0,"diameter_m":.10,"coefficient":.65}}]}
    return base,plan
class CompositionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.folder=Path(self.tmp.name);self.base,self.plan=fixture(self.folder)
        self.out=self.folder/"combined.inp"
    def tearDown(self):self.tmp.cleanup()
    def compile(self):return compile_candidate(self.base,self.plan,self.out)
    def test_explicit_native_dual_boundary(self):
        r=self.compile();s=parse_sections(self.out.read_text())
        self.assertEqual(r["status"],"compiled_development_candidate")
        self.assertEqual(r["candidate_structure"]["structural_status"],"passed")
        self.assertFalse(r["scientific_acceptance"])
        self.assertEqual(len(s["DWF"]),1);self.assertEqual(len(s["PATTERNS"]),4)
        self.assertEqual(len(s["WEIRS"]),1);self.assertEqual(len(s["ORIFICES"]),1)
        self.assertEqual(len(s["OUTFALLS"]),2)
        self.assertEqual(s["SUBCATCHMENTS"],parse_sections(BASE)["SUBCATCHMENTS"])
        self.assertEqual(s["TIMESERIES"],parse_sections(BASE)["TIMESERIES"])
    def test_missing_wastewater(self):
        self.plan["dry_weather"]=[]
        with self.assertRaises(ValueError):self.compile()
    def test_missing_boundary(self):
        self.plan["facilities"]=[]
        with self.assertRaises(ValueError):self.compile()
    def test_wrong_terminal(self):
        self.plan["facilities"][0]["terminal_conduit"]="unknown"
        with self.assertRaises(ValueError):self.compile()
    def test_bad_pipe_length(self):
        self.plan["facilities"][0]["treatment_pipe"]["length_m"]=1
        with self.assertRaises(ValueError):self.compile()
    def test_incorrect_pattern(self):
        self.plan["dry_weather"][0]["hourly_factors"]=[.5]*24
        with self.assertRaises(ValueError):self.compile()
    def test_no_fake_evidence(self):
        self.plan["scope"]="independent_design_candidate"
        with self.assertRaises(ValueError):self.compile()
    def test_exact_base_pin(self):
        self.plan["source_inp_sha256"]="0"*64
        with self.assertRaises(ValueError):self.compile()
    def test_failed_retarget_does_not_leave_candidate(self):
        self.plan["facilities"][0]["chamber"]["x_m"]=200
        with self.assertRaises(ValueError):self.compile()
        self.assertFalse(self.out.exists())
if __name__=="__main__":unittest.main()
