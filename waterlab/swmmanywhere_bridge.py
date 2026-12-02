"""Run the documented public SWMManywhere Bellinge comparison.

Only a public example is accepted here. No private scenario, data, coordinates
or credentials. Keep raw downloads and native output in ephemeral storage.
An actual tool success never implies a validated benchmark environment.
"""
from __future__ import annotations
import argparse
import importlib.metadata as metadata
import math
import os
from pathlib import Path
import sys
import traceback
from .world_validity import compare, model, profile, upstream_plan, file_sha, write, require

UPSTREAM_VERSION="0.2.4"
UPSTREAM_COMMIT="edefb8a0c45209dff798e423eb55bd471461c7b6"
BBOX=[10.309,55.333,10.317,55.339]
CRS="EPSG:32632"


def safe_metrics(value):
    # No native IDs/paths/source material in the aggregate artifact. Upstream
    # output may be a dict of scalars or contain unsupported data types.
    if isinstance(value,dict):
        return {str(k):safe_metrics(v) for k,v in value.items() if isinstance(k,str) and len(k)<100}
    if isinstance(value,(int,float)) and not isinstance(value,bool):
        return float(value) if math.isfinite(float(value)) else None
    if hasattr(value,"item"):
        try:return safe_metrics(value.item())
        except (ValueError,TypeError):return None
    return None


def run(work,report):
    import importlib.metadata as md
    require(md.version("swmmanywhere")==UPSTREAM_VERSION,"Wrong SWMManywhere package revision")
    import osmnx as ox
    endpoint=os.environ.get("W8_OVERPASS_ENDPOINT","https://overpass-api.de/api")
    require(endpoint in ("https://overpass-api.de/api","https://overpass.private.coffee/api"),"Only documented public endpoints allowed")
    ox.settings.overpass_url=endpoint
    ox.settings.requests_timeout=120
    from swmmanywhere.defs import copy_test_data
    from swmmanywhere.logging import set_verbose
    from swmmanywhere.swmmanywhere import swmmanywhere
    work.mkdir(parents=True,exist_ok=False)
    real=work/"real"; real.mkdir()
    copy_test_data(real)
    inp=real/"bellinge_small.inp"
    require(inp.is_file(),"Packaged Bellinge reference unavailable")
    ref=model(inp)
    ref_profile,_=profile(ref,"projected_m")
    state={"upstream_package":UPSTREAM_VERSION,"upstream_publishing_commit":UPSTREAM_COMMIT,
           "source_doi":"10.1016/j.envsoft.2025.106358",
           "reference_doi":"10.5194/essd-13-4779-2021","reference_scope":"Bellinge Small; same-site development comparison",
           "bbox_wgs84":BBOX,"projected_crs":CRS,"duration_seconds":3600,"overpass_endpoint":endpoint,
           "reference_profile":ref_profile,
           "reference_inputs_sha256":{x:file_sha(real/x) for x in ("bellinge_small.inp","bellinge_small_graph.json","bellinge_small_subcatchments.geojson")},
           "package_versions":{k:md.version(k) for k in ("swmmanywhere","pyswmm","swmm-toolkit","numpy","networkx")},
           "status":"running","world_admission":"blocked_pending_independent_physical_validation",
           "scientific_acceptance":False,"registry_publication":False}
    write(report,state)
    try:
        cfg={"base_dir":work,"project":"bellinge_small","bbox":BBOX,
             "run_settings":{"duration":3600},
             "real":{"graph":real/"bellinge_small_graph.json","inp":inp,
                     "subcatchments":real/"bellinge_small_subcatchments.geojson"},
             "parameter_overrides":{"topology_derivation":{"allowable_networks":["drive"],"omit_edges":["bridge"]}}}
        set_verbose(True)
        outputs=swmmanywhere(cfg)
        generated=Path(outputs[0])
        require(generated.is_file() and generated.resolve()!=inp.resolve() and generated.resolve().is_relative_to(work.resolve()),
                "Expected newly generated INP within run directory")
        candidate=model(generated)
        result=compare(candidate,ref,"projected_m","projected_m")
        plans=[upstream_plan(ref,k) for k,v in ref["nodes"].items() if v["kind"]=="outfalls"]
        # Return only counts, not reference native IDs.
        for row in plans: row.pop("native_outfall",None)
        metrics=safe_metrics(outputs[1]) if len(outputs)>1 else None
        downloads=work/"bellinge_small"/"bbox_1"/"download"
        state.update(download_file_hashes={str(p.relative_to(downloads)):file_sha(p) for p in sorted(downloads.rglob("*")) if p.is_file()},
                     status="upstream_execution_completed",
                     generated_inp_sha256=file_sha(generated),
                     comparison=result,reference_subgraph_selection_plans=plans,
                     upstream_metrics=metrics,
                     upstream_metric_status="returned" if isinstance(metrics,dict) and any(v is not None for v in metrics.values()) else "not_available_as_scalars",
                     native_physical_gate="pending_independent_multi_event_check",
                     restrictions=["Same-site reference comparison is not held-out validation.",
                                   "Inferred drainage geometry and boundary locations are not measured pipe assets.",
                                   "Raw upstream datasets and INP files are not redistributed.",
                                   "No new RTC control facilities are assumed present."])
        write(report,state)
        return state
    except Exception as e:
        downloads=work/"bellinge_small"/"bbox_1"/"download"
        state.update(status="failed",failure_type=type(e).__name__,download_file_hashes={str(p.relative_to(downloads)):file_sha(p) for p in sorted(downloads.rglob("*")) if p.is_file()})
        write(report,state)
        raise


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--report",type=Path,required=True)
    a=p.parse_args()
    run(a.work.resolve(),a.report.resolve())


if __name__=="__main__":
    main()
