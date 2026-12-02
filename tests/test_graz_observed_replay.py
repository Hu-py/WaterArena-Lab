import unittest
from datetime import timedelta
from waterlab.graz_observed_replay import bins,overlaps,local_day,parse_time,variant,STATIONS,MINUTE,report_grid
from waterlab.world_validity import parse_sections

class GrazReplayTests(unittest.TestCase):
    def test_minute_volume_conservation(self):
        a=parse_time("2009-06-01T01:00:00+01:00")
        tips={a+timedelta(seconds=3):1,a+timedelta(seconds=47):1,a+MINUTE:1,a+2*MINUTE:1}
        result=bins(tips,a,a+2*MINUTE)
        self.assertEqual(list(result.values()),[2,1])
    def test_report_grid_numeric_precision_only(self):
        a=parse_time("2009-05-12T12:44:00Z").replace(tzinfo=None)
        raw=[a+timedelta(microseconds=4),a+MINUTE+timedelta(microseconds=4)]
        m,r=report_grid(raw,60)
        self.assertEqual(list(m.values()),[a,a+MINUTE])
        self.assertAlmostEqual(r["max_abs_numeric_time_correction_seconds"],.000004)
        with self.assertRaises(ValueError):report_grid([a+timedelta(seconds=1)],60)
        with self.assertRaises(ValueError):report_grid([a,a+2*MINUTE],60)
    def test_documented_gap_excluded(self):
        self.assertTrue(overlaps(local_day("2009-07-01"),local_day("2009-07-02"),[("2009-06-30","2009-08-29")]))
        self.assertFalse(overlaps(local_day("2009-06-01"),local_day("2009-06-02"),[("2009-06-30","2009-08-29")]))
    def test_variant_does_not_alter_dwf_or_gauges(self):
        text="""[OPTIONS]
FLOW_UNITS LPS
START_DATE 06/01/2008
START_TIME 00:00:00
REPORT_START_DATE 06/01/2008
REPORT_START_TIME 00:00:00
END_DATE 08/02/2011
END_TIME 23:59:00
REPORT_STEP 00:05:00
[RAINGAGES]
"""
        text+="\n".join("RG_"+k+" VOLUME 0:01 1 TIMESERIES TS_"+k for k in STATIONS)
        text+="\n[TIMESERIES]\n"+"\n".join("TS_"+k+" 00:00 0\nTS_"+k+" 00:01 0" for k in STATIONS)
        text+="\n[DWF]\nJ FLOW 2 P1\n[PATTERNS]\nP1 HOURLY 1 1 1\n"
        a=parse_time("2009-06-01T00:00:00Z")
        e={"warmup_start_utc":a.isoformat(),"replay_end_utc":(a+2*MINUTE).isoformat()}
        v,r=variant(text,e,{k:{a:1} for k in STATIONS});s,n=parse_sections(text),parse_sections(v)
        self.assertEqual(s["DWF"],n["DWF"]);self.assertEqual(s["RAINGAGES"],n["RAINGAGES"]);self.assertEqual(s["PATTERNS"],n["PATTERNS"])
        self.assertTrue(r["physical_sections_unchanged"]);self.assertEqual(r["rainfall"][STATIONS[0]]["recorded_depth_mm"],.1)
if __name__=="__main__":unittest.main()
