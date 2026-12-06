"""Offline checks for the public model source catalog (metadata only)."""
import argparse
import json
from pathlib import Path, PurePosixPath
import re

def require(ok, message):
    if not ok:
        raise ValueError(message)

def validate(data):
    require(data.get("schema_version") == "0.1.0", "Unknown catalog version")
    require(isinstance(data.get("sources"), list), "Missing sources list")
    seen = set()
    hashes = {}
    for row in data["sources"]:
        sid = row["source_id"]
        require(re.fullmatch(r"SRC-[A-Z0-9-]+", sid) and sid not in seen, "Duplicate/invalid source ID")
        seen.add(sid)
        require(bool(row["lineage_id"]) and row["family"] in {f"WFAM-0{i}" for i in range(1,7)}, "Invalid lineage/family")
        require(bool(row["engine"]) and row["source_url"].startswith("https://") and bool(row["revision"]), "Missing source provenance")
        require(row["origin_kind"] in {"synthetic","benchmark","reported_real_system","unknown"}, "Invalid origin classification")
        rights = row["rights"]
        require(rights["status"] in {"metadata_only","redistribution_reviewed"}, "Invalid rights state")
        require(row["status"] in {"nominated","pinned","rights_reviewed"}, "Invalid source state")
        if rights["status"] == "redistribution_reviewed" or row["status"] == "rights_reviewed":
            require(rights["status"] == "redistribution_reviewed" and bool(rights["license"]) and
                    str(rights["evidence_url"]).startswith("https://"), "Missing redistribution evidence")
        require(all(isinstance(x,str) and x.startswith("https://") for x in row["literature_refs"]), "Invalid public literature reference")
        paths=set()
        require(bool(row["files"]) and any(f["role"]=="model" for f in row["files"]), "Missing model file")
        for file in row["files"]:
            p=PurePosixPath(file["path"])
            require(not p.is_absolute() and ".." not in p.parts and "\\" not in file["path"] and
                    bool(p.parts) and p.as_posix()==file["path"] and file["path"] not in paths, "Unsafe/duplicate path")
            paths.add(file["path"])
            require(file["role"] in {"model","forcing","dependency","documentation"}, "Unknown file role")
            h=file["sha256"]
            require(h is None or re.fullmatch(r"[a-f0-9]{64}",h), "Invalid hash")
            if row["status"] in {"pinned","rights_reviewed"}:
                require(h is not None, "Pinned source missing file hash")
            if h and file["role"]=="model":
                require(hashes.setdefault(h,row["lineage_id"])==row["lineage_id"], "Exact copies in different lineages")
    return {"sources":len(seen),"lineages":len({r["lineage_id"] for r in data["sources"]}),
            "scientific_acceptance":False}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest",type=Path)
    args=parser.parse_args()
    print(json.dumps(validate(json.loads(args.manifest.read_text(encoding="utf-8"))),sort_keys=True))
