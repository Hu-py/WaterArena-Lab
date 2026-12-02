import unittest
from waterlab.graz_spatial_trial import polygon_groups,check_scope
class GrazScopeTests(unittest.TestCase):
    def test_scope_has_no_reference_graph(self):
        s={"bbox_wgs84":[15.39,47.03,15.43,47.07],"bbox_area_km2":8,"target_crs":"EPSG:32633",
           "reference_graph_used_for_generation":False,"reference_response_used_for_generation":False}
        check_scope(s)
        s["reference_graph_used_for_generation"]=True
        with self.assertRaises(ValueError):check_scope(s)
    def test_polygon_rows_are_not_sewer_graph(self):
        p={"POLYGONS":[["A","1","2"],["a","3","2"],["A","2","4"]],"CONDUITS":[["X","A","B"]]}
        self.assertEqual(polygon_groups(p),{"A":[(1.,2.),(3.,2.),(2.,4.)]})
        with self.assertRaises(ValueError):polygon_groups({"POLYGONS":[["A","1","2"]]})
if __name__=="__main__":unittest.main()
