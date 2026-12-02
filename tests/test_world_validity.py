import tempfile
from pathlib import Path
import unittest
from waterlab.world_validity import model,profile,compare,upstream_plan,ks,parse_sections

BASE="""[OPTIONS]
FLOW_UNITS CMS
FLOW_ROUTING DYNWAVE
LINK_OFFSETS DEPTH
[RAINGAGES]
R INTENSITY 0:05 1 TIMESERIES TS
[SUBCATCHMENTS]
A R J1 1 40 50 1 0
B R J2 2 60 80 1 0
[JUNCTIONS]
J1 12 3
J2 11 3
[OUTFALLS]
O 10 FREE NO
[CONDUITS]
P1 J1 J2 100 0.013 0 0
P2 J2 O 100 0.013 0 0
[XSECTIONS]
P1 CIRCULAR 0.5 0 0 0 1
P2 CIRCULAR 0.8 0 0 0 1
[COORDINATES]
J1 0 0
J2 100 0
O 200 0
"""

class WorldValidityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def load(self,text,name="a.inp"):
        p=self.root/name;p.write_text(text);return model(p)
    def test_screen_valid_tree_not_admitted(self):
        m=self.load(BASE);r,_=profile(m,"projected_m",50)
        self.assertEqual(r["structural_status"],"passed")
        self.assertEqual(r["fraction_outlet_reachable"],1)
        self.assertEqual(r["weak_components"],1)
        self.assertEqual(r["design_screen"]["status"],"screened")
        self.assertEqual(r["distributions"]["pipe_invert_slope"]["median"],.01)
        self.assertEqual(r["distributions"]["pipe_length_to_chord"]["median"],1)
        self.assertFalse(r["scientific_acceptance"])
        self.assertIn("blocked",r["world_admission"])
    def test_impossible_metric_length_rejected_but_schematic_unknown(self):
        m=self.load(BASE.replace("P1 J1 J2 100","P1 J1 J2 30"))
        r,_=profile(m,"projected_m")
        self.assertIn("PIPE_SHORTER_THAN_CHORD",{x["code"] for x in r["hard_failures"]})
        r,_=profile(m,"schematic")
        self.assertIn("SPATIAL_COORDINATE_SEMANTICS_NOT_VERIFIED",{x["code"] for x in r["review_flags"]})
        self.assertIn("blocked",r["world_admission"])
    def test_invalid_reachability_and_catchment(self):
        m=self.load(BASE.replace("P2 J2 O","P2 J2 J1").replace("B R J2","B WRONG MISSING"))
        r,_=profile(m)
        self.assertEqual(r["structural_status"],"rejected")
        self.assertIn("NO_UNDIRECTED_OUTLET_PATH",{x["code"] for x in r["hard_failures"]})
        self.assertIn("NO_DIRECTED_OUTLET_PATH_REVIEW_DYNAMIC_WAVE",{x["code"] for x in r["review_flags"]})
        self.assertIn("UNRESOLVED_CATCHMENT_OUTLET",{x["code"] for x in r["hard_failures"]})
    def test_dynamic_wave_reverse_orientation_is_not_disconnection(self):
        m=self.load(BASE.replace("P1 J1 J2","P1 J2 J1"))
        r,_=profile(m,"projected_m")
        self.assertEqual(r["structural_status"],"passed")
        self.assertEqual(r["fraction_weakly_outlet_reachable"],1)
        self.assertLess(r["fraction_outlet_reachable"],1)
        self.assertIn("NO_DIRECTED_OUTLET_PATH_REVIEW_DYNAMIC_WAVE",{x["code"] for x in r["review_flags"]})
    def test_stress_forcing_does_not_strip_active_snowpack(self):
        from waterlab.world_native_stress import forcing_variant
        base=BASE+"\n[SNOWPACKS]\nSP PLOWABLE 1 2 3\n"
        self.assertIn("[SNOWPACKS]",forcing_variant(base,35))
        with self.assertRaises(ValueError):
            forcing_variant(base.replace("A R J1 1 40 50 1 0","A R J1 1 40 50 1 0 SP"),35)
    def test_reference_comparison_not_acceptance(self):
        a=self.load(BASE);b=self.load(BASE.replace("P2 CIRCULAR 0.8","P2 CIRCULAR 0.5"),"b.inp")
        r=compare(a,b,"projected_m","projected_m")
        self.assertEqual(r["ks_distance"]["pipe_diameter_m"],.5)
        self.assertEqual(r["ks_distance"]["pipe_length_m"],0)
        self.assertFalse(r["scientific_acceptance"])
        self.assertIsNone(ks([], [1]))
    def test_cut_detects_cross_boundary(self):
        m=self.load(BASE)
        self.assertEqual(upstream_plan(m,"O")["selection_status"],"topologically_closed_candidate")
        m["nodes"]["O2"]={"kind":"outfalls","invert_m":9}
        m["links"]["X"]={"kind":"conduits","from":"J2","to":"O2"}
        self.assertEqual(upstream_plan(m,"O")["selection_status"],"blocked")
    def test_adverse_slope_flag_not_universal_hard_rejection(self):
        m=self.load(BASE.replace("J1 12 3","J1 10 3"))
        r,_=profile(m,"projected_m")
        self.assertEqual(r["structural_status"],"passed")
        self.assertIn("NONPOSITIVE_INVERT_SLOPE",{x["code"] for x in r["review_flags"]})
    def test_si_us_conversion_and_quoted_comment(self):
        m=self.load(BASE.replace("CMS","CFS"))
        self.assertAlmostEqual(m["links"]["P1"]["length_m"],30.48)
        self.assertAlmostEqual(m["catchments"]["A"]["area_ha"],.40468564224)
        self.assertEqual(parse_sections('[FILES]\nUSE RAINFALL "a;b.dat" ; comment')["FILES"][0][-1],"a;b.dat")
    def test_native_old_generator_screen(self):
        from waterlab.heterogeneous_drainage_native import CASES
        from waterlab.heterogeneous_drainage import build_graph,compile_inp,synthetic_event
        g=build_graph(CASES["heterogeneous"])
        p=self.root/"old.inp";p.write_text(compile_inp(g,synthetic_event(g))["inp_text"])
        m=model(p)
        r,_=profile(m,"projected_m")
        self.assertIn("PIPE_SHORTER_THAN_CHORD",{x["code"] for x in r["hard_failures"]})
        self.assertIn("blocked",profile(m,"schematic")[0]["world_admission"])

if __name__=="__main__":
    unittest.main()
