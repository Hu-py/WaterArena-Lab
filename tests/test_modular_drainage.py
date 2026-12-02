import copy
import itertools
import unittest
from waterlab.modular_drainage import build_graph,generate,validate_graph,compile_inp,GENERATOR_ID,VERSION
from waterlab.modular_drainage_native import validate_action

def params(d=3,b=2,s=2,o=2,mode="split_rejoin",equipment="orifices"):
    return {"generator_id":GENERATOR_ID,"generator_version":VERSION,"seed":42,
            "district_count":d,"branches_per_district":b,"storage_per_district":s,
            "outfall_count":o,"topology_mode":mode,"equipment":equipment}

class ModularDrainageTests(unittest.TestCase):
    def test_matrix(self):
        count=0
        for d,b,s,mode in itertools.product(range(2,5),range(1,5),range(3),
                                            ("parallel","cross_connected","split_rejoin")):
            for o in range(2,d+1):
                result=generate(params(d,b,s,o,mode),"staggered")
                manifest=result["manifest"]
                self.assertEqual(manifest["component_counts"].get("storage",0),d*s)
                self.assertEqual(manifest["component_counts"]["outfall"],o)
                self.assertEqual(len(manifest["actuator_ids"]),d)
                self.assertEqual(manifest["component_counts"]["subcatchment"],d*b)
                count+=1
        self.assertEqual(count,216)
    def test_reproducible_and_event_binding(self):
        a=generate(params(),"single")
        b=generate(params(),"single")
        c=generate(params(),"double")
        self.assertEqual(a,b)
        self.assertEqual(a["manifest"]["graph_sha256"],c["manifest"]["graph_sha256"])
        self.assertNotEqual(a["manifest"]["inp_sha256"],c["manifest"]["inp_sha256"])
    def test_structure_variants_not_only_parameters(self):
        a=build_graph(params(mode="parallel"))
        b=build_graph(params(mode="cross_connected"))
        c=build_graph(params(mode="split_rejoin"))
        self.assertLess(len(a["links"]),len(b["links"]))
        self.assertLess(len(b["links"]),len(c["links"]))
    def test_mixed_equipment(self):
        result=generate(params(equipment="mixed_pump_weir"))
        self.assertEqual(result["manifest"]["component_counts"]["pump"],1)
        self.assertEqual(result["manifest"]["component_counts"]["weir"],1)
        schema=result["graph"]["action_schema"]
        valid={k:1.0 for k in schema}
        validate_action(valid,schema)
        with self.assertRaises(ValueError):
            validate_action({**valid,"P1":0.5},schema)
        with self.assertRaises(ValueError):
            validate_action({"V1":1.0},schema)
    def test_unsafe_graph_rejected(self):
        graph=build_graph(params())
        changed=copy.deepcopy(graph)
        changed["links"][0]["to"]="missing"
        with self.assertRaises(ValueError):
            validate_graph(changed)
        changed=copy.deepcopy(graph)
        changed["links"][1]["to"]="OF1"
        with self.assertRaises(ValueError):
            validate_graph(changed)
        changed=copy.deepcopy(graph)
        changed["action_schema"].pop("V1")
        with self.assertRaises(ValueError):
            validate_graph(changed)
    def test_missing_or_bad_event_rejected(self):
        world=generate(params())
        e=copy.deepcopy(world["event"])
        e["rainfall"].pop("RG1")
        with self.assertRaises(ValueError):
            compile_inp(world["graph"],e)
        e=copy.deepcopy(world["event"])
        e["rainfall"]["RG1"][0]=float("nan")
        with self.assertRaises(ValueError):
            compile_inp(world["graph"],e)

if __name__=="__main__":
    unittest.main()
