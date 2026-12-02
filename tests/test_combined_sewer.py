import copy
import unittest
from waterlab.combined_sewer import fixture,build_combined_graph,compile_inp,event_fixture,validate_combined_graph,score_cso

class CombinedSewerTests(unittest.TestCase):
    def setUp(self):
        self.graph=build_combined_graph(fixture(),{"J1_1":.01,"J2_1":.02,"J3_1":.03},.3)
    def test_inventory_and_dry_weather_section(self):
        result=compile_inp(self.graph,event_fixture(self.graph))
        self.assertIn("[DWF]",result["inp_text"])
        self.assertIn("J2_1 FLOW 0.020000000",result["inp_text"])
        self.assertEqual(sum(v=="receiving_water_cso" for v in self.graph["boundary_roles"].values()),3)
        self.assertEqual(sum(v=="treatment_transfer" for v in self.graph["boundary_roles"].values()),2)
        self.assertEqual(len(self.graph["action_schema"]),3)
    def test_bad_boundary_role_rejected(self):
        bad=copy.deepcopy(self.graph);bad["boundary_roles"].pop("OFCSO1")
        with self.assertRaises(ValueError):validate_combined_graph(bad)
    def test_missing_dry_flow_rejected(self):
        with self.assertRaises(ValueError):build_combined_graph(fixture(),{"J1_1":.01},.3)
    def test_metric_separates_discharge(self):
        flows={e["id"]:(2 if self.graph["boundary_roles"].get(e["to"])=="receiving_water_cso" else
                       1 if self.graph["boundary_roles"].get(e["to"])=="treatment_transfer" else 99)
               for e in self.graph["links"]}
        rows=[{"elapsed_seconds":30*(i+1),"link_flows_m3s":flows} for i in range(239)]
        score=score_cso({"trace":rows},self.graph)
        self.assertEqual(score["sampled_cso_volume_m3"],3*2*30*239)
        self.assertEqual(score["sampled_treatment_transfer_m3"],2*30*239)

if __name__=="__main__":unittest.main()
