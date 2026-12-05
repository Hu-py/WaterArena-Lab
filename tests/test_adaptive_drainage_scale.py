"""Offline structural/compile tests; deliberately not hydraulic acceptance."""
import unittest
from waterlab import adaptive_drainage as gen


def budget():
    return dict(max_nodes=1000,max_links=1500,max_districts=60,max_catchments=500,
                max_storages=120,max_actuators=60,max_gauges=10,max_outfalls=20,
                max_catchments_per_district=40,max_storage_per_district=8,
                max_crosslinks=100,max_alternate_paths=100)


def spec(n=20,catchments=8):
    return dict(generator_id=gen.GENERATOR_ID,generator_version=gen.VERSION,seed=42,
        districts=[dict(catchments=catchments,storage=1+i%2,outfall=1+i%4,gauge=1+i%2,
                        gate=i%3==0,pump=i%5==0,weir=i%7==0) for i in range(n)],
        outfall_count=4,gauge_count=2,gravity_crosslinks=19,alternate_paths=7,lift_returns=2)


class AdaptiveScaleTests(unittest.TestCase):
    def test_beyond_legacy_limits(self):
        b=budget()
        p=spec()
        graph=gen.build_graph(p,b)
        self.assertEqual(len(graph["catchments"]),160)
        self.assertGreater(len(graph["nodes"]),80)
        self.assertGreater(len(graph["links"]),120)
        self.assertEqual(len(graph["gauges"]),2)
        self.assertTrue(gen.graph_traits(graph)["directed_cycle"])
        event={"origin":"synthetic_engineering_fixture","unit":"mm/h","interval_seconds":300,
               "duration_seconds":7200,"rainfall":{"RG1":[10]*24,"RG2":[20]*24}}
        compiled=gen.compile_inp(graph,event,b)
        self.assertEqual(compiled["manifest"]["generator"]["version"],"0.5.1")
        self.assertEqual(compiled["event"],event)
        self.assertEqual(compiled["manifest"]["construction_budget"],b)

    def test_explicit_budget_rejects_before_build(self):
        b=budget()
        b["max_catchments"]=24
        with self.assertRaises(ValueError):
            gen.build_graph(spec(),b)

    def test_single_outlet_tree_and_mesh(self):
        p=spec(n=4,catchments=2)
        p.update(outfall_count=1,gravity_crosslinks=0,alternate_paths=0,lift_returns=0)
        for row in p["districts"]:
            row.update(outfall=1,pump=False,weir=False)
        graph=gen.build_graph(p,budget())
        traits=gen.graph_traits(graph)
        self.assertEqual(traits["connected_components"],1)
        self.assertEqual(traits["undirected_cycle_rank"],0)
        from waterlab.modular_drainage import validate_graph
        with self.assertRaises(ValueError):
            validate_graph(graph)
        event={"origin":"synthetic_engineering_fixture","unit":"mm/h","interval_seconds":300,
               "duration_seconds":7200,"rainfall":{"RG1":[10]*24,"RG2":[20]*24}}
        self.assertIn("OF1",gen.compile_inp(graph,event,budget())["inp_text"])
        p["gravity_crosslinks"]=2
        self.assertGreater(gen.graph_traits(gen.build_graph(p,budget()))["undirected_cycle_rank"],0)

    def test_zero_or_unserved_outlets_remain_invalid(self):
        for outlets in (0,2):
            with self.subTest(outlets=outlets):
                p=spec(n=4,catchments=2)
                p.update(outfall_count=outlets,gravity_crosslinks=0,alternate_paths=0,lift_returns=0)
                for row in p["districts"]:
                    row["outfall"]=1
                with self.assertRaises(ValueError):
                    gen.build_graph(p,budget())

    def test_pair_sampling(self):
        import random
        for n in range(2,15):
            pairs=list(gen.sample_pairs(n,n*(n-1)//2,random.Random(3)))
            self.assertEqual(set(pairs),{(a,b) for a in range(1,n+1) for b in range(a+1,n+1)})

    def test_reproducible_candidate(self):
        self.assertEqual(gen.build_graph(spec(),budget()),gen.build_graph(spec(),budget()))


if __name__=="__main__":
    unittest.main()
