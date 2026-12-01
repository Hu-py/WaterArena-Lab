"""Pinned upstream MORL native Reservoir loader and physical audit."""
import math, subprocess, sys
from pathlib import Path
from .common import DAY
PIN = "52945040e99ef6e4eb284ce43e0a99eb8580b819"
DAYS = 30

def configuration(layout):
    if layout not in ("single", "parallel", "cascade"):
        raise ValueError("Unsupported topology")
    nodes = {"R1": {"area_m2": 1e7, "capacity_m3": 8e7, "initial_m3": 2e7, "max_release_m3s": 20.0}}
    if layout != "single":
        nodes["R2"] = {"area_m2": 1.4e7, "capacity_m3": 1.1e8, "initial_m3": 3e7, "max_release_m3s": 30.0}
    forcing = {n: [float((8 if n == "R1" else 4)+(6 if 10 <= d < 20 else 0)) for d in range(DAYS)] for n in nodes}
    return {"layout":layout, "nodes":nodes, "edges":[["R1","REACH1"],["REACH1","R2"]] if layout=="cascade" else [],
            "reach_delay_steps":1 if layout=="cascade" else 0, "forcing":forcing, "days":DAYS, "dt_seconds":DAY,
            "origin":"synthetic", "source_commit":PIN}

def native_class(root):
    root=Path(root).resolve()
    sha=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip()
    if sha!=PIN:
        raise ValueError("MORL4Water commit mismatch")
    sys.path.insert(0,str(root/"morl4water"))
    import core.models.reservoir as module
    if not Path(module.__file__).resolve().is_relative_to(root):
        raise ValueError("Wrong native module")
    return module.Reservoir

def audit(cfg, rows):
    if len(rows)!=cfg["days"]:
        raise ValueError("Incomplete episode")
    errors=[]; node_errors=[]; previous={n:p["initial_m3"] for n,p in cfg["nodes"].items()}
    transit=0.0
    for day,row in enumerate(rows):
        if row["day"]!=day or set(row["nodes"])!=set(cfg["nodes"]):
            raise ValueError("Trace identity mismatch")
        if abs(row["reach_before_m3"]-transit)>1e-5:
            raise ValueError("Transit discontinuity")
        if row["reach_after_m3"]<0:
            raise ValueError("Negative reach storage")
        for n,s in row["nodes"].items():
            p=cfg["nodes"][n]
            if not all(math.isfinite(v) for v in s.values()):
                raise ValueError("Nonfinite state")
            if abs(s["before_m3"]-previous[n])>1e-5 or s["external_m3s"]!=cfg["forcing"][n][day]:
                raise ValueError("Forcing or state discontinuity")
            if not (0<=s["after_m3"]<=p["capacity_m3"] and 0<=s["release_fraction"]<=1 and 0<=s["release_m3s"]<=p["max_release_m3s"]):
                raise ValueError("Physical bounds")
            expected_in=transit/DAY if cfg["layout"]=="cascade" and n=="R2" else 0
            internal=cfg["layout"]=="cascade" and n=="R1"
            if abs(s["incoming_m3s"]-expected_in)>1e-8 or abs(s["boundary_outflow_m3s"]-(0 if internal else s["release_m3s"]))>1e-8:
                raise ValueError("Exchange binding mismatch")
            if abs(s["level_m"]-s["after_m3"]/p["area_m2"])>1e-8:
                raise ValueError("Level relation mismatch")
            node_errors.append(s["after_m3"]-s["before_m3"]-DAY*(s["external_m3s"]+s["incoming_m3s"]-s["release_m3s"]))
            previous[n]=s["after_m3"]
        expected_reach=DAY*row["nodes"]["R1"]["release_m3s"] if cfg["layout"]=="cascade" else 0
        if abs(row["reach_after_m3"]-expected_reach)>1e-5:
            raise ValueError("Reach exchange mismatch")
        delta=sum(s["after_m3"]-s["before_m3"] for s in row["nodes"].values())+row["reach_after_m3"]-transit
        net=DAY*sum(s["external_m3s"]-s["boundary_outflow_m3s"] for s in row["nodes"].values())
        errors.append(delta-net)
        transit=row["reach_after_m3"]
    if max(map(abs,errors+node_errors))>1e-4:
        raise ValueError("Water balance failure")
    return {"steps":len(rows),"max_system_balance_error_m3":max(map(abs,errors)),
            "max_reservoir_balance_error_m3":max(map(abs,node_errors)),
            "final_in_transit_m3":transit,"scientific_acceptance":False}

