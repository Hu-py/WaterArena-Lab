import unittest
import tempfile
from pathlib import Path
from waterlab.hydrology_diagnostics import diagnostic_variant,runoff_ledger,audit
from waterlab.world_validity import parse_sections
from waterlab.graz_intake import time_summary

BASE="""[OPTIONS]
FLOW_UNITS CMS
INFILTRATION HORTON
FLOW_ROUTING DYNWAVE
[RAINGAGES]
R INTENSITY 00:05 1 TIMESERIES T
[TIMESERIES]
T 01/01/2020 00:00 0
[SUBCATCHMENTS]
A R J 1 40 50 1 0 empty
[SUBAREAS]
A 0 0 0 0 0 OUTLET
[INFILTRATION]
A 0 0 0 0 0
[SNOWPACKS]
empty PLOWABLE 0.001 0.001 32 0.10 0 0 0
empty IMPERVIOUS 0.001 0.001 32 0.10 0 0 0
empty PERVIOUS 0.001 0.001 32 0.10 0 0 0
empty REMOVAL 1 0 0 0 0 0
[JUNCTIONS]
J 12 3
[OUTFALLS]
O 10 FREE NO
[CONDUITS]
P J O 100 0.013 0 0
[XSECTIONS]
P CIRCULAR 0.5 0 0 0 1
[COORDINATES]
J 0 0
O 100 0
"""
class W8HydrologyTests(unittest.TestCase):
    def test_single_factor(self):
        a,c=diagnostic_variant(BASE,"roughness")
        s,t=parse_sections(BASE),parse_sections(a)
        self.assertEqual(c,{"roughness_rows":1})
        self.assertEqual({k for k in s if s[k]!=t[k]},{"SUBAREAS"})
        self.assertEqual(t["SUBAREAS"][0][3:],s["SUBAREAS"][0][3:])
    def test_snow_placeholder_only(self):
        a,c=diagnostic_variant(BASE,"combined");self.assertEqual(c["snow_assignments_detached"],1)
        self.assertEqual(parse_sections(a)["SUBCATCHMENTS"][0],parse_sections(BASE)["SUBCATCHMENTS"][0][:8])
        with self.assertRaises(ValueError):diagnostic_variant(BASE.replace("32 0.10 0 0 0","32 0.10 1 0 0"),"no_placeholder_snow")
    def test_unsupported_physics(self):
        with self.assertRaises(ValueError):diagnostic_variant(BASE+"\n[DWF]\nJ FLOW 1\n","combined")
    def test_audit_zero_defaults_and_geometry(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.inp";p.write_text(BASE)
            a=audit(p);self.assertEqual(a["review_flags"]["zero_horton_rates_pervious"],1)
            self.assertEqual(a["review_flags"]["zero_pervious_n"],1)
            p.write_text(BASE.replace("A R J 1 40 50 1","A R J 1 40 0 1"))
            self.assertEqual(audit(p)["hard_failures"]["nonpositive_width"],1)
    def test_ledger_nonfinite_not_zero(self):
        r=runoff_ledger("Runoff Quantity Continuity  hectare-m mm\n********\nTotal Precipitation ... 1.000 5.000\nInfiltration Loss ..... nan nan\nContinuity Error (%) ... nan\n********\nFlow Routing Continuity")
        self.assertEqual(r["nonfinite_terms"],["Infiltration Loss","Continuity Error (%)"])
        self.assertIsNone(r["terms"]["Infiltration Loss"][0]["value"])
    def test_swmm_apostrophe_and_windows_path(self):
        s=parse_sections("[TITLE]\nA city's \"free-form title\n[RAINGAGES]\nR INTENSITY 0:05 1 FILE \"C:\\data\\rain file.dat\" ST MM\n[JUNCTIONS]\nCity's 10 2\n")
        self.assertEqual(s["JUNCTIONS"][0][0],"City's")
        self.assertEqual(s["RAINGAGES"][0][5],r"C:\data\rain file.dat")
        self.assertEqual(s["TITLE"][0][0],"A city's \"free-form title")
    def test_timestamp_contract_not_assumed(self):
        r=time_summary(b"time,flow\n2011-01-01T00:00:00+01:00,1\n2011-01-01T00:03:00,2\n")
        self.assertEqual(r["offset_aware_count"],1)
if __name__=="__main__":unittest.main()
