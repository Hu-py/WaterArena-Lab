import copy
import random
import unittest
from waterlab.heterogeneous_drainage import build_graph, generate, validate_graph, graph_traits
from waterlab.heterogeneous_drainage_native import CASES, profile, specification

class HeterogeneousDrainageTests(unittest.TestCase):
    def test_profiles_and_graph_traits(self):
        g=build_graph(CASES["heterogeneous"])
        self.assertTrue(graph_traits(g)["heterogeneous_profiles"])
        self.assertEqual(graph_traits(g)["interdistrict_links"],2)
        self.assertEqual(graph_traits(g)["alternate_paths"],1)
        self.assertGreater(graph_traits(g)["undirected_cycle_rank"],0)
        self.assertFalse(graph_traits(g)["directed_cycle"])
        self.assertTrue(graph_traits(build_graph(CASES["lift_cycle"]))["directed_cycle"])
    def test_seed_changes_edges(self):
        p=copy.deepcopy(CASES["larger_graph"])
        a=build_graph(p)
        p["seed"]+=1
        b=build_graph(p)
        def edges(g):
            return {(e["from"],e["to"]) for e in g["links"] if e["id"].startswith(("X","B"))}
        self.assertNotEqual(edges(a),edges(b))
        self.assertEqual(build_graph(p),b)
    def test_randomized_bounded_graph_matrix(self):
        rng=random.Random(451)
        for i in range(96):
            d=rng.randint(2,6)
            o=rng.randint(2,d)
            profiles=[profile(rng.randint(1,4),rng.randint(0,3),1+j%o,weir=bool(j%2)) for j in range(d)]
            max_pairs=d*(d-1)//2
            p=specification(profiles,o,rng.randint(0,max_pairs),rng.randint(0,max_pairs),seed=i)
            result=generate(p,"staggered")
            self.assertEqual(result["manifest"]["component_counts"]["outfall"],o)
            self.assertEqual(result["manifest"]["component_counts"]["subcatchment"],sum(x["catchments"] for x in profiles))
            self.assertEqual(result["manifest"]["component_counts"].get("storage",0),sum(x["storage"] for x in profiles))
    def test_bad_profiles_and_cycles_rejected(self):
        p=copy.deepcopy(CASES["heterogeneous"])
        p["districts"][0]["pump"]=True
        with self.assertRaises(ValueError):
            build_graph(p)
        p=copy.deepcopy(CASES["heterogeneous"])
        p["gravity_crosslinks"]=100
        with self.assertRaises(ValueError):
            build_graph(p)
        g=build_graph(CASES["lift_cycle"])
        pump=next(x for x in g["links"] if x["id"]=="R1")
        pump["curve"]=[[0,.1],[.1,0]]
        with self.assertRaises(ValueError):
            validate_graph(g)
    def test_native_input_event_and_inventory(self):
        a=generate(CASES["equipment"],"double")
        b=generate(CASES["equipment"],"single")
        self.assertEqual(a["manifest"]["component_counts"]["pump"],2)
        self.assertEqual(a["manifest"]["component_counts"]["weir"],2)
        self.assertEqual(a["manifest"]["graph_sha256"],b["manifest"]["graph_sha256"])
        self.assertNotEqual(a["manifest"]["inp_sha256"],b["manifest"]["inp_sha256"])

if __name__=="__main__":
    unittest.main()
