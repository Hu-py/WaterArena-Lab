import unittest
from copy import deepcopy
from waterlab.corpus_catalog import validate

def source():
    return {"source_id":"SRC-A","lineage_id":"LINEAGE-A","family":"WFAM-01","engine":"SWMM",
            "origin_kind":"synthetic","source_url":"https://example.org/model","revision":"abc",
            "rights":{"status":"metadata_only","license":None,"evidence_url":None},
            "files":[{"path":"model.inp","role":"model","sha256":"a"*64}],
            "literature_refs":[],"status":"pinned"}

class CorpusTests(unittest.TestCase):
    def test_empty_and_pinned(self):
        self.assertEqual(validate({"schema_version":"0.1.0","sources":[]})["sources"],0)
        self.assertEqual(validate({"schema_version":"0.1.0","sources":[source()]})["lineages"],1)
    def test_duplicates_cannot_cross_lineage(self):
        a=source(); b=deepcopy(a); b.update(source_id="SRC-B",lineage_id="LINEAGE-B")
        with self.assertRaises(ValueError): validate({"schema_version":"0.1.0","sources":[a,b]})
    def test_rights_and_path_gates(self):
        for key in ("rights","path","hash"):
            a=source()
            if key=="rights": a["status"]="rights_reviewed"
            elif key=="path": a["files"][0]["path"]="../model.inp"
            else: a["files"][0]["sha256"]=None
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate({"schema_version":"0.1.0","sources":[a]})
