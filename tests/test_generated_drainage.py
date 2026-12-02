import copy
import unittest

from waterlab.generated_drainage import TOPOLOGIES, generate, validate_generated, validate_parameters

def params(mode, branches, storage, seed=4201):
    return {"generator_id": "GEN-SWMM-DRAINAGE-GRAPH", "generator_version": "0.1.0",
            "seed": seed, "branch_count": branches, "topology_mode": mode,
            "include_storage": storage}

class GeneratedDrainageGraphTests(unittest.TestCase):
    def test_all_bounded_topology_combinations_are_deterministic_and_connected(self):
        for mode in TOPOLOGIES:
            for branches in range(1, 5):
                for storage in (False, True):
                    with self.subTest(mode=mode, branches=branches, storage=storage):
                        first = generate(params(mode, branches, storage))
                        second = generate(params(mode, branches, storage))
                        manifest = first["manifest"]
                        self.assertEqual(manifest["inp_sha256"], second["manifest"]["inp_sha256"])
                        self.assertEqual(first["inp_text"], second["inp_text"])
                        self.assertEqual(manifest["component_counts"]["subcatchment"], branches)
                        self.assertEqual(manifest["component_counts"]["storage"], int(storage))
                        self.assertEqual(manifest["topology"]["actuators"], ["V1"])
                        self.assertEqual(validate_generated(manifest, first["inp_text"])["status"], "structure_passed")

    def test_seed_changes_parameters_but_not_topology_contract(self):
        a = generate(params("balanced_merge", 4, True, 4201))
        b = generate(params("balanced_merge", 4, True, 4202))
        self.assertNotEqual(a["manifest"]["inp_sha256"], b["manifest"]["inp_sha256"])
        self.assertEqual(a["manifest"]["topology"]["hydraulic_edges"],
                         b["manifest"]["topology"]["hydraulic_edges"])

    def test_invalid_counts_topology_and_bool_are_rejected(self):
        for p in (params("fan_in", 0, False), params("fan_in", 5, False),
                  params("unknown", 2, False), params("serial_trunk", 2, 1)):
            with self.subTest(parameters=p):
                with self.assertRaises(ValueError):
                    validate_parameters(p)

    def test_manifest_endpoint_tampering_is_rejected(self):
        generated = generate(params("fan_in", 3, False))
        altered = copy.deepcopy(generated["manifest"])
        altered["topology"]["hydraulic_edges"][0]["to"] = "MISSING"
        with self.assertRaisesRegex(ValueError, "Unresolved"):
            validate_generated(altered, generated["inp_text"])

    def test_manifest_hash_tampering_is_rejected(self):
        generated = generate(params("serial_trunk", 3, True))
        altered = copy.deepcopy(generated["manifest"])
        altered["inp_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "digest"):
            validate_generated(altered, generated["inp_text"])

if __name__ == "__main__":
    unittest.main()
