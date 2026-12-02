import unittest
from waterlab.observed_evaluation import score,clock
from waterlab.hydrology_diagnostics import runoff_ledger

class ObservationTests(unittest.TestCase):
    def test_exact_offset_alignment_and_censor(self):
        a=clock("2010-01-01T01:00:00+01:00")
        b=clock("2010-01-01T00:01:00Z")
        c=clock("2010-01-01T00:02:00Z")
        end=clock("2010-01-01T00:03:00Z")
        r=score({a:1.,b:2.,c:4.},{a:1.,b:3.,c:5.},a,end,censor=5.)
        self.assertEqual(r["matched_count"],2)
        self.assertEqual(r["coverage"],1.)
        self.assertAlmostEqual(r["rmse_si"],2**-.5)
    def test_naive_clock_refused(self):
        with self.assertRaises(ValueError):clock("2010-01-01T00:00:00")
    def test_no_invented_matching(self):
        a=clock("2010-01-01T00:00:00Z");b=clock("2010-01-01T00:01:00Z");end=clock("2010-01-01T00:02:00Z")
        with self.assertRaises(ValueError):score({a:1.},{a:1.,b:2.},a,end)
if __name__=="__main__":unittest.main()
