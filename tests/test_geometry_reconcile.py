"""Test W8 graph hook placement without importing geospatial dependencies."""
import unittest
from waterlab.geometry_reconcile import pipeline_with_hooks
class GeometryPipelineTests(unittest.TestCase):
    def test_hooks_precede_design_not_postprocess(self):
        upstream=["fix_geometries","set_surface_slope","calculate_weights","derive_topology","pipe_by_pipe","fix_geometries"]
        p=pipeline_with_hooks(upstream)
        self.assertEqual(p.index("w8_geometry_pre_topology")+1,p.index("set_surface_slope"))
        self.assertEqual(p.index("w8_geometry_pre_sizing")+1,p.index("pipe_by_pipe"))
        self.assertEqual([s for s in p if not s.startswith("w8_")],upstream)
    def test_pipeline_version_drift(self):
        with self.assertRaises(ValueError):pipeline_with_hooks(["pipe_by_pipe"])
if __name__=="__main__":unittest.main()
