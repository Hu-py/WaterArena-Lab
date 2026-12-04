import unittest
from waterlab import adaptive_drainage as gen


def budget():
    return dict(max_nodes=1000,max_links=1800,max_districts=80,max_catchments=500,
                max_storages=160,max_actuators=100,max_gauges=10,max_outfalls=30,
                max_catchments_per_district=40,max_storage_per_district=8,
                max_crosslinks=120,max_alternate_paths=120)


def profiles(n=4):
    return [dict(catchments=4,storage=2,outfall=1+i%2,gauge=1+i%2,
                 gate=True,pump=False,weir=i%2==0) for i in range(n)]


def spec(mode, *, layout="linear", pattern="balanced", cross=0, alt=0, lift=0, outfalls=4):
    rows=profiles()
    for i,row in enumerate(rows):
        row["outfall"]=1+i%outfalls
    return dict(generator_id=gen.GENERATOR_ID,generator_version=gen.VERSION,seed=42,
        districts=rows,outfall_count=outfalls,gauge_count=2,gravity_crosslinks=cross,
        alternate_paths=alt,lift_returns=lift,topology_mode=mode,
        profile_pattern=pattern,layout_mode=layout)


class AdaptiveDiversityTests(unittest.TestCase):
    def test_all_topology_families_have_distinct_contracts(self):
        cases=[
            spec("parallel",outfalls=4),
            spec("shared_outfall",outfalls=2),
            spec("cross_connected",cross=3,outfalls=4),
            spec("split_rejoin",alt=2,outfalls=4),
            spec("lift_return",lift=1,outfalls=4),
            spec("hybrid",cross=3,alt=2,lift=1,outfalls=2),
        ]
        signatures=set()
        for case in cases:
            with self.subTest(mode=case["topology_mode"]):
                graph=gen.build_graph(case,budget())
                stats=gen.validate_graph(graph,budget())
                metrics=stats["structural_metrics"]
                self.assertEqual(metrics["topology_mode"],case["topology_mode"])
                self.assertEqual(metrics["layout_mode"],case["layout_mode"])
                self.assertFalse(graph["scientific_acceptance"])
                signatures.add((case["topology_mode"],metrics["undirected_cycle_rank"],
                                metrics["interdistrict_links"],metrics["alternate_paths"],
                                metrics["lift_returns"],metrics["outfall_assignment_entropy"]))
        self.assertEqual(len(signatures),len(cases))

    def test_profile_patterns_are_enforced(self):
        rows=profiles()
        rows[0]["catchments"]=10
        rows[1]["catchments"]=1
        rows[2]["catchments"]=1
        rows[3]["catchments"]=1
        p=spec("parallel",pattern="skewed")
        p["districts"]=rows
        gen.build_graph(p,budget())
        p["profile_pattern"]="balanced"
        with self.assertRaises(ValueError):
            gen.build_graph(p,budget())

    def test_heterogeneous_profile_requires_real_district_difference(self):
        p=spec("parallel",pattern="heterogeneous")
        with self.assertRaises(ValueError):
            gen.build_graph(p,budget())
        p["districts"][0]["storage"]=3
        p["districts"][1]["pump"]=True
        gen.build_graph(p,budget())

    def test_four_schematic_layouts_are_not_coordinate_clones(self):
        hashes=set()
        for layout in gen.LAYOUT_MODES:
            graph=gen.build_graph(spec("parallel",layout=layout),budget())
            hashes.add(gen.digest([(n["id"],n["x"],n["y"]) for n in graph["nodes"]]))
        self.assertEqual(len(hashes),4)

    def test_cross_connected_contains_spanning_chain(self):
        p=spec("cross_connected",cross=3,outfalls=4)
        graph=gen.build_graph(p,budget())
        xlinks=[e for e in graph["links"] if e["id"].startswith("X")]
        pairs={(e["from"],e["to"]) for e in xlinks}
        self.assertTrue(all((f"T{i}",f"T{i+1}") in pairs for i in range(1,4)))
        self.assertEqual(gen.graph_traits(graph)["connected_components"],1)

    def test_explicit_budget_rejects_before_allocation(self):
        b=budget()
        b["max_catchments"]=8
        with self.assertRaises(ValueError):
            gen.build_graph(spec("parallel"),b)

    def test_sparse_pair_sampler_is_unique_and_complete(self):
        import random
        for n in range(2,15):
            pairs=list(gen.sample_pairs(n,n*(n-1)//2,random.Random(3)))
            self.assertEqual(len(pairs),len(set(pairs)))
            self.assertEqual(set(pairs),{(a,b) for a in range(1,n+1) for b in range(a+1,n+1)})
        chain=list(gen.sample_pairs(20,19,random.Random(1),required_chain=True))
        self.assertTrue(all((i,i+1) in chain for i in range(1,20)))

    def test_compiles_large_graph_with_explicit_budget(self):
        b=budget()
        rows=[]
        for i in range(20):
            rows.append(dict(catchments=8,storage=2,outfall=1+i%4,gauge=1+i%2,
                             gate=True,pump=i%5==0,weir=i%4==0))
        p=dict(generator_id=gen.GENERATOR_ID,generator_version=gen.VERSION,seed=17,
            districts=rows,outfall_count=4,gauge_count=2,gravity_crosslinks=19,
            alternate_paths=8,lift_returns=2,topology_mode="hybrid",
            profile_pattern="heterogeneous",layout_mode="grid")
        graph=gen.build_graph(p,b)
        self.assertEqual(len(graph["catchments"]),160)
        self.assertGreater(len(graph["nodes"]),80)
        self.assertGreater(len(graph["links"]),120)
        event={"origin":"synthetic_engineering_fixture","unit":"mm/h","interval_seconds":300,
               "duration_seconds":7200,"rainfall":{"RG1":[10]*24,"RG2":[20]*24}}
        compiled=gen.compile_inp(graph,event,b)
        self.assertEqual(compiled["manifest"]["generator"]["version"],"0.6.0")
        self.assertEqual(compiled["event"],event)
        self.assertEqual(compiled["manifest"]["structural_metrics"]["topology_mode"],"hybrid")


if __name__=="__main__":
    unittest.main()
