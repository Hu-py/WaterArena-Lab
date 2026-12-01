import unittest
from waterlab.irrigation_coupling import allocate,FIELDS
class AllocationTests(unittest.TestCase):
    def test_constrained_delivery(self):
        a=allocate(777.6,FIELDS)
        self.assertEqual(a["scheduled_depth_mm"],{"FIELD-1":17,"FIELD-2":17})
        self.assertAlmostEqual(sum(a["scheduled_volume_m3"].values())+a["bypass_m3"],777.6)
        self.assertGreater(a["unmet_demand_m3"],0)
    def test_supply_exceeds_demand(self):
        a=allocate(1728.,FIELDS)
        self.assertEqual(a["unmet_demand_m3"],0)
        self.assertEqual(a["bypass_m3"],378.)
    def test_bad_input(self):
        for x in (-1.,float("nan")):
            with self.assertRaises(ValueError):allocate(x,FIELDS)
if __name__=="__main__":unittest.main()
