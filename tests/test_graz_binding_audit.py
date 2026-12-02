import unittest
from waterlab.graz_binding_audit import metadata_review,parse_time,parse_model_clock

class GrazAuditTests(unittest.TestCase):
    def test_explicit_unknown_not_imputed(self):
        d,a=metadata_review('{\n "manufacturer": ?,\n "unit": "L/s"\n}')
        self.assertIsNone(d["manufacturer"]);self.assertEqual(d["unit"],"L/s")
        self.assertEqual(a[0]["count"],1)
    def test_unrelated_malformed_value_not_repaired(self):
        with self.assertRaises(ValueError):metadata_review('{\n "manufacturer": ?,\n "unit": ?\n}')
    def test_utc_exact(self):
        self.assertEqual(parse_time("2009-01-01T01:00:00+01:00"),parse_time("2009-01-01T00:00:00Z"))
        with self.assertRaises(ValueError):parse_time("2009-01-01T00:00:00")
    def test_model_clock_is_naive(self):
        a,b=parse_model_clock({"START_DATE":"01/01/2009","START_TIME":"00:00:00","END_DATE":"01/02/2009","END_TIME":"00:00:00"})
        self.assertIsNone(a.tzinfo);self.assertEqual((b-a).total_seconds(),86400)
if __name__=="__main__":unittest.main()
