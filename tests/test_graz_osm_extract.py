import unittest
from waterlab.graz_osm_extract import checked_filter,matches,checksum,write_xml
from pathlib import Path
import tempfile
from xml.etree import ElementTree as ET

class OfflineOSMTests(unittest.TestCase):
    def test_pinned_filter_translation(self):
        f=checked_filter('["highway"]["area"!~"yes"]["highway"!~"cycleway|motor"]["foot"!~"no"]')
        self.assertTrue(matches({"highway":"residential"},f))
        self.assertFalse(matches({"highway":"motorway"},f))
        self.assertFalse(matches({"highway":"footway","foot":"no"},f))
        self.assertFalse(matches({"highway":"residential","area":"yes"},f))
        self.assertFalse(matches({"waterway":"river"},f))
        with self.assertRaises(ValueError):checked_filter('["highway"="residential"]')
    def test_checksum_exact_name(self):
        self.assertEqual(checksum("a"*32+" Graz.osm.pbf\n"+"b"*32+" Graz.osm.gz"),"a"*32)
        with self.assertRaises(ValueError):checksum("a"*32+" Graz.osm.gz")
    def test_crossing_not_joined_without_shared_id(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.osm"
            write_xml(p,[(12,[1,2],{"highway":"residential"}),(13,[3,4],{"highway":"residential"})],
                      {1:(0.,1.),2:(2.,1.),3:(1.,0.),4:(1.,2.)},{})
            ways=ET.parse(p).getroot().findall("way")
            ids=[{n.attrib["ref"] for n in w.findall("nd")} for w in ways]
            self.assertFalse(ids[0]&ids[1])
            with self.assertRaises(ValueError):write_xml(p,[(12,[1,9],{})],{1:(0.,1.)},{})
if __name__=="__main__":unittest.main()
