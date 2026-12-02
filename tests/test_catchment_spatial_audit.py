import unittest
import numpy as np
from affine import Affine
from shapely.geometry import Polygon,box
from waterlab.catchment_spatial_audit import raster_counterfactual,polygon_stats,overlap
class CatchmentAuditTests(unittest.TestCase):
    def test_diagonal_eight_neighbour_invalid(self):
        d=np.array([[1,0],[0,1]],dtype="int32")
        r=raster_counterfactual(d,0,Affine(10,0,0,0,-10,0))
        self.assertEqual(r["8"]["invalid_rows"],1)
        self.assertEqual(r["4"]["invalid_rows"],0)
        self.assertEqual(r["4"]["duplicate_id_rows"],1)
        self.assertEqual(r["8"]["area_sum_raw_m2"],200)
        self.assertEqual(r["4"]["area_sum_raw_m2"],200)
    def test_adjacent_cells_valid_both(self):
        d=np.array([[1,1],[0,0]],dtype="int32")
        r=raster_counterfactual(d,0,Affine(10,0,0,0,-10,0))
        self.assertEqual(r["8"]["invalid_rows"],0)
        self.assertEqual(r["4"]["invalid_rows"],0)
    def test_overlap_no_silent_invalid_repair(self):
        bad=Polygon([(0,0),(2,2),(0,2),(2,0)])
        r=overlap([box(0,0,2,2),box(1,0,3,2),bad])
        self.assertEqual(r["scope"],"valid_subset_only")
        self.assertEqual(r["excluded_rows"],1)
        self.assertAlmostEqual(r["overlap_excess_m2"],2)
    def test_duplicate_ids_not_dissolved(self):
        r=polygon_stats([box(0,0,1,1),box(2,0,3,1)],["A","A"])
        self.assertEqual(r["duplicate_id_rows"],1)
        self.assertEqual(r["rows"],2)
if __name__=="__main__":unittest.main()
