import unittest
from waterlab.physical_ports import volume_port,audit_exchange,audit_split

class PortTests(unittest.TestCase):
    def setUp(self):self.p=volume_port("2020-04-15T00:00:00Z",86400,[10.,20.,30.])
    def test_exact_exchange(self):
        self.assertEqual(audit_exchange(self.p,self.p)["max_interval_error_m3"],0)
        self.assertEqual(self.p["end_utc"],"2020-04-18T00:00:00Z")
    def test_reject_incompatible_units_and_time(self):
        for bad in ({**self.p,"unit":"m3/s"},{**self.p,"semantics":"instantaneous_rate"},
                    {**self.p,"end_utc":"2020-04-19T00:00:00Z"},volume_port("2020-04-16T00:00:00Z",86400,[10.,20.,30.])):
            with self.assertRaises(ValueError):audit_exchange(self.p,bad)
    def test_reject_missing_interval_and_changed_water(self):
        for bad in (volume_port("2020-04-15T00:00:00Z",86400,[10.,20.]),{**self.p,"values":[10.,22.,30.]}):
            with self.assertRaises(ValueError):audit_exchange(self.p,bad)
    def test_split_closure(self):
        x=volume_port(self.p["start_utc"],86400,[3.,8.,12.])
        y=volume_port(self.p["start_utc"],86400,[7.,12.,18.])
        self.assertEqual(audit_split(self.p,{"field":x,"bypass":y})["max_interval_error_m3"],0)
        with self.assertRaises(ValueError):audit_split(self.p,{"field":x})
if __name__=="__main__":unittest.main()
