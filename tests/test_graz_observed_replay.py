import unittest
import struct
import tempfile
from pathlib import Path
from datetime import timedelta
from waterlab.graz_observed_replay import bins,overlaps,local_day,parse_time,variant,STATIONS,MINUTE,raw_binary_report_grid,reporting_copy
from waterlab.world_validity import parse_sections

class GrazReplayTests(unittest.TestCase):
    def test_minute_volume_conservation(self):
        a=parse_time("2009-06-01T01:00:00+01:00")
        tips={a+timedelta(seconds=3):1,a+timedelta(seconds=47):1,a+MINUTE:1,a+2*MINUTE:1}
        result=bins(tips,a,a+2*MINUTE)
        self.assertEqual(list(result.values()),[2,1])
    def test_raw_binary_dates_not_wrapper_clock_labels(self):
        a=parse_time("2009-05-12T12:44:00Z").replace(tzinfo=None)
        from datetime import datetime
        epoch=datetime.fromordinal(693594)
        magic=516114522
        raw=[a+MINUTE,a+2*MINUTE]
        labels=[t-timedelta(seconds=1) for t in raw]
        def create(path,dates):
            head=struct.pack("<7i",magic,52004,4,1,1,1,0)
            values=b"".join(struct.pack("<d", (t-epoch).total_seconds()/86400) for t in dates)
            path.write_bytes(head+values+struct.pack("<6i",28,28,28,len(dates),0,magic))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.out";create(p,raw)
            m,r=raw_binary_report_grid(p,labels,a,a+2*MINUTE,60)
            self.assertEqual(list(m.values()),raw);self.assertEqual(r["max_abs_wrapper_label_error_seconds"],1.)
            create(p,[raw[0]-timedelta(seconds=1),raw[1]])
            with self.assertRaises(ValueError):raw_binary_report_grid(p,labels,a,a+2*MINUTE,60)
            create(p,raw)
            with self.assertRaises(ValueError):raw_binary_report_grid(p,labels,a,a+3*MINUTE,60)
    def test_report_selectors_only(self):
        s="[OPTIONS]\nFLOW_UNITS LPS\n[REPORT]\nCONTINUITY YES\nNODES NONE\nLINKS ALL\nAVERAGES NO\n[DWF]\nJ_R05 FLOW 2 P1\n"
        v,r=reporting_copy(s)
        a,b=parse_sections(s),parse_sections(v)
        self.assertEqual(a["DWF"],b["DWF"])
        self.assertEqual(a["OPTIONS"],b["OPTIONS"])
        self.assertIn(["AVERAGES","NO"],b["REPORT"])
        self.assertIn(["NODES","J_R05"],b["REPORT"])
        self.assertIn(["LINKS","C_6500050","C_AR05","W_R05"],b["REPORT"])
        self.assertTrue(r["only_output_selectors_changed"])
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
