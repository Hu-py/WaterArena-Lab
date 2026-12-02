import json
from pathlib import Path
import tempfile
import unittest
from waterlab.reference_subworld import extract,extraction_plan
from waterlab.world_validity import model,parse_sections
from waterlab.offline_spatial import blob_sha,deny_python_network
import socket

FIXTURE="""[OPTIONS]
FLOW_UNITS CMS
FLOW_ROUTING DYNWAVE
LINK_OFFSETS DEPTH
[RAINGAGES]
R INTENSITY 00:05 1 TIMESERIES T
[TIMESERIES]
T 01/01/2020 00:00 0
T 01/01/2020 00:05 10
[SUBCATCHMENTS]
A R J1 1 40 50 1 0
B R J2 2 60 80 1 0
[SUBAREAS]
A 0.01 0.1 0.05 0.05 25 OUTLET
B 0.01 0.1 0.05 0.05 25 OUTLET
[INFILTRATION]
A 3 0.5 4 7 0
B 3 0.5 4 7 0
[JUNCTIONS]
J1 12 3
J2 15 3
[OUTFALLS]
O1 10 FREE NO
O2 13 FREE NO
[CONDUITS]
P1 J1 O1 100 0.013 0 0
P2 J2 O2 100 0.013 0 0
[XSECTIONS]
P1 CIRCULAR 0.5 0 0 0 1
P2 CIRCULAR 0.8 0 0 0 1
[COORDINATES]
J1 0 0
O1 100 0
J2 0 200
O2 100 200
[REPORT]
NODES ALL
LINKS ALL
SUBCATCHMENTS ALL
"""

class ReferenceExtractionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.src=self.root/"source.inp"
        self.src.write_text(FIXTURE)
    def test_exact_component_no_boundary_invention(self):
        p,r,ids=extract(self.src,self.root/"out","O1","projected_m")
        self.assertEqual(ids,{"nodes":{"J1","O1"},"links":{"P1"},"catchments":{"A"}})
        self.assertEqual(r["crossing_hydraulic_links"],0)
        self.assertEqual(r["candidate_profile"]["structural_status"],"passed")
        self.assertEqual(r["retained_nodes"],2)
        source,child=parse_sections(FIXTURE),parse_sections(p.read_text())
        for k in ("RAINGAGES","TIMESERIES","OPTIONS","REPORT"):
            self.assertEqual(child[k],source[k])
        self.assertEqual(child["SUBAREAS"],[source["SUBAREAS"][0]])
        self.assertEqual(child["XSECTIONS"],[source["XSECTIONS"][0]])
        self.assertFalse(r["scientific_acceptance"])
        self.assertEqual(self.src.read_text(),FIXTURE)
    def test_crossing_link_requires_whole_component(self):
        self.src.write_text(FIXTURE.replace("P2 J2 O2","P2 J2 J1").replace("O2 13 FREE NO","O2 13 FREE NO"))
        # add connection to the second outfall; retaining only the upstream
        # directed tree would cut the hydraulic link. Weak closure keeps it all.
        s=self.src.read_text().replace("[XSECTIONS]","P3 J2 O2 100 0.013 0 0\n[XSECTIONS]").replace("[COORDINATES]","P3 CIRCULAR 0.8 0 0 0 1\n[COORDINATES]")
        self.src.write_text(s)
        with self.assertRaisesRegex(ValueError,"No genuine smaller"):extraction_plan(self.src,"O1")
    def test_reject_unreviewed_controls(self):
        self.src.write_text(FIXTURE+"\n[CONTROLS]\nRULE R1\nIF NODE J1 DEPTH > 1\nTHEN PUMP P1 STATUS = ON\n")
        with self.assertRaisesRegex(ValueError,"Unreviewed active sections"):extraction_plan(self.src,"O1")
    def test_reject_external_timeseries(self):
        self.src.write_text(FIXTURE.replace("T 01/01/2020 00:00 0","T FILE rain.dat"))
        with self.assertRaisesRegex(ValueError,"External time series"):extraction_plan(self.src,"O1")
    def test_reject_routed_outfall(self):
        self.src.write_text(FIXTURE.replace("O1 10 FREE NO","O1 10 FREE NO B"))
        with self.assertRaisesRegex(ValueError,"Nontrivial outfall"):extraction_plan(self.src,"O1")
    def test_blob_sha_and_network_guard(self):
        self.assertEqual(blob_sha(b"hello\n"),"ce013625030ba8dba906f756967f9e9ca394464a")
        original=socket.socket.connect
        with deny_python_network():
            with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
                with self.assertRaisesRegex(RuntimeError,"Python network"):sock.connect(("127.0.0.1",1))
        self.assertIs(socket.socket.connect,original)

if __name__=="__main__":unittest.main()
